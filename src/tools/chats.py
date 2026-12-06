"""MCP tool: siope_chats (parallel listing, windowed reading, and chat lifecycle actions)."""

from __future__ import annotations

import asyncio
from typing import Any, Literal

from mcp.server.mcpserver import Context

from ..errors import error_payload, format_error
from ..serializers import prune_empty, serialize_chat_summary, serialize_message
from ._common import get_app_context, read_only_error

_READ_ONLY_ACTIONS = frozenset({"list", "read"})


async def _read_single_chat(
    backend: Any,
    chat_id: str,
    *,
    tail: int | None,
    head: int | None,
    from_ordinal: int | None,
    to_ordinal: int | None,
    roles: list[str] | None,
    max_chars_per_message: int | None,
    include_thinking: bool,
    include_parts: bool,
    include_sources: bool,
    include_source_snippets: bool,
    sync: bool,
    fields: list[str] | None,
) -> dict[str, Any]:
    summary, (msgs, total) = await asyncio.gather(
        backend.chats.get_summary(chat_id),
        backend.chats.get_messages(
            chat_id,
            tail=tail,
            head=head,
            from_ordinal=from_ordinal,
            to_ordinal=to_ordinal,
            roles=roles,
            sync=sync,
        ),
    )
    has_older = bool(msgs) and msgs[0].ordinal > 0
    has_newer = bool(msgs) and (msgs[-1].ordinal + 1) < total
    return prune_empty(
        {
            "chat": serialize_chat_summary(summary),
            "total_messages": total,
            "has_older": has_older,
            "has_newer": has_newer,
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


async def _list_chats(
    backend: Any,
    *,
    account: str | None,
    project_id: str | None,
    offset: int,
    limit: int | None,
    sync: bool,
    fields: list[str] | None,
) -> tuple[dict[str, Any], str | None]:
    if account:
        acc = await backend.accounts.resolve(account)
        page = await backend.chats.list(
            acc.key, project_id=project_id, offset=offset, limit=limit, sync=sync
        )
        return (
            prune_empty(
                {
                    "chats": [serialize_chat_summary(c, fields=fields) for c in page.items],
                    "has_more": page.has_more,
                }
            ),
            acc.provider,
        )

    targets = tuple(a for a in await backend.accounts.list() if a.enabled)
    if not targets:
        return {"chats": [], "total": 0, "has_more": False}, None
    pages = await asyncio.gather(
        *(
            backend.chats.list(a.key, project_id=project_id, offset=0, limit=None, sync=sync)
            for a in targets
        ),
        return_exceptions=True,
    )
    combined = []
    errors: list[dict[str, Any]] = []
    for acc_info, page_or_exc in zip(targets, pages, strict=True):
        if isinstance(page_or_exc, Exception):
            err = format_error(page_or_exc, provider=acc_info.provider)["error"]
            err["account"] = acc_info.key
            errors.append(err)
        else:
            combined.extend(page_or_exc.items)
    combined.sort(key=lambda c: (c.updated_at, c.id), reverse=True)
    total = len(combined)
    sliced = combined[offset : offset + limit] if limit is not None else combined[offset:]
    has_more = (offset + len(sliced)) < total if limit is not None else False
    return (
        prune_empty(
            {
                "chats": [serialize_chat_summary(c, fields=fields) for c in sliced],
                "total": total,
                "has_more": has_more,
                "errors": errors or None,
            }
        ),
        None,
    )


async def siope_chats(
    action: Literal[
        "list", "read", "create", "rename", "delete", "branch", "move", "export"
    ] = "list",
    account: str | None = None,
    chat_id: str | None = None,
    chat_ids: list[str] | None = None,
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
    """List chats, read windowed message history (single or batch), or manage chat lifecycle."""
    app_ctx = get_app_context(ctx)
    if app_ctx.read_only and action not in _READ_ONLY_ACTIONS:
        return read_only_error(f"chats.{action}")

    backend = app_ctx.backend
    if offset < 0:
        return error_payload("validation_error", "offset must be >= 0.")
    if limit is not None and limit < 1:
        return error_payload("validation_error", "limit must be >= 1.")

    resolved_provider: str | None = None
    try:
        if action == "list":
            payload, resolved_provider = await _list_chats(
                backend,
                account=account,
                project_id=project_id,
                offset=offset,
                limit=limit,
                sync=sync,
                fields=fields,
            )
            return payload

        if action == "read" and chat_ids:
            clean_ids = [cid for cid in chat_ids if cid and cid.strip()]
            if not clean_ids:
                return error_payload("validation_error", "chat_ids cannot be empty.")
            outcomes = await asyncio.gather(
                *(
                    _read_single_chat(
                        backend,
                        cid,
                        tail=tail,
                        head=head,
                        from_ordinal=from_ordinal,
                        to_ordinal=to_ordinal,
                        roles=roles,
                        max_chars_per_message=max_chars_per_message,
                        include_thinking=include_thinking,
                        include_parts=include_parts,
                        include_sources=include_sources,
                        include_source_snippets=include_source_snippets,
                        sync=sync,
                        fields=fields,
                    )
                    for cid in clean_ids
                ),
                return_exceptions=True,
            )
            results: list[dict[str, Any]] = []
            errors: list[dict[str, Any]] = []
            for cid, outcome in zip(clean_ids, outcomes, strict=True):
                if isinstance(outcome, Exception):
                    err = format_error(outcome)["error"]
                    err["chat_id"] = cid
                    errors.append(err)
                else:
                    results.append(outcome)
            return prune_empty({"chats": results, "errors": errors or None})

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
            return await _read_single_chat(
                backend,
                chat_id,
                tail=tail,
                head=head,
                from_ordinal=from_ordinal,
                to_ordinal=to_ordinal,
                roles=roles,
                max_chars_per_message=max_chars_per_message,
                include_thinking=include_thinking,
                include_parts=include_parts,
                include_sources=include_sources,
                include_source_snippets=include_source_snippets,
                sync=sync,
                fields=fields,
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
        return format_error(exc, provider=resolved_provider)
