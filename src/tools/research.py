"""MCP tool: siope_research (Deep Research plan start, status, pause, cancel, wait)."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from mcp.server.mcpserver import Context
from pydantic import Field

from ..formatting.errors import error_payload, format_error
from ..formatting.serializers import prune_empty, serialize_research
from ..runtime.context import (
    check_chat_access,
    get_app_context,
    get_runtime_settings,
    safe_progress,
    validate_positive_float,
)


async def siope_research(
    action: Annotated[
        Literal["start", "status", "pause", "cancel", "wait"],
        Field(description="'start', 'status', 'pause', 'cancel', or 'wait'."),
    ] = "status",
    chat_id: Annotated[
        str,
        Field(description="Chat ID containing the Deep Research message."),
    ] = "",
    message_id: Annotated[
        str,
        Field(description="Assistant message ID with the Deep Research plan."),
    ] = "",
    timeout: Annotated[
        float,
        Field(description="Max seconds to wait for action='wait'."),
    ] = 300.0,
    ctx: Context[Any, Any] | None = None,
) -> dict[str, Any]:
    """Control or inspect Deep Research execution on a target response message."""
    app_ctx = get_app_context(ctx)
    rt = await get_runtime_settings(app_ctx, ctx)
    if not chat_id or not message_id:
        return error_payload("validation_error", "Both chat_id and message_id are required.")
    if (err_obj := validate_positive_float(timeout, "timeout")) is not None:
        return err_obj

    backend = app_ctx.backend
    req_mode = "read-only" if action == "status" else "read-write"
    err, _, _ = await check_chat_access(backend, rt.policy, f"research.{action}", req_mode, chat_id)
    if err is not None:
        return err
    try:
        if action == "status":
            win = await backend.chats.get_messages(chat_id)
            target = next((m for m in win.messages if m.id == message_id), None)
            if target is None:
                return error_payload("message_not_found", f"Unknown message: {message_id}")
            return prune_empty(
                {
                    "chat_id": chat_id,
                    "message_id": message_id,
                    "research": serialize_research(target.research),
                }
            )

        if action == "wait":
            await safe_progress(ctx, 0.0, None, "waiting for deep research")
            rec = await backend.messages.wait_research(chat_id, message_id, timeout=timeout)
            await safe_progress(ctx, 1.0, 1.0, "deep research settled")
        elif action == "start":
            rec = await backend.messages.start_research(chat_id, message_id)
        elif action == "pause":
            rec = await backend.messages.pause_research(chat_id, message_id)
        elif action == "cancel":
            rec = await backend.messages.cancel_research(chat_id, message_id)
        else:
            return error_payload("validation_error", f"Unsupported action: {action}")

        return prune_empty(
            {
                "chat_id": chat_id,
                "message_id": message_id,
                "research": serialize_research(rec),
            }
        )
    except Exception as exc:
        return format_error(exc)
