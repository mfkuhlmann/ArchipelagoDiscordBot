"""Session manager and message coalescing."""
from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import replace

from archibot.events import (
    APDomainEvent,
    EventKind,
    HintEvent,
    MilestoneEvent,
    UnlockEvent,
)
from archibot.persistence.channel_event_prefs import ChannelEventPrefs
from archibot.persistence.crypto import PasswordCrypto
from archibot.persistence.hints import Hints
from archibot.persistence.muted_slots import MutedSlots
from archibot.persistence.raspberry_counts import RaspberryCount, RaspberryCounts
from archibot.persistence.sessions import SessionRecord, Sessions
from archibot.persistence.slot_links import SlotLinks
from archibot.session import tracker_session
from archibot.session.formatter import (
    format_hint,
    format_milestone,
    format_unlock,
    format_unlocks_batches,
    hint_embed,
    mention_for_user,
    milestone_embed,
    unlock_embed,
)
from archibot.session.tracker_session import TrackerSession

log = logging.getLogger(__name__)

MessagePoster = Callable[..., Awaitable[None]]
FailurePoster = Callable[[int, SessionRecord, Exception, int], Awaitable[None]]

_HINT_PURGE_INTERVAL_SECONDS = 3600  # at most once per hour per channel
_HINT_RETENTION_DAYS = 14
_BATCH_WINDOW_SECONDS = 2
_BATCH_EMBED_THRESHOLD = 3


