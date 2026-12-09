"""调色组合 LUT（v0.8.5）：技术校准 + 四步创作调色，烘成一张 65³。

原来一条调色是四张 33³ LUT 串联（曲线 / 色轮 / 七色 HSL / 色相饱和度），
中间夹 format=rgb24，再外挂 eq / colortemperature / colorbalance 三条滤镜 ——
一条调色 4 次 8bit 量化、4 次插值，且白平衡与曝光都在 gamma 空间做。

v0.8.4 先把四张合成一张；v0.8.5 把技术段也搬进来，并按线性空间算：

    [线性] 白平衡（CCT + tint，Bradford 色适应）→ 曝光（乘性，EV）
    [gamma] 伽马（中间调幂）→ 对比（0.5 pivot）→ 饱和（保 luma）
            → 明度偏移 → 色相/饱和矩阵
    [gamma] 曲线 → 色轮 → 七色 HSL → 色相饱和度（顺序与旧链一致）

参考：MLT / Shotcut 的 lift_gamma_gain 在线性空间处理中间调与高光；Resolve 的节点顺序
是 Balance（白平衡 + 曝光）→ Contrast → Colour → Look（LUT 最后）。这里把整条 look
烘成一张 3D LUT，一次插值 —— 这也是专业链的通行做法。

关键帧仍走 compositor 的旧路径（逐段切换），本模块只负责静态 look。
"""
from __future__ import annotations

import json

import numpy as np

from . import curves as curvestool
from . import hsl7 as hsl7tool
from . import huesat as huesattool
from . import wheels as wheelstool

SPECS = ("curves", "wheels", "hsl7", "huesat")
TOOLS = {
    "curves": curvestool,
    "wheels": wheelstool,
    "hsl7": hsl7tool,
    "huesat": huesattool,
}
CACHE_DIRNAME = "lut"
LUT_SIZE = 65          # 导出；预览用 33（见 compositor 的 grade_size）
ALGO = "g4"            # 合成口径一改就换它，否则旧 .cube 会被当缓存复用（g4：mired 色温 + 曝光曲线 1.15）

GAMMA = 2.2            # 显示 gamma：视频按 BT.709 ≈ 2.2 处理，够用且与 ffmpeg 口径接近
EV_SPAN = 2.5          # 亮度 ±100 对应的曝光范围（±2.5 EV）
EV_CURVE = 1.15        # 滑块响应曲线：>1 把中段压细，1.0 = 线性。1.15 时 ±10 也能看出变化
LUMA = (0.2126, 0.7152, 0.0722)   # Rec.709 亮度系数

# ---- 色温：按 mired（微倒度）线性，暖冷两侧一样重 ----
# 旧口径是 `6500 + temp*35`（开尔文线性），结果 6500→3000K 差 179 mired、
# 6500→10000K 只差 54 mired —— 暖侧是冷侧的 3.3 倍，冷色滑到 +50 几乎看不出。
# mired 是等感知尺度：两侧各 ±85 mired（≈4200K / ≈14500K），拖同样多、变色一样多。
NEUTRAL_MIRED = 1e6 / 6500.0
TEMP_MIRED_SPAN = 85.0


def _k_from_temp(temp: float) -> float:
    m = NEUTRAL_MIRED - float(temp) / 100.0 * TEMP_MIRED_SPAN
    return max(1e6 / 400.0, min(1e6 / 40.0, 1e6 / m))   # 2500K–25000K，Planck 近似再钳一次

# ---- 白平衡：黑体轨迹 + Bradford 色适应 ----
_BFD = np.array([[0.8951, 0.2664, -0.1614],
                 [-0.7502, 1.7135, 0.0367],
                 [0.0389, -0.0685, 1.0296]])
_RGB2XYZ = np.array([[0.4124564, 0.3575761, 0.1804375],
                     [0.2126729, 0.7151522, 0.0721750],
                     [0.0193339, 0.1191920, 0.9503041]])
_XYZ2RGB = np.linalg.inv(_RGB2XYZ)


def _planck_xyz(temp_k: float) -> np.ndarray:
    """Krystek (1985) 黑体轨迹近似 → CIE 1931 XYZ（Y 归一到 1）。

    1000–15000K 范围内误差远小于 1 个 JND，拿来做色适应够了，不用查色匹配函数表。
    """
    t = max(1000.0, min(15000.0, float(temp_k)))
    u = ((0.860117757 + 1.54118254e-4 * t + 1.28641212e-7 * t * t)
         / (1.0 + 8.42420235e-4 * t + 7.08145163e-7 * t * t))
    v = ((0.317398726 + 4.22806245e-5 * t + 4.20481691e-8 * t * t)
         / (1.0 - 2.89741816e-5 * t + 1.61456053e-7 * t * t))
    den = 2.0 * u - 8.0 * v + 4.0
    x = 3.0 * u / den
    y = 2.0 * v / den
    xyz = np.array([x, y, 1.0 - x - y])
    return xyz / max(xyz[1], 1e-9)


