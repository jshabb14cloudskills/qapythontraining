import json
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch


APP_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(APP_DIR))

import main


class FakeResponse:
    def __init__(self, content):
        self.content = content

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        return False

    def read(self, size=-1):
        return self.content[:size]


def make_match(
    *,
    start_date="2026-12-17T12:00:00+00:00",
    status="Match Completed",
    sport="hockey",
    teams=None,
    event="FIH Pro League",
):
    return {
        "game_id": "match-123",
        "sport": sport,
        "event_status": status,
        "start_date": start_date,
        "series_name": event,
        "gender": "M",
        "venue_name": "Hockey Stadium",
        "participants": teams
        or [
            {"name": "Germany", "short_name": "GER", "value": "1", "is_home": "0"},
            {"name": "Great Britain", "short_name": "GBR", "value": "2", "is_home": "1"},
        ],
    }


class MatchMonitorTests(unittest.TestCase):
    def setUp(self):
        self.config = {
            "team_filter": ["GBR", "ENG", "SCO", "WAL"],
            "events": [],
            "output_file": "reports/test.json",
        }

    def test_config_accepts_requested_scalar_values_and_enforces_uk_teams(self):
        requested = main.validate_config(
            {
                "events": "scot.1",
                "team_filter": "Eng",
                "output_file": "hockey_report.txt",
            }
        )
        self.assertEqual(requested["events"], ["scot.1"])
        self.assertEqual(requested["team_filter"], ["ENG"])
        self.assertEqual(requested["output_file"], "hockey_report.txt")

        validated = main.validate_config(
            {
                "team_filter": ["gbr", "ENG", "GBR"],
                "events": ["Pro League"],
                "output_file": "out.json",
            }
        )
        self.assertEqual(validated["team_filter"], ["GBR", "ENG"])
        self.assertEqual(validated["events"], ["Pro League"])
        with self.assertRaises(main.ConfigurationError):
            main.validate_config(
                {"team_filter": ["NED"], "events": [], "output_file": "out.json"}
            )

    def test_filter_includes_only_completed_todays_uk_fih_matches(self):
        target_date = main.local_datetime("2026-12-17T12:00:00+00:00").date()
        matches = [
            make_match(),
            make_match(status="Yet to begin"),
            make_match(sport="ice hockey"),
            make_match(start_date="2026-12-16T10:00:00+00:00"),
            make_match(
                teams=[
                    {"name": "Netherlands", "short_name": "NED", "value": "2", "is_home": "0"},
                    {"name": "Germany", "short_name": "GER", "value": "1", "is_home": "1"},
                ]
            ),
        ]

        with self.assertLogs(main.LOGGER, level="WARNING"):
            result = main.filter_matches(
                matches,
                ["GBR", "ENG", "SCO", "WAL"],
                [],
                target_date,
            )

        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["home_team"], "Great Britain (GBR)")
        self.assertEqual(result[0]["away_team"], "Germany (GER)")
        self.assertEqual(result[0]["match_status"], "Match Completed")
        self.assertEqual(result[0]["score"], "2 - 1")

    def test_event_filter_matches_case_insensitive_substring(self):
        target_date = main.local_datetime("2026-12-17T12:00:00+00:00").date()
        result = main.filter_matches(
            [make_match(event="2026 FIH Pro League (M)")],
            ["GBR"],
            ["pro league"],
            target_date,
        )
        self.assertEqual(len(result), 1)

    def test_literal_event_filter_does_not_match_an_unrelated_fih_event(self):
        target_date = main.local_datetime("2026-12-17T12:00:00+00:00").date()
        result = main.filter_matches(
            [make_match(event="2026-27 FIH Hockey Pro League")],
            ["ENG"],
            ["scot.1"],
            target_date,
        )
        self.assertEqual(result, [])

    def test_api_fetch_uses_official_fih_json_feed(self):
        response_body = json.dumps({"matches": [make_match()]}).encode("utf-8")
        with patch("main.urlopen", return_value=FakeResponse(response_body)) as mocked_urlopen:
            matches = main.fetch_matches()

        self.assertEqual(len(matches), 1)
        request = mocked_urlopen.call_args.args[0]
        self.assertEqual(request.full_url.split("?", 1)[0], main.API_ENDPOINT)
        self.assertEqual(request.get_header("User-agent"), "FIH-Field-Hockey-Match-Monitor/1.0")
        self.assertIn("gamestate=4", request.full_url)

    def test_report_is_written_as_interoperable_json(self):
        report = main.build_report([], self.config, date(2026, 12, 17))
        with tempfile.TemporaryDirectory() as temporary_directory:
            output_path = Path(temporary_directory) / "report.json"
            saved_path = main.write_report(output_path, report)
            saved = json.loads(saved_path.read_text(encoding="utf-8"))

        self.assertEqual(saved["match_count"], 0)
        self.assertEqual(saved["matches"], [])
        self.assertEqual(saved["filter"]["scheduled_date"], "2026-12-17")

    def test_text_report_extracts_home_away_status_and_score(self):
        match = main.filter_matches(
            [make_match()],
            ["ENG", "GBR"],
            [],
            main.local_datetime("2026-12-17T12:00:00+00:00").date(),
        )[0]
        report = main.build_report([match], self.config, date(2026, 12, 17))
        with tempfile.TemporaryDirectory() as temporary_directory:
            output_path = Path(temporary_directory) / "hockey_report.txt"
            saved_path = main.write_report(output_path, report)
            text = saved_path.read_text(encoding="utf-8")

        self.assertIn("Home team: Great Britain (GBR)", text)
        self.assertIn("Away team: Germany (GER)", text)
        self.assertIn("Match status: Match Completed", text)
        self.assertIn("Score: 2 - 1", text)


if __name__ == "__main__":
    unittest.main()
