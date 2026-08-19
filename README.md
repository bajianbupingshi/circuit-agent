# circuit-agent — 仿真电路领域 AI Agent 框架

面向存储/模拟芯片设计场景的企业级 Agent 框架：任务规划、工具协议化调用、三层记忆管理、多 Agent 编排、corner 并行仿真、失败自治重规划（RePlan）、故障注入自愈、统一元数据产物链、场景回归评估与 CI 门禁。

- Web 服务：`py -3.12 -m uvicorn app.main:app --port 8600` → http://127.0.0.1:8600（任务提交/SSE 实时进度/审批闭环/场景回归）
- 场景回归：`py -3.12 scripts\eval_regression.py`（9 场景，CI 门禁同款）
- 生产级能力报告：`docs/benchmark.md`（并发）、`docs/fault_injection.md`（容灾）、`docs/kb_hit_rate.md`（知识库）、`docs/token_baseline.md`（记忆）、`docs/multimodal_poc.md`（多模态）

## 快速开始

```powershell
# Python 3.10+（本机验证环境：py -3.12）
py -3.12 -m pip install -e ".[test]"

# 跑单元测试
py -3.12 -m pytest -q

# 解析仿真日志
py -3.12 -m circuit_agent.cli debug tests\fixtures\logs\convergence_fail.log

# 跑网表仿真（需安装 ngspice 并配置 NGSPICE_BIN）
py -3.12 -m circuit_agent.cli sim examples\rc_filter.cir

# 执行一个自然语言任务（需配置 LLM API Key）
py -3.12 -m circuit_agent.cli run "验证 RC 滤波器的 -3dB 带宽是否大于 100kHz"
```

## opencode 集成

重启 opencode 后生效（配置非热加载）：

- 默认主控 Agent：`circuit-architect`（分派 simulation/debug/knowledge/review 子 Agent）
- 领域 skills：spice-debug / testbench-gen / spec-check / pdk-knowledge / layout-review
- 快捷命令：`/sim "任务"`、`/debug <日志>`、`/ask-pdk <问题>`
- EDA MCP：`run_simulation` / `parse_sim_log_tool` / `check_spec`
- 插件：eda_telemetry（工具调用延迟/失败统计）

## 环境准备

```powershell
Copy-Item .env.example .env
# 填入 LLM API Key（DeepSeek/OpenAI 兼容端点）；安装 ngspice 后确保 NGSPICE_BIN 可执行；PDK 目录配置 PDK_DIR
```

知识库：PDK 文档/设计规范放入 `data/docs/`（.txt/.md），检索命中率评估：`py -3.12 scripts\kb_hit_rate.py`。

## 目录结构

```
src/circuit_agent/        框架源码 (gateway/orchestration/agents/tools/memory/jobs/evaluation/knowledge)
app/                     FastAPI 服务 (api/services/db/web)
mcp/eda_sim/              EDA MCP server
.opencode/                opencode agents/skills/commands/plugin
docs/                     架构/评估/生产级能力报告
data/docs/                知识库语料（10 篇）
tests/                    单元测试（174 用例）
```

详见 `docs/architecture.md`。