def _cat(src_xyz: np.ndarray, dst_xyz: np.ndarray) -> np.ndarray:
    cs = _BFD @ src_xyz
    cd = _BFD @ dst_xyz
    return np.linalg.inv(_BFD) @ np.diag(cd / cs) @ _BFD


def wb_matrix(temp: float, tint: float) -> np.ndarray:
    """线性 RGB 的白平衡矩阵：6500K 中性 → 目标色温 + 绿/品红偏移。

    temp 按 mired 线性（±100 → ±85 mired，≈4300K / ≈14500K），两侧等量、等感知。
    tint 正 = 偏绿、负 = 偏品红；G 与 R/B 各走 ±0.12，两方向幅度相同（旧版 0.12 / 0.06 不对称）。
    """
    k = _k_from_temp(temp)
    m_rgb = _XYZ2RGB @ _cat(_planck_xyz(6500.0), _planck_xyz(k)) @ _RGB2XYZ
    if abs(tint) > 0.01:
        t = max(-100.0, min(100.0, float(tint))) / 100.0 * 0.12
        m_rgb = np.diag([1.0 - t, 1.0 + t, 1.0 - t]) @ m_rgb
    return m_rgb


def hue_sat_matrix(hue: float, sat: float) -> list[float]:
    """色相旋转 × 饱和度 的 3×3 矩阵（行优先 9 个数），与 v0.7.41 的口径一致。

    色相部分来自 CSS filter hue-rotate 的 SVG 规范；饱和度是标准 luma 混色。
    """
    a = np.cos(np.radians(hue))
    b = np.sin(np.radians(hue))
    H = np.array([
        [0.213 + 0.787 * a - 0.213 * b, 0.715 - 0.715 * a - 0.715 * b,
         0.072 - 0.072 * a + 0.928 * b],
        [0.213 - 0.213 * a + 0.143 * b, 0.715 + 0.285 * a + 0.140 * b,
         0.072 - 0.072 * a - 0.283 * b],
        [0.213 - 0.213 * a - 0.787 * b, 0.715 - 0.715 * a + 0.715 * b,
         0.072 + 0.928 * a + 0.072 * b]])
    k = 1.0 + float(sat) / 100.0
    S = np.array([[0.213 + 0.787 * k, 0.715 - 0.715 * k, 0.072 - 0.072 * k],
                  [0.213 - 0.213 * k, 0.715 + 0.285 * k, 0.072 - 0.072 * k],
                  [0.213 - 0.213 * k, 0.715 - 0.715 * k, 0.072 + 0.928 * k]])
    return np.clip(S @ H, -2.0, 2.0).reshape(-1).tolist()


def _tech(c) -> dict:
    return {
        "b": float(getattr(c, "brightness", 0.0) or 0.0),
        "ct": float(getattr(c, "contrast", 1.0) or 1.0),
        "sa": float(getattr(c, "saturation", 1.0) or 1.0),
        "tp": float(getattr(c, "temp", 0.0) or 0.0),
        "ti": float(getattr(c, "tint", 0.0) or 0.0),
        "gm": float(getattr(c, "gamma", 1.0) or 1.0),
        "hu": float(getattr(c, "hue", 0.0) or 0.0),
        "hs": float(getattr(c, "hsl_sat", 0.0) or 0.0),
        "hl": float(getattr(c, "hsl_light", 0.0) or 0.0),
    }


def tech_need(s: dict) -> bool:
    return (abs(s["b"]) > 0.01 or abs(s["ct"] - 1.0) > 0.01 or abs(s["sa"] - 1.0) > 0.01
            or abs(s["tp"]) > 0.01 or abs(s["ti"]) > 0.01 or abs(s["gm"] - 1.0) > 0.01
            or abs(s["hu"]) > 0.01 or abs(s["hs"]) > 0.5 or abs(s["hl"]) > 0.5)


def _apply_tech(rgb, s: dict):
    """技术段：线性域做白平衡与曝光，回到显示 gamma 再做对比 / 饱和 / 色相。"""
    if abs(s["tp"]) > 0.01 or abs(s["ti"]) > 0.01:
        lin = np.clip(rgb, 0.0, 1.0) ** GAMMA
        lin = lin @ wb_matrix(s["tp"], s["ti"]).T
        rgb = np.clip(lin, 0.0, 1.0) ** (1.0 / GAMMA)
    if abs(s["b"]) > 0.01:
        # 曝光是乘性增益：±100 → ±2.5 EV；EV_CURVE 让 ±10 这类细调也有可见变化
        v = max(-100.0, min(100.0, s["b"]))
        ev = (1.0 if v >= 0 else -1.0) * (abs(v) / 100.0) ** EV_CURVE * EV_SPAN
        rgb = np.clip(rgb, 0.0, 1.0) ** GAMMA * (2.0 ** ev)
        rgb = np.clip(rgb, 0.0, 1.0) ** (1.0 / GAMMA)
    gm = min(3.0, max(0.3, s["gm"]))
    if abs(gm - 1.0) > 0.01:
        rgb = np.clip(rgb, 0.0, 1.0) ** (1.0 / gm)
    if abs(s["ct"] - 1.0) > 0.01:
        ct = max(0.1, s["ct"])
        rgb = (rgb - 0.5) * ct + 0.5
    if abs(s["sa"] - 1.0) > 0.01:
        sa = max(0.0, s["sa"])
        lum = rgb @ np.array(LUMA)
        rgb = lum[:, None] + (rgb - lum[:, None]) * sa
    if abs(s["hl"]) > 0.5:
        rgb = rgb + max(-100.0, min(100.0, s["hl"])) / 100.0 * 0.3
    if abs(s["hu"]) > 0.01 or abs(s["hs"]) > 0.5:
        m = np.array(hue_sat_matrix(max(-180.0, min(180.0, s["hu"])),
                                    max(-100.0, min(100.0, s["hs"])))).reshape(3, 3)
        rgb = rgb @ m.T
    return np.clip(rgb, 0.0, 1.0)


