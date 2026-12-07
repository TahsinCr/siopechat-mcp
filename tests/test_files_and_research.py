"""Tests for siope_files (artifacts metadata/downloads/preview) and siope_research."""

from __future__ import annotations

import json
import tempfile
import unittest
from typing import Any

from _fakes import FakeProviderRegistry
from siopechat_backend import SiopeBackend
from webaiprovider import WebAIProviderType

from siopechat_mcp.server import create_server


def _tool_data(result: Any) -> dict:
    if result.structured_content is not None:
        return dict(result.structured_content)
    return json.loads(result.content[0].text)


class FilesAndResearchTests(unittest.IsolatedAsyncioTestCase):
    async def test_files_artifact_metadata_download_preview_and_research(self) -> None:
        registry = FakeProviderRegistry()
        with tempfile.TemporaryDirectory() as tmp:
            async with SiopeBackend.open(tmp, provider_factory=registry) as backend:
                await backend.accounts.add_from_cookies(
                    WebAIProviderType.CHATGPT, {"session": "tok1"}, label="main"
                )
                server = create_server(backend=backend)

                ask_res = _tool_data(
                    await server.call_tool(
                        "siope_ask",
                        {"prompt": "Research Python 3.15", "tool": "research"},
                    )
                )
                chat_id = ask_res["chat_id"]
                msg_id = ask_res["message_id"]
                self.assertEqual(ask_res["research"]["status"], "waiting_for_approval")

                # Deep Research lifecycle
                started = _tool_data(
                    await server.call_tool(
                        "siope_research",
                        {"action": "start", "chat_id": chat_id, "message_id": msg_id},
                    )
                )
                self.assertEqual(started["research"]["status"], "running")

                completed = _tool_data(
                    await server.call_tool(
                        "siope_research",
                        {"action": "wait", "chat_id": chat_id, "message_id": msg_id},
                    )
                )
                self.assertEqual(completed["research"]["status"], "completed")

                # siope_files list_artifacts returns metadata & links only
                listed = _tool_data(
                    await server.call_tool(
                        "siope_files", {"action": "list_artifacts", "chat_id": chat_id}
                    )
                )
                self.assertEqual(len(listed["artifacts"]), 2)
                for art in listed["artifacts"]:
                    self.assertNotIn("content", art)

                # Preview offloaded inline code artifact with line/char bounds
                preview = _tool_data(
                    await server.call_tool(
                        "siope_files",
                        {
                            "action": "read_preview",
                            "chat_id": chat_id,
                            "artifact_id": "snippet.py",
                            "max_lines": 1,
                        },
                    )
                )
                self.assertEqual(preview["text"], "print('secret inline code line 1')")
                self.assertTrue(preview["truncated"])

                # Download remote artifact and preview the downloaded file
                dl = _tool_data(
                    await server.call_tool(
                        "siope_files",
                        {
                            "action": "download_artifact",
                            "chat_id": chat_id,
                            "artifact_id": "report.md",
                        },
                    )
                )
                self.assertEqual(dl["download"]["name"], "report.md")
                dl_preview = _tool_data(
                    await server.call_tool(
                        "siope_files",
                        {"action": "read_preview", "path": dl["download"]["path"]},
                    )
                )
                self.assertIn("Remote Report", dl_preview["text"])

                ambiguous = _tool_data(
                    await server.call_tool(
                        "siope_files",
                        {
                            "action": "read_preview",
                            "chat_id": chat_id,
                            "path": dl["download"]["path"],
                        },
                    )
                )
                self.assertEqual(ambiguous["error"]["code"], "validation_error")
