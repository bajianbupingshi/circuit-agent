"""Marketplace POC（M-A4）：工具/场景/Agent 模板目录 + 一键导入。

目录三来源：
- 工具：运行中的 ToolRegistry（已安装；导入 = 注册别名）；
- 场景：scenarios 表（已安装）+ 内置模板包（未安装，导入 = 入库）；
- Agent 模板：内置声明式 spec（M-A1 AgentFactory 十行配置）。

验收：目录 20+ 条目；导入演示（Agent 注册 / 场景入库 / 工具别名生效）。
"""
from __future__ import annotations

import json
import logging

from app.db.scenarios import validate_no_abs_path

log = logging.getLogger("app.marketplace")

# ---------------------------------------------------------------- Agent 模板包
# spec 字段与 AgentFactory.build 兼容（class 模板 / prompt 模板）
AGENT_TEMPLATES: dict[str, dict] = {
    "kb_qa": {
        "_desc": "知识库检索问答（class: knowledge）",
        "name": "kb_qa", "class": "knowledge",
    },
    "sim_debug": {
        "_desc": "仿真日志排错（class: debug）",
        "name": "sim_debug", "class": "debug",
    },
    "spec_review": {
        "_desc": "仿真结论规格审阅（class: review）",
        "name": "spec_review", "class": "review",
    },
    "sim_run": {
        "_desc": "网表生成+ngspice 执行（class: simulation，需 jobs 队列）",
        "name": "sim_run", "class": "simulation",
    },
    "spec_qa": {
        "_desc": "规格问答 Agent（prompt 模板，挂 check_spec 工具）",
        "name": "spec_qa", "system_prompt": "你是电路规格工程师：依据 spec 表回答指标与判定问题。",
        "tools": ["check_spec"],
    },
    "netlist_lint": {
        "_desc": "网表静态检查 Agent（prompt 模板，无工具）",
        "name": "netlist_lint",
        "system_prompt": "你是 SPICE 网表审查员：检查器件连接/节点悬浮/单位拼写等静态问题。",
    },
    "pdk_qa": {
        "_desc": "PDK 参数问答 Agent（prompt 模板）",
        "name": "pdk_qa",
        "system_prompt": "你是 PDK 工艺工程师：回答 SKY130 器件模型与参数问题，不确定时明确说明。",
    },
    "log_analyst": {
        "_desc": "仿真日志分析 Agent（prompt 模板，挂 parse_sim_log 工具）",
        "name": "log_analyst",
        "system_prompt": "你是仿真日志分析师：调用 parse_sim_log 提取错误并给出修复建议。",
        "tools": ["parse_sim_log"],
    },
    "case_curator": {
        "_desc": "故障案例检索 Agent（prompt 模板，挂 search_cases 工具）",
        "name": "case_curator",
        "system_prompt": "你是可靠性工程师：检索历史故障案例并总结复用经验。",
        "tools": ["search_cases"],
    },
}

# ---------------------------------------------------------------- 场景模板包
# 均为占位符化网表（禁止绝对路径），有解析解可自证（M-D2 实测校准 spec）
SCENARIO_TEMPLATES: dict[str, dict] = {
    "RL 低通滤波器": {
        "_desc": "一阶 RL 低通（.ac，fc = R/(2πL) 解析自证）",
        "name": "RL 低通滤波器", "analysis": ".ac", "category": "滤波",
        "netlist": """* RL low-pass filter (theory check)
VIN in 0 DC 1 AC 1
L1 in out 10m
R1 out 0 1k
.AC DEC 10 100 10Meg
.SAVE vdb(out)
.MEAS AC gain_dc FIND vdb(out) AT=200
.MEAS AC fc_3db WHEN vdb(out)=-3
.END
""",
        "spec": {"gain_dc": [-0.05, 0.05], "fc_3db": [1.45e4, 1.75e4]},
        "theory": {"fc_3db": 1.59e4, "note": "fc = R/(2*pi*L) = 1000/(2*pi*0.01)"},
    },
    "RC 移相网络": {
        "_desc": "一阶 RC 超前移相（.ac，fc 处相移 +45°、增益 -3dB 解析自证）",
        "name": "RC 移相网络", "analysis": ".ac", "category": "滤波",
        "netlist": """* RC phase-lead network (high-pass)
VIN in 0 DC 0 AC 1
C1 in out 1u
R1 out 0 1k
.AC DEC 10 10 1Meg
.SAVE v(out)
.MEAS AC phase_fc FIND vp(out) AT=159
.MEAS AC gain_fc FIND vdb(out) AT=159
.END
""",
        "spec": {"phase_fc": [0.70, 0.87], "gain_fc": [-3.2, -2.8]},
        "theory": {"phase_fc": 0.785, "note": "phi = pi/2 - atan(wRC)，fc 处 = pi/4 rad（ngspice vp 返回弧度）"},
    },
}


