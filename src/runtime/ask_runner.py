"""Orchestration, background jobs, and multi-target fan-out engine for ``siope_ask``."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from typing import Any, Literal

from mcp.server.mcpserver import Context

from ..config import EffectivePolicy
from ..formatting.errors import error_payload, format_error
from ..formatting.serializers import prune_empty
from .context import deny_if_capped
from .jobs import JobRecord
from .model_resolver import resolve_model_for_context
from .stream_runner import (
    AskParams,
    cleanup_unsubmitted_chat,
    execute_stream,
    resolve_tool,
)

__all__ = [
    "AskParams",
    "PolicyDeniedError",
    "cleanup_unsubmitted_chat",
    "execute_stream",
    "fanout_targets",
    "format_fanout_error",
    "handle_job_action",
    "resolve_model_for_context",
    "resolve_new_account",
    "resolve_target_chat",
    "resolve_tool",
    "submit_job",
]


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


async def _check_job_access(
    backend: Any,
    policy: EffectivePolicy,
    rec: JobRecord | None,
    action: str,
    *,
    write: bool = False,
) -> dict[str, Any] | None:
    if rec is None:
        return None
    acc_key, proj_id, cid, is_temp = await _job_scope(backend, rec)
    req_mode: Literal["read-only", "ephemeral", "read-write"] = (
        ("ephemeral" if is_temp else "read-write") if write else "read-only"
    )
    return policy.check(action, req_mode, account=acc_key, project_id=proj_id, chat_id=cid)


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
            if (
                err := await _check_job_access(
                    app_ctx.backend, policy, app_ctx.jobs.get(job_id), "siope_ask(status)"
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
        return {
            "jobs": [
                app_ctx.jobs.summarize(rec)
                for rec, (acc_key, proj_id, cid, _) in zip(records, scopes, strict=True)
                if policy.allows("read-only", account=acc_key, project_id=proj_id, chat_id=cid)
            ]
        }

    if action == "collect":
        if (err := deny_if_capped(policy, "siope_ask(collect)")) is not None:
            return err
        if not job_id:
            return error_payload("validation_error", "job_id is required for action='collect'.")
        if (
            err := await _check_job_access(
                app_ctx.backend, policy, app_ctx.jobs.get(job_id), "siope_ask(collect)"
            )
        ) is not None:
            return err
        return await app_ctx.jobs.collect(job_id, wait_seconds=wait_seconds)

    if policy.cli_cap in ("deny", "read-only"):
        return policy.check("siope_ask(cancel)", "ephemeral") or {}
    if job_id:
        if (
            err := await _check_job_access(
                app_ctx.backend,
                policy,
                app_ctx.jobs.get(job_id),
                "siope_ask(cancel)",
                write=True,
            )
        ) is not None:
            return err
        return await app_ctx.jobs.cancel(job_id, backend=app_ctx.backend)
    if chat_id:
        acc_key, proj_id, req_mode = None, None, "read-write"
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
                req_mode,  # type: ignore[arg-type]
                account=acc_key,
                project_id=proj_id,
                chat_id=chat_id,
            )
        ) is not None:
            return err
        return {"chat_id": chat_id, "cancelled": await app_ctx.backend.messages.cancel(chat_id)}
    return error_payload("validation_error", "job_id or chat_id is required for action='cancel'.")


def _partition_wait_results(
    records: list[JobRecord], collected: list[dict[str, Any]], errors_out: list[dict[str, Any]]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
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
    return results_wait, pending_wait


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
    accounts: dict[str, tuple[str | None, Any]] = {}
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
    results_wait, pending_wait = _partition_wait_results(records, collected, errors_out)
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
