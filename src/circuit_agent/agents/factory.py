"""AgentFactory 声明式构建（M-A1）：spec dict → Agent 实例。

两类模板：
- class 模板：{"name": "knowledge2", "class": "knowledge"} → 复用内置 Agent 类；
- prompt 模板：{"name": "spec_qa", "system_prompt": "...", "tools": ["check_spec"]}
  → GenericAgent（LLM + function-calling 工具会话）。

新 Agent 十行配置即可注册并跑通（无需改任何源码），对应"智能体构建平台"。
"""
from __future__ import annotations

from ..agents.base import BaseAgent
from ..agents.debugger import DebugAgent
from ..agents.generic import GenericAgent
from ..agents.knowledge import KnowledgeAgent
from ..agents.reviewer import ReviewerAgent
from ..agents.simulation import SimulationAgent

CLASS_TEMPLATES: dict[str, type] = {
    "knowledge": KnowledgeAgent,
    "debug": DebugAgent,
    "review": ReviewerAgent,
}


class AgentSpecError(ValueError):
    """声明式配置不合法。"""


class AgentFactory:
    def __init__(self, llm, tools, memory, jobs=None):
        self.llm = llm
        self.tools = tools
        self.memory = memory
        self.jobs = jobs  # simulation 模板需要（仿真队列）
        self.registry: dict[str, dict] = {}  # name → spec（已注册声明）

    def build(self, spec: dict) -> BaseAgent:
        """按 spec 构建 Agent 实例（不登记；注册走 register()）。"""
        name = str(spec.get("name") or "").strip()
        if not name or not name.replace("_", "").isalnum() or not name.replace("_", "").isascii():
            raise AgentSpecError(f"invalid agent name: {name!r}（字母数字下划线）")
        cls = spec.get("class")
        if cls:
            if cls == "simulation":
                if self.jobs is None:
                    raise AgentSpecError("simulation template requires jobs queue")
                agent = SimulationAgent(self.llm, self.tools, self.memory, self.jobs)
            else:
                klass = CLASS_TEMPLATES.get(str(cls))
                if klass is None:
                    raise AgentSpecError(f"unknown class template: {cls!r}（可选: {[*CLASS_TEMPLATES, 'simulation']}）")
                agent = klass(self.llm, self.tools, self.memory)
            agent.name = name
            return agent
        prompt = spec.get("system_prompt")
        if not prompt:
            raise AgentSpecError("spec 需要 class 或 system_prompt 之一")
        tool_names = list(spec.get("tools") or []) or None
        if tool_names:
            known = {s["name"] for s in self.tools.schemas()}
            missing = [n for n in tool_names if n not in known]
            if missing:
                raise AgentSpecError(f"tools not registered: {missing}")
        return GenericAgent(
            name, self.llm, self.tools, self.memory,
            system_prompt=str(prompt),
            tool_names=tool_names,
            max_rounds=int(spec.get("max_rounds") or 5),
        )

    def register(self, spec: dict) -> BaseAgent:
        """构建并登记（重复 name 覆盖旧实例——模板热更新）。"""
        agent = self.build(spec)
        self.registry[agent.name] = dict(spec)
        return agent
