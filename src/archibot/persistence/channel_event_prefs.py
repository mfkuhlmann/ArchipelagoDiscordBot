"""Per-channel opt-in flags for non-item event categories.

Absence of a row is treated as disabled, so existing channels stay silent for
new event kinds (Goal, Release, Collect, Hint) until a moderator opts in.
"""
from __future__ import annotations

from archibot.events import EventKind
from archibot.persistence.db import Database

OPTIONAL_EVENT_KINDS: tuple[EventKind, ...] = ("goal", "release", "collect", "hint")


class ChannelEventPrefs:
    def __init__(self, db: Database) -> None:
        self.db = db

    async def is_enabled(self, channel_id: int, event_kind: str) -> bool:
        row = await self.db.fetchone(
            """
            SELECT enabled FROM channel_event_prefs
            WHERE channel_id = ? AND event_kind = ?
            """,
            (channel_id, event_kind),
        )
        if row is None:
            return False
        return bool(row["enabled"])

    async def enable(self, channel_id: int, event_kind: str) -> None:
        await self._upsert(channel_id, event_kind, enabled=True)

    async def disable(self, channel_id: int, event_kind: str) -> None:
        await self._upsert(channel_id, event_kind, enabled=False)

    async def _upsert(self, channel_id: int, event_kind: str, *, enabled: bool) -> None:
        await self.db.execute(
            """
            INSERT INTO channel_event_prefs (channel_id, event_kind, enabled)
            VALUES (?, ?, ?)
            ON CONFLICT(channel_id, event_kind) DO UPDATE
            SET enabled = excluded.enabled
            """,
            (channel_id, event_kind, 1 if enabled else 0),
        )

    async def list_for_channel(self, channel_id: int) -> dict[str, bool]:
        rows = await self.db.fetchall(
            """
            SELECT event_kind, enabled FROM channel_event_prefs
            WHERE channel_id = ?
            """,
            (channel_id,),
        )
        return {str(row["event_kind"]): bool(row["enabled"]) for row in rows}
