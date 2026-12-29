import json
from datetime import timedelta
from urllib.error import HTTPError

import pytest

from metrowest_events import timely
from metrowest_events.cli import run
from metrowest_events.model import load_sources
from metrowest_events.read import fetch_all, parse, web_url

from .helpers import at, source

NOW = at("2026-12-28T12:00")


def calendar(*titles, status="CONFIRMED"):
    events = "".join(
        f"BEGIN:VEVENT\r\nUID:{t}\r\nDTSTAMP:20261201T000000Z\r\nDTSTART:20270109T150000Z\r\nDTEND:20270109T160000Z\r\n"
        f"SUMMARY:{t}\r\nSTATUS:{status}\r\nLOCATION:Hall\\, 1 Main St\\, Newton\r\nURL:https://example.org/{t}\r\nEND:VEVENT\r\n"
        for t in titles
    )
    return f"BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:test\r\n{events}END:VCALENDAR\r\n".encode()


def go(tmp_path, answer, now=NOW, sources=None, **more):
    sources = sources or [source("a")]
    return run(tmp_path / "public", tmp_path / "state", now, lambda _: answer, sources, **more)


def titles(tmp_path):
    return [e["title"] for e in json.loads((tmp_path / "public/events.json").read_text())["events"]]


def test_publishes_events_and_nothing_private(tmp_path):
    report = go(tmp_path, {"a": calendar("Concert")})
    assert titles(tmp_path) == ["Concert"]
    assert report["weekends"][1]["newtonShare"] == 1
    assert [p.name for p in (tmp_path / "public").iterdir()] == ["events.json"]
    event = json.loads((tmp_path / "public/events.json").read_text())["events"][0]
    assert event["start"] == "2027-01-09T10:00:00-05:00"
    assert "text" not in event


def test_failed_source_keeps_its_events_for_a_day(tmp_path):
    both = [source("a"), source("b")]
    go(tmp_path, {"a": calendar("Concert"), "b": calendar("Parade")}, sources=both)
    broken = {"a": TimeoutError("slow"), "b": calendar("Parade")}
    report = go(tmp_path, broken, NOW + timedelta(hours=5), both)
    assert sorted(titles(tmp_path)) == ["Concert", "Parade"]
    assert [s["ok"] for s in report["sources"]] == [False, True]
    go(tmp_path, broken, NOW + timedelta(hours=25), both)
    assert titles(tmp_path) == ["Parade"]


def test_a_source_that_never_answered_is_not_credited(tmp_path):
    go(tmp_path, {"a": calendar("Concert"), "b": PermissionError("403")}, sources=[source("a"), source("b")])
    feed = json.loads((tmp_path / "public/events.json").read_text())
    assert [s["name"] for s in feed["sources"]] == [source("a").name]


def test_nothing_is_overwritten_when_every_source_fails(tmp_path):
    go(tmp_path, {"a": calendar("Concert")})
    with pytest.raises(RuntimeError):
        go(tmp_path, {"a": TimeoutError()}, NOW + timedelta(hours=30))
    assert titles(tmp_path) == ["Concert"]


def test_an_error_page_is_a_failure_not_an_empty_calendar(tmp_path):
    with pytest.raises(RuntimeError):
        go(tmp_path, {"a": b"<html>Just a moment...</html>"})


def test_cancelled_status_is_followed(tmp_path):
    go(tmp_path, {"a": calendar("Concert", status="CANCELLED")})
    assert titles(tmp_path) == []


def test_one_site_is_read_politely():
    waits = []
    same_host = [source("a"), source("a", priority=2)]
    fetch_all(same_host, fetch_one=lambda s: b"", sleep=waits.append)
    assert waits == [20]


def test_assabet_time_with_shared_half_of_day():
    body = b"""<rss version="2.0"><channel><item><title>Magic</title><guid>g</guid><link>https://example.org/m</link>
    <description><![CDATA[<p>Saturday, January 9, 2027 10:30&mdash;11:15 AM</p><p>Room<br />Library</p><p>Ages 5-12.</p>]]></description>
    <category>Children's Programs</category></item></channel></rss>"""
    [event] = parse(source(format="assabet"), body, at("2027-01-08T00:00").date(), at("2027-01-10T00:00").date())
    assert (event.start, event.end) == (at("2027-01-09T10:30"), at("2027-01-09T11:15"))
    assert event.text == "Ages 5-12."


