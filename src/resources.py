"""Registration of read-only, policy-filtered MCP resources (`siope://*`)."""

from __future__ import annotations

from contextvars import ContextVar
from typing import Any

import orjson
from mcp.server.context import CallNext, HandlerResult, ServerRequestContext
from mcp.server.mcpserver import Context, MCPServer

from .formatting.errors import format_error
from .formatting.serializers import (
    prune_empty,
    serialize_account,
    serialize_download,
    serialize_message,
    serialize_project,
)
from .runtime.context import (
    AppContext,
    RuntimeSettings,
    check_chat_access,
    deny_if_capped,
    filter_downloads,
    get_app_context,
    get_runtime_settings,
)

_resource_context: ContextVar[Context[AppContext, Any] | None] = ContextVar(
    "siope_resource_context", default=None
)


async def bind_resource_context(
    ctx: ServerRequestContext[AppContext, Any], call_next: CallNext
) -> HandlerResult:
    """Provide request context to static resources, which the SDK invokes without arguments."""
    if ctx.method != "resources/read":
        return await call_next(ctx)
    token = _resource_context.set(Context(request_context=ctx))
    try:
        return await call_next(ctx)
    finally:
        _resource_context.reset(token)


async def _resource_settings(
    holder: dict[str, AppContext], ctx: Context[Any, Any] | None = None
) -> tuple[AppContext, RuntimeSettings]:
    if ctx is None:
        ctx = _resource_context.get()
    app_ctx = get_app_context(ctx, fallback=holder.get("ctx"))
    return app_ctx, await get_runtime_settings(app_ctx, ctx)


def register_resources(server: MCPServer[AppContext], holder: dict[str, AppContext]) -> None:
    """Register all 5 read-only SiopeChat MCP resources on ``server``."""

    @server.resource(
        "siope://policy",
        name="policy",
        title="Effective MCP Policy & Defaults",
        description="Read-only JSON summary of merged workspace/global permissions and defaults.",
        mime_type="application/json",
    )
    async def _policy_resource() -> str:
        _, rt = await _resource_settings(holder)
        payload = prune_empty(
            {
                "policy": rt.policy.to_summary(),
                "config": rt.config.to_summary(),
            }
        )
        return orjson.dumps(payload).decode("utf-8")

    @server.resource(
        "siope://accounts",
        name="accounts",
        title="SiopeChat Accounts",
        description="Read-only JSON summary of configured provider accounts.",
        mime_type="application/json",
    )
    async def _accounts_resource() -> str:
        app_ctx, rt = await _resource_settings(holder)
        if (err := deny_if_capped(rt.policy, "resource:accounts")) is not None:
            return orjson.dumps(err).decode("utf-8")
        try:
            accs = await app_ctx.backend.accounts.list()
            visible = [a for a in accs if rt.policy.allows("read-only", account=a.key)]
            payload: dict[str, Any] = {"accounts": [serialize_account(a) for a in visible]}
        except Exception as exc:
            payload = format_error(exc)
        return orjson.dumps(payload).decode("utf-8")

    @server.resource(
        "siope://projects/{account_key}",
        name="account_projects",
        title="Account Projects",
        description="Read-only JSON summary of projects for a specific account.",
        mime_type="application/json",
    )
    async def _projects_resource(account_key: str, ctx: Context[Any, Any]) -> str:
        app_ctx, rt = await _resource_settings(holder, ctx)
        try:
            acc = await app_ctx.backend.accounts.resolve(account_key)
            if (
                err := rt.policy.check("resource:projects", "read-only", account=acc.key)
            ) is not None:
                return orjson.dumps(err).decode("utf-8")
            projects = await app_ctx.backend.projects.list(acc.key, sync=False)
            visible = [
                p
                for p in projects
                if rt.policy.allows("read-only", account=acc.key, project_id=p.id)
            ]
            payload: dict[str, Any] = {
                "account_key": acc.key,
                "projects": [serialize_project(p, include_instructions=False) for p in visible],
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
        app_ctx, rt = await _resource_settings(holder, ctx)
        try:
            err, _, _ = await check_chat_access(
                app_ctx.backend, rt.policy, "resource:chat_tail", "read-only", chat_id
            )
            if err is not None:
                return orjson.dumps(err).decode("utf-8")
            win = await app_ctx.backend.chats.get_messages(chat_id, tail=10)
            total = (
                len(win.messages)
                if not win.has_older
                else (
                    (win.newest_ordinal + 1)
                    if win.newest_ordinal is not None
                    else len(win.messages)
                )
            )
            payload: dict[str, Any] = prune_empty(
                {
                    "chat_id": chat_id,
                    "total_messages": total,
                    "messages": [serialize_message(m) for m in win.messages],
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
        app_ctx, rt = await _resource_settings(holder)
        if (err := deny_if_capped(rt.policy, "resource:downloads")) is not None:
            return orjson.dumps(err).decode("utf-8")
        try:
            recs = await app_ctx.backend.downloads.list(limit=50)
            visible = await filter_downloads(app_ctx.backend, rt.policy, recs)
            payload: dict[str, Any] = {"downloads": [serialize_download(r) for r in visible]}
        except Exception as exc:
            payload = format_error(exc)
        return orjson.dumps(payload).decode("utf-8")
