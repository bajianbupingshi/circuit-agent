"""场景注册表：种子数据（占位符化网表）、绝对路径校验、占位符解析。

路径治理（docs/design_full_agent.md §3.1）：
- netlist_text 禁止绝对路径入库（Windows 盘符 / 反斜杠均拒绝）；
- PDK 引用统一占位符 {PDK_TT_MODELS} 等，加载时由 config.pdk_dir 解析；
- 网表中的 ngspice 表达式花括号（如 VALUE={...}）与占位符无冲突：解析只做
  已知占位符的字面替换，不使用 str.format。
"""
from __future__ import annotations

import json
import re

from .db import Database

# 占位符 → PDK 内相对路径（M-B4：corner 矩阵支持）
# {PDK_CORNER_MODELS} 为通用占位符：按场景 corner 列解析到对应 flat 模型
CORNERS = ("tt", "ss", "ff", "sf", "fs")

PLACEHOLDERS: dict[str, str] = {
    "{PDK_TT_MODELS}": "models/sky130_flat_tt.spice",
    "{PDK_SS_MODELS}": "models/sky130_flat_ss.spice",
    "{PDK_FF_MODELS}": "models/sky130_flat_ff.spice",
    "{PDK_SF_MODELS}": "models/sky130_flat_sf.spice",
    "{PDK_FS_MODELS}": "models/sky130_flat_fs.spice",
}

_PDK_CORNER = "{PDK_CORNER_MODELS}"

_LDO_PASS = "\n".join(
    f"XMP{i} d g s b sky130_fd_pr__pfet_01v8 w=100 l=0.5" for i in range(20)
)

