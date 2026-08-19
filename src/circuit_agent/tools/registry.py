"""工具注册表：Agent 可调用的确定性工具集合 + 调用审计（M-B1）。"""
from __future__ import annotations

import contextvars
import inspect
import logging
import time
from dataclasses import dataclass
from typing import Any, Callable

log = logging.getLogger("circuit_agent.tools")

# 当前任务上下文（TaskService 设置；工具调用审计按 task 归档）
_current_task_id: contextvars.ContextVar[str] = contextvars.ContextVar("current_task_id", default="")


def set_current_task(task_id: str) -> None:
    """把后续工具调用归属到指定任务（异步任务内调用，随 await 链传播）。"""
    _current_task_id.set(task_id)


def current_task_id() -> str:
    return _current_task_id.get()


@dataclass
class ToolCallRecord:
    """一次工具调用的审计记录（协议化调用全量入库，见 migration 002）。"""
    tool: str
    args: dict
    ok: bool
    latency_ms: float
    result_summary: str = ""
    error: str = ""
    task_id: str = ""

    def to_row(self) -> tuple:
        import json as _json

        return (
            self.task_id,
            self.tool,
            _json.dumps(self.args, ensure_ascii=False, default=str),
            int(self.ok),
            self.latency_ms,
            self.result_summary,
            self.error or None,
        )


@dataclass
class Tool:
    name: str
    fn: Callable
    description: str
    is_async: bool = False


# 注解 → JSON Schema 类型（tools.protocol 依赖此映射构造 function-calling 参数表）
_ANNOT_TO_TYPE = {
    "str": "string", "int": "integer", "float": "number", "bool": "boolean",
    "str | None": "string", "int | None": "integer", "float | None": "number",
    "bool | None": "boolean", "list": "array", "dict": "object",
}


class ToolRegistry:
    def __init__(self, recorder: Callable[[ToolCallRecord], None] | None = None):
        self._tools: dict[str, Tool] = {}
        self.recorder = recorder

    def register(self, name: str, fn: Callable, description: str = "") -> None:
        self._tools[name] = Tool(name, fn, description or (inspect.getdoc(fn) or ""), inspect.iscoroutinefunction(fn))

    def invoke(self, name: str, **kwargs) -> Any:
        tool = self._tools.get(name)
        if tool is None:
            raise KeyError(f"tool not found: {name}")
        start = time.perf_counter()
        try:
            result = tool.fn(**kwargs)
        except Exception as e:
            self._record(tool.name, kwargs, False, start, None, str(e))
            raise
        self._record(tool.name, kwargs, True, start, result, "")
        return result

    async def ainvoke(self, name: str, **kwargs) -> Any:
        tool = self._tools.get(name)
        if tool is None:
            raise KeyError(f"tool not found: {name}")
        start = time.perf_counter()
        try:
            result = await tool.fn(**kwargs) if tool.is_async else tool.fn(**kwargs)
        except Exception as e:
            self._record(tool.name, kwargs, False, start, None, str(e))
            raise
        self._record(tool.name, kwargs, True, start, result, "")
        return result

    def _record(self, name: str, kwargs: dict, ok: bool, start: float, result, error: str) -> None:
        """审计是旁路：记录失败只告警，不阻断工具调用本身。"""
        if self.recorder is None:
            return
        summary = "" if result is None else str(result)[:500]
        rec = ToolCallRecord(
            tool=name, args=kwargs, ok=ok,
            latency_ms=round((time.perf_counter() - start) * 1000, 2),
            result_summary=summary, error=error, task_id=current_task_id(),
        )
        try:
            self.recorder(rec)
        except Exception as e:  # pragma: no cover - 审计链路异常不应影响业务
            log.warning("tool call record failed: %s", e)

    def list(self) -> list[dict]:
        return [
            {"name": t.name, "description": t.description, "async": t.is_async}
            for t in self._tools.values()
        ]

    def get(self, name: str) -> Tool | None:
        """按名取工具（Marketplace 导入别名等需要拿到 Tool 本体）。"""
        return self._tools.get(name)

    def schemas(self) -> list[dict]:
        """JSON 可序列化的工具 schema（LLM function-calling / API 下发）。

        parameters 每项含 type/required（M-B1 协议化）+ 原始 kind/default/annotation。
        """
        out = []
        for t in self._tools.values():
            params = {}
            for p in inspect.signature(t.fn).parameters.values():
                annotation = None if p.annotation is inspect.Parameter.empty else str(p.annotation)
                base = (annotation or "").split("[")[0].strip()
                params[p.name] = {
                    "kind": p.kind.name,
                    "default": None if p.default is inspect.Parameter.empty else str(p.default),
                    "annotation": annotation,
                    "type": _ANNOT_TO_TYPE.get(annotation, _ANNOT_TO_TYPE.get(base, "string")),
                    "required": p.default is inspect.Parameter.empty,
                }
            out.append({"name": t.name, "description": t.description, "parameters": params})
        return out
