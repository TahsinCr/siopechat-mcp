"""MCP tool: siope_search (fast SQLite search across chats, messages, projects, artifacts, sources)."""

from __future__ import annotations

from typing import Any, Literal

from mcp.server.mcpserver import Context

from ..errors import format_error
from ..serializers import serialize_search_result
from ._common import get_app_context


async def siope_search(
    query: str,
    scope: Literal["all", "chats", "messages", "projects", "artifacts", "sources"] = "all",
    account: str | None = None,
    chat_id: str | None = None,
    limit: int | None = None,
    fields: list[str] | None = None,
    ctx: Context[Any, Any] | None = None,
) -> dict[str, Any]:
    """Search local SQLite index across chats, messages, projects, artifacts, and sources."""
    app_ctx = get_app_context(ctx)
    backend = app_ctx.backend
    try:
        account_key: str | None = None
        if account:
            acc = await backend.accounts.resolve(account)
            account_key = acc.key
        hits = await backend.search.query(
            query,
            scope=scope,
            chat_id=chat_id,
            account_key=account_key,
            limit=limit,
        )
        return {
            "count": len(hits),
            "results": [serialize_search_result(h, fields=fields) for h in hits],
        }
    except Exception as exc:
        return format_error(exc)
