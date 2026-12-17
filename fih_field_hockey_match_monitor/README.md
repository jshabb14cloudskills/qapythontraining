# FIH Field Hockey Match Monitor

Retrieves match records from the International Hockey Federation (FIH) public
JSON feed, then writes a report for completed matches involving configured UK
national teams. By default, the report covers the current date in the
computer's local time zone.

The scope is deliberately limited to FIH's field-hockey feed. ESPN's public
`hockey/nhl` scoreboard is an ice-hockey feed; the tested ESPN
`hockey/field-hockey` scoreboard path returned HTTP 400, so this monitor does
not use ESPN data.

## Requirements

- Python 3.9 or later
- Internet access to `www.fih.hockey`
- No third-party Python packages

## Configure

Edit [config.json](./config.json):

- `team_filter`: a UK team abbreviation, or a list of them. The program accepts
  `GBR` (Great Britain), `ENG` (England), `SCO` (Scotland), and `WAL` (Wales).
  `Eng` is normalized to `ENG`.
- `events`: an event-name substring, or a list of substrings. An empty list
  includes every event present in the FIH feed.
- `output_file`: report path ending in `.txt` or `.json`. Relative paths are
  resolved from this project directory; absolute paths are also accepted.

The report includes only FIH records marked `Match Completed` that are dated
today in the machine's local time zone, involve at least one selected UK team,
and match any configured event filter. Set the computer's time zone correctly
for the intended reporting location. Each match includes the home team, away
team, status, and score. The configured `events` value `scot.1` is treated
literally as a substring of the FIH event name; it is not translated to an FIH
event identifier and may therefore produce no matches.

## Run

From this directory:

```powershell
python main.py
```

For a reproducible historical check, a specific local report date can be
provided:

```powershell
python main.py --date 2026-12-13
```

An alternate config or output path can be supplied:

```powershell
python main.py --config config.json --output reports/shareable_matches.json
```

The program prints a short match summary and writes a plain-text report by
default. Set `output_file` to a `.json` path for a machine-readable JSON report.
If no match qualifies, it still writes a report that clearly says no matches
matched the configured filters.

## Data source and limitations

The source is the public JSON match feed used by FIH's official website:

`https://www.fih.hockey/default.aspx`

The request uses FIH's `methodtype=3`, hockey sport, all-leagues selection,
and completed/recent match-state feed. This is an official-site feed, but FIH
does not publish it here as a versioned developer API with an availability
contract. Its query parameters or response shape may change; retrieval and
validation errors are reported rather than silently replaced with another
provider. The report can contain only records supplied by the feed. During
verification, this endpoint returned 20 records; treat it as a rolling/recent
feed rather than a guaranteed exhaustive schedule. Confirm coverage with FIH
before relying on it for complete league-wide monitoring.

Scores are preserved as supplied by FIH, including any shoot-out notation.
The date filter uses each feed record's `start_date` converted to the host
computer's local time zone.

## Logging and workplace use

Logs are written to `logs/fih_match_monitor.log`, rotated at 1 MB with up to
three backups. The log records startup, filter settings, record counts, empty
results, and failures. It does not record full API responses. Keep `logs/` and
generated reports out of source control; `.gitignore` excludes both.

For scheduled use, run under a dedicated service account, set its system time
zone explicitly, protect the report destination with least-privilege
permissions, and monitor the exit code and log for API or file-write failures.
Review FIH's website/API terms before deploying beyond internal evaluation.
