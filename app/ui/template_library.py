"""U4 模板库：文字 / 特效 / 转场三个页签的实际内容。

卡片示意图全部现场自绘（不依赖图片资源），因为模板是"参数预设"，
不是素材，没有真实缩略图可拍。单击＝套用，双击＝套用并跳转。
"""
from __future__ import annotations

from PySide6.QtCore import QRect, QRectF, Qt, Signal
from PySide6.QtGui import (QColor, QFont, QFontMetrics, QLinearGradient, QPainter,
                           QPainterPath, QRadialGradient)
from PySide6.QtWidgets import (QFrame, QGridLayout, QLabel, QScrollArea,
                               QSizePolicy, QVBoxLayout, QWidget)

from ..model.templates import BY_KIND, KIND_NAMES
from .palette import P

CARD_W, THUMB_H, CARD_H, COLS, GAP = 124, 84, 122, 2, 10


class TemplateCard(QFrame):
    applied = Signal(str, str)          # (kind, template_id)

    def __init__(self, kind: str, tpl: dict, parent=None):
        super().__init__(parent)
        self.kind = kind
        self.tpl = tpl
        self.hover = False
        self.setFixedSize(CARD_W, CARD_H)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip(f"{tpl['name']}\n{tpl['hint']}")

    def enterEvent(self, e):
        self.hover = True
        self.update()

    def leaveEvent(self, e):
        self.hover = False
        self.update()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.applied.emit(self.kind, self.tpl["id"])

    # ---- 示意图 ----
    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = self.rect().adjusted(0, 0, -1, -1)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(P["card_hover"] if self.hover else P["card_bg"]))
        p.drawRoundedRect(r, 6, 6)

        tr = QRect(r.x() + 3, r.y() + 3, r.width() - 6, THUMB_H)
        path = QPainterPath()
        path.addRoundedRect(tr, 4, 4)
        p.setClipPath(path)
        p.fillRect(tr, QColor("#0F1115"))
        if self.kind == "text":
            self._draw_text(p, tr)
        elif self.kind == "fx":
            self._draw_fx(p, tr)
        else:
            self._draw_trans(p, tr)
        p.setClipping(False)

        # 名字 + 注释
        p.setPen(QColor(P["preview_text"]))
        f = QFont("Microsoft YaHei UI", 8)
        f.setBold(True)
        p.setFont(f)
        p.drawText(QRect(tr.x(), tr.bottom() + 5, tr.width(), 16),
                   Qt.AlignHCenter | Qt.AlignVCenter, self.tpl["name"])
        p.setPen(QColor(P["ruler_text"]))
        f2 = QFont("Microsoft YaHei UI", 7)
        p.setFont(f2)
        fm = QFontMetrics(f2)
        p.drawText(QRect(tr.x(), tr.bottom() + 21, tr.width(), 14),
                   Qt.AlignHCenter | Qt.AlignVCenter,
                   fm.elidedText(self.tpl["hint"], Qt.ElideRight, tr.width()))

    def _draw_text(self, p: QPainter, tr: QRect):
        scale = float(self.tpl.get("scale", 1.0))
        ty = int(self.tpl.get("y", 0))
        # 画面中线参考
        p.setPen(QColor(255, 255, 255, 18))
        p.drawLine(tr.left() + 6, tr.center().y(), tr.right() - 6, tr.center().y())
        # 文字基线：y=0 贴底（对应时间轴字幕默认位），y 越大越往上
        base = tr.bottom() - 12 - int(ty / 390.0 * (tr.height() - 26))
        f = QFont("Microsoft YaHei UI", max(7, int(9 * scale)))
        f.setBold(True)
        p.setFont(f)
        fm = QFontMetrics(f)
        txt = fm.elidedText(self.tpl.get("sample", "我从后院摘的"),
                            Qt.ElideRight, tr.width() - 12)
        wd = fm.horizontalAdvance(txt)
        x = tr.center().x() - wd // 2
        p.setPen(QColor("#000000"))
        p.drawText(x + 1, base + 1, txt)          # 描个硬边，模拟黑边
        p.setPen(QColor("#FFFFFF"))
        p.drawText(x, base, txt)

    def _draw_fx(self, p: QPainter, tr: QRect):
        fx = self.tpl.get("fx", "")
        if fx == "bw":
            g = QLinearGradient(tr.topLeft(), tr.bottomRight())
            g.setColorAt(0, QColor("#D8D8D8"))
            g.setColorAt(1, QColor("#3A3A3A"))
            p.fillRect(tr, g)
        elif fx in ("warm", "soft"):
            g = QLinearGradient(tr.topLeft(), tr.bottomRight())
            g.setColorAt(0, QColor("#F2C275"))
            g.setColorAt(1, QColor("#9A5B2A"))
            p.fillRect(tr, g)
            if fx == "soft":
                p.setPen(QColor(255, 255, 255, 40))
                for i in range(4):
                    p.drawRoundedRect(QRectF(tr.x() + 8 + i * 6, tr.y() + 10 + i * 5,
                                             tr.width() - 16, tr.height() - 20), 6, 6)
        elif fx == "cool":
            g = QLinearGradient(tr.topLeft(), tr.bottomRight())
            g.setColorAt(0, QColor("#67B7D8"))
            g.setColorAt(1, QColor("#22324F"))
            p.fillRect(tr, g)
        elif fx == "vignette":
            g = QLinearGradient(tr.topLeft(), tr.bottomRight())
            g.setColorAt(0, QColor("#C9A46B"))
            g.setColorAt(1, QColor("#6B4A2A"))
            p.fillRect(tr, g)
            rg = QRadialGradient(tr.center(), max(tr.width(), tr.height()) * 0.62)
            rg.setColorAt(0.0, QColor(0, 0, 0, 0))
            rg.setColorAt(1.0, QColor(0, 0, 0, 225))
            p.fillRect(tr, rg)
        else:
            g = QLinearGradient(tr.topLeft(), tr.bottomRight())
            g.setColorAt(0.0, QColor("#4C6C96"))
            g.setColorAt(0.5, QColor("#C9A46B"))
            g.setColorAt(1.0, QColor("#67B7D8"))
            p.fillRect(tr, g)

    def _draw_trans(self, p: QPainter, tr: QRect):
        tid = self.tpl["id"]
        w = tr.width()
        p.fillRect(QRect(tr.left(), tr.top(), w // 2, tr.height()), QColor("#4C6C96"))
        p.fillRect(QRect(tr.left() + w // 2, tr.top(), w - w // 2, tr.height()), QColor("#B98A5A"))
        mid = QRect(tr.left() + int(w * 0.30), tr.top(), int(w * 0.40), tr.height())
        if tid == "dip_black":
            p.fillRect(mid, QColor(0, 0, 0, 235))
        elif tid == "flash_white":
            p.fillRect(mid, QColor(255, 255, 255, 225))
        else:
            g = QLinearGradient(mid.topLeft(), mid.topRight())
            g.setColorAt(0.0, QColor(76, 108, 150, 255))
            g.setColorAt(1.0, QColor(185, 138, 90, 255))
            p.fillRect(mid, g)
        # 中间对角线，和轨道上的标记对应
        p.setPen(QColor(255, 255, 255, 150))
        p.drawLine(mid.left(), mid.bottom() - 2, mid.right(), mid.top() + 2)


class TemplateLibrary(QWidget):
    applyRequested = Signal(str, str)       # (kind, template_id)
    countChanged = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.kind = "text"
        self.query = ""
        self._cards: list[TemplateCard] = []

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        self.scroll = QScrollArea()
        self.scroll.setObjectName("MediaScroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setFrameShape(QFrame.NoFrame)
        lay.addWidget(self.scroll, 1)

        self.holder = QWidget()
        self.holder.setObjectName("MediaHolder")
        self.grid = QGridLayout(self.holder)
        self.grid.setContentsMargins(12, 4, 12, 12)
        self.grid.setHorizontalSpacing(GAP)
        self.grid.setVerticalSpacing(GAP)
        self.grid.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        self.scroll.setWidget(self.holder)

        self.empty = QLabel("", self)
        self.empty.setObjectName("EmptyHint")
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.setWordWrap(True)
        self.empty.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        lay.addWidget(self.empty)

        self.rebuild()

    def set_kind(self, kind: str):
        if kind not in BY_KIND:
            return
        self.kind = kind
        self.rebuild()

    def set_query(self, text: str):
        self.query = (text or "").strip().lower()
        self.rebuild()

    def rebuild(self):
        while self.grid.count():
            w = self.grid.takeAt(0)
            if w.widget():
                w.widget().deleteLater()
        self._cards = []
        shown = [t for t in BY_KIND[self.kind]
                 if not self.query or self.query in t["name"].lower()
                 or self.query in t["hint"].lower()]
        for i, t in enumerate(shown):
            c = TemplateCard(self.kind, t)
            c.applied.connect(self.applyRequested)
            self.grid.addWidget(c, i // COLS, i % COLS)
            self._cards.append(c)
        if shown:
            self.scroll.setVisible(True)
            self.empty.setVisible(False)
        else:
            self.scroll.setVisible(False)
            self.empty.setVisible(True)
            self.empty.setText(f"没有匹配的{KIND_NAMES[self.kind]}模板 · 换个关键词")
        self.countChanged.emit(len(shown))
