"""钢笔（多边形）蒙版：把点集渲成一张灰度 PNG，交给 ffmpeg 当 alpha 用。

为什么不用 geq 表达式：任意多边形的"点到边的最小距离"要逐边展开，
20 个点就会拼出几千字符的表达式，每帧重算，1080p 下会明显掉速。
改成一次渲染灰度图 + `gblur` 同口径的 cv2 高斯羽化，合成时只做 alphamerge。

坐标口径：点的 x/y 是**片段画面归一化坐标**（0–1 覆盖 scale 之后的画面框，
可超出表示画到框外），与 cu、ck 的 x/y/w/h 同一坐标系。
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

CACHE_DIRNAME = "mask"


def _root_dir(root) -> Path:
    base = Path(root) if root else Path.cwd()
    return base / "runtime" / "cache" / CACHE_DIRNAME


def key_of(m: dict, w: int, h: int) -> str:
    """同一份点集 + 手柄 + 尺寸 + 羽化 → 同一张 PNG（羽化按像素算，所以尺寸也算进键）"""
    pts = [[round(float(p[0]), 5), round(float(p[1]), 5)]
           for p in (m.get("pts") or []) if len(p) >= 2]
    tans = [None if t is None else [round(float(t[0]), 5), round(float(t[1]), 5)]
            for t in (m.get("tan") or [])]
    raw = json.dumps({"p": pts, "t": tans if len(tans) == len(pts) else [],
                      "f": round(float(m.get("feather", 0.05) or 0.0), 4),
                      "s": 1 if m.get("smooth") else 0,
                      "w": int(w), "h": int(h)}, sort_keys=True)
    return hashlib.md5(raw.encode("utf-8")).hexdigest()[:20]


def auto_tangents(pts: list) -> list:
    """Catmull-Rom 等效的逐点出向手柄（闭合）。返回 [[tx, ty], ...]。

    v0.7.74：手柄向量 = (P_{i+1} − P_{i−1}) / 6，正是原来 c1 相对 P_i 的偏移。
    所以「自动」和「手调」共用同一份数据，缺省时用它，用户拖柄后直接覆写。
    """
    n = len(pts)
    if n < 3:
        return [[0.0, 0.0] for _ in pts]
    out = []
    for i in range(n):
        pm = pts[(i - 1) % n]
        pn = pts[(i + 1) % n]
        out.append([(pn[0] - pm[0]) / 6.0, (pn[1] - pm[1]) / 6.0])
    return out


def _clean_tans(m: dict, pts: list) -> list:
    """取分量对齐的 tan；长度不符的整份丢弃。

    逐点可为 None（= 该点仍走自动切线），所以「只调了其中几个点」和
    「全调成尖角（[0,0]）」都能如实表达。
    """
    n = len(pts)
    out = [None] * n
    raw = m.get("tan")
    if isinstance(raw, list) and len(raw) == n:
        for i, v in enumerate(raw):
            if v is None:
                continue
            try:
                out[i] = [float(v[0]), float(v[1])]
            except (TypeError, ValueError, IndexError):
                out[i] = None
    return out


def bezier_controls(pts: list, tans: list | None = None) -> list:
    """Catmull-Rom / 自定义切线 → 三次贝塞尔控制点（闭合）。返回 [(p0, c1, c2, p1), ...]。

    每段 i→i+1：c1 = P_i + tan_i，c2 = P_{i+1} − tan_{i+1}（手柄对称，入向 = −出向）。
    tan 缺省或某点为 None 时按相邻点切线 1/6 自动算，与 v0.7.68 的 Catmull-Rom 完全一致。
    """
    n = len(pts)
    if n < 3:
        return []
    auto = auto_tangents(pts)
    if not isinstance(tans, list) or len(tans) != n:
        tans = auto
    else:
        tans = [auto[i] if tans[i] is None else tans[i] for i in range(n)]
    out = []
    for i in range(n):
        p0 = pts[i]
        p1 = pts[(i + 1) % n]
        t0 = tans[i]
        t1 = tans[(i + 1) % n]
        c1 = (p0[0] + float(t0[0]), p0[1] + float(t0[1]))
        c2 = (p1[0] - float(t1[0]), p1[1] - float(t1[1]))
        out.append((p0, c1, c2, p1))
    return out


def feather_px(m: dict, w: int, h: int) -> float:
    """羽化半径（像素）：0.1 ≈ 画面短边的 5%，和矩形蒙版 `feather*min(rw,rh)*2` 同量级"""
    f = max(0.0, min(0.5, float(m.get("feather", 0.05) or 0.0)))
    return f * min(w, h) * 0.5


def render(m: dict, w: int, h: int, root=None, force: bool = False) -> str | None:
    """渲染（或复用）灰度蒙版，成功返回 PNG 绝对路径；点数 < 3 返回 None。"""
    pts = [[float(p[0]), float(p[1])] for p in (m.get("pts") or []) if len(p) >= 2]
    if len(pts) < 3:
        return None
    w, h = max(2, int(w)), max(2, int(h))
    out = _root_dir(root) / f"poly_{key_of(m, w, h)}.png"
    if out.exists() and not force and out.stat().st_size > 64:
        return str(out)
    try:
        from PySide6.QtCore import QPointF, Qt
        from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath
    except Exception:
        return None
    img = QImage(w, h, QImage.Format_RGB32)
    img.fill(QColor(0, 0, 0))
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing, True)
    path = QPainterPath()
    path.moveTo(pts[0][0] * w, pts[0][1] * h)
    if m.get("smooth") and len(pts) >= 3:
        for p0, c1, c2, p1 in bezier_controls(pts, _clean_tans(m, pts)):
            path.cubicTo(c1[0] * w, c1[1] * h, c2[0] * w, c2[1] * h, p1[0] * w, p1[1] * h)
    else:
        for x, y in pts[1:]:
            path.lineTo(x * w, y * h)
    path.closeSubpath()
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(255, 255, 255))
    p.drawPath(path)
    p.end()
    try:
        import cv2
        import numpy as np
        # QImage 是 BGRA，取第一个通道刚好是灰度（黑白图三通道相同）
        buf = img.constBits().tobytes()
        arr = np.frombuffer(buf, dtype=np.uint8).reshape(h, w, 4)[:, :, 0].copy()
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
    for f in d.glob("poly_*.png"):
        try:
            f.unlink()
            n += 1
        except Exception:
            pass
    return n
