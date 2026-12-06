"""MCP tool: siope_ask (single-target or parallel multi-provider prompting)."""

from __future__ import annotations

import asyncio
from typing import Any, Literal

from mcp.server.mcpserver import Context
from siopechat_backend import (
    BackendError,
    DeepResearchTool,
    ImageGenerationTool,
    WebSearchTool,
)

from ..errors import error_payload, format_error
from ..serializers import (
    prune_empty,
    serialize_artifact,
    serialize_research,
    serialize_source,
)
from ._common import get_app_context, read_only_error, safe_progress


async def _send_single(
    app_ctx: Any,
    *,
    prompt: str,
    chat_id: str | None,
    account: str | None,
    provider: str | None,
    project_id: str | None,
    model: str | None,
    effort: str | None,
    tool: str | None,
    attachments: list[str] | None,
    temporary: bool,
    include_thinking: bool,
    include_sources: bool,
    include_source_snippets: bool,
    tool_timeout: float | None,
    ctx: Context[Any, Any] | None,
    report: bool,
) -> dict[str, Any]:
    backend = app_ctx.backend
    if chat_id is not None:
        summary = await backend.chats.get_summary(chat_id)
        acc_info = await backend.accounts.get(summary.account_key)
        target_chat_id = summary.id
    else:
        acc_info = await backend.accounts.resolve(account, provider=provider)
        created = await backend.chats.create(
            acc_info.key,
            project_id=project_id,
            temporary=temporary,
        )
        target_chat_id = created.id

    final_msg = None
    final_text_parts: list[str] = []
    thinking_parts: list[str] = []
    sources: dict[str, Any] = {}
    artifacts: dict[str, Any] = {}
    research = None
    last_message_id: str | None = None
    warnings: list[str] = []
    tick = 0

    _TOOL_MAP: dict[str, Any] = {
        "web": WebSearchTool,
        "research": DeepResearchTool,
        "image": ImageGenerationTool,
    }
    tool_key = tool.strip().lower() if isinstance(tool, str) else ""
    if tool_key in ("", "none"):
        send_tool = None
    elif tool_key in _TOOL_MAP:
        send_tool = _TOOL_MAP[tool_key]()
    else:
        raise ValueError(f"Unsupported tool: {tool}")
    async for update in backend.messages.send(
        target_chat_id,
        prompt,
        model=model,
        effort=effort,
        attachments=attachments,
        tool=send_tool,
        tool_timeout=tool_timeout,
    ):
        if update.message_id:
            last_message_id = update.message_id
        if update.kind == "error":
            raise BackendError(update.text or "Provider stream error", code="stream_error")
        if update.kind == "text_delta" and update.delta:
            final_text_parts.append(update.delta)
        elif update.kind == "text_replace":
            final_text_parts = [update.text]
        elif update.kind == "thinking_delta" and update.delta and include_thinking:
            thinking_parts.append(update.delta)
        elif update.kind == "thinking_replace" and include_thinking:
            thinking_parts = [update.text]
        elif update.kind == "source" and update.source is not None:
            sources[update.source.id or update.source.url] = update.source
        elif update.kind == "artifact" and update.artifact is not None:
            artifacts[update.artifact.id or update.artifact.name] = update.artifact
        elif update.kind in ("rate_limited", "account_paused"):
            if update.kind not in warnings:
                warnings.append(update.kind)
        elif update.research is not None:
            research = update.research

        if update.message is not None:
            final_msg = update.message

        if report and ctx is not None:
            tick += 1
            if tick == 1 or tick % 12 == 0 or update.kind in ("completed", "verification_begin"):
                await safe_progress(ctx, float(tick), None, update.progress_message or update.kind)

    msg = final_msg
    text = msg.text if msg is not None else "".join(final_text_parts)
    thinking_text: str | None = None
    if include_thinking:
        if msg is not None and msg.parts:
            t_chunks = [p.text for p in msg.parts if p.kind == "thinking" and p.text]
            thinking_text = "\n\n".join(t_chunks) if t_chunks else None
        elif thinking_parts:
            thinking_text = "".join(thinking_parts)

    msg_sources = msg.sources if msg is not None and msg.sources else tuple(sources.values())
    msg_artifacts = (
        msg.artifacts if msg is not None and msg.artifacts else tuple(artifacts.values())
    )
    msg_research = msg.research if msg is not None and msg.research is not None else research

    payload: dict[str, Any] = {
        "chat_id": target_chat_id,
        "message_id": msg.id if msg is not None else last_message_id,
        "account_key": acc_info.key,
        "provider": acc_info.provider,
        "model": (msg.model if msg is not None else None) or model,
        "effort": (msg.effort if msg is not None else None) or effort,
        "temporary": temporary or None,
        "text": text,
    }
    if thinking_text:
        payload["thinking"] = thinking_text
    if include_sources and msg_sources:
        payload["sources"] = [
            serialize_source(s, include_snippet=include_source_snippets) for s in msg_sources
        ]
    if msg_artifacts:
        payload["artifacts"] = [serialize_artifact(a) for a in msg_artifacts]
    if msg_research is not None:
        payload["research"] = serialize_research(msg_research)
    if warnings:
        payload["warnings"] = warnings
    return prune_empty(payload)


