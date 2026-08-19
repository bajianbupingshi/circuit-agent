"""会话工作记忆（M-B3 三层记忆的第一层）。

三层结构：
1. 会话工作记忆（本模块，进程内）：任务执行中累积的已答事实，同项目二次
   提问时注入规划上下文——不重复问已答信息；
2. 项目结论（store.MemoryStore，落盘 data/memory/<project>.json）；
3. 故障案例（store.search_cases，落盘 cases_*.json）。

上下文压缩：步骤结果/日志超限时折叠为头尾保留的摘要（token 控制），
口径 estimate_tokens = len(text)/4（baseline 对比两侧同口径，相对值有效）。
"""
from __future__ import annotations

import threading
from datetime import datetime, timezone


def estimate_tokens(text: str) -> int:
    """统一 token 估算口径：chars/4（baseline 与压缩后同口径，相对降低率有效）。"""
    return (len(text) + 3) // 4


def compress_text(text: str, limit: int = 600) -> str:
    """超限文本折叠：保留头部 60% + 尾部 30%，中间以省略标记替代。"""
    if len(text) <= limit:
        return text
    head = int(limit * 0.6)
    tail = int(limit * 0.3)
    return f"{text[:head]}…[compressed {len(text) - head - tail} chars]…{text[-tail:]}"


def compress_result(value, limit: int = 400) -> object:
    """递归压缩步骤结果：长字符串折叠，dict/list 逐项压缩。"""
    if isinstance(value, str):
        return compress_text(value, limit)
    if isinstance(value, dict):
        return {k: compress_result(v, limit) for k, v in value.items()}
    if isinstance(value, list):
        return [compress_result(v, limit) for v in value[:20]]
    return value


class SessionMemory:
    """会话工作记忆：project_id → 已答事实列表（进程内，服务常驻期间有效）。"""

    def __init__(self, max_facts_per_project: int = 50):
        self.max_facts = max_facts_per_project
        self._facts: dict[str, list[dict]] = {}
        self._lock = threading.Lock()

    def record(self, project_id: str, task: str, step: str, result) -> None:
        """任务完成后记录一条事实（步骤结果压缩为摘要）。"""
        fact = {
            "task": compress_text(task, 200),
            "step": step,
            "result": compress_result(result),
            "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        with self._lock:
            facts = self._facts.setdefault(project_id, [])
            facts.append(fact)
            if len(facts) > self.max_facts:
                del facts[: len(facts) - self.max_facts]

    def facts(self, project_id: str) -> list[dict]:
        with self._lock:
            return list(self._facts.get(project_id, []))

    def context_for(self, project_id: str, max_chars: int = 1500) -> str:
        """同项目二次提问的规划上下文：已答事实压缩为单块文本（超限从最旧截断）。"""
        with self._lock:
            facts = list(self._facts.get(project_id, []))
        if not facts:
            return ""
        lines = []
        total = 0
        for f in reversed(facts):  # 新事实优先
            line = f"[{f['ts']}] 任务「{f['task']}」步骤 {f['step']}: {f['result']}"
            line = compress_text(line, 300)
            if total + len(line) > max_chars:
                break
            lines.append(line)
            total += len(line)
        return "同项目已答事实（无需重复询问/重新仿真）：\n" + "\n".join(reversed(lines))
