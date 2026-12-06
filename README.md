**English** | [Türkçe][readme-tr] | [Русский][readme-ru]

# SiopeChat MCP

[Changelog][changelog] · [SiopeChat][siopechat] · [SiopeChat Backend][siopechat-backend]

Standard, token-efficient **Model Context Protocol (MCP)** server for [SiopeChat][siopechat], powered by [SiopeChat Backend][siopechat-backend] (`>=1.3.0,<2`).

Connect AI coding agents and desktop clients (Antigravity, Claude Code, Cursor, Codex, Gemini CLI) directly to your local WebAI accounts (ChatGPT, Claude, Gemini, Grok), conversation histories, projects, and Deep Research workflows while keeping client token usage low.

> **Note:** Provider web protocols can change without notice. This project is independent and is not affiliated with OpenAI, Anthropic, Google, or xAI.

## Features

- **Zero Duplication Shared Runtime:** Built directly over `SiopeBackend` (`AppPaths.resolve()`), sharing accounts, sessions, L1/L2 SQLite caches, and concurrency controls with SiopeChat.
- **8 Standard MCP Tools with `ToolAnnotations`:**
  - `siope_auth` — Auto-import from OS default browser cookies, interactive temporary-profile CDP login (`mode="login"` for Windows `v20` encryption), or manual JSON cookie import.
  - `siope_accounts` — List accounts, fetch parallel model catalogs, verify session freshness, rename/enable/disable/delete, or trigger metadata sync.
  - `siope_ask` — Prompt one provider (`chat_id` continuation or new/temporary chat) or query multiple providers in parallel (`asyncio.gather` with per-target error isolation).
  - `siope_chats` — List chats across accounts, read SQLite-windowed message history (`tail`, `head`, `from_ordinal`, `to_ordinal`, `roles`, `max_chars_per_message`), or create/rename/branch/move/export/delete chats.
  - `siope_projects` — List projects (summary without bulky instructions), inspect instructions & attachments, and manage project files.
  - `siope_search` — Fast SQLite search across chats, messages, projects, artifacts, and sources with flexible `limit`.
  - `siope_research` — Start, inspect status, pause, cancel, or await Deep Research with MCP progress updates.
  - `siope_files` — List artifact metadata and links (without dumping inline payloads), download artifacts/attachments, and read bounded text/code previews.
- **Token-Efficient Standard JSON:** Empty/null field pruning, `fields` projection, `include_thinking=False` / `include_source_snippets=False` defaults, and metadata-only artifact objects.
- **Read-Only Mode & Resources:** Run with `--read-only` to prevent persistent writes; read `siope://accounts` and `siope://projects/{account_key}` MCP resources.

## Installation

Requires Python 3.10 or newer.

```bash
pip install siopechat-mcp
# or with uv:
uv tool install siopechat-mcp
```

## MCP Client Configuration

### `stdio` (Antigravity / Claude Code / Cursor / Codex)

```json
{
  "mcpServers": {
    "siopechat": {
      "command": "siopechat-mcp",
      "args": []
    }
  }
}
```

### CLI Options

```text
siopechat-mcp [--transport stdio|streamable-http] [--host 127.0.0.1] [--port 8765] [--data-dir PATH] [--read-only] [--verbose]
```

[readme-tr]: README-TR.md
[readme-ru]: README-RU.md
[changelog]: CHANGELOG.md
[siopechat]: https://github.com/TahsinCr/siopechat
[siopechat-backend]: https://github.com/TahsinCr/siopechat-backend
