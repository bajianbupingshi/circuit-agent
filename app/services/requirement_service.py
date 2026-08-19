"""M-D2 需求模板：自然语言需求 → 结构化规格（5 份，按场景分类）。

流程：关键词匹配模板（确定性）→ LLM 少样本抽取（模板自带 example 对）→ JSON 校验。
规格字段与场景注册表（app/db/scenarios.py）spec 口径一致，可直接用于规格比对。
"""
from __future__ import annotations

import json
import logging
import re

log = logging.getLogger("app.requirements")


# ---------------------------------------------------------------- 5 份模板
# fields: 规格字段定义（name/unit/desc），与 scenarios.spec 口径对齐
REQUIREMENT_TEMPLATES: dict[str, dict] = {
    "ldo": {
        "name": "LDO 稳压器需求模板",
        "category": "电源",
        "keywords": ["ldo", "稳压", "电源", "负载调整率", "压差", "dropout", "线性调整率"],
        "fields": [
            {"name": "vout_v", "unit": "V", "desc": "标称输出电压"},
            {"name": "iout_max_ma", "unit": "mA", "desc": "最大负载电流"},
            {"name": "loadreg_mv_per_ma", "unit": "mV/mA", "desc": "负载调整率上限"},
            {"name": "dropout_mv", "unit": "mV", "desc": "压差上限"},
        ],
        "example": "设计一个 3.3V 输出的 LDO，最大负载 50mA，负载调整率不超过 0.5mV/mA，压差小于 200mV。",
        "spec_example": {
            "vout_v": 3.3, "iout_max_ma": 50, "loadreg_mv_per_ma": 0.5, "dropout_mv": 200,
        },
    },
    "ota": {
        "name": "OTA 运放需求模板",
        "category": "放大",
        "keywords": ["ota", "运放", "放大器", "增益", "单位增益带宽", "ugf", "相位裕度", "gm"],
        "fields": [
            {"name": "gain_db_min", "unit": "dB", "desc": "开环直流增益下限"},
            {"name": "ugf_mhz_min", "unit": "MHz", "desc": "单位增益带宽下限"},
            {"name": "pm_deg_min", "unit": "°", "desc": "相位裕度下限"},
            {"name": "vdd_v", "unit": "V", "desc": "电源电压"},
            {"name": "cl_pf", "unit": "pF", "desc": "负载电容"},
        ],
        "example": "五管 OTA，1.8V 电源，负载 2pF，增益至少 35dB，单位增益带宽 1MHz 以上，相位裕度 60°。",
        "spec_example": {
            "gain_db_min": 35, "ugf_mhz_min": 1, "pm_deg_min": 60, "vdd_v": 1.8, "cl_pf": 2,
        },
    },
    "lpf": {
        "name": "低通滤波器需求模板",
        "category": "滤波",
        "keywords": ["滤波", "低通", "截止频率", "带外抑制", "纹波", "sallen", "rc"],
        "fields": [
            {"name": "fc_hz", "unit": "Hz", "desc": "-3dB 截止频率"},
            {"name": "stopband_hz", "unit": "Hz", "desc": "带外起始频率"},
            {"name": "stopband_db_max", "unit": "dB", "desc": "带外抑制上限（负值）"},
            {"name": "order_min", "unit": "-", "desc": "最小阶数"},
        ],
        "example": "二阶 Butterworth 低通，截止频率 1kHz，2kHz 处衰减不超过 -12dB。",
        "spec_example": {
            "fc_hz": 1000, "stopband_hz": 2000, "stopband_db_max": -12, "order_min": 2,
        },
    },
    "rosc": {
        "name": "环形振荡器需求模板",
        "category": "逻辑",
        "keywords": ["环形振荡", "振荡器", "振频", "反相器链", "ring", "osc", "占空比"],
        "fields": [
            {"name": "freq_mhz", "unit": "MHz", "desc": "振荡频率"},
            {"name": "vdd_v", "unit": "V", "desc": "电源电压"},
            {"name": "stages", "unit": "-", "desc": "反相器级数"},
            {"name": "duty_pct", "unit": "%", "desc": "占空比（理想 50）"},
        ],
        "example": "5 级环形振荡器，1.8V 电源，振荡频率 700MHz，占空比接近 50%。",
        "spec_example": {"freq_mhz": 700, "vdd_v": 1.8, "stages": 5, "duty_pct": 50},
    },
    "latch": {
        "name": "锁存器需求模板",
        "category": "存储单元",
        "keywords": ["锁存", "存储单元", "位单元", "sram", "写入时间", "保持", "交叉耦合", "字线"],
        "fields": [
            {"name": "vdd_v", "unit": "V", "desc": "电源电压"},
            {"name": "write_time_ns_max", "unit": "ns", "desc": "写入时间上限"},
            {"name": "hold_margin_pct_min", "unit": "%", "desc": "保持电平裕度下限（占 VDD 百分比）"},
            {"name": "access_ratio_min", "unit": "-", "desc": "存取管/反馈管驱动比下限"},
        ],
        "example": "交叉耦合锁存器，1.8V 电源，写入时间小于 2ns，保持电平不低于 VDD 的 95%，存取管驱动至少为反馈管 4 倍。",
        "spec_example": {
            "vdd_v": 1.8, "write_time_ns_max": 2, "hold_margin_pct_min": 95, "access_ratio_min": 4,
        },
    },
}


