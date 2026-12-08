"""曲线变速编辑器（v0.7.40 起，v0.7.86 加横拖）

- 横轴 = 片段输出时长的 0..100%（`Clip.speed_at()` 同一口径）
- 纵轴 = 速度 0.1x..10x，对数刻度，1x 基准线
- **上 / 下拖 = 改该点速度；左 / 右拖 = 改这个点管到哪（哪一段快）**（v0.7.86）
- 首末点横坐标锁死在 0 / 100%，中间点保序、最小间隔 2%
- 双击空白加点、双击圆点删点：2 ~ 12 点
- 拖动中只发 `live(list)`（不压栈）；松手发 `committed(before_pts, after_pts)`
  —— 横坐标不进信号（保持老签名），落栈时由 `pos()` / `before_pos()` 读取
"""
from __future__ import annotations

import math

from PySide6.QtCore import QPoint, Qt, Signal
from PySide6.QtGui import (QColor, QFont, QIcon, QLinearGradient, QPainter,
                           QPainterPath, QPen, QPixmap)
from PySide6.QtWidgets import QWidget

from ..model.project import SPEED_MAX, SPEED_MIN
from . import palette as pal

PADX, PADY = 12, 14
R = 4.5
MAX_PTS = 12
MIN_GAP = 0.02


def v2t(v: float) -> float:
    """速度 → 0..1（对数刻度）"""
    v = max(SPEED_MIN, min(SPEED_MAX, float(v)))
    return math.log(v / SPEED_MIN) / math.log(SPEED_MAX / SPEED_MIN)


def t2v(t: float) -> float:
    """0..1 → 速度"""
    t = max(0.0, min(1.0, float(t)))
    return SPEED_MIN * (SPEED_MAX / SPEED_MIN) ** t


def preset_icon(pts, speed: float = 1.0, w: int = 34, h: int = 20) -> QIcon:
    """v0.7.86 预设曲线缩略图：常量预设画一条平线，曲线预设按点画折线"""
    pm = QPixmap(w, h)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    col = QColor(pal.P["accent"])
    grad = QLinearGradient(0, 0, 0, h)
    c2 = QColor(col)
    c2.setAlpha(48)
    grad.setColorAt(0.0, c2)
    grad.setColorAt(1.0, QColor(col.red(), col.green(), col.blue(), 0))
    vals = list(pts or [])
    if len(vals) < 2:
        vals = [float(speed or 1.0)] * 5
    n = len(vals)
    path = QPainterPath()
    for i, v in enumerate(vals):
        x = 2 + (w - 4) * i / max(1, n - 1)
        y = 2 + (h - 4) * (1.0 - v2t(float(v)))
        if i == 0:
            path.moveTo(x, y)
        else:
            path.lineTo(x, y)
    fill = QPainterPath(path)
    fill.lineTo(w - 2, h - 2)
    fill.lineTo(2, h - 2)
    fill.closeSubpath()
    p.fillPath(fill, grad)
    p.setPen(QPen(col, 1.6))
    p.drawPath(path)
    # 1x 基准虚线
    yb = int(2 + (h - 4) * (1.0 - v2t(1.0)))
    pen = QPen(QColor(pal.P["ruler_text"]), 1, Qt.DotLine)
    p.setPen(pen)
    p.drawLine(1, yb, w - 1, yb)
    p.end()
    return QIcon(pm)


