"""Session lifecycle and retry handling."""
from __future__ import annotations

import asyncio
import logging
import re
import socket
import time
from collections.abc import Awaitable, Callable
from dataclasses import replace
from urllib.parse import urlparse

import aiohttp
import websockets

from archibot.archipelago.client import ArchipelagoClient
from archibot.archipelago.protocol import ArchipelagoConnectionRefused
from archibot.events import UnlockEvent
from archibot.persistence.sessions import SessionRecord

BACKOFF_SCHEDULE = [1, 2, 4, 8, 16, 32, 60]
NON_RETRYABLE_ERRORS = {"InvalidSlot", "InvalidGame", "InvalidPassword"}

log = logging.getLogger(__name__)
UnlockHandler = Callable[[UnlockEvent], Awaitable[None]]
FailureHandler = Callable[[Exception, int], Awaitable[None]]
StateHandler = Callable[[str], Awaitable[None]]
RoomInfoHandler = Callable[[str], Awaitable[None]]
ResolvedHandler = Callable[[str, int], Awaitable[None]]


def parse_room_url(url: str) -> tuple[str, str, str] | None:
    """Parse WebHost room URL.

    Returns:
        tuple (scheme, host, room_id) or None if invalid.
        where:
            scheme: 'ws' or 'wss' corresponding to 'http' or 'https'
            host: host (including port if any, e.g. 'archipelago.gg' or 'localhost:5000')
            room_id: UUID string of the room
    """
    try:
        parsed = urlparse(url)
        if not parsed.scheme or not parsed.netloc:
            return None

        # Match room ID pattern in path (e.g. standard UUIDs or custom base64/base62 keys)
        match = re.search(r"/room/([a-zA-Z0-9_-]+)", parsed.path)
        if not match:
            return None

        room_id = match.group(1)
        scheme = "wss" if parsed.scheme == "https" else "ws"
        return scheme, parsed.netloc, room_id
    except Exception:
        return None


class TrackerSession:
    """Owns one AP WebSocket session with persistent transient retries."""

    def __init__(
        self,
        record: SessionRecord,
        password: str,
        on_unlock: UnlockHandler,
        on_failure: FailureHandler,
        on_state_change: StateHandler | None = None,
        on_room_info: RoomInfoHandler | None = None,
        client_factory: Callable[..., ArchipelagoClient] = ArchipelagoClient,
        on_resolved: ResolvedHandler | None = None,
    ) -> None:
        self.record = record
        self.password = password
        self.on_unlock = on_unlock
        self.on_failure = on_failure
        self.on_state_change = on_state_change
        self.on_room_info = on_room_info
        self.client_factory = client_factory
        self.on_resolved = on_resolved
        self.state = "DISCONNECTED"
        self._task: asyncio.Task[None] | None = None
        self._stop_event = asyncio.Event()
        self._client: ArchipelagoClient | None = None

    def start(self) -> asyncio.Task[None]:
        if self._task is None:
            self._task = asyncio.create_task(self._run(), name=f"tracker-{self.record.channel_id}")
        return self._task

    async def stop(self) -> None:
        self._stop_event.set()
        if self._client is not None:
            await self._client.close()
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None
        await self._set_state("DISCONNECTED")

    @property
    def players(self) -> list[str]:
        if self._client is None:
            return []
        return self._client.players

    async def _set_state(self, state: str) -> None:
        self.state = state
        if self.on_state_change is not None:
            await self.on_state_change(state)

