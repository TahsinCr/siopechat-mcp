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
    gather_account_results,
    get_app_context,
    get_runtime_settings,
    optional_stripped,
)


async def _read_single_chat(
    backend: Any,
    chat_id: str,
    *,
    policy: EffectivePolicy,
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
    summary = await backend.chats.get_summary(chat_id)
    if (
        err := policy.check(
            "chats.read",
            "read-only",
            account=summary.account_key,
            project_id=summary.project_id,
            chat_id=chat_id,
        )
    ) is not None:
        return err

    if sync:
        await backend.chats.sync_chat(chat_id)
        summary = await backend.chats.get_summary(chat_id)
        if (
            err := policy.check(
                "chats.read",
                "read-only",
                account=summary.account_key,
                project_id=summary.project_id,
                chat_id=chat_id,
            )
        ) is not None:
            return err

    is_filtered = from_ordinal is not None or to_ordinal is not None or bool(roles)
    is_full_read = tail is None and head is None and not is_filtered
    if is_full_read:
        msgs = list(await backend.chats.get_all_messages(chat_id))
        matched_total = len(msgs)
        has_older = False
        has_newer = False
        chat_total = matched_total
    else:
        win = await backend.chats.get_messages(
            chat_id,
            tail=tail,
            head=head,
            from_ordinal=from_ordinal,
            to_ordinal=to_ordinal,
            roles=roles,
        )
        msgs = list(win.messages)
        matched_total = len(msgs)
        needs_tail = is_filtered or head is not None
        all_tail = await backend.chats.get_messages(chat_id, tail=1) if needs_tail else win
        has_older = bool(win.has_older) or (is_filtered and bool(msgs) and (msgs[0].ordinal > 0))
        has_newer = bool(
            needs_tail
            and msgs
            and all_tail.newest_ordinal is not None
            and msgs[-1].ordinal < all_tail.newest_ordinal
        )
        if not needs_tail and not win.has_older:
            chat_total = matched_total
        else:
            chat_total = (
                (all_tail.newest_ordinal + 1)
                if all_tail.newest_ordinal is not None
                else matched_total
            )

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
        if sync:
            await backend.chats.sync_account(acc.key)
        page = await backend.chats.list(acc.key, project_id=project_id, offset=offset, limit=limit)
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
    if sync:
        await asyncio.gather(
            *(backend.chats.sync_account(a.key) for a in targets),
            return_exceptions=True,
        )

    async def _fetch_all_for_account(account_key: str) -> list[Any]:
        items: list[Any] = []
        page_offset = 0
        page_size = 500
        while True:
            page = await backend.chats.list(
                account_key, project_id=project_id, offset=page_offset, limit=page_size
            )
            batch = list(page.items)
            items.extend(batch)
            if not page.has_more or not batch:
                break
            page_offset += len(batch)
        return items

    successes, errors = await gather_account_results(
        targets, lambda a: _fetch_all_for_account(a.key)
    )
    combined = [
        c
        for _, page_items in successes
        for c in page_items
        if policy.allows("read-only", account=c.account_key, project_id=c.project_id, chat_id=c.id)
    ]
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


async def _handle_read_chats(
    backend: Any,
    policy: EffectivePolicy,
    *,
    chat_id: str | None,
    chat_ids: list[str] | None,
    read_kwargs: dict[str, Any],
) -> dict[str, Any]:
    clean_ids = (
        list(dict.fromkeys(cid.strip() for cid in chat_ids if cid.strip()))
        if chat_ids is not None
        else ([chat_id] if chat_id else [])
    )
    if not clean_ids:
        return error_payload("validation_error", "Provide chat_id or a non-empty chat_ids.")
    if chat_ids is None:
        return await _read_single_chat(backend, clean_ids[0], policy=policy, **read_kwargs)

    outcomes = await asyncio.gather(
        *(_read_single_chat(backend, cid, policy=policy, **read_kwargs) for cid in clean_ids),
        return_exceptions=True,
    )
    results: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    for cid, outcome in zip(clean_ids, outcomes, strict=True):
        if isinstance(outcome, asyncio.CancelledError):
            raise outcome
        if isinstance(outcome, Exception):
            err = format_error(outcome)["error"]
            err["chat_id"] = cid
            errors.append(err)
        elif "error" in outcome:
            err = dict(outcome["error"])
            err["chat_id"] = cid
            errors.append(err)
        else:
            results.append(outcome)
    return prune_empty({"chats": results, "errors": errors or None})


async def _handle_chat_mutation(
    backend: Any,
    policy: EffectivePolicy,
    action: str,
    chat_id: str,
    acc_key: str | None,
    *,
    title: str | None,
    message_id: str | None,
    project_id: str | None,
    export_format: Literal["markdown", "json"],
    destination: str | None,
    fields: list[str] | None,
) -> dict[str, Any]:
    if action == "rename":
        if not optional_stripped(title):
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
        cleaned_pid = optional_stripped(project_id)
        target_pid = None if cleaned_pid is None or cleaned_pid.lower() == "none" else cleaned_pid
        if (
            err := policy.check(
                "chats.move", "read-write", account=acc_key, project_id=target_pid, chat_id=chat_id
            )
        ) is not None:
            return err
        moved = await backend.chats.move_to_project(chat_id, target_pid)
        return {"chat": serialize_chat_summary(moved, fields=fields)}
    if action == "export":
        out_path = await backend.downloads.export_chat(
            chat_id, format=export_format, output_name=destination
        )
        return {"chat_id": chat_id, "format": export_format, "path": str(out_path)}
    return error_payload("validation_error", f"Unsupported action: {action}")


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
        Field(
            description=(
                "Filter by project (list), target project (create/move), or omit/'none' "
                "on action='move' to unassign the chat from its project."
            )
        ),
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
        Field(description=("For read: inclusive starting message ordinal.")),
    ] = None,
    to_ordinal: Annotated[
        int | None,
        Field(description="For read: inclusive ending message ordinal."),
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

        if action == "read":
            return await _handle_read_chats(
                backend,
                rt.policy,
                chat_id=chat_id,
                chat_ids=chat_ids,
                read_kwargs={
                    "tail": tail,
                    "head": head,
                    "from_ordinal": from_ordinal,
                    "to_ordinal": to_ordinal,
                    "roles": roles,
                    "max_chars_per_message": max_chars_per_message,
                    "include_thinking": include_thinking,
                    "include_parts": include_parts,
                    "include_sources": include_sources,
                    "include_source_snippets": include_source_snippets,
                    "sync": sync,
                    "fields": fields,
                },
            )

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
                acc.key, title=title, project_id=project_id, temporary=temporary
            )
            return {"chat": serialize_chat_summary(created, fields=fields)}

        if not chat_id:
            return error_payload("validation_error", f"chat_id is required for action='{action}'.")
        err, acc_key, _ = await check_chat_access(
            backend, rt.policy, f"chats.{action}", "read-write", chat_id
        )
        if err is not None:
            return err
        return await _handle_chat_mutation(
            backend,
            rt.policy,
            action,
            chat_id,
            acc_key,
            title=title,
            message_id=message_id,
            project_id=project_id,
            export_format=export_format,
            destination=destination,
            fields=fields,
        )
    except Exception as exc:
        return format_error(exc, provider=resolved_provider)
