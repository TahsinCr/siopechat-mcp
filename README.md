[![CI][ci-shield]][ci-url]
[![PyPI][pypi-shield]][pypi-url]
[![Python 3.10+][python-shield]][python-url]
[![GPL-3.0-only][license-shield]][license]

**English** | [Türkçe][readme-tr] | [Русский][readme-ru]

# SiopeChat MCP

[Repository][repository] · [Changelog][changelog] · [Latest release][releases] · [SiopeChat][siopechat] · [GPL-3.0 License][license]

Standard, token-efficient **Model Context Protocol (MCP)** server for [SiopeChat][siopechat], powered by [SiopeChat Backend][siopechat-backend] (`>=1.3.0,<2`). It connects AI coding agents and desktop clients (Antigravity, Claude Code, Cursor, Codex, Gemini CLI) directly to your local WebAI accounts (ChatGPT, Claude, Gemini, Grok), conversation histories, projects, and Deep Research workflows while keeping client token usage low.

> **Note:** Provider web protocols can change without notice. This project is independent and is not affiliated with OpenAI, Anthropic, Google, or xAI.

## Install

Requires Python 3.10 or newer.

```bash
pip install siopechat-mcp
# or with uv:
uv tool install siopechat-mcp
```

## Quick start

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
siopechat-mcp [--transport stdio|streamable-http] [--host 127.0.0.1] [--port 8765] [--data-dir PATH] [--workspace PATH] [--mode deny|read-only|ephemeral|read-write] [--read-only] [--verbose]
siopechat-mcp init [--global] [--workspace PATH] [--data-dir PATH] [--mode deny|read-only|ephemeral|read-write] [--force]
siopechat-mcp policy [--workspace PATH] [--data-dir PATH] [--mode deny|read-only|ephemeral|read-write] [--read-only]
```

## Features

- **Zero Duplication Shared Runtime:** Built directly over `SiopeBackend` (`AppPaths.resolve()`), sharing accounts, sessions, L1/L2 SQLite caches, and concurrency controls with [SiopeChat][siopechat].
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
- **Layered Policy, Read-Only Mode & Resources:** Configure global (`~/.siopechat/config/mcp-{config,policy}.json`) and per-workspace (`.siopechat/{config,policy}.json`) rules with `deny` / `read-only` / `ephemeral` / `read-write` scoping (`accounts`, `projects`, `chats`), strict `--read-only` enforcement, and read-only `siope://policy`, `siope://accounts`, `siope://projects/{account_key}`, `siope://chat/{chat_id}/tail`, and `siope://downloads` MCP resources.

## Development

```bash
ruff check src tests
ruff format --check src tests
python -m unittest discover -s tests -p "test_*.py" -v
```

## Dependencies

- [MCP Python SDK][mcp-repo] — Official `MCPServer` protocol implementation (`stdio` and `streamable-http`)
- [SiopeChat Backend][siopechat-backend] — Pure-asyncio accounts, SQLite `WAL` persistence, L1/L2 caching, and WebAI orchestration
- [orjson][orjson-repo] — Fast JSON serialization for compact tool responses

Licensed under GPL-3.0-only. See [LICENSE][license] and [COPYRIGHT][copyright].

[ci-shield]: https://img.shields.io/github/actions/workflow/status/TahsinCr/siopechat-mcp/ci.yml?branch=main&event=push&label=CI&style=for-the-badge&logo=github&logoColor=white
[pypi-shield]: https://img.shields.io/pypi/v/siopechat-mcp?label=PyPI&style=for-the-badge&logo=pypi&logoColor=white
[python-shield]: https://img.shields.io/badge/Python-3.10%2B-3776AB.svg?style=for-the-badge&logo=python&logoColor=white
[license-shield]: https://img.shields.io/badge/license-GPL--3.0--only-blue.svg?style=for-the-badge
[ci-url]: https://github.com/TahsinCr/siopechat-mcp/actions/workflows/ci.yml
[pypi-url]: https://pypi.org/project/siopechat-mcp/
[python-url]: https://www.python.org/downloads/
[readme-tr]: README-TR.md
[readme-ru]: README-RU.md
[repository]: https://github.com/TahsinCr/siopechat-mcp
[changelog]: CHANGELOG.md
[releases]: https://github.com/TahsinCr/siopechat-mcp/releases/latest
[siopechat]: https://github.com/TahsinCr/siopechat
[siopechat-backend]: https://github.com/TahsinCr/siopechat-backend
[license]: LICENSE
[copyright]: COPYRIGHT
[mcp-repo]: https://github.com/modelcontextprotocol/python-sdk
[orjson-repo]: https://github.com/ijl/orjson
