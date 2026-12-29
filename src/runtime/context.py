"""Shared MCP tool context resolution, read-only guards, and progress helpers."""

from __future__ import annotations

import asyncio
import contextlib
import math
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from ..config import AccessMode, EffectivePolicy, McpConfig, PolicyManager, RuntimeSettings
from ..formatting.errors import error_payload
from .jobs import AskJobManager

if TYPE_CHECKING:
    from mcp.server.mcpserver import Context
    from siopechat_backend import SiopeBackend


@dataclass(frozen=True, slots=True)
class AppContext:
    """Shared backend lifetime and server policy exposed to MCP tools and resources."""

    backend: SiopeBackend
    jobs: AskJobManager = field(default_factory=AskJobManager)
    policy_manager: PolicyManager | None = None


async def get_runtime_settings(
    app_ctx: AppContext,
    ctx: Context[Any, Any] | None,
) -> RuntimeSettings:
    """Resolve merged global + workspace config and effective policy for the request."""
    if app_ctx.policy_manager is not None:
        return await app_ctx.policy_manager.resolve_for_ctx(ctx)
    return RuntimeSettings(config=McpConfig(), policy=EffectivePolicy())


def deny_if_capped(policy: EffectivePolicy, action: str) -> dict[str, Any] | None:
    """Fail fast if CLI cap or effective policy denies all access."""
    if policy.is_all_denied:
        return policy.check(action, "read-only")
    return None


async def check_chat_access(
    backend: Any,
    policy: EffectivePolicy,
    action: str,
    required: AccessMode,
    chat_id: str,
) -> tuple[dict[str, Any] | None, str | None, str | None]:
    """Resolve a chat's ``(account_key, project_id)`` and return ``(err, account_key, project_id)``."""
    acc_key, proj_id = await resolve_chat_scope(backend, chat_id)
    err = policy.check(action, required, account=acc_key, project_id=proj_id, chat_id=chat_id)
    return err, acc_key, proj_id


async def check_project_access(
    backend: Any,
    policy: EffectivePolicy,
    action: str,
    required: AccessMode,
    project_id: str,
) -> tuple[dict[str, Any] | None, str | None]:
    """Resolve a project's ``account_key`` and return ``(err, account_key)``."""
    acc_key = await resolve_project_scope(backend, project_id)
    err = policy.check(action, required, account=acc_key, project_id=project_id)
    return err, acc_key


async def filter_downloads(
    backend: Any,
    policy: EffectivePolicy,
    records: Any,
) -> list[Any]:
    """Filter download records against account, project, and chat policies."""
    unique_cids = list(
        dict.fromkeys(cid for rec in records if (cid := getattr(rec, "chat_id", None)))
    )
    resolved_scopes = (
        await asyncio.gather(*(resolve_chat_scope(backend, cid) for cid in unique_cids))
        if unique_cids
        else ()
    )
    chat_scopes = dict(zip(unique_cids, resolved_scopes, strict=True))
    visible: list[Any] = []
    for rec in records:
        acc_key = getattr(rec, "account_key", None)
        cid = getattr(rec, "chat_id", None)
        proj_id: str | None = None
        if cid:
            chat_account, proj_id = chat_scopes[cid]
            acc_key = acc_key or chat_account
        if policy.allows("read-only", account=acc_key, project_id=proj_id, chat_id=cid):
            visible.append(rec)
    return visible


async def resolve_chat_scope(backend: Any, chat_id: str | None) -> tuple[str | None, str | None]:
    """Best-effort lookup returning ``(account_key, project_id)`` for a ``chat_id``."""
    if not chat_id:
        return (None, None)
    try:
        chat = await backend.chats.get_summary(chat_id)
    except Exception:
        return (None, None)
    return (getattr(chat, "account_key", None), getattr(chat, "project_id", None))


async def resolve_project_scope(backend: Any, project_id: str | None) -> str | None:
    """Best-effort lookup returning ``account_key`` for a ``project_id``."""
    if not project_id:
        return None
    try:
        proj = await backend.projects.get(project_id)
    except Exception:
        return None
    return getattr(proj, "account_key", None)


_FALLBACK_KEY = "_siope_app_context"


def attach_fallback_context(server: Any, app_ctx: AppContext) -> None:
    """Attach an in-process fallback AppContext when running direct `call_tool` tests."""
    setattr(server, _FALLBACK_KEY, app_ctx)


def get_app_context(
    ctx: Context[Any, Any] | None, *, fallback: AppContext | None = None
) -> AppContext:
    """Resolve AppContext from active request lifespan or injected test fallback."""
    if ctx is not None:
        with contextlib.suppress(AttributeError, ValueError):
            req_ctx = ctx.request_context
            lifespan_ctx = getattr(req_ctx, "lifespan_context", None)
            if isinstance(lifespan_ctx, AppContext):
                return lifespan_ctx
        if fallback is None:
            with contextlib.suppress(AttributeError, ValueError):
                fallback = getattr(ctx.mcp_server, _FALLBACK_KEY, None)
    if isinstance(fallback, AppContext):
        return fallback
    raise RuntimeError("SiopeChat MCP backend context is not initialized")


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
