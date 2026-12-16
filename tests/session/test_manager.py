import asyncio
import contextlib
from unittest.mock import AsyncMock

import pytest

from archibot.events import HintEvent, MilestoneEvent, UnlockEvent
from archibot.persistence.channel_event_prefs import ChannelEventPrefs
from archibot.persistence.crypto import PasswordCrypto
from archibot.persistence.hints import Hints
from archibot.persistence.muted_slots import MutedSlots
from archibot.persistence.raspberry_counts import RaspberryCounts
from archibot.persistence.sessions import Sessions
from archibot.persistence.slot_links import SlotLinks
from archibot.session import manager as manager_module
from archibot.session.manager import SessionManager


class FakeTrackerSession:
    def __init__(
        self,
        record,
        password,
        on_event,
        on_failure,
        on_state_change,
        on_room_info,
        on_resolved=None,
    ):
        self.record = record
        self.password = password
        self.on_event = on_event
        self.on_failure = on_failure
        self.on_state_change = on_state_change
        self.on_room_info = on_room_info
        self.on_resolved = on_resolved
        self.state = "RUNNING"
        self.players = ["Meow", "Bork", "Zed"]

    def start(self):
        return asyncio.create_task(asyncio.sleep(0))

    async def stop(self):
        self.state = "DISCONNECTED"


@pytest.mark.asyncio
async def test_track_persists_and_creates_session(db):
    manager = SessionManager(
        slot_links=SlotLinks(db),
        sessions=Sessions(db, PasswordCrypto(None)),
        muted_slots=MutedSlots(db),
        raspberry_counts=RaspberryCounts(db),
        password_crypto=PasswordCrypto(None),
        post_message=AsyncMock(),
        post_failure=AsyncMock(),
        channel_event_prefs=ChannelEventPrefs(db),
        hints=Hints(db),
        session_factory=FakeTrackerSession,
    )
    await manager.track(
        channel_id=100,
        guild_id=10,
        host="localhost",
        port=38281,
        slot_name="Meow",
        message_style="embed",
    )
    assert manager.has_session(100)
    assert await manager.sessions.get(100) is not None
    await manager.close()


@pytest.mark.asyncio
async def test_consumer_coalesces_three_events(db):
    post_message = AsyncMock()
    manager = SessionManager(
        slot_links=SlotLinks(db),
        sessions=Sessions(db, PasswordCrypto(None)),
        muted_slots=MutedSlots(db),
        raspberry_counts=RaspberryCounts(db),
        password_crypto=PasswordCrypto(None),
        post_message=post_message,
        post_failure=AsyncMock(),
        channel_event_prefs=ChannelEventPrefs(db),
        hints=Hints(db),
        session_factory=FakeTrackerSession,
    )
    await manager.slot_links.upsert(10, "Bork", 123)
    await manager.track(
        channel_id=100,
        guild_id=10,
        host="localhost",
        port=38281,
        slot_name="Meow",
        message_style="embed",
    )
    event = UnlockEvent("Bork", "Meow", "Master Sword", "Eastern Palace", "A Link to the Past", 1)
    await manager._queue_event(100, event)
    await manager._queue_event(100, event)
    await manager._queue_event(100, event)
    await asyncio.sleep(2.2)
    assert post_message.await_count == 1
    sent_content = post_message.await_args.kwargs["content"]
    sent_embed = post_message.await_args.kwargs["embed"]
    assert "<@123>" in sent_content
    assert sent_embed.title == "3 unlocks"
    assert sent_embed.description.count("Master Sword") == 3
    await manager.close()


