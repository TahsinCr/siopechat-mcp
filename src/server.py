"""FastMCP v2 (MCPServer) factory, backend lifespan, and read-only resources."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import orjson
from mcp.server.mcpserver import Context, MCPServer
from siopechat_backend import SiopeBackend

from . import __version__
from .errors import format_error
from .serializers import serialize_account, serialize_project
from .tools import register_tools
from .tools._common import AppContext, attach_fallback_context, get_app_context

_SERVER_INSTRUCTIONS = (
    "SiopeChat MCP exposes local & remote web AI sessions (ChatGPT, Claude, Gemini, Grok). "
    "Use `fields` and windowed parameters (`tail`/`head`/`limit`) to keep context small. "
    "Artifacts return metadata and links only; inspect them on demand via `siope_files`. "
    "If no accounts exist or a session fails, use `siope_auth`."
)


def create_server(
    *,
    data_dir: Path | str | None = None,
    read_only: bool = False,
    backend: SiopeBackend | None = None,
) -> MCPServer[AppContext]:
    """Create a configured SiopeChat MCPServer instance sharing a single SiopeBackend lifetime."""
    holder: dict[str, AppContext] = {}

    @asynccontextmanager
    async def _lifespan(_server: MCPServer[AppContext]) -> AsyncIterator[AppContext]:
        if backend is not None:
            ctx_obj = AppContext(backend=backend, read_only=read_only)
            holder["ctx"] = ctx_obj
            yield ctx_obj
            return
        async with SiopeBackend.open(data_dir) as opened:
            ctx_obj = AppContext(backend=opened, read_only=read_only)
            holder["ctx"] = ctx_obj
            try:
                yield ctx_obj
            finally:
                holder.pop("ctx", None)

    server: MCPServer[AppContext] = MCPServer(
        name="siopechat",
        title="SiopeChat MCP",
        version=__version__,
        instructions=_SERVER_INSTRUCTIONS,
        lifespan=_lifespan,
    )

    if backend is not None:
        init_ctx = AppContext(backend=backend, read_only=read_only)
        holder["ctx"] = init_ctx
        attach_fallback_context(server, init_ctx)

    @server.resource(
        "siope://accounts",
        name="accounts",
        title="SiopeChat Accounts",
        description="Read-only JSON summary of configured provider accounts.",
        mime_type="application/json",
    )
    async def _accounts_resource() -> str:
        app_ctx = holder.get("ctx")
        if app_ctx is None:
            raise RuntimeError("SiopeChat MCP backend context is not initialized")
        accs = await app_ctx.backend.accounts.list()
        payload = {"accounts": [serialize_account(a) for a in accs]}
        return orjson.dumps(payload).decode("utf-8")

    @server.resource(
        "siope://projects/{account_key}",
        name="account_projects",
        title="Account Projects",
        description="Read-only JSON summary of projects for a specific account.",
        mime_type="application/json",
    )
    async def _projects_resource(account_key: str, ctx: Context[Any, Any]) -> str:
        app_ctx = get_app_context(ctx)
        try:
            acc = await app_ctx.backend.accounts.resolve(account_key)
            projects = await app_ctx.backend.projects.list(acc.key, sync=False)
            payload: dict[str, Any] = {
                "account_key": acc.key,
                "projects": [serialize_project(p, include_instructions=False) for p in projects],
            }
        except Exception as exc:
            payload = format_error(exc)
        return orjson.dumps(payload).decode("utf-8")

    register_tools(server, read_only=read_only)
    return server
