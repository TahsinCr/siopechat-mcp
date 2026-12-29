"""Workspace root resolution via ``.siopechat`` markers and MCP ``roots/list``."""

from __future__ import annotations

import contextlib
import os
import warnings
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

PROJECT_DIR_NAME = ".siopechat"


def has_project_dir(path: Path) -> bool:
    """Return True if ``path/.siopechat`` exists and is not the global ``~/.siopechat`` dir."""
    dot_dir = path / PROJECT_DIR_NAME
    if not dot_dir.is_dir():
        return False
    with contextlib.suppress(OSError):
        if dot_dir.resolve() == (Path.home() / PROJECT_DIR_NAME).resolve():
            return False
    return True


def file_uri_to_path(uri: str) -> Path | None:
    """Convert a ``file://`` MCP root URI into a local resolved Path."""
    parsed = urlparse(uri)
    if parsed.scheme != "file":
        return None
    raw_path = unquote(parsed.path)
    if os.name == "nt" and raw_path.startswith("/") and len(raw_path) >= 3 and raw_path[2] == ":":
        raw_path = raw_path[1:]
    return Path(raw_path).expanduser().resolve() if raw_path else None


def find_workspace_root(start: Path | None = None) -> Path | None:
    """Walk upward from ``start`` (default cwd) to locate a directory containing ``.siopechat``."""
    cur = (start or Path.cwd()).expanduser().resolve()
    if cur.is_file():
        cur = cur.parent
    for candidate in (cur, *cur.parents):
        if has_project_dir(candidate):
            return candidate
    return None


async def discover_workspace_from_session(session: Any) -> Path | None:
    """Ask an MCP client for workspace roots if supported, preferring a root with ``.siopechat``."""
    list_roots = getattr(session, "list_roots", None)
    if not callable(list_roots):
        return None
    check_cap = getattr(session, "check_client_capability", None)
    if callable(check_cap):
        try:
            from mcp.types import ClientCapabilities, RootsCapability

            if not check_cap(ClientCapabilities(roots=RootsCapability())):
                return None
        except Exception:
            pass
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            result = await list_roots()
    except Exception:
        return None
    roots = getattr(result, "roots", None) or []
    first_valid: Path | None = None
    for root in roots:
        path = file_uri_to_path(str(getattr(root, "uri", "") or ""))
        if path is None or not path.exists():
            continue
        if first_valid is None:
            first_valid = path
        if has_project_dir(path):
            return path
    return find_workspace_root(first_valid) if first_valid is not None else None
