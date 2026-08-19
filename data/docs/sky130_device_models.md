# SKY130 PDK 器件模型速查（PDK 文档摘录）

来源：skywater-pdk-libs-sky130_fd_pr + 本项目 ngspice-41 实测验证。

## 器件模型名（1.8V 核心器件）

- NMOS：`sky130_fd_pr__nfet_01v8`（VDD ≤ 1.8V）
- PMOS：`sky130_fd_pr__pfet_01v8`（VDD ≤ 1.8V）
- 例化语法（四端，含衬底）：`XM1 drain gate source bulk sky130_fd_pr__nfet_01v8 w=2 l=1`
- PMOS 3.3V 应用：pfet_01v8 可作 LDO pass 管（源接 VIN=3.3V，栅压下拉导通）

## 模型文件与引用

- TT corner 展开模型：`{PDK_DIR}/models/sky130_flat_tt.spice`（flat 版，无 bin 选择语句）
- 网表引用：`.include "{PDK_TT_MODELS}"`，占位符由系统按 `PDK_DIR` 配置解析
- PDK 根目录：`data/pdks/sky130_fd_pr/skywater-pdk-libs-sky130_fd_pr-main`
- 仅展开 TT corner；SS/FF corner 需先扩展展开脚本再入库

## 尺寸范围与限制（ngspice-41 实测）

- flat 模型：w 允许 0.42 ~ 100 um，l 允许 0.15 ~ 100 um（w=0.42 为 1v8 最小宽）
- bin 模型（`sky130_fd_pr__nfet_01v8__tt.corner` 原生版）：w 限制 7 ~ 100 um，小尺寸报错
- subckt 参数 `nf=`/`area=` 不被 ngspice-41 识别（无效参数）→ 倍增管宽用 `m=` 并联倍增或多实例并联

## 电学特性（TT，VDD=1.8V，实测标定）

- 驱动比：同 W/L 下 nfet:pfet 饱和驱动电流约 4:1（Vgs=|VDD|）。
  PMOS 上拉管宽需约为 NMOS 下拉管的 4 倍才能强度匹配（反相器/反馈电路尺寸依据）
- nfet_01v8 w=2 l=1，Vgs=0.75V：Id ≈ 6uA（RD=100k 时输出偏置约 1.2V）
- nfet_01v8 w=1 l=1，Vgs=1.8V：饱和电流约 450~500uA
- pfet_01v8 w=1 l=1，Vgs=-1.8V：饱和电流约 95~110uA
- Vth（典型）：nfet_01v8 ≈ 0.5V，pfet_01v8 ≈ -0.6V

## 设计规范要点

- 反馈型电路（施密特、锁存器）尺寸必须按 4:1 驱动比补偿，否则输出卡亚稳态（实测案例：上拉 w=4 pfet 与反馈下拉 w=1 nfet 打平，输出锁死在 0.515V）
- 电流镜倍增：同尺寸器件 `m=` 并联（W 相同消除 W 相关 Vth 漂移），Iout = m × Iref
