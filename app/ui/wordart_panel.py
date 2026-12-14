"""花字选择面板（v0.7.43，剪映「文字 → 花字」同位置）。

输入文字 → 点模板 → 加入时间轴（落播放头的 V2 轨，当普通片段用）。
缩略图是按当前文字 / 颜色现场渲染的，所见即所得。
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPixmap
from PySide6.QtWidgets import (QButtonGroup, QColorDialog, QDialog, QGridLayout,
                               QHBoxLayout, QLabel, QLayout, QLineEdit,
                               QPushButton, QSlider, QToolButton, QVBoxLayout)

from ..engine import wordart as wa
from . import dlg_memo  # v0.8.24 弹窗记忆

CELL_W = 146
CELL_H = 100
COLS = 5


class Swatch(QPushButton):
    """一个小色块，点开取色器。"""

    def __init__(self, label: str, hexv: str, parent=None):
        super().__init__(parent)
        self._label = label
        self._hex = hexv
        self.setObjectName("StickerSwatch")
        self.setFixedSize(26, 22)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip(label)
        self._paint()

    def _paint(self):
        self.setStyleSheet(f"background:{self._hex};border-radius:5px;"
                           f"border:1px solid #0b0d10;")

    def hex(self) -> str:
        return self._hex

    def set_hex(self, v: str):
        if len(v) == 7 and v.startswith("#"):
            self._hex = v
            self._paint()

    def mousePressEvent(self, e):
        c = QColorDialog.getColor(QColor(self._hex), self, self._label)
        if c.isValid():
            self.set_hex(c.name())
        super().mousePressEvent(e)


class WordArtPicker(QDialog):
    """文字 + 模板 + 三个颜色 + 描边粗；确定后发 picked(spec)。"""

    picked = Signal(dict)

    def __init__(self, root: Path, parent=None):
        super().__init__(parent)
        self.setObjectName("WordArtPicker")
        self.setWindowTitle("花字")
        self.root = Path(root)
        self._style = "pop"
        self._btns: dict[str, QToolButton] = {}

        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)
        lay.setSizeConstraint(QLayout.SetFixedSize)

        top = QHBoxLayout()
        top.setSpacing(8)
        top.addWidget(QLabel("文字"))
        # v0.7.87 多行：第 1/2/3 行三个输入框（回车跳行），加行距滑杆 + 对齐
        self.edits: list[QLineEdit] = []
        box = QVBoxLayout()
        box.setSpacing(4)
        for i, ph in enumerate(("第 1 行（最多 24 字）", "第 2 行（可留空）", "第 3 行（可留空）")):
            e = QLineEdit("花字" if i == 0 else "")
            e.setObjectName("InspEdit")
            e.setPlaceholderText(ph)
            e.setMaxLength(wa.MAX_LEN)
            e.setFixedWidth(220)
            e.textChanged.connect(self._repaint_thumbs)
            box.addWidget(e)
            self.edits.append(e)
            if i < 2:
                e.returnPressed.connect(lambda idx=i: self.edits[idx + 1].setFocus())
        top.addLayout(box)
        tip = QLabel("最多 3 行 × 24 字")
        tip.setObjectName("InspHint")
        top.addWidget(tip)
        top.addStretch(1)
        lay.addLayout(top)

        lrow = QHBoxLayout()
        lrow.setSpacing(6)
        lrow.addWidget(QLabel("行距"))
        self.sld_gap = QSlider(Qt.Horizontal)
        self.sld_gap.setRange(80, 200)
        self.sld_gap.setSingleStep(5)
        self.sld_gap.setValue(int(round(float(wa.WORDART_DEFAULT["line_gap"]) * 100)))
        self.sld_gap.setFixedWidth(120)
        self.sld_gap.valueChanged.connect(lambda _=0: self._repaint_thumbs())
        lrow.addWidget(self.sld_gap)
        self.lbl_gap = QLabel(f"{self.sld_gap.value() / 100.0:.2f}×")
        self.lbl_gap.setObjectName("InspHint")
        self.sld_gap.valueChanged.connect(lambda v: self.lbl_gap.setText(f"{v / 100.0:.2f}×"))
        lrow.addWidget(self.lbl_gap)
        lrow.addSpacing(14)
        lrow.addWidget(QLabel("对齐"))
        self._align = "center"
        self._align_btns: dict[str, QToolButton] = {}
        ag = QButtonGroup(self)
        ag.setExclusive(True)
        for key, label in (("left", "左"), ("center", "中"), ("right", "右")):
            b = QToolButton()
            b.setObjectName("GhostBtn")
            b.setText(label)
            b.setCheckable(True)
            b.setFixedSize(42, 26)
            b.clicked.connect(lambda _=False, k=key: self.select_align(k))
            ag.addButton(b)
            lrow.addWidget(b)
            self._align_btns[key] = b
        self._align_btns["center"].setChecked(True)
        lrow.addStretch(1)
        lay.addLayout(lrow)

        grid = QGridLayout()
        grid.setSpacing(6)
        for i, (key, name) in enumerate(wa.STYLES.items()):
            b = QToolButton()
            b.setObjectName("StickerCell")
            b.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
            b.setCheckable(True)
            b.setFixedSize(CELL_W, CELL_H)
            b.setText(name)
            b.setToolTip(f"{name}（{key}）")
            b.clicked.connect(lambda _=False, k=key: self.select(k))
            grid.addWidget(b, i // COLS, i % COLS)
            self._btns[key] = b
        lay.addLayout(grid)

        row = QHBoxLayout()
        row.setSpacing(6)
        row.addWidget(QLabel("文字色"))
        self.sw_fill = Swatch("文字色", wa.WORDART_DEFAULT["fill"])
        self.sw_fill.clicked.connect(self._repaint_thumbs)
        row.addWidget(self.sw_fill)
        row.addWidget(QLabel("副色"))
        self.sw_fill2 = Swatch("副色（渐变 / 双色）", wa.WORDART_DEFAULT["fill2"])
        self.sw_fill2.clicked.connect(self._repaint_thumbs)
        row.addWidget(self.sw_fill2)
        row.addWidget(QLabel("描边"))
        self.sw_stroke = Swatch("描边", wa.WORDART_DEFAULT["stroke"])
        self.sw_stroke.clicked.connect(self._repaint_thumbs)
        row.addWidget(self.sw_stroke)
        row.addSpacing(10)
        row.addWidget(QLabel("描边粗"))
        self.sld = QSlider(Qt.Horizontal)
        self.sld.setRange(0, 30)
        self.sld.setValue(int(wa.WORDART_DEFAULT["stroke_w"]))
        self.sld.setFixedWidth(120)
        self.sld.valueChanged.connect(lambda _=0: self._repaint_thumbs())
        row.addWidget(self.sld)
        self.lbl_w = QLabel(f"{self.sld.value()} px")
        self.lbl_w.setObjectName("InspHint")
        self.sld.valueChanged.connect(lambda v: self.lbl_w.setText(f"{v} px"))
        row.addWidget(self.lbl_w)
        row.addStretch(1)
        lay.addLayout(row)

        btns = QHBoxLayout()
        btns.setSpacing(8)
        self.ok_btn = QPushButton("加入时间轴")
        self.ok_btn.setObjectName("ImportBtn")
        self.ok_btn.clicked.connect(self._accept)
        btns.addWidget(self.ok_btn)
        cancel = QPushButton("关闭")
        cancel.setObjectName("GhostBtn")
        cancel.clicked.connect(self.reject)
        btns.addWidget(cancel)
        btns.addStretch(1)
        lay.addLayout(btns)

        self.select("pop")
        dlg_memo.remember(self, "wordart")   # v0.8.24 位置/尺寸记忆

    # ---------- 状态 ----------
    def text(self) -> str:
        """v0.7.87：三行拼接（末尾空行去掉）。"""
        parts = [e.text().strip() for e in self.edits][: wa.MAX_LINES]
        while len(parts) > 1 and not parts[-1]:
            parts.pop()
        return "\n".join(parts).strip() or "花字"

    def select_align(self, key: str) -> None:
        if key not in self._align_btns:
            return
        self._align = key
        self._align_btns[key].setChecked(True)
        self._repaint_thumbs()

    def spec(self) -> dict:
        d = dict(wa.WORDART_DEFAULT)
        d.update({"text": self.text(),
                  "style": self._style,
                  "fill": self.sw_fill.hex(),
                  "fill2": self.sw_fill2.hex(),
                  "stroke": self.sw_stroke.hex(),
                  "stroke_w": int(self.sld.value()),
                  "line_gap": round(self.sld_gap.value() / 100.0, 2),
                  "align": self._align})
        return wa._norm(d)

    def select(self, style: str) -> None:
        if style not in self._btns:
            return
        self._style = style
        for k, b in self._btns.items():
            b.setChecked(k == style)
        self._repaint_thumbs()

    def _repaint_thumbs(self) -> None:
        base = self.spec()
        for k, b in self._btns.items():
            spec = dict(base)
            spec["style"] = k
            spec["size"] = 64
            try:
                p = wa.render(spec, self.root)
                pm = QPixmap(str(p)).scaled(QSize(CELL_W - 12, CELL_H - 26),
                                            Qt.KeepAspectRatio,
                                            Qt.SmoothTransformation)
                b.setIcon(QIcon(pm))
                b.setIconSize(QSize(pm.width(), pm.height()))
            except Exception:      # noqa: BLE001  缩略图失败就只留文字
                pass

    def _accept(self) -> None:
        self.picked.emit(self.spec())


