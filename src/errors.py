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
    r"(?i)\b(authorization|cookie|set-cookie|x-api-key)\s*[:=]\s*[^\s,;\"']+"
)
_BEARER_RE = re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._\-+/=]{12,}")


def _sanitize_message(message: str) -> str:
    cleaned = _SECRET_HEADER_RE.sub(r"\1=[REDACTED]", message)
    return _BEARER_RE.sub("Bearer [REDACTED]", cleaned)


def error_payload(
    code: str,
    message: str,
    *,
    hint: str | None = None,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build a compact structured error dictionary without empty fields."""
    err: dict[str, Any] = {"code": code, "message": _sanitize_message(message)}
    if hint:
        err["hint"] = hint
    if extra:
        for k, v in extra.items():
            if v is not None:
                err[k] = v
    return {"error": err}


def format_error(
    exc: Exception,
    *,
    default_code: str = "backend_error",
    provider: str | None = None,
) -> dict[str, Any]:
    """Translate backend, provider, profile, and OS exceptions into concise MCP errors."""
    raw_msg = str(exc).strip() or exc.__class__.__name__
    msg = _sanitize_message(raw_msg)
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

    if isinstance(exc, ProfilePermissionError) or any(
        token in low
        for token in (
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
        token in low for token in ("could not decrypt", "decrypt", "dpapi", "app-bound")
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
            hint=(
                f"Unlock the system keyring or use siope_auth(mode='login', provider='{target_prov}')."
            ),
        )

    if isinstance(exc, (ProfileNotFoundError, ProfileSessionNotFoundError)) or any(
        token in low
        for token in ("browser profile was not found", "no active provider session was found")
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
            extra={"provider": provider if provider and provider != "all" else None},
        )

    if isinstance(exc, RateLimited):
        delay = getattr(exc, "retry_after", None)
        has_delay = (
            isinstance(delay, (int, float))
            and not isinstance(delay, bool)
            and math.isfinite(delay)
            and delay > 0
        )
        wait_hint = (
            f"Wait {delay:g} seconds before retrying"
            if has_delay
            else "Wait briefly before retrying"
        )
        return error_payload(
            exc.code,
            msg,
            hint=f"{wait_hint}, or switch to another account/provider via siope_accounts.",
            extra={
                "provider": getattr(exc, "provider", None) or provider,
                "retry_after": delay if has_delay else None,
                "message_submitted": getattr(exc, "message_submitted", None),
            },
        )

    if isinstance(exc, ChatRateLimit):
        return error_payload(
            exc.code,
            msg,
            hint=(
                "This conversation reached its limit. Call siope_ask without chat_id to start a "
                "new chat (optionally summarize prior context with siope_chats first)."
            ),
            extra={
                "provider": getattr(exc, "provider", None) or provider,
                "message_submitted": getattr(exc, "message_submitted", None),
            },
        )

    if isinstance(exc, PromptTooLong):
        return error_payload(
            exc.code,
            msg,
            hint=(
                "Shorten the prompt, split it into smaller parts, or pass large text/files via "
                "attachments."
            ),
            extra={
                "provider": getattr(exc, "provider", None) or provider,
                "message_submitted": getattr(exc, "message_submitted", None),
            },
        )

    if isinstance(exc, (AccountAuthError, AuthenticationError, AccountPaused)):
        code = exc.code if isinstance(exc, BackendError) else "session_expired"
        return error_payload(
            code,
            msg,
            hint="Call siope_accounts(action='verify', account=...) or siope_auth(...) to refresh.",
            extra={"provider": getattr(exc, "provider", None) or provider},
        )

    if isinstance(exc, RemoteNotFound):
        return error_payload(
            exc.code,
            msg,
            hint="The remote record no longer exists. Run siope_chats(sync=True) or siope_accounts(action='sync').",
            extra={"provider": provider},
        )

    if isinstance(exc, (FeatureUnavailable, UnsupportedOperationError)):
        return error_payload(
            exc.code,
            msg,
            hint="This account or provider does not support the requested operation or tool.",
            extra={"provider": provider},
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
            extra={
                "provider": getattr(exc, "provider", None) or provider,
                "message_submitted": submitted,
            },
        )

    if isinstance(exc, (NotFoundError, ValidationError, UnsupportedFeatureError, BackendError)):
        return error_payload(exc.code, msg)

    if isinstance(exc, ValueError):
        return error_payload("validation_error", msg)

    if isinstance(exc, FileNotFoundError):
        return error_payload(
            "file_not_found",
            msg,
            hint="Verify that the local file path exists and is readable.",
        )

    if isinstance(exc, PermissionError):
        return error_payload("permission_denied", msg)

    if isinstance(exc, TimeoutError):
        return error_payload(
            "timeout",
            msg,
            hint="The operation timed out. Retry or use background=True / wait_seconds with siope_ask.",
        )

    if isinstance(exc, OSError):
        return error_payload("io_error", msg)

    return error_payload(default_code, msg)
