# Odds scraping

Odds scraping fetches bookmaker odds pages for a match and parses structured rows per market, supporting filtering by market type (`--odds`) and bookmaker ID (`--bookmakers`).

## Sub-features

- `odds-filtered-markets` scrapes selected football markets (such as `1x2-odds` and `over-under`).
- `odds-filtered-bookmakers` restricts returned rows to specific bookmaker IDs.
- `odds-all-markets` fetches all registered football odds markets when `--odds` is omitted.
- `odds-library` returns `FetchOddsResponse` through `flashscorescraper.scrape_odds`.

## How to get to it (user POV)

- Run `uv run main.py odds <match-url> [--odds <type> ...] [--bookmakers <id> ...] [--timeout <seconds>]` in a terminal.
- Call `flashscorescraper.scrape_odds(match_url, odds_filter=OddsFilter(...))` from Python.

## Driving it with verify_flashscore.py

Preconditions:

- `doctor` passed for `$RUN_ID`.
- A live football match URL with published bookmaker odds (`$ODDS_MATCH_URL`, typically an upcoming Premier League/Bundesliga fixture or a recent finished match that still retains archived odds).

- **Scrape filtered odds markets.** Run `uv run python .agents/skills/verify-flashscorescraper/scripts/verify_flashscore.py cli --run-id "$RUN_ID" --feature odds-scraping --entry-point "cli:odds --odds 1x2-odds over-under" --name odds_filtered -- uv run main.py odds "$ODDS_MATCH_URL" --odds 1x2-odds over-under --timeout 25`. Exit code `0`, JSON contains `event_url` and `odds` list with entries for `1x2-odds` and `over-under`, non-null `data` rows containing bookmaker name/id and numeric odds values.
- **Filter by bookmaker ID.** Pick a `bookmaker_id` observed in `odds_filtered.stdout.json` (for example `$BM_ID`) and run `uv run python .agents/skills/verify-flashscorescraper/scripts/verify_flashscore.py cli --run-id "$RUN_ID" --feature odds-scraping --entry-point "cli:odds --bookmakers" --name odds_bookmaker_filter -- uv run main.py odds "$ODDS_MATCH_URL" --odds 1x2-odds --bookmakers "$BM_ID" --timeout 25`. Exit code `0`, every returned row has `bookmaker_id` equal to `$BM_ID`.
- **Capture visual proof.** Run `uv run python .agents/skills/verify-flashscorescraper/scripts/verify_flashscore.py screenshot --run-id "$RUN_ID" --feature odds-scraping --name odds_1x2 --url "${ODDS_MATCH_URL%%\?*}odds/1x2-odds/" --wait-selector ".ui-table__row" --timeout 25`. Screenshot displays the 1X2 bookmaker table matching the parsed odds values in `odds_filtered.stdout.json`.

## Gotchas

- Available bookmaker IDs vary by IP geolocation and Flashscore region. Always inspect an unfiltered run first rather than hardcoding a single bookmaker ID like `2` or `16`.
- Some finished matches or far-future fixtures do not have active odds tables; if `data` is empty or `error` is returned, verify on the live screenshot whether Flashscore actually shows odds for that match.
- Omitting `--odds` opens all 10 football markets concurrently (bounded by `max_concurrent=4`); allow `--timeout 25` when running all markets.
