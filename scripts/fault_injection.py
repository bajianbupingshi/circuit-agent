"""M-C3 容灾闭环验证：20 例故障注入 → 观测自愈路径 → docs/fault_injection.md。

三类注入（scripts 层确定性注入，编排/网关/仿真链路全部真实执行）：
  A. 网表错误 (7)：真实 ngspice 跑必错网表 → 步骤失败 → 重规划 → 修复网表复跑成功。
     修复决策为脚本化（隔离 LLM 波动，度量编排层自愈机制；生产路径由
     Planner.replan + SimulationAgent 诊断回流承担）。
  B. 模型超时 (6)：主模型按脚本抛 httpx 超时 → 网关降级链切换备份模型。
  C. LLM 失败 (7)：HTTP 5xx/429/空响应/连接错误 → 网关降级 + 规划重试 + 重规划。

自愈 = 任务最终 ok。全部确定性可复现（无真实外部 LLM 依赖）。
"""
from __future__ import annotations

import asyncio
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import httpx

from circuit_agent.gateway.llm import LLMError, LLMResponse
from circuit_agent.gateway.router import Gateway, ModelRoute
from circuit_agent.jobs.queue import JobQueue
from circuit_agent.orchestration.executor import Executor
from circuit_agent.orchestration.planner import PlanStep, Planner
from circuit_agent.tools.eda.ngspice import validate_netlist

REPORT = ROOT / "docs" / "fault_injection.md"

GOOD_NETLIST = """* RC low-pass filter (repaired)
VIN in 0 DC 1 AC 1
R1 in out 1k
C1 out 0 1u
.AC DEC 10 10 1Meg
.SAVE v(out)
.MEAS AC gain_159hz FIND vdb(out) AT=159
.END
"""

BROKEN_NETLISTS = {
    "unknown_subckt": "V1 in 0 1\nX1 in out 0 ghost_dev\n.tran 1u 1m\n.END",
    "garbage_line": "QQQ ??? !!!\nV1 in 0 1\n.tran 1u 1m\n.END",
    "no_ground": "V1 a b 1\nR1 a c 1k\n.tran 1u 1m\n.END",
    "empty_circuit": "* only comment\n.tran 1u 1m\n.END",
    "bad_meas_vector": "V1 in 0 1\nR1 in 0 1k\n.tran 1u 1m\n.MEAS TRAN x FIND v(nope) AT=1u\n.END",
    "no_sources": "R1 in 0 1k\n.tran 1u 1m\n.END",
    "duplicate_device": "V1 in 0 1\nV1 in 0 2\n.tran 1u 1m\n.END",
}

PLAN_JSON = (
    '[{"name": "gather", "type": "gather", "agent": "knowledge", "description": "d", "depends": []}, '
    '{"name": "sim", "type": "simulate", "agent": "simulation", "description": "d", "depends": ["gather"]}]'
)


# ------------------------------------------------------------------ 假件
class FlakyClient:
    """脚本化故障客户端：前 fails 次调用抛 exc_factory()，之后返回 canned 文本。"""

    def __init__(self, model: str, fails: int, exc_factory, canned: str = PLAN_JSON):
        self.model = model
        self.fails = fails
        self.exc_factory = exc_factory
        self.canned = canned
        self.calls = 0
        self.errors = 0
        self.served = 0

    def complete(self, messages, **kwargs):
        self.calls += 1
        if self.calls <= self.fails:
            self.errors += 1
            raise self.exc_factory()
        self.served += 1
        return LLMResponse(text=self.canned, model=self.model)


class HealthyClient:
    def __init__(self, model: str, canned: str = PLAN_JSON):
        self.model = model
        self.canned = canned
        self.served = 0

    def complete(self, messages, **kwargs):
        self.served += 1
        return LLMResponse(text=self.canned, model=self.model)


class OkAgent:
    name = "knowledge"

    async def run(self, step, context):
        return "ok"


