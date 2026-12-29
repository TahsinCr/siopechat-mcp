"""MCP tool: siope_schedules (manage shared daemon cron/once schedules & autostart)."""

from __future__ import annotations

import asyncio
from typing import Annotated, Any, Literal

from mcp.server.mcpserver import Context
from pydantic import Field

from ..formatting.errors import error_payload, format_error
from ..formatting.serializers import prune_empty
from ..runtime.ask_runner import resolve_model_for_context
from ..runtime.context import (
    check_chat_access,
    deny_if_capped,
    get_app_context,
    get_runtime_settings,
    resolve_chat_scope,
)


async def _resolve_schedule_scope(
    backend: Any, schedule: Any, chat_scopes: dict[str, tuple[str | None, str | None]] | None = None
) -> tuple[str | None, str | None]:
    acc = schedule.account_key
    proj: str | None = None
    if schedule.chat_id:
        c_acc, proj = (
            chat_scopes[schedule.chat_id]
            if chat_scopes is not None
            else await resolve_chat_scope(backend, schedule.chat_id)
        )
        acc = acc or c_acc
    return acc, proj


def _serialize_schedule(s: Any) -> dict[str, Any]:
    return prune_empty(
        {
            "id": s.id,
            "name": s.name,
            "kind": s.kind,
            "expr": s.expr,
            "timezone": s.timezone,
            "next_run_at_utc": s.next_run_at_utc,
            "missed_policy": s.misfire_policy,
            "enabled": s.enabled,
            "account_key": s.account_key,
            "chat_id": s.chat_id,
            "model": s.model,
            "effort": s.effort,
            "prompt": s.prompt,
            "notify": s.notify,
            "last_run_at": s.last_run_at,
            "last_status": s.last_status,
        }
    )


