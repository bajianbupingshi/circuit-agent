# M-B3 token baseline 对比报告

- 生成时间：2026-08-19 02:22，确定性可复现（无 LLM 依赖）
- 口径：长任务 = 5 步 × ~2.4KB 仿真日志；baseline = 步骤结果原文拼接进二次规划上下文；优化后 = SessionMemory 事实摘要（compress 头尾折叠，上限 1500 chars）；token = chars/4

## 结果

| 任务 | baseline tokens | 优化后 tokens | 降幅 |
|---|---|---|---|
| 验证 LDO 负载调整率（0~50mA … | 2023 | 374 | 82% |
| 五管 OTA 开环增益与单位增益带宽验证… | 2023 | 374 | 82% |
| 带隙基准 TC 扫描（-20~100°C… | 2022 | 374 | 82% |
| 施密特触发器迟滞窗口验证（高/低阈值与回… | 2017 | 374 | 81% |
| Sallen-Key 二阶低通截止频率与… | 2023 | 374 | 82% |

**平均：baseline 2022 tokens → 优化后 374 tokens，降低 81%（验收门槛 ≥30%）**

## 机制说明

- 会话工作记忆（`memory/session.py`）：任务完成后按 project 记录步骤事实（压缩为摘要）；
- 二次提问：`TaskService._plan_with_retry` 注入 `session.context_for(project)`，规划器看到已答事实，不再重复安排已完成的仿真；
- 压缩：`compress_text` 头部 60% + 尾部 30% 保留，中间折叠（错误信息多在尾部，保留可诊断性）。

> 注：口径为估算 token（chars/4），两侧同口径，相对降低率不受口径影响。真实 usage 统计见 llm.py UsageStats（M-A3 成本报表消费）。
复现：`py -3.12 scripts\token_baseline.py`