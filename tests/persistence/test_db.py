import pytest

from archibot.persistence.db import Database
from archibot.persistence.migrations import MIGRATIONS, Migration


async def test_migrate_creates_all_tables(db):
    tables = await db.fetchall("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")
    names = {row["name"] for row in tables}
    assert {
        "slot_links",
        "sessions",
        "muted_slots",
        "raspberry_counts",
        "schema_migrations",
        "channel_event_prefs",
        "hints",
    }.issubset(names)


async def test_migrate_is_idempotent(db):
    await db.migrate()
    await db.migrate()
    rows = await db.fetchall("SELECT version FROM schema_migrations ORDER BY version")
    versions = [row["version"] for row in rows]
    # Every migration in MIGRATIONS is recorded exactly once.
    from archibot.persistence.migrations import MIGRATIONS
    assert versions == [m.version for m in MIGRATIONS]


async def test_slot_links_columns(db):
    info = await db.fetchall("PRAGMA table_info(slot_links)")
    cols = {row["name"] for row in info}
    assert cols == {"guild_id", "slot_name", "discord_user_id", "created_at"}


async def test_sessions_columns(db):
    info = await db.fetchall("PRAGMA table_info(sessions)")
    cols = {row["name"] for row in info}
    assert cols == {
        "channel_id",
        "guild_id",
        "host",
        "port",
        "slot_name",
        "message_style",
        "room_seed_name",
        "password_enc",
        "created_at",
        "room_url",
    }


async def test_muted_slots_columns(db):
    info = await db.fetchall("PRAGMA table_info(muted_slots)")
    cols = {row["name"] for row in info}
    assert cols == {"channel_id", "slot_name"}


async def test_raspberry_counts_columns(db):
    info = await db.fetchall("PRAGMA table_info(raspberry_counts)")
    cols = {row["name"] for row in info}
    assert cols == {"room_key", "sender_slot", "count"}


async def test_migrate_converts_channel_raspberry_counts_to_room_keys():
    database = Database(":memory:")
    await database.connect()
    try:
        await database.conn.execute(
            """
            CREATE TABLE sessions (
                channel_id      INTEGER PRIMARY KEY,
                guild_id        INTEGER NOT NULL,
                host            TEXT    NOT NULL,
                port            INTEGER NOT NULL,
                slot_name       TEXT    NOT NULL,
                message_style   TEXT    NOT NULL DEFAULT 'embed',
                password_enc    BLOB,
                created_at      TEXT    NOT NULL
            )
            """
        )
        await database.conn.execute(
            """
            CREATE TABLE raspberry_counts (
                channel_id      INTEGER NOT NULL,
                sender_slot     TEXT    NOT NULL,
                count           INTEGER NOT NULL,
                PRIMARY KEY (channel_id, sender_slot)
            )
            """
        )
        await database.conn.execute(
            """
            INSERT INTO sessions (
                channel_id, guild_id, host, port, slot_name, message_style, password_enc, created_at
            )
            VALUES (100, 10, 'localhost', 38281, 'Meow', 'embed', NULL, 'now')
            """
        )
        await database.conn.execute(
            """
            INSERT INTO raspberry_counts (channel_id, sender_slot, count)
            VALUES (100, 'Meow', 2)
            """
        )
        await database.conn.commit()

        await database.migrate()
        rows = await database.fetchall(
            "SELECT room_key, sender_slot, count FROM raspberry_counts"
        )
        assert [(row["room_key"], row["sender_slot"], row["count"]) for row in rows] == [
            ("ap://localhost:38281", "Meow", 2)
        ]
    finally:
        await database.close()


async def test_migrate_converts_slot_links_primary_key():
    database = Database(":memory:")
    await database.connect()
    try:
        await database.conn.execute(
            """
            CREATE TABLE slot_links (
                guild_id        INTEGER NOT NULL,
                slot_name       TEXT    NOT NULL,
                discord_user_id INTEGER NOT NULL,
                created_at      TEXT    NOT NULL,
                PRIMARY KEY (guild_id, slot_name)
            )
            """
        )
        await database.conn.execute(
            """
            INSERT INTO slot_links (guild_id, slot_name, discord_user_id, created_at)
            VALUES (10, 'Meow', 42, 'now')
            """
        )
        await database.conn.commit()

        await database.migrate()

        info = await database.fetchall("PRAGMA table_info(slot_links)")
        pk_cols = {row["name"] for row in info if row["pk"] > 0}
        assert pk_cols == {"guild_id", "slot_name", "discord_user_id"}

        await database.conn.execute(
            """
            INSERT INTO slot_links (guild_id, slot_name, discord_user_id, created_at)
            VALUES (10, 'Meow', 99, 'later')
            """
        )
        await database.conn.commit()

        rows = await database.fetchall(
            "SELECT discord_user_id FROM slot_links WHERE guild_id = 10 AND slot_name = 'Meow' ORDER BY discord_user_id"
        )
        assert [row["discord_user_id"] for row in rows] == [42, 99]
    finally:
        await database.close()


