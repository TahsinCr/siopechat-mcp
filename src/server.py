"""FastMCP v2 (MCPServer) factory, backend lifespan, and read-only resources."""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import orjson
from mcp.server.mcpserver import Context, MCPServer
from siopechat_backend import SiopeBackend

from . import __version__
from .errors import format_error
from .serializers import (
    prune_empty,
    serialize_account,
    serialize_download,
    serialize_message,
    serialize_project,
)
from .tools import register_tools
from .tools._common import AppContext, attach_fallback_context, get_app_context

_SERVER_INSTRUCTIONS = (
    "SiopeChat MCP connects you to local and remote WebAI accounts (ChatGPT, Claude, Gemini, Grok).\n"
    "Operating principles:\n"
    "1. Auth: If no accounts exist or an error indicates expired/locked/encrypted cookies, call `siope_auth`.\n"
    "2. Asking: Call `siope_ask(prompt=...)` for single queries, pass `accounts`/`providers` for parallel fan-out, "
    "or set `background=True` (or `wait_seconds`) for slow/multi-chat runs and retrieve results later via `siope_ask(action='collect', job_id=...)`.\n"
    "3. Concurrency: Each account supports at most 2 active chats concurrently (queued automatically beyond 2); there is no global limit across different accounts.\n"
    "4. Token discipline: Prefer `fields` projection and windowed reads (`tail`/`head`/`limit`) in `siope_chats` and `siope_search`.\n"
    "5. Artifacts & recovery: Artifacts return metadata and links only—inspect on demand with `siope_files`. Follow returned error `hint` values (e.g. start a new chat without `chat_id` on `chat_rate_limit`, shorten/attach files on `prompt_too_long`)."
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
            ctx_obj = holder.get("ctx") or AppContext(backend=backend, read_only=read_only)
            holder["ctx"] = ctx_obj
            try:
                yield ctx_obj
            finally:
                await ctx_obj.jobs.aclose()
            return

        async with SiopeBackend.open(data_dir) as opened:
            ctx_obj = AppContext(backend=opened, read_only=read_only)
            holder["ctx"] = ctx_obj

            async def _prewarm() -> None:
                with contextlib.suppress(Exception):
                    await opened.accounts.prepare_enabled()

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

    @server.resource(
        "siope://chat/{chat_id}/tail",
        name="chat_tail",
        title="Chat Tail Messages",
        description="Read-only JSON tail (last 10 messages) for a specific chat_id.",
        mime_type="application/json",
    )
    async def _chat_tail_resource(chat_id: str, ctx: Context[Any, Any]) -> str:
        app_ctx = get_app_context(ctx)
        try:
            msgs, total = await app_ctx.backend.chats.get_messages(chat_id, tail=10, sync=False)
            payload: dict[str, Any] = prune_empty(
                {
                    "chat_id": chat_id,
                    "total_messages": total,
                    "messages": [serialize_message(m) for m in msgs],
                }
            )
        except Exception as exc:
            payload = format_error(exc)
        return orjson.dumps(payload).decode("utf-8")

    @server.resource(
        "siope://downloads",
        name="downloads",
        title="Downloaded Files",
        description="Read-only JSON list of up to 50 downloaded artifacts and attachments.",
        mime_type="application/json",
    )
    async def _downloads_resource() -> str:
        app_ctx = holder.get("ctx")
        if app_ctx is None:
            raise RuntimeError("SiopeChat MCP backend context is not initialized")
        try:
            recs = await app_ctx.backend.downloads.list_downloads(limit=50)
            payload: dict[str, Any] = {"downloads": [serialize_download(r) for r in recs]}
        except Exception as exc:
            payload = format_error(exc)
        return orjson.dumps(payload).decode("utf-8")

    register_tools(server, read_only=read_only)
    return server
