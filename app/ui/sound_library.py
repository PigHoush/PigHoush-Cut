"""音乐 / 音效库面板（P2 #19）

左栏「音乐」页：内置 8 个合成音效 + runtime\\media\\music / sfx 里的本地文件。
点一行就试听（QtMultimedia），「＋」或双击把它落到音频轨：
音乐 → A2，音效 → A1（跟随播放头）。
"""
from __future__ import annotations

from PySide6.QtCore import (Q_ARG, QMetaObject, QObject, Qt, QThread, Signal,
                            Slot)
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (QButtonGroup, QFrame, QHBoxLayout, QLabel, QPushButton,
                               QScrollArea, QSizePolicy, QVBoxLayout, QWidget)

from ..engine import sound_lib
from .palette import P


class _PreviewWorker(QObject):
    """试听的播放器放在独立线程里。

    v0.8.38：Windows 上 QtMultimedia 走 WMF，`stop()` / `setSource()` 偶尔会
    阻塞几十秒（实测栈停在 `QMediaPlayer.stop()`，70 s 还没回来，期间主线程
    握着 GIL，连 faulthandler 都打不出栈）。放在 GUI 线程就是整个界面卡死，
    挪到自己的工作线程后最坏情况只是「这一声没响、下一次照样能放」。
    """

    def __init__(self):
        super().__init__()
        self._player = None
        self._audio = None
        self.last_src = ""

    @Slot(str)
    def play(self, path: str):
        try:
            from PySide6.QtCore import QUrl
            from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
            if self._player is None:
                self._audio = QAudioOutput()
                self._audio.setVolume(0.7)
                self._player = QMediaPlayer()
                self._player.setAudioOutput(self._audio)
            self._player.stop()
            self._player.setSource(QUrl.fromLocalFile(path))
            self._player.play()
            self.last_src = path
        except Exception:           # noqa: BLE001 —— 没装多媒体后端时静默
            pass

    @Slot()
    def stop(self):
        try:
            if self._player is not None:
                self._player.stop()
        except Exception:           # noqa: BLE001
            pass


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
        # v0.8.38：播放器挪进独立线程（见 _PreviewWorker），这两个是线程句柄；
        # _last_src 记最后一次请求的音源，界面上不需要就问播放器。
        self._worker = None
        self._thread = None
        self._last_src = ""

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

        # 退出时收一下试听线程（最多等 300 ms），别让进程卡在一个卡死的 stop() 上
        from PySide6.QtWidgets import QApplication
        _app = QApplication.instance()
        if _app is not None:
            _app.aboutToQuit.connect(self.shutdown_preview)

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
    def _preview(self):
        """懒创建试听线程；返回 worker（失败返回 None）。"""
        if self._worker is not None:
            return self._worker
        try:
            self._worker = _PreviewWorker()
            self._thread = QThread()
            self._worker.moveToThread(self._thread)
            self._thread.start()
        except Exception:           # noqa: BLE001
            self._worker = None
            self._thread = None
        return self._worker

    def _on_play(self, item: dict):
        row = next((r for r in self._rows if r.item is item), None)
        if self._current and self._current is not row:
            self._current.set_selected(False)
        self._current = row
        if row:
            row.set_selected(True)
        if item.get("builtin"):
            try:
                item = dict(item, path=str(sound_lib.ensure(item["key"])))
            except Exception:       # noqa: BLE001
                return
        self._last_src = item.get("path", "")
        w = self._preview()
        if w is None:
            return
        QMetaObject.invokeMethod(w, "play", Qt.QueuedConnection,
                                 Q_ARG(str, self._last_src))

    def stop(self):
        """只发请求，不等播放器 —— 卡住也在工作线程里，主线程不陪等。"""
        w = self._worker
        if w is not None:
            QMetaObject.invokeMethod(w, "stop", Qt.QueuedConnection)

    def shutdown_preview(self):
        """面板销毁 / 退出前收线程，最多等 300 ms，不为了收线程把界面挂住。"""
        w, th = self._worker, self._thread
        if w is not None:
            QMetaObject.invokeMethod(w, "stop", Qt.QueuedConnection)
        if th is not None:
            th.quit()
            th.wait(300)
        self._worker = None
        self._thread = None
