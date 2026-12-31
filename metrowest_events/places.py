"""Work out the town, venue name and street address from a free-text location."""

from __future__ import annotations

import re

from .model import TOWNS, Source

NEWTON_VILLAGES = (
    "Auburndale", "Chestnut Hill", "Newton Centre", "Newton Center", "Newton Corner", "Newton Highlands",
    "Newton Lower Falls", "Newton Upper Falls", "Newtonville", "Nonantum", "Oak Hill", "Thompsonville",
    "Waban", "West Newton",
)
OTHER_TOWNS = (
    "Allston", "Arlington", "Belmont", "Boston", "Brighton", "Cambridge", "Concord", "Dedham", "Dover",
    "Framingham", "Jamaica Plain", "Lexington", "Lincoln", "Natick", "Norwood", "Roslindale", "Roxbury",
    "Somerville", "Sudbury", "Wayland", "Westwood",
)
NEWTON_ZIPS = {"02456", "02458", "02459", "02460", "02461", "02462", "02464", "02465", "02466", "02468", "02495"}

# Places the calendars name without a full address, or by address alone.
# (pattern, name or None to keep the calendar's own, address, town)
KNOWN_PLACES = [
    (r"newton free library|\b330 homer st", "Newton Free Library", "330 Homer St, Newton, MA 02459", "Newton"),
    (r"cooper center|\b345 walnut st", "Cooper Center for Active Living", "345 Walnut St, Newton, MA 02460", "Newton"),
    (r"hyde (community )?center|\b90 lincoln st", "Hyde Community Center", "90 Lincoln St, Newton, MA 02461", "Newton"),
    (r"all newton music school|\b321 chestnut st", "All Newton Music School", "321 Chestnut St, Newton, MA 02465", "Newton"),
    (r"west newton cinema|\b1296 washington st", "West Newton Cinema", "1296 Washington St, Newton, MA 02465", "Newton"),
    (r"waban library center|\b1608 beacon st", "Waban Library Center", "1608 Beacon St, Newton, MA 02468", "Newton"),
    (r"scand[ai]navian cultural center|\b206 waltham st", "Scandinavian Cultural Center", "206 Waltham St, Newton, MA 02465", "Newton"),
    (r"conte forum", "Conte Forum, Boston College", "2601 Beacon St, Chestnut Hill, MA 02467", "Newton"),
    # Library branches. Checked only for libraries, because theaters and shops share these names.
    (r"coolidge corner", None, "31 Pleasant St, Brookline, MA 02446", "Brookline"),
    (r"putterham", None, "959 West Roxbury Pkwy, Brookline, MA 02467", "Brookline"),
    (r"brookline village", None, "361 Washington St, Brookline, MA 02445", "Brookline"),
    (r"hills branch", None, "210 Washington St, Wellesley, MA 02481", "Wellesley"),
    (r"fells branch", None, "308 Weston Rd, Wellesley, MA 02482", "Wellesley"),
    (r"weston public library", None, "87 School St, Weston, MA 02493", "Weston"),
    (r"saltonstall park", "Saltonstall Park", "149 Main St, Watertown, MA 02472", "Watertown"),
    (r"watertown free public library", None, "123 Main St, Watertown, MA 02472", "Watertown"),
    (r"wellesley free library|main library", None, "530 Washington St, Wellesley, MA 02482", "Wellesley"),
]
_STREET = re.compile(
    r"\b\d{1,5}[A-Z]?\s+(?:[A-Z][\w.'’]*\s+){1,4}?"
    r"(?:St|Street|Ave|Avenue|Rd|Road|Blvd|Boulevard|Pkwy|Parkway|Ln|Lane|Dr|Drive|Pl|Place|Sq|Square|Ter|Terrace|Way|Ct|Court)\b\.?"
)


def town_of(text: str) -> str | None:
    """The one allowed town the text names, "other" for a town outside the list, or None."""
    if zips := re.findall(r"\b0\d{4}\b", text):
        if zips[-1] in NEWTON_ZIPS:
            return "Newton"
    # A street can carry a town's name, as in "Brookline St, Needham".
    without_streets = _STREET.sub(" ", text)
    # The town normally comes last in an address, after a venue that may carry another town's name.
    places = [(town, town) for town in TOWNS] + [(v, "Newton") for v in NEWTON_VILLAGES] + [(t, "other") for t in OTHER_TOWNS]
    hits = [
        (match.end(), len(name), town)
        for name, town in places
        for match in re.finditer(rf"\b{name}\b", without_streets, re.I)
    ]
    return max(hits)[2] if hits else None


def locate(source: Source, location: str, title: str) -> tuple[str, str, str | None] | None:
    """Return (town, venue, address), or None when the place is unknown or outside the towns covered."""
    location = re.sub(r"\s+", " ", location.replace("\n", ", ")).strip(" ,")
    own_library = source.library and source.venue

    searchable = location or title
    if own_library and town_of(location) is None:
        searchable = f"{location}, {source.venue}"
    for pattern, name, address, town in KNOWN_PLACES:
        if source.wide_area and town_of(location) != town:
            continue
        if name is None and not re.search("library", searchable + (source.venue or "" if own_library else ""), re.I):
            continue
        if (town == source.town or not own_library) and re.search(pattern, searchable, re.I):
            venue = name or source.venue or _venue_name(location)
            if own_library and town == "Brookline" and town_of(location) is None:
                branch = re.search(r"coolidge corner|putterham|brookline village", location, re.I)
                if branch:
                    venue = f"{source.venue}, {branch.group(0).title()}"
            return town, venue, address

    if not location:
        return None
    if source.wide_area:
        # The last part is the town. An unfamiliar one means the event is outside the towns covered.
        parts = [part.strip() for part in location.split(",")]
        parts = [part for part in parts if part and not re.fullmatch(r"(?:MA|Mass\.?|Massachusetts|United States)?\s*(?:\d{5}(?:-\d{4})?)?", part, re.I)]
        town = town_of(parts[-1]) if parts else None
        if town is None:
            return None
    else:
        town = town_of(location)
    if town == "other":
        return None
    street = _STREET.search(location)
    if town is None:
        if not (street or own_library):
            return None
        town = source.town
    venue = source.venue if own_library and town_of(location) == source.town else _venue_name(location)
    address = f"{street.group(0).rstrip('.')}, {town}, MA" if street else None
    if not address and venue.lower() in (*(t.lower() for t in TOWNS), "ma"):
        return None
    return town, venue, address


def _venue_name(location: str) -> str:
    parts = [part.strip() for part in location.split(",") if part.strip()]
    if not parts:
        return location
    match = _STREET.search(parts[0])
    if match and match.start() == 0:
        return match.group(0).rstrip(".")
    name = re.sub(r"\s*\([^)]*\)$", "", parts[0])
    return re.sub(rf"\s+[-–—]\s+(?:{'|'.join((*NEWTON_VILLAGES, *TOWNS))})$", "", name)
