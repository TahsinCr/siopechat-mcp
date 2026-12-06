"""MCP tool: siope_research (Deep Research plan start, status, pause, cancel, wait)."""

from __future__ import annotations

from typing import Any, Literal

from mcp.server.mcpserver import Context

from ..errors import error_payload, format_error
from ..serializers import prune_empty, serialize_research
from ._common import get_app_context, read_only_error, safe_progress, validate_positive_float


async def siope_research(
    action: Literal["start", "status", "pause", "cancel", "wait"] = "status",
    chat_id: str = "",
    message_id: str = "",
    timeout: float = 300.0,
    ctx: Context[Any, Any] | None = None,
) -> dict[str, Any]:
    """Control or inspect Deep Research execution on a target response message."""
    app_ctx = get_app_context(ctx)
    if app_ctx.read_only and action != "status":
        return read_only_error(f"research.{action}")
    if not chat_id or not message_id:
        return error_payload("validation_error", "Both chat_id and message_id are required.")
    if (err_obj := validate_positive_float(timeout, "timeout")) is not None:
        return err_obj

    backend = app_ctx.backend
    try:
        if action == "status":
            msgs, _ = await backend.chats.get_messages(chat_id)
            target = next((m for m in msgs if m.id == message_id), None)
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
