import json
from datetime import date, datetime

import pytest

from metrowest_events import sites
from metrowest_events.build import build
from metrowest_events.cli import run
from metrowest_events.model import load_sources

from .helpers import at, raw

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


def jcc_page(*events):
    cards = "".join(
        f'<article class="event-card"><a class="event-card__category">{kind}</a><a class="event-card__title-link" href="{url}"><h3 class="event-card__title">{title}</h3></a>'
        f'<div class="event-card__day">{day}</div><div class="event-card__time">{hours}</div><div class="event-card__age">{ages}</div></article>'
        for url, title, day, hours, ages, kind, _ in events)
    places = [{"url": e[0], "location": {"address": {"streetAddress": e[6]}}} for e in events]
    return f'<script type="application/ld+json">{json.dumps(places)}</script>{cards}'


def test_jcc_keeps_outings_in_the_building():
    home = SOURCES["jcc"].url
    ours, elsewhere = "333 Nahanton St", "1 Main St"
    swim = ("https://j/swim", "Sensory Swim January 9", "January 9, 2027", "3:00pm - 4:00pm", "", "Swim", ours)
    found, asked, _ = reading("jcc", {
        home: jcc_page(
            swim,
            ("https://j/team", "Swim Team", "January 9, 2027", "12:00am - 11:59pm", "For Ages 6–18", "Swim Team", ours),
            ("https://j/games", "Mah Jongg", "January 9, 2027", "1:00pm - 2:00pm", "For Ages 18–99", "Classes for Adults", ours),
            ("https://j/away", "Hike", "January 9, 2027", "1:00pm - 2:00pm", "", "Families", elsewhere)),
        "https://www.bostonjcc.org/venue/leventhal-sidman-jcc/": jcc_page(
            swim, ("https://j/club", "Club Deposit - 5 Days", "January 10, 2027", "3:00pm - 6:00pm", "For Ages 5–13", "After School", ours),
            ("https://j/art", "Art Day", "January 10, 2027", "1:00pm - 2:00pm", "For Ages 5–8", "Families", ours)),
    })
    assert [(e.title, e.start) for e in found] == [("Sensory Swim", at("2027-01-09T15:00")), ("Art Day", at("2027-01-10T13:00"))]
    assert "Ages 5-8" in found[1].text and len(asked) == 2


def test_puppet_showplace_names_every_show_time():
    show = ('<li><h1><a href="/calendar/{0}">{1}</a></h1> Saturday, January 9, 2027, {2} Puppet Showplace Theater 32 Station Street Brookline, MA, 02445 United States {3}</li>')
    page = "<main><noscript><ul>" + "".join([
        show.format("bear", "Bear Week! | The Bear", "10:30 AM – 3:45 PM", "Jan 9 (Sat) 2027: 10:30 am | 1:00 pm | 3:00pm Recommended for ages 3 - 6"),
        show.format("trip", "Field Trips Available: The Bear", "9:30 AM – 11:30 AM", "You choose the time."),
        show.format("away", "The Fox", "2:00 PM – 3:00 PM", "Jan 9 (Sat) 2027: 2:00 pm At a theater in Cambridge"),
    ]) + "</ul></noscript></main>"
    found, _, _ = reading("puppet-showplace", {SOURCES["puppet-showplace"].url: page})
    assert [(e.title, e.start, e.end) for e in found] == [
        ("Bear Week: The Bear (10:30 AM, 1 PM and 3 PM)", at("2027-01-09T10:30"), at("2027-01-09T15:45"))]
    assert "ages 3 - 6" in found[0].text


def test_charles_river_museum_skips_evenings_and_reads_a_page_once():
    home = SOURCES["charles-river-museum"].url
    item = ('<div class="summary-item-record-type-event"><a class="summary-title-link" href="/events-list/{0}">{0}</a>'
            '<time class="summary-metadata-item--date">January 9, 2027</time><span class="event-time-12hr">{1}</span></div>')
    pages = {home: item.format("robots", "10:30 AM – 1:00 PM") + item.format("talk", "7:00 PM – 8:00 PM"),
             "https://www.charlesrivermuseum.org/events-list/robots": '<nav>Families</nav><article class="eventitem">Fun for kids</article>'}
    found, _, body = reading("charles-river-museum", pages)
    assert [(e.title, e.text) for e in found] == [("robots", "Fun for kids")]
    assert reading("charles-river-museum", pages, body)[1] == [home]


def test_a_calendar_full_of_other_things_gives_only_its_family_events():
    church = next(s for s in load_sources() if s.id == "fuusn")
    room = "FUUSN-1-Hall (180) [Projector]"
    events = build([(church, [raw("Worship Service", location=room), raw("Community Breakfast", "Kids eat free", location=room)])], date(2027, 1, 5))
    assert [(e.title, e.venue, e.town) for e in events] == [("Community Breakfast", "FUUSN", "Newton")]