async def siope_schedules(
    action: Annotated[
        Literal[
            "list",
            "get",
            "create",
            "update",
            "delete",
            "toggle",
            "set_autostart",
            "set_missed_policy",
        ],
        Field(
            description=(
                "Operation to perform: 'list', 'get', 'create', 'update', 'delete', 'toggle' "
                "(enable/disable), 'set_autostart' (system boot service), or 'set_missed_policy' "
                "(global default)."
            )
        ),
    ] = "list",
    schedule_id: Annotated[
        str | None,
        Field(description="Schedule ID (e.g. 'sch_...') for update/delete/toggle."),
    ] = None,
    title: Annotated[
        str | None,
        Field(description="Human-readable schedule title (required for action='create')."),
    ] = None,
    kind: Annotated[
        Literal["once", "cron"] | None,
        Field(
            description=(
                "Schedule type: 'once' for a single future run (RFC 3339 / ISO 8601 timestamp, e.g. "
                "'2026-12-25T09:00:00Z' or '2026-12-25T09:00:00+03:00'), or 'cron' for a repeating "
                "5-field cron expression ('MIN HOUR DOM MON DOW', e.g. '0 9 * * 1-5' for weekdays at 09:00)."
            )
        ),
    ] = None,
    when: Annotated[
        str | None,
        Field(
            description=(
                "Schedule timing expression matching `kind`: RFC 3339 UTC/offset timestamp for 'once' "
                "(e.g. '2026-12-25T09:00:00Z') or 5-field cron for 'cron' (e.g. '0 9 * * *')."
            )
        ),
    ] = None,
    timezone: Annotated[
        str | None,
        Field(description="Optional IANA timezone (e.g. 'Europe/Istanbul', 'UTC') for cron runs."),
    ] = None,
    prompt: Annotated[
        str | None,
        Field(description="Prompt text to send when the schedule fires."),
    ] = None,
    account: Annotated[
        str | None,
        Field(description="Optional account key/label (e.g. 'chatgpt:main')."),
    ] = None,
    chat_id: Annotated[
        str | None,
        Field(description="Optional existing chat ID. Omit to open a fresh chat on each trigger."),
    ] = None,
    model: Annotated[
        str | None,
        Field(
            description=(
                "Optional model ID (e.g. 'gpt-6-2-instant' on ChatGPT for quota-friendly runs)."
            )
        ),
    ] = None,
    effort: Annotated[
        str | None,
        Field(description="Optional reasoning effort level."),
    ] = None,
    missed_policy: Annotated[
        Literal["skip", "run_once"] | None,
        Field(
            description=(
                "Policy for missed triggers while daemon was offline: 'skip' (ignore missed runs, "
                "wait for next) or 'run_once' (fire once on wake, then resume normal schedule)."
            )
        ),
    ] = None,
    enabled: Annotated[
        bool | None,
        Field(description="Boolean target for action='toggle' or action='set_autostart'."),
    ] = None,
    notify: Annotated[
        bool | None,
        Field(
            description=(
                "Whether to emit a desktop notification when the schedule fires "
                "(defaults to True on create; omit on update to keep existing value)."
            )
        ),
    ] = None,
    ctx: Context[Any, Any] | None = None,
) -> dict[str, Any]:
    """Manage scheduled prompts, missed-run defaults, and daemon boot autostart."""
    app_ctx = get_app_context(ctx)
    rt = await get_runtime_settings(app_ctx, ctx)
    required_op = f"schedules.{action}"
    if action in ("list", "get"):
        if (err := rt.policy.check(required_op, "read-only")) is not None:
            return err
    elif (err := deny_if_capped(rt.policy, required_op)) is not None:
        return err

    backend = app_ctx.backend
    try:
        if action == "list":
            items = await backend.schedules.list()
            unique_cids = list(
                dict.fromkeys(cid for s in items if (cid := getattr(s, "chat_id", None)))
            )
            scopes = (
                await asyncio.gather(*(resolve_chat_scope(backend, cid) for cid in unique_cids))
                if unique_cids
                else ()
            )
            chat_scopes = dict(zip(unique_cids, scopes, strict=True))
            visible = []
            for s in items:
                s_acc, s_proj = await _resolve_schedule_scope(backend, s, chat_scopes)
                if rt.policy.allows(
                    "read-only", account=s_acc, project_id=s_proj, chat_id=s.chat_id
                ):
                    visible.append(s)
            settings = await backend.settings.get()
            return {
                "schedules": [_serialize_schedule(s) for s in visible],
                "default_missed_policy": settings.default_misfire_policy,
                "autostart_enabled": settings.daemon_start_on_boot,
            }

        if action == "get":
            if not schedule_id:
                return error_payload(
                    "validation_error", "schedule_id is required for action='get'."
                )
            rec = await backend.schedules.get(schedule_id)
            s_acc, s_proj = await _resolve_schedule_scope(backend, rec)
            if (
                err := rt.policy.check(
                    required_op, "read-only", account=s_acc, project_id=s_proj, chat_id=rec.chat_id
                )
            ) is not None:
                return err
            return {"schedule": _serialize_schedule(rec)}

        if (err := rt.policy.check(required_op, "read-write")) is not None:
            return err

        if action == "set_autostart":
            if enabled is None:
                return error_payload("validation_error", "enabled=True|False is required.")
            await backend.set_autostart(enabled)
            return {"autostart_enabled": enabled}

        if action == "set_missed_policy":
            if missed_policy not in ("skip", "run_once"):
                return error_payload(
                    "validation_error", "missed_policy must be 'skip' or 'run_once'."
                )
            await backend.settings.update(default_misfire_policy=missed_policy)
            return {"default_missed_policy": missed_policy}

        if action == "create":
            clean_title = title.strip() if isinstance(title, str) else ""
            clean_when = when.strip() if isinstance(when, str) else ""
            clean_prompt = prompt.strip() if isinstance(prompt, str) else ""
            if not clean_title or not clean_when or not clean_prompt:
                return error_payload(
                    "validation_error",
                    "action='create' requires non-empty title, when, and prompt.",
                )
            acc_obj: Any = None
            acc_key: str | None = None
            proj_id: str | None = None
            if chat_id:
                err, c_acc, proj_id = await check_chat_access(
                    backend, rt.policy, required_op, "read-write", chat_id
                )
                if err is not None:
                    return err
                acc_key = c_acc
            if account:
                acc_obj = await backend.accounts.resolve(account)
                if acc_key is not None and acc_obj.key != acc_key:
                    return error_payload(
                        "validation_error",
                        f"Account '{acc_obj.key}' does not match chat '{chat_id}' account '{acc_key}'.",
                    )
                acc_key = acc_obj.key
                if (
                    err := rt.policy.check(
                        required_op,
                        "read-write",
                        account=acc_key,
                        project_id=proj_id,
                        chat_id=chat_id,
                    )
                ) is not None:
                    return err
            elif acc_key:
                try:
                    acc_obj = await backend.accounts.get(acc_key)
                except Exception:
                    acc_obj = None
            resolved_model = model
            if acc_obj is not None and model is not None:
                resolved_model, _ = await resolve_model_for_context(
                    backend,
                    acc_info=acc_obj,
                    project_id=proj_id,
                    temporary=False,
                    model=model,
                    explicit_model=True,
                )
            rec = await backend.schedules.create(
                clean_title,
                clean_when,
                kind=kind or "once",
                timezone=timezone.strip()
                if isinstance(timezone, str) and timezone.strip()
                else None,
                misfire_policy=missed_policy,
                account_key=acc_key,
                chat_id=chat_id,
                model=resolved_model,
                effort=effort,
                prompt=clean_prompt,
                notify=True if notify is None else notify,
            )
            settings = await backend.settings.get()
            out: dict[str, Any] = {
                "schedule": _serialize_schedule(rec),
                "autostart_enabled": settings.daemon_start_on_boot,
            }
            if not settings.daemon_start_on_boot:
                out["needs_autostart_confirmation"] = True
                out["hint"] = (
                    "Ask the user whether siopechat-daemon should start automatically on system boot. "
                    "Only if the user confirms, call siope_schedules(action='set_autostart', enabled=True)."
                )
            return out

        if not schedule_id:
            return error_payload(
                "validation_error", f"schedule_id is required for action={action}."
            )

        existing = await backend.schedules.get(schedule_id)
        ex_acc, ex_proj = await _resolve_schedule_scope(backend, existing)
        if (
            err := rt.policy.check(
                required_op,
                "read-write",
                account=ex_acc,
                project_id=ex_proj,
                chat_id=existing.chat_id,
            )
        ) is not None:
            return err

        if action == "delete":
            deleted = await backend.schedules.delete(schedule_id)
            return {"deleted": deleted, "id": schedule_id}

        if action == "toggle":
            if enabled is None:
                return error_payload("validation_error", "enabled=True|False is required.")
            rec = await backend.schedules.set_enabled(schedule_id, enabled)
            return {"schedule": _serialize_schedule(rec)}

        # action == "update"
        fields: dict[str, Any] = {}
        if title is not None:
            clean_title = title.strip()
            if not clean_title:
                return error_payload("validation_error", "title cannot be empty.")
            fields["name"] = clean_title
        if kind is not None:
            fields["kind"] = kind
        if when is not None:
            clean_when = when.strip()
            if not clean_when:
                return error_payload("validation_error", "when cannot be empty.")
            fields["expr"] = clean_when
        if timezone is not None:
            clean_tz = timezone.strip()
            if not clean_tz:
                return error_payload("validation_error", "timezone cannot be empty.")
            fields["timezone"] = clean_tz
        if prompt is not None:
            clean_prompt = prompt.strip()
            if not clean_prompt:
                return error_payload("validation_error", "prompt cannot be empty.")
            fields["prompt"] = clean_prompt
        target_acc_key = ex_acc
        target_proj_id = ex_proj
        if chat_id is not None:
            err, c_acc, c_proj = await check_chat_access(
                backend, rt.policy, required_op, "read-write", chat_id
            )
            if err is not None:
                return err
            target_acc_key = c_acc or target_acc_key
            target_proj_id = c_proj
            fields["chat_id"] = chat_id
        acc_obj = None
        if account is not None:
            acc_obj = await backend.accounts.resolve(account)
            if chat_id is not None and target_acc_key is not None and acc_obj.key != target_acc_key:
                return error_payload(
                    "validation_error",
                    f"Account '{acc_obj.key}' does not match chat '{chat_id}' account '{target_acc_key}'.",
                )
            target_acc_key = acc_obj.key
            if (
                err := rt.policy.check(
                    required_op,
                    "read-write",
                    account=target_acc_key,
                    project_id=target_proj_id,
                    chat_id=chat_id or existing.chat_id,
                )
            ) is not None:
                return err
            fields["account_key"] = target_acc_key
        if model is not None:
            if acc_obj is None and target_acc_key:
                try:
                    acc_obj = await backend.accounts.get(target_acc_key)
                except Exception:
                    acc_obj = None
            resolved_model = model
            if acc_obj is not None:
                resolved_model, _ = await resolve_model_for_context(
                    backend,
                    acc_info=acc_obj,
                    project_id=target_proj_id,
                    temporary=False,
                    model=model,
                    explicit_model=True,
                )
            fields["model"] = resolved_model
        if effort is not None:
            fields["effort"] = effort
        if missed_policy is not None:
            fields["misfire_policy"] = missed_policy
        if enabled is not None:
            fields["enabled"] = enabled
        if notify is not None:
            fields["notify"] = notify
        rec = await backend.schedules.update(schedule_id, **fields)
        return {"schedule": _serialize_schedule(rec)}
    except Exception as exc:
        return format_error(exc)
