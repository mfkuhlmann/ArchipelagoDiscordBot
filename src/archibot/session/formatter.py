"""Unlock message formatting helpers."""
from __future__ import annotations

from collections.abc import Iterable

import discord

from archibot.archipelago.protocol import emoji_for_flags
from archibot.events import HintEvent, MilestoneEvent, MilestoneKind, UnlockEvent

_MILESTONE_COLORS: dict[MilestoneKind, discord.Color] = {
    "goal": discord.Color.gold(),
    "release": discord.Color.green(),
    "collect": discord.Color.blue(),
}

_MILESTONE_VERBS: dict[MilestoneKind, str] = {
    "goal": "has completed their goal",
    "release": "released their remaining items",
    "collect": "collected their remaining items",
}


def mention_for_user(discord_user_id: int | None) -> str | None:
    if discord_user_id is None:
        return None
    return f"<@{discord_user_id}>"


def color_for_flags(flags: int) -> discord.Color:
    emoji = emoji_for_flags(flags)
    if emoji == "🔴":
        return discord.Color.red()
    if emoji == "🟣":
        return discord.Color.purple()
    if emoji == "🔵":
        return discord.Color.blue()
    return discord.Color.light_grey()


def format_unlock(event: UnlockEvent, discord_user_ids: Iterable[int]) -> str:
    mentions = [mention_for_user(uid) for uid in discord_user_ids]
    receiver = " ".join(m for m in mentions if m) or event.receiver_slot
    return (
        f"{emoji_for_flags(event.flags)} {receiver} got **{event.item_name}** from "
        f"{event.sender_slot}'s {event.game} ({event.location_name})"
    )


def unlock_embed(event: UnlockEvent, discord_user_ids: Iterable[int] | None = None) -> discord.Embed:
    embed = discord.Embed(
        title=f"{emoji_for_flags(event.flags)} {event.item_name}",
        description=f"{event.receiver_slot} got an item from {event.sender_slot}'s {event.game}",
        color=color_for_flags(event.flags),
    )
    embed.add_field(name="Location", value=event.location_name, inline=False)
    return embed


def format_milestone(event: MilestoneEvent, discord_user_ids: Iterable[int]) -> str:
    mentions = [mention_for_user(uid) for uid in discord_user_ids]
    subject = " ".join(m for m in mentions if m) or event.slot_name
    verb = _MILESTONE_VERBS[event.milestone]
    if event.text:
        return f"🏁 {subject} ({event.game}): {event.text}"
    return f"🏁 {subject} {verb} in {event.game}."


def milestone_embed(
    event: MilestoneEvent,
    discord_user_ids: Iterable[int] | None = None,
) -> discord.Embed:
    color = _MILESTONE_COLORS.get(event.milestone, discord.Color.light_grey())
    title = f"🏁 {event.milestone.title()}: {event.slot_name}"
    description = event.text or f"{event.slot_name} {_MILESTONE_VERBS[event.milestone]}."
    embed = discord.Embed(title=title, description=description, color=color)
    embed.add_field(name="Game", value=event.game, inline=False)
    return embed


def format_hint(event: HintEvent, discord_user_ids: Iterable[int]) -> str:
    mentions = [mention_for_user(uid) for uid in discord_user_ids]
    receiver = " ".join(m for m in mentions if m) or event.receiver_slot
    prefix = "🟢 Hint found" if event.found else "💡 Hint"
    return (
        f"{prefix}: {receiver} → **{event.item_name}** at "
        f"{event.sender_slot}'s {event.game} ({event.location_name})"
    )


def hint_embed(
    event: HintEvent,
    discord_user_ids: Iterable[int] | None = None,
) -> discord.Embed:
    title_prefix = "🟢 Hint found" if event.found else "💡 Hint"
    embed = discord.Embed(
        title=f"{title_prefix}: {event.item_name}",
        description=(
            f"{event.receiver_slot} ← {event.sender_slot}'s {event.game}"
        ),
        color=discord.Color.green() if event.found else discord.Color.orange(),
    )
    embed.add_field(name="Location", value=event.location_name, inline=False)
    return embed


def format_unlocks_batch(
    entries: Iterable[tuple[UnlockEvent, list[int]]],
) -> tuple[str | None, discord.Embed]:
    rows = list(entries)
    mentions = sorted({
        mention
        for _, user_ids in rows
        for uid in user_ids
        if (mention := mention_for_user(uid))
    })
    lines = [format_unlock(event, []) for event, _ in rows]
    max_flags = max((event.flags for event, _ in rows), default=0)
    embed = discord.Embed(
        title=f"{len(rows)} unlocks",
        description="\n".join(lines),
        color=color_for_flags(max_flags),
    )
    content = " ".join(mentions) if mentions else None
    return content, embed
