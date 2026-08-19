"""仿真执行 Agent：生成网表/测试台并调度仿真任务。"""
from __future__ import annotations

from ..jobs.queue import JobQueue
from ..tools.eda.ngspice import validate_netlist
from .base import BaseAgent

TESTBENCH_PROMPT = """你是仿真测试台工程师。根据以下设计信息，生成 SPICE 测试台网表。
- 必须包含 电源、地、激励源、测量指令（.tran/.ac/.op/.meas）
- 若提供了步骤说明/历史失败信息，必须针对性规避（不得重复同样错误）
- 输出纯网表文本，不要解释。"""


class SimulationAgent(BaseAgent):
    name = "simulation"

    def __init__(self, llm, tools, memory, jobs: JobQueue):
        super().__init__(llm, tools, memory)
        self.jobs = jobs

    async def run(self, step, context: dict):
        spec = context.get("spec") or context.get("payload", {}).get("spec", "")
        netlist = context.get("netlist")
        if not netlist:
            # 诊断回流：step.description 携带规划器/重规划器的意图与历史失败信息
            resp = self.llm.complete(
                [
                    {"role": "system", "content": TESTBENCH_PROMPT},
                    {"role": "user", "content": f"设计规格:\n{spec}\n\n步骤说明:\n{step.description}"},
                ]
            )
            netlist = resp.text
        # 提交前即校验：危险网表快速失败，而非进入队列后才以 FAILED 终态暴露
        netlist = validate_netlist(netlist)
        job_id = self.jobs.submit("run_sim", {"netlist": netlist, "name": step.name})
        out = await self.jobs.await_result(job_id, timeout_s=7200)
        # 仿真器非零退出 = 步骤失败（触发重试/重规划）；静默返回 rc≠0 的结果
        # 会让"网表错误 → 自愈"链路永远不触发
        if out.get("rc", -1) != 0:
            tail = (out.get("stderr") or out.get("log") or "")[-400:]
            raise RuntimeError(f"ngspice rc={out['rc']} at step {step.name}: {tail}")
        return out
