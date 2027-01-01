"""Turn raw events into the published list: check, merge repeats, keep Newton first."""

from __future__ import annotations

import hashlib
import re
from dataclasses import replace
from datetime import date, datetime, time, timedelta

from . import facts
from .model import TOWNS, ZONE, Event, RawEvent, Source
from .places import locate

# At most three nearby events for every two in Newton keeps Newton at 40% or more.
NEARBY_PER_NEWTON = 3 / 2
WEEKENDS_PUBLISHED = 3  # The app shows two. The third covers a phone that last updated on Sunday night.


def weekends(today: date, count: int = WEEKENDS_PUBLISHED) -> list[tuple[date, date]]:
    """Friday to Sunday, starting with the weekend in progress or the next one."""
    friday = today - timedelta(days=today.weekday() - 4) if today.weekday() >= 4 else today + timedelta(days=4 - today.weekday())
    return [(friday + timedelta(weeks=n), friday + timedelta(weeks=n, days=2)) for n in range(count)]


def make_event(source: Source, raw: RawEvent, spans: list[tuple[date, date]]) -> Event | None:
    """Apply every check. None means the event is not shown."""
    if source.only:
        if not facts.is_wanted(source, raw):
            return None
        raw = replace(raw, title=_programme_title(raw), url=raw.url or source.home)
    title = _clean_title(raw.title)
    if not (title and raw.uid and raw.url) or facts.is_cancelled(raw):
        return None
    words = f"{raw.title}\n{raw.text}"
    ages = facts.ages_of(raw.title) or facts.ages_of(raw.text)
    if source.only and ages is None and "grade" not in ", ".join(raw.tags).lower():
        ages = facts.ages_of(", ".join(raw.tags))
    ages, ages_only = facts.strict_ages(raw.title, raw.text, ages)
    fit = facts.suitability(source, raw, ages)
    if fit is None or (source.families_only and fit != "kids"):
        return None
    place = locate(source, source.venue if source.one_place else raw.location, raw.title)
    if place is None and source.only and source.venue:
        place = locate(source, source.venue, raw.title)  # "Auditorium" is a room at the school
    if place is None:
        return None
    timing = _timing(raw, spans)
    if timing is None:
        return None
    town, venue, address = place
    start, end, all_day = timing
    category = facts.category_of(source, raw)
    kids_program = source.library and fit == "kids"
    return Event(
        id=_event_id(source, raw.uid),
        title=_without_host(title, venue),
        town=town,
        venue=venue,
        address=address,
        start=start,
        end=end,
        all_day=all_day,
        ages=ages,
        price=facts.price_of(raw.title, raw.text, kids_program),
        category=category,
        summary=facts.summary_of(raw, category),
        registration=facts.registration_of(words),
        url=raw.url,
        source=source,
        for_kids=fit == "kids",
        ages_only=ages_only,
    )


def _event_id(source: Source, uid: str) -> str:
    return hashlib.sha256(f"{source.id}\n{uid}".encode()).hexdigest()[:16]


def _clean_title(title: str) -> str:
    title = re.sub(r"^(?:HB|WNC|NB|CB):\s*", "", re.sub(r"\s+", " ", title))
    title = re.sub(r"[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F]", "", title)
    title = re.sub(r",\s*Register$", "", title.strip())
    return title.strip(" -–—:")[:140]


def _programme_title(raw: RawEvent) -> str:
    """Tidy a calendar's shorthand, such as "Theatre Ink-Lost and Found" or last year's date."""
    title = re.sub(r"\s*\(In Person\)", "", raw.title, flags=re.I)
    title = re.sub(r"^(Theatre Ink(?: Musical)?)\s*-\s*", r"\1: ", title)
    title = re.sub(r"\s*[-/]?\s*\b(?:Music Concert|Music Dept)\b\s*-?\s*$", "", title)
    return re.sub(rf"\s*\b(?!{raw.start.year}\b)20\d\d\b", "", title)


def _without_host(title: str, venue: str) -> str:
    """Turn "Newton Free Library: Irish Music" at that library into "Irish Music"."""
    host, colon, rest = title.partition(":")
    return rest.strip() if colon and rest.strip() and host.strip().lower() == venue.lower() else title


def _timing(raw: RawEvent, spans: list[tuple[date, date]]) -> tuple[datetime, datetime | None, bool] | None:
    all_day = not isinstance(raw.start, datetime)
    start = datetime.combine(raw.start, time(), ZONE) if all_day else raw.start
    end = raw.end
    if end is not None and not isinstance(end, datetime):
        end = datetime.combine(end, time(), ZONE)
    if end is not None and end <= start:
        end = None

    if end and start.hour >= 12 and end - start >= timedelta(hours=23) and end.time() == start.time():
        end = None  # "Friday 7 PM to Saturday 7 PM" means two evening shows, not a day-long one
    if end and end - start >= timedelta(hours=23):
        all_day = True
    if not all_day and start.hour < 7:
        # OurNewton once stored a 10 AM opening as 10:00 UTC. Trust the hour only if the text agrees.
        shift = -(start.utcoffset() or timedelta())
        moved = start + shift
        if re.search(rf"\b{moved.hour % 12 or 12}(?::{moved.minute:02d})?\s*a\.?m", raw.text, re.I):
            start, end = moved, end + shift if end else None
        else:
            return None

    last_day = (end - timedelta(microseconds=1)).date() if end else start.date()
    for friday, sunday in spans:
        if start.date() <= sunday and last_day >= friday:
            if all_day:
                # A long run is listed once per weekend it touches, on its first day there.
                start = max(start, datetime.combine(friday, time(), ZONE))
            elif start.date() < friday:
                return None
            return start, end, all_day
    return None


