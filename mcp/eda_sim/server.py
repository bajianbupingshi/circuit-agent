"""EDA 仿真 MCP Server：为 Agent 提供 run_simulation / parse_sim_log / check_spec 工具。"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

try:
    from mcp.server.fastmcp import FastMCP
except ImportError as e:
    raise SystemExit("mcp 未安装：运行 pip install -e '.[mcp]' 后重试") from e

from circuit_agent.config import get_settings
from circuit_agent.tools.eda.ngspice import NetlistSecurityError, validate_netlist
from circuit_agent.tools.parsers.log_parser import parse_sim_log
from circuit_agent.tools.parsers.waveform import parse_measurements

mcp = FastMCP("eda-sim")


@mcp.tool()
def run_simulation(netlist: str, timeout_s: int = 3600) -> str:
    """运行 SPICE 仿真。netlist 为完整网表文本；返回 rc/日志/输出摘要。"""
    ngspice = get_settings().ngspice_bin
    with tempfile.TemporaryDirectory() as tmp:
        net_path = Path(tmp) / "tb.cir"
        try:
            net_path.write_text(validate_netlist(netlist), encoding="utf-8")
        except NetlistSecurityError as e:
            return json.dumps({"rc": -3, "errors": [{"type": "security", "line": str(e)}], "error_count": 1, "log_tail": ""}, ensure_ascii=False)
        try:
            proc = subprocess.run(
                [ngspice, "-b", str(net_path)],
                capture_output=True,
                text=True,
                timeout=timeout_s,
            )
            log_text = (proc.stdout + proc.stderr)[-20000:]
            parsed = parse_sim_log(log_text)
            return json.dumps(
                {
                    "rc": proc.returncode,
                    "errors": parsed["errors"],
                    "error_count": parsed["error_count"],
                    "log_tail": log_text[-3000:],
                },
                ensure_ascii=False,
            )
        except subprocess.TimeoutExpired:
            return json.dumps({"rc": -1, "errors": [{"type": "timeout", "line": f"timeout after {timeout_s}s"}], "error_count": 1, "log_tail": ""}, ensure_ascii=False)
        except FileNotFoundError:
            return json.dumps({"rc": -2, "errors": [{"type": "env", "line": f"ngspice not found: {ngspice}"}], "error_count": 1, "log_tail": ""}, ensure_ascii=False)


@mcp.tool()
def parse_sim_log_tool(log_text: str) -> str:
    """把 SPICE/Spectre 仿真日志解析为结构化错误列表与修复建议。"""
    return json.dumps(parse_sim_log(log_text), ensure_ascii=False, indent=1)


@mcp.tool()
def check_spec(meas_text: str, spec_json: str) -> str:
    """规格比对：meas_text 为 .meas 输出文本，spec_json 为 {"指标": [min, max]}。"""
    spec = json.loads(spec_json)
    rows = []
    for m in parse_measurements(meas_text):
        if m.name in spec:
            lo, hi = spec[m.name]
            ok = (lo is None or m.value >= lo) and (hi is None or m.value <= hi)
            rows.append({"name": m.name, "value": m.value, "unit": m.unit, "spec": [lo, hi], "pass": ok})
    passed = all(r["pass"] for r in rows if "pass" in r)
    return json.dumps({"rows": rows, "passed": passed}, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    mcp.run()
