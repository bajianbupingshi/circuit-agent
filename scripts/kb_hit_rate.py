"""M-A2 知识库检索命中率报告：基准查询集 20 条 × top-k 命中评估。

用法：py -3.12 scripts\\kb_hit_rate.py   → docs/kb_hit_rate.md
等价 API：GET /api/kb/hit-rate
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

from app.services.knowledge_service import KnowledgeService  # noqa: E402


def main() -> int:
    kb = KnowledgeService(ROOT / "data" / "docs")
    result = kb.hit_rate(k=5)
    print(f"corpus: {len(kb.index.docs)} docs")
    print(f"hit-rate@5: {result['hits']}/{result['total']} = {result['rate']:.0%}")
    for r in result["rows"]:
        mark = "PASS" if r["hit"] else "MISS"
        print(f"  [{mark}] {r['query']} -> {r['expect_doc']}")
    path = kb.write_hit_rate_report(ROOT / "docs" / "kb_hit_rate.md", k=5)
    print(f"report: {path}")
    return 0 if result["total"] and result["rate"] >= 0.9 else 1


if __name__ == "__main__":
    raise SystemExit(main())
