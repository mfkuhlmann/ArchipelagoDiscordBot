"""Numbered schema migrations.

Each migration is applied at most once per database, recorded in the
``schema_migrations`` history table.  Existing databases in the wild that were
created before this module existed are reconciled by the backfill probes in
``Database.migrate``.
"""
from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

import aiosqlite

MigrationFn = Callable[[aiosqlite.Connection], Awaitable[None]]


@dataclass(frozen=True, slots=True)
class Migration:
    version: int
    name: str
    up: MigrationFn


# -- v1: initial tables (split out of the legacy SCHEMA list) -----------------

_INITIAL_STATEMENTS: tuple[str, ...] = (
    """
    CREATE TABLE IF NOT EXISTS slot_links (
        guild_id        INTEGER NOT NULL,
        slot_name       TEXT    NOT NULL,
        discord_user_id INTEGER NOT NULL,
        created_at      TEXT    NOT NULL,
        PRIMARY KEY (guild_id, slot_name, discord_user_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS sessions (
        channel_id      INTEGER PRIMARY KEY,
        guild_id        INTEGER NOT NULL,
        host            TEXT    NOT NULL,
        port            INTEGER NOT NULL,
        slot_name       TEXT    NOT NULL,
        message_style   TEXT    NOT NULL DEFAULT 'embed',
        room_seed_name  TEXT,
        room_url        TEXT,
        password_enc    BLOB,
        created_at      TEXT    NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS muted_slots (
        channel_id      INTEGER NOT NULL,
        slot_name       TEXT    NOT NULL,
        PRIMARY KEY (channel_id, slot_name)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS raspberry_counts (
        room_key        TEXT    NOT NULL,
        sender_slot     TEXT    NOT NULL,
        count           INTEGER NOT NULL,
        PRIMARY KEY (room_key, sender_slot)
    )
    """,
)


async def _m001_create_initial_tables(conn: aiosqlite.Connection) -> None:
    for statement in _INITIAL_STATEMENTS:
        await conn.execute(statement)


async def _add_column_if_missing(
    conn: aiosqlite.Connection,
    table: str,
    column: str,
    column_def: str,
) -> None:
    cursor = await conn.execute(f"PRAGMA table_info({table})")
    rows = await cursor.fetchall()
    names = {row[1] for row in rows}
    if column in names:
        return
    await conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {column_def}")


async def _m002_add_sessions_message_style(conn: aiosqlite.Connection) -> None:
    await _add_column_if_missing(
        conn, "sessions", "message_style", "TEXT NOT NULL DEFAULT 'embed'"
    )


async def _m003_add_sessions_room_seed_name(conn: aiosqlite.Connection) -> None:
    await _add_column_if_missing(conn, "sessions", "room_seed_name", "TEXT")


async def _m004_add_sessions_room_url(conn: aiosqlite.Connection) -> None:
    await _add_column_if_missing(conn, "sessions", "room_url", "TEXT")


async def _m005_rekey_raspberry_counts_by_room(conn: aiosqlite.Connection) -> None:
    cursor = await conn.execute("PRAGMA table_info(raspberry_counts)")
    rows = await cursor.fetchall()
    columns = {row[1] for row in rows}
    if "room_key" in columns and "channel_id" not in columns:
        return

    # FK PRAGMA disabled defensively around the rebuild even though no FKs exist.
    await conn.execute("PRAGMA foreign_keys = OFF")
    try:
        await conn.execute(
            """
            CREATE TABLE raspberry_counts_new (
                room_key        TEXT    NOT NULL,
                sender_slot     TEXT    NOT NULL,
                count           INTEGER NOT NULL,
                PRIMARY KEY (room_key, sender_slot)
            )
            """
        )
        if "channel_id" in columns:
            await conn.execute(
                """
                INSERT INTO raspberry_counts_new (room_key, sender_slot, count)
                SELECT
                    COALESCE(
                        'ap://' || sessions.host || ':' || sessions.port,
                        'channel:' || raspberry_counts.channel_id
                    ),
                    raspberry_counts.sender_slot,
                    SUM(raspberry_counts.count)
                FROM raspberry_counts
                LEFT JOIN sessions
                    ON sessions.channel_id = raspberry_counts.channel_id
                GROUP BY
                    COALESCE(
                        'ap://' || sessions.host || ':' || sessions.port,
                        'channel:' || raspberry_counts.channel_id
                    ),
                    raspberry_counts.sender_slot
                """
            )
        await conn.execute("DROP TABLE raspberry_counts")
        await conn.execute(
            "ALTER TABLE raspberry_counts_new RENAME TO raspberry_counts"
        )
    finally:
        await conn.execute("PRAGMA foreign_keys = ON")


