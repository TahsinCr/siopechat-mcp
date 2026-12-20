"""FastMCP v2 (MCPServer) factory and SiopeBackend lifespan composition."""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from mcp.server.mcpserver import MCPServer
from siopechat_backend import AppPaths, SiopeBackend

from . import __version__
from .config import AccessMode, PolicyManager, read_global_data_dir, resolve_cli_cap
from .resources import bind_resource_context, register_resources
from .runtime.context import AppContext, attach_fallback_context
from .tools import register_tools

_SERVER_INSTRUCTIONS = (
    "Use siope_auth for expired or missing sessions and siope://policy for workspace permissions "
    "and defaults. For chat previews, request only needed fields and bound the message count "
    "and text length. For full reads, omit preview limits or export large chats. Follow "
    "next_from_ordinal when has_newer is true. Collect background replies by job_id. "
    "Use siope_files to inspect artifact contents on demand."
)


def create_server(
    *,
    data_dir: Path | str | None = None,
    read_only: bool = False,
    mode: AccessMode | None = None,
    workspace: Path | str | None = None,
    backend: SiopeBackend | None = None,
) -> MCPServer[AppContext]:
    """Create a configured SiopeChat MCPServer instance sharing a single SiopeBackend lifetime."""
    cli_cap = resolve_cli_cap(read_only=read_only, mode=mode)
    effective_read_only = cli_cap in ("deny", "read-only")
    fixed_ws = Path(workspace).expanduser().resolve() if workspace is not None else None
    holder: dict[str, AppContext] = {}

    def _build_ctx(target_backend: SiopeBackend) -> AppContext:
        pm = PolicyManager(
            config_dir=target_backend.paths.config_dir,
            cli_cap=cli_cap,
            fixed_workspace=fixed_ws,
        )
        return AppContext(backend=target_backend, policy_manager=pm)

    @asynccontextmanager
    async def _lifespan(_server: MCPServer[AppContext]) -> AsyncIterator[AppContext]:
        if backend is not None:
            ctx_obj = holder.get("ctx") or _build_ctx(backend)
            holder["ctx"] = ctx_obj
            try:
                yield ctx_obj
            finally:
                await ctx_obj.jobs.aclose()
            return

        resolved_data_dir = data_dir
        if resolved_data_dir is None:
            resolved_data_dir = read_global_data_dir(AppPaths.resolve().config_dir)

        async with SiopeBackend.open(
            resolved_data_dir,
            client_name="siopechat-mcp",
            client_version=__version__,
            retry_timeout_seconds=10.0,
        ) as opened:
            ctx_obj = _build_ctx(opened)
            holder["ctx"] = ctx_obj

            async def _prewarm() -> None:
                prep = getattr(opened.accounts, "prepare_enabled", None)
                if callable(prep):
                    with contextlib.suppress(Exception):
                        await prep()

            prewarm_task = asyncio.create_task(_prewarm(), name="siope_prewarm")
            try:
                yield ctx_obj
            finally:
                if not prewarm_task.done():
                    prewarm_task.cancel()
                await asyncio.gather(prewarm_task, return_exceptions=True)
                await ctx_obj.jobs.aclose()
                holder.pop("ctx", None)

    server: MCPServer[AppContext] = MCPServer(
        name="siopechat",
        title="SiopeChat MCP",
        version=__version__,
        instructions=_SERVER_INSTRUCTIONS,
        lifespan=_lifespan,
        middleware=[bind_resource_context],
    )

    if backend is not None:
        init_ctx = _build_ctx(backend)
        holder["ctx"] = init_ctx
        attach_fallback_context(server, init_ctx)

    register_resources(server, holder)
    register_tools(server, read_only=effective_read_only)
    return server
