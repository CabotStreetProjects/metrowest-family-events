"""Check the hand-kept list of places, which the app downloads as it is."""

import json
from datetime import date
from pathlib import Path
from urllib.parse import urlparse

import pytest

from metrowest_events.model import TOWNS

# A place asked for by name, outside the towns whose events are listed.
ONE_OFFS = {"lookout-farm": "Natick"}

FILE = Path(__file__).parent.parent / "places.json"
LIST = json.loads(FILE.read_text("utf-8")) if FILE.exists() else {"version": 1, "checkedAt": "2026-12-31", "places": []}
GROUPS = {"crafts", "music", "shows", "sports", "stories", "play", "culture", "food"}
FIELDS = {"id", "name", "kind", "group", "town", "address", "ages", "price", "registration", "summary", "url", "venues", "sources"}


def test_list():
    assert LIST["version"] == 1
    assert date.fromisoformat(LIST["checkedAt"]) <= date.today()
    for field in ("id", "name"):
        values = [(p[field], p["town"]) if field == "name" else p[field] for p in LIST["places"]]
        assert len(values) == len(set(values)), f"two places share a {field}"


@pytest.mark.parametrize("place", LIST["places"], ids=lambda p: p["id"])
def test_place(place):
    assert FIELDS <= set(place) <= FIELDS | {"note"}
    assert (place["town"] in TOWNS or ONE_OFFS.get(place["id"]) == place["town"]) and place["group"] in GROUPS
    assert place["name"] and place["kind"] and len(place["kind"]) <= 40
    assert ", MA" in place["address"], "a street address, for directions"
    if place["ages"]:
        assert set(place["ages"]) <= {"min", "minMonths", "max", "only"} and place["ages"].get("only") in (None, True)
        low, high = place["ages"]["min"], place["ages"]["max"]
        assert "minMonths" not in place["ages"] or (low == 0 and 0 < place["ages"]["minMonths"] < 12)
        assert isinstance(low, int) and low >= 0 and (high is None or (isinstance(high, int) and high >= low))
    assert place["price"]["kind"] in {"free", "paid", "mixed", "unknown"} and len(place["price"].get("note") or "") <= 60
    assert place["registration"] in {"none", "required", "unknown"}
    assert 0 < len(place["summary"]) <= 140 and "@" not in json.dumps(place)
    assert urlparse(place["url"]).scheme in {"https", "http"} and "utm_" not in place["url"]
    assert all(isinstance(v, str) and v for v in place["venues"] + place["sources"])
