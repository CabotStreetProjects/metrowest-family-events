"""Fetch each source and turn it into dated raw events."""

from __future__ import annotations

import html
import re
import time
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from urllib.parse import parse_qs, urlsplit

import icalendar
import recurring_ical_events

from .model import ZONE, RawEvent, Source

USER_AGENT = "MetroWestFamilyActivities/0.1 (event calendar reader)"
MAX_BYTES = 20_000_000


def fetch(source: Source) -> bytes:
    return get(source.url)


def get(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=60) as response:
        body = response.read(MAX_BYTES + 1)
    if len(body) > MAX_BYTES:
        raise ValueError("response is too large")
    return body


def fetch_all(sources: list[Source], fetch_one=fetch, sleep=time.sleep) -> dict[str, bytes | Exception]:
    """Read different sites side by side, and one site's feeds one at a time with its delay."""
    by_host: dict[str, list[Source]] = {}
    for source in sources:
        by_host.setdefault(urlsplit(source.url).netloc, []).append(source)

    def read_host(group: list[Source]) -> dict[str, bytes | Exception]:
        results: dict[str, bytes | Exception] = {}
        for index, source in enumerate(group):
            if index:
                sleep(source.delay)
            try:
                results[source.id] = fetch_one(source)
            except Exception as error:  # one broken site must not stop the others
                results[source.id] = error
        return results

    merged: dict[str, bytes | Exception] = {}
    with ThreadPoolExecutor(max_workers=max(1, len(by_host))) as pool:
        for result in pool.map(read_host, by_host.values()):
            merged.update(result)
    return merged


def parse(source: Source, body: bytes, first: date, last: date) -> list[RawEvent]:
    """Return the occurrences that touch the days from `first` to `last`, both included."""
    if source.format == "ics":
        return _parse_ics(body, first, last)
    if source.format == "assabet":
        return _parse_assabet(body, first, last)
    raise ValueError(f"Unknown format: {source.format}")


def plain_text(value: str) -> str:
    value = re.sub(r"<br\s*/?>|</p>|</li>|</div>", "\n", value, flags=re.I)
    value = html.unescape(re.sub(r"<[^>]+>", " ", value)).replace("\xa0", " ")
    return re.sub(r"[ \t]+", " ", value).strip()


def web_url(value: str | None) -> str | None:
    """Accept only web links, and unwrap links that Google Calendar has wrapped."""
    if not value:
        return None
    value = html.unescape(value.strip())
    parts = urlsplit(value)
    if parts.netloc == "www.google.com" and parts.path == "/url":
        value = parse_qs(parts.query).get("q", [""])[0]
        parts = urlsplit(value)
    if parts.scheme == "http":
        value = "https" + value[4:]
    return value if parts.scheme in ("http", "https") and parts.netloc else None


def _first_link(value: str) -> str | None:
    match = re.search(r"""href=["']([^"']+)["']""", value) or re.search(r"(https?://[^\s<>\"']+)", value)
    return web_url(match.group(1)) if match else None


def _parse_ics(body: bytes, first: date, last: date) -> list[RawEvent]:
    calendar = icalendar.Calendar.from_ical(body)
    if calendar.name != "VCALENDAR":
        raise ValueError("not a calendar")
    events = []
    begin = datetime.combine(first, datetime.min.time(), ZONE)
    for item in recurring_ical_events.of(calendar).between(begin, begin + (last - first) + timedelta(days=1)):
        if str(item.get("STATUS", "")).upper() == "CANCELLED":
            continue
        start = _local(item["DTSTART"].dt)
        end = _local(item["DTEND"].dt) if "DTEND" in item else None
        uid = str(item.get("UID", ""))
        if "RECURRENCE-ID" in item:
            # Name a repeat by the slot it was first planned for, so a moved date keeps its identity.
            planned = _local(item["RECURRENCE-ID"].dt)
            uid += "@" + planned.strftime("%Y%m%d")
        description = str(item.get("DESCRIPTION", ""))
        events.append(
            RawEvent(
                uid=uid,
                title=plain_text(str(item.get("SUMMARY", ""))),
                text=plain_text(description),
                location=plain_text(str(item.get("LOCATION", ""))),
                url=web_url(str(item["URL"])) if "URL" in item else _first_link(description),
                tags=_tags(item.get("CATEGORIES")),
                start=start,
                end=end,
            )
        )
    return events


def _local(value: datetime | date) -> datetime | date:
    if not isinstance(value, datetime):
        return value
    return value.replace(tzinfo=ZONE) if value.tzinfo is None else value.astimezone(ZONE)


def _tags(value) -> list[str]:
    if value is None:
        return []
    groups = value if isinstance(value, list) else [value]
    return [str(tag).strip() for group in groups for tag in group.cats if str(tag).strip()]


_ASSABET_TIME = re.compile(
    r"(\w+ \d{1,2}, \d{4})\s+(\d{1,2}:\d{2})\s*(AM|PM)?\s*[—–-]\s*(\d{1,2}:\d{2})\s*(AM|PM)", re.I
)


def _parse_assabet(body: bytes, first: date, last: date) -> list[RawEvent]:
    if b"<!DOCTYPE" in body[:2000] or b"<!ENTITY" in body:
        raise ValueError("not a plain RSS file")
    root = ET.fromstring(body)
    if root.tag != "rss":
        raise ValueError("not an RSS file")
    events = []
    for item in root.iter("item"):
        paragraphs = [plain_text(p) for p in re.split(r"</p>", item.findtext("description") or "")]
        paragraphs = [p for p in paragraphs if p]
        match = _ASSABET_TIME.search(paragraphs[0]) if paragraphs else None
        if not match:
            continue
        day, begin, begin_half, finish, finish_half = match.groups()
        end = datetime.strptime(f"{day} {finish} {finish_half}", "%B %d, %Y %I:%M %p").replace(tzinfo=ZONE)
        start = datetime.strptime(f"{day} {begin} {begin_half or finish_half}", "%B %d, %Y %I:%M %p").replace(tzinfo=ZONE)
        if not first <= start.date() <= last:
            continue
        link = web_url(item.findtext("link"))
        events.append(
            RawEvent(
                uid=item.findtext("guid") or link or "",
                title=plain_text(item.findtext("title") or ""),
                text="\n".join(paragraphs[2:]),
                location=paragraphs[1] if len(paragraphs) > 1 else "",
                url=link,
                tags=[c.text for c in item.findall("category") if c.text],
                start=start,
                end=end,
            )
        )
    return events
