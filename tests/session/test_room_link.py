"""Waking rooms through their link, against a real local web and room server."""
import asyncio
import json

import pytest
import pytest_asyncio
import websockets
from aiohttp import web

from archibot.events import HintEvent
from archibot.persistence.sessions import SessionRecord
from archibot.session import tracker_session
from archibot.session.tracker_session import TrackerSession, resolve_room_url


class FakeWebHost:
    """Hosts one room that is asleep until somebody opens its page."""

    def __init__(self) -> None:
        self.room_port = 0
        self.wakes_up = True
        self.connections = 0
        self._room: websockets.Server | None = None

    async def start(self) -> None:
        app = web.Application()
        app.router.add_get("/room/{room}", self._page)
        app.router.add_get("/api/room_status/{room}", self._status)
        self._runner = web.AppRunner(app)
        await self._runner.setup()
        site = web.TCPSite(self._runner, "127.0.0.1", 0)
        await site.start()
        web_port = self._runner.addresses[0][1]
        self.link = f"http://127.0.0.1:{web_port}/room/abc"

    async def stop(self) -> None:
        await self.sleep()
        await self._runner.cleanup()

    async def wake(self) -> None:
        if self._room is None:
            self._room = await websockets.serve(self._client, "127.0.0.1", self.room_port)
            self.room_port = self._room.sockets[0].getsockname()[1]

    async def sleep(self) -> None:
        if self._room is not None:
            self._room.close()
            await self._room.wait_closed()
            self._room = None

    async def _client(self, socket) -> None:
        self.connections += 1
        await socket.send(json.dumps([{"cmd": "RoomInfo", "seed_name": "seed"}]))
        await socket.wait_closed()

    async def _page(self, _request) -> web.Response:
        if self.wakes_up:
            await self.wake()
        return web.Response(text="room")

    async def _status(self, _request) -> web.Response:
        return web.json_response({"last_port": self.room_port})


@pytest_asyncio.fixture
async def webhost():
    host = FakeWebHost()
    await host.start()
    await host.wake()
    yield host
    await host.stop()


@pytest.fixture
def manager(cogs_setup, monkeypatch):
    monkeypatch.setattr(tracker_session, "_REACHABLE_ATTEMPTS", 2)
    monkeypatch.setattr(tracker_session, "_REACHABLE_RETRY_SECONDS", 0.01)
    bot, _, _ = cogs_setup
    return bot.session_manager


async def _track(manager, port: int, host: str = "127.0.0.1") -> None:
    await manager.track(channel_id=100, guild_id=10, host=host, port=port, slot_name="Meow")


async def _wait_for(condition) -> None:
    async with asyncio.timeout(10):
        while not condition():
            await asyncio.sleep(0.02)


async def test_room_link_with_web_port_resolves_to_bare_host(webhost):
    assert await resolve_room_url(webhost.link) == ("ws", "127.0.0.1", webhost.room_port)


async def test_tracker_wakes_room_that_fell_asleep(webhost):
    async def ignore(*_args) -> None:
        return None

    record = SessionRecord(100, 10, "", 0, "Meow", "embed", "now", room_url=webhost.link)
    session = TrackerSession(record, "", ignore, ignore)
    session.start()
    await _wait_for(lambda: webhost.connections == 1)
    await webhost.sleep()
    await _wait_for(lambda: webhost.connections == 2)
    await session.stop()


async def test_set_room_link_makes_host_port_session_wakeable(webhost, manager):
    await _track(manager, webhost.room_port)
    await webhost.sleep()

    assert await manager.set_room_link(100, webhost.link) == ("127.0.0.1", webhost.room_port)

    stored, _ = await manager.sessions.get(100)
    assert stored.room_url == webhost.link
    assert manager._sessions[100].record.room_url == webhost.link


async def test_set_room_link_rejects_link_to_another_port(webhost, manager):
    other_port = webhost.room_port + 1
    await _track(manager, other_port)
    running = manager._sessions[100]

    with pytest.raises(ValueError, match=f"{webhost.room_port}.*{other_port}"):
        await manager.set_room_link(100, webhost.link)

    stored, _ = await manager.sessions.get(100)
    assert stored.room_url is None
    assert manager._sessions[100] is running


async def test_set_room_link_keeps_session_when_room_is_unreachable(webhost, manager):
    await _track(manager, webhost.room_port)
    running = manager._sessions[100]
    webhost.wakes_up = False
    await webhost.sleep()

    with pytest.raises(ValueError, match="could not connect"):
        await manager.set_room_link(100, webhost.link)

    stored, _ = await manager.sessions.get(100)
    assert stored.room_url is None
    assert manager._sessions[100] is running


async def test_set_room_link_rejects_something_that_is_no_room_link(manager):
    await _track(manager, 38281)
    with pytest.raises(ValueError, match="Invalid room URL"):
        await manager.set_room_link(100, "https://archipelago.gg/tracker/abc")


async def test_set_room_link_requires_tracked_session(manager):
    with pytest.raises(ValueError, match="No session is tracked"):
        await manager.set_room_link(100, "https://archipelago.gg/room/abc")


async def test_hints_and_raspberries_follow_room_to_new_address(manager):
    await _track(manager, 38281, host="old.example")
    old_key = manager.room_key_for_channel(100)
    await manager.hints.add(100, old_key, HintEvent("Bork", "Meow", "Lamp", "House", "Game", 1, False))
    await manager.raspberry_counts.increment(old_key, "Meow")

    await manager._on_resolved(100, "new.example", 40000)

    new_key = manager.room_key_for_channel(100)
    assert new_key != old_key
    assert [hint.item_name for hint in await manager.hints.open_for_channel(100, new_key)] == ["Lamp"]
    assert await manager.hints.open_for_channel(100, old_key) == []
    assert (await manager.raspberry_summary(100))[0] == 1


async def test_moving_hints_keeps_a_hint_already_known_at_the_new_address(manager):
    hint = HintEvent("Bork", "Meow", "Lamp", "House", "Game", 1, False)
    await manager.hints.add(100, "old", hint)
    await manager.hints.add(100, "new", hint)

    await manager.hints.move_room(100, "old", "new")

    assert len(await manager.hints.open_for_channel(100, "new")) == 1
    assert await manager.hints.open_for_channel(100, "old") == []
