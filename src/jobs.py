"""Bounded background ask job manager with per-account 2-chat concurrency limit."""

from __future__ import annotations

import asyncio
import contextlib
import math
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Literal

from flowcoord import AsyncKeyedConcurrencyLimiter

from .errors import error_payload, format_error
from .serializers import prune_empty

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
    created_at: float = field(default_factory=time.monotonic)
    finished_at: float | None = None
    result: dict[str, Any] | None = None
    error: dict[str, Any] | None = None
    task: asyncio.Task[Any] | None = None


class AskJobManager:
    """Manage background ask jobs and enforce <=2 active chats per account (no global cap)."""

    def __init__(self, *, max_per_account: int = MAX_CONCURRENT_CHATS_PER_ACCOUNT) -> None:
        self._account_limiter: AsyncKeyedConcurrencyLimiter[str] = AsyncKeyedConcurrencyLimiter(
            max_per_account
        )
        self._jobs: dict[str, JobRecord] = {}

    @contextlib.asynccontextmanager
    async def account_slot(self, account_key: str) -> AsyncIterator[None]:
        """Acquire one of the 2 concurrent chat slots allowed for `account_key`."""
        async with self._account_limiter.acquire(account_key):
            yield

    def get(self, job_id: str) -> JobRecord | None:
        return self._jobs.get(job_id)

    def summarize(self, record: JobRecord) -> dict[str, Any]:
        end = record.finished_at if record.finished_at is not None else time.monotonic()
        payload: dict[str, Any] = {
            "job_id": record.job_id,
            "status": record.status,
            "account_key": record.account_key,
            "provider": record.provider,
            "chat_id": record.chat_id,
            "elapsed_seconds": round(max(0.0, end - record.created_at), 2),
        }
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
                record.finished_at = time.monotonic()
                self._prune_finished()

        record.task = asyncio.create_task(_runner(), name=f"siope_ask_{job_id}")
        return record

    def _prune_finished(self) -> None:
        finished = [
            rec for rec in self._jobs.values() if rec.status in ("completed", "failed", "cancelled")
        ]
        excess = len(finished) - _MAX_RETAINED_FINISHED_JOBS
        if excess <= 0:
            return
        finished.sort(key=lambda r: r.finished_at or r.created_at)
        for rec in finished[:excess]:
            self._jobs.pop(rec.job_id, None)

    def status(self, job_id: str | None = None) -> dict[str, Any]:
        if job_id is not None:
            rec = self._jobs.get(job_id)
            if rec is None:
                return error_payload("job_not_found", f"Unknown background job: {job_id}")
            return self.summarize(rec)
        return {"jobs": [self.summarize(rec) for rec in self._jobs.values()]}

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
            with contextlib.suppress(TimeoutError, asyncio.CancelledError):
                await asyncio.wait_for(asyncio.shield(rec.task), timeout=float(wait_seconds))

        if rec.status == "completed":
            return {"job_id": rec.job_id, "status": "completed", **(rec.result or {})}
        if rec.status == "failed":
            return prune_empty(
                {
                    "job_id": rec.job_id,
                    "status": "failed",
                    "account_key": rec.account_key,
                    "provider": rec.provider,
                    "chat_id": rec.chat_id,
                    "error": rec.error,
                }
            )
        if rec.status == "cancelled":
            return prune_empty(
                {
                    "job_id": rec.job_id,
                    "status": "cancelled",
                    "account_key": rec.account_key,
                    "provider": rec.provider,
                    "chat_id": rec.chat_id,
                }
            )
        summary = self.summarize(rec)
        summary["hint"] = (
            f"Job is still {rec.status}. Call siope_ask(action='collect', job_id='{rec.job_id}') later."
        )
        return summary

    async def cancel(self, job_id: str, *, backend: SiopeBackend | None = None) -> dict[str, Any]:
        rec = self._jobs.get(job_id)
        if rec is None:
            return error_payload("job_not_found", f"Unknown background job: {job_id}")
        if backend is not None and rec.chat_id and rec.status == "running":
            with contextlib.suppress(Exception):
                await backend.messages.cancel(rec.chat_id)
        if rec.task is not None and not rec.task.done():
            rec.task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await rec.task
            rec.status = "cancelled"
        return self.summarize(rec)

    async def aclose(self) -> None:
        pending = [
            rec.task for rec in self._jobs.values() if rec.task is not None and not rec.task.done()
        ]
        for task in pending:
            task.cancel()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)
        await self._account_limiter.aclose()
