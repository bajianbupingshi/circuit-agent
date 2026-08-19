"""M-B3 token baseline：5 个典型任务，无压缩上下文 vs 会话记忆压缩上下文。

口径（确定性，无 LLM 依赖，可复现）：
- 长任务 = 每任务 5 步，每步结果含 ~2.4KB 仿真日志（真实 ngspice 日志量级）；
- baseline：二次任务的规划上下文 = 全部步骤结果原文拼接（无记忆层的做法）；
- 优化后：SessionMemory.context_for()（事实摘要 + 头尾折叠压缩，≤1500 chars）；
- token = chars/4（两侧同口径，相对降低率不受口径影响）。
验收：平均 token 较 baseline 降低 ≥30%。

用法：py -3.12 scripts\\token_baseline.py   → docs/token_baseline.md
"""
from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from circuit_agent.memory.session import SessionMemory, estimate_tokens  # noqa: E402

REPORT = ROOT / "docs" / "token_baseline.md"

TASKS = [
    "验证 LDO 负载调整率（0~50mA 负载跳变，目标 <0.5mV/mA）",
    "五管 OTA 开环增益与单位增益带宽验证（AC 扫描 10Hz~100MHz）",
    "带隙基准 TC 扫描（-20~100°C，目标 |TC|<50ppm）",
    "施密特触发器迟滞窗口验证（高/低阈值与回差）",
    "Sallen-Key 二阶低通截止频率与 Q 值验证（Butterworth）",
]

STEP_NAMES = ["gather", "simulate", "measure", "verify", "report"]


def fake_sim_log(task: str, step: str) -> str:
    """~2.4KB 仿真日志（ngspice 真实输出量级：命令头 + 迭代表 + 测量段）。"""
    header = f"Circuit: {task[:24]} step={step}\n\nDoing analysis at TEMP = 27.000000 and TNOM = 27.000000\n"
    rows = "\n".join(
        f"{i*0.05e-3:.6e}\t{(1 - 2.718281828 ** (-i * 0.3)) * 1.2:.6e}\t{i % 7 * 1e-6:.6e}"
        for i in range(30)
    )
    meas = ("\nngspice 1212 -> meas tran vout_fall find v(out) at=2m\n"
            "vout_fall = 1.196421e+00 at=2.000000e-03\n"
            "ngspice 1213 -> meas tran vout_full find v(out) at=3m\n"
            "vout_full = 1.195892e+00 at=3.000000e-03\n"
            "ngspice 1214 -> meas tran loadreg param={1000*(vout_fall-vout_full)/50}\n"
            "loadreg = 3.058000e-01\n\n")
    return header + rows + "\n" + meas + "Total elapsed time: 2.418 seconds.\n"


def build_results(task: str) -> list[dict]:
    return [
        {"name": s, "status": "done", "result": {"rc": 0, "log": fake_sim_log(task, s)}}
        for s in STEP_NAMES
    ]


def baseline_context(task: str) -> str:
    """无记忆层：二次提问把全部步骤结果原文塞进规划上下文。"""
    parts = [f"[历史任务] {task}"]
    for r in build_results(task):
        parts.append(f"[步骤 {r['name']}] {r['result']['log']}")
    return "\n".join(parts)


def optimized_context(session: SessionMemory, project: str) -> str:
    """有记忆层：先记录任务事实，再取压缩上下文。"""
    return session.context_for(project)


def main() -> int:
    rows = []
    for i, task in enumerate(TASKS):
        project = f"proj_{i}"
        session = SessionMemory()
        for r in build_results(task):
            session.record(project, task, r["name"], r["result"])
        base = baseline_context(task)
        opt = optimized_context(session, project)
        rows.append({
            "task": task,
            "base_tokens": estimate_tokens(base),
            "opt_tokens": estimate_tokens(opt),
            "base_chars": len(base),
            "opt_chars": len(opt),
        })

    base_avg = sum(r["base_tokens"] for r in rows) / len(rows)
    opt_avg = sum(r["opt_tokens"] for r in rows) / len(rows)
    reduction = (1 - opt_avg / base_avg) * 100

    lines = [
        "# M-B3 token baseline 对比报告",
        "",
        f"- 生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M')}，确定性可复现（无 LLM 依赖）",
        "- 口径：长任务 = 5 步 × ~2.4KB 仿真日志；baseline = 步骤结果原文拼接进二次规划上下文；"
        "优化后 = SessionMemory 事实摘要（compress 头尾折叠，上限 1500 chars）；token = chars/4",
        "",
        "## 结果",
        "",
        "| 任务 | baseline tokens | 优化后 tokens | 降幅 |",
        "|---|---|---|---|",
    ]
    for r in rows:
        red = (1 - r["opt_tokens"] / r["base_tokens"]) * 100
        lines.append(
            f"| {r['task'][:20]}… | {r['base_tokens']} | {r['opt_tokens']} | {red:.0f}% |"
        )
    lines += [
        "",
        f"**平均：baseline {base_avg:.0f} tokens → 优化后 {opt_avg:.0f} tokens，"
        f"降低 {reduction:.0f}%（验收门槛 ≥30%）**",
        "",
        "## 机制说明",
        "",
        "- 会话工作记忆（`memory/session.py`）：任务完成后按 project 记录步骤事实（压缩为摘要）；",
        "- 二次提问：`TaskService._plan_with_retry` 注入 `session.context_for(project)`，"
        "规划器看到已答事实，不再重复安排已完成的仿真；",
        "- 压缩：`compress_text` 头部 60% + 尾部 30% 保留，中间折叠（错误信息多在尾部，保留可诊断性）。",
        "",
        "> 注：口径为估算 token（chars/4），两侧同口径，相对降低率不受口径影响。"
        "真实 usage 统计见 llm.py UsageStats（M-A3 成本报表消费）。",
        "复现：`py -3.12 scripts\\token_baseline.py`",
    ]
    REPORT.write_text("\n".join(lines), encoding="utf-8")
    print(f"baseline avg {base_avg:.0f} -> optimized avg {opt_avg:.0f} tokens "
          f"(-{reduction:.0f}%)")
    for r in rows:
        red = (1 - r["opt_tokens"] / r["base_tokens"]) * 100
        print(f"  {r['task'][:24]}: {r['base_tokens']} -> {r['opt_tokens']} (-{red:.0f}%)")
    print(f"report -> {REPORT}")
    return 0 if reduction >= 30 else 1


if __name__ == "__main__":
    raise SystemExit(main())
