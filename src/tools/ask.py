"""MCP tool: siope_ask (thin adapter delegating execution to runtime.ask_runner)."""

from __future__ import annotations

from dataclasses import replace
from typing import Annotated, Any, Literal

from mcp.server.mcpserver import Context
from pydantic import Field

from ..formatting.errors import error_payload, format_error
from ..runtime.ask_runner import (
    AskParams,
    PolicyDeniedError,
    cleanup_unsubmitted_chat,
    execute_stream,
    fanout_targets,
    handle_job_action,
    resolve_model_for_context,
    resolve_new_account,
    resolve_target_chat,
    resolve_tool,
    submit_job,
)
from ..runtime.context import get_app_context, get_runtime_settings, validate_positive_float


def _validate_ask_request(
    policy: Any,
    *,
    action: Literal["send", "edit", "retry"],
    prompt: str,
    chat_id: str | None,
    message_id: str | None,
    tool: str | None,
    attachments: list[str] | None,
    temporary: bool,
    provider: str | None,
) -> dict[str, Any] | None:
    if action in ("edit", "retry"):
        if not chat_id or not message_id:
            return error_payload(
                "validation_error",
                f"Both chat_id and message_id are required for action='{action}'.",
            )
        if action == "edit" and (not prompt or not prompt.strip()):
            return error_payload("validation_error", "prompt cannot be empty for action='edit'.")
        if tool is not None and tool.strip().lower() not in ("", "none"):
            return error_payload(
                "validation_error",
                f"tool is not supported for action='{action}'. Use action='send' instead.",
            )
        if attachments:
            return error_payload(
                "validation_error",
                f"attachments are not supported for action='{action}'. Use action='send' instead.",
            )
        if policy.cli_cap in ("deny", "read-only"):
            return policy.check(f"siope_ask({action})", "read-write") or {}
        return None

    if not prompt or not prompt.strip():
        return error_payload("validation_error", "prompt cannot be empty.")
    req_cap = "ephemeral" if temporary else "read-write"
    if policy.cli_cap in ("deny", "read-only") or (
        chat_id is None and req_cap == "read-write" and policy.cli_cap == "ephemeral"
    ):
        return policy.check(f"siope_ask({req_cap})", req_cap) or {}
    try:
        resolve_tool(tool)
    except ValueError as exc:
        return format_error(exc, provider=provider)
    return None


