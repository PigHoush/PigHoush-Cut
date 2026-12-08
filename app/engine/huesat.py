"""色相饱和度曲线（剪映「HSL → 色相饱和度曲线」，等同 Pr / 达芬奇的 Hue vs Sat 一族）。

三条曲线，横轴都是**输入色相**（0..1 对应 0..360°，红 → 黄 → 绿 → 青 → 蓝 → 品 → 红），
纵轴 0.5 是中性（不动），往上加、往下减：

- `sat`：某个色相上的饱和度倍率。y=0.5 → ×1（不变），y=1 → ×2，y=0 → ×0（抽成灰）；
- `hue`：某个色相往哪边偏。y=0.5 → 不动，y=1 → +60°、y=0 → −60°；
- `lum`：某个色相上的明度倍率。y=0.5 → ×1，y=1 → ×1.6，y=0 → ×0.4。

为什么用 3D LUT：ffmpeg 没有「按色相取曲线」的滤镜。逐像素 geq 在 1080p 上是几十毫秒
起跳，导出必掉速；烘成 33³ .cube 后合成只是一次四面体插值（与 hsl7 / wheels / curves 同路）。

色相环是闭环：曲线左端（0°=红）与右端（360°=红）必须等价，否则红色附近会出现
一条硬缝。`norm()` 里把两端点强制取平均，用户拖哪一头都会同步另一头。
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from . import hsl7

KEYS = ("sat", "hue", "lum")
NAMES = {"sat": "饱和度", "hue": "色相", "lum": "亮度"}
CACHE_DIRNAME = "lut"
LUT_SIZE = 33
SAMPLES = 256
ALGO = "h1"
HUE_SPAN = 60.0      # 色相曲线满偏对应的角度
LUM_SPAN = 0.6       # 亮度曲线 ×(1 ± 0.6)
NEUTRAL = 0.5


def _clamp01(v, default: float = NEUTRAL) -> float:
    try:
        return max(0.0, min(1.0, float(v)))
    except (TypeError, ValueError):
        return default


def _clean_pts(raw) -> list[list[float]] | None:
    """点集规整：钳 0..1、按 x 升序、同 x 合并；两端点缺失时补中性端点。"""
    if not isinstance(raw, (list, tuple)):
        return None
    pts = []
    for p in raw:
        if not isinstance(p, (list, tuple)) or len(p) < 2:
            continue
        pts.append([_clamp01(p[0]), _clamp01(p[1])])
    if len(pts) < 2:
        return None
    pts.sort(key=lambda q: q[0])
    out = []
    for x, y in pts:
        if out and abs(x - out[-1][0]) < 1e-4:
            out[-1] = [x, y]
        else:
            out.append([x, y])
    if len(out) < 2:
        return None
    if out[0][0] > 1e-6:
        out.insert(0, [0.0, NEUTRAL])
    if out[-1][0] < 1 - 1e-6:
        out.append([1.0, NEUTRAL])
    # 色相环首尾必须相等：取两端平均（拖任一端都把另一端带平）
    if abs(out[0][1] - out[-1][1]) > 1e-6:
        m = (out[0][1] + out[-1][1]) / 2.0
        out[0][1] = out[-1][1] = m
    return out


def _bent(pts) -> bool:
    return any(abs(y - NEUTRAL) > 0.004 for _x, y in pts)


def norm(m: dict | None) -> dict:
    """规整成 {sat|hue|lum: [[x, y], ...]}，只留真正偏离中性的曲线。"""
    out = {}
    for k in KEYS:
        pts = _clean_pts((m or {}).get(k))
        if not pts or not _bent(pts):
            continue
        out[k] = [[round(x, 4), round(y, 4)] for x, y in pts]
    return out


def need(m: dict | None) -> bool:
    return bool(norm(m))


def is_identity(pts) -> bool:
    q = _clean_pts(pts)
    return True if not q else not _bent(q)


def key_of(m: dict | None, size: int = LUT_SIZE) -> str:
    raw = json.dumps({"p": norm(m), "n": int(size), "v": ALGO}, sort_keys=True)
    return hashlib.md5(raw.encode("utf-8")).hexdigest()[:20]


def _root_dir(root) -> Path:
    base = Path(root) if root else Path.cwd()
    return base / "runtime" / "cache" / CACHE_DIRNAME


def _curve_lut(pts, samples: int = SAMPLES):
    """控制点 → samples 点查找表。这里用**线性插值**而不是曲线的单调三次：
    色相轴上的「色带」本身是平滑的，用户拖点是要「这一段色相整体抬/压」，
    样条在孤立点附近会鼓包，压饱和度时容易把邻色也带走。"""
    import numpy as np

    q = _clean_pts(pts)
    if not q:
        return None
    xs = np.array([p[0] for p in q], dtype=np.float64)
    ys = np.array([p[1] for p in q], dtype=np.float64)
    grid = np.linspace(0.0, 1.0, samples)
    return np.clip(np.interp(grid, xs, ys), 0.0, 1.0)


def build_table(m: dict | None, size: int = LUT_SIZE):
    """返回 (size³, 3) 表，索引 r*n²+g*n+b（写 .cube 时按 b→g→r 取）。"""
    import numpy as np

    p = norm(m)
    n = max(2, int(size))
    g = np.linspace(0.0, 1.0, n)
    r = np.repeat(g, n * n)
    gg = np.tile(np.repeat(g, n), n)
    b = np.tile(g, n * n)
    if not p:
        return np.stack([r, gg, b], axis=1)

    # —— RGB → HSL（与 hsl7 同口径，避免两套色相定义差一两度对不上 HSL 页）——
    mx = np.maximum(np.maximum(r, gg), b)
    mn = np.minimum(np.minimum(r, gg), b)
    d = mx - mn
    lum = (mx + mn) / 2.0
    den_s = 1.0 - np.abs(2.0 * lum - 1.0)
    sat = np.where(den_s > 1e-6, d / np.maximum(den_s, 1e-6), 0.0)
    with np.errstate(divide="ignore", invalid="ignore"):
        rc = np.where(d > 1e-6, (mx - r) / np.maximum(d, 1e-6), 0.0)
        gc = np.where(d > 1e-6, (mx - gg) / np.maximum(d, 1e-6), 0.0)
        bc = np.where(d > 1e-6, (mx - b) / np.maximum(d, 1e-6), 0.0)
    h = np.where(mx == r, bc - gc, np.where(mx == gg, 2.0 + rc - bc, 4.0 + gc - rc))
    h = np.mod(h * 60.0, 360.0)
    h = np.where(d > 1e-6, h, 0.0)

    u = np.clip(h / 360.0, 0.0, 1.0)
    idx = np.clip((u * (SAMPLES - 1)).round().astype(int), 0, SAMPLES - 1)
    sw = np.clip(sat / 0.12, 0.0, 1.0)      # 灰色不参与（否则把灰面染上色 / 抽成怪色）

    luts = {k: _curve_lut(p.get(k)) for k in KEYS}

    s2, h2, l2 = sat.copy(), h.copy(), lum.copy()
    if luts.get("sat") is not None:
        s2 = np.clip(sat * (1.0 + (luts["sat"][idx] - NEUTRAL) * 2.0 * sw), 0.0, 1.0)
    if luts.get("hue") is not None:
        h2 = h + (luts["hue"][idx] - NEUTRAL) * 2.0 * HUE_SPAN * sw
    if luts.get("lum") is not None:
        l2 = np.clip(lum * (1.0 + (luts["lum"][idx] - NEUTRAL) * 2.0 * LUM_SPAN * sw),
                     0.0, 1.0)

    h2 = np.where(s2 > 1e-6, h2, 0.0)
    rr, gg2, bb = hsl7._hsl_to_rgb(h2, s2, l2)
    return np.stack([np.clip(rr, 0.0, 1.0), np.clip(gg2, 0.0, 1.0),
                     np.clip(bb, 0.0, 1.0)], axis=1)


def render(m: dict | None, root=None, size: int = LUT_SIZE,
           force: bool = False) -> str | None:
    p = norm(m)
    if not p:
        return None
    out = _root_dir(root) / f"huesat_{key_of(p, size)}.cube"
    if out.exists() and not force and out.stat().st_size > 1024:
        return str(out)
    try:
        table = build_table(p, size)
    except Exception:
        return None
    n = max(2, int(size))
    lines = ['TITLE "PigHoush Cut huesat"', f"LUT_3D_SIZE {n}"]
    for bi in range(n):
        for gi in range(n):
            base_i = gi * n + bi
            for ri in range(n):
                rr, gg, bb = table[ri * n * n + base_i]
                lines.append(f"{float(rr):.6f} {float(gg):.6f} {float(bb):.6f}")
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".tmp.cube")
    try:
        tmp.write_text("\n".join(lines) + "\n", encoding="ascii")
        tmp.replace(out)
    except OSError:
        return None
    return str(out)


def filter_arg(path: str) -> str:
    return hsl7.filter_arg(path)


def clear_cache(root=None) -> int:
    d = _root_dir(root)
    if not d.exists():
        return 0
    n = 0
    for f in d.glob("huesat_*.cube"):
        try:
            f.unlink()
            n += 1
        except Exception:
            pass
    return n
