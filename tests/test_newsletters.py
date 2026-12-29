"""Check the hand-kept newsletter files, which are public, before they are read."""

import re
from datetime import datetime
from pathlib import Path

import icalendar
import pytest

from metrowest_events.build import make_event
from metrowest_events.model import Source, load_sources
from metrowest_events.read import parse

FOLDER = Path(__file__).parent.parent / "newsletters"
FILES = sorted(FOLDER.glob("*.ics"))
RAW = "https://raw.githubusercontent.com/CabotStreetProjects/metrowest-family-events/main/newsletters/"
# Mailing services put the subscriber's identity in their links.
TRACKED = re.compile(r"list-manage\.com|eepurl\.com|constantcontact|ctctcdn|rs6\.net|mailchi\.mp|sendgrid|utm_|[?&](?:e|eid|mc_eid|mc_cid)=", re.I)


@pytest.mark.parametrize("path", FILES, ids=lambda p: p.stem)
def test_newsletter_file(path):
    body = path.read_text("utf-8")
    assert "@" not in body, "no email addresses"
    assert not TRACKED.search(body), "link to the organizer's own page"
    assert RAW + path.name in [s.url for s in load_sources()], "add a block to sources.toml"
    seen = set()
    for item in icalendar.Calendar.from_ical(body).walk("VEVENT"):
        uid = str(item["UID"])
        assert uid.startswith(path.stem + "-") and uid not in seen
        seen.add(uid)
        assert isinstance(item["DTSTART"].dt, datetime), "state the time"
        assert item["DTSTART"].dt.tzinfo, "state the time zone"
        assert str(item["SUMMARY"]) and str(item["LOCATION"]) and str(item["URL"]).startswith("https://")


def test_every_newsletter_source_has_a_file():
    names = [s.url.removeprefix(RAW) for s in load_sources() if s.url.startswith(RAW)]
    assert set(names) == {p.name for p in FILES}


def test_the_example_passes_the_checks():
    example = re.search(r"```\n(.*?)```", (FOLDER / "README.md").read_text("utf-8"), re.S)[1]
    body = f"BEGIN:VCALENDAR\nVERSION:2.0\nPRODID:x\n{example}END:VCALENDAR\n".replace("\n", "\r\n").encode()
    source = Source("example-cafe", "Example Cafe", "https://example.com", RAW + "example-cafe.ics", "ics", 60, "mixed", "Newton")
    day = datetime(2027, 1, 9).date()
    (raw,) = parse(source, body, day, day)
    event = make_event(source, raw, [(day, day)])
    assert (event.town, event.ages, event.price["kind"], event.start.hour) == ("Newton", (3, 8), "paid", 10)