async def _m006_widen_slot_links_pk(conn: aiosqlite.Connection) -> None:
    cursor = await conn.execute("PRAGMA table_info(slot_links)")
    rows = await cursor.fetchall()
    if not rows:
        # slot_links does not exist yet; v1 will/has create(d) it with the
        # widened PK already.  Nothing to rebuild.
        return
    discord_row = next((row for row in rows if row[1] == "discord_user_id"), None)
    if discord_row is not None and discord_row[5] > 0:
        return

    await conn.execute("PRAGMA foreign_keys = OFF")
    try:
        await conn.execute(
            """
            CREATE TABLE slot_links_new (
                guild_id        INTEGER NOT NULL,
                slot_name       TEXT    NOT NULL,
                discord_user_id INTEGER NOT NULL,
                created_at      TEXT    NOT NULL,
                PRIMARY KEY (guild_id, slot_name, discord_user_id)
            )
            """
        )
        await conn.execute(
            """
            INSERT INTO slot_links_new (guild_id, slot_name, discord_user_id, created_at)
            SELECT guild_id, slot_name, discord_user_id, created_at FROM slot_links
            """
        )
        await conn.execute("DROP TABLE slot_links")
        await conn.execute("ALTER TABLE slot_links_new RENAME TO slot_links")
    finally:
        await conn.execute("PRAGMA foreign_keys = ON")


# -- v7: channel_event_prefs --------------------------------------------------


async def _m007_add_channel_event_prefs(conn: aiosqlite.Connection) -> None:
    await conn.execute(
        """
        CREATE TABLE IF NOT EXISTS channel_event_prefs (
            channel_id  INTEGER NOT NULL,
            event_kind  TEXT    NOT NULL,
            enabled     INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (channel_id, event_kind)
        )
        """
    )


# -- v8: hints tasklist -------------------------------------------------------


async def _m008_add_hints(conn: aiosqlite.Connection) -> None:
    await conn.execute(
        """
        CREATE TABLE IF NOT EXISTS hints (
            channel_id      INTEGER NOT NULL,
            room_key        TEXT    NOT NULL,
            receiver_slot   TEXT    NOT NULL,
            sender_slot     TEXT    NOT NULL,
            item_name       TEXT    NOT NULL,
            location_name   TEXT    NOT NULL,
            game            TEXT    NOT NULL DEFAULT '',
            flags           INTEGER NOT NULL DEFAULT 0,
            created_at      TEXT    NOT NULL,
            resolved_at     TEXT,
            PRIMARY KEY (
                channel_id, room_key, receiver_slot, sender_slot,
                item_name, location_name
            )
        )
        """
    )
    await conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_hints_open
        ON hints (channel_id, room_key, resolved_at)
        """
    )


MIGRATIONS: list[Migration] = [
    Migration(1, "create_initial_tables", _m001_create_initial_tables),
    Migration(2, "add_sessions_message_style", _m002_add_sessions_message_style),
    Migration(3, "add_sessions_room_seed_name", _m003_add_sessions_room_seed_name),
    Migration(4, "add_sessions_room_url", _m004_add_sessions_room_url),
    Migration(5, "rekey_raspberry_counts_by_room", _m005_rekey_raspberry_counts_by_room),
    Migration(6, "widen_slot_links_pk", _m006_widen_slot_links_pk),
    Migration(7, "add_channel_event_prefs", _m007_add_channel_event_prefs),
    Migration(8, "add_hints", _m008_add_hints),
]


# -- backfill probes for pre-existing DBs -------------------------------------


async def _table_exists(conn: aiosqlite.Connection, name: str) -> bool:
    cursor = await conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        (name,),
    )
    row = await cursor.fetchone()
    return row is not None


async def _table_columns(conn: aiosqlite.Connection, name: str) -> dict[str, int]:
    """Return {column_name: pk_index}. Empty dict if table missing."""
    if not await _table_exists(conn, name):
        return {}
    cursor = await conn.execute(f"PRAGMA table_info({name})")
    rows = await cursor.fetchall()
    return {row[1]: row[5] for row in rows}


async def detect_applied_versions(conn: aiosqlite.Connection) -> list[int]:
    """Infer which migrations a pre-existing database has already had applied.

    Used only when the ``schema_migrations`` history is empty.  Probes are
    read-only PRAGMA / sqlite_master queries; nothing is mutated here.
    """
    applied: list[int] = []

    sessions_cols = await _table_columns(conn, "sessions")
    raspberry_cols = await _table_columns(conn, "raspberry_counts")
    slot_links_cols = await _table_columns(conn, "slot_links")
    muted_cols = await _table_columns(conn, "muted_slots")

    has_any_initial = bool(
        sessions_cols or raspberry_cols or slot_links_cols or muted_cols
    )
    if has_any_initial:
        applied.append(1)

    if "message_style" in sessions_cols:
        applied.append(2)
    if "room_seed_name" in sessions_cols:
        applied.append(3)
    if "room_url" in sessions_cols:
        applied.append(4)
    if "room_key" in raspberry_cols and "channel_id" not in raspberry_cols:
        applied.append(5)
    pk_idx = slot_links_cols.get("discord_user_id", 0)
    if pk_idx > 0:
        applied.append(6)

    # v7 / v8 are new tables introduced with this module; if they exist in a
    # legacy DB it can only mean a partial run.  Probe defensively.
    if await _table_exists(conn, "channel_event_prefs"):
        applied.append(7)
    if await _table_exists(conn, "hints"):
        applied.append(8)

    return applied