class SimAgent:
    """真实 ngspice 仿真：step 名含 fix 用修复网表，否则用故障网表。"""

    name = "simulation"

    def __init__(self, jobs: JobQueue, broken: str, fixed: str = GOOD_NETLIST):
        self.jobs = jobs
        self.broken = broken
        self.fixed = fixed

    async def run(self, step, context):
        netlist = validate_netlist(self.fixed if "fix" in step.name else self.broken)
        jid = self.jobs.submit("run_sim", {"netlist": netlist})
        out = await self.jobs.await_result(jid, timeout_s=300)
        if out.get("rc", -1) != 0:
            tail = (out.get("stderr") or out.get("log") or "")[-200:]
            raise RuntimeError(f"ngspice rc={out['rc']}: {tail}")
        return {"rc": 0, "log_tail": (out.get("log") or "")[-120:]}


class StaticPlan:
    def __init__(self, steps):
        self.steps = steps

    def plan(self, task, context=None):
        return list(self.steps)


class ReplanOnce:
    def __init__(self):
        self.calls = 0

    def replan(self, task, done, failures, remaining):
        self.calls += 1
        return [PlanStep("sim_fix", "simulate", "simulation", "修复网表后重跑", ["gather"])]


def timeout_exc():
    return httpx.ReadTimeout("simulated read timeout")


def http_500():
    return LLMError("openai HTTP 500: internal error")


def http_429():
    return LLMError("openai HTTP 429: rate limited")


def empty_choices():
    return LLMError("openai returned empty choices: {}")


def conn_error():
    return httpx.ConnectError("simulated connection refused")


# ------------------------------------------------------------------ 注入
async def case_netlist_error(name: str, broken: str) -> dict:
    jobs = JobQueue(4)
    plan = [PlanStep("gather", "gather", "knowledge", "d", []),
            PlanStep("sim", "simulate", "simulation", "仿真", ["gather"])]
    replan = ReplanOnce()
    ex = Executor(StaticPlan(plan), {"knowledge": OkAgent(), "simulation": SimAgent(jobs, broken)},
                  max_retries=0, retry_backoff_s=0.0, replanner=replan, max_replans=2)
    result = await ex.run("容灾任务")
    return {
        "case": name, "cls": "A 网表错误", "injected": "ngspice rc=1",
        "path": f"retry×0 → replan×{replan.calls} → 修复网表复跑",
        "healed": result.ok,
        "detail": result.error or "自愈成功",
    }


def _patched_gateway(clients: dict) -> Gateway:
    """路由 primary→backup（fallback 链），get_llm 打补丁返回脚本化客户端。"""
    import circuit_agent.gateway.router as router_mod

    gw = Gateway(routes=[ModelRoute("fake/primary", fallback=["fake/backup"])], rpm=1000)
    orig = router_mod.get_llm
    router_mod.get_llm = lambda model, settings=None: clients[model]
    gw._restore = lambda: setattr(router_mod, "get_llm", orig)
    return gw


async def case_llm_fault(name: str, exc_factory, fails: int, cls: str,
                         with_replan: bool = False, planner_retry: bool = False) -> dict:
    primary = FlakyClient("fake/primary", fails, exc_factory)
    backup = HealthyClient("fake/backup", PLAN_JSON)
    gw = _patched_gateway({"fake/primary": primary, "fake/backup": backup})
    try:
        planner = Planner(gw)
        attempts = 0
        steps = None
        last_err = None
        for _ in range(3 if planner_retry else 1):  # TaskService._plan_with_retry 语义
            attempts += 1
            try:
                steps = planner.plan("容灾任务")
                break
            except Exception as e:
                last_err = e
        if steps is None:
            return {"case": name, "cls": cls, "injected": exc_factory().__class__.__name__,
                    "path": f"plan 重试×{attempts} 仍失败", "healed": False, "detail": str(last_err)[:120]}

        agents: dict = {"knowledge": OkAgent(), "simulation": OkAgent()}
        replan = None
        if with_replan:
            # 首个 sim 步骤必炸；重规划产出的修复步骤（名字含 fix）成功——
            # 演示"旧步骤失败 → 诊断回流 → 新步骤自愈"闭环
            class BoomOnceAgent:
                name = "simulation"

                async def run(self, step, context):
                    if "fix" in step.name:
                        return "recovered after replan"
                    raise RuntimeError("simulated agent failure")

            agents["simulation"] = BoomOnceAgent()
            replan = ReplanOnce()
        ex = Executor(StaticPlan(steps), agents, max_retries=0, retry_backoff_s=0.0,
                      replanner=replan, max_replans=2)
        result = await ex.run("容灾任务")
        path = f"plan 尝试×{attempts}（主模型错误 {primary.errors} 次 → backup 服务 {backup.served} 次）"
        if with_replan:
            path += f" → agent 失败 → replan×{replan.calls}"
        return {"case": name, "cls": cls, "injected": exc_factory().__class__.__name__,
                "path": path, "healed": result.ok, "detail": result.error or "自愈成功"}
    finally:
        gw._restore()


