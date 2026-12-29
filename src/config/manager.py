"""Mtime-cached config+policy loader with per-session workspace resolution."""

from __future__ import annotations

import contextlib
import weakref
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .policy import AccessMode, EffectivePolicy, PolicyLayer, load_policy_layer
from .settings import (
    GLOBAL_CONFIG_FILENAME,
    GLOBAL_POLICY_FILENAME,
    LOCAL_CONFIG_FILENAME,
    LOCAL_POLICY_FILENAME,
    McpConfig,
    read_json_dict,
)
from .workspace import PROJECT_DIR_NAME, discover_workspace_from_session, find_workspace_root


def _stat_sig(path: Path | None) -> tuple[int, int] | None:
    if path is None:
        return None
    try:
        st = path.stat()
    except OSError:
        return None
    return (st.st_mtime_ns, st.st_size)


@dataclass(frozen=True, slots=True)
class RuntimeSettings:
    """Cached merged config + policy snapshot for a workspace."""

    config: McpConfig
    policy: EffectivePolicy


class PolicyManager:
    """Mtime-cached loader for global + per-workspace MCP config and policy."""

    def __init__(
        self,
        *,
        config_dir: Path,
        cli_cap: AccessMode = "read-write",
        fixed_workspace: Path | None = None,
    ) -> None:
        self._config_dir = config_dir.expanduser().resolve()
        self._cli_cap: AccessMode = cli_cap
        self._fixed_workspace = (
            fixed_workspace.expanduser().resolve() if fixed_workspace is not None else None
        )
        self._cache: OrderedDict[Path | None, tuple[tuple[Any, ...], RuntimeSettings]] = (
            OrderedDict()
        )
        self._session_workspaces: weakref.WeakKeyDictionary[Any, Path | None] = (
            weakref.WeakKeyDictionary()
        )

    @property
    def global_config_path(self) -> Path:
        return self._config_dir / GLOBAL_CONFIG_FILENAME

    @property
    def global_policy_path(self) -> Path:
        return self._config_dir / GLOBAL_POLICY_FILENAME

    def get(self, workspace: Path | None = None) -> RuntimeSettings:
        ws = self._fixed_workspace if self._fixed_workspace is not None else workspace
        ws = find_workspace_root() if ws is None else ws.expanduser().resolve()

        local_cfg_path = (ws / PROJECT_DIR_NAME / LOCAL_CONFIG_FILENAME) if ws else None
        local_pol_path = (ws / PROJECT_DIR_NAME / LOCAL_POLICY_FILENAME) if ws else None

        sig = (
            _stat_sig(self.global_config_path),
            _stat_sig(self.global_policy_path),
            _stat_sig(local_cfg_path),
            _stat_sig(local_pol_path),
        )
        cached = self._cache.get(ws)
        if cached is not None and cached[0] == sig:
            self._cache.move_to_end(ws)
            return cached[1]

        cfg = McpConfig.from_layers(
            read_json_dict(self.global_config_path),
            read_json_dict(local_cfg_path),
        )
        g_layer, g_err = load_policy_layer(self.global_policy_path)
        l_layer, l_err = load_policy_layer(local_pol_path)
        parse_errs = [e for e in (g_err, l_err) if e]
        policy = EffectivePolicy(
            cli_cap=self._cli_cap,
            global_layer=g_layer or PolicyLayer(),
            local_layer=l_layer,
            workspace=ws,
            parse_error=" | ".join(parse_errs) if parse_errs else None,
        )
        settings = RuntimeSettings(config=cfg, policy=policy)
        if len(self._cache) >= 64 and ws not in self._cache:
            self._cache.popitem(last=False)
        self._cache[ws] = (sig, settings)
        self._cache.move_to_end(ws)
        return settings

    async def resolve_for_ctx(self, ctx: Any | None) -> RuntimeSettings:
        """Resolve config+policy for the active MCP request context (supports MCP roots)."""
        if self._fixed_workspace is not None:
            return self.get(self._fixed_workspace)

        ws: Path | None = None
        session = None
        if ctx is not None:
            with contextlib.suppress(AttributeError, ValueError):
                session = ctx.request_context.session
        if session is not None:
            try:
                if session in self._session_workspaces:
                    return self.get(self._session_workspaces[session])
                ws = await discover_workspace_from_session(session)
                self._session_workspaces[session] = ws
            except TypeError:
                ws = await discover_workspace_from_session(session)
        return self.get(ws)
