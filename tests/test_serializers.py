"""Unit tests for serializers and structured error translation."""

from __future__ import annotations

import unittest

from siopechat_backend import (
    AccountAuthError,
    ArtifactRecord,
    BackendError,
    DuplicateSessionError,
    MessageRecord,
    NotFoundError,
    PartRecord,
    ProfileError,
    RateLimitedError,
    SourceRecord,
    UnsupportedFeatureError,
)

from siopechat_mcp.formatting.errors import format_error
from siopechat_mcp.formatting.serializers import (
    project_fields,
    prune_empty,
    serialize_artifact,
    serialize_message,
)


class SerializerTests(unittest.TestCase):
    def test_prune_empty_and_project_fields_keep_zero_and_false(self) -> None:
        raw = {
            "id": "c1",
            "title": "Demo",
            "empty_str": "",
            "empty_list": [],
            "empty_dict": {},
            "none_val": None,
            "zero": 0,
            "flag": False,
        }
        pruned = prune_empty(raw)
        self.assertEqual(pruned, {"id": "c1", "title": "Demo", "zero": 0, "flag": False})
        self.assertEqual(
            project_fields(raw, ["id", "flag", "none_val"]), {"id": "c1", "flag": False}
        )

    def test_serialize_artifact_excludes_inline_content_and_keeps_metadata_links(self) -> None:
        art = ArtifactRecord(
            id="art_1",
            kind="code",
            name="app.py",
            mime_type="text/x-python",
            size_bytes=512,
            download_url="https://example.com/app.py",
            local_path="/tmp/app.py",
            has_inline_content=True,
            title="Main App",
        )
        out = serialize_artifact(art)
        self.assertEqual(
            out,
            {
                "id": "art_1",
                "name": "app.py",
                "kind": "code",
                "title": "Main App",
                "mime_type": "text/x-python",
                "size_bytes": 512,
                "download_url": "https://example.com/app.py",
                "local_path": "/tmp/app.py",
            },
        )
        self.assertNotIn("content", out)

    def test_serialize_message_omits_thinking_and_snippets_by_default(self) -> None:
        msg = MessageRecord(
            id="m1",
            chat_id="c1",
            ordinal=1,
            role="assistant",
            text="Hello world response",
            parts=(
                PartRecord(id="p1", kind="thinking", text="Secret chain of thought"),
                PartRecord(id="p2", kind="text", text="Hello world response"),
            ),
            sources=(
                SourceRecord(
                    id="s1",
                    url="https://example.com",
                    title="Doc",
                    snippet="Long snippet text",
                    cited=True,
                ),
            ),
            artifacts=(ArtifactRecord(id="a1", kind="file", name="out.md"),),
            model="gpt-5",
        )
        default_out = serialize_message(msg, max_chars=11)
        self.assertEqual(default_out["text"], "Hello worl…")
        self.assertTrue(default_out["text_truncated"])
        self.assertEqual(default_out["text_chars"], len("Hello world response"))
        self.assertNotIn("thinking", default_out)
        self.assertNotIn("parts", default_out)
        self.assertNotIn("sources", default_out)
        self.assertEqual(
            default_out["artifacts"],
            [
                {
                    "id": "a1",
                    "name": "out.md",
                    "kind": "file",
                    "mime_type": "application/octet-stream",
                }
            ],
        )

        full_out = serialize_message(
            msg,
            include_thinking=True,
            include_parts=True,
            include_sources=True,
            include_source_snippets=True,
        )
        self.assertNotIn("text_truncated", full_out)
        self.assertNotIn("text_chars", full_out)
        self.assertNotIn("thinking_truncated", full_out)
        self.assertNotIn("thinking_chars", full_out)
        self.assertEqual(full_out["thinking"], "Secret chain of thought")

        trunc_thinking_out = serialize_message(msg, include_thinking=True, max_chars=10)
        self.assertTrue(trunc_thinking_out["thinking_truncated"])
        self.assertEqual(trunc_thinking_out["thinking_chars"], len("Secret chain of thought"))
        self.assertEqual(len(full_out["parts"]), 2)
        self.assertEqual(full_out["sources"][0]["snippet"], "Long snippet text")

    def test_format_error_guides_v20_locked_profile_and_duplicates(self) -> None:
        v20 = format_error(ProfileError("could not decrypt"), provider="chatgpt")
        self.assertEqual(v20["error"]["code"], "auth_v20_encrypted")
        self.assertIn("mode='login'", v20["error"]["hint"])

        locked = format_error(ProfileError("Access to profile file was denied"))
        self.assertEqual(locked["error"]["code"], "auth_profile_locked")

        dup = format_error(DuplicateSessionError("dup", existing_account_key="chatgpt:main"))
        self.assertEqual(dup["error"]["code"], "duplicate_session")
        self.assertEqual(dup["error"]["existing_account_key"], "chatgpt:main")

    def test_format_error_handles_rate_chat_prompt_and_unsent_errors(self) -> None:
        rate = format_error(
            RateLimitedError(
                "Too many requests",
                retry_after=45.0,
                message_submitted=False,
                provider="Gemini",
            )
        )
        self.assertEqual(rate["error"]["code"], "rate_limited")
        self.assertEqual(rate["error"]["provider"], "Gemini")
        self.assertEqual(rate["error"]["retry_after"], 45.0)
        self.assertIs(rate["error"]["message_submitted"], False)
        self.assertIn("45 seconds", rate["error"]["hint"])

        chat_lim = format_error(
            BackendError(
                "Conversation limit reached",
                code="provider_error",
                detail_code="chat_rate_limit",
                message_submitted=False,
                provider="Claude",
            )
        )
        self.assertEqual(chat_lim["error"]["code"], "chat_rate_limit")
        self.assertEqual(chat_lim["error"]["provider"], "Claude")
        self.assertIn("without chat_id", chat_lim["error"]["hint"])

        prompt_lim = format_error(
            BackendError(
                "Prompt too long",
                code="provider_error",
                detail_code="prompt_too_long",
                message_submitted=False,
                provider="ChatGPT",
            )
        )
        self.assertEqual(prompt_lim["error"]["code"], "prompt_too_long")
        self.assertEqual(prompt_lim["error"]["provider"], "ChatGPT")
        self.assertIn("attachments", prompt_lim["error"]["hint"])

        unsent = format_error(
            BackendError(
                "before connect",
                code="provider_error",
                message_submitted=False,
                provider="grok",
            )
        )
        self.assertEqual(unsent["error"]["code"], "provider_error")
        self.assertEqual(unsent["error"]["provider"], "grok")
        self.assertIs(unsent["error"]["message_submitted"], False)
        self.assertIn("retried safely", unsent["error"]["hint"])

    def test_format_error_covers_profile_cdp_remote_os_and_sanitizes_secrets(self) -> None:
        db_err = format_error(ProfileError("Close the browser and try again"))
        self.assertEqual(db_err["error"]["code"], "auth_profile_locked")

        key_err = format_error(
            ProfileError("keyring is locked", code="profile_keyring_error"), provider="claude"
        )
        self.assertEqual(key_err["error"]["code"], "profile_keyring_error")
        self.assertIn("mode='login'", key_err["error"]["hint"])

        no_sess = format_error(
            ProfileError("No active provider session was found", code="profile_session_not_found"),
            provider="gemini",
        )
        self.assertEqual(no_sess["error"]["code"], "profile_session_not_found")
        self.assertIn("gemini", no_sess["error"]["hint"])

        no_prof = format_error(
            ProfileError("Browser profile was not found", code="profile_not_found"),
            provider="chatgpt",
        )
        self.assertEqual(no_prof["error"]["code"], "profile_not_found")

        auth_err = format_error(
            AccountAuthError("token invalid", code="session_expired", provider="claude")
        )
        self.assertEqual(auth_err["error"]["code"], "session_expired")

        not_found = format_error(NotFoundError("gone", code="remote_not_found", provider="chatgpt"))
        self.assertEqual(not_found["error"]["code"], "remote_not_found")

        unavail = format_error(
            UnsupportedFeatureError("unsupported", code="feature_unavailable", provider="grok")
        )
        self.assertEqual(unavail["error"]["code"], "feature_unavailable")

        self.assertEqual(format_error(ValueError("bad arg"))["error"]["code"], "validation_error")
        self.assertEqual(
            format_error(FileNotFoundError("/missing/file"))["error"]["code"], "file_not_found"
        )
        self.assertEqual(format_error(TimeoutError("too slow"))["error"]["code"], "timeout")
        self.assertEqual(format_error(OSError("disk full"))["error"]["code"], "io_error")

        leaked = format_error(
            RuntimeError(
                "Header Bearer super_secret_token_12345 and cookie=raw_session_secret_abc failed"
            )
        )
        self.assertNotIn("super_secret_token_12345", leaked["error"]["message"])
        self.assertNotIn("raw_session_secret_abc", leaked["error"]["message"])
        self.assertIn("[REDACTED]", leaked["error"]["message"])

        headers = format_error(
            RuntimeError(
                "Authorization: Bearer fake_auth_value_1234\n"
                "Cookie: first=fake_cookie_1; second=fake_cookie_2\n" + "Details " * 100
            )
        )["error"]["message"]
        self.assertNotIn("fake_", headers)
        self.assertEqual(headers.count("[REDACTED]"), 2)
        self.assertEqual(len(headers), 600)

    def test_serialize_model_and_project_context_flags(self) -> None:
        from siopechat_backend import ModelInfo, ProjectRecord

        from siopechat_mcp.formatting.serializers import serialize_model, serialize_project

        std_model = ModelInfo(id="gpt-6-2-instant", title="GPT-6.2 Instant", provider="chatgpt")
        std_out = serialize_model(std_model)
        self.assertNotIn("work_mode", std_out)
        self.assertNotIn("supports_temporary", std_out)
        self.assertNotIn("supports_project_only", std_out)

        wm_model = ModelInfo(
            id="gpt-6-astra-wm",
            title="GPT-6 Astra",
            provider="chatgpt",
            work_mode=True,
            supports_temporary=False,
            supports_project_only=False,
        )
        wm_out = serialize_model(wm_model)
        self.assertIs(wm_out["work_mode"], True)
        self.assertIs(wm_out["supports_temporary"], False)
        self.assertIs(wm_out["supports_project_only"], False)

        proj = ProjectRecord(
            id="p1",
            account_key="chatgpt:main",
            remote_id="r1",
            name="Isolated",
            memory_scope="project_only",
        )
        proj_out = serialize_project(proj)
        self.assertEqual(proj_out["memory_scope"], "project_only")


