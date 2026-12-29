"""v2 RPC-only tests for MCP errors, siope_schedules, daemon metadata, and mock daemon IPC."""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from siopechat_backend import (
    AccountAuthError,
    AppPaths,
    BackendError,
    DuplicateSessionError,
    ProfileError,
    RateLimitedError,
    SiopeBackend,
)

from siopechat_mcp.formatting.errors import format_error
from siopechat_mcp.server import create_server


def _tool_data(result: Any) -> dict[str, Any]:
    if result.structured_content is not None:
        return dict(result.structured_content)
    return json.loads(result.content[0].text)


def _find_daemon_bin() -> str | None:
    on_path = shutil.which("siopechat-daemon")
    if on_path:
        return on_path
    sibling = (
        Path(__file__).resolve().parents[2]
        / "siopechat-backend"
        / "target"
        / "debug"
        / "siopechat-daemon"
    )
    if sibling.is_file() and os.access(sibling, os.X_OK):
        return str(sibling)
    return None


class _FakeScheduleBackend:
    def __init__(self, root: Path) -> None:
        self.paths = AppPaths.resolve(root)
        self.server_hello: dict[str, Any] = {
            "daemon_version": "2.0.0",
            "state": "active",
            "update_notice": {"update_available": True, "latest_version": "2.1.0"},
        }
        self._settings = SimpleNamespace(
            default_misfire_policy="skip",
            daemon_start_on_boot=False,
        )
        self._schedules: dict[str, Any] = {}
        self._seq = 0
        self.accounts = _FakeAccounts()
        self.settings = _FakeSettings(self._settings)
        self.schedules = _FakeSchedules(self)

    async def set_autostart(self, enabled: bool) -> dict[str, Any]:
        self._settings.daemon_start_on_boot = enabled
        return {"enabled": enabled}


class _FakeAccounts:
    def __init__(self) -> None:
        self._acc = SimpleNamespace(
            key="chatgpt:main",
            provider="chatgpt",
            label="main",
            enabled=True,
            authenticated=True,
            requires_verification=False,
            session_state="valid",
            reason=None,
            capabilities=(),
            default_model=None,
            default_effort=None,
            auth_method="cookies",
            auth_browser=None,
            auth_profile=None,
        )

    async def list(self) -> tuple[Any, ...]:
        return (self._acc,)

    async def resolve(self, selector: str) -> Any:
        if selector in ("chatgpt:main", "main"):
            return self._acc
        raise BackendError(f"unknown account: {selector}", code="not_found")


class _FakeSettings:
    def __init__(self, settings: Any) -> None:
        self._s = settings

    async def get(self) -> Any:
        return self._s

    async def update(self, **fields: Any) -> Any:
        for k, v in fields.items():
            setattr(self._s, k, v)
        return self._s


class _FakeSchedules:
    def __init__(self, parent: _FakeScheduleBackend) -> None:
        self._p = parent

    async def list(self) -> tuple[Any, ...]:
        return tuple(self._p._schedules.values())

    async def get(self, schedule_id: str) -> Any:
        rec = self._p._schedules.get(schedule_id)
        if rec is None:
            raise KeyError(f"Unknown schedule: {schedule_id}")
        return rec

    async def create(self, name: str, expr: str, **kw: Any) -> Any:
        self._p._seq += 1
        sid = f"sch_{self._p._seq}"
        rec = SimpleNamespace(
            id=sid,
            name=name,
            kind=kw.get("kind") or "once",
            expr=expr,
            timezone=kw.get("timezone") or "UTC",
            next_run_at_utc="2026-12-25T09:00:00Z",
            misfire_policy=kw.get("misfire_policy") or self._p._settings.default_misfire_policy,
            enabled=True,
            account_key=kw.get("account_key"),
            chat_id=kw.get("chat_id"),
            model=kw.get("model"),
            effort=kw.get("effort"),
            prompt=kw.get("prompt"),
            notify=bool(kw.get("notify", True)),
            last_run_at=None,
            last_status=None,
        )
        self._p._schedules[sid] = rec
        return rec

    async def update(self, schedule_id: str, **fields: Any) -> Any:
        rec = self._p._schedules[schedule_id]
        for k, v in fields.items():
            setattr(rec, k, v)
        return rec

    async def set_enabled(self, schedule_id: str, enabled: bool) -> Any:
        return await self.update(schedule_id, enabled=enabled)

    async def delete(self, schedule_id: str) -> bool:
        return self._p._schedules.pop(schedule_id, None) is not None


