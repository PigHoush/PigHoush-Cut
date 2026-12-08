"""v0.7.57 示波器统计：直方图 / 波形 / 矢量图。

纯 numpy，输入一帧 RGB uint8（H×W×3），输出可直接绘制的归一化数组。
和剪映一样统计的是**预览画面**（已含调色 / 蒙版 / 字幕），所以主窗用
`build_cmd(still=True)` 渲一帧再喂进来，而不是拿素材原帧。

三个图的口径：
- 直方图：R / G / B 三通道各 256 bin，外加 Rec.709 亮度；四条共用同一
  峰值归一，这样通道间的高低关系是真的。
- 波形：横轴是画面列，纵轴是亮度（暗在下、亮在上），R / G / B 三色叠加；
  计数取 0.45 次幂提亮，否则稀疏的高光点几乎看不见。
- 矢量图：Rec.709 的 Cb / Cr 平面，2D 计数取 log 压缩（矢量图本来就是
  看饱和度的聚簇，线性归一后暗部一片黑）。
"""
from __future__ import annotations

import numpy as np

BINS = 256
LUMA_W = (0.2126, 0.7152, 0.0722)      # Rec.709


def to_rgb(arr) -> np.ndarray:
    """任意图像数组 → H×W×3 uint8（灰度补通道，BGRA 丢 alpha，钳到 0..255）。"""
    a = np.asarray(arr)
    if a.ndim == 2:
        a = np.repeat(a[:, :, None], 3, axis=2)
    if a.ndim != 3:
        raise ValueError("示波器需要 H×W 或 H×W×3 的图像")
    if a.shape[2] == 1:
        a = np.repeat(a, 3, axis=2)
    elif a.shape[2] >= 4:
        a = a[:, :, :3]
    if a.dtype != np.uint8:
        a = np.clip(a, 0, 255).astype(np.uint8)
    return a


def luma(rgb) -> np.ndarray:
    """Rec.709 亮度，float32，0..255。"""
    rgb = to_rgb(rgb)
    r = rgb[:, :, 0].astype(np.float32)
    g = rgb[:, :, 1].astype(np.float32)
    b = rgb[:, :, 2].astype(np.float32)
    return LUMA_W[0] * r + LUMA_W[1] * g + LUMA_W[2] * b


def _resample(h: np.ndarray, bins: int) -> np.ndarray:
    """256 bin → 任意 bin：按区间取均值，宽度>1 时不会丢峰。"""
    if bins == h.size:
        return h.astype(np.float32)
    idx = np.linspace(0, h.size, bins + 1)
    out = np.zeros(bins, np.float32)
    for i in range(bins):
        a, b = int(idx[i]), max(int(idx[i]) + 1, int(idx[i + 1]))
        out[i] = float(h[a:b].mean())
    return out


def _norm_clip(acc: np.ndarray, top: float | None = None, pct: float = 99.5) -> np.ndarray:
    """计数 → 0..1：按分位裁顶。

    黑边 / 纯色块那种上万的 bin 会是一根孤立尖峰，用 max 归一其余全变直线；
    用 99.5 分位当满刻度，尖峰裁到 1，正常区域才看得见层次。
    """
    if top is None:
        nz = acc[acc > 0]
        top = float(np.percentile(nz, pct)) if nz.size else 1.0
    top = top or 1.0
    return np.clip(acc / top, 0.0, 1.0)


def _smooth(arr: np.ndarray, k: int = 7) -> np.ndarray:
    """滑动平均压锯齿；两端 reflect 补，避免纯色尖峰在 0/255 被自己复制成 4 倍"""
    a = np.asarray(arr, np.float32)
    if k <= 1 or a.size < k:
        return a
    pad = k // 2
    ap = np.pad(a, (pad, k - 1 - pad), mode="reflect")
    return np.convolve(ap, np.ones(k, np.float32) / k, mode="valid")[: a.size]


def histogram(rgb, bins: int = BINS) -> dict:
    """{"r","g","b","l"} → 各 bins 长度、0..1 浮点（四者共用满刻度）。"""
    rgb = to_rgb(rgb)
    out = {}
    for i, k in enumerate(("r", "g", "b")):
        h = np.bincount(rgb[:, :, i].ravel(), minlength=256).astype(np.float32)
        out[k] = _resample(h, bins)
    lum = np.clip(luma(rgb), 0.0, 255.0).astype(np.uint8)
    hl = np.bincount(lum.ravel(), minlength=256).astype(np.float32)
    out["l"] = _resample(hl, bins)
    # 先平滑再定满刻度：倒过来的话平滑会把峰值压到 1 以下，四通道就不再共用同一条刻度
    sm = {k: _smooth(v) for k, v in out.items()}
    nz = np.concatenate([v[v > 0] for v in sm.values()])
    top = float(np.percentile(nz, 99.5)) if nz.size else 1.0
    # 纵轴开方：带黑边 / 大片暗部的片子左端是一根万级尖峰，纯线性下中间调会被压成一条线
    return {k: np.sqrt(_norm_clip(v, top)) for k, v in sm.items()}


