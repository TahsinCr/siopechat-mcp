"""Offline in-memory v2 SiopeBackend test double for siopechat-mcp tests."""

from __future__ import annotations

import asyncio
import json
import mimetypes
import os
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from siopechat_backend import (
    AccountInfo,
    AppPaths,
    AppSettings,
    ArtifactRecord,
    BackendError,
    BrowserAuthReport,
    BrowserProfileInfo,
    ChatPage,
    ChatSummary,
    ChatWindow,
    DeepResearchTool,
    DownloadRecord,
    EffortOption,
    FilePreview,
    MessageRecord,
    ModelInfo,
    NotFoundError,
    PartRecord,
    ProjectAttachmentRecord,
    ProjectRecord,
    RawCookie,
    ResearchRecord,
    ScheduleRecord,
    SearchResult,
    SourceRecord,
    StreamUpdate,
    SyncAccountResult,
    TagRecord,
    UserAttachmentRecord,
    ValidationError,
    VerifyAccountResult,
)

PROVIDERS: tuple[str, ...] = ("chatgpt", "claude", "gemini", "grok")


@dataclass
class _StoredChat:
    summary: ChatSummary
    messages: list[MessageRecord] = field(default_factory=list)
    artifact_contents: dict[str, bytes] = field(default_factory=dict)


@dataclass
class _StoredProject:
    record: ProjectRecord
    attachments: dict[str, ProjectAttachmentRecord] = field(default_factory=dict)


def _default_models(provider: str) -> tuple[ModelInfo, ...]:
    flagship_id = f"{provider}-flagship"
    return (
        ModelInfo(
            id=flagship_id,
            title=f"{provider.capitalize()} Flagship",
            provider=provider,
            efforts=(
                EffortOption(id="medium", name="Medium", rank=1),
                EffortOption(id="high", name="High", rank=2),
            ),
            default_effort="medium",
            rank=1,
        ),
    )


def _normalize_cookies(
    cookies: list[RawCookie] | list[dict[str, Any]],
) -> list[dict[str, Any]]:
    return [c.to_dict() if isinstance(c, RawCookie) else dict(c) for c in cookies]


class _FakeAccountsClient:
    def __init__(self, backend: FakeSiopeBackend) -> None:
        self._b = backend

    async def list(self) -> tuple[AccountInfo, ...]:
        return tuple(self._b._accounts.values())

    async def get(self, account_key: str) -> AccountInfo:
        acc = self._b._accounts.get(account_key)
        if acc is None:
            raise NotFoundError(f"Unknown account: {account_key}")
        return acc

    async def resolve(
        self, account: str | None = None, *, provider: str | None = None
    ) -> AccountInfo:
        accounts = list(self._b._accounts.values())
        if account:
            selector = account.strip()
            if selector in self._b._accounts:
                return self._b._accounts[selector]
            low = selector.lower()
            for acc in accounts:
                if acc.label.lower() == low:
                    return acc
            for acc in accounts:
                if acc.provider.lower() == low and acc.enabled:
                    return acc
            for acc in accounts:
                if acc.provider.lower() == low:
                    return acc
            raise NotFoundError(f"Unknown account: {account}")
        if provider:
            prov_low = provider.strip().lower()
            for acc in accounts:
                if acc.provider.lower() == prov_low and acc.enabled:
                    return acc
            raise NotFoundError(f"No enabled account for provider: {provider}")
        for acc in accounts:
            if acc.enabled:
                return acc
        raise NotFoundError("No enabled accounts configured.")

    async def import_cookies(
        self,
        provider: str,
        cookies: list[RawCookie] | list[dict[str, Any]],
        *,
        label: str | None = None,
        client_req_id: str | None = None,
    ) -> AccountInfo:
        del client_req_id
        prov = provider.strip().lower()
        if not prov:
            raise ValidationError("provider is required.")
        lbl = (label or prov).strip() or prov
        key = f"{prov}:{lbl}"
        acc = AccountInfo(
            key=key,
            provider=prov,
            label=lbl,
            enabled=True,
            authenticated=True,
            requires_verification=False,
            session_state="authenticated",
            capabilities=("chat", "projects", "search", "research", "files"),
            auth_method="cookies",
            updated_at=time.time(),
        )
        self._b._accounts[key] = acc
        self._b._cookies[key] = _normalize_cookies(cookies)
        self._b._models.setdefault(key, _default_models(prov))
        return acc

    async def import_cookie_file(
        self,
        provider: str,
        file_path: str | os.PathLike[str],
        *,
        label: str | None = None,
    ) -> AccountInfo:
        path = Path(file_path).expanduser()
        if not path.is_file():
            raise FileNotFoundError(str(path))
        raw = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            cookies = [{"name": str(k), "value": str(v)} for k, v in raw.items()]
        elif isinstance(raw, list):
            cookies = [dict(item) for item in raw]
        else:
            raise ValidationError("Cookie file must contain a JSON object or list.")
        return await self.import_cookies(provider, cookies, label=label)

    async def auth_from_browser(
        self,
        provider: str = "all",
        *,
        browser: str | None = None,
        profile_id: str | None = None,
    ) -> BrowserAuthReport:
        del provider, browser, profile_id
        return BrowserAuthReport()

    async def auth_login(
        self,
        provider: str,
        *,
        label: str | None = None,
        browser: str | None = None,
        profile_id: str | None = None,
        timeout_ms: int = 600_000,
    ) -> AccountInfo:
        del timeout_ms
        prov = provider.strip().lower()
        acc = await self.import_cookies(prov, [{"name": "session", "value": "login"}], label=label)
        updated = replace(acc, auth_method="login", auth_browser=browser, auth_profile=profile_id)
        self._b._accounts[updated.key] = updated
        return updated

    async def rename(self, account_key: str, new_label: str) -> AccountInfo:
        acc = await self.get(account_key)
        lbl = new_label.strip()
        if not lbl:
            raise ValidationError("new_label cannot be empty.")
        updated = replace(acc, label=lbl, updated_at=time.time())
        self._b._accounts[account_key] = updated
        return updated

    async def set_enabled(self, account_key: str, enabled: bool) -> AccountInfo:
        acc = await self.get(account_key)
        updated = replace(acc, enabled=bool(enabled), updated_at=time.time())
        self._b._accounts[account_key] = updated
        return updated

    async def set_preferences(
        self,
        account_key: str,
        *,
        default_model: str | None = None,
        default_effort: str | None = None,
    ) -> AccountInfo:
        acc = await self.get(account_key)
        updated = replace(
            acc,
            default_model=default_model if default_model is not None else acc.default_model,
            default_effort=default_effort if default_effort is not None else acc.default_effort,
            updated_at=time.time(),
        )
        self._b._accounts[account_key] = updated
        return updated

    async def verify(self, account_key: str) -> VerifyAccountResult:
        acc = await self.get(account_key)
        verified = replace(
            acc,
            authenticated=True,
            requires_verification=False,
            session_state="authenticated",
            updated_at=time.time(),
        )
        self._b._accounts[account_key] = verified
        return VerifyAccountResult(account=verified, refreshed=False, method=acc.auth_method)

    async def remove(self, account_key: str) -> None:
        if account_key not in self._b._accounts:
            raise NotFoundError(f"Unknown account: {account_key}")
        self._b._accounts.pop(account_key, None)
        self._b._cookies.pop(account_key, None)
        self._b._models.pop(account_key, None)

    async def update_credentials(
        self, account_key: str, cookies: list[RawCookie] | list[dict[str, Any]]
    ) -> AccountInfo:
        acc = await self.get(account_key)
        self._b._cookies[account_key] = _normalize_cookies(cookies)
        updated = replace(acc, authenticated=True, updated_at=time.time())
        self._b._accounts[account_key] = updated
        return updated

    async def list_browser_profiles(
        self, browser: str | None = None
    ) -> tuple[BrowserProfileInfo, ...]:
        del browser
        return (
            BrowserProfileInfo(
                family="chromium",
                cookie_backend="sqlite",
                browser="chrome",
                profile_id="Default",
                profile_name="Default",
                is_default=True,
            ),
        )


