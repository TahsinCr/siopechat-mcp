"""Tests for layered global + workspace config, monotonic policy, hot-reload, and CLI."""

from __future__ import annotations

import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from _fakes import FakeProviderRegistry
from mcp.types import Root
from siopechat_backend import SiopeBackend
from webaiprovider import WebAIProviderType

from siopechat_mcp.cli import main as cli_main
from siopechat_mcp.config import (
    GLOBAL_CONFIG_FILENAME,
    GLOBAL_POLICY_FILENAME,
    LOCAL_CONFIG_FILENAME,
    LOCAL_POLICY_FILENAME,
    PROJECT_DIR_NAME,
    PolicyManager,
    find_workspace_root,
    resolve_cli_cap,
)
from siopechat_mcp.server import create_server


def _tool_data(result: object) -> dict:
    sc = getattr(result, "structured_content", None)
    if sc is not None:
        return dict(sc)
    return json.loads(result.content[0].text)  # type: ignore[attr-defined]


def _write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


class PolicyAndConfigTests(unittest.IsolatedAsyncioTestCase):
    async def test_strict_read_only_vs_ephemeral_mode(self) -> None:
        registry = FakeProviderRegistry()
        with tempfile.TemporaryDirectory() as tmp:
            async with SiopeBackend.open(tmp, provider_factory=registry) as backend:
                await backend.accounts.add_from_cookies(
                    WebAIProviderType.CHATGPT, {"session": "tok"}, label="main"
                )
                ephemeral_srv = create_server(backend=backend, mode="ephemeral", workspace=tmp)

                temp_ok = _tool_data(
                    await ephemeral_srv.call_tool(
                        "siope_ask", {"prompt": "ephemeral ok", "temporary": True}
                    )
                )
                self.assertIn("Echo(ephemeral ok)", temp_ok["text"])

                persist_denied = _tool_data(
                    await ephemeral_srv.call_tool(
                        "siope_ask", {"prompt": "persist no", "temporary": False}
                    )
                )
                self.assertEqual(persist_denied["error"]["code"], "policy_denied")
                self.assertEqual(persist_denied["error"]["effective_mode"], "ephemeral")

                auth_denied = _tool_data(await ephemeral_srv.call_tool("siope_auth", {}))
                self.assertEqual(auth_denied["error"]["code"], "policy_denied")

    async def test_layered_config_override_monotonic_policy_and_no_orphan_chats(self) -> None:
        registry = FakeProviderRegistry()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "backend"
            ws = Path(tmp) / "repo_a"
            ws.mkdir()

            async with SiopeBackend.open(root, provider_factory=registry) as backend:
                acc_work = await backend.accounts.add_from_cookies(
                    WebAIProviderType.CHATGPT, {"session": "tok1"}, label="work"
                )
                acc_pers = await backend.accounts.add_from_cookies(
                    WebAIProviderType.CLAUDE, {"session": "tok2"}, label="personal"
                )
                proj_allowed = await backend.projects.create(acc_work.key, "AllowedProj")
                proj_ro = await backend.projects.create(acc_work.key, "ReadOnlyProj")
                chat_ro = await backend.chats.create(
                    acc_work.key, title="Protected Chat", project_id=proj_allowed.id
                )

                # Global config + policy: cap personal=deny, global default=read-write
                _write_json(
                    backend.paths.config_dir / GLOBAL_CONFIG_FILENAME,
                    {"default_account": acc_pers.key, "default_effort": "low"},
                )
                _write_json(
                    backend.paths.config_dir / GLOBAL_POLICY_FILENAME,
                    {"default": "read-write", "accounts": {acc_pers.key: "deny"}},
                )

                # Local workspace config overrides defaults & attempts to escalate personal=read-write!
                _write_json(
                    ws / PROJECT_DIR_NAME / LOCAL_CONFIG_FILENAME,
                    {
                        "default_account": acc_work.key,
                        "default_model": "gpt-custom",
                        "default_effort": "high",
                    },
                )
                _write_json(
                    ws / PROJECT_DIR_NAME / LOCAL_POLICY_FILENAME,
                    {
                        "default": "read-only",
                        "accounts": {acc_pers.key: "read-write", acc_work.key: "read-only"},
                        "projects": {proj_allowed.id: "read-write"},
                        "chats": {chat_ro.id: "read-only"},
                    },
                )

                srv = create_server(backend=backend, workspace=ws)

                # Resource & account list hide denied personal account
                acc_res = json.loads(
                    next(iter(await srv.read_resource("siope://accounts"))).content
                )
                self.assertEqual([a["key"] for a in acc_res["accounts"]], [acc_work.key])

                list_res = _tool_data(await srv.call_tool("siope_accounts", {"action": "list"}))
                self.assertEqual([a["key"] for a in list_res["accounts"]], [acc_work.key])

                # Global deny wins over local read-write escalation attempt
                pers_blocked = _tool_data(
                    await srv.call_tool("siope_ask", {"prompt": "secret", "account": acc_pers.key})
                )
                self.assertEqual(pers_blocked["error"]["code"], "policy_denied")
                self.assertEqual(pers_blocked["error"]["effective_mode"], "deny")

                # Chat-level read-only overrides project-level read-write
                chat_ro_blocked = _tool_data(
                    await srv.call_tool("siope_ask", {"prompt": "mutate", "chat_id": chat_ro.id})
                )
                self.assertEqual(chat_ro_blocked["error"]["code"], "policy_denied")
                self.assertEqual(chat_ro_blocked["error"]["effective_mode"], "read-only")

                # Default account in local config (acc_work) + proj_ro (inherits read-only) blocks WITHOUT orphan chat
                before_chats = (await backend.chats.list(acc_work.key)).items
                proj_ro_blocked = _tool_data(
                    await srv.call_tool(
                        "siope_ask", {"prompt": "no orphan", "project_id": proj_ro.id}
                    )
                )
                self.assertEqual(proj_ro_blocked["error"]["code"], "policy_denied")
                after_chats = (await backend.chats.list(acc_work.key)).items
                self.assertEqual(len(before_chats), len(after_chats))

                # proj_allowed allows write and picks up local config defaults (work account, gpt-custom model)
                allowed_ok = _tool_data(
                    await srv.call_tool(
                        "siope_ask", {"prompt": "hello proj", "project_id": proj_allowed.id}
                    )
                )
                self.assertEqual(allowed_ok["account_key"], acc_work.key)
                self.assertEqual(allowed_ok["effort"], "high")
                self.assertIn("Echo(hello proj)", allowed_ok["text"])

                # Local file edit triggers hot-reload immediately
                _write_json(
                    ws / PROJECT_DIR_NAME / LOCAL_POLICY_FILENAME,
                    {"default": "read-only", "projects": {proj_allowed.id: "read-only"}},
                )
                reloaded_blocked = _tool_data(
                    await srv.call_tool(
                        "siope_ask", {"prompt": "after edit", "project_id": proj_allowed.id}
                    )
                )
                self.assertEqual(reloaded_blocked["error"]["code"], "policy_denied")

    async def test_multi_workspace_isolation_and_dynamic_mcp_roots(self) -> None:
        registry = FakeProviderRegistry()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "backend"
            ws_a = Path(tmp) / "project_alpha"
            ws_b = Path(tmp) / "project_beta"
            ws_a.mkdir()
            ws_b.mkdir()
            _write_json(ws_a / PROJECT_DIR_NAME / LOCAL_POLICY_FILENAME, {"default": "read-only"})
            _write_json(
                ws_b / PROJECT_DIR_NAME / LOCAL_POLICY_FILENAME,
                {"default": "read-write", "accounts": {}},
            )

            async with SiopeBackend.open(root, provider_factory=registry) as backend:
                await backend.accounts.add_from_cookies(
                    WebAIProviderType.CHATGPT, {"session": "tok"}, label="main"
                )
                srv_a = create_server(backend=backend, workspace=ws_a)
                srv_b = create_server(backend=backend, workspace=ws_b)

                res_a = _tool_data(await srv_a.call_tool("siope_ask", {"prompt": "from a"}))
                res_b = _tool_data(await srv_b.call_tool("siope_ask", {"prompt": "from b"}))
                self.assertEqual(res_a["error"]["code"], "policy_denied")
                self.assertIn("Echo(from b)", res_b["text"])

                # Also verify PolicyManager dynamic MCP roots discovery per session
                pm = PolicyManager(config_dir=backend.paths.config_dir)

                async def _fake_list_roots_a() -> SimpleNamespace:
                    return SimpleNamespace(roots=[Root(uri=ws_a.as_uri(), name="alpha")])

                async def _fake_list_roots_b() -> SimpleNamespace:
                    return SimpleNamespace(roots=[Root(uri=ws_b.as_uri(), name="beta")])

                ctx_a = SimpleNamespace(
                    request_context=SimpleNamespace(
                        session=SimpleNamespace(list_roots=_fake_list_roots_a)
                    )
                )
                ctx_b = SimpleNamespace(
                    request_context=SimpleNamespace(
                        session=SimpleNamespace(list_roots=_fake_list_roots_b)
                    )
                )
                rt_a = await pm.resolve_for_ctx(ctx_a)
                rt_b = await pm.resolve_for_ctx(ctx_b)
                self.assertEqual(rt_a.policy.workspace, ws_a.resolve())
                self.assertEqual(rt_a.policy.global_effective_default, "read-only")
                self.assertEqual(rt_b.policy.workspace, ws_b.resolve())
                self.assertEqual(rt_b.policy.global_effective_default, "read-write")

    def test_cli_init_and_policy_commands_and_home_skip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake_home = Path(tmp) / "home"
            repo = Path(tmp) / "my_repo"
            nested = repo / "src" / "sub"
            nested.mkdir(parents=True)
            (fake_home / PROJECT_DIR_NAME).mkdir(parents=True)

            # Should never treat ~/.siopechat as a project workspace
            with patch("pathlib.Path.home", return_value=fake_home):
                self.assertIsNone(find_workspace_root(fake_home / "notes"))

            buf_local = io.StringIO()
            with contextlib.redirect_stdout(buf_local):
                rc = cli_main(["init", "--workspace", str(repo), "--mode", "ephemeral"])
            self.assertEqual(rc, 0)
            local_out = json.loads(buf_local.getvalue())
            self.assertEqual(local_out["scope"], "workspace")
            self.assertTrue((repo / PROJECT_DIR_NAME / LOCAL_CONFIG_FILENAME).is_file())
            self.assertTrue((repo / PROJECT_DIR_NAME / LOCAL_POLICY_FILENAME).is_file())
            with patch("pathlib.Path.home", return_value=fake_home):
                self.assertEqual(find_workspace_root(nested), repo.resolve())

            data_root = Path(tmp) / "global_root"
            buf_global = io.StringIO()
            with contextlib.redirect_stdout(buf_global):
                rc_g = cli_main(
                    ["init", "--global", "--data-dir", str(data_root), "--mode", "read-only"]
                )
            self.assertEqual(rc_g, 0)
            self.assertTrue((data_root / "config" / GLOBAL_CONFIG_FILENAME).is_file())
            self.assertTrue((data_root / "config" / GLOBAL_POLICY_FILENAME).is_file())

            # Global read-only caps local ephemeral down to read-only
            buf_pol = io.StringIO()
            with contextlib.redirect_stdout(buf_pol):
                rc_p = cli_main(["policy", "--workspace", str(repo), "--data-dir", str(data_root)])
            self.assertEqual(rc_p, 0)
            pol_out = json.loads(buf_pol.getvalue())
            self.assertEqual(pol_out["policy"]["default"], "read-only")
            self.assertEqual(os.path.normpath(pol_out["policy"]["workspace"]), str(repo.resolve()))

            # `--read-only --mode deny` must resolve monotonically to `deny`
            self.assertEqual(resolve_cli_cap(read_only=True, mode="deny"), "deny")
            buf_cap = io.StringIO()
            with contextlib.redirect_stdout(buf_cap):
                rc_c = cli_main(
                    [
                        "policy",
                        "--workspace",
                        str(repo),
                        "--data-dir",
                        str(data_root),
                        "--read-only",
                        "--mode",
                        "deny",
                    ]
                )
            self.assertEqual(rc_c, 0)
            self.assertEqual(json.loads(buf_cap.getvalue())["policy"]["default"], "deny")

            # Local `init` inherits global mcp-config/mcp-policy (stripping data_dir) unless --mode overrides
            _write_json(
                data_root / "config" / GLOBAL_CONFIG_FILENAME,
                {"default_account": "chatgpt:work", "data_dir": "/custom/db"},
            )
            _write_json(
                data_root / "config" / GLOBAL_POLICY_FILENAME,
                {"default": "ephemeral", "accounts": {"claude:pers": "deny"}},
            )
            repo2 = Path(tmp) / "repo_inherited"
            repo2.mkdir()
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(
                    cli_main(["init", "--workspace", str(repo2), "--data-dir", str(data_root)]), 0
                )
            copied_cfg = json.loads(
                (repo2 / PROJECT_DIR_NAME / LOCAL_CONFIG_FILENAME).read_text(encoding="utf-8")
            )
            copied_pol = json.loads(
                (repo2 / PROJECT_DIR_NAME / LOCAL_POLICY_FILENAME).read_text(encoding="utf-8")
            )
            self.assertEqual(copied_cfg, {"default_account": "chatgpt:work"})
            self.assertEqual(
                copied_pol, {"default": "ephemeral", "accounts": {"claude:pers": "deny"}}
            )

            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(
                    cli_main(
                        [
                            "init",
                            "--workspace",
                            str(repo2),
                            "--data-dir",
                            str(data_root),
                            "--mode",
                            "read-only",
                            "--force",
                        ]
                    ),
                    0,
                )
            overridden_pol = json.loads(
                (repo2 / PROJECT_DIR_NAME / LOCAL_POLICY_FILENAME).read_text(encoding="utf-8")
            )
            self.assertEqual(overridden_pol["default"], "read-only")
            self.assertEqual(overridden_pol["accounts"], {"claude:pers": "deny"})

    async def test_corrupt_policy_fails_closed_home_root_skip_sync_deny_and_default_account(
        self,
    ) -> None:
        registry = FakeProviderRegistry()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "backend"
            fake_home = Path(tmp) / "home"
            (fake_home / PROJECT_DIR_NAME).mkdir(parents=True)
            _write_json(
                fake_home / PROJECT_DIR_NAME / LOCAL_POLICY_FILENAME, {"default": "read-write"}
            )
            ws = Path(tmp) / "workspace"
            ws.mkdir()

            async with SiopeBackend.open(root, provider_factory=registry) as backend:
                acc1 = await backend.accounts.add_from_cookies(
                    WebAIProviderType.CHATGPT, {"session": "tok1"}, label="first"
                )
                acc2 = await backend.accounts.add_from_cookies(
                    WebAIProviderType.CLAUDE, {"session": "tok2"}, label="second"
                )

                # 1. Corrupt local policy.json fails closed to `deny` and surfaces error in siope://policy
                corrupt_pol = ws / PROJECT_DIR_NAME / LOCAL_POLICY_FILENAME
                corrupt_pol.parent.mkdir(parents=True, exist_ok=True)
                corrupt_pol.write_text("{not valid json", encoding="utf-8")

                srv = create_server(backend=backend, workspace=ws)
                pol_res = json.loads(next(iter(await srv.read_resource("siope://policy"))).content)
                self.assertEqual(pol_res["policy"]["default"], "deny")
                self.assertIn("Failed to parse policy.json", pol_res["policy"]["error"])
                blocked = _tool_data(await srv.call_tool("siope_accounts", {"action": "list"}))
                self.assertEqual(blocked["error"]["code"], "policy_denied")

                # Invalid explicit `default` mode also fails closed to `deny`
                _write_json(corrupt_pol, {"default": "readonly"})
                inv_pol_res = json.loads(
                    next(iter(await srv.read_resource("siope://policy"))).content
                )
                self.assertEqual(inv_pol_res["policy"]["default"], "deny")
                self.assertIn("Invalid default mode", inv_pol_res["policy"]["error"])

                _write_json(corrupt_pol, {"accounts": ["invalid"]})
                blocked = _tool_data(await srv.call_tool("siope_accounts", {"action": "list"}))
                self.assertEqual(blocked["error"]["code"], "policy_denied")

                # 2. MCP roots returning home directory skips ~/.siopechat instead of treating ~ as a project
                pm = PolicyManager(config_dir=backend.paths.config_dir)

                async def _home_roots() -> SimpleNamespace:
                    return SimpleNamespace(roots=[Root(uri=fake_home.as_uri(), name="home")])

                home_ctx = SimpleNamespace(
                    request_context=SimpleNamespace(session=SimpleNamespace(list_roots=_home_roots))
                )
                with (
                    patch("pathlib.Path.home", return_value=fake_home),
                    patch("pathlib.Path.cwd", return_value=fake_home),
                ):
                    rt_home = await pm.resolve_for_ctx(home_ctx)
                self.assertIsNone(rt_home.policy.workspace)

                # 3. `accounts.sync` returns policy_denied when all enabled accounts are read-only
                _write_json(corrupt_pol, {"default": "read-only"})
                sync_err = _tool_data(await srv.call_tool("siope_accounts", {"action": "sync"}))
                self.assertEqual(sync_err["error"]["code"], "policy_denied")

                # 4. `chats.create` and `projects.create` honor `default_account` from workspace config
                _write_json(corrupt_pol, {"default": "read-write"})
                _write_json(
                    ws / PROJECT_DIR_NAME / LOCAL_CONFIG_FILENAME, {"default_account": acc2.key}
                )
                proj_res = _tool_data(
                    await srv.call_tool("siope_projects", {"action": "create", "name": "WsProj"})
                )
                self.assertEqual(proj_res["project"]["account_key"], acc2.key)
                self.assertNotEqual(proj_res["project"]["account_key"], acc1.key)
                chat_res = _tool_data(
                    await srv.call_tool("siope_chats", {"action": "create", "title": "WsChat"})
                )
                self.assertEqual(chat_res["chat"]["account_key"], acc2.key)

    async def test_job_policy_enforcement_ephemeral_followup_and_resource_allowlist(self) -> None:
        registry = FakeProviderRegistry()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "backend"
            ws = Path(tmp) / "ws_jobs"
            ws.mkdir()

            async with SiopeBackend.open(root, provider_factory=registry) as backend:
                acc1 = await backend.accounts.add_from_cookies(
                    WebAIProviderType.CHATGPT, {"session": "tok1"}, label="first"
                )
                acc2 = await backend.accounts.add_from_cookies(
                    WebAIProviderType.CLAUDE, {"session": "tok2"}, label="second"
                )

                # 1. Start a temporary chat under ephemeral mode and send a follow-up without temporary=True
                ephem_srv = create_server(backend=backend, mode="ephemeral", workspace=ws)
                t1 = _tool_data(
                    await ephem_srv.call_tool(
                        "siope_ask",
                        {"prompt": "first ephemeral", "account": acc1.key, "temporary": True},
                    )
                )
                t2 = _tool_data(
                    await ephem_srv.call_tool(
                        "siope_ask",
                        {"prompt": "follow-up ephemeral", "chat_id": t1["chat_id"]},
                    )
                )
                self.assertIn("Echo(follow-up ephemeral)", t2["text"])

                # 2. Background jobs respect hot-reloaded deny policy for status/collect/cancel
                rw_srv = create_server(backend=backend, workspace=ws)
                j1 = _tool_data(
                    await rw_srv.call_tool(
                        "siope_ask",
                        {"prompt": "job one", "account": acc1.key, "background": True},
                    )
                )
                j2 = _tool_data(
                    await rw_srv.call_tool(
                        "siope_ask",
                        {"prompt": "job two", "account": acc2.key, "background": True},
                    )
                )
                _write_json(
                    ws / PROJECT_DIR_NAME / LOCAL_POLICY_FILENAME,
                    {"default": "deny", "accounts": {acc1.key: "read-only"}},
                )

                status_all = _tool_data(await rw_srv.call_tool("siope_ask", {"action": "status"}))
                visible_ids = [j["job_id"] for j in status_all["jobs"]]
                self.assertIn(j1["job_id"], visible_ids)
                self.assertNotIn(j2["job_id"], visible_ids)

                denied_status = _tool_data(
                    await rw_srv.call_tool(
                        "siope_ask", {"action": "status", "job_id": j2["job_id"]}
                    )
                )
                self.assertEqual(denied_status["error"]["code"], "policy_denied")

                denied_cancel = _tool_data(
                    await rw_srv.call_tool(
                        "siope_ask", {"action": "cancel", "job_id": j1["job_id"]}
                    )
                )
                self.assertEqual(denied_cancel["error"]["code"], "policy_denied")

                c1 = _tool_data(
                    await rw_srv.call_tool(
                        "siope_ask",
                        {"action": "collect", "job_id": j1["job_id"], "wait_seconds": 5},
                    )
                )
                self.assertEqual(c1["status"], "completed")

                # 3. `default: deny` + allowlisted account exposes allowed account & filters downloads
                acc_res = json.loads(
                    next(iter(await rw_srv.read_resource("siope://accounts"))).content
                )
                self.assertEqual([a["key"] for a in acc_res["accounts"]], [acc1.key])
                dl_res = json.loads(
                    next(iter(await rw_srv.read_resource("siope://downloads"))).content
                )
                self.assertEqual(dl_res["downloads"], [])
