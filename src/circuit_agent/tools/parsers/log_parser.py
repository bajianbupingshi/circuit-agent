"""仿真日志解析：识别 SPICE/Spectre 常见错误类型并结构化。"""
from __future__ import annotations

import re

ERROR_PATTERNS: list[tuple[str, str, str]] = [
    ("convergence", r"(?i)(no convergence|convergence\s+fail|can't converge|gmin stepping failed)"),
    ("timestep", r"(?i)(timestep too small|time step|minimum step size)"),
    ("singular", r"(?i)(singular matrix|singular system)"),
    ("device_parameter", r"(?i)(illegal.*value|invalid.*parameter|parameter.*out of range|device.*model.*not found)"),
    ("noise", r"(?i)(noise.*error|small-signal.*failed)"),
    ("circuit_topology", r"(?i)(node.*not.*found|floating node|node.*floating|shorted)"),
    ("license", r"(?i)(license|checkout.*failed)"),
    ("disk", r"(?i)(disk full|no space|cannot write)"),
    # 注意：warning 不属于 error，单独归类到 warnings，不计入 error_count
    ("other", r"(?i)(error|fatal|exception)"),
]

WARN_PATTERNS: list[tuple[str, str]] = [
    ("warning", r"(?i)\bwarning\b"),
]

# ngspice 已知无害噪声：.MEAS 使用 vdb()/vm() 复数函数时，打印内部向量名
# （'vd'/'vm'）被截断导致 "can't parse 'vd': ignored"。实测测量值正确、rc=0，
# 属 ngspice 版本固有问题，不计入 error_count，仅统计。
KNOWN_NOISE_PATTERNS: list[tuple[str, str]] = [
    ("ngspice_meas_vect_name", r"(?i)warning:\s*can't parse 'v[dmg]':\s*ignored"),
]

FIX_SUGGESTIONS: dict[str, list[str]] = {
    "convergence": [
        ".option gmin=1e-12 gmindc=1e-12",
        ".option method=gear, noopiter",
        "增加 .ic 初值或 .nodeset",
        "检查环路/高增益电路，拆分仿真阶段",
        "增大 abstol/reltol 或尝试 itl1/itl4 迭代上限",
    ],
    "timestep": [
        "减小最大步长 .tran maxstep",
        "检查是否出现陡峭边沿或窄脉冲激励",
        "检查模型是否产生不连续导数",
        "尝试 .option itr4=500 或切换积分方法",
    ],
    "singular": [
        "检查浮空节点与悬空端口",
        "检查是否缺少到地的直流路径",
        "检查重复节点号或子电路端口接错",
    ],
    "device_parameter": [
        "检查器件参数单位与模型声明",
        "检查模型名是否在 .lib/.include 中声明",
        "检查工艺角变量拼写",
    ],
    "license": [
        "检查 LM_LICENSE_FILE / license server 状态",
        "检查 mmsim 版本与工具版本匹配",
    ],
    "disk": ["清理仿真工作目录，检查磁盘配额"],
}


def parse_sim_log(log_text: str) -> dict:
    """把仿真日志转成结构化错误列表 + 命中修复建议。

    - '*' 开头的 SPICE 注释行不参与匹配；
    - 同类型错误按整行去重（不同行的同类型错误分别保留）；
    - warning 单独收集到 warnings，不计入 error_count。
    """
    errors: list[dict] = []
    warnings: list[dict] = []
    seen: set[str] = set()
    seen_warn: set[str] = set()
    noise_ignored = 0
    noise_by_type: dict[str, int] = {}
    for line in log_text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("*"):
            continue
        is_noise = False
        for ntype, npattern in KNOWN_NOISE_PATTERNS:
            if re.search(npattern, stripped):
                noise_ignored += 1
                noise_by_type[ntype] = noise_by_type.get(ntype, 0) + 1
                is_noise = True
                break
        if is_noise:
            continue
        matched_error = False
        for etype, pattern in ERROR_PATTERNS:
            m = re.search(pattern, stripped)
            if m:
                key = f"{etype}:{stripped[:120].lower()}"
                if key not in seen:
                    seen.add(key)
                    errors.append(
                        {
                            "type": etype,
                            "pattern": m.group(0),
                            "line": stripped[:300],
                            "fixes": FIX_SUGGESTIONS.get(etype, []),
                        }
                    )
                matched_error = True
                break
        if matched_error:
            continue
        for wtype, wpattern in WARN_PATTERNS:
            if re.search(wpattern, stripped):
                wkey = f"{wtype}:{stripped[:120].lower()}"
                if wkey not in seen_warn:
                    seen_warn.add(wkey)
                    warnings.append({"type": wtype, "line": stripped[:300]})
                break
    stats: dict = {}
    for e in errors:
        stats[e["type"]] = stats.get(e["type"], 0) + 1
    if warnings:
        stats["warnings"] = len(warnings)
    if noise_ignored:
        stats["noise_ignored"] = noise_ignored
        stats["noise_ignored_by_type"] = noise_by_type
    return {
        "errors": errors,
        "error_count": len(errors),
        "warnings": warnings,
        "stats": stats,
        "full_log": log_text[-2000:],
    }
