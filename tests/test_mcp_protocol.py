"""Protocol-level tests verifying MCPServer tools, annotations, resources, and --read-only."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from typing import Any

from _fakes import open_fake_backend

from siopechat_mcp.cli import build_parser
from siopechat_mcp.server import create_server


def _tool_data(result: Any) -> dict:
    if result.structured_content is not None:
        return dict(result.structured_content)
    return json.loads(result.content[0].text)


EXPECTED_TOOLS = {
    "siope_auth",
    "siope_accounts",
    "siope_ask",
    "siope_chats",
    "siope_projects",
    "siope_search",
    "siope_research",
    "siope_files",
    "siope_schedules",
}


class McpProtocolTests(unittest.IsolatedAsyncioTestCase):
    async def test_tools_resources_annotations_and_read_only_enforcement(self) -> None:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            async with open_fake_backend(tmp) as backend:
                await backend.accounts.import_cookies(
                    "chatgpt", [{"name": "session", "value": "tok"}], label="main"
                )
                await backend.projects.create("chatgpt:main", "Proj A", instructions="Secret")

                server = create_server(backend=backend, read_only=True)  # type: ignore[arg-type]

                tools = await server.list_tools()
                names = {t.name for t in tools}
                self.assertEqual(names, EXPECTED_TOOLS)
                by_name = {t.name: t for t in tools}
                for tool in tools:
                    props = (tool.input_schema or {}).get("properties", {})
                    for prop_name, prop_schema in props.items():
                        self.assertTrue(
                            bool(prop_schema.get("description", "").strip()),
                            f"{tool.name}.{prop_name} missing description",
                        )
                self.assertTrue(by_name["siope_search"].annotations.read_only_hint)
                self.assertTrue(by_name["siope_accounts"].annotations.read_only_hint)

                # Resources list & read
                resources = await server.list_resources()
                uris = {str(r.uri) for r in resources}
                self.assertIn("siope://accounts", uris)
                self.assertIn("siope://policy", uris)

                policy_contents = list(await server.read_resource("siope://policy"))
                policy_json = json.loads(policy_contents[0].content)
                self.assertEqual(policy_json["policy"]["default"], "read-only")
                self.assertEqual(policy_json["policy"]["cli_cap"], "read-only")

                acc_contents = list(await server.read_resource("siope://accounts"))
                acc_json = json.loads(acc_contents[0].content)
                self.assertEqual(acc_json["accounts"][0]["key"], "chatgpt:main")

                proj_contents = list(await server.read_resource("siope://projects/main"))
                proj_json = json.loads(proj_contents[0].content)
                self.assertEqual(proj_json["projects"][0]["name"], "Proj A")
                self.assertNotIn("instructions", proj_json["projects"][0])

                # Strict read-only mode blocks mutations AND all siope_ask calls (including temporary)
                auth_blocked = _tool_data(await server.call_tool("siope_auth", {}))
                self.assertEqual(auth_blocked["error"]["code"], "read_only_mode")

                persist_ask_blocked = _tool_data(
                    await server.call_tool("siope_ask", {"prompt": "hi", "temporary": False})
                )
                self.assertEqual(persist_ask_blocked["error"]["code"], "read_only_mode")

                temp_ask_blocked = _tool_data(
                    await server.call_tool("siope_ask", {"prompt": "hi", "temporary": True})
                )
                self.assertEqual(temp_ask_blocked["error"]["code"], "read_only_mode")

                delete_blocked = _tool_data(
                    await server.call_tool(
                        "siope_accounts", {"action": "delete", "account": "main"}
                    )
                )
                self.assertEqual(delete_blocked["error"]["code"], "read_only_mode")

    def test_cli_parser_defaults(self) -> None:
        args = build_parser().parse_args([])
        self.assertEqual(args.transport, "stdio")
        self.assertEqual(args.host, "127.0.0.1")
        self.assertEqual(args.port, 8765)
        self.assertFalse(args.read_only)
        with self.assertRaises(SystemExit) as cm:
            build_parser().parse_args(["--version"])
        self.assertEqual(cm.exception.code, 0)

    async def test_live_client_server_memory_streams_roundtrip(self) -> None:
        import anyio
        from mcp.client.session import ClientSession
        from mcp.shared.memory import create_client_server_memory_streams
        from mcp.types import ListRootsResult, Root

        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            workspace = Path(tmp) / "workspace"
            policy_dir = workspace / ".siopechat"
            policy_dir.mkdir(parents=True)

            async def list_roots(_context: Any) -> ListRootsResult:
                return ListRootsResult(roots=[Root(uri=workspace.as_uri())])

            async with open_fake_backend(Path(tmp) / "data") as backend:
                server = create_server(backend=backend)  # type: ignore[arg-type]
                async with create_client_server_memory_streams() as (
                    (client_read, client_write),
                    (server_read, server_write),
                ):
                    init_opts = server._lowlevel_server.create_initialization_options()

                    async with anyio.create_task_group() as tg:
                        tg.start_soon(
                            server._lowlevel_server.run, server_read, server_write, init_opts
                        )
                        async with ClientSession(
                            client_read, client_write, list_roots_callback=list_roots
                        ) as client:
                            await client.initialize()
                            listed = await client.list_tools()
                            self.assertEqual(len(listed.tools), 9)
                            self.assertEqual({t.name for t in listed.tools}, EXPECTED_TOOLS)
                            acc_res = await client.call_tool("siope_accounts", {"action": "list"})
                            self.assertEqual(acc_res.structured_content["accounts"], [])
                            res_read = await client.read_resource("siope://accounts")
                            self.assertEqual(
                                json.loads(res_read.contents[0].text), {"accounts": []}
                            )
                            (policy_dir / "policy.json").write_text('{"default":"deny"}')
                            policy = await client.read_resource("siope://policy")
                            self.assertEqual(
                                json.loads(policy.contents[0].text)["policy"]["default"], "deny"
                            )
                            for resource in ("accounts", "downloads"):
                                with self.subTest(resource=resource):
                                    denied = await client.read_resource(f"siope://{resource}")
                                    self.assertEqual(
                                        json.loads(denied.contents[0].text)["error"]["code"],
                                        "policy_denied",
                                    )
                        await client_write.aclose()