class V2SourceAndErrorTests(unittest.TestCase):
    def test_src_has_no_webaiprovider_imports(self) -> None:
        src_root = Path(__file__).resolve().parents[1] / "src"
        offenders: list[str] = []
        for py in src_root.rglob("*.py"):
            text = py.read_text(encoding="utf-8")
            if "webaiprovider" in text or "webai_provider" in text:
                offenders.append(str(py.relative_to(src_root)))
        self.assertEqual(offenders, [], f"Unexpected webaiprovider references: {offenders}")

    def test_format_error_v2_rpc_mappings_and_redaction(self) -> None:
        rate = format_error(
            RateLimitedError(
                "Too many requests Authorization: Bearer secret1234567890",
                code="rate_limited",
                provider="chatgpt",
                retry_after=12.5,
                message_submitted=False,
            )
        )
        self.assertEqual(rate["error"]["code"], "rate_limited")
        self.assertEqual(rate["error"]["retry_after"], 12.5)
        self.assertIn("12.5 seconds", rate["error"]["hint"])
        self.assertNotIn("secret1234567890", rate["error"]["message"])

        dup = format_error(
            DuplicateSessionError(
                "exists", code="duplicate_session", existing_account_key="chatgpt:alt"
            )
        )
        self.assertEqual(dup["error"]["existing_account_key"], "chatgpt:alt")

        auth = format_error(AccountAuthError("expired", code="session_expired", provider="gemini"))
        self.assertEqual(auth["error"]["code"], "session_expired")
        self.assertEqual(auth["error"]["provider"], "gemini")

        prof_lock = format_error(
            ProfileError("profile file was denied", code="profile_error"), provider="chatgpt"
        )
        self.assertEqual(prof_lock["error"]["code"], "auth_profile_locked")

        prof_v20 = format_error(
            ProfileError("could not decrypt cookie", code="profile_error"), provider="gemini"
        )
        self.assertEqual(prof_v20["error"]["code"], "auth_v20_encrypted")

        too_long = format_error(
            BackendError(
                "Prompt rejected",
                code="provider_error",
                detail_code="prompt_too_long",
                provider="chatgpt",
            )
        )
        self.assertEqual(too_long["error"]["code"], "prompt_too_long")

        chat_limit = format_error(
            BackendError("Limit hit", code="provider_error", detail_code="chat_rate_limit")
        )
        self.assertEqual(chat_limit["error"]["code"], "chat_rate_limit")

        upgrade = format_error(BackendError("upgrade needed", code="client_upgrade_required"))
        self.assertEqual(upgrade["error"]["code"], "client_upgrade_required")
        self.assertIn("Upgrade siopechat-mcp", upgrade["error"]["hint"])

        unavailable = format_error(BackendError("down", code="daemon_unavailable"))
        self.assertEqual(unavailable["error"]["code"], "daemon_unavailable")
        self.assertIn("10s", unavailable["error"]["hint"])

        unsent = format_error(
            BackendError("failed", code="provider_error", message_submitted=False)
        )
        self.assertIn("retried safely", unsent["error"]["hint"])


