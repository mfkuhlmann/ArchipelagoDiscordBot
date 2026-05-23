
import pytest
import websockets

from archibot.archipelago.client import ArchipelagoClient
from archibot.archipelago.protocol import ArchipelagoConnectionRefused
from archibot.events import HintEvent, MilestoneEvent, UnlockEvent
from tests.fixtures.ap_frames import (
    collect,
    connected,
    connection_refused,
    data_package,
    goal,
    hint,
    item_send,
    release,
    room_info,
)


def test_feed_drops_self_sends_and_server_sends():
    client = ArchipelagoClient("localhost", 38281, "Meow")
    client.feed(connected())
    client.feed(data_package())
    assert client.feed(item_send(receiving=1, player=1)) == []
    assert client.feed(item_send(receiving=2, player=0)) == []


def test_feed_emits_unlock_event():
    client = ArchipelagoClient("localhost", 38281, "Meow")
    client.feed(connected())
    client.feed(data_package())
    events = client.feed(item_send())
    assert len(events) == 1
    event = events[0]
    assert event.receiver_slot == "Bork"
    assert event.sender_slot == "Meow"
    assert event.item_name == "Missile"
    assert event.location_name == "Eastern Palace - Big Chest"
    assert event.game == "A Link to the Past"


def test_feed_raises_connection_refused():
    client = ArchipelagoClient("localhost", 38281, "Meow")
    with pytest.raises(ArchipelagoConnectionRefused):
        client.feed(connection_refused("InvalidSlot"))


@pytest.mark.asyncio
async def test_run_processes_frames():
    received = []

    async def on_event(event):
        received.append(event)

    async def handler(websocket):
        await websocket.send(room_info())
        connect_frame = await websocket.recv()
        assert "Connect" in connect_frame
        await websocket.send(connected())
        packet = await websocket.recv()
        assert "GetDataPackage" in packet
        await websocket.send(data_package())
        await websocket.send(item_send())
        await websocket.close()

    server = await websockets.serve(handler, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    try:
        client = ArchipelagoClient("127.0.0.1", port, "Meow", on_event=on_event)
        await client.run()
    finally:
        server.close()
        await server.wait_closed()

    assert len(received) == 1


@pytest.mark.asyncio
async def test_run_reports_room_seed():
    seeds = []

    async def on_room_info(seed_name):
        seeds.append(seed_name)

    async def handler(websocket):
        await websocket.send(room_info("Seeded Room"))
        await websocket.recv()
        await websocket.close()

    server = await websockets.serve(handler, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    try:
        client = ArchipelagoClient(
            "127.0.0.1",
            port,
            "Meow",
            on_room_info=on_room_info,
        )
        await client.run()
    finally:
        server.close()
        await server.wait_closed()

    assert seeds == ["Seeded Room"]


def _ready_client() -> ArchipelagoClient:
    client = ArchipelagoClient("localhost", 38281, "Meow")
    client.feed(connected())
    client.feed(data_package())
    return client


def test_feed_emits_hint_event_pending():
    client = _ready_client()
    events = client.feed(hint(receiving=2, player=1, found=False))
    assert len(events) == 1
    event = events[0]
    assert isinstance(event, HintEvent)
    assert event.receiver_slot == "Bork"
    assert event.sender_slot == "Meow"
    assert event.found is False


def test_feed_emits_hint_event_found():
    client = _ready_client()
    events = client.feed(hint(receiving=2, player=1, found=True))
    assert len(events) == 1
    event = events[0]
    assert isinstance(event, HintEvent)
    assert event.found is True


def test_feed_emits_goal_release_collect_milestones():
    client = _ready_client()
    for fixture, kind in [(goal, "goal"), (release, "release"), (collect, "collect")]:
        events = client.feed(fixture(player=1))
        assert len(events) == 1
        event = events[0]
        assert isinstance(event, MilestoneEvent)
        assert event.milestone == kind
        assert event.slot_name == "Meow"


def test_feed_returns_empty_for_unknown_print_json_type():
    client = _ready_client()
    import json
    raw = json.dumps([{"cmd": "PrintJSON", "type": "Chat", "text": "hi"}])
    assert client.feed(raw) == []


def test_feed_emits_unlock_event_subclass_check():
    """Sanity: tagged-union dispatch still produces an UnlockEvent for ItemSend."""
    client = _ready_client()
    events = client.feed(item_send())
    assert len(events) == 1
    assert isinstance(events[0], UnlockEvent)
