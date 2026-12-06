"""Shared MCP tool context resolution, read-only guards, and progress helpers."""

from __future__ import annotations

import contextlib
import math
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from ..errors import error_payload
from ..jobs import AskJobManager

if TYPE_CHECKING:
    from mcp.server.mcpserver import Context
    from siopechat_backend import SiopeBackend


@dataclass(frozen=True, slots=True)
class AppContext:
    """Shared backend lifetime and server policy exposed to MCP tools and resources."""

    backend: SiopeBackend
    read_only: bool = False
    jobs: AskJobManager = field(default_factory=AskJobManager)


_FALLBACK_KEY = "_siope_app_context"


def attach_fallback_context(server: Any, app_ctx: AppContext) -> None:
    """Attach an in-process fallback AppContext when running direct `call_tool` tests."""
    setattr(server, _FALLBACK_KEY, app_ctx)


def get_app_context(ctx: Context[Any, Any] | None) -> AppContext:
    """Resolve AppContext from active request lifespan or injected test fallback."""
    if ctx is not None:
        with contextlib.suppress(AttributeError, ValueError):
            req_ctx = ctx.request_context
            lifespan_ctx = getattr(req_ctx, "lifespan_context", None)
            if isinstance(lifespan_ctx, AppContext):
                return lifespan_ctx
        mcp_srv = getattr(ctx, "mcp_server", None)
        if mcp_srv is not None:
            fb = getattr(mcp_srv, _FALLBACK_KEY, None)
            if isinstance(fb, AppContext):
                return fb
    raise RuntimeError("SiopeChat MCP backend context is not initialized")


def read_only_error(action: str) -> dict[str, Any]:
    """Return consistent structured error when a mutation runs in read-only mode."""
    return error_payload(
        "read_only_mode",
        f"Action '{action}' is disabled while siopechat-mcp runs with --read-only.",
        hint="Restart without --read-only to enable persistent mutations.",
    )


async def safe_progress(
    ctx: Context[Any, Any] | None,
    progress: float,
    total: float | None = None,
    message: str | None = None,
) -> None:
    """Emit MCP progress without failing if client lacks an active progress token."""
    if ctx is None:
        return
    with contextlib.suppress(Exception):
        await ctx.report_progress(progress, total, message)


def validate_positive_float(value: float | None, name: str) -> dict[str, Any] | None:
    """Return a validation error payload if an optional timeout/float is non-positive or invalid."""
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return error_payload("validation_error", f"{name} must be a finite positive number.")
    if value <= 0:
        return error_payload("validation_error", f"{name} must be greater than 0.")
    return None


def validate_positive_int(value: int | None, name: str) -> dict[str, Any] | None:
    """Return a validation error payload if an optional int bound is not an int >= 1."""
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        return error_payload("validation_error", f"{name} must be >= 1.")
    return None
