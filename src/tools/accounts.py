"""MCP tool: siope_accounts (list, models, sync, verify, rename, enable, disable, delete)."""

from __future__ import annotations

import asyncio
from typing import Annotated, Any, Literal

from mcp.server.mcpserver import Context
from pydantic import Field

from ..formatting.errors import error_payload, format_error
from ..formatting.serializers import prune_empty, serialize_account, serialize_model
from ..runtime.context import deny_if_capped, get_app_context, get_runtime_settings


async def siope_accounts(
    action: Annotated[
        Literal[
            "list",
            "models",
            "browser_profiles",
            "sync",
            "verify",
            "rename",
            "preferences",
            "enable",
            "disable",
            "delete",
        ],
        Field(
            description=(
                "'list', 'models' (catalog), 'browser_profiles', 'sync', 'verify', 'rename', "
                "'preferences', 'enable', 'disable', or 'delete'."
            )
        ),
    ] = "list",
    account: Annotated[
        str | None,
        Field(description="Account key/label (e.g. 'chatgpt:main'); omit for all accounts."),
    ] = None,
    new_label: Annotated[
        str | None,
        Field(description="New label for action='rename'."),
    ] = None,
    default_model: Annotated[
        str | None,
        Field(description="Default model ID for action='preferences'."),
    ] = None,
    default_effort: Annotated[
        str | None,
        Field(description="Default reasoning effort for action='preferences'."),
    ] = None,
    force_refresh: Annotated[
        bool,
        Field(description="Force remote refresh for action='models'."),
    ] = False,
    temporary: Annotated[
        bool,
        Field(
            description=(
                "Filter action='models' to models compatible with temporary chats. "
                "ChatGPT tip: prefer instant chatmode models (e.g. 'gpt-6-2-instant') to save quota."
            )
        ),
    ] = False,
    project_only: Annotated[
        bool,
        Field(
            description=(
                "Filter action='models' to models compatible with project-only memory chats."
            )
        ),
    ] = False,
    project_id: Annotated[
        str | None,
        Field(
            description=(
                "Optional project ID for action='models' to infer project_only filtering from memory_scope."
            )
        ),
    ] = None,
    browser: Annotated[
        str | None,
        Field(description="Optional browser filter for action='browser_profiles'."),
    ] = None,
    fields: Annotated[
        list[str] | None,
        Field(description="Optional item keys to keep for token savings."),
    ] = None,
    ctx: Context[Any, Any] | None = None,
) -> dict[str, Any]:
    """Manage accounts, fetch models, set default preferences, verify sessions, and sync metadata."""
    app_ctx = get_app_context(ctx)
    rt = await get_runtime_settings(app_ctx, ctx)
    if (err := deny_if_capped(rt.policy, f"accounts.{action}")) is not None:
        return err

    backend = app_ctx.backend
    resolved_provider: str | None = None
    try:
        if action == "list":
            if account:
                acc = await backend.accounts.resolve(account)
                resolved_provider = acc.provider
                if (
                    err := rt.policy.check("accounts.list", "read-only", account=acc.key)
                ) is not None:
                    return err
                return {"accounts": [serialize_account(acc, fields=fields)]}
            accounts = [
                a
                for a in await backend.accounts.list()
                if rt.policy.allows("read-only", account=a.key)
            ]
            out: dict[str, Any] = {
                "accounts": [serialize_account(a, fields=fields) for a in accounts]
            }
            hello = getattr(backend, "server_hello", None)
            if isinstance(hello, dict) and hello:
                notice = hello.get("update_notice")
                daemon_meta: dict[str, Any] = {
                    "version": hello.get("daemon_version"),
                    "state": hello.get("state"),
                }
                if isinstance(notice, dict) and notice.get("update_available"):
                    daemon_meta["update_available"] = notice.get("latest_version")
                out["daemon"] = prune_empty(daemon_meta)
            return out

        if action == "browser_profiles":
            browser_arg = browser.strip().lower() if browser and browser.strip() else None
            profiles = await backend.accounts.list_browser_profiles(browser_arg)
            return {
                "profiles": [
                    prune_empty(
                        {
                            "family": p.family,
                            "browser": p.browser,
                            "profile_id": p.profile_id,
                            "profile_name": p.profile_name,
                            "cookie_backend": p.cookie_backend,
                            "is_default": p.is_default,
                        }
                    )
                    for p in profiles
                ]
            }

        if action == "models":
            if account:
                acc = await backend.accounts.resolve(account)
                resolved_provider = acc.provider
                if (
                    err := rt.policy.check("accounts.models", "read-only", account=acc.key)
                ) is not None:
                    return err
                targets = (acc,)
            else:
                targets = tuple(
                    a
                    for a in await backend.accounts.list()
                    if a.enabled and rt.policy.allows("read-only", account=a.key)
                )
            if not targets:
                return {
                    "models_by_account": {},
                    "hint": "Connect an account with siope_auth first (or check siope://policy).",
                }

            effective_project_only = project_only
            if project_id and not effective_project_only:
                proj = await backend.projects.get(project_id)
                if (
                    err := rt.policy.check(
                        "accounts.models",
                        "read-only",
                        account=proj.account_key,
                        project_id=proj.id,
                    )
                ) is not None:
                    return err
                effective_project_only = bool(
                    getattr(proj, "project_only", False)
                    or getattr(proj, "memory_scope", None) == "project_only"
                )

            async def _fetch(key: str) -> Any:
                return await backend.models.list(
                    key,
                    force_refresh=force_refresh,
                    temporary=temporary,
                    project_only=effective_project_only,
                )

            outcomes = await asyncio.gather(
                *(_fetch(t.key) for t in targets), return_exceptions=True
            )
            catalog: dict[str, Any] = {}
            errors: list[dict[str, Any]] = []
            for acc_info, outcome in zip(targets, outcomes, strict=True):
                if isinstance(outcome, asyncio.CancelledError):
                    raise outcome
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
                resolved_provider = acc.provider
                if (
                    err := rt.policy.check("accounts.sync", "read-write", account=acc.key)
                ) is not None:
                    return err
                res = await backend.sync_account(acc.key)
                return {
                    "synced": {
                        acc.key: {
                            "chats_changed": res.chats_changed,
                            "projects_synced": res.projects_synced,
                            "models_synced": res.models_synced,
                        }
                    }
                }
            enabled = [a for a in await backend.accounts.list() if a.enabled]
            allowed = [a for a in enabled if rt.policy.allows("read-write", account=a.key)]
            if not allowed:
                if enabled:
                    return rt.policy.check(
                        "accounts.sync", "read-write", account=enabled[0].key
                    ) or {"synced": {}}
                return {"synced": {}}
            if len(allowed) == len(enabled) and rt.policy.cli_cap == "read-write":
                all_res = await backend.sync_all()
                return {
                    "synced": {
                        k: {
                            "chats_changed": v.chats_changed,
                            "projects_synced": v.projects_synced,
                            "models_synced": v.models_synced,
                        }
                        for k, v in all_res.items()
                    }
                }
            synced_pairs = await asyncio.gather(*(backend.sync_account(a.key) for a in allowed))
            return {
                "synced": {
                    a.key: {
                        "chats_changed": res.chats_changed,
                        "projects_synced": res.projects_synced,
                        "models_synced": res.models_synced,
                    }
                    for a, res in zip(allowed, synced_pairs, strict=True)
                }
            }

        acc = await backend.accounts.resolve(account or rt.config.default_account)
        resolved_provider = acc.provider
        if (
            err := rt.policy.check(f"accounts.{action}", "read-write", account=acc.key)
        ) is not None:
            return err
        if action == "verify":
            res = await backend.accounts.verify(acc.key)
            return prune_empty(
                {
                    "account": serialize_account(res.account, fields=fields),
                    "refreshed": bool(res.refreshed),
                    "method": res.method,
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
