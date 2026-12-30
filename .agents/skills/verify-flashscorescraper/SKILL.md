---
name: verify-flashscorescraper
description: "Verify FlashscoreScraper CLI and Python library end to end against live Flashscore pages after code or dependency changes — run doctor checks, drive league/event/stats/event-info/odds commands, capture JSON outputs and real browser screenshots, and clean up scratch state."
---

# Verify FlashscoreScraper

This skill drives **FlashscoreScraper** (CLI via `uv run main.py` and Python library API via `flashscorescraper`) against real Flashscore pages, verifies installed dependencies (`playwright`, `beautifulsoup4`, `soupsieve`, `curl-cffi`, `pytest`), captures structured JSON outputs alongside matching browser screenshots for visual cross-checking, and cleans up scratch state without deleting proof artifacts.

Read [`features/README.md`](features/README.md) first to see the maintained feature map and pick the journeys to prove.

## Launch

FlashscoreScraper is a short-lived CLI and Python library — there is no background server to keep running. "Launch" means ensuring the local `uv` environment and Playwright Chromium browser are installed and runnable once per verification session:

```bash
uv sync
uv run playwright install chromium
```

Ready means `doctor` exits `0` with Chromium actually launching and navigating in headless mode (not merely installed on disk).

**Isolation:** Each CLI invocation starts and closes its own headless Playwright browser process and isolated `BrowserContext`. Set `RUN_ID` per run (e.g., `export RUN_ID=$(date +%Y%m%d-%H%M%S)`) so artifacts go to `/tmp/flashscorescraper-verification/$RUN_ID` and scratch files go to `/tmp/flashscorescraper-scratch-$RUN_ID`. Avoid launching many concurrent live scrapes against `flashscore.com` from the same IP to prevent rate-limiting.

**Teardown:** Run the `cleanup` subcommand of the helper script after every run (and after failed iterations) to remove `/tmp/flashscorescraper-scratch-$RUN_ID` and verify no Chromium process launched by the run remains alive.

## Doctor

Run the read-only health check before driving any feature, and whenever anything looks off:

```bash
uv run python .agents/skills/verify-flashscorescraper/scripts/verify_flashscore.py doctor --run-id "$RUN_ID"
```

What `doctor` verifies:
- Repository root (`pyproject.toml` and `main.py` present) and Python `>=3.13`.
- Installed versions of `beautifulsoup4`, `soupsieve`, `playwright`, `curl-cffi`, `mcp`, `pytest`, and `flashscorescraper`.
- Playwright async Chromium launches cleanly, renders a `data:` page, and closes cleanly.
- `curl_cffi.requests` imports and supports the `safari15_3` impersonation profile referenced in `engines/curl_engine.py`.
- `flashscorescraper-mcp` starts over `stdio`, completes MCP `initialize`, lists all 9 tools, reads `flashscore://guide/authoring`, and answers `list_capabilities`.
- `uv run pytest` passes the unit test suite (optional `--skip-pytest` flag when re-checking quickly).

Do not proceed to live feature drives if `doctor` fails.

## Drive

Use the executable helper `.agents/skills/verify-flashscorescraper/scripts/verify_flashscore.py` (invoked via `uv run python ...`) to drive real CLI commands, library API checks, and browser screenshots:

1. **Run a CLI command and capture structured proof:**
   ```bash
   uv run python .agents/skills/verify-flashscorescraper/scripts/verify_flashscore.py cli \
     --run-id "$RUN_ID" \
     --feature <feature-id> \
     --entry-point "<cli command name>" \
     -- uv run main.py <subcommand> <url> [flags...]
   ```
   Example:
   ```bash
   uv run python .agents/skills/verify-flashscorescraper/scripts/verify_flashscore.py cli \
     --run-id "$RUN_ID" \
     --feature event-scraping \
     --entry-point "cli:event --with-stats" \
     -- uv run main.py event "<match-url>" --with-stats --timeout 20
   ```

