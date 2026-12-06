"""Offline fake provider test doubles for siopechat-mcp integration tests."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any

from webaiprovider import (
    Artifact,
    ArtifactDiscovered,
    Capability,
    DeepResearchTool,
    EffortRef,
    EffortSet,
    GenerationEnd,
    Message,
    ModelRef,
    ModelSelection,
    OutputBegin,
    OutputDelta,
    OutputEnd,
    ResearchPlan,
    ResearchPlanReady,
    ResearchProgressEvent,
    ResearchState,
    ResearchStatus,
    Response,
    Source,
    SourceDiscovered,
    ThinkingBegin,
    ThinkingDelta,
    ThinkingEnd,
)
from webaiprovider.accounts import SessionState, SessionStatus


@dataclass
class FakeProjectInstruction:
    text: str = ""

    async def get(self) -> str:
        return self.text

    async def edit(self, text: str) -> str:
        self.text = text
        return self.text

    async def clear(self) -> None:
        self.text = ""


@dataclass
class FakeProjectAttachment:
    id: str
    name: str
    mime_type: str = "text/plain"
    size: int | None = None
    resource_type: str | None = None


class FakeProjectAttachments:
    def __init__(self) -> None:
        self.items: dict[str, FakeProjectAttachment] = {}
        self._counter = 0

    async def list(self) -> list[FakeProjectAttachment]:
        return list(self.items.values())

    async def create(
        self,
        file_or_data: Any,
        *,
        resource_type: str | None = None,
        name: str | None = None,
        mime_type: str | None = None,
    ) -> FakeProjectAttachment:
        self._counter += 1
        att_id = f"att_{self._counter}"
        size = len(file_or_data) if isinstance(file_or_data, (bytes, str)) else 12
        item = FakeProjectAttachment(
            id=att_id,
            name=name or f"attachment_{self._counter}.txt",
            mime_type=mime_type or "text/plain",
            size=size,
            resource_type=resource_type,
        )
        self.items[att_id] = item
        return item

    async def delete(self, attachment_id: str) -> None:
        self.items.pop(attachment_id, None)


class FakeProject:
    def __init__(self, project_id: str, title: str, instruction: str = "") -> None:
        self.id = project_id
        self.remote_id = project_id
        self.title = title
        self.instruction = FakeProjectInstruction(instruction)
        self.attachments = FakeProjectAttachments()

    async def rename(self, title: str) -> None:
        self.title = title

    async def delete(self) -> None:
        return None


class FakeProjectsCollection:
    def __init__(self) -> None:
        self.projects: dict[str, FakeProject] = {}
        self._counter = 0

    async def list(self, *, limit: int | None = None) -> list[FakeProject]:
        items = list(self.projects.values())
        return items if limit is None else items[:limit]

    async def get(self, project_id: str) -> FakeProject:
        return self.projects[project_id]

    async def create(self, title: str, *, instruction: str | None = None) -> FakeProject:
        self._counter += 1
        pid = f"proj_{self._counter}"
        proj = FakeProject(pid, title, instruction or "")
        self.projects[pid] = proj
        return proj


class FakeOperation:
    def __init__(
        self,
        events: list[Any],
        response: Response,
        *,
        provider: FakeAsyncProvider | None = None,
    ) -> None:
        self._events = events
        self._response = response
        self._provider = provider
        self.cancelled = False

    async def stream(self) -> AsyncIterator[Any]:
        if self._provider is not None:
            self._provider._enter_stream()
        try:
            for item in self._events:
                if self.cancelled:
                    break
                delay = self._provider.stream_delay if self._provider is not None else 0.0
                await asyncio.sleep(delay)
                yield item
        finally:
            if self._provider is not None:
                self._provider._exit_stream()

    async def wait(self) -> Response:
        return self._response

    async def cancel(self) -> None:
        self.cancelled = True


class FakeResponseHandle(Response):
    def __init__(
        self, *args: Any, provider: FakeAsyncProvider | None = None, **kwargs: Any
    ) -> None:
        Response.__init__(self, *args, **kwargs)
        self._provider = provider

    async def branch(self, *, title: str | None = None) -> FakeChat:
        assert self._provider is not None
        return await self._provider.chats.create(title=title or "Branched Chat")

    async def start_research(self, *, timeout: float | None = None) -> Response:
        del timeout
        self.research = ResearchState(
            status=ResearchStatus.RUNNING,
            session_id="res_1",
            plan=ResearchPlan(plan_id="plan_1", title="Plan", steps=("Step 1", "Step 2")),
            conversation_id="conv_1",
            message_id=self.id,
        )
        return self

    async def pause_research(self) -> Response:
        self.research = ResearchState(
            status=ResearchStatus.PAUSED, session_id="res_1", message_id=self.id
        )
        return self

    async def cancel_research(self) -> Response:
        self.research = ResearchState(
            status=ResearchStatus.CANCELLED, session_id="res_1", message_id=self.id
        )
        return self

    async def wait_research(self, *, timeout: float | None = None) -> Response:
        del timeout
        self.research = ResearchState(
            status=ResearchStatus.COMPLETED,
            session_id="res_1",
            plan=ResearchPlan(plan_id="plan_1", title="Plan", steps=("Step 1", "Step 2")),
            conversation_id="conv_1",
            message_id=self.id,
        )
        return self


class FakeResponsesCollection:
    def __init__(self, chat: FakeChat) -> None:
        self._chat = chat
        self._counter = 0

    async def list(self, *, limit: int | None = 50, fresh: bool = False) -> list[Response]:
        del fresh
        return list(self._chat.history[: limit or 50])

    async def create(
        self,
        prompt: Any,
        *,
        model: Any = None,
        attachments: Any = None,
        tool: Any = None,
        tool_timeout: float | None = None,
        **metadata: Any,
    ) -> FakeOperation:
        del attachments, tool_timeout, metadata
        if str(self._chat.provider.provider_type) in self._chat.provider.fail_providers:
            raise RuntimeError(f"Simulated failure for {self._chat.provider.provider_type}")
        self._counter += 1
        resp_id = f"{self._chat.id}_resp_{self._counter}"
        reply_text = f"[{self._chat.provider.provider_type}] Echo({prompt})"
        src = Source(
            id=f"src_{self._counter}",
            url="https://example.com/doc",
            title="Reference Doc",
            snippet="Detailed snippet that is omitted by default",
            cited=True,
        )
        inline_art = Artifact(
            id=f"art_{self._counter}",
            kind="code",
            name="snippet.py",
            mime_type="text/x-python",
            content="print('secret inline code line 1')\nprint('line 2')\n",
        )
        remote_art = Artifact(
            id=f"rem_{self._counter}",
            kind="file",
            name="report.md",
            mime_type="text/markdown",
            download_url="https://example.com/report.md",
        )
        events: list[Any] = [
            ThinkingBegin(part_id="th_1"),
            ThinkingDelta(part_id="th_1", delta="Hidden reasoning step"),
            ThinkingEnd(part_id="th_1", text="Hidden reasoning step"),
            OutputBegin(part_id="out_1"),
            OutputDelta(part_id="out_1", delta=reply_text),
            OutputEnd(part_id="out_1", text=reply_text),
            SourceDiscovered(source=src),
            ArtifactDiscovered(artifact=inline_art),
            ArtifactDiscovered(artifact=remote_art),
        ]
        research_state: ResearchState | None = None
        if isinstance(tool, DeepResearchTool):
            research_state = ResearchState(
                status=ResearchStatus.WAITING_FOR_APPROVAL,
                session_id="res_1",
                plan=ResearchPlan(
                    plan_id="plan_1",
                    title="Deep Plan",
                    steps=("Search", "Synthesize"),
                    countdown_seconds=10,
                ),
                conversation_id=self._chat.id,
                message_id=resp_id,
            )
            events.append(ResearchPlanReady(plan=research_state.plan, state=research_state))
            events.append(
                ResearchProgressEvent(
                    status=ResearchStatus.PLANNING, message="Prepared", state=research_state
                )
            )
        events.append(GenerationEnd())
        resp = FakeResponseHandle(
            reply_text,
            id=resp_id,
            message=Message(str(prompt), role="user", id=f"u_{self._counter}", model=model),
            model=model,
            sources=[src],
            artifacts=[inline_art, remote_art],
            research=research_state,
            provider=self._chat.provider,
        )
        self._chat.by_id[resp_id] = resp
        self._chat.history.append(resp)
        return FakeOperation(events, resp, provider=self._chat.provider)

    async def edit(
        self,
        message_id: str,
        prompt: str,
        *,
        model: Any = None,
        **metadata: Any,
    ) -> FakeOperation:
        del message_id, metadata
        return await self.create(f"Edited:{prompt}", model=model)

    async def retry(
        self,
        message_id: str,
        *,
        model: Any = None,
        **metadata: Any,
    ) -> FakeOperation:
        del message_id, metadata
        return await self.create("Retried", model=model)


class FakeChat:
    def __init__(
        self,
        chat_id: str,
        title: str,
        *,
        provider: FakeAsyncProvider,
        project: Any = None,
        temporary: bool = False,
    ) -> None:
        self.id = chat_id
        self.remote_id = chat_id
        self.title = title
        self.provider = provider
        self.project = project
        self.temporary = temporary
        self.history: list[Response] = []
        self.by_id: dict[str, Response] = {}
        self.responses = FakeResponsesCollection(self)

    async def prepare(self) -> None:
        return None

    async def rename(self, title: str) -> FakeChat:
        self.title = title
        return self

    async def delete(self) -> None:
        self.provider.chats.items.pop(self.id, None)
        return None

    async def move_to(self, project: Any) -> FakeChat:
        self.project = project
        return self

    async def get(self, item_id: str) -> Response:
        return self.by_id[item_id]

    async def download(self, target: Any) -> bytes:
        del target
        return b"# Remote Report\nLine 1\nLine 2\n"


class FakeChatsCollection:
    def __init__(self, provider: FakeAsyncProvider) -> None:
        self._provider = provider
        self.items: dict[str, FakeChat] = {}
        self._counter = 0

    async def list(self, *, limit: int | None = 50, **options: Any) -> list[FakeChat]:
        del options
        items = list(self.items.values())
        return items if limit is None else items[:limit]

    async def create(
        self,
        title: str = "New Chat",
        *,
        project: Any = None,
        temporary: bool = False,
    ) -> FakeChat:
        self._counter += 1
        cid = f"remote_{self._provider.provider_type}_{self._counter}"
        chat = FakeChat(cid, title, provider=self._provider, project=project, temporary=temporary)
        if not temporary:
            self.items[cid] = chat
        return chat

    async def get(
        self, item_id: str, *, include_projects: bool = False, metadata_only: bool = False
    ) -> FakeChat:
        del include_projects, metadata_only
        return self.items[item_id]

    async def get_with_responses(
        self, item_id: str, *, limit: int | None = 50, include_projects: bool = False
    ) -> tuple[FakeChat, list[Response]]:
        del include_projects
        chat = self.items[item_id]
        return chat, list(chat.history if limit is None else chat.history[-limit:] if limit else ())


class FakeModelsCollection:
    def __init__(self, provider_name: str) -> None:
        self._provider_name = provider_name
        self._models = [
            ModelRef(
                provider=provider_name,
                id=f"{provider_name}-flagship",
                name=f"{provider_name.capitalize()} Flagship",
                efforts=EffortSet.from_refs(
                    (
                        EffortRef(
                            provider=provider_name,
                            model_id=f"{provider_name}-flagship",
                            id="medium",
                            name="Medium",
                            rank=1,
                        ),
                        EffortRef(
                            provider=provider_name,
                            model_id=f"{provider_name}-flagship",
                            id="high",
                            name="High",
                            rank=2,
                        ),
                    )
                ),
            )
        ]

    async def list(self) -> list[ModelRef]:
        return list(self._models)

    async def refresh(self) -> list[ModelRef]:
        return list(self._models)

    async def resolve(self, target: Any) -> ModelSelection:
        if isinstance(target, EffortRef):
            base = next(m for m in self._models if m.id == target.model_id)
            return ModelSelection(model=base, effort=target)
        return ModelSelection(model=str(getattr(target, "id", target)), effort=None)


class FakeAsyncProvider:
    def __init__(
        self,
        account: Any,
        *,
        fail_providers: set[str] | None = None,
        registry: FakeProviderRegistry | None = None,
        stream_delay: float = 0.0,
    ) -> None:
        self.account = account
        self.provider_type = account.provider
        self.capabilities = tuple(Capability)
        self.fail_providers = fail_providers or set()
        self._registry = registry
        self.stream_delay = stream_delay
        self.active_streams = 0
        self.peak_streams = 0
        self.models = FakeModelsCollection(str(account.provider))
        self.chats = FakeChatsCollection(self)
        self.projects = FakeProjectsCollection()
        self.session_state = SessionState.AUTHENTICATED

    def _enter_stream(self) -> None:
        self.active_streams += 1
        if self.active_streams > self.peak_streams:
            self.peak_streams = self.active_streams
        if self._registry is not None:
            self._registry.global_active_streams += 1
            if self._registry.global_active_streams > self._registry.global_peak_streams:
                self._registry.global_peak_streams = self._registry.global_active_streams

    def _exit_stream(self) -> None:
        self.active_streams = max(0, self.active_streams - 1)
        if self._registry is not None:
            self._registry.global_active_streams = max(0, self._registry.global_active_streams - 1)

    async def open(self) -> FakeAsyncProvider:
        return self

    async def close(self) -> None:
        return None

    async def session_status(self) -> SessionStatus:
        return SessionStatus(state=self.session_state, saved_snapshot=True)

    async def authenticate(self) -> SessionStatus:
        self.session_state = SessionState.AUTHENTICATED
        return SessionStatus(state=self.session_state, saved_snapshot=True)


@dataclass
class FakeProviderRegistry:
    created: dict[str, FakeAsyncProvider] = field(default_factory=dict)
    fail_providers: set[str] = field(default_factory=set)
    stream_delay: float = 0.0
    global_active_streams: int = 0
    global_peak_streams: int = 0

    def __call__(self, account: Any) -> FakeAsyncProvider:
        prov = FakeAsyncProvider(
            account,
            fail_providers=self.fail_providers,
            registry=self,
            stream_delay=self.stream_delay,
        )
        self.created[str(account.id)] = prov
        return prov
