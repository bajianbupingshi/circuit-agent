"""BaseAgent：统一的工具注册、记忆、执行接口。"""
from __future__ import annotations

import logging
from typing import Any, Callable

from ..gateway.llm import LLMClient
from ..memory.store import MemoryStore
from ..tools.registry import ToolRegistry

log = logging.getLogger("circuit_agent.agents")


class BaseAgent:
    name = "base"

    def __init__(self, llm: LLMClient, tools: ToolRegistry, memory: MemoryStore):
        self.llm = llm
        self.tools = tools
        self.memory = memory

    def register_tool(self, name: str, fn: Callable, description: str = "") -> None:
        self.tools.register(name, fn, description)

    def tool_call(self, name: str, **kwargs) -> Any:
        return self.tools.invoke(name, **kwargs)

    async def run(self, step, context: dict) -> Any:
        raise NotImplementedError

