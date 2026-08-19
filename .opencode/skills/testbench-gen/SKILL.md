---
name: testbench-gen
description: SPICE 测试台生成。Use when 需要从设计规格/需求描述生成仿真测试台网表（.tran/.ac/.op/.meas）、corner 扫描、Monte Carlo 或参数扫描脚本，或需要 OCEAN 脚本。
---

# 测试台生成规范

## 触发场景
- 用户给出电路功能/规格（增益、带宽、压摆率、失调等），需要测试台
- 需要 corner（SS/TT/FF）、PVT、Monte Carlo 仿真脚本

## 网表规范
1. 结构顺序：`.title` → `.include/.lib`（工艺模型） → 电源与偏置 → DUT 实例 → 激励 → `.op/.tran/.ac` → `.meas` → `.end`
2. 命名约定：
   - 电源/地：`VDD`/`VSS`（或 vdd!/gnd! 视工具而定），激励 `VIN`、`VCLK`
   - 测量名带规格前缀：`meas_gain_dc`、`meas_bw_3db`、`meas_swing_lo`
3. `.meas` 必须覆盖规格书中的每一项指标，单位显式写出。
4. 仿真类型选择：
   - 静态工作点 → `.op`
   - 增益/带宽/相位裕度 → `.ac dec 100 10 1G`
   - 压摆率/建立时间/线性度 → `.tran`，并配 `maxstep`
   - 工艺偏差 → `.param` + `.alter` 或 MC 声明（SPICE 语法/OCEAN 二选一，说明所选工具）
5. **`.tran` 参数校验（生成后必须自查，案例：`TSTEP is invalid, must be greater than zero`）**：
   - ngspice 语法：`.tran <TSTEP> <TSTOP> [TSTART [TMAX]]`，四个参数都必须 > 0。
   - **TSTEP（第一个参数）必须 > 0**，是打印/存储步长，不是从 0 开始的意思；TSTART 放第三个参数。
   - 约束：`TSTOP > TSTART`；若给 TMAX，则 `TMAX ≤ TSTOP - TSTART` 且 > 0。
   - 单位：m/u/n/p 显式给出，无单位默认秒；时间值不要写 0。
   - 数据点密度：`TSTEP ≤ (TSTOP-TSTART)/1000`，否则 .meas 分辨率不足。
   - 阶跃/脉冲激励（PULSE）：rise/fall 时间给非零小值（如 `0.1u`），禁止写 0，避免 timestep 崩溃。
   - 生成后必须 dry-run（ngspice `-b`）确认 rc=0 且 `.meas` 有输出再交付。
6. 生成前先确认工艺模型名与器件模型名（查 PDK 知识库，不要编造模型名）。
7. 输出纯网表文本 + 3-5 行说明（假设条件与覆盖指标）。**不编造模型参数**；不确定的参数标注 `TODO(查PDK)`。

## 校验
- 生成后用 `parse_sim_log`/dry-run（ngspice `-b`）验证语法，若有错先自修再交付。

## 常见错误速查（生成时预防）
| 症状 | 根因 | 修复 |
|---|---|---|
| `TSTEP is invalid, must be greater than zero` | `.tran` 首参 TSTEP=0 或为负 | TSTEP 设为 >0（如 `1u`），TSTART 移到第三参 |
| `timestep too small` / `analysis failed` | 激励沿过陡、缺 maxstep | 给 PULSE rise/fall 非零值；`.tran ... TMAX` 限步长 |
| `singular matrix` / `node ... no dc path` | 浮空节点 | 补 `R=1G` 到地；检查节点名拼写 |
| `model ... not found` / `unknown model type` | 模型名未声明或大小写不符 | 查 PDK 确认 `.lib`/`.include` 与模型名 |
| `.meas ... not found` | 测量名/节点拼写错，或分析类型与测量不匹配 | 核对节点名与 `.tran/.ac` 类型 |
