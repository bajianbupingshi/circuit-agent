"""审阅 Agent：对仿真结果做规格比对与一致性验证。"""
from __future__ import annotations

from ..tools.parsers.waveform import Measurement, parse_measurements
from .base import BaseAgent


class ReviewerAgent(BaseAgent):
    name = "review"

    async def run(self, step, context: dict):
        sim_out = context.get("sim_result", {})
        spec = context.get("spec") or {}
        measurements: list[Measurement] = parse_measurements(sim_out.get("meas_file"))
        report = []
        checked = 0
        for m in measurements:
            line = {"name": m.name, "value": m.value, "unit": m.unit, "pass": None, "spec": None}
            if m.name in spec:
                lo, hi = spec[m.name]
                line["spec"] = [lo, hi]
                if lo is None and hi is None:
                    continue  # 无有效边界，不参与判定
                ok_lo = lo is None or m.value >= lo
                ok_hi = hi is None or m.value <= hi
                line["pass"] = ok_lo and ok_hi
                checked += 1
            report.append(line)
        # 三态：pass=True/False/None(未比对)；仅 False 判失败；但 0 项完成比对视为无法判定
        failed = any(r["pass"] is False for r in report)
        passed = (not failed) and checked > 0
        verdict = "pass" if passed else ("fail" if failed else "no_spec")
        message = {
            "pass": "规格比对通过",
            "fail": "存在超规格项",
            "no_spec": "无可比对的测量项（无测量或无规格）",
        }[verdict]
        return {"report": report, "passed": passed, "verdict": verdict, "message": message}
