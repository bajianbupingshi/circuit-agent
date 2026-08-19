# 完整 Agent 落地方案设计（v3 精简版）

> 目标：把现有「仿真电路领域 AI Agent 框架」升级为**完整可用的 Agent**（服务化、Web 交互、持久化、人工介入、领域扩展），面向校招简历/面试展示，不做生产级交付。
> 基线：2026-08 代码库（18 个测试文件，96 用例全绿）。
>
> **v3 修订（2026-08-18，面向 AI 实施精简）**：砍掉 12 项低收益复杂度（见 §0.1）。数据库 10 表 → **4 表**；侵入领域层 4 文件 → **2 文件**（executor.py + config.py）；场景 10 → **9 + 1 可选**；API 端点 14 → **11**（去认证）；Web 4 视图 → **3 视图**。核心卖点全保留：审批闭环（挂起/恢复）、SSE 实时推送、场景回归。
> **AI 实施口径**：瓶颈是验证回路（真实 LLM 调试、ngspice 网表迭代），非代码产出。M0–M3 约 1 个工作日，M4 约 1 个工作日。

---

## 0. 决策摘要

| 决策点 | 选择 |
|---|---|
| 目标定位 | 校招简历/面试项目：可运行、可演示、可讲清设计取舍 |
| 交付形态 | FastAPI 服务 + 极简 Web 界面（CLI 保留） |
| 运行环境 | Windows 本机（不做容器化） |
| LLM 接入 | 外部 API，复用现有 gateway（路由/限流/降级） |
| 持久化 | SQLite（stdlib sqlite3，WAL 模式，4 张表） |
| 审批策略 | TaskService 规则注入（仿真前置审批单规则）；LLM 不参与审批决策 |
| 领域范围 | ngspice + SKY130，场景 9 + 1 可选，golden 同步扩容 |

**原则**：复用现有模块，只加「没有的层」；每项复杂度必须对应一个可演示/可讲的价值，否则砍。

### 0.1 v3 精简清单（砍什么、为什么）

| 砍掉 | 理由 |
|---|---|
| api_tokens 表 + Token 认证 | 本机单用户演示，无暴露面；面试作为"取舍"讲点 |
| trace_events 表 + Last-Event-ID 断线重放 | steps/tasks 表即时间线；断线=前端重拉详情+重订阅，实现减半 |
| jobs 表 + JobQueue on_state_change 回调 | 任务历史由 tasks/steps 承担；**JobQueue 零改动** |
| memory_projects/memory_cases 表 + on_persist 回调 | MemoryStore JSON 已可用，记忆 API 直接读 store；**store.py 零改动** |
| sim_runs 表 | 仿真结果已在 steps.output_json |
| eval_results 表 | 并入 eval_runs.results_json（单表存批次+明细） |
| /metrics Prometheus 端点 | /healthz + 任务列表足够演示 |
| 断点续跑 | 重跑=提交新任务，steps 表结构本身已留审计能力 |
| EventBus 独立模块 | 并入 TaskService（每任务一个 asyncio.Queue） |
| Web「记忆/案例」视图 | 3 视图（任务/详情/评估）够讲 |
| 场景 6 真实 BJT 带隙（v2 编号） | 全方案唯一研究型风险项，转**可选加分项**；行为级带隙（场景 4）已覆盖方法论 |
| 审批规则第 2 条（review fail 后审批）+ 超时配置 | 单规则已讲清机制；规则表保留扩展位 |

**不可精简项**：Executor 三钩子（审批闭环核心）、WAL+单写者（正确性非装饰）、SSE 实时推送（演示体验）、审批规则、路径占位符治理（可移植性）、PlanError 重试 2 次、每任务独立工作目录、/healthz。

---

## 1. 现状盘点（已核实代码）

### 1.1 已有（复用不动）
- 编排层：planner / executor（toposort + 顺序执行 + 退避重试，重试耗尽即终止，无失败回退 debug 分支）
- Agent 层：simulation / debugger / knowledge / reviewer，统一 `async run(step, context)` 接口
- 工具层：ngspice 适配、网表校验、日志解析（噪声白名单）、波形解析、工具注册表
- 网关：LLM 路由 + 限流 + fallback + 成本统计
- 异步队列：进程内 asyncio JobQueue（并发 8、超时、终态事件）——**v3 零改动**
- 记忆：JSON 原子写、关键词案例检索、Chroma 可选——**v3 零改动**
- 评估：metrics.py + eval_regression.py（4 场景硬编码 + 绝对路径）+ golden_set.json
- 安全：网表校验、ngspice 注入测试

