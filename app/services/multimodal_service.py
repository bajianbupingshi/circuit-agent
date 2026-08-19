"""M-D1 多模态 POC：波形图提取（10 样本）+ Layout DRC 文本比对。

波形提取链路（验收：10 样本特征提取正确率 >= 80%）：
  matplotlib 生成样本图（固定数学，无随机）+ 侧车 JSON（轴范围/刻度类型/理论真值）
  → 像素级轴框检测（黑色 spine 矩形）→ 曲线数字化（颜色掩码 + 逐列中值）
  → 特征提取（峰值 / -3dB 带宽 / 中心频率 / 周期 / 终值 / 上升时间 / 迟滞阈值）
  → 与理论真值比对（每特征容差独立口径）。
轴标定来源：侧车 JSON（离线确定性路径，测试与 POC 可复现）；生产可替换为
视觉 LLM 读轴（gateway llm.image_message 已支持图片内容块透传，本 POC 不依赖外部 API）。

Layout DRC：规则文本化（SKY130 精简子集）→ 与版图文本描述比对；
有 LLM 时走 LLM 比对，无 LLM 时确定性正则比对（离线 POC 口径）。
"""
from __future__ import annotations

import json
import math
import re
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

CURVE_COLOR = "blue"  # 生成与检测约定同色（纯蓝 #0000FF）


# ---------------------------------------------------------------- 样本数学
def _rc_lpf(f: float) -> float:
    fc = 159.15
    return 20 * math.log10(1 / math.sqrt(1 + (f / fc) ** 2))


def _rc_hpf(f: float) -> float:
    fc = 159.15
    r = f / fc
    return 20 * math.log10(r / math.sqrt(1 + r * r))


def _butter2(f: float) -> float:
    fc = 1000.0
    return 20 * math.log10(1 / math.sqrt(1 + (f / fc) ** 4))


def _sine(t: float) -> float:
    return math.sin(2 * math.pi * t)


def _square(t: float) -> float:
    return 1.8 if (t % 2.0) < 1.0 else 0.0


def _triangle(t: float) -> float:
    q = (t % 4.0) / 4.0
    return 0.5 * (1 - 2 * abs(2 * q - 1))


def _rc_step(t: float) -> float:
    return 1.0 - math.exp(-t / 0.5)


def _ringing(t: float) -> float:
    z, wn = 0.2, 2 * math.pi  # ζ=0.2, 1kHz（t 单位 ms）
    wd = wn * math.sqrt(1 - z * z)
    return 1.0 - math.exp(-z * wn * t) * (
        math.cos(wd * t) + (z / math.sqrt(1 - z * z)) * math.sin(wd * t)
    )


def _bandpass(f: float) -> float:
    f0, q = 10000.0, 5.0
    x = f / f0
    return 20 * math.log10(1 / math.sqrt(1 + q * q * (x - 1 / x) ** 2))


def _vtc(v: float) -> float:
    return 1.8 / (1.0 + math.exp(50 * (v - 0.9)))


# 10 样本定义：kind 决定特征提取器；truth 为解析真值（与生成数学同源）
SAMPLES: list[dict] = [
    {"title": "RC LPF gain", "kind": "ac", "x": [1.0, 1e6], "y": [-40.0, 5.0],
     "xscale": "log", "fn": _rc_lpf, "truth": {"peak_db": 0.0, "fc_3db_hz": 159.15}},
    {"title": "RC HPF gain", "kind": "ac", "x": [1.0, 1e6], "y": [-40.0, 5.0],
     "xscale": "log", "fn": _rc_hpf, "truth": {"fc_3db_hz": 159.15}},
    {"title": "Butterworth LPF", "kind": "ac", "x": [10.0, 1e5], "y": [-60.0, 5.0],
     "xscale": "log", "fn": _butter2, "truth": {"peak_db": 0.0, "fc_3db_hz": 1000.0}},
    {"title": "Sine 1kHz", "kind": "tran", "x": [0.0, 3.0], "y": [-1.5, 1.5],
     "fn": _sine, "truth": {"v_max": 1.0, "period_ms": 1.0}},
    {"title": "Square 500Hz", "kind": "tran", "x": [0.0, 6.0], "y": [-0.2, 2.0],
     "fn": _square, "truth": {"v_max": 1.8, "v_min": 0.0, "period_ms": 2.0}},
    {"title": "Triangle 250Hz", "kind": "tran", "x": [0.0, 8.0], "y": [-0.7, 0.7],
     "fn": _triangle, "truth": {"v_max": 0.5, "period_ms": 4.0}},
    {"title": "RC step response", "kind": "step", "x": [0.0, 5.0], "y": [-0.05, 1.1],
     "fn": _rc_step, "truth": {"v_final": 1.0, "t50_ms": 0.3466}},
    {"title": "Ringing (zeta=0.2)", "kind": "step", "x": [0.0, 5.0], "y": [-0.1, 1.8],
     "fn": _ringing, "truth": {"v_final": 1.0, "overshoot_pct": 52.7}},
    {"title": "Bandpass Q=5", "kind": "bandpass", "x": [100.0, 1e7], "y": [-60.0, 5.0],
     "xscale": "log", "fn": _bandpass, "truth": {"peak_db": 0.0, "f0_hz": 10000.0}},
    {"title": "Inverter VTC", "kind": "dc", "x": [0.0, 1.8], "y": [-0.1, 2.0],
     "fn": _vtc, "truth": {"trip_v": 0.9}},
]

