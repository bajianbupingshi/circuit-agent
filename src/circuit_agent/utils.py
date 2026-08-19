"""小工具：LLM 输出的 JSON 提取与 Markdown 代码栅栏剥离。"""
from __future__ import annotations

import json
import re

_FENCE_RE = re.compile(r"^\s*```[A-Za-z0-9_-]*\s*\n?(.*?)\n?\s*```\s*$", re.S)


class JSONParseError(ValueError):
    """无法从 LLM 输出中提取合法 JSON。"""


def strip_code_fences(text: str) -> str:
    """剥离包裹整个文本的 Markdown 代码栅栏（```spice ... ``` 等）。"""
    m = _FENCE_RE.match(text.strip())
    return m.group(1) if m else text


def extract_json(text: str, kind: str = "array"):
    """从 LLM 输出中提取 JSON 数组/对象。

    依次尝试：原文直接解析 -> 剥栅栏 -> 首个开括号到末个闭括号子串。
    全部失败抛 JSONParseError（调用方应显式处理，而非静默降级）。
    """
    cleaned = strip_code_fences(text).strip()
    candidates = [cleaned]
    open_ch, close_ch = ("[", "]") if kind == "array" else ("{", "}")
    start, end = cleaned.find(open_ch), cleaned.rfind(close_ch)
    if start != -1 and end > start:
        candidates.append(cleaned[start : end + 1])
    for cand in candidates:
        try:
            return json.loads(cand)
        except json.JSONDecodeError:
            continue
    raise JSONParseError(f"cannot extract JSON {kind} from LLM output: {cleaned[:200]!r}")
