"""文字蒙版：把一段文字的字形渲成灰度 PNG，交给 ffmpeg 当 alpha 用。

和钢笔蒙版（`polymask`）走同一条合成通道（`alphamerge`），区别只在蒙版图的来源：
这里用 QPainter 把文字居中画满画幅，字号按 `text_scale * 画幅高` 起步，
超宽就按包围盒等比缩到画幅 94% 以内，保证长句也不会被裁掉。

mask 字段：
    text        字符串（可用 ``\\n`` 换行）
    text_scale  0.10–1.20，默认 0.60，相对画幅高度
    font        字体族名（空 = 应用默认字体）
    bold        是否加粗
    feather     羽化（与其它蒙版同一口径）
    mask_x      字形中心 X（0–1，默认 0.5 = 居中；v0.7.63）
    mask_y      字形中心 Y（0–1，默认 0.5 = 居中；v0.7.63）
    rot         字形绕中心旋转角度（度，-180–180，默认 0；v0.7.77）
    skew        水平斜切角度（度，-45–45，默认 0；v0.7.77）
    warp_arc    弧形弯曲（-100–100，正数中间上拱，默认 0；v0.7.90）
    warp_wave   波浪幅度（0–100，默认 0；v0.7.90）
    warp_len    波浪个数（1–10，默认 2；v0.7.90）
    warp_persp  梯形透视（-100–100，正数顶边收窄，默认 0；v0.7.90）

坐标口径：中心默认在**片段画幅**正中，``x`` / ``y``（与矩形蒙版同一套键名，0.5 = 居中，
0.25 = 往左/往上挪四分之一画幅）。字形跟着片段缩放，不会跑到画面外。
v0.7.77：``rot`` / ``skew`` / ``text_scale`` 都可随时间插值（关键帧在合成前求值，
每段渲一张图，走和钢笔形状关键帧同一条 concat 动画蒙版通道）。
v0.7.90：字形栅格化之后再做**逐点位移**（弧化 / 波浪 / 梯形透视），
位移场是整幅的连续函数，字形每一列像素各自挪位，不是整体仿射 ——
所以"上拱"能做出弯月形字排，波浪能做出飘带，梯形能做出透视纵深。
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

CACHE_DIRNAME = "mask"
# 缺省字体跟字幕一致，避免默认落到宋体、和成片字幕字形打架
DEFAULT_FONT = "Microsoft YaHei"


def _root_dir(root) -> Path:
    base = Path(root) if root else Path.cwd()
    return base / "runtime" / "cache" / CACHE_DIRNAME


def _text_of(m: dict) -> str:
    return str(m.get("text") or "").strip()


def _shift(m: dict, w: int, h: int) -> tuple[int, int]:
    """字形中心的像素偏移（0.5 = 居中，0.25 = 往左/往上挪四分之一画幅）

    键名与其它蒙版同一套：mask 字典里的 ``x`` / ``y``（0–1 归一化）。
    """
    def _v(key: str) -> float:
        try:
            v = float(m.get(key, 0.5))
        except (TypeError, ValueError):
            return 0.5
        return max(0.0, min(1.0, v))
    return int(round((_v("x") - 0.5) * w)), int(round((_v("y") - 0.5) * h))


def _xform(m: dict) -> tuple[float, float]:
    """(旋转角度, 斜切角度)，已夹到合法区间；非数字退 0"""
    def _f(key: str, lo: float, hi: float) -> float:
        try:
            v = float(m.get(key, 0.0) or 0.0)
        except (TypeError, ValueError):
            return 0.0
        return max(lo, min(hi, v))
    return _f("rot", -180.0, 180.0), _f("skew", -45.0, 45.0)


def _warp_of(m: dict) -> tuple[float, float, float, float]:
    """(弧化, 波浪幅度, 波浪个数, 透视)，全部夹到合法区间；非数字退默认"""
    def _f(key: str, lo: float, hi: float, dflt: float) -> float:
        try:
            v = float(m.get(key, dflt) or 0.0)
        except (TypeError, ValueError):
            return dflt
        return max(lo, min(hi, v))
    return (_f("warp_arc", -100.0, 100.0, 0.0),
            _f("warp_wave", 0.0, 100.0, 0.0),
            _f("warp_len", 1.0, 10.0, 2.0),
            _f("warp_persp", -100.0, 100.0, 0.0))


def warp_maps(w: int, h: int, arc: float, wave: float, wave_len: float,
              persp: float, cx: float | None = None,
              cy: float | None = None):
    """v0.7.90：字形逐点位移的映射图（输出坐标 → 源坐标）。

    三件事顺序固定，都写成"输出点取源的哪一点"，所以可以叠加：
    * 弧化：``sy = y + A*(1-u²)``，A = arc/100*h*0.28 —— 中间那列取源更下方，
      等于把字排中间抬起来（正数上拱）。
    * 波浪：``sy += Aw*sin(2π*len*u)``，Aw = wave/100*h*0.06。
    * 透视：``sy = cy + (y-cy)/s(u)``，s(u) = 1 + p*u，p = persp/100*0.5 ——
      正数时右端 s 更大、纵向被压，读作"右端远去"，横排一行字也能看出纵深
      （早先做成按 y 收窄顶边，单行横排基本看不见差别，已改成横向）。
    """
    import numpy as np

    xs, ys = np.meshgrid(np.arange(w, dtype=np.float32),
                         np.arange(h, dtype=np.float32))
    sx = xs.copy()
    sy = ys.copy()
    mx = w * 0.5 if cx is None else float(cx)
    my = h * 0.5 if cy is None else float(cy)
    u = (xs - mx) / max(1.0, w * 0.5)          # -1..1（按半幅宽归一）
    np.clip(u, -1.0, 1.0, out=u)               # 字形中心偏得很远时别反弯
    if abs(arc) > 0.01:
        amp = arc / 100.0 * h * 0.28
        sy = sy + amp * (1.0 - u * u)
    if wave > 0.05:
        import math
        ampw = wave / 100.0 * h * 0.06
        sy = sy + ampw * np.sin(2.0 * math.pi * wave_len * u)
    if abs(persp) > 0.01:
        s = 1.0 + persp / 100.0 * 0.5 * u
        s = np.where(np.abs(s) < 0.05, 0.05, s)
        sy = my + (ys - my) / s
    np.clip(sx, 0.0, w - 1, out=sx)
    np.clip(sy, 0.0, h - 1, out=sy)
    return sx, sy


def key_of(m: dict, w: int, h: int) -> str:
    dx, dy = _shift(m, w, h)
    rot, skew = _xform(m)
    arc, wave, wlen, persp = _warp_of(m)
    raw = json.dumps({"t": _text_of(m),
                      "s": round(float(m.get("text_scale", 0.6) or 0.6), 3),
                      "ff": str(m.get("font") or DEFAULT_FONT),
                      "b": bool(m.get("bold", False)),
                      "f": round(float(m.get("feather", 0.05) or 0.0), 4),
                      "r": round(rot, 2), "k": round(skew, 2),
                      "wa": round(arc, 2), "ww": round(wave, 2),
                      "wl": round(wlen, 2), "wp": round(persp, 2),
                      "dx": dx, "dy": dy,
                      "w": int(w), "h": int(h)}, sort_keys=True,
                     ensure_ascii=False)
    return hashlib.md5(raw.encode("utf-8")).hexdigest()[:20]


def feather_px(m: dict, w: int, h: int) -> float:
    f = max(0.0, min(0.5, float(m.get("feather", 0.05) or 0.0)))
    return f * min(w, h) * 0.5


def _fit_font(text: str, family: str, bold: bool, px: int, max_w: int):
    """字号从 px 起步，按包围盒宽等比缩到 max_w 以内（最多缩到 8px）"""
    from PySide6.QtGui import QFont, QFontMetrics

    size = max(8, int(px))
    while size > 8:
        f = QFont(family) if family else QFont()
        f.setPixelSize(size)
        f.setBold(bool(bold))
        fm = QFontMetrics(f)
        widest = max(fm.horizontalAdvance(ln) for ln in (text.split("\n") or [""]))
        if widest <= max_w:
            return f
        size = int(size * 0.94)
    f = QFont(family) if family else QFont()
    f.setPixelSize(max(8, size))
    f.setBold(bool(bold))
    return f


def render(m: dict, w: int, h: int, root=None, force: bool = False) -> str | None:
    """渲染（或复用）文字蒙版，成功返回 PNG 绝对路径；文字为空返回 None。"""
    text = _text_of(m)
    if not text:
        return None
    w, h = max(2, int(w)), max(2, int(h))
    out = _root_dir(root) / f"text_{key_of(m, w, h)}.png"
    if out.exists() and not force and out.stat().st_size > 64:
        return str(out)
    try:
        from PySide6.QtCore import QRect, Qt
        from PySide6.QtGui import QColor, QImage, QPainter
    except Exception:
        return None
    scale = max(0.10, min(1.20, float(m.get("text_scale", 0.6) or 0.6)))
    family = str(m.get("font") or DEFAULT_FONT)
    bold = bool(m.get("bold", False))
    img = QImage(w, h, QImage.Format_RGB32)
    img.fill(QColor(0, 0, 0))
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.setRenderHint(QPainter.TextAntialiasing, True)
    p.setPen(QColor(255, 255, 255))
    font = _fit_font(text, family, bold, int(h * scale), int(w * 0.94))
    p.setFont(font)
    dx, dy = _shift(m, w, h)          # v0.7.63：mask_x / mask_y 挪字形中心
    rot, skew = _xform(m)             # v0.7.77：绕字形中心旋转 / 水平斜切
    if abs(rot) > 0.01 or abs(skew) > 0.01:
        import math
        cx = w / 2.0 + dx
        cy = h / 2.0 + dy
        p.translate(cx, cy)
        p.rotate(rot)
        if abs(skew) > 0.01:
            p.shear(math.tan(math.radians(skew)), 0.0)
        p.translate(-cx, -cy)
    p.drawText(QRect(dx, dy, w, h),
               Qt.AlignCenter | Qt.TextWordWrap if "\n" not in text else Qt.AlignCenter,
               text)
    p.end()
    try:
        import cv2
        import numpy as np
        buf = img.constBits().tobytes()
        arr = np.frombuffer(buf, dtype=np.uint8).reshape(h, w, 4)[:, :, 0].copy()
        # v0.7.90：字形栅格化之后做逐点位移（弧化 / 波浪 / 透视），再做羽化
        warc, wwave, wlen, wpersp = _warp_of(m)
        if abs(warc) > 0.01 or wwave > 0.05 or abs(wpersp) > 0.01:
            sxm, sym = warp_maps(w, h, warc, wwave, wlen, wpersp,
                                 w / 2.0 + dx, h / 2.0 + dy)
            arr = cv2.remap(arr, sxm, sym, cv2.INTER_LINEAR,
                            borderMode=cv2.BORDER_CONSTANT, borderValue=0)
        sig = feather_px(m, w, h)
        if sig >= 0.6:
            arr = cv2.GaussianBlur(arr, (0, 0), float(sig))
        img = QImage(arr.data, w, h, w, QImage.Format_Grayscale8).copy()
    except Exception:
        pass
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".tmp.png")
    if not img.save(str(tmp), "PNG"):
        return None
    tmp.replace(out)
    return str(out)


def clear_cache(root=None) -> int:
    d = _root_dir(root)
    if not d.exists():
        return 0
    n = 0
    for f in d.glob("text_*.png"):
        try:
            f.unlink()
            n += 1
        except Exception:
            pass
    return n