# 特征容差：("rel", r) 相对误差 |提取-真值|/|真值|；("abs", a) 绝对误差
TOLERANCE: dict[str, tuple[str, float]] = {
    "fc_3db_hz": ("rel", 0.15), "f0_hz": ("rel", 0.15),
    "period_ms": ("rel", 0.15), "t50_ms": ("rel", 0.20),
    "v_max": ("abs", 0.15), "v_min": ("abs", 0.15), "v_final": ("abs", 0.12),
    "peak_db": ("abs", 0.5), "overshoot_pct": ("abs", 8.0), "trip_v": ("abs", 0.12),
}


# ---------------------------------------------------------------- 样本生成
def generate_samples(out_dir: str | Path) -> list[Path]:
    """生成 10 张波形 PNG + 侧车 JSON（轴范围/类型/真值），固定无随机。"""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    paths: list[Path] = []
    for i, s in enumerate(SAMPLES, 1):
        lo, hi = s["x"]
        xs = np.logspace(math.log10(lo), math.log10(hi), 800) if s.get("xscale") == "log" \
            else np.linspace(lo, hi, 800)
        ys = np.array([s["fn"](float(x)) for x in xs])
        fig = plt.figure(figsize=(6.4, 4.8), dpi=100)
        ax = fig.add_axes([0.10, 0.12, 0.85, 0.82])
        if s.get("xscale") == "log":
            ax.set_xscale("log")
        ax.plot(xs, ys, color=CURVE_COLOR, linewidth=1.6)
        ax.set_xlim(*s["x"])
        ax.set_ylim(*s["y"])
        ax.set_xlabel("freq [Hz]" if s.get("xscale") == "log" else "time [ms]")
        ax.set_ylabel("value")
        ax.set_title(s["title"])
        png = out / f"sample_{i:02d}.png"
        fig.savefig(png, dpi=100)
        plt.close(fig)
        png.with_suffix(".json").write_text(
            json.dumps(
                {"name": s["title"], "kind": s["kind"], "x": s["x"], "y": s["y"],
                 "xscale": s.get("xscale", "linear"), "truth": s["truth"]},
                ensure_ascii=False, indent=1,
            ),
            encoding="utf-8",
        )
        paths.append(png)
    return paths


# ---------------------------------------------------------------- 图像分析
def detect_plot_area(img: np.ndarray) -> tuple[int, int, int, int]:
    """像素级检测坐标轴框：黑色 spine 矩形 → (left, top, right, bottom)。"""
    h, w = img.shape[:2]
    dark = img.max(axis=2) < 90
    rows = np.where(dark.sum(axis=1) > 0.5 * w)[0]
    cols = np.where(dark.sum(axis=0) > 0.5 * h)[0]
    if len(rows) < 2 or len(cols) < 2:
        raise ValueError("未检测到坐标轴框（黑色 spine 矩形）")
    return int(cols[0]), int(rows[0]), int(cols[-1]), int(rows[-1])


def _axis_map(u: float, rng: list[float], scale: str) -> float:
    """像素比例 u∈[0,1] → 数据坐标（linear / log 插值）。"""
    if scale == "log":
        lo, hi = math.log10(rng[0]), math.log10(rng[1])
        return 10 ** (lo + u * (hi - lo))
    return rng[0] + u * (rng[1] - rng[0])


