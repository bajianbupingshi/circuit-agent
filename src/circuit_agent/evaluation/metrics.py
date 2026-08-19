"""领域评估指标与 golden set 评测。"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any


class Metrics:
    def __init__(self):
        self.convergence_success = 0
        self.spec_pass = 0
        self.total = 0
        self.debug_hits = 0
        self.debug_total = 0

    def record_case(self, conv_ok: bool, spec_ok: bool | None = None) -> None:
        self.total += 1
        self.convergence_success += int(conv_ok)
        if spec_ok is not None:
            self.spec_pass += int(spec_ok)

    def record_debug(self, matched: bool) -> None:
        self.debug_total += 1
        self.debug_hits += int(matched)

    def summary(self) -> dict[str, Any]:
        return {
            "cases": self.total,
            "convergence_rate": round(self.convergence_success / max(1, self.total), 4),
            "spec_pass_rate": round(self.spec_pass / max(1, self.total), 4),
            "debug_top1_hit_rate": round(self.debug_hits / max(1, self.debug_total), 4),
        }


class GoldenEvaluator:
    """用历史真实项目数据评估 Agent 质量。golden_set 结构见 docs/evaluation.md。"""

    def __init__(self, golden_path: str = "./data/golden/golden_set.json"):
        self.path = Path(golden_path)
        self.metrics = Metrics()

    def load(self) -> list[dict]:
        if not self.path.exists():
            return []
        return json.loads(self.path.read_text(encoding="utf-8"))

    def evaluate(self, agent_fn) -> dict:
        cases = self.load()
        for case in cases:
            result = agent_fn(case)
            # errors 为 [{"type": ...}, ...]（parse_sim_log 输出）；
            # 按错误类型判断，而非字符串成员测试（dict 列表恒不含字符串 → 曾恒 True）
            errors = result.get("errors", []) or []
            conv_ok = not any(
                e.get("type") == "convergence" for e in errors if isinstance(e, dict)
            )
            self.metrics.record_case(conv_ok, result.get("passed"))
            for issue in case.get("expected_root_causes", []):
                matched = bool(
                    re.search(
                        re.escape(issue),
                        result.get("root_cause", ""),
                        re.IGNORECASE,
                    )
                )
                self.metrics.record_debug(matched)
        return self.metrics.summary()
