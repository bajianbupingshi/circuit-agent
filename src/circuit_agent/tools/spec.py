"""规格比对工具：.meas 输出 × spec 表 → 逐项判定（MCP 同款语义的 src 级实现）。"""
from __future__ import annotations

import json

from .parsers.waveform import parse_measurements


def check_spec(meas_text: str, spec_json: str) -> dict:
    """规格比对：meas_text 为 .meas 输出文本，spec_json 为 {"指标": [min, max]} 的 JSON 字符串。"""
    spec = json.loads(spec_json)
    rows = []
    for m in parse_measurements(meas_text):
        if m.name in spec:
            lo, hi = spec[m.name]
            ok = (lo is None or m.value >= lo) and (hi is None or m.value <= hi)
            rows.append({"name": m.name, "value": m.value, "unit": m.unit, "spec": [lo, hi], "pass": ok})
    passed = all(r["pass"] for r in rows) if rows else False
    return {"rows": rows, "passed": passed}
