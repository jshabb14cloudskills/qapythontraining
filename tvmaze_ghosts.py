import json
import sys
from html.parser import HTMLParser
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


SEARCH_URL = "https://api.tvmaze.com/search/shows"


class SummaryTextParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []

    def handle_data(self, data):
        self.parts.append(data)


def fetch_search_results():
    url = "{}?{}".format(SEARCH_URL, urlencode({"q": "Ghosts"}))
    request = Request(url, headers={"User-Agent": "TVMaze-Ghosts-Info/1.0"})
    try:
        with urlopen(request, timeout=20) as response:
            return json.loads(response.read().decode("utf-8"))
    except HTTPError as error:
        raise RuntimeError(
            "TVMaze returned HTTP {}.".format(error.code)
        ) from error
    except (URLError, TimeoutError) as error:
        raise RuntimeError("Could not reach TVMaze: {}".format(error)) from error
    except json.JSONDecodeError as error:
        raise RuntimeError("TVMaze returned invalid JSON.") from error


def exact_ghosts_matches(results):
    return [
        result["show"]
        for result in results
        if result.get("show", {}).get("name", "").casefold() == "ghosts"
    ]


def choose_show(shows):
    if not shows:
        raise RuntimeError("TVMaze did not return a show titled exactly 'Ghosts'.")
    if len(shows) == 1:
        return shows[0]

    print("TVMaze has several shows titled Ghosts:")
    for index, show in enumerate(shows, start=1):
        premiered = show.get("premiered") or "premiere date unknown"
        network = show.get("network") or show.get("webChannel") or {}
        country = network.get("country") or {}
        country_name = country.get("name") or "country unknown"
        print(
            "  {}. {} ({}, {})".format(
                index, show.get("name", "Ghosts"), premiered[:4], country_name
            )
        )

    while True:
        selection = input("Choose a show number: ").strip()
        try:
            index = int(selection)
        except ValueError:
            print("Enter one of the listed numbers.")
            continue
        if 1 <= index <= len(shows):
            return shows[index - 1]
        print("Choose a number from 1 to {}.".format(len(shows)))


def plain_summary(summary):
    if not summary:
        return "No summary available."
    parser = SummaryTextParser()
    parser.feed(summary)
    text = " ".join(" ".join(parser.parts).split())
    return text or "No summary available."


def show_details(show):
    schedule = show.get("schedule") or {}
    days = schedule.get("days") or []
    time = schedule.get("time") or ""
    schedule_text = ", ".join(days) if days else "No days listed"
    if time:
        schedule_text += " at " + time

    runtime = show.get("runtime") or show.get("averageRuntime")
    runtime_text = "{} minutes".format(runtime) if runtime else "Not listed"
    rating = (show.get("rating") or {}).get("average")
    rating_text = "{}/10".format(rating) if rating is not None else "Not rated"
    network = show.get("network") or show.get("webChannel") or {}
    country = network.get("country") or {}
    network_text = network.get("name") or "Not listed"
    if country.get("name"):
        network_text += " ({})".format(country["name"])
    genres = ", ".join(show.get("genres") or []) or "Not listed"

    print("\nTVMaze details for {}".format(show.get("name", "Ghosts")))
    print("Type: {}".format(show.get("type") or "Not listed"))
    print("Language: {}".format(show.get("language") or "Not listed"))
    print("Status: {}".format(show.get("status") or "Not listed"))
    print(
        "Aired: {} to {}".format(
            show.get("premiered") or "Not listed",
            show.get("ended") or ("ongoing" if show.get("status") == "Running" else "Not listed"),
        )
    )
    print("Rating: {}".format(rating_text))
    print("Episode runtime: {}".format(runtime_text))
    print("Schedule: {} (TVMaze local time)".format(schedule_text))
    print("Network: {}".format(network_text))
    print("Genres: {}".format(genres))
    if show.get("url"):
        print("TVMaze page: {}".format(show["url"]))
    print("Summary: {}".format(plain_summary(show.get("summary"))))


def main():
    try:
        show = choose_show(exact_ghosts_matches(fetch_search_results()))
    except RuntimeError as error:
        print("Error: {}".format(error), file=sys.stderr)
        return 1
    show_details(show)
    return 0


if __name__ == "__main__":
    sys.exit(main())
