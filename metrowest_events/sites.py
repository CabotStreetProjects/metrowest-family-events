"""Read event facts from the websites of places that have no calendar feed.

Each reader turns one site's pages into the same small bundle, which is kept between runs:
    {"events": [facts], "pages": {address: what was read}}
A page that no longer looks as expected raises an error, so a redesign shows up as a failure
and never as a wrong event. A date that does not parse cleanly is skipped, never guessed.
"""

from __future__ import annotations

import http.cookiejar
import json
import re
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta

from bs4 import BeautifulSoup

from .model import ZONE, RawEvent, Source
from .places import town_of
from .read import MAX_BYTES, USER_AGENT


class Visitor:
    """Reads one site under our own name, a page at a time, keeping its cookies for the visit."""

    def __init__(self, delay: float, sleep=time.sleep):
        self._open = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar())).open
        self._delay, self._sleep, self._visited = delay, sleep, False

    def __call__(self, url: str, form: dict | None = None) -> str:
        if self._visited:
            self._sleep(self._delay)
        self._visited = True
        headers = {"User-Agent": USER_AGENT} | ({"X-Requested-With": "XMLHttpRequest"} if form is not None else {})
        data = urllib.parse.urlencode(form).encode() if form is not None else None
        with self._open(urllib.request.Request(url, data=data, headers=headers), timeout=60) as response:
            body = response.read(MAX_BYTES + 1)
        if len(body) > MAX_BYTES:
            raise ValueError("response is too large")
        return body.decode("utf-8", "replace")


def read_all(sources: list[Source], before: dict[str, bytes], first: date, last: date) -> dict[str, bytes | Exception]:
    """Read different sites side by side. `before` holds each site's last bundle."""

    def one(source: Source) -> bytes | Exception:
        try:
            return read(source, before.get(source.id), first, last, Visitor(source.delay))
        except Exception as error:  # one broken site must not stop the others
            return error

    with ThreadPoolExecutor(max_workers=max(1, len(sources))) as pool:
        return dict(zip((s.id for s in sources), pool.map(one, sources)))


def read(source: Source, before: bytes | None, first: date, last: date, visit) -> bytes:
    pages = json.loads(before)["pages"] if before else {}
    found, pages = READERS[source.format](source, pages, first, last, visit)
    return json.dumps({"events": found, "pages": pages}, ensure_ascii=False).encode()


def events(body: bytes, first: date, last: date) -> list[RawEvent]:
    found = []
    for facts in json.loads(body)["events"]:
        start = datetime.fromisoformat(facts["start"]).replace(tzinfo=ZONE)
        end = datetime.fromisoformat(facts["end"]).replace(tzinfo=ZONE) if facts["end"] else None
        if first <= start.date() <= last:
            found.append(RawEvent(**{**facts, "tags": [], "start": start, "end": end}))
    return found


def _facts(uid: str, title: str, text: str, location: str, url: str, start: datetime, end: datetime | None) -> dict:
    return {"uid": uid, "title": title, "text": text, "location": location, "url": url,
            "start": start.isoformat(), "end": end.isoformat() if end else None}


# --- dates and times -------------------------------------------------------

_MONTHS = ("january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december")
_DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")


def nearest(month: int, day: int, today: date) -> date | None:
    """The year is not printed: take the one that puts the date nearest to two months from now."""
    options = []
    for year in (today.year - 1, today.year, today.year + 1):
        try:
            options.append(date(year, month, day))
        except ValueError:
            pass
    return min(options, key=lambda d: abs(d - today - timedelta(days=60)), default=None)


def clock(text: str, half: str | None = None) -> tuple[int, int] | None:
    """"10:30am", "noon" or, when `half` says which, "11"."""
    text = text.strip().lower().replace(".", "")
    if text in ("noon", "midnight"):
        return (12 if text == "noon" else 0), 0
    match = re.fullmatch(r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)?", text)
    if not match or not (match[3] or half) or not 1 <= int(match[1]) <= 12 or int(match[2] or 0) > 59:
        return None
    return int(match[1]) % 12 + (12 if (match[3] or half) == "pm" else 0), int(match[2] or 0)


def _at(day: date, time_of_day: tuple[int, int]) -> datetime:
    return datetime(day.year, day.month, day.day, *time_of_day)


