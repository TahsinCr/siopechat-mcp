"""MCP tool: siope_ask (thin adapter delegating execution to runtime.ask_runner)."""

from __future__ import annotations

from typing import Any, Literal

from mcp.server.mcpserver import Context

from ..formatting.errors import error_payload, format_error
from ..runtime.ask_runner import (
    AskParams,
    PolicyDeniedError,
    cleanup_unsubmitted_chat,
    execute_stream,
    fanout_targets,
    handle_job_action,
    resolve_target_chat,
    resolve_tool,
    submit_job,
)
from ..runtime.context import get_app_context, get_runtime_settings, validate_positive_float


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
    rt = await get_runtime_settings(app_ctx, ctx)
    if account is None and provider is None and chat_id is None and not accounts and not providers:
        account = rt.config.default_account
        provider = rt.config.default_provider
    model = model if model is not None else rt.config.default_model
    effort = effort if effort is not None else rt.config.default_effort
    tool_timeout = tool_timeout if tool_timeout is not None else rt.config.tool_timeout
    include_thinking = include_thinking or rt.config.include_thinking

    for val, name in ((wait_seconds, "wait_seconds"), (tool_timeout, "tool_timeout")):
        if (err_obj := validate_positive_float(val, name)) is not None:
            return err_obj

    if action in ("status", "collect", "cancel"):
        return await handle_job_action(
            app_ctx,
            policy=rt.policy,
            action=action,
            job_id=job_id,
            chat_id=chat_id,
            wait_seconds=wait_seconds,
        )

    if action in ("edit", "retry"):
        if not chat_id or not message_id:
            return error_payload(
                "validation_error",
                f"Both chat_id and message_id are required for action='{action}'.",
            )
        if action == "edit" and (not prompt or not prompt.strip()):
            return error_payload("validation_error", "prompt cannot be empty for action='edit'.")
        if rt.policy.cli_cap in ("deny", "read-only"):
            return rt.policy.check(f"siope_ask({action})", "read-write") or {}
    else:
        if not prompt or not prompt.strip():
            return error_payload("validation_error", "prompt cannot be empty.")
        req_cap = "ephemeral" if temporary else "read-write"
        if rt.policy.cli_cap in ("deny", "read-only") or (
            chat_id is None and req_cap == "read-write" and rt.policy.cli_cap == "ephemeral"
        ):
            return rt.policy.check(f"siope_ask({req_cap})", req_cap) or {}
        try:
            resolve_tool(tool)
        except ValueError as exc:
            return format_error(exc, provider=provider)

    params = AskParams(
        action=action,
        prompt=prompt,
        message_id=message_id,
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
    )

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
                "validation_error", "Cannot combine chat_id with multi-target accounts/providers."
            )
        return await fanout_targets(
            app_ctx,
            policy=rt.policy,
            targets=targets,
            params=params,
            background=background,
            wait_seconds=wait_seconds,
            ctx=ctx,
        )

    backend = app_ctx.backend
    resolved_provider = provider
    created_new = chat_id is None
    created_chat_id: str | None = None
    created_is_temp = temporary
    try:
        acc_info, target_chat_id, is_temp = await resolve_target_chat(
            backend,
            policy=rt.policy,
            action=action,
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
            rec = submit_job(
                app_ctx,
                acc_info=acc_info,
                target_chat_id=target_chat_id,
                is_temporary=is_temp,
                params=params,
                created_new=created_new,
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
                "Response exceeded wait_seconds and continues in background. "
                f"Call siope_ask(action='collect', job_id='{rec.job_id}') later."
            )
            return collected

        async with app_ctx.jobs.account_slot(acc_info.key):
            return await execute_stream(
                app_ctx,
                acc_info=acc_info,
                target_chat_id=target_chat_id,
                is_temporary=is_temp,
                params=params,
                ctx=ctx,
                report=True,
            )
    except PolicyDeniedError as exc:
        return exc.payload
    except Exception as exc:
        if created_chat_id is not None:
            await cleanup_unsubmitted_chat(
                backend,
                created_new=created_new,
                is_temporary=created_is_temp,
                chat_id=created_chat_id,
                exc=exc,
            )
        return format_error(exc, provider=resolved_provider)
