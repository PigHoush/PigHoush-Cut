"""调色组合 LUT（v0.8.4）：曲线 / 色轮 / 七色 HSL / 色相饱和度 四张 33³ 烘成一张 65³。

原来的合成链是四条 lut3d 串联，中间夹 format=rgb24：

    lut3d(curves) → format → lut3d(wheels) → format → lut3d(hsl7) → format → lut3d(huesat)

那就是一条调色要过 4 次 8bit 量化 + 4 次四面体插值，暗部平滑渐变上会出台阶和色块
（所以之前还得在链尾接 gradfun 去遮丑）。

这四步全是逐像素的点运算（没有空间邻居参与），所以可以用 float 在 CPU 上把四张表
先合成一张，合成时只查一次表 —— 顺序、参数语义、观感都不变，只是少了 3 次往返。

顺序与原链完全一致：
    curves（曲线定影调）→ wheels（按亮度分区染色）
    → hsl7（按色相分区精修）→ huesat（色相饱和度收尾）

v0.8.4 只做「合并」，不换语义。技术段（色温 / tint / 亮度 / 对比 / 饱和）仍在
compositor._grade_steps 里按老样子走 ffmpeg 滤镜，Stage B 再改线性空间。
"""
from __future__ import annotations

import json
from pathlib import Path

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
LUT_SIZE = 65          # 33³ 每轴只有 32 段（≈5bit），合并后升到 64 段，插值误差小一个数量级
ALGO = "g2"            # 合成口径一改就换它，否则旧 .cube 会被当缓存复用


def _model(c, key: str):
    return getattr(c, key, None)


def _normed(c) -> dict:
    return {k: TOOLS[k].norm(_model(c, k)) for k in SPECS}


def need(c) -> bool:
    """四步里有没有任何一步不是中性。全中性就不烘表、不挂 lut3d。"""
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
        {"p": _normed(c), "n": int(size), "v": ALGO},
        sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:20]


def _sample(table, rgb, n: int):
    """三线性查表：模拟 lut3d 的插值，避免「就近取格」在段与段之间引入台阶。

    表索引 r*n²+g*n+b（与四个模块的 build_table 一致）。
    """
    import numpy as np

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
    """把四步合成一张 (size³, 3) 表，索引 r*n²+g*n+b（与各模块一致）。

    每一步都在上一步的输出上求值（float，不落地到 8bit），只在步与步之间钳 0..1，
    模拟 lut3d 的输出范围；这已经比原链少了三次 8bit 量化。
    """
    import numpy as np

    n = max(2, int(size))
    g = np.linspace(0.0, 1.0, n)
    r = np.repeat(g, n * n)
    gg = np.tile(np.repeat(g, n), n)
    b = np.tile(g, n * n)
    out = np.stack([r, gg, b], axis=1)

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
    if root is None:
        from .curves import _root_dir
        base = _root_dir(None)
    else:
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