def typed_date(text: str, today: date) -> tuple[datetime, datetime | None] | None:
    """"Saturday, January 9th | 11am - 12pm". The weekday must agree with the date."""
    match = re.fullmatch(r"\s*(\w+),? (\w+) (\d{1,2})(?:st|nd|rd|th)?\s*\|\s*([^|–-]+?)(?:\s*[–-]\s*([^|–-]+?))?\s*(?:\|.*)?", text)
    if not match or match[1].lower() not in _DAYS or match[2].lower() not in _MONTHS:
        return None
    day = nearest(_MONTHS.index(match[2].lower()) + 1, int(match[3]), today)
    if day is None or day.weekday() != _DAYS.index(match[1].lower()):
        return None
    finish = clock(match[5]) if match[5] else None
    if match[5] and finish is None:
        return None
    begin = clock(match[4], "pm" if finish and finish[0] >= 12 else "am" if finish else None)
    if begin is None:
        return None
    start, end = _at(day, begin), _at(day, finish) if finish else None
    return None if end and end <= start else (start, end)


def _words(node) -> str:
    return re.sub(r"\s+", " ", node.get_text(" ", strip=True)) if node else ""


# --- the sites ---------------------------------------------------------------


def coolidge(source: Source, _pages: dict, first: date, last: date, visit):
    """Kids' shows. The list gives dates, and each show's own page gives the times."""
    listing = BeautifulSoup(visit(source.url), "html.parser")
    cards = listing.select("div.film-card")
    if not cards or not listing.select_one(".datepicker__date"):
        raise ValueError("no shows on the page")
    prices = re.search(r"\$([\d.]+) for adults and \$([\d.]+) for children for live acts and \$([\d.]+) for adults and \$([\d.]+) for children for all films", _words(listing))
    found = []
    for card in cards:
        link = card.select_one("h2 a.film-card__link")
        days = [_month_day(_words(d), first) for d in card.select(".datepicker__date")]
        if not link or not days or None in days or max(days) < first or min(days) > last:
            continue
        url = urllib.parse.urljoin(source.url, link["href"])
        page = BeautifulSoup(visit(url), "html.parser")
        words = _words(page.select_one("main") or page)
        is_film = "/films/" in url
        ages = re.search(r"ages? \d+(?:\s*(?:\+|and up|(?:-|–|to)\s*\d+))", words, re.I)
        text = f"{'A film' if is_film else 'A live show'} for children, {ages[0].lower() if ages else 'ages 3 to 10'}."
        if prices:
            text += f" ${prices[4 if is_film else 2]} child, ${prices[3 if is_film else 1]} adult."
        runtime = re.search(r"\b(\d)\s*hrs?\b(?:\s*(\d{1,2})\s*mins?\b)?", words)
        length = timedelta(hours=int(runtime[1]), minutes=int(runtime[2] or 0)) if runtime else None
        day = None
        for item in page.select(".film-showtime-list .datepicker__date, .film-showtime-list .showtime-ticket__time"):
            if "datepicker__date" in item["class"]:
                day = _month_day(_words(item), first)
                continue
            time_of_day = clock(_words(item))
            if day and time_of_day and first <= day <= last:
                start = _at(day, time_of_day)
                found.append(_facts(f"{url}@{start:%Y%m%d%H%M}", _words(link), text, source.venue, url, start, start + length if length else None))
    return found, {}


def _month_day(text: str, today: date) -> date | None:
    match = re.fullmatch(r"(\d{1,2})/(\d{1,2})", text)
    return nearest(int(match[1]), int(match[2]), today) if match else None


_FAMILY = re.compile(r"\bstory ?time\b|\ball ages\b|\bchild(?:ren)?\b|\bkids?\b|\bcrafts? for\b|\bfamil(?:y|ies)\b", re.I)


def scandinavian(source: Source, pages: dict, first: date, last: date, visit):
    """The sitemap says which event pages changed. Only family events are taken from this mixed calendar."""
    entries = re.findall(r"<loc>\s*(?:<!\[CDATA\[)?(https://[^\]<\s]+)(?:\]\]>)?\s*</loc>\s*<lastmod>\s*(?:<!\[CDATA\[)?([^\]<\s]+)", visit(source.url))
    if not entries:
        raise ValueError("not a sitemap")
    recent = (first - timedelta(days=95)).isoformat()
    listed = sorted(((changed, url) for url, changed in entries if changed >= recent and "/exhibit" not in url), reverse=True)
    kept, read_now = {}, 0
    for changed, url in listed:
        if url in pages and pages[url]["changed"] == changed:
            kept[url] = pages[url]
        elif read_now < 40:
            read_now += 1
            page = BeautifulSoup(visit(url), "html.parser")
            title, when = page.select_one("h3.slider_title_bottom"), page.select_one("div.header-column-r h2 span")
            if not title:
                raise ValueError("an event page looks different")
            kept[url] = {"changed": changed, "title": _words(title), "when": _words(when), "text": _words(page.select_one("div.container.mt40"))[:4000]}
    found = []
    for url, page in kept.items():
        times = typed_date(page["when"], first)
        is_family = _FAMILY.search(page["title"]) or _FAMILY.search(page["text"])
        if times and is_family and not re.search(r"\bscreening\b|\bexhibit", page["title"], re.I):
            text = page["text"] + (" Free event." if re.search(r"\|\s*free\b", page["text"], re.I) else "")
            found.append(_facts(f"{url}@{times[0]:%Y%m%d}", page["title"], text, source.venue, url, *times))
    return found, kept