class SpeedCurve(QWidget):
    live = Signal(list)              # 拖动中：最新点列（速度）
    committed = Signal(list, list)   # 松手：拖动前、拖动后（速度）

    def __init__(self, parent=None):
        super().__init__(parent)
        self._pts: list = []         # 空 = 没曲线，画常量线
        self._pos: list = []         # v0.7.86 与 _pts 等长的横坐标；空 = 等分
        self._speed = 1.0
        self._drag = -1
        self._hover = -1
        self._before: list = []
        self._before_pos: list = []
        self.setMinimumHeight(104)
        self.setMouseTracking(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip("上下拖 = 改速度 · 左右拖 = 改这段的长度\n"
                        "双击空白加点 · 双击圆点删点")

    # ---------- 数据 ----------
    def set_curve(self, pts, speed: float = 1.0, pos=None):
        self._pts = [max(SPEED_MIN, min(SPEED_MAX, float(v))) for v in (pts or [])]
        self._speed = max(SPEED_MIN, min(SPEED_MAX, float(speed or 1.0)))
        n = len(self._pts)
        raw = [float(v) for v in (pos or [])] if pos else []
        if n >= 2 and len(raw) == n:
            self._pos = self._clean_pos(raw)
        else:
            self._pos = [] if n < 2 else [i / (n - 1) for i in range(n)]
        self._drag = self._hover = -1
        self.update()

    def curve(self) -> list:
        return list(self._pts)

    def pos(self) -> list:
        """当前控制点横坐标（与 curve() 等长；无曲线时返回空）"""
        return list(self._pos)

    def before_pos(self) -> list:
        return list(self._before_pos)

    def shown_pts(self) -> list:
        """没有曲线时按常量速度铺 5 点，方便直接上手拖"""
        return list(self._pts) if len(self._pts) >= 2 else [self._speed] * 5

    def shown_pos(self) -> list:
        pts = self.shown_pts()
        if len(pts) >= 2 and len(self._pos) == len(pts):
            return list(self._pos)
        n = len(pts)
        return [i / max(1, n - 1) for i in range(n)]

    @staticmethod
    def _clean_pos(raw: list) -> list:
        n = len(raw)
        if n < 2:
            return list(raw)
        out = [0.0]
        for v in raw[1:-1]:
            out.append(max(0.0, min(1.0, float(v))))
        out.append(1.0)
        for i in range(1, n - 1):
            out[i] = max(out[i], out[i - 1] + MIN_GAP)
        for i in range(n - 2, 0, -1):
            out[i] = min(out[i], out[i + 1] - MIN_GAP)
        return out

    # ---------- 几何 ----------
    def _inner(self):
        w = max(1, self.width() - PADX * 2)
        h = max(1, self.height() - PADY * 2)
        return PADX, PADY, w, h

    def point_at(self, i: int, pts=None, pos=None) -> QPoint:
        x0, y0, w, h = self._inner()
        pts = self.shown_pts() if pts is None else list(pts)
        pos = self.shown_pos() if pos is None else list(pos)
        if len(pos) != len(pts):
            n = max(1, len(pts) - 1)
            u = i / n
        else:
            u = pos[i]
        x = x0 + w * u
        y = y0 + (1.0 - v2t(pts[i])) * h
        return QPoint(int(round(x)), int(round(y)))

    def _hit(self, pos: QPoint) -> int:
        pts = self.shown_pts()
        ppos = self.shown_pos()
        for i in range(len(pts)):
            p = self.point_at(i, pts, ppos)
            if abs(p.x() - pos.x()) <= R + 6 and abs(p.y() - pos.y()) <= R + 6:
                return i
        return -1

    def _v_at_y(self, y: int) -> float:
        _x0, y0, _w, h = self._inner()
        return t2v(1.0 - (y - y0) / max(1, h))

    def _u_at_x(self, x: int) -> float:
        x0, _y0, w, _h = self._inner()
        return max(0.0, min(1.0, (x - x0) / max(1, w)))

    # ---------- 绘制 ----------
    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        x0, y0, w, h = self._inner()
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(pal.P["card_soft"]))
        p.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), 6, 6)
        p.setPen(QPen(QColor(pal.P["card_line"]), 1))
        p.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), 6, 6)

        # 网格 + 刻度
        f = QFont(self.font())
        f.setPixelSize(9)
        p.setFont(f)
        for v in (0.25, 0.5, 1.0, 2.0, 4.0):
            y = int(y0 + (1.0 - v2t(v)) * h)
            base = abs(v - 1.0) < 1e-6
            p.setPen(QPen(QColor(pal.P["accent"] if base else pal.P["card_line"]),
                          1, Qt.DashLine if base else Qt.SolidLine))
            p.drawLine(x0, y, x0 + w, y)
            p.setPen(QColor(pal.P["ruler_text"]))
            p.drawText(x0 + w - 26, y - 2, f"{v:g}x")

        pts = self.shown_pts()
        ppos = self.shown_pos()
        n = len(pts)
        path = QPainterPath()
        for i in range(n):
            q = self.point_at(i, pts, ppos)
            if i == 0:
                path.moveTo(q)
            else:
                path.lineTo(q)
        # 曲线下方淡填充
        fill = QPainterPath(path)
        fill.lineTo(x0 + w, y0 + h)
        fill.lineTo(x0, y0 + h)
        fill.closeSubpath()
        col = QColor(pal.P["accent"])
        col.setAlpha(40)
        p.fillPath(fill, col)
        p.setPen(QPen(QColor(pal.P["accent"]), 2))
        p.drawPath(path)

        # 控制点的横坐标刻度（拖动时给个百分比读数）
        if self._drag >= 0 and 0 < self._drag < n - 1 and len(ppos) == n:
            u = ppos[self._drag]
            q = self.point_at(self._drag, pts, ppos)
            p.setPen(QPen(QColor(pal.P["accent"]), 1, Qt.DotLine))
            p.drawLine(q.x(), y0, q.x(), y0 + h)
            p.setPen(QColor(pal.P["text"]))
            p.drawText(min(max(q.x() - 12, x0), x0 + w - 26), y0 + h - 3,
                       f"{u * 100:.0f}%")

        # 控制点
        for i in range(n):
            q = self.point_at(i, pts, ppos)
            hot = (i == self._drag) or (i == self._hover)
            p.setPen(QPen(QColor(pal.P["accent"]), 2))
            p.setBrush(QColor("#ffffff" if hot else pal.P["card_bg"]))
            p.drawEllipse(q, R + (1 if hot else 0), R + (1 if hot else 0))
        # 顶部提示：点数 / 均速（v0.7.86 按横坐标做面积积分，和检查器"均速"同口径）
        if len(self._pts) >= 2:
            ppos = self.shown_pos()
            area = 0.0
            for i in range(len(self._pts) - 1):
                du = max(0.0, ppos[i + 1] - ppos[i])
                area += du * (self._pts[i] + self._pts[i + 1]) / 2.0
            avg = area
            tip = f"{n} 点 · 均速 {avg:.2f}x"
        else:
            tip = f"常量 {self._speed:.2f}x · 拖动加点"
        p.setPen(QColor(pal.P["ruler_text"]))
        p.drawText(x0 + 2, y0 - 3, tip)
        p.end()

    # ---------- 交互 ----------
    def mousePressEvent(self, ev):
        if ev.button() != Qt.LeftButton:
            return
        i = self._hit(ev.position().toPoint())
        if i < 0:
            return
        self._before = list(self.shown_pts())
        self._before_pos = list(self.shown_pos())
        self._drag = i
        self._press_y = float(ev.position().y())   # v0.7.86 纯横拖不该改速度
        self._press_v = float(self.shown_pts()[i])
        self.update()

    def mouseMoveEvent(self, ev):
        pos = ev.position().toPoint()
        if self._drag < 0:
            h = self._hit(pos)
            if h != self._hover:
                self._hover = h
                self.update()
            return
        pts = self.shown_pts()
        ppos = self.shown_pos()
        i = self._drag
        # 竖直方向没离开原像素（±1.5px）就保持按下时的速度，避免纯横拖带出速度抖动
        if abs(float(ev.position().y()) - getattr(self, "_press_y", -999.0)) <= 1.5:
            pts[i] = float(getattr(self, "_press_v", pts[i]))
        else:
            pts[i] = self._v_at_y(pos.y())
        if 0 < i < len(pts) - 1:
            u = self._u_at_x(pos.x())
            lo = ppos[i - 1] + MIN_GAP
            hi = ppos[i + 1] - MIN_GAP
            ppos[i] = max(lo, min(hi, u)) if hi >= lo else (lo + hi) / 2
        self._pts = pts
        self._pos = ppos
        self.update()
        self.live.emit(list(pts))

    def mouseReleaseEvent(self, ev):
        if self._drag < 0:
            return
        self._drag = -1
        after = self.shown_pts()
        after_pos = self.shown_pos()
        before = list(self._before or after)
        self.update()
        changed = ([round(v, 3) for v in before] != [round(v, 3) for v in after]
                   or [round(v, 4) for v in self._before_pos] != [round(v, 4) for v in after_pos])
        if changed:
            self.committed.emit(before, after)
        self._before = []

    def mouseDoubleClickEvent(self, ev):
        if ev.button() != Qt.LeftButton:
            return
        pos = ev.position().toPoint()
        pts = self.shown_pts()
        ppos = self.shown_pos()
        i = self._hit(pos)
        if i >= 0:
            if len(pts) <= 2:
                return
            before = list(pts)
            self._before_pos = list(ppos)
            pts.pop(i)
            ppos.pop(i)
            self._pts = pts
            self._pos = ppos
            self.update()
            self.committed.emit(before, list(pts))
            self._before_pos = []
            return
        if len(pts) >= MAX_PTS:
            return
        # 空白处按 x 落在哪一段插入
        u = self._u_at_x(pos.x())
        seg = 0
        while seg < len(ppos) - 2 and u > ppos[seg + 1]:
            seg += 1
        v = self._v_at_y(pos.y())
        before = list(pts)
        self._before_pos = list(ppos)
        pts.insert(seg + 1, v)
        ppos.insert(seg + 1, max(ppos[seg] + MIN_GAP, min(ppos[seg + 1] - MIN_GAP, u)))
        self._pts = pts
        self._pos = self._clean_pos(ppos)
        self.update()
        self.committed.emit(before, list(pts))
        self._before_pos = []
