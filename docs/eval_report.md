# Agent 场景回归评估报告

- 生成时间：2026-08-19 17:46，场景数：15
- 工具链：ngspice-41（SKY130 开源 PDK：sky130_fd_pr）
- 结论：**全部 PASS**（15/15），门禁：通过（可跑率 ≥90% 且规格全过）

## 生成质量维度（M-D3）

| 指标 | 数值 | 门槛 |
|---|---|---|
| 测试台可跑率 | 100%（15/15） | ≥90% |
| 测量覆盖度 | 100%（有测量值规格项/31 总规格项） | 报告项（无门槛） |
| 理论偏差分布 | n=15，min=0.0%，max=44.14%，mean=5.61% | 报告项（无门槛） |

## 场景指标汇总

| 场景 | 分析 | rc | error | 关键指标 | 规格 | 判定 | 理论偏差% |
|---|---|---|---|---|---|---|---|
| RC 低通滤波器 | .ac | 0 | 0 | gain_159Hz=-3.00595 | [-3.2, -2.8] | PASS | bw_3db=0.23% |
| LDO 负载调整率 (SKY130 real) | .tran | 0 | 0 | meas_loadreg_mvperma=0.209489 | [None, 0.5] | PASS | meas_loadreg_mvperma=44.14% |
| 五管 OTA (SKY130 real, open-loop AC) | .ac | 0 | 0 | gain_dc=38.5153 | [35.0, None] | PASS | gain_dc=3.71% |
| 带隙基准 (behavioral, TC sweep) | .dc | 0 | 0 | tc_ppm=-6.63194 | [-50.0, 50.0] | PASS | tc_ppm=6.63 (abs) |
| 共源放大器 (SKY130 real) | .ac | 0 | 0 | gain_db=17.674 | [17.2, 18.2] | PASS | fug=3.92% |
| 电流镜 (SKY130 real) | .dc | 0 | 0 | iout_a=-0.000200066 | [-0.00021, -0.00019] | PASS | iout_a=0.03% |
| 五管 OTA 闭环稳定性 (SKY130 real) | .tran | 0 | 0 | step_gain=0.981616 | [0.95, 1.02] | PASS | step_gain=1.84% |
| Sallen-Key 二阶低通 (Butterworth) | .ac | 0 | 0 | gain_dc=-0.000396383 | [-0.05, 0.05] | PASS | fc_3db=0.25%; gain_2fc=0.22% |
| 施密特触发器迟滞 (SKY130 real) | .tran | 0 | 0 | vmax=1.80996 | [1.7, 1.9] | PASS | - |
| RC 高通滤波器 | .ac | 0 | 0 | gain_159Hz=-3.01746 | [-3.2, -2.8] | PASS | fc_3db=0.41% |
| 电阻分压器 | .dc | 0 | 0 | vout=2.2 | [2.15, 2.25] | PASS | vout=0.00% |
| 源极跟随器 (SKY130 real) | .ac | 0 | 0 | gain_db=-2.35981 | [-3.0, -1.8] | PASS | gain_db=7.26%; zf=15.37% |
| CMOS 反相器 VTC (SKY130 real) | .dc | 0 | 0 | voh=1.8 | [1.75, 1.85] | PASS | vm=0.01% |
| 环形振荡器 (SKY130 real) | .tran | 0 | 0 | freq_hz=6.84353e+08 | [500000000.0, 900000000.0] | PASS | freq_hz=0.05% |
| 交叉耦合锁存器写入保持 (SKY130 real) | .tran | 0 | 0 | v_after_write1=1.8 | [1.7, 1.85] | PASS | - |

## 各场景明细

### RC 低通滤波器

- 分析：.ac，rc=0，error_count=0
- 测量值：{"gain_159hz": -3.00595, "bw_3db": 158.78}
- 规格 [gain_159Hz]: 实测 -3.00595 vs [-3.2, -2.8] → PASS
- 规格 [bw_3db]: 实测 158.78 vs [140.0, 180.0] → PASS
- 与理论偏差：{'bw_3db': '0.23%'}（理论依据：fc = 1/(2*pi*R*C)）

### LDO 负载调整率 (SKY130 real)

- 分析：.tran，rc=0，error_count=0
- 测量值：{"meas_vout_noload": 1.836181, "meas_vout_full": 1.825707, "meas_loadreg_mvperma": 0.209489}
- 规格 [meas_loadreg_mvperma]: 实测 0.209489 vs [None, 0.5] → PASS
- 与理论偏差：{'meas_loadreg_mvperma': '44.14%'}（理论依据：behavioral gm-loop model; real device expected lower）

