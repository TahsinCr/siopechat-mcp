"""MCP tool: siope_schedules (manage shared daemon cron/once schedules & autostart)."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from mcp.server.mcpserver import Context
from pydantic import Field

from ..config import EffectivePolicy
from ..formatting.errors import error_payload, format_error
from ..formatting.serializers import prune_empty
from ..runtime.ask_runner import resolve_model_for_context
from ..runtime.context import (
    check_chat_access,
    deny_if_capped,
    get_app_context,
    get_runtime_settings,
    optional_stripped,
    resolve_chat_scope,
    resolve_chat_scopes_map,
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


async def _resolve_target_account_and_model(
    backend: Any,
    policy: EffectivePolicy,
    required_op: str,
    *,
    account: str | None,
    chat_id: str | None,
    model: str | None,
    base_account_key: str | None = None,
    base_project_id: str | None = None,
    strict_chat_match: bool = True,
) -> tuple[dict[str, Any] | None, str | None, str | None]:
    """Validate optional chat/account binding against policy and validate explicit model."""
    acc_obj: Any = None
    acc_key = base_account_key
    proj_id = base_project_id

    if chat_id is not None:
        err, c_acc, c_proj = await check_chat_access(
            backend, policy, required_op, "read-write", chat_id
        )
        if err is not None:
            return err, None, None
        acc_key = c_acc if strict_chat_match else (c_acc or acc_key)
        proj_id = c_proj

    if account is not None:
        acc_obj = await backend.accounts.resolve(account)
        if (chat_id is not None) and acc_key is not None and acc_obj.key != acc_key:
            return (
                error_payload(
                    "validation_error",
                    f"Account '{acc_obj.key}' does not match chat '{chat_id}' account '{acc_key}'.",
                ),
                None,
                None,
            )
        acc_key = acc_obj.key
        if (
            err := policy.check(
                required_op, "read-write", account=acc_key, project_id=proj_id, chat_id=chat_id
            )
        ) is not None:
            return err, None, None
    elif model is not None and acc_key:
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
    return None, acc_key, resolved_model


async def _handle_list_schedules(backend: Any, policy: EffectivePolicy) -> dict[str, Any]:
    items = await backend.schedules.list()
    chat_scopes = await resolve_chat_scopes_map(backend, items)
    visible = []
    for s in items:
        s_acc, s_proj = await _resolve_schedule_scope(backend, s, chat_scopes)
        if policy.allows("read-only", account=s_acc, project_id=s_proj, chat_id=s.chat_id):
            visible.append(s)
    settings = await backend.settings.get()
    return {
        "schedules": [_serialize_schedule(s) for s in visible],
        "default_missed_policy": settings.default_misfire_policy,
        "autostart_enabled": settings.daemon_start_on_boot,
    }


async def _handle_create_schedule(
    backend: Any,
    policy: EffectivePolicy,
    required_op: str,
    *,
    title: str | None,
    kind: Literal["once", "cron"] | None,
    when: str | None,
    timezone: str | None,
    prompt: str | None,
    account: str | None,
    chat_id: str | None,
    model: str | None,
    effort: str | None,
    missed_policy: Literal["skip", "run_once"] | None,
    notify: bool | None,
) -> dict[str, Any]:
    clean_title = optional_stripped(title)
    clean_when = optional_stripped(when)
    clean_prompt = optional_stripped(prompt)
    if not clean_title or not clean_when or not clean_prompt:
        return error_payload(
            "validation_error",
            "action='create' requires non-empty title, when, and prompt.",
        )
    err, acc_key, resolved_model = await _resolve_target_account_and_model(
        backend,
        policy,
        required_op,
        account=account,
        chat_id=chat_id,
        model=model,
        strict_chat_match=True,
    )
    if err is not None:
        return err
    rec = await backend.schedules.create(
        clean_title,
        clean_when,
        kind=kind or "once",
        timezone=optional_stripped(timezone),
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


async def _handle_update_schedule(
    backend: Any,
    policy: EffectivePolicy,
    required_op: str,
    schedule_id: str,
    *,
    ex_acc: str | None,
    ex_proj: str | None,
    title: str | None,
    kind: Literal["once", "cron"] | None,
    when: str | None,
    timezone: str | None,
    prompt: str | None,
    account: str | None,
    chat_id: str | None,
    model: str | None,
    effort: str | None,
    missed_policy: Literal["skip", "run_once"] | None,
    enabled: bool | None,
    notify: bool | None,
) -> dict[str, Any]:
    fields: dict[str, Any] = {}
    for raw_val, field_name, label in (
        (title, "name", "title"),
        (when, "expr", "when"),
        (timezone, "timezone", "timezone"),
        (prompt, "prompt", "prompt"),
    ):
        if raw_val is not None:
            cleaned = optional_stripped(raw_val)
            if not cleaned:
                return error_payload("validation_error", f"{label} cannot be empty.")
            fields[field_name] = cleaned

    if kind is not None:
        fields["kind"] = kind
    if chat_id is not None:
        fields["chat_id"] = chat_id

    if chat_id is not None or account is not None or model is not None:
        err, target_acc_key, resolved_model = await _resolve_target_account_and_model(
            backend,
            policy,
            required_op,
            account=account,
            chat_id=chat_id,
            model=model,
            base_account_key=ex_acc,
            base_project_id=ex_proj,
            strict_chat_match=False,
        )
        if err is not None:
            return err
        if account is not None:
            fields["account_key"] = target_acc_key
        if model is not None:
            fields["model"] = resolved_model

    fields.update(
        {
            key: val
            for val, key in (
                (effort, "effort"),
                (missed_policy, "misfire_policy"),
                (enabled, "enabled"),
                (notify, "notify"),
            )
            if val is not None
        }
    )

    return {"schedule": _serialize_schedule(await backend.schedules.update(schedule_id, **fields))}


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
            return await _handle_list_schedules(backend, rt.policy)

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
            return await _handle_create_schedule(
                backend,
                rt.policy,
                required_op,
                title=title,
                kind=kind,
                when=when,
                timezone=timezone,
                prompt=prompt,
                account=account,
                chat_id=chat_id,
                model=model,
                effort=effort,
                missed_policy=missed_policy,
                notify=notify,
            )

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
            return {"deleted": await backend.schedules.delete(schedule_id), "id": schedule_id}
        if action == "toggle":
            if enabled is None:
                return error_payload("validation_error", "enabled=True|False is required.")
            return {
                "schedule": _serialize_schedule(
                    await backend.schedules.set_enabled(schedule_id, enabled)
                )
            }
        return await _handle_update_schedule(
            backend,
            rt.policy,
            required_op,
            schedule_id,
            ex_acc=ex_acc,
            ex_proj=ex_proj,
            title=title,
            kind=kind,
            when=when,
            timezone=timezone,
            prompt=prompt,
            account=account,
            chat_id=chat_id,
            model=model,
            effort=effort,
            missed_policy=missed_policy,
            enabled=enabled,
            notify=notify,
        )
    except Exception as exc:
        return format_error(exc)
