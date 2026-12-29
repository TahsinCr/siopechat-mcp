"""MCP tool: siope_projects (parallel project listing, details/instructions, and attachments)."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Annotated, Any, Literal

from mcp.server.mcpserver import Context
from pydantic import Field

from ..config import EffectivePolicy
from ..formatting.errors import error_payload, format_error
from ..formatting.serializers import prune_empty, serialize_project, serialize_project_attachment
from ..runtime.context import (
    check_project_access,
    deny_if_capped,
    get_app_context,
    get_runtime_settings,
)


async def _list_projects(
    backend: Any,
    *,
    policy: EffectivePolicy,
    account: str | None,
    sync: bool,
    fields: list[str] | None,
) -> dict[str, Any]:
    if account:
        acc = await backend.accounts.resolve(account)
        if (err := policy.check("projects.list", "read-only", account=acc.key)) is not None:
            return err
        projects = [
            p
            for p in await backend.projects.list(acc.key, sync=sync)
            if policy.allows("read-only", account=p.account_key, project_id=p.id)
        ]
        return {
            "projects": [
                serialize_project(p, include_instructions=False, fields=fields) for p in projects
            ]
        }

    targets = tuple(
        a
        for a in await backend.accounts.list()
        if a.enabled and policy.allows("read-only", account=a.key)
    )
    if not targets:
        return {"projects": []}
    lists = await asyncio.gather(
        *(backend.projects.list(a.key, sync=sync) for a in targets),
        return_exceptions=True,
    )
    combined = []
    errors: list[dict[str, Any]] = []
    for acc_info, group in zip(targets, lists, strict=True):
        if isinstance(group, asyncio.CancelledError):
            raise group
        if isinstance(group, Exception):
            err = format_error(group, provider=acc_info.provider)["error"]
            err["account"] = acc_info.key
            errors.append(err)
        else:
            combined.extend(
                p
                for p in group
                if policy.allows("read-only", account=p.account_key, project_id=p.id)
            )
    combined.sort(key=lambda p: (p.updated_at, p.name.lower()), reverse=True)
    return prune_empty(
        {
            "projects": [
                serialize_project(p, include_instructions=False, fields=fields) for p in combined
            ],
            "errors": errors or None,
        }
    )


async def siope_projects(
    action: Annotated[
        Literal[
            "list",
            "get",
            "create",
            "rename",
            "delete",
            "set_instructions",
            "attachments",
            "attach",
            "detach",
        ],
        Field(
            description=(
                "'list', 'get' (with instructions/files), 'create', 'rename', 'delete', "
                "'set_instructions', 'attachments', 'attach', or 'detach'."
            )
        ),
    ] = "list",
    account: Annotated[
        str | None,
        Field(description="Account key/label; omit for all/default."),
    ] = None,
    project_id: Annotated[
        str | None,
        Field(description="Project ID (required except for list/create)."),
    ] = None,
    name: Annotated[
        str | None,
        Field(description="Project name for create/rename."),
    ] = None,
    instructions: Annotated[
        str | None,
        Field(description="System instructions text for create/set_instructions."),
    ] = None,
    memory_share: Annotated[
        bool,
        Field(description="For action='create': share global account memory with the project."),
    ] = True,
    file_path: Annotated[
        str | None,
        Field(description="Local file path to upload for action='attach'."),
    ] = None,
    attachment_id: Annotated[
        str | None,
        Field(description="Attachment ID to remove for action='detach'."),
    ] = None,
    sync: Annotated[
        bool,
        Field(description="Refresh from remote provider before listing/getting."),
    ] = False,
    fields: Annotated[
        list[str] | None,
        Field(description="Optional item keys to keep for token savings."),
    ] = None,
    ctx: Context[Any, Any] | None = None,
) -> dict[str, Any]:
    """List or inspect provider projects, instructions, and project file attachments."""
    app_ctx = get_app_context(ctx)
    rt = await get_runtime_settings(app_ctx, ctx)
    if (err := deny_if_capped(rt.policy, f"projects.{action}")) is not None:
        return err

    backend = app_ctx.backend
    try:
        if action == "list":
            return await _list_projects(
                backend, policy=rt.policy, account=account, sync=sync, fields=fields
            )

        if action == "create":
            acc = await backend.accounts.resolve(account or rt.config.default_account)
            if (
                err := rt.policy.check("projects.create", "read-write", account=acc.key)
            ) is not None:
                return err
            if not name or not name.strip():
                return error_payload("validation_error", "name is required for create.")
            created = await backend.projects.create(
                acc.key, name, instructions=instructions or "", memory_share=memory_share
            )
            return {"project": serialize_project(created, include_instructions=True, fields=fields)}

        if not project_id:
            return error_payload(
                "validation_error", f"project_id is required for action='{action}'."
            )

        req_mode = "read-only" if action in ("get", "attachments") else "read-write"
        err, account_key = await check_project_access(
            backend, rt.policy, f"projects.{action}", req_mode, project_id
        )
        if err is not None:
            return err

        if action == "get":
            if sync and account_key is not None:
                await backend.projects.sync_account(account_key)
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
                "attachments": [serialize_project_attachment(a) for a in atts],
            }

        if action == "attach":
            if not file_path:
                return error_payload("validation_error", "file_path is required for attach.")
            added = await backend.projects.add_attachment(project_id, file_path)
            serialized = serialize_project_attachment(added)
            if not serialized.get("id"):
                # Some providers (e.g. Grok on daemon v2.0.4) return an empty id/name from upload;
                # resolve the created record from the project attachment list.
                uploaded_name = Path(file_path).name
                listed = await backend.projects.list_attachments(project_id)
                match = next(
                    (a for a in reversed(listed) if a.id and a.name == uploaded_name),
                    None,
                )
                if match is not None:
                    resolved = serialize_project_attachment(match)
                    if "size_bytes" not in resolved and "size_bytes" in serialized:
                        resolved["size_bytes"] = serialized["size_bytes"]
                    serialized = resolved
            return {
                "project_id": project_id,
                "attachment": serialized,
            }

        if action == "detach":
            if not attachment_id:
                return error_payload("validation_error", "attachment_id is required for detach.")
            await backend.projects.delete_attachment(project_id, attachment_id)
            return {"project_id": project_id, "deleted_attachment_id": attachment_id}

        return error_payload("validation_error", f"Unsupported action: {action}")
    except Exception as exc:
        return format_error(exc)
