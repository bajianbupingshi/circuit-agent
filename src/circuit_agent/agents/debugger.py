"""排错 Agent：解析仿真日志、检索故障案例库、给出修复建议。"""
from __future__ import annotations

import json

from ..utils import JSONParseError, extract_json
from .base import BaseAgent

DEBUG_PROMPT = """你是资深仿真排错工程师。基于结构化错误信息和案例库命中结果，给出：
1. 根因判断 2. 修复建议(具体到 .option / 初值 / 网表改动) 3. 若已尝试过某方案，指出为何无效
输出 JSON: {{"root_cause", "suggestions": [], "confidence"}}"""


class DebugAgent(BaseAgent):
    name = "debug"

    async def run(self, step, context: dict):
        log_text = context.get("log") or ""
        parsed = self.tool_call("parse_sim_log", log_text=log_text)
        cases = []
        for err in parsed.get("errors", []):
            # parse_sim_log 的错误键为 type/pattern/line/fixes（无 message），
            # 检索 query 用原始日志行才能命中案例库关键词
            hits = self.memory.search_cases(
                query=f"{err.get('type')} {err.get('line')}", k=3
            )
            cases.extend(hits)
        resp = self.llm.complete(
            [
                {"role": "system", "content": DEBUG_PROMPT},
                {
                    "role": "user",
                    "content": json.dumps({"errors": parsed, "cases": cases}, ensure_ascii=False)[:12000],
                },
            ],
            max_tokens=1024,
        )
        try:
            parsed = extract_json(resp.text, kind="object")
            return parsed if isinstance(parsed, dict) else {"raw": resp.text}
        except JSONParseError:
            # LLM 未按约定输出 JSON：原文降级返回，不崩溃
            return {"raw": resp.text}
