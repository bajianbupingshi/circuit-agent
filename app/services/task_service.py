"""TaskService：任务状态机 + 审批闭环 + 事件分发（SSE 数据源）。

职责（docs/design_full_agent.md §3.3）：
- 规划：自行调 planner（PlanError 重试 2 次），经 _StaticPlan 交给 Executor，
  避免二次规划；LLM 调用走 to_thread 不阻塞事件循环；
- 审批：纯规则求值（step.agent == "simulation" 且开关开启），LLM 不参与流程控制；
- 事件：每任务订阅者队列 + 进程内 backlog（断线重连由前端重拉详情+重订阅，无 DB 重放）；
- 持久化：tasks/steps 表；仿真产物写 data/runs/{task_id}/。
"""
from __future__ import annotations

import asyncio
import json
import logging
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from circuit_agent.config import get_settings
from circuit_agent.orchestration.executor import ApprovalRejected, Executor
from circuit_agent.orchestration.planner import PlanError, PlanStep
from circuit_agent.tools.registry import ToolCallRecord, set_current_task

log = logging.getLogger("app.task_service")

_TERMINAL = {"done", "failed", "cancelled"}
_BACKLOG_CAP = 500


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _summarize(value, limit: int = 400) -> object:
    """事件/结果摘要：长字符串截断，dict 递归截断（SSE token 控制）。"""
    if isinstance(value, str):
        return value if len(value) <= limit else value[:limit] + "…"
    if isinstance(value, dict):
        return {k: _summarize(v, limit) for k, v in value.items()}
    if isinstance(value, list):
        return [_summarize(v, limit) for v in value[:20]]
    return value


class _StaticPlan:
    """把已生成的计划喂给 Executor（Executor 接口要求 planner 对象）。"""

    def __init__(self, steps: list[PlanStep]):
        self._steps = steps

    def plan(self, task: str, context: dict | None = None) -> list[PlanStep]:
        return list(self._steps)


@dataclass
class _ApprovalWait:
    event: asyncio.Event = field(default_factory=asyncio.Event)
    decision: str | None = None  # "approved" / "rejected"
    reason: str = ""