class RequirementService:
    def __init__(self, llm):
        self.llm = llm

    # ------------------------------------------------------------- 模板
    def templates(self) -> list[dict]:
        """5 份模板（含示例需求与示例规格，可作前端表单/LLM 少样本）。"""
        return [
            {"id": k, "name": t["name"], "category": t["category"],
             "fields": t["fields"], "example": t["example"], "spec_example": t["spec_example"]}
            for k, t in REQUIREMENT_TEMPLATES.items()
        ]

    def match(self, text: str) -> tuple[str, dict]:
        """按关键词命中数选模板（确定性路由，无命中/并列时报错）。"""
        low = text.lower()
        scores = {
            k: sum(1 for kw in t["keywords"] if kw in low)
            for k, t in REQUIREMENT_TEMPLATES.items()
        }
        best = max(scores.values())
        if best == 0:
            raise ValueError(f"需求无法匹配任何模板：{text!r}")
        winners = [k for k, s in scores.items() if s == best]
        if len(winners) > 1:
            raise ValueError(f"需求命中多个模板 {winners}，请补充关键指标描述")
        return winners[0], REQUIREMENT_TEMPLATES[winners[0]]

    # ------------------------------------------------------------- 抽取
    def extract(self, text: str, template_id: str | None = None) -> dict:
        """自然语言需求 → 结构化规格（LLM 少样本抽取 + 字段校验）。"""
        if template_id is not None:
            if template_id not in REQUIREMENT_TEMPLATES:
                raise KeyError(f"template not found: {template_id!r}")
            tid, tpl = template_id, REQUIREMENT_TEMPLATES[template_id]
        else:
            tid, tpl = self.match(text)
        field_names = [f["name"] for f in tpl["fields"]]
        prompt = (
            f"你是模拟电路规格工程师。按模板把需求提取为 JSON 规格。\n"
            f"字段（必须全部出现）：{json.dumps(field_names)}\n"
            f"示例需求：{tpl['example']}\n"
            f"示例规格：{json.dumps(tpl['spec_example'], ensure_ascii=False)}\n"
            f"需求：{text}\n"
            f"只输出一个 JSON 对象，不要输出其他内容。"
        )
        resp = self.llm.complete([{"role": "user", "content": prompt}])
        spec = self._parse_json(resp.text)
        missing = [n for n in field_names if n not in spec]
        if missing:
            raise ValueError(f"规格抽取缺字段 {missing}：{spec}")
        unknown = [k for k in spec if k not in field_names]
        if unknown:
            raise ValueError(f"规格含未知字段 {unknown}（模板 {tid}）")
        return {"template": tid, "category": tpl["category"], "spec": spec}

    @staticmethod
    def _parse_json(text: str) -> dict:
        m = re.search(r"\{.*\}", text, re.S)
        if not m:
            raise ValueError(f"LLM 未返回 JSON：{text[:200]!r}")
        return json.loads(m.group())
