import argparse
import html
import json
import sys
from datetime import date, datetime, time, timedelta
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen


SCHEDULE_URL = "https://api.tvmaze.com/schedule"
WEB_SCHEDULE_URL = "https://api.tvmaze.com/schedule/web"
REPORT_FILE = Path(__file__).resolve().with_name("uk_evening_guide.html")
WINDOW_START = time(18, 0)
WINDOW_END = time(22, 0)


def parse_date(value):
    try:
        return date.fromisoformat(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError("Use a date in YYYY-MM-DD format.") from error


def fetch_schedule_endpoint(url, query):
    request = Request(
        "{}?{}".format(url, urlencode(query)),
        headers={"User-Agent": "TVMaze-Evening-Guide/1.0"},
    )
    try:
        with urlopen(request, timeout=20) as response:
            data = json.loads(response.read().decode("utf-8"))
    except HTTPError as error:
        raise RuntimeError("TVMaze returned HTTP {}.".format(error.code)) from error
    except (URLError, TimeoutError) as error:
        raise RuntimeError("Could not reach TVMaze: {}".format(error)) from error
    except json.JSONDecodeError as error:
        raise RuntimeError("TVMaze returned invalid JSON.") from error

    if not isinstance(data, list):
        raise RuntimeError("TVMaze returned an unexpected schedule format.")
    return data


def fetch_schedule(schedule_date):
    query = {"country": "GB", "date": schedule_date.isoformat()}
    broadcast_episodes = fetch_schedule_endpoint(SCHEDULE_URL, query)
    web_episodes = fetch_schedule_endpoint(WEB_SCHEDULE_URL, query)
    episodes_by_airing = {}

    for episode in broadcast_episodes:
        normalized = dict(episode)
        show = normalized.get("show") or {}
        normalized["_guide_channel"] = show.get("network") or show.get("webChannel") or {}
        channel = normalized["_guide_channel"]
        key = (
            normalized.get("id"),
            normalized.get("airdate"),
            normalized.get("airtime"),
            channel.get("id") or channel.get("name"),
        )
        episodes_by_airing[key] = normalized

    for episode in web_episodes:
        normalized = dict(episode)
        show = (normalized.get("_embedded") or {}).get("show")
        if not isinstance(show, dict):
            raise RuntimeError("TVMaze web schedule entry is missing its show details.")
        normalized["show"] = show
        normalized["_guide_channel"] = show.get("webChannel") or show.get("network") or {}
        channel = normalized["_guide_channel"]
        key = (
            normalized.get("id"),
            normalized.get("airdate"),
            normalized.get("airtime"),
            channel.get("id") or channel.get("name"),
        )
        episodes_by_airing[key] = normalized

    return list(episodes_by_airing.values())


def get_airtime(episode):
    value = episode.get("airtime")
    if not value:
        return None
    try:
        return datetime.strptime(value, "%H:%M").time()
    except ValueError as error:
        raise RuntimeError(
            "TVMaze returned an invalid airtime: {}".format(value)
        ) from error


def get_runtime(episode, show):
    return episode.get("runtime") or show.get("averageRuntime") or show.get("runtime")


def get_evening_airings(episodes):
    airings = []
    for episode in episodes:
        airtime = get_airtime(episode)
        if airtime is None or not WINDOW_START <= airtime <= WINDOW_END:
            continue
        show = episode.get("show") or {}
        airings.append((airtime, episode, show, get_runtime(episode, show)))
    return sorted(
        airings,
        key=lambda airing: (airing[0], airing[2].get("name", "").casefold()),
    )


def format_rating(rating):
    average = (rating or {}).get("average")
    return "{}/10".format(average) if average is not None else "Not rated"


def format_episode(episode):
    season = episode.get("season")
    number = episode.get("number")
    if season is not None and number is not None:
        return "S{:02d}E{:02d} - {}".format(
            season, number, episode.get("name") or "Untitled episode"
        )
    return episode.get("name") or "Episode title not listed"


def format_end_time(schedule_date, airtime, runtime):
    if not isinstance(runtime, (int, float)) or runtime <= 0:
        return "end time not listed"
    end = datetime.combine(schedule_date, airtime) + timedelta(minutes=runtime)
    suffix = " (+1 day)" if end.date() != schedule_date else ""
    return end.strftime("%H:%M") + suffix


def describe_airing(schedule_date, airtime, episode, show, runtime):
    title = show.get("name") or "Untitled show"
    episode_title = format_episode(episode)
    start = airtime.strftime("%H:%M")
    end = format_end_time(schedule_date, airtime, runtime)
    runtime_text = (
        "{} min".format(runtime)
        if isinstance(runtime, (int, float)) and runtime > 0
        else "duration not listed"
    )
    channel = episode.get("_guide_channel") or {}
    channel_name = channel.get("name") or "Channel not listed"
    genres = ", ".join(show.get("genres") or []) or "Genres not listed"

    print(
        "{}-{} | {} | {} | {}".format(
            start, end, title, episode_title, runtime_text
        )
    )
    print("  Channel: {}".format(channel_name))
    print("  Show rating: {}".format(format_rating(show.get("rating"))))
    print("  Episode rating: {}".format(format_rating(episode.get("rating"))))
    print("  Status: {} | Genres: {}".format(show.get("status") or "Not listed", genres))
    if show.get("url"):
        print("  TVMaze: {}".format(show["url"]))


def get_channels(airings):
    return sorted(
        {
            airing[1].get("_guide_channel", {}).get("name")
            for airing in airings
            if airing[1].get("_guide_channel", {}).get("name")
        },
        key=str.casefold,
    )


def build_airing_card(schedule_date, airing):
    airtime, episode, show, runtime = airing
    title = html.escape(str(show.get("name") or "Untitled show"))
    episode_title = html.escape(format_episode(episode))
    channel = episode.get("_guide_channel") or {}
    channel_name = html.escape(str(channel.get("name") or "Channel not listed"))
    status = html.escape(str(show.get("status") or "Status not listed"))
    genres = show.get("genres") or []
    genre_tags = "".join(
        '<span class="genre-tag">{}</span>'.format(html.escape(str(genre)))
        for genre in genres
    )
    if not genre_tags:
        genre_tags = '<span class="genre-tag muted">Genres not listed</span>'

    start = airtime.strftime("%H:%M")
    end = format_end_time(schedule_date, airtime, runtime)
    runtime_text = (
        "{} min".format(runtime)
        if isinstance(runtime, (int, float)) and runtime > 0
        else "Duration not listed"
    )
    show_rating = format_rating(show.get("rating"))
    episode_rating = format_rating(episode.get("rating"))
    rating_value = (show.get("rating") or {}).get("average")
    rating_class = "rated" if rating_value is not None else "unrated"
    search_text = " ".join(
        [
            str(show.get("name") or ""),
            format_episode(episode),
            str(channel.get("name") or ""),
            " ".join(str(genre) for genre in genres),
        ]
    )
    escaped_search = html.escape(search_text.casefold(), quote=True)

    link = ""
    show_url = show.get("url")
    if show_url:
        parsed_url = urlsplit(show_url)
        if parsed_url.scheme == "https" and parsed_url.hostname == "www.tvmaze.com":
            link = (
                '<a class="details-link" href="{}" target="_blank" '
                'rel="noopener noreferrer">TVMaze details <span aria-hidden="true">&rarr;</span></a>'
            ).format(html.escape(show_url, quote=True))

    return """<article class="airing-card" data-search="{search}">
  <div class="time-rail">
    <time datetime="{start}">{start}</time>
    <span class="time-end">until {end}</span>
  </div>
  <div class="card-content">
    <div class="card-topline">
      <span class="channel-pill"><span class="live-dot"></span>{channel}</span>
      <span class="runtime">{runtime}</span>
    </div>
    <h2>{title}</h2>
    <p class="episode-title">{episode}</p>
    <div class="rating-row">
      <span class="rating-badge {rating_class}"><span aria-hidden="true">&#9733;</span> Show {show_rating}</span>
      <span class="rating-badge secondary">Episode {episode_rating}</span>
      <span class="status">{status}</span>
    </div>
    <div class="genre-row">{genres}</div>
    {link}
  </div>
</article>""".format(
        search=escaped_search,
        start=start,
        end=html.escape(end),
        channel=channel_name,
        runtime=html.escape(runtime_text),
        title=title,
        episode=episode_title,
        rating_class=rating_class,
        show_rating=html.escape(show_rating),
        episode_rating=html.escape(episode_rating),
        status=status,
        genres=genre_tags,
        link=link,
    )


def build_html_report(schedule_date, airings, channels):
    report_date = schedule_date.strftime("%A, %d %B %Y")
    generated_at = datetime.now().astimezone().strftime("%H:%M")
    rated_shows = {}
    for _, _, show, _ in airings:
        average = (show.get("rating") or {}).get("average")
        if isinstance(average, (int, float)):
            rated_shows[show.get("id") or show.get("name")] = (show, average)
    top_rated = max(rated_shows.values(), key=lambda item: item[1]) if rated_shows else None
    if top_rated:
        top_rated_text = "{} ({}/10)".format(
            html.escape(str(top_rated[0].get("name") or "Untitled show")),
            html.escape(str(top_rated[1])),
        )
    else:
        top_rated_text = "Ratings unavailable"

    if airings:
        cards = "\n".join(
            build_airing_card(schedule_date, airing) for airing in airings
        )
        empty_state = ""
    else:
        cards = ""
        empty_state = """
<div class="empty-state">
  <div class="empty-icon" aria-hidden="true">&#9733;</div>
  <h2>A quiet evening</h2>
  <p>TVMaze has no UK listings in this time window for this date.</p>
</div>"""

    channel_tags = "".join(
        '<span class="channel-tag">{}</span>'.format(html.escape(channel))
        for channel in channels
    )
    if not channel_tags:
        channel_tags = '<span class="channel-tag muted">No channels listed</span>'

    report = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="color-scheme" content="dark">
  <title>UK Evening TV Guide - {date}</title>
  <style>
    :root {{
      color-scheme: dark;
      --ink: #f2f5ff;
      --muted: #9da9c5;
      --panel: #121b31;
      --panel-soft: #17233c;
      --line: rgba(183, 199, 236, .12);
      --violet: #9b8cff;
      --mint: #65e5c4;
      --gold: #ffd477;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      min-height: 100vh;
      color: var(--ink);
      background:
        radial-gradient(ellipse at 12% 0%, rgba(116, 87, 255, .2), transparent 34rem),
        radial-gradient(ellipse at 95% 16%, rgba(47, 212, 177, .12), transparent 28rem),
        #090e1b;
      font: 15px/1.5 "Segoe UI", Inter, system-ui, -apple-system, sans-serif;
    }}
    .page {{ width: min(1120px, calc(100% - 40px)); margin: 0 auto; padding: 48px 0 36px; }}
    .hero {{
      position: relative;
      overflow: hidden;
      padding: clamp(26px, 5vw, 52px);
      border: 1px solid rgba(206, 214, 255, .15);
      border-radius: 28px;
      background: linear-gradient(125deg, rgba(35, 44, 78, .96), rgba(20, 32, 54, .92) 58%, rgba(20, 57, 57, .86));
      box-shadow: 0 28px 80px rgba(0, 0, 0, .28);
    }}
    .hero::after {{
      content: "";
      position: absolute;
      width: 280px;
      height: 280px;
      right: -88px;
      top: -150px;
      border: 1px solid rgba(255, 255, 255, .14);
      border-radius: 50%;
      box-shadow: 0 0 0 28px rgba(255, 255, 255, .025), 0 0 0 58px rgba(255, 255, 255, .02);
      pointer-events: none;
    }}
    .eyebrow, .section-kicker {{ color: var(--mint); font-size: .72rem; font-weight: 800; letter-spacing: .18em; text-transform: uppercase; }}
    .hero-main {{ display: flex; justify-content: space-between; align-items: flex-end; gap: 30px; position: relative; z-index: 1; }}
    h1 {{ max-width: 700px; margin: 14px 0 8px; font-size: clamp(2.4rem, 6vw, 4.65rem); line-height: .98; letter-spacing: -.055em; }}
    .hero-copy {{ color: #c1cbe1; font-size: 1.06rem; margin: 14px 0 0; }}
    .date-card {{ min-width: 190px; padding: 17px 20px; border: 1px solid rgba(255,255,255,.15); border-radius: 18px; background: rgba(7, 13, 27, .32); }}
    .date-card strong {{ display: block; font-size: 1.12rem; }}
    .date-card span {{ color: var(--muted); font-size: .83rem; }}
    .stats {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 12px; margin-top: 34px; position: relative; z-index: 1; }}
    .stat {{ padding: 16px 18px; border: 1px solid rgba(255,255,255,.1); border-radius: 16px; background: rgba(8, 15, 31, .3); }}
    .stat-label {{ display: block; color: var(--muted); font-size: .77rem; letter-spacing: .04em; }}
    .stat-value {{ display: block; margin-top: 4px; font-size: 1.2rem; font-weight: 750; }}
    .toolbar {{ display: flex; justify-content: space-between; align-items: flex-end; gap: 24px; margin: 42px 2px 18px; }}
    .toolbar h2 {{ margin: 5px 0 3px; font-size: 1.65rem; letter-spacing: -.035em; }}
    .toolbar p {{ margin: 0; color: var(--muted); }}
    .search-wrap {{ width: min(330px, 100%); }}
    .search-wrap label {{ display: block; margin-bottom: 6px; color: var(--muted); font-size: .8rem; }}
    .search-wrap input {{ width: 100%; padding: 12px 15px; color: var(--ink); border: 1px solid var(--line); border-radius: 12px; outline: none; background: #111a2d; }}
    .search-wrap input:focus {{ border-color: var(--violet); box-shadow: 0 0 0 3px rgba(155, 140, 255, .16); }}
    .channel-list {{ display: flex; flex-wrap: wrap; gap: 8px; margin: 18px 0 26px; }}
    .channel-tag, .channel-pill {{ display: inline-flex; align-items: center; gap: 8px; padding: 6px 11px; border: 1px solid rgba(101,229,196,.22); border-radius: 999px; color: #a7f0dd; background: rgba(101,229,196,.07); font-size: .76rem; font-weight: 700; }}
    .channel-tag.muted, .genre-tag.muted {{ border-color: var(--line); color: var(--muted); background: transparent; }}
    .timeline {{ display: grid; gap: 13px; }}
    .airing-card {{ display: grid; grid-template-columns: 118px 1fr; overflow: hidden; border: 1px solid var(--line); border-radius: 18px; background: linear-gradient(110deg, rgba(18,27,49,.97), rgba(17,26,45,.84)); transition: transform .18s ease, border-color .18s ease, box-shadow .18s ease; }}
    .airing-card:hover {{ transform: translateY(-2px); border-color: rgba(155,140,255,.48); box-shadow: 0 14px 34px rgba(0,0,0,.2); }}
    .airing-card[hidden] {{ display: none; }}
    .time-rail {{ display: flex; flex-direction: column; justify-content: center; padding: 20px; border-right: 1px solid var(--line); background: rgba(155,140,255,.055); }}
    .time-rail time {{ color: var(--mint); font-size: 1.45rem; font-weight: 800; letter-spacing: -.04em; }}
    .time-end {{ margin-top: 3px; color: var(--muted); font-size: .75rem; }}
    .card-content {{ min-width: 0; padding: 18px 22px 17px; }}
    .card-topline {{ display: flex; justify-content: space-between; align-items: center; gap: 12px; }}
    .channel-pill {{ padding: 5px 10px; font-size: .72rem; }}
    .live-dot {{ width: 6px; height: 6px; border-radius: 50%; background: var(--mint); box-shadow: 0 0 10px var(--mint); }}
    .runtime {{ color: var(--muted); font-size: .77rem; }}
    .card-content h2 {{ overflow-wrap: anywhere; margin: 12px 0 2px; font-size: 1.22rem; letter-spacing: -.025em; }}
    .episode-title {{ margin: 0; color: #b6c1d9; font-size: .92rem; }}
    .rating-row, .genre-row {{ display: flex; flex-wrap: wrap; align-items: center; gap: 7px; margin-top: 13px; }}
    .rating-badge {{ padding: 5px 9px; border-radius: 8px; color: #ffe4a0; background: rgba(255,212,119,.1); font-size: .76rem; font-weight: 750; }}
    .rating-badge span {{ color: var(--gold); }}
    .rating-badge.secondary {{ color: #c8c0ff; background: rgba(155,140,255,.12); }}
    .rating-badge.unrated {{ color: var(--muted); background: rgba(157,169,197,.1); }}
    .status {{ margin-left: auto; color: var(--muted); font-size: .75rem; }}
    .genre-tag {{ padding: 4px 8px; border: 1px solid rgba(155,140,255,.18); border-radius: 999px; color: #c9c1ff; background: rgba(155,140,255,.07); font-size: .7rem; }}
    .details-link {{ display: inline-block; margin-top: 14px; color: var(--mint); font-size: .8rem; font-weight: 700; text-decoration: none; }}
    .details-link:hover {{ text-decoration: underline; }}
    .empty-state {{ padding: 54px 24px; text-align: center; border: 1px dashed var(--line); border-radius: 18px; background: rgba(18,27,49,.58); }}
    .empty-state h2 {{ margin: 10px 0 4px; }}
    .empty-state p {{ margin: 0; color: var(--muted); }}
    .empty-icon {{ color: var(--violet); font-size: 2rem; }}
    .footer {{ display: flex; justify-content: space-between; gap: 16px; margin-top: 28px; padding-top: 17px; border-top: 1px solid var(--line); color: var(--muted); font-size: .76rem; }}
    .footer a {{ color: #bfb6ff; text-decoration: none; }}
    .footer a:hover {{ text-decoration: underline; }}
    @media (max-width: 680px) {{
      .page {{ width: min(100% - 24px, 560px); padding-top: 18px; }}
      .hero {{ border-radius: 21px; }}
      .hero-main, .toolbar {{ align-items: stretch; flex-direction: column; }}
      .date-card {{ min-width: 0; }}
      .stats {{ grid-template-columns: 1fr; gap: 8px; margin-top: 22px; }}
      .stat {{ display: flex; justify-content: space-between; align-items: center; }}
      .stat-value {{ margin-top: 0; text-align: right; }}
      .toolbar {{ margin-top: 30px; }}
      .search-wrap {{ width: 100%; }}
      .airing-card {{ grid-template-columns: 82px 1fr; }}
      .time-rail {{ padding: 14px 10px; }}
      .time-rail time {{ font-size: 1.16rem; }}
      .card-content {{ padding: 15px 13px; }}
      .status {{ margin-left: 0; }}
      .footer {{ flex-direction: column; }}
    }}
    @media (prefers-reduced-motion: reduce) {{
      *, *::before, *::after {{ scroll-behavior: auto !important; transition: none !important; }}
    }}
  </style>
</head>
<body>
  <main class="page">
    <header class="hero">
      <span class="eyebrow">TVMAZE &nbsp;/&nbsp; UNITED KINGDOM</span>
      <div class="hero-main">
        <div>
          <h1>Your evening,<br>sorted.</h1>
          <p class="hero-copy">The best of tonight's TV, all in one place.</p>
        </div>
        <div class="date-card">
          <strong>{date}</strong>
          <span>18:00 - 22:00 &middot; UK local airtimes</span>
        </div>
      </div>
      <section class="stats" aria-label="Schedule summary">
        <div class="stat"><span class="stat-label">ON THE LINEUP</span><strong class="stat-value">{listing_count}</strong></div>
        <div class="stat"><span class="stat-label">CHANNELS</span><strong class="stat-value">{channel_count}</strong></div>
        <div class="stat"><span class="stat-label">HIGHEST-RATED SHOW</span><strong class="stat-value">{top_rated}</strong></div>
      </section>
    </header>

    <section class="toolbar" aria-labelledby="lineup-title">
      <div>
        <span class="section-kicker">TONIGHT'S LINEUP</span>
        <h2 id="lineup-title">Find your next favourite</h2>
        <p><span id="visible-count">{listing_count} listings</span> &middot; Report generated at {generated_at}</p>
      </div>
      <div class="search-wrap">
        <label for="search">Search shows, channels or genres</label>
        <input id="search" type="search" placeholder="Try comedy, BBC, drama..." autocomplete="off">
      </div>
    </section>

    <section class="channel-list" aria-label="Channels represented">{channel_tags}</section>
    <section class="timeline" id="timeline" aria-label="Evening schedule">{cards}</section>
    {empty_state}
    <p id="no-results" class="empty-state" hidden>No listings match that search. Try another show, channel or genre.</p>

    <footer class="footer">
      <span>Listings and ratings supplied by TVMaze. Schedules may change.</span>
      <span>Built for a better night in &middot; <a href="https://www.tvmaze.com/" target="_blank" rel="noopener noreferrer">TVMaze</a></span>
    </footer>
  </main>
  <script>
    const searchBox = document.getElementById("search");
    const cards = Array.from(document.querySelectorAll(".airing-card"));
    const visibleCount = document.getElementById("visible-count");
    const noResults = document.getElementById("no-results");
    searchBox.addEventListener("input", () => {{
      const query = searchBox.value.trim().toLowerCase();
      let visible = 0;
      cards.forEach((card) => {{
        const matches = card.dataset.search.includes(query);
        card.hidden = !matches;
        if (matches) visible += 1;
      }});
      visibleCount.textContent = `${{visible}} ${{visible === 1 ? "listing" : "listings"}}`;
      noResults.hidden = visible !== 0 || cards.length === 0;
    }});
  </script>
</body>
</html>""".format(
        date=html.escape(report_date),
        listing_count=len(airings),
        channel_count=len(channels),
        top_rated=top_rated_text,
        generated_at=html.escape(generated_at),
        channel_tags=channel_tags,
        cards=cards,
        empty_state=empty_state,
    )
    return "\n".join(line.rstrip() for line in report.splitlines()) + "\n"


def main():
    parser = argparse.ArgumentParser(
        description="List UK TVMaze broadcasts scheduled between 18:00 and 22:00."
    )
    parser.add_argument(
        "--date",
        type=parse_date,
        default=date.today(),
        help="schedule date in YYYY-MM-DD format (defaults to today)",
    )
    args = parser.parse_args()

    try:
        airings = get_evening_airings(fetch_schedule(args.date))
    except RuntimeError as error:
        print("Error: {}".format(error), file=sys.stderr)
        return 1

    channels = get_channels(airings)
    try:
        REPORT_FILE.write_text(
            build_html_report(args.date, airings, channels),
            encoding="utf-8",
        )
    except OSError as error:
        print("Error: could not write HTML report: {}".format(error), file=sys.stderr)
        return 1

    print("UK TV schedule for {} (18:00-22:00, TVMaze local airtimes)".format(args.date))
    print("{} airing(s) found.".format(len(airings)))
    print("Channels represented: {}".format(", ".join(channels) or "None"))
    print("HTML report: {}".format(REPORT_FILE))
    if not airings:
        print("No broadcasts found in this time window.")
        return 0

    for airing in airings:
        describe_airing(args.date, *airing)
    return 0


if __name__ == "__main__":
    sys.exit(main())
