"""Tests for per-account 2-chat concurrency, background jobs, edit/retry/cancel, and resources."""

from __future__ import annotations

import asyncio
import json
import tempfile
import unittest
from typing import Any
from unittest.mock import AsyncMock, patch

from _fakes import FakeProviderRegistry
from siopechat_backend import MessageRecord, SiopeBackend, StreamUpdate
from webaiprovider import WebAIProviderType

from siopechat_mcp.runtime.jobs import AskJobManager
from siopechat_mcp.server import create_server


def _tool_data(result: Any) -> dict[str, Any]:
    if result.structured_content is not None:
        return dict(result.structured_content)
    return json.loads(result.content[0].text)


class JobsAndConcurrencyTests(unittest.IsolatedAsyncioTestCase):
    async def test_cancelling_collection_leaves_the_background_job_running(self) -> None:
        jobs = AskJobManager()
        release = asyncio.Event()
        self.addAsyncCleanup(jobs.aclose)

        async def run(_record: Any) -> dict[str, str]:
            await release.wait()
            return {"text": "completed reply"}

        rec = jobs.submit(
            account_key="chatgpt:main", provider="chatgpt", chat_id="c", coro_factory=run
        )

        waiting = asyncio.Event()

        async def collect() -> dict[str, Any]:
            waiting.set()
            return await jobs.collect(rec.job_id, wait_seconds=5)

        collector = asyncio.create_task(collect())
        await waiting.wait()
        collector.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await collector
        release.set()
        result = await jobs.collect(rec.job_id, wait_seconds=1)
        self.assertEqual((result["status"], result["text"]), ("completed", "completed reply"))

    async def test_cancel_queued_followup_keeps_current_chat_stream(self) -> None:
        registry = FakeProviderRegistry()
        with tempfile.TemporaryDirectory() as tmp:
            async with SiopeBackend.open(tmp, provider_factory=registry) as backend:
                account = await backend.accounts.add_from_cookies(
                    WebAIProviderType.CHATGPT, {"session": "tok"}, label="main"
                )
                chat = await backend.chats.create(account.key)
                server = create_server(backend=backend)
                first_started = asyncio.Event()
                second_waiting = asyncio.Event()
                release = asyncio.Event()
                send = backend.messages.send

                async def gated_send(chat_id: str, prompt: str, **options: Any):
                    if prompt == "second":
                        second_waiting.set()
                    async for event in send(chat_id, prompt, **options):
                        yield event
                        if prompt == "first" and event.kind == "started":
                            first_started.set()
                            await release.wait()

                with (
                    patch.object(backend.messages, "send", side_effect=gated_send),
                    patch.object(
                        backend.messages, "cancel", new=AsyncMock(return_value=True)
                    ) as cancel,
                ):

                    async def submit(prompt: str) -> str:
                        response = await server.call_tool(
                            "siope_ask", {"chat_id": chat.id, "prompt": prompt, "background": True}
                        )
                        return _tool_data(response)["job_id"]

                    first = await submit("first")
                    await asyncio.wait_for(first_started.wait(), 2)
                    second = await submit("second")
                    try:
                        await asyncio.wait_for(second_waiting.wait(), 2)
                        result = await server.call_tool(
                            "siope_ask", {"action": "cancel", "job_id": second}
                        )
                        self.assertEqual(_tool_data(result)["status"], "cancelled")
                        cancel.assert_not_awaited()
                    finally:
                        release.set()
                        result = await server.call_tool(
                            "siope_ask", {"action": "collect", "job_id": first, "wait_seconds": 2}
                        )
                    self.assertEqual(_tool_data(result)["status"], "completed")

    async def test_per_account_limit_two_and_no_global_limit(self) -> None:
        registry = FakeProviderRegistry(stream_delay=0.08)
        with tempfile.TemporaryDirectory() as tmp:
            async with SiopeBackend.open(tmp, provider_factory=registry) as backend:
                await backend.accounts.add_from_cookies(
                    WebAIProviderType.CHATGPT, {"session": "tok1"}, label="acc1"
                )
                await backend.accounts.add_from_cookies(
                    WebAIProviderType.CLAUDE, {"sessionKey": "tok2"}, label="acc2"
                )
                server = create_server(backend=backend)

                # 3 simultaneous jobs on acc1 must peak at 2 active streams on acc1
                jobs = []
                for idx in range(3):
                    res = _tool_data(
                        await server.call_tool(
                            "siope_ask",
                            {
                                "prompt": f"same-acc-{idx}",
                                "account": "acc1",
                                "background": True,
                            },
                        )
                    )
                    self.assertIn("job_id", res)
                    jobs.append(res["job_id"])

                collected = await asyncio.gather(
                    *(
                        server.call_tool(
                            "siope_ask",
                            {"action": "collect", "job_id": jid, "wait_seconds": 5.0},
                        )
                        for jid in jobs
                    )
                )
                for item in collected:
                    data = _tool_data(item)
                    self.assertEqual(data["status"], "completed")
                    self.assertIn("Echo(same-acc-", data["text"])

                prov1 = next(
                    p for p in registry.created.values() if str(p.provider_type) == "chatgpt"
                )
                self.assertEqual(prov1.peak_streams, 2)

                # 2 active on acc1 + 2 active on acc2 = 4 global active simultaneously (no global cap)
                registry.global_peak_streams = 0
                prov1.peak_streams = 0
                prov2 = next(
                    p for p in registry.created.values() if str(p.provider_type) == "claude"
                )
                prov2.peak_streams = 0

                submitted_cross = await asyncio.gather(
                    *(
                        server.call_tool(
                            "siope_ask",
                            {
                                "prompt": f"cross-{target_acc}-{idx}",
                                "account": target_acc,
                                "background": True,
                            },
                        )
                        for idx, target_acc in enumerate(("acc1", "acc1", "acc2", "acc2"))
                    )
                )
                cross_jobs = [_tool_data(res)["job_id"] for res in submitted_cross]

                cross_done = await asyncio.gather(
                    *(
                        server.call_tool(
                            "siope_ask",
                            {"action": "collect", "job_id": jid, "wait_seconds": 5.0},
                        )
                        for jid in cross_jobs
                    )
                )
                for item in cross_done:
                    self.assertEqual(_tool_data(item)["status"], "completed")
                self.assertEqual(prov1.peak_streams, 2)
                self.assertEqual(prov2.peak_streams, 2)
                self.assertEqual(registry.global_peak_streams, 4)

    async def test_background_jobs_wait_handoff_and_cancel(self) -> None:
        registry = FakeProviderRegistry(stream_delay=0.015)
        with tempfile.TemporaryDirectory() as tmp:
            async with SiopeBackend.open(tmp, provider_factory=registry) as backend:
                await backend.accounts.add_from_cookies(
                    WebAIProviderType.CHATGPT, {"session": "tok1"}, label="a1"
                )
                await backend.accounts.add_from_cookies(
                    WebAIProviderType.CLAUDE, {"sessionKey": "tok2"}, label="a2"
                )
                server = create_server(backend=backend)

                # Multi-target background submission
                multi = _tool_data(
                    await server.call_tool(
                        "siope_ask",
                        {
                            "prompt": "parallel bg",
                            "accounts": ["a1", "a2"],
                            "background": True,
                        },
                    )
                )
                self.assertEqual(len(multi["jobs"]), 2)
                status_all = _tool_data(await server.call_tool("siope_ask", {"action": "status"}))
                self.assertGreaterEqual(len(status_all["jobs"]), 2)

                for job in multi["jobs"]:
                    got = _tool_data(
                        await server.call_tool(
                            "siope_ask",
                            {"action": "collect", "job_id": job["job_id"], "wait_seconds": 5.0},
                        )
                    )
                    self.assertEqual(got["status"], "completed")
                    self.assertIn("Echo(parallel bg)", got["text"])

                # wait_seconds timeout hands off cleanly without cancelling the background run
                handoff = _tool_data(
                    await server.call_tool(
                        "siope_ask",
                        {"prompt": "slow handoff", "account": "a1", "wait_seconds": 0.01},
                    )
                )
                self.assertTrue(handoff["timed_out"])
                self.assertIn("job_id", handoff)
                final = _tool_data(
                    await server.call_tool(
                        "siope_ask",
                        {"action": "collect", "job_id": handoff["job_id"], "wait_seconds": 5.0},
                    )
                )
                self.assertEqual(final["status"], "completed")
                self.assertIn("Echo(slow handoff)", final["text"])

                # Cancel background job cleanly
                bg = _tool_data(
                    await server.call_tool(
                        "siope_ask",
                        {"prompt": "to cancel", "account": "a1", "background": True},
                    )
                )
                cancelled = _tool_data(
                    await server.call_tool(
                        "siope_ask", {"action": "cancel", "job_id": bg["job_id"]}
                    )
                )
                self.assertEqual(cancelled["status"], "cancelled")

    async def test_edit_retry_batch_read_preferences_and_resources(self) -> None:
        registry = FakeProviderRegistry()
        with tempfile.TemporaryDirectory() as tmp:
            async with SiopeBackend.open(tmp, provider_factory=registry) as backend:
                await backend.accounts.add_from_cookies(
                    WebAIProviderType.CHATGPT, {"session": "tok1"}, label="main"
                )
                server = create_server(backend=backend)

                # Account preferences update
                pref_res = _tool_data(
                    await server.call_tool(
                        "siope_accounts",
                        {
                            "action": "preferences",
                            "account": "main",
                            "default_model": "chatgpt-flagship",
                            "default_effort": "high",
                        },
                    )
                )
                self.assertEqual(pref_res["account"]["default_model"], "chatgpt-flagship")
                self.assertEqual(pref_res["account"]["default_effort"], "high")

                # Ask, edit, and retry
                first = _tool_data(
                    await server.call_tool(
                        "siope_ask", {"prompt": "Initial question", "account": "main"}
                    )
                )
                cid = first["chat_id"]
                ai_mid = first["message_id"]

                retried = _tool_data(
                    await server.call_tool(
                        "siope_ask",
                        {"action": "retry", "chat_id": cid, "message_id": ai_mid},
                    )
                )
                self.assertIn("Echo(Retried)", retried["text"])

                edited = _tool_data(
                    await server.call_tool(
                        "siope_ask",
                        {
                            "action": "edit",
                            "chat_id": cid,
                            "message_id": retried["message_id"],
                            "prompt": "Better question",
                        },
                    )
                )
                self.assertIn("Echo(Edited:Better question)", edited["text"])

                # Second chat with multiple turns to verify batch read & has_older/has_newer
                c2 = await backend.chats.create("chatgpt:main", title="Second Chat")
                await backend.chats.save_messages(
                    c2.id,
                    [
                        MessageRecord("m0", c2.id, 10, "user", "u0"),
                        MessageRecord("m1", c2.id, 11, "assistant", "a0"),
                        MessageRecord("m2", c2.id, 20, "user", "u1"),
                        MessageRecord("m3", c2.id, 21, "assistant", "a1"),
                    ],
                )

                batch = _tool_data(
                    await server.call_tool(
                        "siope_chats",
                        {"action": "read", "chat_ids": [cid, f" {c2.id} ", c2.id], "tail": 2},
                    )
                )
                self.assertEqual(len(batch["chats"]), 2)
                c2_view = next(c for c in batch["chats"] if c["chat"]["id"] == c2.id)
                self.assertEqual(c2_view["total_messages"], 4)
                self.assertTrue(c2_view["has_older"])
                self.assertFalse(c2_view["has_newer"])

                head = _tool_data(
                    await server.call_tool(
                        "siope_chats",
                        {"action": "read", "chat_id": c2.id, "head": 1, "fields": ["ordinal"]},
                    )
                )
                self.assertEqual(head["messages"], [{"ordinal": 10}])
                self.assertFalse(head["has_older"])
                self.assertTrue(head["has_newer"])
                self.assertEqual(head["next_from_ordinal"], 11)

                # MCP resources: siope://chat/{chat_id}/tail and siope://downloads
                tail_res = list(await server.read_resource(f"siope://chat/{c2.id}/tail"))
                tail_json = json.loads(tail_res[0].content)
                self.assertEqual(tail_json["total_messages"], 4)
                self.assertEqual(len(tail_json["messages"]), 4)

                dl_res = list(await server.read_resource("siope://downloads"))
                dl_json = json.loads(dl_res[0].content)
                self.assertEqual(dl_json, {"downloads": []})

    async def test_partial_list_isolation_orphan_cleanup_validation_and_multi_wait(self) -> None:
        from webaiprovider.errors import PromptTooLong

        registry = FakeProviderRegistry(stream_delay=0.015)
        with tempfile.TemporaryDirectory() as tmp:
            async with SiopeBackend.open(tmp, provider_factory=registry) as backend:
                await backend.accounts.add_from_cookies(
                    WebAIProviderType.CHATGPT, {"session": "tok1"}, label="ok"
                )
                await backend.accounts.add_from_cookies(
                    WebAIProviderType.CLAUDE, {"sessionKey": "tok2"}, label="bad"
                )
                c_ok = await backend.chats.create("chatgpt:ok", title="Healthy Chat")
                p_ok = await backend.projects.create("chatgpt:ok", "Healthy Project")
                server = create_server(backend=backend)

                # Parameter validation checks across tools
                for tool_name, payload in (
                    ("siope_ask", {"prompt": "hi", "wait_seconds": -1}),
                    ("siope_ask", {"prompt": "hi", "wait_seconds": 0}),
                    ("siope_chats", {"action": "list", "offset": -1}),
                    ("siope_chats", {"action": "list", "limit": 0}),
                    ("siope_search", {"query": "   "}),
                    ("siope_search", {"query": "x", "limit": 0}),
                    ("siope_files", {"action": "read_preview", "path": "/tmp/x", "max_bytes": 0}),
                    (
                        "siope_research",
                        {"action": "wait", "chat_id": c_ok.id, "message_id": "m1", "timeout": -1},
                    ),
                    ("siope_auth", {"mode": "login", "provider": "chatgpt", "timeout": 0}),
                ):
                    res = _tool_data(await server.call_tool(tool_name, payload))
                    self.assertEqual(res["error"]["code"], "validation_error", (tool_name, payload))

                # Orphan chat cleanup when first send fails before submission
                orig_send = backend.messages.send

                async def _failing_send(chat_id: str, *_args: Any, **_kwargs: Any) -> Any:
                    yield StreamUpdate(kind="error", chat_id=chat_id, error="Prompt too long")
                    raise PromptTooLong(message_submitted=False, provider="ChatGPT")

                with patch.object(backend.messages, "send", side_effect=_failing_send):
                    fail_ask = _tool_data(
                        await server.call_tool("siope_ask", {"prompt": "too big", "account": "ok"})
                    )
                self.assertEqual(fail_ask["error"]["code"], "prompt_too_long")
                chats_after = await backend.chats.list("chatgpt:ok")
                self.assertEqual([c.id for c in chats_after.items], [c_ok.id])

                async def _late_failure(chat_id: str, *args: Any, **kwargs: Any) -> Any:
                    async for update in orig_send(chat_id, *args, **kwargs):
                        yield update
                    yield StreamUpdate(
                        kind="error", chat_id=chat_id, error="Connection closed after submission"
                    )

                with patch.object(backend.messages, "send", side_effect=_late_failure):
                    fail_ask = _tool_data(
                        await server.call_tool(
                            "siope_ask", {"prompt": "keep this", "account": "ok"}
                        )
                    )
                self.assertEqual(fail_ask["error"]["code"], "stream_error")
                chats_after = await backend.chats.list("chatgpt:ok")
                (kept,) = (chat for chat in chats_after.items if chat.id != c_ok.id)
                messages, _ = await backend.chats.get_messages(kept.id)
                self.assertEqual(
                    [message.text for message in messages],
                    ["keep this", "[chatgpt] Echo(keep this)"],
                )
                await backend.chats.delete(kept.id)

                # Partial failure isolation in parallel chats.list and projects.list
                orig_chats_list = backend.chats.list
                orig_projects_list = backend.projects.list

                async def _chats_list_partial(acc_key: str, **kw: Any) -> Any:
                    if acc_key == "claude:bad":
                        raise RuntimeError("Claude temporary error")
                    return await orig_chats_list(acc_key, **kw)

                async def _projects_list_partial(acc_key: str, **kw: Any) -> Any:
                    if acc_key == "claude:bad":
                        raise RuntimeError("Projects unavailable")
                    return await orig_projects_list(acc_key, **kw)

                with (
                    patch.object(backend.chats, "list", side_effect=_chats_list_partial),
                    patch.object(backend.projects, "list", side_effect=_projects_list_partial),
                ):
                    listed_chats = _tool_data(
                        await server.call_tool("siope_chats", {"action": "list"})
                    )
                    self.assertEqual([c["id"] for c in listed_chats["chats"]], [c_ok.id])
                    self.assertEqual(listed_chats["errors"][0]["account"], "claude:bad")

                    listed_projs = _tool_data(
                        await server.call_tool("siope_projects", {"action": "list"})
                    )
                    self.assertEqual([p["id"] for p in listed_projs["projects"]], [p_ok.id])
                    self.assertEqual(listed_projs["errors"][0]["account"], "claude:bad")

                # Multi-target wait_seconds handoff
                multi_wait = _tool_data(
                    await server.call_tool(
                        "siope_ask",
                        {
                            "prompt": "wait handoff",
                            "accounts": ["ok", "bad"],
                            "wait_seconds": 0.01,
                        },
                    )
                )
                self.assertEqual(len(multi_wait["pending_jobs"]), 2)
                for pjob in multi_wait["pending_jobs"]:
                    done = _tool_data(
                        await server.call_tool(
                            "siope_ask",
                            {"action": "collect", "job_id": pjob["job_id"], "wait_seconds": 5.0},
                        )
                    )
                    self.assertEqual(done["status"], "completed")


if __name__ == "__main__":
    unittest.main()
