"""MCP tool: siope_chats (parallel listing, windowed reading, and chat lifecycle actions)."""

from __future__ import annotations

import asyncio
from typing import Annotated, Any, Literal

from mcp.server.mcpserver import Context
from pydantic import Field

from ..config import EffectivePolicy
from ..formatting.errors import error_payload, format_error
from ..formatting.serializers import prune_empty, serialize_chat_summary, serialize_message
from ..runtime.context import (
    check_chat_access,
    check_project_access,
    deny_if_capped,
    get_app_context,
    get_runtime_settings,
)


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
    is_filtered = from_ordinal is not None or to_ordinal is not None or bool(roles)
    if is_filtered:
        if sync:
            msgs, matched_total = await backend.chats.get_messages(
                chat_id,
                tail=tail,
                head=head,
                from_ordinal=from_ordinal,
                to_ordinal=to_ordinal,
                roles=roles,
                sync=True,
            )
            summary, (last_msgs, chat_total) = await asyncio.gather(
                backend.chats.get_summary(chat_id),
                backend.chats.get_messages(chat_id, tail=1, sync=False),
            )
        else:
            summary, (msgs, matched_total), (last_msgs, chat_total) = await asyncio.gather(
                backend.chats.get_summary(chat_id),
                backend.chats.get_messages(
                    chat_id,
                    tail=tail,
                    head=head,
                    from_ordinal=from_ordinal,
                    to_ordinal=to_ordinal,
                    roles=roles,
                    sync=False,
                ),
                backend.chats.get_messages(chat_id, tail=1, sync=False),
            )
        last_ord = last_msgs[-1].ordinal if last_msgs else (chat_total - 1)
        has_older = bool(msgs) and msgs[0].ordinal > 0
        has_newer = bool(msgs) and msgs[-1].ordinal < last_ord
    else:
        summary, (msgs, chat_total) = await asyncio.gather(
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
        matched_total = chat_total
        has_older = bool(msgs) and msgs[0].ordinal > 0
        has_newer = bool(msgs) and tail is None and (msgs[-1].ordinal + 1) < chat_total

    return prune_empty(
        {
            "chat": serialize_chat_summary(summary),
            "total_messages": chat_total,
            "matched_messages": (
                matched_total if (is_filtered and matched_total != chat_total) else None
            ),
            "returned_messages": len(msgs) if len(msgs) != chat_total else None,
            "has_older": has_older,
            "has_newer": has_newer,
            "next_from_ordinal": (msgs[-1].ordinal + 1) if has_newer else None,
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
    policy: EffectivePolicy,
    account: str | None,
    project_id: str | None,
    offset: int,
    limit: int | None,
    sync: bool,
    fields: list[str] | None,
) -> tuple[dict[str, Any], str | None]:
    if account:
        acc = await backend.accounts.resolve(account)
        if (
            err := policy.check("chats.list", "read-only", account=acc.key, project_id=project_id)
        ) is not None:
            return err, acc.provider
        page = await backend.chats.list(
            acc.key, project_id=project_id, offset=offset, limit=limit, sync=sync
        )
        visible = [
            c
            for c in page.items
            if policy.allows(
                "read-only", account=c.account_key, project_id=c.project_id, chat_id=c.id
            )
        ]
        return (
            prune_empty(
                {
                    "chats": [serialize_chat_summary(c, fields=fields) for c in visible],
                    "has_more": page.has_more,
                }
            ),
            acc.provider,
        )

    if project_id:
        err, _ = await check_project_access(backend, policy, "chats.list", "read-only", project_id)
        if err is not None:
            return err, None

    targets = tuple(
        a
        for a in await backend.accounts.list()
        if a.enabled and policy.allows("read-only", account=a.key)
    )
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
            combined.extend(
                c
                for c in page_or_exc.items
                if policy.allows(
                    "read-only", account=c.account_key, project_id=c.project_id, chat_id=c.id
                )
            )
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
    action: Annotated[
        Literal["list", "read", "create", "rename", "delete", "branch", "move", "export"],
        Field(
            description=(
                "Operation: 'list', 'read', 'export', 'create', 'rename', 'delete', "
                "'branch', or 'move'."
            )
        ),
    ] = "list",
    account: Annotated[
        str | None,
        Field(description="Account key (e.g. 'chatgpt:main') or label; omit for all/default."),
    ] = None,
    chat_id: Annotated[
        str | None,
        Field(description="Chat ID for read/export/rename/delete/branch/move."),
    ] = None,
    chat_ids: Annotated[
        list[str] | None,
        Field(description="Read multiple chats in parallel (action='read' only)."),
    ] = None,
    project_id: Annotated[
        str | None,
        Field(description="Filter by project (list) or target project (create/move)."),
    ] = None,
    title: Annotated[
        str | None,
        Field(description="Chat title for create/rename/branch."),
    ] = None,
    message_id: Annotated[
        str | None,
        Field(description="Source message ID for action='branch'."),
    ] = None,
    temporary: Annotated[
        bool,
        Field(description="For action='create': create an ephemeral/temporary chat."),
    ] = False,
    limit: Annotated[
        int | None,
        Field(description="For action='list' only: max chats to return."),
    ] = None,
    offset: Annotated[
        int,
        Field(description="For action='list' only: pagination offset."),
    ] = 0,
    tail: Annotated[
        int | None,
        Field(description="For action='read': last N messages (omit to read full chat)."),
    ] = None,
    head: Annotated[
        int | None,
        Field(description="For action='read': first N messages (omit to read full chat)."),
    ] = None,
    from_ordinal: Annotated[
        int | None,
        Field(
            description=(
                "For action='read' range: 0-based inclusive start ordinal (first message is 0). "
                "Omit to read the full chat."
            )
        ),
    ] = None,
    to_ordinal: Annotated[
        int | None,
        Field(
            description="For action='read' range: 0-based inclusive end ordinal. Omit to read the full chat."
        ),
    ] = None,
    roles: Annotated[
        list[str] | None,
        Field(
            description="For action='read': filter by roles (e.g. ['user','assistant']). Omit for all."
        ),
    ] = None,
    max_chars_per_message: Annotated[
        int | None,
        Field(
            description=(
                "For action='read' preview only: truncate each message text to N chars. "
                "Omit for full untruncated text."
            )
        ),
    ] = None,
    include_thinking: Annotated[
        bool,
        Field(description="For action='read': include model reasoning/thinking text."),
    ] = False,
    include_parts: Annotated[
        bool,
        Field(description="For action='read': include raw structured message parts."),
    ] = False,
    include_sources: Annotated[
        bool,
        Field(description="For action='read': include web citation links."),
    ] = False,
    include_source_snippets: Annotated[
        bool,
        Field(
            description="For action='read': include citation snippet text (requires include_sources=True)."
        ),
    ] = False,
    sync: Annotated[
        bool,
        Field(
            description="Refresh from remote provider before reading/listing (default uses local cache)."
        ),
    ] = False,
    export_format: Annotated[
        Literal["markdown", "json"],
        Field(description="For action='export': output format ('markdown' or 'json')."),
    ] = "markdown",
    destination: Annotated[
        str | None,
        Field(description="For action='export': optional output file path."),
    ] = None,
    fields: Annotated[
        list[str] | None,
        Field(description="Optional item keys to keep for token savings."),
    ] = None,
    ctx: Context[Any, Any] | None = None,
) -> dict[str, Any]:
    """List chats, read windowed message history (single or batch), or manage chat lifecycle."""
    app_ctx = get_app_context(ctx)
    rt = await get_runtime_settings(app_ctx, ctx)
    if (err := deny_if_capped(rt.policy, f"chats.{action}")) is not None:
        return err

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
                policy=rt.policy,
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

            async def _read_checked(cid: str) -> dict[str, Any]:
                err, _, _ = await check_chat_access(
                    backend, rt.policy, "chats.read", "read-only", cid
                )
                if err is not None:
                    return {"_policy_error": err["error"]}
                return await _read_single_chat(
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

            outcomes = await asyncio.gather(
                *(_read_checked(cid) for cid in clean_ids),
                return_exceptions=True,
            )
            results: list[dict[str, Any]] = []
            errors: list[dict[str, Any]] = []
            for cid, outcome in zip(clean_ids, outcomes, strict=True):
                if isinstance(outcome, Exception):
                    err = format_error(outcome)["error"]
                    err["chat_id"] = cid
                    errors.append(err)
                elif "_policy_error" in outcome:
                    err = dict(outcome["_policy_error"])
                    err["chat_id"] = cid
                    errors.append(err)
                else:
                    results.append(outcome)
            return prune_empty({"chats": results, "errors": errors or None})

        if action == "create":
            acc = await backend.accounts.resolve(account or rt.config.default_account)
            resolved_provider = acc.provider
            req_mode = "ephemeral" if temporary else "read-write"
            if (
                err := rt.policy.check(
                    "chats.create", req_mode, account=acc.key, project_id=project_id
                )
            ) is not None:
                return err
            created = await backend.chats.create(
                acc.key,
                title=title,
                project_id=project_id,
                temporary=temporary,
            )
            return {"chat": serialize_chat_summary(created, fields=fields)}

        if not chat_id:
            return error_payload("validation_error", f"chat_id is required for action='{action}'.")

        req_mode = "read-only" if action == "read" else "read-write"
        err, acc_key, _ = await check_chat_access(
            backend, rt.policy, f"chats.{action}", req_mode, chat_id
        )
        if err is not None:
            return err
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
            if (
                err := rt.policy.check(
                    "chats.move",
                    "read-write",
                    account=acc_key,
                    project_id=project_id,
                    chat_id=chat_id,
                )
            ) is not None:
                return err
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