def _model(c, key: str):
    return getattr(c, key, None)


def _normed(c) -> dict:
    return {k: TOOLS[k].norm(_model(c, k)) for k in SPECS}


def need(c) -> bool:
    """技术段或四步创作调色里有任何一项不是中性，就烘表。"""
    try:
        if tech_need(_tech(c)):
            return True
    except Exception:
        pass
    for k in SPECS:
        try:
            if TOOLS[k].need(_model(c, k)):
                return True
        except Exception:
            continue
    return False


def key_of(c, size: int = LUT_SIZE) -> str:
    import hashlib

    raw = json.dumps(
        {"p": _normed(c), "t": _tech(c), "n": int(size), "v": ALGO},
        sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:20]


def _sample(table, rgb, n: int):
    """三线性查表：模拟 lut3d 的插值，避免「就近取格」在段与段之间引入台阶。

    表索引 r*n²+g*n+b（与四个模块的 build_table 一致）。
    """
    v = np.clip(rgb, 0.0, 1.0) * (n - 1)
    i0 = np.floor(v).astype(int)
    i1 = np.minimum(i0 + 1, n - 1)
    f = v - i0
    r0, g0, b0 = i0[:, 0], i0[:, 1], i0[:, 2]
    r1, g1, b1 = i1[:, 0], i1[:, 1], i1[:, 2]
    fr, fg, fb = f[:, 0:1], f[:, 1:2], f[:, 2:3]

    def cell(ri, gi, bi):
        return table[(ri * n + gi) * n + bi]

    c00 = cell(r0, g0, b0) * (1 - fb) + cell(r0, g0, b1) * fb
    c01 = cell(r0, g1, b0) * (1 - fb) + cell(r0, g1, b1) * fb
    c10 = cell(r1, g0, b0) * (1 - fb) + cell(r1, g0, b1) * fb
    c11 = cell(r1, g1, b0) * (1 - fb) + cell(r1, g1, b1) * fb
    c0 = c00 * (1 - fg) + c01 * fg
    c1 = c10 * (1 - fg) + c11 * fg
    return c0 * (1 - fr) + c1 * fr


def build_table(c, size: int = LUT_SIZE):
    """技术段 + 四步创作调色，合成一张 (size³, 3) 表，索引 r*n²+g*n+b。"""
    n = max(2, int(size))
    g = np.linspace(0.0, 1.0, n)
    r = np.repeat(g, n * n)
    gg = np.tile(np.repeat(g, n), n)
    b = np.tile(g, n * n)
    out = np.stack([r, gg, b], axis=1)

    s = _tech(c)
    if tech_need(s):
        out = _apply_tech(out, s)

    for k in SPECS:
        m = _model(c, k)
        if not TOOLS[k].need(m):
            continue
        table = np.asarray(TOOLS[k].build_table(m, n))
        out = np.clip(_sample(table, out, n), 0.0, 1.0)
    return out


def render(c, root=None, size: int = LUT_SIZE, force: bool = False):
    """写 runtime/cache/lut/grade_<hash>.cube；返回路径，失败/中性返回 None。"""
    if not need(c):
        return None
    from .curves import _root_dir

    base = _root_dir(root)
    out = base / f"grade_{key_of(c, size)}.cube"
    if out.exists() and not force and out.stat().st_size > 1024:
        return str(out)
    try:
        table = build_table(c, size)
    except Exception:
        return None
    n = max(2, int(size))
    lines = ['TITLE "PigHoush Cut grade"', f"LUT_3D_SIZE {n}"]
    for bi in range(n):
        for gi in range(n):
            base_i = gi * n + bi
            for ri in range(n):
                rr, ggg, bb = table[ri * n * n + base_i]
                lines.append(f"{float(rr):.6f} {float(ggg):.6f} {float(bb):.6f}")
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".tmp.cube")
    try:
        tmp.write_text("\n".join(lines) + "\n", encoding="ascii")
        tmp.replace(out)
    except OSError:
        return None
    return str(out)


def filter_arg(path: str) -> str:
    return hsl7tool.filter_arg(path)


def clear_cache(root=None) -> int:
    from .curves import _root_dir

    d = _root_dir(root)
    if not d.exists():
        return 0
    n = 0
    for f in d.glob("grade_*.cube"):
        try:
            f.unlink()
            n += 1
        except OSError:
            pass
    return n
