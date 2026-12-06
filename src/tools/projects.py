"""MCP tool: siope_projects (parallel project listing, details/instructions, and attachments)."""

from __future__ import annotations

import asyncio
from typing import Any, Literal

from mcp.server.mcpserver import Context

from ..errors import error_payload, format_error
from ..serializers import prune_empty, serialize_project
from ._common import get_app_context, read_only_error

_READ_ONLY_ACTIONS = frozenset({"list", "get", "attachments"})


async def siope_projects(
    action: Literal[
        "list",
        "get",
        "create",
        "rename",
        "delete",
        "set_instructions",
        "attachments",
        "attach",
        "detach",
    ] = "list",
    account: str | None = None,
    project_id: str | None = None,
    name: str | None = None,
    instructions: str | None = None,
    file_path: str | None = None,
    attachment_id: str | None = None,
    sync: bool = False,
    fields: list[str] | None = None,
    ctx: Context[Any, Any] | None = None,
) -> dict[str, Any]:
    """List or inspect provider projects, instructions, and project file attachments."""
    app_ctx = get_app_context(ctx)
    if app_ctx.read_only and action not in _READ_ONLY_ACTIONS:
        return read_only_error(f"projects.{action}")

    backend = app_ctx.backend
    try:
        if action == "list":
            if account:
                acc = await backend.accounts.resolve(account)
                projects = await backend.projects.list(acc.key, sync=sync)
                return {
                    "projects": [
                        serialize_project(p, include_instructions=False, fields=fields)
                        for p in projects
                    ]
                }

            targets = tuple(a for a in await backend.accounts.list() if a.enabled)
            if not targets:
                return {"projects": []}
            lists = await asyncio.gather(
                *(backend.projects.list(a.key, sync=sync) for a in targets),
                return_exceptions=True,
            )
            combined = []
            errors: list[dict[str, Any]] = []
            for acc_info, group in zip(targets, lists, strict=True):
                if isinstance(group, Exception):
                    err = format_error(group, provider=acc_info.provider)["error"]
                    err["account"] = acc_info.key
                    errors.append(err)
                else:
                    combined.extend(group)
            combined.sort(key=lambda p: (p.updated_at, p.name.lower()), reverse=True)
            return prune_empty(
                {
                    "projects": [
                        serialize_project(p, include_instructions=False, fields=fields)
                        for p in combined
                    ],
                    "errors": errors or None,
                }
            )

        if action == "create":
            acc = await backend.accounts.resolve(account)
            if not name or not name.strip():
                return error_payload("validation_error", "name is required for create.")
            created = await backend.projects.create(acc.key, name, instructions=instructions or "")
            return {"project": serialize_project(created, include_instructions=True, fields=fields)}

        if not project_id:
            return error_payload(
                "validation_error", f"project_id is required for action='{action}'."
            )

        if action == "get":
            proj, atts = await asyncio.gather(
                backend.projects.get(project_id),
                backend.projects.list_attachments(project_id),
            )
            return {
                "project": serialize_project(
                    proj, include_instructions=True, attachments=atts, fields=fields
                )
            }

        if action == "rename":
            if not name or not name.strip():
                return error_payload("validation_error", "name is required for rename.")
            updated = await backend.projects.rename(project_id, name)
            return {"project": serialize_project(updated, fields=fields)}

        if action == "delete":
            await backend.projects.delete(project_id)
            return {"deleted": project_id}

        if action == "set_instructions":
            if instructions is None:
                return error_payload(
                    "validation_error", "instructions is required for set_instructions."
                )
            updated = await backend.projects.set_instructions(project_id, instructions)
            return {"project": serialize_project(updated, include_instructions=True, fields=fields)}

        if action == "attachments":
            atts = await backend.projects.list_attachments(project_id)
            return {
                "project_id": project_id,
                "attachments": [
                    prune_empty(
                        {
                            "id": a.id,
                            "name": a.name,
                            "mime_type": a.mime_type,
                            "size_bytes": a.size_bytes,
                        }
                    )
                    for a in atts
                ],
            }

        if action == "attach":
            if not file_path:
                return error_payload("validation_error", "file_path is required for attach.")
            added = await backend.projects.add_attachment(project_id, file_path)
            return {
                "project_id": project_id,
                "attachment": prune_empty(
                    {
                        "id": added.id,
                        "name": added.name,
                        "mime_type": added.mime_type,
                        "size_bytes": added.size_bytes,
                    }
                ),
            }

        if action == "detach":
            if not attachment_id:
                return error_payload("validation_error", "attachment_id is required for detach.")
            await backend.projects.delete_attachment(project_id, attachment_id)
            return {"project_id": project_id, "deleted_attachment_id": attachment_id}

        return error_payload("validation_error", f"Unsupported action: {action}")
    except Exception as exc:
        return format_error(exc)