# 场景注册表种子（唯一权威源：scripts/eval_regression.py 与 EvalService 均从 DB 读）
# M-D2：按功能分类（电源/放大/滤波/逻辑/存储单元），15 个基准场景
SCENARIOS: list[dict] = [
    {
        "name": "RC 低通滤波器",
        "category": "滤波",
        "analysis": ".ac",
        "netlist": """* RC low-pass filter (theory check)
VIN in 0 DC 1 AC 1
R1 in out 1k
C1 out 0 1u
.AC DEC 10 10 1Meg
.SAVE v(out)
.MEAS AC gain_159Hz FIND vdb(out) AT=159
.MEAS AC bw_3db WHEN vdb(out)=-3
.END
""",
        "spec": {"gain_159Hz": [-3.2, -2.8], "bw_3db": [140.0, 180.0]},
        "theory": {"bw_3db": 159.15, "note": "fc = 1/(2*pi*R*C)"},
    },
    {
        "name": "LDO 负载调整率 (SKY130 real)",
        "category": "电源",
        "analysis": ".tran",
        "netlist": f"""* LDO load regulation - SKY130 pfet_01v8 x20 (TT)
.include "{_PDK_CORNER}"
.subckt ldo_pass d g s b
{_LDO_PASS}
.ends ldo_pass
VIN in 0 DC 3.3
VREF ref 0 DC 1.2
EA ea 0 VALUE={{min(max(100*(V(fb)-V(ref)),0),3.3)}}
REA ea 0 1e7
CEA ea 0 1e-9
XMP vout ea in in ldo_pass
R1 vout fb 6k
R2 fb 0 12k
COUT vout 0 10u
IL vout 0 PULSE(0 50m 1m 0.1u 0.1u 5m 10m)
.TRAN 1u 30m 0 1u
.MEAS TRAN meas_vout_noload FIND V(vout) AT=0.5m
.MEAS TRAN meas_vout_full FIND V(vout) AT=3m
.MEAS TRAN meas_loadreg_mvperma PARAM={{1000*(meas_vout_noload-meas_vout_full)/50}}
.END
""",
        "spec": {"meas_loadreg_mvperma": [None, 0.5]},
        "theory": {"meas_loadreg_mvperma": 0.375, "note": "behavioral gm-loop model; real device expected lower"},
    },
    {
        "name": "五管 OTA (SKY130 real, open-loop AC)",
        "category": "放大",
        "analysis": ".ac",
        "netlist": f"""* 5T OTA open-loop AC - SKY130 real devices
.include "{_PDK_CORNER}"
VDD VDD 0 DC 1.8
XMP1 o1 o1 VDD VDD sky130_fd_pr__pfet_01v8 w=20 l=1
XMP2 o2 o1 VDD VDD sky130_fd_pr__pfet_01v8 w=20 l=1
XMN1 o1 inp t 0 sky130_fd_pr__nfet_01v8 w=10 l=1
XMN2 o2 inm t 0 sky130_fd_pr__nfet_01v8 w=10 l=1
XMN3 t vbn 0 0 sky130_fd_pr__nfet_01v8 w=10 l=1
VBIAS vbn 0 DC 0.85
VIN inp 0 DC 0.9 AC 1
VCM inm 0 DC 0.9
CL o2 0 2p
.AC DEC 20 10 100Meg
.SAVE v(o2)
.MEAS AC gain_dc FIND vdb(o2) AT=100
.MEAS AC ugf WHEN vdb(o2)=0
.END
""",
        "spec": {"gain_dc": [35.0, None], "ugf": [1.0e6, None]},
        "theory": {"gain_dc": 40.0, "note": "gm*Rout estimate; PM limited by BSIM4xngspice-41 phase issue (see report)"},
    },
    {
        "name": "带隙基准 (behavioral, TC sweep)",
        "category": "电源",
        "analysis": ".dc",
        "netlist": """* Bandgap behavioral: Vref = Vbe(T) + k*Vt(T)*ln(8), k=10
VTEMP tnode 0 DC 0
E1 vref 0 VALUE={0.70 - 1.8m*(V(tnode)-27) + 10*0.02585*((V(tnode)+273.15)/300)*ln(8)}
.DC VTEMP -20 100 10
.SAVE v(vref)
.MEAS DC vref_m20 FIND V(vref) AT=-20
.MEAS DC vref_100 FIND V(vref) AT=100
.END
""",
        "spec": {"tc_ppm": [-50.0, 50.0]},
        "theory": {"tc_ppm": 0.0, "note": "k=10 near zero-TC point; k sweep 8/10/12 -> -326/-6.6/+259 ppm/C"},
    },
    {
        "name": "共源放大器 (SKY130 real)",
        "category": "放大",
        "analysis": ".ac",
        "netlist": f"""* Common-source amp - SKY130 nfet_01v8, RD load + explicit CL
.include "{_PDK_CORNER}"
VDD VDD 0 DC 1.8
RD VDD out 100k
CL out 0 1p
XM1 out in 0 0 sky130_fd_pr__nfet_01v8 w=2 l=1
VIN in 0 DC 0.75 AC 1
.AC DEC 20 10 100Meg
.SAVE vdb(out)
.MEAS AC gain_db FIND vdb(out) AT=100
.MEAS AC fug WHEN vdb(out)=0
.END
""",
        "spec": {"gain_db": [17.2, 18.2], "fug": [1.0e7, 1.5e7]},
        "theory": {"fug": 1.22e7, "note": "fug ~= Av*fp, fp = 1/(2*pi*RD*CL) = 1.59MHz (single-pole)"},
    },
    {
        "name": "电流镜 (SKY130 real)",
        "category": "放大",
        "analysis": ".dc",
        "netlist": f"""* Current mirror - SKY130, m=2 parallel (W-identical, no Vth drift)
.include "{_PDK_CORNER}"
IREF 0 vref DC 100u
XM1 vref vref 0 0 sky130_fd_pr__nfet_01v8 w=5 l=1
XM2 vout vref 0 0 sky130_fd_pr__nfet_01v8 w=5 l=1 m=2
VOUT vout 0 DC 1.0
.DC VOUT 0.2 1.8 0.1
.SAVE i(VOUT)
.MEAS DC iout_a FIND i(VOUT) AT=1.0
.MEAS DC i_lo FIND i(VOUT) AT=0.5
.MEAS DC i_hi FIND i(VOUT) AT=1.8
.MEAS DC rout_ohm PARAM='(1.8-0.5)/(i_lo-i_hi)'
.END
""",
        "spec": {"iout_a": [-2.1e-4, -1.9e-4], "rout_ohm": [8.0e4, 1.3e5]},
        "theory": {"iout_a": -2.0e-4, "note": "Iout = m*Iref (m=2 parallel identical W)"},
    },
    {
        "name": "五管 OTA 闭环稳定性 (SKY130 real)",
        "category": "放大",
        "analysis": ".tran",
        "netlist": f"""* 5T OTA unity-gain buffer - step response (time-domain PM cross-check)
.include "{_PDK_CORNER}"
VDD VDD 0 DC 1.8
XMP1 o1 o1 VDD VDD sky130_fd_pr__pfet_01v8 w=20 l=1
XMP2 out o1 VDD VDD sky130_fd_pr__pfet_01v8 w=20 l=1
XMN1 o1 vin t 0 sky130_fd_pr__nfet_01v8 w=10 l=1
XMN2 out out t 0 sky130_fd_pr__nfet_01v8 w=10 l=1
XMN3 t vbn 0 0 sky130_fd_pr__nfet_01v8 w=10 l=1
VBIAS vbn 0 DC 0.85
VIN vin 0 PWL(0 0.9, 99u 0.9, 100u 0.91, 400u 0.91)
CL out 0 2p
.TRAN 10n 400u 0 100n
.SAVE v(out)
.MEAS TRAN v_start FIND v(out) AT=99u
.MEAS TRAN v_final FIND v(out) AT=399u
.MEAS TRAN v_peak MAX v(out) FROM=100u TO=399u
.MEAS TRAN overshoot_pct PARAM='100*(v_peak-v_final)/(v_final-v_start)'
.MEAS TRAN step_gain PARAM='(v_final-v_start)/0.01'
.END
""",
        "spec": {"step_gain": [0.95, 1.02], "overshoot_pct": [None, 25.0]},
        "theory": {"step_gain": 1.0, "note": "closed-loop gain = A/(1+A) ~= 1; BSIM4 AC phase unusable, step-response cross-check"},
    },
    {
        "name": "Sallen-Key 二阶低通 (Butterworth)",
        "category": "滤波",
        "analysis": ".ac",
        "netlist": """* Sallen-Key 2nd-order LPF (Butterworth, ideal buffer)
VIN in 0 DC 1 AC 1
R1 in n1 1k
R2 n1 n2 1k
C1 n1 out 220n
C2 n2 0 110n
EOUT out 0 n2 0 1
.AC DEC 20 10 100k
.SAVE vdb(out)
.MEAS AC gain_dc FIND vdb(out) AT=100
.MEAS AC fc_3db WHEN vdb(out)=-3
.MEAS AC gain_2fc FIND vdb(out) AT=2044
.END
""",
        "spec": {"gain_dc": [-0.05, 0.05], "fc_3db": [960.0, 1090.0], "gain_2fc": [-12.8, -11.8]},
        "theory": {"fc_3db": 1023.5, "gain_2fc": -12.3, "note": "fc = 1/(2*pi*sqrt(R1R2C1C2)), Q = sqrt(C1/C2)/2 = 0.707"},
    },
    {
        "name": "施密特触发器迟滞 (SKY130 real)",
        "category": "逻辑",
        "analysis": ".tran",
        "netlist": f"""* Schmitt trigger - SKY130 6T parallel-feedback, triangle dual sweep
.include "{_PDK_CORNER}"
VDD VDD 0 DC 1.8
XMP1 out in VDD VDD sky130_fd_pr__pfet_01v8 w=8 l=0.5
XMN1 out in 0 0 sky130_fd_pr__nfet_01v8 w=2 l=0.5
XMP2 outb out VDD VDD sky130_fd_pr__pfet_01v8 w=2 l=0.5
XMN2 outb out 0 0 sky130_fd_pr__nfet_01v8 w=1 l=0.5
XMP3 out outb VDD VDD sky130_fd_pr__pfet_01v8 w=1 l=0.5
XMN3 out outb 0 0 sky130_fd_pr__nfet_01v8 w=0.42 l=0.5
VIN in 0 PWL(0 0, 1m 1.8, 2m 0, 3m 0)
.IC V(out)=1.8 V(outb)=0
.TRAN 1u 3m
.SAVE v(out)
.MEAS TRAN vmax MAX v(out)
.MEAS TRAN vmin MIN v(out)
.MEAS TRAN vth_up FIND v(in) WHEN v(out)=0.9 FALL=1
.MEAS TRAN vth_dn FIND v(in) WHEN v(out)=0.9 RISE=1
.MEAS TRAN hyst_v PARAM='vth_up-vth_dn'
.END
""",
        "spec": {"vmax": [1.7, 1.9], "vmin": [-0.05, 0.05], "vth_up": [0.8, 1.1], "vth_dn": [0.3, 0.65], "hyst_v": [0.2, 0.8]},
        "theory": {"note": "parallel-feedback Schmitt: thresholds set by main-inverter/weak-feedback strength ratio (SKY130 nfet:pfet drive ~4:1); hyst = vth_up - vth_dn"},
    },
    {
        "name": "RC 高通滤波器",
        "category": "滤波",
        "analysis": ".ac",
        "netlist": """* RC high-pass filter (theory check)
VIN in 0 DC 0 AC 1
C1 in out 1u
R1 out 0 1k
.AC DEC 10 10 1Meg
.SAVE v(out)
.MEAS AC gain_159Hz FIND vdb(out) AT=159
.MEAS AC fc_3db WHEN vdb(out)=-3
.END
""",
        "spec": {"gain_159Hz": [-3.2, -2.8], "fc_3db": [140.0, 180.0]},
        "theory": {"fc_3db": 159.15, "note": "fc = 1/(2*pi*R*C); passband gain -> 0 dB"},
    },
    {
        "name": "电阻分压器",
        "category": "电源",
        "analysis": ".dc",
        "netlist": """* Resistive divider (theory check)
VIN in 0 DC 3.3
R1 in out 10k
R2 out 0 20k
.DC VIN 3.0 3.6 0.1
.SAVE v(out)
.MEAS DC vout FIND v(out) AT=3.3
.END
""",
        "spec": {"vout": [2.15, 2.25]},
        "theory": {"vout": 2.2, "note": "Vout = Vin*R2/(R1+R2) = 3.3*20/30"},
    },
    {
        "name": "源极跟随器 (SKY130 real)",
        "category": "放大",
        "analysis": ".ac",
        "netlist": f"""* Source follower - SKY130 nfet, pulldown resistor load
.include "{_PDK_CORNER}"
VDD VDD 0 DC 1.8
RL out 0 20k
XM1 VDD in out 0 sky130_fd_pr__nfet_01v8 w=10 l=1
VIN in 0 DC 1.45 AC 1
CL out 0 1p
.AC DEC 20 10 100Meg
.SAVE vdb(out)
.MEAS AC gain_db FIND vdb(out) AT=100
.MEAS AC zf WHEN vdb(out)=-3
.END
""",
        "spec": {"gain_db": [-3.0, -1.8], "zf": [2.0e7, 4.0e7]},
        "theory": {"gain_db": -2.2, "zf": 3.6e7, "note": "Av = gm*RL/(1+gm*RL) ~= 0.78 (body effect); zf = (1+gm*RL)/(2*pi*RL*CL)"},
    },
    {
        "name": "CMOS 反相器 VTC (SKY130 real)",
        "category": "逻辑",
        "analysis": ".dc",
        "netlist": f"""* CMOS inverter VTC - SKY130, wp=2wn
.include "{_PDK_CORNER}"
VDD VDD 0 DC 1.8
XMP out in VDD VDD sky130_fd_pr__pfet_01v8 w=2 l=0.5
XMN out in 0 0 sky130_fd_pr__nfet_01v8 w=1 l=0.5
VIN in 0 DC 0
.DC VIN 0 1.8 0.01
.SAVE v(out)
.MEAS DC voh FIND v(out) AT=0
.MEAS DC vol FIND v(out) AT=1.8
.MEAS DC vm FIND v(in) WHEN v(out)=0.9 FALL=1
.END
""",
        "spec": {"voh": [1.75, 1.85], "vol": [-0.01, 0.01], "vm": [0.65, 0.80]},
        "theory": {"vm": 0.726, "note": "VM where Ion_p = Ion_n; SKY130 nfet drive ~2-3x pfet -> VM < VDD/2 even at wp=2wn"},
    },
    {
        "name": "环形振荡器 (SKY130 real)",
        "category": "逻辑",
        "analysis": ".tran",
        "netlist": f"""* 5-stage ring oscillator - SKY130 inverters
.include "{_PDK_CORNER}"
VDD VDD 0 DC 1.8
.SUBCKT inv in out VDD
XMP out in VDD VDD sky130_fd_pr__pfet_01v8 w=1 l=0.5
XMN out in 0 0 sky130_fd_pr__nfet_01v8 w=0.5 l=0.5
.ENDS
X1 n1 n2 VDD inv
X2 n2 n3 VDD inv
X3 n3 n4 VDD inv
X4 n4 n5 VDD inv
X5 n5 n1 VDD inv
.IC V(n1)=0 V(n2)=1.8 V(n3)=0 V(n4)=1.8 V(n5)=0
.TRAN 5p 20n
.SAVE v(n1)
.MEAS TRAN t1 WHEN v(n1)=0.9 RISE=5
.MEAS TRAN t2 WHEN v(n1)=0.9 RISE=10
.MEAS TRAN period PARAM='(t2-t1)/5'
.MEAS TRAN freq_hz PARAM='1/period'
.END
""",
        "spec": {"freq_hz": [5.0e8, 9.0e8]},
        "theory": {"freq_hz": 6.84e8, "note": "f = 1/(2*N*td), N=5; implied td ~= 146ps (device-cap limited, no wiring load)"},
    },
    {
        "name": "交叉耦合锁存器写入保持 (SKY130 real)",
        "category": "存储单元",
        "analysis": ".tran",
        "netlist": f"""* Cross-coupled latch write-hold - SKY130
.include "{_PDK_CORNER}"
VDD VDD 0 DC 1.8
XMP1 q qb VDD VDD sky130_fd_pr__pfet_01v8 w=1 l=0.5
XMN1 q qb 0 0 sky130_fd_pr__nfet_01v8 w=1 l=0.5
XMP2 qb q VDD VDD sky130_fd_pr__pfet_01v8 w=1 l=0.5
XMN2 qb q 0 0 sky130_fd_pr__nfet_01v8 w=1 l=0.5
XW1 q wl bl 0 sky130_fd_pr__nfet_01v8 w=8 l=0.5
VBL bl 0 PWL(0 1.8, 11n 1.8, 11.5n 0, 20n 0)
VWL wl 0 PWL(0 0, 1n 0, 2n 1.8, 6n 1.8, 6.1n 0, 12n 0, 13n 1.8, 17n 1.8, 17.1n 0, 20n 0)
.IC V(q)=0 V(qb)=1.8
.TRAN 10p 20n
.SAVE v(q)
.MEAS TRAN v_after_write1 FIND v(q) AT=10n
.MEAS TRAN v_after_write0 FIND v(q) AT=19n
.END
""",
        "spec": {"v_after_write1": [1.7, 1.85], "v_after_write0": [-0.01, 0.01]},
        "theory": {"note": "bistable cross-coupled pair; write via strong access nfet (w=8 vs w=1 feedback) then WL=0 hold"},
    },
]