def hue_hist(rgb, bins: int = BINS, sat_min: float = 0.12) -> np.ndarray:
    """v0.7.60 色相分布：横轴 = 色相环 0..360°（映射到 bins），纵轴 = 像素占比 0..1。

    给「色相饱和度曲线」卡当底图用 —— 那条曲线的横轴就是色相，所以这里也必须
    统计色相，不能拿亮度直方图凑。低饱和像素（灰 / 白墙 / 黑布）不参与，
    否则整幅的灰会把每个 bin 都填高，看不出哪个颜色真的多。
    """
    rgb = to_rgb(rgb).astype(np.float32) / 255.0
    mx = rgb.max(axis=2)
    mn = rgb.min(axis=2)
    d = mx - mn
    lum = (mx + mn) / 2.0
    den_s = 1.0 - np.abs(2.0 * lum - 1.0)
    sat = np.where(den_s > 1e-6, d / np.maximum(den_s, 1e-6), 0.0)
    r, g, b = rgb[:, :, 0], rgb[:, :, 1], rgb[:, :, 2]
    with np.errstate(divide="ignore", invalid="ignore"):
        h = np.where(mx == r, ((g - b) / np.maximum(d, 1e-6)),
                     np.where(mx == g, 2.0 + (b - r) / np.maximum(d, 1e-6),
                              4.0 + (r - g) / np.maximum(d, 1e-6)))
    h = np.mod(h * 60.0, 360.0)
    keep = (d > 1e-6) & (sat > sat_min)
    idx = np.clip((h[keep] / 360.0 * bins).astype(np.int32), 0, bins - 1)
    acc = np.bincount(idx, minlength=bins).astype(np.float32)
    if not acc.any():
        return acc
    # 色相是闭环：卷积前先环形补边，否则红色那一段（0° 与 360°）会被衰减成两个凹口
    pad = 3
    ring = np.concatenate([acc[-pad:], acc, acc[:pad]])
    sm = np.convolve(ring, np.ones(7, np.float32) / 7.0, mode="valid")[:bins]
    return np.sqrt(_norm_clip(sm))


def waveform(rgb, cols: int = 240, rows: int = 120) -> dict:
    """{"r","g","b","y"} → (rows, cols)，0..1；行 0 是亮（顶），行末是暗。

    y 是 Rec.709 亮度波形（剪映「波形」用的就是这条）；r/g/b 留给 Parade。
    """
    rgb = to_rgb(rgb)
    h, w = rgb.shape[:2]
    if h < 1 or w < 1:
        raise ValueError("空帧")
    xs = np.clip((np.arange(cols) + 0.5) * w / cols, 0, w - 1).astype(np.int32)
    sub = rgb[:, xs, :]
    planes = {k: sub[:, :, i] for i, k in enumerate(("r", "g", "b"))}
    planes["y"] = luma(sub)
    out = {}
    for k, plane in planes.items():
        row = np.rint((255.0 - plane.astype(np.float32)) * (rows - 1) / 255.0)
        row = np.clip(row, 0, rows - 1).astype(np.int32)
        acc = np.zeros((rows, cols), np.float32)
        for c in range(cols):
            acc[:, c] = np.bincount(row[:, c], minlength=rows)[:rows]
        out[k] = acc
    nz = np.concatenate([v.ravel()[v.ravel() > 0] for v in out.values()])
    top = float(np.percentile(nz, 99.0)) if nz.size else 1.0
    return {k: _norm_clip(v, top) for k, v in out.items()}


