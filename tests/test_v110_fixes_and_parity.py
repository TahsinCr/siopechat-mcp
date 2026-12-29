"""Regression tests for siopechat-mcp v1.1.0 bug fixes, policy checks, and v2.0.4 parity."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from typing import Any

from siopechat_backend import (
    AccountInfo,
    ArtifactRecord,
    BackendError,
    MessageRecord,
    ResearchRecord,
    StreamUpdate,
)

from siopechat_mcp.config.manager import PolicyManager
from siopechat_mcp.config.settings import McpConfig
from siopechat_mcp.formatting.errors import format_error
from siopechat_mcp.server import create_server
from tests._fakes import FakeSiopeBackend


def _seed(
    backend: FakeSiopeBackend,
    key: str = "chatgpt:main",
    provider: str = "chatgpt",
    label: str = "main",
) -> AccountInfo:
    acc = AccountInfo(key=key, provider=provider, label=label, enabled=True, authenticated=True)
    backend._accounts[key] = acc
    return acc


def _data(res: Any) -> dict[str, Any]:
    if isinstance(res, dict):
        return res
    if isinstance(res, tuple) and len(res) == 2 and isinstance(res[1], dict):
        return res[1]
    if hasattr(res, "content") and res.content:
        return json.loads(res.content[0].text)
    raise AssertionError(f"Unexpected tool result: {res!r}")


class V110FixesAndParityTests(unittest.IsolatedAsyncioTestCase):
    async def test_long_chat_reads_artifacts_and_research_use_get_all_messages(self) -> None:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            backend = FakeSiopeBackend(tmp)
            acc = _seed(backend)
            chat = await backend.chats.create(acc.key, title="Long Chat")
            stored = backend._chats[chat.id]
            msgs: list[MessageRecord] = []
            for i in range(620):
                art = (
                    (ArtifactRecord(id="art_late", name="late.txt", kind="file"),) if i == 5 else ()
                )
                res = (
                    ResearchRecord(status="completed", plan_title="Late Plan") if i == 10 else None
                )
                msgs.append(
                    MessageRecord(
                        id=f"m_{i}",
                        chat_id=chat.id,
                        ordinal=i,
                        role="user" if i % 2 == 0 else "assistant",
                        text=f"msg {i}",
                        artifacts=art,
                        research=res,
                    )
                )
            stored.messages = msgs
            server = create_server(backend=backend)  # type: ignore[arg-type]

            full = _data(
                await server.call_tool("siope_chats", {"action": "read", "chat_id": chat.id})
            )
            self.assertEqual(full["total_messages"], 620)
            self.assertEqual(len(full["messages"]), 620)
            self.assertFalse(full.get("has_older", False))

            arts = _data(
                await server.call_tool(
                    "siope_files", {"action": "list_artifacts", "chat_id": chat.id}
                )
            )
            self.assertEqual([a["id"] for a in arts["artifacts"]], ["art_late"])

            rstatus = _data(
                await server.call_tool(
                    "siope_research",
                    {"action": "status", "chat_id": chat.id, "message_id": "m_10"},
                )
            )
            self.assertEqual(rstatus["research"]["status"], "completed")

    async def test_multi_account_list_paginates_past_500_without_truncation(self) -> None:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            backend = FakeSiopeBackend(tmp)
            acc = _seed(backend)
            for i in range(540):
                await backend.chats.create(acc.key, title=f"Bulk {i}")
            server = create_server(backend=backend)  # type: ignore[arg-type]

            listed = _data(await server.call_tool("siope_chats", {"action": "list"}))
            self.assertGreaterEqual(listed["total"], 540)
            self.assertEqual(len(listed["chats"]), listed["total"])
            self.assertFalse(listed.get("has_more", False))

    async def test_ask_rejects_incompatible_model_before_creating_chat_and_guards_edit_retry(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            backend = FakeSiopeBackend(tmp)
            acc = _seed(backend)
            # Seed a work-mode model incompatible with temporary chats
            from siopechat_backend import ModelInfo

            backend._models[acc.key] = (
                ModelInfo(
                    id="gpt-6-wm-only",
                    title="WM Only",
                    provider="chatgpt",
                    work_mode=True,
                    supports_temporary=False,
                ),
            )
            before_count = len(backend._chats)
            server = create_server(backend=backend)  # type: ignore[arg-type]

            err = _data(
                await server.call_tool(
                    "siope_ask",
                    {
                        "prompt": "Hi",
                        "account": acc.key,
                        "model": "gpt-6-wm-only",
                        "temporary": True,
                    },
                )
            )
            self.assertEqual(err["error"]["code"], "validation_error")
            self.assertEqual(len(backend._chats), before_count)

            # edit/retry must reject tool and attachments explicitly
            edit_tool = _data(
                await server.call_tool(
                    "siope_ask",
                    {
                        "action": "edit",
                        "chat_id": "c_any",
                        "message_id": "m_any",
                        "prompt": "Updated",
                        "tool": "web",
                    },
                )
            )
            self.assertEqual(edit_tool["error"]["code"], "validation_error")

            retry_att = _data(
                await server.call_tool(
                    "siope_ask",
                    {
                        "action": "retry",
                        "chat_id": "c_any",
                        "message_id": "m_any",
                        "attachments": ["/tmp/a.txt"],
                    },
                )
            )
            self.assertEqual(retry_att["error"]["code"], "validation_error")

    async def test_stream_error_preserves_provider(self) -> None:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            backend = FakeSiopeBackend(tmp)
            acc = _seed(backend)
            chat = await backend.chats.create(acc.key, title="Err Chat")

            async def _boom_send(*_args: Any, **_kwargs: Any):
                yield StreamUpdate(kind="error", chat_id=chat.id, error="synthetic boom")

            backend.messages.send = _boom_send  # type: ignore[method-assign]
            server = create_server(backend=backend)  # type: ignore[arg-type]

            res = _data(
                await server.call_tool("siope_ask", {"chat_id": chat.id, "prompt": "Hello"})
            )
            self.assertEqual(res["error"]["code"], "stream_error")
            self.assertEqual(res["error"]["provider"], "chatgpt")

    async def test_schedules_policy_isolation_get_timezone_notify_and_trim(self) -> None:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            ws = Path(tmp) / "ws"
            (ws / ".siopechat").mkdir(parents=True)
            (ws / ".siopechat" / "policy.json").write_text(
                json.dumps(
                    {
                        "default": "read-write",
                        "accounts": {"gemini:alt": "deny"},
                    }
                ),
                encoding="utf-8",
            )
            backend = FakeSiopeBackend(tmp)
            acc_main = _seed(backend)
            _seed(backend, key="gemini:alt", provider="gemini", label="alt")
            allowed_chat = await backend.chats.create(acc_main.key, title="Allowed")
            denied_chat = await backend.chats.create("gemini:alt", title="Denied")
            s_ok = await backend.schedules.create(
                "OK",
                "0 9 * * *",
                kind="cron",
                timezone="Europe/Istanbul",
                account_key=acc_main.key,
                chat_id=allowed_chat.id,
                prompt="hi",
                notify=False,
            )
            s_denied = await backend.schedules.create(
                "Secret",
                "0 10 * * *",
                kind="cron",
                account_key="gemini:alt",
                chat_id=denied_chat.id,
                prompt="secret",
            )

            server = create_server(backend=backend, workspace=ws)  # type: ignore[arg-type]

            listed = _data(await server.call_tool("siope_schedules", {"action": "list"}))
            self.assertEqual([s["id"] for s in listed["schedules"]], [s_ok.id])

            got_ok = _data(
                await server.call_tool("siope_schedules", {"action": "get", "schedule_id": s_ok.id})
            )
            self.assertEqual(got_ok["schedule"]["timezone"], "Europe/Istanbul")
            self.assertFalse(got_ok["schedule"]["notify"])

            # Preserve notify=False when update omits notify
            upd = _data(
                await server.call_tool(
                    "siope_schedules",
                    {"action": "update", "schedule_id": s_ok.id, "title": "OK 2"},
                )
            )
            self.assertFalse(upd["schedule"]["notify"])

            # Now explicitly flip notify=True
            upd2 = _data(
                await server.call_tool(
                    "siope_schedules",
                    {"action": "update", "schedule_id": s_ok.id, "notify": True},
                )
            )
            self.assertTrue(upd2["schedule"]["notify"])

            # Blank title/when/prompt rejected
            blank = _data(
                await server.call_tool(
                    "siope_schedules",
                    {"action": "create", "title": "   ", "when": "0 9 * * *", "prompt": "hi"},
                )
            )
            self.assertEqual(blank["error"]["code"], "validation_error")

            # Policy denies creating on denied chat_id and mutating/reading denied schedule
            for args in (
                {
                    "action": "create",
                    "title": "Bad",
                    "when": "0 9 * * *",
                    "kind": "cron",
                    "chat_id": denied_chat.id,
                    "prompt": "nope",
                },
                {"action": "get", "schedule_id": s_denied.id},
                {"action": "update", "schedule_id": s_denied.id, "title": "Nope"},
                {"action": "toggle", "schedule_id": s_denied.id, "enabled": False},
                {"action": "delete", "schedule_id": s_denied.id},
            ):
                res = _data(await server.call_tool("siope_schedules", args))
                self.assertEqual(res["error"]["code"], "policy_denied", f"Expected deny for {args}")

    async def test_v204_parity_move_unassign_profiles_memory_share_auth_and_remove_download(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            backend = FakeSiopeBackend(tmp)
            acc = _seed(backend)
            proj = await backend.projects.create(acc.key, "Proj", memory_share=False)
            chat = await backend.chats.create(acc.key, title="Movable", project_id=proj.id)
            server = create_server(backend=backend)  # type: ignore[arg-type]

            # Unassign chat from project with "none"
            moved = _data(
                await server.call_tool(
                    "siope_chats", {"action": "move", "chat_id": chat.id, "project_id": "none"}
                )
            )
            self.assertNotIn("project_id", moved["chat"])

            # Projects create memory_share forwarding
            created_proj = _data(
                await server.call_tool(
                    "siope_projects",
                    {
                        "action": "create",
                        "account": acc.key,
                        "name": "Isolated",
                        "memory_share": False,
                    },
                )
            )
            self.assertEqual(created_proj["project"]["memory_scope"], "project_only")

            # browser_profiles
            profs = _data(await server.call_tool("siope_accounts", {"action": "browser_profiles"}))
            self.assertIn("profiles", profs)

            # auth login rejects "all" and forwards profile_id + label
            bad_login = _data(
                await server.call_tool("siope_auth", {"mode": "login", "provider": "all"})
            )
            self.assertEqual(bad_login["error"]["code"], "validation_error")

            good_login = _data(
                await server.call_tool(
                    "siope_auth",
                    {
                        "mode": "login",
                        "provider": "chatgpt",
                        "browser": "chrome",
                        "profile": "Profile 2",
                        "label": "work",
                    },
                )
            )
            self.assertEqual(good_login["added"][0]["label"], "work")
            self.assertEqual(good_login["added"][0]["auth_profile"], "Profile 2")

            # remove_download
            from siopechat_backend import DownloadRecord

            dl_file = Path(tmp) / "sample.txt"
            dl_file.write_text("hi", encoding="utf-8")
            backend._downloads["dl_1"] = DownloadRecord(
                id="dl_1",
                account_key=acc.key,
                chat_id=chat.id,
                title="sample",
                name="sample.txt",
                path=str(dl_file),
                mime_type="text/plain",
                size_bytes=2,
                state="completed",
            )
            rm = _data(
                await server.call_tool(
                    "siope_files",
                    {"action": "remove_download", "download_id": "dl_1", "delete_file": True},
                )
            )
            self.assertTrue(rm["deleted"])
            self.assertFalse(dl_file.exists())

    def test_settings_timeout_finite_error_mapping_and_lru_cache(self) -> None:
        self.assertIsNone(McpConfig.from_layers({"tool_timeout": float("nan")}, {}).tool_timeout)
        self.assertIsNone(McpConfig.from_layers({"tool_timeout": float("inf")}, {}).tool_timeout)
        self.assertEqual(McpConfig.from_layers({"tool_timeout": 12.5}, {}).tool_timeout, 12.5)

        err = format_error(
            BackendError(
                "No supported Chromium browser executable found (set WP_BROWSER_BIN to override)",
                code="auth_error",
                provider="chatgpt",
            ),
            provider="chatgpt",
        )
        self.assertEqual(err["error"]["code"], "auth_browser_not_found")
        self.assertIn("WP_BROWSER_BIN", err["error"]["hint"])

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            pm = PolicyManager(config_dir=Path(tmp))
            for i in range(70):
                ws = Path(tmp) / f"ws_{i}"
                ws.mkdir()
                pm.get(ws)
            self.assertEqual(len(pm._cache), 64)
            # Oldest workspaces evicted, most recent preserved
            self.assertNotIn((Path(tmp) / "ws_0").resolve(), pm._cache)
            self.assertIn((Path(tmp) / "ws_69").resolve(), pm._cache)

    async def test_audit_hardening_mismatched_schedule_account_scoped_delete_and_gap_tail(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            ws = Path(tmp) / "ws"
            (ws / ".siopechat").mkdir(parents=True)
            (ws / ".siopechat" / "policy.json").write_text(
                json.dumps({"default": "read-write", "accounts": {"gemini:alt": "deny"}}),
                encoding="utf-8",
            )
            backend = FakeSiopeBackend(tmp)
            acc_main = _seed(backend)
            _seed(backend, key="claude:ok", provider="claude", label="ok")
            _seed(backend, key="gemini:alt", provider="gemini", label="alt")
            c_main = await backend.chats.create(acc_main.key, title="Gap Chat")
            c_claude = await backend.chats.create("claude:ok", title="Other Allowed")
            backend._chats[c_main.id].messages = [
                MessageRecord(id="g0", chat_id=c_main.id, ordinal=0, role="user", text="a"),
                MessageRecord(id="g2", chat_id=c_main.id, ordinal=2, role="assistant", text="b"),
                MessageRecord(id="g5", chat_id=c_main.id, ordinal=5, role="user", text="c"),
            ]
            server = create_server(backend=backend, workspace=ws)  # type: ignore[arg-type]

            # Mismatched account vs chat_id rejected cleanly on schedule create
            bad_sched = _data(
                await server.call_tool(
                    "siope_schedules",
                    {
                        "action": "create",
                        "title": "Mismatch",
                        "when": "0 9 * * *",
                        "kind": "cron",
                        "account": "chatgpt:main",
                        "chat_id": c_claude.id,
                        "prompt": "hi",
                    },
                )
            )
            self.assertEqual(bad_sched["error"]["code"], "validation_error")

            # Unknown download under scoped policy fails closed with not_found
            rm_missing = _data(
                await server.call_tool(
                    "siope_files",
                    {"action": "remove_download", "download_id": "dl_missing"},
                )
            )
            self.assertEqual(rm_missing["error"]["code"], "not_found")

            # chat_tail resource reports exact count even with ordinal gaps when !has_older
            raw_tail = await server.read_resource(f"siope://chat/{c_main.id}/tail")
            tail_text = raw_tail[0].content if isinstance(raw_tail, list) else raw_tail
            tail_payload = json.loads(tail_text)
            self.assertEqual(tail_payload["total_messages"], 3)

    async def test_cleanup_unsubmitted_chat_handles_rust_none_submitted(self) -> None:
        from dataclasses import replace

        from siopechat_mcp.runtime.ask_runner import cleanup_unsubmitted_chat

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            backend = FakeSiopeBackend(tmp)
            acc = _seed(backend, key="claude:main", provider="claude", label="main")
            draft = await backend.chats.create(acc.key, title="Empty Draft")
            backend._chats[draft.id].summary = replace(
                backend._chats[draft.id].summary, remote_id=None
            )
            err = BackendError("Provider denied access (HTTP 403)", code="backend_error")
            self.assertIsNone(err.message_submitted)
            await cleanup_unsubmitted_chat(
                backend, created_new=True, is_temporary=False, chat_id=draft.id, exc=err
            )
            self.assertNotIn(draft.id, backend._chats)

            # Must NOT delete a chat that already has messages.
            with_msg = await backend.chats.create(acc.key, title="Submitted")
            backend._chats[with_msg.id].summary = replace(
                backend._chats[with_msg.id].summary, remote_id=None
            )
            backend._chats[with_msg.id].messages = [
                MessageRecord(id="m1", chat_id=with_msg.id, ordinal=0, role="user", text="hi")
            ]
            await cleanup_unsubmitted_chat(
                backend, created_new=True, is_temporary=False, chat_id=with_msg.id, exc=err
            )
            self.assertIn(with_msg.id, backend._chats)

            # Must NOT delete a chat with a remote_id even if local messages are empty.
            with_rid = await backend.chats.create(acc.key, title="Remote")
            backend._chats[with_rid.id].summary = replace(
                backend._chats[with_rid.id].summary, remote_id="rm_123"
            )
            await cleanup_unsubmitted_chat(
                backend, created_new=True, is_temporary=False, chat_id=with_rid.id, exc=err
            )
            self.assertIn(with_rid.id, backend._chats)

            # Must NOT delete when message_submitted is explicitly True.
            explicit_true = await backend.chats.create(acc.key, title="Explicit True")
            err_true = BackendError("late err", code="backend_error", message_submitted=True)
            await cleanup_unsubmitted_chat(
                backend,
                created_new=True,
                is_temporary=False,
                chat_id=explicit_true.id,
                exc=err_true,
            )
            self.assertIn(explicit_true.id, backend._chats)

    async def test_project_attach_resolves_missing_id_from_list_attachments(self) -> None:
        from unittest.mock import AsyncMock

        from siopechat_backend import ProjectAttachmentRecord

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            backend = FakeSiopeBackend(tmp)
            acc = _seed(backend, key="grok:main", provider="grok", label="main")
            proj = await backend.projects.create(acc.key, "Grok Proj")
            sample = Path(tmp) / "note.txt"
            sample.write_text("hello", encoding="utf-8")

            backend.projects.add_attachment = AsyncMock(  # type: ignore[method-assign]
                return_value=ProjectAttachmentRecord(
                    id="", project_id=proj.id, name="", mime_type="", size_bytes=5
                )
            )
            backend.projects.list_attachments = AsyncMock(  # type: ignore[method-assign]
                return_value=(
                    ProjectAttachmentRecord(
                        id="att_grok_1",
                        project_id=proj.id,
                        name="note.txt",
                        mime_type="text/plain",
                        size_bytes=None,
                    ),
                )
            )

            server = create_server(backend=backend)  # type: ignore[arg-type]
            res = _data(
                await server.call_tool(
                    "siope_projects",
                    {"action": "attach", "project_id": proj.id, "file_path": str(sample)},
                )
            )
            self.assertEqual(res["attachment"]["id"], "att_grok_1")
            self.assertEqual(res["attachment"]["name"], "note.txt")
            self.assertEqual(res["attachment"]["mime_type"], "text/plain")
            self.assertEqual(res["attachment"]["size_bytes"], 5)


if __name__ == "__main__":
    unittest.main()