def digitize_curve(img: np.ndarray, area: tuple[int, int, int, int],
                   axis: dict) -> list[tuple[float, float]]:
    """曲线数字化：蓝色掩码 + 逐列中值 → 数据坐标点列。"""
    left, top, right, bottom = area
    r, g, b = img[..., 0].astype(int), img[..., 1].astype(int), img[..., 2].astype(int)
    mask = (b > 110) & (r < 110) & (g < 110) & (b - np.maximum(r, g) > 40)
    xs = axis["x"]
    pts: list[tuple[float, float]] = []
    for px in range(left + 1, right):
        ys = np.where(mask[top + 1:bottom, px])[0]
        if len(ys) == 0:
            continue
        py = top + 1 + int(np.median(ys))
        u = (px - left) / (right - left)
        v = 1.0 - (py - top) / (bottom - top)
        pts.append((_axis_map(u, xs, axis.get("xscale", "linear")),
                    _axis_map(v, axis["y"], "linear")))
    if len(pts) < 10:
        raise ValueError(f"曲线数字化点数不足：{len(pts)}")
    return pts


# ---------------------------------------------------------------- 特征提取
def _cross(xs: list[float], ys: list[float], target: float, direction: str) -> float | None:
    """首个穿越 target 的 x（线性插值）；direction: up/down。"""
    for i in range(len(ys) - 1):
        a, b = ys[i], ys[i + 1]
        if (direction == "down" and a > target >= b) or (direction == "up" and a < target <= b):
            f = (target - a) / (b - a) if b != a else 0.0
            return xs[i] + f * (xs[i + 1] - xs[i])
    return None


def _rising_crossings(xs: list[float], ys: list[float], mid: float) -> list[float]:
    out: list[float] = []
    for i in range(len(ys) - 1):
        if ys[i] < mid <= ys[i + 1]:
            f = (mid - ys[i]) / (ys[i + 1] - ys[i])
            out.append(xs[i] + f * (xs[i + 1] - xs[i]))
    return out


