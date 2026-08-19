"""示例网表：RC 低通滤波器测试台（ngspice 已验证可跑）。"""
from pathlib import Path

netlist = """* RC low-pass filter testbench
VIN in 0 DC 1 AC 1
R1 in out 1k
C1 out 0 1u
.AC DEC 10 10 1Meg
.SAVE v(out)
.MEAS AC gain_159Hz FIND vdb(out) AT=159
.MEAS AC bw_3db WHEN vdb(out)=-3
.END
"""


def example_netlist() -> str:
    return netlist


def write_example(path: Path) -> Path:
    p = path / "rc_filter.cir"
    p.write_text(netlist, encoding="utf-8")
    return p
