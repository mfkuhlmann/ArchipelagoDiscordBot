"""Typed domain events flowing from Archipelago to Discord."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

MilestoneKind = Literal["goal", "release", "collect"]
EventKind = Literal["item", "goal", "release", "collect", "hint"]


@dataclass(frozen=True, slots=True)
class UnlockEvent:
    receiver_slot: str
    sender_slot: str
    item_name: str
    location_name: str
    game: str
    flags: int


@dataclass(frozen=True, slots=True)
class MilestoneEvent:
    slot_name: str
    game: str
    milestone: MilestoneKind
    text: str | None = None


@dataclass(frozen=True, slots=True)
class HintEvent:
    receiver_slot: str
    sender_slot: str
    item_name: str
    location_name: str
    game: str
    flags: int
    found: bool = False


APDomainEvent = UnlockEvent | MilestoneEvent | HintEvent