@pytest.mark.asyncio
async def test_consumer_sends_single_unlock_as_embed(db):
    post_message = AsyncMock()
    manager = SessionManager(
        slot_links=SlotLinks(db),
        sessions=Sessions(db, PasswordCrypto(None)),
        muted_slots=MutedSlots(db),
        raspberry_counts=RaspberryCounts(db),
        password_crypto=PasswordCrypto(None),
        post_message=post_message,
        post_failure=AsyncMock(),
        channel_event_prefs=ChannelEventPrefs(db),
        hints=Hints(db),
        session_factory=FakeTrackerSession,
    )
    await manager.slot_links.upsert(10, "Bork", 123)
    await manager.track(
        channel_id=100,
        guild_id=10,
        host="localhost",
        port=38281,
        slot_name="Meow",
        message_style="embed",
    )
    event = UnlockEvent("Bork", "Meow", "Master Sword", "Eastern Palace", "A Link to the Past", 1)
    await manager._queue_event(100, event)
    await asyncio.sleep(2.2)
    assert post_message.await_count == 1
    assert post_message.await_args.kwargs["content"] == "<@123>"
    assert post_message.await_args.kwargs["embed"].title == "🟣 Master Sword"
    await manager.close()


@pytest.mark.asyncio
async def test_restore_sessions_rehydrates_from_db(db):
    sessions = Sessions(db, PasswordCrypto(None))
    await sessions.upsert(
        channel_id=100,
        guild_id=10,
        host="localhost",
        port=38281,
        slot_name="Meow",
        message_style="embed",
        password="",
    )
    manager = SessionManager(
        slot_links=SlotLinks(db),
        sessions=sessions,
        muted_slots=MutedSlots(db),
        raspberry_counts=RaspberryCounts(db),
        password_crypto=PasswordCrypto(None),
        post_message=AsyncMock(),
        post_failure=AsyncMock(),
        channel_event_prefs=ChannelEventPrefs(db),
        hints=Hints(db),
        session_factory=FakeTrackerSession,
    )
    await manager.restore_sessions()
    assert manager.has_session(100)
    await manager.close()


@pytest.mark.asyncio
async def test_raspberry_counter_tracks_by_sender(db):
    manager = SessionManager(
        slot_links=SlotLinks(db),
        sessions=Sessions(db, PasswordCrypto(None)),
        muted_slots=MutedSlots(db),
        raspberry_counts=RaspberryCounts(db),
        password_crypto=PasswordCrypto(None),
        post_message=AsyncMock(),
        post_failure=AsyncMock(),
        channel_event_prefs=ChannelEventPrefs(db),
        hints=Hints(db),
        session_factory=FakeTrackerSession,
    )
    await manager.track(
        channel_id=100,
        guild_id=10,
        host="localhost",
        port=38281,
        slot_name="Meow",
        message_style="embed",
    )
    await manager._queue_event(100, UnlockEvent("Bork", "Meow", "Raspberry", "Loc 1", "Game", 0))
    await manager._queue_event(100, UnlockEvent("Zed", "Meow", "Raspberry", "Loc 2", "Game", 0))
    await manager._queue_event(100, UnlockEvent("Bork", "Bork", "Raspberry", "Loc 3", "Game", 0))
    await asyncio.sleep(2.2)
    total, counts = await manager.raspberry_summary(100)
    assert total == 3
    assert [(row.sender_slot, row.count) for row in counts] == [("Meow", 2), ("Bork", 1)]
    await manager.close()


@pytest.mark.asyncio
async def test_raspberry_counter_survives_untrack_for_same_room(db):
    manager = SessionManager(
        slot_links=SlotLinks(db),
        sessions=Sessions(db, PasswordCrypto(None)),
        muted_slots=MutedSlots(db),
        raspberry_counts=RaspberryCounts(db),
        password_crypto=PasswordCrypto(None),
        post_message=AsyncMock(),
        post_failure=AsyncMock(),
        channel_event_prefs=ChannelEventPrefs(db),
        hints=Hints(db),
        session_factory=FakeTrackerSession,
    )
    await manager.track(
        channel_id=100,
        guild_id=10,
        host="localhost",
        port=38281,
        slot_name="Meow",
        message_style="embed",
    )
    await manager._queue_event(100, UnlockEvent("Bork", "Meow", "Raspberry", "Loc 1", "Game", 0))
    await asyncio.sleep(2.2)
    await manager.untrack(100)
    await manager.track(
        channel_id=100,
        guild_id=10,
        host="localhost",
        port=38281,
        slot_name="Meow",
        message_style="embed",
    )
    total, counts = await manager.raspberry_summary(100)
    assert total == 1
    assert [(row.sender_slot, row.count) for row in counts] == [("Meow", 1)]
    await manager.close()


