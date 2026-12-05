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
from webaiprovider.errors import AccountPaused, ProfileDecryptionError, ProfilePermissionError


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

    if isinstance(exc, (AccountAuthError, AccountPaused)):
        code = exc.code if isinstance(exc, BackendError) else "session_expired"
        return error_payload(
            code,
            msg,
            hint="Call siope_accounts(action='verify', account=...) or siope_auth(...) to refresh.",
        )

    if isinstance(exc, (NotFoundError, ValidationError, UnsupportedFeatureError, BackendError)):
        return error_payload(exc.code, msg)

    return error_payload(default_code, msg)
