from __future__ import annotations

import json

from mcp.server.mcpserver import MCPServer

from modules import ModuleRegistry

AUTHORING_GUIDE = """# FlashscoreScraper — Sport Module Authoring Guide

Agents can add new sport support or brand-new sport-specific extraction modules via MCP.

## Workflow
1. Call `list_capabilities(sport=...)` to see what already exists.
2. Call `fetch_page_snapshot(url=..., url_path=..., wait_for_selector=...)` to capture a live Flashscore page once.
3. Call `inspect_snapshot(snapshot_id=..., selector=..., mode="summary"|"text"|"attrs"|"html")` to explore DOM structure offline.
4. Draft a Python `BaseSportModule` subclass and test it with `validate_and_test_module(...)` against your `snapshot_id`.
5. Persist and activate it with `save_module(...)`.
6. Execute it on any live URL with `run_module(...)` (or `scrape_flashscore(...)` for standard kinds).

## Contract: `BaseSportModule`

Every custom module file must define **exactly one** concrete subclass of `BaseSportModule`:

```python
from bs4 import BeautifulSoup
from modules.base import BaseSportModule, ModuleKind, ParseContext, TargetType


class TennisPointByPointModule(BaseSportModule):
    sport = "tennis"
    module_id = "point_by_point"
    kind = ModuleKind.CUSTOM        # custom | event | stats | league | event_info | odds
    target = TargetType.EVENT       # event | league | url
    url_path = "summary/point-by-point/0/"
    wait_for_selector = "div.matchHistoryRow"
    load_more_selector = None       # optional (e.g. button selector for league pages)
    sections = ()                   # optional for target=TargetType.LEAGUE (default: results, fixtures)
    description = "Extracts set-by-set point history for a tennis match."

    def parse(self, soup: BeautifulSoup, context: ParseContext) -> dict:
        rows = []
        for row in soup.select("div.matchHistoryRow"):
            rows.append({"text": row.get_text(" ", strip=True)})
        return {"rows": rows}
```

## Return Shapes by `ModuleKind`
- `custom`: Any JSON-serializable `dict` or `list`.
- `stats`: `dict[section_name, list[dict]]` — integrates automatically with `event --with-stats` and `scrape_flashscore("event_with_stats", ...)`.
- `league`: `list[LeagueMatch]` or `list[dict]` with keys `event_url`, `status` (`"finished"|"scheduled"`), `round`, `date`, `home`, `away`, `score_home`, `score_away` — integrates with `league`.
- `event`: `dict` (e.g. `date`, `participants`, `score`, `detail_status`, `league`) — integrates with `event`.
- `event_info`: Any JSON-serializable data (or `EventInfoData` dict) — `module_id` should match the lowercase tab label (e.g. `standings`, `draw`, `h2h`).
- `odds`: `list[OddsParserRow]` or `list[dict]` (`bookmaker_id`, `bookmaker_name`, `bookmaker_link`, `odds_values: [{value, type, odds}]`) — `module_id` should match the odds URL slug.

## Allowed Imports & Safety Rules
- Allowed imports: `bs4`, `re`, `json`, `math`, `datetime`, `collections`, `dataclasses`, `typing`, `urllib.parse`, `itertools`, `functools`, `statistics`, `enum`, `models.*`, `modules.base`.
- Disallowed: `os`, `subprocess`, `sys`, `socket`, `pathlib`, `shutil`, `open`, `eval`, `exec`, `compile`, `__import__`, relative imports, and dunder escapes.
- Built-in modules (e.g. `football/*`) cannot be overwritten or deleted via MCP.
"""


def register_resources(server: MCPServer, registry: ModuleRegistry) -> None:
    @server.resource(
        "flashscore://guide/authoring",
        name="authoring_guide",
        title="Sport Module Authoring Guide",
        description="Contract, return shapes, allowed imports, and examples for creating custom Flashscore sport modules.",
        mime_type="text/markdown",
    )
    def authoring_guide() -> str:
        return AUTHORING_GUIDE

    @server.resource(
        "flashscore://modules",
        name="modules_catalog",
        title="Registered Sports and Modules Catalog",
        description="Live JSON catalog of all registered sports and built-in/custom modules.",
        mime_type="application/json",
    )
    def modules_catalog() -> str:
        payload = {
            "sports": registry.list_sports(),
            "modules": [m.to_dict() for m in registry.list_modules()],
        }
        return json.dumps(payload, indent=2, ensure_ascii=False)

    @server.resource(
        "flashscore://modules/{sport}/{module_id}",
        name="module_detail",
        title="Sport Module Detail",
        description="Metadata and (for custom modules) Python source code for a specific sport module.",
        mime_type="application/json",
    )
    def module_detail(sport: str, module_id: str) -> str:
        meta = registry.get_meta(sport, module_id)
        payload: dict[str, object] = {"meta": meta.to_dict()}
        if meta.source == "custom":
            _, code = registry.read_source(sport, module_id)
            payload["code"] = code
        return json.dumps(payload, indent=2, ensure_ascii=False)
