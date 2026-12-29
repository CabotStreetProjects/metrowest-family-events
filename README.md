# MetroWest family events

`events.json` lists family events for the coming weekends in Newton, Needham, Waltham, Wellesley and Brookline, Massachusetts. It is refreshed about every hour, and the MetroWest Family Activities app reads it.

Every event credits and links to the calendar that published it. Check the original listing before you go, because times and places can change.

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