class ModelContextFallbackTests(unittest.IsolatedAsyncioTestCase):
    async def test_resolve_model_for_context_prefers_latest_non_mini_instant(self) -> None:
        from types import SimpleNamespace

        from siopechat_backend import ModelInfo

        from siopechat_mcp.runtime.ask_runner import resolve_model_for_context

        catalog = (
            ModelInfo(
                id="gpt-6-astra-wm",
                title="GPT-6 Astra",
                provider="chatgpt",
                work_mode=True,
                supports_temporary=False,
                supports_project_only=False,
            ),
            ModelInfo(id="gpt-6-mini-instant", title="GPT-6 Mini Instant", provider="chatgpt"),
            ModelInfo(id="gpt-6-instant", title="GPT-6 Instant", provider="chatgpt"),
            ModelInfo(id="gpt-6-2-instant", title="GPT-6.2 Instant", provider="chatgpt"),
            ModelInfo(id="gpt-6-2", title="GPT-6.2", provider="chatgpt"),
        )

        class _FakeModels:
            async def list(self, account_key: str, **_: object) -> tuple[ModelInfo, ...]:
                assert account_key == "chatgpt:main"
                return catalog

        class _FakeProjects:
            async def get(self, project_id: str) -> object:
                return SimpleNamespace(
                    id=project_id,
                    memory_scope="project_only" if project_id == "p_iso" else "default",
                    project_only=project_id == "p_iso",
                )

        backend = SimpleNamespace(models=_FakeModels(), projects=_FakeProjects())
        acc = SimpleNamespace(key="chatgpt:main", default_model="gpt-6-astra-wm")

        # Default -wm model auto-switches to gpt-6-2-instant in temporary chat.
        model_id, warn = await resolve_model_for_context(
            backend,
            acc_info=acc,
            project_id=None,
            temporary=True,
            model=None,
            explicit_model=False,
        )
        self.assertEqual(model_id, "gpt-6-2-instant")
        self.assertIsNotNone(warn)
        self.assertIn("gpt-6-astra-wm->gpt-6-2-instant", warn or "")

        # Explicit -wm model raises ValueError in project-only chat.
        with self.assertRaises(ValueError) as ctx:
            await resolve_model_for_context(
                backend,
                acc_info=acc,
                project_id="p_iso",
                temporary=False,
                model="gpt-6-astra-wm",
                explicit_model=True,
            )
        self.assertIn("gpt-6-2-instant", str(ctx.exception))

        # Normal chat leaves -wm model untouched.
        normal_model, normal_warn = await resolve_model_for_context(
            backend,
            acc_info=acc,
            project_id=None,
            temporary=False,
            model="gpt-6-astra-wm",
            explicit_model=True,
        )
        self.assertEqual(normal_model, "gpt-6-astra-wm")
        self.assertIsNone(normal_warn)