def validate_no_abs_path(netlist_text: str) -> None:
    """拒绝绝对路径入库：Windows 盘符（C:\\ / C:/）与反斜杠（网表统一用正斜杠）。"""
    if re.search(r"[A-Za-z]:[\\/]", netlist_text) or "\\" in netlist_text:
        raise ValueError("netlist_text 含绝对路径/反斜杠：请改用 {PDK_TT_MODELS} 占位符")


def resolve_netlist(netlist_text: str, pdk_dir: str, corner: str = "tt") -> str:
    """把占位符替换为 pdk_dir 下的实际路径；pdk_dir 未配置且有占位符时显式报错。

    {PDK_CORNER_MODELS} 按 corner 参数解析（tt/ss/ff/sf/fs，默认 tt）；
    显式占位符（如 {PDK_TT_MODELS}）始终解析到固定 corner。
    """
    if corner not in CORNERS:
        raise ValueError(f"unknown corner {corner!r}, expected one of {CORNERS}")
    out = netlist_text.replace(
        _PDK_CORNER, f"{{PDK_{corner.upper()}_MODELS}}" if pdk_dir else _PDK_CORNER
    )
    for ph, rel in PLACEHOLDERS.items():
        out = out.replace(ph, f"{pdk_dir}/{rel}" if pdk_dir else ph)
    if any(ph in out for ph in [*PLACEHOLDERS, _PDK_CORNER]):
        raise ValueError("PDK 占位符未解析：请在 .env 配置 PDK_DIR")
    return out


def seed_scenarios(db: Database) -> list[str]:
    """灌入基准场景（幂等，INSERT OR REPLACE），返回场景名列表。"""
    names = []
    for sc in SCENARIOS:
        validate_no_abs_path(sc["netlist"])
        db.execute(
            "INSERT OR REPLACE INTO scenarios"
            "(name, analysis, netlist_text, spec_json, theory_json, corner, active, category)"
            " VALUES(?,?,?,?,?,?,1,?)",
            (
                sc["name"],
                sc["analysis"],
                sc["netlist"],
                json.dumps(sc["spec"]),
                json.dumps(sc["theory"]),
                "tt",
                sc["category"],
            ),
        )
        names.append(sc["name"])
    return names


def list_scenarios(db: Database, active_only: bool = True) -> list[dict]:
    """读取场景注册表（json 字段已解析）。"""
    sql = ("SELECT name, analysis, netlist_text, spec_json, theory_json, corner, active, category"
           " FROM scenarios")
    rows = db.query(sql + (" WHERE active=1" if active_only else "") + " ORDER BY rowid")
    for r in rows:
        r["spec"] = json.loads(r.pop("spec_json"))
        r["theory"] = json.loads(r.pop("theory_json"))
    return rows