class _FakeModelsClient:
    def __init__(self, backend: FakeSiopeBackend) -> None:
        self._b = backend

    async def list(
        self,
        account_key: str,
        *,
        force_refresh: bool = False,
        temporary: bool = False,
        project_only: bool = False,
    ) -> tuple[ModelInfo, ...]:
        del force_refresh
        acc = await self._b.accounts.get(account_key)
        models = self._b._models.get(account_key) or _default_models(acc.provider)
        if not temporary and not project_only:
            return models
        return tuple(
            m
            for m in models
            if (not temporary or m.supports_temporary)
            and (not project_only or m.supports_project_only)
        )

    async def sync_account(self, account_key: str) -> tuple[ModelInfo, ...]:
        return await self.list(account_key, force_refresh=True)


class _FakeChatsClient:
    def __init__(self, backend: FakeSiopeBackend) -> None:
        self._b = backend

    async def list(
        self,
        account_key: str | None = None,
        *,
        project_id: str | None = None,
        offset: int = 0,
        limit: int | None = 50,
    ) -> ChatPage:
        items = [
            entry.summary
            for entry in self._b._chats.values()
            if not entry.summary.temporary
            and (account_key is None or entry.summary.account_key == account_key)
            and (project_id is None or entry.summary.project_id == project_id)
        ]
        items.sort(key=lambda c: (c.updated_at, c.id), reverse=True)
        sliced = items[offset:] if limit is None else items[offset : offset + limit]
        has_more = limit is not None and (offset + limit) < len(items)
        return ChatPage(
            items=tuple(sliced),
            offset=offset,
            limit=limit if limit is not None else len(sliced),
            has_more=has_more,
            from_cache=True,
        )

    async def get_summary(self, chat_id: str) -> ChatSummary:
        entry = self._b._chats.get(chat_id)
        if entry is None:
            raise NotFoundError(f"Unknown chat: {chat_id}")
        return entry.summary

    async def create(
        self,
        account_key: str,
        *,
        title: str | None = None,
        project_id: str | None = None,
        temporary: bool = False,
    ) -> ChatSummary:
        acc = await self._b.accounts.get(account_key)
        self._b._chat_seq += 1
        cid = f"chat_{acc.provider}_{self._b._chat_seq}"
        now = time.time()
        summary = ChatSummary(
            id=cid,
            account_key=acc.key,
            remote_id=cid,
            title=title or "New Chat",
            project_id=project_id,
            temporary=temporary,
            updated_at=now,
            synced_at=now,
        )
        self._b._chats[cid] = _StoredChat(summary=summary)
        return summary

    async def get_messages(
        self,
        chat_id: str,
        *,
        limit: int | None = None,
        before_ordinal: int | None = None,
        tail: int | None = None,
        head: int | None = None,
        from_ordinal: int | None = None,
        to_ordinal: int | None = None,
        roles: list[str] | tuple[str, ...] | None = None,
    ) -> ChatWindow:
        entry = self._b._chats.get(chat_id)
        if entry is None:
            raise NotFoundError(f"Unknown chat: {chat_id}")
        msgs = sorted(entry.messages, key=lambda m: m.ordinal)
        if before_ordinal is not None:
            msgs = [m for m in msgs if m.ordinal < before_ordinal]
        if from_ordinal is not None:
            msgs = [m for m in msgs if m.ordinal >= from_ordinal]
        if to_ordinal is not None:
            msgs = [m for m in msgs if m.ordinal <= to_ordinal]
        if roles:
            allowed_roles = {r.lower() for r in roles}
            msgs = [m for m in msgs if m.role.lower() in allowed_roles]

        has_older = False
        if head is not None:
            msgs = msgs[:head]
        elif tail is not None:
            if len(msgs) > tail:
                has_older = True
            msgs = msgs[-tail:] if tail > 0 else []
        elif limit is not None:
            if len(msgs) > limit:
                has_older = True
            msgs = msgs[-limit:] if limit > 0 else []

        all_sorted = sorted(entry.messages, key=lambda m: m.ordinal)
        oldest = msgs[0].ordinal if msgs else None
        newest = (
            all_sorted[-1].ordinal
            if (from_ordinal is None and to_ordinal is None and not roles and all_sorted)
            else (msgs[-1].ordinal if msgs else None)
        )
        if tail is None and head is None and limit is None and all_sorted and msgs:
            has_older = msgs[0].ordinal > all_sorted[0].ordinal
        return ChatWindow(
            chat=entry.summary,
            messages=tuple(msgs),
            has_older=has_older,
            oldest_ordinal=oldest,
            newest_ordinal=newest,
            from_cache=True,
        )

    async def open(
        self,
        chat_id: str,
        *,
        limit: int | None = None,
        before_ordinal: int | None = None,
    ) -> ChatWindow:
        return await self.get_messages(chat_id, limit=limit, before_ordinal=before_ordinal)

    async def get_all_messages(self, chat_id: str) -> tuple[MessageRecord, ...]:
        entry = self._b._chats.get(chat_id)
        if entry is None:
            raise NotFoundError(f"Unknown chat: {chat_id}")
        return tuple(sorted(entry.messages, key=lambda m: m.ordinal))

    async def rename(self, chat_id: str, title: str) -> ChatSummary:
        entry = self._b._chats.get(chat_id)
        if entry is None:
            raise NotFoundError(f"Unknown chat: {chat_id}")
        entry.summary = replace(entry.summary, title=title, updated_at=time.time())
        return entry.summary

    async def delete(self, chat_id: str) -> None:
        self._b._chats.pop(chat_id, None)

    async def branch(
        self, chat_id: str, message_id: str, *, title: str | None = None
    ) -> ChatSummary:
        entry = self._b._chats.get(chat_id)
        if entry is None:
            raise NotFoundError(f"Unknown chat: {chat_id}")
        new_chat = await self.create(
            entry.summary.account_key,
            title=title or f"{entry.summary.title} (branch)",
            project_id=entry.summary.project_id,
        )
        copied: list[MessageRecord] = []
        for msg in sorted(entry.messages, key=lambda m: m.ordinal):
            copied.append(replace(msg, chat_id=new_chat.id))
            if msg.id == message_id:
                break
        self._b._chats[new_chat.id].messages = copied
        return new_chat

    async def move_to_project(self, chat_id: str, project_id: str | None) -> ChatSummary:
        entry = self._b._chats.get(chat_id)
        if entry is None:
            raise NotFoundError(f"Unknown chat: {chat_id}")
        entry.summary = replace(entry.summary, project_id=project_id, updated_at=time.time())
        return entry.summary

    async def sync_account(self, account_key: str) -> bool:
        await self._b.accounts.get(account_key)
        return False

    async def sync_chat(self, chat_id: str) -> bool:
        if chat_id not in self._b._chats:
            raise NotFoundError(f"Unknown chat: {chat_id}")
        return False

    async def evict(self, chat_id: str) -> None:
        del chat_id


