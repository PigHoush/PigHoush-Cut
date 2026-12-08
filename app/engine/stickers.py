"""贴纸 / 基础图形（v0.7.42，剪映「贴纸 → 基础」同口径）。

做法：Qt 在本地画一张 512×512 透明 PNG，缓存进 `runtime/cache/stickers/`，
工程里存的是「参数 + 缓存路径」——缓存丢了能按参数重画，不依赖外部素材包。

贴纸在时间轴上就是一条普通片段（`Clip.sticker` 非空，src 指向缓存 PNG）：
位置 / 缩放 / 旋转 / 不透明度 / 关键帧 / 混合模式全部复用现有变换管线，
引擎侧只需要多认一种「静态图输入」。
"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path

# 形状键 → 中文名（顺序即面板里的排列顺序）
SHAPES: dict[str, str] = {
    "rect": "矩形",
    "round": "圆角矩形",
    "circle": "圆形",
    "triangle": "三角形",
    "arrow": "箭头",
    "star": "五角星",
    "heart": "心形",
    "check": "对勾",
    "cross": "叉号",
    "num": "编号圆",
    "bubble": "对话气泡",
    "bar": "高亮条",
    "underline": "下划线",
}

# 剪映里最常用的几组配色
PALETTE = {
    "黄": "#FFD84D",
    "红": "#FF5A5A",
    "蓝": "#4E9BE8",
    "绿": "#3ED598",
    "白": "#FFFFFF",
    "黑": "#1A1A1A",
    "粉": "#FF8FC7",
    "橙": "#FF9F43",
}

STICKER_DEFAULT = {
    "shape": "arrow",
    "fill": "#FFD84D",
    "stroke": "#111111",
    "stroke_w": 10,        # 描边宽度（以 512 画布为基准）
    "num": "1",            # 编号圆里的字
    "text": "",            # 高亮条/下划线里可选的字
    "size": 512,           # 输出边长
}


def _norm(v: dict | None) -> dict:
    out = dict(STICKER_DEFAULT)
    for k, val in (v or {}).items():
        if k in out:
            out[k] = val
    if out["shape"] not in SHAPES:
        out["shape"] = "arrow"
    for key in ("fill", "stroke"):
        s = str(out.get(key) or "")
        if not (len(s) == 7 and s.startswith("#")):
            out[key] = STICKER_DEFAULT[key]
    try:
        out["stroke_w"] = max(0, min(40, int(out.get("stroke_w") or 0)))
        out["size"] = max(128, min(1024, int(out.get("size") or 512)))
    except (TypeError, ValueError):
        out["stroke_w"], out["size"] = 10, 512
    return out


def cache_dir(root: Path) -> Path:
    d = Path(root) / "runtime" / "cache" / "stickers"
    d.mkdir(parents=True, exist_ok=True)
    return d


def key_of(spec: dict | None) -> str:
    s = _norm(spec)
    raw = "|".join(str(s[k]) for k in
                   ("shape", "fill", "stroke", "stroke_w", "num", "text", "size"))
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def _qcolor(hexv: str):
    from PySide6.QtGui import QColor
    c = QColor(hexv)
    return c if c.isValid() else QColor("#FFD84D")


def _draw(shape: str, p, s: float, fill, stroke, pen_w: float, num: str, text: str):
    """在 512×512 坐标系里画形状（p = QPainter，s = 边长）。"""
    from PySide6.QtCore import QPointF, QRectF, Qt
    from PySide6.QtGui import QBrush, QColor, QPainterPath, QPen

    pad = max(2.0, s * 0.04 + pen_w / 2)
    box = QRectF(pad, pad, s - pad * 2, s - pad * 2)
    pen = QPen(stroke, pen_w)
    pen.setJoinStyle(Qt.RoundJoin)
    pen.setCapStyle(Qt.RoundCap)
    p.setPen(pen)
    p.setBrush(QBrush(fill))

    if shape == "rect":
        p.drawRect(box)
    elif shape == "round":
        p.drawRoundedRect(box, s * 0.16, s * 0.16)
    elif shape == "circle":
        p.drawEllipse(box)
    elif shape == "triangle":
        path = QPainterPath()
        path.moveTo(s / 2, pad * 1.2)
        path.lineTo(s - pad * 1.2, s - pad * 1.6)
        path.lineTo(pad * 1.2, s - pad * 1.6)
        path.closeSubpath()
        p.drawPath(path)
    elif shape == "arrow":
        # 水平向右的箭头：尾部矩形 + 头三角，一次 path 连成整体（描边不出内部线）
        w, h = box.width(), box.height()
        cy = box.center().y()
        stem = h * 0.30
        head = w * 0.42
        path = QPainterPath()
        path.moveTo(box.left(), cy - stem / 2)
        path.lineTo(box.right() - head, cy - stem / 2)
        path.lineTo(box.right() - head, cy - h * 0.44)
        path.lineTo(box.right(), cy)
        path.lineTo(box.right() - head, cy + h * 0.44)
        path.lineTo(box.right() - head, cy + stem / 2)
        path.lineTo(box.left(), cy + stem / 2)
        path.closeSubpath()
        p.drawPath(path)
    elif shape == "star":
        import math
        path = QPainterPath()
        cx, cy = box.center().x(), box.center().y()
        R, r = box.width() / 2, box.width() / 5
        for i in range(10):
            ang = -math.pi / 2 + i * math.pi / 5
            rad = R if i % 2 == 0 else r
            pt = QPointF(cx + rad * math.cos(ang), cy + rad * math.sin(ang))
            path.moveTo(pt) if i == 0 else path.lineTo(pt)
        path.closeSubpath()
        p.drawPath(path)
    elif shape == "heart":
        path = QPainterPath()
        w = box.width()
        top = box.top() + w * 0.30
        path.moveTo(box.center().x(), box.bottom() - w * 0.05)
        path.cubicTo(box.left() - w * 0.05, box.top() + w * 0.45,
                     box.left() + w * 0.16, top - w * 0.14,
                     box.center().x(), box.top() + w * 0.30)
        path.cubicTo(box.right() - w * 0.16, top - w * 0.14,
                     box.right() + w * 0.05, box.top() + w * 0.45,
                     box.center().x(), box.bottom() - w * 0.05)
        path.closeSubpath()
        p.drawPath(path)
    elif shape in ("check", "cross", "underline"):
        p.setBrush(Qt.NoBrush)
        pen2 = QPen(fill, max(6.0, s * 0.09))
        pen2.setCapStyle(Qt.RoundCap)
        pen2.setJoinStyle(Qt.RoundJoin)
        p.setPen(pen2)
        path = QPainterPath()
        if shape == "check":
            path.moveTo(s * 0.20, s * 0.52)
            path.lineTo(s * 0.42, s * 0.74)
            path.lineTo(s * 0.82, s * 0.26)
        elif shape == "cross":
            path.moveTo(s * 0.26, s * 0.26)
            path.lineTo(s * 0.74, s * 0.74)
            path.moveTo(s * 0.74, s * 0.26)
            path.lineTo(s * 0.26, s * 0.74)
        else:
            path.moveTo(s * 0.12, s * 0.72)
            path.lineTo(s * 0.88, s * 0.72)
        p.drawPath(path)
    elif shape == "num":
        p.drawEllipse(box)
        p.setPen(QPen(stroke))
        f = p.font()
        f.setPixelSize(int(s * 0.52))
        f.setBold(True)
        p.setFont(f)
        p.drawText(box, Qt.AlignCenter, str(num or "1"))     # AlignCenter
    elif shape == "bubble":
        path = QPainterPath()
        r = s * 0.10
        body = QRectF(box.left(), box.top(), box.width(), box.height() * 0.74)
        path.addRoundedRect(body, r, r)
        tail = QPainterPath()
        tail.moveTo(body.left() + body.width() * 0.24, body.bottom() - 1)
        tail.lineTo(body.left() + body.width() * 0.16, box.bottom() - 1)
        tail.lineTo(body.left() + body.width() * 0.42, body.bottom() - 1)
        tail.closeSubpath()
        p.drawPath(path.united(tail))
        if text:
            p.setPen(QPen(stroke))
            f = p.font()
            f.setPixelSize(int(s * 0.16))
            f.setBold(True)
            p.setFont(f)
            p.drawText(body, Qt.AlignCenter, text)
    elif shape == "bar":
        p.setPen(QPen(Qt.NoPen))
        body = QRectF(box.left(), box.top() + box.height() * 0.30,
                      box.width(), box.height() * 0.40)
        col = QColor(fill)
        col.setAlpha(int(255 * 0.72))          # 高亮条默认半透明，像马克笔
        p.setBrush(QBrush(col))
        p.drawRoundedRect(body, s * 0.03, s * 0.03)
        if text:
            p.setPen(QPen(stroke))
            f = p.font()
            f.setPixelSize(int(s * 0.24))
            f.setBold(True)
            p.setFont(f)
            p.drawText(body, Qt.AlignCenter, text)


def render(spec: dict | None, root: Path) -> Path:
    """按参数生成（或复用）一张透明 PNG，返回路径。

    v0.7.43：`kind == "wordart"` 的花字交给 `wordart.render`（画布随文字宽度变），
    其余仍按贴纸形状画 512×512。
    """
    if str((spec or {}).get("kind") or "") == "wordart":
        from .wordart import render as _wa_render
        return _wa_render(spec, root)

    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QColor, QImage, QPainter

    s = _norm(spec)
    d = cache_dir(root)
    out = d / f"{s['shape']}_{key_of(s)}.png"
    if out.exists() and out.stat().st_size > 512:
        return out

    size = int(s["size"])
    img = QImage(size, size, QImage.Format_ARGB32_Premultiplied)
    img.fill(QColor(0, 0, 0, 0))
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.setRenderHint(QPainter.TextAntialiasing, True)
    try:
        _draw(str(s["shape"]), p, float(size), _qcolor(str(s["fill"])),
              _qcolor(str(s["stroke"])), float(s["stroke_w"]) * size / 512.0,
              str(s["num"]), str(s["text"]))
    finally:
        p.end()

    tmp = out.with_suffix(".tmp.png")
    img.save(str(tmp), "PNG")
    os.replace(tmp, out)
    return out


def ensure(clip, root: Path) -> str:
    """给一个贴纸片段补上 src（缓存被清掉时按参数重画）。"""
    spec = getattr(clip, "sticker", None)
    if not spec:
        return getattr(clip, "src", "") or ""
    p = Path(str(getattr(clip, "src", "") or ""))
    if p.exists() and p.stat().st_size > 512:
        return str(p)
    try:
        return str(render(spec, root))
    except Exception:                       # noqa: BLE001
        return getattr(clip, "src", "") or ""
