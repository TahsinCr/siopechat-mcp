"""MCP tool: siope_accounts (list, models, sync, verify, rename, enable, disable, delete)."""

from __future__ import annotations

import asyncio
from typing import Any, Literal

from mcp.server.mcpserver import Context

from ..errors import error_payload, format_error
from ..serializers import prune_empty, serialize_account, serialize_model
from ._common import get_app_context, read_only_error

_READ_ONLY_ACTIONS = frozenset({"list", "models"})


async def siope_accounts(
    action: Literal[
        "list", "models", "sync", "verify", "rename", "preferences", "enable", "disable", "delete"
    ] = "list",
    account: str | None = None,
    new_label: str | None = None,
    default_model: str | None = None,
    default_effort: str | None = None,
    force_refresh: bool = False,
    fields: list[str] | None = None,
    ctx: Context[Any, Any] | None = None,
) -> dict[str, Any]:
    """Manage accounts, fetch models, set default preferences, verify sessions, and sync metadata."""
    app_ctx = get_app_context(ctx)
    if app_ctx.read_only and action not in _READ_ONLY_ACTIONS:
        return read_only_error(f"accounts.{action}")

    backend = app_ctx.backend
    resolved_provider: str | None = None
    try:
        if action == "list":
            if account:
                acc = await backend.accounts.resolve(account)
                resolved_provider = acc.provider
                return {"accounts": [serialize_account(acc, fields=fields)]}
            accounts = await backend.accounts.list()
            return {"accounts": [serialize_account(a, fields=fields) for a in accounts]}

        if action == "models":
            if account:
                targets = (await backend.accounts.resolve(account),)
            else:
                targets = tuple(a for a in await backend.accounts.list() if a.enabled)
            if not targets:
                return {
                    "models_by_account": {},
                    "hint": "Connect an account with siope_auth first.",
                }

            async def _fetch(key: str) -> Any:
                return await backend.models.list(key, force_refresh=force_refresh)

            outcomes = await asyncio.gather(
                *(_fetch(t.key) for t in targets), return_exceptions=True
            )
            catalog: dict[str, Any] = {}
            errors: list[dict[str, Any]] = []
            for acc_info, outcome in zip(targets, outcomes, strict=True):
                if isinstance(outcome, Exception):
                    err = format_error(outcome, provider=acc_info.provider)["error"]
                    err["account"] = acc_info.key
                    errors.append(err)
                else:
                    catalog[acc_info.key] = [serialize_model(m, fields=fields) for m in outcome]
            return prune_empty({"models_by_account": catalog, "errors": errors or None})

        if action == "sync":
            if account:
                acc = await backend.accounts.resolve(account)
                res = await backend.sync_account(acc.key)
                return {"synced": {acc.key: res}}
            all_res = await backend.sync_all()
            return {"synced": all_res}

        acc = await backend.accounts.resolve(account)
        resolved_provider = acc.provider
        if action == "verify":
            res = await backend.accounts.verify(acc.key)
            return prune_empty(
                {
                    "account": serialize_account(res["account"], fields=fields),
                    "refreshed": bool(res.get("refreshed")),
                    "method": res.get("method"),
                }
            )
        if action == "rename":
            if not new_label or not new_label.strip():
                return error_payload("validation_error", "new_label is required for rename.")
            updated = await backend.accounts.rename(acc.key, new_label)
            return {"account": serialize_account(updated, fields=fields)}
        if action == "preferences":
            if default_model is None and default_effort is None:
                return error_payload(
                    "validation_error",
                    "default_model or default_effort is required for preferences.",
                )
            updated = await backend.accounts.set_preferences(
                acc.key,
                default_model=default_model,
                default_effort=default_effort,
            )
            return {"account": serialize_account(updated, fields=fields)}
        if action == "enable":
            return {
                "account": serialize_account(
                    await backend.accounts.set_enabled(acc.key, True), fields=fields
                )
            }
        if action == "disable":
            return {
                "account": serialize_account(
                    await backend.accounts.set_enabled(acc.key, False), fields=fields
                )
            }
        if action == "delete":
            await backend.accounts.remove(acc.key)
            return {"deleted": acc.key}

        return error_payload("validation_error", f"Unsupported action: {action}")
    except Exception as exc:
        return format_error(exc, provider=resolved_provider)
