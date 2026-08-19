# 电路拓扑与实测基准（设计规范摘录）

9 个回归场景的拓扑要点、理论公式与 TT corner 实测基准值（ngspice-41 + SKY130，2026-08 标定）。
数值用于规格带宽设定与 golden 金标，改动网表须重新标定。

## 1. RC 低通滤波器（.ac）

- 拓扑：R1=1k 串联 + C1=1u 并联
- 理论：fc = 1/(2πRC) = 159.15Hz
- 实测：gain@159Hz = -3.006dB，bw_3db = 158.78Hz（偏差 0.23%）

## 2. LDO 负载调整率（.tran，SKY130 pfet_01v8 ×20）

- 拓扑：行为级 EA（增益 100，REA=10Meg/CEA=1n 慢极点）+ 20 管并联 pass + 分压 6k/12k
- 理论（行为级 gm 环路模型）：0.375 mV/mA；真实器件预期更低
- 实测：loadreg = 0.209 mV/mA（负载 0→50mA 脉冲）

## 3. 五管 OTA 开环（.ac，SKY130 real）

- 拓扑：PMOS 电流镜负载（w=20 l=1）+ NMOS 差分对（w=10 l=1）+ 尾管（VBIAS=0.85V）+ CL=2p
- 理论：gm·Rout 估计 40dB
- 实测：gain_dc = 38.5dB，ugf = 31.2MHz（PM 因 BSIM4 AC 相位异常改时域验证）

## 4. 带隙基准（.dc 行为级）

- 拓扑：E 源 Vref = Vbe(T) + k·Vt(T)·ln(8)
- 理论：k=10 近零 TC（k=8 → -326 ppm/°C，k=12 → +259 ppm/°C）
- 实测：TC = -6.63 ppm/°C（-20~100°C 扫描）

## 5. 共源放大器（.ac，SKY130 real）

- 拓扑：RD=100k 电阻负载 + nfet w=2 l=1（Vgs=0.75V，Id≈6uA）+ CL=1p
- 理论：fp = 1/(2π·RD·CL) = 1.59MHz；fug ≈ Av × fp
- 实测：gain = 17.67dB（×7.68），fug = 12.7MHz（单极点理论 12.2MHz，偏差 3.9%）

## 6. 电流镜（.dc，SKY130 real）

- 拓扑：二极管接 NMOS w=5 l=1（IREF=100uA）+ 输出管同尺寸 m=2 并联
- 理论：Iout = m × Iref = 200uA（同 W 并联消除 W 相关 Vth 漂移）
- 实测：Iout = 200.07uA（误差 0.03%），Rout = 103kΩ（Vds 0.5→1.8V 两点法）

## 7. 五管 OTA 闭环稳定性（.tran，SKY130 real）

- 拓扑：同场景 3 器件，单位增益负反馈（out 接回反相端），CL=2p，输入 0.9→0.91V 阶跃
- 理论：闭环增益 = A/(1+A) ≈ 1；过冲 < 5% 对应 PM > 65°
- 实测：step_gain = 0.982，overshoot = 0.06%（近临界阻尼，PM 充裕）

## 8. Sallen-Key 二阶低通（.ac，Butterworth）

- 拓扑：R1=R2=1k，C1=220n（反馈臂），C2=110n（对地），理想跟随器
- 理论：fc = 1/(2π√(R1R2C1C2)) = 1023.5Hz；Q = √(C1/C2)/2 = 0.707（Butterworth）；
  2fc 处 |H| = 1/√(1+2⁴) = -12.3dB
- 实测：fc = 1020.9Hz（0.25%），gain@2fc = -12.27dB（0.22%）

## 9. 施密特触发器迟滞（.tran，SKY130 real 6 管）

- 拓扑：主反相器（XMP1 w=8 / XMN1 w=2，l=0.5）+ 二级反相器（w=2/w=1）+
  并联弱反馈（XMP3 w=1 / XMN3 w=0.42，栅接 outb）
- 设计依据：nfet:pfet 驱动比 ~4:1 → 主上拉加倍 w=8 + 反馈减弱，否则输出卡亚稳态（实测 0.515V）
- 实测：vth_up = 0.935V（输入上升、输出翻低），vth_dn = 0.457V（输入下降、输出翻高），
  迟滞 = 0.478V；满摆幅 0↔1.81V；.IC V(out)=1.8 引导高态初值
