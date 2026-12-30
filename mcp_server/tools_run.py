from __future__ import annotations

from typing import TYPE_CHECKING, Any

from mcp.server.mcpserver import Context, MCPServer
from mcp.types import ToolAnnotations

from mcp_server.runner import ScrapeCommand

if TYPE_CHECKING:
    from mcp_server.server import AppState


def register_run_tools(server: MCPServer) -> None:
    @server.tool(
        name="run_module",
        description=(
            "Run any registered built-in or custom sport module against a live Flashscore URL "
            "and return its structured JSON output."
        ),
        annotations=ToolAnnotations(read_only_hint=True, open_world_hint=True),
    )
    async def run_module(
        ctx: Context,
        url: str,
        module_id: str,
        sport: str | None = None,
        timeout: int = 15,
        params: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        state: AppState = ctx.request_context.lifespan_context
        return await state.runner.run_module(
            url=url,
            module_id=module_id,
            sport=sport,
            timeout=timeout,
            params=params,
        )

    @server.tool(
        name="scrape_flashscore",
        description=(
            "Run standard Flashscore scraping commands ('event', 'event_with_stats', 'event_info', 'odds', 'league'). "
            "Automatically uses custom modules registered for the sport when available."
        ),
        annotations=ToolAnnotations(read_only_hint=True, open_world_hint=True),
    )
    async def scrape_flashscore(
        ctx: Context,
        command: ScrapeCommand,
        url: str,
        sport: str | None = None,
        odds_types: list[str] | None = None,
        bookmakers: list[str] | None = None,
        timeout: int = 15,
    ) -> dict[str, Any]:
        state: AppState = ctx.request_context.lifespan_context
        return await state.runner.scrape(
            command=command,
            url=url,
            sport=sport,
            odds_types=odds_types,
            bookmakers=bookmakers,
            timeout=timeout,
        )
