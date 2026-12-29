"""Bounded background ask job manager with per-account 2-chat concurrency limit."""

from __future__ import annotations

import asyncio
import contextlib
import math
import time
import uuid
from collections import deque
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Literal

from ..formatting.errors import error_payload, format_error
from ..formatting.serializers import prune_empty

if TYPE_CHECKING:
    from siopechat_backend import SiopeBackend

JobStatus = Literal["queued", "running", "completed", "failed", "cancelled"]
MAX_CONCURRENT_CHATS_PER_ACCOUNT = 2
_MAX_RETAINED_FINISHED_JOBS = 100


@dataclass(slots=True)
class JobRecord:
    """Tracked background `siope_ask` execution state."""

    job_id: str
    account_key: str
    provider: str
    chat_id: str | None = None
    status: JobStatus = "queued"
    stream_started: bool = False
    created_at: float = field(default_factory=time.monotonic)
    finished_at: float | None = None
    result: dict[str, Any] | None = None
    error: dict[str, Any] | None = None
    task: asyncio.Task[Any] | None = None


class AskJobManager:
    """Manage background ask jobs and enforce <=2 active chats per account (no global cap)."""

    def __init__(self, *, max_per_account: int = MAX_CONCURRENT_CHATS_PER_ACCOUNT) -> None:
        self._max_per_account = max(1, max_per_account)
        self._account_sems: dict[str, tuple[asyncio.Semaphore, int]] = {}
        self._jobs: dict[str, JobRecord] = {}
        self._finished: deque[str] = deque()

    @contextlib.asynccontextmanager
    async def account_slot(self, account_key: str) -> AsyncIterator[None]:
        """Acquire one of the 2 concurrent chat slots allowed for `account_key`."""
        entry = self._account_sems.get(account_key)
        if entry is None:
            sem = asyncio.Semaphore(self._max_per_account)
            refs = 1
        else:
            sem, refs = entry
            refs += 1
        self._account_sems[account_key] = (sem, refs)
        try:
            async with sem:
                yield
        finally:
            cur_sem, cur_refs = self._account_sems[account_key]
            cur_refs -= 1
            if cur_refs <= 0:
                self._account_sems.pop(account_key, None)
            else:
                self._account_sems[account_key] = (cur_sem, cur_refs)

    def get(self, job_id: str) -> JobRecord | None:
        return self._jobs.get(job_id)

    def list_records(self) -> tuple[JobRecord, ...]:
        return tuple(self._jobs.values())

    def _identity(self, rec: JobRecord) -> dict[str, Any]:
        return {
            "job_id": rec.job_id,
            "status": rec.status,
            "account_key": rec.account_key,
            "provider": rec.provider,
            "chat_id": rec.chat_id,
        }

    def summarize(self, record: JobRecord) -> dict[str, Any]:
        end = record.finished_at if record.finished_at is not None else time.monotonic()
        payload = self._identity(record)
        payload["elapsed_seconds"] = round(max(0.0, end - record.created_at), 2)
        if record.error is not None:
            payload["error"] = record.error
        return prune_empty(payload)

    def submit(
        self,
        *,
        account_key: str,
        provider: str,
        chat_id: str | None,
        coro_factory: Callable[[JobRecord], Awaitable[dict[str, Any]]],
    ) -> JobRecord:
        """Schedule an ask job in the background, enforcing the per-account slot limit."""
        job_id = f"job_{uuid.uuid4().hex[:10]}"
        record = JobRecord(
            job_id=job_id,
            account_key=account_key,
            provider=provider,
            chat_id=chat_id,
            status="queued",
        )
        self._jobs[job_id] = record

        async def _runner() -> None:
            try:
                async with self.account_slot(account_key):
                    record.status = "running"
                    res = await coro_factory(record)
                    record.result = res
                    if not record.chat_id and isinstance(res, dict):
                        cid = res.get("chat_id")
                        if isinstance(cid, str) and cid:
                            record.chat_id = cid
                    record.status = "completed"
            except asyncio.CancelledError:
                record.status = "cancelled"
                raise
            except Exception as exc:
                record.error = format_error(exc, provider=provider)["error"]
                record.status = "failed"
            finally:
                self._finish(record)

        record.task = asyncio.create_task(_runner(), name=f"siope_ask_{job_id}")
        return record

    def _finish(self, record: JobRecord) -> None:
        record.finished_at = time.monotonic()
        self._finished.append(record.job_id)
        if len(self._finished) > _MAX_RETAINED_FINISHED_JOBS:
            self._jobs.pop(self._finished.popleft(), None)

    def status(self, job_id: str) -> dict[str, Any]:
        record = self._jobs.get(job_id)
        if record is None:
            return error_payload("job_not_found", f"Unknown background job: {job_id}")
        return self.summarize(record)

    async def collect(self, job_id: str, *, wait_seconds: float | None = None) -> dict[str, Any]:
        rec = self._jobs.get(job_id)
        if rec is None:
            return error_payload("job_not_found", f"Unknown background job: {job_id}")
        valid_wait = (
            isinstance(wait_seconds, (int, float))
            and not isinstance(wait_seconds, bool)
            and math.isfinite(wait_seconds)
            and wait_seconds > 0
        )
        if rec.status in ("queued", "running") and valid_wait and rec.task is not None:
            await asyncio.wait({rec.task}, timeout=wait_seconds)

        if rec.status == "completed":
            return {"job_id": rec.job_id, "status": "completed", **(rec.result or {})}
        if rec.status in ("failed", "cancelled"):
            payload = self._identity(rec)
            if rec.status == "failed":
                payload["error"] = rec.error
            return prune_empty(payload)
        summary = self.summarize(rec)
        summary["hint"] = (
            f"Job is still {rec.status}. Call siope_ask(action='collect', job_id='{rec.job_id}') later."
        )
        return summary

    async def cancel(self, job_id: str, *, backend: SiopeBackend | None = None) -> dict[str, Any]:
        rec = self._jobs.get(job_id)
        if rec is None:
            return error_payload("job_not_found", f"Unknown background job: {job_id}")
        if backend is not None and rec.chat_id and rec.stream_started:
            with contextlib.suppress(Exception):
                await backend.messages.cancel(rec.chat_id)
        if rec.task is not None and not rec.task.done():
            rec.task.cancel()
            await asyncio.wait({rec.task})
            if rec.status == "queued":
                rec.status = "cancelled"
                self._finish(rec)
        return self.summarize(rec)

    async def aclose(self) -> None:
        pending = [
            rec.task for rec in self._jobs.values() if rec.task is not None and not rec.task.done()
        ]
        for task in pending:
            task.cancel()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)
        self._account_sems.clear()
