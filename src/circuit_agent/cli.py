"""CLI：组装全部组件并执行任务。"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys

from .agents.debugger import DebugAgent
from .agents.knowledge import KnowledgeAgent
from .agents.reviewer import ReviewerAgent
from .agents.simulation import SimulationAgent
from .config import get_settings
from .gateway.router import Gateway
from .jobs.queue import JobFailedError, JobQueue
from .memory.store import MemoryStore
from .orchestration.executor import Executor
from .orchestration.planner import Planner
from .tools.eda.ngspice import NetlistSecurityError, run_simulation, validate_netlist
from .tools.parsers.log_parser import parse_sim_log
from .tools.registry import ToolRegistry
from .tools.spec import check_spec


def build_components():
    """共享组件接线：gateway/tools/memory/jobs/agents/planner（CLI 与 Web 服务共用）。"""
    settings = get_settings()
    gateway = Gateway(rpm=settings.rate_limit_rpm)
    tools = ToolRegistry()
    tools.register("parse_sim_log", parse_sim_log, "解析仿真日志为结构化错误")
    tools.register("run_simulation", run_simulation, "运行 SPICE 仿真（ngspice）")
    tools.register("check_spec", check_spec, "规格比对：.meas 输出 × spec 表")
    memory = MemoryStore()

    def _search_cases(query: str, k: int = 3) -> list[dict]:
        """检索历史故障案例库（cases_*.json）。"""
        return memory.search_cases(query, k)

    tools.register("search_cases", _search_cases, "检索历史故障案例库")
    jobs = JobQueue(settings.max_concurrent_sims)
    agents = {
        "simulation": SimulationAgent(gateway, tools, memory, jobs),
        "debug": DebugAgent(gateway, tools, memory),
        "knowledge": KnowledgeAgent(gateway, tools, memory),
        "review": ReviewerAgent(gateway, tools, memory),
    }
    planner = Planner(gateway)
    return gateway, tools, memory, jobs, agents, planner


def build_app():
    """Gateway 兼容 LLMClient 接口，直接注入 Planner/Agents，使限流与降级生效。"""
    gateway, _tools, _memory, jobs, agents, planner = build_components()
    executor = Executor(planner, agents)
    return executor, gateway, jobs


async def run_sim_async(netlist: str, jobs: JobQueue, timeout_s: int | None = None) -> dict:
    """网表仿真走异步任务队列，不阻塞事件循环。"""
    netlist = validate_netlist(netlist)
    job_id = jobs.submit("run_sim", {"netlist": netlist, "timeout_s": timeout_s})
    return await jobs.await_result(job_id, timeout_s=timeout_s or 7200)


def main() -> None:
    parser = argparse.ArgumentParser(description="仿真电路 AI Agent")
    sub = parser.add_subparsers(dest="cmd")

    run = sub.add_parser("run", help="执行一个任务")
    run.add_argument("task", help="自然语言任务描述")

    sim = sub.add_parser("sim", help="直接运行网表仿真")
    sim.add_argument("netlist", help="SPICE 网表文件路径")
    sim.add_argument("--timeout", type=int, default=None, help="仿真超时秒数")

    dbg = sub.add_parser("debug", help="解析仿真日志")
    dbg.add_argument("log", help="日志文件路径")

    args = parser.parse_args()
    executor, gateway, jobs = build_app()

    if args.cmd == "run":
        result = asyncio.run(executor.run(args.task))
        for step in result.step_results:
            print(f"[{step.status}] {step.name}: {step.description}")
        print(json.dumps({"ok": result.ok, "error": result.error}, ensure_ascii=False))
    elif args.cmd == "sim":
        try:
            with open(args.netlist, encoding="utf-8") as f:
                netlist = f.read()
            out = asyncio.run(run_sim_async(netlist, jobs, args.timeout))
        except NetlistSecurityError as e:
            print(f"网表安全校验失败: {e}", file=sys.stderr)
            raise SystemExit(2)
        except JobFailedError as e:
            print(f"仿真任务失败: {e}", file=sys.stderr)
            raise SystemExit(3)
        print(json.dumps(out, ensure_ascii=False)[:4000])
    elif args.cmd == "debug":
        with open(args.log, encoding="utf-8", errors="ignore") as f:
            log_text = f.read()
        print(json.dumps(parse_sim_log(log_text), ensure_ascii=False, indent=1)[:4000])
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
