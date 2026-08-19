"""统一元数据 API（M-E1）：设计对象产物链关系图（nodes + edges）。

数据源全部真实存在：tasks / steps / tool_calls / scenarios / eval_runs 五表
+ data/runs/{task_id}/ 产物文件 + data/memory/ 记忆文件。

关系边（可证伪）：
- task --has_step--> step（steps 表）
- step --produced--> artifact（data/runs/{task_id}/{safe_step_name}.{stdout|stderr|log}.txt）
- task --invoked--> tool_call（tool_calls 表）
- task --validates--> scenario（场景名出现在 user_request 中）
- eval_run --evaluated--> scenario（results_json 内场景）
- task --recorded_in--> memory（task_id 出现在记忆文件内容中）
"""
from __future__ import annotations

import json
import logging
from pathlib import Path

log = logging.getLogger("app.metadata")


def _safe_step_name(name: str) -> str:
    return "".join(c if c.isalnum() or c in "-_" else "_" for c in name)


class MetadataService:
    def __init__(self, db, runs_root: str | Path = "data/runs",
                 memory_dir: str | Path = "data/memory"):
        self.db = db
        self.runs_root = Path(runs_root)
        self.memory_dir = Path(memory_dir)

    # ------------------------------------------------------------- 清单
    def design_objects(self) -> dict:
        """设计对象清单（按类型统计 + 关系类型）。"""
        counts = {
            "tasks": self.db.query_one("SELECT COUNT(*) AS c FROM tasks")["c"],
            "steps": self.db.query_one("SELECT COUNT(*) AS c FROM steps")["c"],
            "tool_calls": self.db.query_one("SELECT COUNT(*) AS c FROM tool_calls")["c"],
            "scenarios": self.db.query_one("SELECT COUNT(*) AS c FROM scenarios")["c"],
            "eval_runs": self.db.query_one("SELECT COUNT(*) AS c FROM eval_runs")["c"],
            "artifacts": sum(
                1 for d in self._task_dirs() for f in d.iterdir() if f.is_file()
            ),
            "memories": len(list(self.memory_dir.glob("*.json"))) if self.memory_dir.is_dir() else 0,
        }
        return {"counts": counts, "relations": [
            "task--has_step->step", "step--produced->artifact",
            "task--invoked->tool_call", "task--validates->scenario",
            "eval_run--evaluated->scenario", "task--recorded_in->memory",
        ]}

    # ------------------------------------------------------------- 单任务链路
    def lineage(self, task_id: str) -> dict:
        task = self.db.query_one(
            "SELECT id, user_request, status, created_at, finished_at FROM tasks WHERE id=?",
            (task_id,),
        )
        if task is None:
            raise KeyError(f"task not found: {task_id}")
        plan = self._plan_agents(task_id)
        nodes: list[dict] = [{"type": "task", **task, "id": f"task:{task_id}"}]
        edges: list[dict] = []

        for s in self.db.query(
            "SELECT seq, name, status, started_at, finished_at FROM steps"
            " WHERE task_id=? ORDER BY seq", (task_id,)
        ):
            sid = f"step:{task_id}:{s['seq']}"
            nodes.append({"id": sid, "type": "step", "agent": plan.get(s["name"]), **s})
            edges.append({"src": f"task:{task_id}", "rel": "has_step", "dst": sid})

        for art in self._artifacts(task_id):
            aid = f"artifact:{task_id}:{art['name']}"
            nodes.append({"id": aid, "type": "artifact", **art})
            stem = art["name"].rsplit(".", 2)[0] if art["name"].count(".") >= 2 else art["name"]
            step = next((n for n in nodes if n["type"] == "step"
                         and _safe_step_name(n["name"]) == stem), None)
            if step is not None:
                edges.append({"src": step["id"], "rel": "produced", "dst": aid})
            else:
                edges.append({"src": f"task:{task_id}", "rel": "produced", "dst": aid})

        for tc in self.db.query(
            "SELECT id, tool, ok, latency_ms FROM tool_calls WHERE task_id=? ORDER BY id",
            (task_id,)
        ):
            cid = f"tool_call:{tc['id']}"
            nodes.append({"type": "tool_call", **tc, "id": cid})
            edges.append({"src": f"task:{task_id}", "rel": "invoked", "dst": cid})

        for sc in self._matching_scenarios(task["user_request"]):
            nodes.append({"id": f"scenario:{sc['name']}", "type": "scenario", **sc})
            edges.append({"src": f"task:{task_id}", "rel": "validates", "dst": f"scenario:{sc['name']}"})

        for mem in self._matching_memories(task_id):
            nodes.append({"id": f"memory:{mem}", "type": "memory", "file": mem})
            edges.append({"src": f"task:{task_id}", "rel": "recorded_in", "dst": f"memory:{mem}"})

        return {"task_id": task_id, "nodes": nodes, "edges": edges}

    # ------------------------------------------------------------- 全库图
    def graph(self, task_limit: int = 50) -> dict:
        """全库关系图（默认最近 task_limit 个任务，防无界载荷）。"""
        nodes: list[dict] = []
        edges: list[dict] = []
        seen: set[str] = set()

        def add(node: dict) -> None:
            if node["id"] not in seen:
                seen.add(node["id"])
                nodes.append(node)

        tasks = self.db.query(
            "SELECT id, user_request, status, created_at FROM tasks"
            " ORDER BY created_at DESC LIMIT ?", (task_limit,)
        )
        scenario_nodes = {
            s["name"]: {"id": f"scenario:{s['name']}", "type": "scenario",
                        "analysis": s["analysis"], "corner": s["corner"]}
            for s in self.db.query("SELECT name, analysis, corner FROM scenarios")
        }
        for t in tasks:
            tid = t["id"]
            add({"type": "task", **t, "id": f"task:{tid}"})
            lin = self.lineage(tid)
            for n in lin["nodes"][1:]:
                add(n)
            edges.extend({"src": e["src"], "rel": e["rel"], "dst": e["dst"]} for e in lin["edges"])

        for run in self.db.query("SELECT id, report_path, started_at FROM eval_runs"):
            rid = f"eval_run:{run['id']}"
            add({"type": "eval_run", **run, "id": rid})
            row = self.db.query_one("SELECT results_json FROM eval_runs WHERE id=?", (run["id"],))
            names = {r.get("name") for r in json.loads(row["results_json"] or "[]")}
            for name in names:
                if name in scenario_nodes:
                    add(scenario_nodes[name])
                    edges.append({"src": rid, "rel": "evaluated", "dst": f"scenario:{name}"})
        # 场景节点全量入图（被评估或被验证的已由上方加入，其余孤立场景也可见）
        for sc in scenario_nodes.values():
            add(sc)
        return {"nodes": nodes, "edges": edges}

    # ------------------------------------------------------------- 内部
    def _task_dirs(self) -> list[Path]:
        if not self.runs_root.is_dir():
            return []
        return [d for d in self.runs_root.iterdir() if d.is_dir()]

    def _artifacts(self, task_id: str) -> list[dict]:
        d = self.runs_root / task_id
        if not d.is_dir():
            return []
        return [{"name": f.name, "size": f.stat().st_size} for f in sorted(d.iterdir()) if f.is_file()]

    def _plan_agents(self, task_id: str) -> dict[str, str]:
        row = self.db.query_one("SELECT plan_json FROM tasks WHERE id=?", (task_id,))
        if row is None or not row["plan_json"]:
            return {}
        try:
            return {s.get("name"): s.get("agent") for s in json.loads(row["plan_json"])}
        except (ValueError, AttributeError):
            return {}

    def _matching_scenarios(self, user_request: str) -> list[dict]:
        return [
            {"name": r["name"], "analysis": r["analysis"], "corner": r["corner"]}
            for r in self.db.query("SELECT name, analysis, corner FROM scenarios")
            if r["name"] in user_request
        ]

    def _matching_memories(self, task_id: str) -> list[str]:
        if not self.memory_dir.is_dir():
            return []
        out = []
        for f in self.memory_dir.glob("*.json"):
            try:
                if task_id in f.read_text(encoding="utf-8"):
                    out.append(f.name)
            except OSError:
                continue
        return out
