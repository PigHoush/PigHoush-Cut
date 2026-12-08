"""三路色轮（阴影 / 中间调 / 高光）：把每个色轮拖点的位置烘成一张 3D LUT（.cube），
合成时一次 `lut3d` 应用。

与 hsl7 的分工：
- hsl7 是「按色相分区」（红/橙/黄/…各调三项），管的是"这个颜色的那块区域"；
- 色轮是「按亮度分区」（阴影/中间调/高光各染色），管的是"画面的暗部/中部/亮部往哪个色偏"。
  剪映调色页的「色轮」就是后者；两者可叠：先色轮定影调，再 HSL 按色相精修。

参数口径：`{"shadows": [x, y, level], "mids": [...], "highs": [...]}`
- x, y ∈ [-1, 1] 且落在单位圆内；圆心 = 不染色。
  角度 = atan2(-y, x)（屏幕 y 向下，取反后 红 0° / 绿 120° / 蓝 240°），半径 = 染色强度 0..1。
- level ∈ [-100, 100] = 该区域亮度（乘性，±50%）。

做法：
- 权重按 HSL 亮度 L 分区：阴影 `1-L/0.5`、高光 `(L-0.5)/0.5`、中间调 `1-|L-0.5|/0.32`（只罩 0.18..0.82），都钳 0..1；
- 染色 = 加性 tint（红/绿/蓝三分量按 120° 相位），最大 ±0.22（TINT_SPAN），乘区域权重；
- 亮度 = `L * (1 + level/100 * 0.5)`；
- 染色后的 RGB 反推 HSL、只换 L，保持色相/饱和不被亮度改动带偏。
"""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path

from . import hsl7

KEYS = ("shadows", "mids", "highs")
NAMES = {"shadows": "阴影", "mids": "中间调", "highs": "高光"}
CACHE_DIRNAME = "lut"
LUT_SIZE = 33
TINT_SPAN = 0.22      # 拖到圆边时的最大加性偏移；0.15 在实拍片上观感太弱，0.22 接近剪映满圈力度
LEVEL_SPAN = 0.5      # ±100 对应的亮度乘性幅度
MID_WIDTH = 0.32      # 中间调三角窗半宽：L 只罩 0.18..0.82
ALGO = "w3"           # 权重/幅度一改就换它，否则旧的 .cube 会被当缓存直接复用


def _num(v) -> float:
    try:
        return max(-100.0, min(100.0, float(v)))
    except (TypeError, ValueError):
        return 0.0


def norm(m: dict | None) -> dict:
    """规整成 {key: [x, y, level]}，圆外钳回圆内，全零轮子丢弃。"""
    out = {}
    for k in KEYS:
        v = (m or {}).get(k)
        if not isinstance(v, (list, tuple)) or len(v) < 2:
            continue
        try:
            x = float(v[0])
            y = float(v[1])
        except (TypeError, ValueError):
            continue
        r = math.hypot(x, y)
        if r > 1.0:
            x, y = x / r, y / r
        lv = _num(v[2]) if len(v) >= 3 else 0.0
        if max(abs(x), abs(y)) > 0.01 or abs(lv) > 0.5:
            out[k] = [round(x, 4), round(y, 4), round(lv, 2)]
    return out


def need(m: dict | None) -> bool:
    return bool(norm(m))


def key_of(m: dict | None, size: int = LUT_SIZE) -> str:
    raw = json.dumps({"p": norm(m), "n": int(size), "v": ALGO,
                      "t": TINT_SPAN, "l": LEVEL_SPAN, "m": MID_WIDTH},
                     sort_keys=True)
    return hashlib.md5(raw.encode("utf-8")).hexdigest()[:20]


def _root_dir(root) -> Path:
    base = Path(root) if root else Path.cwd()
    return base / "runtime" / "cache" / CACHE_DIRNAME


