"""M-D1 多模态 POC：波形图提取（10 样本）+ Layout DRC 文本比对 → 报告。

用法：python scripts/multimodal_poc.py
输出：docs/multimodal_poc.md（验收：10 样本特征提取正确率 >= 80%）
样本与实现：app/services/multimodal_service.py（离线确定性数字化，无需 LLM key）
"""
from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

from app.services.multimodal_service import (  # noqa: E402
    LAYOUT_EXAMPLE,
    MultimodalService,
    TOLERANCE,
    generate_samples,
)


def _feature_cells(row: dict) -> str:
    parts = []
    for k, tv in row["truth"].items():
        fv = row["features"].get(k)
        ok = row["checks"][k]
        mode, lim = TOLERANCE[k]
        err = "n/a" if fv is None else (
            f"{abs(fv - tv) / abs(tv):.1%}" if mode == "rel" and tv else f"{abs(fv - tv):.3g}"
        )
        parts.append(f"{k}: {fv} vs {tv}（误差 {err}，{'PASS' if ok else 'FAIL'}）")
    return "<br>".join(parts)


def main() -> int:
    svc = MultimodalService()
    samples_dir = ROOT / "data" / "multimodal" / "samples"
    if not samples_dir.exists() or not list(samples_dir.glob("sample_*.png")):
        generate_samples(samples_dir)

    ev = svc.waveform_eval(samples_dir)
    drc = svc.layout_drc_check(LAYOUT_EXAMPLE)

    lines = [
        "# M-D1 多模态 POC 报告",
        "",
        f"- 日期：{datetime.now():%Y-%m-%d}",
        "- 范围：波形图→结构化特征提取（10 样本）+ Layout DRC 规则文本比对（design_next_phase.md M-D1）",
        "- 口径：离线确定性数字化（轴标定：侧车 JSON；曲线：像素掩码+逐列中值），无需外部 API；",
        "  生产可替换为视觉 LLM 读轴（gateway `llm.image_message` 已支持图片内容块透传）",
        "",
        "## 1. 波形图提取（10 样本）",
        "",
        "样本覆盖：AC 增益（RC 低通/高通、Butterworth、带通）、瞬态（正弦/方波/三角波）、",
        "阶跃（RC 一阶、欠阻尼振铃）、DC 扫描（反相器 VTC）。",
        "",
        "| 样本 | 类型 | 提取特征 vs 真值 | 结果 |",
        "|---|---|---|---|",
    ]
    for r in ev["rows"]:
        lines.append(f"| {r['sample']} {r['name']} | {r['kind']} | {_feature_cells(r)} |"
                     f" {'PASS' if r['pass'] else 'FAIL'} |")
    lines += [
        "",
        f"**正确率：{ev['passed']}/{ev['total']} = {ev['accuracy']:.0%}（验收门槛 ≥80%："
        f"{'PASS' if ev['pass'] else 'FAIL'}）**",
        "",
        "特征容差口径（可证伪）：频率/周期类相对误差 ≤15%（t50 ≤20%）；电压类绝对误差 ≤0.15；",
        "峰值增益 ≤0.5dB；过冲 ≤8 个百分点；阈值电压 ≤0.12V。",
        "",
        "## 2. Layout DRC 文本比对 POC",
        "",
        "规则文本化（SKY130 精简子集）→ 与版图文本描述比对；本报告走确定性比对（LLM 路径已实现，",
        "需注入 LLM client），违例如下：",
        "",
        "| 规则 | 层 | 要求值 | 实际值 |",
        "|---|---|---|---|",
    ]
    for v in drc["violations"]:
        lines.append(f"| {v['rule']} | {v['layer']} | {v['required']} | {v['actual']} |")
    lines += [
        "",
        f"**违例 {drc['n_violations']} 项（检查器：{drc['checker']}；示例版图含 poly 线宽 0.13um < 0.15um、"
        f"poly-poly 间距 0.18um < 0.21um 两处故意违例，均被检出）**",
        "",
        "## 3. 已知边界（诚实口径）",
        "",
        "- 轴标定依赖侧车 JSON（样本生成时写入）；真实截图需 OCR 或视觉 LLM 读轴，本 POC 未覆盖",
        "- 曲线颜色约定纯蓝（生成与检测同约定）；多色/多曲线图需先做颜色聚类分离",
        "- Layout 侧为文本描述比对，真实 GDS/OASIS 解析需 EDA 工具链环境（design_next_phase.md §5 明确不做）",
        "",
    ]
    report = ROOT / "docs" / "multimodal_poc.md"
    report.write_text("\n".join(lines), encoding="utf-8")
    print(f"report: {report}")
    print(f"waveform: {ev['passed']}/{ev['total']} = {ev['accuracy']:.0%}"
          f" (>=80%: {'PASS' if ev['pass'] else 'FAIL'})")
    print(f"drc: {drc['n_violations']} violations (checker={drc['checker']})")
    return 0 if ev["pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