SITEMAP = b"""<urlset><url><loc>https://e.example.org/event/7/20270109100000</loc><lastmod>1</lastmod></url>
<url><loc>https://e.example.org/event/7/20270110100000</loc><lastmod>1</lastmod></url></urlset>"""
PAGE = b"""<script type="application/ld+json">{"@type":"Event","name":"Open Skate","startDate":"2027-01-09T15:00:00Z",
"endDate":"2027-01-09T16:30:00Z","eventStatus":"https://schema.org/EventScheduled","description":"All ages",
"location":{"name":"Rink","address":{"streetAddress":"1 Main St","addressLocality":"Newton"}}}</script>"""


def test_timely_reads_each_page_once_until_it_changes(tmp_path):
    asked = []

    def get_page(url):
        asked.append(url)
        return PAGE

    sources = [source("t", format="timely", delay=0)]
    go(tmp_path, {"t": SITEMAP}, sources=sources, get_page=get_page)
    go(tmp_path, {"t": SITEMAP}, sources=sources, get_page=get_page)
    assert len(asked) == 1
    assert titles(tmp_path) == ["Open Skate", "Open Skate"]
    go(tmp_path, {"t": SITEMAP.replace(b"<lastmod>1", b"<lastmod>2")}, sources=sources, get_page=get_page)
    assert len(asked) == 2


def test_timely_page_with_quoted_words():
    facts = timely.page_facts(PAGE.replace(b"Open Skate", b"&quot;Skate&quot; &amp; Cocoa"))
    assert facts["title"] == '"Skate" & Cocoa'
    assert facts["minutes"] == 90


def test_timely_stops_when_the_site_struggles():
    many = b"<urlset>" + b"".join(
        b"<url><loc>https://e.example.org/event/%d/20270109100000</loc><lastmod>1</lastmod></url>" % n for n in range(20)) + b"</urlset>"
    asked = []

    def failing(url):
        asked.append(url)
        raise TimeoutError

    day = at("2027-01-09T00:00").date()
    assert timely.refresh(many, {}, day, day, failing) == {}
    assert len(asked) == 5


def test_only_web_links_are_published():
    assert web_url("javascript:alert(1)") is None
    assert web_url("http://example.org/a") == "https://example.org/a"
    assert web_url("https://www.google.com/url?q=https://example.org/a&amp;sa=D") == "https://example.org/a"


def test_source_list_is_valid():
    assert all(s.url.startswith("https://") and s.home.startswith("https://") for s in load_sources())


def test_timely_deleted_pages_do_not_block_the_rest():
    many = b"<urlset>" + b"".join(
        b"<url><loc>https://e.example.org/event/%d/20270109100000</loc><lastmod>1</lastmod></url>" % n for n in range(10, 20)) + b"</urlset>"
    asked = []

    def get_page(url):
        asked.append(url)
        if url < "https://e.example.org/event/17":
            raise HTTPError(url, 404, "Not Found", None, None)
        return PAGE

    day = at("2027-01-09T00:00").date()
    pages = timely.refresh(many, {}, day, day, get_page)
    assert [e.title for e in timely.events(many, pages, day, day)] == ["Open Skate"] * 3
    timely.refresh(many, pages, day, day, get_page)
    assert len(asked) == 10  # deleted pages are not asked for again


def test_timely_reads_another_date_when_one_was_deleted():
    def get_page(url):
        if url.endswith("0109100000"):
            raise HTTPError(url, 404, "Not Found", None, None)
        return PAGE

    pages = timely.refresh(SITEMAP, {}, at("2027-01-09T00:00").date(), at("2027-01-10T00:00").date(), get_page)
    assert pages["7"]["title"] == "Open Skate"
