# Changelog

All notable changes to the Archipelago Discord Bot since version `v1.0.4`.

## [v1.0.7] - 2026-12-22

### Features & Discord Commands
- **Wake rooms tracked by host and port**: new moderator command
  `/roomlink url:<room link>` adds the room's web link to a channel that is
  already tracked with `/track host port`. The bot then wakes the room when it
  falls asleep, as it already did for `/track url`. The link must lead to the
  tracked port, and nothing changes unless the bot can connect.
- `/track host port` now mentions that the bot cannot wake the room without its
  link.

### Bug Fixes
- **Room links with a port** (e.g. `http://host:8080/room/...`) never connected,
  because the website's port was kept in the room address.
- Open hints and Raspberry counts are no longer left behind when a room comes
  back on a different host or port.

### Documentation
- Documented `/track url`, `/roomlink` and `/reconnect`, and how waking rooms works.

## [v1.0.6] - 2026-12-16

### Bug Fixes
- **Bot went silent after a player completed their goal**: on goal, the AP
  server's auto-release/collect sends dozens to hundreds of items at once. The
  bot coalesced them into a single embed whose description exceeded Discord's
  4096-character limit; Discord rejected it (HTTP 400) and the error silently
  killed the channel's posting task. Nothing more was posted until the bot was
  restarted, and `/reconnect` did not help.
  - Large unlock batches are now split across as many embeds as needed, each
    within Discord's limit (titled e.g. `60 unlocks (1/2)`). Each message pings
    only the users whose items it lists.
  - A failed post is now logged and skipped instead of stopping the channel.
  - `/reconnect` now restarts a channel's posting task if it has stopped, and
    shutdown and `/untrack` no longer raise on a failed task.

### New Event Categories (opt-in)
- **Milestones & Hints**: The bot now parses `Goal`, `Release`, `Collect`,
  and `Hint` `PrintJSON` frames in addition to `ItemSend`. New events are
  **off by default** in every channel; moderators enable per category with
  `/events enable kind:<goal|release|collect|hint>` and disable with
  `/events disable`. `/events list` shows the current channel's flags.
- **Slot mute scope widened**: existing per-slot mute (`/mute`) now silences
  all event kinds involving that slot — items, hints, and milestones —
  rather than only item unlocks.
- **Hint tasklist**: hints are persisted per `(channel, room)` regardless of
  whether hint posting is enabled, and auto-resolved when the matching item
  send arrives. Two new commands:
  - `/hints` lists open hints in the current room (grouped by receiver).
  - `/myhints` shows only hints for slots the caller has linked, ephemeral.
- Resolved hints are purged from storage after 14 days (background sweep).

### Migration Framework
- **Versioned migrations**: `Database.migrate()` now runs a numbered list of
  migrations (`src/archibot/persistence/migrations.py`) wrapped in
  per-migration transactions and recorded in a new `schema_migrations`
  history table. The single-row `schema_version` table is retired; existing
  prod DBs are upgraded transparently because every migration is idempotent
  and probes for its target state before mutating.
- Two new migrations land with this release: `channel_event_prefs` (v7) and
  `hints` (v8) backing the features above.

### Build / Packaging
- **Slimmer prod image**: `pytest` and `pytest-asyncio` moved out of
  `[project.dependencies]` into the `dev` dependency group. The Docker
  image (built via `uv sync --frozen --no-dev`) no longer ships them.

### Testing
- **Goal Burst Regression Tests**: Added tests for splitting large unlock batches and for the channel posting task surviving failed posts, `/reconnect`, `/untrack` and shutdown.

## [v1.0.5] - 2026-05-19

### Features & Discord Commands
- **Multiple Users per Slot (Slot-linking Refactor)**:
  - Upgraded the database schema by refactoring the `slot_links` table primary key from `(guild_id, slot_name)` to `(guild_id, slot_name, discord_user_id)`. This enables multiple Discord users to link to the same in-game slot.
  - Added an automatic database migration (`_ensure_slot_links_pk`) to upgrade existing databases seamlessly.
  - Updated `/links` to group and display multiple linked users per slot.
  - Updated `/players` to display all linked users next to their slot name: `[linked] <slot> -> <user1>, <user2>`.
- **Slash Command Autocomplete**:
  - Added interactive autocomplete suggestions to several commands:
    - `/link` suggests slot names from active session players.
    - `/unlink` suggests only the slots currently linked by the calling user.
    - `/mute` suggests active session players.
    - `/unmute` suggests currently muted slots.
- **Force Reconnect Command**:
  - Added `/reconnect` moderator command to force restart a channel's tracker session.
- **Improved `/testunlock` Command**:
  - Enhanced `/testunlock` to dynamically fetch the channel's message style (embed vs plain) and target linked user IDs.
- **Visible Response during Room Resolution**:
  - Changed the `/track` command's interaction deferral from ephemeral to visible (`ephemeral=False`) to give visual feedback to all channel members while the room URL is resolving.

### Refactoring & Core Improvements
- **TrackerSession Cleanup**:
  - Removed the redundant `TrackerSession` wrapper class in `tracker_session.py`, streamlining session tasks to run directly in `SessionManager`.
- **WebSocket Frame Handling**:
  - Fixed a potential bug by adding frame decoding (bytes to UTF-8 strings) inside the `ArchipelagoClient` before feeding frames to the interpreter.
  - Added a type hint for the bot's WebSocket client connection (`_socket`).
- **Robust Message Posting**:
  - Added verification that channels are instances of `Messageable` before attempting to send updates, logging a warning for non-messageable channels.
- **Timeout Management**:
  - Updated HTTP status checks during room wakeups to use structured `aiohttp.ClientTimeout` objects.
- **Development Tooling**:
  - Configured `mypy` and `ruff` static analysis tools in `pyproject.toml`.
  - Added `mypy` and `ruff` to the project's dev dependency groups.

### Testing
- **New Autocomplete Tests**: Added `/tests/discord_layer/test_autocomplete.py` to cover autocomplete workflows.
- **New Database Tests**: Added `/tests/persistence/test_db.py` to verify schema migrations.
- **Updated Test Suites**: Adjusted existing unit tests for linking, database queries, formatting, and session connections to align with the new multi-user primary keys and list-based slots.
