# ngspice-41 仿真工程笔记（兼容性与收敛）

工具链：ngspice-41（`.tools/ngspice-env/Library/bin/ngspice_con.exe`），批处理模式 `ngspice -b tb.cir`。
所有条目均在本项目 SKY130 场景调试中实测验证。

## 已知兼容性问题

1. **BSIM4 × ngspice-41 AC 相位异常**：sky130 BSIM4 模型的 AC 相位输出被 NAN 参数污染（增益幅值正常）。
   相位裕度（PM）不可直接用 .AC 测量 → 改用时域阶跃法/闭环峰值法交叉验证。
2. **行尾 `$` 注释不被支持**：SKY130 官方网表含 `$` 行尾注释，展开时已剥离。
3. **`.lib` 无文件激活不被支持**：不能 `.lib 'file' section` 选择 corner，须用展开后的 flat 模型
   （`sky130_flat_tt.spice`）直接 `.include`。
4. **subckt 参数 nf/area 无效**：见器件模型速查，用 m= 并联替代。
5. **Windows 编码**：必须显式 UTF-8 读写网表与解析输出，默认 GBK 会解码失败。

## .MEAS 语法要点

- 测"某信号在过阈值时的值"：`.MEAS TRAN vth_up FIND v(in) WHEN v(out)=0.9 FALL=1`
  （仅写 `WHEN v(out)=0.9` 得到的是**时刻**而非电压，常见错误）
- 派生指标引用先前测量名：`.MEAS TRAN hyst_v PARAM='vth_up-vth_dn'`；
  `.MEAS DC rout_ohm PARAM='(1.8-0.5)/(i_lo-i_hi)'`
- 交流：`.MEAS AC gain_db FIND vdb(out) AT=100`；`-3dB` 带宽 `WHEN vdb(out)=-3`；
  单位增益频率 `WHEN vdb(out)=0`
- 测量名统一小写+下划线（如 `gain_159hz`、`bw_3db`）：结果解析做大小写归一
- 测量失败输出 `Error: measure ... out of interval`（如 WHEN 条件在扫描区间内未发生），
  该测量不会出现在结果中 → 会被规格比对判 FAIL，不静默跳过

## 收敛与初值

- **双稳态/多稳态电路必须 `.IC` 引导初态**：施密特触发器无 .IC 时 DC 解收敛到亚稳态
  （输出 0.5V），加 `.IC V(out)=1.8 V(outb)=0` 后正确进入高态。
- **LDO 高增益环路禁止 `.IC`/`noopiter`**：会破坏直流工作点导致收敛假象。
  正确做法：误差放大器加慢极点（REA=10Meg + CEA=1n），仿真窗口拉长（.TRAN 1u 30m）。
- 真实 BJT 带隙在 1.8V 电源下存在关断态多稳态 + 电源容不下 1.2V 带隙的设计矛盾 →
  TC 验证用行为级（E 源 Vbe+PTAT）。
- 收敛失败排查顺序：直流偏置是否合理 → 初值引导 → 激励源上升沿是否过陡 → 步长是否过粗。

## 运行环境

- 超时：场景回归默认 600s；单步仿真上限由 `SIM_TIMEOUT_S` 控制
- 危险防护：网表 `.control` 块内 `shell/system/exec` 等宿主命令在写入磁盘前被拒绝
  （LLM 生成网表的 prompt injection 防护）
