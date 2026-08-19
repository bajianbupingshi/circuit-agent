# ngspice 仿真收敛与排错手册

来源：本项目故障案例库（data/memory/cases_*.json）+ 真实 ngspice-41 排错记录。

## 错误分类（日志解析口径）

- singular matrix：节点浮空/直流通路断开/电容隔离节点 → 检查地参考与 DC 通路
- no convergence：非线性迭代不收敛 → 步长/初值/方法调整
- unknown subckt：例化未定义的子电路（模型名拼错/.include 缺失）
- no data saved / analysis not run：.meas 引用了未保存的向量，或无有效分析语句
- duplicate device：同名器件重复例化（ngspice 报 rc=1）

## 处置路径（编排层自愈链）

1. 步骤失败（rc≠0）→ 退避重试（同参数重试对确定性错误无效，上限 2 次）
2. 重试耗尽 → 失败重规划：失败诊断（日志尾部错误）回流规划器，
   产出修复步骤（重新生成网表/改激励/加初值）
3. 修复步骤复跑验证（20 例故障注入实测自愈率 100%）

## 常用收敛手段（按优先级）

1. 检查地与 DC 通路（no_ground 类错误直接修网表）
2. 增大 itl4/降低 reltol（.options）
3. gmin stepping / source stepping（ngspice 默认已启用）
4. `.IC` 合理初值（双稳态电路必须；反馈环路慎用）
5. noopiter：仅限特殊场景（会破坏 LDO 类工作点求解）

## 日志检索建议

- 优先看 stderr 尾部（错误摘要在末尾）；"Note: No .plot/.print" 提示测量配置缺失
- .meas 向量名必须与 .save/.print 一致（大小写敏感）
