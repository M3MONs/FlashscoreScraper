# Event scraping

Event scraping extracts a match's core metadata (date, home and away participants with logos/links, score, match status, and league breadcrumb) and optionally appends detailed match statistics grouped by section.

## Sub-features

- `event-summary` returns `event_url`, `date`, `participants`, `score`, `detail_status`, and `league`.
- `event-with-stats` appends `stats` grouped by section (e.g., `Top stats`, `Shots`, `Attack`) for a finished or live football match.
- `event-stats-unavailable` returns a structured JSON error payload when `--with-stats` is requested for an upcoming match without stats.
- `event-library` returns the same payload through `flashscorescraper.scrape_event(..., with_stats=...)`.

## How to get to it (user POV)

- Run `uv run main.py event <match-url> [--timeout <seconds>]` in a terminal.
- Run `uv run main.py event <match-url> --with-stats [--timeout <seconds>]` in a terminal.
- Call `flashscorescraper.scrape_event(match_url, with_stats=True)` from Python.

## Driving it with verify_flashscore.py

Preconditions:

- `doctor` passed for `$RUN_ID`.
- A live finished football match URL (`$FINISHED_URL`, e.g., selected from `league-scraping`) and an upcoming scheduled match URL (`$UPCOMING_URL`).

- **Scrape event summary.** Run `uv run python .agents/skills/verify-flashscorescraper/scripts/verify_flashscore.py cli --run-id "$RUN_ID" --feature event-scraping --entry-point "cli:event" --name event_summary -- uv run main.py event "$FINISHED_URL" --timeout 20`. Exit code `0`, valid JSON with 2 participants (`home` and `away`), non-empty `date`, non-empty `score`, `detail_status`, and `league.name`.
- **Scrape event with match stats.** Run `uv run python .agents/skills/verify-flashscorescraper/scripts/verify_flashscore.py cli --run-id "$RUN_ID" --feature event-scraping --entry-point "cli:event --with-stats" --name event_with_stats -- uv run main.py event "$FINISHED_URL" --with-stats --timeout 20`. Exit code `0`, JSON includes `stats` object containing at least one section (such as `Top stats`) with `{category, home, away}` rows.
- **Verify unavailable stats handling.** Run `uv run python .agents/skills/verify-flashscorescraper/scripts/verify_flashscore.py cli --run-id "$RUN_ID" --feature event-scraping --entry-point "cli:event --with-stats (scheduled)" --name event_stats_unavailable -- uv run main.py event "$UPCOMING_URL" --with-stats --timeout 10`. Exit code `0` with JSON `{"error": "No stats available for ...", "url": ...}`.
- **Capture visual proof.** Run `uv run python .agents/skills/verify-flashscorescraper/scripts/verify_flashscore.py screenshot --run-id "$RUN_ID" --feature event-scraping --name event_summary --url "$FINISHED_URL" --wait-selector "div.duelParticipant__startTime" --timeout 25` and `uv run python .agents/skills/verify-flashscorescraper/scripts/verify_flashscore.py screenshot --run-id "$RUN_ID" --feature event-scraping --name event_stats --url "${FINISHED_URL%%\?*}summary/stats/" --wait-selector "div[data-testid='wcl-statistics']" --timeout 25`. Screenshots display the exact teams, score, and stat values returned in JSON.

## Gotchas

- `event --with-stats` raises `ValueError` (rendered as JSON `{"error": ...}` in CLI) on scheduled matches or lower-division matches where Flashscore has no stats tab.
- Always construct the stats screenshot URL by inserting `summary/stats/` before any `?mid=...` query string (matching `FlashscoreUrlBuilder.build_event_info_url`).
- Default `--timeout` is 10s; use `--timeout 20` on slow networks so Playwright's `networkidle` wait finishes reliably.
