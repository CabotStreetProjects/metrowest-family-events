import pytest

from metrowest_events.facts import ages_of, category_of, group_of, is_cancelled, price_of, registration_of, strict_ages, suitability
from metrowest_events.places import locate

from .helpers import raw, source


@pytest.mark.parametrize(
    "text, expected",
    [
        ("For kids ages 0-5 and their caregivers", (0, 5)),
        ("Ages 5 - 13 recommended", (5, 13)),
        ("babies aged 0-12 months", (0, 1)),
        ("ages 6 months to 3 years", (0, 3)),
        ("introductory club for 8-12 year olds", (8, 12)),
        ("Recommended for ages 5 and up", (5, None)),
        ("for kids in grades K-3", (5, 9)),
        ("Fiber Craft Club : 4th - 8th", (9, 14)),
        ("Winter Break Camp Grades 4+", (9, None)),
        ("babies who aren't walking yet", (0, 1)),
        ("crafts for toddlers through age 5", (1, 5)),
        ("fun for all ages", (0, None)),
        ("For tweens and teens", (9, 18)),
        ("Join us on January 8 - 10 for a concert", None),
        ("The band has played for 25 years", None),
    ],
)
def test_ages(text, expected):
    assert ages_of(text) == expected


@pytest.mark.parametrize(
    "title, text, library, expected",
    [
        ("Music", "$5 per child", False, {"kind": "paid", "from": 5, "varies": False}),
        ("Concert", "Tickets are $20, $10 for students", False, {"kind": "paid", "from": 10, "varies": True}),
        ("Showcase", "A free family day. Win $500 in savings", False, {"kind": "free"}),
        ("Storytime", "Songs and stories", True, {"kind": "free"}),
        ("Craft", "Bring $5", True, {"kind": "unknown"}),
        ("Concert", "Chamber music", False, {"kind": "unknown"}),
        ("Concert", "Sponsored by the Free Library", False, {"kind": "unknown"}),
    ],
)
def test_price(title, text, library, expected):
    assert price_of(title, text, library) == expected


def fits(title, text="", tags=(), **options):
    event = raw(title=title, text=text, tags=list(tags))
    return suitability(source(**options), event, ages_of(f"{title}\n{text}"))


def test_newton_events_are_included_unless_adult_or_a_meeting():
    assert fits("Winter Voices Concert") == "general"
    assert fits("Zoning Committee Meeting") is None
    assert fits("Household Hazardous Waste Collection") is None
    assert fits("Vision Boards", "This adult workshop helps you set goals") is None
    assert fits("Stay Steady", tags=["Older Adults"]) is None
    assert fits("Trivia Night", "Ages 21+") is None


def test_nearby_events_must_be_for_families():
    assert fits("Winter Concert", town="Waltham") is None
    assert fits("Winter Concert", "For the whole family", town="Waltham") == "kids"
    assert fits("Craft hour", tags=["Childrens"], town="Waltham") == "kids"


def test_teen_events_are_left_out_unless_younger_children_are_included():
    assert fits("Teen Gaming", tags=["Young Adult Programs"], town="Needham") is None
    assert fits("Teen Library Representatives", "Be a role model for tweens", tags=["Teens"], town="Waltham") is None
    assert fits("Chocolate Spoons for Tweens and Teens") == "kids"


def test_an_adult_price_does_not_make_an_event_adults_only():
    assert fits("Public Ice Skating", "$8.00 for adults and $6.00 for children") == "kids"
    assert fits("Watercolors", "A class for adults") is None


def test_late_nights_are_left_out():
    late = raw(title="Movie Masquerade", start="2027-01-15T19:30", end="2027-01-16T01:00")
    assert suitability(source(), late, None) is None
    evening = raw(title="Winter Concert", start="2027-01-15T19:00", end="2027-01-15T21:00")
    assert suitability(source(), evening, None) == "general"


@pytest.mark.parametrize(
    "title, expected",
    [
        ("Toddler Storytime", "stories"),
        ("Newton Bakery Crawl", "food"),
        ("Lunar New Year Festival", "festivals"),
        ("Open Skating", "sports"),
        ("Free Family Movie", "arts"),
        ("Lego Club", "stories"),
        ("Guys and Dolls Jr.", "arts"),
        ("Dance Studio PLAYdates", "arts"),
        ("PLAYdates", "stories"),
        ("Zzyzx", None),
    ],
)
def test_category(title, expected):
    assert category_of(source(), raw(title=title)) == expected


def test_registration_and_cancellation():
    assert registration_of("No registration required, drop-ins welcome") == "none"
    assert registration_of("No advance registration required.") == "none"
    assert registration_of("Advance registration required") == "required"
    assert registration_of("Registration required") == "required"
    assert registration_of("Songs") == "unknown"
    assert is_cancelled(raw(title="CANCELED - Storytime"))
    assert not is_cancelled(raw(title="Storytime"))


