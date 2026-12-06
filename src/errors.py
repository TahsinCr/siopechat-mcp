"""Structured, secret-safe error translation for SiopeChat MCP tools."""

from __future__ import annotations

from typing import Any

from siopechat_backend import (
    AccountAuthError,
    BackendError,
    DuplicateSessionError,
    NotFoundError,
    UnsupportedFeatureError,
    ValidationError,
)
from webaiprovider.errors import (
    AccountPaused,
    ChatRateLimit,
    ProfileDecryptionError,
    ProfilePermissionError,
    PromptTooLong,
    RateLimited,
    RequestNotSentError,
    WebAIProviderError,
)


def error_payload(
    code: str,
    message: str,
    *,
    hint: str | None = None,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build a compact structured error dictionary without empty fields."""
    err: dict[str, Any] = {"code": code, "message": message}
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
    """Translate backend, provider, and browser profile exceptions into concise MCP errors."""
    msg = str(exc).strip() or exc.__class__.__name__
    low = msg.lower()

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
        token in low for token in ("could not decrypt", "decrypt", "dpapi", "app-bound", "keyring")
    ):
        target_prov = provider if provider and provider != "all" else "<provider>"
        return error_payload(
            "auth_v20_encrypted",
            msg,
            hint=(
                f"Call siope_auth(mode='login', provider='{target_prov}') and ask the user to "
                "sign in in the temporary browser window."
            ),
        )

    if isinstance(exc, RateLimited):
        delay = getattr(exc, "retry_after", None)
        wait_hint = (
            f"Wait {delay:g} seconds before retrying"
            if isinstance(delay, (int, float)) and not isinstance(delay, bool) and delay > 0
            else "Wait briefly before retrying"
        )
        return error_payload(
            exc.code,
            msg,
            hint=f"{wait_hint}, or switch to another account/provider via siope_accounts.",
            extra={
                "provider": getattr(exc, "provider", None) or provider,
                "retry_after": delay,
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

    if isinstance(exc, (AccountAuthError, AccountPaused)):
        code = exc.code if isinstance(exc, BackendError) else "session_expired"
        return error_payload(
            code,
            msg,
            hint="Call siope_accounts(action='verify', account=...) or siope_auth(...) to refresh.",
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

    return error_payload(default_code, msg)
