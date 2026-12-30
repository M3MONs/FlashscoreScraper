from contextlib import asynccontextmanager
import json
from pathlib import Path
from typing import Any

import anyio
from mcp.client.session import ClientSession
from mcp.shared.memory import create_client_server_memory_streams
import pytest

from mcp_server.server import create_mcp_server
from modules import reset_registry

TENNIS_EVENT_URL = "https://www.flashscore.com/match/tennis/alcaraz/sinner/?mid=XYZ"
TENNIS_PBP_URL = "https://www.flashscore.com/match/tennis/alcaraz/sinner/summary/point-by-point/0/?mid=XYZ"
TENNIS_STATS_URL = "https://www.flashscore.com/match/tennis/alcaraz/sinner/summary/stats/0/?mid=XYZ"

TENNIS_EVENT_HTML = """
<html><body>
  <div class="duelParticipant__startTime">14.07.2026 15:00</div>
  <div class="participant__participantName">Alcaraz C.</div>
  <div class="participant__participantName">Sinner J.</div>
  <a class="participant__participantLink--team" href="/player/alcaraz/"><img src="a.png"/></a>
  <a class="participant__participantLink--team" href="/player/sinner/"><img src="b.png"/></a>
  <div class="detailScore__wrapper">3-1</div>
  <span class="fixedHeaderDuel__detailStatus">Finished</span>
</body></html>
"""

TENNIS_PBP_HTML = """
<html>
  <head><title>Alcaraz vs Sinner - Point by Point</title></head>
  <body>
    <div data-testid="wcl-tabs">
      <a href="/match/tennis/alcaraz/sinner/summary/point-by-point/0/" data-analytics-alias="point-by-point">
        <button data-testid="wcl-tab">Point by Point</button>
      </a>
    </div>
    <main>
      <div class="matchHistoryRow" data-testid="pbp-row">15-0, 30-0, 40-0</div>
      <div class="matchHistoryRow" data-testid="pbp-row">0-15, 15-15, 30-15</div>
    </main>
  </body>
</html>
"""

TENNIS_STATS_HTML = """
<html><body>
  <div class="statRow"><span class="h">14</span><span class="c">Aces</span><span class="a">9</span></div>
</body></html>
"""

TENNIS_PBP_MODULE_CODE = """
from bs4 import BeautifulSoup
from modules.base import BaseSportModule, ModuleKind, ParseContext, TargetType


class TennisPbpModule(BaseSportModule):
    sport = "tennis"
    module_id = "point_by_point"
    kind = ModuleKind.CUSTOM
    target = TargetType.EVENT
    url_path = "summary/point-by-point/0/"
    wait_for_selector = "div.matchHistoryRow"
    description = "Extracts tennis point-by-point rows"

    def parse(self, soup: BeautifulSoup, context: ParseContext) -> dict:
        return {
            "games": [el.get_text(strip=True) for el in soup.select("div.matchHistoryRow")]
        }
"""

TENNIS_STATS_MODULE_CODE = """
from bs4 import BeautifulSoup
from modules.base import BaseSportModule, ModuleKind, ParseContext, TargetType


class TennisStatsModule(BaseSportModule):
    sport = "tennis"
    module_id = "stats"
    kind = ModuleKind.STATS
    target = TargetType.EVENT
    url_path = "summary/stats/0/"
    wait_for_selector = "div.statRow"
    description = "Extracts tennis match statistics"

    def parse(self, soup: BeautifulSoup, context: ParseContext) -> dict:
        return {
            "Service": [
                {
                    "category": r.select_one(".c").get_text(strip=True),
                    "home": r.select_one(".h").get_text(strip=True),
                    "away": r.select_one(".a").get_text(strip=True),
                }
                for r in soup.select("div.statRow")
            ]
        }
"""


class FakePageFetcher:
    def __init__(self, pages: dict[str, str]) -> None:
        self.pages = pages
        self.requests: list[str] = []

    async def fetch_page(
        self,
        url: str,
        wait_for_selector: str | None = None,
        load_more_selector: str | None = None,
        timeout: int = 15,
    ) -> str:
        self.requests.append(url)
        if url not in self.pages:
            raise TimeoutError(f"Page not mocked: {url}")
        return self.pages[url]

    async def fetch_pages(
        self,
        urls: dict[str, str],
        wait_for_selectors: dict[str, str | None] | None = None,
        timeout: int = 15,
    ) -> dict[str, str]:
        return {k: await self.fetch_page(u) for k, u in urls.items()}

    async def close(self) -> None:
        pass


