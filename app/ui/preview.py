"""预览区：16:9 画布 + 内嵌 libmpv（U3）

mpv 通过 `wid` 渲染进 `self.video` 这个原生子窗口，因此：
- 有素材时 video 显示、父级不再画占位文字；
- 没素材时 video 隐藏，父级画边框和提示；
- 截图（Qt grab）抓不到 mpv 子窗口的像素，验证播放请用 `Player.snapshot()`。
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QPoint, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QCursor, QFont, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QFrame

from ..engine.player import Player
from .palette import P

CANVAS_W, CANVAS_H = 1920, 1080


class PreviewStage(QFrame):
    """画布区 + mpv 播放器 + 拖画布改位置（v0.7.40 起画布比例跟工程）"""

    clipMoved = Signal(object, int, int, bool)   # (clip, x, y, commit)
    trackPointPicked = Signal(object, float, float)  # Ctrl+单击：片段, 画面归一化 x/y
    maskPtsChanged = Signal(object, bool)        # v0.7.51 钢笔蒙版：画布归一化点集, 是否落盘
    maskTanChanged = Signal(object)              # v0.7.74 钢笔逐点手柄：归一化切线向量表（None=自动）
    stabRegionChanged = Signal(object, object, bool)   # v0.7.94 区域防抖：clip, 画布归一化 [x,y,w,h], 是否落盘

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("PreviewStage")
        self.setMinimumHeight(200)
        self._cw, self._ch = CANVAS_W, CANVAS_H    # 工程画布（决定显示比例与拖拽换算）
        self.video = QFrame(self)
        self.video.setObjectName("VideoHost")
        self.video.setStyleSheet("background:#000000;border:none;")
        self.video.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.video.hide()
        self.player = Player(self.video, self)
        self._loaded = False
        self._err = ""
        self._busy = ""
        self._look_clip = None
        self._drag_clip = None      # 合成预览模式下也能拖的“当前选中片段”
        self._drag = None
        self._still = None          # 拖动跟手的低清静帧（v0.7.8）
        self._snap_on = True
        self._guides = ""           # v0.7.40 预览辅助线："" | grid | safe
        self._hint = "PREVIEW · 选中素材后双击导入，画面在这里播放"
        # v0.7.51 钢笔蒙版编辑：_mask_clip 非空时左键加/拖点，右键删点
        self._mask_clip = None
        self._mask_pts: list = []
        self._mask_drag = None          # 正在拖的点下标
        self._mask_still = ""           # 进入编辑时抓的定格图
        # v0.7.94 区域防抖：在画面上拖框
        self._sr_clip = None
        self._sr_rect = None            # 画布归一化 [x, y, w, h]
        self._sr_drag = None            # ("move"|"resize", 角号, 起始矩形, 起始归一化点)
        self.player.errorRaised.connect(self._on_error)
        self.setMouseTracking(True)

    # ---------- 布局 ----------
    def set_canvas(self, w: int, h: int) -> None:
        """工程画布变了：画面区按新比例重排（竖屏/方形不再被压成 16:9）"""
        w = max(16, int(w or CANVAS_W))
        h = max(16, int(h or CANVAS_H))
        if (w, h) == (self._cw, self._ch):
            return
        self._cw, self._ch = w, h
        R, x, y, sw, sh = self._stage_rect()
        self.video.setGeometry(x, y, max(0, sw), max(0, sh))
        self.update()

    def _stage_rect(self):
        r = self.rect().adjusted(0, 0, -1, -1)
        w = r.width()
        h = int(w * self._ch / self._cw)
        if h > r.height():
            h = r.height()
            w = int(h * self._cw / self._ch)
        x = r.x() + (r.width() - w) // 2
        y = r.y() + (r.height() - h) // 2
        return r, x, y, w, h

    def resizeEvent(self, ev):
        R, x, y, w, h = self._stage_rect()
        self.video.setGeometry(x, y, max(0, w), max(0, h))
        super().resizeEvent(ev)

    def set_guides(self, kind: str = "") -> None:
        """v0.7.40：预览辅助线 —— "" 关 / grid 三分网格 / safe 安全区。"""
        kind = kind if kind in ("grid", "safe") else ""
        self._guides = kind
        try:
            self.player.set_guides(kind)
        except Exception:
            pass
        self.update()

    def _paint_guides(self, p: QPainter, x: int, y: int, w: int, h: int):
        if not self._guides:
            return
        p.setPen(QPen(QColor(255, 255, 255, 110 if self._guides == "grid" else 140), 1))
        if self._guides == "grid":
            for i in (1, 2):
                gx = x + int(w * i / 3)
                gy = y + int(h * i / 3)
                p.drawLine(gx, y, gx, y + h)
                p.drawLine(x, gy, x + w, gy)
        else:
            for inset in (0.05, 0.10):
                dx, dy = int(w * inset), int(h * inset)
                p.drawRect(x + dx, y + dy, w - dx * 2, h - dy * 2)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        R, x, y, w, h = self._stage_rect()
        p.setPen(QColor(P["stage_line"]))
        p.setBrush(QColor(P["stage_fill"]))
        p.drawRect(x, y, w, h)
        if self._still is not None and not self._busy:
            # 拖动时 mpv 子窗已藏起来，画面由这里按 16:9 画低清静帧
            pm = self._still
            sc = pm.scaled(max(1, w), max(1, h),
                           Qt.KeepAspectRatio, Qt.FastTransformation)
            p.drawPixmap(x + (w - sc.width()) // 2, y + (h - sc.height()) // 2, sc)
            self._paint_guides(p, x, y, w, h)
            self._paint_poly(p, x, y, w, h)
            self._paint_stab(p, x, y, w, h)
            return
        if self._loaded and not self._busy:
            return
        p.setPen(QColor(P["preview_text"]))
        f = QFont("Microsoft YaHei UI", 10 if w < 340 else 12)   # 竖屏窄框自动降字号
        f.setLetterSpacing(QFont.AbsoluteSpacing, 0 if w < 340 else 2)
        p.setFont(f)
        p.drawText(x, y, w, h, Qt.AlignCenter | Qt.TextWordWrap,
                   self._busy or self._err or self._hint)
        self._paint_guides(p, x, y, w, h)
        self._paint_stab(p, x, y, w, h)

    def set_busy_text(self, text: str | None):
        """合成渲染时压在画面中间的一行字（渲染期间 mpv 子窗先藏起来才看得见）"""
        self._busy = text or ""
        if self._busy:
            self.video.hide()
            self._loaded = False
        self.update()

    # ---------- v0.7.94 区域防抖：在画面上直接拖框 ----------
    def set_stab_region_edit(self, clip=None, rect=None) -> None:
        """进入 / 退出区域防抖的框选。rect 是**画布**归一化 [x, y, w, h]。

        这里只管「画面上的框」，源画面坐标（含 fit / scale / x-y / 镜像）由主窗换算，
        因为只有主窗知道源尺寸。
        """
        self._sr_clip = clip
        self._sr_drag = None
        if clip is not None:
            r = list(rect) if rect else [0.20, 0.15, 0.60, 0.70]
            self._sr_rect = [max(0.0, min(1.0, float(v))) for v in r[:4]]
            self.video.hide()               # 藏掉 mpv 子窗，paintEvent 才看得见框
            self.setCursor(QCursor(Qt.CrossCursor))
        else:
            self._sr_rect = None
            if self._loaded:
                self.video.show()
                self.video.raise_()
            self._update_cursor()
        self.update()

    def stab_editing(self) -> bool:
        return self._sr_clip is not None

    def set_stab_region_rect(self, rect) -> None:
        """主窗回写（比如检查器滑杆改了）：只换显示，不触发信号。"""
        if self._sr_rect is None or not rect:
            return
        self._sr_rect = [max(0.0, min(1.0, float(v))) for v in list(rect)[:4]]
        self.update()

    def _sr_screen(self, r):
        _R, x, y, w, h = self._stage_rect()
        return (x + r[0] * w, y + r[1] * h, r[2] * w, r[3] * h)

    def _sr_corner_hit(self, pos) -> int:
        if self._sr_rect is None:
            return -1
        bx, by, bw, bh = self._sr_screen(self._sr_rect)
        for i, (px, py) in enumerate(((bx, by), (bx + bw, by),
                                      (bx, by + bh), (bx + bw, by + bh))):
            if abs(pos.x() - px) <= 7 and abs(pos.y() - py) <= 7:
                return i
        return -1

    def _sr_inside(self, pos) -> bool:
        if self._sr_rect is None:
            return False
        bx, by, bw, bh = self._sr_screen(self._sr_rect)
        return bx <= pos.x() <= bx + bw and by <= pos.y() <= by + bh

    def _sr_norm(self, pos):
        _R, x, y, w, h = self._stage_rect()
        return ((pos.x() - x) / max(1, w), (pos.y() - y) / max(1, h))

    def _emit_stab_region(self, commit: bool):
        if self._sr_clip is None or self._sr_rect is None:
            return
        r = [round(max(0.0, min(1.0, v)), 4) for v in self._sr_rect]
        self.stabRegionChanged.emit(self._sr_clip, r, bool(commit))

    def _paint_stab(self, p: QPainter, x: int, y: int, w: int, h: int):
        if self._sr_rect is None:
            return
        bx, by, bw, bh = self._sr_screen(self._sr_rect)
        # 框外压暗（剪映的区域框就是这个观感）
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(0, 0, 0, 105))
        for rx, ry, rw, rh in ((x, y, w, by - y),
                               (x, by + bh, w, y + h - (by + bh)),
                               (x, by, bx - x, bh),
                               (bx + bw, by, x + w - (bx + bw), bh)):
            if rw > 0 and rh > 0:
                p.drawRect(int(rx), int(ry), int(rw), int(rh))
        pen = QPen(QColor(255, 82, 82), 2)
        pen.setStyle(Qt.DashLine)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        p.drawRect(int(bx), int(by), int(bw), int(bh))
        p.setPen(QPen(QColor(255, 255, 255), 1))
        p.setBrush(QColor(255, 82, 82))
        for px, py in ((bx, by), (bx + bw, by), (bx, by + bh), (bx + bw, by + bh)):
            p.drawRect(int(px) - 4, int(py) - 4, 8, 8)
        p.setPen(QColor(255, 255, 255, 225))
        p.drawText(int(bx) + 2, int(by) - 6,
                   f"区域防抖 {self._sr_rect[2]:.0%} × {self._sr_rect[3]:.0%}")

    # ---------- v0.7.51 钢笔蒙版：在画面上打点 / 拖点 / 删点 ----------
    def set_mask_edit(self, clip) -> None:
        """进入/退出钢笔编辑。clip 非空时定格画面，左键加点或拖点，右键删点。

        v0.7.74：拖点时手柄（两侧小方块）能拉出贝塞尔弧度；None = 自动（Catmull-Rom）。
        """
        self._mask_clip = clip
        self._mask_pts = []
        self._mask_drag = None
        self._mask_handle = None
        self._mask_tan = None
        self._mask_smooth = False
        if clip is not None:
            _m = getattr(clip, "mask", None) or {}
            self._mask_smooth = bool(_m.get("smooth"))
            self._mask_pts = [[float(p[0]), float(p[1])]
                              for p in (_m.get("pts") or [])
                              if len(p) >= 2]
            raw = _m.get("tan")
            if isinstance(raw, list) and len(raw) == len(self._mask_pts):
                tans = []
                for t in raw:
                    if t is None:
                        tans.append(None)
                        continue
                    try:
                        tans.append([float(t[0]), float(t[1])])
                    except (TypeError, ValueError, IndexError):
                        tans.append(None)
                if any(t is not None for t in tans):
                    self._mask_tan = tans
            self.video.hide()
            self.setCursor(QCursor(Qt.CrossCursor))
        else:
            if self._loaded:
                self.video.show()
                self.video.raise_()
            self._update_cursor()
        self.update()

    def set_mask_frame(self, pts, tan=None) -> None:
        """v0.7.75 形状关键帧：播放头换帧时只换「显示的形状」，不动编辑会话。

        拖点过程中不调用（拖动会自己改 _mask_pts），只在播放头变化时刷新。
        """
        if self._mask_clip is None:
            return
        self._mask_pts = [[float(p[0]), float(p[1])] for p in (pts or []) if len(p) >= 2]
        tans = None
        if isinstance(tan, list) and len(tan) == len(self._mask_pts):
            out = []
            for t in tan:
                if t is None:
                    out.append(None)
                    continue
                try:
                    out.append([float(t[0]), float(t[1])])
                except (TypeError, ValueError, IndexError):
                    out.append(None)
            if any(t is not None for t in out):
                tans = out
        self._mask_tan = tans
        self.update()

    def _emit_mask(self):
        """点集 + 手柄一起抛给主窗；手柄为 None 时不写进工程（保持随点自适应）"""
        self.maskPtsChanged.emit([list(p) for p in self._mask_pts], True)
        if self._mask_tan is not None:
            self.maskTanChanged.emit([None if t is None else list(t) for t in self._mask_tan])

    def _tan_of(self, k: int) -> list:
        """点 k 的出向手柄（该点未手调时按自动算）"""
        if (self._mask_tan is not None and k < len(self._mask_tan)
                and self._mask_tan[k] is not None):
            return self._mask_tan[k]
        from ..engine.polymask import auto_tangents
        auto = auto_tangents(self._mask_pts)
        return auto[k] if k < len(auto) else [0.0, 0.0]

    def mask_editing(self) -> bool:
        return self._mask_clip is not None

    def set_mask_smooth(self, on: bool) -> None:
        """切换钢笔预览是曲线（Catmull-Rom）还是折线"""
        self._mask_smooth = bool(on)
        self.update()

    def _mask_cursor(self, pos):
        """钢笔模式的光标：拖柄 / 拖点 / 悬停可拖 / 加点"""
        if self._mask_handle is not None or self._mask_drag is not None:
            self.setCursor(QCursor(Qt.ClosedHandCursor))
            return
        hk, _side = self._poly_hit_handle(pos)
        if hk >= 0:
            self.setCursor(QCursor(Qt.SizeAllCursor))
        elif self._poly_hit(pos) >= 0:
            self.setCursor(QCursor(Qt.OpenHandCursor))
        else:
            self.setCursor(QCursor(Qt.CrossCursor))

    def _poly_screen(self, u: float, v: float) -> tuple[float, float]:
        _R, x, y, w, h = self._stage_rect()
        return x + u * w, y + v * h

    def _poly_hit(self, pos) -> int:
        """返回命中的点下标（屏幕距离 < 12px），没命中返回 -1"""
        best, bd = -1, 12.0
        for k, (u, v) in enumerate(self._mask_pts):
            sx, sy = self._poly_screen(u, v)
            d = ((sx - pos.x()) ** 2 + (sy - pos.y()) ** 2) ** 0.5
            if d < bd:
                best, bd = k, d
        return best

    def _poly_hit_handle(self, pos) -> tuple[int, int]:
        """v0.7.74 命中手柄端点：返回 (点下标, 0=出向 / 1=入向)，没命中 (-1, 0)。

        只在曲线模式（smooth）下可拖；折线没有控制点，不显示也不响应。
        """
        if not self._mask_smooth or len(self._mask_pts) < 3:
            return -1, 0
        best, bd, side = -1, 10.0, 0
        for k, (u, v) in enumerate(self._mask_pts):
            t = self._tan_of(k)
            for sd, sign in ((0, 1.0), (1, -1.0)):
                sx, sy = self._poly_screen(u + sign * t[0], v + sign * t[1])
                d = ((sx - pos.x()) ** 2 + (sy - pos.y()) ** 2) ** 0.5
                if d < bd:
                    best, bd, side = k, d, sd
        return best, side

    def _paint_poly(self, p: QPainter, x: int, y: int, w: int, h: int):
        if not self._mask_pts:
            return
        pts = [self._poly_screen(u, v) for u, v in self._mask_pts]
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        p.setBrush(QColor(78, 155, 232, 46))
        p.setPen(QPen(QColor(120, 190, 255, 235), 1.6, Qt.DashLine))
        if len(pts) >= 3:
            from PySide6.QtCore import QPointF
            from PySide6.QtGui import QPainterPath
            from ..engine.polymask import bezier_controls
            path = QPainterPath(QPointF(*pts[0]))
            if self._mask_smooth:
                # 屏幕坐标直接套同一套切线，保证预览与实际渲染一致
                tans = None
                if self._mask_tan is not None:
                    _R, sx0, sy0, sw0, sh0 = self._stage_rect()
                    tans = [None if t is None else [t[0] * sw0, t[1] * sh0]
                            for t in self._mask_tan]
                for _p0, c1, c2, p1 in bezier_controls([list(t) for t in pts], tans):
                    path.cubicTo(QPointF(*c1), QPointF(*c2), QPointF(*p1))
            else:
                for a, b in pts[1:]:
                    path.lineTo(QPointF(a, b))
            path.closeSubpath()
            p.drawPath(path)
            if self._mask_smooth:
                self._paint_handles(p, pts)
        else:
            for i in range(1, len(pts)):
                p.drawLine(int(pts[i - 1][0]), int(pts[i - 1][1]),
                           int(pts[i][0]), int(pts[i][1]))
        p.setPen(QPen(QColor(255, 255, 255), 1.4))
        p.setBrush(QColor(78, 155, 232))
        for a, b in pts:
            p.drawEllipse(QPointF(a, b), 4.5, 4.5)
        p.restore()

    def _paint_handles(self, p: QPainter, pts: list):
        """逐点手柄：两条对称切线 + 端点小方块（拖它改弧度，Alt 不吸附）"""
        from PySide6.QtCore import QPointF
        _R, sx0, sy0, sw0, sh0 = self._stage_rect()
        p.save()
        for k, (u, v) in enumerate(self._mask_pts):
            t = self._tan_of(k)
            if abs(t[0]) + abs(t[1]) < 1e-6:
                continue
            ax, ay = pts[k]
            for sign in (1.0, -1.0):
                hx = ax + sign * t[0] * sw0
                hy = ay + sign * t[1] * sh0
                p.setPen(QPen(QColor(255, 200, 120, 170), 1.1))
                p.drawLine(QPointF(ax, ay), QPointF(hx, hy))
                p.setPen(QPen(QColor(255, 200, 120, 235), 1.2))
                p.setBrush(QColor(20, 24, 30, 220))
                p.drawRect(QRectF(hx - 3.0, hy - 3.0, 6.0, 6.0))
        p.restore()

    # ---------- 拖动跟手的静帧（v0.7.8） ----------
    def show_still(self, path: str | Path) -> bool:
        pm = QPixmap(str(path))
        if pm.isNull():
            return False
        self._still = pm
        self.video.hide()
        self.update()
        return True

    def clear_still(self) -> None:
        if self._still is None:
            return
        self._still = None
        if self._loaded:
            self.video.show()
            self.video.raise_()
        self.update()

    # ---------- 装载 ----------
    def _on_error(self, msg: str):
        self._err = msg
        self.update()

    def play_file(self, path: str | Path, start: float = 0.0,
                  base: float | None = None) -> bool:
        """base 不为 None 时按"分段预览"装载：整条时间轴上这一段的起点（秒）。"""
        ok = self.player.load_marked(path, start, base) if base is not None \
            else self.player.load(path, start)
        if ok:
            self._loaded = True
            self._err = ""
            self._busy = ""
            R, x, y, w, h = self._stage_rect()
            self.video.setGeometry(x, y, max(0, w), max(0, h))
            self.video.show()
            self.video.raise_()
        self.update()
        return ok

    def apply_look(self, clip) -> None:
        """检查器拖滑杆时，把参数实时落到 mpv"""
        self._look_clip = clip
        self.player.apply_look(clip)

    # ---------- 拖画布改位置（U3 第二步：x/y，v0.7.5 加吸附/钳制/双击复位）----------
    def set_drag_target(self, clip) -> None:
        """当前能拖的片段（合成预览模式下是选中的 V2/字幕片段）"""
        self._drag_clip = clip
        self._update_cursor()

    def _target(self):
        return self._drag_clip if self._drag_clip is not None else self._look_clip

    def _update_cursor(self):
        if self._drag is not None:
            self.setCursor(QCursor(Qt.ClosedHandCursor))
        elif self._loaded and self._target() is not None:
            self.setCursor(QCursor(Qt.OpenHandCursor))
        else:
            self.unsetCursor()

    def _to_canvas(self, dx: int, dy: int) -> tuple[int, int]:
        """窗口像素 → 工程画布像素"""
        w = max(1, self.video.width())
        h = max(1, self.video.height())
        return int(round(dx * self._cw / w)), int(round(dy * self._ch / h))

    SNAP_PX = 18          # 画布像素：离中线这么近就吸附（1080p≈6 个屏幕像素）

    def _place(self, x0: int, y0: int, dx: int, dy: int, snap: bool) -> tuple[int, int]:
        """起点 + 位移 → 新的画布 x/y：吸附中线、钳制到画布范围"""
        cx, cy = self._to_canvas(dx, dy)
        x, y = x0 + cx, y0 + cy
        if snap:
            if abs(x) <= self.SNAP_PX:
                x = 0
            if abs(y) <= self.SNAP_PX:
                y = 0
        x = max(-self._cw // 2, min(self._cw // 2, x))
        y = max(-self._ch // 2, min(self._ch // 2, y))
        return x, y

    def mousePressEvent(self, ev):
        if self._sr_clip is not None:
            _R, sx, sy, sw_, sh_ = self._stage_rect()
            pos = ev.position()
            if not (sx <= pos.x() <= sx + sw_ and sy <= pos.y() <= sy + sh_):
                super().mousePressEvent(ev)
                return
            if ev.button() != Qt.LeftButton:
                ev.accept()
                return
            k = self._sr_corner_hit(pos)
            if k >= 0:
                self._sr_drag = ("resize", k, list(self._sr_rect), self._sr_norm(pos))
            elif self._sr_inside(pos):
                self._sr_drag = ("move", -1, list(self._sr_rect), self._sr_norm(pos))
            else:
                self._sr_drag = None        # 框外按下：什么都不做，别把框甩跑
            self.setCursor(QCursor(Qt.ClosedHandCursor))
            ev.accept()
            return
        if self._mask_clip is not None:
            _R, sx, sy, sw_, sh_ = self._stage_rect()
            pos = ev.position()
            if not (sx <= pos.x() <= sx + sw_ and sy <= pos.y() <= sy + sh_):
                super().mousePressEvent(ev)
                return
            if ev.button() == Qt.RightButton:
                k = self._poly_hit(pos)
                if k >= 0:
                    self._mask_pts.pop(k)
                    if self._mask_tan is not None and k < len(self._mask_tan):
                        self._mask_tan.pop(k)
                        if not self._mask_tan:
                            self._mask_tan = None
                    self._emit_mask()
                    self.update()
                ev.accept()
                return
            if ev.button() == Qt.LeftButton:
                hk, side = self._poly_hit_handle(pos)
                if hk >= 0:                      # 先判手柄，免得点柄被当成加点
                    self._mask_handle = (hk, side)
                    self.update()
                    ev.accept()
                    return
                k = self._poly_hit(pos)
                if k < 0:
                    u = (pos.x() - sx) / max(1, sw_)
                    v = (pos.y() - sy) / max(1, sh_)
                    self._mask_pts.append([round(min(1.0, max(0.0, u)), 4),
                                           round(min(1.0, max(0.0, v)), 4)])
                    if self._mask_tan is not None:
                        self._mask_tan.append(None)   # 新点先跟着自动，拖柄后再定
                    k = len(self._mask_pts) - 1
                    self._emit_mask()
                self._mask_drag = k
                self.update()
                ev.accept()
                return
            super().mousePressEvent(ev)
            return
        t = self._target()
        if (ev.button() == Qt.LeftButton and t is not None and self._loaded
                and (ev.modifiers() & Qt.ControlModifier)
                and self.video.geometry().contains(ev.position().toPoint())):
            _R, sx, sy, sw, sh = self._stage_rect()
            nx = max(0.0, min(1.0, (ev.position().x() - sx) / max(1, sw)))
            ny = max(0.0, min(1.0, (ev.position().y() - sy) / max(1, sh)))
            self.trackPointPicked.emit(t, nx, ny)
            ev.accept()
            return
        if (ev.button() == Qt.LeftButton and t is not None and self._loaded
                and self.video.geometry().contains(ev.position().toPoint())):
            self._drag = (ev.globalPosition().toPoint(), int(t.x), int(t.y))
            self.setCursor(QCursor(Qt.ClosedHandCursor))
            ev.accept()
            return
        super().mousePressEvent(ev)

    def mouseMoveEvent(self, ev):
        if self._sr_clip is not None:
            if self._sr_drag is not None:
                mode, k, r0, (u0, v0) = self._sr_drag
                u, v = self._sr_norm(ev.position())
                du, dv = u - u0, v - v0
                if mode == "move":
                    nx = max(0.0, min(1.0 - r0[2], r0[0] + du))
                    ny = max(0.0, min(1.0 - r0[3], r0[1] + dv))
                    self._sr_rect = [nx, ny, r0[2], r0[3]]
                else:
                    x0, y0 = r0[0], r0[1]
                    x1, y1 = r0[0] + r0[2], r0[1] + r0[3]
                    if k in (0, 2):
                        x0 = min(max(0.0, u), x1 - 0.05)
                    else:
                        x1 = max(min(1.0, u), x0 + 0.05)
                    if k in (0, 1):
                        y0 = min(max(0.0, v), y1 - 0.05)
                    else:
                        y1 = max(min(1.0, v), y0 + 0.05)
                    self._sr_rect = [min(x0, x1), min(y0, y1),
                                     abs(x1 - x0), abs(y1 - y0)]
                self.update()
                self._emit_stab_region(False)
            elif self._sr_corner_hit(ev.position()) >= 0:
                self.setCursor(QCursor(Qt.SizeFDiagCursor))
            elif self._sr_inside(ev.position()):
                self.setCursor(QCursor(Qt.SizeAllCursor))
            else:
                self.setCursor(QCursor(Qt.ArrowCursor))
            ev.accept()
            return
        if self._mask_clip is not None:
            if self._mask_handle is not None:
                k, side = self._mask_handle
                if 0 <= k < len(self._mask_pts):
                    _R, sx, sy, sw_, sh_ = self._stage_rect()
                    u = (ev.position().x() - sx) / max(1, sw_)
                    v = (ev.position().y() - sy) / max(1, sh_)
                    p0 = self._mask_pts[k]
                    du, dv = u - p0[0], v - p0[1]
                    if side == 1:
                        du, dv = -du, -dv
                    if self._mask_tan is None:
                        from ..engine.polymask import auto_tangents
                        self._mask_tan = [None] * len(self._mask_pts)
                    if k < len(self._mask_tan):
                        self._mask_tan[k] = [round(du, 4), round(dv, 4)]
                    self.update()
                ev.accept()
                return
            if self._mask_drag is not None and 0 <= self._mask_drag < len(self._mask_pts):
                _R, sx, sy, sw_, sh_ = self._stage_rect()
                pos = ev.position()
                self._mask_pts[self._mask_drag] = [
                    round(min(1.0, max(0.0, (pos.x() - sx) / max(1, sw_))), 4),
                    round(min(1.0, max(0.0, (pos.y() - sy) / max(1, sh_))), 4)]
                self.update()
            if self._mask_handle is None and self._mask_drag is None:
                self._mask_cursor(ev.position())
            ev.accept()
            return
        if self._drag is not None:
            t = self._target()
            if t is None:
                return
            start, x0, y0 = self._drag
            now = ev.globalPosition().toPoint()
            snap = self._snap_on and not (ev.modifiers() & Qt.AltModifier)
            x, y = self._place(x0, y0, now.x() - start.x(), now.y() - start.y(), snap)
            self.clipMoved.emit(t, x, y, False)
            ev.accept()
            return
        self._update_cursor()
        super().mouseMoveEvent(ev)

    def mouseReleaseEvent(self, ev):
        if self._sr_clip is not None:
            if self._sr_drag is not None:
                self._sr_drag = None
                self._emit_stab_region(True)
            ev.accept()
            return
        if self._mask_clip is not None:
            if self._mask_handle is not None:
                self._mask_handle = None
                self._emit_mask()
            if self._mask_drag is not None:
                self._mask_drag = None
                self._emit_mask()
            self._mask_cursor(ev.position())
            ev.accept()
            return
        if self._drag is not None and ev.button() == Qt.LeftButton:
            t = self._target()
            start, x0, y0 = self._drag
            self._drag = None
            if t is not None:
                now = ev.globalPosition().toPoint()
                snap = self._snap_on and not (ev.modifiers() & Qt.AltModifier)
                x, y = self._place(x0, y0, now.x() - start.x(), now.y() - start.y(), snap)
                self.clipMoved.emit(t, x, y, True)
            self._update_cursor()
            ev.accept()
            return
        super().mouseReleaseEvent(ev)

    def mouseDoubleClickEvent(self, ev):
        """双击画面：位置归零（剪映习惯）"""
        t = self._target()
        if (ev.button() == Qt.LeftButton and t is not None and self._loaded
                and (int(t.x) or int(t.y))):
            self.clipMoved.emit(t, 0, 0, True)
            ev.accept()
            return
        super().mouseDoubleClickEvent(ev)

    def leaveEvent(self, ev):
        if self._sr_clip is not None and self._sr_drag is None:
            self.setCursor(QCursor(Qt.CrossCursor))
        elif self._drag is None:
            self._update_cursor()
        super().leaveEvent(ev)

    def play_clip(self, clip) -> bool:
        src = getattr(clip, "src", "") or ""
        if not src:
            self._err = ""
            return False
        start = 0.0
        try:
            start = max(0.0, float(getattr(clip, "src_in", 0.0)))
        except Exception:
            start = 0.0
        ok = self.play_file(src, start)
        if ok:
            self.apply_look(clip)
        return ok

    def snapshot(self, path: str | Path, mode: str = "video") -> bool:
        return self.player.snapshot(path, mode)

    def close_player(self):
        self.player.close()
