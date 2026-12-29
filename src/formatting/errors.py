"""Structured, secret-safe error translation for SiopeChat MCP tools (v2 RPC-only)."""

from __future__ import annotations

import math
import re
from typing import Any

from siopechat_backend import (
    AccountAuthError,
    AudioError,
    BackendError,
    DuplicateSessionError,
    NotFoundError,
    ProfileError,
    RateLimitedError,
    UnsupportedFeatureError,
    ValidationError,
)

_SECRET_HEADER_RE = re.compile(
    r"(?i)\b(authorization|cookie|set-cookie|x-api-key)[\"']?[ \t]*[:=][^\r\n]*"
)
_BEARER_RE = re.compile(r"(?i)\bbearer[ \t]+[A-Za-z0-9._\-+/=]{12,}")
_MAX_ERROR_CHARS = 600


def sanitize_diagnostic(message: str) -> str:
    cleaned = _SECRET_HEADER_RE.sub(r"\1=[REDACTED]", message)
    cleaned = _BEARER_RE.sub("Bearer [REDACTED]", cleaned)
    if len(cleaned) > _MAX_ERROR_CHARS:
        return cleaned[: _MAX_ERROR_CHARS - 1] + "…"
    return cleaned


def _positive_finite(value: Any) -> float | None:
    if (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
        and value > 0
    ):
        return float(value)
    return None


def _provider_extra(exc: Exception, provider: str | None) -> dict[str, Any]:
    return {
        "provider": getattr(exc, "provider", None) or provider,
        "message_submitted": getattr(exc, "message_submitted", None),
    }