@pytest.mark.asyncio
async def test_raspberry_counter_uses_room_seed_when_known(db):
    manager = SessionManager(
        slot_links=SlotLinks(db),
        sessions=Sessions(db, PasswordCrypto(None)),
        muted_slots=MutedSlots(db),
        raspberry_counts=RaspberryCounts(db),
        password_crypto=PasswordCrypto(None),
        post_message=AsyncMock(),
        post_failure=AsyncMock(),
        channel_event_prefs=ChannelEventPrefs(db),
        hints=Hints(db),
        session_factory=FakeTrackerSession,
    )
    await manager.track(
        channel_id=100,
        guild_id=10,
        host="localhost",
        port=38281,
        slot_name="Meow",
        message_style="embed",
    )
    session = manager._sessions[100]
    await session.on_room_info("Seed A")
    await manager._queue_event(100, UnlockEvent("Bork", "Meow", "Raspberry", "Loc 1", "Game", 0))
    await asyncio.sleep(2.2)
    await manager.untrack(100)
    await manager.track(
        channel_id=100,
        guild_id=10,
        host="localhost",
        port=38281,
        slot_name="Meow",
        message_style="embed",
    )
    new_session = manager._sessions[100]
    await new_session.on_room_info("Seed B")
    total, counts = await manager.raspberry_summary(100)
    assert total == 0
    assert counts == []
    await manager.close()


@pytest.mark.asyncio
async def test_raspberry_counter_moves_host_port_count_to_seeded_room(db):
    manager = SessionManager(
        slot_links=SlotLinks(db),
        sessions=Sessions(db, PasswordCrypto(None)),
        muted_slots=MutedSlots(db),
        raspberry_counts=RaspberryCounts(db),
        password_crypto=PasswordCrypto(None),
        post_message=AsyncMock(),
        post_failure=AsyncMock(),
        channel_event_prefs=ChannelEventPrefs(db),
        hints=Hints(db),
        session_factory=FakeTrackerSession,
    )
    await manager.track(
        channel_id=100,
        guild_id=10,
        host="localhost",
        port=38281,
        slot_name="Meow",
        message_style="embed",
    )
    await manager._queue_event(100, UnlockEvent("Bork", "Meow", "Raspberry", "Loc 1", "Game", 0))
    await asyncio.sleep(2.2)
    session = manager._sessions[100]
    await session.on_room_info("Seed A")

    total, counts = await manager.raspberry_summary(100)
    assert total == 1
    assert [(row.sender_slot, row.count) for row in counts] == [("Meow", 1)]
    await manager.close()


@pytest.mark.asyncio
async def test_consumer_sends_single_unlock_as_plain_text_when_configured(db):
    post_message = AsyncMock()
    manager = SessionManager(
        slot_links=SlotLinks(db),
        sessions=Sessions(db, PasswordCrypto(None)),
        muted_slots=MutedSlots(db),
        raspberry_counts=RaspberryCounts(db),
        password_crypto=PasswordCrypto(None),
        post_message=post_message,
        post_failure=AsyncMock(),
        channel_event_prefs=ChannelEventPrefs(db),
        hints=Hints(db),
        session_factory=FakeTrackerSession,
    )
    await manager.slot_links.upsert(10, "Bork", 123)
    await manager.track(
        channel_id=100,
        guild_id=10,
        host="localhost",
        port=38281,
        slot_name="Meow",
        message_style="plain",
    )
    event = UnlockEvent("Bork", "Meow", "Master Sword", "Eastern Palace", "A Link to the Past", 1)
    await manager._queue_event(100, event)
    await asyncio.sleep(2.2)
    assert post_message.await_count == 1
    assert "<@123>" in post_message.await_args.kwargs["content"]
    assert post_message.await_args.kwargs.get("embed") is None
    await manager.close()


