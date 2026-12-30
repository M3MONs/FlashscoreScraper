from __future__ import annotations

from typing import TYPE_CHECKING, Any, Literal

from mcp.server.mcpserver import Context, MCPServer
from mcp.types import ToolAnnotations

from mcp_server.browser_session import validate_http_url
from utils.url_builder import FlashscoreUrlBuilder

if TYPE_CHECKING:
    from mcp_server.server import AppState


def register_inspect_tools(server: MCPServer) -> None:
    @server.tool(
        name="list_capabilities",
        description=(
            "List all known sports and registered modules (both built-in and agent-authored custom modules). "
            "Use this first to check whether a sport or module already exists before building a new one."
        ),
        annotations=ToolAnnotations(read_only_hint=True, idempotent_hint=True, open_world_hint=False),
    )
    def list_capabilities(
        ctx: Context,
        sport: str | None = None,
        kind: Literal["custom", "event", "stats", "league", "event_info", "odds"] | None = None,
    ) -> dict[str, Any]:
        state: AppState = ctx.request_context.lifespan_context
        return {
            "sports": state.registry.list_sports(),
            "modules": [m.to_dict() for m in state.registry.list_modules(sport=sport, kind=kind)],
        }

    @server.tool(
        name="fetch_page_snapshot",
        description=(
            "Fetch a live Flashscore page with Playwright, cache its HTML in the session SnapshotStore, "
            "and return a compact DOM summary (snapshot_id, tabs, top data-testid attributes, top semantic CSS classes, "
            "and text preview). Use inspect_snapshot afterwards to drill into specific selectors without re-fetching."
        ),
        annotations=ToolAnnotations(read_only_hint=True, open_world_hint=True),
    )
    async def fetch_page_snapshot(
        ctx: Context,
        url: str,
        url_path: str = "",
        wait_for_selector: str | None = None,
        load_more_selector: str | None = None,
        timeout: int = 15,
    ) -> dict[str, Any]:
        state: AppState = ctx.request_context.lifespan_context
        validate_http_url(url)
        target_url = FlashscoreUrlBuilder.build_event_info_url(url, url_path) if url_path else url
        validate_http_url(target_url)
        html = await state.fetcher.fetch_page(
            target_url,
            wait_for_selector=wait_for_selector,
            load_more_selector=load_more_selector,
            timeout=timeout,
        )
        snapshot = state.snapshots.put(target_url, html)
        return state.snapshots.summarize(snapshot)

    @server.tool(
        name="inspect_snapshot",
        description=(
            "Query a cached page snapshot offline using a CSS selector. "
            "Modes: 'summary' (tag, classes, testid, child tags, text), 'text', 'attrs', or 'html' (bounded)."
        ),
        annotations=ToolAnnotations(read_only_hint=True, idempotent_hint=True, open_world_hint=False),
    )
    def inspect_snapshot(
        ctx: Context,
        snapshot_id: str,
        selector: str,
        mode: Literal["summary", "text", "html", "attrs"] = "summary",
        max_matches: int = 20,
        max_html_chars: int = 4000,
    ) -> dict[str, Any]:
        state: AppState = ctx.request_context.lifespan_context
        return state.snapshots.inspect(
            snapshot_id,
            selector,
            mode=mode,
            max_matches=max_matches,
            max_html_chars=max_html_chars,
        )