class _FakeMessagesClient:
    def __init__(self, backend: FakeSiopeBackend) -> None:
        self._b = backend

    async def send(
        self,
        chat_id: str,
        prompt: str,
        *,
        model: str | None = None,
        effort: str | None = None,
        tool: str | Any | None = None,
        attachments: list[str] | None = None,
        tool_timeout: float | None = None,
    ) -> AsyncIterator[StreamUpdate]:
        del attachments, tool_timeout
        entry = self._b._chats.get(chat_id)
        if entry is None:
            raise NotFoundError(f"Unknown chat: {chat_id}")
        acc = await self._b.accounts.get(entry.summary.account_key)
        if acc.provider in self._b.fail_providers:
            raise BackendError(
                f"Simulated failure for {acc.provider}",
                code="provider_error",
                provider=acc.provider,
                message_submitted=False,
            )

        async with self._b._chat_lock(chat_id):
            self._b._msg_seq += 1
            seq = self._b._msg_seq
            user_ord = (max((m.ordinal for m in entry.messages), default=-1)) + 1
            ai_ord = user_ord + 1
            user_id = f"{chat_id}_u_{seq}"
            ai_id = f"{chat_id}_a_{seq}"
            reply_text = f"[{acc.provider}] Echo({prompt})"
            src = SourceRecord(
                id=f"src_{seq}",
                url="https://example.com/doc",
                title="Reference Doc",
                snippet="Detailed snippet that is omitted by default",
                cited=True,
            )
            inline_art = ArtifactRecord(
                id=f"art_{seq}",
                kind="code",
                name="snippet.py",
                mime_type="text/x-python",
                has_inline_content=True,
            )
            remote_art = ArtifactRecord(
                id=f"rem_{seq}",
                kind="file",
                name="report.md",
                mime_type="text/markdown",
                download_url="https://example.com/report.md",
            )
            entry.artifact_contents[inline_art.id] = (
                b"print('secret inline code line 1')\nprint('line 2')\n"
            )
            entry.artifact_contents[remote_art.id] = b"# Remote Report\nLine 1\nLine 2\n"

            tool_name = getattr(tool, "kind", tool)
            is_research = isinstance(tool, DeepResearchTool) or tool_name == "research"
            research: ResearchRecord | None = None
            if is_research:
                research = ResearchRecord(
                    status="waiting_for_approval",
                    session_id="res_1",
                    plan_id="plan_1",
                    plan_title="Deep Plan",
                    plan_steps=("Search", "Synthesize"),
                    countdown_seconds=10,
                    conversation_id=chat_id,
                    message_id=ai_id,
                )

            user_msg = MessageRecord(
                id=user_id,
                chat_id=chat_id,
                ordinal=user_ord,
                role="user",
                text=prompt,
                model=model,
                effort=effort,
                created_at=time.time(),
            )
            ai_msg = MessageRecord(
                id=ai_id,
                chat_id=chat_id,
                ordinal=ai_ord,
                role="assistant",
                text=reply_text,
                parts=(
                    PartRecord(id=f"th_{seq}", kind="thinking", text="Hidden reasoning step"),
                    PartRecord(id=f"out_{seq}", kind="text", text=reply_text),
                ),
                sources=(src,),
                artifacts=(inline_art, remote_art),
                research=research,
                model=model,
                effort=effort,
                created_at=time.time(),
            )
            entry.messages.extend([user_msg, ai_msg])
            entry.summary = replace(entry.summary, updated_at=time.time())

            self._b._enter_stream(acc.key)
            self._b._cancelled_chats.discard(chat_id)
            try:
                yield StreamUpdate(kind="started", chat_id=chat_id, message_id=ai_id)
                if chat_id in self._b._cancelled_chats:
                    return
                if self._b.stream_delay > 0:
                    await asyncio.sleep(self._b.stream_delay)
                yield StreamUpdate(
                    kind="thinking_delta",
                    chat_id=chat_id,
                    message_id=ai_id,
                    part_id=f"th_{seq}",
                    delta="Hidden reasoning step",
                )
                if self._b.stream_delay > 0:
                    await asyncio.sleep(self._b.stream_delay)
                yield StreamUpdate(
                    kind="text_delta",
                    chat_id=chat_id,
                    message_id=ai_id,
                    part_id=f"out_{seq}",
                    delta=reply_text,
                )
                yield StreamUpdate(kind="source", chat_id=chat_id, message_id=ai_id, source=src)
                yield StreamUpdate(
                    kind="artifact", chat_id=chat_id, message_id=ai_id, artifact=inline_art
                )
                yield StreamUpdate(
                    kind="artifact", chat_id=chat_id, message_id=ai_id, artifact=remote_art
                )
                if research is not None:
                    yield StreamUpdate(
                        kind="research",
                        chat_id=chat_id,
                        message_id=ai_id,
                        research=research,
                        progress_message="Prepared",
                    )
                yield StreamUpdate(
                    kind="completed", chat_id=chat_id, message_id=ai_id, message=ai_msg
                )
            finally:
                self._b._exit_stream(acc.key)

    async def edit(
        self,
        chat_id: str,
        message_id: str,
        prompt: str,
        *,
        model: str | None = None,
        effort: str | None = None,
    ) -> AsyncIterator[StreamUpdate]:
        del message_id
        async for item in self.send(chat_id, f"Edited:{prompt}", model=model, effort=effort):
            yield item

    async def retry(
        self,
        chat_id: str,
        message_id: str,
        *,
        model: str | None = None,
        effort: str | None = None,
    ) -> AsyncIterator[StreamUpdate]:
        del message_id
        async for item in self.send(chat_id, "Retried", model=model, effort=effort):
            yield item

    async def cancel(self, chat_id: str | None = None, *, stream_id: int | None = None) -> bool:
        del stream_id
        if chat_id is None:
            return False
        self._b._cancelled_chats.add(chat_id)
        return True

    async def research_action(
        self,
        chat_id: str,
        message_id: str,
        action: str,
        *,
        timeout_seconds: float | None = None,
    ) -> ResearchRecord:
        del timeout_seconds
        entry = self._b._chats.get(chat_id)
        if entry is None:
            raise NotFoundError(f"Unknown chat: {chat_id}")
        status_map = {
            "start": "running",
            "pause": "paused",
            "cancel": "cancelled",
            "wait": "completed",
        }
        if action not in status_map:
            raise ValidationError(f"Unknown research action: {action}")
        rec = ResearchRecord(
            status=status_map[action],
            session_id="res_1",
            plan_id="plan_1",
            plan_title="Deep Plan",
            plan_steps=("Search", "Synthesize"),
            conversation_id=chat_id,
            message_id=message_id,
        )
        for idx, msg in enumerate(entry.messages):
            if msg.id == message_id:
                entry.messages[idx] = replace(msg, research=rec)
                break
        return rec

    async def start_research(self, chat_id: str, message_id: str) -> ResearchRecord:
        return await self.research_action(chat_id, message_id, "start")

    async def pause_research(self, chat_id: str, message_id: str) -> ResearchRecord:
        return await self.research_action(chat_id, message_id, "pause")

    async def cancel_research(self, chat_id: str, message_id: str) -> ResearchRecord:
        return await self.research_action(chat_id, message_id, "cancel")

    async def wait_research(
        self, chat_id: str, message_id: str, *, timeout: float | None = None
    ) -> ResearchRecord:
        return await self.research_action(chat_id, message_id, "wait", timeout_seconds=timeout)


