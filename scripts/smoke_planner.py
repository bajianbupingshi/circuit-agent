"""M0 前置检查：planner 链路真实 LLM 调用 smoke。

用法: python scripts/smoke_planner.py
判定: 打印合法计划步骤 + "OK" = key/端点可用，M1 可开工；
      401/404/连接错误/超时 = 先修复配置再开工。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from circuit_agent.config import get_settings
from circuit_agent.gateway.router import Gateway
from circuit_agent.orchestration.planner import Planner

s = get_settings()
print(f"provider={s.llm_provider} model={s.llm_model} base_url={s.openai_base_url}")

steps = Planner(Gateway(rpm=10)).plan("验证一个 RC 低通滤波器的 -3dB 截止频率约为 159Hz")
for st in steps:
    print(f"  {st.name} | {st.type} | {st.agent} | depends={st.depends}")
print("OK: planner 链路可用，M1 可开工")
