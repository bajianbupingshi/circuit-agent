"""端到端真实仿真链路验证：网表 → ngspice → 日志/测量解析 → 规格比对。"""
import asyncio
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from circuit_agent.config import get_settings
from circuit_agent.jobs.queue import JobQueue
from circuit_agent.tools.parsers.log_parser import parse_sim_log
from circuit_agent.tools.parsers.waveform import parse_measurements

NETLIST = """* RC low-pass filter testbench
VIN in 0 DC 1 AC 1
R1 in out 1k
C1 out 0 1u
.AC DEC 10 10 1Meg
.SAVE v(out)
.MEAS AC gain_159Hz FIND vdb(out) AT=159
.MEAS AC bw_3db WHEN vdb(out)=-3
.END
"""

SPEC = {"gain_159Hz": [-3.2, None], "bw_3db": [140.0, 180.0]}


async def main():
    settings = get_settings()
    print(f"[1] ngspice 二进制: {settings.ngspice_bin}")

    queue = JobQueue(max_concurrent=4)
    job_id = queue.submit("run_sim", {"netlist": NETLIST})
    result = await queue.await_result(job_id, poll_s=1.0, timeout_s=120)
    print(f"[2] 仿真任务状态: {queue.get(job_id).state.value}")

    if result.get("rc") != 0:
        print("仿真失败:", result.get("stderr", "")[-800:])
        return 1

    log_text = result["log"]
    print(f"[3] 日志长度: {len(log_text)} 字符, 结构化错误: {parse_sim_log(log_text)['error_count']}")

    meas_text = "\n".join(
        line for line in log_text.splitlines() if re.search(r"=\s*[+-]?\d", line)
    )
    measurements = parse_measurements(meas_text)
    print("[4] 提取测量值:")
    for m in measurements:
        print(f"    {m.name} = {m.value:g}")

    rows = []
    spec_lower = {k.lower(): v for k, v in SPEC.items()}
    for m in measurements:
        if m.name.lower() in spec_lower:
            lo, hi = spec_lower[m.name.lower()]
            ok = (lo is None or m.value >= lo) and (hi is None or m.value <= hi)
            rows.append({"name": m.name, "value": m.value, "spec": [lo, hi], "pass": ok})
    passed = all(r["pass"] for r in rows)
    print("[5] 规格比对:", json.dumps(rows, ensure_ascii=False))
    print(f"    结论: {'PASS' if passed else 'FAIL'}")
    return 0 if passed else 2


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
