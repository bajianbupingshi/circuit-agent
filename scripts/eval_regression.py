"""一键回归 CLI：场景注册表（DB）跑批 → 报告 + 金标（复用 EvalService）。

场景唯一权威源为 app/db/scenarios.py 种子（经 seed_scenarios 幂等入库）；
执行/比对/入库/报告逻辑见 app/services/eval_service.py（API 走同一实现）。

用法：python scripts/eval_regression.py
输出：docs/eval_report.md + data/golden/golden_set.json + eval_runs 批次记录
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

from circuit_agent.config import get_settings  # noqa: E402

from app.db.db import Database  # noqa: E402
from app.db.scenarios import seed_scenarios  # noqa: E402
from app.services.eval_service import EvalService  # noqa: E402


def main() -> int:
    settings = get_settings()
    db = Database(str(ROOT / "data" / "app.db"))
    seed_scenarios(db)
    svc = EvalService(
        db,
        pdk_dir=settings.pdk_dir,
        report_path=ROOT / "docs" / "eval_report.md",
        golden_path=ROOT / "data" / "golden" / "golden_set.json",
    )
    summary = svc.run_all()
    print(f"report: {svc.report_path}")
    print(f"golden: {svc.golden_path}")
    m = summary["metrics"]
    print(
        f"metrics: runnable_rate={m['runnable_rate']:.0%} "
        f"meas_coverage={m['meas_coverage']:.0%} theory_dev={m['theory_dev']}"
    )
    for r in summary["results"]:
        print(f"  {'PASS' if r['spec_pass'] else 'FAIL'}  {r['name']}  rc={r['rc']} err={r['error_count']}")
    if not summary["gate"]["pass"]:
        print(f"GATE BLOCKED: {'; '.join(summary['gate']['reasons'])}")
    return 0 if summary["gate"]["pass"] else 2


if __name__ == "__main__":
    sys.exit(main())