def _decode_tool_result(result: Any) -> dict[str, Any]:
    assert not result.is_error, f"MCP tool call returned error: {result.content}"
    if result.structured_content is not None:
        return result.structured_content
    text_blocks = [block.text for block in result.content if hasattr(block, "text")]
    return json.loads(text_blocks[0])


@asynccontextmanager
async def _mcp_client(modules_dir: Path, fetcher: FakePageFetcher):
    reset_registry()
    server = create_mcp_server(modules_dir=modules_dir, fetcher=fetcher)
    async with create_client_server_memory_streams() as (client_streams, server_streams):
        client_read, client_write = client_streams
        server_read, server_write = server_streams
        init_options = server._lowlevel_server.create_initialization_options()

        async with anyio.create_task_group() as tg:
            tg.start_soon(server._lowlevel_server.run, server_read, server_write, init_options)
            async with ClientSession(client_read, client_write) as session:
                await session.initialize()
                yield session
            tg.cancel_scope.cancel()
    reset_registry()


def test_mcp_full_agent_authoring_and_execution_flow(tmp_path: Path) -> None:
    fetcher = FakePageFetcher(
        {
            TENNIS_EVENT_URL: TENNIS_EVENT_HTML,
            TENNIS_PBP_URL: TENNIS_PBP_HTML,
            TENNIS_STATS_URL: TENNIS_STATS_HTML,
        }
    )

    async def _run() -> None:
        async with _mcp_client(tmp_path / "sport_modules", fetcher) as session:
            # 1. Tools and resources are discoverable
            tools_res = await session.list_tools()
            tool_names = {t.name for t in tools_res.tools}
            assert tool_names == {
                "list_capabilities",
                "fetch_page_snapshot",
                "inspect_snapshot",
                "validate_and_test_module",
                "save_module",
                "get_module",
                "delete_module",
                "run_module",
                "scrape_flashscore",
            }

            guide_res = await session.read_resource("flashscore://guide/authoring")
            assert "BaseSportModule" in guide_res.contents[0].text

            # 2. Check initial capabilities (football builtin, no tennis yet)
            caps = _decode_tool_result(await session.call_tool("list_capabilities", {}))
            assert "football" in caps["sports"]
            assert "tennis" not in caps["sports"]

            # 3. Fetch snapshot once and inspect DOM offline
            snap = _decode_tool_result(
                await session.call_tool(
                    "fetch_page_snapshot",
                    {"url": TENNIS_EVENT_URL, "url_path": "summary/point-by-point/0/"},
                )
            )
            snapshot_id = snap["snapshot_id"]
            assert len(fetcher.requests) == 1

            inspected = _decode_tool_result(
                await session.call_tool(
                    "inspect_snapshot",
                    {"snapshot_id": snapshot_id, "selector": "div.matchHistoryRow", "mode": "text"},
                )
            )
            assert inspected["matches"] == ["15-0, 30-0, 40-0", "0-15, 15-15, 30-15"]
            assert len(fetcher.requests) == 1  # offline inspection made 0 extra fetches

            # 4. Reject unsafe code in validate_and_test_module
            bad_val = _decode_tool_result(
                await session.call_tool(
                    "validate_and_test_module",
                    {
                        "sport": "tennis",
                        "module_id": "point_by_point",
                        "kind": "custom",
                        "code": "import os\nclass X: pass",
                        "snapshot_id": snapshot_id,
                    },
                )
            )
            assert bad_val["ok"] is False
            assert any("Disallowed import" in e for e in bad_val["errors"])

            # 5. Validate valid custom module against snapshot
            good_val = _decode_tool_result(
                await session.call_tool(
                    "validate_and_test_module",
                    {
                        "sport": "tennis",
                        "module_id": "point_by_point",
                        "kind": "custom",
                        "code": TENNIS_PBP_MODULE_CODE,
                        "snapshot_id": snapshot_id,
                    },
                )
            )
            assert good_val["ok"] is True
            assert good_val["sample_output"] == {"games": ["15-0, 30-0, 40-0", "0-15, 15-15, 30-15"]}

            # 6. Persist custom module and verify resource & get_module
            saved = _decode_tool_result(
                await session.call_tool(
                    "save_module",
                    {
                        "sport": "tennis",
                        "module_id": "point_by_point",
                        "kind": "custom",
                        "code": TENNIS_PBP_MODULE_CODE,
                        "description": "Tennis point-by-point",
                        "snapshot_id": snapshot_id,
                    },
                )
            )
            assert saved["saved"] is True
            assert saved["meta"]["version"] == 1

            detail = _decode_tool_result(
                await session.call_tool("get_module", {"sport": "tennis", "module_id": "point_by_point"})
            )
            assert "TennisPbpModule" in detail["code"]

            resource_detail = await session.read_resource("flashscore://modules/tennis/point_by_point")
            assert "TennisPbpModule" in resource_detail.contents[0].text

            # 7. Run newly created module via run_module
            run_out = _decode_tool_result(
                await session.call_tool(
                    "run_module",
                    {"url": TENNIS_EVENT_URL, "module_id": "point_by_point"},
                )
            )
            assert run_out["sport"] == "tennis"
            assert run_out["data"] == {"games": ["15-0, 30-0, 40-0", "0-15, 15-15, 30-15"]}

            # 8. Add a tennis `stats` module and verify `scrape_flashscore("event_with_stats")` picks it up!
            stats_saved = _decode_tool_result(
                await session.call_tool(
                    "save_module",
                    {
                        "sport": "tennis",
                        "module_id": "stats",
                        "kind": "stats",
                        "code": TENNIS_STATS_MODULE_CODE,
                        "description": "Tennis stats",
                    },
                )
            )
            assert stats_saved["saved"] is True

            event_with_stats = _decode_tool_result(
                await session.call_tool(
                    "scrape_flashscore",
                    {"command": "event_with_stats", "url": TENNIS_EVENT_URL},
                )
            )
            assert event_with_stats["score"] == "3-1"
            assert event_with_stats["stats"] == {"Service": [{"category": "Aces", "home": "14", "away": "9"}]}

            # 9. Delete custom module; built-in deletion must fail
            deleted = _decode_tool_result(
                await session.call_tool("delete_module", {"sport": "tennis", "module_id": "point_by_point"})
            )
            assert deleted["deleted"] is True

            builtin_del = await session.call_tool("delete_module", {"sport": "football", "module_id": "stats"})
            assert builtin_del.is_error is True

            # 10. file:// URLs must be rejected by fetch_page_snapshot
            file_snap = await session.call_tool("fetch_page_snapshot", {"url": "file:///etc/passwd"})
            assert file_snap.is_error is True

            # 11. SystemExit inside a saved custom module must fail only run_module, not kill the MCP server
            exit_code = """
from modules.base import BaseSportModule, ModuleKind
class ExitMod(BaseSportModule):
    sport = "tennis"
    module_id = "exit_mod"
    kind = ModuleKind.CUSTOM
    def parse(self, soup, context):
        raise SystemExit(0)
"""
            exit_saved = _decode_tool_result(
                await session.call_tool(
                    "save_module",
                    {
                        "sport": "tennis",
                        "module_id": "exit_mod",
                        "kind": "custom",
                        "code": exit_code,
                        "description": "Raises SystemExit",
                    },
                )
            )
            assert exit_saved["saved"] is True
            exit_run = await session.call_tool("run_module", {"url": TENNIS_EVENT_URL, "module_id": "exit_mod"})
            assert exit_run.is_error is True
            # Server must still respond normally after SystemExit in subprocess
            tools_after = await session.list_tools()
            assert len(tools_after.tools) == 9

    anyio.run(_run)


