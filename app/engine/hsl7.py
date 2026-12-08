"""七色通道 HSL：把「红/橙/黄/绿/青/蓝/紫」各自的色相 / 饱和度 / 亮度偏移
烘成一张 3D LUT（.cube），合成时一次 `lut3d` 应用。

为什么不用 geq / 逐段滤镜：
- ffmpeg 没有按色相分通道的调色滤镜（`colorbalance` 分阴影/中间调/高光，
  `selectivecolor` 分 CMYK，都不是色相分段）；
- 用 geq 在 RGB→HSV→RGB 上逐像素算，1080p 每帧几十毫秒起步，导出会明显掉速；
- 3D LUT 把映射一次性烘好，合成时只是一次四面体插值查表，速度快、且与
  剪映「HSL 分通道」的观感一致。

参数口径（与剪映面板同）：7 个通道各 `[色相, 饱和度, 亮度]`，范围 -100..100。
- 色相：±100 → ±30°
- 饱和度：-100 → 0（中灰）、+100 → ×2
- 亮度：±100 → HSL 明度 L 的 ±50%（乘性；纯色 L=0.5 也能提亮 / 压暗）

权重：像素色相到通道中心的角度差 `d`，按 `0.5·(1+cos(π·d/60°))` 衰减，
超过 60° 权重为 0；再乘 `min(1, 饱和度/0.15)`，避免灰色区域被随机染色。
多个通道落在同一像素时按权重和归一化。
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

# 通道键 → (中文名, 色相中心°)
CHANNELS = (
    ("red", "红", 0.0),
    ("orange", "橙", 30.0),
    ("yellow", "黄", 60.0),
    ("green", "绿", 120.0),
    ("cyan", "青", 180.0),
    ("blue", "蓝", 240.0),
    ("purple", "紫", 285.0),
)
KEYS = tuple(k for k, _n, _h in CHANNELS)
NAMES = {k: n for k, n, _h in CHANNELS}
CACHE_DIRNAME = "lut"
LUT_SIZE = 33
RADIUS = 60.0       # 权重半径（度）
HUE_SPAN = 30.0     # ±100 对应的最大色相偏移
LIGHT_SPAN = 0.5    # ±100 对应的亮度乘性幅度


def _num(v) -> float:
    try:
        return max(-100.0, min(100.0, float(v)))
    except (TypeError, ValueError):
        return 0.0


def norm(m: dict | None) -> dict:
    """把外部传入的 dict 规整成 {key: [h, s, l]}，只留非零通道。"""
    out = {}
    for k, _n, _c in CHANNELS:
        v = (m or {}).get(k)
        if not isinstance(v, (list, tuple)) or len(v) < 3:
            continue
        t = [_num(v[0]), _num(v[1]), _num(v[2])]
        if max(abs(t[0]), abs(t[1]), abs(t[2])) > 0.5:
            out[k] = t
    return out


def need(m: dict | None) -> bool:
    return bool(norm(m))


def key_of(m: dict | None, size: int = LUT_SIZE) -> str:
    raw = json.dumps({"p": norm(m), "n": int(size)}, sort_keys=True)
    return hashlib.md5(raw.encode("utf-8")).hexdigest()[:20]


def _root_dir(root) -> Path:
    base = Path(root) if root else Path.cwd()
    return base / "runtime" / "cache" / CACHE_DIRNAME


def _hsl_to_rgb(h: "np.ndarray", s: "np.ndarray", l: "np.ndarray"):
    import numpy as np
    c = (1.0 - np.abs(2.0 * l - 1.0)) * s
    hp = np.mod(h, 360.0) / 60.0
    x = c * (1.0 - np.abs(np.mod(hp, 2.0) - 1.0))
    i = np.floor(hp).astype(np.int32) % 6
    z = np.zeros_like(c)
    r = np.select([i == 0, i == 1, i == 2, i == 3, i == 4, i == 5],
                  [c, x, z, z, x, c])
    g = np.select([i == 0, i == 1, i == 2, i == 3, i == 4, i == 5],
                  [x, c, c, x, z, z])
    b = np.select([i == 0, i == 1, i == 2, i == 3, i == 4, i == 5],
                  [z, z, x, c, c, x])
    m = l - c / 2.0
    return r + m, g + m, b + m


def build_table(m: dict | None, size: int = LUT_SIZE):
    """返回 (size³, 3) 的 RGB 表，顺序为 r 外层、b 内层（.cube 约定）。"""
    import numpy as np

    p = norm(m)
    n = max(2, int(size))
    g = np.linspace(0.0, 1.0, n)
    r = np.repeat(g, n * n)
    gg = np.tile(np.repeat(g, n), n)
    b = np.tile(g, n * n)
    mx = np.maximum(np.maximum(r, gg), b)
    mn = np.minimum(np.minimum(r, gg), b)
    d = mx - mn
    lum = (mx + mn) / 2.0          # HSL 的 L
    den_s = 1.0 - np.abs(2.0 * lum - 1.0)
    sat = np.where(den_s > 1e-6, d / np.maximum(den_s, 1e-6), 0.0)
    # 色相
    with np.errstate(divide="ignore", invalid="ignore"):
        rc = np.where(d > 1e-6, (mx - r) / np.maximum(d, 1e-6), 0.0)
        gc = np.where(d > 1e-6, (mx - gg) / np.maximum(d, 1e-6), 0.0)
        bc = np.where(d > 1e-6, (mx - b) / np.maximum(d, 1e-6), 0.0)
    h = np.where(mx == r, bc - gc, np.where(mx == gg, 2.0 + rc - bc, 4.0 + gc - rc))
    h = np.mod(h * 60.0, 360.0)
    h = np.where(d > 1e-6, h, 0.0)

    if not p:
        return np.stack([r, gg, b], axis=1)

    sw = np.clip(sat / 0.15, 0.0, 1.0)    # 灰面不参与分通道调整
    dh = np.zeros_like(lum)
    ds = np.zeros_like(lum)
    dl = np.zeros_like(lum)
    wt = np.zeros_like(lum)
    for k, _name, center in CHANNELS:
        if k not in p:
            continue
        hh, ss, ll = p[k]
        diff = np.abs(np.mod(h - center + 180.0, 360.0) - 180.0)
        w = np.where(diff < RADIUS, 0.5 * (1.0 + np.cos(np.pi * diff / RADIUS)), 0.0) * sw
        dh += w * hh
        ds += w * ss
        dl += w * ll
        wt += w
    den = np.maximum(1.0, wt)
    h2 = h + (dh / den) * (HUE_SPAN / 100.0)
    s2 = np.clip(sat * (1.0 + (ds / den) / 100.0), 0.0, 1.0)
    # 亮度作用在 HSL 的 L 上：纯色（L=0.5）也能提亮成浅色 / 压成深色
    l2 = np.clip(lum * (1.0 + (dl / den) / 100.0 * LIGHT_SPAN), 0.0, 1.0)
    h2 = np.where(s2 > 1e-6, h2, 0.0)
    rr, gg2, bb = _hsl_to_rgb(h2, s2, l2)
    return np.stack([rr, gg2, bb], axis=1)


def render(m: dict | None, root=None, size: int = LUT_SIZE,
           force: bool = False) -> str | None:
    """生成（或复用）.cube，返回绝对路径；无有效参数返回 None。"""
    p = norm(m)
    if not p:
        return None
    out = _root_dir(root) / f"hsl7_{key_of(p, size)}.cube"
    if out.exists() and not force and out.stat().st_size > 1024:
        return str(out)
    try:
        import numpy as np
        table = build_table(p, size)
    except Exception:
        return None
    n = max(2, int(size))
    lines = ['TITLE "PigHoush Cut hsl7"', f"LUT_3D_SIZE {n}"]
    # .cube 的行序是「红变最快、蓝变最慢」：第 k 行 = (r=k%n, g=(k//n)%n, b=k//(n*n))。
    # build_table 的数组索引是 r*n²+g*n+b（红最慢），这里必须按 b→g→r 三重循环取，
    # 否则红蓝通道整体互换（实测把纯蓝渲染成了橙红）。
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
    """ffmpeg filter 里的路径写法：正斜杠 + 冒号转义 + 单引号。

    不这么写的话 `D:/x/y.cube` 会被 filter 解析器按 `:` 切成两个选项，
    报 "No option name near ..."（实测）。
    """
    s = str(path).replace("\\", "/").replace(":", r"\:")
    return f"file='{s}'"


def clear_cache(root=None) -> int:
    d = _root_dir(root)
    if not d.exists():
        return 0
    n = 0
    for f in d.glob("hsl7_*.cube"):
        try:
            f.unlink()
            n += 1
        except Exception:
            pass
    return n
