"""Registration of all 9 standard SiopeChat MCP tools."""

from __future__ import annotations

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

from .accounts import siope_accounts
from .ask import siope_ask
from .auth import siope_auth
from .chats import siope_chats
from .files import siope_files
from .projects import siope_projects
from .research import siope_research
from .schedules import siope_schedules
from .search import siope_search


def register_tools(server: MCPServer, *, read_only: bool = False) -> None:
    """Register the 9 core SiopeChat tools with explicit MCP ToolAnnotations."""
    server.tool(
        name="siope_auth",
        description=(
            "Connect or refresh web AI accounts from browser cookies (defaults to OS browser and "
            "all providers), interactive temp-profile login (for v20 encryption), or JSON cookie file."
        ),
        annotations=ToolAnnotations(
            title="Authenticate Web AI Accounts",
            readOnlyHint=False,
            destructiveHint=False,
            idempotentHint=True,
            openWorldHint=True,
        ),
        structured_output=True,
    )(siope_auth)

    server.tool(
        name="siope_accounts",
        description=(
            "Manage accounts, fetch parallel model catalogs, list browser profiles, save default "
            "model/effort preferences, verify freshness, or trigger metadata sync (models, projects, chat list)."
        ),
        annotations=ToolAnnotations(
            title="Manage SiopeChat Accounts & Models",
            readOnlyHint=read_only,
            destructiveHint=not read_only,
            idempotentHint=False,
            openWorldHint=True,
        ),
        structured_output=True,
    )(siope_accounts)

    server.tool(
        name="siope_ask",
        description=(
            "Send a prompt (foreground, parallel multi-target, or background=True with job_id "
            "status/collect/cancel), edit/retry messages, or hand off slow runs via wait_seconds. "
            "Enforces <=2 concurrent active chats per account (no global limit). Artifact metadata/links only."
        ),
        annotations=ToolAnnotations(
            title="Ask Web AI Providers",
            readOnlyHint=read_only,
            destructiveHint=False,
            idempotentHint=False,
            openWorldHint=True,
        ),
        structured_output=True,
    )(siope_ask)

    server.tool(
        name="siope_chats",
        description="List, read, export, or manage chats. Read supports full history, windows, "
        "role filters, and optional reasoning.",
        annotations=ToolAnnotations(
            title="Browse & Manage Chats",
            readOnlyHint=read_only,
            destructiveHint=not read_only,
            idempotentHint=False,
            openWorldHint=True,
        ),
        structured_output=True,
    )(siope_chats)

    server.tool(
        name="siope_projects",
        description=(
            "List provider projects (summary), read project instructions and attachments, or manage "
            "projects and project files."
        ),
        annotations=ToolAnnotations(
            title="Browse & Manage Projects",
            readOnlyHint=read_only,
            destructiveHint=not read_only,
            idempotentHint=False,
            openWorldHint=True,
        ),
        structured_output=True,
    )(siope_projects)

    server.tool(
        name="siope_search",
        description=(
            "Search local SQLite index across chats, messages, projects, artifacts, and sources "
            "with flexible caller-supplied limit."
        ),
        annotations=ToolAnnotations(
            title="Search SiopeChat History",
            readOnlyHint=True,
            destructiveHint=False,
            idempotentHint=True,
            openWorldHint=False,
        ),
        structured_output=True,
    )(siope_search)

    server.tool(
        name="siope_schedules",
        description=(
            "List, get, create, update, toggle, or delete scheduled prompts on the shared "
            "siopechat-daemon, plus configure default missed-run policy ('skip'|'run_once') "
            "and boot autostart (only after explicit user confirmation)."
        ),
        annotations=ToolAnnotations(
            title="Manage Scheduled Prompts",
            readOnlyHint=read_only,
            destructiveHint=not read_only,
            idempotentHint=False,
            openWorldHint=True,
        ),
        structured_output=True,
    )(siope_schedules)

    server.tool(
        name="siope_research",
        description="Start, inspect status, pause, cancel, or await Deep Research on a response.",
        annotations=ToolAnnotations(
            title="Deep Research Control",
            readOnlyHint=read_only,
            destructiveHint=False,
            idempotentHint=False,
            openWorldHint=True,
        ),
        structured_output=True,
    )(siope_research)

    server.tool(
        name="siope_files",
        description=(
            "List artifact links/metadata, download artifacts or chat attachments, remove downloads, "
            "and read bounded text or code previews."
        ),
        annotations=ToolAnnotations(
            title="Artifacts & File Previews",
            readOnlyHint=read_only,
            destructiveHint=False,
            idempotentHint=True,
            openWorldHint=True,
        ),
        structured_output=True,
    )(siope_files)
