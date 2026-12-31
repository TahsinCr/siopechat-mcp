"""MCP tool: siope_files (metadata-only artifact links, downloads, and bounded previews)."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from mcp.server.mcpserver import Context
from pydantic import Field

from ..config import EffectivePolicy
from ..formatting.errors import error_payload, format_error
from ..formatting.serializers import (
    prune_empty,
    serialize_artifact,
    serialize_download,
    serialize_user_attachment,
    truncate_text,
)
from ..runtime.context import (
    check_chat_access,
    deny_if_capped,
    filter_downloads,
    get_app_context,
    get_runtime_settings,
    optional_stripped,
    validate_positive_int,
)


def _find_artifact(msgs: Any, *, artifact_id: str | None, message_id: str | None) -> Any | None:
    for msg in reversed(msgs):
        if message_id and msg.id != message_id:
            continue
        for art in msg.artifacts:
            if artifact_id in (art.id, art.name):
                return art
    return None


async def _resolve_chat_artifact(
    backend: Any, chat_id: str, artifact_id: str, message_id: str | None
) -> Any | None:
    return _find_artifact(
        await backend.chats.get_all_messages(chat_id),
        artifact_id=artifact_id,
        message_id=message_id,
    )


async def _handle_list_downloads(
    backend: Any,
    policy: EffectivePolicy,
    *,
    account: str | None,
    chat_id: str | None,
    limit: int | None,
) -> tuple[dict[str, Any], str | None]:
    account_key: str | None = None
    resolved_provider: str | None = None
    if account:
        acc = await backend.accounts.resolve(account)
        account_key = acc.key
        resolved_provider = acc.provider
        if (
            err := policy.check("files.list_downloads", "read-only", account=account_key)
        ) is not None:
            return err, resolved_provider
    if chat_id:
        err, _, _ = await check_chat_access(
            backend, policy, "files.list_downloads", "read-only", chat_id
        )
        if err is not None:
            return err, resolved_provider
    recs = await backend.downloads.list(
        account_key=account_key,
        chat_id=chat_id,
        limit=limit if limit is not None else 100,
    )
    visible = await filter_downloads(backend, policy, recs)
    return {"downloads": [serialize_download(r) for r in visible]}, resolved_provider


async def _handle_remove_download(
    backend: Any,
    policy: EffectivePolicy,
    *,
    download_id: str | None,
    delete_file: bool,
) -> dict[str, Any]:
    clean_dl_id = optional_stripped(download_id)
    if not clean_dl_id:
        return error_payload(
            "validation_error", "download_id is required for action='remove_download'."
        )
    if (err := policy.check("files.remove_download", "read-write")) is not None:
        return err

    target_rec = None
    seen_ids: set[str] = set()
    fetch_limit = 500
    while True:
        recs = await backend.downloads.list(limit=fetch_limit)
        target_rec = next((r for r in recs if r.id == clean_dl_id), None)
        if target_rec is not None or len(recs) < fetch_limit:
            break
        cur_ids = {r.id for r in recs}
        if cur_ids.issubset(seen_ids):
            break
        seen_ids.update(cur_ids)
        fetch_limit += 500

    if target_rec is not None:
        rec_acc = getattr(target_rec, "account_key", None)
        rec_cid = getattr(target_rec, "chat_id", None)
        if rec_cid:
            err, _, _ = await check_chat_access(
                backend, policy, "files.remove_download", "read-write", rec_cid
            )
            if err is not None:
                return err
        elif (
            rec_acc
            and (err := policy.check("files.remove_download", "read-write", account=rec_acc))
            is not None
        ):
            return err
    else:
        local = policy.local_layer
        has_scoped_rules = bool(
            policy.global_layer.accounts
            or policy.global_layer.projects
            or policy.global_layer.chats
            or (local and (local.accounts or local.projects or local.chats))
        )
        if has_scoped_rules:
            return error_payload("not_found", f"Unknown download: {clean_dl_id}")

    removed = await backend.downloads.remove(clean_dl_id, delete_file=delete_file)
    return {"deleted": bool(removed), "download_id": clean_dl_id}


async def _handle_read_preview(
    backend: Any,
    policy: EffectivePolicy,
    *,
    path: str | None,
    chat_id: str | None,
    message_id: str | None,
    artifact_id: str | None,
    max_bytes: int,
    max_lines: int | None,
    max_chars: int | None,
) -> dict[str, Any]:
    if path is not None:
        if not path.strip() or any(v is not None for v in (chat_id, message_id, artifact_id)):
            return error_payload(
                "validation_error", "Use path or chat_id and artifact_id for read_preview."
            )
        if (err := policy.check("files.read_preview", "read-only")) is not None:
            return err
        target: Any = path
    else:
        if not chat_id or not artifact_id:
            return error_payload(
                "validation_error",
                "Provide path or (chat_id + artifact_id) for read_preview.",
            )
        err, _, _ = await check_chat_access(
            backend, policy, "files.read_preview", "read-only", chat_id
        )
        if err is not None:
            return err
        art_obj = await _resolve_chat_artifact(backend, chat_id, artifact_id, message_id)
        if art_obj is None:
            return error_payload("artifact_not_found", f"Unknown artifact: {artifact_id}")
        target = art_obj.local_path
        if not target:
            dl_rec = await backend.downloads.download_artifact(chat_id, art_obj.id)
            target = dl_rec.path

    preview = await backend.downloads.read_preview(target, max_bytes=max_bytes)
    text = preview.text
    truncated = preview.truncated
    if not preview.is_binary and max_lines is not None:
        lines = text.splitlines()
        if len(lines) > max_lines:
            text = "\n".join(lines[:max_lines])
            truncated = True
    if not preview.is_binary and max_chars is not None and len(text) > max_chars:
        text = truncate_text(text, max_chars)
        truncated = True
    return prune_empty(
        {
            "name": preview.name,
            "path": preview.path,
            "mime_type": preview.mime_type,
            "language": preview.language,
            "is_binary": preview.is_binary,
            "truncated": truncated,
            "size_bytes": preview.size_bytes,
            "text": text if not preview.is_binary else None,
        }
    )


async def _handle_chat_file_action(
    backend: Any,
    action: str,
    chat_id: str,
    *,
    message_id: str | None,
    artifact_id: str | None,
    attachment_name: str | None,
    filename: str | None,
) -> dict[str, Any]:
    if action == "list_artifacts":
        msgs = await backend.chats.get_all_messages(chat_id)
        items: list[dict[str, Any]] = []
        for msg in msgs:
            if message_id and msg.id != message_id:
                continue
            for art in msg.artifacts:
                entry = serialize_artifact(art)
                entry["message_id"] = msg.id
                entry["ordinal"] = msg.ordinal
                items.append(entry)
        return {"chat_id": chat_id, "artifacts": items}

    if action == "download_artifact":
        if not artifact_id:
            return error_payload(
                "validation_error", "artifact_id (or name) is required for download_artifact."
            )
        art = await _resolve_chat_artifact(backend, chat_id, artifact_id, message_id)
        if art is None:
            return error_payload("artifact_not_found", f"Unknown artifact: {artifact_id}")
        rec = await backend.downloads.download_artifact(chat_id, art.id, filename=filename)
        return {"download": serialize_download(rec)}

    if action == "chat_attachments":
        atts = await backend.downloads.list_chat_attachments(chat_id)
        return {"chat_id": chat_id, "attachments": [serialize_user_attachment(a) for a in atts]}

    if action == "download_attachment":
        if not attachment_name:
            return error_payload(
                "validation_error", "attachment_name is required for download_attachment."
            )
        rec = await backend.downloads.download_user_attachment(
            chat_id, attachment_name, filename=filename
        )
        return {"download": serialize_download(rec)}

    return error_payload("validation_error", f"Unsupported action: {action}")


async def siope_files(
    action: Annotated[
        Literal[
            "list_artifacts",
            "download_artifact",
            "read_preview",
            "list_downloads",
            "remove_download",
            "chat_attachments",
            "download_attachment",
        ],
        Field(
            description=(
                "'list_artifacts', 'download_artifact', 'read_preview', 'list_downloads', "
                "'remove_download', 'chat_attachments', or 'download_attachment'."
            )
        ),
    ] = "list_artifacts",
    chat_id: Annotated[
        str | None,
        Field(description="Chat ID for artifact/attachment actions."),
    ] = None,
    message_id: Annotated[
        str | None,
        Field(description="Optional message ID to narrow artifact lookup."),
    ] = None,
    artifact_id: Annotated[
        str | None,
        Field(description="Artifact ID for download_artifact or read_preview."),
    ] = None,
    attachment_name: Annotated[
        str | None,
        Field(description="Attachment filename for download_attachment."),
    ] = None,
    path: Annotated[
        str | None,
        Field(description="Local file path for read_preview."),
    ] = None,
    filename: Annotated[
        str | None,
        Field(description="Optional output filename when downloading."),
    ] = None,
    download_id: Annotated[
        str | None,
        Field(description="Download record ID for action='remove_download'."),
    ] = None,
    delete_file: Annotated[
        bool,
        Field(description="For action='remove_download': also delete the local file on disk."),
    ] = True,
    account: Annotated[
        str | None,
        Field(description="Account filter for list_downloads."),
    ] = None,
    limit: Annotated[
        int | None,
        Field(description="Max items for list_downloads."),
    ] = None,
    max_bytes: Annotated[
        int,
        Field(description="Max bytes to read for read_preview (default 65536)."),
    ] = 65536,
    max_lines: Annotated[
        int | None,
        Field(description="Optional max lines for read_preview."),
    ] = None,
    max_chars: Annotated[
        int | None,
        Field(description="Optional max chars for read_preview."),
    ] = None,
    ctx: Context[Any, Any] | None = None,
) -> dict[str, Any]:
    """List artifact links/metadata, download files, or read bounded text/code previews."""
    app_ctx = get_app_context(ctx)
    rt = await get_runtime_settings(app_ctx, ctx)
    if (err := deny_if_capped(rt.policy, f"files.{action}")) is not None:
        return err

    for arg_val, arg_name in (
        (limit, "limit"),
        (max_bytes, "max_bytes"),
        (max_lines, "max_lines"),
        (max_chars, "max_chars"),
    ):
        if (err_obj := validate_positive_int(arg_val, arg_name)) is not None:
            return err_obj

    backend = app_ctx.backend
    resolved_provider: str | None = None
    try:
        if action == "list_downloads":
            out, resolved_provider = await _handle_list_downloads(
                backend, rt.policy, account=account, chat_id=chat_id, limit=limit
            )
            return out
        if action == "remove_download":
            return await _handle_remove_download(
                backend, rt.policy, download_id=download_id, delete_file=delete_file
            )
        if action == "read_preview":
            return await _handle_read_preview(
                backend,
                rt.policy,
                path=path,
                chat_id=chat_id,
                message_id=message_id,
                artifact_id=artifact_id,
                max_bytes=max_bytes,
                max_lines=max_lines,
                max_chars=max_chars,
            )

        if not chat_id:
            return error_payload("validation_error", f"chat_id is required for action='{action}'.")
        req_mode = "read-only" if action in ("list_artifacts", "chat_attachments") else "read-write"
        err, _, _ = await check_chat_access(
            backend, rt.policy, f"files.{action}", req_mode, chat_id
        )
        if err is not None:
            return err
        return await _handle_chat_file_action(
            backend,
            action,
            chat_id,
            message_id=message_id,
            artifact_id=artifact_id,
            attachment_name=attachment_name,
            filename=filename,
        )
    except Exception as exc:
        return format_error(exc, provider=resolved_provider)