class SessionManager:
    """Coordinates tracker sessions and channel output."""

    def __init__(
        self,
        slot_links: SlotLinks,
        sessions: Sessions,
        muted_slots: MutedSlots,
        raspberry_counts: RaspberryCounts,
        password_crypto: PasswordCrypto,
        post_message: MessagePoster,
        post_failure: FailurePoster,
        channel_event_prefs: ChannelEventPrefs,
        hints: Hints,
        session_factory: Callable[..., TrackerSession] = TrackerSession,
    ) -> None:
        self.slot_links = slot_links
        self.sessions = sessions
        self.muted_slots = muted_slots
        self.raspberry_counts = raspberry_counts
        self.password_crypto = password_crypto
        self.post_message = post_message
        self.post_failure = post_failure
        self.channel_event_prefs = channel_event_prefs
        self.hints = hints
        self.session_factory = session_factory
        self._sessions: dict[int, TrackerSession] = {}
        self._queues: dict[int, asyncio.Queue[APDomainEvent]] = {}
        self._consumers: dict[int, asyncio.Task[None]] = {}
        self._session_records: dict[int, SessionRecord] = {}
        self._last_hint_purge_at: dict[int, float] = {}

    async def restore_sessions(self) -> None:
        for record, password in await self.sessions.list_all():
            await self._start_session(record, password)

    async def close(self) -> None:
        for task in list(self._consumers.values()):
            await self._stop_consumer(task)
        self._consumers.clear()
        for session in list(self._sessions.values()):
            await session.stop()
        self._sessions.clear()

    def has_session(self, channel_id: int) -> bool:
        return channel_id in self._sessions

    def state_for_channel(self, channel_id: int) -> str:
        session = self._sessions.get(channel_id)
        return "DISCONNECTED" if session is None else session.state

    def players_for_channel(self, channel_id: int) -> list[str]:
        session = self._sessions.get(channel_id)
        return [] if session is None else session.players

    def room_key_for_channel(self, channel_id: int) -> str | None:
        record = self._session_records.get(channel_id)
        if record is None:
            return None
        return self._room_key(record)

    async def raspberry_summary(self, channel_id: int) -> tuple[int, list[RaspberryCount]]:
        record = self._session_records.get(channel_id)
        if record is None:
            return 0, []
        return await self.raspberry_counts.summary_for_room(self._room_key(record))

    async def track(
        self,
        *,
        channel_id: int,
        guild_id: int,
        host: str | None = None,
        port: int | None = None,
        slot_name: str,
        message_style: str = "embed",
        password: str = "",
        room_url: str | None = None,
    ) -> None:
        if channel_id in self._sessions:
            raise ValueError("This channel is already tracking a session")

        if room_url:
            _scheme, host, port = await self._resolve_room_url(room_url)
        elif not host or port is None:
            raise ValueError("Must provide either 'url' or both 'host' and 'port'")

        record = await self.sessions.upsert(
            channel_id=channel_id,
            guild_id=guild_id,
            host=host,
            port=port,
            slot_name=slot_name,
            message_style=message_style,
            password=password,
            room_url=room_url,
        )
        await self._start_session(record, password)

    async def untrack(self, channel_id: int) -> None:
        session = self._sessions.pop(channel_id, None)
        if session is not None:
            await session.stop()
        consumer = self._consumers.pop(channel_id, None)
        if consumer is not None:
            await self._stop_consumer(consumer)
        self._queues.pop(channel_id, None)
        self._session_records.pop(channel_id, None)
        self._last_hint_purge_at.pop(channel_id, None)
        await self.sessions.delete(channel_id)

    async def reconnect(self, channel_id: int) -> None:
        res = await self.sessions.get(channel_id)
        if res is None:
            raise ValueError("No session is tracked in this channel")
        record, password = res

        session = self._sessions.pop(channel_id, None)
        if session is not None:
            await session.stop()

        await self._start_session(record, password)

    async def set_room_link(self, channel_id: int, room_url: str) -> tuple[str, int]:
        """Attach a room link to a tracked channel so the bot can wake the room.

        Nothing changes unless the link leads to the tracked room and the room
        answers at the address the link resolves to.
        """
        res = await self.sessions.get(channel_id)
        if res is None:
            raise ValueError("No session is tracked in this channel")
        record, _password = res

        scheme, host, port = await self._resolve_room_url(room_url)
        if port != record.port:
            raise ValueError(
                f"That link leads to a room on port {port}, but this channel tracks port "
                f"{record.port}. If the room moved, use `/untrack` and then `/track url:`."
            )
        try:
            await tracker_session.wait_until_reachable(scheme, host, port)
        except ConnectionError as exc:
            raise ValueError(
                f"The link is valid, but I could not connect to the room: {exc}. "
                "Nothing was changed. If the room was asleep, try again in a minute."
            ) from exc

        await self.sessions.update_room_url(channel_id, room_url)
        await self.reconnect(channel_id)
        return host, port

    @staticmethod
    async def _resolve_room_url(room_url: str) -> tuple[str, str, int]:
        try:
            return await tracker_session.resolve_room_url(room_url)
        except Exception as exc:
            raise ValueError(f"Could not resolve room URL: {exc}") from exc

    async def _start_session(self, record: SessionRecord, password: str) -> None:
        queue = self._queues.setdefault(record.channel_id, asyncio.Queue())
        self._session_records[record.channel_id] = record
        consumer = self._consumers.get(record.channel_id)
        if consumer is None or consumer.done():
            self._consumers[record.channel_id] = asyncio.create_task(
                self._consume_channel(record.channel_id, record.guild_id, queue)
            )
        session = self.session_factory(
            record=record,
            password=password,
            on_event=lambda event: self._queue_event(record.channel_id, event),
            on_failure=lambda exc, attempts: self.post_failure(
                record.channel_id, record, exc, attempts
            ),
            on_state_change=lambda _state: asyncio.sleep(0),
            on_room_info=lambda room_seed_name: self._set_room_seed_name(
                record.channel_id,
                room_seed_name,
            ),
            on_resolved=lambda host, port: self._on_resolved(
                record.channel_id,
                host,
                port,
            ),
        )
        self._sessions[record.channel_id] = session
        session.start()

    @staticmethod
    async def _stop_consumer(task: asyncio.Task[None]) -> None:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        except Exception:
            log.exception("Channel consumer had already failed")

    async def _on_resolved(self, channel_id: int, host: str, port: int) -> None:
        record = self._session_records.get(channel_id)
        if record is not None:
            updated_record = replace(record, host=host, port=port)
            # Both are stored per address, so take them along when it changes.
            old_key, new_key = self._room_key(record), self._room_key(updated_record)
            await self.raspberry_counts.merge_room(old_key, new_key)
            await self.hints.move_room(channel_id, old_key, new_key)
            self._session_records[channel_id] = updated_record
        await self.sessions.update_resolved_port(channel_id, host, port)

    async def _set_room_seed_name(self, channel_id: int, room_seed_name: str) -> None:
        record = self._session_records.get(channel_id)
        if record is not None:
            updated_record = replace(record, room_seed_name=room_seed_name)
            await self.raspberry_counts.merge_room(
                self._room_key(record),
                self._room_key(updated_record),
            )
            self._session_records[channel_id] = updated_record
        await self.sessions.update_room_seed_name(channel_id, room_seed_name)

    def _room_key(self, record: SessionRecord) -> str:
        return self.raspberry_counts.room_key(record.host, record.port, record.room_seed_name)

    async def _queue_event(self, channel_id: int, event: APDomainEvent) -> None:
        await self._queues[channel_id].put(event)

    @staticmethod
    def _event_kind(event: APDomainEvent) -> EventKind:
        if isinstance(event, UnlockEvent):
            return "item"
        if isinstance(event, HintEvent):
            return "hint"
        return event.milestone

    @staticmethod
    def _affected_slot(event: APDomainEvent) -> str:
        if isinstance(event, MilestoneEvent):
            return event.slot_name
        return event.receiver_slot

    @staticmethod
    def _sort_hints_first(batch: list[APDomainEvent]) -> list[APDomainEvent]:
        # Stable sort: hints first, then everything else in original order.
        return sorted(batch, key=lambda e: 0 if isinstance(e, HintEvent) else 1)

    async def _consume_channel(
        self,
        channel_id: int,
        guild_id: int,
        queue: asyncio.Queue[APDomainEvent],
    ) -> None:
        while True:
            first = await queue.get()
            batch: list[APDomainEvent] = [first]
            while True:
                try:
                    next_event = await asyncio.wait_for(
                        queue.get(), timeout=_BATCH_WINDOW_SECONDS
                    )
                except TimeoutError:
                    break
                batch.append(next_event)

            try:
                await self._process_batch(channel_id, guild_id, batch)
                await self._maybe_purge_hints(channel_id)
            except Exception:
                # A failed post (Discord 4xx/5xx, missing permissions, ...) must
                # not end this loop: nothing else drains the channel's queue.
                log.exception(
                    "Dropped %d event(s) for channel %s", len(batch), channel_id
                )

    async def _process_batch(
        self,
        channel_id: int,
        guild_id: int,
        batch: list[APDomainEvent],
    ) -> None:
        record = self._session_records.get(channel_id)
        if record is None:
            return

        ordered = self._sort_hints_first(batch)
        rendered_unlocks: list[tuple[UnlockEvent, list[int]]] = []
        rendered_others: list[tuple[APDomainEvent, list[int]]] = []

        for event in ordered:
            rendering = await self._process_event(
                channel_id=channel_id,
                guild_id=guild_id,
                record=record,
                event=event,
            )
            if rendering is None:
                continue
            user_ids = rendering
            if isinstance(event, UnlockEvent):
                rendered_unlocks.append((event, user_ids))
            else:
                rendered_others.append((event, user_ids))

        await self._post_rendered(
            channel_id=channel_id,
            record=record,
            unlocks=rendered_unlocks,
            others=rendered_others,
        )

    async def _process_event(
        self,
        *,
        channel_id: int,
        guild_id: int,
        record: SessionRecord,
        event: APDomainEvent,
    ) -> list[int] | None:
        """Run side effects for ``event`` and return the link mentions to
        render with, or ``None`` if the event should be silenced."""
        kind = self._event_kind(event)
        affected_slot = self._affected_slot(event)
        room_key = self._room_key(record)

        # Hint persistence happens regardless of opt-in/mute so /hints is
        # always meaningful for the channel.
        if isinstance(event, HintEvent):
            if event.found:
                await self.hints.mark_resolved(
                    channel_id,
                    room_key,
                    event.receiver_slot,
                    event.sender_slot,
                    event.item_name,
                    event.location_name,
                )
            else:
                await self.hints.add(channel_id, room_key, event)

        if isinstance(event, UnlockEvent):
            if event.item_name.casefold() == "raspberry":
                await self.raspberry_counts.increment(room_key, event.sender_slot)
            # Opportunistically resolve any matching open hint.
            await self.hints.mark_resolved(
                channel_id,
                room_key,
                event.receiver_slot,
                event.sender_slot,
                event.item_name,
                event.location_name,
            )

        # Opt-in gate for non-item events.
        if kind != "item":
            if not await self.channel_event_prefs.is_enabled(channel_id, kind):
                return None

        # Mute gate applies to all event kinds for the affected slot.
        if await self.muted_slots.is_muted(channel_id, affected_slot):
            return None

        return await self.slot_links.get(guild_id, affected_slot)

    async def _post_rendered(
        self,
        *,
        channel_id: int,
        record: SessionRecord,
        unlocks: list[tuple[UnlockEvent, list[int]]],
        others: list[tuple[APDomainEvent, list[int]]],
    ) -> None:
        if unlocks:
            await self._post_unlocks(channel_id, record, unlocks)
        for event, user_ids in others:
            await self._post_other(channel_id, record, event, user_ids)

    async def _post_unlocks(
        self,
        channel_id: int,
        record: SessionRecord,
        rendered: list[tuple[UnlockEvent, list[int]]],
    ) -> None:
        if (
            len(rendered) >= _BATCH_EMBED_THRESHOLD
            and record.message_style == "embed"
        ):
            for content, embed in format_unlocks_batches(rendered):
                await self.post_message(channel_id=channel_id, content=content, embed=embed)
            return
        for event, user_ids in rendered:
            if record.message_style == "plain":
                await self.post_message(
                    channel_id=channel_id,
                    content=format_unlock(event, user_ids),
                )
                continue
            mentions = [mention_for_user(uid) for uid in user_ids]
            content = " ".join(m for m in mentions if m) or None
            await self.post_message(
                channel_id=channel_id,
                content=content,
                embed=unlock_embed(event, user_ids),
            )

    async def _post_other(
        self,
        channel_id: int,
        record: SessionRecord,
        event: APDomainEvent,
        user_ids: list[int],
    ) -> None:
        if isinstance(event, MilestoneEvent):
            if record.message_style == "plain":
                await self.post_message(
                    channel_id=channel_id,
                    content=format_milestone(event, user_ids),
                )
                return
            mentions = [mention_for_user(uid) for uid in user_ids]
            content = " ".join(m for m in mentions if m) or None
            await self.post_message(
                channel_id=channel_id,
                content=content,
                embed=milestone_embed(event, user_ids),
            )
            return
        if isinstance(event, HintEvent):
            if record.message_style == "plain":
                await self.post_message(
                    channel_id=channel_id,
                    content=format_hint(event, user_ids),
                )
                return
            mentions = [mention_for_user(uid) for uid in user_ids]
            content = " ".join(m for m in mentions if m) or None
            await self.post_message(
                channel_id=channel_id,
                content=content,
                embed=hint_embed(event, user_ids),
            )

    async def _maybe_purge_hints(self, channel_id: int) -> None:
        now = time.monotonic()
        last = self._last_hint_purge_at.get(channel_id, 0.0)
        if now - last < _HINT_PURGE_INTERVAL_SECONDS:
            return
        self._last_hint_purge_at[channel_id] = now
        await self.hints.purge_resolved(_HINT_RETENTION_DAYS)
