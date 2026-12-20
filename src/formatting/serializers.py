"""Standard, token-efficient JSON serializers with empty-field pruning and field projection."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from siopechat_backend import (
    AccountInfo,
    ArtifactRecord,
    ChatSummary,
    DownloadRecord,
    MessageRecord,
    ModelInfo,
    ProjectAttachmentRecord,
    ProjectRecord,
    ResearchRecord,
    SearchResult,
    SourceRecord,
    UserAttachmentRecord,
)


def prune_empty(value: Any) -> Any:
    """Recursively omit None, '', [], and {} from dicts while keeping False and 0."""
    if isinstance(value, dict):
        cleaned: dict[str, Any] = {}
        for k, v in value.items():
            pv = prune_empty(v)
            if pv is None or pv == "" or pv == [] or pv == {}:
                continue
            cleaned[k] = pv
        return cleaned
    if isinstance(value, (list, tuple)):
        return [prune_empty(item) for item in value]
    return value


def _field_names(fields: Sequence[str] | None) -> tuple[str, ...]:
    if not fields:
        return ()
    return tuple(name for field in fields if isinstance(field, str) and (name := field.strip()))


def _project_fields(item: dict[str, Any], names: tuple[str, ...]) -> dict[str, Any]:
    return prune_empty({key: item[key] for key in names if key in item} if names else item)


def project_fields(item: dict[str, Any], fields: Sequence[str] | None) -> dict[str, Any]:
    """Return only requested keys when `fields` is provided, then prune empties."""
    return _project_fields(item, _field_names(fields))


def serialize_artifact(art: ArtifactRecord) -> dict[str, Any]:
    """Serialize artifact metadata and links only (never raw inline content)."""
    return prune_empty(
        {
            "id": art.id,
            "name": art.name,
            "kind": art.kind,
            "title": art.title,
            "mime_type": art.mime_type,
            "size_bytes": art.size_bytes,
            "download_url": art.download_url,
            "local_path": art.local_path,
        }
    )


def serialize_source(src: SourceRecord, *, include_snippet: bool = False) -> dict[str, Any]:
    """Serialize grounding citation with optional snippet."""
    data: dict[str, Any] = {
        "title": src.title,
        "url": src.url,
    }
    if include_snippet and src.snippet:
        data["snippet"] = src.snippet
    return prune_empty(data)


def serialize_research(rec: ResearchRecord | None) -> dict[str, Any] | None:
    """Serialize Deep Research lifecycle summary without duplicating message text."""
    if rec is None:
        return None
    return prune_empty(
        {
            "status": rec.status,
            "session_id": rec.session_id,
            "plan_id": rec.plan_id,
            "plan_title": rec.plan_title,
            "plan_steps": list(rec.plan_steps) if rec.plan_steps else None,
            "countdown_seconds": rec.countdown_seconds,
            "conversation_id": rec.conversation_id,
            "message_id": rec.message_id,
        }
    )


def serialize_account(acc: AccountInfo, *, fields: Sequence[str] | None = None) -> dict[str, Any]:
    """Serialize AccountInfo safely without secrets."""
    return project_fields(
        {
            "key": acc.key,
            "provider": acc.provider,
            "label": acc.label,
            "enabled": acc.enabled,
            "authenticated": acc.authenticated,
            "requires_verification": acc.requires_verification,
            "session_state": acc.session_state,
            "reason": acc.reason,
            "capabilities": list(acc.capabilities),
            "default_model": acc.default_model,
            "default_effort": acc.default_effort,
            "auth_method": acc.auth_method,
            "auth_browser": acc.auth_browser,
            "auth_profile": acc.auth_profile,
        },
        fields,
    )


def serialize_model(model: ModelInfo, *, fields: Sequence[str] | None = None) -> dict[str, Any]:
    """Serialize compact ModelInfo catalog item."""
    data: dict[str, Any] = {
        "id": model.id,
        "title": model.title,
        "provider": model.provider,
        "default_effort": model.default_effort,
        "efforts": [e.id for e in model.efforts] if model.efforts else None,
    }
    if getattr(model, "work_mode", False):
        data["work_mode"] = True
    if getattr(model, "supports_temporary", True) is False:
        data["supports_temporary"] = False
    if getattr(model, "supports_project_only", True) is False:
        data["supports_project_only"] = False
    return project_fields(data, fields)


def serialize_chat_summary(
    chat: ChatSummary, *, fields: Sequence[str] | None = None
) -> dict[str, Any]:
    """Serialize lightweight ChatSummary index entry."""
    return project_fields(
        {
            "id": chat.id,
            "title": chat.title,
            "account_key": chat.account_key,
            "project_id": chat.project_id,
            "temporary": chat.temporary,
            "updated_at": chat.updated_at,
        },
        fields,
    )


def serialize_project_attachment(att: ProjectAttachmentRecord) -> dict[str, Any]:
    """Serialize a project knowledge attachment record."""
    return prune_empty(
        {
            "id": att.id,
            "name": att.name,
            "mime_type": att.mime_type,
            "size_bytes": att.size_bytes,
        }
    )


def serialize_project(
    project: ProjectRecord,
    *,
    include_instructions: bool = False,
    attachments: Sequence[ProjectAttachmentRecord] | None = None,
    fields: Sequence[str] | None = None,
) -> dict[str, Any]:
    """Serialize ProjectRecord, excluding instructions during bulk listing."""
    data: dict[str, Any] = {
        "id": project.id,
        "name": project.name,
        "account_key": project.account_key,
        "updated_at": project.updated_at,
    }
    memory_scope = getattr(project, "memory_scope", None)
    if memory_scope:
        data["memory_scope"] = memory_scope
    if include_instructions:
        data["instructions"] = project.instructions
    if attachments is not None:
        data["attachments"] = [serialize_project_attachment(a) for a in attachments]
    return project_fields(data, fields)


def truncate_text(text: str, max_chars: int | None) -> str:
    if max_chars is None or max_chars < 1 or len(text) <= max_chars:
        return text
    if max_chars <= 1:
        return text[:max_chars]
    return text[: max_chars - 1] + "…"


def serialize_message(
    msg: MessageRecord,
    *,
    include_thinking: bool = False,
    include_parts: bool = False,
    include_sources: bool = False,
    include_source_snippets: bool = False,
    max_chars: int | None = None,
    fields: Sequence[str] | None = None,
) -> dict[str, Any]:
    """Serialize a chat message with noisy blocks excluded by default."""
    names = _field_names(fields)
    requested = set(names) if names else None
    data: dict[str, Any] = {
        "id": msg.id,
        "ordinal": msg.ordinal,
        "role": msg.role,
    }
    if not requested or "text" in requested:
        data["text"] = truncate_text(msg.text, max_chars)
    data["model"] = msg.model
    data["effort"] = msg.effort
    if (
        (not requested or requested.intersection(("text_truncated", "text_chars")))
        and max_chars is not None
        and 0 < max_chars < len(msg.text)
    ):
        data["text_truncated"] = True
        data["text_chars"] = len(msg.text)
    if include_thinking and (
        not requested
        or requested.intersection(("thinking", "thinking_truncated", "thinking_chars"))
    ):
        thinking_chunks = [p.text for p in msg.parts if p.kind == "thinking" and p.text]
        if thinking_chunks:
            thinking_text = "\n\n".join(thinking_chunks)
            data["thinking"] = truncate_text(thinking_text, max_chars)
            if max_chars is not None and max_chars >= 1 and len(thinking_text) > max_chars:
                data["thinking_truncated"] = True
                data["thinking_chars"] = len(thinking_text)
    if include_parts and msg.parts and (not requested or "parts" in requested):
        data["parts"] = [
            prune_empty({"id": p.id, "kind": p.kind, "text": truncate_text(p.text, max_chars)})
            for p in msg.parts
        ]
    if msg.artifacts and (not requested or "artifacts" in requested):
        data["artifacts"] = [serialize_artifact(a) for a in msg.artifacts]
    if include_sources and msg.sources and (not requested or "sources" in requested):
        data["sources"] = [
            serialize_source(s, include_snippet=include_source_snippets) for s in msg.sources
        ]
    if msg.attachments and (not requested or "attachments" in requested):
        data["attachments"] = [serialize_user_attachment(u) for u in msg.attachments]
    if msg.research is not None and (not requested or "research" in requested):
        data["research"] = serialize_research(msg.research)
    return _project_fields(data, names)


def serialize_search_result(
    hit: SearchResult, *, fields: Sequence[str] | None = None
) -> dict[str, Any]:
    """Serialize SQLite search hit."""
    return project_fields(
        {
            "kind": hit.kind,
            "id": hit.id,
            "title": hit.title,
            "snippet": hit.snippet,
            "chat_id": hit.chat_id,
            "message_id": hit.message_id,
            "ordinal": hit.ordinal,
            "url": hit.url,
            "local_path": hit.local_path,
        },
        fields,
    )


def serialize_download(rec: DownloadRecord) -> dict[str, Any]:
    """Serialize local download registry record."""
    return prune_empty(
        {
            "id": rec.id,
            "account_key": rec.account_key,
            "chat_id": rec.chat_id,
            "title": rec.title,
            "name": rec.name,
            "path": rec.path,
            "mime_type": rec.mime_type,
            "size_bytes": rec.size_bytes,
            "state": rec.state,
            "error": rec.error,
        }
    )


def serialize_user_attachment(att: UserAttachmentRecord) -> dict[str, Any]:
    """Serialize user prompt attachment metadata."""
    return prune_empty(
        {
            "id": att.id,
            "name": att.name,
            "mime_type": att.mime_type,
            "size_bytes": att.size_bytes,
            "local_path": att.local_path,
        }
    )
