---
description: 运行一次仿真任务（自动分解规划-仿真-审阅流程）
agent: circuit-architect
---

执行任务：$ARGUMENTS

要求：
1. 先加载相关 skill（testbench-gen / spice-debug / spec-check）
2. 用项目框架（circuit_agent CLI 或 MCP eda-sim）执行仿真
3. 最终给结论 + 数据依据，并把结论写入项目记忆