class V2ScheduleAndMetaTests(unittest.IsolatedAsyncioTestCase):
    async def test_tools_include_schedules_and_full_lifecycle(self) -> None:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            fake = _FakeScheduleBackend(Path(tmp))
            server = create_server(backend=fake)  # type: ignore[arg-type]

            tools = await server.list_tools()
            names = {t.name for t in tools}
            self.assertEqual(len(tools), 9)
            self.assertIn("siope_schedules", names)
            sched_tool = next(t for t in tools if t.name == "siope_schedules")
            props = (sched_tool.input_schema or {}).get("properties", {})
            self.assertIn("RFC 3339", props["kind"]["description"])
            self.assertIn("5-field cron", props["kind"]["description"])
            for prop_name, schema in props.items():
                self.assertTrue(schema.get("description"), f"siope_schedules.{prop_name} missing")

            # siope_accounts(action='list') includes compact daemon meta
            listed = _tool_data(await server.call_tool("siope_accounts", {"action": "list"}))
            self.assertEqual(
                listed["daemon"],
                {"version": "2.0.0", "state": "active", "update_available": "2.1.0"},
            )
            single = _tool_data(
                await server.call_tool("siope_accounts", {"action": "list", "account": "main"})
            )
            self.assertNotIn("daemon", single)

            # Create first schedule while daemon_start_on_boot=False -> asks for confirmation
            created = _tool_data(
                await server.call_tool(
                    "siope_schedules",
                    {
                        "action": "create",
                        "title": "Morning Brief",
                        "kind": "cron",
                        "when": "0 9 * * 1-5",
                        "prompt": "Summarize today",
                        "account": "main",
                        "model": "gpt-6-2-instant",
                    },
                )
            )
            self.assertTrue(created["needs_autostart_confirmation"])
            self.assertFalse(created["autostart_enabled"])
            sid = created["schedule"]["id"]

            # Enable autostart -> next create omits confirmation prompt
            auto_on = _tool_data(
                await server.call_tool(
                    "siope_schedules", {"action": "set_autostart", "enabled": True}
                )
            )
            self.assertTrue(auto_on["autostart_enabled"])
            second = _tool_data(
                await server.call_tool(
                    "siope_schedules",
                    {
                        "action": "create",
                        "title": "Once Reminder",
                        "kind": "once",
                        "when": "2026-12-25T09:00:00Z",
                        "prompt": "Check release",
                    },
                )
            )
            self.assertNotIn("needs_autostart_confirmation", second)

            # Missed policy, update, toggle, list, delete
            missed = _tool_data(
                await server.call_tool(
                    "siope_schedules",
                    {"action": "set_missed_policy", "missed_policy": "run_once"},
                )
            )
            self.assertEqual(missed["default_missed_policy"], "run_once")

            updated = _tool_data(
                await server.call_tool(
                    "siope_schedules",
                    {
                        "action": "update",
                        "schedule_id": sid,
                        "title": "Daily Brief",
                        "missed_policy": "skip",
                    },
                )
            )
            self.assertEqual(updated["schedule"]["name"], "Daily Brief")
            self.assertEqual(updated["schedule"]["missed_policy"], "skip")

            toggled = _tool_data(
                await server.call_tool(
                    "siope_schedules", {"action": "toggle", "schedule_id": sid, "enabled": False}
                )
            )
            self.assertFalse(toggled["schedule"]["enabled"])

            all_scheds = _tool_data(await server.call_tool("siope_schedules", {"action": "list"}))
            self.assertEqual(len(all_scheds["schedules"]), 2)
            self.assertEqual(all_scheds["default_missed_policy"], "run_once")
            self.assertTrue(all_scheds["autostart_enabled"])

            deleted = _tool_data(
                await server.call_tool("siope_schedules", {"action": "delete", "schedule_id": sid})
            )
            self.assertTrue(deleted["deleted"])

    async def test_read_only_allows_list_and_blocks_mutations(self) -> None:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            fake = _FakeScheduleBackend(Path(tmp))
            server = create_server(backend=fake, read_only=True)  # type: ignore[arg-type]

            listed = _tool_data(await server.call_tool("siope_schedules", {"action": "list"}))
            self.assertEqual(listed["schedules"], [])

            for args in (
                {
                    "action": "create",
                    "title": "Blocked",
                    "when": "2026-12-25T09:00:00Z",
                    "prompt": "hi",
                },
                {"action": "set_autostart", "enabled": True},
                {"action": "set_missed_policy", "missed_policy": "run_once"},
                {"action": "delete", "schedule_id": "sch_1"},
            ):
                res = _tool_data(await server.call_tool("siope_schedules", args))
                self.assertEqual(res["error"]["code"], "read_only_mode", f"args={args}")

    async def test_mock_daemon_ipc_schedules_smoke(self) -> None:
        daemon_bin = _find_daemon_bin()
        if not daemon_bin:
            self.skipTest("siopechat-daemon binary not found")
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            async with SiopeBackend.open(
                tmp,
                client_name="siopechat-mcp",
                client_version="1.0.5",
                daemon_bin=daemon_bin,
                mock=True,
                retry_timeout_seconds=10.0,
            ) as backend:
                server = create_server(backend=backend)
                accounts = _tool_data(await server.call_tool("siope_accounts", {"action": "list"}))
                self.assertIn("daemon", accounts)
                self.assertTrue(accounts["daemon"].get("version"))

                created = _tool_data(
                    await server.call_tool(
                        "siope_schedules",
                        {
                            "action": "create",
                            "title": "IPC Smoke",
                            "kind": "cron",
                            "when": "0 8 * * *",
                            "prompt": "Ping",
                            "missed_policy": "skip",
                        },
                    )
                )
                self.assertTrue(created["needs_autostart_confirmation"])
                sid = created["schedule"]["id"]

                updated = _tool_data(
                    await server.call_tool(
                        "siope_schedules",
                        {
                            "action": "update",
                            "schedule_id": sid,
                            "title": "IPC Smoke Edited",
                            "missed_policy": "run_once",
                        },
                    )
                )
                self.assertEqual(updated["schedule"]["name"], "IPC Smoke Edited")
                self.assertEqual(updated["schedule"]["missed_policy"], "run_once")

                toggled = _tool_data(
                    await server.call_tool(
                        "siope_schedules",
                        {"action": "toggle", "schedule_id": sid, "enabled": False},
                    )
                )
                self.assertFalse(toggled["schedule"]["enabled"])

                missed = _tool_data(
                    await server.call_tool(
                        "siope_schedules",
                        {"action": "set_missed_policy", "missed_policy": "run_once"},
                    )
                )
                self.assertEqual(missed["default_missed_policy"], "run_once")

                listed = _tool_data(await server.call_tool("siope_schedules", {"action": "list"}))
                self.assertEqual(len(listed["schedules"]), 1)
                self.assertEqual(listed["default_missed_policy"], "run_once")

                deleted = _tool_data(
                    await server.call_tool(
                        "siope_schedules", {"action": "delete", "schedule_id": sid}
                    )
                )
                self.assertTrue(deleted["deleted"])