### 1.2 缺失（本次要补的）
1. 无服务入口（只有 CLI）
2. 任务不持久（JobQueue 全内存，重启即丢、无历史）
3. 无人工介入（不能暂停/审批）
4. 无前端
5. 知识语料为空（data/docs 不存在）
6. 场景硬编码且含绝对路径

---

## 2. 目标架构

```
┌──────────────────────────────────────────────┐
│ 交互层: Web UI (vanilla JS + SSE) │ CLI(保留) │
└──────────────────┬───────────────────────────┘
                   ▼
┌──────────────────────────────────────────────┐
│ API 层 app/api (FastAPI): REST + SSE, 无认证 │
└──────────────────┬───────────────────────────┘
                   ▼
┌──────────────────────────────────────────────┐
│ 应用层 app/services                           │
│ TaskService(编排+审批+事件分发) │ EvalService │
└──────┬─────────────────────────┬─────────────┘
       ▼                         ▼
┌──────────────┐        ┌─────────────────────┐
│ 领域层(复用)  │        │ 持久化 SQLite(4 表)  │
│ agents/tools │        │ tasks/steps/        │
│ memory/gateway│       │ scenarios/eval_runs │
└──────────────┘        └─────────────────────┘
```

**核心数据流**：
```
POST /api/tasks {需求文本}
  → TaskService 建任务(入库) → planner 出计划(PlanError 重试 2 次) → steps 入库
  → 逐 step 执行(executor 三钩子)：step_start/step_end 事件 + steps 表更新
  → step.agent == "simulation" 且审批开 → 任务置 WAITING_APPROVAL → SSE approval_required → executor 挂起
  → POST /api/tasks/{id}/approve|reject → 恢复执行或终止
  → 完成: 结果/指标入库 → SSE task_done
```

**依赖纪律**：`app → circuit_agent` 单向。领域层对持久化/事件一无所知（仅 executor 加可选钩子、config 加一项），禁止 import app 或 sqlite3。

---

## 3. 模块设计

### 3.1 持久化层（4 张表，SQLite + WAL）

**库文件**：`data/app.db`。**迁移**：版本化 SQL 脚本（`db/migrations/001_init.sql`），启动按版本号执行，不引 alembic。

| 表 | 用途 | 关键字段 |
|---|---|---|
| tasks | 顶层任务 | id, user_request, status(pending/running/waiting_approval/done/failed/cancelled), plan_json, result_json, error, created_at, finished_at |
| steps | 编排步骤（进度+审计） | id, task_id, seq, name, status, input_json, output_json, error, started_at, finished_at |
| scenarios | 场景注册表（替代硬编码） | name, analysis, netlist_text, spec_json, theory_json, corner, active |
| eval_runs | 回归批次（含明细） | id, results_json, report_path, started_at, finished_at |

**并发纪律**：连接 `check_same_thread=False` + `PRAGMA journal_mode=WAL; busy_timeout=5000; foreign_keys=ON`；全部写经同一把 `threading.Lock` + 共享写连接（写频率仅 step 边界级）；写走 `asyncio.to_thread` 不阻塞事件循环；读用独立按需连接。

**路径治理**：netlist_text 禁止绝对路径（迁移脚本校验）；PDK 引用占位符 `{PDK_TT_MODELS}` 等，加载时由 config 解析；config.py 新增 `pdk_dir`（.env `PDK_DIR=...`），ngspice 复用 `NGSPICE_BIN`。

**circuit_agent 全部改动 = 2 个文件**：
- `orchestration/executor.py`：三钩子（见 3.3.1，默认 None 行为不变）
- `config.py`：+pdk_dir

`jobs/queue.py`、`memory/store.py`、其余全部零改动——现有 58 用例即回归契约。

### 3.2 API 层（11 端点，无认证）

**新增依赖**：`fastapi` + `uvicorn`（仅此两个；SSE 手写）。

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | /api/tasks | 提交任务（body: {request}） |
| GET | /api/tasks | 任务列表（状态过滤） |
| GET | /api/tasks/{id} | 详情（含 steps 时间线，断线恢复数据源） |
| GET | /api/tasks/{id}/events | SSE 实时事件流（仅 live，不重放） |
| POST | /api/tasks/{id}/approve | 审批通过 |
| POST | /api/tasks/{id}/reject | 审批驳回（附理由） |
| POST | /api/tasks/{id}/cancel | 取消任务 |
| POST | /api/eval/runs | 触发场景回归（可选场景子集） |
| GET | /api/eval/runs/{id} | 回归结果（含报告 markdown） |
| GET | /api/scenarios | 场景注册表 |
| GET | /healthz | 存活 + 依赖检查（ngspice 可执行 / LLM 配置存在 / DB 可写） |

