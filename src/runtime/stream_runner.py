"""Single-chat streaming execution, error reconstruction, and unsubmitted draft cleanup."""

from __future__ import annotations

import contextlib
from dataclasses import dataclass
from typing import Any, Literal

from mcp.server.mcpserver import Context
from siopechat_backend import (
    AccountAuthError,
    BackendError,
    DeepResearchTool,
    ImageGenerationTool,
    RateLimitedError,
    WebSearchTool,
)

from ..formatting.serializers import (
    prune_empty,
    serialize_artifact,
    serialize_research,
    serialize_source,
)
from .context import safe_progress
from .jobs import JobRecord

_TOOL_MAP: dict[str, Any] = {
    "web": WebSearchTool,
    "research": DeepResearchTool,
    "image": ImageGenerationTool,
}


@dataclass(frozen=True, slots=True)
class AskParams:
    """Validated parameters shared across foreground, background, and fan-out ask runs."""

    action: Literal["send", "edit", "retry"]
    prompt: str
    message_id: str | None
    project_id: str | None
    model: str | None
    effort: str | None
    tool: str | None
    attachments: list[str] | None
    temporary: bool
    include_thinking: bool
    include_sources: bool
    include_source_snippets: bool
    tool_timeout: float | None
    explicit_model: bool = False


def resolve_tool(tool: str | None) -> Any:
    """Resolve optional tool name ('web', 'research', 'image') to a backend tool descriptor."""
    tool_key = tool.strip().lower() if isinstance(tool, str) else ""
    if tool_key in ("", "none"):
        return None
    if tool_key in _TOOL_MAP:
        return _TOOL_MAP[tool_key]()
    raise ValueError(f"Unsupported tool: {tool}")


async def cleanup_unsubmitted_chat(
    backend: Any, *, created_new: bool, is_temporary: bool, chat_id: str, exc: Exception
) -> None:
    """Delete newly created persistent draft chats when submission failed before reaching provider."""
    if created_new and not is_temporary and getattr(exc, "message_submitted", None) is False:
        with contextlib.suppress(Exception):
            await backend.chats.delete(chat_id)


def _build_stream_error(update: Any, *, default_provider: str) -> BackendError:
    """Reconstruct a typed BackendError from a terminal v2 StreamUpdate and its metadata."""
    meta = update.metadata if isinstance(getattr(update, "metadata", None), dict) else {}
    msg = update.error or update.text or "Provider stream error"
    raw_code = meta.get("error_code")
    err_code = (
        raw_code
        if isinstance(raw_code, str) and raw_code
        else (update.kind if update.kind in ("rate_limited", "account_paused") else "stream_error")
    )
    detail = meta.get("detail")
    detail_code = detail if isinstance(detail, str) and detail else None
    raw_prov = meta.get("provider")
    provider = raw_prov if isinstance(raw_prov, str) and raw_prov else default_provider
    raw_retry = meta.get("retry_after")
    retry_after = (
        float(raw_retry)
        if isinstance(raw_retry, (int, float)) and not isinstance(raw_retry, bool)
        else None
    )
    raw_submitted = meta.get("message_submitted")
    message_submitted = raw_submitted if isinstance(raw_submitted, bool) else None

    if err_code == "chat_rate_limit" or (detail_code and "chat_rate_limit" in detail_code.lower()):
        return BackendError(
            msg,
            code="rate_limited",
            detail_code=detail_code or "chat_rate_limit",
            provider=provider,
            retry_after=retry_after,
            message_submitted=message_submitted,
        )
    if err_code == "rate_limited":
        return RateLimitedError(
            msg,
            code="rate_limited",
            detail_code=detail_code,
            provider=provider,
            retry_after=retry_after,
            message_submitted=message_submitted,
        )
    if err_code in ("auth_error", "account_paused"):
        return AccountAuthError(
            msg,
            code=err_code,
            detail_code=detail_code,
            provider=provider,
            message_submitted=message_submitted,
        )
    return BackendError(
        msg,
        code=err_code,
        detail_code=detail_code,
        provider=provider,
        retry_after=retry_after,
        message_submitted=message_submitted,
    )


def _open_stream(backend: Any, target_chat_id: str, params: AskParams) -> Any:
    if params.action == "edit":
        return backend.messages.edit(
            target_chat_id,
            params.message_id or "",
            params.prompt,
            model=params.model,
            effort=params.effort,
        )
    if params.action == "retry":
        return backend.messages.retry(
            target_chat_id,
            params.message_id or "",
            model=params.model,
            effort=params.effort,
        )
    return backend.messages.send(
        target_chat_id,
        params.prompt,
        model=params.model,
        effort=params.effort,
        attachments=params.attachments,
        tool=resolve_tool(params.tool),
        tool_timeout=params.tool_timeout,
    )


