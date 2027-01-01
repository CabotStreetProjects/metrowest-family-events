"""Plain records passed between the steps of the service."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from datetime import date, datetime
from importlib import resources
from zoneinfo import ZoneInfo

ZONE = ZoneInfo("America/New_York")
TOWNS = ("Newton", "Needham", "Waltham", "Wellesley", "Brookline", "Weston", "Watertown")


@dataclass(frozen=True)
class Source:
    id: str
    name: str
    home: str
    url: str
    format: str
    priority: int
    audience: str
    town: str
    library: bool = False
    venue: str | None = None
    category: str | None = None
    wide_area: bool = False
    delay: float = 20
    every: float = 0
    paused: bool = False
    families_only: bool = False
    one_place: bool = False
    only: str | None = None
    skip_tags: str | None = None


@dataclass
class RawEvent:
    """One dated occurrence, as the source states it."""

    uid: str
    title: str
    text: str
    location: str
    url: str | None
    tags: list[str]
    start: datetime | date
    end: datetime | date | None


@dataclass
class Event:
    """One event that passed the checks. `text` is only for matching and is never published."""

    id: str
    title: str
    town: str
    venue: str
    address: str | None
    start: datetime
    end: datetime | None
    all_day: bool
    ages: tuple[int, int | None] | None
    price: dict
    category: str | None
    summary: str
    registration: str
    url: str
    source: Source
    for_kids: bool
    ages_only: bool = False
    aliases: list[str] = field(default_factory=list)
    also: list[Source] = field(default_factory=list)


def load_sources() -> list[Source]:
    raw = resources.files(__package__).joinpath("sources.toml").read_text("utf-8")
    sources = [Source(**item) for item in tomllib.loads(raw)["source"]]
    if len({s.id for s in sources}) != len(sources):
        raise ValueError("Two sources share an id")
    return sources
