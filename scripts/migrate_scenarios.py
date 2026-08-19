"""M1 迁移入口：初始化 data/app.db（4 表）并灌入基准场景（占位符化）。

用法: python scripts/migrate_scenarios.py
校验: ① 场景网表不得含绝对路径（占位符化）② golden_set.json 场景名必须已入库
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))          # app 包
sys.path.insert(0, str(ROOT / "src"))  # circuit_agent（config）

from app.db.db import Database
from app.db.scenarios import list_scenarios, seed_scenarios


def main() -> int:
    db = Database(str(ROOT / "data" / "app.db"))
    seeded = seed_scenarios(db)
    print(f"db: {ROOT / 'data' / 'app.db'}")
    print(f"seeded {len(seeded)} scenarios:")
    for name in seeded:
        print(f"  - {name}")

    golden = json.loads((ROOT / "data" / "golden" / "golden_set.json").read_text(encoding="utf-8"))
    names = {s["name"] for s in list_scenarios(db)}
    missing = [g["name"] for g in golden if g["name"] not in names]
    if missing:
        print(f"golden 一致性 FAIL: {missing} 不在 scenarios 表中")
        return 1
    print(f"golden 一致性 OK: {len(golden)} 个场景全部已入库")
    return 0


if __name__ == "__main__":
    sys.exit(main())
