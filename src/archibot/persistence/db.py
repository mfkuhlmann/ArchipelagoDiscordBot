"""SQLite wrapper with versioned migrations."""
from __future__ import annotations

from datetime import UTC, datetime

import aiosqlite

from archibot.persistence.migrations import MIGRATIONS

_SCHEMA_MIGRATIONS_DDL = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    version    INTEGER PRIMARY KEY,
    name       TEXT    NOT NULL,
    applied_at TEXT    NOT NULL
)
"""


class Database:
    def __init__(self, path: str) -> None:
        self.path = path
        self._conn: aiosqlite.Connection | None = None

    async def connect(self) -> None:
        self._conn = await aiosqlite.connect(self.path)
        self._conn.row_factory = aiosqlite.Row
        await self._conn.execute("PRAGMA foreign_keys = ON")
        await self._conn.commit()

    @property
    def conn(self) -> aiosqlite.Connection:
        if self._conn is None:
            raise RuntimeError("Database not connected")
        return self._conn

    async def close(self) -> None:
        if self._conn is not None:
            await self._conn.close()
            self._conn = None

    async def execute(self, sql: str, params: tuple = ()) -> None:
        await self.conn.execute(sql, params)
        await self.conn.commit()

    async def fetchone(self, sql: str, params: tuple = ()) -> aiosqlite.Row | None:
        async with self.conn.execute(sql, params) as cursor:
            return await cursor.fetchone()

    async def fetchall(self, sql: str, params: tuple = ()) -> list[aiosqlite.Row]:
        async with self.conn.execute(sql, params) as cursor:
            return list(await cursor.fetchall())

    async def migrate(self) -> None:
        """Apply pending schema migrations.

        - Creates ``schema_migrations`` if absent.
        - Each migration is idempotent: it probes for its target state before
          mutating, so first-run against a pre-existing prod DB is safe
          without any separate backfill step.
        - Each pending migration runs inside its own transaction; failure
          rolls back that migration and aborts the chain.
        - Versions already present in ``schema_migrations`` are skipped, so
          subsequent boots are O(1).
        """
        conn = self.conn
        await conn.execute(_SCHEMA_MIGRATIONS_DDL)
        await conn.commit()

        applied = await self._load_applied_versions()

        for migration in MIGRATIONS:
            if migration.version in applied:
                continue
            await conn.execute("BEGIN IMMEDIATE")
            try:
                await migration.up(conn)
                await conn.execute(
                    "INSERT INTO schema_migrations (version, name, applied_at) "
                    "VALUES (?, ?, ?)",
                    (migration.version, migration.name, datetime.now(UTC).isoformat()),
                )
                await conn.commit()
            except Exception:
                await conn.rollback()
                raise

    async def _load_applied_versions(self) -> set[int]:
        cursor = await self.conn.execute("SELECT version FROM schema_migrations")
        rows = await cursor.fetchall()
        return {int(row[0]) for row in rows}