def test_a_school_calendar_gives_only_its_shows_and_concerts():
    school = next(s for s in load_sources() if s.id == "newton-north")
    entries = [
        raw("Theatre Ink-Lost and Found", "Written by our seniors", location="Little Theatre", start="2027-01-15T19:30", end="2027-01-15T22:00", url=None),
        raw("Student Improv 2026", location="", start="2027-01-16T19:30", end="2027-01-16T21:30", url=None),
        raw("Second Thursday Concert", location="The Cooper Center for Active Living, 345 Walnut Street", start="2027-01-17T16:30", end="2027-01-17T17:30"),
        raw("Talent Show Rehearsals", location="Auditorium", start="2027-01-16T16:00", end="2027-01-16T17:30"),
        raw("Jazz Concert", location="Auditorium", start="2027-01-15T10:20", end="2027-01-15T11:10"),
        raw("11th Grade Night", location="Auditorium", start="2027-01-15T18:30", end="2027-01-15T20:00"),
    ]
    found = build([(school, entries)], date(2027, 1, 12))
    assert [(e.title, e.venue) for e in found] == [
        ("Theatre Ink: Lost and Found", "Newton North High School"), ("Student Improv", "Newton North High School"),
        ("Second Thursday Concert", "Cooper Center for Active Living")]
    assert found[0].url == school.home and found[0].ages is None and found[0].address


def test_book_shop_of_needham():
    def page(name, start, status):
        return ('<script type="application/ld+json">{"@type":"Event","name":"%s","description":"Stories.","startDate":"%s","endDate":null,'
                '"eventStatus":"https://schema.org/%s","location":{"name":"The Book Shop of Needham","address":"283 Chestnut St, Needham, MA 02492, USA"}}</script>'
                % (name, start, status))

    base = "https://www.thebookshopofneedham.com/events-1/"
    entry = "<url><loc>" + base + "{}</loc><lastmod>{}</lastmod></url>"
    pages = {
        SOURCES["book-shop-of-needham"].url: entry.format("storytime-sundays", "2026-12-28") + entry.format("kids-signing", "2026-12-20")
        + entry.format("storytime-sundays/form", "2026-12-28") + entry.format("an-evening-with-an-author", "2026-12-28") + entry.format("storytime-old", "2026-05-01"),
        base + "storytime-sundays": page("Storytime Sundays", "2027-01-10T16:00:00Z", "EventScheduled"),
        base + "kids-signing": page("Kids signing", "2026-12-19T10:00:00-05:00", "EventCancelled"),
    }
    found, visited, body = reading("book-shop-of-needham", pages)
    assert [(e.title, e.start.hour) for e in found] == [("Storytime Sundays", 11)]
    assert len(visited) == 3
    assert len(reading("book-shop-of-needham", pages, body)[1]) == 1


def test_mosesian():
    home = SOURCES["mosesian"].url
    def item(name, start, end):
        return (f'<div class="sugar-calendar-event-list-block__gridview__event"><h4><a href="/events/{name}/">{name}</a></h4>'
                f'<time datetime="{start}">x</time><time datetime="{end}">x</time></div>')
    pages = {home: item("lights", "2027-01-16T17:00:00", "2027-01-16T18:30:00") + item("exhibit", "2027-01-08T12:00:00", "2027-02-08T18:00:00"),
             "https://www.mosesianarts.org/events/lights/": '<nav>Children</nav><meta property="og:description" content="A lantern parade.">'}
    found, _, body = reading("mosesian", pages)
    assert [(e.title, e.text, e.start.hour) for e in found] == [("lights", "A lantern parade. For families.", 17)]
    assert reading("mosesian", pages, body)[1] == [home]


def test_watertown_news():
    article = "https://watertownmanews.com/2027/01/07/weekend-fun/"
    pages = {
        SOURCES["watertown-news"].url: f"<rss><channel><item><title>T</title><link>{article}</link></item></channel></rss>",
        article: '<p class="wp-block-paragraph">Happy weekend</p>'
        '<p class="wp-block-paragraph">CONCERT FOR LITTLE ONES<br>Sunday, Jan. 10, 2-3 p.m.<br>Library, 123 Main St.</p><p class="wp-block-paragraph">For ages 3 to 8.</p>'
        '<p class="wp-block-paragraph">WRONG DAY<br>Monday, Jan. 10, 2-3 p.m.<br>Library, 123 Main St.</p>'
        '<p class="wp-block-paragraph">A FILM<br>Various times<br>Library, 123 Main St.</p>',
    }
    found, _, body = reading("watertown-news", pages)
    assert [(e.title, e.text, e.start.isoformat()[:16], e.end.hour) for e in found] == [("Concert for Little Ones", "For ages 3 to 8.", "2027-01-10T14:00", 15)]
    assert len(reading("watertown-news", pages, body)[1]) == 1
