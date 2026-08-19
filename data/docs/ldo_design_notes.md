# LDO 设计与仿真要点（SKY130 实测）

来源：本项目 LDO 负载调整率场景（真实 ngspice 验证）。

## 电路拓扑

- pass 管：pfet_01v8 ×20 并联（w=1 l=1，源接 VIN=3.3V，栅压下拉导通）
- 误差放大器（EA）：高增益环路，输出经 pass 管反馈到分压网络
- 负载电流 0~50mA 跳变（.meas 负载调整率场景）

## 负载调整率测量

- 方法：两次 TRAN 测量，`meas_vout_noload`（空载）与 `meas_vout_full`（满载 50mA），
  loadreg = 1000×(vout_noload − vout_full)/50，单位 mV/mA
- 规格：≤ 0.5 mV/mA；理论值 0.375 mV/mA（实测 0.31~0.39 达标）
- .meas PARAM 表达式内引用先前 .meas 结果名即可（ngspice 支持）

## 闭环稳定性与收敛（实测教训）

- 高增益环路 TRAN 收敛：需要慢 EA 极点 + 足够长仿真窗口（负载阶跃建立时间 ~ms 级）
- `.IC` 初值与 `noopiter` 会破坏工作点求解：LDO 场景禁用，让求解器自收敛
- 仿真失败优先看 rc 与 stderr 尾部：singular matrix → 检查浮空节点/直流通路；
  "no convergence" → 减小步长或检查环路增益过大引起的数值振荡

## 设计裕度

- ss corner 下 pass 管驱动能力下降：环路增益降低 → loadreg 变差，规格判定按最坏角