async def siope_ask(
    prompt: str,
    chat_id: str | None = None,
    account: str | None = None,
    provider: str | None = None,
    accounts: list[str] | None = None,
    providers: list[str] | None = None,
    project_id: str | None = None,
    model: str | None = None,
    effort: str | None = None,
    tool: Literal["none", "web", "research", "image"] | None = None,
    attachments: list[str] | None = None,
    temporary: bool = False,
    include_thinking: bool = False,
    include_sources: bool = True,
    include_source_snippets: bool = False,
    tool_timeout: float | None = None,
    ctx: Context[Any, Any] | None = None,
) -> dict[str, Any]:
    """Send a prompt to one provider account or fan out across multiple providers in parallel."""
    app_ctx = get_app_context(ctx)
    if not prompt or not prompt.strip():
        return error_payload("validation_error", "prompt cannot be empty.")
    if app_ctx.read_only and not temporary:
        return read_only_error("siope_ask(persistent)")

    targets: list[tuple[str | None, str | None]] = []
    if accounts:
        targets.extend((a, None) for a in accounts if a and a.strip())
    if providers:
        targets.extend((None, p) for p in providers if p and p.strip())

    if targets:
        if chat_id is not None:
            return error_payload(
                "validation_error",
                "Cannot combine chat_id with multi-target accounts/providers.",
            )
        outcomes = await asyncio.gather(
            *(
                _send_single(
                    app_ctx,
                    prompt=prompt,
                    chat_id=None,
                    account=t_acc,
                    provider=t_prov,
                    project_id=project_id,
                    model=model,
                    effort=effort,
                    tool=tool,
                    attachments=attachments,
                    temporary=temporary,
                    include_thinking=include_thinking,
                    include_sources=include_sources,
                    include_source_snippets=include_source_snippets,
                    tool_timeout=tool_timeout,
                    ctx=ctx,
                    report=False,
                )
                for t_acc, t_prov in targets
            ),
            return_exceptions=True,
        )
        results: list[dict[str, Any]] = []
        errors: list[dict[str, Any]] = []
        for (t_acc, t_prov), outcome in zip(targets, outcomes, strict=True):
            if isinstance(outcome, Exception):
                err = format_error(outcome, provider=t_prov)["error"]
                err["target"] = t_acc or t_prov
                errors.append(err)
            else:
                results.append(outcome)
        return prune_empty({"results": results, "errors": errors or None})

    try:
        return await _send_single(
            app_ctx,
            prompt=prompt,
            chat_id=chat_id,
            account=account,
            provider=provider,
            project_id=project_id,
            model=model,
            effort=effort,
            tool=tool,
            attachments=attachments,
            temporary=temporary,
            include_thinking=include_thinking,
            include_sources=include_sources,
            include_source_snippets=include_source_snippets,
            tool_timeout=tool_timeout,
            ctx=ctx,
            report=True,
        )
    except Exception as exc:
        return format_error(exc, provider=provider)
