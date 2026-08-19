"""ngspice 适配器：本地子进程运行仿真，供异步任务队列调用。"""
from __future__ import annotations

import re
import subprocess
import tempfile
from pathlib import Path

from ...config import get_settings
from ...utils import strip_code_fences

# .control 块内可执行宿主命令的关键字：LLM 生成的网表必须在写入磁盘前拒绝，
# 否则 prompt injection 可诱导生成 "shell rm -rf ..." 等任意命令
DANGEROUS_CTRL_CMDS = re.compile(r"(?i)^\s*(shell|system|exec|setcwd|cd|alias|source|spiceinit)\b")


class NetlistSecurityError(ValueError):
    """网表包含宿主命令执行等危险构造。"""


def validate_netlist(netlist: str) -> str:
    """剥离代码栅栏并校验安全性，返回净化后的网表文本。

    - LLM 输出常带 ```spice 栅栏，写入前剥离；
    - ngspice .control 块支持 shell/system 等宿主命令，统一在此拒绝。
    """
    netlist = strip_code_fences(netlist)
    in_control = False
    for raw in netlist.splitlines():
        line = raw.strip()
        low = line.lower()
        if low.startswith(".control"):
            in_control = True
            continue
        if low.startswith(".endc"):
            in_control = False
            continue
        if in_control and DANGEROUS_CTRL_CMDS.match(line):
            raise NetlistSecurityError(f"forbidden host command in .control block: {line!r}")
    return netlist


def run_simulation(netlist: str, timeout_s: int | None = None) -> dict:
    """运行 SPICE 仿真：netlist 为完整网表文本，返回 rc/stdout/stderr/log。"""
    return run_ngspice(netlist, timeout=timeout_s)


def run_ngspice(
    netlist: str,
    timeout: int | None = None,
    workdir: str | None = None,
    raw: bool = False,
) -> dict:
    """运行 ngspice，返回 rc/stdout/stderr/log；raw=True 时额外输出 ASCII 波形文本。

    - 显式 UTF-8 解码：Windows 默认 GBK 会导致中文/特殊字符解码失败；
    - raw=True 传 -r/-a 产出 ASCII .raw，供 load_raw_waveform 解析。
    """
    settings = get_settings()
    timeout = timeout or settings.sim_timeout_s
    netlist = validate_netlist(netlist)
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        net_path = tmp_path / "tb.cir"
        net_path.write_text(netlist, encoding="utf-8")
        cmd = [settings.ngspice_bin, "-b", str(net_path)]
        raw_path: Path | None = None
        if raw:
            raw_path = tmp_path / "out.raw"
            cmd += ["-a", "-r", str(raw_path)]
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                cwd=workdir or tmp,
            )
            out = {
                "rc": proc.returncode,
                "stdout": proc.stdout[-20000:],
                "stderr": proc.stderr[-20000:],
                "log": (proc.stdout + proc.stderr)[-20000:],
            }
            if raw and raw_path is not None and raw_path.exists():
                out["raw_text"] = raw_path.read_text(encoding="utf-8", errors="replace")[-2_000_000:]
            return out
        except subprocess.TimeoutExpired:
            return {
                "rc": -1,
                "stdout": "",
                "stderr": f"timeout after {timeout}s",
                "log": f"timeout after {timeout}s",
            }
        except FileNotFoundError:
            return {
                "rc": -2,
                "stdout": "",
                "stderr": f"ngspice not found: {settings.ngspice_bin}",
                "log": f"ngspice not found: {settings.ngspice_bin}",
            }