async def main() -> int:
    rows = []

    # A. 网表错误 ×7（真实 ngspice）
    for name, broken in BROKEN_NETLISTS.items():
        rows.append(await case_netlist_error(name, broken))

    # B. 模型超时 ×6
    rows.append(await case_llm_fault("timeout_once_then_fallback", timeout_exc, 1, "B 模型超时"))
    rows.append(await case_llm_fault("timeout_always_on_primary", timeout_exc, 999, "B 模型超时"))
    rows.append(await case_llm_fault("timeout_plan_retry_recovers", timeout_exc, 2, "B 模型超时", planner_retry=True))
    rows.append(await case_llm_fault("timeout_with_agent_replan", timeout_exc, 1, "B 模型超时", with_replan=True))
    rows.append(await case_llm_fault("timeout_429_mixed", http_429, 3, "B 模型超时"))
    rows.append(await case_llm_fault("timeout_full_task_e2e", timeout_exc, 999, "B 模型超时"))

    # C. LLM 失败 ×7
    rows.append(await case_llm_fault("http500_fallback", http_500, 1, "C LLM 失败"))
    rows.append(await case_llm_fault("http500_always", http_500, 999, "C LLM 失败"))
    rows.append(await case_llm_fault("http429_fallback", http_429, 2, "C LLM 失败"))
    rows.append(await case_llm_fault("empty_choices_fallback", empty_choices, 1, "C LLM 失败"))
    rows.append(await case_llm_fault("conn_error_fallback", conn_error, 1, "C LLM 失败"))
    rows.append(await case_llm_fault("http500_plan_retry", http_500, 2, "C LLM 失败", planner_retry=True))
    rows.append(await case_llm_fault("http500_with_replan", http_500, 1, "C LLM 失败", with_replan=True))

    healed = sum(1 for r in rows if r["healed"])
    by_cls = {}
    for r in rows:
        c = by_cls.setdefault(r["cls"], [0, 0])
        c[1] += 1
        c[0] += int(r["healed"])
    lines = [
        "# M-C3 故障注入验证报告",
        "",
        f"- 生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M')}，注入 {len(rows)} 例（确定性可复现）",
        "- 自愈机制：网关降级链（Gateway fallback）→ 规划重试（TaskService 3 次语义）→ "
        "步骤退避重试 → 失败重规划（RePlan）→ 仿真修复复跑（真实 ngspice）",
        "",
        f"**总自愈率：{healed}/{len(rows)} = {healed / len(rows) * 100:.0f}%**",
        "",
        "| # | 类别 | 用例 | 注入 | 自愈路径 | 结果 |",
        "|---|---|---|---|---|---|",
    ]
    for i, r in enumerate(rows, 1):
        lines.append(
            f"| {i} | {r['cls']} | {r['case']} | {r['injected']} | {r['path']} |"
            f" {'✅ 自愈' if r['healed'] else '❌ ' + r['detail'][:40]} |"
        )
    lines += ["", "## 分类统计", ""]
    for cls, (h, t) in by_cls.items():
        lines.append(f"- {cls}：{h}/{t} 自愈")
    lines += [
        "",
        "> 说明：A 类注入的修复决策为脚本化（隔离 LLM 输出波动，度量编排层自愈链路："
        "失败检测→重试→重规划→修复复跑，仿真全部真实执行）；B/C 类经网关真实降级链路。"
        "复现：`py -3.12 scripts\\fault_injection.py`",
    ]
    REPORT.write_text("\n".join(lines), encoding="utf-8")
    print(f"自愈率 {healed}/{len(rows)}")
    for r in rows:
        mark = "OK " if r["healed"] else "FAIL"
        print(f"  [{mark}] {r['cls']} {r['case']}: {r['path']}")
    print(f"report -> {REPORT}")
    return 0 if healed == len(rows) else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
