# MCP server and custom sport modules

The MCP server (`flashscorescraper-mcp` / `uv run main.py mcp`) lets AI agents inspect live Flashscore pages, author Python `BaseSportModule` plugins for sports or data views not yet built into the app, validate them via an AST allowlist and isolated subprocess dry-run, persist and hot-register them in `ModuleRegistry`, and execute them via MCP, CLI (`main.py module run`), and Python API (`flashscorescraper.scrape_module`).

## Sub-features

- `mcp-stdio-handshake` verifies `uv run flashscorescraper-mcp` over `stdio` exposes all 9 tools (`list_capabilities`, `fetch_page_snapshot`, `inspect_snapshot`, `validate_and_test_module`, `save_module`, `get_module`, `delete_module`, `run_module`, `scrape_flashscore`) and `flashscore://guide/authoring`.
- `mcp-http-transport` verifies `uv run flashscorescraper-mcp --transport streamable-http` binds a local port and responds cleanly to `streamable_http_client`.
- `mcp-snapshot-inspect` fetches a live Flashscore page once (`fetch_page_snapshot`) and queries CSS selectors offline (`inspect_snapshot`) without extra browser requests.
- `mcp-author-and-verify` validates AST safety (rejects disallowed imports like `os`), dry-runs a new sport module against the cached snapshot (`validate_and_test_module`), saves it (`save_module` writing `module.py`, `meta.json`, `fixture.html`), runs it against a live URL (`run_module` + CLI `main.py module run`), and confirms built-in modules (`football/stats`) cannot be overwritten or deleted.

## How to get to it (user POV)

- Start via stdio (default for MCP clients like Claude Code, Cursor, T3 Code): `uv run flashscorescraper-mcp [--modules-dir <dir>]` or `uv run main.py mcp`.
- Start via Streamable HTTP: `uv run flashscorescraper-mcp --transport streamable-http --host 127.0.0.1 --port 8000 [--modules-dir <dir>]`.
- List or execute persisted modules from the CLI: `uv run main.py module list [--modules-dir <dir>]` and `uv run main.py module run <module_id> <url> [--modules-dir <dir>]`.

## Driving it with verify_flashscore.py

Preconditions:

- `doctor` passed for `$RUN_ID` (which already checks `mcp` package installation and the `stdio` handshake).
- Use an isolated modules directory inside scratch (`$SCRATCH/custom-modules`) so verification runs never pollute `./sport_modules/` in the git working tree.

- **Verify Streamable HTTP transport.** Run `uv run python .agents/skills/verify-flashscorescraper/scripts/verify_flashscore.py mcp-http-check --run-id "$RUN_ID"`. Exit code `0`, JSON `"ok": true`, `"tool_count": 9`, and the temporary HTTP server process is terminated before returning.
- **Drive a full stdio MCP authoring session for a missing sport.** Write a steps JSON file into `/tmp/flashscorescraper-scratch-$RUN_ID/steps.json` containing:
  1. `list_capabilities` (confirm target sport e.g. `basketball` is absent)
  2. `fetch_page_snapshot` on a live finished match URL for that sport
  3. `inspect_snapshot` on target CSS selectors (e.g. quarter scores / stats)
  4. `validate_and_test_module` with disallowed code (`import os`) asserting `"ok": false`
  5. `validate_and_test_module` with the valid `BaseSportModule` subclass against `${snap.snapshot_id}` asserting `"ok": true` and non-empty `sample_output`
  6. `save_module` asserting `"saved": true` and files `module.py`, `meta.json`, `fixture.html` exist on disk
  7. `run_module` against a live URL (ideally a second live match URL to prove generalization)
  8. `delete_module` on `football/stats` with `expect_error: true` to prove built-in protection
  Run `uv run python .agents/skills/verify-flashscorescraper/scripts/verify_flashscore.py mcp-session --run-id "$RUN_ID" --feature mcp-sport-modules --name author_and_run --steps-file "/tmp/flashscorescraper-scratch-$RUN_ID/steps.json" --modules-dir "/tmp/flashscorescraper-scratch-$RUN_ID/custom-modules"`.
- **Cross-check via CLI and live browser screenshot.** Run `verify_flashscore.py cli --run-id "$RUN_ID" --feature mcp-sport-modules --entry-point "cli:module run" --name cli_module_run -- uv run main.py module run <module_id> "$LIVE_MATCH_URL" --modules-dir "/tmp/flashscorescraper-scratch-$RUN_ID/custom-modules" --timeout 25` and `verify_flashscore.py screenshot --run-id "$RUN_ID" --feature mcp-sport-modules --name live_match --url "$LIVE_MATCH_URL" --wait-selector "<selector>" --timeout 25`. Visually compare the rendered screenshot against the JSON output from both MCP `run_module` and CLI `module run`.

## Gotchas

- Running `uv run flashscorescraper-mcp` interactively in a terminal starts `stdio` transport (it blocks waiting for JSON-RPC frames on stdin and does not open an HTTP port). Use `--transport streamable-http --port <port>` when connecting over HTTP.
- Never kill an existing user-launched `flashscorescraper-mcp` process; `mcp-http-check` picks an ephemeral free port (`--port 0`) and `cleanup` terminates only PIDs recorded in the run's scratch `pids.json`.
- `SnapshotStore` lives inside a single MCP session; keep `fetch_page_snapshot`, `inspect_snapshot`, `validate_and_test_module`, and `save_module` in one `mcp-session` run so `${snap.snapshot_id}` remains valid.
