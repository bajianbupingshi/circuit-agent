"""规划器：将用户任务分解为可执行步骤序列。"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from ..gateway.llm import LLMClient
from ..utils import JSONParseError, extract_json

PLAN_SYSTEM = """你是仿真电路领域任务规划器。把用户需求分解为可验证的执行步骤。
严格输出 JSON 数组，每项含: {{"name", "type", "agent", "description", "depends"}}
type 取值: gather(收集信息) | simulate(执行仿真) | analyze(分析结果) | verify(验证) | report(产出报告)
agent 取值: knowledge(查知识/理论) | simulation(生成网表并仿真) | debug(排错) | review(分析结果/验证/审阅/报告)
只输出 JSON，不要多余文字。"""

REPLAN_SYSTEM = """你是仿真电路领域任务规划器。此前的部分执行步骤失败，需要修订剩余计划。
已知信息：
- 已完成步骤及其结果摘要
- 失败步骤的描述与错误信息（修订计划必须针对失败原因：如网表错误应安排重新生成/修复，工具失败应安排替代路径）
- 尚未执行的旧计划步骤
严格输出 JSON 数组（修订后的剩余步骤），每项含: {{"name", "type", "agent", "description", "depends"}}
type 取值: gather | simulate | analyze | verify | report；agent 取值: knowledge | simulation | debug | review
depends 只能引用已完成步骤名或新计划内的步骤名（不得引用被替换的旧步骤）。
只输出 JSON，不要多余文字。"""

ALLOWED_TYPES = {"gather", "simulate", "analyze", "verify", "report"}
ALLOWED_AGENTS = {"knowledge", "simulation", "debug", "review"}
MAX_STEPS = 32


class PlanError(RuntimeError):
    """LLM 输出的计划不合法（解析失败/字段越界/依赖缺失）。"""


@dataclass
class PlanStep:
    name: str
    type: str
    agent: str
    description: str
    depends: list[str] = field(default_factory=list)
    status: str = "pending"
    result: Any = None
    error: str | None = None


class Planner:
    def __init__(self, llm: LLMClient, allowed_agents: set[str] | None = None):
        self.llm = llm
        # 动态注册的 Agent（M-A1 AgentFactory）经 allowed_agents 扩展白名单
        self.allowed_agents: set[str] = allowed_agents or set(ALLOWED_AGENTS)

    def _complete(self, task_type: str, messages: list[dict], **kwargs):
        """M-A3 任务路由：llm 为 Gateway 时按 task_type 选模型（plan→fast），否则直调。"""
        if hasattr(self.llm, "complete_for"):
            return self.llm.complete_for(task_type, messages, **kwargs)
        return self.llm.complete(messages, **kwargs)

    def plan(self, task: str, context: dict[str, Any] | None = None) -> list[PlanStep]:
        ctx = json.dumps(context or {}, ensure_ascii=False)
        resp = self._complete(
            "plan",
            [
                {"role": "system", "content": PLAN_SYSTEM},
                {"role": "user", "content": f"任务: {task}\n上下文: {ctx}"},
            ],
            max_tokens=2048,
        )
        return self._parse(resp.text)

    def replan(
        self,
        task: str,
        done: dict[str, str],
        failures: list[dict],
        remaining: list[dict],
    ) -> list[PlanStep]:
        """失败重规划：基于已完成摘要 + 失败诊断 + 剩余旧计划，产出修订后的剩余步骤。

        done: {步骤名: 结果摘要}；failures: [{name, agent, description, error}]；
        remaining: 旧计划尚未执行的步骤（将被新计划整体替换）。
        """
        payload = {
            "已完成步骤": done,
            "失败步骤": failures,
            "未执行的旧计划步骤": remaining,
        }
        # 重规划属错误恢复 → 路由强模型（M-A3）
        resp = self._complete(
            "debug",
            [
                {"role": "system", "content": REPLAN_SYSTEM},
                {"role": "user", "content": f"任务: {task}\n执行状态: {json.dumps(payload, ensure_ascii=False)}"},
            ],
            max_tokens=2048,
        )
        return self._parse(resp.text, known_names=set(done))

    def _parse(self, text: str, known_names: set[str] | None = None) -> list[PlanStep]:
        try:
            items = extract_json(text, kind="array")
        except JSONParseError as e:
            # 解析失败必须显式报错：静默把错误文本当仿真步骤会把垃圾输入送进 ngspice
            raise PlanError(f"planner cannot parse LLM output: {e}") from e
        if not isinstance(items, list) or not items:
            raise PlanError(f"plan is empty or not a list: {str(items)[:200]!r}")
        if len(items) > MAX_STEPS:
            raise PlanError(f"plan too large: {len(items)} steps (max {MAX_STEPS})")

        steps: list[PlanStep] = []
        names: set[str] = set()
        for i, it in enumerate(items):
            if not isinstance(it, dict):
                raise PlanError(f"step #{i} is not an object: {it!r}")
            name = str(it.get("name") or f"step{i}")
            if name in names:
                raise PlanError(f"duplicate step name: {name}")
            names.add(name)
            stype = str(it.get("type") or "analyze")
            agent = str(it.get("agent") or "simulation")
            if stype not in ALLOWED_TYPES:
                raise PlanError(f"invalid step type {stype!r} in step {name!r}")
            if agent not in self.allowed_agents:
                raise PlanError(f"invalid agent {agent!r} in step {name!r}")
            depends = it.get("depends") or []
            if not isinstance(depends, list) or not all(isinstance(d, str) for d in depends):
                raise PlanError(f"depends must be a list of step names in step {name!r}: {depends!r}")
            steps.append(PlanStep(name, stype, agent, str(it.get("description", "")), depends))

        known = known_names or set()
        for s in steps:
            for d in s.depends:
                if d not in names and d not in known:
                    raise PlanError(f"step {s.name!r} depends on unknown step {d!r}")
        return steps
