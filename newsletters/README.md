# Events from newsletters

One iCal file per newsletter, such as `newsletters/example-cafe.ics`. Each file is a source in `metrowest_events/sources.toml`, read through its raw.githubusercontent.com address with `format = "ics"`, so its events pass the same checks as every other calendar. Add the source block with the newsletter's first event, and set `delay = 0`.

Rules for every event:

- Facts only, in our own words: name, date, place, ages and price. Never paste newsletter text.
- Include it only when the date, the time and the place are clear. Leave out ages or price if they are not stated.
- `URL` is the organizer's own public page. Never use a link from an email, because those can carry a subscriber's identity.
- `UID` is `<file name>-<date>-<short name>`, and never changes once published.
- Nothing about the mailbox or its owner: no email addresses, message ids or names of subscribers.
- If an event is called off, set `STATUS:CANCELLED`. Remove events once they are over.

```
BEGIN:VEVENT
UID:example-cafe-20270109-cookie-morning
SUMMARY:Cookie Decorating Morning
DTSTART;TZID=America/New_York:20270109T100000
DTEND;TZID=America/New_York:20270109T113000
LOCATION:Example Cafe\, 1 Walnut St\, Newton\, MA 02460
DESCRIPTION:Ages 3 to 8. Tickets $10 per child.
URL:https://example.com/events
END:VEVENT
```
