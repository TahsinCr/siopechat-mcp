"""Structured, secret-safe error translation for SiopeChat MCP tools."""

from __future__ import annotations

import math
import re
from typing import Any

from siopechat_backend import (
    AccountAuthError,
    BackendError,
    DuplicateSessionError,
    NotFoundError,
    UnsupportedFeatureError,
    ValidationError,
)
from webaiprovider.accounts.cdp import DevToolsError
from webaiprovider.errors import (
    AccountPaused,
    AuthenticationError,
    ChatRateLimit,
    FeatureUnavailable,
    ProfileDatabaseError,
    ProfileDecryptionError,
    ProfileDependencyError,
    ProfileError,
    ProfileKeyringError,
    ProfileNotFoundError,
    ProfilePermissionError,
    ProfileSessionNotFoundError,
    ProfileTimeoutError,
    PromptTooLong,
    RateLimited,
    RemoteNotFound,
    RequestNotSentError,
    UnsupportedOperationError,
    WebAIProviderError,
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
    if isinstance(exc, ProfilePermissionError) or any(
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
    if isinstance(exc, ProfileDecryptionError) or any(
        tok in low for tok in ("could not decrypt", "decrypt", "dpapi", "app-bound")
    ):
        return error_payload(
            "auth_v20_encrypted",
            msg,
            hint=(
                f"Call siope_auth(mode='login', provider='{target_prov}') and ask the user to "
                "sign in in the temporary browser window."
            ),
        )
    if isinstance(exc, ProfileDatabaseError) or "close the browser and try again" in low:
        return error_payload(
            "auth_profile_locked",
            msg,
            hint="Close the browser completely so its cookie database is unlocked, then retry siope_auth.",
        )
    if isinstance(exc, (ProfileKeyringError, ProfileTimeoutError)) or "keyring" in low:
        return error_payload(
            getattr(exc, "code", "auth_keyring_error"),
            msg,
            hint=f"Unlock the system keyring or use siope_auth(mode='login', provider='{target_prov}').",
        )
    if isinstance(exc, (ProfileNotFoundError, ProfileSessionNotFoundError)) or any(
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
    if isinstance(exc, (ProfileDependencyError, ProfileError)):
        return error_payload(
            exc.code,
            msg,
            hint=(
                f"Try siope_auth(mode='login', provider='{target_prov}') or import cookies via "
                "siope_auth(mode='manual', ...)."
            ),
        )
    if isinstance(exc, DevToolsError):
        return error_payload(
            "cdp_login_error",
            msg,
            hint=(
                "Ensure Chrome/Edge/Chromium is installed for interactive login, or use "
                "siope_auth(mode='manual', cookies_path=...) with exported cookies."
            ),
            extra={"provider": target_prov if target_prov != "<provider>" else None},
        )
    return None


_SIMPLE_EXCEPTION_MAP: tuple[
    tuple[type[BaseException] | tuple[type[BaseException], ...], str, str | None], ...
] = (
    (
        RemoteNotFound,
        "",
        "The remote record no longer exists. Run siope_chats(sync=True) or siope_accounts(action='sync').",
    ),
    (
        (FeatureUnavailable, UnsupportedOperationError),
        "",
        "This account or provider does not support the requested operation or tool.",
    ),
    ((NotFoundError, ValidationError, UnsupportedFeatureError, BackendError), "", None),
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
    """Translate backend, provider, profile, and OS exceptions into concise MCP errors."""
    msg = sanitize_diagnostic(str(exc).strip() or exc.__class__.__name__)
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

    if (
        profile_err := _format_profile_or_auth_error(exc, msg, msg.lower(), target_prov)
    ) is not None:
        return profile_err

    if isinstance(exc, RateLimited):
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

    if isinstance(exc, ChatRateLimit):
        return error_payload(
            exc.code,
            msg,
            hint=(
                "This conversation reached its limit. Call siope_ask without chat_id to start a "
                "new chat (optionally summarize prior context with siope_chats first)."
            ),
            extra=_provider_extra(exc, provider),
        )

    if isinstance(exc, PromptTooLong):
        return error_payload(
            exc.code,
            msg,
            hint=(
                "Shorten the prompt, split it into smaller parts, or pass large text/files via "
                "attachments."
            ),
            extra=_provider_extra(exc, provider),
        )

    if isinstance(exc, (AccountAuthError, AuthenticationError, AccountPaused)):
        code = exc.code if isinstance(exc, BackendError) else "session_expired"
        return error_payload(
            code,
            msg,
            hint="Call siope_accounts(action='verify', account=...) or siope_auth(...) to refresh.",
            extra={"provider": getattr(exc, "provider", None) or provider},
        )

    if isinstance(exc, WebAIProviderError):
        submitted = getattr(exc, "message_submitted", None)
        hint = (
            "The request did not reach the provider and can be retried safely."
            if isinstance(exc, RequestNotSentError) or submitted is False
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
            resolved_code = code or getattr(exc, "code", default_code)
            extra = (
                {"provider": provider}
                if isinstance(exc, (RemoteNotFound, FeatureUnavailable, UnsupportedOperationError))
                else None
            )
            return error_payload(resolved_code, msg, hint=hint, extra=extra)

    return error_payload(default_code, msg)
