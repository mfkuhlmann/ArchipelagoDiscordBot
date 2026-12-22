"""/track, /roomlink, /untrack, /reconnect, /status, /raspberry, and /testunlock."""
from __future__ import annotations

from typing import Literal

import discord
from discord import app_commands
from discord.ext import commands

from archibot.discord_layer import embeds
from archibot.discord_layer.permissions import is_moderator
from archibot.events import UnlockEvent
from archibot.persistence.crypto import CryptoUnavailableError
from archibot.session.formatter import format_unlock, mention_for_user, unlock_embed


class TrackingCog(commands.Cog):
    def __init__(self, bot) -> None:
        self.bot = bot

    def _check_mod(self, interaction: discord.Interaction) -> bool:
        return is_moderator(interaction.user, self.bot.config.track_role_name)

    @app_commands.command(name="track", description="Track an Archipelago room in this channel.")
    async def track(
        self,
        interaction: discord.Interaction,
        slot: str,
        host: str | None = None,
        port: int | None = None,
        url: str | None = None,
        message_style: Literal["embed", "plain"] = "embed",
        password: str = "",
    ) -> None:
        if not self._check_mod(interaction):
            await interaction.response.send_message(
                "You need the moderator role to use this command.",
                ephemeral=True,
            )
            return

        if (url is not None) and (host is not None or port is not None):
            await interaction.response.send_message(
                "Please provide either the room URL, or both host and port, but not both.",
                ephemeral=True,
            )
            return

        if url is None and (host is None or port is None):
            await interaction.response.send_message(
                "Please provide either the room URL, or both host and port.",
                ephemeral=True,
            )
            return

        # Defer interaction because resolving room URL can take a few seconds
        await interaction.response.defer(ephemeral=False)

        try:
            await self.bot.session_manager.track(
                channel_id=interaction.channel_id,
                guild_id=interaction.guild_id,
                host=host,
                port=port,
                slot_name=slot,
                message_style=message_style,
                password=password,
                room_url=url,
            )
        except ValueError as exc:
            await interaction.followup.send(str(exc), ephemeral=True)
            return
        except CryptoUnavailableError:
            await interaction.followup.send(
                "This bot does not have a BOT_SECRET_KEY configured and cannot accept a password. "
                "Set it in the bot's environment or omit the password.",
                ephemeral=True,
            )
            return
        except Exception as exc:
            await interaction.followup.send(
                embed=embeds.track_error_embed(host, port, slot, exc, room_url=url),
                ephemeral=True,
            )
            return

        target_str = url if url else f"{host}:{port}"
        message = f"Started tracking `{target_str}` as slot `{slot}` with `{message_style}` messages."
        if url is None:
            message += (
                "\nIf this room is hosted on a website such as archipelago.gg, it falls asleep when "
                "idle and I can't wake it without its link. Add it with `/roomlink url:<room link>`."
            )
        await interaction.followup.send(message)

    @app_commands.command(
        name="roomlink",
        description="Add the room's web link so the bot can wake the room when it falls asleep.",
    )
    async def roomlink(self, interaction: discord.Interaction, url: str) -> None:
        if not self._check_mod(interaction):
            await interaction.response.send_message(
                "You need the moderator role to use this command.",
                ephemeral=True,
            )
            return

        # Waking a sleeping room can take a while.
        await interaction.response.defer()

        try:
            host, port = await self.bot.session_manager.set_room_link(interaction.channel_id, url)
        except Exception as exc:
            await interaction.followup.send(f"Error: {exc}")
            return
        await interaction.followup.send(
            f"Room link saved. I'm connecting to `{host}:{port}` and will wake the room when it falls asleep."
        )

    @app_commands.command(name="untrack", description="Stop tracking in this channel.")
    async def untrack(self, interaction: discord.Interaction) -> None:
        if not self._check_mod(interaction):
            await interaction.response.send_message(
                "You need the moderator role to use this command.",
                ephemeral=True,
            )
            return
        await self.bot.session_manager.untrack(interaction.channel_id)
        await interaction.response.send_message("Stopped tracking.")

    @app_commands.command(name="status", description="Show tracker status for this channel.")
    async def status(self, interaction: discord.Interaction) -> None:
        manager = self.bot.session_manager
        links = await manager.slot_links.list_by_guild(interaction.guild_id)
        mutes = await manager.muted_slots.list_for_channel(interaction.channel_id)
        await interaction.response.send_message(
            embed=embeds.status_embed(
                state=manager.state_for_channel(interaction.channel_id),
                last_event=None,
                link_count=len(links),
                mute_count=len(mutes),
            )
        )

    @app_commands.command(
        name="raspberry",
        description="Show how many Raspberries have been found in this channel's tracked session.",
    )
    async def raspberry(self, interaction: discord.Interaction) -> None:
        total, counts = await self.bot.session_manager.raspberry_summary(interaction.channel_id)
        await interaction.response.send_message(embed=embeds.raspberry_embed(total, counts))

    @app_commands.command(name="testunlock", description="Post a fake unlock message.")
    async def testunlock(self, interaction: discord.Interaction) -> None:
        if not self._check_mod(interaction):
            await interaction.response.send_message(
                "You need the moderator role to use this command.",
                ephemeral=True,
            )
            return

        message_style = "embed"
        receiver_slot = "Bork"
        sender_slot = "Meow"

        session_record = self.bot.session_manager._session_records.get(interaction.channel_id)
        if session_record is None:
            db_res = await self.bot.session_manager.sessions.get(interaction.channel_id)
            if db_res is not None:
                session_record, _ = db_res

        if session_record is not None:
            message_style = session_record.message_style

        players = self.bot.session_manager.players_for_channel(interaction.channel_id)
        if players:
            receiver_slot = players[0]
            sender_slot = players[1] if len(players) > 1 else players[0]

        user_ids = []
        if interaction.guild_id is not None:
            user_ids = await self.bot.session_manager.slot_links.get(
                interaction.guild_id,
                receiver_slot,
            )

        event = UnlockEvent(
            receiver_slot=receiver_slot,
            sender_slot=sender_slot,
            item_name="Master Sword",
            location_name="Eastern Palace - Big Chest",
            game="A Link to the Past",
            flags=0b001,
        )

        if message_style == "plain":
            await interaction.response.send_message(format_unlock(event, user_ids))
        else:
            mentions = [mention_for_user(uid) for uid in user_ids]
            content = " ".join(m for m in mentions if m) or None
            await interaction.response.send_message(
                content=content,
                embed=unlock_embed(event, user_ids),
            )

    @app_commands.command(name="reconnect", description="Force reconnect the Archipelago tracker.")
    async def reconnect(self, interaction: discord.Interaction) -> None:
        if not self._check_mod(interaction):
            await interaction.response.send_message(
                "You need the moderator role to use this command.",
                ephemeral=True,
            )
            return

        await interaction.response.defer()

        try:
            await self.bot.session_manager.reconnect(interaction.channel_id)
            await interaction.followup.send("Successfully restarted tracker connection.")
        except Exception as exc:
            await interaction.followup.send(f"Error: {exc}")
