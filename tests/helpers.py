from datetime import datetime

from metrowest_events.model import ZONE, RawEvent, Source


def source(id="test", town="Newton", audience="mixed", priority=10, **more) -> Source:
    return Source(id=id, name=more.pop("name", id.title()), home="https://example.org/", url=f"https://{id}.example.org/feed",
                  format=more.pop("format", "ics"), priority=priority, audience=audience, town=town, **more)


def at(value: str) -> datetime:
    return datetime.fromisoformat(value).replace(tzinfo=ZONE)


def raw(title="Event", text="", tags=(), location="Hall, 1 Main St, Newton", start="2027-01-09T10:00",
        end="2027-01-09T11:00", uid=None, url="https://example.org/event") -> RawEvent:
    return RawEvent(uid=uid or title, title=title, text=text, location=location, url=url, tags=list(tags),
                    start=at(start), end=at(end) if end else None)
