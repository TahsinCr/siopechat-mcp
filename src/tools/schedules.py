"""MCP tool: siope_schedules (manage shared daemon cron/once schedules & autostart)."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from mcp.server.mcpserver import Context
from pydantic import Field

from ..formatting.errors import error_payload, format_error
from ..formatting.serializers import prune_empty
from ..runtime.context import deny_if_capped, get_app_context, get_runtime_settings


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
            "create",
            "update",
            "delete",
            "toggle",
            "set_autostart",
            "set_missed_policy",
        ],
        Field(
            description=(
                "Operation to perform: 'list', 'create', 'update', 'delete', 'toggle' (enable/disable), "
                "'set_autostart' (system boot service), or 'set_missed_policy' (global default)."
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
        bool,
        Field(description="Whether to emit a desktop notification when the schedule fires."),
    ] = True,
    ctx: Context[Any, Any] | None = None,
) -> dict[str, Any]:
    """Manage scheduled prompts, missed-run defaults, and daemon boot autostart."""
    app_ctx = get_app_context(ctx)
    rt = await get_runtime_settings(app_ctx, ctx)
    required_op = "schedules.list" if action == "list" else f"schedules.{action}"
    if action == "list":
        if (err := rt.policy.check(required_op, "read-only")) is not None:
            return err
    elif (err := deny_if_capped(rt.policy, required_op)) is not None:
        return err

    backend = app_ctx.backend
    try:
        if action == "list":
            items = await backend.schedules.list()
            settings = await backend.settings.get()
            return {
                "schedules": [_serialize_schedule(s) for s in items],
                "default_missed_policy": settings.default_misfire_policy,
                "autostart_enabled": settings.daemon_start_on_boot,
            }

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
            if not title or not when or not prompt:
                return error_payload(
                    "validation_error",
                    "action='create' requires title, when, and prompt.",
                )
            acc_key: str | None = None
            if account:
                acc = await backend.accounts.resolve(account)
                acc_key = acc.key
                if (err := rt.policy.check(required_op, "read-write", account=acc_key)) is not None:
                    return err
            rec = await backend.schedules.create(
                title,
                when,
                kind=kind or "once",
                misfire_policy=missed_policy,
                account_key=acc_key,
                chat_id=chat_id,
                model=model,
                effort=effort,
                prompt=prompt,
                notify=notify,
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
            fields["name"] = title
        if kind is not None:
            fields["kind"] = kind
        if when is not None:
            fields["expr"] = when
        if prompt is not None:
            fields["prompt"] = prompt
        if account is not None:
            resolved_acc_key = (await backend.accounts.resolve(account)).key
            if (
                err := rt.policy.check(required_op, "read-write", account=resolved_acc_key)
            ) is not None:
                return err
            fields["account_key"] = resolved_acc_key
        if chat_id is not None:
            fields["chat_id"] = chat_id
        if model is not None:
            fields["model"] = model
        if effort is not None:
            fields["effort"] = effort
        if missed_policy is not None:
            fields["misfire_policy"] = missed_policy
        if enabled is not None:
            fields["enabled"] = enabled
        rec = await backend.schedules.update(schedule_id, **fields)
        return {"schedule": _serialize_schedule(rec)}
    except Exception as exc:
        return format_error(exc)
