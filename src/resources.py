"""Registration of read-only, policy-filtered MCP resources (`siope://*`)."""

from __future__ import annotations

from typing import Any

import orjson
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
    check_chat_access,
    deny_if_capped,
    filter_downloads,
    get_app_context,
    get_runtime_settings,
)


def _require_ctx(holder: dict[str, AppContext]) -> AppContext:
    app_ctx = holder.get("ctx")
    if app_ctx is None:
        raise RuntimeError("SiopeChat MCP backend context is not initialized")
    return app_ctx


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
        app_ctx = _require_ctx(holder)
        rt = await get_runtime_settings(app_ctx, None)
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
        app_ctx = _require_ctx(holder)
        rt = await get_runtime_settings(app_ctx, None)
        if (err := deny_if_capped(rt.policy, "resource:accounts")) is not None:
            return orjson.dumps(err).decode("utf-8")
        accs = await app_ctx.backend.accounts.list()
        visible = [a for a in accs if rt.policy.allows("read-only", account=a.key)]
        payload = {"accounts": [serialize_account(a) for a in visible]}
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
        rt = await get_runtime_settings(app_ctx, ctx)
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
        app_ctx = get_app_context(ctx)
        rt = await get_runtime_settings(app_ctx, ctx)
        try:
            err, _, _ = await check_chat_access(
                app_ctx.backend, rt.policy, "resource:chat_tail", "read-only", chat_id
            )
            if err is not None:
                return orjson.dumps(err).decode("utf-8")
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
        app_ctx = _require_ctx(holder)
        rt = await get_runtime_settings(app_ctx, None)
        if (err := deny_if_capped(rt.policy, "resource:downloads")) is not None:
            return orjson.dumps(err).decode("utf-8")
        try:
            recs = await app_ctx.backend.downloads.list_downloads(limit=50)
            visible = await filter_downloads(app_ctx.backend, rt.policy, recs)
            payload: dict[str, Any] = {"downloads": [serialize_download(r) for r in visible]}
        except Exception as exc:
            payload = format_error(exc)
        return orjson.dumps(payload).decode("utf-8")
