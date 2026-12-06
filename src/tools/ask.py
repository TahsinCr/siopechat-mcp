"""MCP tool: siope_ask (foreground, parallel, and background prompting with edit/retry/cancel)."""

from __future__ import annotations

import asyncio
import contextlib
from typing import Any, Literal

from mcp.server.mcpserver import Context
from siopechat_backend import (
    BackendError,
    DeepResearchTool,
    ImageGenerationTool,
    WebSearchTool,
)

from ..errors import error_payload, format_error
from ..jobs import JobRecord
from ..serializers import (
    prune_empty,
    serialize_artifact,
    serialize_research,
    serialize_source,
)
from ._common import (
    get_app_context,
    read_only_error,
    safe_progress,
    validate_positive_float,
)

_TOOL_MAP: dict[str, Any] = {
    "web": WebSearchTool,
    "research": DeepResearchTool,
    "image": ImageGenerationTool,
}


def _resolve_tool(tool: str | None) -> Any:
    tool_key = tool.strip().lower() if isinstance(tool, str) else ""
    if tool_key in ("", "none"):
        return None
    if tool_key in _TOOL_MAP:
        return _TOOL_MAP[tool_key]()
    raise ValueError(f"Unsupported tool: {tool}")


async def _resolve_target_chat(
    backend: Any,
    *,
    chat_id: str | None,
    account: str | None,
    provider: str | None,
    project_id: str | None,
    temporary: bool,
) -> tuple[Any, str, bool]:
    if chat_id is not None:
        summary = await backend.chats.get_summary(chat_id)
        acc_info = await backend.accounts.get(summary.account_key)
        return acc_info, summary.id, summary.temporary
    acc_info = await backend.accounts.resolve(account, provider=provider)
    created = await backend.chats.create(
        acc_info.key,
        project_id=project_id,
        temporary=temporary,
    )
    return acc_info, created.id, temporary


async def _execute_stream(
    app_ctx: Any,
    *,
    action: Literal["send", "edit", "retry"],
    acc_info: Any,
    target_chat_id: str,
    is_temporary: bool,
    prompt: str,
    message_id: str | None,
    model: str | None,
    effort: str | None,
    tool: str | None,
    attachments: list[str] | None,
    include_thinking: bool,
    include_sources: bool,
    include_source_snippets: bool,
    tool_timeout: float | None,
    ctx: Context[Any, Any] | None,
    report: bool,
) -> dict[str, Any]:
    backend = app_ctx.backend
    send_tool = _resolve_tool(tool) if action == "send" else None

    if action == "edit":
        stream_iter = backend.messages.edit(
            target_chat_id,
            message_id or "",
            prompt,
            model=model,
            effort=effort,
        )
    elif action == "retry":
        stream_iter = backend.messages.retry(
            target_chat_id,
            message_id or "",
            model=model,
            effort=effort,
        )
    else:
        stream_iter = backend.messages.send(
            target_chat_id,
            prompt,
            model=model,
            effort=effort,
            attachments=attachments,
            tool=send_tool,
            tool_timeout=tool_timeout,
        )

    final_msg = None
    final_text_parts: list[str] = []
    thinking_parts: list[str] = []
    sources: dict[str, Any] = {}
    artifacts: dict[str, Any] = {}
    research = None
    last_message_id: str | None = None
    warnings: list[str] = []
    tick = 0

    async for update in stream_iter:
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
        "temporary": is_temporary or None,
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


def _submit_job(
    app_ctx: Any,
    *,
    action: Literal["send", "edit", "retry"],
    acc_info: Any,
    target_chat_id: str,
    is_temporary: bool,
    prompt: str,
    message_id: str | None,
    model: str | None,
    effort: str | None,
    tool: str | None,
    attachments: list[str] | None,
    include_thinking: bool,
    include_sources: bool,
    include_source_snippets: bool,
    tool_timeout: float | None,
) -> JobRecord:
    async def _run(_record: JobRecord) -> dict[str, Any]:
        return await _execute_stream(
            app_ctx,
            action=action,
            acc_info=acc_info,
            target_chat_id=target_chat_id,
            is_temporary=is_temporary,
            prompt=prompt,
            message_id=message_id,
            model=model,
            effort=effort,
            tool=tool,
            attachments=attachments,
            include_thinking=include_thinking,
            include_sources=include_sources,
            include_source_snippets=include_source_snippets,
            tool_timeout=tool_timeout,
            ctx=None,
            report=False,
        )

    return app_ctx.jobs.submit(
        account_key=acc_info.key,
        provider=acc_info.provider,
        chat_id=target_chat_id,
        coro_factory=_run,
    )


