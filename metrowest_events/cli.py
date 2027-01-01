"""Read every source once and write the files the app downloads.

    python -m metrowest_events.cli --out ./public --state ./state
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import sys
import time
import zlib
from datetime import datetime, timedelta
from pathlib import Path

from . import sites, timely
from .build import build, weekends
from .facts import group_of
from .model import ZONE, Event, Source, load_sources
from .read import fetch_all, get, parse

FORMAT_VERSION = 1
KEEP_FAILED_SOURCE = timedelta(hours=24)


def _ages(event: Event) -> dict | None:
    if not event.ages:
        return None
    # "only" is there when the source turns other ages away, not when it suggests an age.
    return {"min": event.ages[0], "max": event.ages[1]} | ({"only": True} if event.ages_only else {})


def as_json(event: Event, checked: dict[str, str]) -> dict:
    return {
        "id": event.id,
        "aliases": sorted(set(event.aliases)),
        "title": event.title,
        "summary": event.summary,
        "category": event.category,
        "group": group_of(event.category, event.title, event.summary),
        "start": event.start.isoformat(),
        "end": event.end.isoformat() if event.end else None,
        "allDay": event.all_day,
        "town": event.town,
        "venue": event.venue,
        "address": event.address,
        "ages": _ages(event),
        "price": event.price,
        "registration": event.registration,
        "url": event.url,
        "source": event.source.name,
        "alsoListedBy": [name for name in dict.fromkeys(s.name for s in event.also) if name != event.source.name],
        "checkedAt": checked[event.source.id],
    }


def run(out: Path, state_dir: Path, now: datetime, fetcher=fetch_all, sources: list[Source] | None = None, get_page=get, read_sites=sites.read_all) -> dict:
    """Refresh the list. Returns the status report.

    Only `out` is for publishing. `state_dir` holds copies of source text and must stay private.
    """
    sources = sources or [s for s in load_sources() if not s.paused]
    out.mkdir(parents=True, exist_ok=True)
    state_dir.mkdir(parents=True, exist_ok=True)
    old = _load(state_dir / "sources.json")
    first, last = weekends(now.date())[0][0], weekends(now.date())[-1][1]
    stamp = now.isoformat(timespec="seconds")

    # A site read a few hours ago is not asked again yet. Its last answer still counts.
    resting = {s.id for s in sources if s.id in old and "failingSince" not in old[s.id] and now - datetime.fromisoformat(old[s.id]["readAt"]) < timedelta(hours=s.every - 0.5)}
    due = [s for s in sources if s.id not in resting]
    websites = [s for s in due if s.format in sites.READERS]
    responses = fetcher([s for s in due if s not in websites])
    if websites:
        bundles = {s.id: _unpack(old[s.id]["body"]) for s in websites if s.id in old}
        responses |= read_sites(websites, bundles, first, last)
    state, status, raws, checked = {}, [], [], {}
    for source in sources:
        before = old.get(source.id, {})
        problem = None
        if source.id in resting:
            found = _read(source, _unpack(before["body"]), first, last, state_dir, None)
            state[source.id] = before
            raws.append((source, found))
            checked[source.id] = before["readAt"]
            status.append({"id": source.id, "name": source.name, "ok": True, "readAt": before["readAt"], "found": len(found), "problem": None})
            continue
        try:
            answer = responses[source.id]
            if isinstance(answer, Exception):
                raise answer
            found = _read(source, answer, first, last, state_dir, get_page)
            if not found and before.get("count", 0) >= 3 and "failingSince" not in before:
                raise ValueError("the calendar is suddenly empty")
            read_at = stamp
            state[source.id] = {"readAt": stamp, "count": len(found), "body": _pack(answer)}
        except Exception as error:
            problem = f"{type(error).__name__}: {error}"[:200]
            found, read_at = [], before.get("readAt")
            if before:
                state[source.id] = {**before, "failingSince": before.get("failingSince", stamp)}
                if now - datetime.fromisoformat(before["readAt"]) <= KEEP_FAILED_SOURCE:
                    found = _read(source, _unpack(before["body"]), first, last, state_dir, None)
        raws.append((source, found))
        checked[source.id] = read_at or stamp
        status.append({"id": source.id, "name": source.name, "ok": problem is None, "readAt": read_at, "found": len(found), "problem": problem})

    events = build(raws, now.date())
    working = sum(item["ok"] for item in status)
    if not working:
        raise RuntimeError("No source could be read, so the published list was left alone")

    feed = {
        "version": FORMAT_VERSION,
        "generatedAt": stamp,
        "timeZone": "America/New_York",
        "sources": _credits([source for source, found in raws if found]),
        "events": [as_json(event, checked) for event in events],
    }
    _save(out / "events.json", feed)
    _save(state_dir / "sources.json", state)
    report = {"generatedAt": stamp, "sources": status, "weekends": _share(events, now)}
    _save(state_dir / "status.json", report)
    return report


def _read(source: Source, body: bytes, first, last, state_dir: Path, get_page):
    if source.format in sites.READERS:
        return sites.events(body, first, last)
    if source.format != "timely":
        return parse(source, body, first, last)
    store = state_dir / f"pages-{source.id}.json"
    pages = _load(store)
    if get_page:

        def polite(url: str) -> bytes:
            time.sleep(source.delay)
            return get_page(url)

        pages = timely.refresh(body, pages, first, last, polite)
        _save(store, pages)
    return timely.events(body, pages, first, last)


def _credits(sources: list[Source]) -> list[dict]:
    names: dict[str, str] = {}
    for source in sources:
        names.setdefault(source.name, source.home)
    return [{"name": name, "home": home} for name, home in names.items()]


def _share(events: list[Event], now: datetime) -> list[dict]:
    rows = []
    for friday, sunday in weekends(now.date()):
        inside = [e for e in events if friday <= e.start.date() <= sunday]
        newton = sum(e.town == "Newton" for e in inside)
        rows.append({"friday": friday.isoformat(), "events": len(inside), "newton": newton,
                     "newtonShare": round(newton / len(inside), 2) if inside else None})
    return rows


def _pack(body: bytes) -> str:
    return base64.b64encode(zlib.compress(body, 9)).decode()


def _unpack(value: str) -> bytes:
    return zlib.decompress(base64.b64decode(value))


def _load(path: Path) -> dict:
    return json.loads(path.read_text("utf-8")) if path.exists() else {}


def _save(path: Path, value: dict) -> None:
    """Replace the file in one step, so a reader never sees half a list."""
    draft = path.with_suffix(".tmp")
    draft.write_text(json.dumps(value, ensure_ascii=False, indent=1) + "\n", "utf-8")
    os.replace(draft, path)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path, default=Path("public"), help="folder to write events.json into")
    parser.add_argument("--state", type=Path, default=Path("state"), help="private folder kept between runs")
    options = parser.parse_args()
    report = run(options.out, options.state, datetime.now(ZONE))
    for item in report["sources"]:
        print(f"{'ok  ' if item['ok'] else 'FAIL'} {item['id']:28} {item['found']:4} {item['problem'] or ''}")
    for row in report["weekends"]:
        print(f"{row['friday']}: {row['events']} events, {row['newton']} in Newton, share {row['newtonShare']}")
    sys.exit(0 if all(item["ok"] for item in report["sources"]) else 2)


if __name__ == "__main__":
    main()
