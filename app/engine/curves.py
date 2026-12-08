"""四点曲线（曲线页）：RGB 主曲线 + R / G / B 三条单通道曲线，烘成 3D LUT 一次查表。

剪映「调节 → 曲线」的口径就是这套：
- RGB 主曲线管整体影调（提亮 / 压暗 / S 形加对比 / 抬黑位 / 压高光）；
- R / G / B 三条分别管单个通道，用来做偏色、分离色调；
- 顺序是主曲线先、单通道后（主曲线定调，单通道再拧颜色）。

参数口径：`{"rgb": [[x, y], ...], "r": [...], "g": [...], "b": [...]}`
- 每条曲线是一串控制点，x, y ∈ [0, 1]，x 升序；缺省通道 = 恒等直线。
- 点少于 2 个、或两端端点缺失时按端点补 (0, 0) / (1, 1)。
- 插值用单调三次 Hermite（Fritsch–Carlson）：点之间平滑，但不会像普通样条那样
  在点外冲过头（过冲会让黑位变成负值、亮部提前夹死）。

做法：`build_table()` 把四条曲线各采样成 256 点查找表，再对 33³ 的 RGB 网格逐点套用；
`render()` 写 `runtime/cache/lut/curves_<hash>.cube`，合成时挂 `lut3d=interp=tetrahedral`。
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from . import hsl7

KEYS = ("rgb", "r", "g", "b")
NAMES = {"rgb": "RGB", "r": "红", "g": "绿", "b": "蓝"}
CACHE_DIRNAME = "lut"
LUT_SIZE = 33
SAMPLES = 256
ALGO = "c1"


def _clamp01(v, default: float = 0.0) -> float:
    try:
        return max(0.0, min(1.0, float(v)))
    except (TypeError, ValueError):
        return default


def _clean_pts(raw) -> list[list[float]] | None:
    """点集规整：钳 0..1、按 x 升序去重、x 太近的合并；少于 2 点视为无效。"""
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
            out[-1] = [x, y]        # 同一 x 以最后一个为准（拖动时不会堆点）
        else:
            out.append([x, y])
    return out if len(out) >= 2 else None


def norm(m: dict | None) -> dict:
    """规整成 {通道: [[x, y], ...]}，只留真正偏离恒等直线的通道。"""
    out = {}
    for k in KEYS:
        pts = _clean_pts((m or {}).get(k))
        if not pts:
            continue
        bent = any(abs(y - x) > 0.004 for x, y in pts)
        if bent:
            out[k] = [[round(x, 4), round(y, 4)] for x, y in pts]
    return out


def need(m: dict | None) -> bool:
    return bool(norm(m))


def is_identity(pts) -> bool:
    q = _clean_pts(pts)
    if not q:
        return True
    return not any(abs(y - x) > 0.004 for x, y in q)


def key_of(m: dict | None, size: int = LUT_SIZE) -> str:
    raw = json.dumps({"p": norm(m), "n": int(size), "v": ALGO},
                     sort_keys=True)
    return hashlib.md5(raw.encode("utf-8")).hexdigest()[:20]


def _root_dir(root) -> Path:
    base = Path(root) if root else Path.cwd()
    return base / "runtime" / "cache" / CACHE_DIRNAME


def _monotone(pts, samples: int = SAMPLES):
    """单调三次 Hermite（Fritsch–Carlson），返回 samples 点的 y 查找表。"""
    import numpy as np

    xs = np.array([p[0] for p in pts], dtype=np.float64)
    ys = np.array([p[1] for p in pts], dtype=np.float64)
    n = len(xs)
    if n == 2:
        # 两点就是直线，不必插值
        grid = np.linspace(0.0, 1.0, samples)
        return np.interp(grid, xs, ys)

    h = np.diff(xs)
    delta = np.diff(ys) / np.maximum(h, 1e-9)
    m = np.zeros(n)
    m[0], m[-1] = delta[0], delta[-1]
    for i in range(1, n - 1):
        if delta[i - 1] * delta[i] <= 0:
            m[i] = 0.0
        else:
            w1 = 2.0 * h[i] + h[i - 1]
            w2 = h[i] + 2.0 * h[i - 1]
            m[i] = (w1 + w2) / (w1 / delta[i - 1] + w2 / delta[i])
    # 限幅：保证每段单调、不冲过头
    for i in range(n - 1):
        if abs(delta[i]) < 1e-12:
            m[i] = m[i + 1] = 0.0
            continue
        a, b = m[i] / delta[i], m[i + 1] / delta[i]
        s = a * a + b * b
        if s > 9.0:
            t = 3.0 / s ** 0.5
            m[i], m[i + 1] = t * a * delta[i], t * b * delta[i]

    grid = np.linspace(0.0, 1.0, samples)
    idx = np.clip(np.searchsorted(xs, grid) - 1, 0, n - 2)
    t = np.clip((grid - xs[idx]) / np.maximum(h[idx], 1e-9), 0.0, 1.0)
    t2, t3 = t * t, t * t * t
    h00 = 2 * t3 - 3 * t2 + 1
    h10 = t3 - 2 * t2 + t
    h01 = -2 * t3 + 3 * t2
    h11 = t3 - t2
    y = (h00 * ys[idx] + h10 * h[idx] * m[idx]
         + h01 * ys[idx + 1] + h11 * h[idx] * m[idx + 1])
    return np.clip(y, 0.0, 1.0)


def _lut_of(pts, samples: int = SAMPLES):
    """控制点 → samples 点查找表；无效点集返回 None（= 不动作）。"""
    q = _clean_pts(pts)
    if not q:
        return None
    if not any(abs(y - x) > 0.004 for x, y in q):
        return None
    return _monotone(q, samples)


def build_table(m: dict | None, size: int = LUT_SIZE):
    """返回 (size³, 3) 表，索引 r*n²+g*n+b（写 .cube 时按 b→g→r 取）。"""
    import numpy as np

    p = norm(m)
    n = max(2, int(size))
    g = np.linspace(0.0, 1.0, n)
    r = np.repeat(g, n * n)
    gg = np.tile(np.repeat(g, n), n)
    b = np.tile(g, n * n)
    rgb = np.stack([r, gg, b], axis=1)
    if not p:
        return rgb

    idx = np.clip((rgb * (SAMPLES - 1)).round().astype(int), 0, SAMPLES - 1)
    out = rgb.copy()
    main = _lut_of(p.get("rgb"))
    if main is not None:
        out = main[idx]     # 主曲线对三个通道各查一次表
    for ch, key in enumerate(("r", "g", "b")):
        lut = _lut_of(p.get(key))
        if lut is not None:
            out[:, ch] = lut[np.clip(
                (out[:, ch] * (SAMPLES - 1)).round().astype(int), 0, SAMPLES - 1)]
    return np.clip(out, 0.0, 1.0)


def render(m: dict | None, root=None, size: int = LUT_SIZE,
           force: bool = False) -> str | None:
    p = norm(m)
    if not p:
        return None
    out = _root_dir(root) / f"curves_{key_of(p, size)}.cube"
    if out.exists() and not force and out.stat().st_size > 1024:
        return str(out)
    try:
        table = build_table(p, size)
    except Exception:
        return None
    n = max(2, int(size))
    lines = ['TITLE "PigHoush Cut curves"', f"LUT_3D_SIZE {n}"]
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
    for f in d.glob("curves_*.cube"):
        try:
            f.unlink()
            n += 1
        except Exception:
            pass
    return n