class _FakeProjectsClient:
    def __init__(self, backend: FakeSiopeBackend) -> None:
        self._b = backend

    async def list(self, account_key: str, *, sync: bool = False) -> tuple[ProjectRecord, ...]:
        if sync:
            await self.sync_account(account_key)
        return tuple(
            entry.record
            for entry in self._b._projects.values()
            if entry.record.account_key == account_key
        )

    async def get(self, project_id: str) -> ProjectRecord:
        entry = self._b._projects.get(project_id)
        if entry is None:
            raise NotFoundError(f"Unknown project: {project_id}")
        return entry.record

    async def create(
        self,
        account_key: str,
        name: str,
        *,
        instructions: str = "",
        memory_share: bool = True,
    ) -> ProjectRecord:
        await self._b.accounts.get(account_key)
        self._b._proj_seq += 1
        pid = f"proj_{self._b._proj_seq}"
        rec = ProjectRecord(
            id=pid,
            account_key=account_key,
            remote_id=pid,
            name=name,
            instructions=instructions,
            updated_at=time.time(),
            memory_scope="default" if memory_share else "project_only",
        )
        self._b._projects[pid] = _StoredProject(record=rec)
        return rec

    async def rename(self, project_id: str, name: str) -> ProjectRecord:
        entry = self._b._projects.get(project_id)
        if entry is None:
            raise NotFoundError(f"Unknown project: {project_id}")
        entry.record = replace(entry.record, name=name, updated_at=time.time())
        return entry.record

    async def set_instructions(self, project_id: str, instructions: str) -> ProjectRecord:
        entry = self._b._projects.get(project_id)
        if entry is None:
            raise NotFoundError(f"Unknown project: {project_id}")
        entry.record = replace(entry.record, instructions=instructions, updated_at=time.time())
        return entry.record

    async def delete(self, project_id: str) -> None:
        self._b._projects.pop(project_id, None)

    async def list_attachments(self, project_id: str) -> tuple[ProjectAttachmentRecord, ...]:
        entry = self._b._projects.get(project_id)
        if entry is None:
            raise NotFoundError(f"Unknown project: {project_id}")
        return tuple(entry.attachments.values())

    async def add_attachment(
        self,
        project_id: str,
        file_path: str | os.PathLike[str],
        *,
        name: str | None = None,
    ) -> ProjectAttachmentRecord:
        entry = self._b._projects.get(project_id)
        if entry is None:
            raise NotFoundError(f"Unknown project: {project_id}")
        path = Path(file_path)
        self._b._att_seq += 1
        att_id = f"patt_{self._b._att_seq}"
        size = path.stat().st_size if path.is_file() else 0
        mime = mimetypes.guess_type(name or path.name)[0] or "application/octet-stream"
        att = ProjectAttachmentRecord(
            id=att_id,
            project_id=project_id,
            name=name or path.name,
            mime_type=mime,
            size_bytes=size,
        )
        entry.attachments[att_id] = att
        return att

    async def delete_attachment(self, project_id: str, attachment_id: str) -> None:
        entry = self._b._projects.get(project_id)
        if entry is None:
            raise NotFoundError(f"Unknown project: {project_id}")
        entry.attachments.pop(attachment_id, None)

    async def sync_account(self, account_key: str) -> tuple[ProjectRecord, ...]:
        await self._b.accounts.get(account_key)
        for pid, updates in list(self._b._remote_project_updates.items()):
            entry = self._b._projects.get(pid)
            if entry is not None and entry.record.account_key == account_key:
                entry.record = replace(entry.record, **updates, updated_at=time.time())
                self._b._remote_project_updates.pop(pid, None)
        return tuple(
            entry.record
            for entry in self._b._projects.values()
            if entry.record.account_key == account_key
        )


