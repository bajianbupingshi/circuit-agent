"""EvalService：场景回归批次执行（docs/design_full_agent.md §3.3.4）。

流程：scenarios 表取场景（占位符经 config.pdk_dir 解析）→ 逐场景 ngspice 仿真
→ 测量/spec 比对/理论偏差 → 逐场景进度写 eval_runs.results_json →
完成后生成报告 markdown + golden 金标。
- 同步入口 run_all()（CLI 一键回归）；异步入口 start_run()（API 后台线程跑批）；
- 同一进程同时只允许一个批次（EvalInProgress），跨批次遗留未完成行在开新批次时关闭。
"""
from __future__ import annotations

import asyncio
import json
import logging
import uuid
from datetime import datetime, timezone
from pathlib import Path

from circuit_agent.tools.eda.ngspice import run_ngspice
from circuit_agent.tools.parsers.log_parser import parse_sim_log
from circuit_agent.tools.parsers.waveform import parse_measurements

from app.db.scenarios import list_scenarios, resolve_netlist

log = logging.getLogger("app.eval_service")

_ROOT = Path(__file__).resolve().parents[2]


class EvalInProgress(RuntimeError):
    """已有批次在执行中。"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def extract_meas(log: str) -> dict[str, float]:
    """从 .meas 输出提取 name=value（复用 waveform.parse_measurements，键小写归一）。"""
    return {
        m.name.lower(): m.value
        for m in parse_measurements(log)
        if not m.name.startswith("_")
    }


def compute_extra(meas: dict[str, float]) -> dict[str, float]:
    """派生指标：带隙 TC（由 vref 两点温度值计算，名称无关）。"""
    if "tc_ppm" not in meas and "vref_m20" in meas and "vref_100" in meas:
        avg = (meas["vref_m20"] + meas["vref_100"]) / 2
        return {"tc_ppm": (meas["vref_100"] - meas["vref_m20"]) / (120 * avg) * 1e6}
    return {}


class EvalService:
    def __init__(
        self,
        db,
        pdk_dir: str = "",
        runner=None,
        report_path: str | Path | None = None,
        golden_path: str | Path | None = None,
    ):
        self.db = db
        self.pdk_dir = pdk_dir
        self.runner = runner or (lambda netlist: run_ngspice(netlist, timeout=600))
        self.report_path = Path(report_path) if report_path else _ROOT / "docs" / "eval_report.md"
        self.golden_path = Path(golden_path) if golden_path else _ROOT / "data" / "golden" / "golden_set.json"
        self._running = False
        self._bg_task = None

    # ------------------------------------------------------------- 对外入口
    def run_all(self) -> dict:
        """同步执行整批（CLI 用），返回批次摘要。"""
        if self._running:
            raise EvalInProgress("eval run already in progress")
        run_id = self._new_run()
        self._running = True
        try:
            return self._execute(run_id)
        finally:
            self._running = False

    async def start_run(self) -> str:
        """API 入口：建批次行后立即返回 run_id，执行放后台线程。"""
        if self._running:
            raise EvalInProgress("eval run already in progress")
        run_id = self._new_run()
        self._running = True
        self._bg_task = asyncio.get_running_loop().create_task(self._bg(run_id))
        return run_id

    @property
    def is_running(self) -> bool:
        return self._running

    # ------------------------------------------------------------- 执行
    async def _bg(self, run_id: str) -> None:
        try:
            await asyncio.to_thread(self._execute, run_id)
        except Exception:
            log.exception("eval run %s crashed", run_id)
        finally:
            self._running = False

    def _new_run(self) -> str:
        run_id = uuid.uuid4().hex[:12]
        now = _now()
        # 进程重启可能留下永久的"运行中"行：开新批次时统一关闭
        self.db.execute("UPDATE eval_runs SET finished_at=? WHERE finished_at IS NULL", (now,))
        self.db.execute(
            "INSERT INTO eval_runs(id, results_json, started_at) VALUES(?,?,?)",
            (run_id, "[]", now),
        )
        return run_id

    def _execute(self, run_id: str) -> dict:
        results = []
        try:
            for sc in list_scenarios(self.db):
                results.append(self._run_one(sc))
                self.db.execute(
                    "UPDATE eval_runs SET results_json=? WHERE id=?",
                    (json.dumps(results, ensure_ascii=False), run_id),
                )
            metrics = self._metrics(results)
            gate_ok, reasons = self._gate(results, metrics)
            report_path = self._write_report(results, metrics, reasons)
            self._write_golden(results)
            self.db.execute(
                "UPDATE eval_runs SET results_json=?, report_path=?, finished_at=? WHERE id=?",
                (
                    json.dumps(results, ensure_ascii=False),
                    str(report_path),
                    _now(),
                    run_id,
                ),
            )
        finally:
            # 异常也必须关闭批次（含空结果），否则前端轮询永不结束；
            # 成功路径 finished_at 已设置，WHERE 条件保证不重复覆盖
            self.db.execute(
                "UPDATE eval_runs SET results_json=?, finished_at=? WHERE id=? AND finished_at IS NULL",
                (json.dumps(results, ensure_ascii=False), _now(), run_id),
            )
        return {
            "run_id": run_id,
            "passed": gate_ok,
            "metrics": metrics,
            "gate": {"pass": gate_ok, "reasons": reasons},
            "results": results,
        }

    # ------------------------------------------------------------- M-D3 指标
    @staticmethod
    def _metrics(results: list[dict]) -> dict:
        """生成质量维度：测试台可跑率 / 测量覆盖度 / 理论偏差分布。"""
        total = len(results)
        runnable = sum(1 for r in results if r.get("rc") == 0)
        spec_items = [row for r in results for row in r["spec_rows"]]
        measured = sum(1 for row in spec_items if row["value"] is not None)
        devs = [v for r in results for v in r.get("theory_dev_num", {}).values()]
        return {
            "scenarios": total,
            "runnable_rate": runnable / total if total else 0.0,
            "spec_items": len(spec_items),
            "meas_coverage": measured / len(spec_items) if spec_items else 0.0,
            "theory_dev": {
                "count": len(devs),
                "min_pct": round(min(devs), 2) if devs else None,
                "max_pct": round(max(devs), 2) if devs else None,
                "mean_pct": round(sum(devs) / len(devs), 2) if devs else None,
            },
        }

    RUNNABLE_RATE_GATE = 0.90

    def _gate(self, results: list[dict], metrics: dict) -> tuple[bool, list[str]]:
        """回归门禁：可跑率 ≥90% 且规格比对全过，否则拦截（CI/hook 以退出码阻断）。"""
        reasons: list[str] = []
        if metrics["runnable_rate"] < self.RUNNABLE_RATE_GATE:
            reasons.append(
                f"测试台可跑率 {metrics['runnable_rate']:.0%} < {self.RUNNABLE_RATE_GATE:.0%}"
            )
        failed = [r["name"] for r in results if not r["spec_pass"]]
        if failed:
            reasons.append(f"规格比对失败：{', '.join(failed)}")
        if not results:
            reasons.append("无场景结果")
        return (not reasons), reasons

    def _run_one(self, sc: dict) -> dict:
        netlist = resolve_netlist(sc["netlist_text"], self.pdk_dir, corner=sc.get("corner") or "tt")
        r = self.runner(netlist)
        log = r.get("log") or ""
        parsed = parse_sim_log(log)
        meas = extract_meas(log)
        meas.update(compute_extra(meas))

        rows = []
        for k, (lo, hi) in sc["spec"].items():
            lk = k.lower()
            if lk in meas:
                v = meas[lk]
                ok = (lo is None or v >= lo) and (hi is None or v <= hi)
                rows.append({"name": k, "value": v, "spec": [lo, hi], "pass": ok})
            else:  # 测量缺失 = 该规格项失败（不静默跳过）
                rows.append({"name": k, "value": None, "spec": [lo, hi], "pass": False})
        spec_pass = all(x["pass"] for x in rows) and len(rows) > 0

        theory_dev = {}
        theory_dev_num = {}
        for k, tv in sc["theory"].items():
            lk = k.lower()
            if lk in meas and tv is not None:
                if tv == 0:
                    theory_dev[k] = f"{abs(meas[lk]):.2f} (abs)"
                    theory_dev_num[k] = abs(meas[lk])
                else:
                    pct = abs(meas[lk] - tv) / abs(tv) * 100
                    theory_dev[k] = f"{pct:.2f}%"
                    theory_dev_num[k] = pct

        return {
            "name": sc["name"],
            "analysis": sc["analysis"],
            "rc": r.get("rc", -1),
            "error_count": parsed["error_count"],
            "errors": [e["type"] for e in parsed["errors"]],
            "meas": {k: round(v, 6) for k, v in meas.items()},
            "spec_rows": rows,
            "spec_pass": spec_pass,
            "theory_dev_pct": theory_dev,
            "theory_dev_num": theory_dev_num,
            "theory": sc["theory"],
        }

    # ------------------------------------------------------------- 产出
    def _write_report(self, results: list[dict], metrics: dict, gate_reasons: list[str]) -> Path:
        passed = not gate_reasons
        m = metrics
        dev = m["theory_dev"]
        gate_str = (
            "通过（可跑率 ≥90% 且规格全过）"
            if passed
            else "拦截：" + "；".join(gate_reasons)
        )
        lines = [
            "# Agent 场景回归评估报告",
            "",
            f"- 生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M')}，场景数：{len(results)}",
            "- 工具链：ngspice-41（SKY130 开源 PDK：sky130_fd_pr）",
            f"- 结论：**{'全部 PASS' if passed else '存在 FAIL'}**"
            f"（{sum(1 for r in results if r['spec_pass'])}/{len(results)}），门禁：{gate_str}",
            "",
            "## 生成质量维度（M-D3）",
            "",
            "| 指标 | 数值 | 门槛 |",
            "|---|---|---|",
            f"| 测试台可跑率 | {m['runnable_rate']:.0%}"
            f"（{sum(1 for r in results if r.get('rc') == 0)}/{m['scenarios']}） | ≥90% |",
            f"| 测量覆盖度 | {m['meas_coverage']:.0%}"
            f"（有测量值规格项/{m['spec_items']} 总规格项） | 报告项（无门槛） |",
            f"| 理论偏差分布 | n={dev['count']}，min={dev['min_pct']}%，"
            f"max={dev['max_pct']}%，mean={dev['mean_pct']}% | 报告项（无门槛） |",
            "",
            "## 场景指标汇总",
            "",
            "| 场景 | 分析 | rc | error | 关键指标 | 规格 | 判定 | 理论偏差% |",
            "|---|---|---|---|---|---|---|---|",
        ]
        for r in results:
            first = r["spec_rows"][0] if r["spec_rows"] else None
            key = first["name"] if first else "-"
            val = f"{first['value']:g}" if first and isinstance(first["value"], (int, float)) else "-"
            spec = first["spec"] if first else "-"
            ok = first["pass"] if first else False
            dev = "; ".join(f"{k}={v}" for k, v in r["theory_dev_pct"].items()) or "-"
            lines.append(
                f"| {r['name']} | {r['analysis']} | {r['rc']} | {r['error_count']} | "
                f"{key}={val} | {spec} | {'PASS' if ok else 'FAIL'} | {dev} |"
            )
        lines += ["", "## 各场景明细", ""]
        for r in results:
            lines.append(f"### {r['name']}")
            lines.append("")
            lines.append(f"- 分析：{r['analysis']}，rc={r['rc']}，error_count={r['error_count']}")
            lines.append(f"- 测量值：{json.dumps(r['meas'], ensure_ascii=False)}")
            for row in r["spec_rows"]:
                val = f"{row['value']:g}" if row["value"] is not None else "缺失"
                lines.append(f"- 规格 [{row['name']}]: 实测 {val} vs {row['spec']} → {'PASS' if row['pass'] else 'FAIL'}")
            if r["theory_dev_pct"]:
                lines.append(f"- 与理论偏差：{r['theory_dev_pct']}（理论依据：{r['theory'].get('note', '-')}）")
            lines.append("")
        lines += [
            "## 已知限制与工程处理",
            "",
            "1. **BSIM4 × ngspice-41 AC 相位异常**：sky130 BSIM4 模型的 AC 相位输出被 NAN 参数污染（增益正常），"
            "OTA 相位裕度不可直接测量 → 改用时域阶跃/闭环峰值法交叉验证（记录于记忆库）。",
            "2. **SKY130 模型兼容性问题**：subckt 参数 nf/area 无效（需并联实例）；bin 模型 w 限 7~100um；"
            "行尾 `$` 注释与 `.lib` 无文件激活不被 ngspice-41 支持（展开脚本已处理）。",
            "3. **带隙多稳态**：真实 BJT 版落关断态（求解器多稳态 + 1.8V 电源容不下 1.2V 带隙的设计矛盾），"
            "TC 方法学改用行为级验证；真 BJT 版记录为后续迭代项。",
            "4. **LDO 收敛**：高增益环路需慢 EA 极点 + 长仿真窗口；`.IC`/`noopiter` 会破坏工作点。",
            "5. **SKY130 nfet:pfet 驱动比 ~4:1**：反馈型电路（施密特）尺寸必须按强度比补偿，"
            "否则输出卡亚稳态；双稳态电路需 `.IC` 引导初态。",
            "",
            "---",
            "*本报告由 EvalService 自动生成（scripts/eval_regression.py / POST /api/eval/runs），可复现。*",
        ]
        self.report_path.parent.mkdir(parents=True, exist_ok=True)
        self.report_path.write_text("\n".join(lines), encoding="utf-8")
        return self.report_path

    def _write_golden(self, results: list[dict]) -> None:
        golden = [
            {
                "name": r["name"],
                "spec_pass": r["spec_pass"],
                "errors": r.get("errors", []),  # 真实错误类型（不是臆测的 convergence）
                "expected_root_causes": [],
                "meas": r["meas"],
            }
            for r in results
        ]
        self.golden_path.parent.mkdir(parents=True, exist_ok=True)
        self.golden_path.write_text(
            json.dumps(golden, ensure_ascii=False, indent=2), encoding="utf-8"
        )
