# 架构文档

## 总体分层

```
┌─────────────────────────────────────────────────────────┐
│ 用户入口: opencode CLI / circuit-agent CLI / API 网关    │
├─────────────────────────────────────────────────────────┤
│ 编排层  Planner → Executor(plan-execute-verify)          │
├─────────────────────────────────────────────────────────┤
│ Agent层 simulation / debug / knowledge / review          │
├─────────────────────────────────────────────────────────┤
│ 工具层  注册表 + EDA适配器(ngspice/spectre/OCEAN)         │
│         + 解析器(log/波形/测量) + MCP server             │
├─────────────────────────────────────────────────────────┤
│ 横切能力  memory(项目记忆/案例库) knowledge(RAG)          │
│          jobs(异步任务状态机) evaluation(评估)           │
├─────────────────────────────────────────────────────────┤
└─────────────────────────────────────────────────────────┘
```

## 模块职责

| 模块 | 职责 | 关键文件 |
|---|---|---|
| gateway | LLM 路由、限流、成本配额、fallback | `gateway/llm.py`, `gateway/router.py` |
| orchestration | 任务规划、执行循环 | `orchestration/planner.py`, `executor.py` |
| agents | 仿真/排错/知识/审阅四类 Agent | `agents/*.py` |
| tools | 工具注册表、EDA 适配器、解析器 | `tools/registry.py`, `tools/eda/`, `tools/parsers/` |
| memory | 项目语义记忆(JSON) + 向量库(可选 Chroma) | `memory/store.py` |
| knowledge | 文档分块模型与检索（经 memory.store） | `knowledge/models.py` |
| jobs | 异步仿真任务队列与状态机 | `jobs/queue.py`, `jobs/models.py` |
| evaluation | golden set 评测、领域指标 | `evaluation/metrics.py` |

## opencode 集成

- `opencode.json`：默认 agent=circuit-architect，MCP=eda-sim，插件=eda_telemetry
- `.opencode/agents/`：主控 + 4 个子 Agent（subagent 模式，由主控调度）
- `.opencode/skills/`：spice-debug / testbench-gen / spec-check / pdk-knowledge / layout-review
- `.opencode/commands/`：sim / debug / ask-pdk 快捷命令
- `mcp/eda_sim/server.py`：run_simulation / parse_sim_log_tool / check_spec
- `.opencode/plugin/eda_telemetry.ts`：EDA 工具调用延迟/失败统计

## 关键设计决策

1. **异步仿真**：仿真任务经 JobQueue 提交，状态机 pending→running→done/failed/timeout/cancelled，Agent 用 await_result 等待完成事件（终态非 done 抛 JobFailedError）——避免长仿真阻塞编排。
2. **确定性工具优先**：网表生成/日志解析/波形解析都是确定性代码，LLM 只做决策与解释，幻觉被 dry-run 与解析器拦截。
3. **记忆挂载设计对象**：项目记忆以 `data/memory/<project>.json` 组织，案例库 `cases_*.json` 支持关键词检索，可无缝换向量检索。
4. **评估闭环**：`data/golden/golden_set.json` 存历史真实项目（日志→根因、规格→达标），用 GoldenEvaluator 量化 收敛成功率/规格通过率/排错命中率。

## 演进路径

- P0(已搭骨架)：仿真助手、日志排错、规格比对、知识 RAG、数据中台接口
- P1：接入真实 EDA 工具（spectre/hspice 适配器）、Chroma 向量库、FastAPI 网关服务
- P2：LLM+数值优化器混合的设计优化闭环、Multi-Agent 评估体系落地

## 目录速览

```
src/circuit_agent/        框架源码
mcp/eda_sim/              EDA MCP server
.opencode/                opencode agents/skills/commands/plugin
data/                     记忆/知识/案例/golden(运行时生成)
examples/                 示例网表
tests/                    单元测试
docs/                     架构与评估文档
```