class _FakeDownloadsClient:
    def __init__(self, backend: FakeSiopeBackend) -> None:
        self._b = backend

    async def list(
        self,
        *,
        account_key: str | None = None,
        chat_id: str | None = None,
        limit: int = 50,
    ) -> tuple[DownloadRecord, ...]:
        rows = [
            d
            for d in self._b._downloads.values()
            if (account_key is None or d.account_key == account_key)
            and (chat_id is None or d.chat_id == chat_id)
        ]
        rows.sort(key=lambda d: d.created_at, reverse=True)
        return tuple(rows[:limit])

    async def download_artifact(
        self, chat_id: str, artifact_ref: str, *, filename: str | None = None
    ) -> DownloadRecord:
        entry = self._b._chats.get(chat_id)
        if entry is None:
            raise NotFoundError(f"Unknown chat: {chat_id}")
        found: ArtifactRecord | None = None
        for msg in reversed(entry.messages):
            for art in msg.artifacts:
                if artifact_ref in (art.id, art.name):
                    found = art
                    break
            if found is not None:
                break
        if found is None:
            raise NotFoundError(f"Unknown artifact: {artifact_ref}")

        dl_dir = self._b.paths.data_dir / "downloads"
        dl_dir.mkdir(parents=True, exist_ok=True)
        out_name = filename or found.name
        out_path = dl_dir / out_name
        data = entry.artifact_contents.get(found.id, b"# Remote Report\nLine 1\nLine 2\n")
        out_path.write_bytes(data)

        self._b._dl_seq += 1
        rec = DownloadRecord(
            id=f"dl_{self._b._dl_seq}",
            account_key=entry.summary.account_key,
            chat_id=chat_id,
            title=found.title or found.name,
            name=out_name,
            path=str(out_path),
            mime_type=found.mime_type,
            size_bytes=len(data),
            created_at=time.time(),
        )
        self._b._downloads[rec.id] = rec
        return rec

    async def list_chat_attachments(self, chat_id: str) -> tuple[UserAttachmentRecord, ...]:
        entry = self._b._chats.get(chat_id)
        if entry is None:
            raise NotFoundError(f"Unknown chat: {chat_id}")
        return tuple(att for msg in entry.messages for att in msg.attachments)

    async def download_user_attachment(
        self, chat_id: str, attachment_ref: str, *, filename: str | None = None
    ) -> DownloadRecord:
        entry = self._b._chats.get(chat_id)
        if entry is None:
            raise NotFoundError(f"Unknown chat: {chat_id}")
        dl_dir = self._b.paths.data_dir / "downloads"
        dl_dir.mkdir(parents=True, exist_ok=True)
        out_name = filename or attachment_ref
        out_path = dl_dir / out_name
        data = b"attachment content"
        out_path.write_bytes(data)
        self._b._dl_seq += 1
        rec = DownloadRecord(
            id=f"dl_{self._b._dl_seq}",
            account_key=entry.summary.account_key,
            chat_id=chat_id,
            title=out_name,
            name=out_name,
            path=str(out_path),
            mime_type=mimetypes.guess_type(out_name)[0] or "application/octet-stream",
            size_bytes=len(data),
            created_at=time.time(),
        )
        self._b._downloads[rec.id] = rec
        return rec

    async def remove(self, download_id: str, *, delete_file: bool = True) -> bool:
        rec = self._b._downloads.pop(download_id, None)
        if rec is None:
            return False
        if delete_file:
            Path(rec.path).unlink(missing_ok=True)
        return True

    async def read_preview(
        self,
        path: str | os.PathLike[str],
        *,
        max_bytes: int | None = None,
        max_chars: int = 16384,
    ) -> FilePreview:
        p = Path(path)
        if not p.is_file():
            raise FileNotFoundError(str(p))
        raw = p.read_bytes()
        limit = max_bytes if max_bytes is not None else max_chars
        truncated = len(raw) > limit
        chunk = raw[:limit]
        is_binary = b"\x00" in chunk
        text = "" if is_binary else chunk.decode("utf-8", errors="replace")
        mime = mimetypes.guess_type(p.name)[0] or "application/octet-stream"
        lang = p.suffix.lstrip(".") or None
        return FilePreview(
            name=p.name,
            path=str(p),
            mime_type=mime,
            language=lang,
            text=text,
            truncated=truncated,
            is_binary=is_binary,
            size_bytes=len(raw),
        )

    async def export_chat(
        self, chat_id: str, *, format: str = "markdown", output_name: str | None = None
    ) -> str:
        entry = self._b._chats.get(chat_id)
        if entry is None:
            raise NotFoundError(f"Unknown chat: {chat_id}")
        out_dir = self._b.paths.data_dir / "exports"
        out_dir.mkdir(parents=True, exist_ok=True)
        ext = "json" if format == "json" else "md"
        out_path = out_dir / (output_name or f"{chat_id}.{ext}")
        if format == "json":
            payload = {
                "chat": entry.summary.id,
                "messages": [{"role": m.role, "text": m.text} for m in entry.messages],
            }
            out_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        else:
            lines = [f"# {entry.summary.title}", ""]
            for m in sorted(entry.messages, key=lambda x: x.ordinal):
                lines.append(f"## {m.role}\n\n{m.text}\n")
            out_path.write_text("\n".join(lines), encoding="utf-8")
        return str(out_path)


