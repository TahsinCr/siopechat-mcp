"""Streaming, background job, and multi-target fan-out execution engine for ``siope_ask``."""

from __future__ import annotations

import asyncio
import contextlib
import re
from dataclasses import dataclass, replace
from typing import Any, Literal

from mcp.server.mcpserver import Context
from siopechat_backend import (
    BackendError,
    DeepResearchTool,
    ImageGenerationTool,
    WebSearchTool,
)

from ..config import EffectivePolicy
from ..formatting.errors import error_payload, format_error
from ..formatting.serializers import (
    prune_empty,
    serialize_artifact,
    serialize_research,
    serialize_source,
)
from .context import deny_if_capped, safe_progress
from .jobs import JobRecord

_TOOL_MAP: dict[str, Any] = {
    "web": WebSearchTool,
    "research": DeepResearchTool,
    "image": ImageGenerationTool,
}


class PolicyDeniedError(Exception):
    """Internal signal carrying a structured policy error before any chat is created."""

    def __init__(self, payload: dict[str, Any]) -> None:
        super().__init__(payload["error"]["message"])
        self.payload = payload


def format_fanout_error(
    exc: Exception, *, target: str | None, provider: str | None
) -> dict[str, Any]:
    err = (
        dict(exc.payload["error"])
        if isinstance(exc, PolicyDeniedError)
        else format_error(exc, provider=provider)["error"]
    )
    err["target"] = target
    return err


_MODEL_VERSION_RE = re.compile(r"(\d+(?:[.-]\d+)*)")


def _parse_model_version(model_id: str) -> tuple[int, ...]:
    m = _MODEL_VERSION_RE.search(model_id or "")
    if not m:
        return ()
    return tuple(int(part) for part in re.split(r"[.-]", m.group(1)) if part.isdigit())


def _is_model_compatible(model: Any, *, temporary: bool, project_only: bool) -> bool:
    if getattr(model, "work_mode", False) and (temporary or project_only):
        return False
    if temporary and getattr(model, "supports_temporary", True) is False:
        return False
    return not (project_only and getattr(model, "supports_project_only", True) is False)


def _pick_quota_friendly_model(models: Any, *, temporary: bool, project_only: bool) -> str | None:
    compatible = [
        m for m in models if _is_model_compatible(m, temporary=temporary, project_only=project_only)
    ]
    if not compatible:
        return None

    def _score(m: Any) -> tuple[bool, bool, tuple[int, ...], bool]:
        mid = str(getattr(m, "id", "") or "").lower()
        is_instant = "instant" in mid
        is_mini = "mini" in mid
        return (is_instant and not is_mini, is_instant, _parse_model_version(mid), not is_mini)

    compatible.sort(key=_score, reverse=True)
    return str(compatible[0].id)


async def resolve_model_for_context(
    backend: Any,
    *,
    acc_info: Any,
    project_id: str | None,
    temporary: bool,
    model: str | None,
    explicit_model: bool,
) -> tuple[str | None, str | None]:
    """Validate or auto-switch model for temporary/project-only chats (preferring instant)."""
    project_only = False
    if project_id:
        try:
            proj = await backend.projects.get(project_id)
            project_only = bool(
                getattr(proj, "project_only", False)
                or getattr(proj, "memory_scope", None) == "project_only"
            )
        except Exception:
            project_only = False

    if not temporary and not project_only:
        return model, None

    effective_model = model or getattr(acc_info, "default_model", None)
    if not effective_model:
        return model, None

    try:
        catalog = await backend.models.list(acc_info.key)
    except Exception:
        return model, None

    entry = next(
        (m for m in catalog if getattr(m, "id", None) == effective_model),
        None,
    )
    if entry is None:
        return model, None
    if _is_model_compatible(entry, temporary=temporary, project_only=project_only):
        return model, None

    ctx_label = "temporary" if temporary else "project-only"
    if explicit_model:
        raise ValueError(
            f"Model '{effective_model}' is not supported in {ctx_label} chats. "
            "Use a compatible chatmode model (for ChatGPT, prefer 'gpt-6-2-instant' to save quota)."
        )

    fallback = _pick_quota_friendly_model(catalog, temporary=temporary, project_only=project_only)
    if not fallback:
        return model, None
    warning = (
        f"model_switched:{effective_model}->{fallback} "
        f"(quota-friendly instant fallback for {ctx_label} chat)"
    )
    return fallback, warning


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