def my_gym(source: Source, _pages: dict, first: date, last: date, visit):
    """The page lists events, and fills in each one's times with a request of its own."""
    page = BeautifulSoup(visit(source.url), "html.parser")
    if not page.select_one(".camptemplate, .camp-description") and "mygym" not in str(page).lower():
        raise ValueError("no event page")
    found = []
    for card in page.select('.camptemplate[id^="camptemplate_"]'):
        number = card["id"].removeprefix("camptemplate_")
        title, ages, rates = _words(card.select_one(".one-half-card h2")), next((w for w in map(_words, card.select(".camp-ages")) if w.startswith("Ages")), ""), _words(card.select_one("[id^=available_] .card-content"))
        if not title or not number.isdigit():
            raise ValueError("an event looks different")
        answer = json.loads(visit(urllib.parse.urljoin(source.url, f"/Event/ReadEventId?classTemplateId={number}"), {"sort": "", "group": "", "filter": ""}))
        for row in answer["Data"] if isinstance(answer, dict) else answer:
            # The "Start" field is hours off. This text is what the page shows.
            times = re.fullmatch(r"(\w{3} \d{2}, \d{4}) (\d{1,2}:\d{2}[AP]M)-(\d{1,2}:\d{2}[AP]M)", row["StartEndStr"].strip())
            if not times:
                continue
            start, end = (datetime.strptime(f"{times[1]} {t}", "%b %d, %Y %I:%M%p") for t in (times[2], times[3]))
            price = re.search(r"\$[\d.]+", rates)
            text = f"For children. {_plain_ages(ages)}." + (f" {price[0]} per child." if price else "")
            found.append(_facts(f"{number}@{start:%Y%m%d%H%M}", re.sub(r"^20\d\d\s+", "", title), text, source.venue, source.url, start, end))
    return found, {}


def _plain_ages(text: str) -> str:
    """"Ages 6mos to 9yrs 11mos" in words the age reader knows."""
    text = re.sub(r"(\d+)\s*yrs?\s*\d+\s*mos?", r"\1 years", text)
    return re.sub(r"(\d+)\s*yrs?\b", r"\1 years", re.sub(r"(\d+)\s*mos?\b", r"\1 months", text))


def west_newton_cinema(source: Source, _pages: dict, first: date, last: date, visit):
    """Family films only: rated G or PG, and listed as family or animation."""
    films = json.loads(visit(source.url))
    if not isinstance(films, list) or not films or "sessionTimes" not in films[0]:
        raise ValueError("the film list looks different")
    found = []
    for film in films:
        shows = [(date.fromisoformat(s["date"][:10]), clock(s["time"])) for s in film["sessionTimes"] if not s.get("isSoldOut")]
        shows = [(day, time_of_day) for day, time_of_day in shows if time_of_day and first <= day <= last]
        if film.get("classification") not in ("G", "PG") or not shows:
            continue
        name = urllib.parse.quote(film["url"])
        details = json.loads(visit(urllib.parse.urljoin(source.url, name)))
        if not re.search(r"family|animat|child", str(details["movieData"].get("genres")), re.I):
            continue
        length = timedelta(minutes=int(film["duration"])) if str(film.get("duration", "")).isdigit() else None
        page = urllib.parse.urljoin(source.home, f"/movie/{name}")
        for day, time_of_day in shows:
            start = _at(day, time_of_day)
            found.append(_facts(f"{name}@{start:%Y%m%d%H%M}", film["title"], f"A family film, rated {film['classification']}.", source.venue, page, start, start + length if length else None))
    return found, {}


