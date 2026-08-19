"""工具调用协议（M-B1）：LLM function-calling + JSON Schema 校验 + 会话循环。

- openai_tools: registry.schemas() → OpenAI tools 格式（Anthropic 由 llm.py 内部转换）；
- validate_tool_args: 未知参数/缺必填/类型不符全部拦截，绝不送入工具执行；
- ToolCallSession: 模型选工具 → 校验 → registry 执行（含审计）→ 结果回填，循环至文本输出。
"""
from __future__ import annotations

import json
import logging
from typing import Any

from .registry import ToolRegistry

log = logging.getLogger("circuit_agent.tools")

_RESULT_DIGEST_CHARS = 4000


def openai_tools(schemas: list[dict]) -> list[dict]:
    """工具 schema → OpenAI function-calling tools 参数。"""
    out = []
    for s in schemas:
        props = {n: {"type": m["type"]} for n, m in s["parameters"].items()}
        required = [n for n, m in s["parameters"].items() if m["required"]]
        out.append({
            "type": "function",
            "function": {
                "name": s["name"],
                "description": s["description"],
                "parameters": {"type": "object", "properties": props, "required": required},
            },
        })
    return out


def validate_tool_args(schema: dict, args: dict) -> list[str]:
    """校验 LLM 生成的工具参数，返回错误列表（空列表 = 合法）。

    拦截三类非法调用：未知参数、缺必填参数、类型不符。
    """
    params: dict = schema.get("parameters") or {}
    errors: list[str] = []
    for k in args:
        if k not in params:
            errors.append(f"unknown parameter {k!r}")
    for name, meta in params.items():
        if name not in args:
            if meta["required"]:
                errors.append(f"missing required parameter {name!r}")
            continue
        expect, value = meta["type"], args[name]
        checks = {
            "string": lambda v: isinstance(v, str),
            "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
            "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
            "boolean": lambda v: isinstance(v, bool),
            "array": lambda v: isinstance(v, list),
            "object": lambda v: isinstance(v, dict),
        }
        if not checks.get(expect, lambda v: True)(value):
            errors.append(f"parameter {name!r} expects {expect}, got {type(value).__name__}")
    return errors


def _digest(result: Any) -> Any:
    """工具结果压缩回填（控制回填 token；大字符串截断）。"""
    if isinstance(result, str):
        return result[:_RESULT_DIGEST_CHARS]
    if isinstance(result, dict):
        return {k: _digest(v) for k, v in result.items()}
    if isinstance(result, list):
        return [_digest(v) for v in result[:50]]
    return result


class ToolCallSession:
    """单次 LLM 工具调用会话（同步；LLM 客户端本身为同步接口）。

    已执行调用经 registry 审计入 DB；本会话对象额外保留 attempts
    （含被 schema 拦截的非法调用），供调用方统计拦截率。
    """

    def __init__(self, llm, registry: ToolRegistry, system: str,
                 max_rounds: int = 5, tool_names: list[str] | None = None):
        self.llm = llm
        self.registry = registry
        self.system = system
        self.max_rounds = max_rounds
        self.schemas = [s for s in registry.schemas() if not tool_names or s["name"] in tool_names]
        if tool_names and len(self.schemas) != len(tool_names):
            known = {s["name"] for s in self.schemas}
            missing = [n for n in tool_names if n not in known]
            raise KeyError(f"tools not registered: {missing}")
        self.attempts: list[dict] = []  # {tool, args, status: executed|rejected|failed, result?}

    def run(self, user_content: str, **llm_kwargs) -> str:
        messages: list[dict] = [
            {"role": "system", "content": self.system},
            {"role": "user", "content": user_content},
        ]
        tools = openai_tools(self.schemas)
        for _ in range(self.max_rounds):
            resp = self.llm.complete(messages, tools=tools, **llm_kwargs)
            if not resp.tool_calls:
                return resp.text
            messages.append({
                "role": "assistant",
                "content": resp.text or None,
                "tool_calls": [
                    {
                        "id": tc["id"],
                        "type": "function",
                        "function": {"name": tc["name"], "arguments": json.dumps(tc["arguments"], ensure_ascii=False)},
                    }
                    for tc in resp.tool_calls
                ],
            })
            for tc in resp.tool_calls:
                result = self._dispatch(tc)
                messages.append({
                    "role": "tool",
                    "tool_call_id": tc["id"],
                    "content": json.dumps(result, ensure_ascii=False, default=str)[:8000],
                })
        log.warning("tool call session hit max rounds (%s)", self.max_rounds)
        return ""

    def _dispatch(self, tc: dict) -> dict:
        """执行单次工具调用：schema 校验 → registry（审计）→ 结果/错误回填。"""
        name, args = tc["name"], tc["arguments"]
        schema = next((s for s in self.schemas if s["name"] == name), None)
        if schema is None:
            self.attempts.append({"tool": name, "args": args, "status": "rejected"})
            return {"error": f"unknown tool: {name}"}
        errors = validate_tool_args(schema, args)
        if errors:
            # 非法参数 100% 拦截：不执行，错误回填让模型自纠
            self.attempts.append({"tool": name, "args": args, "status": "rejected", "errors": errors})
            return {"error": "invalid arguments: " + "; ".join(errors)}
        try:
            out = self.registry.invoke(name, **args)
            self.attempts.append({"tool": name, "args": args, "status": "executed"})
            return {"ok": True, "result": _digest(out)}
        except Exception as e:
            self.attempts.append({"tool": name, "args": args, "status": "failed"})
            return {"error": f"tool execution failed: {e}"}
