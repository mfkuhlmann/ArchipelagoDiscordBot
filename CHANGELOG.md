# Changelog

All notable changes to the Archipelago Discord Bot since version `v1.0.4`.

## [Unreleased]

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
