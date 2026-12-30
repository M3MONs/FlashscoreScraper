# League scraping

League scraping retrieves both finished results and upcoming scheduled fixtures for a Flashscore league URL in a single JSON list, preserving round labels, dates, teams, scores, and direct match URLs.

## Sub-features

- `league-results-and-fixtures` fetches both `/results/` and `/fixtures/` sections and merges unique matches.
- `league-auto-sport` auto-detects `football` from the league URL when `--sport` is omitted.
- `league-pagination` clicks `Show more matches` on pages with additional rounds.
- `league-library` returns the same match list through `flashscorescraper.scrape_league`.

## How to get to it (user POV)

- Run `uv run main.py league <league-url> [--sport <sport>] [--timeout <seconds>]` in a terminal.
- Call `flashscorescraper.scrape_league(league_url)` from Python.

## Driving it with verify_flashscore.py

Preconditions:

- `doctor` passed for `$RUN_ID`.
- Target league has recent results and/or upcoming fixtures (for example `https://www.flashscore.com/football/england/premier-league/`).

- **Scrape league via CLI.** Run `uv run python .agents/skills/verify-flashscorescraper/scripts/verify_flashscore.py cli --run-id "$RUN_ID" --feature league-scraping --entry-point "cli:league" --name league_premier_league -- uv run main.py league "https://www.flashscore.com/football/england/premier-league/" --timeout 25`. Exit code `0`, valid JSON containing `league_url` and a non-empty `matches` list with `finished` and/or `scheduled` items, each having `event_url`, `home`, `away`, and `date`.
- **Capture visual proof.** Run `uv run python .agents/skills/verify-flashscorescraper/scripts/verify_flashscore.py screenshot --run-id "$RUN_ID" --feature league-scraping --name league_results --url "https://www.flashscore.com/football/england/premier-league/results/" --wait-selector "div.event__match" --timeout 25`. Screenshot captures the Premier League results table showing the same recent fixtures and scores present in `league_premier_league.stdout.json`.

## Gotchas

- Leagues with many completed rounds trigger multiple `Show more matches` clicks and can take 15-30 seconds; use `--timeout 25` or higher.
- At the end of a season, `/fixtures/` may have zero matches and time out on `div.event__match`; `ScraperService` logs a warning and still returns the `/results/` matches.
- Passing an already-suffixed URL (ending in `/results/` or `/fixtures/`) is normalized automatically by `FlashscoreUrlBuilder.build_league_url`.
