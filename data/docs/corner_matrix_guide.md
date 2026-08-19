# Corner 矩阵仿真指南（SKY130）

来源：本项目 M-B4 corner 占位符机制 + ngspice-41 实测（benchmark_corner.py）。

## Corner 语义

- tt：典型工艺（typical-typical），设计标称点
- ss：慢工艺（NMOS/PMOS 均慢）——最坏速度/驱动场景，LDO 闭环稳定性重点验证
- ff：快工艺——最坏功耗/过冲场景
- sf / fs：NMOS 慢 PMOS 快（或反之）——电流镜失配、差分对失配最坏角

## flat 模型引用（网表占位符）

- 通用占位符：`.include "{PDK_CORNER_MODELS}"`——按场景 corner 列解析到
  `models/sky130_flat_{tt|ss|ff|sf|fs}.spice`
- 固定 corner：`{PDK_TT_MODELS}` / `{PDK_SS_MODELS}` / `{PDK_FF_MODELS}` / `{PDK_SF_MODELS}` / `{PDK_FS_MODELS}`
- 占位符由 config.pdk_dir 解析；网表内禁止绝对路径与反斜杠

## 并行执行

- corner 矩阵（同一网表换 flat 模型）为独立任务：走 JobQueue 波次并行
- 4 物理核实测（OTA AC / LDO TRAN）：并行 4 格加速比 1.5x~2.1x，
  瓶颈在物理核数与 flat 模型文件 I/O；并发超过物理核数反而退化（线程争抢 + 磁盘饱和）
- 建议并发度 = 物理核数（本机 4，而非逻辑核 8）

## 结果判定

- 全 corner rc=0 才算矩阵通过；单 corner 失败按网表错误处置（重试 → 重规划）
- 规格比对按 corner 分别判定：设计裕度 = 最坏 corner 与规格边界的距离