**SSE**：TaskService 内每任务一个 `asyncio.Queue`；事件类型 `plan / step_start / step_end / tool_call / approval_required / task_done / task_failed`。断线恢复 = 前端重拉 `GET /api/tasks/{id}`（steps 全量）+ 重开 EventSource。

### 3.3 应用层

#### 3.3.1 Executor 三钩子（唯一核心改造）

现状：`Executor.run()` 单体循环，无挂起点、无事件发射。改造只在 step 边界插入可选钩子，主循环结构不变：

```python
class Executor:
    def __init__(self, planner, agents, max_retries=2, retry_backoff_s=1.0,
                 on_step_start=None,   # async (step, done) -> None
                 on_step_end=None,     # async (step, done) -> None
                 approval_gate=None):  # (step) -> Awaitable[bool] | None
```

- `approval_gate(step)` 返回 None → 直接执行；返回 awaitable → executor `await`
- TaskService 侧 gate：命中规则 → 任务置 WAITING_APPROVAL + 发事件 + `await asyncio.Event` → approve 返回 True；reject 抛 `ApprovalRejected` → executor 捕获后终止任务（不走重试）
- 三回调默认 None：**现有行为完全不变，58 用例即契约测试**
- `PlanStep` 不动：LLM 生成的 plan 不含任何审批字段，流程控制全在规则层

#### 3.3.2 审批规则（单规则起步，表驱动可扩展）

| 规则 | 触发条件 | 默认 | 配置 |
|---|---|---|---|
| 仿真前置审批 | step.agent == "simulation" | 开 | APPROVAL_ON_SIMULATE（.env） |

等待审批无超时（挂起即挂起，演示手动控制）。规则求值只依赖 step 静态字段，确定性可测。

#### 3.3.3 TaskService.run(task_id)

1. planner 生成计划（PlanError 重试 2 次，仍失败 → 任务 failed，LLM 原始输出存 error）→ steps 入库 → 发 plan 事件
2. 逐 step 执行（注入三钩子）：开始/结束写库+发事件；工具调用发 tool_call 事件
3. 审批：规则命中 → gate 挂起（3.3.1）
4. 失败：沿用 executor 退避重试（max_retries=2），耗尽 → 任务 failed（重跑=新任务）
5. 完成：结果+指标（复用 metrics.py）写 tasks，发 task_done

#### 3.3.4 EvalService

从 scenarios 表取场景（占位符经 config 解析）→ 逐场景执行（复用 eval_regression 逻辑）→ 结果写 eval_runs（results_json）→ 生成报告 markdown。

### 3.4 Web UI（3 视图，零构建）

单页 `app/web/`（vanilla JS + fetch + EventSource，无 node/构建工具）：

1. **任务**：需求输入（示例下拉）+ 提交；任务列表（状态徽章/耗时）
2. **任务详情**：步骤时间线（状态/输入输出摘要/耗时）+ 实时事件流 + 审批按钮区 + 结果区（指标表+结论+报告）
3. **评估**：场景表格 + "跑回归"按钮 + 最近结果

### 3.5 领域扩展：场景 9 + 1 可选

| # | 场景 | 分析 | 理论对照 | 备注 |
|---|---|---|---|---|
| 1 | RC 低通滤波器 | .ac | fc=159.15Hz | 已有 |
| 2 | LDO 负载调整率（SKY130） | .tran | 0.375 mV/mA 行为级 | 已有 |
| 3 | 五管 OTA 开环（SKY130） | .ac | gm·Rout 38.5dB | 已有 |
| 4 | 带隙基准 TC（行为级） | .dc | k=10 近零 TC | 已有 |
| 5 | 五管 OTA 闭环稳定性 | .tran | 阶跃法交叉验证 PM | 新增 |
| 6 | 共源放大器（SKY130） | .ac | A0=gm·Rout | 新增 |
| 7 | 电流镜（SKY130） | .op/.dc | Iout/Iref=W 比例 | 新增 |
| 8 | Sallen-Key 有源滤波器 | .ac | fc、Q 解析式 | 新增 |
| 9 | 施密特触发器迟滞（SKY130） | .dc | 双向扫描取上下阈值，迟滞=差值 | 新增 |
| 可选 | 真实 BJT 带隙（npn_05v5） | .dc/.op | Vref≈1.2V + 启动引导 | 加分项，不阻塞交付 |

场景标准：**有解析解可自证 + 可评估 + 面试可讲**。语料 3-5 篇（PDK 文档/设计规范摘录）。

### 3.6 安全与可观测（够用即可）

