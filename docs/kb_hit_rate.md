# M-A2 知识库检索命中率报告

- 生成时间：2026-08-19 02:31，语料 10 篇（C:\Users\28987\Desktop\agent\长鑫\data\docs）
- 检索：TF 打分 top-5，命中 = 期望文档出现在 top-5

**命中率：20/20 = 100%**

| 查询 | 期望文档 | 命中 |
|---|---|---|
| SKY130 nfet pfet 驱动比是多少 | sky130_device_models.md | ✅ |
| sky130 flat 模型 w 尺寸范围限制 | sky130_device_models.md | ✅ |
| ngspice AC 分析怎么写激励和扫描 | ngspice_simulation_notes.md | ✅ |
| 仿真日志出现 singular matrix 怎么处理 | simulation_convergence.md | ✅ |
| no convergence 收敛失败排查方法 | simulation_convergence.md | ✅ |
| corner ss ff sf fs 分别代表什么 | corner_matrix_guide.md | ✅ |
| corner 矩阵并行仿真建议并发度 | corner_matrix_guide.md | ✅ |
| LDO 负载调整率怎么测量 | ldo_design_notes.md | ✅ |
| LDO 环路仿真不收敛怎么办 | ldo_design_notes.md | ✅ |
| 五管 OTA 开环增益测量方法 | ota_design_notes.md | ✅ |
| OTA 相位裕度 AC 相位 NAN 替代方案 | ota_design_notes.md | ✅ |
| 带隙基准 TC ppm 计算公式 | bandgap_design_notes.md | ✅ |
| 带隙基准 BJT 落关断态多稳态问题 | bandgap_design_notes.md | ✅ |
| 施密特触发器迟滞窗口怎么测 | schmitt_trigger_notes.md | ✅ |
| 施密特触发器输出卡亚稳态修复 | schmitt_trigger_notes.md | ✅ |
| 测试台设计需要包含哪些部分 | testbench_design_rules.md | ✅ |
| RC 低通滤波器截止频率验证 | circuit_design_benchmarks.md | ✅ |
| Sallen-Key 二阶低通 Butterworth 设计 | circuit_design_benchmarks.md | ✅ |
| 电流镜倍增 m 并联匹配 | sky130_device_models.md | ✅ |
| 网表安全校验拒绝哪些命令 | ngspice_simulation_notes.md | ✅ |

> 复现：`py -3.12 scripts\kb_hit_rate.py` 或 GET /api/kb/hit-rate