async def test_fresh_db_records_all_migrations(db):
    rows = await db.fetchall(
        "SELECT version, name FROM schema_migrations ORDER BY version"
    )
    assert [(row["version"], row["name"]) for row in rows] == [
        (m.version, m.name) for m in MIGRATIONS
    ]


async def test_legacy_db_is_upgraded_and_records_history():
    """A pre-existing DB created before the migrations framework should still
    end up with all migrations recorded and the schema fully upgraded."""
    database = Database(":memory:")
    await database.connect()
    try:
        # Simulate a v1-era DB (initial tables only, old shapes for the
        # destructive migrations).
        await database.conn.execute(
            """
            CREATE TABLE sessions (
                channel_id INTEGER PRIMARY KEY,
                guild_id INTEGER NOT NULL,
                host TEXT NOT NULL,
                port INTEGER NOT NULL,
                slot_name TEXT NOT NULL,
                password_enc BLOB,
                created_at TEXT NOT NULL
            )
            """
        )
        await database.conn.execute(
            """
            CREATE TABLE slot_links (
                guild_id INTEGER NOT NULL,
                slot_name TEXT NOT NULL,
                discord_user_id INTEGER NOT NULL,
                created_at TEXT NOT NULL,
                PRIMARY KEY (guild_id, slot_name)
            )
            """
        )
        await database.conn.execute(
            """
            CREATE TABLE muted_slots (
                channel_id INTEGER NOT NULL,
                slot_name TEXT NOT NULL,
                PRIMARY KEY (channel_id, slot_name)
            )
            """
        )
        await database.conn.execute(
            """
            CREATE TABLE raspberry_counts (
                channel_id INTEGER NOT NULL,
                sender_slot TEXT NOT NULL,
                count INTEGER NOT NULL,
                PRIMARY KEY (channel_id, sender_slot)
            )
            """
        )
        await database.conn.commit()

        await database.migrate()

        # All migrations recorded.
        rows = await database.fetchall(
            "SELECT version FROM schema_migrations ORDER BY version"
        )
        assert [row["version"] for row in rows] == [m.version for m in MIGRATIONS]

        # Schema is fully upgraded.
        sessions_info = await database.fetchall("PRAGMA table_info(sessions)")
        sessions_cols = {row["name"] for row in sessions_info}
        assert {"message_style", "room_seed_name", "room_url"}.issubset(sessions_cols)

        slot_links_info = await database.fetchall("PRAGMA table_info(slot_links)")
        pk_cols = {row["name"] for row in slot_links_info if row["pk"] > 0}
        assert pk_cols == {"guild_id", "slot_name", "discord_user_id"}

        rasp_info = await database.fetchall("PRAGMA table_info(raspberry_counts)")
        rasp_cols = {row["name"] for row in rasp_info}
        assert "room_key" in rasp_cols and "channel_id" not in rasp_cols

        # New tables exist.
        tables = await database.fetchall(
            "SELECT name FROM sqlite_master WHERE type='table'"
        )
        table_names = {row["name"] for row in tables}
        assert {"channel_event_prefs", "hints"}.issubset(table_names)
    finally:
        await database.close()


async def test_failing_migration_aborts_chain(monkeypatch):
    """If a migration raises, its row is not recorded and later migrations
    do not run."""
    async def _boom(conn):
        await conn.execute("CREATE TABLE will_be_rolled_back (x INTEGER)")
        raise RuntimeError("boom")

    async def _never_runs(conn):  # pragma: no cover
        raise AssertionError("should not run after a failure")

    poisoned = list(MIGRATIONS)
    sentinel_version = poisoned[-1].version + 1
    poisoned.append(Migration(sentinel_version, "boom", _boom))
    poisoned.append(Migration(sentinel_version + 1, "never_runs", _never_runs))

    monkeypatch.setattr("archibot.persistence.db.MIGRATIONS", poisoned)

    database = Database(":memory:")
    await database.connect()
    try:
        with pytest.raises(RuntimeError, match="boom"):
            await database.migrate()

        # Successful migrations were recorded.
        recorded = await database.fetchall(
            "SELECT version FROM schema_migrations ORDER BY version"
        )
        recorded_versions = [row["version"] for row in recorded]
        assert recorded_versions == [m.version for m in MIGRATIONS]
        assert sentinel_version not in recorded_versions

        # The failing migration's side effects were rolled back.
        tables = await database.fetchall(
            "SELECT name FROM sqlite_master WHERE type='table'"
        )
        table_names = {row["name"] for row in tables}
        assert "will_be_rolled_back" not in table_names
    finally:
        await database.close()


