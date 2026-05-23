"""Archipelago WebSocket client."""
from __future__ import annotations

import json
import logging
from collections.abc import Awaitable, Callable
from typing import Any, get_args

import websockets

from archibot.archipelago.protocol import (
    ArchipelagoConnectionRefused,
    build_connect_packet,
    build_get_data_package_packet,
    hint_is_found,
    lookup_item_name,
    lookup_location_name,
    normalize_data_package,
    normalize_slot_info,
    parse_print_json_text,
    slot_game,
    slot_name,
)
from archibot.events import (
    APDomainEvent,
    HintEvent,
    MilestoneEvent,
    MilestoneKind,
    UnlockEvent,
)

log = logging.getLogger(__name__)
EventCallback = Callable[[APDomainEvent], Awaitable[None]]
RoomInfoCallback = Callable[[str], Awaitable[None]]

_MILESTONE_KINDS: dict[str, MilestoneKind] = {
    "Goal": "goal",
    "Release": "release",
    "Collect": "collect",
}
_VALID_MILESTONE_KINDS = set(get_args(MilestoneKind))


class ArchipelagoClient:
    """Stateful AP protocol parser plus optional WebSocket runner."""

    def __init__(
        self,
        host: str,
        port: int,
        slot_name_value: str,
        on_event: EventCallback | None = None,
        on_room_info: RoomInfoCallback | None = None,
        scheme: str = "ws",
    ) -> None:
        self.host = host
        self.port = port
        self.slot_name = slot_name_value
        self.on_event = on_event
        self.on_room_info = on_room_info
        self.scheme = scheme
        self.seed_name: str | None = None
        self.slot_info: dict[int, dict[str, Any]] = {}
        self.data_package: dict[str, Any] = {}
        self._needs_connect = False
        self._needs_data_package = False
        self._socket: websockets.ClientConnection | None = None

    @property
    def players(self) -> list[str]:
        return sorted(info["name"] for info in self.slot_info.values())

    def feed(self, raw_json_frame: str) -> list[APDomainEvent]:
        try:
            payload = json.loads(raw_json_frame)
        except json.JSONDecodeError:
            log.warning("dropping malformed frame", exc_info=True)
            return []

        commands = payload if isinstance(payload, list) else [payload]
        events: list[APDomainEvent] = []
        for command in commands:
            event = self._handle_command(command)
            if event is not None:
                events.append(event)
        return events

    def _handle_command(self, command: dict[str, Any]) -> APDomainEvent | None:
        cmd = command.get("cmd")
        if cmd == "RoomInfo":
            self.seed_name = command.get("seed_name")
            self._needs_connect = True
            return None

        if cmd == "Connected":
            self.slot_info = normalize_slot_info(command.get("slot_info", {}))
            self._needs_data_package = True
            return None

        if cmd == "DataPackage":
            self.data_package.update(normalize_data_package(command.get("data", {})))
            self.data_package.update(normalize_data_package(command.get("games", {})))
            return None

        if cmd == "ConnectionRefused":
            raise ArchipelagoConnectionRefused(command.get("errors", []))

        if cmd == "PrintJSON":
            return self._handle_print_json(command)

        return None

    def _handle_print_json(self, command: dict[str, Any]) -> APDomainEvent | None:
        msg_type = command.get("type")
        if msg_type == "ItemSend":
            return self._parse_item_send(command)
        if msg_type == "Hint":
            return self._parse_hint(command)
        if msg_type in _MILESTONE_KINDS:
            return self._parse_milestone(command, _MILESTONE_KINDS[msg_type])
        return None

    def _parse_item_send(self, command: dict[str, Any]) -> UnlockEvent | None:
        item = command.get("item") or {}
        sender_id = int(item.get("player", 0))
        receiver_id = int(command.get("receiving", 0))
        if sender_id == 0 or sender_id == receiver_id:
            return None

        sender_game = slot_game(self.slot_info, sender_id)
        receiver_game = slot_game(self.slot_info, receiver_id)
        item_id = int(item.get("item", 0))
        location_id = int(item.get("location", 0))
        item_name = lookup_item_name(self.data_package, receiver_game, item_id)
        if item_name == f"item[{item_id}]":
            item_name = lookup_item_name(self.data_package, sender_game, item_id)
        return UnlockEvent(
            receiver_slot=slot_name(self.slot_info, receiver_id),
            sender_slot=slot_name(self.slot_info, sender_id),
            item_name=item_name,
            location_name=lookup_location_name(
                self.data_package,
                sender_game,
                location_id,
            ),
            game=sender_game,
            flags=int(item.get("flags", 0)),
        )

    def _parse_hint(self, command: dict[str, Any]) -> HintEvent | None:
        item = command.get("item") or {}
        sender_id = int(item.get("player", 0))
        receiver_id = int(command.get("receiving", 0))
        if sender_id == 0 or receiver_id == 0:
            return None

        sender_game = slot_game(self.slot_info, sender_id)
        receiver_game = slot_game(self.slot_info, receiver_id)
        item_id = int(item.get("item", 0))
        location_id = int(item.get("location", 0))
        item_name = lookup_item_name(self.data_package, receiver_game, item_id)
        if item_name == f"item[{item_id}]":
            item_name = lookup_item_name(self.data_package, sender_game, item_id)
        return HintEvent(
            receiver_slot=slot_name(self.slot_info, receiver_id),
            sender_slot=slot_name(self.slot_info, sender_id),
            item_name=item_name,
            location_name=lookup_location_name(
                self.data_package,
                sender_game,
                location_id,
            ),
            game=sender_game,
            flags=int(item.get("flags", 0)),
            found=hint_is_found(command),
        )

    def _parse_milestone(
        self,
        command: dict[str, Any],
        kind: MilestoneKind,
    ) -> MilestoneEvent | None:
        if kind not in _VALID_MILESTONE_KINDS:  # pragma: no cover - guarded by caller
            return None

        parts = command.get("data") or []
        slot_id_value = command.get("slot")
        slot_id: int | None
        try:
            slot_id = int(slot_id_value) if slot_id_value is not None else None
        except (TypeError, ValueError):
            slot_id = None

        if slot_id is None:
            for part in parts:
                if part.get("type") == "player_id":
                    try:
                        slot_id = int(part.get("text", 0))
                    except (TypeError, ValueError):
                        slot_id = None
                    if slot_id:
                        break

        if not slot_id:
            return None

        text = parse_print_json_text(parts, self.slot_info, self.data_package) or None
        return MilestoneEvent(
            slot_name=slot_name(self.slot_info, slot_id),
            game=slot_game(self.slot_info, slot_id),
            milestone=kind,
            text=text,
        )

    async def run(self, password: str = "") -> None:
        url = f"{self.scheme}://{self.host}:{self.port}"
        async with websockets.connect(url) as socket:
            self._socket = socket
            async for raw_frame in socket:
                previous_seed_name = self.seed_name
                frame_str = raw_frame.decode("utf-8") if isinstance(raw_frame, bytes) else raw_frame
                events = self.feed(frame_str)
                if (
                    self.on_room_info is not None
                    and self.seed_name is not None
                    and self.seed_name != previous_seed_name
                ):
                    await self.on_room_info(self.seed_name)
                if self._needs_connect:
                    await socket.send(json.dumps([build_connect_packet(self.slot_name, password)]))
                    self._needs_connect = False
                if self._needs_data_package:
                    games = [info["game"] for info in self.slot_info.values() if info.get("game")]
                    if games:
                        await socket.send(json.dumps([build_get_data_package_packet(games)]))
                    self._needs_data_package = False
                if self.on_event is not None:
                    for event in events:
                        await self.on_event(event)

    async def close(self) -> None:
        if self._socket is not None:
            await self._socket.close()