def error_payload(
    code: str,
    message: str,
    *,
    hint: str | None = None,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build a compact structured error dictionary without empty fields."""
    err: dict[str, Any] = {"code": code, "message": sanitize_diagnostic(message)}
    if hint:
        err["hint"] = hint
    if extra:
        err.update({k: v for k, v in extra.items() if v is not None})
    return {"error": err}


def _format_profile_or_auth_error(
    exc: Exception, msg: str, low: str, target_prov: str
) -> dict[str, Any] | None:
    """Match browser profile locks, decryption, missing sessions, or CDP login failures."""
    if any(
        tok in low
        for tok in (
            "profile file was denied",
            "used by another process",
            "profile_permission",
            "permission denied",
        )
    ):
        return error_payload(
            "auth_profile_locked",
            msg,
            hint=(
                "Ask the user to close the browser completely (including background and system tray "
                "processes) and retry siope_auth."
            ),
        )
    if any(tok in low for tok in ("could not decrypt", "decrypt", "dpapi", "app-bound")):
        return error_payload(
            "auth_v20_encrypted",
            msg,
            hint=(
                f"Call siope_auth(mode='login', provider='{target_prov}') and ask the user to "
                "sign in in the temporary browser window."
            ),
        )
    if "close the browser and try again" in low:
        return error_payload(
            "auth_profile_locked",
            msg,
            hint="Close the browser completely so its cookie database is unlocked, then retry siope_auth.",
        )
    if "keyring" in low:
        return error_payload(
            getattr(exc, "code", "auth_keyring_error"),
            msg,
            hint=f"Unlock the system keyring or use siope_auth(mode='login', provider='{target_prov}').",
        )
    if any(
        tok in low
        for tok in (
            "no supported chromium browser executable found",
            "wp_browser_bin",
            "browser executable not found",
        )
    ):
        return error_payload(
            "auth_browser_not_found",
            msg,
            hint=(
                "Install a Chromium-based browser (Chrome, Edge, Brave, Chromium) or set "
                "WP_BROWSER_BIN to the browser executable path, or use siope_auth(mode='manual', ...)."
            ),
        )
    if any(
        tok in low
        for tok in ("browser profile was not found", "no active provider session was found")
    ):
        return error_payload(
            getattr(exc, "code", "auth_session_not_found"),
            msg,
            hint=(
                f"Sign in to the provider in a browser or call siope_auth(mode='login', provider='{target_prov}') "
                "or siope_auth(mode='manual', ...)."
            ),
        )
    if isinstance(exc, ProfileError):
        return error_payload(
            exc.code,
            msg,
            hint=(
                f"Try siope_auth(mode='login', provider='{target_prov}') or import cookies via "
                "siope_auth(mode='manual', ...)."
            ),
        )
    return None


_SIMPLE_EXCEPTION_MAP: tuple[
    tuple[type[BaseException] | tuple[type[BaseException], ...], str, str | None], ...
] = (
    (
        (NotFoundError, ValidationError, UnsupportedFeatureError, AudioError),
        "",
        None,
    ),
    (ValueError, "validation_error", None),
    (
        FileNotFoundError,
        "file_not_found",
        "Verify that the local file path exists and is readable.",
    ),
    (PermissionError, "permission_denied", None),
    (
        TimeoutError,
        "timeout",
        "The operation timed out. Retry or use background=True / wait_seconds with siope_ask.",
    ),
    (OSError, "io_error", None),
)


def format_error(
    exc: Exception,
    *,
    default_code: str = "backend_error",
    provider: str | None = None,
) -> dict[str, Any]:
    """Translate SiopeChat Backend v2 RPC and OS exceptions into concise MCP errors."""
    msg = sanitize_diagnostic(str(exc).strip() or exc.__class__.__name__)
    low = msg.lower()
    target_prov = provider if provider and provider != "all" else "<provider>"

    if isinstance(exc, DuplicateSessionError):
        return error_payload(
            exc.code,
            msg,
            hint=(
                f"Existing account '{exc.existing_account_key}' already holds this session. "
                "Use siope_auth(mode='cookies') to refresh or switch accounts directly."
            ),
            extra={"existing_account_key": exc.existing_account_key},
        )

    if (profile_err := _format_profile_or_auth_error(exc, msg, low, target_prov)) is not None:
        return profile_err

    if isinstance(exc, RateLimitedError):
        delay = _positive_finite(getattr(exc, "retry_after", None))
        wait_hint = (
            f"Wait {delay:g} seconds before retrying" if delay else "Wait briefly before retrying"
        )
        extra = _provider_extra(exc, provider)
        extra["retry_after"] = delay
        return error_payload(
            exc.code,
            msg,
            hint=f"{wait_hint}, or switch to another account/provider via siope_accounts.",
            extra=extra,
        )

    if isinstance(exc, AccountAuthError):
        return error_payload(
            exc.code,
            msg,
            hint="Call siope_accounts(action='verify', account=...) or siope_auth(...) to refresh.",
            extra={"provider": getattr(exc, "provider", None) or provider},
        )

    if isinstance(exc, BackendError):
        detail = (exc.detail_code or "").lower()
        if "prompt_too_long" in detail or "prompt too long" in low:
            return error_payload(
                "prompt_too_long",
                msg,
                hint="Shorten the prompt, split it into smaller parts, or pass large text/files via attachments.",
                extra=_provider_extra(exc, provider),
            )
        if "chat_rate_limit" in detail:
            return error_payload(
                "chat_rate_limit",
                msg,
                hint="This conversation reached its limit. Start a new chat via siope_ask without chat_id.",
                extra=_provider_extra(exc, provider),
            )
        if exc.code == "client_upgrade_required":
            return error_payload(
                exc.code,
                msg,
                hint="Upgrade siopechat-mcp to match the running siopechat-daemon protocol version.",
            )
        if exc.code == "daemon_unavailable":
            return error_payload(
                exc.code,
                msg,
                hint="siopechat-daemon did not become reachable within 10s. Retry the call shortly.",
            )
        hint = (
            "The request did not reach the provider and can be retried safely."
            if exc.message_submitted is False
            else None
        )
        return error_payload(
            exc.code or default_code,
            msg,
            hint=hint,
            extra=_provider_extra(exc, provider),
        )

    for types, code, hint in _SIMPLE_EXCEPTION_MAP:
        if isinstance(exc, types):
            return error_payload(code or getattr(exc, "code", default_code), msg, hint=hint)

    return error_payload(default_code, msg)