def test_browser_session_rejects_non_http_urls_and_handles_load_more_and_disconnect() -> None:
    import asyncio
    from http.server import BaseHTTPRequestHandler, HTTPServer
    import threading

    from mcp_server.browser_session import AsyncPlaywrightSession, validate_http_url

    with pytest.raises(ValueError, match="only http and https"):
        validate_http_url("file:///etc/passwd")
    with pytest.raises(ValueError, match="only http and https"):
        validate_http_url("javascript:alert(1)")

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args: Any) -> None:
            pass

        def do_GET(self) -> None:
            html = """<html><body><div class="item">1</div>
                <button id="more" onclick="
                    const d = document.createElement('div');
                    d.className = 'item'; d.textContent = '2';
                    document.body.appendChild(d); this.style.display = 'none';
                ">More</button>
            </body></html>"""
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(html.encode())

    srv = HTTPServer(("127.0.0.1", 0), Handler)
    port = srv.server_address[1]
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    async def _run() -> None:
        sess = AsyncPlaywrightSession()
        try:
            with pytest.raises(ValueError, match="only http and https"):
                await sess.fetch_page("file:///etc/passwd")

            h1 = await sess.fetch_page(f"http://127.0.0.1:{port}/", load_more_selector="#more", timeout=5)
            assert ">2<" in h1

            assert sess._browser is not None
            await sess._browser.close()
            h2 = await sess.fetch_page(f"http://127.0.0.1:{port}/", timeout=5)
            assert ">1<" in h2
        finally:
            await sess.close()

    try:
        asyncio.run(_run())
    finally:
        srv.shutdown()