def little_gym(source: Source, _pages: dict, first: date, last: date, visit):
    """This month's special events, without the ones for members only."""
    page = BeautifulSoup(visit(source.url), "html.parser")
    if not page.select_one(".uc-events-list"):
        raise ValueError("no event list on the page")
    found, month = [], None
    for item in page.select(".uc-month-divider h3, article.uc-event-article"):
        if item.name == "h3":
            month = datetime.strptime(_words(item), "%B %Y")
            continue
        title = _words(item.select_one(".uc-title-span"))
        if not month or not title:
            raise ValueError("an event looks different")
        times = [clock(_words(item.select_one(name))) for name in (".uc-start-time", ".uc-end-time")]
        if re.search(r"members? only", _words(item), re.I) or not times[0]:
            continue
        day = date(month.year, month.month, int(_words(item.select_one(".uc-date-day"))))
        start, end = _at(day, times[0]), _at(day, times[1]) if times[1] else None
        found.append(_facts(f"{title}@{start:%Y%m%d%H%M}", title, "For children.", source.venue, source.url, start, end))
    return found, {}


def jcc(source: Source, _pages: dict, first: date, last: date, visit):
    """The calendar's first page, then the building's own page, which looks further ahead."""
    found = {}
    for address in (source.url, urllib.parse.urljoin(source.url, "/venue/leventhal-sidman-jcc/")):
        page = BeautifulSoup(visit(address), "html.parser")
        streets = {}
        for script in page.select('script[type="application/ld+json"]'):
            data = json.loads(script.string or "null")
            for item in data if isinstance(data, list) else []:
                streets[item.get("url")] = ((item.get("location") or {}).get("address") or {}).get("streetAddress", "")
        cards = page.select("article.event-card")
        if not cards or not streets:
            raise ValueError("no events on the page")
        for card in cards:
            link, title = card.select_one("a.event-card__title-link"), _words(card.select_one(".event-card__title"))
            times = re.fullmatch(r"(\w+ \d{1,2}, \d{4}) (\d{1,2}:\d{2}[ap]m) - (\d{1,2}:\d{2}[ap]m)", f"{_words(card.select_one('.event-card__day'))} {_words(card.select_one('.event-card__time'))}")
            if not link or not title or not times:
                raise ValueError("an event looks different")
            url = link["href"]
            # Teams, after-school places and other season-long sign-ups are not outings. Teams run "12:00am" to "11:59pm".
            if not streets.get(url, "").startswith("333 Nahanton") or times[2] == "12:00am" or re.search(r"\bdeposit\b|after school", _words(card), re.I):
                continue
            start, end = (datetime.strptime(f"{times[1]} {t}", "%B %d, %Y %I:%M%p") for t in (times[2], times[3]))
            ages, kind, words = _words(card.select_one(".event-card__age")), _words(card.select_one(".event-card__category")), _words(card.select_one(".event-card__excerpt"))
            text = f"{re.sub('[–—]', '-', ages)}. {kind}. {words}"
            if "adult" in kind.lower() or (end <= start):
                continue
            title = re.sub(rf" (?:{'|'.join(_MONTHS)}) \d{{1,2}}$", "", title, flags=re.I)
            found[url] = _facts(url, title, text, source.venue, url, start, end)
    return list(found.values()), {}


def puppet_showplace(source: Source, _pages: dict, first: date, last: date, visit):
    """This month's public shows. One entry a day, with every show time in its name."""
    page = BeautifulSoup(visit(source.url), "html.parser")
    # The list for browsers without JavaScript is the complete one.
    shows = [item for item in page.select("main noscript li") if item.select_one("h1 a[href]")]
    if not shows:
        raise ValueError("no shows on the page")
    found = []
    for show in shows:
        link, words = show.select_one("h1 a[href]"), _words(show)
        day = re.search(r"\b(?:Mon|Tues|Wednes|Thurs|Fri|Satur|Sun)day, (\w+ \d{1,2}, \d{4}), \d{1,2}:\d{2} [AP]M – (\d{1,2}:\d{2} [AP]M)", words)
        if not day:
            raise ValueError("a show looks different")
        title, about = _words(link), words[day.end():]
        times = re.search(r"\b20\d\d: ?((?:\d{1,2}:\d{2} ?[ap]m(?: ?\| ?)?)+)", about)
        # School bookings have no show time, and some shows are at theaters elsewhere.
        if not times or "field trip" in title.lower() or "other" in (town_of(title), town_of(about.split("United States", 1)[-1])):
            continue
        date_of = datetime.strptime(day[1], "%B %d, %Y").date()
        starts = [clock(t) for t in re.findall(r"\d{1,2}:\d{2} ?[ap]m", times[1])]
        if not first <= date_of <= last or None in starts:
            continue
        if len(starts) > 1:
            title += f" ({', '.join(_spoken(t) for t in starts[:-1])} and {_spoken(starts[-1])})"
        start, end = _at(date_of, starts[0]), _at(date_of, clock(day[2]))
        url = urllib.parse.urljoin(source.url, link["href"])
        found.append(_facts(f"{url}@{start:%Y%m%d}", title.replace("! | ", ": ").replace(" | ", ": "), f"A puppet show. {about}", source.venue, url, start, end if end > start else None))
    return found, {}


