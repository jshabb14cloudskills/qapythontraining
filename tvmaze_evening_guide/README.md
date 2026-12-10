# TVMaze UK Evening Guide

This command-line program combines TVMaze's UK broadcast schedule and UK-local
web/streaming schedule, then lists episodes that start between 18:00 and 22:00,
inclusive. It deduplicates entries for the same episode, channel, and airtime.
It prints a concise terminal summary and creates a polished, searchable HTML
report. Each airing includes the show and episode title, start and estimated
end times, runtime, show and episode ratings, channel, status, and genres.

TVMaze primarily provides TV-series and episode data; it is not a general film
catalogue. The guide includes channels and listings represented in TVMaze; it
cannot show listings that TVMaze does not provide. Global streaming services
are not included because TVMaze does not associate them with a specific country.
Airtimes are those supplied by TVMaze for the UK schedule.

## Requirements

- Python 3.7 or later
- An internet connection

No API key, account, or third-party Python packages are needed.

## Run

From this directory, run:

```powershell
python main.py
```

By default, the program uses today's date. To look up another date:

```powershell
python main.py --date 2026-12-10
```

After it runs, open `uk_evening_guide.html` in a browser. The report is saved
next to `main.py` and refreshed each time the program runs. It includes a
search box for filtering by show, channel, or genre and needs no external
assets or packages.

The schedule is retrieved from the [TVMaze schedule API](https://www.tvmaze.com/api#schedule).