def extract_features(points: list[tuple[float, float]], kind: str) -> dict:
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    out: dict = {}
    if kind in ("ac", "bandpass"):
        peak = max(ys)
        out["peak_db"] = round(peak, 2)
        if kind == "ac":
            # 低通下降穿越 / 高通上升穿越（先 down 后 up）
            fc = _cross(xs, ys, peak - 3.01, "down")
            if fc is None:
                fc = _cross(xs, ys, peak - 3.01, "up")
            out["fc_3db_hz"] = round(fc, 2) if fc is not None else None
        else:
            out["f0_hz"] = round(xs[ys.index(peak)], 1)
    elif kind == "tran":
        vmax, vmin = max(ys), min(ys)
        out["v_max"] = round(vmax, 3)
        out["v_min"] = round(vmin, 3)
        rising = _rising_crossings(xs, ys, (vmax + vmin) / 2)
        if len(rising) >= 2:
            out["period_ms"] = round((rising[-1] - rising[0]) / (len(rising) - 1), 3)
    elif kind == "step":
        n = max(1, len(ys) // 10)
        v_final = sum(ys[-n:]) / n
        out["v_final"] = round(v_final, 3)
        t50 = _cross(xs, ys, 0.5 * v_final, "up")
        out["t50_ms"] = round(t50, 4) if t50 is not None else None
        out["overshoot_pct"] = round((max(ys) - v_final) / v_final * 100, 1)
    elif kind == "dc":
        mid = (max(ys) + min(ys)) / 2
        trip = _cross(xs, ys, mid, "down")
        out["trip_v"] = round(trip, 3) if trip is not None else None
    return out


class WaveformExtractor:
    """波形图 → 结构化特征（轴标定：侧车 JSON；曲线：像素数字化）。"""

    def extract(self, image_path: str | Path) -> dict:
        path = Path(image_path)
        sidecar = path.with_suffix(".json")
        if not sidecar.exists():
            raise ValueError(f"缺少轴标定侧车文件：{sidecar}")
        meta = json.loads(sidecar.read_text(encoding="utf-8"))
        img = np.asarray(Image.open(path).convert("RGB"))
        area = detect_plot_area(img)
        points = digitize_curve(img, area, meta)
        return {
            "image": path.name,
            "name": meta.get("name", path.stem),
            "kind": meta["kind"],
            "n_points": len(points),
            "plot_area_px": list(area),
            "features": extract_features(points, meta["kind"]),
        }


# ---------------------------------------------------------------- DRC 文本比对
DRC_RULES = """# SKY130 精简 DRC 规则（文本化，POC 口径）
min_width poly >= 0.15um
min_width met1 >= 0.14um
min_width nwell >= 0.5um
min_spacing poly-poly >= 0.21um
min_spacing met1-met1 >= 0.14um
min_enclosure nwell-tap >= 0.15um
"""

LAYOUT_EXAMPLE = """# 版图描述（文本化，POC 口径）
poly wire W=0.13um L=2.0um
met1 wire W=0.20um L=5.0um
nwell rect W=3.0um L=3.0um
spacing poly-poly = 0.18um
spacing met1-met1 = 0.30um
"""


def _drc_deterministic(layout_desc: str, rules: str) -> list[dict]:
    """确定性比对（离线路径）：规则行 ↔ 版图行逐项比对。"""
    width_req = {m[0]: float(m[1]) for m in
                 re.findall(r"min_width\s+(\S+)\s*>=\s*([0-9.]+)um", rules)}
    space_req = {m[0]: float(m[1]) for m in
                 re.findall(r"min_spacing\s+(\S+)\s*>=\s*([0-9.]+)um", rules)}
    violations: list[dict] = []
    for layer, w in re.findall(r"(\S+)\s+wire\s+W=([0-9.]+)um", layout_desc):
        if layer in width_req and float(w) < width_req[layer]:
            violations.append({"rule": f"min_width {layer} >= {width_req[layer]}um",
                               "layer": layer, "required": f"{width_req[layer]}um",
                               "actual": f"{w}um"})
    for pair, s in re.findall(r"spacing\s+(\S+)\s*=\s*([0-9.]+)um", layout_desc):
        if pair in space_req and float(s) < space_req[pair]:
            violations.append({"rule": f"min_spacing {pair} >= {space_req[pair]}um",
                               "layer": pair, "required": f"{space_req[pair]}um",
                               "actual": f"{s}um"})
    return violations


class MultimodalService:
    """M-D1 POC 服务：波形图评估（10 样本 >=80%）+ Layout DRC 文本比对。"""

    def __init__(self, llm=None):
        self.llm = llm
        self.extractor = WaveformExtractor()

    # ------------------------------------------------------------- 波形评估
    def waveform_eval(self, samples_dir: str | Path) -> dict:
        out = Path(samples_dir)
        pngs = sorted(out.glob("sample_*.png"))
        if not pngs:
            pngs = generate_samples(out)
        rows: list[dict] = []
        for png in pngs:
            res = self.extractor.extract(png)
            truth = json.loads(png.with_suffix(".json").read_text(encoding="utf-8"))["truth"]
            checks = self._check_features(res["features"], truth)
            rows.append({
                "sample": res["image"], "name": res["name"], "kind": res["kind"],
                "features": res["features"], "truth": truth, "checks": checks,
                "pass": all(checks.values()),
            })
        total, passed = len(rows), sum(1 for r in rows if r["pass"])
        accuracy = passed / total if total else 0.0
        return {"rows": rows, "total": total, "passed": passed,
                "accuracy": accuracy, "pass": accuracy >= 0.8}

    @staticmethod
    def _check_features(features: dict, truth: dict) -> dict[str, bool]:
        checks: dict[str, bool] = {}
        for k, tv in truth.items():
            fv = features.get(k)
            checks[k] = False
            if fv is None:
                continue
            mode, lim = TOLERANCE[k]
            err = abs(fv - tv) / (abs(tv) if mode == "rel" and tv else 1.0)
            checks[k] = err <= lim
        return checks

    # ------------------------------------------------------------- Layout DRC
    def layout_drc_check(self, layout_desc: str, rules: str = DRC_RULES) -> dict:
        """DRC 规则文本 vs 版图文本描述：LLM 比对（有 LLM）或确定性比对（离线）。"""
        if self.llm is not None:
            prompt = (
                "你是版图 DRC 检查器。按规则文本检查版图描述，找出全部违例。\n"
                f"规则：\n{rules}\n版图描述：\n{layout_desc}\n"
                '输出 JSON：{"violations": [{"rule": "规则文本", "layer": "层名", '
                '"required": "要求值", "actual": "实际值"}]}\n'
                "无违例时 violations 为空数组。只输出 JSON。"
            )
            resp = self.llm.complete([{"role": "user", "content": prompt}])
            m = re.search(r"\{.*\}", resp.text, re.S)
            if not m:
                raise ValueError(f"LLM 未返回 JSON：{resp.text[:200]!r}")
            violations = json.loads(m.group()).get("violations", [])
        else:
            violations = _drc_deterministic(layout_desc, rules)
        return {"violations": violations, "n_violations": len(violations),
                "pass": len(violations) == 0, "checker": "llm" if self.llm else "deterministic"}
