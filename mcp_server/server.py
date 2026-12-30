from __future__ import annotations

import argparse
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
import logging
from pathlib import Path
import sys
from typing import Literal

from mcp.server.mcpserver import MCPServer

from mcp_server.browser_session import AsyncPlaywrightSession, PageFetcher
from mcp_server.resources import register_resources
from mcp_server.runner import AsyncScraperRunner
from mcp_server.snapshot_store import SnapshotStore
from mcp_server.tools_author import register_author_tools
from mcp_server.tools_inspect import register_inspect_tools
from mcp_server.tools_run import register_run_tools
from modules import ModuleRegistry, get_registry

SERVER_INSTRUCTIONS = (
    "FlashscoreScraper MCP server lets you scrape Flashscore pages and author, validate, save, "
    "and execute custom Python sport modules for sports or data views not yet built into the app. "
    "Read 'flashscore://guide/authoring' before writing a new module."
)


@dataclass
class AppState:
    registry: ModuleRegistry
    fetcher: PageFetcher
    snapshots: SnapshotStore
    runner: AsyncScraperRunner


def create_mcp_server(
    *,
    modules_dir: Path | str | None = None,
    fetcher: PageFetcher | None = None,
) -> MCPServer:
    """Builds a configured FlashscoreScraper MCPServer instance."""
    registry = get_registry(modules_dir)
    owns_fetcher = fetcher is None

    @asynccontextmanager
    async def lifespan(_server: MCPServer) -> AsyncIterator[AppState]:
        active_fetcher: PageFetcher = fetcher if fetcher is not None else AsyncPlaywrightSession()
        snapshots = SnapshotStore()
        runner = AsyncScraperRunner(active_fetcher, registry)
        state = AppState(
            registry=registry,
            fetcher=active_fetcher,
            snapshots=snapshots,
            runner=runner,
        )
        try:
            yield state
        finally:
            if owns_fetcher:
                await active_fetcher.close()

    server = MCPServer(
        name="flashscorescraper",
        title="FlashscoreScraper MCP",
        description="Inspect Flashscore pages, scrape sports data, and create/run custom sport modules.",
        instructions=SERVER_INSTRUCTIONS,
        lifespan=lifespan,
    )
    register_inspect_tools(server)
    register_author_tools(server)
    register_run_tools(server)
    register_resources(server, registry)
    return server


def run_server(
    *,
    transport: Literal["stdio", "streamable-http"] = "stdio",
    host: str = "127.0.0.1",
    port: int = 8000,
    modules_dir: Path | str | None = None,
) -> None:
    server = create_mcp_server(modules_dir=modules_dir)
    if transport == "streamable-http":
        server.run(transport="streamable-http", host=host, port=port)
    else:
        server.run(transport="stdio")


def main() -> None:
    parser = argparse.ArgumentParser(description="FlashscoreScraper MCP Server")
    parser.add_argument(
        "--transport",
        choices=["stdio", "streamable-http"],
        default="stdio",
        help="MCP transport protocol (default: stdio)",
    )
    parser.add_argument("--host", default="127.0.0.1", help="Host for streamable-http transport")
    parser.add_argument("--port", type=int, default=8000, help="Port for streamable-http transport")
    parser.add_argument("--modules-dir", default=None, help="Directory for custom sport modules")
    parser.add_argument("-v", "--verbose", action="store_true", help="Enable debug logging to stderr")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.WARNING,
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
        stream=sys.stderr,
    )
    run_server(
        transport=args.transport,
        host=args.host,
        port=args.port,
        modules_dir=args.modules_dir,
    )


if __name__ == "__main__":
    main()