class MarketplaceService:
    def __init__(self, db, task_service=None):
        self.db = db
        self.tasks = task_service
        self.installed: list[dict] = []  # 导入流水（POC 内存记录）

    # ------------------------------------------------------------- 目录
    def catalog(self) -> dict:
        entries: list[dict] = []
        # 工具（运行中注册表，installed 恒真）
        tools = self._tools()
        if tools is not None:
            for t in tools.list():
                entries.append({"kind": "tool", "name": t["name"],
                                "description": t["description"], "installed": True})
        # 场景（DB 已装）+ 模板包（未装）
        installed_scen = {r["name"] for r in self.db.query("SELECT name FROM scenarios")}
        for r in self.db.query(
            "SELECT name, analysis, corner FROM scenarios ORDER BY rowid"
        ):
            entries.append({"kind": "scenario", "name": r["name"],
                            "description": f"{r['analysis']}（corner={r['corner']}）",
                            "installed": True})
        for name, tpl in SCENARIO_TEMPLATES.items():
            entries.append({"kind": "scenario", "name": name,
                            "description": tpl["_desc"],
                            "installed": name in installed_scen})
        # Agent 模板
        registered = set(self.tasks.agents.keys()) if self.tasks else set()
        for name, tpl in AGENT_TEMPLATES.items():
            entries.append({"kind": "agent", "name": name, "description": tpl["_desc"],
                            "installed": name in registered,
                            "spec": {k: v for k, v in tpl.items() if not k.startswith("_")}})
        return {"total": len(entries), "entries": entries}

    # ------------------------------------------------------------- 导入
    def import_item(self, kind: str, name: str, as_name: str | None = None) -> dict:
        if kind == "agent":
            return self._import_agent(name, as_name)
        if kind == "scenario":
            return self._import_scenario(name, as_name)
        if kind == "tool":
            return self._import_tool(name, as_name)
        raise ValueError(f"unknown kind: {kind!r}（可选 tool/scenario/agent）")

    def _import_agent(self, name: str, as_name: str | None) -> dict:
        tpl = AGENT_TEMPLATES.get(name)
        if tpl is None:
            raise KeyError(f"agent template not found: {name!r}")
        if self.tasks is None or self.tasks.factory is None:
            raise RuntimeError("agent factory not configured")
        spec = {k: v for k, v in tpl.items() if not k.startswith("_")}
        if as_name:
            spec["name"] = as_name
        agent_name = self.tasks.register_agent(spec)
        rec = {"kind": "agent", "name": name, "as": agent_name}
        self.installed.append(rec)
        log.info("marketplace: agent %s imported as %s", name, agent_name)
        return rec

    def _import_scenario(self, name: str, as_name: str | None) -> dict:
        tpl = SCENARIO_TEMPLATES.get(name)
        if tpl is None:
            raise KeyError(f"scenario template not found: {name!r}")
        target = as_name or name
        if self.db.query_one("SELECT name FROM scenarios WHERE name=?", (target,)):
            raise ValueError(f"scenario already installed: {target!r}")
        validate_no_abs_path(tpl["netlist"])
        self.db.execute(
            "INSERT INTO scenarios(name, analysis, netlist_text, spec_json, theory_json, corner, active)"
            " VALUES(?,?,?,?,?, 'tt', 1)",
            (target, tpl["analysis"], tpl["netlist"],
             json.dumps(tpl["spec"], ensure_ascii=False),
             json.dumps(tpl["theory"], ensure_ascii=False)),
        )
        rec = {"kind": "scenario", "name": name, "as": target}
        self.installed.append(rec)
        log.info("marketplace: scenario %s imported as %s", name, target)
        return rec

    def _import_tool(self, name: str, as_name: str | None) -> dict:
        tools = self._tools()
        tool = tools.get(name) if tools is not None else None
        if tool is None:
            raise KeyError(f"tool not found in live registry: {name!r}")
        alias = as_name or name
        if alias != name and tools.get(alias) is not None:
            raise ValueError(f"tool alias already exists: {alias!r}")
        tools.register(alias, tool.fn, tool.description)
        rec = {"kind": "tool", "name": name, "as": alias}
        self.installed.append(rec)
        log.info("marketplace: tool %s imported as %s", name, alias)
        return rec

    def _tools(self):
        if self.tasks is None or self.tasks.factory is None:
            return None
        return self.tasks.factory.tools
