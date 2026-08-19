"""内存版异步任务队列：worker 池 + 状态机 + await_result。

- submit 即调度执行（存在运行中的事件循环时）；worker task 保存强引用，
  防止被事件循环仅持弱引用导致 GC 中途取消；
- await_result 成功返回结果，终态失败抛 JobFailedError（不再返回异构 error dict）；
- 已完成 job 自动限量清理，另提供 release()/cancel() 手动管理。
"""
from __future__ import annotations

import asyncio
import logging
import uuid
from typing import Any, Awaitable, Callable

from ..tools.eda.ngspice import run_ngspice, validate_netlist
from .models import TERMINAL, Job, JobState

log = logging.getLogger("circuit_agent.jobs")

Handler = Callable[[str, dict[str, Any]], Any]

MAX_FINISHED_JOBS = 512


class JobFailedError(RuntimeError):
    """任务终态为 failed/timeout/cancelled 时由 await_result 抛出。"""

    def __init__(self, job: Job):
        self.job = job
        super().__init__(f"job {job.id} ({job.kind}) {job.state.value}: {job.error}")


class JobQueue:
    def __init__(self, max_concurrent: int = 8):
        self.max_concurrent = max_concurrent
        self._jobs: dict[str, Job] = {}
        self._events: dict[str, asyncio.Event] = {}
        self._tasks: dict[str, asyncio.Task] = {}
        self._sem = asyncio.Semaphore(max_concurrent)
        self._handlers: dict[str, Handler] = {
            "run_sim": self._run_sim,
            "parse_log": self._parse_log,
        }

    def register(self, kind: str, handler: Handler) -> None:
        self._handlers[kind] = handler

    def submit(self, kind: str, payload: dict) -> str:
        if kind not in self._handlers:
            raise KeyError(f"no handler registered for job kind: {kind}")
        job = Job(id=uuid.uuid4().hex[:12], kind=kind, payload=payload)
        self._jobs[job.id] = job
        self._start(job)
        return job.id

    def _start(self, job: Job) -> None:
        """调度 worker；保存 task 强引用。无运行中的事件循环时由 await_result 兜底。"""
        if job.id in self._tasks:
            return
        self._events.setdefault(job.id, asyncio.Event())
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        task = loop.create_task(self._worker(job))
        self._tasks[job.id] = task
        task.add_done_callback(lambda _t, jid=job.id: self._tasks.pop(jid, None))

    async def _ensure_started(self, job_id: str) -> Job:
        job = self._jobs[job_id]
        self._start(job)
        return job

    async def _worker(self, job: Job) -> None:
        async with self._sem:
            if job.state in TERMINAL:  # 已被 cancel
                self._events[job.id].set()
                return
            job.state = JobState.RUNNING
            job.started_at = asyncio.get_running_loop().time()
            try:
                job.result = await asyncio.to_thread(self._handlers[job.kind], job.id, job.payload)
                job.state = JobState.DONE
            except Exception as e:
                log.exception("job %s failed", job.id)
                job.error = str(e)
                job.state = JobState.FAILED
            job.finished_at = asyncio.get_running_loop().time()
            self._events[job.id].set()
            self._prune_finished()

    def get(self, job_id: str) -> Job:
        return self._jobs[job_id]

    def cancel(self, job_id: str) -> bool:
        """取消未终态的 job；返回是否生效。"""
        job = self._jobs[job_id]
        if job.state in TERMINAL:
            return False
        job.state = JobState.CANCELLED
        task = self._tasks.pop(job_id, None)
        if task is not None:
            task.cancel()
        event = self._events.get(job_id)
        if event is not None:
            event.set()
        return True

    async def await_result(self, job_id: str, timeout_s: float = 7200) -> Any:
        job = await self._ensure_started(job_id)
        try:
            await asyncio.wait_for(self._events[job_id].wait(), timeout=timeout_s)
        except asyncio.TimeoutError:
            job.state = JobState.TIMEOUT
            job.error = f"job timeout after {timeout_s}s"
            raise JobFailedError(job) from None
        if job.state is not JobState.DONE:
            raise JobFailedError(job)
        return job.result

    def _prune_finished(self, keep: int = MAX_FINISHED_JOBS) -> None:
        finished = [j for j in self._jobs.values() if j.state in TERMINAL]
        if len(finished) <= keep:
            return
        for j in finished[: len(finished) - keep]:
            self._jobs.pop(j.id, None)
            self._events.pop(j.id, None)

    def release(self, job_id: str) -> None:
        """清除已终态 job 的记录，释放内存。"""
        job = self._jobs.get(job_id)
        if job is not None and job.state not in TERMINAL:
            raise RuntimeError(f"job {job_id} still {job.state.value}")
        self._jobs.pop(job_id, None)
        self._events.pop(job_id, None)

    def snapshot(self) -> list[dict]:
        return [
            {
                "id": j.id,
                "kind": j.kind,
                "state": j.state.value,
                "duration_s": j.duration_s,
                "error": j.error,
            }
            for j in self._jobs.values()
        ]

    def _run_sim(self, job_id: str, payload: dict) -> dict:
        netlist = validate_netlist(payload.get("netlist", ""))
        return run_ngspice(netlist, timeout=payload.get("timeout_s"))

    def _parse_log(self, job_id: str, payload: dict) -> dict:
        from ..tools.parsers.log_parser import parse_sim_log

        return parse_sim_log(payload.get("log_text", ""))
