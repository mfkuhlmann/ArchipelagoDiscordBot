import discord

from archibot.events import HintEvent, MilestoneEvent, UnlockEvent
from archibot.session.formatter import (
    color_for_flags,
    format_hint,
    format_milestone,
    format_unlock,
    format_unlocks_batches,
    hint_embed,
    milestone_embed,
    unlock_embed,
)


def make_event(receiver: str = "Bork") -> UnlockEvent:
    return UnlockEvent(
        receiver_slot=receiver,
        sender_slot="Meow",
        item_name="Master Sword",
        location_name="Eastern Palace - Big Chest",
        game="A Link to the Past",
        flags=1,
    )


def test_format_unlock_uses_mention_when_available():
    text = format_unlock(make_event(), [123])
    assert "<@123>" in text
    assert "**Master Sword**" in text


def test_unlock_embed_uses_color_and_location():
    embed = unlock_embed(make_event(), [123])
    assert embed.title == "🟣 Master Sword"
    assert embed.description == "Bork got an item from Meow's A Link to the Past"
    assert embed.fields[0].value == "Eastern Palace - Big Chest"
    assert embed.color == discord.Color.purple()


def test_format_unlock_batch_hoists_mentions_into_content_and_embed():
    [(content, embed)] = format_unlocks_batches(
        [(make_event("Bork"), [123]), (make_event("Zed"), [456])]
    )
    assert content == "<@123> <@456>"
    assert embed.title == "2 unlocks"
    assert "Bork" in embed.description
    assert "Zed" in embed.description


def _discord_len(text: str) -> int:
    # Discord counts UTF-16 code units; this is the strictest reading of its limit.
    return len(text.encode("utf-16-le")) // 2


def make_long_event(i: int) -> UnlockEvent:
    return UnlockEvent(
        receiver_slot="Bork",
        sender_slot="Meow",
        item_name="Progressive Sword",
        location_name=f"{'Hyrule Castle ' * 7}{i}",
        game="A Link to the Past",
        flags=1,
    )


def test_format_unlocks_batches_splits_large_batch_under_discord_limit():
    rows = [(make_long_event(i), []) for i in range(60)]
    chunks = format_unlocks_batches(rows)
    assert len(chunks) > 1
    for index, (_, embed) in enumerate(chunks, start=1):
        assert _discord_len(embed.description) <= 4096
        assert embed.title == f"60 unlocks ({index}/{len(chunks)})"
    lines = [line for _, embed in chunks for line in embed.description.split("\n")]
    assert len(lines) == 60
    assert all(lines[i].endswith(f" {i})") for i in range(60))


def test_format_unlocks_batches_mentions_only_users_in_each_chunk():
    rows = [(make_long_event(i), [111]) for i in range(30)]
    rows += [(make_long_event(i), [222]) for i in range(30, 60)]
    chunks = format_unlocks_batches(rows)
    assert len(chunks) == 3
    assert chunks[0][0] == "<@111>"
    assert chunks[-1][0] == "<@222>"


def test_color_for_flags_uses_circle_mapping():
    assert color_for_flags(0b001) == discord.Color.purple()
    assert color_for_flags(0b010) == discord.Color.blue()
    assert color_for_flags(0b100) == discord.Color.red()


def test_format_milestone_uses_mention_and_verb():
    event = MilestoneEvent("Meow", "A Link to the Past", "goal")
    text = format_milestone(event, [123])
    assert "<@123>" in text
    assert "completed their goal" in text


def test_milestone_embed_color_per_kind():
    assert (
        milestone_embed(MilestoneEvent("Meow", "Game", "goal")).color
        == discord.Color.gold()
    )
    assert (
        milestone_embed(MilestoneEvent("Meow", "Game", "release")).color
        == discord.Color.green()
    )
    assert (
        milestone_embed(MilestoneEvent("Meow", "Game", "collect")).color
        == discord.Color.blue()
    )


def test_format_hint_distinguishes_pending_and_found():
    pending = HintEvent("Bork", "Meow", "Bow", "Hyrule", "Game", 1, False)
    found = HintEvent("Bork", "Meow", "Bow", "Hyrule", "Game", 1, True)
    assert "💡 Hint:" in format_hint(pending, [])
    assert "🟢 Hint found" in format_hint(found, [])


def test_hint_embed_color_changes_when_found():
    pending = HintEvent("Bork", "Meow", "Bow", "Hyrule", "Game", 1, False)
    found = HintEvent("Bork", "Meow", "Bow", "Hyrule", "Game", 1, True)
    assert hint_embed(pending).color == discord.Color.orange()
    assert hint_embed(found).color == discord.Color.green()
