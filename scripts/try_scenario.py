"""M4 场景调试台：跑 .scratch/ 下的网表（支持 {PDK_TT_MODELS} 占位符），打印测量值。

用法: E:\\anaconda\\python.exe scripts/try_scenario.py .scratch/cs_amp.cir
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from app.db.scenarios import resolve_netlist
from app.services.eval_service import extract_meas
from circuit_agent.config import get_settings
from circuit_agent.tools.eda.ngspice import run_ngspice


def main() -> int:
    path = Path(sys.argv[1])
    netlist = resolve_netlist(path.read_text(encoding="utf-8"), get_settings().pdk_dir)
    out = run_ngspice(netlist, timeout=120)
    print(f"rc={out['rc']}")
    print("--- measures ---")
    measures = extract_meas(out.get("log") or "")
    if not measures:
        print("（无 .MEAS 输出，打印完整 stdout）")
        print(out.get("stdout") or out.get("stderr"))
        return 1
    for k, v in measures.items():
        print(f"  {k} = {v:g}")
    # 打印 error_count 与末尾 stderr（便于收敛诊断）
    errs = [l for l in (out.get("stderr") or "").splitlines() if "error" in l.lower()]
    if errs:
        print("--- stderr(errors) ---")
        for e in errs[:10]:
            print(" ", e)
    return 0


if __name__ == "__main__":
    sys.exit(main())
