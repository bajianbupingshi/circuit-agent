"""执行器：plan-execute-verify 循环，含 DAG 波次并行、退避重试与失败重规划。

M2 扩展（回调注入，默认 None 时行为与旧版一致）：
- on_step_start / on_step_end: step 边界事件发射（进度/审计）
- approval_gate: (step) -> Awaitable | None；返回 awaitable 则先挂起等审批，
  审批驳回抛 ApprovalRejected → 任务立即终止（不走重试）

下一阶段扩展（design_next_phase.md M-B2/M-B4）：
- 波次并行：依赖就绪的步骤并发执行（无依赖步骤同波 gather），
  并发度受各 Agent 内部资源约束（如仿真走 JobQueue 信号量）；
- 失败重规划：步骤重试耗尽后不再立即终止，改为调用 replanner 修订剩余计划
  （上限 max_replans 次，含已完成步骤摘要与失败诊断——诊断回流闭环）；
- on_replan: 重规划发生时回调（TaskService 持久化新步骤并广播事件）。
"""
from __future__ import annotations

import asyncio
import logging
from collections import deque
from dataclasses import dataclass, field
from typing import Awaitable, Callable

from .planner import PlanStep

log = logging.getLogger("circuit_agent.orchestration")

_DIGEST_LIMIT = 600


class ApprovalRejected(RuntimeError):
    """人工审批驳回：任务终止，不进入重试。"""


@dataclass
class ExecutionResult:
    step_results: list[PlanStep] = field(default_factory=list)
    ok: bool = True
    error: str | None = None
    replans: int = 0


def _digest(value, limit: int = _DIGEST_LIMIT) -> str:
    """结果 → 简短文本摘要（重规划上下文与事件展示用）。"""
    if isinstance(value, str):
        return value[:limit]
    return str(value)[:limit]


