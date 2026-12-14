"""贴纸 / 基础图形选择面板（v0.7.42，剪映「贴纸 → 基础」同位置）。

左边形状网格（13 个，缩略图是现场渲染的透明 PNG），下面一排常用色，
点一下选中、双击或点「加入时间轴」落到播放头的 V2 轨。
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (QDialog, QGridLayout, QHBoxLayout, QLabel, QLayout,
                               QPushButton, QToolButton, QVBoxLayout, QWidget)

from ..engine import stickers as stk
from . import dlg_memo  # v0.8.24 弹窗记忆

CELL = 74


class StickerPicker(QDialog):
    """形状 + 颜色选择；确定后发 picked(spec)。"""

    picked = Signal(dict)

    def __init__(self, root: Path, parent=None):
        super().__init__(parent)
        self.setObjectName("StickerPicker")
        self.setWindowTitle("贴纸 · 基础图形")
        self.root = Path(root)
        self._shape = "arrow"
        self._fill = "#FFD84D"
        self._stroke = "#111111"
        self._btns: dict[str, QToolButton] = {}
        self._swatches: dict[str, QPushButton] = {}

        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)
        # 锁到内容尺寸：否则 QGridLayout 会把多余高度吃成行间距，面板中间空一大块
        lay.setSizeConstraint(QLayout.SetFixedSize)

        tip = QLabel("点选图形 → 加入时间轴（落在播放头的 V2 轨，位置随鼠标拖画布调）")
        tip.setObjectName("InspHint")
        lay.addWidget(tip)

        grid = QGridLayout()
        grid.setSpacing(6)
        cols = 7
        for i, key in enumerate(stk.SHAPES):
            b = QToolButton()
            b.setObjectName("StickerCell")
            b.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
            b.setCheckable(True)
            b.setFixedSize(CELL, CELL + 14)
            b.setText(stk.SHAPES[key])
            b.setToolTip(stk.SHAPES[key])
            b.clicked.connect(lambda _=False, k=key: self.select(k))
            grid.addWidget(b, i // cols, i % cols)
            self._btns[key] = b
        lay.addLayout(grid)

        row = QHBoxLayout()
        row.setSpacing(6)
        row.addWidget(QLabel("颜色"))
        for name, hexv in stk.PALETTE.items():
            s = QPushButton()
            s.setObjectName("StickerSwatch")
            s.setFixedSize(22, 22)
            s.setToolTip(name)
            s.setStyleSheet(f"background:{hexv};border-radius:11px;"
                            f"border:2px solid #0b0d10;")
            s.clicked.connect(lambda _=False, h=hexv: self.set_fill(h))
            row.addWidget(s)
            self._swatches[hexv] = s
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

        self.select("arrow")
        dlg_memo.remember(self, "sticker")   # v0.8.24 位置/尺寸记忆

    # ---------- 状态 ----------
    def spec(self) -> dict:
        return {"shape": self._shape, "fill": self._fill, "stroke": self._stroke,
                "stroke_w": 10, "num": "1", "text": "", "size": 512}

    def select(self, shape: str) -> None:
        if shape not in self._btns:
            return
        self._shape = shape
        for k, b in self._btns.items():
            b.setChecked(k == shape)
        self._repaint_thumbs()

    def set_fill(self, hexv: str) -> None:
        self._fill = hexv
        self._repaint_thumbs()

    def _repaint_thumbs(self) -> None:
        for k, b in self._btns.items():
            spec = self.spec()
            spec["shape"] = k
            spec["size"] = 256
            try:
                p = stk.render(spec, self.root)
                pm = QPixmap(str(p)).scaled(46, 46, Qt.KeepAspectRatio,
                                           Qt.SmoothTransformation)
                b.setIcon(QIcon(pm))
                b.setIconSize(QSize(46, 46))
            except Exception:      # noqa: BLE001  缩略图画失败就只显示文字
                pass

    def _accept(self) -> None:
        self.picked.emit(self.spec())

    def mouseDoubleClickEvent(self, e):
        idx = self._btns.get(self._shape)
        if idx is not None and idx.geometry().contains(e.pos()):
            self._accept()
            return
        super().mouseDoubleClickEvent(e)