class _FakeSearchClient:
    def __init__(self, backend: FakeSiopeBackend) -> None:
        self._b = backend

    async def query(
        self,
        text: str,
        *,
        scope: str = "all",
        account_key: str | None = None,
        chat_id: str | None = None,
        limit: int | None = 50,
    ) -> tuple[SearchResult, ...]:
        q = text.strip().lower()
        hits: list[SearchResult] = []
        if scope in ("all", "projects"):
            for entry in self._b._projects.values():
                p = entry.record
                if account_key and p.account_key != account_key:
                    continue
                if q in p.name.lower() or q in p.instructions.lower():
                    hits.append(
                        SearchResult(
                            kind="project",
                            id=p.id,
                            title=p.name,
                            snippet=p.instructions[:120],
                        )
                    )
        if scope in ("all", "chats"):
            for entry in self._b._chats.values():
                c = entry.summary
                if account_key and c.account_key != account_key:
                    continue
                if chat_id and c.id != chat_id:
                    continue
                if q in c.title.lower():
                    hits.append(SearchResult(kind="chat", id=c.id, title=c.title, chat_id=c.id))
        if scope in ("all", "messages", "artifacts", "sources"):
            for entry in self._b._chats.values():
                c = entry.summary
                if account_key and c.account_key != account_key:
                    continue
                if chat_id and c.id != chat_id:
                    continue
                for msg in entry.messages:
                    if scope in ("all", "messages") and q in msg.text.lower():
                        hits.append(
                            SearchResult(
                                kind="message",
                                id=msg.id,
                                title=c.title,
                                snippet=msg.text[:120],
                                chat_id=c.id,
                                message_id=msg.id,
                                ordinal=msg.ordinal,
                            )
                        )
                    if scope in ("all", "artifacts"):
                        for art in msg.artifacts:
                            if q in art.name.lower() or q in (art.title or "").lower():
                                hits.append(
                                    SearchResult(
                                        kind="artifact",
                                        id=art.id,
                                        title=art.name,
                                        chat_id=c.id,
                                        message_id=msg.id,
                                        ordinal=msg.ordinal,
                                        url=art.download_url,
                                        local_path=art.local_path,
                                    )
                                )
                    if scope in ("all", "sources"):
                        for src in msg.sources:
                            if (
                                q in src.title.lower()
                                or q in src.url.lower()
                                or q in src.snippet.lower()
                            ):
                                hits.append(
                                    SearchResult(
                                        kind="source",
                                        id=src.id,
                                        title=src.title,
                                        snippet=src.snippet[:120],
                                        chat_id=c.id,
                                        message_id=msg.id,
                                        ordinal=msg.ordinal,
                                        url=src.url,
                                    )
                                )
        if limit is not None:
            hits = hits[:limit]
        return tuple(hits)


