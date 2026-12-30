# FlashscoreScraper verification map

This directory is the maintained source for verifying the user-facing behavior of FlashscoreScraper. Read this index before driving the app, then follow each feature recipe.

## Baseline preconditions

- Run from the repository root (`/home/alan/github/FlashscoreScraper`) after `uv sync` and `uv run playwright install chromium`.
- Pick a unique `RUN_ID` (for example `export RUN_ID=$(date +%Y%m%d-%H%M%S)`).
- Run `uv run python .agents/skills/verify-flashscorescraper/scripts/verify_flashscore.py doctor --run-id "$RUN_ID"` and require `"ok": true` (Python `>=3.13`, all dependencies installed, Playwright Chromium launches, `curl_cffi` healthy, `pytest` green).
- Ensure outbound internet access to `https://www.flashscore.com` is available.

## Driving conventions

- Start by scraping a live league (e.g., `https://www.flashscore.com/football/england/premier-league/` or `https://www.flashscore.com/football/germany/bundesliga/`) to obtain fresh, live finished and scheduled match URLs instead of relying on stale historical URLs.
- Invoke CLI commands through `verify_flashscore.py cli --run-id "$RUN_ID" --feature <id> --entry-point "<label>" -- uv run main.py ...` so command, exit code, stdout JSON, and stderr logs are recorded together.
- Capture a matching live browser screenshot with `verify_flashscore.py screenshot` for each scraped Flashscore URL so parsed values can be visually cross-checked.
- Always run `verify_flashscore.py cleanup --run-id "$RUN_ID"` at the end (including after failed runs), and verify proof artifacts remain intact under `/tmp/flashscorescraper-verification/$RUN_ID`.

## Proof and skip reporting

- Every CLI proof captures the exact command, exit code, stdout JSON, stderr log, and duration.
- Every live scrape proof pairs the scraped JSON with a browser screenshot of the corresponding Flashscore page showing teams, scores, tables, stats, or odds.
- Record the feature ID and entry point with every artifact.
- If a target match lacks an expected precondition (e.g., no odds published yet or a scheduled match without stats), report the exact command and unmet precondition rather than weakening assertions.
- Never claim `curl` engine scrapes JS-rendered Flashscore content; test `curl_cffi` at its documented HTTP/TLS boundary.

## Feature entry contract

Each feature file starts with an H1 title and one paragraph describing the user-visible behavior, followed by exactly four H2 sections in this order:

1. `Sub-features`
2. `How to get to it (user POV)`
3. `Driving it with verify_flashscore.py`
4. `Gotchas`

## Features

- [League scraping](./league-scraping.md) covers listing finished results and scheduled fixtures for a league, including load-more pagination.
- [Event scraping](./event-scraping.md) covers match summary metadata (`event`) and match statistics (`event --with-stats`), plus unavailable-stats error handling.
- [Odds scraping](./odds-scraping.md) covers scraping bookmaker odds markets and filtering by `--odds` and `--bookmakers`.
- [Event info scraping](./event-info-scraping.md) covers auto-detecting available match context tabs (`standings`, `draw`) and parsing structured tables/brackets.
- [Library API and error handling](./library-and-error-handling.md) covers the public Python `flashscorescraper` module functions and invalid-URL / `curl` engine behavior.
- [MCP server and custom sport modules](./mcp-sport-modules.md) covers `flashscorescraper-mcp` (`stdio` and `streamable-http`), DOM snapshot inspection, AST-validated authoring and registration of modules for new sports, and CLI/MCP execution with visual cross-checking.
