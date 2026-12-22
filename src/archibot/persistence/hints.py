"""Hint tasklist persistence.

Hints from Archipelago are stored per (channel_id, room_key) and reconciled
against subsequent ``ItemSend`` events or follow-up ``Hint`` frames with the
``found`` flag set.  Rows persist regardless of whether the channel currently
renders hint notifications, so ``/hints`` remains useful even when posting is
disabled.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from archibot.events import HintEvent
from archibot.persistence.db import Database


@dataclass(frozen=True, slots=True)
class Hint:
    channel_id: int
    room_key: str
    receiver_slot: str
    sender_slot: str
    item_name: str
    location_name: str
    game: str
    flags: int
    created_at: str
    resolved_at: str | None


class Hints:
    def __init__(self, db: Database) -> None:
        self.db = db

    async def add(self, channel_id: int, room_key: str, event: HintEvent) -> None:
        await self.db.execute(
            """
            INSERT OR IGNORE INTO hints (
                channel_id, room_key, receiver_slot, sender_slot,
                item_name, location_name, game, flags, created_at, resolved_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, NULL)
            """,
            (
                channel_id,
                room_key,
                event.receiver_slot,
                event.sender_slot,
                event.item_name,
                event.location_name,
                event.game,
                event.flags,
                datetime.now(UTC).isoformat(),
            ),
        )

    async def mark_resolved(
        self,
        channel_id: int,
        room_key: str,
        receiver_slot: str,
        sender_slot: str,
        item_name: str,
        location_name: str,
    ) -> int:
        existing = await self.db.fetchone(
            """
            SELECT 1 FROM hints
            WHERE channel_id = ? AND room_key = ?
              AND receiver_slot = ? AND sender_slot = ?
              AND item_name = ? AND location_name = ?
              AND resolved_at IS NULL
            """,
            (channel_id, room_key, receiver_slot, sender_slot, item_name, location_name),
        )
        if existing is None:
            return 0
        await self.db.execute(
            """
            UPDATE hints
            SET resolved_at = ?
            WHERE channel_id = ? AND room_key = ?
              AND receiver_slot = ? AND sender_slot = ?
              AND item_name = ? AND location_name = ?
              AND resolved_at IS NULL
            """,
            (
                datetime.now(UTC).isoformat(),
                channel_id,
                room_key,
                receiver_slot,
                sender_slot,
                item_name,
                location_name,
            ),
        )
        return 1

    async def open_for_channel(self, channel_id: int, room_key: str) -> list[Hint]:
        rows = await self.db.fetchall(
            """
            SELECT channel_id, room_key, receiver_slot, sender_slot,
                   item_name, location_name, game, flags, created_at, resolved_at
            FROM hints
            WHERE channel_id = ? AND room_key = ? AND resolved_at IS NULL
            ORDER BY receiver_slot ASC, created_at ASC
            """,
            (channel_id, room_key),
        )
        return [self._row_to_hint(row) for row in rows]

    async def open_for_slots(
        self,
        channel_id: int,
        room_key: str,
        slot_names: list[str],
    ) -> list[Hint]:
        if not slot_names:
            return []
        placeholders = ",".join("?" for _ in slot_names)
        sql = f"""
            SELECT channel_id, room_key, receiver_slot, sender_slot,
                   item_name, location_name, game, flags, created_at, resolved_at
            FROM hints
            WHERE channel_id = ? AND room_key = ?
              AND resolved_at IS NULL
              AND receiver_slot IN ({placeholders})
            ORDER BY receiver_slot ASC, created_at ASC
        """
        rows = await self.db.fetchall(sql, (channel_id, room_key, *slot_names))
        return [self._row_to_hint(row) for row in rows]

    async def move_room(
        self,
        channel_id: int,
        source_room_key: str,
        target_room_key: str,
    ) -> None:
        if source_room_key == target_room_key:
            return
        await self.db.execute(
            """
            UPDATE OR IGNORE hints
            SET room_key = ?
            WHERE channel_id = ? AND room_key = ?
            """,
            (target_room_key, channel_id, source_room_key),
        )
        # Whatever is left was already known under the target key.
        await self.db.execute(
            "DELETE FROM hints WHERE channel_id = ? AND room_key = ?",
            (channel_id, source_room_key),
        )

    async def purge_resolved(self, older_than_days: int) -> int:
        cutoff = (datetime.now(UTC) - timedelta(days=older_than_days)).isoformat()
        existing = await self.db.fetchall(
            "SELECT 1 FROM hints WHERE resolved_at IS NOT NULL AND resolved_at < ?",
            (cutoff,),
        )
        if not existing:
            return 0
        await self.db.execute(
            "DELETE FROM hints WHERE resolved_at IS NOT NULL AND resolved_at < ?",
            (cutoff,),
        )
        return len(existing)

    @staticmethod
    def _row_to_hint(row) -> Hint:
        return Hint(
            channel_id=int(row["channel_id"]),
            room_key=str(row["room_key"]),
            receiver_slot=str(row["receiver_slot"]),
            sender_slot=str(row["sender_slot"]),
            item_name=str(row["item_name"]),
            location_name=str(row["location_name"]),
            game=str(row["game"]),
            flags=int(row["flags"]),
            created_at=str(row["created_at"]),
            resolved_at=(
                None if row["resolved_at"] is None else str(row["resolved_at"])
            ),
        )
