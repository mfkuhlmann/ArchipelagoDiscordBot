"""sessions CRUD helpers."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

from archibot.persistence.crypto import PasswordCrypto
from archibot.persistence.db import Database


@dataclass(frozen=True, slots=True)
class SessionRecord:
    channel_id: int
    guild_id: int
    host: str
    port: int
    slot_name: str
    message_style: str
    created_at: str
    room_seed_name: str | None = None
    room_url: str | None = None


class Sessions:
    def __init__(self, db: Database, crypto: PasswordCrypto) -> None:
        self.db = db
        self.crypto = crypto

    async def upsert(
        self,
        *,
        channel_id: int,
        guild_id: int,
        host: str,
        port: int,
        slot_name: str,
        message_style: str,
        password: str,
        room_url: str | None = None,
    ) -> SessionRecord:
        created_at = datetime.now(UTC).isoformat()
        password_enc = self.crypto.encrypt(password)
        await self.db.execute(
            """
            INSERT INTO sessions (
                channel_id, guild_id, host, port, slot_name, message_style,
                room_seed_name, room_url, password_enc, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, NULL, ?, ?, ?)
            ON CONFLICT(channel_id) DO UPDATE
            SET guild_id = excluded.guild_id,
                host = excluded.host,
                port = excluded.port,
                slot_name = excluded.slot_name,
                message_style = excluded.message_style,
                room_seed_name = NULL,
                room_url = excluded.room_url,
                password_enc = excluded.password_enc
            """,
            (
                channel_id,
                guild_id,
                host,
                port,
                slot_name,
                message_style,
                room_url,
                password_enc,
                created_at,
            ),
        )
        return SessionRecord(
            channel_id,
            guild_id,
            host,
            port,
            slot_name,
            message_style,
            created_at,
            room_url=room_url,
        )

    async def get(self, channel_id: int) -> tuple[SessionRecord, str] | None:
        row = await self.db.fetchone(
            """
            SELECT
                channel_id, guild_id, host, port, slot_name, message_style,
                room_seed_name, room_url, password_enc, created_at
            FROM sessions
            WHERE channel_id = ?
            """,
            (channel_id,),
        )
        if row is None:
            return None
        return self._row_to_record(row)

    async def list_all(self) -> list[tuple[SessionRecord, str]]:
        rows = await self.db.fetchall(
            """
            SELECT
                channel_id, guild_id, host, port, slot_name, message_style,
                room_seed_name, room_url, password_enc, created_at
            FROM sessions
            ORDER BY channel_id
            """
        )
        return [self._row_to_record(row) for row in rows]

    async def update_room_seed_name(self, channel_id: int, room_seed_name: str) -> None:
        await self.db.execute(
            """
            UPDATE sessions
            SET room_seed_name = ?
            WHERE channel_id = ?
            """,
            (room_seed_name, channel_id),
        )

    async def update_resolved_port(self, channel_id: int, host: str, port: int) -> None:
        await self.db.execute(
            """
            UPDATE sessions
            SET host = ?, port = ?
            WHERE channel_id = ?
            """,
            (host, port, channel_id),
        )

    async def update_room_url(self, channel_id: int, room_url: str) -> None:
        await self.db.execute(
            """
            UPDATE sessions
            SET room_url = ?
            WHERE channel_id = ?
            """,
            (room_url, channel_id),
        )

    async def delete(self, channel_id: int) -> int:
        exists = await self.db.fetchone(
            "SELECT channel_id FROM sessions WHERE channel_id = ?",
            (channel_id,),
        )
        if exists is None:
            return 0
        await self.db.execute("DELETE FROM sessions WHERE channel_id = ?", (channel_id,))
        return 1

    def _row_to_record(self, row) -> tuple[SessionRecord, str]:
        try:
            room_url = str(row["room_url"]) if row["room_url"] is not None else None
        except (IndexError, KeyError, ValueError):
            room_url = None

        return (
            SessionRecord(
                channel_id=int(row["channel_id"]),
                guild_id=int(row["guild_id"]),
                host=str(row["host"]),
                port=int(row["port"]),
                slot_name=str(row["slot_name"]),
                message_style=str(row["message_style"]),
                created_at=str(row["created_at"]),
                room_seed_name=(
                    None if row["room_seed_name"] is None else str(row["room_seed_name"])
                ),
                room_url=room_url,
            ),
            self.crypto.decrypt(row["password_enc"]),
        )
