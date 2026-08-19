"""SPICE 网表生成/解析工具。"""
from __future__ import annotations

import re
import shlex
from dataclasses import dataclass, field

# 两端器件：R/C/L/V/I/D（token 顺序：name n1 n2 value/model ...）
_TWO_NODE = {"R", "C", "L", "V", "I", "D"}
_ANALYSIS = (".tran", ".ac", ".op", ".dc", ".noise", ".pz", ".sp", ".sens", ".pss", ".hb", ".st")
_KINDS = ("R", "C", "L", "V", "I", "M", "Q", "D", "X")


@dataclass
class Device:
    name: str
    kind: str
    nodes: list[str]
    model: str = ""  # R/C/L/V/I 为元件值/激励描述，M/Q/D/X 为模型名或子电路名
    params: dict[str, str] = field(default_factory=dict)


@dataclass
class Netlist:
    title: str
    devices: list[Device] = field(default_factory=list)
    analysis: list[str] = field(default_factory=list)
    measure: list[str] = field(default_factory=list)
    includes: list[str] = field(default_factory=list)

    def render(self) -> str:
        lines = [f"* {self.title}"]
        lines += [f".include {p}" for p in self.includes]
        for d in self.devices:
            params = " ".join(f"{k}={v}" for k, v in d.params.items())
            lines.append(" ".join(t for t in (d.name, *d.nodes, d.model, params) if t))
        lines += self.analysis
        lines += self.measure
        return "\n".join(lines) + "\n"

    @classmethod
    def parse(cls, text: str) -> "Netlist":
        lines = text.splitlines()
        # SPICE 首行恒为标题
        netlist = cls(title=lines[0].lstrip("*").strip() if lines else "")
        # 合并 '+' 续行
        joined: list[str] = []
        for raw in lines[1:]:
            if raw.startswith("+") and joined:
                joined[-1] += " " + raw[1:].strip()
                continue
            joined.append(raw)
        for raw in joined:
            line = raw.split(";", 1)[0].strip()  # ';' 为行内注释
            if not line or line.startswith("*"):  # '*' 整行注释
                continue
            if line.startswith("."):
                low = line.lower()
                if low.startswith(".include"):
                    parts = shlex.split(line)  # 兼容带空格/引号路径
                    if len(parts) >= 2:
                        netlist.includes.append(parts[1])
                elif low.startswith(".meas"):
                    netlist.measure.append(line)
                elif low.startswith(_ANALYSIS):
                    netlist.analysis.append(line)
                continue
            tokens = line.split()
            if len(tokens) < 3:
                continue
            m = re.match(r"[A-Za-z]+", tokens[0])
            if not m:
                continue
            kind = m.group(0)
            if kind not in _KINDS:
                continue
            positional = [t for t in tokens[1:] if "=" not in t]
            params = {
                k: v for k, v in (t.split("=", 1) for t in tokens[1:] if "=" in t)
            }
            if kind in _TWO_NODE:
                nodes = positional[:2]
                model = " ".join(positional[2:])
            elif kind == "M":
                # M d g s b model
                if len(positional) < 5:
                    continue
                nodes = positional[:4]
                model = " ".join(positional[4:])
            else:
                # Q/X：最后一个位置参数为模型/子电路名，其余为节点
                min_pos = 3 if kind == "Q" else 2  # Q 至少 c/b/e + 模型；X 至少 1 节点 + 子电路名
                if len(positional) < min_pos:
                    continue
                nodes = positional[:-1]
                model = positional[-1]
            netlist.devices.append(Device(tokens[0], kind, nodes, model, params))
        return netlist
