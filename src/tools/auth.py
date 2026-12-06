"""MCP tool: siope_auth (browser cookie import, temporary CDP login, and manual JSON import)."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

from mcp.server.mcpserver import Context

from ..formatting.errors import error_payload, format_error
from ..formatting.serializers import prune_empty, serialize_account
from ..runtime.context import get_app_context, get_runtime_settings, validate_positive_float


async def siope_auth(
    mode: Literal["cookies", "login", "manual"] = "cookies",
    provider: str = "all",
    browser: str | None = None,
    profile: str | None = None,
    label: str | None = None,
    cookies_path: str | None = None,
    timeout: float = 300.0,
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
            res = await backend.accounts.auth_with_login(
                prov_arg,
                browser=browser_arg,
                timeout=timeout,
            )
            return prune_empty(
                {
                    "mode": "login",
                    "added": [serialize_account(a) for a in res.get("added", ())],
                    "updated": [serialize_account(a) for a in res.get("updated", ())],
                }
            )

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
            info = await backend.accounts.add_from_cookies(
                prov_arg,
                Path(cookies_path).expanduser(),
                label=(label or prov_arg).strip() or prov_arg,
            )
            return prune_empty({"mode": "manual", "added": [serialize_account(info)]})

        if mode != "cookies":
            return error_payload("validation_error", f"Unsupported auth mode: {mode}")

        res = await backend.accounts.auth_from_browser(
            prov_arg or "all",
            browser=browser_arg,
            profile=profile_arg,
        )
        added = [serialize_account(a) for a in res.get("added", ())]
        updated = [serialize_account(a) for a in res.get("updated", ())]
        raw_errors = list(res.get("errors", ()))
        if not added and not updated and raw_errors:
            first = raw_errors[0]
            first_exc = first if isinstance(first, Exception) else RuntimeError(str(first))
            mapped = format_error(first_exc, default_code="auth_error", provider=prov_arg)
            mapped["error"]["errors"] = [str(e) for e in raw_errors]
            return prune_empty(mapped)

        return prune_empty(
            {
                "mode": "cookies",
                "added": added,
                "updated": updated,
                "errors": raw_errors or None,
            }
        )
    except Exception as exc:
        return format_error(exc, provider=prov_arg)
