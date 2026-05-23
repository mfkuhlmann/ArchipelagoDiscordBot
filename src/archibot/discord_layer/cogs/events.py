"""/events, /hints, /myhints — optional event categories and hint tasklist."""
from __future__ import annotations

from typing import Literal

import discord
from discord import app_commands
from discord.ext import commands

from archibot.discord_layer.permissions import is_moderator
from archibot.persistence.channel_event_prefs import OPTIONAL_EVENT_KINDS

EventKindLiteral = Literal["goal", "release", "collect", "hint"]


class EventsCog(commands.Cog):
    def __init__(self, bot) -> None:
        self.bot = bot

    def _check_mod(self, interaction: discord.Interaction) -> bool:
        return is_moderator(interaction.user, self.bot.config.track_role_name)

    # ----- /events group --------------------------------------------------

    events_group = app_commands.Group(
        name="events",
        description="Manage optional event categories for this channel.",
    )

    @events_group.command(name="list", description="Show enabled event categories for this channel.")
    async def events_list(self, interaction: discord.Interaction) -> None:
        prefs = await self.bot.session_manager.channel_event_prefs.list_for_channel(
            interaction.channel_id
        )
        lines = []
        for kind in OPTIONAL_EVENT_KINDS:
            state = "on" if prefs.get(kind, False) else "off"
            lines.append(f"• `{kind}` — {state}")
        await interaction.response.send_message(
            embed=discord.Embed(
                title="Event categories",
                description="\n".join(lines),
                color=discord.Color.blurple(),
            ),
            ephemeral=True,
        )

    @events_group.command(name="enable", description="Enable an optional event category.")
    async def events_enable(
        self,
        interaction: discord.Interaction,
        kind: EventKindLiteral,
    ) -> None:
        if not self._check_mod(interaction):
            await interaction.response.send_message(
                "You need the moderator role to use this command.",
                ephemeral=True,
            )
            return
        await self.bot.session_manager.channel_event_prefs.enable(
            interaction.channel_id, kind
        )
        await interaction.response.send_message(
            f"Enabled `{kind}` events in this channel.", ephemeral=True
        )

    @events_group.command(name="disable", description="Disable an optional event category.")
    async def events_disable(
        self,
        interaction: discord.Interaction,
        kind: EventKindLiteral,
    ) -> None:
        if not self._check_mod(interaction):
            await interaction.response.send_message(
                "You need the moderator role to use this command.",
                ephemeral=True,
            )
            return
        await self.bot.session_manager.channel_event_prefs.disable(
            interaction.channel_id, kind
        )
        await interaction.response.send_message(
            f"Disabled `{kind}` events in this channel.", ephemeral=True
        )

    # ----- /hints ---------------------------------------------------------

    @app_commands.command(
        name="hints", description="List open hints for the tracked room."
    )
    async def hints(self, interaction: discord.Interaction) -> None:
        manager = self.bot.session_manager
        room_key = manager.room_key_for_channel(interaction.channel_id)
        if room_key is None:
            await interaction.response.send_message(
                "No active session in this channel.", ephemeral=True
            )
            return
        rows = await manager.hints.open_for_channel(interaction.channel_id, room_key)
        await interaction.response.send_message(
            embed=_hints_embed("Open hints", rows)
        )

    # ----- /myhints -------------------------------------------------------

    @app_commands.command(
        name="myhints",
        description="List open hints for slots linked to you (ephemeral).",
    )
    async def myhints(self, interaction: discord.Interaction) -> None:
        manager = self.bot.session_manager
        room_key = manager.room_key_for_channel(interaction.channel_id)
        if room_key is None:
            await interaction.response.send_message(
                "No active session in this channel.", ephemeral=True
            )
            return
        links = await manager.slot_links.list_by_guild(interaction.guild_id)
        my_slots = sorted({
            link.slot_name
            for link in links
            if link.discord_user_id == interaction.user.id
        })
        if not my_slots:
            await interaction.response.send_message(
                "You have no linked slots in this guild. Use `/link` first.",
                ephemeral=True,
            )
            return
        rows = await manager.hints.open_for_slots(
            interaction.channel_id, room_key, my_slots
        )
        await interaction.response.send_message(
            embed=_hints_embed("Your open hints", rows),
            ephemeral=True,
        )


def _hints_embed(title: str, rows) -> discord.Embed:
    if not rows:
        return discord.Embed(
            title=title,
            description="No open hints.",
            color=discord.Color.light_grey(),
        )

    # Group by receiver_slot, truncate to fit Discord embed limits.
    from collections import defaultdict
    grouped: dict[str, list] = defaultdict(list)
    for row in rows:
        grouped[row.receiver_slot].append(row)

    lines: list[str] = []
    truncated = 0
    char_budget = 3500  # leave headroom under the 4096 description limit
    for receiver, items in sorted(grouped.items()):
        header = f"**{receiver}**"
        candidate = [header]
        for hint in items:
            candidate.append(
                f"• {hint.item_name} — {hint.sender_slot}'s {hint.game} "
                f"({hint.location_name})"
            )
        chunk = "\n".join(candidate)
        if sum(len(line) + 1 for line in lines) + len(chunk) + 1 > char_budget:
            truncated += len(items)
            continue
        lines.extend(candidate)

    if truncated:
        lines.append(f"_+{truncated} more not shown_")

    embed = discord.Embed(
        title=title,
        description="\n".join(lines),
        color=discord.Color.orange(),
    )
    return embed
