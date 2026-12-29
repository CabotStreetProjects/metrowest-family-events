"""Read a Timely calendar that has no feed switched on.

Its sitemap lists every event with its local start time and when it last changed.
Each event page carries the facts as schema.org data. Pages are kept between runs
and read again only when the sitemap says they changed.
"""

from __future__ import annotations

import html
import json
import re
from datetime import date, datetime, timedelta
from urllib.error import HTTPError

from .model import ZONE, RawEvent

_ENTRY = re.compile(r"<loc>(https://[^<]+/event/(\d+)/(\d{14}))</loc>\s*<lastmod>([^<]+)</lastmod>")
_DATA = re.compile(r"<script[^>]*application/ld\+json[^>]*>(.*?)</script>", re.S)
PAGES_PER_RUN = 150


def listed(sitemap: bytes, first: date, last: date) -> list[tuple[str, str, datetime, str]]:
    """Return (event id, page, local start, last change), soonest first."""
    text = sitemap.decode("utf-8", "replace")
    if "<urlset" not in text:
        raise ValueError("not a sitemap")
    found = []
    for url, event_id, stamp, changed in _ENTRY.findall(text):
        start = datetime.strptime(stamp, "%Y%m%d%H%M%S").replace(tzinfo=ZONE)
        if first <= start.date() <= last and start.weekday() >= 4:  # Friday to Sunday
            found.append((event_id, html.unescape(url), start, changed))
    return sorted(found, key=lambda item: (item[2], item[0]))


def page_facts(page: bytes) -> dict:
    """Keep only the facts the app needs from an event page."""
    text = page.decode("utf-8", "replace")
    for block in _DATA.findall(text):
        data = json.loads(block, strict=False)
        if not isinstance(data, dict) or data.get("@type") != "Event":
            continue
        place = data.get("location") or {}
        address = place.get("address") or {}
        if isinstance(address, str):
            address = {"streetAddress": address}
        parts = [place.get("name"), address.get("streetAddress"), address.get("addressLocality"), address.get("postalCode")]
        start, end = data.get("startDate"), data.get("endDate")
        minutes = None
        if start and end:
            minutes = int((_instant(end) - _instant(start)).total_seconds() // 60)
        return {
            "title": html.unescape(data.get("name") or ""),
            "text": html.unescape(data.get("description") or ""),
            "location": html.unescape(", ".join(p.strip() for p in parts if p and p.strip())),
            "minutes": minutes if minutes and minutes > 0 else None,
            "cancelled": "Cancelled" in str(data.get("eventStatus")),
        }
    raise ValueError("no event data on the page")


def _instant(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def refresh(sitemap: bytes, pages: dict, first: date, last: date, get_page, limit: int = PAGES_PER_RUN) -> dict:
    """Return the page store with new and changed pages read, dropping events no longer listed."""
    kept: dict = {}
    wanted: dict[str, tuple[str, list[str]]] = {}
    for event_id, url, _, changed in listed(sitemap, first, last):
        known = pages.get(event_id)
        if known:
            kept[event_id] = known
        if known is None or known["changed"] != changed:
            wanted.setdefault(event_id, (changed, []))[1].append(url)
    failures = 0
    for event_id, (changed, urls) in list(wanted.items())[:limit]:
        try:
            kept[event_id] = {**_first_page(urls, get_page), "changed": changed}
            failures = 0
        except Exception:
            failures += 1
            if failures >= 5:  # five in a row: the site is struggling, so leave the rest for the next run
                break
    return kept


def _first_page(urls: list[str], get_page) -> dict:
    """Read an event from the first of its dates that still has a page. An event with none is gone."""
    for url in urls:
        try:
            return page_facts(get_page(url))
        except HTTPError as error:
            if error.code not in (404, 410):
                raise
    return {"title": "", "text": "", "location": "", "minutes": None, "cancelled": True}


def events(sitemap: bytes, pages: dict, first: date, last: date) -> list[RawEvent]:
    found = []
    for event_id, url, start, _ in listed(sitemap, first, last):
        facts = pages.get(event_id)
        if not facts or facts["cancelled"]:
            continue
        end = start + timedelta(minutes=facts["minutes"]) if facts["minutes"] else None
        if end and (end.hour, end.minute) == (23, 59) and end - start < timedelta(hours=23):
            end = None  # Timely fills in 11:59 PM when no end was given
        found.append(
            RawEvent(
                uid=f"{event_id}@{start:%Y%m%d}",
                title=facts["title"],
                text=facts["text"],
                location=facts["location"],
                url=url,
                tags=[],
                start=start,
                end=end,
            )
        )
    return found