async def _make_manager(db, post_message=None, *, message_style="embed"):
    post_message = post_message or AsyncMock()
    manager = SessionManager(
        slot_links=SlotLinks(db),
        sessions=Sessions(db, PasswordCrypto(None)),
        muted_slots=MutedSlots(db),
        raspberry_counts=RaspberryCounts(db),
        password_crypto=PasswordCrypto(None),
        post_message=post_message,
        post_failure=AsyncMock(),
        channel_event_prefs=ChannelEventPrefs(db),
        hints=Hints(db),
        session_factory=FakeTrackerSession,
    )
    await manager.track(
        channel_id=100,
        guild_id=10,
        host="localhost",
        port=38281,
        slot_name="Meow",
        message_style=message_style,
    )
    return manager, post_message


@pytest.mark.asyncio
async def test_milestone_is_silent_by_default(db):
    manager, post_message = await _make_manager(db)
    event = MilestoneEvent("Meow", "A Link to the Past", "goal")
    await manager._queue_event(100, event)
    await asyncio.sleep(2.2)
    assert post_message.await_count == 0
    await manager.close()


@pytest.mark.asyncio
async def test_milestone_posts_when_enabled(db):
    manager, post_message = await _make_manager(db)
    await manager.channel_event_prefs.enable(100, "goal")
    event = MilestoneEvent("Meow", "A Link to the Past", "goal")
    await manager._queue_event(100, event)
    await asyncio.sleep(2.2)
    assert post_message.await_count == 1
    embed = post_message.await_args.kwargs["embed"]
    assert "Goal" in embed.title
    await manager.close()


@pytest.mark.asyncio
async def test_hint_persisted_even_when_disabled(db):
    manager, post_message = await _make_manager(db)
    event = HintEvent("Bork", "Meow", "Bow", "Hyrule", "Game", 1, False)
    await manager._queue_event(100, event)
    await asyncio.sleep(2.2)
    # Not posted (hint kind disabled by default).
    assert post_message.await_count == 0
    # Still persisted so /hints works.
    room_key = manager.room_key_for_channel(100)
    rows = await manager.hints.open_for_channel(100, room_key)
    assert len(rows) == 1
    await manager.close()


@pytest.mark.asyncio
async def test_unlock_resolves_matching_open_hint(db):
    manager, post_message = await _make_manager(db)
    room_key = manager.room_key_for_channel(100)
    hint = HintEvent("Bork", "Meow", "Bow", "Hyrule", "Game", 1, False)
    unlock = UnlockEvent("Bork", "Meow", "Bow", "Hyrule", "Game", 1)
    # Hint arrives in one batch, unlock in the next.
    await manager._queue_event(100, hint)
    await asyncio.sleep(2.2)
    assert len(await manager.hints.open_for_channel(100, room_key)) == 1
    await manager._queue_event(100, unlock)
    await asyncio.sleep(2.2)
    assert await manager.hints.open_for_channel(100, room_key) == []
    await manager.close()


@pytest.mark.asyncio
async def test_within_batch_hint_resolution(db):
    """Hint + fulfilling item in the same 2-second batch must still resolve."""
    manager, post_message = await _make_manager(db)
    room_key = manager.room_key_for_channel(100)
    hint = HintEvent("Bork", "Meow", "Bow", "Hyrule", "Game", 1, False)
    unlock = UnlockEvent("Bork", "Meow", "Bow", "Hyrule", "Game", 1)
    # Order intentionally reversed; the consumer must sort hints first.
    await manager._queue_event(100, unlock)
    await manager._queue_event(100, hint)
    await asyncio.sleep(2.2)
    assert await manager.hints.open_for_channel(100, room_key) == []
    await manager.close()


