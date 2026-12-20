"""Integration tests for core siopechat-mcp tools against SiopeBackend."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, patch

from _fakes import open_fake_backend
from siopechat_backend import AccountInfo, BrowserAuthError, BrowserAuthReport

from siopechat_mcp.server import create_server


def _tool_data(result: Any) -> dict:
    if result.structured_content is not None:
        return dict(result.structured_content)
    return json.loads(result.content[0].text)


class CoreToolsTests(unittest.IsolatedAsyncioTestCase):
    async def test_auth_accounts_ask_parallel_chats_projects_and_search(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            async with open_fake_backend(tmp, fail_providers={"gemini"}) as backend:
                server = create_server(backend=backend)  # type: ignore[arg-type]

                # Empty accounts -> error when trying to ask before auth
                no_acc = _tool_data(await server.call_tool("siope_ask", {"prompt": "hi"}))
                self.assertEqual(no_acc["error"]["code"], "not_found")
                self.assertIn("no enabled", no_acc["error"]["message"].lower())

                # Default siope_auth() -> cookies mode, default browser, all providers
                fake_acc = AccountInfo(
                    key="chatgpt:main",
                    provider="chatgpt",
                    label="main",
                    enabled=True,
                    authenticated=True,
                    requires_verification=False,
                    session_state="authenticated",
                    capabilities=("chat",),
                    auth_method="cookies",
                    auth_browser="chrome",
                    auth_profile="Default",
                )
                with patch.object(
                    backend.accounts,
                    "auth_from_browser",
                    new=AsyncMock(return_value=BrowserAuthReport(added=(fake_acc,))),
                ) as mock_auth:
                    auth_res = _tool_data(await server.call_tool("siope_auth", {}))
                mock_auth.assert_awaited_once_with("all", browser=None, profile_id=None)
                self.assertEqual(auth_res["added"][0]["key"], "chatgpt:main")

                for added in ((), (fake_acc,)):
                    with patch.object(
                        backend.accounts,
                        "auth_from_browser",
                        new=AsyncMock(
                            return_value=BrowserAuthReport(
                                added=added,
                                errors=(
                                    BrowserAuthError(
                                        provider="chatgpt",
                                        code="profile_error",
                                        message="Diagnostic\nAuthorization: Bearer fake_sensitive_value",
                                    ),
                                ),
                            )
                        ),
                    ):
                        diagnostics = _tool_data(await server.call_tool("siope_auth", {}))
                        self.assertNotIn("fake_sensitive_value", json.dumps(diagnostics))

                # v20 decryption failure surfaces mode='login' hint
                with patch.object(
                    backend.accounts,
                    "auth_from_browser",
                    new=AsyncMock(
                        return_value=BrowserAuthReport(
                            errors=(
                                BrowserAuthError(
                                    provider="chatgpt",
                                    code="profile_error",
                                    message="chatgpt (Default): could not decrypt browser cookies",
                                ),
                            )
                        )
                    ),
                ):
                    v20_res = _tool_data(
                        await server.call_tool("siope_auth", {"provider": "chatgpt"})
                    )
                self.assertEqual(v20_res["error"]["code"], "auth_v20_encrypted")
                self.assertIn("mode='login'", v20_res["error"]["hint"])

                # Connect real fake accounts for end-to-end tool tests
                cfile = Path(tmp) / "cookies.json"
                cfile.write_text('{"session": "tok1"}', encoding="utf-8")
                manual_res = _tool_data(
                    await server.call_tool(
                        "siope_auth",
                        {
                            "mode": "manual",
                            "provider": "chatgpt",
                            "cookies_path": str(cfile),
                            "label": "primary",
                        },
                    )
                )
                self.assertEqual(manual_res["added"][0]["key"], "chatgpt:primary")
                await backend.accounts.import_cookies(
                    "claude", [{"name": "sessionKey", "value": "sk-1"}], label="work"
                )
                await backend.accounts.import_cookies(
                    "gemini", [{"name": "__Secure-1PSID", "value": "gem-1"}], label="gem"
                )

                # siope_accounts list & parallel models
                accs = _tool_data(
                    await server.call_tool(
                        "siope_accounts", {"action": "list", "fields": ["key", "provider"]}
                    )
                )
                self.assertEqual(len(accs["accounts"]), 3)
                self.assertEqual(set(accs["accounts"][0].keys()), {"key", "provider"})

                models = _tool_data(await server.call_tool("siope_accounts", {"action": "models"}))
                self.assertIn("chatgpt:primary", models["models_by_account"])
                self.assertIn("claude:work", models["models_by_account"])

                initial = await backend.chats.list("chatgpt:primary")
                for targeting in ({"accounts": [" "]}, {"providers": [], "account": "primary"}):
                    invalid = _tool_data(
                        await server.call_tool(
                            "siope_ask", {"prompt": "Invalid selection", **targeting}
                        )
                    )
                    self.assertEqual(invalid["error"]["code"], "validation_error")
                self.assertEqual(await backend.chats.list("chatgpt:primary"), initial)

                dedup = _tool_data(
                    await server.call_tool(
                        "siope_ask",
                        {
                            "prompt": "One run",
                            "accounts": [" primary ", "chatgpt:primary"],
                            "providers": ["chatgpt"],
                        },
                    )
                )
                self.assertEqual(len(dedup["results"]), 1)
                self.assertEqual(dedup["results"][0]["account_key"], "chatgpt:primary")
                self.assertEqual(len((await backend.chats.list("chatgpt:primary")).items), 1)

                # siope_ask single target + artifact metadata-only + follow-up chat_id
                ask1 = _tool_data(await server.call_tool("siope_ask", {"prompt": "Hello ChatGPT"}))
                self.assertIn("[chatgpt] Echo(Hello ChatGPT)", ask1["text"])
                self.assertNotIn("thinking", ask1)
                self.assertEqual(
                    ask1["sources"], [{"title": "Reference Doc", "url": "https://example.com/doc"}]
                )
                # Artifact contains metadata/links only, never inline content
                self.assertEqual(len(ask1["artifacts"]), 2)
                for art in ask1["artifacts"]:
                    self.assertNotIn("content", art)

                ask2 = _tool_data(
                    await server.call_tool(
                        "siope_ask",
                        {
                            "prompt": "Follow up",
                            "chat_id": ask1["chat_id"],
                            "include_thinking": True,
                            "include_source_snippets": True,
                        },
                    )
                )
                self.assertEqual(ask2["chat_id"], ask1["chat_id"])
                self.assertEqual(ask2["thinking"], "Hidden reasoning step")
                self.assertIn("Detailed snippet", ask2["sources"][0]["snippet"])

                # Parallel multi-provider ask with partial failure isolation
                multi = _tool_data(
                    await server.call_tool(
                        "siope_ask",
                        {
                            "prompt": "Second opinion",
                            "providers": ["chatgpt", "claude", "gemini"],
                            "temporary": True,
                        },
                    )
                )
                self.assertEqual(len(multi["results"]), 2)
                self.assertEqual(len(multi["errors"]), 1)
                self.assertEqual(multi["errors"][0]["target"], "gemini")

                # siope_chats windowed read (tail, role, max_chars_per_message)
                chat_list = _tool_data(
                    await server.call_tool(
                        "siope_chats",
                        {"action": "list", "fields": ["id", "title"]},
                    )
                )
                self.assertGreaterEqual(chat_list["total"], 1)

                read_tail = _tool_data(
                    await server.call_tool(
                        "siope_chats",
                        {
                            "action": "read",
                            "chat_id": ask1["chat_id"],
                            "tail": 2,
                            "roles": ["assistant"],
                            "max_chars_per_message": 12,
                        },
                    )
                )
                self.assertEqual(read_tail["total_messages"], 4)
                self.assertEqual(read_tail["matched_messages"], 2)
                self.assertEqual(read_tail["returned_messages"], 2)
                self.assertEqual(len(read_tail["messages"]), 2)
                self.assertTrue(read_tail["messages"][0]["text"].endswith("…"))
                self.assertTrue(read_tail["messages"][0]["text_truncated"])
                self.assertGreater(read_tail["messages"][0]["text_chars"], 12)

                read_full = _tool_data(
                    await server.call_tool(
                        "siope_chats",
                        {"action": "read", "chat_id": ask1["chat_id"]},
                    )
                )
                self.assertEqual(read_full["total_messages"], 4)
                self.assertEqual([m["ordinal"] for m in read_full["messages"]], [0, 1, 2, 3])
                self.assertFalse(read_full["has_older"])
                self.assertFalse(read_full["has_newer"])
                self.assertNotIn("returned_messages", read_full)
                self.assertNotIn("matched_messages", read_full)
                self.assertNotIn("next_from_ordinal", read_full)
                self.assertNotIn("text_truncated", read_full["messages"][0])
                self.assertNotIn("text_chars", read_full["messages"][0])

                read_range = _tool_data(
                    await server.call_tool(
                        "siope_chats",
                        {
                            "action": "read",
                            "chat_id": ask1["chat_id"],
                            "from_ordinal": 1,
                            "to_ordinal": 2,
                        },
                    )
                )
                self.assertEqual(read_range["total_messages"], 4)
                self.assertEqual(read_range["matched_messages"], 2)
                self.assertEqual(read_range["returned_messages"], 2)
                self.assertTrue(read_range["has_older"])
                self.assertTrue(read_range["has_newer"])
                self.assertEqual(read_range["next_from_ordinal"], 3)

                # siope_projects list omits instructions, get includes instructions + attachments
                created_proj = _tool_data(
                    await server.call_tool(
                        "siope_projects",
                        {
                            "action": "create",
                            "account": "primary",
                            "name": "MCP Spec",
                            "instructions": "Ultra secret project instructions",
                        },
                    )
                )["project"]
                proj_list = _tool_data(await server.call_tool("siope_projects", {"action": "list"}))
                self.assertNotIn("instructions", proj_list["projects"][0])

                proj_detail = _tool_data(
                    await server.call_tool(
                        "siope_projects",
                        {"action": "get", "project_id": created_proj["id"]},
                    )
                )
                self.assertEqual(
                    proj_detail["project"]["instructions"], "Ultra secret project instructions"
                )
                proj = await backend.projects.get(created_proj["id"])
                backend.stage_remote_project_update(proj.id, name="Renamed remotely")
                refreshed = _tool_data(
                    await server.call_tool(
                        "siope_projects",
                        {"action": "get", "project_id": proj.id, "sync": True},
                    )
                )
                self.assertEqual(refreshed["project"]["name"], "Renamed remotely")

                # siope_search across projects & messages with caller-supplied limit=None
                proj_hits = _tool_data(
                    await server.call_tool(
                        "siope_search", {"query": "Ultra secret", "scope": "projects"}
                    )
                )
                self.assertEqual(proj_hits["count"], 1)
                self.assertEqual(proj_hits["results"][0]["kind"], "project")
