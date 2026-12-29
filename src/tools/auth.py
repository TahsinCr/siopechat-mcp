"""MCP tool: siope_auth (browser cookie import, temporary CDP login, and manual JSON import)."""

from __future__ import annotations

import asyncio
import os
from typing import Annotated, Any, Literal

from mcp.server.mcpserver import Context
from pydantic import Field
from siopechat_backend import BackendError

from ..formatting.errors import error_payload, format_error, sanitize_diagnostic
from ..formatting.serializers import prune_empty, serialize_account
from ..runtime.context import get_app_context, get_runtime_settings, validate_positive_float


async def siope_auth(
    mode: Annotated[
        Literal["cookies", "login", "manual"],
        Field(
            description="'cookies' (browser import), 'login' (interactive browser), or 'manual' (JSON file)."
        ),
    ] = "cookies",
    provider: Annotated[
        str,
        Field(description="Provider ('chatgpt','claude','gemini','grok') or 'all'."),
    ] = "all",
    browser: Annotated[
        str | None,
        Field(description="Browser name (e.g. 'chrome','firefox'); omit for OS default."),
    ] = None,
    profile: Annotated[
        str | None,
        Field(description="Browser profile name; omit for default profile."),
    ] = None,
    label: Annotated[
        str | None,
        Field(description="Optional custom account label."),
    ] = None,
    cookies_path: Annotated[
        str | None,
        Field(description="Path to JSON cookie file (required for mode='manual')."),
    ] = None,
    timeout: Annotated[
        float,
        Field(description="Timeout in seconds for mode='login'."),
    ] = 300.0,
    ctx: Context[Any, Any] | None = None,
) -> dict[str, Any]:
    """Authenticate web AI accounts from browser cookies, interactive login, or JSON file."""
    app_ctx = get_app_context(ctx)
    rt = await get_runtime_settings(app_ctx, ctx)
    if (err := rt.policy.check("siope_auth", "read-write")) is not None:
        return err
    if (err_obj := validate_positive_float(timeout, "timeout")) is not None:
        return err_obj

    backend = app_ctx.backend
    prov_arg = (provider or "all").strip().lower()
    browser_arg = browser.strip().lower() if isinstance(browser, str) and browser.strip() else None
    if browser_arg in ("default", "auto"):
        browser_arg = None
    profile_arg = profile.strip() if isinstance(profile, str) and profile.strip() else None

    try:
        if mode == "login":
            if prov_arg == "all":
                return error_payload(
                    "validation_error",
                    "Interactive login requires a specific provider ('chatgpt', 'claude', 'gemini', 'grok').",
                )
            acc = await backend.accounts.auth_login(
                prov_arg,
                label=(label.strip() if isinstance(label, str) and label.strip() else None),
                browser=browser_arg,
                profile_id=profile_arg,
                timeout_ms=int(timeout * 1000),
            )
            return prune_empty({"mode": "login", "added": [serialize_account(acc)]})

        if mode == "manual":
            if not cookies_path or not cookies_path.strip():
                return error_payload(
                    "validation_error",
                    "cookies_path is required when mode='manual'.",
                )
            if prov_arg == "all":
                return error_payload(
                    "validation_error",
                    "Manual import requires a specific provider ('chatgpt', 'claude', 'gemini', 'grok').",
                )
            info = await backend.accounts.import_cookie_file(
                prov_arg,
                await asyncio.to_thread(os.path.expanduser, cookies_path),
                label=(label or prov_arg).strip() or prov_arg,
            )
            return prune_empty({"mode": "manual", "added": [serialize_account(info)]})

        if mode != "cookies":
            return error_payload("validation_error", f"Unsupported auth mode: {mode}")

        report = await backend.accounts.auth_from_browser(
            prov_arg or "all",
            browser=browser_arg,
            profile_id=profile_arg,
        )
        added = [serialize_account(a) for a in report.added]
        updated = [serialize_account(a) for a in report.updated]
        errors = [sanitize_diagnostic(e.message) for e in report.errors]
        if not added and not updated and errors:
            first = report.errors[0]
            mapped = format_error(
                BackendError(
                    errors[0],
                    code=first.code or "auth_error",
                    provider=first.provider or prov_arg,
                ),
                default_code="auth_error",
                provider=first.provider or prov_arg,
            )
            mapped["error"]["errors"] = errors
            return prune_empty(mapped)

        return prune_empty(
            {
                "mode": "cookies",
                "added": added,
                "updated": updated,
                "errors": errors or None,
            }
        )
    except Exception as exc:
        return format_error(exc, provider=prov_arg)