class Executor:
    def __init__(
        self,
        planner,
        agents: dict[str, object],
        max_retries: int = 2,
        retry_backoff_s: float = 1.0,
        on_step_start: Callable[[PlanStep, dict], Awaitable[None]] | None = None,
        on_step_end: Callable[[PlanStep, dict], Awaitable[None]] | None = None,
        approval_gate: Callable[[PlanStep], Awaitable[bool] | None] | None = None,
        replanner=None,
        max_replans: int = 2,
        on_replan: Callable[[list[PlanStep], list[dict], int], Awaitable[None]] | None = None,
    ):
        self.planner = planner
        self.agents = agents
        self.max_retries = max_retries
        self.retry_backoff_s = retry_backoff_s
        self.on_step_start = on_step_start
        self.on_step_end = on_step_end
        self.approval_gate = approval_gate
        self.replanner = replanner
        self.max_replans = max_replans
        self.on_replan = on_replan

    @staticmethod
    def _toposort(steps: list[PlanStep], known: set[str] | None = None) -> list[PlanStep]:
        """Kahn 拓扑排序：容忍乱序依赖，检测环与未知依赖。

        known: 外部已完成的步骤名（重规划产出的新步骤可依赖它们）。
        """
        by_name: dict[str, PlanStep] = {}
        for s in steps:
            if s.name in by_name:
                raise RuntimeError(f"duplicate step name: {s.name}")
            by_name[s.name] = s
        known = known or set()
        indeg = {s.name: 0 for s in steps}
        dependents: dict[str, list[str]] = {s.name: [] for s in steps}
        for s in steps:
            for d in s.depends:
                if d not in by_name and d not in known:
                    raise RuntimeError(f"step {s.name!r} depends on unknown step {d!r}")
                if d in by_name:  # 依赖 known 中的已完成步骤视为已满足
                    indeg[s.name] += 1
                    dependents[d].append(s.name)
        ready = deque(n for n, d in indeg.items() if d == 0)
        ordered: list[PlanStep] = []
        while ready:
            n = ready.popleft()
            ordered.append(by_name[n])
            for m in dependents[n]:
                indeg[m] -= 1
                if indeg[m] == 0:
                    ready.append(m)
        if len(ordered) != len(steps):
            cyclic = sorted(n for n, d in indeg.items() if d > 0)
            raise RuntimeError(f"dependency cycle among steps: {cyclic}")
        return ordered

    async def run(self, task: str, context: dict | None = None) -> ExecutionResult:
        steps = self._toposort(self.planner.plan(task, context))
        done: dict[str, object] = {}
        executed: list[PlanStep] = []
        pending = list(steps)
        replans = 0

        while pending:
            ready = [s for s in pending if all(d in done for d in s.depends)]
            if not ready:
                # 剩余步骤全部依赖未完成步骤（重规划产物异常）：防御性终止
                err = f"no runnable steps remain: {[s.name for s in pending]}"
                return ExecutionResult(executed + pending, ok=False, error=err, replans=replans)

            # 审批门顺序通过（一次一个审批，避免并发审批竞态），随后整波并行执行
            for step in ready:
                if self.approval_gate is None:
                    continue
                gate = self.approval_gate(step)
                if gate is None:
                    continue
                try:
                    await gate
                except ApprovalRejected as e:
                    step.status = "rejected"
                    step.error = str(e)
                    log.info("step %s rejected by approval: %s", step.name, e)
                    return ExecutionResult(
                        executed + pending, ok=False,
                        error=f"approval rejected at {step.name}: {e}", replans=replans,
                    )

            wave_ok = await asyncio.gather(*(self._run_step(s, done) for s in ready))
            executed.extend(ready)
            succeeded = {s.name for s, ok in zip(ready, wave_ok) if ok}
            failed = [s for s, ok in zip(ready, wave_ok) if not ok]
            pending = [s for s in pending if s.name not in succeeded]

            if not failed:
                continue

            # 步骤失败（重试已耗尽）：重规划修订剩余计划，或终止
            if self.replanner is not None and replans < self.max_replans:
                replans += 1
                done_summary = {s.name: _digest(s.result) for s in executed if s.status == "done"}
                failures = [
                    {"name": s.name, "agent": s.agent, "description": s.description, "error": s.error or ""}
                    for s in failed
                ]
                failed_names = {s.name for s in failed}
                remaining = [
                    {"name": s.name, "type": s.type, "agent": s.agent,
                     "description": s.description, "depends": s.depends}
                    for s in pending if s.name not in failed_names
                ]
                try:
                    new_steps = await asyncio.to_thread(
                        self.replanner.replan, task, done_summary, failures, remaining
                    )
                    if not new_steps:
                        # 空计划 = 无法修复：不得静默判成功
                        err = "; ".join(f"{s.name}: {s.error}" for s in failed)
                        return ExecutionResult(executed + pending, ok=False, error=err, replans=replans)
                    pending = self._toposort(new_steps, known=set(done))
                except Exception as e:
                    log.exception("replan #%s failed: %s", replans, e)
                    err = "; ".join(f"{s.name}: {s.error}" for s in failed)
                    return ExecutionResult(executed + pending, ok=False, error=err, replans=replans)
                log.info("replan #%s: %s new steps after failures %s",
                         replans, len(pending), [f["name"] for f in failures])
                if self.on_replan is not None:
                    await self.on_replan(pending, failures, replans)
                continue

            err = "; ".join(f"{s.name}: {s.error}" for s in failed)
            return ExecutionResult(executed + pending, ok=False, error=err, replans=replans)

        return ExecutionResult(executed, ok=True, replans=replans)

    async def _run_step(self, step: PlanStep, done: dict[str, object]) -> bool:
        """单步执行（含重试与钩子）。失败不抛异常，返回 False 交由上层重规划。"""
        if self.on_step_start is not None:
            await self.on_step_start(step, done)
        delay = self.retry_backoff_s
        for attempt in range(self.max_retries + 1):
            try:
                step.result = await self._execute(step, done)
                step.status = "done"
                step.error = None
                done[step.name] = step.result
                break
            except Exception as e:
                step.status = "failed"
                step.error = str(e)
                if attempt == self.max_retries:
                    log.exception("step %s failed after %s attempts", step.name, attempt + 1)
                    if self.on_step_end is not None:
                        await self.on_step_end(step, done)
                    return False
                log.warning(
                    "step %s attempt %s failed: %s (retry in %.1fs)",
                    step.name, attempt, e, delay,
                )
                await asyncio.sleep(delay)
                delay = min(delay * 2, 10.0)
        if self.on_step_end is not None:
            await self.on_step_end(step, done)
        return True

    async def _execute(self, step: PlanStep, done: dict[str, object]) -> object:
        agent = self.agents.get(step.agent)
        if agent is None:
            raise RuntimeError(f"no agent registered: {step.agent}")
        method = getattr(agent, "run", None)
        if method is None:
            raise RuntimeError(f"agent {step.agent} has no run()")
        if asyncio.iscoroutinefunction(method):
            return await method(step, done)
        return method(step, done)