class TaskService:
    def __init__(self, db, planner, agents, runs_root: str | Path, approval_on_simulate: bool = True,
                 session=None, factory=None):
        self.db = db
        self.planner = planner
        self.agents = agents
        self.runs_root = Path(runs_root)
        self.approval_on_simulate = approval_on_simulate
        self.session = session  # SessionMemory（M-B3）：None 时行为与旧版一致
        self.factory = factory  # AgentFactory（M-A1）：None 时不可动态注册
        self._subscribers: dict[str, list[asyncio.Queue]] = {}
        self._backlog: dict[str, list[dict]] = {}
        self._approvals: dict[str, _ApprovalWait] = {}
        self._tasks: dict[str, asyncio.Task] = {}

    # ------------------------------------------------------------- M-A1 注册
    def register_agent(self, spec: dict) -> str:
        """动态注册新 Agent：工厂构建 → agents 表 + planner 白名单扩展。"""
        if self.factory is None:
            raise RuntimeError("agent factory not configured")
        agent = self.factory.register(spec)
        self.agents[agent.name] = agent
        self.planner.allowed_agents.add(agent.name)
        log.info("agent registered: %s (templates: %s)", agent.name, list(self.factory.registry))
        return agent.name

    def list_agents(self) -> list[dict]:
        builtin = sorted(self.agents.keys())
        custom = [
            {"name": name, "spec": spec}
            for name, spec in sorted((self.factory.registry.items() if self.factory else {}))
        ]
        return [{"name": n, "source": "builtin"} for n in builtin] + [
            {"name": c["name"], "source": "registered", "spec": c["spec"]} for c in custom
        ]

    # ---------------------------------------------------------------- 任务
    def create_task(self, user_request: str, project_id: str = "default") -> str:
        task_id = uuid.uuid4().hex[:12]
        self.db.execute(
            "INSERT INTO tasks(id, user_request, status, created_at) VALUES(?,?,?,?)",
            (task_id, user_request, "pending", _now()),
        )
        self._subscribers[task_id] = []
        self._backlog[task_id] = []
        self.runs_root.joinpath(task_id).mkdir(parents=True, exist_ok=True)
        self._tasks[task_id] = asyncio.create_task(self._run(task_id, user_request, project_id))
        return task_id

    async def _run(self, task_id: str, user_request: str, project_id: str = "default") -> None:
        set_current_task(task_id)  # 工具调用审计归属本任务（随 await 链传播）
        try:
            self._set_status(task_id, "running")
            steps = await self._plan_with_retry(task_id, user_request, project_id)
            self._insert_steps(task_id, steps)
            self._publish(task_id, "plan", {"steps": [
                {"seq": i, "name": s.name, "agent": s.agent, "depends": s.depends}
                for i, s in enumerate(steps)
            ]})
            executor = Executor(
                _StaticPlan(steps), self.agents, max_retries=2, retry_backoff_s=1.0,
                on_step_start=self._make_on_step_start(task_id),
                on_step_end=self._make_on_step_end(task_id),
                approval_gate=self._make_gate(task_id),
                replanner=self.planner, max_replans=2,
                on_replan=self._make_on_replan(task_id),
            )
            result = await executor.run(user_request)
        except asyncio.CancelledError:
            self._set_status(task_id, "cancelled")
            self._publish(task_id, "task_cancelled", {"task_id": task_id})
            return
        except Exception as e:  # 规划失败等意外错误
            log.exception("task %s crashed", task_id)
            self._finish(task_id, "failed", error=str(e), publish_type="task_failed", payload={"error": str(e)})
            return

        if result.ok:
            summary = {
                "ok": True,
                "steps": [
                    {"name": s.name, "status": s.status, "result": _summarize(s.result)}
                    for s in result.step_results
                ],
            }
            self._record_facts(project_id, user_request, result)
            self._finish(task_id, "done", result_json=json.dumps(summary, ensure_ascii=False),
                         publish_type="task_done", payload=summary)
        else:
            self._finish(task_id, "failed", error=result.error,
                         publish_type="task_failed", payload={"error": result.error})

    def _record_facts(self, project_id: str, user_request: str, result) -> None:
        """M-B3：任务成功后把步骤结论写入会话工作记忆（供同项目二次提问复用）。"""
        if self.session is None:
            return
        for s in result.step_results:
            if s.status == "done":
                self.session.record(project_id, user_request, s.name, _summarize(s.result, 400))

    async def _plan_with_retry(self, task_id: str, user_request: str,
                               project_id: str = "default") -> list[PlanStep]:
        """PlanError 重试 2 次（共 3 次尝试），LLM 原始输出随异常信息入库。"""
        # M-B3：同项目已答事实注入规划上下文（二次提问不重复问已答信息）
        context = None
        if self.session is not None:
            known = self.session.context_for(project_id)
            if known:
                context = {"project": project_id, "已答事实": known}
        last_err: Exception | None = None
        for attempt in range(3):
            try:
                return await asyncio.to_thread(self.planner.plan, user_request, context)
            except PlanError as e:
                last_err = e
                log.warning("plan attempt %s failed: %s", attempt + 1, e)
        raise RuntimeError(f"planning failed after 3 attempts: {last_err}") from last_err

    # -------------------------------------------------------------- 审批
    def approve(self, task_id: str) -> bool:
        return self._decide(task_id, "approved")

    def reject(self, task_id: str, reason: str = "") -> bool:
        return self._decide(task_id, "rejected", reason)

    def _decide(self, task_id: str, decision: str, reason: str = "") -> bool:
        wait = self._approvals.get(task_id)
        if wait is None or wait.decision is not None:
            return False
        wait.decision = decision
        wait.reason = reason
        wait.event.set()
        if decision == "approved":
            self._set_status(task_id, "running")
        self._publish(task_id, "approval_decided", {"decision": decision, "reason": reason})
        return True

    def _make_gate(self, task_id: str):
        def gate(step: PlanStep):
            if not self.approval_on_simulate or step.agent != "simulation":
                return None

            async def wait_approval() -> bool:
                self._set_status(task_id, "waiting_approval")
                self._publish(task_id, "approval_required", {
                    "step": step.name, "description": step.description,
                    "task_id": task_id,
                })
                wait = self._approvals[task_id] = _ApprovalWait()
                await wait.event.wait()
                if wait.decision != "approved":
                    raise ApprovalRejected(wait.reason or "no reason given")
                return True

            return wait_approval()

        return gate

    # ------------------------------------------------------------- 钩子
    def _make_on_step_start(self, task_id: str):
        async def on_step_start(step: PlanStep, done: dict) -> None:
            seq = self._step_seq(task_id, step.name)
            self.db.execute(
                "UPDATE steps SET status=?, started_at=? WHERE task_id=? AND seq=?",
                ("running", _now(), task_id, seq),
            )
            self._publish(task_id, "step_start", {"seq": seq, "name": step.name, "agent": step.agent})

        return on_step_start

    def _make_on_step_end(self, task_id: str):
        async def on_step_end(step: PlanStep, done: dict) -> None:
            seq = self._step_seq(task_id, step.name)
            output = json.dumps(_summarize(step.result), ensure_ascii=False, default=str) if step.result is not None else None
            self.db.execute(
                "UPDATE steps SET status=?, output_json=?, error=?, finished_at=? WHERE task_id=? AND seq=?",
                (step.status, output, step.error, _now(), task_id, seq),
            )
            self._write_artifacts(task_id, step)
            self._publish(task_id, "step_end", {
                "seq": seq, "name": step.name, "agent": step.agent,
                "status": step.status, "result": _summarize(step.result),
            })

        return on_step_end

    def _make_on_replan(self, task_id: str):
        """重规划落库：新步骤追加行（seq 续接），广播事件（失败步骤保留 failed 状态）。"""
        async def on_replan(new_steps: list[PlanStep], failures: list[dict], replan_no: int) -> None:
            start = (self.db.query_one("SELECT MAX(seq) AS m FROM steps WHERE task_id=?", (task_id,)) or {}).get("m")
            seq = (start + 1) if start is not None else 0
            rows = []
            for s in new_steps:
                self.db.execute(
                    "INSERT INTO steps(task_id, seq, name, status) VALUES(?,?,?,?)",
                    (task_id, seq, s.name, "pending"),
                )
                rows.append({"seq": seq, "name": s.name, "agent": s.agent, "depends": s.depends})
                seq += 1
            self._publish(task_id, "replan", {"replan_no": replan_no, "failed": failures, "new_steps": rows})

        return on_replan

    def _write_artifacts(self, task_id: str, step: PlanStep) -> None:
        """仿真类步骤产物落盘到 data/runs/{task_id}/（网表日志供前端展示/排查）。"""
        if step.agent != "simulation" or not isinstance(step.result, dict):
            return
        run_dir = self.runs_root / task_id
        safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in step.name)
        for key in ("stdout", "stderr", "log"):
            text = step.result.get(key)
            if text:
                run_dir.joinpath(f"{safe}.{key}.txt").write_text(text, encoding="utf-8")

    # ------------------------------------------------------------- 查询
    def list_tasks(self, status: str | None = None) -> list[dict]:
        sql = "SELECT id, user_request, status, error, created_at, finished_at FROM tasks"
        rows = self.db.query(sql + (" WHERE status=?" if status else "") + " ORDER BY created_at DESC LIMIT 200",
                             (status,) if status else ())
        for r in rows:
            r["waiting_approval"] = r["status"] == "waiting_approval"
        return rows

    def get_task(self, task_id: str) -> dict | None:
        task = self.db.query_one("SELECT * FROM tasks WHERE id=?", (task_id,))
        if task is None:
            return None
        steps = self.db.query(
            "SELECT seq, name, status, output_json, error, started_at, finished_at"
            " FROM steps WHERE task_id=? ORDER BY seq", (task_id,)
        )
        for s in steps:
            s["output"] = json.loads(s.pop("output_json")) if s["output_json"] else None
        task["steps"] = steps
        task["waiting_approval"] = task["status"] == "waiting_approval"
        return task

    def cancel(self, task_id: str) -> bool:
        handle = self._tasks.get(task_id)
        if handle is None or handle.done():
            return False
        self._approvals.pop(task_id, None)
        handle.cancel()
        return True

    # ------------------------------------------------------------- 事件
    def subscribe(self, task_id: str) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue()
        for ev in self._backlog.get(task_id, []):
            q.put_nowait(ev)
        self._subscribers.setdefault(task_id, []).append(q)
        return q

    def unsubscribe(self, task_id: str, q: asyncio.Queue) -> None:
        queues = self._subscribers.get(task_id, [])
        if q in queues:
            queues.remove(q)

    def _publish(self, task_id: str, ev_type: str, payload: dict) -> None:
        event = {"type": ev_type, "ts": _now(), **payload}
        backlog = self._backlog.setdefault(task_id, [])
        backlog.append(event)
        if len(backlog) > _BACKLOG_CAP:
            del backlog[: len(backlog) - _BACKLOG_CAP]
        for q in self._subscribers.get(task_id, []):
            q.put_nowait(event)

    # ------------------------------------------------------------- 内部
    def _set_status(self, task_id: str, status: str) -> None:
        self.db.execute("UPDATE tasks SET status=? WHERE id=?", (status, task_id))

    def _finish(self, task_id: str, status: str, result_json: str | None = None,
                error: str | None = None, publish_type: str = "", payload: dict | None = None) -> None:
        self.db.execute(
            "UPDATE tasks SET status=?, result_json=?, error=?, finished_at=? WHERE id=?",
            (status, result_json, error, _now(), task_id),
        )
        self._approvals.pop(task_id, None)
        self._tasks.pop(task_id, None)
        if publish_type:
            self._publish(task_id, publish_type, payload or {"task_id": task_id, **({"error": error} if error else {})})

    def _insert_steps(self, task_id: str, steps: list[PlanStep]) -> None:
        for seq, s in enumerate(steps):
            self.db.execute(
                "INSERT INTO steps(task_id, seq, name, status) VALUES(?,?,?,?)",
                (task_id, seq, s.name, "pending"),
            )

    def _step_seq(self, task_id: str, name: str) -> int:
        # 重规划可能产出与失败步骤同名的步骤：取最新一行（ORDER BY seq DESC）
        row = self.db.query_one(
            "SELECT seq FROM steps WHERE task_id=? AND name=? ORDER BY seq DESC LIMIT 1", (task_id, name)
        )
        if row is None:
            raise RuntimeError(f"step {name} not persisted for task {task_id}")
        return row["seq"]