async def _cleanup_unsubmitted_chat(
    backend: Any,
    *,
    created_new: bool,
    is_temporary: bool,
    chat_id: str,
    exc: Exception,
) -> None:
    if not created_new or is_temporary:
        return
    submitted = getattr(exc, "message_submitted", None)
    if submitted is False or isinstance(exc, (BackendError, ValueError)):
        with contextlib.suppress(Exception):
            await backend.chats.delete(chat_id)


async def siope_ask(
    prompt: str = "",
    action: Literal["send", "edit", "retry", "cancel", "status", "collect"] = "send",
    chat_id: str | None = None,
    message_id: str | None = None,
    job_id: str | None = None,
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
    background: bool = False,
    wait_seconds: float | None = None,
    include_thinking: bool = False,
    include_sources: bool = True,
    include_source_snippets: bool = False,
    tool_timeout: float | None = None,
    ctx: Context[Any, Any] | None = None,
) -> dict[str, Any]:
    """Prompt WebAI providers (foreground, parallel, or background), edit/retry/cancel, or collect jobs."""
    app_ctx = get_app_context(ctx)
    backend = app_ctx.backend

    for arg_val, arg_name in (
        (wait_seconds, "wait_seconds"),
        (tool_timeout, "tool_timeout"),
    ):
        if (err_obj := validate_positive_float(arg_val, arg_name)) is not None:
            return err_obj

    if action == "status":
        return app_ctx.jobs.status(job_id)

    if action == "collect":
        if not job_id:
            return error_payload("validation_error", "job_id is required for action='collect'.")
        return await app_ctx.jobs.collect(job_id, wait_seconds=wait_seconds)

    if action == "cancel":
        if app_ctx.read_only:
            return read_only_error("siope_ask(cancel)")
        if job_id:
            return await app_ctx.jobs.cancel(job_id, backend=backend)
        if chat_id:
            cancelled = await backend.messages.cancel(chat_id)
            return {"chat_id": chat_id, "cancelled": cancelled}
        return error_payload(
            "validation_error", "job_id or chat_id is required for action='cancel'."
        )

    if action in ("edit", "retry"):
        if app_ctx.read_only:
            return read_only_error(f"siope_ask({action})")
        if not chat_id or not message_id:
            return error_payload(
                "validation_error",
                f"Both chat_id and message_id are required for action='{action}'.",
            )
        if action == "edit" and (not prompt or not prompt.strip()):
            return error_payload("validation_error", "prompt cannot be empty for action='edit'.")
    else:
        if not prompt or not prompt.strip():
            return error_payload("validation_error", "prompt cannot be empty.")
        if app_ctx.read_only and not temporary:
            return read_only_error("siope_ask(persistent)")

    if action == "send":
        try:
            _resolve_tool(tool)
        except ValueError as exc:
            return format_error(exc, provider=provider)

    targets: list[tuple[str | None, str | None]] = []
    if accounts:
        targets.extend((a, None) for a in accounts if a and a.strip())
    if providers:
        targets.extend((None, p) for p in providers if p and p.strip())

    if targets:
        if action != "send":
            return error_payload(
                "validation_error", "Multi-target accounts/providers only supports action='send'."
            )
        if chat_id is not None:
            return error_payload(
                "validation_error",
                "Cannot combine chat_id with multi-target accounts/providers.",
            )

        if background or wait_seconds is not None:
            jobs_out: list[dict[str, Any]] = []
            errors_out: list[dict[str, Any]] = []
            created_records: list[JobRecord] = []
            resolved_targets = await asyncio.gather(
                *(
                    _resolve_target_chat(
                        backend,
                        chat_id=None,
                        account=t_acc,
                        provider=t_prov,
                        project_id=project_id,
                        temporary=temporary,
                    )
                    for t_acc, t_prov in targets
                ),
                return_exceptions=True,
            )
            for (t_acc, t_prov), resolved in zip(targets, resolved_targets, strict=True):
                if isinstance(resolved, Exception):
                    err = format_error(resolved, provider=t_prov)["error"]
                    err["target"] = t_acc or t_prov
                    errors_out.append(err)
                    continue
                acc_info, target_chat_id, is_temp = resolved
                rec = _submit_job(
                    app_ctx,
                    action="send",
                    acc_info=acc_info,
                    target_chat_id=target_chat_id,
                    is_temporary=is_temp,
                    prompt=prompt,
                    message_id=None,
                    model=model,
                    effort=effort,
                    tool=tool,
                    attachments=attachments,
                    include_thinking=include_thinking,
                    include_sources=include_sources,
                    include_source_snippets=include_source_snippets,
                    tool_timeout=tool_timeout,
                )
                created_records.append(rec)
                jobs_out.append(app_ctx.jobs.summarize(rec))
            if background:
                return prune_empty(
                    {
                        "jobs": jobs_out,
                        "errors": errors_out or None,
                        "hint": "Call siope_ask(action='status') or siope_ask(action='collect', job_id=...) later.",
                    }
                )
            collected_list = await asyncio.gather(
                *(
                    app_ctx.jobs.collect(rec.job_id, wait_seconds=wait_seconds)
                    for rec in created_records
                )
            )
            results_wait: list[dict[str, Any]] = []
            pending_wait: list[dict[str, Any]] = []
            for rec, item in zip(created_records, collected_list, strict=True):
                st = item.get("status")
                if st == "completed":
                    item.pop("job_id", None)
                    item.pop("status", None)
                    results_wait.append(item)
                elif st == "failed" and isinstance(item.get("error"), dict):
                    err = dict(item["error"])
                    err["target"] = rec.account_key
                    errors_out.append(err)
                else:
                    item["timed_out"] = True
                    pending_wait.append(item)
            hint = (
                "Some targets exceeded wait_seconds and continue in background. "
                "Call siope_ask(action='collect', job_id=...) later."
                if pending_wait
                else None
            )
            return prune_empty(
                {
                    "results": results_wait,
                    "pending_jobs": pending_wait or None,
                    "errors": errors_out or None,
                    "hint": hint,
                }
            )

        async def _run_multi_target(t_acc: str | None, t_prov: str | None) -> dict[str, Any]:
            acc_info, target_chat_id, is_temp = await _resolve_target_chat(
                backend,
                chat_id=None,
                account=t_acc,
                provider=t_prov,
                project_id=project_id,
                temporary=temporary,
            )
            async with app_ctx.jobs.account_slot(acc_info.key):
                return await _execute_stream(
                    app_ctx,
                    action="send",
                    acc_info=acc_info,
                    target_chat_id=target_chat_id,
                    is_temporary=is_temp,
                    prompt=prompt,
                    message_id=None,
                    model=model,
                    effort=effort,
                    tool=tool,
                    attachments=attachments,
                    include_thinking=include_thinking,
                    include_sources=include_sources,
                    include_source_snippets=include_source_snippets,
                    tool_timeout=tool_timeout,
                    ctx=ctx,
                    report=False,
                )

        outcomes = await asyncio.gather(
            *(_run_multi_target(t_acc, t_prov) for t_acc, t_prov in targets),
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

    resolved_provider = provider
    created_new = chat_id is None
    created_chat_id: str | None = None
    created_is_temp = temporary
    try:
        acc_info, target_chat_id, is_temp = await _resolve_target_chat(
            backend,
            chat_id=chat_id,
            account=account,
            provider=provider,
            project_id=project_id,
            temporary=temporary,
        )
        resolved_provider = acc_info.provider
        created_chat_id = target_chat_id
        created_is_temp = is_temp

        if background or wait_seconds is not None:
            rec = _submit_job(
                app_ctx,
                action=action,
                acc_info=acc_info,
                target_chat_id=target_chat_id,
                is_temporary=is_temp,
                prompt=prompt,
                message_id=message_id,
                model=model,
                effort=effort,
                tool=tool,
                attachments=attachments,
                include_thinking=include_thinking,
                include_sources=include_sources,
                include_source_snippets=include_source_snippets,
                tool_timeout=tool_timeout,
            )
            if background:
                summary_payload = app_ctx.jobs.summarize(rec)
                summary_payload["hint"] = (
                    f"Call siope_ask(action='collect', job_id='{rec.job_id}') later to fetch the response."
                )
                return summary_payload
            collected = await app_ctx.jobs.collect(rec.job_id, wait_seconds=wait_seconds)
            if collected.get("status") == "completed":
                collected.pop("job_id", None)
                collected.pop("status", None)
                return collected
            if collected.get("status") == "failed" and isinstance(collected.get("error"), dict):
                return {"error": collected["error"]}
            collected["timed_out"] = True
            collected["hint"] = (
                f"Response exceeded wait_seconds and continues in background. "
                f"Call siope_ask(action='collect', job_id='{rec.job_id}') later."
            )
            return collected

        async with app_ctx.jobs.account_slot(acc_info.key):
            return await _execute_stream(
                app_ctx,
                action=action,
                acc_info=acc_info,
                target_chat_id=target_chat_id,
                is_temporary=is_temp,
                prompt=prompt,
                message_id=message_id,
                model=model,
                effort=effort,
                tool=tool,
                attachments=attachments,
                include_thinking=include_thinking,
                include_sources=include_sources,
                include_source_snippets=include_source_snippets,
                tool_timeout=tool_timeout,
                ctx=ctx,
                report=True,
            )
    except Exception as exc:
        if created_chat_id is not None:
            await _cleanup_unsubmitted_chat(
                backend,
                created_new=created_new,
                is_temporary=created_is_temp,
                chat_id=created_chat_id,
                exc=exc,
            )
        return format_error(exc, provider=resolved_provider)
