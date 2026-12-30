# Library API and error handling

FlashscoreScraper exposes public Python functions in `flashscorescraper` alongside the CLI, returns structured JSON error payloads for undetectable sport URLs, and bundles `curl-cffi` in `CurlEngine`.

## Sub-features

- `library-api` runs `scrape_league`, `scrape_event(..., with_stats=True)`, `scrape_event_info`, and `scrape_odds` directly in Python.
- `invalid-url-error` prints a structured JSON `{"error": ..., "url": ...}` when sport cannot be auto-detected from a URL.
- `curl-cffi-boundary` verifies `curl-cffi` imports and performs a real TLS-impersonated (`safari15_3`) HTTP request without crashing.

## How to get to it (user POV)

- Import and call `scrape_league`, `scrape_event`, `scrape_event_info`, and `scrape_odds` from `flashscorescraper`.
- Run `uv run main.py event https://example.com/unknown` to observe structured error handling.

## Driving it with verify_flashscore.py

Preconditions:

- `doctor` passed for `$RUN_ID`.
- Live URLs `$LEAGUE_URL`, `$FINISHED_URL`, and `$UPCOMING_URL` are available.

- **Run library API check.** Run `uv run python .agents/skills/verify-flashscorescraper/scripts/verify_flashscore.py library-check --run-id "$RUN_ID" --league-url "$LEAGUE_URL" --finished-match-url "$FINISHED_URL" --upcoming-match-url "$UPCOMING_URL" --timeout 25`. Exit code `0` and JSON output shows `"ok": true` for `scrape_league`, `scrape_event_with_stats`, `scrape_event_info`, and `scrape_odds`.
- **Verify invalid URL error handling.** Run `uv run python .agents/skills/verify-flashscorescraper/scripts/verify_flashscore.py cli --run-id "$RUN_ID" --feature library-and-error-handling --entry-point "cli:event invalid-url" --name invalid_url -- uv run main.py event "https://example.com/unknown"`. Exit code `0` and stdout JSON contains `"error": "Cannot detect sport type from URL: https://example.com/unknown"`.

## Gotchas

- `CurlEngine` (`--engine curl`) is intentionally documented in `engines/curl_engine.py` as unable to scrape JS-rendered Flashscore content; verify `curl-cffi` via `doctor`'s `curl_cffi_check` rather than expecting `main.py --engine curl` to parse JS-populated match DOM.
- Keep `library-check` timeouts at `25` seconds because `scrape_league` paginates full season results.
