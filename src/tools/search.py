"""MCP tool: siope_search (fast SQLite search across chats, messages, projects, artifacts, sources)."""

from __future__ import annotations

import asyncio
from typing import Annotated, Any, Literal

from mcp.server.mcpserver import Context
from pydantic import Field

from ..formatting.errors import error_payload, format_error
from ..formatting.serializers import serialize_search_result
from ..runtime.context import (
    check_chat_access,
    deny_if_capped,
    get_app_context,
    get_runtime_settings,
    resolve_chat_scope,
    resolve_project_scope,
    validate_positive_int,
)


async def siope_search(
    query: Annotated[
        str,
        Field(description="Search keywords (local SQLite full-text search)."),
    ],
    scope: Annotated[
        Literal["all", "chats", "messages", "projects", "artifacts", "sources"],
        Field(description="'all', 'chats', 'messages', 'projects', 'artifacts', or 'sources'."),
    ] = "all",
    account: Annotated[
        str | None,
        Field(description="Optional account key/label filter."),
    ] = None,
    chat_id: Annotated[
        str | None,
        Field(description="Optional chat ID filter."),
    ] = None,
    limit: Annotated[
        int | None,
        Field(description="Max results to return; omit for all matches."),
    ] = None,
    fields: Annotated[
        list[str] | None,
        Field(description="Optional item keys to keep for token savings."),
    ] = None,
    ctx: Context[Any, Any] | None = None,
) -> dict[str, Any]:
    """Search local SQLite index across chats, messages, projects, artifacts, and sources."""
    app_ctx = get_app_context(ctx)
    rt = await get_runtime_settings(app_ctx, ctx)
    if (err := deny_if_capped(rt.policy, "siope_search")) is not None:
        return err
    if not query or not query.strip():
        return error_payload("validation_error", "query cannot be empty.")
    if (err_obj := validate_positive_int(limit, "limit")) is not None:
        return err_obj
    backend = app_ctx.backend
    resolved_provider: str | None = None
    try:
        account_key: str | None = None
        if account:
            acc = await backend.accounts.resolve(account)
            account_key = acc.key
            resolved_provider = acc.provider
            if (
                err := rt.policy.check("siope_search", "read-only", account=account_key)
            ) is not None:
                return err
        if chat_id:
            err, _, _ = await check_chat_access(
                backend, rt.policy, "siope_search", "read-only", chat_id
            )
            if err is not None:
                return err
        hits = await backend.search.query(
            query,
            scope=scope,
            chat_id=chat_id,
            account_key=account_key,
            limit=limit,
        )
        unique_cids = list(dict.fromkeys(cid for h in hits if (cid := getattr(h, "chat_id", None))))
        unique_pids = list(
            dict.fromkeys(
                pid
                for h in hits
                if not getattr(h, "chat_id", None)
                and getattr(h, "account_key", None) is None
                and (
                    pid := (
                        h.id
                        if getattr(h, "kind", None) == "project"
                        else getattr(h, "project_id", None)
                    )
                )
            )
        )
        if unique_cids and unique_pids:
            chat_results, proj_results = await asyncio.gather(
                asyncio.gather(*(resolve_chat_scope(backend, cid) for cid in unique_cids)),
                asyncio.gather(*(resolve_project_scope(backend, pid) for pid in unique_pids)),
            )
        elif unique_cids:
            chat_results = await asyncio.gather(
                *(resolve_chat_scope(backend, cid) for cid in unique_cids)
            )
            proj_results = ()
        elif unique_pids:
            chat_results = ()
            proj_results = await asyncio.gather(
                *(resolve_project_scope(backend, pid) for pid in unique_pids)
            )
        else:
            chat_results = ()
            proj_results = ()
        chat_scopes = dict(zip(unique_cids, chat_results, strict=True))
        proj_accounts = dict(zip(unique_pids, proj_results, strict=True))
        visible = []
        for hit in hits:
            h_chat = getattr(hit, "chat_id", None)
            h_proj = (
                hit.id
                if getattr(hit, "kind", None) == "project"
                else getattr(hit, "project_id", None)
            )
            h_acc = getattr(hit, "account_key", None)
            if h_chat:
                c_acc, c_proj = chat_scopes[h_chat]
                h_acc = h_acc or c_acc
                h_proj = h_proj or c_proj
            elif h_proj and h_acc is None:
                h_acc = proj_accounts[h_proj]
            if rt.policy.allows("read-only", account=h_acc, project_id=h_proj, chat_id=h_chat):
                visible.append(hit)
        return {
            "count": len(visible),
            "results": [serialize_search_result(h, fields=fields) for h in visible],
        }
    except Exception as exc:
        return format_error(exc, provider=resolved_provider)