async def resolve_target_chat(
    backend: Any,
    *,
    policy: EffectivePolicy,
    action: str,
    chat_id: str | None,
    account: str | None,
    provider: str | None,
    project_id: str | None,
    temporary: bool,
) -> tuple[Any, str, bool, str | None]:
    """Enforce scoped policy BEFORE creating or reusing a chat for prompting."""
    if chat_id is not None:
        summary = await backend.chats.get_summary(chat_id)
        acc_info = await backend.accounts.get(summary.account_key)
        req_mode: Literal["ephemeral", "read-write"] = (
            "ephemeral" if summary.temporary else "read-write"
        )
        if (
            err := policy.check(
                f"siope_ask({action})",
                req_mode,
                account=acc_info.key,
                project_id=summary.project_id,
                chat_id=summary.id,
            )
        ) is not None:
            raise PolicyDeniedError(err)
        return acc_info, summary.id, summary.temporary, summary.project_id
    acc_info = await resolve_new_account(
        backend,
        policy=policy,
        account=account,
        provider=provider,
        project_id=project_id,
        temporary=temporary,
    )
    created = await backend.chats.create(acc_info.key, project_id=project_id, temporary=temporary)
    return acc_info, created.id, temporary, project_id


async def resolve_new_account(
    backend: Any,
    *,
    policy: EffectivePolicy,
    account: str | None,
    provider: str | None,
    project_id: str | None,
    temporary: bool,
) -> Any:
    acc_info = await backend.accounts.resolve(account, provider=provider)
    if (
        err := policy.check(
            "siope_ask(send)",
            "ephemeral" if temporary else "read-write",
            account=acc_info.key,
            project_id=project_id,
        )
    ) is not None:
        raise PolicyDeniedError(err)
    return acc_info