# --- repeats ----------------------------------------------------------------

_FILLER = {"a", "an", "and", "at", "for", "from", "in", "of", "on", "the", "to", "with", "free", "newton", "library", "s"}


def _title_words(title: str) -> set[str]:
    return set(re.findall(r"[^\W_]+", title.lower().replace("story time", "storytime"))) - _FILLER


def is_same(a: Event, b: Event) -> bool:
    if a.town != b.town or a.start.date() != b.start.date():
        return False
    if not (a.all_day or b.all_day) and abs(a.start - b.start) > timedelta(minutes=30):
        return False
    one, two = _title_words(a.title), _title_words(b.title)
    if not one or not two:
        return a.title.lower() == b.title.lower()
    if a.venue == b.venue or (a.address and _street(a.address) == _street(b.address)):
        if one & two and (a.start, a.end) == (b.start, b.end):
            return True
        place = _title_words(a.venue) | _title_words(b.venue)  # "at Hummingbird Books" says nothing new there
        return _overlap(one, two) >= 0.6 or _overlap(one - place, two - place) >= 0.6
    if a.address and b.address and a.start != b.start:
        return False  # two "Kids Night Out" evenings at two addresses
    return len(one & two) / len(one | two) >= 0.75


def _overlap(one: set[str], two: set[str]) -> float:
    return len(one & two) / min(len(one), len(two)) if one and two else 0.0


def _street(address: str | None) -> str:
    """The number and street name, so "527 Washington St" equals "527 Washington Street"."""
    words = re.findall(r"\w+", (address or "").split(",")[0].lower())
    return " ".join(words[:-1] if len(words) > 2 else words)


def merge(events: list[Event]) -> list[Event]:
    kept: list[Event] = []
    for event in sorted(events, key=lambda e: (e.source.priority, e.start, e.id)):
        # Two entries in one calendar are two events, such as two sessions with similar names.
        match = next((k for k in kept if k.source.id != event.source.id and is_same(k, event)), None)
        if match is None:
            kept.append(event)
            continue
        match.aliases.append(event.id)
        if match.ages is None or match.ages == event.ages:
            match.ages, match.ages_only = event.ages, match.ages_only or event.ages_only
        match.address = match.address or event.address
        if not match.all_day:
            match.end = match.end or event.end
        match.category = match.category or event.category
        match.for_kids = match.for_kids or event.for_kids
        if match.price["kind"] == "unknown":
            match.price = event.price
        if match.registration == "unknown":
            match.registration = event.registration
        if event.source.name not in [match.source.name, *(s.name for s in match.also)]:
            match.also.append(event.source)
    return kept


# --- Newton first -----------------------------------------------------------


def balance(events: list[Event]) -> list[Event]:
    """Keep every Newton event, then nearby ones taken from each town in turn."""
    newton = [e for e in events if e.town == "Newton"]
    room = int(len(newton) * NEARBY_PER_NEWTON)
    queues = {town: _varied([e for e in events if e.town == town]) for town in TOWNS if town != "Newton"}
    nearby: list[Event] = []
    while len(nearby) < room and any(queues.values()):
        for queue in queues.values():
            if queue and len(nearby) < room:
                nearby.append(queue.pop(0))
    return newton + nearby


def _varied(events: list[Event]) -> list[Event]:
    """Order one town's events so a title that repeats over the weekend does not crowd out others."""
    seen: dict[str, int] = {}
    ranked = []
    for event in sorted(events, key=lambda e: (e.start, e.id)):
        turn = seen.get(event.title, 0)
        seen[event.title] = turn + 1
        ranked.append((turn, event.start, event.id, event))
    return [item[-1] for item in sorted(ranked, key=lambda item: item[:3])]


def build(raw_by_source: list[tuple[Source, list[RawEvent]]], today: date) -> list[Event]:
    spans = weekends(today)
    passed = [
        event
        for source, raws in raw_by_source
        for raw in raws
        if (event := make_event(source, raw, spans)) is not None
    ]
    merged = merge(list({event.id: event for event in passed}.values()))
    chosen: list[Event] = []
    for friday, sunday in spans:
        chosen += balance([e for e in merged if friday <= e.start.date() <= sunday])
    return sorted(chosen, key=lambda e: (e.start, e.town != "Newton", e.title))
