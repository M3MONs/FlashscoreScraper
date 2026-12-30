from __future__ import annotations

from typing import TYPE_CHECKING, Any, Literal

from mcp.server.mcpserver import Context, MCPServer
from mcp.types import ToolAnnotations

from mcp_server.browser_session import validate_http_url
from modules.base import ModuleKind

if TYPE_CHECKING:
    from mcp_server.server import AppState

KindLiteral = Literal["custom", "event", "stats", "league", "event_info", "odds"]


def register_author_tools(server: MCPServer) -> None:
    @server.tool(
        name="validate_and_test_module",
        description=(
            "Validate a draft Python BaseSportModule (AST safety policy + contract check) and dry-run parse() "
            "in an isolated subprocess against a cached snapshot_id (or fetched url) without persisting to disk. "
            "Read resource 'flashscore://guide/authoring' first for the exact contract."
        ),
        annotations=ToolAnnotations(read_only_hint=True, open_world_hint=False),
    )
    async def validate_and_test_module(
        ctx: Context,
        sport: str,
        module_id: str,
        kind: KindLiteral,
        code: str,
        snapshot_id: str | None = None,
        url: str | None = None,
        wait_for_selector: str | None = None,
        params: dict[str, Any] | None = None,
        timeout: int = 15,
    ) -> dict[str, Any]:
        state: AppState = ctx.request_context.lifespan_context
        html: str | None = None
        sample_url = url

        if snapshot_id is not None:
            snapshot = state.snapshots.get(snapshot_id)
            html = snapshot.html
            sample_url = sample_url or snapshot.url
        elif url is not None:
            validate_http_url(url)
            html = await state.fetcher.fetch_page(url, wait_for_selector=wait_for_selector, timeout=timeout)

        result = state.registry.validator.dry_run(
            code,
            sport=sport,
            module_id=module_id,
            kind=ModuleKind(kind),
            html=html,
            url=sample_url,
            params=params,
        )
        return result.to_dict()

    @server.tool(
        name="save_module",
        description=(
            "Validate, persist, and hot-register a custom sport module under sport_modules/<sport>/<module_id>/. "
            "If snapshot_id is provided, also runs a final parse smoke-test and saves fixture.html alongside the module. "
            "Built-in modules cannot be overwritten."
        ),
        annotations=ToolAnnotations(read_only_hint=False, destructive_hint=False, open_world_hint=False),
    )
    def save_module(
        ctx: Context,
        sport: str,
        module_id: str,
        kind: KindLiteral,
        code: str,
        description: str,
        snapshot_id: str | None = None,
        sample_url: str | None = None,
        overwrite: bool = False,
    ) -> dict[str, Any]:
        state: AppState = ctx.request_context.lifespan_context
        html: str | None = None
        resolved_url = sample_url

        if snapshot_id is not None:
            snapshot = state.snapshots.get(snapshot_id)
            html = snapshot.html
            resolved_url = resolved_url or snapshot.url

        meta, validation = state.registry.save_custom(
            sport=sport,
            module_id=module_id,
            kind=ModuleKind(kind),
            code=code,
            description=description,
            html=html,
            url=resolved_url,
            sample_url=resolved_url,
            overwrite=overwrite,
        )
        return {
            "saved": validation.ok,
            "meta": meta.to_dict(),
            "validation": validation.to_dict(),
        }

    @server.tool(
        name="get_module",
        description="Get metadata and (for custom modules) Python source code for a registered sport module.",
        annotations=ToolAnnotations(read_only_hint=True, idempotent_hint=True, open_world_hint=False),
    )
    def get_module(ctx: Context, sport: str, module_id: str) -> dict[str, Any]:
        state: AppState = ctx.request_context.lifespan_context
        meta = state.registry.get_meta(sport, module_id)
        response: dict[str, Any] = {"meta": meta.to_dict()}
        if meta.source == "custom":
            _, code = state.registry.read_source(sport, module_id)
            response["code"] = code
        return response

    @server.tool(
        name="delete_module",
        description="Delete an agent-authored custom module from disk and unregister it. Built-in modules cannot be deleted.",
        annotations=ToolAnnotations(read_only_hint=False, destructive_hint=True, open_world_hint=False),
    )
    def delete_module(ctx: Context, sport: str, module_id: str) -> dict[str, Any]:
        state: AppState = ctx.request_context.lifespan_context
        state.registry.delete_custom(sport, module_id)
        return {"deleted": True, "sport": sport, "module_id": module_id}