@pytest.mark.parametrize(
    "location, town",
    [
        ("20 Hartford St, Newton Highlands", "Newton"),
        ("Hummingbird Books, 55 Boylston Street, Chestnut Hill", "Newton"),
        ("Kennard Park, Dudley Rd, Oak Hill", "Newton"),
        ("Rink, 10 Brookline St, Needham", "Needham"),
        ("The Cooper Center", "Newton"),
        ("Symphony Hall, 301 Massachusetts Ave, Boston", None),
        ("Boston Ballet School, 1 Main St, Newton", "Newton"),
        ("Newton Dance, 1 Main St, Boston", None),
        ("Coral Gables, Fla.", None),
        ("MA", None),
        ("", None),
    ],
)
def test_town(location, town):
    place = locate(source(), location, "Event")
    assert (place and place[0]) == town


def test_wide_calendars_must_name_one_of_the_five_towns():
    wide = source(wide_area=True)
    assert locate(wide, "XtremeCraze, 30 Commercial Street, Foxborough, 02035", "Jump") is None
    assert locate(wide, "Newton Dance, 30 Commercial Street, Foxborough", "Dance") is None
    assert locate(wide, "Rink, 30 Commercial Street", "Skate") is None
    assert locate(wide, "Rink - Waltham, 30 Commercial Street, Waltham, 02451", "Skate")[:2] == ("Waltham", "Rink")


def test_a_theater_is_not_mistaken_for_the_library_branch():
    wide = source(wide_area=True)
    place = "290 Harvard Street, Brookline, 02446"
    assert locate(wide, f"Coolidge Corner Theatre - Brookline, {place}", "Movie")[2] == "290 Harvard Street, Brookline, MA"
    assert locate(wide, "Brookline Public Library - Coolidge Corner Branch, 31 Pleasant Street, Brookline", "Story")[2].startswith("31 Pleasant")


def test_library_rooms_use_the_library_address():
    library = source(library=True, venue="Newton Free Library", audience="kids")
    assert locate(library, "Children's Program Room", "Storytime") == (
        "Newton", "Newton Free Library", "330 Homer St, Newton, MA 02459")


@pytest.mark.parametrize("title", ["ELL Conversation Group", "Tech Time", "[CLASS FULL] Intro to Knitting"])
def test_library_lessons_and_full_classes_are_left_out(title):
    assert suitability(source(town="Newton", audience="mixed"), raw(title=title), None) is None


@pytest.mark.parametrize(
    "category, title, summary, expected",
    [
        ("arts", "Family Open Crafting", "Hands-on art and crafts.", "crafts"),
        ("arts", "Winter Jamboree", "Live music.", "music"),
        ("arts", "Ceilidh", "Music and dancing.", "music"),
        ("arts", "Frozen", "An arts and music event.", "shows"),
        ("arts", "Reel Fun Fridays", "A film screening.", "shows"),
        ("stories", "Baby Storytime", "Stories and songs.", "stories"),
        ("stories", "Story Starters", "A stories and learning event.", "stories"),
        ("stories", "Spanish Fun Program", "A stories and learning event.", "play"),
        ("stories", "Board Game Club", "Games.", "play"),
        ("festivals", "Free Museum Day", "A museum visit.", "culture"),
        ("sports", "Family Swim", "Swimming.", "sports"),
        (None, "Something", "See the original listing for what to expect.", None),
    ],
)
def test_group(category, title, summary, expected):
    assert group_of(category, title, summary) == expected


def test_two_grades_and_high_school_seniors():
    assert ages_of("BookClub: 4th & 5th Grades") == (9, 11)
    run = raw("New Year's Day 5K", "All ages welcome. Proceeds fund scholarships for high school seniors.")
    assert suitability(source(town="Needham"), run, (0, None)) == "kids"


@pytest.mark.parametrize("text, expected", [
    ("For kids in grade 2 only.", (7, 8)),
    ("Crafts and games. For sixth graders only!", (11, 12)),
    ("Ages 3-5 only", (3, 5)),
    ("Ages 3 to 5 only, please.", (3, 5)),
    ("This class is only for children under 2.", (0, 2)),
    ("Open gym for children ages 2 and under only", (0, 2)),
    ("Limited to ages 6-9.", (6, 9)),
    ("Limited to 4 to 6 year olds", (4, 6)),
    ("Ages 0-2. No older siblings, please.", (0, 2)),
    ("Climbers must be at least 4 years old.", (4, None)),
    ("Ages 4 and up. Children must be 4 or older to take part.", (4, None)),
])
def test_a_stated_limit_is_strict(text, expected):
    assert strict_ages("", text, ages_of(text)) == (expected, True)


@pytest.mark.parametrize("text", [
    "Best for ages 3 to 6.",
    "Recommended for kids ages 0-5 and their families.",
    "Intended for ages 5-9 and accompanying siblings.",
    "Ages 4 & up. Younger children are welcome ONLY when accompanied by an adult.",
    "Ages 0-5. Only 10 spots available.",
    "All ages. Children must be 9 or older to attend alone.",
    "For ages 8 - 13. Space is limited to 12 kids.",
    "Ages 1-3, older siblings are always welcome. Toddlers only on the mat.",
    "Ages 5 to 8. You only need to register once.",
    "Ages 5-12. Cash only.",
    "Ages 5 to 12 only when accompanied by an adult.",
])
def test_a_suggested_age_is_not_strict(text):
    assert strict_ages("", text, ages_of(text)) == (ages_of(text), False)
