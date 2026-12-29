[![CI][ci-shield]][ci-url]
[![PyPI][pypi-shield]][pypi-url]
[![Python 3.10+][python-shield]][python-url]
[![GPL-3.0-only][license-shield]][license]
[![Sponsor][sponsor-shield]][sponsor-url]

[![Indexed on TensorBlock MCP Index](https://mcp-index.tensorblock.co/v1/servers/github-tahsincr-siopechat-mcp-93b9edda/badge.svg)](https://www.tensorblock.co/mcp/servers/github-tahsincr-siopechat-mcp-93b9edda)

**English** | [Türkçe][readme-tr] | [Русский][readme-ru]

# SiopeChat MCP

[Repository][repository] · [Changelog][changelog] · [Latest release][releases] · [SiopeChat][siopechat] · [SiopeChat Backend][siopechat-backend] · [GPL-3.0 License][license]

**Connect Antigravity, Claude Code, Cursor, and Codex directly to your local ChatGPT, Gemini, Claude, and Grok web sessions.**

Give your coding agents direct, policy-controlled access to your existing WebAI accounts, conversation histories, projects, and Deep Research workflows—while sharing the same local SQLite archive as [SiopeChat][siopechat] and keeping client token usage low.

![Live sync between SiopeChat and Claude Code via SiopeChat MCP](assets/mcp-side-by-side-sync.gif)

> **Scope note:** SiopeChat MCP is an independent Model Context Protocol (MCP) server for web chat sessions. It uses your existing browser sessions and requires **no official developer API keys**. Available models, features, and usage limits depend on your web AI subscription and account tier. Provider web protocols can change without notice; this project is not affiliated with OpenAI, Anthropic, Google, or xAI.
>
> **Provider & quota note:** ChatGPT and Claude consume unified/work-mode quota and share account usage limits; Gemini maintains a separate web quota. As a temporary ChatGPT exception, `-wm` models are unavailable in temporary and project-only chats; prefer `instant` chatmode models (e.g. `gpt-6-2-instant`) to save quota.

> **Gemini note:** Google tightened bot checks on Gemini's newer web flow. Because SiopeChat does not run a hidden browser or try to bypass those checks, it uses the established direct web method under the hood. Temporary Gemini chats usually feel fast, while saved chats and follow-ups can occasionally be slower than in a browser or ask you to refresh your login (for example after `code=1097`).

[Highlights][features] · [SiopeChat Ecosystem][ecosystem] · [Installation][install] · [Updates][updates] · [Quick Start][quickstart] · [MCP Tools & Resources][tools] · [Access Policy][policy] · [Architecture & Concurrency][architecture] · [Dependencies][dependencies]

---

## Highlights

### Zero-Duplication Shared Runtime & Unlimited Multi-Account Access

Built directly on [SiopeChat Backend][siopechat-backend], `siopechat-mcp` shares the exact same local state as the [SiopeChat][siopechat] terminal workspace—so your agents and terminal stay seamlessly in sync.

- **Single local source of truth:** Shares the exact same `siopechat.sqlite3` database (SQLite `WAL`), browser sessions, L1/L2 caches, and project catalog—no duplicate syncs or shadow copies.
- **Unlimited multi-account support:** Connect as many accounts as you need across different providers (ChatGPT, Gemini, Claude, Grok) or multiple accounts on the same provider, either once in the terminal or directly via `siope_auth`.
- **Natural cross-tool continuity:** Open a thread in SiopeChat, ask your coding agent to inspect the latest turns or continue the conversation, and watch updates land live in both places.

---

### Parallel Multi-Provider Fan-Out & Background Jobs

Query one model or fan out a single question across multiple providers at once—without API keys, tab switching, or blocking your agent loop.

![Parallel multi-provider fan-out with siope_ask in Claude Code](assets/mcp-parallel-fanout.gif)

- **Single-target or parallel fan-out (`siope_ask`):** Continue an existing `chat_id`, open a fresh thread, or send one prompt simultaneously to ChatGPT, Claude, Gemini, and Grok to compare architectural tradeoffs side by side.
- **Scratchpad temporary chats:** Pass `temporary=True` for quick second opinions and cross-model reviews without cluttering your local chat archive.
- **Non-blocking background execution:** Run slow prompts and Deep Research jobs asynchronously (`background=True`, `wait_seconds`, `status`, `collect`, `cancel`) with up to **2 concurrent active chats per account** and **no global limit across different accounts**.

---

### Strict Layered Access Control (Fail-Closed)

Keep personal chats private and production projects safe with explicit, auditable guardrails that coding agents cannot bypass.

![Layered access policy and fail-closed guardrails in SiopeChat MCP](assets/mcp-policy-guardrails.gif)

- **Config separated from security:** Keep workspace defaults (`config.json`) independent from security rules (`policy.json`) across global (`~/.siopechat/config/`) and per-project (`.siopechat/`) layers.
- **Granular permission tiers:** Enforce `deny`, `read-only`, `ephemeral`, or `read-write` access per account, project, or individual chat—hiding denied accounts and blocking disallowed writes or deletes with structured `policy_denied` errors.
- **Monotonic fail-closed guarantees:** Workspace policies can only tighten global permissions, never escalate them; no MCP tool can edit config or policy files, and you can inspect effective rules anytime with `siopechat-mcp policy`.

---

### Token-Efficient Standard JSON

Engineered from the ground up to keep coding agent context windows lean and fast:

- **Minimal serialized payloads:** Automatic empty/null field pruning plus `fields` projection that skips serializing excluded blocks altogether.
- **Conservative defaults:** `include_thinking=False` and `include_source_snippets=False` by default so verbose reasoning traces and web snippets are fetched only when requested.
- **SQLite-windowed history & metadata artifacts:** Read exact conversation slices (`tail`, `head`, `from_ordinal`, `to_ordinal`, `roles`, `max_chars_per_message`) and inspect generated artifacts via compact metadata instead of inline binary dumps.

---

## The SiopeChat Ecosystem

SiopeChat MCP is part of a modular family sharing the same local database, browser sessions, and project structure:

| Component | Role | Status / When to Use It |
| --- | --- | --- |
| **SiopeChat Desktop** | Native desktop application | *Future* — graphical desktop client powered by the shared backend |
| **SiopeChat Mobile** | Mobile application (iOS / Android) | *Future* — on-device client with optional remote server sync |
| **[SiopeChat][siopechat]** | Split-pane Textual terminal workspace | Daily multi-model chatting, side-by-side comparisons, project work, and research |
| **[SiopeChat MCP][repository]** *(this repo)* | Standard, token-efficient Model Context Protocol (MCP) server | Connecting coding agents like Antigravity, Claude Code, Cursor, or Codex directly to your local SiopeChat accounts, chat histories, projects, and Deep Research workflows |
| **SiopeChat Bridge** | External messaging integrations (Telegram, Discord, `ntfy`) | *Future* — optional bridge for remote chat and scheduled notifications |
| **SiopeChat Server** | Self-hosted multi-device wrapper (Docker / HTTP + WebSocket) | *Future* — secure remote access and multi-device synchronization |
| **[SiopeChat Backend][siopechat-backend]** | Shared backend engine & SDKs | Building your own interface, automation scripts, or bots on top of SiopeChat |

All three share the same `siopechat.sqlite3` store and session configuration—an account you connect in the terminal is immediately available to the MCP server, and vice versa.

---

## Installation

Requires **Python 3.10+**.

### PyPI (`uv`, `pipx`, or `pip`) — Linux / macOS / Windows

```sh
# with uv (recommended):
uv tool install siopechat-mcp

# or run without installing globally:
uvx siopechat-mcp --help

# or with pipx:
pipx install siopechat-mcp

# or directly with pip:
python -m pip install -U siopechat-mcp
```

### Homebrew (macOS and Linux)

```sh
brew install TahsinCr/tap/siopechat-mcp
```

<details>
<summary><strong>Install from source, Windows (Winget / MSI), or Arch Linux (PKGBUILD)</strong></summary>

**From source (with `uv`):**

```sh
git clone https://github.com/TahsinCr/siopechat-mcp.git
cd siopechat-mcp
uv sync
uv run siopechat-mcp --help
```

- **Windows (Winget / `.msi`):** Manifest and WiX templates are maintained in [`winget.yaml`](winget.yaml) and [`siopechat-mcp.wxs`](siopechat-mcp.wxs) (`winget install TahsinCr.SiopeChatMCP` — planned for upcoming releases).
- **Arch Linux (AUR):** Packaging template is available in [`PKGBUILD`](PKGBUILD).

</details>

---

## Updates

Check your installed version anytime with `siopechat-mcp --version`, and upgrade using the package manager you installed with:

- **`uv tool` / `pipx` / `pip`:** `uv tool upgrade siopechat-mcp`, `pipx upgrade siopechat-mcp`, or `python -m pip install -U siopechat-mcp` *(or `uvx --refresh siopechat-mcp` if running via `uvx`)*.
- **Homebrew (macOS and Linux):** `brew upgrade siopechat-mcp`
- **Windows (`winget` / `.msi`):** `winget upgrade TahsinCr.SiopeChatMCP` or install the latest `.msi` from [Latest release][releases].

---

## Quick Start

### `stdio` (Antigravity / Claude Code / Cursor / Codex)

Add `siopechat` to your agent's MCP configuration file:

- **Antigravity:** `~/.gemini/config/mcp_config.json` *(macOS/Linux)* or `%USERPROFILE%\.gemini\config\mcp_config.json` *(Windows)*
- **Claude Code:** `~/.claude.json` *(macOS/Linux)*, `%USERPROFILE%\.claude.json` *(Windows)*, or `<project>/.mcp.json` — or run `claude mcp add siopechat -- siopechat-mcp`
- **Cursor:** `~/.cursor/mcp.json` *(macOS/Linux)*, `%USERPROFILE%\.cursor\mcp.json` *(Windows)*, or `<project>/.cursor/mcp.json`
- **Codex:** `~/.codex/config.toml` *(macOS/Linux)*, `%USERPROFILE%\.codex\config.toml` *(Windows)*, or `<project>/.codex/config.toml` *(TOML `[mcp_servers.siopechat]` with `command = "siopechat-mcp"`, or run `codex mcp add siopechat -- siopechat-mcp`)*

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

To enforce strict read-only mode or pin a specific policy mode/workspace:

```json
{
  "mcpServers": {
    "siopechat-readonly": {
      "command": "siopechat-mcp",
      "args": ["--read-only"]
    }
  }
}
```

### `streamable-http`

```sh
siopechat-mcp --transport streamable-http --host 127.0.0.1 --port 8765
```

### CLI Reference

```text
siopechat-mcp [--transport stdio|streamable-http] [--host 127.0.0.1] [--port 8765]
              [--data-dir PATH] [--workspace PATH]
              [--mode deny|read-only|ephemeral|read-write] [--read-only]
              [--verbose] [-V|--version] [-h|--help]

siopechat-mcp init [--global] [--workspace PATH] [--data-dir PATH]
                   [--mode deny|read-only|ephemeral|read-write] [--force]

siopechat-mcp policy [--workspace PATH] [--data-dir PATH]
                     [--mode deny|read-only|ephemeral|read-write] [--read-only]
```

---

## MCP Tools and Resources

### 8 Standard MCP Tools (with `ToolAnnotations`)

| Tool | Capabilities |
| --- | --- |
| **`siope_auth`** | Auto-import from OS default browser cookies, interactive temporary-profile CDP login (`mode="login"` for Windows `v20` encryption), or manual JSON cookie import |
| **`siope_accounts`** | List accounts, fetch parallel model catalogs, save default `model`/`effort` preferences, verify session freshness, rename/enable/disable/delete, or trigger metadata sync |
| **`siope_ask`** | Prompt one provider (`chat_id` continuation or new/temporary chat), fan out across multiple accounts/providers in parallel, run in background (`background=True` / `wait_seconds`), or `edit`/`retry`/`cancel` messages |
| **`siope_chats`** | List chats across accounts, read SQLite-windowed message history (single `chat_id` or parallel `chat_ids` with `tail`, `head`, `from_ordinal`, `to_ordinal`, `roles`, `max_chars_per_message`), or create/rename/branch/move/export/delete chats |
| **`siope_projects`** | List projects (compact summaries without bulky instructions), inspect instructions & attachments, and manage project files |
| **`siope_search`** | Fast SQLite search across chats, messages, projects, artifacts, and sources with flexible `limit` |
| **`siope_research`** | Start, inspect status, pause, cancel, or await Deep Research with MCP progress updates |
| **`siope_files`** | List artifact metadata and links (without dumping inline payloads), download artifacts/attachments, and read bounded text/code previews |

### 5 Read-Only MCP Resources (Policy-Filtered)

- `siope://policy` — Effective merged access policy and active workspace diagnostics
- `siope://accounts` — Enabled and permitted accounts
- `siope://projects/{account_key}` — Projects visible under the active policy for an account
- `siope://chat/{chat_id}/tail` — Recent messages of a permitted chat
- `siope://downloads` — Locally downloaded artifacts and attachments filtered by policy

---

## Configuration and Access Policy

`siopechat-mcp` separates **defaults** (`config.json`) from **security rules** (`policy.json`) across a shared global layer and per-repository workspace overrides:

| Scope | Config & Policy Files | Init Command |
| --- | --- | --- |
| **Global** | `~/.siopechat/config/mcp-config.json`<br>`~/.siopechat/config/mcp-policy.json` | `siopechat-mcp init --global` |
| **Workspace** | `<project>/.siopechat/config.json`<br>`<project>/.siopechat/policy.json` | `siopechat-mcp init` |

> **Workspace discovery order:** `--workspace PATH` flag → MCP `roots/list` from the client → upward walk from `cwd` looking for `.siopechat/` (explicitly skipping `~/.siopechat`).

### Access Modes

| Mode | List / Read / Search | Temporary Ask (`temporary=True`) | Write / Edit / Auth / Downloads |
| --- | :---: | :---: | :---: |
| `deny` | Blocked | Blocked | Blocked |
| `read-only` | Allowed | Blocked | Blocked |
| `ephemeral` | Allowed | Allowed | Blocked |
| `read-write` | Allowed | Allowed | Allowed |

> Blocked calls return a structured `policy_denied` error, and `--read-only` enforces `read-only` globally. Any account, project, or chat set to `"deny"` is also hidden from list, search, and resource outputs regardless of `default`.

### Security Invariants

1. **Monotonic Restriction (No Escalation):** Effective permission is `min(cli_cap, global_policy, local_policy)`. A local `<project>/.siopechat/policy.json` can further restrict access (e.g., set `"default": "read-only"` and allowlist a single `project_id`), **never** relax global or `--read-only` limits.
2. **Scope Precedence:** Within each layer, `chat_id` → `project_id` → `account_key` → `default`. An explicit `"deny"` on an outer scope (`account_key` or `project_id`) cannot be bypassed by an inner scope.
3. **Fail-Closed & Non-Writable by AI:** Corrupt/unparseable JSON or invalid mode names fail closed to `"deny"` and report an `error` field in `siope://policy`. No MCP tool can modify config or policy files.
4. **Global-Only `data_dir`:** A local workspace `config.json` can override `default_account`, `default_provider`, `default_model`, `default_effort`, `tool_timeout`, and `include_thinking`, while `data_dir` is honored only from global `mcp-config.json`.

### Example Workspace Files

`.siopechat/config.json`:

```json
{
  "default_account": "chatgpt:work",
  "default_model": "gpt-6-2-thinking",
  "default_effort": "high",
  "tool_timeout": 120,
  "include_thinking": false
}
```

`.siopechat/policy.json`:

```json
{
  "default": "read-only",
  "accounts": {
    "claude:personal": "deny"
  },
  "projects": {
    "proj_abc123": "read-write"
  },
  "chats": {
    "chat_locked": "read-only"
  }
}
```

Inspect the merged effective policy and defaults at any time:

```sh
siopechat-mcp policy --workspace /path/to/project
```

---

## Architecture, Concurrency, and Development

### Multi-Project & Multi-AI Concurrency

- **Multiple `stdio` Processes (Separate IDE Windows / Agents):** Each agent spawns its own `siopechat-mcp` process scoped to its workspace `.siopechat/` config and policy while safely sharing `~/.siopechat/data/siopechat.sqlite3` via SQLite `WAL` (`busy_timeout=5000`).
- **Shared `streamable-http` / Multi-Root Sessions:** `PolicyManager` resolves workspace roots per MCP session (`roots/list` cached with `WeakKeyDictionary`) and hot-reloads edits to `config.json` / `policy.json` automatically using `(mtime_ns, size)` signatures—no server restart required.
- **Per-Account Active Chat Concurrency (`<= 2`):** Each account enforces at most **2 concurrent active chats** (ref-counted per-account `asyncio.Semaphore(2)`, queued automatically beyond 2) with **no global limit across different accounts**, plus `background=True` and `wait_seconds` job handoff (`status`, `collect`, `cancel`).

### Development

```sh
ruff check src tests
ruff format --check src tests
python -m unittest discover -s tests -p "test_*.py" -v
```

---

## Dependencies

SiopeChat MCP is built as a clean layered stack:

- **[SiopeChat Backend][siopechat-backend]** — Pure-`asyncio` application services, SQLite `WAL` archive, L1/L2 caching, OS directory layout, and WebAI orchestration
  - **[WebAI Provider][webai-provider]** — Independent Python clients for ChatGPT, Gemini, Claude, and Grok web sessions, browser cookie extraction, and CDP login flow
  - **Flow Family** — [FlowCoord][flowcoord] *(concurrency, resilience, scheduling, and resource ownership)*, [FlowEvent][flowevent] *(in-process event delivery)*, and [FlowPipeline][flowpipeline] *(synchronous and asynchronous data/stream pipelines)*
- **[MCP Python SDK][mcp-repo]** — Official `MCPServer` protocol implementation (`stdio` and `streamable-http`)
- **[orjson][orjson-repo]** — Fast JSON serialization for compact, token-efficient tool responses

Licensed under GPL-3.0-only. See [LICENSE][license] and [COPYRIGHT][copyright].

[ci-shield]: https://img.shields.io/github/actions/workflow/status/TahsinCr/siopechat-mcp/ci.yml?branch=main&event=push&label=CI&style=for-the-badge&logo=github&logoColor=white
[pypi-shield]: https://img.shields.io/pypi/v/siopechat-mcp?label=PyPI&style=for-the-badge&logo=pypi&logoColor=white
[python-shield]: https://img.shields.io/badge/Python-3.10%2B-3776AB.svg?style=for-the-badge&logo=python&logoColor=white
[license-shield]: https://img.shields.io/badge/license-GPL--3.0--only-blue.svg?style=for-the-badge
[sponsor-shield]: https://img.shields.io/badge/Sponsor-EA4AAA?style=for-the-badge&logo=githubsponsors&logoColor=white
[sponsor-url]: https://github.com/sponsors/TahsinCr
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
[webai-provider]: https://github.com/TahsinCr/webai-provider
[flowcoord]: https://github.com/TahsinCr/python-flowcoord
[flowevent]: https://github.com/TahsinCr/python-flowevent
[flowpipeline]: https://github.com/TahsinCr/python-flowpipeline
[license]: LICENSE
[copyright]: COPYRIGHT
[mcp-repo]: https://github.com/modelcontextprotocol/python-sdk
[orjson-repo]: https://github.com/ijl/orjson
[features]: #highlights
[ecosystem]: #the-siopechat-ecosystem
[install]: #installation
[updates]: #updates
[quickstart]: #quick-start
[tools]: #mcp-tools-and-resources
[policy]: #configuration-and-access-policy
[architecture]: #architecture-concurrency-and-development
[dependencies]: #dependencies