def _db_tool_call_recorder(db) -> "callable":
    """工具调用审计 → tool_calls 表（migration 002）。"""
    def recorder(rec: ToolCallRecord) -> None:
        db.execute(
            "INSERT INTO tool_calls(task_id, tool, args_json, ok, latency_ms, result_summary, error, created_at)"
            " VALUES(?,?,?,?,?,?,?,?)",
            (*rec.to_row(), _now()),
        )
    return recorder


def build_task_service(db, runs_root: str | Path | None = None, approval_on_simulate: bool | None = None) -> TaskService:
    """生产装配：复用 cli.build_components 的接线（gateway/agents/planner 均为真实组件）。"""
    from circuit_agent.agents.factory import AgentFactory
    from circuit_agent.cli import build_components
    from circuit_agent.memory.session import SessionMemory

    _gateway, tools, _memory, jobs, agents, planner = build_components()
    tools.recorder = _db_tool_call_recorder(db)  # M-B1: 协议化调用全量入库
    settings = get_settings()
    root = Path(runs_root) if runs_root else Path("data") / "runs"
    if approval_on_simulate is None:
        approval_on_simulate = settings.approval_on_simulate
    svc = TaskService(db, planner, agents, root, approval_on_simulate,
                      session=SessionMemory(),  # M-B3: 会话工作记忆
                      factory=AgentFactory(_gateway, tools, _memory, jobs))  # M-A1: 声明式注册
    svc.gateway = _gateway  # 网关统计/成本报表（M-A3）经 app.state.gateway 暴露
    return svc
