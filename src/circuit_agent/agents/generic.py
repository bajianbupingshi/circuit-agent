"""声明式通用 Agent（M-A1）：AgentFactory 模板的运行时载体。

由 spec（name/system_prompt/tools/max_rounds）构建：run() 经 ToolCallSession
走 function-calling 循环（M-B1 协议：schema 校验 + 审计 + 结果回填）。
"""
from __future__ import annotations

import asyncio
import json

from ..tools.protocol import ToolCallSession
from .base import BaseAgent

_CONTEXT_CHARS = 2000


class GenericAgent(BaseAgent):
    def __init__(self, name: str, llm, tools, memory, system_prompt: str,
                 tool_names: list[str] | None = None, max_rounds: int = 5):
        super().__init__(llm, tools, memory)
        self.name = name
        self.system_prompt = system_prompt
        self.tool_names = tool_names
        self.max_rounds = max_rounds

    async def run(self, step, context: dict):
        session = ToolCallSession(
            self.llm, self.tools, self.system_prompt,
            max_rounds=self.max_rounds, tool_names=self.tool_names,
        )
        user = json.dumps(context or {}, ensure_ascii=False, default=str)[:_CONTEXT_CHARS]
        text = await asyncio.to_thread(session.run, f"步骤: {step.description}\n上下文: {user}")
        return {"agent": self.name, "output": text, "tool_attempts": session.attempts}
