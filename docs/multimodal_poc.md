# M-D1 多模态 POC 报告

- 日期：2026-08-19
- 范围：波形图→结构化特征提取（10 样本）+ Layout DRC 规则文本比对（design_next_phase.md M-D1）
- 口径：离线确定性数字化（轴标定：侧车 JSON；曲线：像素掩码+逐列中值），无需外部 API；
  生产可替换为视觉 LLM 读轴（gateway `llm.image_message` 已支持图片内容块透传）

## 1. 波形图提取（10 样本）

样本覆盖：AC 增益（RC 低通/高通、Butterworth、带通）、瞬态（正弦/方波/三角波）、
阶跃（RC 一阶、欠阻尼振铃）、DC 扫描（反相器 VTC）。

| 样本 | 类型 | 提取特征 vs 真值 | 结果 |
|---|---|---|---|
| sample_01.png RC LPF gain | ac | peak_db: 0.08 vs 0.0（误差 0.08，PASS）<br>fc_3db_hz: 157.78 vs 159.15（误差 0.9%，PASS） | PASS |
| sample_02.png RC HPF gain | ac | fc_3db_hz: 155.49 vs 159.15（误差 2.3%，PASS） | PASS |
| sample_03.png Butterworth LPF | ac | peak_db: 0.2 vs 0.0（误差 0.2，PASS）<br>fc_3db_hz: 986.55 vs 1000.0（误差 1.3%，PASS） | PASS |
| sample_04.png Sine 1kHz | tran | v_max: 1.011 vs 1.0（误差 0.011，PASS）<br>period_ms: 1.0 vs 1.0（误差 0.0%，PASS） | PASS |
| sample_05.png Square 500Hz | tran | v_max: 1.804 vs 1.8（误差 0.004，PASS）<br>v_min: 0.002 vs 0.0（误差 0.002，PASS）<br>period_ms: 1.996 vs 2.0（误差 0.2%，PASS） | PASS |
| sample_06.png Triangle 250Hz | tran | v_max: 0.501 vs 0.5（误差 0.001，PASS）<br>period_ms: 4.0 vs 4.0（误差 0.0%，PASS） | PASS |
| sample_07.png RC step response | step | v_final: 1.003 vs 1.0（误差 0.003，PASS）<br>t50_ms: 0.3417 vs 0.3466（误差 1.4%，PASS） | PASS |
| sample_08.png Ringing (zeta=0.2) | step | v_final: 1.006 vs 1.0（误差 0.006，PASS）<br>overshoot_pct: 52.0 vs 52.7（误差 0.7，PASS） | PASS |
| sample_09.png Bandpass Q=5 | bandpass | peak_db: 0.04 vs 0.0（误差 0.04，PASS）<br>f0_hz: 9873.8 vs 10000.0（误差 1.3%，PASS） | PASS |
| sample_10.png Inverter VTC | dc | trip_v: 0.898 vs 0.9（误差 0.002，PASS） | PASS |

**正确率：10/10 = 100%（验收门槛 ≥80%：PASS）**

特征容差口径（可证伪）：频率/周期类相对误差 ≤15%（t50 ≤20%）；电压类绝对误差 ≤0.15；
峰值增益 ≤0.5dB；过冲 ≤8 个百分点；阈值电压 ≤0.12V。

## 2. Layout DRC 文本比对 POC

规则文本化（SKY130 精简子集）→ 与版图文本描述比对；本报告走确定性比对（LLM 路径已实现，
需注入 LLM client），违例如下：

| 规则 | 层 | 要求值 | 实际值 |
|---|---|---|---|
| min_width poly >= 0.15um | poly | 0.15um | 0.13um |
| min_spacing poly-poly >= 0.21um | poly-poly | 0.21um | 0.18um |

**违例 2 项（检查器：deterministic；示例版图含 poly 线宽 0.13um < 0.15um、poly-poly 间距 0.18um < 0.21um 两处故意违例，均被检出）**

## 3. 已知边界（诚实口径）

- 轴标定依赖侧车 JSON（样本生成时写入）；真实截图需 OCR 或视觉 LLM 读轴，本 POC 未覆盖
- 曲线颜色约定纯蓝（生成与检测同约定）；多色/多曲线图需先做颜色聚类分离
- Layout 侧为文本描述比对，真实 GDS/OASIS 解析需 EDA 工具链环境（design_next_phase.md §5 明确不做）