def _rgb_to_hsl(rgb):
    import numpy as np
    mx = rgb.max(axis=1)
    mn = rgb.min(axis=1)
    d = mx - mn
    l = (mx + mn) / 2.0
    den = 1.0 - np.abs(2.0 * l - 1.0)
    s = np.where(den > 1e-6, d / np.maximum(den, 1e-6), 0.0)
    with np.errstate(divide="ignore", invalid="ignore"):
        rc = np.where(d > 1e-6, (mx - rgb[:, 0]) / np.maximum(d, 1e-6), 0.0)
        gc = np.where(d > 1e-6, (mx - rgb[:, 1]) / np.maximum(d, 1e-6), 0.0)
        bc = np.where(d > 1e-6, (mx - rgb[:, 2]) / np.maximum(d, 1e-6), 0.0)
    h = np.where(mx == rgb[:, 0], bc - gc,
                 np.where(mx == rgb[:, 1], 2.0 + rc - bc, 4.0 + gc - rc))
    h = np.mod(h * 60.0, 360.0)
    h = np.where(d > 1e-6, h, 0.0)
    return h, np.clip(s, 0.0, 1.0), l


def build_table(m: dict | None, size: int = LUT_SIZE):
    """返回 (size³, 3) 的 RGB 表，数组索引 r*n²+g*n+b（写 .cube 时按 b→g→r 取）。"""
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

    lum = (rgb.max(axis=1) + rgb.min(axis=1)) / 2.0
    w_map = {
        "shadows": np.clip(1.0 - lum / 0.5, 0.0, 1.0),
        "highs": np.clip((lum - 0.5) / 0.5, 0.0, 1.0),
        # 中间调只罩 L∈[0.18, 0.82]：三角窗若铺满 0..1，L=0.157 的暗块也能拿到
        # 0.69 权重（实测暗块 (38,38)→(43,27) 被带偏），剪映的中调不染这么暗的地方
        "mids": np.clip(1.0 - np.abs(lum - 0.5) / MID_WIDTH, 0.0, 1.0),
    }
    tint = np.zeros_like(rgb)
    dlevel = np.zeros_like(lum)
    for k in KEYS:
        if k not in p:
            continue
        x, y, lv = p[k]
        amp = min(1.0, math.hypot(x, y))
        theta = math.atan2(-y, x)
        if amp > 0.0:
            vec = np.array([math.cos(theta),
                            math.cos(theta - 2.0 * math.pi / 3.0),
                            math.cos(theta + 2.0 * math.pi / 3.0)])
            tint += np.outer(w_map[k] * amp * TINT_SPAN, vec)
        dlevel += w_map[k] * lv

    tinted = np.clip(rgb + tint, 0.0, 1.0)
    h2, s2, _l_now = _rgb_to_hsl(tinted)
    l2 = np.clip(lum * (1.0 + dlevel / 100.0 * LEVEL_SPAN), 0.0, 1.0)
    rr, gg2, bb2 = hsl7._hsl_to_rgb(h2, s2, l2)
    return np.stack([rr, gg2, bb2], axis=1)


def render(m: dict | None, root=None, size: int = LUT_SIZE,
           force: bool = False) -> str | None:
    p = norm(m)
    if not p:
        return None
    out = _root_dir(root) / f"wheels_{key_of(p, size)}.cube"
    if out.exists() and not force and out.stat().st_size > 1024:
        return str(out)
    try:
        table = build_table(p, size)
    except Exception:
        return None
    n = max(2, int(size))
    lines = ['TITLE "PigHoush Cut wheels"', f"LUT_3D_SIZE {n}"]
    # .cube 行序「红变最快」：第 k 行 = (r=k%n, g=(k//n)%n, b=k//(n*n))；
    # 表按 r*n²+g*n+b 存，这里按 b→g→r 取，否则红蓝整体互换（hsl7 踩过）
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
    for f in d.glob("wheels_*.cube"):
        try:
            f.unlink()
            n += 1
        except Exception:
            pass
    return n