### 五管 OTA (SKY130 real, open-loop AC)

- 分析：.ac，rc=0，error_count=0
- 测量值：{"gain_dc": 38.51527, "ugf": 31206000.0}
- 规格 [gain_dc]: 实测 38.5153 vs [35.0, None] → PASS
- 规格 [ugf]: 实测 3.1206e+07 vs [1000000.0, None] → PASS
- 与理论偏差：{'gain_dc': '3.71%'}（理论依据：gm*Rout estimate; PM limited by BSIM4xngspice-41 phase issue (see report)）

### 带隙基准 (behavioral, TC sweep)

- 分析：.dc，rc=0，error_count=0
- 测量值：{"vref_m20": 1.23819, "vref_100": 1.237205, "tc_ppm": -6.631938}
- 规格 [tc_ppm]: 实测 -6.63194 vs [-50.0, 50.0] → PASS
- 与理论偏差：{'tc_ppm': '6.63 (abs)'}（理论依据：k=10 near zero-TC point; k sweep 8/10/12 -> -326/-6.6/+259 ppm/C）

### 共源放大器 (SKY130 real)

- 分析：.ac，rc=0，error_count=0
- 测量值：{"gain_db": 17.67401, "fug": 12677700.0}
- 规格 [gain_db]: 实测 17.674 vs [17.2, 18.2] → PASS
- 规格 [fug]: 实测 1.26777e+07 vs [10000000.0, 15000000.0] → PASS
- 与理论偏差：{'fug': '3.92%'}（理论依据：fug ~= Av*fp, fp = 1/(2*pi*RD*CL) = 1.59MHz (single-pole)）

### 电流镜 (SKY130 real)

- 分析：.dc，rc=0，error_count=0
- 测量值：{"iout_a": -0.0002, "i_lo": -0.000193, "i_hi": -0.000206, "rout_ohm": 102798.0}
- 规格 [iout_a]: 实测 -0.000200066 vs [-0.00021, -0.00019] → PASS
- 规格 [rout_ohm]: 实测 102798 vs [80000.0, 130000.0] → PASS
- 与理论偏差：{'iout_a': '0.03%'}（理论依据：Iout = m*Iref (m=2 parallel identical W)）

### 五管 OTA 闭环稳定性 (SKY130 real)

- 分析：.tran，rc=0，error_count=0
- 测量值：{"v_start": 0.89687, "v_final": 0.906686, "v_peak": 0.906692, "overshoot_pct": 0.059847, "step_gain": 0.981616}
- 规格 [step_gain]: 实测 0.981616 vs [0.95, 1.02] → PASS
- 规格 [overshoot_pct]: 实测 0.0598472 vs [None, 25.0] → PASS
- 与理论偏差：{'step_gain': '1.84%'}（理论依据：closed-loop gain = A/(1+A) ~= 1; BSIM4 AC phase unusable, step-response cross-check）

### Sallen-Key 二阶低通 (Butterworth)

- 分析：.ac，rc=0，error_count=0
- 测量值：{"gain_dc": -0.000396, "fc_3db": 1020.94, "gain_2fc": -12.27318}
- 规格 [gain_dc]: 实测 -0.000396383 vs [-0.05, 0.05] → PASS
- 规格 [fc_3db]: 实测 1020.94 vs [960.0, 1090.0] → PASS
- 规格 [gain_2fc]: 实测 -12.2732 vs [-12.8, -11.8] → PASS
- 与理论偏差：{'fc_3db': '0.25%', 'gain_2fc': '0.22%'}（理论依据：fc = 1/(2*pi*sqrt(R1R2C1C2)), Q = sqrt(C1/C2)/2 = 0.707）

### 施密特触发器迟滞 (SKY130 real)

- 分析：.tran，rc=0，error_count=0
- 测量值：{"vmax": 1.809959, "vmin": -3.7e-05, "vth_up": 0.93472, "vth_dn": 0.456911, "hyst_v": 0.477809}
- 规格 [vmax]: 实测 1.80996 vs [1.7, 1.9] → PASS
- 规格 [vmin]: 实测 -3.68371e-05 vs [-0.05, 0.05] → PASS
- 规格 [vth_up]: 实测 0.93472 vs [0.8, 1.1] → PASS
- 规格 [vth_dn]: 实测 0.456911 vs [0.3, 0.65] → PASS
- 规格 [hyst_v]: 实测 0.477809 vs [0.2, 0.8] → PASS