async def cleanup_unsubmitted_chat(
    backend: Any, *, created_new: bool, is_temporary: bool, chat_id: str, exc: Exception
) -> None:
    """Delete newly created persistent draft chats when submission failed before reaching provider."""
    if not created_new or is_temporary:
        return
    submitted = getattr(exc, "message_submitted", None)
    if submitted is True:
        return
    if submitted is None:
        # Rust backend v2 omits `message_submitted` on RPC errors (e.g. HTTP 403).
        # Only clean up if the chat is strictly an empty local draft (no remote ID, no messages).
        try:
            summary = await backend.chats.get_summary(chat_id)
            if getattr(summary, "remote_id", None):
                return
            win = await backend.chats.get_messages(chat_id, limit=1)
            if getattr(win, "messages", ()):
                return
        except Exception:
            return
    with contextlib.suppress(Exception):
        await backend.chats.delete(chat_id)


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
    backend = app_ctx.backend
    if params.action == "edit":
        stream_iter = backend.messages.edit(
            target_chat_id,
            params.message_id or "",
            params.prompt,
            model=params.model,
            effort=params.effort,
        )
    elif params.action == "retry":
        stream_iter = backend.messages.retry(
            target_chat_id,
            params.message_id or "",
            model=params.model,
            effort=params.effort,
        )
    else:
        stream_iter = backend.messages.send(
            target_chat_id,
            params.prompt,
            model=params.model,
            effort=params.effort,
            attachments=params.attachments,
            tool=resolve_tool(params.tool),
            tool_timeout=params.tool_timeout,
        )

    final_msg = None
    text_parts: list[str] = []
    thinking_parts: list[str] = []
    sources: dict[str, Any] = {}
    artifacts: dict[str, Any] = {}
    research = None
    last_message_id: str | None = None
    warnings: list[str] = list(initial_warnings)
    tick = 0
    stream_error: str | None = None

    async for update in stream_iter:
        if job is not None and update.kind == "started":
            job.stream_started = True
        if update.message_id:
            last_message_id = update.message_id
        if update.kind == "error":
            # The backend can raise the original, typed exception on the next iteration.
            stream_error = update.error or update.text or "Provider stream error"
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
        elif update.kind in ("rate_limited", "account_paused") and update.kind not in warnings:
            warnings.append(update.kind)
        elif update.research is not None:
            research = update.research

        if update.message is not None:
            final_msg = update.message
        if report and ctx is not None:
            tick += 1
            if tick == 1 or tick % 12 == 0 or update.kind in ("completed", "verification_begin"):
                await safe_progress(ctx, float(tick), None, update.progress_message or update.kind)

    if stream_error is not None:
        raise BackendError(stream_error, code="stream_error", provider=acc_info.provider)

    msg = final_msg
    thinking_text: str | None = None
    if params.include_thinking:
        if msg is not None and msg.parts:
            chunks = [p.text for p in msg.parts if p.kind == "thinking" and p.text]
            thinking_text = "\n\n".join(chunks) if chunks else None
        elif thinking_parts:
            thinking_text = "".join(thinking_parts)

    msg_sources = msg.sources if msg is not None and msg.sources else sources.values()
    msg_artifacts = msg.artifacts if msg is not None and msg.artifacts else artifacts.values()
    msg_research = msg.research if msg is not None and msg.research is not None else research

    payload: dict[str, Any] = {
        "chat_id": target_chat_id,
        "message_id": msg.id if msg is not None else last_message_id,
        "account_key": acc_info.key,
        "provider": acc_info.provider,
        "model": (msg.model if msg is not None else None) or params.model,
        "effort": (msg.effort if msg is not None else None) or params.effort,
        "temporary": is_temporary or None,
        "text": msg.text if msg is not None else "".join(text_parts),
        "thinking": thinking_text,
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
    return prune_empty(payload)


def submit_job(
    app_ctx: Any,
    *,
    acc_info: Any,
    target_chat_id: str,
    is_temporary: bool,
    params: AskParams,
    created_new: bool = False,
    initial_warnings: tuple[str, ...] = (),
) -> JobRecord:
    """Schedule a background ask job enforcing per-account concurrency."""

    async def _run(record: JobRecord) -> dict[str, Any]:
        try:
            return await execute_stream(
                app_ctx,
                acc_info=acc_info,
                target_chat_id=target_chat_id,
                is_temporary=is_temporary,
                params=params,
                ctx=None,
                report=False,
                job=record,
                initial_warnings=initial_warnings,
            )
        except Exception as exc:
            record.stream_started = False
            await cleanup_unsubmitted_chat(
                app_ctx.backend,
                created_new=created_new,
                is_temporary=is_temporary,
                chat_id=target_chat_id,
                exc=exc,
            )
            raise
        finally:
            record.stream_started = False

    return app_ctx.jobs.submit(
        account_key=acc_info.key,
        provider=acc_info.provider,
        chat_id=target_chat_id,
        coro_factory=_run,
    )


async def _job_scope(
    backend: Any, rec: JobRecord
) -> tuple[str | None, str | None, str | None, bool]:
    proj_id: str | None = None
    is_temp = False
    if rec.chat_id:
        try:
            summary = await backend.chats.get_summary(rec.chat_id)
            proj_id = getattr(summary, "project_id", None)
            is_temp = bool(getattr(summary, "temporary", False))
        except Exception:
            pass
    return rec.account_key, proj_id, rec.chat_id, is_temp


async def handle_job_action(
    app_ctx: Any,
    *,
    policy: EffectivePolicy,
    action: Literal["status", "collect", "cancel"],
    job_id: str | None,
    chat_id: str | None,
    wait_seconds: float | None,
) -> dict[str, Any]:
    """Handle `status`, `collect`, and `cancel` ask actions with policy checks."""
    if action == "status":
        if (err := deny_if_capped(policy, "siope_ask(status)")) is not None:
            return err
        if job_id is not None:
            if (rec := app_ctx.jobs.get(job_id)) is not None:
                acc_key, proj_id, cid, _ = await _job_scope(app_ctx.backend, rec)
                if (
                    err := policy.check(
                        "siope_ask(status)",
                        "read-only",
                        account=acc_key,
                        project_id=proj_id,
                        chat_id=cid,
                    )
                ) is not None:
                    return err
            return app_ctx.jobs.status(job_id)
        records = app_ctx.jobs.list_records()
        scopes = (
            await asyncio.gather(*(_job_scope(app_ctx.backend, rec) for rec in records))
            if records
            else ()
        )
        visible_jobs: list[dict[str, Any]] = [
            app_ctx.jobs.summarize(rec)
            for rec, (acc_key, proj_id, cid, _) in zip(records, scopes, strict=True)
            if policy.allows("read-only", account=acc_key, project_id=proj_id, chat_id=cid)
        ]
        return {"jobs": visible_jobs}

    if action == "collect":
        if (err := deny_if_capped(policy, "siope_ask(collect)")) is not None:
            return err
        if not job_id:
            return error_payload("validation_error", "job_id is required for action='collect'.")
        if (rec := app_ctx.jobs.get(job_id)) is not None:
            acc_key, proj_id, cid, _ = await _job_scope(app_ctx.backend, rec)
            if (
                err := policy.check(
                    "siope_ask(collect)",
                    "read-only",
                    account=acc_key,
                    project_id=proj_id,
                    chat_id=cid,
                )
            ) is not None:
                return err
        return await app_ctx.jobs.collect(job_id, wait_seconds=wait_seconds)

    if policy.cli_cap in ("deny", "read-only"):
        return policy.check("siope_ask(cancel)", "ephemeral") or {}
    if job_id:
        if (rec := app_ctx.jobs.get(job_id)) is not None:
            acc_key, proj_id, cid, is_temp = await _job_scope(app_ctx.backend, rec)
            req_mode: Literal["ephemeral", "read-write"] = "ephemeral" if is_temp else "read-write"
            if (
                err := policy.check(
                    "siope_ask(cancel)",
                    req_mode,
                    account=acc_key,
                    project_id=proj_id,
                    chat_id=cid,
                )
            ) is not None:
                return err
        return await app_ctx.jobs.cancel(job_id, backend=app_ctx.backend)
    if chat_id:
        acc_key: str | None = None
        proj_id: str | None = None
        req_mode = "read-write"
        try:
            summary = await app_ctx.backend.chats.get_summary(chat_id)
            acc_key = getattr(summary, "account_key", None)
            proj_id = getattr(summary, "project_id", None)
            if getattr(summary, "temporary", False):
                req_mode = "ephemeral"
        except Exception:
            pass
        if (
            err := policy.check(
                "siope_ask(cancel)",
                req_mode,
                account=acc_key,
                project_id=proj_id,
                chat_id=chat_id,
            )
        ) is not None:
            return err
        return {"chat_id": chat_id, "cancelled": await app_ctx.backend.messages.cancel(chat_id)}
    return error_payload("validation_error", "job_id or chat_id is required for action='cancel'.")


async def fanout_targets(
    app_ctx: Any,
    *,
    policy: EffectivePolicy,
    targets: list[tuple[str | None, str | None]],
    params: AskParams,
    background: bool,
    wait_seconds: float | None,
    ctx: Context[Any, Any] | None,
) -> dict[str, Any]:
    """Run parallel multi-target ask across foreground, background, or bounded-wait modes."""
    backend = app_ctx.backend
    resolved = await asyncio.gather(
        *(
            resolve_new_account(
                backend,
                policy=policy,
                account=account,
                provider=provider,
                project_id=params.project_id,
                temporary=params.temporary,
            )
            for account, provider in targets
        ),
        return_exceptions=True,
    )
    accounts = {}
    errors_out: list[dict[str, Any]] = []
    for (account, provider), outcome in zip(targets, resolved, strict=True):
        if isinstance(outcome, asyncio.CancelledError):
            raise outcome
        if isinstance(outcome, Exception):
            errors_out.append(
                format_fanout_error(outcome, target=account or provider, provider=provider)
            )
        else:
            accounts.setdefault(outcome.key, (account or provider, outcome))

    async def _run(acc: Any) -> dict[str, Any] | JobRecord:
        resolved_model, model_warning = await resolve_model_for_context(
            backend,
            acc_info=acc,
            project_id=params.project_id,
            temporary=params.temporary,
            model=params.model,
            explicit_model=params.explicit_model,
        )
        run_params = (
            replace(params, model=resolved_model) if resolved_model != params.model else params
        )
        init_warnings = (model_warning,) if model_warning else ()
        chat = await backend.chats.create(
            acc.key, project_id=params.project_id, temporary=params.temporary
        )
        if background or wait_seconds is not None:
            return submit_job(
                app_ctx,
                acc_info=acc,
                target_chat_id=chat.id,
                is_temporary=chat.temporary,
                params=run_params,
                created_new=True,
                initial_warnings=init_warnings,
            )
        try:
            async with app_ctx.jobs.account_slot(acc.key):
                return await execute_stream(
                    app_ctx,
                    acc_info=acc,
                    target_chat_id=chat.id,
                    is_temporary=chat.temporary,
                    params=run_params,
                    ctx=ctx,
                    report=False,
                    initial_warnings=init_warnings,
                )
        except Exception as exc:
            await cleanup_unsubmitted_chat(
                backend, created_new=True, is_temporary=chat.temporary, chat_id=chat.id, exc=exc
            )
            raise

    outcomes = await asyncio.gather(
        *(_run(acc) for _, acc in accounts.values()), return_exceptions=True
    )
    results: list[dict[str, Any]] = []
    records: list[JobRecord] = []
    for (target, acc), outcome in zip(accounts.values(), outcomes, strict=True):
        if isinstance(outcome, asyncio.CancelledError):
            raise outcome
        if isinstance(outcome, Exception):
            errors_out.append(format_fanout_error(outcome, target=target, provider=acc.provider))
        elif isinstance(outcome, JobRecord):
            records.append(outcome)
        else:
            results.append(outcome)

    if not background and wait_seconds is None:
        return prune_empty({"results": results, "errors": errors_out})

    if background:
        return prune_empty(
            {
                "jobs": [app_ctx.jobs.summarize(rec) for rec in records],
                "errors": errors_out or None,
                "hint": "Call siope_ask(action='status') or siope_ask(action='collect', job_id=...) later.",
            }
        )

    collected = await asyncio.gather(
        *(app_ctx.jobs.collect(r.job_id, wait_seconds=wait_seconds) for r in records)
    )
    results_wait: list[dict[str, Any]] = []
    pending_wait: list[dict[str, Any]] = []
    for rec, item in zip(records, collected, strict=True):
        st = item.get("status")
        if st == "completed":
            item.pop("job_id", None)
            item.pop("status", None)
            results_wait.append(item)
        elif st == "failed" and isinstance(item.get("error"), dict):
            err = dict(item["error"])
            err["target"] = rec.account_key
            errors_out.append(err)
        elif st == "cancelled":
            errors_out.append({"code": "job_cancelled", "target": rec.account_key})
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
