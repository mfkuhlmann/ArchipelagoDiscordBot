"""Discord bot harness."""
from __future__ import annotations

import logging

import discord
from discord.ext import commands

from archibot.config import Config
from archibot.discord_layer import embeds
from archibot.discord_layer.cogs.events import EventsCog
from archibot.discord_layer.cogs.linking import LinkingCog
from archibot.discord_layer.cogs.moderation import ModerationCog
from archibot.discord_layer.cogs.tracking import TrackingCog
from archibot.persistence.channel_event_prefs import ChannelEventPrefs
from archibot.persistence.crypto import PasswordCrypto
from archibot.persistence.db import Database
from archibot.persistence.hints import Hints
from archibot.persistence.muted_slots import MutedSlots
from archibot.persistence.raspberry_counts import RaspberryCounts
from archibot.persistence.sessions import SessionRecord, Sessions
from archibot.persistence.slot_links import SlotLinks
from archibot.session.manager import SessionManager

log = logging.getLogger(__name__)


class ArchibotBot(commands.Bot):
    def __init__(self, config: Config) -> None:
        intents = discord.Intents.none()
        intents.guilds = True
        super().__init__(command_prefix="!", intents=intents)
        self.config = config
        self.db = Database(config.db_path)
        self.password_crypto = PasswordCrypto(config.bot_secret_key)
        self.session_manager: SessionManager | None = None

    async def setup_hook(self) -> None:
        await self.db.connect()
        await self.db.migrate()
        slot_links = SlotLinks(self.db)
        sessions = Sessions(self.db, self.password_crypto)
        muted_slots = MutedSlots(self.db)
        raspberry_counts = RaspberryCounts(self.db)
        channel_event_prefs = ChannelEventPrefs(self.db)
        hints = Hints(self.db)
        self.session_manager = SessionManager(
            slot_links=slot_links,
            sessions=sessions,
            muted_slots=muted_slots,
            raspberry_counts=raspberry_counts,
            password_crypto=self.password_crypto,
            post_message=self._post_message,
            post_failure=self._post_failure,
            channel_event_prefs=channel_event_prefs,
            hints=hints,
        )
        await self.add_cog(TrackingCog(self))
        await self.add_cog(LinkingCog(self))
        await self.add_cog(ModerationCog(self))
        await self.add_cog(EventsCog(self))
        synced = await self.tree.sync()
        log.info("Synced %s application commands", len(synced))
        await self.session_manager.restore_sessions()

    async def close(self) -> None:
        if self.session_manager is not None:
            await self.session_manager.close()
        await self.db.close()
        await super().close()

    async def _post_message(
        self,
        *,
        channel_id: int,
        content: str | None = None,
        embed: discord.Embed | None = None,
    ) -> None:
        channel = self.get_channel(channel_id)
        if channel is None:
            channel = await self.fetch_channel(channel_id)
        if isinstance(channel, discord.abc.Messageable):
            await channel.send(content=content, embed=embed)  # type: ignore[arg-type]
        else:
            log.warning("Channel %s is not messageable", channel_id)

    async def _post_failure(
        self,
        channel_id: int,
        record: SessionRecord,
        error: Exception,
        attempts: int,
    ) -> None:
        await self._post_message(
            channel_id=channel_id,
            embed=embeds.terminal_failure_embed(record, error, attempts),
        )
