# Event info scraping

Event info scraping inspects a match page's navigation tabs, auto-detects available context views (such as `standings` or knockout `draw`), and parses each view into structured tables or bracket rounds.

## Sub-features

- `event-info-tab-detection` detects available tabs (`standings`, `draw`) from `div[data-testid="wcl-tabs"]`.
- `event-info-standings` extracts ranked league table rows with team name, played/W/D/L, goals, points, form badges, and `highlighted` flag for the two match participants.
- `event-info-draw` extracts knockout bracket rounds when a cup match has a `draw` tab.
- `event-info-library` returns the same structure through `flashscorescraper.scrape_event_info`.

## How to get to it (user POV)

- Run `uv run main.py event-info <match-url> [--sport <sport>] [--timeout <seconds>]` in a terminal.
- Call `flashscorescraper.scrape_event_info(match_url)` from Python.

## Driving it with verify_flashscore.py

Preconditions:

- `doctor` passed for `$RUN_ID`.
- A live league match URL (`$LEAGUE_MATCH_URL`) whose page exposes a `Standings` tab.

- **Scrape event info via CLI.** Run `uv run python .agents/skills/verify-flashscorescraper/scripts/verify_flashscore.py cli --run-id "$RUN_ID" --feature event-info-scraping --entry-point "cli:event-info" --name event_info -- uv run main.py event-info "$LEAGUE_MATCH_URL" --timeout 25`. Exit code `0`, valid JSON containing `event_url` and `standings` (with `info_type: "standings"` and non-empty `data` list where the two match teams have `highlighted: true`).
- **Capture visual proof.** Run `uv run python .agents/skills/verify-flashscorescraper/scripts/verify_flashscore.py screenshot --run-id "$RUN_ID" --feature event-info-scraping --name event_info_standings --url "${LEAGUE_MATCH_URL%%\?*}standings/standings/overall/" --wait-selector "div.ui-table" --timeout 25`. Screenshot displays the league standings table matching the ranks, teams, and points in `event_info.stdout.json`.

## Gotchas

- League matches expose `standings` while knockout/cup matches expose `draw` (some tournaments expose both). Expect only the tabs actually present on the match page.
- `event-info` fetches the main match page first to discover tabs, then fetches each tab page; allow `--timeout 25`.
