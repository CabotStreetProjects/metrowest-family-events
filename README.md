# MetroWest family events

`events.json` lists family events for the coming weekends in Newton, Needham, Waltham, Wellesley, Brookline and Weston, Massachusetts. It is refreshed about every hour, and the MetroWest Family Activities app reads it.

Every event credits and links to the calendar that published it. Check the original listing before you go, because times and places can change.

`places.json` lists places that are good for children any week, such as libraries, farms and craft studios. It is kept by hand from facts on each place's own website. `venues` and `sources` say which events in `events.json` happen there. `tests/test_places.py` checks it.

## How the list is made

`metrowest_events/` reads the public calendars in `metrowest_events/sources.toml`, removes repeats and anything not meant for families, and keeps at least 40% of each weekend in Newton. It stores facts only, never a calendar's own description.

It identifies itself as `MetroWestFamilyActivities/0.1 (event calendar reader)` and waits between requests to the same site.

## Run it yourself

```
pip install -e ".[dev]"
pytest
metrowest-events --out public --state state
```

`public/events.json` is the list. `state/` keeps copies of source text between runs, so never publish it. The first runs take several minutes, because Community Kangaroo is read one page at a time, up to 150 pages a run. Later runs read only what changed.

To add a calendar, copy a block in `metrowest_events/sources.toml`.