def vectorscope(rgb, size: int = 128, gain: float = 1.6) -> np.ndarray:
    """(size, size) 的 Cb/Cr 密度，0..1。中心是灰。

    - 纯饱和色在 Cb/Cr 上正好顶到 ±127.5，直接线性映射会贴边像素化，
      所以乘 0.92 留一圈边；gain 默认 1.6 把低饱和画面那团很小的点簇摊开。
    - 有计数的格子给 18% 亮度下限，否则偏色淡的画面只剩中间一个点。
    """
    rgb = to_rgb(rgb)
    a = rgb.reshape(-1, 3).astype(np.float32) - 128.0
    cb = -0.114572 * a[:, 0] - 0.385428 * a[:, 1] + 0.500000 * a[:, 2]
    cr = 0.500000 * a[:, 0] - 0.454153 * a[:, 1] - 0.045847 * a[:, 2]
    k = gain * 0.5 * 0.92 / 128.0
    x = np.clip((cb * k + 0.5) * (size - 1), 0, size - 1)
    y = np.clip((0.5 - cr * k) * (size - 1), 0, size - 1)
    idx = y.astype(np.int32) * size + x.astype(np.int32)
    acc = np.bincount(idx, minlength=size * size).astype(np.float32).reshape(size, size)
    v = np.power(_norm_clip(acc, pct=99.5), 0.7)
    return np.where(acc > 0, 0.18 + 0.82 * v, 0.0).astype(np.float32)


def stats(rgb, cols: int = 240, rows: int = 120, vsize: int = 120) -> dict:
    """一次算齐三张图 + 两句读数（平均亮度 / 钳位比例）。"""
    rgb = to_rgb(rgb)
    lum = luma(rgb)
    lo = float((lum < 2.0).mean())
    hi = float((lum > 253.0).mean())
    h, w = rgb.shape[:2]
    return {
        "hist": histogram(rgb),
        "hue": hue_hist(rgb),
        "wave": waveform(rgb, cols=cols, rows=rows),
        "vec": vectorscope(rgb, size=vsize),
        "vec_size": int(vsize),
        "mean": float(lum.mean()) / 255.0,
        "lo": lo,
        "hi": hi,
        "pixels": int(rgb.shape[0] * rgb.shape[1]),
        "w": int(w),
        "h": int(h),
    }


def region_stats(rgb, box) -> dict:
    """v0.7.66 示波器选区统计：只算框内像素。

    box = (x0, y0, x1, y1)，相对整帧的归一坐标（0..1，不要求有序）。
    返回亮度均值 / 极值 / 5%·95% 分位、RGB 均值、饱和度均值与高饱和占比、
    黑场白场钳位比例 —— 都是 0..1 浮点，给示波器底部一行读数用。
    """
    rgb = to_rgb(rgb)
    h, w = rgb.shape[:2]
    if h < 1 or w < 1:
        raise ValueError("空帧")
    x0, x1 = sorted((float(box[0]), float(box[2])))
    y0, y1 = sorted((float(box[1]), float(box[3])))
    ix0 = int(np.clip(np.floor(x0 * w), 0, w - 1))
    ix1 = int(np.clip(np.ceil(x1 * w), ix0 + 1, w))
    iy0 = int(np.clip(np.floor(y0 * h), 0, h - 1))
    iy1 = int(np.clip(np.ceil(y1 * h), iy0 + 1, h))
    sub = rgb[iy0:iy1, ix0:ix1]
    lum = luma(sub).ravel()
    f = sub.reshape(-1, 3).astype(np.float32) / 255.0
    mx = f.max(axis=1)
    mn = f.min(axis=1)
    sat = np.where(mx > 1e-6, (mx - mn) / np.maximum(mx, 1e-6), 0.0)
    p5, p95 = np.percentile(lum, (5.0, 95.0))
    return {
        "x0": ix0 / float(w), "y0": iy0 / float(h),
        "x1": ix1 / float(w), "y1": iy1 / float(h),
        "w": int(ix1 - ix0), "h": int(iy1 - iy0),
        "pixels": int(lum.size),
        "luma_mean": float(lum.mean()) / 255.0,
        "luma_min": float(lum.min()) / 255.0,
        "luma_max": float(lum.max()) / 255.0,
        "luma_p5": float(p5) / 255.0,
        "luma_p95": float(p95) / 255.0,
        "r": float(f[:, 0].mean()),
        "g": float(f[:, 1].mean()),
        "b": float(f[:, 2].mean()),
        "sat_mean": float(sat.mean()),
        "sat_hi": float((sat > 0.6).mean()),
        "clip_lo": float((lum < 2.0).mean()),
        "clip_hi": float((lum > 253.0).mean()),
    }


def read_png(path) -> np.ndarray:
    """读一帧到 RGB uint8（cv2 是 BGR，这里换好再交给上游）。"""
    import cv2
    img = cv2.imread(str(path), cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError(f"读不了图：{path}")
    return cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