@pytest.mark.asyncio
async def test_mute_blocks_hint_and_milestone_for_slot(db):
    manager, post_message = await _make_manager(db)
    await manager.channel_event_prefs.enable(100, "hint")
    await manager.channel_event_prefs.enable(100, "goal")
    await manager.muted_slots.mute(100, "Bork")
    await manager.muted_slots.mute(100, "Meow")
    await manager._queue_event(
        100, HintEvent("Bork", "Meow", "Bow", "Hyrule", "Game", 1, False)
    )
    await manager._queue_event(
        100, MilestoneEvent("Meow", "Game", "goal")
    )
    await asyncio.sleep(2.2)
    assert post_message.await_count == 0
    await manager.close()


@pytest.mark.asyncio
async def test_batching_only_applies_to_unlocks(db):
    manager, post_message = await _make_manager(db)
    await manager.channel_event_prefs.enable(100, "goal")
    # 3 milestones in the same batch must each be its own message,
    # not coalesced like the unlock-batch path.
    for _ in range(3):
        await manager._queue_event(
            100, MilestoneEvent("Meow", "Game", "goal")
        )
    await asyncio.sleep(2.2)
    assert post_message.await_count == 3
    await manager.close()


# --- Regression: a goal's auto-release burst silenced the channel -----------

@pytest.fixture
def fast_batch(monkeypatch):
    monkeypatch.setattr(manager_module, "_BATCH_WINDOW_SECONDS", 0.05)


def _sword(i: int) -> UnlockEvent:
    return UnlockEvent(
        "Bork", "Meow", "Progressive Sword",
        f"Hyrule Castle - Zelda's Chest {i}", "A Link to the Past", 1,
    )


async def _kill_consumer(manager, channel_id: int) -> asyncio.Task:
    """Swap the live consumer for one that already died with an exception."""
    live = manager._consumers[channel_id]
    live.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await live

    async def crash() -> None:
        raise RuntimeError("400 Bad Request")

    dead = asyncio.create_task(crash())
    await asyncio.sleep(0)
    manager._consumers[channel_id] = dead
    return dead


@pytest.mark.asyncio
async def test_release_burst_is_split_into_embeds_within_discord_limit(db, fast_batch):
    manager, post_message = await _make_manager(db)
    for i in range(60):
        await manager._queue_event(100, _sword(i))
    await asyncio.sleep(0.3)
    embeds = [call.kwargs["embed"] for call in post_message.await_args_list]
    assert len(embeds) > 1
    assert all(len(embed.description) <= 4096 for embed in embeds)
    assert sum(embed.description.count("Progressive Sword") for embed in embeds) == 60
    await manager.close()


@pytest.mark.asyncio
async def test_consumer_keeps_running_after_post_failure(db, fast_batch):
    post_message = AsyncMock(side_effect=[RuntimeError("400 Bad Request"), None])
    manager, _ = await _make_manager(db, post_message)
    await manager._queue_event(100, UnlockEvent("Bork", "Meow", "Hookshot", "Well", "Game", 1))
    await asyncio.sleep(0.2)
    await manager._queue_event(100, UnlockEvent("Bork", "Meow", "Lamp", "House", "Game", 1))
    await asyncio.sleep(0.2)
    assert post_message.await_count == 2
    assert post_message.await_args.kwargs["embed"].title == "🟣 Lamp"
    await manager.close()


@pytest.mark.asyncio
async def test_reconnect_restarts_a_dead_consumer(db, fast_batch):
    manager, post_message = await _make_manager(db)
    dead = await _kill_consumer(manager, 100)
    await manager.reconnect(100)
    assert manager._consumers[100] is not dead
    await manager._queue_event(100, UnlockEvent("Bork", "Meow", "Lamp", "House", "Game", 1))
    await asyncio.sleep(0.2)
    assert post_message.await_count == 1
    await manager.close()


@pytest.mark.asyncio
async def test_close_tolerates_a_dead_consumer(db):
    manager, _ = await _make_manager(db)
    await _kill_consumer(manager, 100)
    await manager.close()
    assert manager._consumers == {}


@pytest.mark.asyncio
async def test_untrack_tolerates_a_dead_consumer(db):
    manager, _ = await _make_manager(db)
    await _kill_consumer(manager, 100)
    await manager.untrack(100)
    assert not manager.has_session(100)
    await manager.close()
