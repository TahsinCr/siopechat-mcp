"""Monotonic scoped access policy evaluation and fail-closed JSON loader."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from ..formatting.errors import error_payload

logger = logging.getLogger(__name__)

AccessMode = Literal["deny", "read-only", "ephemeral", "read-write"]

MODE_RANK: dict[AccessMode, int] = {
    "deny": 0,
    "read-only": 1,
    "ephemeral": 2,
    "read-write": 3,
}
_RANK_TO_MODE: dict[int, AccessMode] = {v: k for k, v in MODE_RANK.items()}


def _min_mode(*modes: AccessMode) -> AccessMode:
    return _RANK_TO_MODE[min(MODE_RANK[m] for m in modes)]


def resolve_cli_cap(*, read_only: bool = False, mode: AccessMode | None = None) -> AccessMode:
    """Resolve effective CLI access cap (`--read-only` caps any `--mode` monotonically)."""
    cap: AccessMode = mode if mode in MODE_RANK else "read-write"
    return _min_mode(cap, "read-only") if read_only else cap


def _parse_mode(value: Any) -> AccessMode | None:
    if isinstance(value, str):
        norm = value.strip().lower()
        if norm in MODE_RANK:
            return norm  # type: ignore[return-value]
    return None


def _parse_scope_map(raw: dict[str, Any]) -> tuple[dict[str, AccessMode], str | None]:
    out: dict[str, AccessMode] = {}
    bad_keys: list[str] = []
    for key, val in raw.items():
        if not isinstance(key, str) or not key.strip():
            continue
        raw_val = val.get("mode") if isinstance(val, dict) else val
        parsed = _parse_mode(raw_val)
        clean_key = key.strip()
        if parsed is None:
            out[clean_key] = "deny"
            bad_keys.append(clean_key)
        else:
            out[clean_key] = parsed
    err = (
        f"Invalid mode for scope {', '.join(bad_keys)}; failing closed to 'deny'."
        if bad_keys
        else None
    )
    return out, err


def load_policy_layer(path: Path | None) -> tuple[PolicyLayer | None, str | None]:
    """Load a policy JSON file, failing closed to ``deny`` on corruption or invalid mode."""
    if path is None:
        return None, None
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None, None
    except (OSError, ValueError) as exc:
        msg = f"Failed to parse {path.name} ({exc}); failing closed to 'deny'."
        logger.warning(msg)
        return PolicyLayer(default="deny"), msg
    if not isinstance(raw, dict):
        msg = f"Invalid policy root in {path.name}; failing closed to 'deny'."
        logger.warning(msg)
        return PolicyLayer(default="deny"), msg

    if "default" in raw:
        default_mode = _parse_mode(raw["default"])
        if default_mode is None:
            msg = (
                f"Invalid default mode {raw['default']!r} in {path.name}; failing closed to 'deny'."
            )
            logger.warning(msg)
            return PolicyLayer(default="deny"), msg
    else:
        default_mode = "read-write"

    scopes = {}
    scope_errs = []
    for name in ("accounts", "projects", "chats"):
        entries = raw.get(name, {})
        if not isinstance(entries, dict):
            msg = f"Invalid {name} scope in {path.name}; expected a JSON object. Failing closed to 'deny'."
            logger.warning(msg)
            return PolicyLayer(default="deny"), msg
        scopes[name], err = _parse_scope_map(entries)
        if err:
            scope_errs.append(err)
    err_msg = f"{path.name}: {'; '.join(scope_errs)}" if scope_errs else None
    if err_msg:
        logger.warning(err_msg)
    return PolicyLayer(
        default=default_mode,
        accounts=scopes["accounts"],
        projects=scopes["projects"],
        chats=scopes["chats"],
    ), err_msg


@dataclass(frozen=True, slots=True)
class PolicyLayer:
    """Single policy document (global or local workspace)."""

    default: AccessMode = "read-write"
    accounts: dict[str, AccessMode] = field(default_factory=dict)
    projects: dict[str, AccessMode] = field(default_factory=dict)
    chats: dict[str, AccessMode] = field(default_factory=dict)

    def resolve(
        self,
        *,
        account: str | None = None,
        project_id: str | None = None,
        chat_id: str | None = None,
    ) -> AccessMode:
        """Resolve mode within this layer: chat > project > account > default (outer deny wins)."""
        acc_mode = self.accounts.get(account) if account else None
        if acc_mode == "deny":
            return "deny"
        proj_mode = self.projects.get(project_id) if project_id else None
        if proj_mode == "deny":
            return "deny"
        if chat_id and chat_id in self.chats:
            return self.chats[chat_id]
        if proj_mode is not None:
            return proj_mode
        if acc_mode is not None:
            return acc_mode
        return self.default


@dataclass(frozen=True, slots=True)
class EffectivePolicy:
    """Merged CLI cap + global policy + optional local workspace policy."""

    cli_cap: AccessMode = "read-write"
    global_layer: PolicyLayer = field(default_factory=PolicyLayer)
    local_layer: PolicyLayer | None = None
    workspace: Path | None = None
    parse_error: str | None = None

    @property
    def global_effective_default(self) -> AccessMode:
        return _min_mode(
            self.cli_cap,
            self.global_layer.default,
            self.local_layer.default if self.local_layer is not None else "read-write",
        )

    @property
    def is_all_denied(self) -> bool:
        """True when CLI cap or fail-closed/explicit `deny` blocks every scope."""
        if self.cli_cap == "deny":
            return True
        if self.global_effective_default != "deny":
            return False
        local = self.local_layer
        all_accs = set(self.global_layer.accounts) | (set(local.accounts) if local else set())
        all_projs = set(self.global_layer.projects) | (set(local.projects) if local else set())
        all_chats = set(self.global_layer.chats) | (set(local.chats) if local else set())
        return not (
            any(MODE_RANK[self.resolve(account=a)] >= MODE_RANK["read-only"] for a in all_accs)
            or any(
                MODE_RANK[self.resolve(project_id=p)] >= MODE_RANK["read-only"] for p in all_projs
            )
            or any(MODE_RANK[self.resolve(chat_id=c)] >= MODE_RANK["read-only"] for c in all_chats)
        )

    def resolve(
        self,
        *,
        account: str | None = None,
        project_id: str | None = None,
        chat_id: str | None = None,
    ) -> AccessMode:
        g_mode = self.global_layer.resolve(account=account, project_id=project_id, chat_id=chat_id)
        if self.local_layer is None:
            return _min_mode(self.cli_cap, g_mode)
        l_mode = self.local_layer.resolve(account=account, project_id=project_id, chat_id=chat_id)
        return _min_mode(self.cli_cap, g_mode, l_mode)

    def allows(
        self,
        required: AccessMode,
        *,
        account: str | None = None,
        project_id: str | None = None,
        chat_id: str | None = None,
    ) -> bool:
        return (
            MODE_RANK[self.resolve(account=account, project_id=project_id, chat_id=chat_id)]
            >= MODE_RANK[required]
        )

    def check(
        self,
        action: str,
        required: AccessMode,
        *,
        account: str | None = None,
        project_id: str | None = None,
        chat_id: str | None = None,
    ) -> dict[str, Any] | None:
        """Return a structured policy error payload if disallowed, else ``None``."""
        eff = self.resolve(account=account, project_id=project_id, chat_id=chat_id)
        if MODE_RANK[eff] >= MODE_RANK[required]:
            return None

        target_parts = [
            f"{k}={v}"
            for k, v in (("account", account), ("project_id", project_id), ("chat_id", chat_id))
            if v
        ]
        target_str = f" ({', '.join(target_parts)})" if target_parts else ""
        code = (
            "read_only_mode"
            if eff == "read-only" and self.cli_cap == "read-only"
            else "policy_denied"
        )
        return error_payload(
            code,
            f"Action '{action}'{target_str} requires '{required}' permission, but effective mode is '{eff}'.",
            hint=(
                "Inspect `siope://policy` or update `.siopechat/policy.json` / "
                "`~/.siopechat/config/mcp-policy.json`."
            ),
            extra={
                "effective_mode": eff,
                "required_mode": required,
                "account": account,
                "project_id": project_id,
                "chat_id": chat_id,
            },
        )

    def to_summary(self) -> dict[str, Any]:
        """Return a compact, token-efficient summary for ``siope://policy`` and CLI."""
        accounts = set(self.global_layer.accounts)
        projects = set(self.global_layer.projects)
        chats = set(self.global_layer.chats)
        if self.local_layer is not None:
            accounts.update(self.local_layer.accounts)
            projects.update(self.local_layer.projects)
            chats.update(self.local_layer.chats)

        summary: dict[str, Any] = {
            "default": self.global_effective_default,
            "cli_cap": self.cli_cap,
        }
        if self.workspace is not None:
            summary["workspace"] = str(self.workspace)
        if self.parse_error:
            summary["error"] = self.parse_error
        if accounts:
            summary["accounts"] = {k: self.resolve(account=k) for k in sorted(accounts)}
        if projects:
            summary["projects"] = {k: self.resolve(project_id=k) for k in sorted(projects)}
        if chats:
            summary["chats"] = {k: self.resolve(chat_id=k) for k in sorted(chats)}
        return summary
