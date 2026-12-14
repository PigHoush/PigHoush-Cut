"""字幕样式设置（字体 / 字号 / 字色 / 描边 / 底距）

- 字体：扫 `assets/fonts/*.ttf|*.otf`，用 Qt 读字体内部族名（不需要 fontTools），
  下拉里显示的就是 libass 认的那个名字；「导入字体」把自备字体（如阿里巴巴普惠体）
  拷进工程 fonts 目录，跟着工程走、导出的 ASS 用 `fontsdir` 指过去，不依赖系统安装。
- 预览：左侧按 1080p 画布 1/4 缩放出示例字幕，改任一参数立刻重绘。
- 结果写回 `project.caption`，由 subtitles.py 渲染，导出/分段预览共用。
"""
from __future__ import annotations

import shutil
from pathlib import Path

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontDatabase, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QCheckBox, QColorDialog, QComboBox, QDialog,
                               QDialogButtonBox, QFileDialog, QFormLayout,
                               QHBoxLayout, QLabel, QPushButton, QSpinBox,
                               QVBoxLayout, QWidget)

from ..engine import subtitles as S
from .palette import P
from . import dlg_memo  # v0.8.24 弹窗记忆

FONT_EXTS = (".ttf", ".otf", ".ttc")


def fonts_dir(root: Path) -> Path:
    d = Path(root) / "assets" / "fonts"
    d.mkdir(parents=True, exist_ok=True)
    return d


def scan_fonts(root: Path) -> list[tuple[str, str]]:
    """返回 [(族名, 文件路径)]，按族名去重排序。系统雅黑始终排第一（默认值）。"""
    d = fonts_dir(root)
    seen: dict[str, str] = {}
    for f in sorted(d.iterdir()):
        if f.suffix.lower() not in FONT_EXTS:
            continue
        fid = QFontDatabase.addApplicationFont(str(f))
        if fid < 0:
            continue
        fams = QFontDatabase.applicationFontFamilies(fid)
        for fam in fams:
            seen.setdefault(fam, str(f))
    out = [(S.FONT_NAME, "")] if S.FONT_NAME not in seen else []
    out += sorted(seen.items())
    return out