### RC 高通滤波器

- 分析：.ac，rc=0，error_count=0
- 测量值：{"gain_159hz": -3.017464, "fc_3db": 159.805}
- 规格 [gain_159Hz]: 实测 -3.01746 vs [-3.2, -2.8] → PASS
- 规格 [fc_3db]: 实测 159.805 vs [140.0, 180.0] → PASS
- 与理论偏差：{'fc_3db': '0.41%'}（理论依据：fc = 1/(2*pi*R*C); passband gain -> 0 dB）

### 电阻分压器

- 分析：.dc，rc=0，error_count=0
- 测量值：{"vout": 2.2}
- 规格 [vout]: 实测 2.2 vs [2.15, 2.25] → PASS
- 与理论偏差：{'vout': '0.00%'}（理论依据：Vout = Vin*R2/(R1+R2) = 3.3*20/30）

### 源极跟随器 (SKY130 real)

- 分析：.ac，rc=0，error_count=0
- 测量值：{"gain_db": -2.359806, "zf": 30466100.0}
- 规格 [gain_db]: 实测 -2.35981 vs [-3.0, -1.8] → PASS
- 规格 [zf]: 实测 3.04661e+07 vs [20000000.0, 40000000.0] → PASS
- 与理论偏差：{'gain_db': '7.26%', 'zf': '15.37%'}（理论依据：Av = gm*RL/(1+gm*RL) ~= 0.78 (body effect); zf = (1+gm*RL)/(2*pi*RL*CL)）

### CMOS 反相器 VTC (SKY130 real)

- 分析：.dc，rc=0，error_count=0
- 测量值：{"voh": 1.800001, "vol": 0.0, "vm": 0.726093}
- 规格 [voh]: 实测 1.8 vs [1.75, 1.85] → PASS
- 规格 [vol]: 实测 4.90753e-09 vs [-0.01, 0.01] → PASS
- 规格 [vm]: 实测 0.726093 vs [0.65, 0.8] → PASS
- 与理论偏差：{'vm': '0.01%'}（理论依据：VM where Ion_p = Ion_n; SKY130 nfet drive ~2-3x pfet -> VM < VDD/2 even at wp=2wn）

### 环形振荡器 (SKY130 real)

- 分析：.tran，rc=0，error_count=0
- 测量值：{"t1": 0.0, "t2": 0.0, "period": 0.0, "freq_hz": 684353000.0}
- 规格 [freq_hz]: 实测 6.84353e+08 vs [500000000.0, 900000000.0] → PASS
- 与理论偏差：{'freq_hz': '0.05%'}（理论依据：f = 1/(2*N*td), N=5; implied td ~= 146ps (device-cap limited, no wiring load)）

### 交叉耦合锁存器写入保持 (SKY130 real)

- 分析：.tran，rc=0，error_count=0
- 测量值：{"v_after_write1": 1.8, "v_after_write0": 0.0}
- 规格 [v_after_write1]: 实测 1.8 vs [1.7, 1.85] → PASS
- 规格 [v_after_write0]: 实测 3.08743e-07 vs [-0.01, 0.01] → PASS

## 已知限制与工程处理

1. **BSIM4 × ngspice-41 AC 相位异常**：sky130 BSIM4 模型的 AC 相位输出被 NAN 参数污染（增益正常），OTA 相位裕度不可直接测量 → 改用时域阶跃/闭环峰值法交叉验证（记录于记忆库）。
2. **SKY130 模型兼容性问题**：subckt 参数 nf/area 无效（需并联实例）；bin 模型 w 限 7~100um；行尾 `$` 注释与 `.lib` 无文件激活不被 ngspice-41 支持（展开脚本已处理）。
3. **带隙多稳态**：真实 BJT 版落关断态（求解器多稳态 + 1.8V 电源容不下 1.2V 带隙的设计矛盾），TC 方法学改用行为级验证；真 BJT 版记录为后续迭代项。
4. **LDO 收敛**：高增益环路需慢 EA 极点 + 长仿真窗口；`.IC`/`noopiter` 会破坏工作点。
5. **SKY130 nfet:pfet 驱动比 ~4:1**：反馈型电路（施密特）尺寸必须按强度比补偿，否则输出卡亚稳态；双稳态电路需 `.IC` 引导初态。

---
*本报告由 EvalService 自动生成（scripts/eval_regression.py / POST /api/eval/runs），可复现。*