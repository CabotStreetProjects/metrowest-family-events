import json
from datetime import date, datetime

import pytest

from metrowest_events import sites
from metrowest_events.build import build
from metrowest_events.cli import run
from metrowest_events.model import load_sources

from .helpers import at

FIRST, LAST = date(2027, 1, 1), date(2027, 1, 17)
SOURCES = {s.format: s for s in load_sources()}


def reading(format, pages, before=None):
    """Read a site whose pages are given as {address: page}. Returns the events and what was asked for."""
    asked = []

    def visit(url, form=None):
        asked.append(url)
        return pages[url]

    source = SOURCES[format]
    body = sites.read(source, before, FIRST, LAST, visit)
    return sites.events(body, FIRST, LAST), asked, body


def test_coolidge():
    home = SOURCES["coolidge"].url
    card = '<div class="film-card"><h2><a class="film-card__link" href="{}">{}</a></h2><span class="datepicker__date">{}</span></div>'
    listing = (
        card.format("/films/frozen", "Frozen", "1/9") + card.format("/films/later", "Later", "2/6") + card.format("/events/magic", "Magic", "1/3")
        + "<p>Tickets are $15.50 for adults and $12.50 for children for live acts and $11.50 for adults and $9.50 for children for all films.</p>"
    )
    show = ('<main>{}<div class="film-showtime-list"><span class="datepicker__date">{}</span><span class="showtime-ticket__time">10:30am</span>'
            '<span class="datepicker__date">2/28</span><span class="showtime-ticket__time">1:00pm</span></div></main>')
    found, asked, _ = reading("coolidge", {
        home: listing,
        "https://coolidge.org/films/frozen": show.format("Runtime 1hr 42mins", "1/09"),
        "https://coolidge.org/events/magic": show.format("Recommended for ages 2+", "1/03"),
    })
    assert len(asked) == 3  # a show outside the window is not opened
    assert [(e.title, e.start, e.end) for e in found] == [
        ("Frozen", at("2027-01-09T10:30"), at("2027-01-09T12:12")), ("Magic", at("2027-01-03T10:30"), None)]
    assert "$9.50 child, $11.50 adult" in found[0].text and "ages 3 to 10" in found[0].text
    assert "$12.50 child" in found[1].text and "ages 2+" in found[1].text


def scandinavian_page(title, when, text):
    return (f'<h3 class="slider_title_bottom">{title}</h3><div class="header-column-r"><h2><span>{when}</span></h2></div>'
            f'<div class="container mt40">{text}</div>')


def test_scandinavian_center_takes_family_events_and_reads_a_page_once():
    base = "https://scandicenter.org/event/"
    pages = {
        base + "story": scandinavian_page("Bilingual Storytime", "Saturday, January 9th | 11am - 12pm", "All ages are welcome! | free | please RSVP"),
        base + "film": scandinavian_page("Screening: Weightless", "Saturday, January 9th | 1pm", "A film about children at a health camp"),
        base + "knit": scandinavian_page("Nordic Knit", "2nd Saturday of every month, 10am-12pm", "For the whole family"),
        base + "wrong": scandinavian_page("Kids' Craft", "Sunday, January 9th | 1pm", "For kids"),
    }
    entry = "<url><loc><![CDATA[{}]]></loc><lastmod><![CDATA[{}]]></lastmod></url>"
    sitemap = "".join(entry.format(url, "2026-12-20T00:00:00+00:00") for url in pages) + entry.format(base + "old", "2025-01-01T00:00:00+00:00")
    pages[SOURCES["scandinavian"].url] = sitemap
    found, asked, body = reading("scandinavian", pages)
    assert [(e.title, e.start, e.end) for e in found] == [("Bilingual Storytime", at("2027-01-09T11:00"), at("2027-01-09T12:00"))]
    assert len(asked) == 5
    event = build([(SOURCES["scandinavian"], found)], date(2026, 12, 28))[0]
    assert (event.town, event.price["kind"], event.ages) == ("Newton", "free", (0, None))
    again, asked, _ = reading("scandinavian", pages, body)
    assert again == found and len(asked) == 1