def _spoken(time_of_day: tuple[int, int]) -> str:
    hour, minute = time_of_day
    return f"{hour % 12 or 12}{f':{minute:02d}' if minute else ''} {'PM' if hour >= 12 else 'AM'}"


def charles_river_museum(source: Source, pages: dict, first: date, last: date, visit):
    """The front page lists what is coming. Each event's own page says who it is for."""
    front = BeautifulSoup(visit(source.url), "html.parser")
    items = front.select(".summary-item-record-type-event")
    if not items:
        raise ValueError("no events on the page")
    found, kept = [], {}
    for item in items:
        link, day, hours = item.select_one("a.summary-title-link"), _words(item.select_one(".summary-metadata-item--date")), _words(item.select_one(".event-time-12hr"))
        times = re.fullmatch(r"(\d{1,2}:\d{2} [AP]M) – (\d{1,2}:\d{2} [AP]M)", hours)
        if not link or not re.fullmatch(r"\w+ \d{1,2}, \d{4}", day):
            raise ValueError("an event looks different")
        if not times:
            continue
        start, end = (datetime.strptime(f"{day} {t}", "%B %d, %Y %I:%M %p") for t in times.groups())
        # Evening talks are for adults.
        if not first <= start.date() <= last or start.hour >= 17 or end <= start:
            continue
        url = urllib.parse.urljoin(source.url, link["href"])
        if url not in pages:
            about = BeautifulSoup(visit(url), "html.parser").select_one("article.eventitem, .eventitem")
            if not about:
                raise ValueError("an event page looks different")
            pages[url] = _words(about)[:4000]
        kept[url] = pages[url]
        found.append(_facts(url, _words(link), kept[url], source.venue, url, start, end))
    return found, kept


def book_shop_of_needham(source: Source, pages: dict, first: date, last: date, visit):
    """The sitemap lists one page per event, with the day it last changed. Only new or changed pages are opened."""
    listed = re.findall(r"<loc>([^<]+)</loc>\s*<lastmod>(\d{4}-\d\d-\d\d)", visit(source.url))
    if not listed:
        raise ValueError("no events in the sitemap")
    since = (first - timedelta(days=120)).isoformat()
    found, kept = [], {}
    for url, changed in listed:
        if changed < since or url.endswith("/form") or not re.search(r"story-?time|kids|child|famil", url):
            continue
        old = pages.get(url)
        if not old or old["changed"] != changed:
            old = {"changed": changed, "event": _schema_event(visit(url), url)}
        kept[url] = old
        if old["event"]:
            found.append(old["event"])
    return found, kept


def mosesian(source: Source, pages: dict, first: date, last: date, visit):
    """The page gives exact times. Each show's own page describes it in one line for search engines."""
    items = BeautifulSoup(visit(source.url), "html.parser").select("div.sugar-calendar-event-list-block__gridview__event")
    if not items:
        raise ValueError("no events on the page")
    found, kept = [], {}
    for item in items:
        link, times = item.select_one("h4 a"), [t["datetime"] for t in item.select("time[datetime]")]
        if not link or not times:
            raise ValueError("an event looks different")
        start, end = datetime.fromisoformat(times[0]).replace(tzinfo=None), datetime.fromisoformat(times[-1]).replace(tzinfo=None)
        # An exhibit runs for weeks.
        if start.date() != end.date() or end <= start or not first <= start.date() <= last:
            continue
        url = urllib.parse.urljoin(source.url, link["href"])
        if url not in pages:
            about = BeautifulSoup(visit(url), "html.parser").select_one('meta[property="og:description"], meta[name="description"]')
            pages[url] = about["content"][:2000] if about else ""
        kept[url] = pages[url]
        title = _words(link)
        text = kept[url]
        if re.search(r"\b(?:parade|lanterns?|community celebration)\b", f"{title} {text}", re.I):
            text += " For families."
        found.append(_facts(url, title, text, source.venue, url, start, end))
    return found, kept


