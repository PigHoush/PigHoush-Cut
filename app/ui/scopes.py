"""v0.7.57 示波器画布：直方图 / 波形 / 矢量图三合一。

数据来自 `app.engine.scopes`（纯统计），这里只负责画。两张基于像素的图
（波形、矢量）直接拼成 QImage 再贴，比用 QPainter 画上千个矩形快得多；
直方图画成带填充的折线，更好读峰。
"""
from __future__ import annotations

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QCursor, QFont, QImage, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QWidget

from .palette import P

BG = "#0F131A"
GRID = "#232A36"
EDGE = "#2A3342"
CH = {"r": "#FF5C6C", "g": "#4CD07D", "b": "#5B9CFF"}

MODES = (("hist", "直方图"), ("wave", "波形"), ("parade", "RGB"), ("vec", "矢量"))

# v0.7.63 亮度色标：0 / 64 / 128 / 191 / 255（≈ 0 / 25 / 50 / 75 / 100 IRE），
# 直方图画在横轴（输入亮度），波形 / Parade 画在纵轴（亮度），矢量图不标
SCALE_VALS = (0, 64, 128, 191, 255)


class ScopeView(QWidget):
    """一块 126px 高的示波器画布，`set_mode` 切图、`set_data` 喂统计结果。

    v0.7.66：可在图上拖矩形选区，`regionChanged` 抛归一坐标给主窗算框内统计，
    结果再经 `set_region` 回来画在框里。
    """

    regionChanged = Signal(object)      # (x0, y0, x1, y1) 归一 或 None

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("ScopeView")
        self.setMinimumHeight(126)
        self.setFixedHeight(126)
        self._mode = "hist"
        self._data: dict | None = None
        self._empty = "无画面"
        self._buf = None          # QImage 背后那块 numpy 缓冲，不能让它被回收
        self.show_scale = True    # 亮度色标（0/64/128/191/255）
        self._sel = None          # 归一选区 (x0, y0, x1, y1)
        self._drag = None         # 拖拽起点（控件坐标 QPointF）
        self._region = None       # 框内统计结果
        self.setCursor(Qt.CrossCursor)
        self.setMouseTracking(True)

    # ---------- 外部接口 ----------
    def set_mode(self, mode: str):
        self._mode = mode if mode in ("hist", "wave", "parade", "vec") else "hist"
        self.update()

    def mode(self) -> str:
        return self._mode

    def set_data(self, data: dict | None):
        self._data = data
        self.update()

    def set_empty(self, text: str = "无画面"):
        self._empty = text
        self._data = None
        self._sel = None
        self._region = None
        self.update()

    def set_scale(self, on: bool):
        self.show_scale = bool(on)
        self.update()

    # ---------- v0.7.66 选区 ----------
    def set_region(self, data: dict | None):
        """框内统计结果（None = 清读数，但框还在）"""
        self._region = data
        self.update()

    def clear_region(self):
        self._sel = None
        self._region = None
        self.update()

    def region(self):
        return self._sel

    def _plot_rect(self) -> QRectF:
        """示意图实际绘制的矩形：矢量图是正方形居中，其余铺满"""
        r = QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0)
        inner = r.adjusted(6, 6, -22, -16)
        if self._mode == "vec":
            side = min(inner.width(), inner.height())
            return QRectF(inner.center().x() - side / 2, inner.center().y() - side / 2,
                          side, side)
        return inner

    def _sel_rect(self) -> QRectF | None:
        if not self._sel:
            return None
        box = self._plot_rect()
        x0, y0, x1, y1 = self._sel
        return QRectF(box.left() + box.width() * x0,
                      box.top() + box.height() * y0,
                      max(1.0, box.width() * (x1 - x0)),
                      max(1.0, box.height() * (y1 - y0)))

    def _norm_at(self, pos) -> tuple[float, float]:
        box = self._plot_rect()
        nx = (pos.x() - box.left()) / max(1.0, box.width())
        ny = (pos.y() - box.top()) / max(1.0, box.height())
        return float(min(1.0, max(0.0, nx))), float(min(1.0, max(0.0, ny)))

    def mousePressEvent(self, ev):
        if ev.button() == Qt.LeftButton and self._data:
            self._drag = QPointF(ev.position())
            self.update()
        else:
            super().mousePressEvent(ev)

    def mouseMoveEvent(self, ev):
        if self._drag is not None:
            self.update()
        super().mouseMoveEvent(ev)

    def mouseReleaseEvent(self, ev):
        if ev.button() != Qt.LeftButton or self._drag is None:
            super().mouseReleaseEvent(ev)
            return
        st = self._drag
        self._drag = None
        dx = abs(ev.position().x() - st.x())
        dy = abs(ev.position().y() - st.y())
        if dx < 6 or dy < 6:        # 点一下就是「取消选区」
            self._sel = None
            self._region = None
            self.update()
            self.regionChanged.emit(None)
            return
        ax, ay = self._norm_at(st)
        bx, by = self._norm_at(ev.position())
        self._sel = (min(ax, bx), min(ay, by), max(ax, bx), max(ay, by))
        self._region = None
        self.update()
        self.regionChanged.emit(self._sel)

    # ---------- 绘制 ----------
    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        r = QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0)
        p.fillRect(r, QColor(BG))

        inner = r.adjusted(6, 6, -22, -16)     # 右侧留色标数字、底部留横轴数字
        pen = QPen(QColor(GRID), 1)
        p.setPen(pen)
        for i in range(1, 4):
            x = inner.left() + inner.width() * i / 4.0
            p.drawLine(int(x), int(inner.top()), int(x), int(inner.bottom()))
            y = inner.top() + inner.height() * i / 4.0
            p.drawLine(int(inner.left()), int(y), int(inner.right()), int(y))

        data = self._data
        if not data:
            p.setPen(QColor(P["ruler_text"]))
            f = QFont(self.font())
            f.setPointSize(9)
            p.setFont(f)
            p.drawText(inner, Qt.AlignCenter, self._empty)
        elif self._mode == "hist":
            self._paint_hist(p, inner, data)
        elif self._mode == "wave":
            self._paint_wave(p, inner, data)
        elif self._mode == "parade":
            self._paint_parade(p, inner, data)
        else:
            self._paint_vec(p, inner, data)

        if data and self.show_scale:
            if self._mode in ("hist", "vec"):
                self._paint_scale(p, inner, "x")
            else:
                self._paint_scale(p, inner, "y")

        if data:
            self._paint_region(p)

        p.setPen(QPen(QColor(EDGE), 1))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(r, 6, 6)
        p.end()

    # ---------- v0.7.66 选区绘制 ----------
    def _paint_region(self, p: QPainter):
        """拖拽中的橡皮筋 + 已落定选区（半透明填充、虚线框、框内读数）"""
        rect = None
        if self._drag is not None:
            a = self._norm_at(self._drag)
            b = self._norm_at(self.mapFromGlobal(QCursor.pos()))
            box = self._plot_rect()
            rect = QRectF(box.left() + box.width() * min(a[0], b[0]),
                          box.top() + box.height() * min(a[1], b[1]),
                          max(1.0, box.width() * abs(a[0] - b[0])),
                          max(1.0, box.height() * abs(a[1] - b[1])))
        elif self._sel:
            rect = self._sel_rect()
        if rect is None:
            return
        fill = QColor(255, 255, 255, 16)
        p.setBrush(fill)
        p.setPen(QPen(QColor(255, 214, 102, 220), 1, Qt.DashLine))
        p.drawRect(rect)
        # 四个角描实线，虚线框在深底上容易糊
        p.setPen(QPen(QColor(255, 214, 102), 1.6))
        k = 6.0
        for cx, cy in ((rect.left(), rect.top()), (rect.right(), rect.top()),
                       (rect.left(), rect.bottom()), (rect.right(), rect.bottom())):
            sx = 1.0 if cx < rect.center().x() else -1.0
            sy = 1.0 if cy < rect.center().y() else -1.0
            p.drawLine(QPointF(cx, cy), QPointF(cx + k * sx, cy))
            p.drawLine(QPointF(cx, cy), QPointF(cx, cy + k * sy))
        d = self._region
        if not d:
            return
        f = QFont(self.font())
        f.setPointSize(7)
        p.setFont(f)
        txt = QColor(255, 226, 150, 235)
        lab = f"L {d['luma_mean'] * 100:.0f}%  {d['luma_min'] * 100:.0f}–{d['luma_max'] * 100:.0f}%"
        p.setPen(txt)
        tx = rect.left() + 3
        ty = rect.top() + 3
        if rect.width() < 92:
            tx = min(tx, self.width() - 96)
        p.drawText(QRectF(tx, ty, 94, 12), Qt.AlignLeft | Qt.AlignVCenter, lab)
        if rect.height() > 26:
            lab2 = f"S {d['sat_mean'] * 100:.0f}%  {d['w']}×{d['h']}"
            p.drawText(QRectF(tx, ty + 12, 94, 12), Qt.AlignLeft | Qt.AlignVCenter, lab2)

    def _paint_hist(self, p: QPainter, box, data: dict):
        hist = data.get("hist") or {}
        l0 = hist.get("l")
        n = 0 if l0 is None else len(l0)
        if not n:
            return
        for k in ("r", "g", "b", "l"):
            arr = hist.get(k)
            if arr is None or len(arr) == 0:
                continue
            col = QColor(CH[k]) if k in CH else QColor(232, 238, 246)
            a = 255 if k == "l" else 190
            col.setAlpha(a)
            poly = QPolygonF()
            poly.append(QPointF(box.left(), box.bottom() - 1))
            for i, v in enumerate(arr):
                x = box.left() + box.width() * i / max(1, n - 1)
                y = box.bottom() - box.height() * float(v)
                poly.append(QPointF(x, y))
            poly.append(QPointF(box.right(), box.bottom() - 1))
            if k != "l":
                fill = QColor(col)
                fill.setAlpha(46)
                p.setBrush(fill)
                p.setPen(Qt.NoPen)
                p.drawPolygon(poly)
            p.setBrush(Qt.NoBrush)
            pen = QPen(col, 1.6 if k != "l" else 1.0)
            p.setPen(pen)
            p.drawPolyline(poly)

    def _paint_wave(self, p: QPainter, box, data: dict):
        """亮度波形：单色（青绿），和剪映的「波形」一致；三色版在 Parade 页"""
        y = (data.get("wave") or {}).get("y")
        if y is None:
            return
        v = np.clip(y * 255.0, 0, 255)
        img = np.zeros(y.shape + (3,), np.uint8)
        img[:, :, 0] = (v * 0.30).astype(np.uint8)
        img[:, :, 1] = v.astype(np.uint8)
        img[:, :, 2] = (v * 0.78).astype(np.uint8)
        self._blit(p, box, img, QImage.Format_RGB888)

    def _paint_parade(self, p: QPainter, box, data: dict):
        """RGB Parade：三个通道各占一段，各自单色，互不串色"""
        wave = data.get("wave") or {}
        r = wave.get("r")
        g = wave.get("g")
        b = wave.get("b")
        if r is None or g is None or b is None:
            return
        rows, cols = r.shape
        gap = 2
        img = np.zeros((rows, cols * 3 + gap * 2, 3), np.uint8)
        for i, (k, ch) in enumerate((("r", 0), ("g", 1), ("b", 2))):
            v = np.clip(wave[k] * 255.0, 0, 255).astype(np.uint8)
            x0 = i * (cols + gap)
            img[:, x0:x0 + cols, ch] = v
        self._blit(p, box, img, QImage.Format_RGB888)

    def _paint_vec(self, p: QPainter, box, data: dict):
        vec = data.get("vec")
        if vec is None:
            return
        size = vec.shape[0]
        img = np.zeros((size, size, 4), np.uint8)
        img[:, :, 1] = 255
        img[:, :, 3] = np.clip(vec * 255.0, 0, 255).astype(np.uint8)
        self._blit(p, box, img, QImage.Format_RGBA8888)
        # 75% 彩条圈 + 十字（灰度轴）
        side = min(box.width(), box.height())
        cx = box.left() + box.width() / 2.0
        cy = box.top() + box.height() / 2.0
        pen = QPen(QColor(255, 255, 255, 42), 1)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(QRectF(cx - side * 0.375, cy - side * 0.375,
                             side * 0.75, side * 0.75))
        p.drawLine(int(box.left()), int(cy), int(box.right()), int(cy))
        p.drawLine(int(cx), int(box.top()), int(cx), int(box.bottom()))

    def _paint_scale(self, p: QPainter, box: QRectF, axis: str):
        """亮度色标：虚线 + 数值（0 / 64 / 128 / 191 / 255，≈ 0 / 25 / 50 / 75 / 100 IRE）

        直方图的横轴是输入亮度、波形的纵轴是亮度，两处都按 0..255 分 5 档标。
        """
        f = QFont(self.font())
        f.setPointSize(7)
        p.setFont(f)
        dash = QPen(QColor(255, 255, 255, 30), 1, Qt.DashLine)
        txt = QColor(P["ruler_text"])
        txt.setAlpha(190)
        for v in SCALE_VALS:
            t = v / 255.0
            if axis == "x":
                x = box.left() + box.width() * t
                p.setPen(dash)
                p.drawLine(QPointF(x, box.top()), QPointF(x, box.bottom()))
                p.setPen(txt)
                p.drawText(QRectF(x - 11, box.bottom() + 2, 22, 11), Qt.AlignCenter, str(v))
            else:
                y = box.bottom() - box.height() * t
                p.setPen(dash)
                p.drawLine(QPointF(box.left(), y), QPointF(box.right(), y))
                p.setPen(txt)
                p.drawText(QRectF(box.right() + 3, y - 6, 18, 12),
                           Qt.AlignLeft | Qt.AlignVCenter, str(v))

    def _blit(self, p: QPainter, box, arr: np.ndarray, fmt):
        arr = np.ascontiguousarray(arr)
        h, w = arr.shape[:2]
        # QImage 不接管内存，得自己把字节留着，否则画出来是野指针内容
        self._buf = arr.tobytes()
        qimg = QImage(self._buf, w, h, arr.strides[0], fmt)
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        # 保持宽高比铺满：矢量图是正方形，波形是整个框
        if self._mode == "vec":
            side = min(box.width(), box.height())
            tgt = QRectF(box.center().x() - side / 2, box.center().y() - side / 2, side, side)
        else:
            tgt = QRectF(box)
        p.drawImage(tgt, qimg)
