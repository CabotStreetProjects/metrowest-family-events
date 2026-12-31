from datetime import date

from metrowest_events.build import balance, build, make_event, weekends

from .helpers import raw, source

MONDAY = date(2026, 12, 28)
SPANS = weekends(MONDAY)


def test_weekends_start_with_the_one_in_progress():
    assert weekends(date(2026, 12, 28))[0] == (date(2027, 1, 1), date(2027, 1, 3))
    assert weekends(date(2027, 1, 3))[0] == (date(2027, 1, 1), date(2027, 1, 3))
    assert weekends(date(2027, 1, 4))[0] == (date(2027, 1, 8), date(2027, 1, 10))


def test_events_without_the_basics_are_not_shown():
    assert make_event(source(), raw(), SPANS)
    assert make_event(source(), raw(url=None), SPANS) is None
    assert make_event(source(), raw(location=""), SPANS) is None
    assert make_event(source(), raw(title=" "), SPANS) is None
    assert make_event(source(), raw(start="2027-01-05T10:00", end="2027-01-05T11:00"), SPANS) is None


def test_source_wording_is_not_published():
    event = make_event(source(), raw(title="Storytime", text="A whimsical romp"), SPANS)
    assert event.summary == "Stories and songs."


def test_register_note_moves_out_of_the_title():
    event = make_event(source(), raw(title="Family Craft, Register"), SPANS)
    assert (event.title, event.registration) == ("Family Craft", "required")


def test_utc_mistake_is_corrected_only_when_the_text_agrees():
    fixed = make_event(source(), raw(start="2027-01-03T05:00", end="2027-01-03T12:00", text="Open 10:00 a.m. to 5:00 p.m."), SPANS)
    assert (fixed.start.hour, fixed.end.hour) == (10, 17)
    assert make_event(source(), raw(start="2027-01-03T05:00", end="2027-01-03T12:00"), SPANS) is None


def test_long_run_appears_once_on_the_first_weekend_day():
    event = make_event(source(), raw(start="2026-12-30T00:00", end="2027-01-04T00:00"), SPANS)
    assert event.all_day and event.start.date() == date(2027, 1, 1)


def test_repeats_from_two_sources_become_one_with_both_credits():
    library = source("library", priority=1)
    other = source("other", priority=2)
    events = build([
        (other, [raw(title="Mini Masters: Piet Mondrian", text="Ages 7-10", location="Newton Free Library, 330 Homer Street", start="2027-01-09T10:15")]),
        (library, [raw(title="Mini Masters - Piet Mondrian", location="Newton Free Library, 330 Homer St")]),
    ], MONDAY)
    assert len(events) == 1
    assert events[0].source.id == "library"
    assert events[0].ages == (7, 10)
    assert [s.id for s in events[0].also] == ["other"]
    assert len(events[0].aliases) == 1


def test_same_place_and_hours_with_different_names_is_one_event():
    a, b = source("a", priority=1), source("b", priority=2)
    events = build([
        (a, [raw(title="Free Museum Day", location="Homestead, 527 Washington St, Newton")]),
        (b, [raw(title="Free Admission to the Homestead Museum", location="Jackson Homestead Museum, 527 Washington Street, Newton")]),
    ], MONDAY)
    assert len(events) == 1


def test_story_time_and_storytime_are_the_same_words():
    a, b = source("a", priority=1), source("b", priority=2)
    place = "Library, 330 Homer Street, Newton"
    events = build([
        (a, [raw(title="Stuffed Animal Storytime/Cuentos para Peluches", location=place)]),
        (b, [raw(title="Stuffed Animal Story Time", location=place, end="2027-01-09T22:30")]),
    ], MONDAY)
    assert len(events) == 1


def test_the_place_name_in_a_title_does_not_hide_a_repeat():
    a, b = source("a", priority=1), source("b", priority=2)
    place = "Hummingbird Books, 55 Boylston Street, Newton"
    events = build([
        (a, [raw(title="Sunday Storytime with Pat Doe", location=place, end="2027-01-09T12:00")]),
        (b, [raw(title="Storytime at Hummingbird Books", location=place)]),
    ], MONDAY)
    assert len(events) == 1


def test_two_sessions_in_one_calendar_stay_separate():
    events = build([(source(), [raw(title="Fiber Craft K-3", uid="a"), raw(title="Fiber Craft 4-8", uid="b")])], MONDAY)
    assert len(events) == 2


def test_a_moved_event_keeps_its_id():
    before = make_event(source(), raw(uid="x"), SPANS)
    after = make_event(source(), raw(uid="x", start="2027-01-09T13:00", end="2027-01-09T14:00"), SPANS)
    assert before.id == after.id and before.start != after.start


def test_newton_is_always_at_least_forty_percent():
    newton = [make_event(source(), raw(title=f"N{i}"), SPANS) for i in range(5)]
    near = [
        make_event(source(town, town=town), raw(title=f"Kids {town} {i}", location=f"Hall, 1 Main St, {town}"), SPANS)
        for town in ("Waltham", "Wellesley") for i in range(20)
    ]
    chosen = balance(newton + near)
    assert sum(e.town == "Newton" for e in chosen) == 5
    assert len(chosen) == 12  # 5 in Newton and 7 nearby, or 42%
    assert {e.town for e in chosen} == {"Newton", "Waltham", "Wellesley"}


def test_like_names_at_two_addresses_and_times_stay_apart():
    events = build([
        (source("one", audience="kids"), [raw("Kids Night Out", location="Gym, 276 Church Street, Newton, MA", start="2027-01-08T18:00", end="2027-01-08T21:00")]),
        (source("two", audience="kids"), [raw("Parents Night Out - Kids Night In", location="Church, 1326 Washington Street, Newton, MA", start="2027-01-08T17:30", end="2027-01-08T20:30")]),
    ], date(2027, 1, 5))
    assert len(events) == 2


def test_two_evening_shows_in_one_entry_are_not_a_day_long_event():
    event = make_event(source(audience="kids"), raw("The Musical", start="2027-01-08T19:00", end="2027-01-09T19:00"), weekends(date(2027, 1, 5)))
    assert not event.all_day and event.start.hour == 19 and event.end is None


def test_watertown_is_a_town_but_watertown_street_is_in_newton():
    everywhere = source(wide_area=True, audience="kids")
    places = ["Hall, 10 Arsenal St, Watertown, MA", "Hall, 1000 Watertown Street, Newton, MA", "Hall, 1 Main St, Belmont, MA"]
    events = build([(everywhere, [raw(f"Fun number {i}", location=p) for i, p in enumerate(places)])], date(2027, 1, 5))
    assert sorted(e.town for e in events) == ["Newton", "Watertown"]


def test_a_library_room_lent_to_a_club_is_not_shown():
    library = source(town="Watertown", library=True, venue="Library", skip_tags="community events")
    events = [raw("Family Gathering", tags=["Community Events"], location="Library, 123 Main St, Watertown, MA"),
              raw("Family Concert", tags=["Community Events", "Children"], location="Library, 123 Main St, Watertown, MA")]
    spans = weekends(date(2027, 1, 5))
    assert [e.title for e in events if make_event(library, e, spans)] == ["Family Concert"]
