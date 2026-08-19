---
name: spice-debug
description: 仿真日志排错。Use when 遇到 SPICE/Spectre 仿真报错、convergence 不收敛、timestep 过小、singular matrix、器件参数错误、license 错误等，需要解读日志或给出修复建议。输入是仿真日志文本或日志文件路径。
---

# SPICE 仿真日志排错

## 触发场景
- 用户粘贴仿真 log 或指出"仿真报错/不收敛/跑不出结果"
- 需要定位收敛失败、奇异矩阵、时间步长、器件/模型参数问题

## 排查流程
1. 先用日志解析工具（MCP `parse_sim_log` 或 `circuit_agent` 包的 `parse_sim_log`）把日志转成结构化错误。
2. 按类型给出根因与修复建议：

| 错误类型 | 典型根因 | 首选修复 |
|---|---|---|
| convergence | 高增益环路、缺初值、gmin 步进失败 | `.option gmin=1e-12 gmindc=1e-12`；加 `.ic`/`.nodeset`；拆分仿真阶段 |
| timestep | 陡沿激励、不连续模型导数 | 限制 `.tran ... maxstep`；检查脉冲上升时间；换积分方法 |
| singular | 浮空节点、缺直流路径 | 补 `R=1G` 到地；检查节点编号重复 |
| device_parameter | 参数单位、模型名未声明 | 检查 `.lib`/`.include` 与模型名大小写 |
| license | license server 或版本不匹配 | 检查 LM_LICENSE_FILE 与 mmsim 版本 |

3. 修复后建议重跑并对比日志差异；若同方案第二次仍失败，主动更换策略（不要重复给同一建议）。

## 输出要求
- 给出 根因判断 → 具体修改 → 验证方式 三段式结论。
- 涉及 `.option` 修改时，给出可直接粘贴的完整行。
