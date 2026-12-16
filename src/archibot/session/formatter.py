"""Unlock message formatting helpers."""
from __future__ import annotations

from collections.abc import Iterable

import discord

from archibot.archipelago.protocol import emoji_for_flags
from archibot.events import HintEvent, MilestoneEvent, MilestoneKind, UnlockEvent

EMBED_DESCRIPTION_LIMIT = 4096  # Discord rejects longer descriptions with HTTP 400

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


def _discord_len(text: str) -> int:
    # Discord measures length in UTF-16 code units at most, so counting them keeps
    # emoji-prefixed lines safely under the limit.
    return len(text.encode("utf-16-le")) // 2


def format_unlocks_batches(
    entries: Iterable[tuple[UnlockEvent, list[int]]],
) -> list[tuple[str | None, discord.Embed]]:
    """Render coalesced unlocks as one or more embeds within Discord's limits.

    A goal's auto-release/collect can deliver hundreds of items at once, far more
    than fit in one embed description, so the rows are split across messages.
    Each message mentions only the users whose items it lists.
    """
    rows = list(entries)
    chunks: list[list[tuple[str, UnlockEvent, list[int]]]] = []
    chunk_len = 0
    for event, user_ids in rows:
        line = format_unlock(event, [])
        line_len = _discord_len(line)
        if chunks and chunk_len + 1 + line_len <= EMBED_DESCRIPTION_LIMIT:
            chunks[-1].append((line, event, user_ids))
            chunk_len += 1 + line_len
        else:
            chunks.append([(line, event, user_ids)])
            chunk_len = line_len

    rendered: list[tuple[str | None, discord.Embed]] = []
    for part, chunk in enumerate(chunks, start=1):
        mentions = sorted({
            mention
            for _, _, user_ids in chunk
            for uid in user_ids
            if (mention := mention_for_user(uid))
        })
        title = f"{len(rows)} unlocks"
        if len(chunks) > 1:
            title += f" ({part}/{len(chunks)})"
        embed = discord.Embed(
            title=title,
            description="\n".join(line for line, _, _ in chunk),
            color=color_for_flags(max(event.flags for _, event, _ in chunk)),
        )
        rendered.append((" ".join(mentions) if mentions else None, embed))
    return rendered