class _FakeTagsClient:
    def __init__(self, backend: FakeSiopeBackend) -> None:
        self._b = backend

    async def list(self) -> tuple[TagRecord, ...]:
        return tuple(self._b._tags.values())

    async def get(self, name: str) -> TagRecord | None:
        return self._b._tags.get(name)

    async def set(self, name: str, value: str) -> TagRecord:
        rec = TagRecord(name=name, value=value, updated_at=time.time())
        self._b._tags[name] = rec
        return rec

    async def delete(self, name: str) -> bool:
        return self._b._tags.pop(name, None) is not None


class _FakeSettingsClient:
    def __init__(self, backend: FakeSiopeBackend) -> None:
        self._b = backend

    async def get(self) -> AppSettings:
        return self._b._settings

    async def update(self, **patch: Any) -> AppSettings:
        self._b._settings = replace(self._b._settings, **patch)
        return self._b._settings


class _FakeSchedulesClient:
    def __init__(self, backend: FakeSiopeBackend) -> None:
        self._b = backend

    async def list(self) -> tuple[ScheduleRecord, ...]:
        return tuple(self._b._schedules.values())

    async def create(
        self,
        name: str,
        expr: str,
        *,
        kind: str = "once",
        timezone: str | None = None,
        misfire_policy: str | None = None,
        account_key: str | None = None,
        chat_id: str | None = None,
        model: str | None = None,
        effort: str | None = None,
        prompt: str = "",
        notify: bool = True,
    ) -> ScheduleRecord:
        self._b._sched_seq += 1
        sid = f"sch_{self._b._sched_seq}"
        rec = ScheduleRecord(
            id=sid,
            name=name,
            kind=kind,
            expr=expr,
            timezone=timezone or "UTC",
            next_run_at_utc=time.time() + 3600.0,
            misfire_policy=misfire_policy or self._b._settings.default_misfire_policy,
            enabled=True,
            account_key=account_key,
            chat_id=chat_id,
            model=model,
            effort=effort,
            prompt=prompt,
            notify=notify,
            updated_at=time.time(),
        )
        self._b._schedules[sid] = rec
        return rec

    async def get(self, schedule_id: str) -> ScheduleRecord:
        rec = self._b._schedules.get(schedule_id)
        if rec is None:
            raise NotFoundError(f"Unknown schedule: {schedule_id}")
        return rec

    async def update(self, schedule_id: str, **fields: Any) -> ScheduleRecord:
        rec = await self.get(schedule_id)
        updated = replace(rec, **fields, updated_at=time.time())
        self._b._schedules[schedule_id] = updated
        return updated

    async def set_enabled(self, schedule_id: str, enabled: bool) -> ScheduleRecord:
        return await self.update(schedule_id, enabled=enabled)

    async def delete(self, schedule_id: str) -> bool:
        return self._b._schedules.pop(schedule_id, None) is not None


