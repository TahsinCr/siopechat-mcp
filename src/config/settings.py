"""Merged global + workspace configuration defaults and template scaffolding."""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

LOCAL_CONFIG_FILENAME = "config.json"
LOCAL_POLICY_FILENAME = "policy.json"
GLOBAL_CONFIG_FILENAME = "mcp-config.json"
GLOBAL_POLICY_FILENAME = "mcp-policy.json"


def read_json_dict(path: Path | None) -> dict[str, Any]:
    """Read a JSON object from ``path``, returning ``{}`` if missing or invalid."""
    if path is None or not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def read_global_data_dir(config_dir: Path) -> str | None:
    """Read optional ``data_dir`` override from global ``mcp-config.json``."""
    raw = read_json_dict(config_dir.expanduser().resolve() / GLOBAL_CONFIG_FILENAME)
    val = raw.get("data_dir")
    return val.strip() if isinstance(val, str) and val.strip() else None


@dataclass(frozen=True, slots=True)
class McpConfig:
    """Merged MCP defaults (global ``mcp-config.json`` overridden by ``.siopechat/config.json``)."""

    default_account: str | None = None
    default_provider: str | None = None
    default_model: str | None = None
    default_effort: str | None = None
    tool_timeout: float | None = None
    include_thinking: bool = False
    data_dir: str | None = None

    @classmethod
    def from_layers(cls, global_raw: dict[str, Any], local_raw: dict[str, Any]) -> McpConfig:
        merged = {**global_raw, **local_raw}

        def _opt_str(src: dict[str, Any], key: str) -> str | None:
            v = src.get(key)
            return v.strip() if isinstance(v, str) and v.strip() else None

        raw_timeout = merged.get("tool_timeout")
        timeout = (
            float(raw_timeout)
            if isinstance(raw_timeout, (int, float))
            and not isinstance(raw_timeout, bool)
            and math.isfinite(raw_timeout)
            and raw_timeout > 0
            else None
        )
        return cls(
            default_account=_opt_str(merged, "default_account"),
            default_provider=_opt_str(merged, "default_provider"),
            default_model=_opt_str(merged, "default_model"),
            default_effort=_opt_str(merged, "default_effort"),
            tool_timeout=timeout,
            include_thinking=bool(merged.get("include_thinking", False)),
            # Keep data_dir global-only so a local repo cannot redirect DB or sessions.
            data_dir=_opt_str(global_raw, "data_dir"),
        )

    def to_summary(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for key in (
            "default_account",
            "default_provider",
            "default_model",
            "default_effort",
            "tool_timeout",
            "include_thinking",
            "data_dir",
        ):
            val = getattr(self, key)
            if val:
                out[key] = val
        return out


def write_init_files(
    *,
    target_dir: Path,
    global_scope: bool = False,
    mode: str | None = None,
    source_config_dir: Path | None = None,
    force: bool = False,
) -> dict[str, str]:
    """Create config and policy JSON files in ``target_dir``; return status per path."""
    target_dir = target_dir.expanduser().resolve()
    target_dir.mkdir(parents=True, exist_ok=True)
    cfg_path = target_dir / (GLOBAL_CONFIG_FILENAME if global_scope else LOCAL_CONFIG_FILENAME)
    pol_path = target_dir / (GLOBAL_POLICY_FILENAME if global_scope else LOCAL_POLICY_FILENAME)

    cfg_template: dict[str, Any] = {
        "default_account": None,
        "default_provider": None,
        "default_model": None,
        "default_effort": None,
        "tool_timeout": None,
        "include_thinking": False,
    }
    pol_template: dict[str, Any] = {
        "default": mode or "read-write",
        "accounts": {},
        "projects": {},
        "chats": {},
    }

    if not global_scope and source_config_dir is not None:
        src_dir = source_config_dir.expanduser().resolve()
        if global_cfg := read_json_dict(src_dir / GLOBAL_CONFIG_FILENAME):
            global_cfg.pop("data_dir", None)
            cfg_template = global_cfg
        if global_pol := read_json_dict(src_dir / GLOBAL_POLICY_FILENAME):
            if mode is not None:
                global_pol["default"] = mode
            pol_template = global_pol

    results: dict[str, str] = {}
    for path, payload in ((cfg_path, cfg_template), (pol_path, pol_template)):
        if path.exists() and not force:
            results[str(path)] = "exists"
            continue
        path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        results[str(path)] = "created"
    return results