- 每任务独立工作目录 `data/runs/{task_id}/`（网表/日志/产物隔离）；复用网表校验与注入防护
- /healthz（ngspice 可执行、LLM 配置存在、DB 可写）；结构化日志
- 认证取舍：本机单用户不做，接口层预留中间件位（面试讲点）

---

## 4. 目录结构

```
长鑫/
├── app/                           # 新增
│   ├── main.py                    # FastAPI 入口
│   ├── api/                       # tasks.py / eval.py / health.py
│   ├── services/                  # task_service.py(含事件分发) / eval_service.py
│   ├── db/                        # db.py(WAL/单写者锁/迁移) + migrations/001_init.sql
│   └── web/                       # index.html / app.js / style.css
├── src/circuit_agent/             # 仅 2 处小改：
│   ├── orchestration/executor.py  #   +三钩子（默认 None 行为不变）
│   └── config.py                  #   +pdk_dir
├── scripts/eval_regression.py     # SCENARIOS 改读 scenarios 表（可独立跑）
├── .env                           # +PDK_DIR
├── data/
│   ├── app.db                     # 4 表（WAL）
│   ├── runs/{task_id}/
│   ├── docs/                      # 语料 3-5 篇
│   └── golden/                    # 9 场景
└── docs/design_full_agent.md      # 本文档
```

---

## 5. 里程碑（AI 实施口径）

| 里程碑 | 内容 | 验收 |
|---|---|---|
| M0 前置检查 | LLM key/端点 1 次真实调用（planner smoke） | 收到合法 JSON 计划；401 先换 key |
| M1 数据层 | 4 表 schema+迁移、scenarios 入库（占位符+校验）、golden 迁移 | 新增 pytest 通过；旧 58 用例全绿 |
| M2 服务层+审批闭环 | executor 三钩子 + FastAPI + REST + SSE + 规则审批 + PlanError 重试 + /healthz | curl 提交→SSE 全流程→curl approve→task_done |
| M3 交互层 | Web 3 视图（纯前端） | 浏览器完整跑任务：提交→进度→审批→结果 |
| M4 领域收尾 | 5 新场景 + EvalService + 语料 3-5 篇 + golden 扩容 | 一键回归 9 场景全 PASS |

**时间口径**：AI 实施下 M0–M3 约 1 个工作日（大头是 M2 真实 LLM 端到端调试），M4 约 1 个工作日（大头是 ngspice 网表迭代：OTA 稳定性、施密特双向扫描需几轮调试）。每个里程碑独立可演示，任一阶段可停。

---

## 6. 测试策略

- 现有用例保持全绿（= "钩子默认 None 行为不变"的契约证明）
- 新增：executor 钩子契约（默认 None 输出与改造前一致；gate 挂起/恢复/驳回各一条）；db（迁移/CRUD/WAL 并发）；TaskService（状态机/审批规则/PlanError 重试，mock LLM 与 ngspice）；API（TestClient）+ SSE 流
- 集成：9 场景回归为最终验收门

---

## 7. 新增依赖（最小化）

```
fastapi, uvicorn          # 唯一硬新增（pyproject 已预留 server extra）
# 其余全部 stdlib / 现有依赖
```

---

## 8. 风险与备选

| 风险 | 应对 |
|---|---|
| LLM key 前缀异常（`tvly-dev-`，非 Google `AIza` 格式） | M0 真实调用验证，401 先换 key；PlanError 重试兜底 |
| Executor 改造回归 | 钩子默认 None + 58 用例契约；单独提交先绿后并 |
| OTA 相位裕度受 BSIM4×ngspice 限制 | 时域阶跃/闭环峰值交叉验证，文档明示 |
| Windows 并发 ngspice | 每任务独立目录 + JobQueue 并发上限（已有）+ 超时兜底 |
| SQLite 并发写 | WAL + 单写者锁 + busy_timeout + to_thread |
| （可选）BJT 带隙不收敛 | 可选项不阻塞交付；收敛则加分，不收敛记录 known limitation |

---

## 9. 简历价值增量

1. **服务化**：FastAPI + REST + SSE 流式推送
2. **数据库设计**：4 表任务/步骤/场景/回归模型，WAL 并发纪律，迁移策略
3. **Human-in-the-loop**：规则驱动审批（LLM 不参与流程控制）、Agent 挂起/恢复
4. **架构取舍**：回调注入保持领域层近零侵入（58 用例即契约）、砍认证/砍重放等精简决策本身即面试考点
5. **领域纵深**：9 场景回归 + OTA 稳定性/施密特迟滞的工程处理
6. 全部可演示：浏览器提交"验证 LDO 负载调整率"→ 逐步执行 → 审批 → 出报告