def test_my_gym_uses_the_time_shown_on_the_page():
    home = SOURCES["my-gym"].url
    page = ('<div class="camptemplate" id="camptemplate_7"><div class="one-half-card"><h2>2027 Glow Party</h2></div>'
            '<div class="camp-ages">Dates January 8, 2027</div><div class="camp-ages">Ages 6mos to 9yrs 11mos</div>'
            '<div id="available_7"><div class="card-content">1 Session : $15.00 per Session</div></div></div>')
    times = json.dumps({"Data": [{"Start": "2027-01-08T12:00:00Z", "StartEndStr": "Jan 08, 2027 5:00PM-6:00PM"}]})
    found, _, _ = reading("my-gym", {home: page, "https://www.mygym.com/Event/ReadEventId?classTemplateId=7": times})
    event = build([(SOURCES["my-gym"], found)], date(2026, 12, 28))[0]
    assert (event.title, event.start, event.end) == ("Glow Party", at("2027-01-08T17:00"), at("2027-01-08T18:00"))
    assert (event.ages, event.price["from"]) == ((0, 9), 15.0)


def test_cinema_shows_family_films_only():
    def film(name, rating):
        return {"title": name, "url": name.lower(), "classification": rating, "duration": "90", "sessionTimes": [{"date": "2027-01-09", "time": "4:00pm", "isSoldOut": False}]}

    source = SOURCES["west-newton-cinema"]
    base = source.url.rsplit("/", 1)[0] + "/"
    found, asked, _ = reading("west-newton-cinema", {
        source.url: json.dumps([film("Bear", "PG"), film("Graduate", "PG"), film("War", "R")]),
        base + "bear": json.dumps({"movieData": {"genres": ["Animation"]}}),
        base + "graduate": json.dumps({"movieData": {"genres": ["Drama"]}}),
    })
    assert [(e.title, e.end) for e in found] == [("Bear", at("2027-01-09T17:30"))]
    assert base + "war" not in asked


def test_little_gym_leaves_out_members_only():
    article = ('<article class="uc-event-article"><div class="uc-date-day">9 </div><h3 class="uc-title-span">{}</h3>'
               '<span class="uc-start-time"> 09:15 AM </span><span class="uc-end-time"> 10:00 AM </span></article>')
    page = ('<div class="uc-events-list"><div class="uc-month-divider"><h3>January 2027</h3></div>'
            + article.format("Makeup (Members Only)") + article.format("Open Gym") + "</div>")
    found, _, _ = reading("little-gym", {SOURCES["little-gym"].url: page})
    assert [(e.title, e.start) for e in found] == [("Open Gym", at("2027-01-09T09:15"))]


@pytest.mark.parametrize("format", sites.READERS)
def test_a_changed_page_is_a_failure_not_an_empty_list(format):
    with pytest.raises(Exception):
        reading(format, {SOURCES[format].url: "<html>Just a moment...</html>"})


@pytest.mark.parametrize(
    "text, expected",
    [
        ("Saturday, December 12th | 11am - noon", (datetime(2026, 12, 12, 11), datetime(2026, 12, 12, 12))),
        ("Saturday, December 12th | 12-4pm | Advanced registration required", (datetime(2026, 12, 12, 12), datetime(2026, 12, 12, 16))),
        ("Saturday, February 27 | 1pm", (datetime(2027, 2, 27, 13), None)),
        ("Saturday, December 12th | 10am-2pm in the Kaffestugan", None),
        ("Friday, Saturday, and Sunday January 22, 23, & 24", None),
        ("Next meeting 01/09 | 2nd Saturday of every month, 10am-12pm", None),
        ("Friday, January 9th | 1pm", None),
        ("Saturday, February 30th | 1pm", None),
        ("Saturday, January 9th | 1", None),
        ("", None),
    ],
)
def test_typed_dates_are_read_or_skipped(text, expected):
    assert sites.typed_date(text, date(2027, 1, 1)) == expected


def test_a_site_rests_between_visits_and_keeps_its_events(tmp_path):
    source = SOURCES["my-gym"]
    visits = []
    bundle = json.dumps({"pages": {}, "events": [sites._facts("1", "Glow Party", "For children.", source.venue, source.url, datetime(2027, 1, 8, 17), None)]}).encode()

    def read_sites(due, before, first, last):
        visits.append([s.id for s in due])
        return {s.id: bundle for s in due}

    def go(now):
        run(tmp_path / "public", tmp_path / "state", now, lambda _: {}, [source], read_sites=read_sites)
        return [e["title"] for e in json.loads((tmp_path / "public/events.json").read_text())["events"]]

    assert go(at("2026-12-28T08:00")) == go(at("2026-12-28T12:00")) == go(at("2026-12-28T20:00")) == ["Glow Party"]
    assert len(visits) == 2