class FakeSiopeBackend:
    """In-memory test double matching the v2 `siopechat_backend.SiopeBackend` facade."""

    def __init__(
        self,
        root: str | os.PathLike[str],
        *,
        fail_providers: set[str] | None = None,
        stream_delay: float = 0.0,
        server_hello: dict[str, Any] | None = None,
    ) -> None:
        self.paths = AppPaths.resolve(root)
        self.paths.config_dir.mkdir(parents=True, exist_ok=True)
        self.paths.data_dir.mkdir(parents=True, exist_ok=True)
        self.server_hello: dict[str, Any] = (
            dict(server_hello)
            if server_hello is not None
            else {"daemon_version": "2.0.0", "state": "active"}
        )
        self.fail_providers: set[str] = set(fail_providers or ())
        self.stream_delay = stream_delay

        self._accounts: dict[str, AccountInfo] = {}
        self._cookies: dict[str, list[dict[str, Any]]] = {}
        self._models: dict[str, tuple[ModelInfo, ...]] = {}
        self._projects: dict[str, _StoredProject] = {}
        self._remote_project_updates: dict[str, dict[str, Any]] = {}
        self._chats: dict[str, _StoredChat] = {}
        self._downloads: dict[str, DownloadRecord] = {}
        self._tags: dict[str, TagRecord] = {}
        self._schedules: dict[str, ScheduleRecord] = {}
        self._settings = AppSettings()
        self._cancelled_chats: set[str] = set()
        self._chat_locks: dict[str, asyncio.Lock] = {}

        self._chat_seq = 0
        self._msg_seq = 0
        self._proj_seq = 0
        self._att_seq = 0
        self._dl_seq = 0
        self._sched_seq = 0

        self.active_streams_by_account: dict[str, int] = {}
        self.peak_streams_by_account: dict[str, int] = {}
        self.global_active_streams = 0
        self.global_peak_streams = 0

        self.accounts = _FakeAccountsClient(self)
        self.models = _FakeModelsClient(self)
        self.chats = _FakeChatsClient(self)
        self.messages = _FakeMessagesClient(self)
        self.projects = _FakeProjectsClient(self)
        self.downloads = _FakeDownloadsClient(self)
        self.search = _FakeSearchClient(self)
        self.tags = _FakeTagsClient(self)
        self.settings = _FakeSettingsClient(self)
        self.schedules = _FakeSchedulesClient(self)

    def _enter_stream(self, account_key: str) -> None:
        cur = self.active_streams_by_account.get(account_key, 0) + 1
        self.active_streams_by_account[account_key] = cur
        if cur > self.peak_streams_by_account.get(account_key, 0):
            self.peak_streams_by_account[account_key] = cur
        self.global_active_streams += 1
        if self.global_active_streams > self.global_peak_streams:
            self.global_peak_streams = self.global_active_streams

    def _chat_lock(self, chat_id: str) -> asyncio.Lock:
        lock = self._chat_locks.get(chat_id)
        if lock is None:
            lock = asyncio.Lock()
            self._chat_locks[chat_id] = lock
        return lock

    def _exit_stream(self, account_key: str) -> None:
        self.active_streams_by_account[account_key] = max(
            0, self.active_streams_by_account.get(account_key, 0) - 1
        )
        self.global_active_streams = max(0, self.global_active_streams - 1)

    def seed_messages(self, chat_id: str, messages: list[MessageRecord]) -> None:
        """Test helper: replace/seed messages for a chat directly in memory."""
        entry = self._chats.get(chat_id)
        if entry is None:
            raise NotFoundError(f"Unknown chat: {chat_id}")
        entry.messages = list(messages)

    def stage_remote_project_update(self, project_id: str, **fields: Any) -> None:
        """Test helper: simulate a remote project change visible on next sync."""
        self._remote_project_updates[project_id] = dict(fields)

    def reset_stream_peaks(self) -> None:
        self.peak_streams_by_account.clear()
        self.global_peak_streams = 0

    async def set_autostart(self, enabled: bool) -> dict[str, Any]:
        self._settings = replace(self._settings, daemon_start_on_boot=bool(enabled))
        return {"enabled": bool(enabled)}

    async def sync_account(self, account_key: str) -> SyncAccountResult:
        await self.accounts.get(account_key)
        await self.projects.sync_account(account_key)
        models = await self.models.sync_account(account_key)
        return SyncAccountResult(
            chats_changed=False,
            projects_synced=sum(
                1 for p in self._projects.values() if p.record.account_key == account_key
            ),
            models_synced=len(models),
        )

    async def sync_all(self) -> dict[str, SyncAccountResult]:
        out: dict[str, SyncAccountResult] = {}
        for acc in list(self._accounts.values()):
            if acc.enabled:
                out[acc.key] = await self.sync_account(acc.key)
        return out

    async def close(self) -> None:
        return None


@asynccontextmanager
async def open_fake_backend(
    root: str | os.PathLike[str],
    *,
    fail_providers: set[str] | None = None,
    stream_delay: float = 0.0,
    server_hello: dict[str, Any] | None = None,
) -> AsyncIterator[FakeSiopeBackend]:
    backend = FakeSiopeBackend(
        root,
        fail_providers=fail_providers,
        stream_delay=stream_delay,
        server_hello=server_hello,
    )
    try:
        yield backend
    finally:
        await backend.close()