2. **Capture a live visual screenshot of the same Flashscore page (for human/agent visual cross-check):**
   ```bash
   uv run python .agents/skills/verify-flashscorescraper/scripts/verify_flashscore.py screenshot \
     --run-id "$RUN_ID" \
     --feature <feature-id> \
     --name <artifact-basename> \
     --url "<flashscore-url>" \
     --wait-selector "<css-selector>" \
     --timeout 25
   ```
   Stable selectors from this repo:
   - League matches: `div.event__match`
   - Event summary: `div.duelParticipant__startTime`
   - Match stats: `div[data-testid='wcl-statistics']`
   - Standings table: `div.ui-table`
   - Draw bracket: `div.draw`
   - Odds table: `.ui-table__row`

3. **Run the Python library API smoke check (`scrape_event`, `scrape_odds`, `scrape_event_info`, `scrape_league`):**
   ```bash
   uv run python .agents/skills/verify-flashscorescraper/scripts/verify_flashscore.py library-check \
     --run-id "$RUN_ID" \
     --league-url "<league-url>" \
     --finished-match-url "<finished-match-url>" \
     --upcoming-match-url "<upcoming-match-url>" \
     --timeout 25
   ```

## Evidence

Proof artifacts are saved under:

```text
/tmp/flashscorescraper-verification/<RUN_ID>/
├── doctor.json
├── pytest.log
├── <feature-id>/
│   ├── <step>.meta.json      # feature, entry_point, exact command, exit_code, duration_s, timestamp
│   ├── <step>.stdout.json    # raw CLI stdout (JSON)
│   ├── <step>.stderr.log     # CLI stderr / logging output
│   └── <name>.png            # live browser screenshot of the scraped Flashscore page
└── summary.json
```

Proof standards:
- **Real user path:** Drive `uv run main.py ...` and `from flashscorescraper import ...` directly against live Flashscore URLs (not `FakeEngine` mocks, except in `pytest`).
- **Action + resulting state:** Record the exact CLI command, exit code, stdout JSON, stderr logs, and a live browser screenshot of the target page so scraped fields (teams, score, date, stats, odds, standings) can be visually cross-checked.
- **Side effects & boundaries:** Verify `curl` engine behavior separately (note: `CurlEngine` cannot render Flashscore JS, so verify `curl_cffi` HTTP/TLS impersonation without falsely claiming JS scraping works on `curl`).
- **No silent skips:** If a live match lacks odds or stats (e.g., finished match with closed odds or upcoming match without stats), pick an appropriate match (e.g., from `league` results vs fixtures) or report the exact unmet precondition. Never weaken assertions to make a journey pass.

## Cleanup

Tear down scratch state after every run (whether passing or failing):

```bash
uv run python .agents/skills/verify-flashscorescraper/scripts/verify_flashscore.py cleanup --run-id "$RUN_ID"
```

Cleanup removes `/tmp/flashscorescraper-scratch-$RUN_ID` and checks for any leftover child processes tracked by the run's PID file. It **never** kills unrelated system processes by name and **never** deletes `/tmp/flashscorescraper-verification/$RUN_ID`.

After cleanup, verify that proof artifacts still exist:

```bash
ls -la "/tmp/flashscorescraper-verification/$RUN_ID"
```

## Helpers

- [`.agents/skills/verify-flashscorescraper/scripts/verify_flashscore.py`](scripts/verify_flashscore.py) — executable Python CLI harness with subcommands:
  - `doctor --run-id <id> [--skip-pytest]`
  - `cli --run-id <id> --feature <feature> --entry-point <label> [--name <step>] -- <command...>`
  - `screenshot --run-id <id> --feature <feature> --name <basename> --url <url> [--wait-selector <css>] [--timeout <sec>] [--full-page]`
  - `library-check --run-id <id> --league-url <url> --finished-match-url <url> [--upcoming-match-url <url>] [--timeout <sec>]`
  - `mcp-http-check --run-id <id> [--port <port>] [--modules-dir <dir>]`
  - `mcp-session --run-id <id> --feature <feature> --name <step> --steps-file <json> [--modules-dir <dir>]`
  - `cleanup --run-id <id>`