class StylePreview(QWidget):
    """1080p 画布 1/4 缩放的字幕预览（深底，接近成片观感）"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(190)
        self.style = dict(S.STYLE_DEFAULT)
        self.text = "我从后院摘的，新鲜着呢"

    def set_style(self, st: dict) -> None:
        self.style = dict(st)
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = self.rect().adjusted(0, 0, -1, -1)
        w = r.width()
        h = int(w * 9 / 16)
        if h > r.height():
            h = r.height()
            w = int(h * 16 / 9)
        x = r.x() + (r.width() - w) // 2
        y = r.y() + (r.height() - h) // 2
        p.fillRect(QRectF(x, y, w, h), QColor("#0d1014"))
        p.setPen(QPen(QColor("#2a3038"), 1))
        p.drawRect(QRectF(x, y, w, h))

        k = h / 1080
        st = self.style
        px = w // 2
        py = int(y + h - int(st["margin"]) * k - 20 * k)
        size = max(8, int(round(int(st["size"]) * k)))
        f = QFont(str(st["font"]), -1)
        f.setPixelSize(size)
        f.setBold(bool(int(st.get("bold") or 0)))
        f.setHintingPreference(QFont.PreferNoHinting)
        p.setFont(f)
        fm = p.fontMetrics()
        tw = fm.horizontalAdvance(self.text)
        path = QPainterPath()
        # ASS 的 \an2 锚在文字底部，Qt 的 drawText 锚在基线，差一个 descent
        path.addText(px - tw / 2, py - fm.descent(), f, self.text)
        ow = int(round(int(st["outline"]) * k))
        if ow > 0:
            p.setPen(QPen(QColor(st["outline_color"]), ow))
            p.setBrush(Qt.NoBrush)
            p.drawPath(path)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(st["color"]))
        p.drawPath(path)


class CaptionStyleDialog(QDialog):
    """字幕样式：改完点「应用」写回工程（不自动落盘，由调用方置脏）"""

    def __init__(self, root: Path, style: dict | None = None, parent=None):
        super().__init__(parent)
        self.root = Path(root)
        self.setWindowTitle("字幕样式")
        self.setMinimumWidth(640)
        self.setModal(True)
        self._fonts: list[tuple[str, str]] = []

        self.cb_font = QComboBox()
        self.cb_font.setMinimumWidth(240)
        self.btn_import = QPushButton("导入字体…")
        self.btn_import.setObjectName("GhostBtn")
        self.btn_open = QPushButton("打开字体目录")
        self.btn_open.setObjectName("GhostBtn")

        self.sp_size = QSpinBox()
        self.sp_size.setRange(8, 400)
        self.sp_size.setSuffix(" px")
        self.sp_size.setValue(S.FONT_SIZE)
        self.ck_bold = QCheckBox("加粗")

        self.btn_color = QPushButton()
        self.btn_ocolor = QPushButton()
        for b in (self.btn_color, self.btn_ocolor):
            b.setFixedSize(96, 26)
            b.setCursor(Qt.PointingHandCursor)
        self.sp_outline = QSpinBox()
        self.sp_outline.setRange(0, 40)
        self.sp_outline.setSuffix(" px")
        self.sp_outline.setValue(S.OUTLINE_W)
        self.sp_margin = QSpinBox()
        self.sp_margin.setRange(0, 800)
        self.sp_margin.setSuffix(" px")
        self.sp_margin.setValue(S.MARGIN_V)

        self.preview = StylePreview()
        self.hint = QLabel("字号 / 描边 / 底距按 1080p 基准，导出其他分辨率时自动等比缩放。"
                           "工程内字体走 ASS 的 fontsdir，不装系统也能用。")
        self.hint.setWordWrap(True)

        form = QFormLayout()
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(10)
        row_font = QHBoxLayout()
        row_font.addWidget(self.cb_font, 1)
        row_font.addWidget(self.btn_import)
        row_font.addWidget(self.btn_open)
        form.addRow("字体", row_font)
        row_size = QHBoxLayout()
        row_size.addWidget(self.sp_size)
        row_size.addWidget(self.ck_bold)
        row_size.addStretch(1)
        form.addRow("字号", row_size)
        row_col = QHBoxLayout()
        row_col.addWidget(QLabel("文字"))
        row_col.addWidget(self.btn_color)
        row_col.addSpacing(16)
        row_col.addWidget(QLabel("描边"))
        row_col.addWidget(self.btn_ocolor)
        row_col.addSpacing(16)
        row_col.addWidget(self.sp_outline)
        row_col.addStretch(1)
        form.addRow("颜色 / 描边", row_col)
        form.addRow("底部留白", self.sp_margin)

        bb = QDialogButtonBox()
        self.btn_reset = bb.addButton("恢复默认", QDialogButtonBox.ResetRole)
        self.btn_reset.setObjectName("GhostBtn")
        bb.addButton("取消", QDialogButtonBox.RejectRole)
        ok = bb.addButton("应用", QDialogButtonBox.AcceptRole)
        ok.setObjectName("PrimaryBtn")

        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 14)
        lay.setSpacing(12)
        lay.addWidget(self.preview, 1)
        lay.addLayout(form)
        lay.addWidget(self.hint)
        lay.addWidget(bb)

        self._colors = [S.FONT_COLOR, S.OUTLINE_COLOR]
        self._reload_fonts()
        self._apply_to_ui(S.style_of(_StyleHolder(style or {})))

        self.cb_font.currentIndexChanged.connect(self._sync_preview)
        self.sp_size.valueChanged.connect(self._sync_preview)
        self.ck_bold.toggled.connect(self._sync_preview)
        self.sp_outline.valueChanged.connect(self._sync_preview)
        self.sp_margin.valueChanged.connect(self._sync_preview)
        self.btn_color.clicked.connect(lambda: self._pick_color(0))
        self.btn_ocolor.clicked.connect(lambda: self._pick_color(1))
        self.btn_import.clicked.connect(self._import_fonts)
        self.btn_open.clicked.connect(self._open_dir)
        self.btn_reset.clicked.connect(lambda: self._apply_to_ui(dict(S.STYLE_DEFAULT)))
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        dlg_memo.remember(self, "caption")   # v0.8.24 位置/尺寸记忆

    # ---------- 字体 ----------
    def _reload_fonts(self) -> None:
        cur = self.cb_font.currentData()
        self._fonts = scan_fonts(self.root)
        self.cb_font.blockSignals(True)
        self.cb_font.clear()
        for fam, path in self._fonts:
            self.cb_font.addItem(fam, fam)
        self.cb_font.blockSignals(False)
        if cur:
            self._select_font(cur)

    def _select_font(self, fam: str) -> None:
        i = self.cb_font.findData(fam)
        self.cb_font.setCurrentIndex(i if i >= 0 else 0)

    def _import_fonts(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(self, "导入字体（自备免费商用字体）", "",
                                                "字体文件 (*.ttf *.otf *.ttc)")
        if not files:
            return
        d = fonts_dir(self.root)
        added = []
        for src in files:
            sp = Path(src)
            dst = d / sp.name
            if dst.exists() and dst.resolve() != sp.resolve():
                dst = d / f"{sp.stem}_{sp.stat().st_size}{sp.suffix}"
            if not dst.exists():
                shutil.copy2(sp, dst)
            added.append(dst.name)
        self._reload_fonts()
        if added:
            # 新导入的字体直接选上，省得用户再找
            for fam, path in self._fonts:
                if Path(path).name == added[0]:
                    self._select_font(fam)
                    break
        self._sync_preview()

    def _open_dir(self) -> None:
        import subprocess
        subprocess.Popen(["explorer", str(fonts_dir(self.root))])

    # ---------- 颜色 ----------
    def _pick_color(self, idx: int) -> None:
        cur = QColor(self._colors[idx])
        c = QColorDialog.getColor(cur, self, "选择颜色")
        if c.isValid():
            self._colors[idx] = c.name().upper()
            self._sync_preview()

    def _paint_swatch(self) -> None:
        for btn, col in ((self.btn_color, self._colors[0]),
                         (self.btn_ocolor, self._colors[1])):
            fg = "#FFFFFF" if QColor(col).lightness() < 128 else "#1A1A1A"
            btn.setText(col)
            btn.setStyleSheet(
                f"background:{col};color:{fg};border:1px solid {P['card_line']};"
                "border-radius:6px;font-size:12px;")

    # ---------- 取值 / 回填 ----------
    def _apply_to_ui(self, st: dict) -> None:
        self._select_font(str(st["font"]))
        self.sp_size.setValue(int(st["size"]))
        self.ck_bold.setChecked(bool(int(st.get("bold") or 0)))
        self.sp_outline.setValue(int(st["outline"]))
        self.sp_margin.setValue(int(st["margin"]))
        self._colors = [str(st["color"]).upper(), str(st["outline_color"]).upper()]
        self._sync_preview()

    def values(self) -> dict:
        fam = self.cb_font.currentData() or self.cb_font.currentText()
        return {
            "font": str(fam),
            "size": int(self.sp_size.value()),
            "color": self._colors[0],
            "outline": int(self.sp_outline.value()),
            "outline_color": self._colors[1],
            "bold": 1 if self.ck_bold.isChecked() else 0,
            "margin": int(self.sp_margin.value()),
        }

    def _sync_preview(self) -> None:
        self._paint_swatch()
        self.preview.set_style(self.values())


class _StyleHolder:
    """把裸 dict 包成 subtitles.style_of 认识的形状"""

    def __init__(self, d: dict):
        self.caption = d
