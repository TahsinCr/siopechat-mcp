# Privacy Policy — SiopeChat MCP

Last updated: 2027-01-01

SiopeChat MCP (`siopechat-mcp`) is a local Model Context Protocol (MCP) server that connects MCP clients you run on your machine to your local `siopechat-daemon` sessions. There is no SiopeChat MCP cloud service, no developer-operated backend, and no telemetry or analytics.

## Data accessed and stored locally

`siopechat-mcp` shares the local data directory managed by `siopechat-daemon` (by default `~/.siopechat`, or your `SIOPECHAT_*` overrides / portable folder):

- **Session credentials:** Encrypted provider cookies and tokens stored by `siopechat-daemon` in `data/siopechat.sqlite3` using ChaCha20-Poly1305 and `data/master.key`. The MCP server does not expose raw cookies or tokens in tool outputs.
- **Chat, project, file, and schedule data:** Local SQLite records (chat history, titles, project instructions, attachment metadata, artifact links, search index entries, and scheduled prompts), plus cached artifacts under `data/artifacts/` and downloaded files under `~/Downloads/SiopeChat` (or `SIOPECHAT_DOWNLOADS_DIR`).
- **MCP configuration and policy files:** Optional global settings under `~/.siopechat/config/mcp-config.json` and `mcp-policy.json`, and optional per-workspace overrides under `.siopechat/config.json` and `.siopechat/policy.json`.

## Network transmissions and third-party exposure

`siopechat-mcp` itself communicates with `siopechat-daemon` strictly over local IPC (Unix domain socket or Windows Named Pipe). Network traffic leaves your machine only when you invoke tools that talk to an external service:

- **Configured AI providers:** Prompts, edits, attachments, sync calls, and Deep Research actions are sent by `siopechat-daemon` over HTTPS directly to the providers you signed in to:
  - OpenAI (ChatGPT — `chatgpt.com`)
  - Google (Gemini — `gemini.google.com`)
  - Anthropic (Claude — `claude.ai`)
  - xAI (Grok — `grok.com`)
- **Your MCP host/client:** Tool responses (which may include chat messages, project instructions, search results, file previews, or artifact links) are returned to whichever MCP host you attached (such as Claude Code, Cursor, Codex, Gemini CLI, or Antigravity). That host controls whether and how it sends those results to its own model backend.

Those AI providers and MCP clients process data under their own privacy policies and terms.

## Safeguards and access controls

- Access policies are enforced per account, project, chat, and capability (`read-only`, `read-write`, `deny`) via `mcp-policy.json` and `.siopechat/policy.json`. Invalid or malformed policy files fail closed to `deny`.
- Credentials stored by `siopechat-daemon` are encrypted at rest with ChaCha20-Poly1305 AEAD using `data/master.key` and written atomically.
- On POSIX systems, data directories use `0o700` owner-only permissions; on Windows, storage resides inside your user profile directory protected by OS ACLs.
- File previews and reads are bounded so tools do not dump unbounded local files automatically.

## Retention and deletion

- `siopechat-mcp` does not retain separate remote copies of your data.
- Deleting an account via `siope_accounts(action="delete")` removes the account, its encrypted credentials, and cascades deletion to its cached projects, chats, and messages in the local SQLite database.
- Deleting chats, projects, schedules, or downloaded files removes them from local storage (and from the remote provider when supported).
- Uninstalling `siopechat-mcp` leaves `~/.siopechat` intact so shared SiopeChat data is not lost. To wipe all local data, stop `siopechat-daemon` and remove `~/.siopechat` (plus any workspace `.siopechat/` policy files you created).
- Local deletion does not remove data already received by external AI providers or MCP clients.

## User controls

- Restrict or disable accounts, projects, chats, write actions, or scheduled prompts with `mcp-policy.json` / `.siopechat/policy.json`.
- Inspect active effective policy via the `siope://policy` resource before connecting a client.
- Override storage locations with `SIOPECHAT_*` environment variables or `data_dir` in `mcp-config.json`.
- Full source code is available under GPL-3.0 at https://github.com/TahsinCr/siopechat-mcp.

## Changes and contact

Updates to this policy are tracked in this file on GitHub. For privacy questions or security reports, open an issue at https://github.com/TahsinCr/siopechat-mcp/issues.
