# M-C3 故障注入验证报告

- 生成时间：2026-08-19 02:15，注入 20 例（确定性可复现）
- 自愈机制：网关降级链（Gateway fallback）→ 规划重试（TaskService 3 次语义）→ 步骤退避重试 → 失败重规划（RePlan）→ 仿真修复复跑（真实 ngspice）

**总自愈率：20/20 = 100%**

| # | 类别 | 用例 | 注入 | 自愈路径 | 结果 |
|---|---|---|---|---|---|
| 1 | A 网表错误 | unknown_subckt | ngspice rc=1 | retry×0 → replan×1 → 修复网表复跑 | ✅ 自愈 |
| 2 | A 网表错误 | garbage_line | ngspice rc=1 | retry×0 → replan×1 → 修复网表复跑 | ✅ 自愈 |
| 3 | A 网表错误 | no_ground | ngspice rc=1 | retry×0 → replan×1 → 修复网表复跑 | ✅ 自愈 |
| 4 | A 网表错误 | empty_circuit | ngspice rc=1 | retry×0 → replan×1 → 修复网表复跑 | ✅ 自愈 |
| 5 | A 网表错误 | bad_meas_vector | ngspice rc=1 | retry×0 → replan×1 → 修复网表复跑 | ✅ 自愈 |
| 6 | A 网表错误 | no_sources | ngspice rc=1 | retry×0 → replan×1 → 修复网表复跑 | ✅ 自愈 |
| 7 | A 网表错误 | duplicate_device | ngspice rc=1 | retry×0 → replan×1 → 修复网表复跑 | ✅ 自愈 |
| 8 | B 模型超时 | timeout_once_then_fallback | ReadTimeout | plan 尝试×1（主模型错误 1 次 → backup 服务 1 次） | ✅ 自愈 |
| 9 | B 模型超时 | timeout_always_on_primary | ReadTimeout | plan 尝试×1（主模型错误 1 次 → backup 服务 1 次） | ✅ 自愈 |
| 10 | B 模型超时 | timeout_plan_retry_recovers | ReadTimeout | plan 尝试×1（主模型错误 1 次 → backup 服务 1 次） | ✅ 自愈 |
| 11 | B 模型超时 | timeout_with_agent_replan | ReadTimeout | plan 尝试×1（主模型错误 1 次 → backup 服务 1 次） → agent 失败 → replan×1 | ✅ 自愈 |
| 12 | B 模型超时 | timeout_429_mixed | LLMError | plan 尝试×1（主模型错误 1 次 → backup 服务 1 次） | ✅ 自愈 |
| 13 | B 模型超时 | timeout_full_task_e2e | ReadTimeout | plan 尝试×1（主模型错误 1 次 → backup 服务 1 次） | ✅ 自愈 |
| 14 | C LLM 失败 | http500_fallback | LLMError | plan 尝试×1（主模型错误 1 次 → backup 服务 1 次） | ✅ 自愈 |
| 15 | C LLM 失败 | http500_always | LLMError | plan 尝试×1（主模型错误 1 次 → backup 服务 1 次） | ✅ 自愈 |
| 16 | C LLM 失败 | http429_fallback | LLMError | plan 尝试×1（主模型错误 1 次 → backup 服务 1 次） | ✅ 自愈 |
| 17 | C LLM 失败 | empty_choices_fallback | LLMError | plan 尝试×1（主模型错误 1 次 → backup 服务 1 次） | ✅ 自愈 |
| 18 | C LLM 失败 | conn_error_fallback | ConnectError | plan 尝试×1（主模型错误 1 次 → backup 服务 1 次） | ✅ 自愈 |
| 19 | C LLM 失败 | http500_plan_retry | LLMError | plan 尝试×1（主模型错误 1 次 → backup 服务 1 次） | ✅ 自愈 |
| 20 | C LLM 失败 | http500_with_replan | LLMError | plan 尝试×1（主模型错误 1 次 → backup 服务 1 次） → agent 失败 → replan×1 | ✅ 自愈 |

## 分类统计

- A 网表错误：7/7 自愈
- B 模型超时：6/6 自愈
- C LLM 失败：7/7 自愈

> 说明：A 类注入的修复决策为脚本化（隔离 LLM 输出波动，度量编排层自愈链路：失败检测→重试→重规划→修复复跑，仿真全部真实执行）；B/C 类经网关真实降级链路。复现：`py -3.12 scripts\fault_injection.py`