def _extract_thinking(
    final_msg: Any, thinking_parts: list[str], *, include_thinking: bool
) -> str | None:
    if not include_thinking:
        return None
    if final_msg is not None and final_msg.parts:
        chunks = [p.text for p in final_msg.parts if p.kind == "thinking" and p.text]
        return "\n\n".join(chunks) if chunks else None
    return "".join(thinking_parts) if thinking_parts else None


async def execute_stream(
    app_ctx: Any,
    *,
    acc_info: Any,
    target_chat_id: str,
    is_temporary: bool,
    params: AskParams,
    ctx: Context[Any, Any] | None,
    report: bool,
    job: JobRecord | None = None,
    initial_warnings: tuple[str, ...] = (),
) -> dict[str, Any]:
    """Stream send/edit/retry updates and return compact serialized MCP response payload."""
    stream_iter = _open_stream(app_ctx.backend, target_chat_id, params)

    final_msg = None
    text_parts: list[str] = []
    thinking_parts: list[str] = []
    sources: dict[str, Any] = {}
    artifacts: dict[str, Any] = {}
    research = None
    last_message_id: str | None = None
    warnings: list[str] = list(initial_warnings)
    tick = 0
    stream_error_update: Any = None
    terminal_warning_update: Any = None

    async for update in stream_iter:
        if job is not None and update.kind == "started":
            job.stream_started = True
        if update.message_id:
            last_message_id = update.message_id
        if update.kind == "error":
            # The backend can raise the original, typed exception on the next iteration.
            stream_error_update = update
            continue
        if update.kind == "text_delta" and update.delta:
            text_parts.append(update.delta)
        elif update.kind == "text_replace":
            text_parts = [update.text]
        elif update.kind == "thinking_delta" and update.delta and params.include_thinking:
            thinking_parts.append(update.delta)
        elif update.kind == "thinking_replace" and params.include_thinking:
            thinking_parts = [update.text]
        elif update.kind == "source" and update.source is not None and params.include_sources:
            sources[update.source.id or update.source.url] = update.source
        elif update.kind == "artifact" and update.artifact is not None:
            artifacts[update.artifact.id or update.artifact.name] = update.artifact
        elif update.kind in ("rate_limited", "account_paused"):
            if update.kind not in warnings:
                warnings.append(update.kind)
            if update.error:
                terminal_warning_update = update
        elif update.research is not None:
            research = update.research

        if update.message is not None:
            final_msg = update.message
        if report and ctx is not None:
            tick += 1
            if tick == 1 or tick % 12 == 0 or update.kind in ("completed", "verification_begin"):
                await safe_progress(ctx, float(tick), None, update.progress_message or update.kind)

    if stream_error_update is not None:
        raise _build_stream_error(stream_error_update, default_provider=acc_info.provider)
    if terminal_warning_update is not None and final_msg is None and not text_parts:
        raise _build_stream_error(terminal_warning_update, default_provider=acc_info.provider)

    msg = final_msg
    msg_sources = msg.sources if msg is not None and msg.sources else sources.values()
    msg_artifacts = msg.artifacts if msg is not None and msg.artifacts else artifacts.values()
    msg_research = msg.research if msg is not None and msg.research is not None else research

    return prune_empty(
        {
            "chat_id": target_chat_id,
            "message_id": msg.id if msg is not None else last_message_id,
            "account_key": acc_info.key,
            "provider": acc_info.provider,
            "model": (msg.model if msg is not None else None) or params.model,
            "effort": (msg.effort if msg is not None else None) or params.effort,
            "temporary": is_temporary or None,
            "text": msg.text if msg is not None else "".join(text_parts),
            "thinking": _extract_thinking(
                msg, thinking_parts, include_thinking=params.include_thinking
            ),
            "sources": (
                [
                    serialize_source(s, include_snippet=params.include_source_snippets)
                    for s in msg_sources
                ]
                if params.include_sources and msg_sources
                else None
            ),
            "artifacts": [serialize_artifact(a) for a in msg_artifacts] if msg_artifacts else None,
            "research": serialize_research(msg_research) if msg_research is not None else None,
            "warnings": warnings or None,
        }
    )