def watertown_news(source: Source, pages: dict, first: date, last: date, visit):
    """The paper's weekly "Weekend Fun" article: a title in capitals, then the date and time, then the place."""
    items = [i for i in BeautifulSoup(visit(source.url), "html.parser").select("item")]
    if not items:
        raise ValueError("no articles")
    # html.parser reads <link> as an empty tag, so its address is the text after it.
    text = str(items[0])
    link = re.search(r"https://watertownmanews\.com/(\d{4})/(\d\d)/(\d\d)/[^\s<\"]+", text)
    if not link:
        raise ValueError("no link to the article")
    url, posted = link[0], date(int(link[1]), int(link[2]), int(link[3]))
    if posted < first - timedelta(days=7):
        return [], {}
    if url not in pages:
        lines = BeautifulSoup(re.sub(r"<br\s*/?>", "\n", visit(url)), "html.parser").select("p.wp-block-paragraph")
        pages[url] = [[re.sub(r"\s+", " ", line).strip() for line in p.get_text().split("\n") if line.strip()] for p in lines]
    found = []
    paragraphs = pages[url]
    for index, lines in enumerate(paragraphs):
        if len(lines) < 3 or lines[0] != lines[0].upper():
            continue
        times = _paper_time(lines[1], posted)
        if not times or not first <= times[0].date() <= last:
            continue
        about = paragraphs[index + 1] if index + 1 < len(paragraphs) else []
        found.append(_facts(f"{url}#{lines[0]}", _sentence_case(lines[0]), " ".join(about)[:2000], ", ".join(lines[2:]), url, *times))
    return found, {url: paragraphs}


def _paper_time(text: str, posted: date) -> tuple[datetime, datetime | None] | None:
    """"Sunday, Jan. 3, 2-3 p.m." The weekday must agree with the date."""
    match = re.fullmatch(r"(\w+), (\w{3,9})\.? (\d{1,2}), ([\d:]+|noon)\s*([ap]\.?m\.?)?(?:\s*(?:-|–|to)\s*([\d:]+|noon)\s*([ap]\.?m\.?)?)?", text.strip())
    if not match:
        return None
    month = next((i for i, name in enumerate(_MONTHS, 1) if name.startswith(match[2].lower())), None)
    day = nearest(month, int(match[3]), posted - timedelta(days=60)) if month else None
    if not day or match[1].lower() != _DAYS[day.weekday()]:
        return None
    begin_half, end_half = ((h or "").replace(".", "").lower() or None for h in (match[5], match[7]))
    finish = clock(match[6], end_half) if match[6] else None
    if match[6] and not finish:
        return None
    begin = clock(match[4], begin_half or end_half)
    if not begin:
        return None
    start, end = _at(day, begin), _at(day, finish) if finish else None
    return None if end and end <= start else (start, end)


def _sentence_case(title: str) -> str:
    small = {"a", "an", "and", "at", "for", "from", "in", "of", "on", "the", "to", "with"}
    words = [w if i and w in small else w[:1].upper() + w[1:] for i, w in enumerate(title.lower().split())]
    return " ".join(words)


def _schema_event(page: str, url: str) -> dict | None:
    for script in BeautifulSoup(page, "html.parser").select('script[type="application/ld+json"]'):
        data = json.loads(script.string or "null")
        if isinstance(data, dict) and data.get("@type") == "Event":
            if str(data.get("eventStatus", "")).endswith(("Cancelled", "Postponed")):  # also said of events that are over
                return None
            start, end = (datetime.fromisoformat(data[k]).astimezone(ZONE).replace(tzinfo=None) if data.get(k) else None
                          for k in ("startDate", "endDate"))
            place = data.get("location") or {}
            return _facts(url, data["name"], data.get("description", ""), f"{place.get('name')}, {place.get('address')}", url, start, end)
    raise ValueError("no event on the page")


READERS = {
    "mosesian": mosesian,
    "watertown-news": watertown_news,
    "book-shop-of-needham": book_shop_of_needham,
    "jcc": jcc,
    "puppet-showplace": puppet_showplace,
    "charles-river-museum": charles_river_museum,
    "coolidge": coolidge,
    "scandinavian": scandinavian,
    "my-gym": my_gym,
    "west-newton-cinema": west_newton_cinema,
    "little-gym": little_gym,
}
