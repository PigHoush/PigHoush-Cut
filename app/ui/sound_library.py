"""音乐 / 音效库面板（P2 #19）

左栏「音乐」页：内置 8 个合成音效 + runtime\\media\\music / sfx 里的本地文件。
点一行就试听（QtMultimedia），「＋」或双击把它落到音频轨：
音乐 → A2，音效 → A1（跟随播放头）。
"""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (QButtonGroup, QFrame, QHBoxLayout, QLabel, QPushButton,
                               QScrollArea, QSizePolicy, QVBoxLayout, QWidget)

from ..engine import sound_lib
from .palette import P


class SoundRow(QFrame):
    activated = Signal(dict)        # 点行 → 试听
    inserted = Signal(dict)         # ＋ 或双击 → 入轨

    def __init__(self, item: dict, parent=None):
        super().__init__(parent)
        self.item = item
        self.selected = False
        self.setObjectName("SoundRow")
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedHeight(46)
        h = QHBoxLayout(self)
        h.setContentsMargins(10, 6, 8, 6)
        h.setSpacing(8)

        self.play_b = QPushButton("▶")
        self.play_b.setObjectName("GhostBtn")
        self.play_b.setFixedSize(26, 26)
        self.play_b.setToolTip("试听")
        self.play_b.clicked.connect(lambda: self.activated.emit(self.item))
        h.addWidget(self.play_b)

        box = QVBoxLayout()
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(2)
        name = QLabel(item["name"])
        f = QFont("Microsoft YaHei UI", 9)
        f.setBold(True)
        name.setFont(f)
        meta = QLabel(self._meta())
        meta.setStyleSheet("font-size:11px;")
        box.addWidget(name)
        box.addWidget(meta)
        h.addLayout(box, 1)

        self.add_b = QPushButton("＋")
        self.add_b.setObjectName("GhostBtn")
        self.add_b.setFixedSize(26, 26)
        self.add_b.setToolTip("插入时间轴")
        self.add_b.clicked.connect(lambda: self.inserted.emit(self.item))
        h.addWidget(self.add_b)

    def _meta(self) -> str:
        src = "内置" if self.item.get("builtin") else "本地"
        kind = "音效" if self.item["kind"] == "sfx" else "音乐"
        dur = f"{self.item['dur']:.2f}s" if self.item.get("dur") else "—"
        desc = self.item.get("desc") or ""
        return f"{src} · {kind} · {dur}" + (f" · {desc}" if desc else "")

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.activated.emit(self.item)
        super().mousePressEvent(e)

    def mouseDoubleClickEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.inserted.emit(self.item)

    def set_selected(self, on: bool):
        if self.selected != on:
            self.selected = on
            self.setStyleSheet(
                f"#SoundRow{{background:{P['card_sel']};border-radius:6px;"
                f"border:1px solid {P['accent']};}}" if on else "")
            self.update()


class SoundLibrary(QWidget):
    insertRequested = Signal(dict)
    countChanged = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.filter_kind = "all"      # all | music | sfx
        self.query = ""
        self._rows: list[SoundRow] = []
        self._current: SoundRow | None = None
        self._player = None
        self._audio = None

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        bar = QWidget()
        bh = QHBoxLayout(bar)
        bh.setContentsMargins(12, 6, 12, 6)
        bh.setSpacing(4)
        self.grp = QButtonGroup(bar)
        self._chips = {}
        for i, (key, name) in enumerate((("all", "全部"), ("music", "音乐"),
                                          ("sfx", "音效"))):
            b = QPushButton(name)
            b.setObjectName("TabBtn")
            b.setCheckable(True)
            b.setChecked(i == 0)
            b.clicked.connect(lambda _=False, k=key: self.set_kind(k))
            self.grp.addButton(b)
            self._chips[key] = b
            bh.addWidget(b)
        bh.addStretch(1)
        lay.addWidget(bar)

        self.scroll = QScrollArea()
        self.scroll.setObjectName("MediaScroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.holder = QWidget()
        self.holder.setObjectName("MediaHolder")
        self.vbox = QVBoxLayout(self.holder)
        self.vbox.setContentsMargins(10, 2, 10, 10)
        self.vbox.setSpacing(4)
        self.vbox.setAlignment(Qt.AlignTop)
        self.scroll.setWidget(self.holder)
        lay.addWidget(self.scroll, 1)

        self.empty = QLabel("", self)
        self.empty.setObjectName("EmptyHint")
        self.empty.setWordWrap(True)
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        lay.addWidget(self.empty, 1)
        self.empty.hide()

        self.reload()

    # ---------- 数据 ----------
    def reload(self):
        sound_lib.ensure_dirs()
        self.items = sound_lib.items()
        self.rebuild()

    def set_kind(self, kind: str):
        self.filter_kind = kind
        for k, b in self._chips.items():
            b.setChecked(k == kind)
        self.rebuild()

    def set_query(self, text: str):
        self.query = (text or "").strip().lower()
        self.rebuild()

    def _match(self, it: dict) -> bool:
        if self.filter_kind != "all" and it["kind"] != self.filter_kind:
            return False
        if not self.query:
            return True
        hay = f"{it['name']} {it.get('desc', '')}".lower()
        return self.query in hay

    def rebuild(self):
        while self.vbox.count():
            w = self.vbox.takeAt(0)
            if w.widget():
                w.widget().deleteLater()
        self._rows = []
        self._current = None
        shown = [it for it in getattr(self, "items", []) if self._match(it)]
        for it in shown:
            r = SoundRow(it)
            r.activated.connect(self._on_play)
            r.inserted.connect(self.insertRequested.emit)
            self.vbox.addWidget(r)
            self._rows.append(r)
        self.scroll.setVisible(bool(shown))
        self.empty.setVisible(not shown)
        if not shown:
            self.empty.setText("没有匹配的音乐 / 音效 · 换个关键词；"
                               "也可以把文件放进 runtime\\media\\music")
        self.countChanged.emit(len(shown))

    # ---------- 试听 ----------
    def _on_play(self, item: dict):
        row = next((r for r in self._rows if r.item is item), None)
        if self._current and self._current is not row:
            self._current.set_selected(False)
        self._current = row
        if row:
            row.set_selected(True)
        try:
            from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
            from PySide6.QtCore import QUrl
            if self._player is None:
                self._audio = QAudioOutput(self)
                self._audio.setVolume(0.7)
                self._player = QMediaPlayer(self)
                self._player.setAudioOutput(self._audio)
            if item.get("builtin"):
                item = dict(item, path=str(sound_lib.ensure(item["key"])))
            self._player.stop()
            self._player.setSource(QUrl.fromLocalFile(item["path"]))
            self._player.play()
        except Exception:           # noqa: BLE001 —— 没装多媒体后端时静默，不影响插入
            pass

    def stop(self):
        if self._player is not None:
            self._player.stop()
