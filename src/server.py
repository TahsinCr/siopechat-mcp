"""FastMCP v2 (MCPServer) factory and SiopeBackend lifespan composition."""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from mcp.server.mcpserver import MCPServer
from siopechat_backend import AppPaths, SiopeBackend

from . import __version__
from .config import AccessMode, PolicyManager, read_global_data_dir, resolve_cli_cap
from .resources import register_resources
from .runtime.context import AppContext, attach_fallback_context
from .tools import register_tools

_SERVER_INSTRUCTIONS = (
    "SiopeChat MCP connects you to local and remote WebAI accounts (ChatGPT, Claude, Gemini, Grok).\n"
    "Operating principles:\n"
    "1. Auth: If no accounts exist or an error indicates expired/locked/encrypted cookies, call `siope_auth`.\n"
    "2. Asking: Call `siope_ask(prompt=...)` for single queries, pass `accounts`/`providers` for parallel fan-out, "
    "or set `background=True` (or `wait_seconds`) for slow/multi-chat runs and retrieve results later via `siope_ask(action='collect', job_id=...)`.\n"
    "3. Concurrency: Each account supports at most 2 active chats concurrently (queued automatically beyond 2); there is no global limit across different accounts.\n"
    "4. Token discipline & reading chats: Use `fields` projection and `tail`/`head`/`max_chars_per_message` "
    "for quick previews or browsing (`siope_chats`, `siope_search`). When asked to read a full chat, call "
    "`siope_chats(action='read', chat_id=...)` with NO `tail`/`head`/`from_ordinal`/`to_ordinal`/`max_chars_per_message` "
    "(ordinals are 0-based: `0..total_messages-1`), or use `siope_chats(action='export', chat_id=...)` for very long chats. "
    "Pass `include_thinking=true` when the user asks to inspect reasoning; if `text_truncated` or `thinking_truncated` is true, "
    "re-read without `max_chars_per_message`. If `has_newer=true`, continue from `next_from_ordinal`.\n"
    "5. Policy & defaults: Read `siope://policy` for active workspace/account/project/chat permissions (`deny`/`read-only`/`ephemeral`/`read-write`) and defaults (`default_account`, `default_model`, `default_effort`).\n"
    "6. Artifacts & recovery: Artifacts return metadata and links only—inspect on demand with `siope_files`. Follow returned error `hint` values (e.g. start a new chat without `chat_id` on `chat_rate_limit`, shorten/attach files on `prompt_too_long`)."
)


def create_server(
    *,
    data_dir: Path | str | None = None,
    read_only: bool = False,
    mode: AccessMode | None = None,
    workspace: Path | str | None = None,
    backend: SiopeBackend | None = None,
) -> MCPServer[AppContext]:
    """Create a configured SiopeChat MCPServer instance sharing a single SiopeBackend lifetime."""
    cli_cap = resolve_cli_cap(read_only=read_only, mode=mode)
    effective_read_only = cli_cap in ("deny", "read-only")
    fixed_ws = Path(workspace).expanduser().resolve() if workspace is not None else None
    holder: dict[str, AppContext] = {}

    def _build_ctx(target_backend: SiopeBackend) -> AppContext:
        pm = PolicyManager(
            config_dir=target_backend.paths.config_dir,
            cli_cap=cli_cap,
            fixed_workspace=fixed_ws,
        )
        return AppContext(backend=target_backend, policy_manager=pm)

    @asynccontextmanager
    async def _lifespan(_server: MCPServer[AppContext]) -> AsyncIterator[AppContext]:
        if backend is not None:
            ctx_obj = holder.get("ctx") or _build_ctx(backend)
            holder["ctx"] = ctx_obj
            try:
                yield ctx_obj
            finally:
                await ctx_obj.jobs.aclose()
            return

        resolved_data_dir = data_dir
        if resolved_data_dir is None:
            resolved_data_dir = read_global_data_dir(AppPaths.resolve().config_dir)

        async with SiopeBackend.open(resolved_data_dir) as opened:
            ctx_obj = _build_ctx(opened)
            holder["ctx"] = ctx_obj

            async def _prewarm() -> None:
                with contextlib.suppress(Exception):
                    await opened.accounts.prepare_enabled()

            prewarm_task = asyncio.create_task(_prewarm(), name="siope_prewarm")
            try:
                yield ctx_obj
            finally:
                if not prewarm_task.done():
                    prewarm_task.cancel()
                await asyncio.gather(prewarm_task, return_exceptions=True)
                await ctx_obj.jobs.aclose()
                holder.pop("ctx", None)

    server: MCPServer[AppContext] = MCPServer(
        name="siopechat",
        title="SiopeChat MCP",
        version=__version__,
        instructions=_SERVER_INSTRUCTIONS,
        lifespan=_lifespan,
    )

    if backend is not None:
        init_ctx = _build_ctx(backend)
        holder["ctx"] = init_ctx
        attach_fallback_context(server, init_ctx)

    register_resources(server, holder)
    register_tools(server, read_only=effective_read_only)
    return server
