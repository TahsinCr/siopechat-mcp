"""Model context compatibility checks and quota-friendly instant fallback selection."""

from __future__ import annotations

import re
from typing import Any

_MODEL_VERSION_RE = re.compile(r"(\d+(?:[.-]\d+)*)")


def _parse_model_version(model_id: str) -> tuple[int, ...]:
    match = _MODEL_VERSION_RE.search(model_id or "")
    if not match:
        return ()
    return tuple(int(part) for part in re.split(r"[.-]", match.group(1)) if part.isdigit())


def _is_model_compatible(model: Any, *, temporary: bool, project_only: bool) -> bool:
    if getattr(model, "work_mode", False) and (temporary or project_only):
        return False
    if temporary and getattr(model, "supports_temporary", True) is False:
        return False
    return not (project_only and getattr(model, "supports_project_only", True) is False)


def _pick_quota_friendly_model(models: Any, *, temporary: bool, project_only: bool) -> str | None:
    compatible = [
        m for m in models if _is_model_compatible(m, temporary=temporary, project_only=project_only)
    ]
    if not compatible:
        return None

    def _score(m: Any) -> tuple[bool, bool, tuple[int, ...], bool]:
        mid = str(getattr(m, "id", "") or "").lower()
        is_instant = "instant" in mid
        is_mini = "mini" in mid
        return (is_instant and not is_mini, is_instant, _parse_model_version(mid), not is_mini)

    compatible.sort(key=_score, reverse=True)
    return str(compatible[0].id)


async def resolve_model_for_context(
    backend: Any,
    *,
    acc_info: Any,
    project_id: str | None,
    temporary: bool,
    model: str | None,
    explicit_model: bool,
) -> tuple[str | None, str | None]:
    """Validate or auto-switch model for temporary/project-only chats (preferring instant)."""
    project_only = False
    if project_id:
        try:
            proj = await backend.projects.get(project_id)
            project_only = bool(
                getattr(proj, "project_only", False)
                or getattr(proj, "memory_scope", None) == "project_only"
            )
        except Exception:
            project_only = False

    if not temporary and not project_only:
        return model, None

    effective_model = model or getattr(acc_info, "default_model", None)
    if not effective_model:
        return model, None

    try:
        catalog = await backend.models.list(acc_info.key)
    except Exception:
        return model, None

    entry = next((m for m in catalog if getattr(m, "id", None) == effective_model), None)
    if entry is None or _is_model_compatible(entry, temporary=temporary, project_only=project_only):
        return model, None

    ctx_label = "temporary" if temporary else "project-only"
    if explicit_model:
        raise ValueError(
            f"Model '{effective_model}' is not supported in {ctx_label} chats. "
            "Use a compatible chatmode model (for ChatGPT, prefer 'gpt-6-2-instant' to save quota)."
        )

    fallback = _pick_quota_friendly_model(catalog, temporary=temporary, project_only=project_only)
    if not fallback:
        return model, None
    warning = (
        f"model_switched:{effective_model}->{fallback} "
        f"(quota-friendly instant fallback for {ctx_label} chat)"
    )
    return fallback, warning
