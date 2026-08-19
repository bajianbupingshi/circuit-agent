"""波形/测量数据解析：支持 .meas 输出与 ASCII raw 波形文件。"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

UNIT_MAP: dict[str, float] = {
    "": 1.0, "f": 1e-15, "p": 1e-12, "n": 1e-9, "u": 1e-6, "µ": 1e-6,
    "m": 1e-3, "k": 1e3, "meg": 1e6, "g": 1e9, "t": 1e12,
}


@dataclass
class Measurement:
    name: str
    value: float
    unit: str = ""


def _to_float(s: str) -> float:
    m = re.match(r"^([+-]?[\d.eE+-]+)\s*([a-zA-Zµ]*)", s.strip())
    if not m:
        raise ValueError(f"cannot parse number: {s}")
    num, suffix = m.group(1), m.group(2)
    # 最长前缀优先：否则 "meg" 会被首字符 "m" 误解析为毫
    for take in (3, 2, 1):
        if suffix[:take] in UNIT_MAP:
            return float(num) * UNIT_MAP[suffix[:take]]
    return float(num)


def parse_measurements(text: str) -> list[Measurement]:
    """解析 .meas 输出，兼容 ngspice 与 Spectre 格式。"""
    result: list[Measurement] = []
    if not text:
        return result
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        m = re.match(r"^(?:meas\.)?([\w.]+)\s*=\s*([+-]?[\d.eE+-]+[a-zA-Zµ]*)", line)
        if not m:
            m = re.match(r"^([\w.]+)\s*:\s*([+-]?[\d.eE+-]+[a-zA-Zµ]*)", line)
        if m:
            try:
                result.append(Measurement(name=m.group(1), value=_to_float(m.group(2))))
            except ValueError:
                continue
    return result


def load_raw_waveform(path: str, signal: str | None = None) -> dict[str, Any]:
    """解析 ngspice ASCII .raw 文件，返回 {变量名: np.ndarray}。

    - 仅支持 ASCII 格式（run_ngspice(raw=True) 产出）；二进制格式抛 ValueError；
    - 指定 signal 时返回 {signal, time}（time 缺失时退化为序号轴）。
    """
    raw_bytes = Path(path).read_bytes()
    if b"Binary:" in raw_bytes[:65536]:
        raise ValueError("binary .raw not supported: rerun ngspice with ASCII raw output (-a)")
    content = raw_bytes.decode("utf-8", errors="replace")

    keys: list[str] = []
    current: dict[str, list[float]] = {}
    section = "header"  # header -> variables -> values
    for line in content.splitlines():
        low = line.strip().lower()
        if section == "header":
            if low.startswith("variables:"):
                section = "variables"
            continue
        if section == "variables":
            if low.startswith("values:"):
                if not keys:
                    raise ValueError(f"raw file has 'values:' but no variables declared: {path}")
                current = {k: [] for k in keys}
                section = "values"
                continue
            toks = line.split()
            if len(toks) >= 2 and toks[0].isdigit():
                keys.append(toks[1])
            continue
        # values 段
        if low == "end":
            break
        if low == "binary:":
            raise ValueError("binary .raw not supported: rerun ngspice with ASCII raw output (-a)")
        toks = line.split()
        if len(toks) >= len(keys) + 1:  # 首列为行号/自变量，其后为各变量值
            for k, v in zip(keys, toks[1:]):
                try:
                    current[k].append(float(v))
                except ValueError:
                    pass

    if section != "values":
        if section == "variables":
            raise ValueError(f"raw file declares variables but has no 'values:' section: {path}")
        raise ValueError(f"no 'variables:'/'values:' sections found in raw file: {path}")

    data = {k: np.array(v) for k, v in current.items()}
    if signal is not None:
        if signal not in data:
            raise KeyError(f"signal {signal!r} not in raw file; available: {sorted(data)}")
        time_key = next((t for t in ("time", "sweep", "frequency") if t in data), None)
        t = data[time_key] if time_key is not None else np.arange(len(data[signal]))
        return {signal: data[signal], "time": t}
    return data
