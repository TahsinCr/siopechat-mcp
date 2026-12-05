"""MCP tool: siope_chats (parallel listing, windowed reading, and chat lifecycle actions)."""

from __future__ import annotations

import asyncio
from typing import Any, Literal

from mcp.server.mcpserver import Context

from ..errors import error_payload, format_error
from ..serializers import prune_empty, serialize_chat_summary, serialize_message
from ._common import get_app_context, read_only_error

_READ_ONLY_ACTIONS = frozenset({"list", "read"})


async def siope_chats(
    action: Literal[
        "list", "read", "create", "rename", "delete", "branch", "move", "export"
    ] = "list",
    account: str | None = None,
    chat_id: str | None = None,
    project_id: str | None = None,
    title: str | None = None,
    message_id: str | None = None,
    temporary: bool = False,
    limit: int | None = None,
    offset: int = 0,
    tail: int | None = None,
    head: int | None = None,
    from_ordinal: int | None = None,
    to_ordinal: int | None = None,
    roles: list[str] | None = None,
    max_chars_per_message: int | None = None,
    include_thinking: bool = False,
    include_parts: bool = False,
    include_sources: bool = False,
    include_source_snippets: bool = False,
    sync: bool = False,
    export_format: Literal["markdown", "json"] = "markdown",
    destination: str | None = None,
    fields: list[str] | None = None,
    ctx: Context[Any, Any] | None = None,
) -> dict[str, Any]:
    """List chats, read windowed message history, or manage chat lifecycle."""
    app_ctx = get_app_context(ctx)
    if app_ctx.read_only and action not in _READ_ONLY_ACTIONS:
        return read_only_error(f"chats.{action}")

    backend = app_ctx.backend
    try:
        if action == "list":
            if account:
                acc = await backend.accounts.resolve(account)
                page = await backend.chats.list(
                    acc.key,
                    project_id=project_id,
                    offset=offset,
                    limit=limit,
                    sync=sync,
                )
                return prune_empty(
                    {
                        "chats": [serialize_chat_summary(c, fields=fields) for c in page.items],
                        "has_more": page.has_more,
                    }
                )

            targets = tuple(a for a in await backend.accounts.list() if a.enabled)
            if not targets:
                return {"chats": [], "total": 0, "has_more": False}
            pages = await asyncio.gather(
                *(
                    backend.chats.list(
                        a.key,
                        project_id=project_id,
                        offset=0,
                        limit=None,
                        sync=sync,
                    )
                    for a in targets
                )
            )
            combined = [item for p in pages for item in p.items]
            combined.sort(key=lambda c: (c.updated_at, c.id), reverse=True)
            total = len(combined)
            sliced = combined[offset : offset + limit] if limit is not None else combined[offset:]
            has_more = (offset + len(sliced)) < total if limit is not None else False
            return prune_empty(
                {
                    "chats": [serialize_chat_summary(c, fields=fields) for c in sliced],
                    "total": total,
                    "has_more": has_more,
                }
            )

        if action == "create":
            acc = await backend.accounts.resolve(account)
            created = await backend.chats.create(
                acc.key,
                title=title,
                project_id=project_id,
                temporary=temporary,
            )
            return {"chat": serialize_chat_summary(created, fields=fields)}

        if not chat_id:
            return error_payload("validation_error", f"chat_id is required for action='{action}'.")

        if action == "read":
            summary = await backend.chats.get_summary(chat_id)
            msgs, total = await backend.chats.get_messages(
                chat_id,
                tail=tail,
                head=head,
                from_ordinal=from_ordinal,
                to_ordinal=to_ordinal,
                roles=roles,
                sync=sync,
            )
            return prune_empty(
                {
                    "chat": serialize_chat_summary(summary),
                    "total_messages": total,
                    "messages": [
                        serialize_message(
                            m,
                            include_thinking=include_thinking,
                            include_parts=include_parts,
                            include_sources=include_sources,
                            include_source_snippets=include_source_snippets,
                            max_chars=max_chars_per_message,
                            fields=fields,
                        )
                        for m in msgs
                    ],
                }
            )

        if action == "rename":
            if not title or not title.strip():
                return error_payload("validation_error", "title is required for rename.")
            return {
                "chat": serialize_chat_summary(
                    await backend.chats.rename(chat_id, title), fields=fields
                )
            }

        if action == "delete":
            await backend.chats.delete(chat_id)
            return {"deleted": chat_id}

        if action == "branch":
            if not message_id:
                return error_payload("validation_error", "message_id is required for branch.")
            branched = await backend.chats.branch(chat_id, message_id, title=title)
            return {"chat": serialize_chat_summary(branched, fields=fields)}

        if action == "move":
            if not project_id:
                return error_payload("validation_error", "project_id is required for move.")
            moved = await backend.chats.move_to_project(chat_id, project_id)
            return {"chat": serialize_chat_summary(moved, fields=fields)}

        if action == "export":
            out_path = await backend.downloads.export_chat(
                chat_id, fmt=export_format, destination=destination
            )
            return {"chat_id": chat_id, "format": export_format, "path": str(out_path)}

        return error_payload("validation_error", f"Unsupported action: {action}")
    except Exception as exc:
        return format_error(exc)