async def _run_single_target(
    app_ctx: Any,
    *,
    policy: Any,
    params: AskParams,
    action: str,
    chat_id: str | None,
    account: str | None,
    provider: str | None,
    background: bool,
    wait_seconds: float | None,
    ctx: Context[Any, Any] | None,
) -> dict[str, Any]:
    backend = app_ctx.backend
    resolved_provider = provider
    created_new = chat_id is None
    created_chat_id: str | None = None
    created_is_temp = params.temporary
    try:
        if chat_id is None:
            acc_info = await resolve_new_account(
                backend,
                policy=policy,
                account=account,
                provider=provider,
                project_id=params.project_id,
                temporary=params.temporary,
            )
            resolved_provider = acc_info.provider
            resolved_model, model_warning = await resolve_model_for_context(
                backend,
                acc_info=acc_info,
                project_id=params.project_id,
                temporary=params.temporary,
                model=params.model,
                explicit_model=params.explicit_model,
            )
            created = await backend.chats.create(
                acc_info.key, project_id=params.project_id, temporary=params.temporary
            )
            target_chat_id = created.id
            is_temp = params.temporary
        else:
            acc_info, target_chat_id, is_temp, effective_project_id = await resolve_target_chat(
                backend,
                policy=policy,
                action=action,
                chat_id=chat_id,
                account=account,
                provider=provider,
                project_id=params.project_id,
                temporary=params.temporary,
            )
            resolved_provider = acc_info.provider
            resolved_model, model_warning = await resolve_model_for_context(
                backend,
                acc_info=acc_info,
                project_id=effective_project_id,
                temporary=is_temp,
                model=params.model,
                explicit_model=params.explicit_model,
            )
        created_chat_id = target_chat_id
        created_is_temp = is_temp
        run_params = (
            replace(params, model=resolved_model) if resolved_model != params.model else params
        )
        init_warnings = (model_warning,) if model_warning else ()

        if background or wait_seconds is not None:
            rec = submit_job(
                app_ctx,
                acc_info=acc_info,
                target_chat_id=target_chat_id,
                is_temporary=is_temp,
                params=run_params,
                created_new=created_new,
                initial_warnings=init_warnings,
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
            if collected.get("status") == "cancelled":
                return collected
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
                params=run_params,
                ctx=ctx,
                report=True,
                initial_warnings=init_warnings,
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


async def siope_ask(
    prompt: Annotated[
        str,
        Field(description="Message text to send (required for send/edit)."),
    ] = "",
    action: Annotated[
        Literal["send", "edit", "retry", "cancel", "status", "collect"],
        Field(
            description="'send', 'edit', 'retry', 'cancel', 'status', or 'collect' (background jobs)."
        ),
    ] = "send",
    chat_id: Annotated[
        str | None,
        Field(
            description="Existing chat ID to continue/edit/retry/cancel; omit to start a new chat."
        ),
    ] = None,
    message_id: Annotated[
        str | None,
        Field(description="Target message ID (required for edit/retry)."),
    ] = None,
    job_id: Annotated[
        str | None,
        Field(description="Background job ID (required for status/collect/cancel)."),
    ] = None,
    account: Annotated[
        str | None,
        Field(description="Single target account key/label (e.g. 'gemini:gemini')."),
    ] = None,
    provider: Annotated[
        str | None,
        Field(description="Single target provider ('chatgpt','claude','gemini','grok')."),
    ] = None,
    accounts: Annotated[
        list[str] | None,
        Field(description="Multiple account keys for parallel fan-out."),
    ] = None,
    providers: Annotated[
        list[str] | None,
        Field(description="Multiple providers for parallel fan-out."),
    ] = None,
    project_id: Annotated[
        str | None,
        Field(description="Project ID to place a new chat into."),
    ] = None,
    model: Annotated[
        str | None,
        Field(
            description=(
                "Model ID (see siope_accounts action='models'); omit for default. "
                "ChatGPT tip: prefer instant models (e.g. 'gpt-6-2-instant') to save work-mode quota."
            )
        ),
    ] = None,
    effort: Annotated[
        str | None,
        Field(
            description="Reasoning effort (e.g. 'standard','medium','extended'); omit for default."
        ),
    ] = None,
    tool: Annotated[
        Literal["none", "web", "research", "image"] | None,
        Field(description="Provider tool mode: 'none', 'web', 'research', or 'image'."),
    ] = None,
    attachments: Annotated[
        list[str] | None,
        Field(description="Local file paths to upload with the prompt."),
    ] = None,
    temporary: Annotated[
        bool,
        Field(description="Use an ephemeral/temporary chat (not saved to history)."),
    ] = False,
    background: Annotated[
        bool,
        Field(description="Run asynchronously and return a job_id immediately."),
    ] = False,
    wait_seconds: Annotated[
        float | None,
        Field(description="Max seconds to wait before handing off to a background job_id."),
    ] = None,
    include_thinking: Annotated[
        bool | None,
        Field(description="Include reasoning text. Omit to use the workspace default."),
    ] = None,
    include_sources: Annotated[
        bool,
        Field(description="Include web citation links in the reply."),
    ] = True,
    include_source_snippets: Annotated[
        bool,
        Field(description="Include citation snippet text."),
    ] = False,
    tool_timeout: Annotated[
        float | None,
        Field(description="Per-request timeout in seconds."),
    ] = None,
    ctx: Context[Any, Any] | None = None,
) -> dict[str, Any]:
    """Prompt WebAI providers (foreground, parallel, or background), edit/retry/cancel, or collect jobs."""
    app_ctx = get_app_context(ctx)
    rt = await get_runtime_settings(app_ctx, ctx)
    if (
        account is None
        and provider is None
        and chat_id is None
        and accounts is None
        and providers is None
    ):
        account = rt.config.default_account
        provider = rt.config.default_provider
    explicit_model = model is not None
    model = model if model is not None else rt.config.default_model
    effort = effort if effort is not None else rt.config.default_effort
    tool_timeout = tool_timeout if tool_timeout is not None else rt.config.tool_timeout
    if include_thinking is None:
        include_thinking = rt.config.include_thinking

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

    if (
        err_obj := _validate_ask_request(
            rt.policy,
            action=action,
            prompt=prompt,
            chat_id=chat_id,
            message_id=message_id,
            tool=tool,
            attachments=attachments,
            temporary=temporary,
            provider=provider,
        )
    ) is not None:
        return err_obj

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
        explicit_model=explicit_model,
    )

    if accounts is not None or providers is not None:
        targets = list(
            dict.fromkeys(
                [(value.strip(), None) for value in accounts or () if value.strip()]
                + [(None, value.strip()) for value in providers or () if value.strip()]
            )
        )
        if not targets:
            return error_payload("validation_error", "Provide at least one account or provider.")
        if account is not None or provider is not None:
            return error_payload(
                "validation_error", "Use account/provider or accounts/providers for targeting."
            )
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

    return await _run_single_target(
        app_ctx,
        policy=rt.policy,
        params=params,
        action=action,
        chat_id=chat_id,
        account=account,
        provider=provider,
        background=background,
        wait_seconds=wait_seconds,
        ctx=ctx,
    )
