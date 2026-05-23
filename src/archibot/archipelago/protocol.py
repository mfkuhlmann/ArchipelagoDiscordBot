"""Protocol helpers for Archipelago WebSocket messages."""
from __future__ import annotations

from typing import Any

TRACKER_TAG = "Tracker"
PROGRESSION = 0b001
USEFUL = 0b010
TRAP = 0b100


class ArchipelagoConnectionRefused(RuntimeError):
    """Raised when the AP server rejects the connection."""

    def __init__(self, errors: list[str]) -> None:
        self.errors = errors
        super().__init__(", ".join(errors) if errors else "Connection refused")


def build_connect_packet(slot_name: str, password: str = "") -> dict[str, Any]:
    return {
        "cmd": "Connect",
        "game": "",
        "name": slot_name,
        "password": password,
        "tags": [TRACKER_TAG],
        "version": {"major": 0, "minor": 6, "build": 0, "class": "Version"},
        "items_handling": 0,
        "uuid": "archibot",
    }


def build_get_data_package_packet(games: list[str]) -> dict[str, Any]:
    return {"cmd": "GetDataPackage", "games": sorted(set(games))}


def normalize_slot_info(slot_info: dict[str, Any] | dict[int, Any]) -> dict[int, dict[str, Any]]:
    normalized: dict[int, dict[str, Any]] = {}
    for key, value in slot_info.items():
        normalized[int(key)] = dict(value)
    return normalized


def slot_name(slot_info: dict[int, dict[str, Any]], slot_id: int) -> str:
    if slot_id == 0:
        return "Server"
    return slot_info.get(slot_id, {}).get("name", f"slot[{slot_id}]")


def slot_game(slot_info: dict[int, dict[str, Any]], slot_id: int) -> str:
    return slot_info.get(slot_id, {}).get("game", "Unknown Game")


def lookup_item_name(
    data_package: dict[str, Any],
    game: str,
    item_id: int,
) -> str:
    return (
        data_package.get(game, {}).get("item_id_to_name", {}).get(str(item_id))
        or f"item[{item_id}]"
    )


def lookup_location_name(
    data_package: dict[str, Any],
    game: str,
    location_id: int,
) -> str:
    return (
        data_package.get(game, {}).get("location_id_to_name", {}).get(str(location_id))
        or f"location[{location_id}]"
    )


def normalize_data_package(payload: dict[str, Any]) -> dict[str, Any]:
    games = payload.get("games", payload)
    normalized: dict[str, Any] = {}
    for game, game_payload in games.items():
        normalized[game] = {
            "item_id_to_name": {
                str(value): key for key, value in game_payload.get("item_name_to_id", {}).items()
            },
            "location_id_to_name": {
                str(value): key
                for key, value in game_payload.get("location_name_to_id", {}).items()
            },
        }
    return normalized


def emoji_for_flags(flags: int) -> str:
    if flags & TRAP:
        return "🔴"
    if flags & PROGRESSION:
        return "🟣"
    if flags & USEFUL:
        return "🔵"
    return "⚪"


PRINT_JSON_MILESTONE_TYPES = {"Goal", "Release", "Collect"}


def parse_print_json_text(
    parts: list[dict[str, Any]],
    slot_info: dict[int, dict[str, Any]],
    data_package: dict[str, Any],
) -> str:
    """Flatten an AP ``PrintJSON`` ``data`` array into a readable string.

    Each part has a ``type`` (``text``, ``player_id``, ``item_id``,
    ``location_id``) and a ``text`` field holding either literal text or a
    numeric ID to resolve.  Unknown IDs render as placeholders so missing
    data_package entries do not lose information.
    """
    out: list[str] = []
    for part in parts:
        kind = part.get("type", "text")
        raw = part.get("text", "")
        if kind == "player_id":
            try:
                slot_id = int(raw)
            except (TypeError, ValueError):
                out.append(str(raw))
                continue
            out.append(slot_name(slot_info, slot_id))
        elif kind == "item_id":
            try:
                item_id = int(raw)
            except (TypeError, ValueError):
                out.append(str(raw))
                continue
            player_part = part.get("player")
            game = "Unknown Game"
            if player_part is not None:
                try:
                    game = slot_game(slot_info, int(player_part))
                except (TypeError, ValueError):
                    pass
            out.append(lookup_item_name(data_package, game, item_id))
        elif kind == "location_id":
            try:
                location_id = int(raw)
            except (TypeError, ValueError):
                out.append(str(raw))
                continue
            player_part = part.get("player")
            game = "Unknown Game"
            if player_part is not None:
                try:
                    game = slot_game(slot_info, int(player_part))
                except (TypeError, ValueError):
                    pass
            out.append(lookup_location_name(data_package, game, location_id))
        else:
            out.append(str(raw))
    return "".join(out)


def hint_is_found(command: dict[str, Any]) -> bool:
    """Interpret an AP ``Hint`` PrintJSON as either pending or fulfilled.

    Supports both the legacy top-level ``found: bool`` field and newer
    Archipelago builds that expose a ``HintStatus`` enum (``status`` field,
    where ``HINT_FOUND`` == ``"found"`` or numeric ``30``).
    """
    if "found" in command:
        return bool(command.get("found"))
    status = command.get("status")
    if isinstance(status, str):
        return status.lower() in {"found", "hint_found"}
    if isinstance(status, int):
        # AP's NetUtils.HintStatus.HINT_FOUND == 30 as of 0.6.x.
        return status == 30
    return False
