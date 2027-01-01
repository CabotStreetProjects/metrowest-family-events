"""Read ages, price, category and suitability from an event's words.

Nobody checks events by hand, so these rules only state what the words support.
Anything unclear stays unknown, and the app shows it as "not listed".
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta

from .model import RawEvent, Source

CATEGORIES = ("arts", "sports", "food", "festivals", "stories")

# --- ages -----------------------------------------------------------------

_NUMBER = r"(\d{1,2})"
_DASH = r"\s*(?:-|–|—|to|through|and)\s*"
_UNIT = r"\s*(months?|mos?\.?|years?|yrs?\.?)?"


def ages_of(text: str) -> tuple[int, int | None] | None:
    """Return (youngest, oldest) in whole years. The oldest is None when there is no upper limit."""
    text = text.replace("½", "")
    match = re.search(rf"\bages?d?:?\s*{_NUMBER}{_UNIT}{_DASH}{_NUMBER}{_UNIT}\b", text, re.I) or re.search(
        rf"\b{_NUMBER}{_UNIT}{_DASH}{_NUMBER}\s*[- ]?(months?|mos?|years?|yrs?)[- ]?olds?\b", text, re.I
    )
    if match:
        low, low_unit, high, high_unit = match.groups()
        low_months = (low_unit or high_unit or "").lower().startswith("m")
        high_months = (high_unit or "").lower().startswith("m")
        return _ordered(int(low) // 12 if low_months else int(low), _months_up(int(high)) if high_months else int(high))
    if match := re.search(rf"\bages?d?:?\s*{_NUMBER}{_UNIT}\s*(?:\+|and (?:up|older|over)|or older|& up)", text, re.I):
        return (int(match[1]) // 12 if (match[2] or "").lower().startswith("m") else int(match[1])), None
    if match := re.search(rf"\b{_NUMBER}\s*(?:\+|and (?:up|older|over)\b)(?! (?:people|spots|years of))", text, re.I):
        if int(match[1]) <= 21 and re.search(r"\bages?\b|\byears?\b|\byrs?\b", text, re.I):
            return int(match[1]), None
    if match := re.search(rf"\bages?\s*{_NUMBER}\s*(?:and|&)\s*(?:under|younger)\b", text, re.I):
        return 0, int(match[1])
    if match := re.search(rf"\b(?:up to age|under(?: age)?|ages? (?:up to|under))\s*{_NUMBER}\b", text, re.I):
        return 0, int(match[1])
    if match := re.search(rf"\b(babies|infants?|toddlers?)\s+(?:up )?(?:through|to)\s+age\s*{_NUMBER}\b", text, re.I):
        return _ordered(1 if match[1].lower().startswith("toddler") else 0, int(match[2]))
    if grades := _grades(text):
        return grades
    if re.search(r"\ball ages\b", text, re.I):
        return 0, None
    if re.search(r"\b(?:babies|infants?|newborns?|pre-?walkers)\b", text, re.I):
        return 0, 2 if re.search(r"\btoddlers?\b", text, re.I) else 1
    if re.search(r"\btoddlers?\b", text, re.I):
        return 1, 5 if re.search(r"\bpre-?school", text, re.I) else 3
    if re.search(r"\btweens?\b", text, re.I):
        return 9, 18 if re.search(r"\bteens?\b", text, re.I) else 12
    if re.search(r"\bpre-?school(?:ers?)?\b", text, re.I):
        return 3, 5
    return None


_ORDINALS = ("first", "second", "third", "fourth", "fifth", "sixth")
# "Only" has to be about the age: "only 10 spots for ages 3 to 5" is not a limit.
_AGE_WORDS = (r"(?:(?:children|kids|babies|infants|toddlers|preschoolers|pre-?walkers|tweens|ages?|aged|grades?|years?(?: |-)olds?|months?|graders?"
              r"|under|and|to|through|or|older|younger|up|in|of|old|the|k|\d{1,2}(?:st|nd|rd|th)?|first|second|third|fourth|fifth|sixth)\s*[-–—+&,]*\s*)")
_ONLY = re.compile(
    rf"\b(?:ages?|aged|grades?|under|toddlers|babies|infants|preschoolers|pre-?walkers|(?:\d\w*|{'|'.join(_ORDINALS)}) grade(?:rs)?)\b\s*[-–—+]?\s*{_AGE_WORDS}{{0,8}}\(?only\b(?! (?:when|if|with))"
    rf"|\b(?:only (?:for|open to)|(?:open|available) only to|(?:limited|restricted) to|exclusively for|strictly for)\s+(?=(?:\w+\s+){{0,2}}(?:ages?|aged|under|grades?|babies|infants|toddlers|preschoolers|pre-?walkers|\d{{1,2}}(?:\s*[-–]\s*\d| to \d| and (?:up|under|older|younger)|[ -]year)))"
    r"|\bno (?:older |younger )?siblings\b|\bsiblings (?:are not|may not|cannot|can['’]t)\b",
    re.I,
)
_AT_LEAST = re.compile(r"\b(?:must be|have to be)\s+(?:at least\s+)?(?:ages?\s+)?(\d{1,2})\b(?! ?(?:months|inches|pounds|feet|\"|'))", re.I)
# The age at which a child may come alone is not an age limit.
_ABOUT_ADULTS = re.compile(r"accompan|supervis|unattended|alone|without (?:a|an|their)|drop(?:ped)?[- ]off|caregiver must|adult must", re.I)
_SIBLINGS_WELCOME = re.compile(r"siblings?\b[^.]{0,30}\bwelcome|(?:accompanying|along with|and(?: their)?) siblings|all (?:ages )?are welcome|recommended for|best for", re.I)


def strict_ages(title: str, text: str, ages: tuple[int, int | None] | None) -> tuple[tuple[int, int | None] | None, bool]:
    """The ages, and whether the source turns other ages away. A suggested age is never called strict."""
    for part in (title, *re.split(r"(?<=[.!?])\s+|\n+", text)):
        if _ABOUT_ADULTS.search(part):
            continue
        if match := _AT_LEAST.search(part):
            least = int(match[1])
            if least <= 12 and (ages is None or ages[0] == least):
                return ages or (least, None), True
        if _ONLY.search(part) and not _SIBLINGS_WELCOME.search(f"{title}\n{text}"):
            stated = ages_of(part) or _one_grade(part) or ages
            if stated and stated != (0, None):
                return stated, True
    return ages, False


def _one_grade(text: str) -> tuple[int, int] | None:
    match = re.search(rf"\bgrade (\d)\b|\b(\d)(?:st|nd|rd|th) grade|\b({'|'.join(_ORDINALS)}) grade", text, re.I)
    if not match:
        return None
    grade = int(match[1] or match[2] or _ORDINALS.index(match[3].lower()) + 1)
    return grade + 5, grade + 6


def _months_up(months: int) -> int:
    return max(1, (months + 11) // 12)


def _ordered(low: int, high: int) -> tuple[int, int] | None:
    return (low, high) if low <= high <= 99 else None


def _grade(value: str) -> int:
    value = value.lower()
    if value.startswith("pre"):
        return -1
    if value.startswith("k"):
        return 0
    return int(re.match(r"\d+", value)[0])


def _grades(text: str) -> tuple[int, int | None] | None:
    one = r"(pre-?k|kindergarten|k|\d{1,2}(?:st|nd|rd|th)?)"
    match = re.search(rf"\bgrades?\s*{one}\s*(?:-|–|—|to|through)\s*{one}\b", text, re.I) or re.search(
        rf"\b{one}\s*(?:-|–|—|to|through)\s*(\d{{1,2}}(?:st|nd|rd|th))\b", text, re.I
    ) or re.search(rf"\b{one}\s*(?:&|and)\s*(\d{{1,2}}(?:st|nd|rd|th))\s+grade", text, re.I)
    if match:
        low, high = _grade(match[1]), _grade(match[2])
        return (low + 5, high + 6) if low <= high <= 12 else None
    if match := re.search(rf"\bgrades?\s*{one}\s*(?:\+|and up)", text, re.I):
        return _grade(match[1]) + 5, None
    return None


# --- price ----------------------------------------------------------------

_FREE = re.compile(
    r"\bfree (?:and open|admission|entry|event|program|workshop|class|concert|show|family|community|movie|film|performance|museum|of charge|to attend|to all|for (?:all|kids|children|families))"
    r"|\b(?:admission|event|program|concert|entry|class|workshop) (?:is|are) free\b|\bno (?:charge|cost|fee)\b|\bcomplimentary\b",
    re.I,
)
_PRICED = re.compile(
    r"\$\s?(\d{1,4}(?:\.\d{2})?)\s*(?:/|per|each|a |for|suggested|donation|admission|tickets?|kids?|child|adults?|general|members|non-?members|materials|at the door|in advance)"
    r"|(?:tickets?|admission|cost|fee|price|donation)s?\b[^.$\n]{0,40}\$\s?(\d{1,4}(?:\.\d{2})?)",
    re.I,
)


def price_of(title: str, text: str, library_program: bool) -> dict:
    amounts = [float(a or b) for a, b in _PRICED.findall(f"{title}\n{text}")]
    paid = [amount for amount in amounts if amount > 0]
    if paid:
        return {"kind": "paid", "from": min(paid), "varies": len(set(paid)) > 1}
    if _FREE.search(f"{title}\n{text}") or re.search(r"\bfree\b(?! library| public)", title, re.I):
        return {"kind": "free"}
    if library_program and "$" not in text:
        return {"kind": "free"}
    return {"kind": "unknown"}


# --- suitability ----------------------------------------------------------

_CANCELLED = re.compile(r"\bcancel{1,2}ed\b|\bpostponed\b", re.I)
_NOT_AN_EVENT = re.compile(
    r"\bclosed\b|\bclosure\b|\bdeadline\b|\bapplications? due\b|\bhazardous waste\b|\brecycling (?:day|collection)\b"
    r"|\bblood drive\b|\bopen hours\b|\bmeeting\b|\bcommittee\b|\bcommission\b|\bcity council\b|\bschool board\b"
    r"|\bboard of\b|\bpublic hearing\b|\boffice hours\b|\belection\b|\bvoting\b|\bregistration opens\b|\btoastmasters?\b|\bmemory cafe\b"
    r"|^ell\b|^tech time\b|^\[?class full\b",
    re.I,
)
_ADULT = re.compile(
    r"\badults? only\b|(?<!\d )\bfor (?:older )?adults\b(?! and (?:kids|children|teens))|\b(?:18|21)\s*\+|\bages? (?:18|21)\b|\b(?:18|21) and (?:over|up|older)\b"
    r"|(?<!school )\bseniors?\b(?! (?:high|center))|\bsenior citizens?\b|\bthis adult (?:workshop|class|program)\b|\bolder adults?\b|\bburlesque\b|\bwine tasting\b|\bbeer tasting\b|\bspeed dating\b",
    re.I,
)
_SCHOOL_ONLY = re.compile(
    r"rehears|audition|\btrips?\b|awards?\b|banquet|\bsales?\b|meeting|in-school|\bparents?\b|\bgrade\b|snow date|\btech\b|\bstrike\b|tentative", re.I
)
_ADULT_TAGS = re.compile(r"\badults?\b|\bseniors?\b|\bbookmobile\b", re.I)
_TEEN = re.compile(r"\bteens?\b|\byoung adult\b|\bhigh school(?:ers)?\b", re.I)
_KIDS = re.compile(
    r"\bkids?\b|\bchild(?:ren)?(?:['’]?s)?\b|\bfamil(?:y|ies)\b|\btoddlers?\b|\bbab(?:y|ies)\b|\binfants?\b|\bpre-?school"
    r"|\btweens?\b|\bstory ?time\b|\ball ages\b|\bpuppets?\b|\bsing-?along\b",
    re.I,
)


def is_cancelled(event: RawEvent) -> bool:
    return bool(_CANCELLED.search(event.title) or re.search(r"\bthis (?:program|event) (?:is|has been) (?:cancel|postpon)", event.text, re.I))


def suitability(source: Source, event: RawEvent, ages: tuple[int, int | None] | None) -> str | None:
    """Return "kids", "general", or None when the event should not be shown."""
    tags = ", ".join(event.tags)
    everything = f"{event.title}\n{event.text}\n{tags}"
    if _NOT_AN_EVENT.search(event.title) or re.search(r"not a library sponsored event", event.text, re.I):
        return None
    if ages and ages[0] > 12:
        return None
    if source.skip_tags and event.tags and all(re.search(source.skip_tags, tag, re.I) for tag in event.tags):
        return None
    if source.only:
        return "kids" if source.audience == "kids" else "general"

    states_child_age = ages is not None and ages != (0, None)
    kids_tag = re.search(r"child|kids|famil", tags, re.I)
    if _TEEN.search(f"{event.title}\n{tags}") and not kids_tag and not re.search(r"\btweens?\b|\bfamil", event.title, re.I):
        return None
    if not (kids_tag or states_child_age) and (_ADULT.search(everything) or _ADULT_TAGS.search(tags)):
        return None
    if source.town == "Newton" and source.audience == "mixed" and _ends_late(event) and not _KIDS.search(everything):
        return None
    if source.audience == "kids" or kids_tag or states_child_age or _KIDS.search(f"{event.title}\n{event.text}"):
        return "kids"
    return "general" if source.town == "Newton" else None


def is_wanted(source: Source, event: RawEvent) -> bool:
    """For a calendar mostly for its own members: a title we look for, after school hours or on a weekend.

    An all-day entry beside the single nights only says that a run is on.
    """
    if not isinstance(event.start, datetime) or not re.search(source.only, event.title, re.I):
        return False
    return not _SCHOOL_ONLY.search(event.title) and (event.start.weekday() >= 5 or event.start.hour >= 16)


def _ends_late(event: RawEvent) -> bool:
    """True for a night out: it starts at 9 PM or later, or runs past 11 PM."""
    if not isinstance(event.start, datetime):
        return False
    closing = event.start.replace(hour=23, minute=0)
    return event.start.hour >= 21 or bool(event.end and closing < event.end < event.start + timedelta(hours=12))


# --- category and description ----------------------------------------------

# First match wins inside a pass. Titles are tried before the full text.
_CATEGORY_WORDS = [
    ("stories", r"story ?times?|stories|\bstory\b|book (?:club|swap|group)|\bauthor\b|\bread(?:ing)?\b(?! room)|\bbabytime\b|cuentos?"),
    ("food", r"\bbak(?:ery|ing|e)\b|\bcocoa\b|\bchocolate\b|\bpizza\b|\bfood\b|\bcook(?:ing|ies|ie)?\b|\brestaurant|\bkids eat free\b|\btasting\b|\bpancakes?\b|\bcafe\b|\bdinner\b|\bbrunch\b|\bcandy\b|\bgingerbread\b"),
    ("festivals", r"\bfestival\b|\bparade\b|\bcultur(?:e|al)\b|\bheritage\b|\bfair\b|\bcelebrat(?:e|ion)\b|\bvillage day\b|\blanterns?\b|\blunar new year\b|\bmenorah\b|\btree lighting\b|\bmuseum\b|\bhistoric\b"),
    ("sports", r"\bsports?\b|\bsoccer\b|\bbasketball\b|\bskat(?:e|ing)\b|\bswim|\baquatics?\b|\bgym\b|\byoga\b|\bhik(?:e|ing)\b|\b(?:nature|plant|story) walk\b|\bwalk\b|\brun\b|\b5k\b|\boutdoors?\b|\bpark\b|\bnature\b|\bseed\b|\bgarden|\bsled|\bbirding\b|\bfarm\b"),
    ("arts", r"\bart(?:s|ists?)?\b|\bmusic(?:al)?\b|\bconcert\b|\bjamboree\b|\bdanc(?:e|ing)\b|\bceilidh\b|\bmovies?\b|\bfilm\b|\bscreening\b|\bcinema\b|\btheat(?:er|re)\b|\bpuppets?\b|\bmagic\b(?!:)|\bcraft(?:s|ing|ers)?\b|\bpaint|\bdraw(?:ing)?\b|\bsew(?:ing)?\b|\bfiber\b|\bpaper flowers\b|\bsing\b|\bsongs?\b|\bmasters\b|\bstudio\b|\billustrat|\bmake(?:r|rspace)\b|\bjr\b"),
    ("stories", r"\bscience\b|\bstem\b|\bsteam\b|\bcod(?:e|ing)\b|\bchess\b|\blego\b|\bblocks\b|\blearn|\blibrary\b|\bgames?\b|\bbingo\b|\bpuzzles?\b|\bmeetup\b|\bscavenger\b|\bspanish\b|\blanguage\b|\bworkshop\b|\bplay(?:dates?|groups?|time)?\b|\bstuffed animal\b"),
]


def category_of(source: Source, event: RawEvent) -> str | None:
    title = re.sub(r"\b(?:free|public) library\b|library center", "", event.title, flags=re.I)
    if source.category:
        return source.category
    if re.match(r"WNC:", title):
        return "arts"
    for text in (title, ", ".join(event.tags), event.text):
        for category, pattern in _CATEGORY_WORDS:
            if re.search(pattern, text, re.I):
                return category
    return None


_KINDS = [
    (r"story ?times?|babytime|cuentos", "Stories and songs"),
    (r"scavenger hunt", "A scavenger hunt"),
    (r"puppet", "A puppet show"),
    (r"\bmagic\b(?!:)", "A magic show"),
    (r"book swap", "A book swap"),
    (r"book (?:club|group)", "A book club"),
    (r"open house|showcase", "A chance to look around and try things out"),
    (r"\bmuseum\b|historic", "A museum visit"),
    (r"lantern", "A lantern-making workshop"),
    (r"\bconcert\b|\bjamboree\b|\bchorus\b|\borchestra\b", "Live music"),
    (r"\bdanc(?:e|ing)\b|ceilidh", "Music and dancing"),
    (r"\bmovies?\b|\bfilm\b|\breel\b|\bWNC:|screening", "A film screening"),
    (r"\bmusic\b", "Music"),
    (r"\bsew(?:ing)?\b|\bfiber\b|\bcraft|\bart(?:s|ists?)?\b|\bmasters\b|\bpaint|\bdraw|\billustrat|paper flowers|\bstudio\b", "Hands-on art and crafts"),
    (r"cocoa|chocolate|\bbak(?:e|ing|ery)\b|\bcook", "A food event"),
    (r"\bwalk\b|\bhike\b", "A guided walk"),
    (r"\bskat(?:e|ing)\b", "Skating"),
    (r"\b(?:basketball|hockey|soccer|football|baseball|lacrosse)\b", "A live game or sports session"),
    (r"\bswim", "Swimming"),
    (r"open gym|\bgym\b|gymnastics", "Gym time"),
    (r"\bblocks\b|\blego\b", "Building and open play"),
    (r"\bgames?\b|\bbingo\b|\bchess\b|\bpuzzles?\b|\bgathering meetup\b", "Games"),
    (r"\bcod(?:e|ing)\b|\bstem\b|\bscience\b", "Hands-on science and technology"),
    (r"\bfestival\b|\bfair\b|\bparade\b|\bcelebration\b", "A community celebration"),
    (r"\bplay\b|\bfamily fun\b", "Open play"),
    (r"workshop", "A workshop"),
]


def summary_of(event: RawEvent, category: str | None) -> str:
    """Write our own one-line description. Source wording is never copied."""
    for pattern, kind in _KINDS:
        if re.search(pattern, event.title, re.I):
            return kind + "."
    return {
        "arts": "An arts and music event.",
        "sports": "Something active.",
        "food": "A food event.",
        "festivals": "A community and culture event.",
        "stories": "A stories and learning event.",
    }.get(category or "", "See the original listing for what to expect.")


def group_of(category: str | None, title: str, summary: str) -> str | None:
    """The kind of outing a parent browses by. Finer than the category, which older app versions still read."""
    if category == "arts":
        if "crafts" in summary:
            return "crafts"
        return "music" if re.search(r"\bmusic\b(?! event)|\bdancing\b", summary, re.I) else "shows"
    if category == "stories":
        is_story = re.search(r"\bstor(?:y|ies)\b|\bbook\b", summary, re.I) and "learning event" not in summary
        return "stories" if is_story or re.search(r"\bstor(?:y|ies|ytime)\b|\bbooks?\b|\bstuffed animal\b|\bcuentos?\b", title, re.I) else "play"
    return {"festivals": "culture"}.get(category or "", category)


def registration_of(text: str) -> str:
    if re.search(r"\bno (?:tickets? or )?(?:(?:advance|prior) )?(?:pre-?)?(?:registration|sign[- ]?up|ticket|rsvp)s?\b[^.]{0,30}(?:required|needed|necessary)|\bregistration (?:is )?not (?:required|needed)|\bdrop[- ]?ins?\b|\bdrop into\b", text, re.I):
        return "none"
    if re.search(r"\bregist(?:er|ration)\b|\bsign up\b|\brsvp\b|\btickets? (?:is |are )?required\b|\breserve\b", text, re.I):
        return "required"
    return "unknown"
