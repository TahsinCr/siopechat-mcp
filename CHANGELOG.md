# Changelog

All notable changes to `siopechat-mcp` are documented here.

The format follows [Keep a Changelog 1.1.0](https://keepachangelog.com/en/1.1.0/).
Release versions follow [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [1.1.1] - 2026-12-31

### Fixed

- Upgrade `siopechat-backend` dependency to `>=2.0.6,<3` (bundling `webai-provider 3.3.4`), pulling in nested `gizmo.memory_scope` / `gizmo.gizmo.memory_scope` flattening for project lists and the 60-second `projects.list(sync=True)` sync budget. Assert `siopechat_backend.__version__ >= (2, 0, 6)` in `.github/workflows/release.yml`.
- Recognize `memory_scope == "project_v2"` alongside `"project_only"` through a shared `is_project_only()` helper in `src/runtime/context.py`, removing duplicated checks in `src/tools/accounts.py` and `src/runtime/model_resolver.py`.

### Changed

- Deduplicate `chats.read` policy verification in `src/tools/chats.py` across optional `sync_chat` runs and clean up `PERF401` loop appends in `tests/_fakes.py`.
- Bump packaging manifests (`siopechat-mcp.rb`, `PKGBUILD`, `winget.yaml`) to `1.1.1`.

## [1.1.0] - 2026-12-31

### Added

- Migrated to `siopechat-backend>=2.0.5,<3` (single-instance Rust daemon over IPC, bundling `webai-provider 3.3.3` with removed 10s `/auth login` RPC timeout, 60s slow RPC budget, chunked session cookie validation, companion cookie settle polling, `Network.getAllCookies` fallback, in-place `DuplicateSession` refresh, `RpcError.message_submitted` propagation, clean `chats.branch` JSON ID parsing, Grok `POST /rest/modes` verify, flat Grok attachment upload JSON, and ChatGPT `limit <= 50` clamping), dropping the legacy v1 Python dependencies (`flowcoord`, `flowevent`, `flowpipeline`, `webai-provider`, `webaiprovider-browser-auth`).
- Added `siope_schedules` tool (`list`, `get`, `create`, `update`, `toggle`, `delete`, `set_missed_policy`, `set_autostart`) with full account/project/chat policy isolation, IANA `timezone` support, `.strip()` input validation, `notify` preservation on updates, and model-context validation.
- Added v2.0.x parity across existing tools: `siope_chats(action="move")` unassign (`project_id=None/"none"`), `siope_projects(action="create", memory_share=...)`, `siope_accounts(action="browser_profiles")`, `siope_files(action="remove_download", download_id=..., delete_file=...)`, and `filename` forwarding on `download_user_attachment`.
- Added `auth_browser_not_found` (`WP_BROWSER_BIN`) structured error mapping and guidance in `src/formatting/errors.py`.
- Added regression test suite `tests/test_v110_fixes_and_parity.py` covering `>500`-message reads/artifacts/research, multi-account pagination past 500, orphan chat prevention, `edit`/`retry` guards, `stream_error` provider and metadata propagation, schedule policy isolation, v2.0.x parity, finite `tool_timeout`, and LRU cache eviction.

### Changed

- Replaced the undeclared `flowcoord.AsyncKeyedConcurrencyLimiter` import in `src/runtime/jobs.py` with a zero-dependency ref-counted per-account `asyncio.Semaphore` limiter (compatible across Python 3.10–3.15).
- Hardened Windows MSI build in `.github/workflows/release.yml` and `siopechat-mcp.wxs`: pinned `python-3.13.17-embed-amd64.zip` with SHA256 verification, sourceless `.pyc` compilation, `siopechat-daemon.exe` relocation into `runtime\Lib\site-packages\siopechat_backend\`, `Schedule="afterInstallValidate"`, high compression, and real Windows Named Pipe daemon + `siopechat_backend >= 2.0.5` staging and installed MSI smoke tests.
- Updated packaging manifests (`siopechat-mcp.rb`, `PKGBUILD`, `winget.yaml`) to `1.1.0`: Homebrew `python@3.13` fallback + `ensurepip`/`venv` check + `--prefer-binary`, Arch `PKGBUILD` `pkgdir` stripping + `arch=('x86_64' 'aarch64')` + license/doc installation, and `winget.yaml` schema `1.28.0`.
- Refactored `src/runtime/ask_runner.py` into focused modules (`src/runtime/model_resolver.py`, `src/runtime/stream_runner.py`, and slim orchestration façade `ask_runner.py`), extracted shared `gather_account_results`, `resolve_chat_scopes_map`, and `optional_stripped` helpers in `src/runtime/context.py`, decomposed large action-based tool handlers across `src/tools/{accounts,ask,chats,files,projects,schedules,search}.py`, and converted auth error matching in `src/formatting/errors.py` to a declarative rule table.
- Upgraded `PolicyManager` cache to `OrderedDict` LRU eviction, parallelized scope lookups in `siope_search`, `filter_downloads`, and `siope_ask(action="status")`, and eliminated duplicate `get_summary` RPCs in `siope_ask`.
- Documented upstream Gemini web transport behavior (retained non-browser `StreamGenerate`/`batchexecute` path in `webai-provider` due to newer `BotGuard`/`WAA` browser verification, no headless browser/bypass, occasional slower persistent turns and `code=1097` cookie-rotation errors) across `README.md`, `README-TR.md`, and `README-RU.md`.

### Fixed

- Full `siope_chats(action="read")`, `siope_files(list_artifacts / download_artifact / read_preview)`, and `siope_research(action="status")` now call `get_all_messages` instead of window-capped `get_messages`.
- Multi-account `siope_chats(action="list")` now paginates in 500-item chunks instead of silently truncating at 500.
- `siope_ask` now validates explicit model compatibility before calling `chats.create` (preventing orphan chats in SQLite) and explicitly rejects unsupported `tool`/`attachments` on `edit`/`retry`.
- `siope_auth(mode="login")` now rejects `provider="all"` and forwards `profile_id` and `label`.
- `execute_stream` (`src/runtime/stream_runner.py`) now reconstructs typed `BackendError` / `RateLimitedError` / `AccountAuthError` from terminal v2 `StreamUpdate` frames (`error`, `rate_limited`, `account_paused`), preserving `error_code`, `detail`, `provider`, `retry_after`, and `message_submitted` so unsubmitted drafts are cleaned up via the backend's native signal.
- `McpConfig.from_layers` rejects non-finite `tool_timeout` (`NaN`/`inf`), dead v1 `_prewarm` (`prepare_enabled`) startup task was removed from `src/server.py`, and `MCPDeprecationWarning (SEP-2577)` was silenced on the optional `list_roots()` fallback in `src/config/workspace.py`.

## [1.0.5] - 2026-12-20

### Added

- Add `temporary`, `project_only`, and `project_id` context filters to `siope_accounts(action="models")` (forwarded to `backend.models.list`).
- Expose `work_mode`, `supports_temporary`, and `supports_project_only` flags in `serialize_model` (only when non-default for token efficiency) and `memory_scope` in `serialize_project`.
- Add `resolve_model_for_context` in `siope_ask`: rejects explicit incompatible `-wm` models in temporary/project-only chats with a clear `validation_error`, and automatically falls back from configured `default_model` to the highest-version non-mini `instant` chatmode model (e.g. `gpt-6-2-instant`) with a `warnings` entry.

### Changed

- Require `siopechat-backend>=1.4.2,<2` and `webai-provider[browser-auth]>=3.2.5,<4` (bringing ChatGPT `-wm` vs `chatmode` context flags, `ModelsService.filter_for_context`, SQLite `memory_scope` migration v6, and the ChatGPT retry fix).
- Document the temporary ChatGPT `-wm` vs `chatmode` exception and quota-friendly `instant` model tip in tool descriptions and `README.md`, `README-TR.md`, and `README-RU.md`.
- Bump `siopechat-mcp.rb`, `winget.yaml`, and `PKGBUILD` manifests to `1.0.5`.

## [1.0.4] - 2026-12-19

### Changed

- Require `siopechat-backend>=1.4.1,<2` and `webai-provider[browser-auth]>=3.2.3,<4`.
  - **Architecture & dependencies (`webai-provider` 3.x):** Moves the underlying provider engine, transport, operation/stream pipeline, and browser cookie extraction to the unified C++20/C99 ABI core with the zero-thread A2 async reactor and native `webaiprovider-browser-auth` add-on, dropping the legacy pure-Python dependencies (`browser-cookie3`, `curl-cffi`, `lz4`, `pycryptodomex`, `pywin32`, `shadowcopy`, and `wmi`).
  - **Model catalogs:** Adds ChatGPT's unified work-mode endpoint (`GET /backend-api/tpp/models/?iim=false&include_icons=false`) with all 12 `-wm` models and 5 typed thinking efforts (`min`, `standard`, `extended`, `xhigh`, `max`) across static catalogs (21 total `ChatGPTModels`), and renames Gemini `56fdd199312815e2` from `HYDROGEN`/`gemini-hydrogen` to `HELIUM`/`gemini-helium` (`Gemini 4 Helium`).
- Add the provider & quota note to the scope-note section across `README.md`, `README-TR.md`, and `README-RU.md`.
- Bump `siopechat-mcp.rb`, `winget.yaml`, and `PKGBUILD` manifests to `1.0.4` with published `v1.0.4` SHA256 checksums.

### Fixed

- Inherit cross-platform runtime CA bundle discovery from `webai-provider 3.2.2+`, resolving `CURLE_SSL_CACERT_BADFILE` (error 77) in prebuilt wheels.
- Inherit `webai-provider 3.2.3` browser authentication fixes: RFC 6265 target-host cookie scoping and deduplication across Chromium SQLite, Firefox SQLite, and CDP (preventing Gemini `CookieMismatch` redirects), browser-specific OS keyring lookup inferred from profile paths (fixing `brave-origin` decryption), `SHA256(host_key)` + printable ASCII validation on Chromium `v10`/`v11` cookies, and clean `WP_ERR_PROFILE_DECRYPTION` handling for `v20` App-Bound Encryption cookies.
- Inherit `siopechat-backend 1.4.1` `GeminiDeepResearchTool` import path fix (`webaiprovider.providers.gemini`).
- Remove stale `webaiprovider.accounts.cdp.DevToolsError` import/branch in `src/formatting/errors.py` and `tests/test_serializers.py` (CDP/browser errors are now surfaced through `ProfileError` subclasses in `webai-provider 3.x`).

### Notes

- **Provider & quota status:** ChatGPT and Claude consume unified/work-mode quota and share account usage limits; Gemini maintains a separate web quota.

## [1.0.3] - 2026-12-09

### Changed

- Require `siopechat-backend>=1.3.5,<2` and `webai-provider>=2.2.3,<3` (bringing cross-process SQLite coordination, browser-profile auth deduplication, active-text stream metrics, and Gemini's updated `otAQ7b` field 25 model policy parsing).
- Add showcase GIFs (`mcp-side-by-side-sync.gif`, `mcp-parallel-fanout.gif`, `mcp-policy-guardrails.gif`), `assets/social-preview.png`, `Updates` section, OS-specific agent config paths, and polished policy tables across `README.md`, `README-TR.md`, and `README-RU.md`.
- Clarify in `README.md`, `README-TR.md`, and `README-RU.md` scope notes that available models, features, and usage limits depend on your web AI subscription and account tier.

### Fixed

- Submit cross-account background jobs concurrently with a wider stream window (`stream_delay=0.08`) in `test_per_account_limit_two_and_no_global_limit` (`tests/test_jobs_and_concurrency.py`) to avoid Windows CI timing flakiness.

## [1.0.2] - 2026-12-07

### Added

- Add `.github/FUNDING.yml` and `Sponsor` README badges linking to GitHub Sponsors.

### Changed

- Restructure `README.md`, `README-TR.md`, and `README-RU.md` to match SiopeChat's product-first layout, including the SiopeChat ecosystem overview, layered `WebAI Provider` and `Flow` family dependencies, and updated model/policy examples.
- Shorten MCP initialization instructions and chat tool descriptions. Message reads with `fields` skip serialization of excluded blocks, including parts, sources, and attachments. Set `siope_ask(include_thinking=false)` to suppress reasoning text even when the workspace enables it by default.
- Avoid duplicate chat reads in a batch and retain completed jobs in completion order without scanning all active jobs.

### Fixed

- Resolve fan-out targets before creating chats, sending once per account even when aliases overlap. Reject empty or conflicting target selections.
- Cancel only the requested background job when another response is already streaming in the same chat.
- Deny access when a policy's account, project, or chat scope is malformed, and keep browser authentication batch diagnostics redacted.
- Honor `sync=true` when reading project details. Reject file previews that mix a local path with chat or artifact selectors.
- Apply the requesting client's workspace policy to `siope://policy`, `siope://accounts`, and `siope://downloads`. Reuse both the account and project scope when filtering several downloads from the same chat.
- Return accurate page flags and continuation ordinals for chat windows with gaps in message ordinals.
- Keep background jobs running when a caller cancels collection, distinguish cancelled jobs from timeouts, and delete a newly created chat after an error only when the provider confirms the message was never submitted.
- Preserve the original provider exception when a stream reports an error before raising it. Redact credential headers and cap diagnostic messages at 600 characters.

## [1.0.1] - 2026-12-06

### Added

- Add concise one-line `Field(description=...)` metadata across all 90 parameters of the 8 MCP tools (`siope_auth`, `siope_accounts`, `siope_ask`, `siope_chats`, `siope_projects`, `siope_search`, `siope_research`, `siope_files`) and enforce non-empty parameter descriptions in `tests/test_mcp_protocol.py`.
- Add zero-overhead truncation markers (`text_truncated`/`text_chars`, `thinking_truncated`/`thinking_chars`) to `serialize_message` only when `max_chars` truncates content, and `matched_messages`/`returned_messages`/`next_from_ordinal` to `siope_chats(action="read")` only when filtering or pagination applies (`tests/test_serializers.py`, `tests/test_tools_core.py`).

### Changed

- Update `siopechat-mcp.rb` and `PKGBUILD` with the published PyPI `1.0.0` sdist SHA-256 checksum.
- Add `siopechat-mcp.wxs`, `windows-msi` job in `.github/workflows/release.yml`, and align `winget.yaml` with `InstallerType: msi` for future Windows releases.
- Clarify `siope_chats` tool description and server `instructions` to distinguish full-chat reads (omitting window/truncation args, 0-based ordinals, `action="export"` for large chats, `include_thinking=true`) from bounded previews (`tail`/`head`/`max_chars_per_message`).

### Fixed

- Fix `siope_chats(action="read")` returning filtered slice counts as `total_messages` and false `has_newer=false` when `from_ordinal`, `to_ordinal`, or `roles` are supplied; `total_messages` and `has_newer` now reflect the true unfiltered chat length and last ordinal.

## [1.0.0] - 2026-12-06

### Added

- Initialize `siopechat-mcp` package structure targeting `mcp>=2.0,<3` and `siopechat-backend>=1.3.0,<2` (`pyproject.toml`, `.gitignore`, `README.md`, `CHANGELOG.md`).
- Add structured secret-safe error mapping (`siopechat_mcp.errors`) and token-efficient standard JSON serializers with empty-field pruning, `fields` projection, and metadata-only artifact serialization (`siopechat_mcp.serializers`).
- Add `MCPServer` factory, single-instance `SiopeBackend` lifespan, read-only resources (`siope://accounts`, `siope://projects/{account_key}`), and CLI runner supporting `stdio`, `streamable-http`, `--data-dir`, and `--read-only`.
- Add 8 standard MCP tools with explicit `ToolAnnotations`: `siope_auth`, `siope_accounts`, `siope_ask` (single & parallel multi-provider), `siope_chats`, `siope_projects`, `siope_search`, `siope_research`, and `siope_files`.
- Add comprehensive `unittest` suite covering serializers, all 8 MCP tools, live `ClientSession` memory-stream wire round-trip with `SiopeBackend` lifespan, `ToolAnnotations`, `--read-only` enforcement, and `README.md` documentation.
- Add Turkish (`README-TR.md`) and Russian (`README-RU.md`) README translations with cross-language header links matching `siopechat-backend`.
- Add `AskJobManager` (`src/jobs.py`) enforcing `<=2` concurrent active chats per account (`flowcoord.AsyncKeyedConcurrencyLimiter(2)`) with no global limit across different accounts, plus `background=True`, `wait_seconds` timeout handoff, `status`, `collect`, and `cancel` job controls in `siope_ask`.
- Add `edit` and `retry` actions to `siope_ask`, parallel batch `chat_ids` reading and `has_older`/`has_newer` pagination flags to `siope_chats`, `preferences` (`default_model`/`default_effort`) to `siope_accounts`, background `prepare_enabled()` lifespan prewarming, `siope://chat/{chat_id}/tail` & `siope://downloads` resources, and clear 5-rule MCP server `instructions`.
- Add `tests/test_jobs_and_concurrency.py` verifying 2-chat-per-account concurrency with no global limit, background job lifecycle (`status`/`collect`/`cancel`/`wait_seconds`), `edit`/`retry`, batch `siope_chats` reading, `preferences`, and new MCP resources.
- Add GitHub Actions workflows (`.github/workflows/ci.yml`, `.github/workflows/codeql.yml`, `.github/workflows/release.yml`), `uv.lock`, `MANIFEST.in`, `LICENSE`, `COPYRIGHT`, and `[project.urls]` / `license-files` metadata in `pyproject.toml` along with README license links.
- Add Homebrew formula (`siopechat-mcp.rb`) and inactive AUR/Winget packaging templates (`PKGBUILD`, `winget.yaml`).
- Add layered global (`mcp-config.json`, `mcp-policy.json` in `~/.siopechat/config/`) and per-workspace (`.siopechat/config.json`, `.siopechat/policy.json`) configuration and monotonic policy engine (`src/policy.py`) supporting `deny`, `read-only`, `ephemeral`, and `read-write` modes, account/project/chat scoping, MCP `roots` session isolation, mtime-cached hot-reload, `siope://policy` resource, and `siopechat-mcp init` (copying global config/policy into new workspaces when present) / `policy` / `--workspace` / `--mode` / `--version` CLI options (`tests/test_policy_and_config.py`).

### Changed

- Flatten `src/siopechat_mcp` into `src/` and map `siopechat_mcp` directly to `src` in `pyproject.toml`.
- Align `README.md`, `README-TR.md`, and `README-RU.md` with the `siopechat-backend` badge header, section skeleton (`Install`, `Quick start`, `Features`, `Development`, `Dependencies`), and reference links, and expand them with `uv`/`pip`/`Homebrew`/planned `Winget`/`AUR` installation options, `.siopechat/{config,policy}.json` configuration & security invariants, and multi-project/multi-AI concurrency documentation.
- Enhance `format_error` and `siope_ask` to translate `RateLimited`, `ChatRateLimit`, `PromptTooLong`, `RequestNotSentError`, and `WebAIProviderError` into actionable MCP payloads (`retry_after`, `message_submitted`, `provider`, `hint`) and surface stream `rate_limited`/`account_paused` warnings (requiring `webai-provider>=2.2.1,<3`).
- Refactor `errors`, `jobs`, `serializers`, and `tools` (`ask`, `chats`, `projects`, `files`) to eliminate duplicated parameter plumbing, artifact/attachment serialization, and error payload assembly (`_AskParams`, `_fanout_targets`, `_list_chats`, `_list_projects`, `serialize_project_attachment`, `truncate_text`, `_SIMPLE_EXCEPTION_MAP`).
- Refactor `policy`, `server`, `cli`, and tool policy checks around `resolve_cli_cap`, `deny_if_capped`, `check_chat_access`, `check_project_access`, `_format_fanout_error`, and `_require_ctx`, removing dead `read_only_error` / `AppContext.read_only` boilerplate.
- Reorganize `src/` into a strict acyclic 5-layer package architecture: `formatting/` (`errors`, `serializers`), `config/` (`workspace`, `settings`, `policy`, `manager`), `runtime/` (`context`, `jobs`, `ask_runner`), `resources.py` / `server.py` / `cli.py`, and thin `tools/` adapters, with all subpackages listed in `pyproject.toml`.

### Fixed

- Map string `tool` selectors (`"web"`, `"research"`, `"image"`) in `siope_ask` to `webaiprovider` tool instances, align `serialize_research` with `ResearchRecord` fields, fix relative `errors` import in `tools._common`, and support static `siope://accounts` resource reads in `mcp>=2,<3`.
- Expand `format_error` to sanitize Bearer/cookie secrets and cover all `ProfileError` subclasses, `DevToolsError`, `AuthenticationError`, `RemoteNotFound`, `FeatureUnavailable`, `UnsupportedOperationError`, `ValueError`, `FileNotFoundError`, `PermissionError`, `TimeoutError`, and `OSError`.
- Fix partial account failure isolation (`return_exceptions=True`) in multi-account `siope_chats(action="list")` and `siope_projects(action="list")`, clean up newly created empty chats when an unsubmitted `siope_ask` fails early, honor `wait_seconds` in multi-target `siope_ask`, validate numeric/string bounds (`limit`, `offset`, `max_bytes`, `timeout`, non-empty `query`), and cancel running backend streams before cancelling background job tasks.
- Enforce strict `--read-only` across all `siope_ask` calls (including `temporary=True`) and apply workspace/scoped policy checks before creating new chats or reading/filtering accounts, chats, projects, files, research, and search results.
- Fix CLI cap precedence (`--read-only --mode deny`), fail-closed handling for corrupt/invalid `policy.json` files, `WeakKeyDictionary` session workspace caching, `~/.siopechat` skipping during MCP `roots` discovery, `accounts.sync` denial when all enabled accounts are restricted, `collect` scope checks, and `default_account` fallback in `chats.create` / `projects.create` / `accounts` mutations.
- Enforce per-job scope filtering/checks in `siope_ask(action='status'|'cancel')`, allow temporary chat follow-ups under `--mode ephemeral`, clean up unsubmitted draft chats on background job failures, prevent completed job statuses from being overwritten on late cancel, and filter `siope://downloads` & `files.list_downloads` across account, project, and chat policies.
- Require `siopechat-backend>=1.3.1,<2` and refresh `uv.lock` so CI resolves `AccountsService.resolve()`, windowed `get_messages()`, and `~/.siopechat` default paths.
- Suppress `asyncio.TimeoutError` explicitly in `AskJobManager.collect()` for Python 3.10 compatibility and pass `ignore_cleanup_errors=True` in the live memory-stream test's `TemporaryDirectory` for Windows SQLite handle release.
