"""Unit tests for serializers and structured error translation."""

from __future__ import annotations

import unittest

from siopechat_backend import (
    ArtifactRecord,
    DuplicateSessionError,
    MessageRecord,
    PartRecord,
    SourceRecord,
)
from webaiprovider.errors import ProfileDecryptionError, ProfilePermissionError

from siopechat_mcp.errors import format_error
from siopechat_mcp.serializers import (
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
        self.assertEqual(full_out["thinking"], "Secret chain of thought")
        self.assertEqual(len(full_out["parts"]), 2)
        self.assertEqual(full_out["sources"][0]["snippet"], "Long snippet text")

    def test_format_error_guides_v20_locked_profile_and_duplicates(self) -> None:
        v20 = format_error(ProfileDecryptionError("could not decrypt"), provider="chatgpt")
        self.assertEqual(v20["error"]["code"], "auth_v20_encrypted")
        self.assertIn("mode='login'", v20["error"]["hint"])

        locked = format_error(ProfilePermissionError("Access to profile file was denied"))
        self.assertEqual(locked["error"]["code"], "auth_profile_locked")

        dup = format_error(DuplicateSessionError("dup", existing_account_key="chatgpt:main"))
        self.assertEqual(dup["error"]["code"], "duplicate_session")
        self.assertEqual(dup["error"]["existing_account_key"], "chatgpt:main")
