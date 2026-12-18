"""Typed shapes for FPL API payloads and small shared enums.

Only the keys the app reads are declared (``total=False``): the API adds
fields every season and we should not break when it does.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Any, TypedDict


class Event(TypedDict, total=False):
    id: int
    name: str
    deadline_time: str
    finished: bool
    is_current: bool
    is_next: bool
    chip_plays: list[dict[str, Any]]


class Team(TypedDict, total=False):
    id: int
    code: int
    name: str
    short_name: str
    strength: int


class Element(TypedDict, total=False):
    id: int
    web_name: str
    first_name: str
    second_name: str
    team: int
    element_type: int
    now_cost: int
    status: str
    chance_of_playing_next_round: int | None
    news: str
    photo: str
    minutes: int
    total_points: int
    ep_next: str
    form: str
    selected_by_percent: str
    transfers_in_event: int
    transfers_out_event: int


class Bootstrap(TypedDict, total=False):
    events: list[Event]
    teams: list[Team]
    elements: list[Element]
    total_players: int


class Entry(TypedDict, total=False):
    id: int
    name: str
    player_first_name: str
    player_last_name: str
    started_event: int
    summary_overall_points: int
    summary_overall_rank: int | None
    last_deadline_bank: int
    last_deadline_value: int
    leagues: dict[str, Any]


class GWHistory(TypedDict, total=False):
    event: int
    points: int
    total_points: int
    rank: int | None
    overall_rank: int | None
    bank: int
    value: int
    event_transfers: int
    event_transfers_cost: int
    points_on_bench: int


class ChipPlay(TypedDict):
    name: str
    time: str
    event: int


class EntryHistory(TypedDict, total=False):
    current: list[GWHistory]
    past: list[dict[str, Any]]
    chips: list[ChipPlay]


class Pick(TypedDict, total=False):
    element: int
    position: int
    multiplier: int
    is_captain: bool
    is_vice_captain: bool


class Picks(TypedDict, total=False):
    active_chip: str | None
    entry_history: GWHistory
    picks: list[Pick]


class Horizon(StrEnum):
    """Prediction horizon used across pages (replaces 'Next GW' strings)."""

    NEXT_GW = "next"
    NEXT_5 = "next5"

    @property
    def column(self) -> str:
        """The players-frame column holding predictions for this horizon."""
        return "pred_next" if self is Horizon.NEXT_GW else "pred_next5"

    @property
    def label(self) -> str:
        return "Next GW" if self is Horizon.NEXT_GW else "Next 5 GWs"

    @property
    def short(self) -> str:
        return "next GW" if self is Horizon.NEXT_GW else "5 GWs"

    @classmethod
    def from_label(cls, label: str | None, default: Horizon | None = None) -> Horizon:
        for h in cls:
            if h.label == label:
                return h
        return default or cls.NEXT_GW
