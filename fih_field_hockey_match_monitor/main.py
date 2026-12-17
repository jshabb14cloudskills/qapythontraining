import argparse
import json
import logging
import sys
from datetime import date, datetime, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


APP_DIR = Path(__file__).resolve().parent
DEFAULT_CONFIG = APP_DIR / "config.json"
LOG_DIR = APP_DIR / "logs"
LOG_FILE = LOG_DIR / "fih_match_monitor.log"
API_ENDPOINT = "https://www.fih.hockey/default.aspx"
API_PARAMS = {
    "methodtype": "3",
    "client": "8696669363",
    "sport": "5",
    "league": "0",
    "timezone": "0000",
    "language": "en",
    "gamestate": "4",
}
API_URL = API_ENDPOINT + "?" + urlencode(API_PARAMS)
API_SOURCE = "International Hockey Federation (FIH) public match feed"
LOCAL_UK_TEAMS = {"GBR", "ENG", "SCO", "WAL"}
LOCAL_TIMEZONE_LABEL = "system local time"
MAX_RESPONSE_BYTES = 2_000_000
LOGGER = logging.getLogger("fih_field_hockey_match_monitor")


class ConfigurationError(ValueError):
    pass


def configure_logging():
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(
        LOG_FILE,
        maxBytes=1_000_000,
        backupCount=3,
        encoding="utf-8",
    )
    handler.setFormatter(
        logging.Formatter(
            "%(asctime)s %(levelname)-8s %(name)s: %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )
    )
    LOGGER.setLevel(logging.INFO)
    LOGGER.propagate = False
    for existing_handler in list(LOGGER.handlers):
        LOGGER.removeHandler(existing_handler)
        existing_handler.close()
    LOGGER.addHandler(handler)


def validate_config(data):
    if not isinstance(data, dict):
        raise ConfigurationError("Configuration must be a JSON object.")

    required_keys = {"team_filter", "events", "output_file"}
    missing = required_keys - set(data)
    unknown = set(data) - required_keys
    if missing:
        raise ConfigurationError(
            "Missing configuration value(s): {}.".format(", ".join(sorted(missing)))
        )
    if unknown:
        raise ConfigurationError(
            "Unknown configuration value(s): {}.".format(", ".join(sorted(unknown)))
        )

    teams = data["team_filter"]
    if isinstance(teams, str):
        teams = [teams]
    if not isinstance(teams, list) or not teams:
        raise ConfigurationError("team_filter must be a non-empty list of UK team codes.")
    normalized_teams = []
    for team in teams:
        if not isinstance(team, str) or not team.strip():
            raise ConfigurationError("Each team_filter entry must be a non-empty string.")
        code = team.strip().upper()
        if code not in LOCAL_UK_TEAMS:
            raise ConfigurationError(
                "team_filter only accepts UK codes: {}.".format(
                    ", ".join(sorted(LOCAL_UK_TEAMS))
                )
            )
        if code not in normalized_teams:
            normalized_teams.append(code)

    events = data["events"]
    if isinstance(events, str):
        events = [events]
    if not isinstance(events, list):
        raise ConfigurationError("events must be a string or list of event-name filters.")
    normalized_events = []
    for event in events:
        if not isinstance(event, str) or not event.strip():
            raise ConfigurationError("Each events entry must be a non-empty string.")
        normalized_events.append(event.strip())

    output_file = data["output_file"]
    if not isinstance(output_file, str) or not output_file.strip():
        raise ConfigurationError("output_file must be a non-empty path.")
    if Path(output_file.strip()).suffix.casefold() not in {".json", ".txt"}:
        raise ConfigurationError("output_file must end with .json or .txt.")

    return {
        "team_filter": normalized_teams,
        "events": normalized_events,
        "output_file": output_file.strip(),
    }


def load_config(path):
    try:
        with Path(path).open("r", encoding="utf-8") as config_file:
            data = json.load(config_file)
    except json.JSONDecodeError as error:
        raise ConfigurationError(
            "Configuration is not valid JSON (line {}, column {}).".format(
                error.lineno, error.colno
            )
        ) from error
    except OSError as error:
        raise ConfigurationError("Could not read configuration file: {}".format(error)) from error
    return validate_config(data)


def fetch_matches():
    request = Request(
        API_URL,
        headers={
            "Accept": "application/json",
            "User-Agent": "FIH-Field-Hockey-Match-Monitor/1.0",
        },
    )
    try:
        with urlopen(request, timeout=20) as response:
            raw_data = response.read(MAX_RESPONSE_BYTES + 1)
    except HTTPError as error:
        raise RuntimeError("FIH returned HTTP {}.".format(error.code)) from error
    except (URLError, TimeoutError) as error:
        raise RuntimeError("Could not reach the FIH match feed: {}".format(error)) from error
    except OSError as error:
        raise RuntimeError("Could not read the FIH response: {}".format(error)) from error

    if len(raw_data) > MAX_RESPONSE_BYTES:
        raise RuntimeError(
            "FIH response exceeded the {} byte safety limit.".format(MAX_RESPONSE_BYTES)
        )
    try:
        data = json.loads(raw_data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise RuntimeError("FIH returned invalid JSON.") from error

    if not isinstance(data, dict) or not isinstance(data.get("matches"), list):
        raise RuntimeError("FIH returned an unexpected match-feed format.")
    return data["matches"]


def local_datetime(value):
    if not isinstance(value, str) or not value:
        raise ValueError("Missing match start time.")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as error:
        raise ValueError("Invalid match start time.") from error
    if parsed.tzinfo is None:
        raise ValueError("Match start time has no timezone.")
    return parsed.astimezone()


def event_matches_filter(event_name, filters):
    if not filters:
        return True
    normalized_name = event_name.casefold()
    return any(value.casefold() in normalized_name for value in filters)


def normalize_participants(participants):
    if not isinstance(participants, list) or len(participants) != 2:
        raise ValueError("Match does not contain two team records.")
    teams = []
    for participant in participants:
        if not isinstance(participant, dict):
            raise ValueError("Match contains an invalid team record.")
        name = participant.get("name")
        code = participant.get("short_name") or participant.get("team_short_name")
        if not isinstance(name, str) or not name.strip():
            raise ValueError("Match contains a team without a name.")
        if not isinstance(code, str) or not code.strip():
            raise ValueError("Match contains a team without a code.")
        is_home = participant.get("is_home")
        if is_home in ("1", 1, True):
            is_home = True
        elif is_home in ("0", 0, False):
            is_home = False
        else:
            raise ValueError("Match does not identify its home and away teams.")
        score = participant.get("value")
        if score is not None and not isinstance(score, (str, int, float)):
            score = str(score)
        teams.append(
            {
                "name": " ".join(name.split()),
                "code": code.strip().upper(),
                "score": score,
                "is_home": is_home,
            }
        )
    return teams


def filter_matches(matches, team_filter, event_filter, target_date):
    selected = []
    for match in matches:
        if not isinstance(match, dict):
            LOGGER.warning("Skipped an invalid record from the FIH feed.")
            continue
        if str(match.get("sport", "")).casefold() != "hockey":
            LOGGER.warning("Skipped a record not identified as field hockey by FIH.")
            continue
        if str(match.get("event_status", "")).casefold() != "match completed":
            continue

        try:
            kickoff = local_datetime(match.get("start_date"))
            teams = normalize_participants(match.get("participants"))
        except ValueError as error:
            LOGGER.warning("Skipped an incomplete FIH match record: %s", error)
            continue
        if kickoff.date() != target_date:
            continue
        team_codes = {team["code"] for team in teams}
        if not team_codes.intersection(team_filter):
            continue

        event_name = match.get("series_name") or match.get("tour_name")
        if not isinstance(event_name, str) or not event_name.strip():
            LOGGER.warning("Skipped a completed FIH match without an event name.")
            continue
        event_name = event_name.strip()
        if not event_matches_filter(event_name, event_filter):
            continue

        home_team = next(team for team in teams if team["is_home"])
        away_team = next(team for team in teams if not team["is_home"])
        home_score = home_team["score"]
        away_score = away_team["score"]
        if home_score is None or away_score is None:
            LOGGER.warning("A completed FIH match has an incomplete score.")
        selected.append(
            {
                "home_team": "{} ({})".format(home_team["name"], home_team["code"]),
                "away_team": "{} ({})".format(away_team["name"], away_team["code"]),
                "match_status": match["event_status"],
                "score": "{} - {}".format(
                    home_score if home_score is not None else "Not supplied",
                    away_score if away_score is not None else "Not supplied",
                ),
            }
        )

    return sorted(
        selected,
        key=lambda item: (item["home_team"].casefold(), item["away_team"].casefold()),
    )


def build_report(matches, config, target_date):
    return {
        "report_name": "FIH Field Hockey Match Monitor",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source": API_SOURCE,
        "source_url": API_URL,
        "filter": {
            "scheduled_date": target_date.isoformat(),
            "timezone": LOCAL_TIMEZONE_LABEL,
            "status": "Match Completed",
            "team_filter": config["team_filter"],
            "events": config["events"],
        },
        "match_count": len(matches),
        "matches": matches,
    }


def write_report(path, report):
    output_path = Path(path)
    if not output_path.is_absolute():
        output_path = APP_DIR / output_path
    output_format = output_path.suffix.casefold()
    if output_format not in {".json", ".txt"}:
        raise ValueError("Report output must use a .json or .txt extension.")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = None
    try:
        with NamedTemporaryFile(
            "w",
            encoding="utf-8",
            newline="\n",
            dir=output_path.parent,
            prefix=output_path.name + ".",
            suffix=".tmp",
            delete=False,
        ) as report_file:
            temporary_path = Path(report_file.name)
            if output_format == ".json":
                json.dump(report, report_file, ensure_ascii=False, indent=2)
                report_file.write("\n")
            else:
                report_file.write(render_text_report(report))
        temporary_path.replace(output_path)
    except OSError:
        if temporary_path is not None:
            try:
                temporary_path.unlink()
            except FileNotFoundError:
                pass
            except OSError as cleanup_error:
                LOGGER.warning("Could not remove temporary report file: %s", cleanup_error)
        raise
    return output_path


def render_text_report(report):
    lines = [
        "FIH Field Hockey Match Report",
        "Date: {} ({})".format(
            report["filter"]["scheduled_date"],
            report["filter"]["timezone"],
        ),
        "Matches: {}".format(report["match_count"]),
        "",
    ]
    if not report["matches"]:
        lines.append("No completed matches matched the configured filters.")
        return "\n".join(lines) + "\n"

    for index, match in enumerate(report["matches"], start=1):
        lines.extend(
            [
                "Match {}".format(index),
                "Home team: {}".format(match["home_team"]),
                "Away team: {}".format(match["away_team"]),
                "Match status: {}".format(match["match_status"]),
                "Score: {}".format(match["score"]),
                "",
            ]
        )
    return "\n".join(lines)


def parse_report_date(value):
    try:
        return date.fromisoformat(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError("Use a date in YYYY-MM-DD format.") from error


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Create a report of today's completed UK field hockey matches from FIH."
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=DEFAULT_CONFIG,
        help="JSON configuration path (default: config.json beside this script).",
    )
    parser.add_argument(
        "--date",
        type=parse_report_date,
        help="Report date in local system time (defaults to today).",
    )
    parser.add_argument(
        "--output",
        help="Override the configured report path.",
    )
    args = parser.parse_args(argv)

    try:
        configure_logging()
    except OSError as error:
        logging.basicConfig(level=logging.CRITICAL, format="%(levelname)s: %(message)s")
        logging.critical("Could not initialize match-monitor logging: %s", error)
        print("Error: could not initialize logging: {}".format(error), file=sys.stderr)
        return 1

    try:
        config = load_config(args.config)
    except ConfigurationError as error:
        LOGGER.error("Configuration error: %s", error)
        print("Error: {}".format(error), file=sys.stderr)
        return 2

    target_date = args.date or datetime.now().astimezone().date()
    LOGGER.info(
        "Starting FIH match report for %s; teams=%s events=%s.",
        target_date.isoformat(),
        ",".join(config["team_filter"]),
        ",".join(config["events"]) or "all",
    )

    try:
        matches = fetch_matches()
    except RuntimeError as error:
        LOGGER.error("Could not retrieve FIH match data: %s", error)
        print("Error: {}".format(error), file=sys.stderr)
        return 1

    selected_matches = filter_matches(
        matches,
        config["team_filter"],
        config["events"],
        target_date,
    )
    report = build_report(selected_matches, config, target_date)
    output_file = args.output or config["output_file"]
    try:
        saved_path = write_report(output_file, report)
    except (OSError, ValueError) as error:
        LOGGER.critical("Could not write the match report: %s", error)
        print("Error: could not write report: {}".format(error), file=sys.stderr)
        return 1

    if selected_matches:
        LOGGER.info(
            "Report created with %d completed match(es) from %d FIH feed record(s): %s.",
            len(selected_matches),
            len(matches),
            saved_path,
        )
    else:
        LOGGER.warning(
            "No completed UK matches matched the filters for %s; empty report created at %s.",
            target_date.isoformat(),
            saved_path,
        )

    print("FIH Field Hockey Match Monitor")
    print("Date: {} ({})".format(target_date.isoformat(), LOCAL_TIMEZONE_LABEL))
    print("Completed matches: {}".format(len(selected_matches)))
    for match in selected_matches:
        print("{} vs {}".format(match["home_team"], match["away_team"]))
        print("  Match status: {}".format(match["match_status"]))
        print("  Score: {}".format(match["score"]))
    print("Report: {}".format(saved_path))
    print("Log: {}".format(LOG_FILE))
    return 0


if __name__ == "__main__":
    sys.exit(main())