async def resolve_room_url(room_url: str) -> tuple[str, str, int]:
    """Wakes up the room and resolves its current scheme, host, and port."""
    parsed_info = parse_room_url(room_url)
    if not parsed_info:
        raise ValueError(f"Invalid room URL: {room_url}")

    scheme, host, room_uuid = parsed_info
    scheme_http = "https" if scheme == "wss" else "http"

    async with aiohttp.ClientSession() as session:
        # 1. Wake up the room
        try:
            async with session.get(room_url, timeout=5) as resp:
                await resp.read()
        except Exception as exc:
            log.warning(f"Wake up request to {room_url} failed: {exc}")

        # 2. Poll API status until we get a valid port
        status_url = f"{scheme_http}://{host}/api/room_status/{room_uuid}"
        for attempt in range(5):
            try:
                async with session.get(status_url, timeout=5) as resp:
                    if resp.status == 200:
                        data = await resp.json()
                        port = data.get("last_port")
                        if port is not None and port > 0:
                            return scheme, host, port
                        elif port == -1:
                            # Port -1 means WebHost failed to spin up.
                            # Send wake-up again
                            async with session.get(room_url, timeout=5) as r:
                                await r.read()
                    else:
                        log.warning(
                            f"Status API returned HTTP {resp.status} on attempt {attempt+1}"
                        )
            except Exception as exc:
                log.warning(f"Error fetching room status on attempt {attempt+1}: {exc}")
            await asyncio.sleep(1)

        raise RuntimeError("Failed to resolve active room port after waking it up")


class TrackerSession:
    """Owns one AP WebSocket session with persistent transient retries."""

    def __init__(
        self,
        record: SessionRecord,
        password: str,
        on_unlock: UnlockHandler,
        on_failure: FailureHandler,
        on_state_change: StateHandler | None = None,
        on_room_info: RoomInfoHandler | None = None,
        client_factory: Callable[..., ArchipelagoClient] = ArchipelagoClient,
        on_resolved: ResolvedHandler | None = None,
    ) -> None:
        self.record = record
        self.password = password
        self.on_unlock = on_unlock
        self.on_failure = on_failure
        self.on_state_change = on_state_change
        self.on_room_info = on_room_info
        self.client_factory = client_factory
        self.on_resolved = on_resolved
        self.state = "DISCONNECTED"
        self._task: asyncio.Task[None] | None = None
        self._stop_event = asyncio.Event()
        self._client: ArchipelagoClient | None = None

    def start(self) -> asyncio.Task[None]:
        if self._task is None:
            self._task = asyncio.create_task(self._run(), name=f"tracker-{self.record.channel_id}")
        return self._task

    async def stop(self) -> None:
        self._stop_event.set()
        if self._client is not None:
            await self._client.close()
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None
        await self._set_state("DISCONNECTED")

    @property
    def players(self) -> list[str]:
        if self._client is None:
            return []
        return self._client.players

    async def _set_state(self, state: str) -> None:
        self.state = state
        if self.on_state_change is not None:
            await self.on_state_change(state)

    async def _run(self) -> None:
        attempts = 0
        stable_since: float | None = None
        while not self._stop_event.is_set():
            next_state = "RECONNECTING" if attempts else "CONNECTING"
            await self._set_state(next_state)
            try:
                if self.record.room_url:
                    scheme, host, port = await resolve_room_url(self.record.room_url)
                    self.record = replace(self.record, host=host, port=port)
                    if self.on_resolved is not None:
                        await self.on_resolved(host, port)
                else:
                    scheme = "ws"
                    host = self.record.host
                    port = self.record.port

                self._client = self.client_factory(
                    host,
                    port,
                    self.record.slot_name,
                    on_unlock=self.on_unlock,
                    on_room_info=self.on_room_info,
                    scheme=scheme,
                )
                await self._set_state("RUNNING")
                stable_since = time.monotonic()
                await self._client.run(self.password)
                if self._stop_event.is_set():
                    break
                raise websockets.ConnectionClosed(None, None)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                if self._stop_event.is_set():
                    break
                now = time.monotonic()
                if stable_since is not None and now - stable_since >= 60:
                    attempts = 0
                stable_since = None
                if self._is_non_retryable(exc):
                    await self._set_state("DISCONNECTED")
                    await self.on_failure(exc, attempts if attempts else 1)
                    return
                delay = BACKOFF_SCHEDULE[min(attempts, len(BACKOFF_SCHEDULE) - 1)]
                attempts += 1
                await self._set_state("RECONNECTING")
                await asyncio.sleep(delay)
        await self._set_state("DISCONNECTED")

    def _is_non_retryable(self, exc: Exception) -> bool:
        if isinstance(exc, ArchipelagoConnectionRefused):
            return any(error in NON_RETRYABLE_ERRORS for error in exc.errors)
        return isinstance(exc, socket.gaierror)
