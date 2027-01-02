"""PigHoush Cut · 主窗口（U1 骨架）"""
from __future__ import annotations

import copy
import os
import re
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

from PySide6.QtGui import (QPainter, QColor, QFont, QPixmap, QIcon, QKeySequence,
                           QShortcut, QPalette)
from PySide6.QtCore import Qt, QSettings, QTimer, QThread, QObject, Signal, QEvent
from PySide6.QtWidgets import (
    QAbstractSpinBox, QApplication, QButtonGroup, QColorDialog, QComboBox, QDialog,
    QDialogButtonBox, QFileDialog, QFrame,
    QHBoxLayout, QInputDialog, QLabel, QLineEdit, QMainWindow, QMenu, QMessageBox,
    QPlainTextEdit, QProgressDialog, QPushButton, QScrollArea, QSizePolicy,
    QSlider, QSplitter, QStackedWidget,
    QTextEdit, QToolButton, QVBoxLayout, QWidget,
)

from . import palette as pal
from .palette import P
from .timeline import TimelineView, TOOL_BLADE, TOOL_SELECT
from . import keyscheme
from .media_library import NON_GROUP, SORTS, MediaLibrary
from .template_library import TemplateLibrary
from .sound_library import SoundLibrary
from .inspector import AudioPanel, GradePanel, Inspector, REFRAME_CANVAS
from .preview import PreviewStage
from .compound_editor import CompoundEditorDialog
from .export_tasks import ExportTasksDialog, open_output_dir
from .multicam_grid import MulticamGridDialog
from .ai_card import AiCard, DONE, FAILED, IDLE, RUNNING, JOBS as AI_JOBS
from ..model.commands import (AddAdjustLayer, AddAudioClip, AddTrack, ApplyEdits, ApplyStylePreset,
                              BatchCommand,
                              Group, ReplaceTrackClips, SetBlend, SetChroma, SetSticker, SetClipText, SetCrop, SetLut,
                              SetWordArtAnim,
                              SetCurves, SetFx, SetFxStack, SetHsl7, SetHueSat, SetWheels, SetMask,
                              SetMaskShape, SetName,
                              SetCompoundInner,
                              SetKeyframe, SetEase, SetParam, SetScenes, SetTrackFlag, SetFlag,
                              SetSpeed, SetMarkers, SetMatte, SetInterp, SetTrackPath, SetClipAttr,
                              SetMulticamOffset,
                              SetProjectFps, SetProjectAttr, SetTextStyle, SetTransition, SetXY,
                              UndoStack, plan_transition)
from ..model.project import (FPS, FX_NAMES, MARKER_COLORS, XFADE_NAMES, Clip, add_marker,
                             empty_project, fmt_tc, make_track, marker_at, set_ui_fps,
                             BG_FILLS, CANVAS_MAX, CANVAS_MIN, CANVAS_PRESETS, canvas_of)
from ..model.templates import BY_KIND, FX_TEMPLATES, KIND_NAMES, TEXT_TEMPLATES
from ..engine import ai_jobs
from ..engine import bodywarp as _bw
from ..engine import cache as cache_mod
from ..engine import onset as onset_mod
from ..engine import proxy as proxy_mod
from ..engine import sound_lib as sound_lib_mod
from ..engine import scopes as scopes_mod
from ..engine import tts as tts_mod
from ..engine.compound import RenderWorker, build_spec as build_compound_spec
from ..engine.compositor import Compositor, plain_preview_src
from ..engine.matte import MatteWorker
from ..engine.stab import StabWorker, PRESETS as STAB_PRESETS_MAP, clean_region
from ..engine.reframe import ReframeWorker, detect_subject
from ..engine.track import TrackWorker
from ..engine.exporter import PROFILES, Exporter
from ..engine.filmstrip import Filmstrip
from ..io import autosave, otio, probe
from ..roots import ROOT  # noqa: E402  —— 打包后根目录由 exe 位置决定


# v0.7.75 形状关键帧：写点时用这个哨兵表示「这一项不改」，避免 None 被误解成「清空切线」
_MASK_KEEP = object()


def bg_name(kind: str) -> str:
    """背景填充代码 → 中文名（状态栏 / 菜单勾选用）"""
    for name, code in BG_FILLS:
        if code == kind:
            return name
    return "黑色"


def label(text: str, name: str = "", **kw) -> QLabel:
    w = QLabel(text)
    if name:
        w.setObjectName(name)
    for k, v in kw.items():
        setattr(w, k, v)
    return w


def icon_btn(code: int, size: int = 13, tip: str = "", checkable: bool = False) -> QToolButton:
    """Segoe MDL2 Assets 图标按钮（Windows 原生）"""
    b = QToolButton()
    b.setText(chr(code))
    b.setToolTip(tip)
    b.setCheckable(checkable)
    b.setStyleSheet(
        'font-family:"Segoe MDL2 Assets";'
        f"font-size:{size}px;"
    )
    return b


def vline() -> QFrame:
    f = QFrame()
    f.setFixedSize(1, 16)
    f.setStyleSheet(f"background:{P['card_soft']};border:none;")
    return f


class HScrollArea(QScrollArea):
    """横向滚动条容器：窗口变窄时里面的工具条 / 播控条不再把最小宽度顶死。

    - `bar="always_off"`（时间轴工具条用）：滚动条常关，保持一条 50px 干净的观感，
      内容溢出时靠滚轮 / 触控板横滑平移。
    - `bar="as_needed"`（播控条用，v0.7.59）：内容溢出时在底部浮出一条 8px 细滚动条，
      可以直接按住拖，所有控件都不再隐藏，剪映那条播控也是这么给的。
    """

    def __init__(self, parent=None, bar: str = "always_off"):
        super().__init__(parent)
        self.setFrameShape(QFrame.NoFrame)
        self.setWidgetResizable(True)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setFocusPolicy(Qt.NoFocus)
        self.viewport().setAutoFillBackground(False)
        if bar == "as_needed":
            self.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
            # 只给滚动条自己设样式：容器上 setStyleSheet 会截断 app 级 qss 对子树的级联，
            # 播控条里的时间码 / GhostBtn 会直接掉回白底白字（踩过一次）
            self.horizontalScrollBar().setStyleSheet(
                "QScrollBar:horizontal{height:8px;background:transparent;margin:0;}"
                "QScrollBar::handle:horizontal{background:%s;border-radius:3px;min-width:36px;}"
                "QScrollBar::handle:horizontal:hover{background:%s;}"
                "QScrollBar::add-line:horizontal,QScrollBar::sub-line:horizontal{width:0;height:0;}"
                "QScrollBar::add-page:horizontal,QScrollBar::sub-page:horizontal{background:transparent;}"
                % (P["card_line"], P["ruler_text"]))
            pal = self.viewport().palette()
            pal.setColor(QPalette.Window, Qt.transparent)
            self.viewport().setPalette(pal)
        else:
            self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            self.setStyleSheet("background: transparent;")
        self._bar_mode = bar
        self._pan_x = None
        self._pan_v = 0
        self.viewport().installEventFilter(self)

    def eventFilter(self, obj, ev):
        """中键按住拖动 = 手动平移（滚动条不占高度时也能拖，像剪映那样按住拖）。"""
        if obj is self.viewport():
            t = ev.type()
            if t == QEvent.MouseButtonPress and ev.button() == Qt.MiddleButton:
                if self.horizontalScrollBar().maximum() > 0:
                    self._pan_x = ev.position().x()
                    self._pan_v = self.horizontalScrollBar().value()
                    self.setCursor(Qt.ClosedHandCursor)
                    return True
            elif t == QEvent.MouseMove and self._pan_x is not None:
                dx = ev.position().x() - self._pan_x
                self.horizontalScrollBar().setValue(int(self._pan_v - dx))
                return True
            elif t == QEvent.MouseButtonRelease and self._pan_x is not None:
                self._pan_x = None
                self.unsetCursor()
                return True
        return super().eventFilter(obj, ev)

    def wheelEvent(self, ev):
        d = ev.angleDelta().y() or ev.angleDelta().x()
        if d:
            sb = self.horizontalScrollBar()
            sb.setValue(sb.value() - d)
            ev.accept()
            return
        super().wheelEvent(ev)


class PanBox(QWidget):
    """播控条用的横向平移容器（v0.7.59）。

    为什么不用 QScrollArea：它的 viewport 会打断 app 级 qss 对子树的级联，
    播控条里的时间码 / GhostBtn 会直接掉回白底白字（实测抓图整条发白）。
    这里自己摆一个 content，超出宽度时底部画一条 8px 细滑块 —— 按住能直接拖，
    滚轮上下滚、中键按住也能平移；不溢出时滑块不画，跟原来一模一样。

    内容宽度取 max(本框宽, content 最小宽)：窄窗时 content 按最小宽铺开并平移，
    宽窗时 content 跟着本框变宽，里面的进度条 stretch 照旧。
    """

    BAR = 8          # 底部细滑块高度

    def __init__(self, parent=None):
        super().__init__(parent)
        self._content = None
        self._off = 0
        self._dragging = False
        self._drag_dx = 0
        self._drag_off = 0
        self._pan_x = None
        self.setMouseTracking(True)

    # ---------- 内容 ----------
    def set_content(self, w: QWidget):
        self._content = w
        w.setParent(self)
        w.show()
        self._relayout()

    def _max_off(self) -> int:
        if self._content is None:
            return 0
        return max(0, self._content.minimumSizeHint().width() - self.width())

    def _relayout(self):
        if self._content is None:
            return
        cw = max(self.width(), self._content.minimumSizeHint().width())
        ch = max(0, self.height() - (self.BAR if self._max_off() > 0 else 0))
        self._off = max(0, min(self._off, self._max_off()))
        self._content.setGeometry(-self._off, 0, cw, ch)
        self.update()

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        self._relayout()

    # ---------- 绘制底部滑块 ----------
    def paintEvent(self, _):
        mo = self._max_off()
        if mo <= 0:
            return
        p = QPainter(self)
        w, h = self.width(), self.height()
        y = h - self.BAR
        p.fillRect(0, y + 2, w, 4, QColor(P["card_soft"]))
        total = w + mo
        hw = max(36, int(w * w / max(1, total)))
        hx = int((w - hw) * (self._off / mo))
        hc = QColor(P["accent"])
        hc.setAlpha(170)
        p.setPen(Qt.NoPen)
        p.setBrush(hc)
        p.drawRoundedRect(hx, y + 2, hw, 4, 2, 2)

    # ---------- 交互 ----------
    def wheelEvent(self, ev):
        d = ev.angleDelta().y() or ev.angleDelta().x()
        if d and self._max_off() > 0:
            self._off = max(0, min(self._max_off(), self._off - d))
            self._relayout()
            ev.accept()
            return
        super().wheelEvent(ev)

    def mousePressEvent(self, ev):
        mo = self._max_off()
        if mo > 0:
            if ev.button() == Qt.MiddleButton:
                self._pan_x = ev.position().x()
                self._drag_off = self._off
                self.setCursor(Qt.ClosedHandCursor)
                ev.accept()
                return
            if ev.button() == Qt.LeftButton and ev.position().y() >= self.height() - self.BAR:
                # 点在底部细滑块上：按滑块命中位置直接跳，再跟着拖
                w = self.width()
                total = w + mo
                hw = max(36, int(w * w / max(1, total)))
                hx = int((w - hw) * (self._off / mo))
                x = ev.position().x()
                if hx <= x <= hx + hw:
                    self._drag_dx = x - hx
                else:                       # 点轨道：滑块中心跳到指位
                    self._drag_dx = hw / 2
                    self._off = max(0, min(mo, int((x - hw / 2) / max(1, w - hw) * mo)))
                    self._relayout()
                self._dragging = True
                self.setCursor(Qt.ClosedHandCursor)
                ev.accept()
                return
        super().mousePressEvent(ev)

    def mouseMoveEvent(self, ev):
        mo = self._max_off()
        if self._pan_x is not None:
            self._off = max(0, min(mo, int(self._drag_off - (ev.position().x() - self._pan_x))))
            self._relayout()
            ev.accept()
            return
        if self._dragging:
            w = self.width()
            hw = max(36, int(w * w / max(1, w + mo)))
            self._off = max(0, min(mo, int((ev.position().x() - self._drag_dx) /
                                          max(1, w - hw) * mo)))
            self._relayout()
            ev.accept()
            return
        if mo > 0:
            self.setCursor(Qt.PointingHandCursor if
                           ev.position().y() >= self.height() - self.BAR else Qt.ArrowCursor)
        super().mouseMoveEvent(ev)

    def mouseReleaseEvent(self, ev):
        if self._pan_x is not None or self._dragging:
            self._pan_x = None
            self._dragging = False
            self.unsetCursor()
            ev.accept()
            return
        super().mouseReleaseEvent(ev)


class Ruler(QWidget):
    """时间标尺（U1 静态绘制）"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(26)
        self.step = 96          # 每 5 秒一格
        self.px_per_sec = 19.2

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.TextAntialiasing)
        p.fillRect(self.rect(), QColor(P["ruler_bg"]))
        p.setPen(QColor(P["ruler_line"]))
        p.drawLine(0, self.height() - 1, self.width(), self.height() - 1)

        f = QFont("Microsoft YaHei UI", 8)
        p.setFont(f)
        x, sec = 0, 0
        while x < self.width():
            major = sec % 10 == 0
            p.setPen(QColor(P["ruler_line"]))
            p.drawLine(x, 14, x, 24)
            if major:
                p.setPen(QColor(P["ruler_text"]))
                m, s = divmod(sec, 60)
                p.drawText(x + 3, 12, f"{m:02d}:{s:02d}")
            x += self.step
            sec += 5


class TrackRow(QWidget):
    def __init__(self, name: str, tag: str, tag_bg: str, tag_fg: str, parent=None):
        super().__init__(parent)
        self.setFixedHeight(46)
        self.setStyleSheet(f"border-bottom:1px solid {P['tl_line']};background:transparent;")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(8, 0, 8, 0)
        lay.setSpacing(6)
        t = label(tag, "TrackTag")
        t.setAlignment(Qt.AlignCenter)
        t.setStyleSheet(
            f"background:{tag_bg};color:{tag_fg};border-radius:4px;"
            "font-size:9px;font-weight:600;min-width:24px;max-width:24px;"
            "min-height:16px;max-height:16px;"
        )
        lay.addWidget(t)
        lay.addWidget(label(name, "", ))
        lay.addStretch(1)
        lay.addWidget(label("◐", "", styleSheet=f"color:{P['text']};font-size:9px;"))


class EmptyGrid(QWidget):
    """素材栅格占位（U2/U3 换真实缩略图）"""

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 8, 12, 8)
        lay.addStretch(1)
        h = label("素材库为空 · 点上方导入，或把文件拖进来", "EmptyHint")
        h.setAlignment(Qt.AlignCenter)
        lay.addWidget(h)
        lay.addStretch(1)


class Section(QWidget):
    def __init__(self, title: str, rows: list[QWidget], parent=None):
        super().__init__(parent)
        self.setObjectName("InspectorSection")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(8)
        lay.addWidget(label(title, "SectionTitle"))
        for r in rows:
            lay.addWidget(r)


def field_row(name: str, *fields: str) -> QWidget:
    w = QWidget()
    lay = QHBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(8)
    lab = label(name, "", styleSheet=f"color:{P['text']};font-size:11px;")
    lab.setFixedWidth(44)
    lay.addWidget(lab)
    for f in fields:
        fl = label(f, "Field")
        fl.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        lay.addWidget(fl, 1)
    return w


def slider_row(name: str, value: str, pct: int) -> QWidget:
    w = QWidget()
    lay = QHBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(8)
    lab = label(name, "", styleSheet=f"color:{P['text']};font-size:11px;")
    lab.setFixedWidth(44)
    lay.addWidget(lab)
    s = QSlider(Qt.Horizontal)
    s.setRange(0, 100)
    s.setValue(pct)
    lay.addWidget(s, 1)
    val = label(value, "", styleSheet=f"color:{P['text']};font-size:11px;")
    val.setFixedWidth(38)
    val.setAlignment(Qt.AlignRight)
    lay.addWidget(val)
    return w


def _open_folder(path) -> None:
    """资源管理器打开目录（Windows 用 os.startfile，失败就算了）"""
    try:
        if sys.platform.startswith("win"):
            os.startfile(str(path))         # noqa: S606 —— 只打开本地文件夹
        else:
            import subprocess
            subprocess.Popen(["xdg-open", str(path)])
    except Exception:                       # noqa: BLE001
        pass


class _PackWorker(QThread):
    """素材包复制/压缩放后台：几十 GB 素材时不能卡住时间轴"""
    tick = Signal(int, int, str)
    done = Signal(object)
    fail = Signal(str)

    def __init__(self, project, media, root, dest, zip_after, parent=None):
        super().__init__(parent)
        self._args = (project, media, root, dest, zip_after)

    def run(self):
        from ..io import pack
        project, media, root, dest, zip_after = self._args
        try:
            res = pack.write_bundle(project, media, root, dest, zip_after=zip_after,
                                    progress=lambda i, n, l: self.tick.emit(i, n, l))
        except Exception as e:          # noqa: BLE001 —— 后台线程里任何异常都得回主线程说
            self.fail.emit(str(e))
            return
        self.done.emit(res)


class _StillWorker(QObject):
    """拖动时渲一帧 960×540 静帧（读代理），给画面跟手用

    v0.7.96：从 QThread 换成 daemon threading.Thread。
    理由：QThread 在进程退出时若还 isRunning，Qt 析构会直接 abort（0xC0000409）——
    脚本 sys.exit / 用户关窗时静帧正好在渲 ffmpeg，就会崩在收尾。
    daemon 线程随进程一起消失，不会拖住退出；cancel() 仍会先杀掉 ffmpeg。
    """
    done = Signal(int, str)     # seq, path（失败为空）

    def __init__(self, comp, project, frame, out, seq, parent=None, canvas=None):
        super().__init__(parent)
        self._args = (comp, project, frame, out, seq)
        self._canvas = canvas           # v0.7.98：草稿帧可以降分辨率渲
        self._comp = comp
        self._cancelled = False
        self._th = None

    def cancel(self):
        """关窗 / 换工程用：直接杀掉正在跑的 ffmpeg，别让线程死在管道上"""
        self._cancelled = True
        try:
            self._comp.kill_still()
        except Exception:               # noqa: BLE001
            pass

    def start(self):
        self._th = threading.Thread(target=self._run, name="pigcut-still", daemon=True)
        self._th.start()

    def isRunning(self) -> bool:
        return self._th is not None and self._th.is_alive()

    def wait(self, ms: int = 0) -> bool:
        if self._th is None:
            return True
        self._th.join(None if not ms else ms / 1000.0)
        return not self._th.is_alive()

    def terminate(self):
        self.cancel()

    def _run(self):
        comp, project, frame, out, seq = self._args
        ok = False
        if not self._cancelled:
            try:
                if self._canvas:
                    ok = comp.render_still_sync(project, frame, out,
                                                canvas=self._canvas, proxy=True)
                else:
                    ok = comp.render_still_sync(project, frame, out, proxy=True)
            except Exception:           # noqa: BLE001
                ok = False
        try:
            self.done.emit(seq, str(out) if (ok and not self._cancelled) else "")
        except Exception:               # noqa: BLE001
            pass


class _ThumbWorker(QObject):
    """v0.8.10：导入后逐张出缩略图的后台线程。

    以前 `probe.to_item()` 在主线程里把 ffprobe + ffmpeg 抽图一起做完（实测
    1920×1080 一条 619 ms），导十来个素材界面就卡住一屏。现在主线程只做
    ffprobe（约 92 ms），缩略图交给这里逐张补，出好一张回一张。
    daemon 线程：退出时不拖住进程（QThread 在 isRunning 时析构会 abort）。
    """
    ready = Signal(int, str)        # item.id, 缩略图路径（失败为空）
    done = Signal()

    def __init__(self, items, parent=None):
        super().__init__(parent)
        self._items = list(items)
        self._stop = False

    def stop(self):
        self._stop = True

    def start(self):
        threading.Thread(target=self._run, name="pigcut-thumb", daemon=True).start()

    def _run(self):
        for it in self._items:
            if self._stop:
                break
            if not getattr(it, "src", ""):
                continue
            try:
                path = str(probe.make_thumb(it.src))
            except Exception:              # noqa: BLE001 —— 一张失败不影响其余
                path = ""
            try:
                self.ready.emit(int(it.id), path)
            except Exception:              # noqa: BLE001
                continue
        try:
            self.done.emit()
        except Exception:                  # noqa: BLE001
            pass


class _TtsWorker(QThread):
    """文本朗读：系统语音合成要起子进程，放后台避免点按钮时界面僵住"""
    done = Signal(str)
    fail = Signal(str)

    def __init__(self, text, voice, speed, parent=None):
        super().__init__(parent)
        self._args = (text, voice, speed)

    def run(self):
        from ..engine import tts
        text, voice, speed = self._args
        try:
            p = tts.say(text, voice, speed)
        except Exception as e:      # noqa: BLE001 —— 后台异常必须回主线程
            self.fail.emit(str(e))
            return
        self.done.emit(str(p))


class _ProxyWarmer(QThread):
    """后台把工程里的大素材压成预览代理（不挡 UI，失败静默）"""
    tick = Signal(int, int, str)
    done = Signal(int)

    def __init__(self, sources, root, height=540, crf=26, parent=None):
        super().__init__(parent)
        self.sources = [str(s) for s in sources]
        self._root = Path(root)
        self._height = int(height)
        self._crf = int(crf)

    def run(self):
        cache = self._root / "runtime" / "cache"
        n = len(self.sources)
        made = 0
        for i, s in enumerate(self.sources, 1):
            try:
                self.tick.emit(i, n, Path(s).name)
                if proxy_mod.make(s, cache, self._height, self._crf, progress=None):
                    made += 1
            except Exception:       # noqa: BLE001
                pass
        self.done.emit(made)


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("PigHoush Cut")
        self.resize(1920, 1080)
        # v0.7.58：允许缩到 1024×640（之前被工具条/播控条的最小宽度卡在 1500+）
        self.setMinimumSize(1024, 640)
        self.qs = QSettings("PigHoush", "PigHoushCut")
        self.setStyleSheet(pal.QSS.read_text(encoding="utf-8"))
        # 快捷键方案：剪映（默认）/ FCPX；表在 app/ui/keyscheme.py
        self._scheme = keyscheme.normalize(self.qs.value("shortcut_scheme", keyscheme.DEFAULT))
        # v0.7.66 逐项改绑：{动作: [键, ...]}，存 QSettings 的 JSON 串
        self._key_over = keyscheme.load_overrides(self.qs.value("shortcut_overrides", ""))
        self._keys = keyscheme.table(self._scheme, self._key_over)
        self._scs: list = []               # 当前方案建出来的 QShortcut，切换时整组销毁
        self.setAcceptDrops(True)          # 素材可以直接拖进来
        self.last_import_errors: list[str] = []
        self.last_imported_items: list = []
        # 启动是干净的空工程（5 条空轨道、空素材库）；假数据只留给压测脚本显式 load_project
        self.project = empty_project("未命名工程")
        self._drag_before: dict[int, tuple[int, int]] = {}
        self._drag_kf: dict[int, dict] = {}     # 拖画布时若片段有关键帧：改前整条曲线快照
        self._wave_cache: dict[str, dict | None] = {}     # 音频轨波形（按 src 缓存）

        # 工程文件（OTIO JSON）
        self.proj_path: Path | None = None
        self._dirty = False

        # P4：自动保存 / 最近文件 / 崩溃恢复
        self.qs = QSettings("PigHoush", "PigHoushCut")
        self._auto_last = 0.0                 # 上次落槽的时间戳（状态栏显示用）
        self._auto_timer = QTimer(self)       # 编辑后 3 s 静默才写，避免拖片段时疯狂落盘
        self._auto_timer.setSingleShot(True)
        self._auto_timer.setInterval(3000)
        self._auto_timer.timeout.connect(self._autosave_now)
        self._auto_tick = QTimer(self)        # 长编辑（一直在改）兜底：每 30 s 一次
        self._auto_tick.setInterval(30000)
        self._auto_tick.timeout.connect(self._autosave_now)
        self._auto_tick.start()

        # P2 #24：J/K/L 播放（J 倒放走 25fps 定时器逐帧回退，K 暂停，L 正放并逐次加速）
        self._jkl_rate = 1.0
        self._jkl_last = ""              # 上一次 J/L，用于连按同键加速
        self._reverse_timer = QTimer(self)
        self._reverse_timer.setInterval(40)
        self._reverse_timer.timeout.connect(self._reverse_tick)

        # U4：整条时间轴合成预览（mpv 播一条压好的代理片）
        self._pmode = "clip"          # clip=单片段 / timeline=整条合成
        self._comp_busy = False
        self._comp_then = None
        # v0.8.18 边渲边播：第一段渲好就开播，后面的段边渲边往 mpv 播放列表里挂
        self._comp_stream = False
        self._stream_played = False
        self._stream_segs: list[dict] = []
        self._stream_pending: float | None = None   # seek 到还没渲好的位置，等它好了再跳
        self._sync_guard = False
        self.comp = Compositor(ROOT, ROOT / "runtime" / "cache", self)
        self.comp.progress.connect(self._on_comp_progress)
        self.comp.finished.connect(self._on_comp_done)
        self.comp.failed.connect(self._on_comp_fail)
        self.comp.seg_ready.connect(self._on_seg_ready)
        self.film = Filmstrip(self)      # 时间轴胶片缩略图（后台抽帧 + 落盘缓存）

        # U4：导出成片（独立 ffmpeg 实例，导出时预览照常可用）
        self.exporter = Exporter(ROOT, ROOT / "exports", self)
        self._export_busy = False
        self._export_job = "h264"
        # v0.7.39：导出队列——忙时再点导出不再被拒，按参数 + 工程快照排进去
        self._export_queue: list[dict] = []
        self._export_cur: dict | None = None   # 当前跑的队列项（工程快照用）
        # v0.7.41：导出任务面板（当前 / 排队 / 本次会话已完成），全在内存里，不落盘
        self._task_hist: list[dict] = []      # 最近的完成/失败记录，最多 20 条
        self._tasks_dlg = None
        self._export_cancelled = False        # 手动取消时别显示「导出失败」
        self._export_pct = 0
        self._pack_worker = None      # 素材包后台线程（同一时刻只允许一趟）
        self._pack_dlg = None
        self._proxy_worker = None     # 预览代理预热线程
        self._still_worker = None     # 拖动静帧线程
        self._batch_worker = None     # v0.7.25 批量导出线程
        self._batch_dlg = None
        self._batch_errors: list[str] = []
        self._tts_worker = None       # 文本朗读合成线程
        self._tts_pending = None      # (字幕片段, 文本) —— 合成完成后落 A1 用
        self._still_seq = 0
        self._still_pending = None
        self._still_final = False       # v0.7.98：待渲的那一帧要不要出终稿画质
        # v0.7.57 示波器：渲一帧 still 喂统计，节流 + 单飞
        self._scope_worker = None
        self._scope_busy = False
        self._scope_pending = False
        self._scope_seq = 0
        self._scope_rgb = None          # v0.7.66 示波器选区用的上一帧原像素
        self._scope_timer = QTimer(self)
        self._scope_timer.setSingleShot(True)
        self._scope_timer.timeout.connect(self._scope_render)
        self.exporter.progress.connect(self._on_export_progress)
        self.exporter.finished.connect(self._on_export_done)
        self.exporter.failed.connect(self._on_export_fail)

        root = QWidget()
        root.setObjectName("Root")
        self.setCentralWidget(root)
        root_lay = QVBoxLayout(root)
        root_lay.setContentsMargins(0, 0, 0, 0)
        root_lay.setSpacing(0)

        root_lay.addWidget(self._top_bar())
        root_lay.addWidget(self._body(), 1)
        # v0.9：时间轴也是一张卡片，和上面三栏对齐同一条 12px 页边
        root_lay.addWidget(self._wrap_card(self._timeline(), 12, 0, 12, 10))
        root_lay.addWidget(self._status())
        # 启动自检崩溃残留：等窗口画完再弹，避免空白底上蹦对话框
        # （离屏截图 / 冒烟跑批用 PIGCUT_NO_RECOVER=1 跳过，别被上一轮的槽打断）
        if not os.environ.get("PIGCUT_NO_RECOVER"):
            QTimer.singleShot(120, self._check_recovery)

    # ---------- 顶栏 ----------
    def _top_bar(self) -> QWidget:
        bar = QWidget()
        bar.setObjectName("TopBar")
        bar.setFixedHeight(52)
        lay = QHBoxLayout(bar)
        lay.setContentsMargins(18, 0, 18, 0)
        lay.setSpacing(10)

        mark = QLabel()
        mark.setObjectName("LogoMark")
        pm = QPixmap(str(pal.LOGO)).scaled(34, 34, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        mark.setPixmap(pm)
        mark.setFixedSize(34, 34)
        mark.setAlignment(Qt.AlignCenter)
        lay.addWidget(mark)
        self._logo_mark = mark

        brand = QVBoxLayout()
        brand.setSpacing(0)
        brand.addWidget(label("PigHoush Cut", "BrandName"))
        brand.addWidget(label("LOCAL NLE", "BrandSub"))
        lay.addLayout(brand)
        lay.addSpacing(16)

        self.proj_name = label("未命名工程", "ProjectName")
        lay.addWidget(self.proj_name)
        self.save_state = label("● 已保存", "SaveState")
        lay.addWidget(self.save_state)
        lay.addStretch(1)

        # v0.7.28：撤销/重做/刀片/多选/联动/删除/搜索已统一移到时间轴工具条中部，
        # 顶栏只留工程信息与右侧导出入口，避免同一功能两处入口。

        self.proxy_badge = label("代理 —/—", "Badge")
        lay.addWidget(self.proxy_badge)
        self.queue_btn = QPushButton("任务 0")
        # v0.7.41：原来只是一个静态「队列 0」标签，现在点开就是导出任务面板
        self.queue_btn.setObjectName("QueueBtn")
        self.queue_btn.setToolTip("导出任务：当前进度 / 排队 / 本次会话已完成")
        self.queue_btn.setProperty("busy", "false")
        self.queue_btn.clicked.connect(self.open_export_tasks)
        lay.addWidget(self.queue_btn)
        filebtn = QPushButton("文件")
        filebtn.setObjectName("FileBtn")            # 次级胶囊，别和「导出」抢主次
        fmenu = QMenu(filebtn)
        self._file_menu = fmenu
        fmenu.addAction("新建工程").triggered.connect(lambda: self.new_project())
        fmenu.addAction("打开工程…").triggered.connect(lambda: self.open_project())
        self._recent_menu = fmenu.addMenu("最近打开")
        self._recent_menu.aboutToShow.connect(self._rebuild_recent)
        self._recent_menu.triggered.connect(self._on_recent)
        fmenu.addSeparator()
        fmenu.addAction("保存").triggered.connect(lambda: self.save_project())
        fmenu.addAction("另存为…").triggered.connect(lambda: self.save_project(as_new=True))
        fmenu.addAction("工程设置…").triggered.connect(self._open_project_settings)
        fmenu.addAction("导出素材包…").triggered.connect(lambda: self.export_bundle())
        fmenu.addAction("批量导出工程…").triggered.connect(self._open_batch_export)
        fmenu.addAction("清空导出队列").triggered.connect(self._clear_export_queue)
        # v0.7.40 画面比例 + 背景填充（对齐剪映「画面」）
        self._canvas_menu = fmenu.addMenu("画面比例")
        for cname, cw, ch in CANVAS_PRESETS:
            act = self._canvas_menu.addAction(f"{cname}（{cw}×{ch}）")
            act.setData((cw, ch))
            act.setCheckable(True)
            act.triggered.connect(lambda _=False, w=cw, h=ch: self.set_canvas(w, h))
        self._canvas_menu.addSeparator()
        self._canvas_menu.addAction("自定义…").triggered.connect(self._open_canvas_custom)
        self._canvas_menu.aboutToShow.connect(self._sync_canvas_menu)
        self._bg_menu = fmenu.addMenu("背景填充")
        for bname, bkind in BG_FILLS:
            act = self._bg_menu.addAction(bname)
            act.setData(bkind)
            act.setCheckable(True)
            act.triggered.connect(lambda _=False, k=bkind: self.set_bg_fill(k))
        self._bg_menu.addSeparator()
        self._bg_menu.addAction("背景颜色…").triggered.connect(self._open_bg_color)
        self._bg_menu.addAction("模糊强度…").triggered.connect(self._open_bg_blur)
        self._bg_menu.aboutToShow.connect(self._sync_bg_menu)
        self._proxy_act = fmenu.addAction("预览使用代理（大素材提速）")
        self._proxy_act.setCheckable(True)
        self._proxy_act.setChecked(True)
        self._proxy_act.toggled.connect(self._set_proxy_enabled)
        fmenu.addAction("代理规格…").triggered.connect(self._open_proxy_settings)
        fmenu.addAction("重建预览代理…").triggered.connect(lambda: self._warm_proxies(force=True))
        fmenu.addSeparator()
        self._cache_act = fmenu.addAction("清理缓存…")
        self._cache_act.triggered.connect(self._open_cache_clean)
        fmenu.addSeparator()
        tm = fmenu.addMenu("界面主题")
        self._theme_menu = tm
        for key, tname in pal.theme_names():
            act = tm.addAction(tname)
            act.setCheckable(True)
            act.setChecked(pal.THEME == key)
            act.triggered.connect(lambda _=False, k=key: self._set_theme(k))
        fmenu.addAction("字幕样式…").triggered.connect(self._open_caption_style)
        fmenu.addAction("字幕查找替换…").triggered.connect(self._open_caption_find)
        # v0.7.92 字幕说话人分离（本地音色聚类，不联网）
        spmenu = fmenu.addMenu("字幕说话人分离")
        for _n, _lab in ((0, "自动判断人数"), (2, "分成 2 个人"),
                         (3, "分成 3 个人"), (4, "分成 4 个人")):
            spmenu.addAction(_lab).triggered.connect(
                lambda _=False, k=_n: self._separate_speakers(k))
        self._scheme_menu = fmenu.addMenu("快捷键方案")
        for name in keyscheme.NAMES:
            act = self._scheme_menu.addAction(name)
            act.setData(name)
            act.setCheckable(True)
            act.setChecked(name == self._scheme)
            act.triggered.connect(lambda _=False, n=name: self.set_shortcut_scheme(n))
        fmenu.addAction("搜索功能…（F1）").triggered.connect(self._open_palette)
        fmenu.addAction("快捷键一览（Shift+F1）").triggered.connect(self._show_shortcuts)
        fmenu.addAction("快捷键设置…（逐项改键）").triggered.connect(self._open_key_bindings)
        fmenu.addSeparator()
        # v0.8.43：把接口服务挂进 GUI —— 面板起服务，AI 改的就是手上这份工程
        fmenu.addAction("AI 接口服务…（MCP / HTTP）").triggered.connect(self._open_api_panel)
        # v0.8.51：查新版 → 下载 → 覆盖 → 重启，一条路走完，不用再去 GitHub 手动找包
        fmenu.addAction("检查更新…").triggered.connect(self._open_update)
        # v0.8.6：以前界面上看不到版本号，出问题时没法报「你用的是哪一版」
        fmenu.addAction("关于 PigHoush Cut…").triggered.connect(self._show_about)
        fmenu.aboutToShow.connect(self._refresh_cache_badge)
        filebtn.setMenu(fmenu)
        self.file_btn = filebtn
        self._file_menu = fmenu
        lay.addWidget(filebtn)
        exp = QPushButton("导出")            # 菜单自带箭头，文字里不再叠一个 ▾
        exp.setObjectName("ExportBtn")
        menu = QMenu(exp)
        for job, (title, _prof) in PROFILES.items():
            act = menu.addAction(title)
            act.setData(job)
        menu.addAction("导出设置…").triggered.connect(self._open_export_settings)
        menu.addSeparator()
        menu.addAction("打开导出目录").triggered.connect(self._open_exports)
        menu.triggered.connect(self._on_export_menu)
        exp.setMenu(menu)
        self.exp_btn = exp
        lay.addWidget(exp)
        # v0.8.34：顶栏右侧四件统一 32px 高、16px 圆角。
        # 之前「代理」是 QLabel（垂直策略可拉伸），被 QHBoxLayout 拉满成 52px 高，
        # 比旁边三个按钮大一圈；QSS 只写了 min-height 没封顶，光改样式治不住，
        # 必须在代码里把四个控件的高度锁成同一个值。
        for _w in (self.proxy_badge, self.queue_btn, filebtn, exp):
            _w.setFixedHeight(32)
            _w.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        self._mark_dirty(False)
        return bar

    # ---------- 主体 ----------
    @staticmethod
    def _wrap_card(w: QWidget, l: int = 0, t: int = 0, r: int = 0, b: int = 0,
                   pad: int = 0) -> QWidget:
        """把一块面板包成圆角卡片（v0.9 视觉改造第二批）。

        做法：外层 QWidget 只负责留白，内层 QFrame#Card 负责底色/1px 描边/12px 圆角。
        面板本体在 QSS 里改成透明，否则它自己的方角会把卡片圆角盖住。
        pad 是卡片内侧再收一圈的边距，让内容不要贴到描边上。
        """
        wrap = QWidget()
        wl = QVBoxLayout(wrap)
        wl.setContentsMargins(l, t, r, b)
        wl.setSpacing(0)
        card = QFrame()
        card.setObjectName("Card")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(pad, pad, pad, pad)
        cl.setSpacing(0)
        cl.addWidget(w)
        wl.addWidget(card)
        return wrap

    def _body(self) -> QWidget:
        """三栏 + 两条可拖分隔（v0.8.21）。

        以前素材栏 288、检查器 322 都写死在面板里，窄屏时中间预览被挤，宽屏时
        两边又一直很窄。换成 QSplitter 后随手能拖，宽度存 QSettings，下次开就原样。
        v0.9：三栏各包一张卡片，页边 12、栏间 12，分隔条做成透明空隙。
        """
        body = QWidget()
        lay = QHBoxLayout(body)
        lay.setContentsMargins(12, 8, 12, 4)
        lay.setSpacing(0)
        self.split = QSplitter(Qt.Horizontal)
        self.split.setObjectName("BodySplit")
        self.split.setChildrenCollapsible(False)
        self.split.setHandleWidth(12)
        self.split.addWidget(self._wrap_card(self._left_panel(), pad=6))
        self.split.addWidget(self._wrap_card(self._center_panel()))
        self.split.addWidget(self._wrap_card(self._right_panel(), pad=6))
        self.split.setStretchFactor(0, 0)
        self.split.setStretchFactor(1, 1)      # 只有中间那栏跟着窗口长
        self.split.setStretchFactor(2, 0)
        self.split.setSizes(self._split_sizes())
        self.split.splitterMoved.connect(self._on_split_moved)
        lay.addWidget(self.split)
        return body

    def _split_sizes(self) -> list[int]:
        """三栏初始宽度：优先用上次拖出来的（QSettings），否则 288 / 余下 / 322。"""
        st = QSettings("PigHoush", "PigHoushCut")
        try:
            left = int(st.value("ui/split_left", 288))
            right = int(st.value("ui/split_right", 322))
        except (TypeError, ValueError):
            left, right = 288, 322
        left = max(220, min(520, left))
        right = max(280, min(560, right))
        total = max(1200, self.width() or 1680)
        mid = max(420, total - left - right)
        return [left, mid, right]

    def _on_split_moved(self, _pos: int, _idx: int):
        # 拖动过程不写盘，松手 400ms 后再存（避免一路刷 QSettings）
        t = getattr(self, "_split_save_timer", None)
        if t is None:
            t = QTimer(self)
            t.setSingleShot(True)
            t.timeout.connect(self._save_split_sizes)
            self._split_save_timer = t
        t.start(400)

    def _save_split_sizes(self):
        if not hasattr(self, "split"):
            return
        sizes = self.split.sizes()
        if len(sizes) < 3:
            return
        st = QSettings("PigHoush", "PigHoushCut")
        st.setValue("ui/split_left", int(sizes[0]))
        st.setValue("ui/split_right", int(sizes[2]))

    def _wave_for(self, clip) -> dict | None:
        """时间轴音频轨波形：第一次取盘（ffmpeg 解 PCM + 缓存），之后走内存"""
        src = getattr(clip, "src", "")
        if not src:
            return None
        key = str(src)
        if key in self._wave_cache:
            return self._wave_cache[key]
        data = None
        try:
            peaks = probe.make_wave(src)
            total = max(1, int(probe.probe(src).dur))
            data = {"peaks": peaks, "total": total}
        except Exception:
            data = None
        self._wave_cache[key] = data       # 失败也缓存，别每次重绘都去跑 ffmpeg
        return data

    def _src_has_audio(self, src: str):
        """源文件有没有音轨：True / False / None(素材库里查不到，按未知放行)。
        只读素材库已经探测好（导入时 ffprobe 过）的 has_audio，不额外起进程。"""
        if not src:
            return None
        try:
            want = os.path.normcase(os.path.normpath(str(src)))
        except Exception:
            want = str(src)
        for it in getattr(self.media_lib, "items", []) or []:
            try:
                got = os.path.normcase(os.path.normpath(str(it.src)))
            except Exception:
                got = str(it.src)
            if got == want:
                return bool(getattr(it, "has_audio", False))
        return None

    # ---------- 手动标记点（v0.7.13 · P2 #21）----------
    def _push_markers(self, before: list, after: list, label: str = "标记点",
                      tag: str = ""):
        after = [dict(m) for m in after]
        after.sort(key=lambda x: int(x.get("frame", 0)))
        self.view.undo_stack.push(SetMarkers(project=self.project,
                                              before=[dict(m) for m in before],
                                              after=after, tag=tag))
        self._mark_dirty(True)
        self.view.update()

    def _add_marker(self, name: str = ""):
        """在播放头加标记；同一帧已有就跳过去，不再叠旗"""
        frame = int(self.view.playhead)
        before = [dict(m) for m in self.project.markers]
        m = add_marker(self.project, frame, name)
        if len(self.project.markers) == len(before):     # 已存在
            self.view._set_playhead(int(m["frame"]))
            self._on_status(f"这一帧已有标记 · {m['name']} · {fmt_tc(int(m['frame']))}")
            return
        self._push_markers(before, self.project.markers, "新增标记点")
        self._on_status(f"标记点 {m['name']} · {fmt_tc(int(m['frame']))} · 可拖动 / 右键改名")

    def _marker_menu(self, frame: int, gpos):
        """标尺上右键标记点：跳转 / 重命名 / 删除"""
        menu = self._build_marker_menu(frame)
        if menu is not None:
            menu.exec(gpos)

    def _build_marker_menu(self, frame: int):
        m = marker_at(self.project, frame, tol=8)
        if m is None:
            return None
        menu = QMenu(self)
        menu.addAction(f"跳到 {fmt_tc(int(m['frame']))}").triggered.connect(
            lambda: self.view._set_playhead(int(m["frame"])))
        menu.addAction("重命名…").triggered.connect(lambda: self._rename_marker(int(m["frame"])))
        menu.addSeparator()
        menu.addAction("删除标记").triggered.connect(lambda: self._delete_marker(int(m["frame"])))
        return menu

    def _rename_marker(self, frame: int):
        m = marker_at(self.project, frame, tol=8)
        if m is None:
            return
        old = str(m.get("name", "标记"))
        text, ok = QInputDialog.getText(self, "重命名标记点", "名称：", text=old)
        if not ok:
            return
        text = (text or "").strip()
        if not text:
            self._on_status("标记名不能为空")
            return
        if text == old:
            return
        before = [dict(x) for x in self.project.markers]
        m["name"] = text
        self._push_markers(before, self.project.markers, "标记改名")
        self._on_status(f"标记点改名为「{text}」")

    def _delete_marker(self, frame: int):
        m = marker_at(self.project, frame, tol=8)
        if m is None:
            return
        before = [dict(x) for x in self.project.markers]
        self.project.markers = [x for x in self.project.markers if x is not m]
        self._push_markers(before, self.project.markers, "删除标记点")
        self._on_status(f"已删除标记「{m.get('name', '')}」· 可撤销")

    def _on_markers_edited(self, before: list, after: list, label: str):
        """时间轴上拖动标记点松手 → 整份快照进撤销"""
        self._push_markers(before, after, label)
        self._on_status(f"{label} · {len(after)} 个")

    # ---------- v0.7.61 智能踩点（P1 #5 · 对齐剪映「自动踩点」）----------
    def _beats_clip(self):
        """踩点目标：选中的音频片段 → 播放头所在的 BGM / 人声 → 第一条音频。

        剪映是「选中音频再点自动踩点」，这里放宽一点，省得每次先去点一下。
        """
        c = self._sel_clip(("bgm", "voice"))
        if c is not None:
            return c
        f = int(self.view.playhead)
        for kind in ("bgm", "voice"):
            for cl in self.project.all_clips():
                if cl.track == kind and cl.start <= f < cl.start + max(1, cl.dur):
                    return cl
        pool = [cl for cl in self.project.all_clips() if cl.track in ("bgm", "voice")]
        return pool[0] if pool else None

    def _auto_beats(self):
        from .beat_dialog import BeatDialog
        clip = self._beats_clip()
        if clip is None or not clip.src:
            self._on_status("自动踩点 · 先在时间轴上选中一条音频片段（BGM 或人声）")
            return
        w = getattr(self, "_beat_job", None)
        if w is not None and w.isRunning():
            self._on_status("自动踩点 · 上一次还在分析，稍等一下")
            return
        dlg = BeatDialog(self, clip, self._fps_now())
        if dlg.exec() != QDialog.Accepted or not dlg.result_state:
            return
        opt = dict(dlg.result_state)
        cid = int(clip.id)
        if opt.get("mode") == "grid":
            # 按 BPM 铺等间隔：不算音频，按时间轴帧直接排（BPM 指时间轴上的速度）
            frames = self._beats_frames_grid(clip, opt)
            if not frames:
                self._on_status("按 BPM 踩点 · 这段太短或 BPM 太高，没落下任何点")
                return
            self._beats_apply(cid, frames, opt, float(opt.get("bpm") or 0), tag="按 BPM 踩点")
            return
        job = onset_mod.BeatWorker(clip.src, opt["sens"], opt["gap"], opt["count"])
        job.done.connect(lambda res: self._beats_done(cid, res, opt))
        job.fail.connect(self._beats_fail)
        self._beat_job = job
        self._on_status(f"自动踩点 · 正在读 {Path(clip.src).name} 的重音 …")
        job.start()

    def _beats_frames_grid(self, clip, opt: dict) -> list[int]:
        """按 BPM 在片段时间轴上铺等间隔点，返回时间轴绝对帧（升序、不含末尾）。

        BPM 按时间轴速度算：变速片段铺出来的点也紧跟画面节奏，不受源时长影响。
        """
        fps = max(1, self._fps_now())
        bpm = max(1.0, float(opt.get("bpm") or 0.0))
        step = 60.0 / bpm
        off = max(0.0, float(opt.get("offset") or 0.0))
        dur = max(1, int(clip.dur))
        base = int(clip.start or 0)
        cap = int(opt.get("count") or 0) or onset_mod.COUNT_MAX
        rel: list[int] = []
        k = 0
        while len(rel) < cap:
            f = int(round((off + k * step) * fps))
            if f >= dur:
                break
            if f > (rel[-1] if rel else -1):
                rel.append(f)
            k += 1
            if k > 20000:               # 兜底：BPM 被设得过小时别死循环
                break
        return [base + f for f in rel]

    def _beats_fail(self, msg: str):
        self._on_status(f"自动踩点失败：{msg}")

    def _beats_done(self, cid: int, res: dict, opt: dict):
        clip = next((c for c in self.project.all_clips() if int(c.id) == cid), None)
        if clip is None:
            self._on_status("自动踩点 · 目标片段已被删除，结果丢弃")
            return
        frames = onset_mod.to_timeline(res.get("beats") or [], clip, self._fps_now())
        if not frames:
            self._on_status("自动踩点 · 这段没找到可用重音，把灵敏度往右推一点再试")
            return
        self._beats_apply(cid, frames, opt, float(res.get("bpm") or 0))

    def _beats_apply(self, cid: int, frames: list[int], opt: dict, bpm: float,
                     tag: str = "自动踩点"):
        """把片段内相对帧落成标记；整批压一条撤销（清旧标记也算在这一条里）"""
        clip = next((c for c in self.project.all_clips() if int(c.id) == cid), None)
        if clip is None:
            self._on_status("自动踩点 · 目标片段已被删除，结果丢弃")
            return
        before = [dict(m) for m in self.project.markers]
        if opt.get("clear"):
            self.project.markers = []
        added = 0
        for i, f in enumerate(frames, start=1):
            if marker_at(self.project, f, tol=1) is not None:
                continue
            add_marker(self.project, f, f"点 {i}")
            added += 1
        if not added:
            self.project.markers = before          # clear 不该因为「没新增」而被落实
            self._on_status("自动踩点 · 这些位置已经有标记了，先清掉旧标记再试")
            return
        self._push_markers(before, self.project.markers, tag, tag=tag)
        tail = f" · 约 {bpm:.0f} BPM" if bpm else ""
        self._on_status(f"{tag} · {added} 个标记{tail} · 标记可拖动 / 右键改名 / Ctrl+Z 撤销")

    def _on_marks_changed(self):
        """入点 / 出点变了：标脏 + 状态栏报区间，导出会按它裁"""
        self._mark_dirty(True)
        if self.project.has_marks():
            a, b = self.project.span()
            self._on_status(f"导出区间 {fmt_tc(a)} – {fmt_tc(b)} · {(b - a) / max(1, self.project.fps):.2f}s")
        else:
            self._on_status("未设入点 / 出点 · 导出整条")

    def _delete_selected_ui(self):
        n = self.view.delete_selected()
        self._on_status(f"已删除 {n} 段" if n else "没有选中片段，先点一段")
        if n:
            self._reload_timeline_after_edit()

    def _focus_search(self):
        self.search_edit.setFocus()
        self.search_edit.selectAll()
        self._on_status("搜索：素材名 / 标签 / 台词")

    def _set_multi(self, on: bool):
        self.view.multi_select = bool(on)
        self._on_status("多选模式 · 点击累加选中" if on else "单选模式 · 点击只选一段")

    def _set_link(self, on: bool):
        self.view.link_enabled = bool(on)
        self._on_status("音画联动 · 开" if on else "音画联动 · 关（可单独移动画面/音频）")

    def _on_undo_enabled(self, can_undo: bool, can_redo: bool):
        if hasattr(self, "tb_undo"):
            self.tb_undo.setEnabled(bool(can_undo))
            self.tb_redo.setEnabled(bool(can_redo))

    def _sync_project_fps(self, *_):
        """撤销/重做工程帧率命令后，把视图与时间码跟着工程走。"""
        fps = self._fps_now()
        if int(getattr(self.view, "fps", 0) or 0) != fps:
            self.view.fps = fps
            self.view.playhead = min(self.view.playhead, self.project.duration)
            self._update_fps_labels()
            self._on_playhead(self.view.playhead, self.project.duration)
            self.view.update()

    def _switch_tab(self, kind: str):
        """左栏页签：媒体 / 音频走素材栅格，文字 / 特效 / 转场走模板库，音乐走音效库"""
        if kind == "sound":
            self.lib_stack.setCurrentIndex(2)
            self.import_btn.parentWidget().setVisible(False)
            if hasattr(self, "media_tools"):
                self.media_tools.setVisible(False)
            if hasattr(self, "view_mode_note"):
                self.view_mode_note.setVisible(False)
            self.sound_lib.set_query(self.search_edit.text())
            self.search_edit.setPlaceholderText("搜索音乐 / 音效…")
            if hasattr(self, "sound_lib"):
                self.sound_lib.stop()
            self._on_sound_count(len(self.sound_lib._rows))
            return
        if getattr(self, "sound_lib", None) is not None:
            self.sound_lib.stop()
        self.import_btn.parentWidget().setVisible(True)
        if hasattr(self, "media_tools"):
            self.media_tools.setVisible(kind in ("media", "audio"))
        if hasattr(self, "view_mode_note"):
            self.view_mode_note.setVisible(True)
        if kind in BY_KIND:
            self.lib_stack.setCurrentIndex(1)
            self.tmpl_lib.set_kind(kind)
            self.tmpl_lib.set_query(self.search_edit.text())
            self.search_edit.setPlaceholderText("搜索模板…")
            self._on_tmpl_count(len(self.tmpl_lib._cards))
        else:
            self.lib_stack.setCurrentIndex(0)
            self.media_lib.set_filter(kind)
            self.search_edit.setPlaceholderText("搜索素材、标签、台词…")
            self._on_media_count(len(self.media_lib._cards))

    def _on_tmpl_count(self, n: int):
        """页脚跟着当前页签说话：模板页不显示素材数"""
        if hasattr(self, "foot_note") and self.lib_stack.currentIndex() == 1:
            self.foot_note.setText(
                f"{n} 个{KIND_NAMES.get(self.tmpl_lib.kind, '')}模板 · 点一下即套用")

    def _on_sound_count(self, n: int):
        if hasattr(self, "foot_note") and self.lib_stack.currentIndex() == 2:
            self.foot_note.setText(f"{n} 条音乐 / 音效 · 点行试听，＋ 入轨")

    def _search_changed(self, text: str):
        """搜索框同时作用于素材库和模板库，切页签时不丢关键词"""
        self.media_lib.set_query(text)
        if hasattr(self, "tmpl_lib"):
            self.tmpl_lib.set_query(text)
        if getattr(self, "sound_lib", None) is not None:
            self.sound_lib.set_query(text)

    def _left_panel(self) -> QWidget:
        p = QWidget()
        p.setObjectName("LeftPanel")
        # v0.8.21：宽度改由中间那条 QSplitter 管（可拖），这里只给上下限
        p.setMinimumWidth(220)
        p.setMaximumWidth(520)
        lay = QVBoxLayout(p)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        tabs = QWidget()
        tl = QHBoxLayout(tabs)
        tl.setContentsMargins(10, 10, 10, 0)
        tl.setSpacing(2)
        grp = QButtonGroup(tabs)
        kinds = ["media", "audio", "text", "fx", "trans", "sound"]
        for i, name in enumerate(["媒体", "音频", "文字", "特效", "转场", "音乐"]):
            b = QPushButton(name)
            b.setObjectName("TabBtn")
            b.setCheckable(True)
            b.setChecked(i == 0)
            grp.addButton(b)
            b.clicked.connect(lambda _=False, k=kinds[i]: self._switch_tab(k))
            tl.addWidget(b)
        tl.addStretch(1)
        lay.addWidget(tabs)

        search = QLineEdit()
        search.setObjectName("Search")
        search.setPlaceholderText("搜索素材、标签、台词…")
        search.textChanged.connect(self._search_changed)
        self.search_edit = search
        wrap = QWidget()
        wl = QHBoxLayout(wrap)
        wl.setContentsMargins(12, 10, 12, 10)
        wl.addWidget(search)
        lay.addWidget(wrap)

        # v0.9：导入区改成设计图那种大卡片（虚线边 + 大加号 + 两行说明），
        # 原来是 40px 高的一条按钮，和高低错落的素材卡完全不成比例。
        dz = QFrame()
        dz.setObjectName("DropZone")
        dz.setFixedHeight(150)
        dz.setCursor(Qt.PointingHandCursor)
        dz.setToolTip("导入媒体：视频 / 音频 / 图片 / 字幕（也可以直接把文件拖进窗口）")
        dl = QVBoxLayout(dz)
        dl.setContentsMargins(12, 20, 12, 20)
        dl.setSpacing(8)
        _plus = label("＋", "DropPlus")
        _plus.setAlignment(Qt.AlignCenter)
        dl.addWidget(_plus)
        _cap = label("导入媒体 / 拖拽到此处", "DropCap")
        _cap.setAlignment(Qt.AlignCenter)
        dl.addWidget(_cap)
        _sub = label("视频 · 音频 · 图片 · 字幕", "DropSub")
        _sub.setAlignment(Qt.AlignCenter)
        dl.addWidget(_sub)
        dz.mousePressEvent = lambda _e: self._import_media()
        self.import_btn = dz
        iw = QWidget()
        il = QHBoxLayout(iw)
        il.setContentsMargins(12, 0, 12, 10)
        il.addWidget(dz)
        lay.addWidget(iw)

        # 素材库工具行（v0.7.62）：排序 / 只看收藏 / 分组，对齐剪映素材区的排序与收藏夹
        tools = QWidget()
        tl2 = QHBoxLayout(tools)
        tl2.setContentsMargins(12, 0, 12, 8)
        tl2.setSpacing(6)
        self.sort_box = QComboBox()
        self.sort_box.setObjectName("InspCombo")
        self.sort_box.setFixedWidth(104)
        self.sort_box.setToolTip("素材排序")
        for _key, _label in SORTS:          # 变量名别叫 label：同作用域里有 label() 辅助函数
            self.sort_box.addItem(_label, _key)
        self.sort_box.currentIndexChanged.connect(self._on_media_sort)
        tl2.addWidget(self.sort_box)
        self.fav_btn = QPushButton("☆")
        self.fav_btn.setObjectName("GhostBtn")
        self.fav_btn.setCheckable(True)
        self.fav_btn.setFixedWidth(26)
        self.fav_btn.setToolTip("只看收藏的素材")
        self.fav_btn.toggled.connect(self._on_media_fav_filter)
        tl2.addWidget(self.fav_btn)
        self.group_box = QComboBox()
        self.group_box.setObjectName("InspCombo")
        self.group_box.setMinimumWidth(88)
        self.group_box.setMaximumWidth(140)
        self.group_box.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.group_box.setToolTip("按文件夹筛选（右键卡片可改文件夹；父级含所有子级）")
        self.group_box.currentIndexChanged.connect(self._on_media_group)
        tl2.addWidget(self.group_box, 1)
        # v0.7.88 收藏夹：导出 / 导入 + 新建文件夹（收进「⋯」菜单，省工具行宽度）
        self.basket_btn = QPushButton("⋯")
        self.basket_btn.setObjectName("GhostBtn")
        self.basket_btn.setFixedWidth(32)
        self.basket_btn.setToolTip("文件夹 / 收藏夹：新建、导出、导入")
        self.basket_btn.clicked.connect(self._on_basket_menu)
        tl2.addWidget(self.basket_btn)
        self.media_tools = tools
        lay.addWidget(tools)

        self.media_lib = MediaLibrary([])
        self.media_lib.insertRequested.connect(self._insert_media)
        self.media_lib.textNewRequested.connect(self._add_text)
        self.media_lib.countChanged.connect(self._on_media_count)
        self.media_lib.selectChanged.connect(self._on_media_select)
        self.media_lib.mediaDragMove.connect(self._on_media_drag_move)
        self.media_lib.mediaDragDrop.connect(self._on_media_drag_drop)
        self.media_lib.favChanged.connect(self._on_media_fav_changed)
        self.media_lib.removeRequested.connect(self._on_media_remove)

        self.tmpl_lib = TemplateLibrary()
        self.tmpl_lib.applyRequested.connect(self._apply_template)
        self.tmpl_lib.countChanged.connect(self._on_tmpl_count)

        self.sound_lib = SoundLibrary()
        self.sound_lib.insertRequested.connect(self._insert_sound)
        self.sound_lib.countChanged.connect(self._on_sound_count)

        self.lib_stack = QStackedWidget()
        self.lib_stack.addWidget(self.media_lib)      # 0 素材 / 音频
        self.lib_stack.addWidget(self.tmpl_lib)       # 1 文字 / 特效 / 转场
        self.lib_stack.addWidget(self.sound_lib)      # 2 音乐 / 音效
        lay.addWidget(self.lib_stack, 1)

        foot = QWidget()
        foot.setObjectName("LeftFoot")
        fl = QHBoxLayout(foot)
        fl.setContentsMargins(12, 0, 12, 0)
        self.foot_note = label("", "FootNote")
        fl.addWidget(self.foot_note)
        fl.addStretch(1)
        self.view_mode_note = label("网格 / 列表", "FootNote")
        fl.addWidget(self.view_mode_note)
        foot.setFixedHeight(30)
        lay.addWidget(foot)
        self._on_media_count(len(self.media_lib._cards))   # 初始化脚注计数
        self._refresh_media_groups()
        return p

    # ---------- 素材库回调 ----------
    def _import_media(self, paths=None) -> int:
        """真实导入：ffprobe 读时长/尺寸（缩略图丢后台线程补，见 _gen_thumbs_async）"""
        if paths is None:
            paths, _ = QFileDialog.getOpenFileNames(
                self, "导入媒体", str(Path.home()),
                "媒体素材 (*.mp4 *.mov *.mkv *.avi *.webm *.m4a *.mp3 *.wav "
                "*.aac *.flac *.jpg *.jpeg *.png *.webp);;所有文件 *")
        if not paths:
            return 0
        base = max((it.id for it in self.media_lib.items), default=0)
        items, errs = [], []
        # v0.8.10：只探测、不出图（92 ms/个），界面立刻有卡片；缩略图后台逐张换
        for p in paths:
            pp = Path(p)
            try:
                if pp.is_dir():
                    items += probe.scan_folder(pp, base + len(items) + 1, recursion=True,
                                              want_thumb=False)
                else:
                    items.append(probe.to_item(pp, base + len(items) + 1, want_thumb=False))
            except ValueError as e:
                errs.append(str(e))
        self.last_import_errors = errs
        self.last_imported_items = list(items)
        if items:
            self.media_lib.add_items(items)
            self._refresh_media_groups()
            self.lib_stack.setCurrentIndex(0)
            self._on_media_count(len(self.media_lib._cards))
            self._on_status(f"导入 {len(items)} 个素材"
                            + (f" · {len(errs)} 个跳过" if errs else ""))
            self._gen_thumbs_async(items)
        elif errs:
            self._on_status(f"导入失败 · {errs[0]}")
        if errs:
            QMessageBox.warning(self, "部分素材没导入", "\n".join(errs[:6]))
        return len(items)

    def _gen_thumbs_async(self, items):
        """后台逐张出缩略图；好一张回填一张，卡片先显示占位。"""
        # 上一批还没跑完就先停掉，避免多线程同时 ffmpeg 抢磁盘
        old = getattr(self, "_thumb_worker", None)
        if old is not None:
            try:
                old.stop()
            except Exception:                  # noqa: BLE001
                pass
        w = _ThumbWorker(items, self)
        w.ready.connect(self._on_thumb_ready)
        w.done.connect(self._on_thumbs_done)
        self._thumb_worker = w
        self._thumb_total = len(items)
        self._thumb_back = len(items)
        w.start()

    def _on_thumb_ready(self, item_id: int, path: str):
        self._thumb_back = max(0, getattr(self, "_thumb_back", 0) - 1)
        if not path:
            return
        it = next((x for x in self.media_lib.items if int(x.id) == int(item_id)), None)
        if it is None:
            return
        card = next((c for c in self.media_lib._cards if c.item is it), None)
        if card is not None:
            card.set_thumb(path)
        else:
            it.thumb = Path(path)          # 被筛选藏起来的卡：等 rebuild 时自然生效

    def _on_thumbs_done(self):
        n = getattr(self, "_thumb_total", 0)
        if n:
            self._on_status(f"{n} 个素材缩略图已就绪")

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()
            return
        super().dragEnterEvent(e)

    def dragMoveEvent(self, e):
        """外部文件拖入：时间轴内就画落位虚影，贴边自动滚（和素材卡拖拽一致）。"""
        if not e.mimeData().hasUrls():
            super().dragMoveEvent(e)
            return
        e.acceptProposedAction()
        if not (hasattr(self, "view") and self.view.isVisible()):
            return
        p = self.view.mapFrom(self, e.position().toPoint())
        if not self.view.rect().contains(p):
            self.view.clear_drop_preview()
            self._stop_ext_drag()
            return
        urls = [u for u in e.mimeData().urls() if u.isLocalFile()]
        name = os.path.basename(urls[0].toLocalFile()) if urls else ""
        kind = "audio" if os.path.splitext(name)[1].lower() in (
            ".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg") else "video"
        # 记下最后位置：贴着边缘不动时，由定时器继续滚（QDrag 不再发 move）
        self._ext_drag_info = (e.position().toPoint(), name, kind)
        self._ext_drag_timer_start()
        if self.view.nudge_scroll(p.x()):
            p = self.view.mapFrom(self, e.position().toPoint())
        self.view.preview_external_at(p, name=name, dur=0, kind=kind)

    # ---------- 外部拖放的持续横滚（鼠标贴边不动也滚） ----------
    def _ext_drag_timer_start(self):
        t = getattr(self, "_ext_drag_timer", None)
        if t is None:
            t = QTimer(self)
            t.setInterval(40)
            t.timeout.connect(self._ext_drag_tick)
            self._ext_drag_timer = t
        if not t.isActive():
            t.start()

    def _stop_ext_drag(self):
        self._ext_drag_info = None
        t = getattr(self, "_ext_drag_timer", None)
        if t is not None and t.isActive():
            t.stop()

    def _ext_drag_tick(self):
        info = getattr(self, "_ext_drag_info", None)
        t = getattr(self, "_ext_drag_timer", None)
        if not info or not (hasattr(self, "view") and self.view.isVisible()):
            self._stop_ext_drag()
            return
        gp, name, kind = info
        p = self.view.mapFrom(self, gp)
        if not self.view.rect().contains(p) or not self.view.nudge_scroll(p.x()):
            # 不在边缘（或已经滚到头）→ 停表，等下一次 dragMove 再开
            if t is not None:
                t.stop()
            return
        p = self.view.mapFrom(self, gp)
        self.view.preview_external_at(p, name=name, dur=0, kind=kind)

    def dragLeaveEvent(self, e):
        if hasattr(self, "view"):
            self.view.clear_drop_preview()
        self._stop_ext_drag()
        super().dragLeaveEvent(e)

    def dropEvent(self, e):
        paths = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
        if paths:
            e.acceptProposedAction()
            in_view = False
            view_pos = None
            if hasattr(self, "view") and self.view.isVisible():
                view_pos = self.view.mapFrom(self, e.position().toPoint())
                in_view = self.view.rect().contains(view_pos)
            self._import_media(paths)
            items = list(getattr(self, "last_imported_items", []) or [])
            if in_view and items:
                target = self.view._drop_target_for_item(items[0], view_pos)
                if target and target.get("valid"):
                    offset = 0
                    base = None
                    for item in items:
                        t = self.view._drop_target_for_item(item, view_pos)
                        tag = t["track"].tag if t and t.get("valid") else None
                        c = self.view.insert_media(item, at=int(target["frame"]) + offset,
                                                   track_tag=tag)
                        if c is None:
                            continue
                        # v0.8.9：空时间线里第一段会被靠左压到 0，后续段要跟着
                        # 它的真实起点排，否则第二段起又跳回鼠标落点、中间留缝
                        if base is None:
                            base = int(c.start)
                        offset = (int(c.start) - base) + max(6, int(item.dur))
            if hasattr(self, "view"):
                self.view.clear_drop_preview()
            self._stop_ext_drag()
            return
        super().dropEvent(e)

    def _on_media_count(self, n: int):
        if hasattr(self, "foot_note"):
            self.foot_note.setText(f"{n} 个素材 · 时间轴 {len(self.project.all_clips())} 段")

    def _on_media_select(self, item):
        self._on_status(f"选中 {item.name} · 双击插入播放头")

    # ---------- 素材排序 / 收藏 / 分组（v0.7.62 · P1-7）----------
    def _on_media_sort(self, _idx: int = 0):
        if hasattr(self, "sort_box"):
            self.media_lib.set_sort(self.sort_box.currentData() or "added")

    def _on_media_fav_filter(self, on: bool):
        if hasattr(self, "media_lib"):
            self.media_lib.set_fav_only(bool(on))
            self.fav_btn.setText("★" if on else "☆")

    def _on_media_group(self, _idx: int = 0):
        if hasattr(self, "group_box"):
            self.media_lib.set_group(self.group_box.currentData() or "")

    def _refresh_media_groups(self):
        """下拉跟着素材库里的实际文件夹重建，保住当前选择（v0.7.88 层级缩进）"""
        if not hasattr(self, "group_box"):
            return
        keep = self.group_box.currentData()
        self.group_box.blockSignals(True)
        self.group_box.clear()
        self.group_box.addItem("全部文件夹", "")
        self.group_box.addItem("未分组", NON_GROUP)
        for path, depth, leaf in self.media_lib.folder_rows():
            # 用「└」标层级：单靠空格会在不同字体下挤成一坨，看不出父子关系
            self.group_box.addItem(("   " * depth) + ("└ " if depth else "") + leaf, path)
            self.group_box.setItemData(self.group_box.count() - 1, path, Qt.ToolTipRole)
        idx = self.group_box.findData(keep) if keep else 0
        self.group_box.setCurrentIndex(idx if idx >= 0 else 0)
        self.group_box.blockSignals(False)

    # ---------- v0.7.88 收藏夹导出 / 导入 ----------
    def _on_basket_menu(self):
        m = self._build_basket_menu()
        m.exec(self.basket_btn.mapToGlobal(self.basket_btn.rect().bottomLeft()))

    def _build_basket_menu(self):
        """收藏夹 / 文件夹的管理菜单（返回不弹，截图与单测都靠它查结构）"""
        m = QMenu(self)
        m.addAction("新建文件夹…", self._new_media_folder)
        m.addSeparator()
        m.addAction("导出收藏夹…（只导收藏）", lambda: self._export_basket(True))
        m.addAction("导出全部素材的文件夹结构…", lambda: self._export_basket(False))
        m.addAction("导入收藏夹…", self._import_basket)
        return m

    def _new_media_folder(self):
        from .media_library import clean_path
        name, ok = QInputDialog.getText(self, "新建文件夹", "文件夹名（用 / 可分层，如 院景/内景）：")
        if not ok or not clean_path(name):
            return
        folder = self.media_lib.add_folder(name)
        cur = self.media_lib.current_item()
        if cur is not None:                       # 有选中素材就顺手挪进去
            self.media_lib.set_group_of(cur, folder)
        self._refresh_media_groups()
        idx = self.group_box.findData(folder)     # 直接切到新文件夹
        if idx >= 0:
            self.group_box.setCurrentIndex(idx)
        self._mark_dirty(True)
        tail = f"，已把「{cur.name}」移进去" if cur is not None else "（空文件夹，右键素材可移入）"
        self._on_status(f"已建文件夹 {folder}{tail}")

    def _export_basket(self, fav_only: bool):
        from .media_library import BASKET_SUFFIX
        default = str(Path.home() / ("收藏夹" + BASKET_SUFFIX))
        p, _f = QFileDialog.getSaveFileName(self, "导出收藏夹", default,
                                            f"PigHoush 收藏夹 (*{BASKET_SUFFIX});;JSON (*.json)")
        if not p:
            return
        if not p.lower().endswith((".json",)):
            p += BASKET_SUFFIX
        try:
            n = self.media_lib.export_basket(p, fav_only=fav_only)
        except Exception as e:                                   # noqa: BLE001
            self._on_status(f"导出失败：{e}")
            return
        self._on_status(f"已导出 {n} 条（{'仅收藏' if fav_only else '全部含文件夹'}）→ {Path(p).name}")

    def _import_basket(self):
        from .media_library import BASKET_SUFFIX
        p, _f = QFileDialog.getOpenFileName(self, "导入收藏夹", str(Path.home()),
                                            f"PigHoush 收藏夹 (*{BASKET_SUFFIX});;JSON (*.json)")
        if not p:
            return
        try:
            hit, missing, folders = self.media_lib.import_basket(p)
        except Exception as e:                                   # noqa: BLE001
            self._on_status(f"导入失败：{e}")
            return
        self._refresh_media_groups()
        self._mark_dirty(True)
        tail = f"，未匹配 {len(missing)} 条（路径不同或素材没导入）" if missing else ""
        self._on_status(f"导入完成：恢复 {hit} 条 · {len(folders)} 个文件夹{tail}")

    def _on_media_fav_changed(self, _item=None):
        """收藏 / 分组是工程数据（随 otio 存），改了要标脏并刷新分组下拉"""
        self._refresh_media_groups()
        self._mark_dirty(True)
        if _item is not None:
            act = "已收藏" if getattr(_item, "fav", False) else "取消收藏"
            folder = getattr(_item, "folder", "")
            tail = f" · 分组 {folder}" if folder else ""
            self._on_status(f"{_item.name} · {act}{tail}")

    def _on_media_remove(self, item):
        """从素材库移除条目（时间轴上已插入的片段不受影响）"""
        try:
            self.media_lib.items.remove(item)
        except ValueError:
            return
        self.media_lib.rebuild()
        self._refresh_media_groups()
        self._mark_dirty(True)
        self._on_status(f"已从素材库移除 {item.name}（时间轴上的片段保留）")

    # ---------- 音乐 / 音效库（v0.7.12 · P2 #19）----------
    def _insert_sound(self, item: dict):
        """把音效 / 音乐落到播放头：音效 → A1，音乐 → A2"""
        tr = next((t for t in self.project.tracks
                   if t.kind == ("bgm" if item["kind"] == "music" else "voice")), None)
        if tr is None:
            self._on_status("没有对应的音频轨 · 先在时间轴加一条")
            return
        if tr.locked:
            self._on_status(f"{tr.tag} 已锁定 · 解锁后再插入")
            return
        path = item["path"]
        if item.get("builtin"):
            try:
                path = str(sound_lib_mod.ensure(item["key"]))
            except Exception as e:      # noqa: BLE001
                self._on_status(f"音效生成失败 · {e}")
                return
        dur = float(item.get("dur") or 0.0)
        if not dur:
            try:
                dur = float(probe.probe(path).dur) / self._fps_now()
            except Exception:           # noqa: BLE001
                dur = 0.0
        if dur <= 0:
            dur = 2.0
            self._on_status("读不出这段音频的时长，先按 2 秒落，后面可拖边")
        frames = max(8, int(round(dur * self._fps_now())))
        cid = max((c.id for c in self.project.all_clips()), default=0) + 1
        nc = Clip(id=cid, name=item["name"], start=self.view.playhead, dur=frames,
                  src_in=0, src=path, track=tr.kind)
        cmd = AddAudioClip(track=tr, clip=nc)
        cmd.label = "插入音效"      # 撤销历史里别显示成「文本朗读」
        self.view.undo_stack.push(cmd)
        self._dirty = True
        self.view.selection = {cid}
        self.view.selectionChanged.emit(1)
        self._on_status(f"已插入 {item['name']} → {tr.tag} · {dur:.2f}s")
        self._refresh_inspector()
        self.view.update()

    def _sync_counts(self, *_):
        """撤销/重做后段数与脚注都要跟着变"""
        if hasattr(self, "media_lib"):
            self._on_media_count(len(self.media_lib._cards))
        self._refresh_inspector()

    def _insp_commit(self, clip, attr: str, before: float, after: float):
        """检查器松手：压一条 SetParam，拖动过程不进历史"""
        self.view.undo_stack.push(SetParam(clip=clip, attr=attr,
                                           before=before, after=after))
        if attr == "denoise":
            note = "降噪关" if after < 1 else f"降噪 {after:.0f}%"
            self._on_status(f"{clip.name} · {note}")
        elif attr == "pitch":
            note = "变声原声" if abs(after) < 0.5 else f"变声 {after:+.0f} 半音"
            self._on_status(f"{clip.name} · {note}")
        elif attr == "pan":
            note = ("声像居中" if abs(after) < 0.005
                    else (f"声像偏右 {after * 100:.0f}" if after > 0
                          else f"声像偏左 {-after * 100:.0f}"))
            self._on_status(f"{clip.name} · {note}")
        else:
            self._on_status(f"{clip.name} · {attr} {before:g} → {after:g}")
        self._reload_timeline_after_edit()

    def _insp_hsl7(self, before, after):
        """v0.7.53 七色分通道 HSL：整份快照压一条 SetHsl7"""
        clip = self.grade._clip
        if clip is None:
            return
        before = dict(before) if before else None
        after = dict(after) if after else None
        self.view.undo_stack.push(SetHsl7(clip=clip, before=before, after=after))
        n = len(after or {})
        self._on_status(f"{clip.name} · 分通道调色 {n} 色" if n else f"{clip.name} · 分通道调色已清空")
        self._reload_timeline_after_edit()

    def _insp_curves(self, before, after):
        """v0.7.56 四点曲线：整份快照压一条 SetCurves"""
        clip = self.grade._clip
        if clip is None:
            return
        before = dict(before) if before else None
        after = dict(after) if after else None
        self.view.undo_stack.push(SetCurves(clip=clip, before=before, after=after))
        n = len(after or {})
        self._on_status(f"{clip.name} · 曲线 {n} 通道" if n else f"{clip.name} · 曲线已复位")
        self._reload_timeline_after_edit()

    def _insp_huesat(self, before, after):
        """v0.7.60 色相饱和度曲线：整份快照压一条 SetHueSat"""
        clip = self.grade._clip
        if clip is None:
            return
        before = dict(before) if before else None
        after = dict(after) if after else None
        self.view.undo_stack.push(SetHueSat(clip=clip, before=before, after=after))
        n = len(after or {})
        self._on_status(f"{clip.name} · 色相饱和度 {n} 条曲线" if n
                        else f"{clip.name} · 色相饱和度已复位")
        self._reload_timeline_after_edit()

    # ---------- v0.7.57 示波器 ----------
    def _scope_schedule(self, delay: int = 700):
        """编辑 / 播放头变化后延迟刷示波器。播放中每帧都会重置，所以只在停下后渲一次。"""
        if not hasattr(self, "_scope_timer"):
            return
        self._scope_timer.start(int(delay))

    def _scope_now(self):
        """点刷新 / 切图：不等节流，立刻渲一帧"""
        if not hasattr(self, "_scope_timer"):
            return
        self._scope_timer.stop()
        self._scope_render()

    def _scope_duration(self) -> int:
        ends = [int(c.end) for tr in self.project.tracks for c in tr.clips]
        return max(ends) if ends else 0

    def _scope_render(self):
        grade = getattr(self, "grade", None)
        if grade is None:
            return
        if self._scope_duration() <= 0:
            grade.clear_scope("无画面")
            return
        if self._scope_busy:
            self._scope_pending = True
            return
        dur = self._scope_duration()
        frame = max(0, min(int(self.view.playhead), dur - 1))
        self._scope_seq += 1
        out_dir = Path(self.comp.cache_dir) / "_scope"
        out_dir.mkdir(parents=True, exist_ok=True)
        out = out_dir / f"scope_{self._scope_seq}.png"
        try:
            args = self.comp.build_cmd(
                self.project, out, profile="preview", window=(frame, frame + 1),
                canvas=(480, 270), still=True, audio_on=False, proxy=True)
        except Exception as e:                       # noqa: BLE001
            grade.clear_scope("示波器渲染失败")
            self._on_status(f"示波器渲染失败：{type(e).__name__}: {e}")
            return
        self._scope_busy = True
        w = RenderWorker(args, str(out), self)
        self._scope_worker = w
        w.done.connect(lambda p, s=self._scope_seq: self._scope_done(p, s))
        w.fail.connect(self._scope_fail)
        w.finished.connect(self._scope_finished)
        w.start()

    def _scope_done(self, path: str, seq: int):
        self._scope_busy = False
        try:
            rgb = scopes_mod.read_png(path)
            data = scopes_mod.stats(rgb)
        except Exception as e:                       # noqa: BLE001
            self.grade.clear_scope("示波器取帧失败")
            self._on_status(f"示波器取帧失败：{e}")
            self._after_scope()
            return
        self.grade.set_scope(data)
        self._scope_rgb = rgb                    # v0.7.66 选区要用原帧像素
        if self.grade.sc_view.region():
            self._scope_region(self.grade.sc_view.region())   # 框还在就按新帧重算
        try:
            Path(path).unlink()      # 统计完就删，别在缓存里堆 png
        except OSError:
            pass
        self._after_scope()

    def _after_scope(self):
        if self._scope_pending:
            self._scope_pending = False
            QTimer.singleShot(0, self._scope_render)

    def _scope_region(self, box):
        """v0.7.66 示波器选区：拿上一帧原像素算框内统计；box=None 清读数"""
        rgb = getattr(self, "_scope_rgb", None)
        if box is None or rgb is None:
            self.grade.set_region_stats(None)
            return
        try:
            d = scopes_mod.region_stats(rgb, box)
        except Exception as e:                       # noqa: BLE001
            self.grade.set_region_stats(None)
            self._on_status(f"选区统计失败：{e}")
            return
        self.grade.set_region_stats(d)

    def _scope_fail(self, msg: str):
        self._scope_busy = False
        self.grade.clear_scope("示波器渲染失败")
        self._scope_rgb = None
        self._on_status("示波器：" + str(msg)[:120])
        self._after_scope()

    def _scope_finished(self):
        w = self._scope_worker
        self._scope_worker = None
        if w is not None:
            w.deleteLater()

    def _insp_wheels(self, before, after):
        """v0.7.55 三路色轮：整份快照压一条 SetWheels"""
        clip = self.grade._clip
        if clip is None:
            return
        before = dict(before) if before else None
        after = dict(after) if after else None
        self.view.undo_stack.push(SetWheels(clip=clip, before=before, after=after))
        n = len(after or {})
        self._on_status(f"{clip.name} · 色轮 {n} 档" if n else f"{clip.name} · 色轮已复位")
        self._reload_timeline_after_edit()

    def _insp_fx_stack(self, clip, before, after):
        """叠加特效列表：整份快照撤销，状态条报层数"""
        self.view.undo_stack.push(SetFxStack(clip=clip, before=list(before or []),
                                             after=list(after or [])))
        self._on_status(f"特效叠加 · {len(after or [])} 层")

    def _insp_ease(self, clip, before: str, after: str):
        """关键帧缓动模式：一步撤销，预览与导出共用 clip.kf_ease"""
        self.view.undo_stack.push(SetEase(clip=clip, before=before, after=after))
        self._on_status(f"关键帧缓动 · {after}")

    def _insp_kf(self, clip, attr: str, before, after):
        """关键帧打点 / 删除 / 拖动改值：整条曲线前后快照进撤销"""
        self.view.undo_stack.push(SetKeyframe(clip=clip, prop=attr,
                                              before=before, after=after))
        n = len(after or [])
        if n:
            self._on_status(f"{clip.name} · {attr} 关键帧 {n} 个")
        else:
            self._on_status(f"{clip.name} · {attr} 关键帧已全部清除")
        self._reload_timeline_after_edit()

    def _insp_mask(self, clip, before, after):
        """蒙版参数提交：整份快照一条 SetMask，撤销回到改前"""
        self.view.undo_stack.push(SetMask(clip=clip, before=before, after=after))
        if after:
            shape = {"rect": "矩形", "round": "圆角矩形", "ellipse": "椭圆",
                     "linear": "线性", "poly": "钢笔", "text": "文字"}.get(
                after.get("shape"), "矩形")
            n = len(after.get("pts") or [])
            extra = f"（{n} 点）" if shape == "钢笔" else \
                (f"（{after.get('text') or '空'}）" if shape == "文字" else
                 (f"（圆角 {(after.get('radius') or 0) * 100:.0f}%）"
                  if shape == "圆角矩形" else ""))
            self._on_status(f"{clip.name} · 蒙版 {shape}{extra}（松手后重渲预览）")
        else:
            self._on_status(f"{clip.name} · 蒙版已关闭")
        self._reload_timeline_after_edit()

    # ---------- v0.7.51 钢笔蒙版：画点会话 ----------
    def _on_mask_edit(self, clip, on):
        """进入/退出「在画面画点」。整个会话只压一条 SetMask，退出时统一重渲。"""
        if on and clip is not None:
            self._mask_edit_clip = clip
            self._mask_edit_before = dict(clip.mask) if clip.mask else None
            self._mask_edit_kf_before = list(clip.mask_shape_frames())
            self.stage.set_mask_edit(clip)
            # v0.7.75 有形状关键帧时，编辑框显示播放头这一帧的形状（而不是静态基线）
            try:
                if clip.mask_shape_frames():
                    self.stage.set_mask_frame(*clip.mask_shape_at(self._mask_rel_of(clip)))
            except Exception:
                pass
            self._request_drag_still()
            # 只写状态栏：_on_status 会刷新检查器，把刚建立的编辑会话冲掉
            self.tl_stat.setText(
                "钢笔蒙版：左键加点 · 拖动点改形状 · 拖橙色手柄改弧度 · 右键删点 · "
                "画完点「结束画点」" +
                ("（已有形状关键帧：改动会落到播放头这一帧）" if clip.mask_shape_frames() else ""))
        else:
            self._commit_mask_edit()

    def _on_mask_smooth(self, on: bool):
        """v0.7.68 钢笔曲线段：预览立刻切曲线/折线（模型已由检查器提交）"""
        if hasattr(self, "stage"):
            self.stage.set_mask_smooth(bool(on))
        self.tl_stat.setText("钢笔蒙版：点间平滑曲线" if on else "钢笔蒙版：折线直边")

    def _mask_rel_of(self, clip) -> int:
        """播放头在片段内的相对帧（拖动中被裁时也会夹到 0..dur-1）"""
        try:
            rel = int(self.view.playhead) - int(clip.start)
        except Exception:
            rel = 0
        return max(0, min(int(clip.dur) - 1 if clip.dur else 0, rel))

    def _mask_store_shape(self, clip, pts=None, tan=_MASK_KEEP) -> None:
        """v0.7.75：有形状关键帧时，点集/手柄写进「播放头这一帧」，而不是静态基线。

        剪映同款行为：一旦打了形状关键帧，后续拖点自动落到当前关键帧上。
        """
        frames = clip.mask_shape_frames() if hasattr(clip, "mask_shape_frames") else []
        base = dict(clip.mask or {})
        if not frames:
            if pts is not None:
                base["pts"] = pts
            if tan is not _MASK_KEEP:
                base["tan"] = tan
            clip.mask = base
            return
        rel = self._mask_rel_of(clip)
        shapes = dict(clip.mask_shapes())
        cur = dict(shapes.get(str(rel)) or {})
        if not cur:
            cur_pts, cur_tan = clip.mask_shape_at(rel)
            cur = {"pts": cur_pts}
            if cur_tan is not None:
                cur["tan"] = cur_tan
        if pts is not None:
            cur["pts"] = pts
        if tan is not _MASK_KEEP:
            cur["tan"] = tan
        shapes[str(rel)] = cur
        clip.mask = dict(base, shapes=shapes)
        clip.set_kf("mask_shape", rel, 0.0)

    def _on_mask_pts(self, pts, _commit=True):
        """画布加点 / 拖点 / 删点：只改模型，退出编辑时才压命令并重渲"""
        clip = getattr(self, "_mask_edit_clip", None)
        if clip is None:
            return
        clean = [[round(float(p[0]), 4), round(float(p[1]), 4)] for p in (pts or [])]
        self._mask_store_shape(clip, pts=clean)
        try:
            self.inspector.apply_mask_pts(clean, commit=False)
        except Exception:
            pass

    def _on_mask_tan(self, tans):
        """v0.7.74 拖手柄：把逐点切线写进蒙版（退出编辑时和点集一起压成一条命令）"""
        clip = getattr(self, "_mask_edit_clip", None)
        if clip is None:
            return
        clean = [None if t is None else [round(float(t[0]), 4), round(float(t[1]), 4)]
                 for t in (tans or [])]
        cur_pts, _t = (clip.mask_shape_at(self._mask_rel_of(clip))
                       if clip.mask_shape_frames() else
                       ((clip.mask or {}).get("pts") or [], None))
        if len(clean) != len(cur_pts):
            return
        self._mask_store_shape(clip, tan=clean)

    def _on_mask_shape_kf(self, clip, act):
        """v0.7.75 形状关键帧：在播放头打点 / 删点 / 清空（一条命令可撤）"""
        if clip is None or not (clip.mask or {}).get("pts"):
            self.tl_stat.setText("先画一段钢笔蒙版，再打形状关键帧")
            return
        if str((clip.mask or {}).get("shape") or "") != "poly":
            self.tl_stat.setText("形状关键帧只对钢笔蒙版有效")
            return
        rel = self._mask_rel_of(clip)
        before_mask = dict(clip.mask) if clip.mask else None
        before_kf = list(clip.mask_shape_frames())
        shapes = dict(clip.mask_shapes())
        base = dict(clip.mask or {})
        if act == "add":
            cur_pts, cur_tan = (clip.mask_shape_at(rel) if before_kf
                                else (base.get("pts"), base.get("tan")))
            one = {"pts": [[round(float(p[0]), 5), round(float(p[1]), 5)]
                           for p in (cur_pts or [])]}
            if isinstance(cur_tan, list):
                one["tan"] = [None if t is None else [round(float(t[0]), 5),
                                                      round(float(t[1]), 5)]
                              for t in cur_tan]
            shapes[str(rel)] = one
            base["shapes"] = shapes
            after_kf = sorted(set(before_kf) | {rel})
            msg = f"{clip.name} · 形状关键帧 +1（帧 {rel}，共 {len(after_kf)} 个）"
        elif act == "del":
            shapes.pop(str(rel), None)
            if shapes:
                base["shapes"] = shapes
            else:
                base.pop("shapes", None)
            after_kf = [f for f in before_kf if f != rel]
            msg = f"{clip.name} · 删掉帧 {rel} 的形状关键帧（剩 {len(after_kf)} 个）"
        else:
            base.pop("shapes", None)
            after_kf = []
            msg = f"{clip.name} · 形状关键帧已清空（回到静态形状）"
        clip.mask = base
        cmd = SetMaskShape(clip=clip, before_mask=before_mask, after_mask=dict(base),
                           before_kf=before_kf, after_kf=after_kf)
        self.view.undo_stack.push(cmd)
        self.tl_stat.setText(msg)
        self._reload_timeline_after_edit()
        try:
            self.inspector.refresh(clip, 1, None)
            if self.stage.mask_editing:
                self.stage.set_mask_edit(clip)
        except Exception:
            pass
        self._reload_timeline_after_edit()

    def _commit_mask_edit(self):
        clip = getattr(self, "_mask_edit_clip", None)
        before = getattr(self, "_mask_edit_before", None)
        kf_before = getattr(self, "_mask_edit_kf_before", None)
        self._mask_edit_clip = None
        self._mask_edit_before = None
        self._mask_edit_kf_before = None
        if hasattr(self, "stage"):
            self.stage.set_mask_edit(None)
            self._clear_drag_still()
        if clip is None:
            return
        after = dict(clip.mask) if clip.mask else None
        kf_after = list(clip.mask_shape_frames())
        if before == after and (kf_before or []) == kf_after:
            return
        if (kf_before or []) != kf_after:
            # 会话里新打了形状关键帧：mask 与 kf 要一起撤
            self.view.undo_stack.push(SetMaskShape(
                clip=clip, before_mask=before, after_mask=after,
                before_kf=kf_before or [], after_kf=kf_after))
        else:
            self.view.undo_stack.push(SetMask(clip=clip, before=before, after=after))
        n = len((after or {}).get("pts") or [])
        if kf_after:
            self._on_status(f"{clip.name} · 钢笔蒙版 · 形状关键帧 {len(kf_after)} 个")
        else:
            self._on_status(f"{clip.name} · 钢笔蒙版 {n} 点" if n >= 3
                            else f"{clip.name} · 钢笔蒙版点数不足 3（暂不生效）")
        self._reload_timeline_after_edit()

    def _insp_chroma(self, clip, before, after):
        """色度键提交：整份参数一条 SetChroma，撤销回到改前"""
        self.view.undo_stack.push(SetChroma(clip=clip, before=before, after=after))
        if after:
            self._on_status(f"{clip.name} · 色度键 {after.get('color', '')} "
                            f"相似度 {float(after.get('similarity', 0)):.2f}")
        else:
            self._on_status(f"{clip.name} · 色度键已关闭")
        self._reload_timeline_after_edit()

    def _insp_sticker(self, clip, before, after, before_src, after_src):
        """贴纸 / 花字共用提交：参数与渲染图一起压一条 SetSticker"""
        from ..engine import stickers as _stk
        self.view.undo_stack.push(SetSticker(
            clip=clip, before=before, after=after,
            before_src=before_src, after_src=after_src))
        if str((after or {}).get("kind") or "") == "wordart":
            self._on_status(f"{clip.name} · 花字「{after.get('text') or ''}」已更新")
        else:
            name = _stk.SHAPES.get(str((after or {}).get("shape") or ""), "贴纸")
            self._on_status(f"{clip.name} · 贴纸改为 {name}")
        self._reload_timeline_after_edit()

    def _insp_batch_sticker(self, pairs, field: str):
        """v0.7.50 多选批量：N 段花字 / 贴纸的改图合成一条 BatchCommand，
        撤销一次全回到原样（否则一次改 10 段要按 10 次撤销）。"""
        from ..model.commands import BatchCommand
        cmds = [SetSticker(clip=c, before=b, after=a,
                           before_src=bs, after_src=as_)
                for c, b, a, bs, as_ in pairs]
        if not cmds:
            return
        self.view.undo_stack.push(BatchCommand(label="批量改花字", cmds=cmds))
        n = len(cmds)
        if field == "style":
            self._on_status(f"{n} 段花字已换成同一模板")
        elif field == "shape":
            self._on_status(f"{n} 段贴纸已换成同一形状")
        else:
            self._on_status(f"{n} 段已统一 {field} 颜色")
        self._reload_timeline_after_edit()

    def _insp_wordart_anim(self, clip, before_kf, after_kf, before_spec, after_spec):
        """花字出入场动画：kf 与 spec 一起压一条 SetWordArtAnim（动画就是生成的关键帧）"""
        self.view.undo_stack.push(SetWordArtAnim(
            clip=clip, before_kf=before_kf, after_kf=after_kf,
            before_spec=before_spec, after_spec=after_spec))
        ain = str((after_spec or {}).get("anim_in") or "none")
        aout = str((after_spec or {}).get("anim_out") or "none")
        if ain == "none" and aout == "none":
            self._on_status(f"{clip.name} · 花字动画已关闭")
        else:
            self._on_status(f"{clip.name} · 入场 {ain} / 出场 {aout}，"
                            f"{(after_spec or {}).get('anim_dur', 0.3)} 秒")
        self._refresh_inspector()
        self.view.update()
        self._reload_timeline_after_edit()

    def _insp_crop(self, clip, before, after):
        """画面裁剪提交：整份矩形一条 SetCrop，撤销整体换回"""
        self.view.undo_stack.push(SetCrop(clip=clip, before=before, after=after))
        if after:
            w, h = after.get("w", 1.0), after.get("h", 1.0)
            self._on_status(f"{clip.name} · 裁剪 {w * 100:.0f}% × {h * 100:.0f}%")
        else:
            self._on_status(f"{clip.name} · 裁剪已关闭")
        self._refresh_inspector()
        self._reload_timeline_after_edit()

    def _insp_duck(self, clip, before: bool, after: bool):
        """BGM 自动闪避开关：一条 SetFlag，下一步重渲预览"""
        self.view.undo_stack.push(SetFlag(clip=clip, attr="duck",
                                          before=before, after=after))
        self._on_status(f"{clip.name} · BGM 自动闪避{'开' if after else '关'}")
        self._reload_timeline_after_edit()

    def _grade_bf_face(self, on: bool):
        """v0.7.99 美颜「只作用于人脸」开关（调色页）：一条 SetFlag，下一步重渲预览"""
        clip = self.grade._clip
        if clip is None:
            return
        before = bool(getattr(clip, "beauty_face_on", True))
        if before == bool(on):
            return
        self.view.undo_stack.push(SetFlag(clip=clip, attr="beauty_face_on",
                                          before=before, after=bool(on)))
        self._on_status(f"{clip.name} · 美颜{'只作用于人脸' if on else '作用于全画面'}")
        self._reload_timeline_after_edit()

    def _insp_lut(self, clip, before: str, after: str,
                  before_mix: float = 1.0, after_mix: float = 1.0):
        """LUT 挂载 / 清除：lut + lut_mix 一起走一条 SetLut"""
        self.view.undo_stack.push(SetLut(clip=clip, before=before, after=after,
                                         before_mix=before_mix,
                                         after_mix=after_mix))
        self._on_status(f"{clip.name} · LUT {Path(after).name if after else '清除'}")
        self._refresh_inspector()
        self._reload_timeline_after_edit()

    def _insp_style_preset(self, clip, before: dict, after: dict):
        """v0.7.27：整份外观预设写回片段，一条撤销；肉眼可见所以必须重渲预览。"""
        if before == after:
            self._on_status(f"{clip.name} · 预设与当前外观一致")
            return
        self.view.undo_stack.push(ApplyStylePreset(clip=clip,
                                                   before=dict(before or {}),
                                                   after=dict(after or {})))
        names = [FX_NAMES.get(getattr(clip, "fx", ""), "")]
        names += [FX_NAMES.get(x, "") for x in (getattr(clip, "fx_stack", None) or [])]
        looks = [n for n in names if n]
        note = f" · {' → '.join(looks[:4])}" if looks else ""
        self._on_status(f"{clip.name} · 外观预设已应用{note}")
        self._refresh_inspector()
        self._reload_timeline_after_edit()

    def _insp_speed(self, clip, before: float, before_pts: list,
                    after: float, after_pts: list,
                    before_pos: list | None = None, after_pos: list | None = None):
        """变速提交：常量与曲线一次进撤销；曲线会改变源消耗量，必须重渲"""
        from ..model.project import SPEED_PRESETS
        self.view.undo_stack.push(SetSpeed(clip=clip, before_speed=before,
                                           before_pts=list(before_pts or []),
                                           after_speed=after, after_pts=list(after_pts or []),
                                           before_pos=list(before_pos or []),
                                           after_pos=list(after_pos or [])))
        name = next((n for n, pts, fx in SPEED_PRESETS
                     if (pts and list(pts) == list(after_pts or []))
                     or (not pts and not after_pts and abs(fx - after) < 1e-6)), None)
        if after_pts:
            avg = sum(clip.speed_blocks()) / len(clip.speed_blocks())
            self._on_status(f"{clip.name} · 变速曲线「{name or '自定义'}」均速 {avg:.2f}x")
        else:
            self._on_status(f"{clip.name} · 速度 {before:g}x → {after:g}x")
        self._reload_timeline_after_edit()

    def _insp_blend(self, clip, before: str, after: str):
        """混合模式提交：一条 SetBlend；V1 上选了也不会生效，先提示"""
        self.view.undo_stack.push(SetBlend(clip=clip, before=before, after=after))
        note = "" if clip.track == "overlay" else "（V1 为底图，混合只在 V2 生效）"
        self._on_status(f"{clip.name} · 混合「{after}」{note}")
        self._reload_timeline_after_edit()

    def _insp_multicam(self, clip, before: int, after: int):
        """多机位切机位：一条 SetMulticamAngle，源入点跟着换，时长不变"""
        if self.view.switch_multicam(clip, after):
            self._refresh_inspector()
            self._reload_timeline_after_edit()

    def _on_multicam_sync(self, clip):
        """音频同步在时间轴后台线程里跑，完成后再整份改 angles / 时长"""
        self.view.sync_multicam_audio(clip)

    # ---- v0.7.67 多机位宫格预览 ----
    def open_multicam_grid(self, clip):
        if clip is None or not clip.is_multicam:
            return None
        old = getattr(self, "_mc_grid", None)
        if old is not None:
            try:
                old.close()
            except RuntimeError:
                pass
        dlg = MulticamGridDialog(clip, int(self.view.playhead), self._fps_now(), self)
        dlg.anglePicked.connect(
            lambda idx, c=clip, d=dlg: self._mc_grid_pick(c, idx, d))
        dlg.syncRequested.connect(lambda c=clip: self._on_multicam_sync(c))
        dlg.offsetChanged.connect(
            lambda idx, off, c=clip, d=dlg: self._mc_grid_offset(c, idx, off, d))
        self._mc_grid = dlg
        dlg.show()
        return dlg

    def _mc_grid_pick(self, clip, idx: int, dlg=None):
        """宫格里点一格：切机位并刷新预览 / 时间轴（一条 SetMulticamAngle）。"""
        if not self._clip_alive(clip):
            if dlg is not None:
                dlg.close()
            return
        before = clip.mc_active()
        if int(idx) == before:
            return
        self._insp_multicam(clip, before, int(idx))
        self._on_playhead(int(self.view.playhead), self.project.duration)
        if dlg is not None:
            dlg.set_active(clip.mc_active())

    def _mc_grid_offset(self, clip, idx: int, off: float, dlg=None):
        """v0.7.91 宫格里右键改机位时间码偏移：一条 SetMulticamOffset（可撤销）。

        偏移按帧存，切到该机位时 src_in 会带上它，所以宫格看到的和成片是同一张。
        """
        if not self._clip_alive(clip):
            if dlg is not None:
                dlg.close()
            return
        angles = clip.mc_angles()
        if not (0 <= int(idx) < len(angles)):
            return
        try:
            before = float(angles[int(idx)].get("off", 0) or 0)
        except (TypeError, ValueError):
            before = 0.0
        if abs(before - float(off)) < 1e-6:
            return
        self.view.undo_stack.push(SetMulticamOffset(
            clip=clip, index=int(idx), before=before, after=float(off)))
        self._on_status(f"{clip.name} · 机位 {int(idx) + 1} 时间码偏移 {float(off):+.0f} 帧")
        if dlg is not None:
            dlg.set_offsets(clip.mc_angles())
        self._on_playhead(int(self.view.playhead), self.project.duration)

    # ---- v0.7.18 #26 智能抠像 / 补帧 / 跟踪 ----
    def _insp_interp(self, clip, before: bool, after: bool):
        self.view.undo_stack.push(SetInterp(clip=clip, before=before, after=after))
        self._on_status(f"{clip.name} · 补帧{'开' if after else '关'}（导出 50/60fps 生效）")
        self._reload_timeline_after_edit()

    def _src_path(self, clip):
        from pathlib import Path
        p = Path(clip.src)
        if not p.is_absolute():
            p = Path(self.comp.root) / p
        return p if p.exists() else None

    def _clip_alive(self, clip) -> bool:
        """抠像/跟踪是后台线程，回来时片段可能已被删或工程已换。"""
        return clip is not None and any(c is clip for c in self.project.all_clips())

    def _to_source_norm(self, clip, nx: float, ny: float) -> tuple[float, float]:
        """预览画布归一化坐标 → 片段源画面归一化坐标。

        预览信号给的是 1920×1080 整幅画布上的位置；竖屏源在画布里只占
        中间一条，V2 画中画还会缩放/偏移。直接把它当源坐标会让跟踪锁到
        错误区域，这里按合成器的 fit / scale / x-y 反算。
        """
        return self._to_source_norm_wh(clip, nx, ny, 1920.0, 1080.0)

    def _to_source_norm_wh(self, clip, nx: float, ny: float,
                           Wc: float, Hc: float) -> tuple[float, float]:
        """同上，但画布尺寸由调用方给（v0.7.94：区域防抖要跟真实工程画布走）"""
        p = self._src_path(clip)
        info = self.comp.probe(p) if p is not None else {}
        w, h = int(info.get("w") or 0), int(info.get("h") or 0)
        if (w <= 0 or h <= 0):
            return max(0.0, min(1.0, nx)), max(0.0, min(1.0, ny))
        fit = min(Wc / w, Hc / h)
        scale = max(0.05, float(getattr(clip, "scale", 1.0) or 1.0))
        dw, dh = w * fit * scale, h * fit * scale
        # 合成器：画中画以画布中心为原点，再加 c.x / c.y；放大到超出画布时
        # 左上角钉在 0（见 compositor 的 cx/cy 判断），这里必须同口径反算
        ox = (Wc - dw) / 2.0 if (dw < Wc or scale < 1.0) else 0.0
        oy = (Hc - dh) / 2.0 if (dh < Hc or scale < 1.0) else 0.0
        ccx, ccy = ox + dw / 2.0 + float(clip.x), oy + dh / 2.0 + float(clip.y)
        u = (nx * Wc - ccx) / max(1.0, dw) + 0.5
        v = (ny * Hc - ccy) / max(1.0, dh) + 0.5
        if getattr(clip, "flip_h", False):
            u = 1.0 - u
        if getattr(clip, "flip_v", False):
            v = 1.0 - v
        return max(0.0, min(1.0, u)), max(0.0, min(1.0, v))

    def _from_source_norm(self, clip, u: float, v: float,
                          Wc: float, Hc: float) -> tuple[float, float]:
        """v0.7.94 源画面归一化 → 画布归一化（`_to_source_norm_wh` 的逆）"""
        p = self._src_path(clip)
        info = self.comp.probe(p) if p is not None else {}
        w, h = int(info.get("w") or 0), int(info.get("h") or 0)
        if (w <= 0 or h <= 0):
            return max(0.0, min(1.0, u)), max(0.0, min(1.0, v))
        if getattr(clip, "flip_h", False):
            u = 1.0 - u
        if getattr(clip, "flip_v", False):
            v = 1.0 - v
        fit = min(Wc / w, Hc / h)
        scale = max(0.05, float(getattr(clip, "scale", 1.0) or 1.0))
        dw, dh = w * fit * scale, h * fit * scale
        ox = (Wc - dw) / 2.0 if (dw < Wc or scale < 1.0) else 0.0
        oy = (Hc - dh) / 2.0 if (dh < Hc or scale < 1.0) else 0.0
        ccx, ccy = ox + dw / 2.0 + float(clip.x), oy + dh / 2.0 + float(clip.y)
        nx = (ccx - dw / 2.0 + u * dw) / max(1.0, Wc)
        ny = (ccy - dh / 2.0 + v * dh) / max(1.0, Hc)
        return max(0.0, min(1.0, nx)), max(0.0, min(1.0, ny))

    # ---------- v0.7.94 区域防抖：画面拖框 ----------
    def _canvas_wh(self) -> tuple[float, float]:
        try:
            return float(self.stage._cw), float(self.stage._ch)
        except Exception:                                       # noqa: BLE001
            return 1920.0, 1080.0

    def _stab_canvas_rect(self, clip):
        """片段 stab_region（源归一化）→ 画布归一化 [x, y, w, h]"""
        r = getattr(clip, "stab_region", None)
        if not r:
            return None
        Wc, Hc = self._canvas_wh()
        x0, y0 = self._from_source_norm(clip, float(r["x"]), float(r["y"]), Wc, Hc)
        x1, y1 = self._from_source_norm(clip, float(r["x"]) + float(r["w"]),
                                        float(r["y"]) + float(r["h"]), Wc, Hc)
        rx, ry = min(x0, x1), min(y0, y1)
        rw, rh = abs(x1 - x0), abs(y1 - y0)
        return [max(0.0, min(1.0, rx)), max(0.0, min(1.0, ry)),
                max(0.02, min(1.0, rw)), max(0.02, min(1.0, rh))]

    def _on_stab_autofit(self, clip):
        """v0.7.95 吸到主体：本地检测 → 直接写 stab_region（一条撤销）。

        识别的是播放头这一帧（源入点 + 片段内偏移），沿片段再取 2 帧投票。
        """
        if clip is None:
            return
        p = self._src_path(clip)
        if p is None:
            self._on_status("素材文件找不到，无法识别主体")
            return
        from ..engine.subject import detect_subject_box, describe
        try:
            rel = (int(self.view.playhead) - int(clip.start)) / max(1.0, float(self._fps_now()))
        except Exception:                                   # noqa: BLE001
            rel = 0.0
        rel = max(0.0, min(rel, max(0.0, float(clip.dur) / max(1.0, float(self._fps_now())) - 0.1)))
        sec = self._rf_start_sec(clip) + rel
        d = detect_subject_box(str(p), sec, root=ROOT)
        before = copy.deepcopy(getattr(clip, "stab_region", None))
        after = clean_region({"x": d["x"], "y": d["y"], "w": d["w"], "h": d["h"]})
        if after is None:
            # 主体几乎占满画面（特写）：区域框已经没意义，等于全幅防抖 —— 直说，不乱改
            self._on_status(f"{clip.name} · 识别主体 · 主体占满画面（{d['how']}），"
                            f"不需要区域防抖，保持全幅")
            return
        if (before or None) == (after or None):
            self._on_status(f"{clip.name} · 识别主体 · "
                            f"{describe(after, d['how'], d['conf'])}（框没有变化）")
            return
        cmd = SetClipAttr(clip=clip, attr="stab_region", before=before,
                          after=copy.deepcopy(after))
        cmd.label = "识别主体"
        self.view.undo_stack.push(cmd)
        try:
            self.inspector.set_stab_fit_hint(describe(d))
        except (RuntimeError, AttributeError):
            pass
        if clip is getattr(self, "_sr_clip", None):
            r = self._stab_canvas_rect(clip)
            if r:
                try:
                    self.stage.set_stab_region_rect(r)
                except (RuntimeError, AttributeError):
                    pass
        self._on_status(f"{clip.name} · 识别主体 · "
                        f"{describe(after, d['how'], d['conf'])} · 点「应用视频防抖」生效")

    def _on_stab_region_edit(self, clip, on: bool):
        """检查器「在画面上调整区域」：进出预览编辑态。"""
        if not on:
            self._sr_clip = None
            self._sr_before = None
            try:
                self.stage.set_stab_region_edit(None)
                self.inspector.set_stab_edit_on(False)
            except (RuntimeError, AttributeError):
                pass
            self._clear_drag_still()
            self._reload_timeline_after_edit()
            return
        if clip is None or self._src_path(clip) is None:
            self._on_status("先在时间轴选一个有源文件的视频片段")
            try:
                self.inspector.set_stab_edit_on(False)
            except (RuntimeError, AttributeError):
                pass
            return
        if self.stage.mask_editing():        # 钢笔编辑与区域框互斥
            self._on_mask_edit(None, False)
        self._sr_clip = clip
        self._sr_before = copy.deepcopy(getattr(clip, "stab_region", None))
        rect = self._stab_canvas_rect(clip) or [0.20, 0.15, 0.60, 0.70]
        # 先要静帧：mpv 子窗会盖住 paintEvent，框只能画在静帧上
        self._still_pending = int(self.view.playhead)
        self._start_drag_still()
        self.stage.set_stab_region_edit(clip, rect)
        self.tl_stat.setText(
            f"{clip.name} · 区域防抖：拖框内移动 · 拖四角改大小 · 松手即保存（再点一次结束）")

    def _on_stab_region_from_stage(self, clip, rect, commit: bool):
        """预览拖框 → 源归一化矩形 → 写回片段（松手压一条可撤销）。"""
        if clip is None or clip is not getattr(self, "_sr_clip", None):
            return
        Wc, Hc = self._canvas_wh()
        u0, v0 = self._to_source_norm_wh(clip, rect[0], rect[1], Wc, Hc)
        u1, v1 = self._to_source_norm_wh(clip, rect[0] + rect[2],
                                         rect[1] + rect[3], Wc, Hc)
        raw = {"x": min(u0, u1), "y": min(v0, v1),
               "w": abs(u1 - u0), "h": abs(v1 - v0)}
        after = clean_region(raw)
        clip.stab_region = dict(after) if after else None
        if not commit:
            return
        before = getattr(self, "_sr_before", None)
        if (before or None) == (after or None):
            return
        cmd = SetClipAttr(clip=clip, attr="stab_region",
                          before=copy.deepcopy(before) if before else None,
                          after=copy.deepcopy(after) if after else None)
        cmd.label = "区域防抖范围"
        self.view.undo_stack.push(cmd)
        self._sr_before = copy.deepcopy(after) if after else None
        if after:
            self.tl_stat.setText(
                f"{clip.name} · 区域框 {after['w']:.0%}×{after['h']:.0%}"
                f"（左 {after['x']:.0%} / 上 {after['y']:.0%}）· 点「应用视频防抖」生效")
        else:
            self.tl_stat.setText(f"{clip.name} · 区域框已铺满画面（= 全幅防抖）")
        try:
            self._refresh_inspector()
        except RuntimeError:
            pass

    def _on_matte_requested(self, clip):
        job = getattr(self, "_matte_job", None)
        if job is not None and job.isRunning():
            self._on_status("上一段智能抠像还在生成，稍等")
            return
        p = self._src_path(clip)
        if p is None:
            self._on_status("素材文件找不到，无法抠像")
            return
        model = Path.home() / ".rembg" / "models" / "u2net" / "u2net.onnx"
        if not model.exists():
            self._on_status("首次使用需下载 u2net 模型（约 176 MB），"
                            "保持网络畅通；下载完会自动开始抠像…")
        else:
            self._on_status(f"{clip.name} · 智能抠像生成中（u2net 逐帧）…")
        w = MatteWorker(str(p), parent=self)
        w.progress.connect(lambda v: self.tl_stat.setText(
            f"{clip.name} · 智能抠像 {v}%"))
        w.done.connect(lambda meta, c=clip: self._matte_ready(c, meta))
        w.fail.connect(self._matte_failed)
        self._matte_job = w
        w.start()

    def _matte_ready(self, clip, meta: dict):
        if not self._clip_alive(clip):
            return                      # 生成期间片段已删除 / 已换工程：结果丢弃
        before = copy.deepcopy(clip.matte) if getattr(clip, "matte", None) else None
        was_interp = bool(getattr(clip, "interp", False))
        self.view.undo_stack.push(SetMatte(
            clip=clip, before=before, after=meta,
            before_interp=was_interp, after_interp=False))
        self._on_status(f"{clip.name} · 智能抠像完成（{meta.get('frames')} 帧 alpha 缓存）"
                        + ("；补帧已关闭（抠像片段不插帧）" if was_interp else ""))
        self._on_playhead(int(self.view.playhead), self.project.duration)
        self._refresh_inspector()
        self._reload_timeline_after_edit()

    def _matte_failed(self, msg: str):
        self._on_status(f"智能抠像失败：{msg}")

    def _on_matte_remove(self, clip):
        before = copy.deepcopy(clip.matte) if getattr(clip, "matte", None) else None
        if not before:
            return
        self.view.undo_stack.push(SetMatte(clip=clip, before=before, after=None))
        self._on_status(f"{clip.name} · 已移除智能抠像")
        self._on_playhead(int(self.view.playhead), self.project.duration)
        self._refresh_inspector()
        self._reload_timeline_after_edit()

    # ---------- v0.7.67 视频防抖 ----------
    def _on_stab_requested(self, clip, preset: str = "medium"):
        job = getattr(self, "_stab_job", None)
        if job is not None and job.isRunning():
            self._on_status("上一段防抖还在处理，稍等")
            return
        p = self._src_path(clip)
        if p is None:
            self._on_status("素材文件找不到，无法防抖")
            return
        info = self.comp.probe(p)
        fps = float(self.project.fps or FPS)
        dur = float(info.get("dur") or 0.0) or (clip.dur / max(1.0, fps))
        name = dict((k, v.get("name")) for k, v in STAB_PRESETS_MAP.items()).get(preset, preset)
        region = getattr(clip, "stab_region", None)
        if region:
            self._on_status(f"{clip.name} · 区域防抖（{name}）：只稳框内主体，第一遍分析…")
        else:
            self._on_status(f"{clip.name} · 视频防抖（{name}）：第一遍分析运动…")
        w = StabWorker(str(p), preset=preset, fps=fps, duration=dur,
                       region=region, parent=self,
                       max_height=self._stab_max_height())
        w.progress.connect(lambda v: self._stab_progress(clip, v))
        w.done.connect(lambda meta, c=clip: self._stab_ready(c, meta))
        w.fail.connect(self._stab_failed)
        self._stab_job = w
        w.start()

    def _stab_progress(self, clip, value: int):
        phase = "分析运动" if int(value) < 40 else "平滑并编码"
        self.tl_stat.setText(f"{clip.name} · 视频防抖 {phase} {int(value)}%")
        try:
            self.inspector.set_stab_progress(int(value))
        except RuntimeError:
            pass

    def _stab_ready(self, clip, meta: dict):
        try:
            self.inspector.set_stab_progress(-1)
        except RuntimeError:
            pass
        if not self._clip_alive(clip):
            return                      # 处理期间片段已删除 / 已换工程
        before = copy.deepcopy(clip.stab) if getattr(clip, "stab", None) else None
        cmd = SetClipAttr(clip=clip, attr="stab", before=before, after=dict(meta))
        cmd.label = "视频防抖"
        self.view.undo_stack.push(cmd)
        name = dict((k, v.get("name")) for k, v in STAB_PRESETS_MAP.items()).get(
            str(meta.get("preset") or ""), str(meta.get("preset") or ""))
        self._on_status(f"{clip.name} · 防抖完成（{name}，平滑 {meta.get('smooth')}，"
                        f"裁切 {meta.get('zoom')}%）")
        self._on_playhead(int(self.view.playhead), self.project.duration)
        self._refresh_inspector()
        self._reload_timeline_after_edit()

    def _stab_failed(self, msg: str):
        try:
            self.inspector.set_stab_progress(-1)
        except RuntimeError:
            pass
        self._on_status(f"视频防抖失败：{msg}")

    def _on_stab_region(self, clip, before, after):
        """v0.7.93 区域防抖矩形变了（勾选 / 四滑杆）：一条 SetClipAttr 可撤销。

        只改「下次防抖用哪个框」，不自动重跑 —— 重跑要十几秒，用户自己点。
        """
        if not self._clip_alive(clip):
            return
        b = copy.deepcopy(before) if before else None
        a = copy.deepcopy(after) if after else None
        cmd = SetClipAttr(clip=clip, attr="stab_region", before=b, after=a)
        cmd.label = "区域防抖范围"
        self.view.undo_stack.push(cmd)
        if a:
            self._on_status(f"{clip.name} · 区域防抖框 "
                            f"{a['w']:.0%}×{a['h']:.0%}（左 {a['x']:.0%} / 上 {a['y']:.0%}）"
                            f" · 点「应用视频防抖」生效")
        else:
            self._on_status(f"{clip.name} · 区域防抖关（全幅）· 点「应用视频防抖」生效")
        # v0.7.94 画面上的框跟着滑杆走
        if a and clip is getattr(self, "_sr_clip", None):
            r = self._stab_canvas_rect(clip)
            if r:
                try:
                    self.stage.set_stab_region_rect(r)
                except (RuntimeError, AttributeError):
                    pass

    def _on_stab_remove(self, clip):
        before = copy.deepcopy(clip.stab) if getattr(clip, "stab", None) else None
        if not before:
            return
        cmd = SetClipAttr(clip=clip, attr="stab", before=before, after=None)
        cmd.label = "移除视频防抖"
        self.view.undo_stack.push(cmd)
        self._on_status(f"{clip.name} · 已移除视频防抖")
        self._on_playhead(int(self.view.playhead), self.project.duration)
        self._refresh_inspector()
        self._reload_timeline_after_edit()

    # ---------- v0.7.68 智能构图（一键竖屏重构）----------
    def _rf_start_sec(self, clip) -> float:
        """源入点换算成秒。src_in 是源帧号，源的 fps 与时间轴不同时略有偏差，
        跟踪起点错半帧不影响结果（取点本身是块匹配）。"""
        return max(0.0, float(getattr(clip, "src_in", 0) or 0) / max(1.0, float(self._fps_now())))

    def _on_reframe_detect(self, clip):
        if clip is None or not clip.src:
            return
        p = self._src_path(clip)
        if p is None:
            self._on_status("素材文件找不到，无法检测主体")
            return
        d = detect_subject(str(p), self._rf_start_sec(clip))
        before = copy.deepcopy(clip.reframe) if getattr(clip, "reframe", None) else None
        rf = dict(getattr(clip, "reframe", None) or {})
        rf["anchor"] = {"x": d["x"], "y": d["y"], "conf": d["conf"], "how": d["how"]}
        rf.setdefault("ratio", "keep")
        rf.setdefault("follow_y", False)
        cmd = SetClipAttr(clip=clip, attr="reframe", before=before, after=rf)
        cmd.label = "检测主体"
        self.view.undo_stack.push(cmd)
        self._on_status(f"{clip.name} · 主体 X {d['x']:.0%} / Y {d['y']:.0%}"
                        f"（{d['how']}，把握 {d['conf']:.0%}）")
        self._refresh_inspector()

    def _on_reframe_apply(self, clip, ratio: str = "keep", follow_y: bool = False):
        job = getattr(self, "_reframe_job", None)
        if job is not None and job.isRunning():
            self._on_status("上一段智能构图还在算，稍等")
            return
        if clip is None or not clip.src:
            return
        p = self._src_path(clip)
        if p is None:
            self._on_status("素材文件找不到，无法构图")
            return
        info = self.comp.probe(p)
        sw, sh = int(info.get("w") or 0), int(info.get("h") or 0)
        if sw <= 0 or sh <= 0:
            self._on_status("读不到素材尺寸，无法构图")
            return
        target = REFRAME_CANVAS.get(str(ratio or "keep"))
        if target and tuple(target) != tuple(self.project.canvas()):
            self.set_canvas(int(target[0]), int(target[1]), status=False)
        cw, ch = self.project.canvas()
        rf = dict(getattr(clip, "reframe", None) or {})
        anchor = rf.get("anchor") or {}
        if not anchor.get("x"):
            d = detect_subject(str(p), self._rf_start_sec(clip))
            anchor = {"x": d["x"], "y": d["y"], "conf": d["conf"], "how": d["how"]}
        self._on_status(f"{clip.name} · 智能构图：跟踪主体（{clip.dur} 帧）…")
        w = ReframeWorker(str(p), (float(anchor.get("x") or 0.5), float(anchor.get("y") or 0.5)),
                          self._rf_start_sec(clip), int(clip.dur),
                          float(getattr(clip, "speed", 1.0) or 1.0), (cw, ch),
                          stride=6, fps=self._fps_now(), follow_y=bool(follow_y),
                          src_size=(sw, sh), parent=self)
        w.progress.connect(lambda v, c=clip: self._reframe_progress(c, v))
        w.done.connect(lambda plan, c=clip, r=ratio, fy=follow_y:
                       self._reframe_ready(c, plan, r, fy, anchor))
        w.fail.connect(self._reframe_failed)
        self._reframe_job = w
        w.start()

    def _reframe_progress(self, clip, value: int):
        self.tl_stat.setText(f"{clip.name} · 智能构图 跟踪主体 {int(value)}%")
        try:
            self.inspector.set_reframe_state(f"跟踪主体 {int(value)}%…")
        except (RuntimeError, AttributeError):
            pass

    def _reframe_ready(self, clip, plan: dict, ratio: str, follow_y: bool, anchor: dict):
        try:
            self.inspector.set_reframe_state(None)
        except (RuntimeError, AttributeError):
            pass
        if not self._clip_alive(clip):
            return
        before = {"scale": float(getattr(clip, "scale", 1.0) or 1.0),
                  "x": copy.deepcopy((clip.kf or {}).get("x")),
                  "y": copy.deepcopy((clip.kf or {}).get("y"))}
        rf_before = copy.deepcopy(clip.reframe) if getattr(clip, "reframe", None) else None
        rf = dict(getattr(clip, "reframe", None) or {})
        rf.update({"anchor": {"x": anchor.get("x"), "y": anchor.get("y"),
                              "conf": anchor.get("conf", 0), "how": anchor.get("how", "")},
                   "ratio": ratio, "follow_y": bool(follow_y),
                   "scale": plan["scale"], "before": before})
        cmds = [SetParam(clip=clip, attr="scale", before=before["scale"], after=plan["scale"]),
                SetKeyframe(clip=clip, prop="x", before=before["x"], after=plan["x"]),
                SetKeyframe(clip=clip, prop="y", before=before["y"],
                            after=(plan["y"] or None)),
                SetClipAttr(clip=clip, attr="reframe", before=rf_before, after=rf)]
        cmd = BatchCommand(cmds=cmds)
        cmd.label = "智能构图"
        self.view.undo_stack.push(cmd)
        lost = int(plan.get("lost") or 0)
        extra = f"，跟丢 {lost} 次已保持上一点" if lost else ""
        self._on_status(f"{clip.name} · 构图完成：缩放 {plan['scale']:.2f}× · "
                        f"{len(plan['x'])} 个位置关键帧{extra}")
        self._on_playhead(int(self.view.playhead), self.project.duration)
        self._refresh_inspector()
        self._reload_timeline_after_edit()

    def _reframe_failed(self, msg: str):
        try:
            self.inspector.set_reframe_state(None)
        except (RuntimeError, AttributeError):
            pass
        self._on_status(f"智能构图失败：{msg}")

    def _on_reframe_clear(self, clip):
        if clip is None:
            return
        rf = dict(getattr(clip, "reframe", None) or {})
        before = rf.get("before") or {}
        cur_scale = float(getattr(clip, "scale", 1.0) or 1.0)
        cmds = [SetParam(clip=clip, attr="scale",
                         before=cur_scale, after=float(before.get("scale", 1.0) or 1.0)),
                SetKeyframe(clip=clip, prop="x", before=copy.deepcopy((clip.kf or {}).get("x")),
                            after=before.get("x")),
                SetKeyframe(clip=clip, prop="y", before=copy.deepcopy((clip.kf or {}).get("y")),
                            after=before.get("y"))]
        if rf:
            cmds.append(SetClipAttr(clip=clip, attr="reframe", before=rf, after=None))
        cmd = BatchCommand(cmds=cmds)
        cmd.label = "清除智能构图"
        self.view.undo_stack.push(cmd)
        self._on_status(f"{clip.name} · 已清除构图，回到原来的位置与缩放")
        self._on_playhead(int(self.view.playhead), self.project.duration)
        self._refresh_inspector()
        self._reload_timeline_after_edit()

    def _on_track_guide(self, clip):
        if clip is None:
            return
        self._track_target = clip
        self._on_status("跟踪：把播放头停在起点，按住 Ctrl 在预览画面上单击要跟的目标")

    def _on_track_point(self, clip, nx: float, ny: float):
        job = getattr(self, "_track_job", None)
        if job is not None and job.isRunning():
            self._on_status("上一段跟踪还在算，稍等")
            return
        p = self._src_path(clip)
        if p is None:
            self._on_status("素材文件找不到，无法跟踪")
            return
        rel = int(self.view.playhead) - int(clip.start)
        if rel < 0 or rel >= int(clip.dur):
            self._on_status("播放头不在这段画面内，先把播放头移到片段上")
            return
        if getattr(clip, "speed_pts", None) or getattr(clip, "reverse", False) or getattr(clip, "freeze", False):
            self._on_status("曲线变速 / 倒放 / 定格片段暂不支持跟踪，请先回原速")
            return
        if (clip.kf or {}).get("scale"):
            self._on_status("片段有缩放关键帧：画布中心会逐帧移动，跟踪会偏；"
                            "先清空缩放关键帧再跟")
            return
        samples = int(clip.dur) - rel
        start_sec = (float(clip.src_in) + rel * float(clip.speed)) / float(self._fps_now())
        # 预览点击是整幅画布坐标：竖屏 letterbox / 画中画缩放必须先换算到源画面
        nx, ny = self._to_source_norm(clip, nx, ny)
        self._track_target = clip
        self._on_status(f"{clip.name} · 跟踪中（{samples} 帧）…")
        w = TrackWorker(str(p), (nx, ny), start_sec, float(clip.speed), samples,
                        timeline_fps=self._fps_now(), parent=self)
        w.progress.connect(lambda v: self.tl_stat.setText(f"{clip.name} · 跟踪 {v}%"))
        w.done.connect(lambda data, c=clip, r=rel: self._track_ready(c, r, data))
        w.fail.connect(self._track_failed)
        self._track_job = w
        w.start()

    def _track_ready(self, clip, rel: int, data: dict):
        import copy as _copy
        if not self._clip_alive(clip):
            return                      # 跟踪期间片段已删除 / 已换工程：结果丢弃
        pts = data.get("points") or []
        if not pts:
            self._on_status("跟踪没有结果，换个纹理更明显的目标点再试")
            return
        before = _copy.deepcopy(clip.kf or {})

        def val_at(rows, base, f):
            rows = sorted((int(a), float(b)) for a, b in (rows or []))
            if not rows:
                return float(base)
            if f <= rows[0][0]:
                return rows[0][1]
            for k in range(1, len(rows)):
                if f <= rows[k][0]:
                    f0, v0 = rows[k - 1]
                    f1, v1 = rows[k]
                    return v0 + (v1 - v0) * (f - f0) / max(1, f1 - f0)
            return rows[-1][1]

        after = _copy.deepcopy(before)
        # 跟踪器给的是“源画面满画布”位移；竖屏 fit、画中画 scale 之后，
        # 实际落点还要按显示宽高换算，水平/垂直镜像则方向相反
        s = max(0.05, float(getattr(clip, "scale", 1.0) or 1.0))
        p = self._src_path(clip)
        info = self.comp.probe(p) if p is not None else {}
        sw, sh = int(info.get("w") or 0), int(info.get("h") or 0)
        fx = fy = s
        if sw > 0 and sh > 0:
            fit = min(1920.0 / sw, 1080.0 / sh)
            fx, fy = sw * fit * s / 1920.0, sh * fit * s / 1080.0
        for prop, base, idx in (("x", clip.x, 1), ("y", clip.y, 2)):
            rows = [p for p in (before.get(prop) or [])
                    if int(p[0]) < rel or int(p[0]) > rel + len(pts) - 1]
            cur = val_at(before.get(prop), base, rel)

            def offset(p):
                d = float(p[idx]) * (fx if idx == 1 else fy)
                if idx == 1 and getattr(clip, "flip_h", False):
                    d = -d
                if idx == 2 and getattr(clip, "flip_v", False):
                    d = -d
                return cur + d

            rows += [(rel + p[0], offset(p)) for p in pts
                     if rel + p[0] < int(clip.dur)]
            after[prop] = sorted(rows, key=lambda p: p[0])
        self.view.undo_stack.push(SetTrackPath(clip=clip, before=before, after=after))
        lost = int(data.get("lost", 0) or 0)
        note = f"，跟丢 {lost} 帧保持上一点" if lost else ""
        self._on_status(f"{clip.name} · 跟踪完成（{len(pts)} 帧关键帧{note}）")
        self._refresh_inspector()
        self._reload_timeline_after_edit()

    def _track_failed(self, msg: str):
        self._on_status(f"跟踪失败：{msg}")

    # ---- v0.7.16 复合 / 多机位 ----
    def _on_compound_requested(self):
        worker = getattr(self, "_compound_worker", None)
        if worker is not None and worker.isRunning():
            self._on_status("上一段复合片段还在渲染，稍等")
            return
        spec = self.view.make_compound_spec()
        if spec is None:
            self._on_status("复合片段需要选中至少一段画面（视频 / 画中画）")
            return
        out_dir = Path(self.comp.cache_dir) / "compound"
        out_dir.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y%m%d-%H%M%S")
        out = out_dir / f"cmp_{stamp}_{os.getpid()}.mp4"
        ass = out.with_suffix(".ass")
        try:
            args = self.comp.build_cmd(spec.project, out, profile="export",
                                       ass_out=ass, proxy=False)
        except Exception as e:                       # noqa: BLE001
            self._on_status(f"复合片段构建失败：{type(e).__name__}: {e}")
            return
        self._on_status(
            f"复合片段预渲染中 · {len(spec.inner)} 段 / "
            f"{spec.dur / max(1, self._fps_now()):.1f}s")
        self.view.setEnabled(False)
        self.inspector.setEnabled(False)
        w = RenderWorker(args, str(out), self)
        self._compound_worker = w
        self._compound_spec = spec
        w.done.connect(self._compound_ready)
        w.fail.connect(self._compound_failed)
        w.finished.connect(lambda: (self.view.setEnabled(True),
                                    self.inspector.setEnabled(True)))
        w.start()

    def _compound_ready(self, path: str):
        spec = getattr(self, "_compound_spec", None)
        parent = self.view.commit_compound(spec, path)
        self._mark_dirty(True)
        self._refresh_inspector()
        if parent is not None:
            self._reload_timeline_after_edit()
            self._on_status(
                f"复合片段完成 · {len(spec.inner)} 段 / "
                f"{spec.dur / max(1, self._fps_now()):.1f}s · {Path(path).name}")

    def _compound_failed(self, msg: str):
        self._on_status("复合片段失败：" + str(msg))
        self.view.setEnabled(True)
        self.inspector.setEnabled(True)

    def _on_multicam_requested(self):
        spec = self.view.make_multicam_spec()
        if not spec:
            self._on_status("多机位需要选中 2 段以上画面，且重叠区间 ≥ 2 帧")
            return
        parent = self.view.commit_multicam(spec)
        self._mark_dirty(True)
        self._refresh_inspector()
        if parent is not None:
            self._reload_timeline_after_edit()

    def _on_ungroup_requested(self, clip):
        if self.view.ungroup(clip):
            self._mark_dirty(True)
            self._refresh_inspector()
            self._reload_timeline_after_edit()

    def _insp_name(self, clip, before: str, after: str):
        """字幕文本提交：压一条 SetName（回车 + 失焦已在上游去重）"""
        self.view.undo_stack.push(SetName(clip=clip, before=before, after=after))
        self._on_status(f"{before or '（空）'} → {after or '（空）'}")
        self._reload_timeline_after_edit()

    # ---------- 文本朗读（v0.7.11 · P2 #18）----------
    def _tts_speak(self, clip, voice: str, speed: float):
        """检查器点「朗读这段」：后台合成 → 落一条人声到 A1（可撤销）"""
        if self._tts_worker is not None and self._tts_worker.isRunning():
            self._on_status("上一条朗读还在合成，稍等一下")
            return
        text = (clip.name or "").strip()
        if not text:
            self._on_status("这段字幕是空的，先打字再朗读")
            return
        if not voice:
            self._on_status("系统里没有可用语音（控制面板 → 语音识别 里装中文语音）")
            return
        self._tts_pending = (clip, text)
        self._tts_worker = _TtsWorker(text, voice, float(speed), self)
        self._tts_worker.done.connect(self._tts_done)
        self._tts_worker.fail.connect(self._tts_fail)
        name = voice.replace("Microsoft ", "")
        self._on_status(f"正在用「{name}」朗读：{text[:18]}…")
        self._tts_worker.start()

    def _tts_done(self, path: str):
        try:
            sec = tts_mod.seconds(Path(path))
        except Exception:           # noqa: BLE001
            sec = 0.0
        caption, text = self._tts_pending or (None, "")
        self._tts_worker = None
        tr = next((t for t in self.project.tracks if t.kind == "voice"), None)
        if caption is None:
            self._on_status("朗读合成完了，但原字幕已经不在工程里，没有落轨")
            return
        if tr is None:
            self._on_status("工程里没有 A1 人声轨，先加一条再朗读")
            return
        if tr.locked:
            self._on_status(f"{tr.tag} 已锁定 · 解锁后再朗读")
            return
        dur = max(8, int(round(sec * self._fps_now())))
        fade = min(6, max(2, dur // 8))
        cid = max((c.id for c in self.project.all_clips()), default=0) + 1
        nc = Clip(id=cid, name=f"朗读 · {text[:16]}", start=caption.start, dur=dur,
                  src_in=0, src=str(path), track="voice",
                  fade_in=fade, fade_out=fade)
        self.view.undo_stack.push(AddAudioClip(track=tr, clip=nc))
        self._dirty = True
        self._on_status(f"朗读已落到 {tr.tag} · {sec:.2f}s（可撤销）")
        self._refresh_inspector()
        self.view.update()

    def _tts_fail(self, why: str):
        self._tts_worker = None
        self._tts_pending = None
        self._on_status(f"朗读失败 · {why}")

    def _insp_text_style(self, clip, before: dict | None, after: dict | None):
        """单条字幕样式提交：整份快照一条 SetTextStyle，撤销可回到改前

        v0.7.73：多选字幕时把这次改动（按字段差异）扩散到其余选中字幕，
        整批压一条 BatchCommand——改 8 条字幕只按一次撤销。
        """
        from ..model.commands import BatchCommand
        b = dict(before or {})
        a = dict(after or {})
        diff = {k: (k in a, a.get(k)) for k in set(b) | set(a) if b.get(k) != a.get(k)}
        others = []
        if diff:
            for c in self.project.all_clips():
                if c is clip or c.id not in self.view.selection or c.track != "caption":
                    continue
                cb = dict(getattr(c, "text", None) or {})
                ca = dict(cb)
                for k, (has, v) in diff.items():
                    if has:
                        ca[k] = v
                    else:
                        ca.pop(k, None)
                if ca != cb:
                    others.append(SetClipText(clip=c, before=cb, after=ca))
        if others:
            cmds = [SetClipText(clip=clip, before=before, after=after)] + others
            self.view.undo_stack.push(BatchCommand(label="批量字幕样式", cmds=cmds))
        else:
            self.view.undo_stack.push(SetClipText(clip=clip, before=before, after=after))
        bits = []
        if after:
            if "size" in after:
                bits.append(f"字号 {after['size']}")
            if after.get("font"):
                bits.append(f"字体 {after['font']}")
            if after.get("bold"):
                bits.append("加粗")
            if after.get("shadow"):
                bits.append(f"阴影 {after['shadow']}")
        head = f"{len(others) + 1} 段字幕 · 批量样式" if others else f"{clip.name} · 字幕样式"
        self._on_status(head + ("（" + "、".join(bits) + "）" if bits else "已复位"))
        self._reload_timeline_after_edit()

    def _insp_xfade(self, clip, kind: str, frames: int):
        """加 / 改 / 清转场：走带涟漪的 SetTransition，撤销时整条时间线一起还原"""
        track = self.project.track_of(clip)
        cmd, why = plan_transition(self.project, track, clip, kind, frames)
        if cmd is None:
            self._on_status(f"转场未应用 · {why}")
            self._refresh_inspector()      # 控件回弹到模型真实状态
            return
        self.view.undo_stack.push(cmd)
        if frames:
            self._on_status(f"{clip.name} · {XFADE_NAMES.get(kind, kind)} {frames / self._fps_now():.2f}s")
        else:
            self._on_status(f"{clip.name} · 转场已清除")
        self._reload_timeline_after_edit()

    def _sel_clip(self, kinds):
        """当前选中的、且轨道属于 kinds 的那一个片段（多选只认第一个）"""
        for c in self.project.all_clips():
            if c.id in self.view.selection and c.track in kinds:
                return c
        return None

    def _apply_template(self, kind: str, tid: str):
        """模板库点一下 → 落到真实模型。三类都走命令，可撤销。"""
        if kind == "text":
            c = self._sel_clip(("caption",))
            if c is None:
                self._on_status("文字模板 · 先在时间轴上选中一条字幕")
                return
            tpl = next((t for t in TEXT_TEMPLATES if t["id"] == tid), None)
            if tpl is None:
                return
            before = (c.scale, c.y)
            after = (float(tpl["scale"]), int(tpl["y"]))
            if before == after:
                self._on_status(f"文字模板 · 已是「{tpl['name']}」")
                return
            self.view.undo_stack.push(SetTextStyle(clip=c, before=before, after=after))
            self._on_status(f"{c.name} · 文字模板「{tpl['name']}」")
            self._refresh_inspector()
            self._reload_timeline_after_edit()
            return

        if kind == "fx":
            c = self._sel_clip(("video", "overlay", "adjust"))
            if c is None:
                self._on_status("特效 · 先选中画面片段（V1 / V2）或调整层")
                return
            tpl = next((t for t in FX_TEMPLATES if t["id"] == tid), None)
            if tpl is None or c.fx == tpl["fx"]:
                return
            self.view.undo_stack.push(SetFx(clip=c, before=c.fx, after=tpl["fx"]))
            self._on_status(f"{c.name} · 特效「{FX_NAMES.get(tpl['fx'], tpl['name'])}」")
            self._reload_timeline_after_edit()
            return

        if kind == "trans":
            c = self._sel_clip(("video", "overlay"))
            if c is None:
                self._on_status("转场 · 先选中要「转出」的那一段（与下一段之间）")
                return
            cur = c.xfade_dur if c.xfade else 0
            self._insp_xfade(c, tid, cur or 10)

    def _reload_timeline_after_edit(self):

        """字幕/变换改动后，若正在看合成片：按新签名重渲，并回到同一帧。

        合成参数已烘进代理片，所以这里没有「实时预览」可言 —— 只能改完即刻重渲，
        好在 sig 缓存只重渲改动的那一版，3 段工程 1.5 s 左右。
        """
        self._scope_schedule()          # v0.7.57 调色 / 结构变了，示波器跟着刷
        if self._pmode != "timeline" or self._comp_busy:
            # v0.7.96：单片段预览也得出合成图。调色 / 字幕 / 画中画 / 特效全都只活在
            # 合成链里，mpv 直接播原素材永远看不到 —— 用户调完色、识别完字幕却「没反应」
            # 就是这么来的。这里不重渲整条，只把当前帧的合成静帧贴上去（几百毫秒）。
            if not self._comp_busy:
                # v0.7.98：松手补的是终稿（1280 宽），拖动途中只看 640 草稿
                self._request_drag_still(force=True, final=True)
            return
        if not self.stage._loaded:
            return
        was_playing = not self.stage.player.paused
        frame = int(self.view.playhead)

        def after(path: str):
            self._pmode = "timeline"
            self.stage._look_clip = None
            self._sync_drag_target()
            if not self.stage.play_file(path, frame / max(1, self._fps_now())):
                return
            self._sync_guard = True
            self.view.goto(frame)
            self._sync_guard = False
            if was_playing:
                self.stage.player.toggle_play()
            self._on_status(f"合成已更新 · {Path(path).name}")

        self._ensure_composite(after)

    def _on_media_drag_move(self, item, gpos):
        """素材卡被按住拖出：把全局点换算成时间轴坐标，画落点虚影"""
        if not hasattr(self, "view"):
            return
        p = self.view.mapFromGlobal(gpos)
        if self.view.rect().contains(p):
            # 拖到左右边缘时自己滚一格：鼠标不动也会被后续 move 继续推
            if self.view.nudge_scroll(p.x()):
                p = self.view.mapFromGlobal(gpos)
            self.view.preview_media_at(item, p)
        else:
            self.view.clear_drop_preview()

    def _on_media_drag_drop(self, item, gpos):
        if not hasattr(self, "view"):
            return
        p = self.view.mapFromGlobal(gpos)
        if not self.view.rect().contains(p):
            self.view.clear_drop_preview()
            self._on_status(f"「{item.name}」松手位置不在时间轴 · 拖到轨道上再放")
            return
        if self.view.drop_media_at(item, p):
            self._on_media_count(len(self.media_lib._cards))

    def _insert_media(self, item):
        if not hasattr(self, "view"):
            return
        clip = self.view.insert_media(item)
        self._on_media_count(len(self.media_lib._cards))
        if clip is not None and getattr(clip, "src", ""):
            self._preview_clip(clip)
        self._schedule_prefetch()       # v0.8.20：松手后先把这块渲进缓存

    def _add_text(self):
        """左栏文字页「＋ 新建文字片段」：在播放头落一条默认文字，选中并进检查器"""
        if not hasattr(self, "view"):
            return
        c = self.view.add_text_clip()
        if c is None:
            return
        self.view.selection = {c.id}
        self.view.selectionChanged.emit(len(self.view.selection))
        self._refresh_inspector()
        self._mark_dirty(True)
        self._on_playhead(self.view.playhead, self.project.duration)

    def open_stickers(self):
        """v0.7.42：贴纸 / 基础图形面板（剪映「贴纸」同位置）"""
        from .sticker_panel import StickerPicker
        dlg = StickerPicker(self.comp.root, self)
        dlg.picked.connect(self._add_sticker)
        dlg.exec()

    def open_wordart(self):
        """v0.7.43：花字 / 艺术字面板（剪映「文字 → 花字」同位置）"""
        from .wordart_panel import WordArtPicker
        dlg = WordArtPicker(self.comp.root, self)
        dlg.picked.connect(self._add_wordart)
        dlg.exec()

    def _add_wordart(self, spec: dict):
        from ..engine import wordart as wa
        try:
            png = str(wa.render(spec, self.comp.root))
        except Exception as e:      # noqa: BLE001
            self._on_status(f"花字生成失败：{e}")
            return
        dur = max(25, int(round(self.project.fps * 3)))
        c = self.view.add_sticker_clip(spec, png, dur=dur)
        if c is None:
            return
        c.scale = 0.55              # 花字默认比贴纸大一些，压住字幕位置
        self._refresh_inspector()
        self._mark_dirty(True)
        self._on_playhead(self.view.playhead, self.project.duration)
        self._on_status(f"花字「{spec.get('text') or ''}」已加到 V2")

    def _add_sticker(self, spec: dict):
        from ..engine import stickers as stk
        try:
            png = str(stk.render(spec, self.comp.root))
        except Exception as e:      # noqa: BLE001
            self._on_status(f"贴纸生成失败：{e}")
            return
        dur = max(25, int(round(self.project.fps * 3)))
        c = self.view.add_sticker_clip(spec, png, dur=dur)
        if c is None:
            return
        self._refresh_inspector()
        self._mark_dirty(True)
        self._on_playhead(self.view.playhead, self.project.duration)

    def load_project(self, project):
        """换工程（新建 / 打开 / 冒烟用）：重置时间轴视图、撤销栈与预览模式"""
        from ..model.commands import UndoStack
        # 旧工程的抠像/跟踪还在跑就先收手，别让它们算完落到新工程里
        for w in (getattr(self, "_matte_job", None), getattr(self, "_track_job", None),
                  getattr(self, "_stab_job", None), getattr(self, "_reframe_job", None)):
            try:
                if w is not None and w.isRunning() and hasattr(w, "cancel"):
                    w.cancel()
            except Exception:
                pass
        try:
            dlg = getattr(self, "_mc_grid", None)
            if dlg is not None:
                dlg.close()                 # 换工程：旧宫格（抓帧线程）一起收
                self._mc_grid = None
        except Exception:
            pass
        self.project = project
        # v0.7.42：贴纸 / 图形的 PNG 缓存在 runtime/cache，被清掉时按参数重画
        try:
            from ..engine import stickers as _stk
            for _c in project.all_clips():
                if getattr(_c, "sticker", None):
                    _p = _stk.ensure(_c, self.comp.root)
                    if _p:
                        _c.src = _p
        except Exception:      # noqa: BLE001  贴纸重画失败不该拦住打开工程
            pass
        # v0.7.40：预览区比例跟工程画布（竖屏工程不再按 16:9 显示）
        if hasattr(self, "stage"):
            self.stage.set_canvas(*project.canvas())
        if hasattr(self, "audio"):
            self.audio.project = project
            self.audio._sync_master()
        if hasattr(self, "proj_name"):
            self.proj_name.setText(project.name or "未命名工程")
        self.setWindowTitle(f"PigHoush Cut · {project.name or '未命名工程'}")
        self.view.project = project
        self.view.fps = project.fps
        self._update_fps_labels()
        self.comp.set_proxy_spec(getattr(project, "proxy_height", 540),
                                 getattr(project, "proxy_crf", 26))
        if hasattr(self, "proxy_badge"):
            self.proxy_badge.setText(f"代理 {self._proxy_spec_text()}")
        self.view.selection.clear()
        self.view.playhead = 0
        self.view.scroll_x = 0.0
        self.view.undo_stack = UndoStack(depth=self._undo_depth())
        self.view.undo_stack.changed = self.view._on_undo_changed
        self.view.setMinimumHeight(self.view.height_hint())
        self.view.update()
        # v0.8.30：打开工程就按窗口自适应。短工程（5 秒宣传片、15 秒短视频）
        # 原来停在固定 8px/s，只占左边一小截；长工程也能一眼看到全貌，
        # 想细看再自己缩放 —— 「适应」按钮的行为没变。
        self.view.zoom_fit()
        self._fit_timeline_height()
        self._pmode = "clip"
        self._comp_busy = False
        self._comp_then = None
        self._on_playhead(0, project.duration)
        self._refresh_inspector()
        # 换了工程，AI 卡片的"完成 3 条"属于上一个工程：清回 idle，正在跑的也停掉
        if hasattr(self, "_ai_runner"):
            self._ai_runner.stop_all()
            for k in ("subtitle", "deword", "scene", "script"):
                self.ai.set_state(k, IDLE)
        # 大素材先压代理：后台跑，预览命中代理后才快
        self._warm_proxies()
        self._seq_sync()
        # v0.8.43：接口服务开着时，换工程要跟着重挂，否则接口还在读上一份
        self._api_after_project_load()

    # ---------- AI 接口服务（v0.8.43） ----------
    def _open_api_panel(self, checked=False):
        from .api_panel import open_panel
        try:
            open_panel(self)
        except Exception as e:                 # noqa: BLE001 —— 面板起不来不该崩主窗口
            self._on_status(f"AI 接口面板打不开：{e}")

    def _api_after_project_load(self):
        svc = getattr(self, "_api_svc", None)
        if svc is None or not svc.running:
            return
        try:
            svc.restart(svc.info.get("port") or 0)
            self._on_status(f"AI 接口服务已跟着新工程重挂 · 端口 {svc.info.get('port')}")
        except Exception as e:                 # noqa: BLE001
            self._on_status(f"AI 接口服务重挂失败：{e}")

    # ---------- 多时间线（v0.7.84） ----------
    def _seq_sync(self):
        """把工程里的时间线列表刷到下拉框；当前条高亮。"""
        box = getattr(self, "seq_box", None)
        if box is None:
            return
        try:
            p = self.project
            p.sync_sequence()          # 先对齐当前线的快照，片段数才准
            box.blockSignals(True)
            box.clear()
            for i, s in enumerate(p.sequences):
                n = len([c for t in s.tracks for c in t.clips])
                box.addItem(f"{s.name}  ({n})", i)
            box.setCurrentIndex(max(0, min(int(p.seq_index or 0), len(p.sequences) - 1)))
            box.blockSignals(False)
            if hasattr(self, "seq_add_btn"):
                self.seq_add_btn.setEnabled(True)
        except Exception:       # noqa: BLE001  刷新失败不该拦住工程加载
            pass

    def _on_seq_pick(self, row):
        """下拉选了一条时间线：切过去（等价于换一次工程视图）。"""
        if isinstance(row, str):           # PySide 偶尔按文本重载发信号
            row = self.seq_box.currentIndex()
        try:
            idx = int(self.seq_box.itemData(row))
        except (TypeError, ValueError):
            return
        if idx == int(getattr(self.project, "seq_index", 0) or 0):
            return
        if not self.project.switch_sequence(idx):
            return
        self.load_project(self.project)
        nm = self.project.sequences[idx].name if self.project.sequences else ""
        self._on_status(f"已切到「{nm}」")

    def _seq_menu(self):
        p = self.project
        if not p.sequences:
            p.sync_sequence()
        cur = p.cur_sequence()
        m = QMenu(self)
        m.addAction("新建空白时间线", lambda: self._seq_new(False))
        m.addAction("复制当前时间线", lambda: self._seq_new(True))
        m.addSeparator()
        a = m.addAction("重命名当前时间线…", self._seq_rename)
        d = m.addAction("删除当前时间线", self._seq_delete)
        d.setEnabled(len(p.sequences) > 1)
        if cur is not None:
            m.setToolTipsVisible(True)
            a.setToolTip(cur.name)
        m.exec(self.seq_add_btn.mapToGlobal(self.seq_add_btn.rect().bottomLeft()))

    def _seq_new(self, copy_current: bool):
        p = self.project
        idx = p.new_sequence(copy_current=copy_current)
        p.switch_sequence(idx)
        self.load_project(p)
        self._on_status(f"已新建「{p.sequences[idx].name}」"
                        + ("（复制自当前线）" if copy_current else "（空白）"))

    def _seq_rename(self):
        p = self.project
        if not p.sequences:
            return
        i = int(p.seq_index or 0)
        old = p.sequences[i].name
        text, ok = QInputDialog.getText(self, "重命名时间线", "名称：", text=old)
        if not ok:
            return
        if p.rename_sequence(i, text):
            self._seq_sync()
            self._on_status(f"时间线改名为「{p.sequences[i].name}」")

    def _seq_delete(self):
        p = self.project
        if len(p.sequences) <= 1:
            self._on_status("至少要留一条时间线")
            return
        i = int(p.seq_index or 0)
        nm = p.sequences[i].name
        if QMessageBox.question(self, "删除时间线", f"删除「{nm}」？内容不可恢复。") \
                != QMessageBox.Yes:
            return
        if p.delete_sequence(i):
            self.load_project(p)
            self._on_status(f"已删除「{nm}」")

    # ---------- 预览代理（v0.7.8 · P1 #15） ----------
    def _proxy_sources(self) -> list[str]:
        """工程里真正需要代理的视频源（去重、按当前目标高度过滤）"""
        h = int(getattr(self.project, "proxy_height", 540) or 540)
        seen, out = set(), []
        for c in self.project.all_clips():
            if c.track not in ("video", "overlay") or not c.src:
                continue
            key = c.src.lower()
            if key in seen:
                continue
            seen.add(key)
            try:
                if proxy_mod.needs_proxy(c.src, h):
                    out.append(c.src)
            except Exception:       # noqa: BLE001
                pass
        return out

    def _proxy_spec_text(self) -> str:
        h = int(getattr(self.project, "proxy_height", 540) or 540)
        q = int(getattr(self.project, "proxy_crf", 26) or 26)
        return f"{h}p · CRF{q}"

    def _fps_now(self) -> int:
        return max(1, int(getattr(self.project, "fps", FPS) or FPS))

    def _update_fps_labels(self):
        fps = self._fps_now()
        set_ui_fps(fps)
        if hasattr(self, "tl_stat") and not self.view.selection:
            self.tl_stat.setText(f"{fps} fps · 帧对齐 · 吸附 8px")
        if hasattr(self, "fmt_label"):
            cw, ch = self.project.canvas() if hasattr(self.project, "canvas") else (1920, 1080)
            self.fmt_label.setText(f"工程：{cw}×{ch} · {fps}fps · 立体声 48kHz")

    # ---------- v0.7.40 画面比例 / 背景填充 ----------
    def set_canvas(self, w: int, h: int, *, status: bool = True):
        """换工程画布：片段仍按 contain 居中，多出的区域交给背景填充。"""
        w = max(CANVAS_MIN, min(CANVAS_MAX, int(w or 1920)))
        h = max(CANVAS_MIN, min(CANVAS_MAX, int(h or 1080)))
        w -= w % 2
        h -= h % 2
        if (w, h) == self.project.canvas():
            if status:
                self._on_status(f"画布已是 {w}×{h}")
            return
        cur = self.project.canvas()
        # v0.8.14：画布/背景以前直接改属性、不进撤销栈（Ctrl+Z 撤不回来），现在一条撤销
        self.view.undo_stack.push(BatchCommand(label="画面比例", cmds=[
            SetProjectAttr(project=self.project, attr="canvas_w", before=cur[0], after=w),
            SetProjectAttr(project=self.project, attr="canvas_h", before=cur[1], after=h),
        ]))
        self._mark_dirty(True)
        self._after_canvas_change()
        if status:
            self._on_status(f"画布 {w}×{h} · 旧预览已失效，按空格重渲")

    def set_bg_fill(self, kind: str, *, status: bool = True):
        """背景填充：black / color / blur"""
        kind = kind if kind in {k for _n, k in BG_FILLS} else "black"
        before = str(self.project.bg_fill or "black")
        if before == kind:
            if status:
                self._on_status(f"背景已是{bg_name(kind)}")
            return
        self.view.undo_stack.push(SetProjectAttr(project=self.project, attr="bg_fill",
                                                 before=before, after=kind))
        self._mark_dirty(True)
        self._after_canvas_change()
        if status:
            extra = ""
            if kind == "color":
                extra = f"（{self.project.bg_color}）"
            elif kind == "blur":
                extra = f"（σ{float(self.project.bg_blur):.0f}）"
            self._on_status(f"背景填充 {bg_name(kind)}{extra} · 按空格重渲")

    def _after_canvas_change(self):
        """画布 / 背景变了：预览比例跟着变，旧成片丢掉，等下次播放按新 sig 重渲。"""
        proj = self.project
        if hasattr(self, "stage"):
            self.stage.set_canvas(*proj.canvas())
            self.stage.clear_still()
            try:
                self.stage.player.close()
            except Exception:
                pass
            self.stage._loaded = False
            self.stage.set_busy_text(None)
            if getattr(self, "_guides", ""):
                self.stage.set_guides(self._guides)   # mpv 重建后补回辅助线
            self.stage.update()
        self._pmode = "none"
        self._update_fps_labels()
        if hasattr(self, "view"):
            self.view.update()

    # ---------- v0.7.40 工程主音量 ----------
    def _on_master_live(self, db: float):
        self.project.master_db = max(-24.0, min(12.0, float(db)))

    def _on_master_commit(self, before: float, after: float):
        if abs(float(before) - float(after)) < 0.01:
            return
        self.view.undo_stack.push(SetProjectAttr(project=self.project, attr="master_db",
                                                 before=float(before), after=float(after)))
        self._mark_dirty(True)
        self._after_canvas_change()          # 旧成片音量不对了，重渲
        tip = "0 dB" if abs(after) < 0.5 else f"{after:+.0f} dB"
        self._on_status(f"主音量 {tip} · 按空格重渲")

    # ---------- v0.7.40 预览辅助线 ----------
    def _set_guides(self, kind: str):
        kind = kind if kind in ("grid", "safe") else ""
        self._guides = kind
        for k, act in getattr(self, "_guide_acts", {}).items():
            act.setChecked(k == kind)
        if hasattr(self, "guide_btn"):
            self.guide_btn.setText({"": "网格 · 关", "grid": "网格 · 三分",
                                    "safe": "网格 · 安全"}[kind])
        self.stage.set_guides(kind)
        self._on_status({"": "辅助线已关闭（不影响成片）",
                         "grid": "三分网格已开（不影响成片）",
                         "safe": "安全区已开：外框 90% 动作安全 / 内框 80% 字幕安全"}[kind])

    def _sync_canvas_menu(self):
        cur = self.project.canvas()
        for act in self._canvas_menu.actions():
            d = act.data()
            act.setChecked(isinstance(d, tuple) and tuple(d) == cur)

    def _sync_bg_menu(self):
        cur = str(self.project.bg_fill or "black")
        for act in self._bg_menu.actions():
            d = act.data()
            if d:
                act.setChecked(d == cur)

    def _open_canvas_custom(self):
        w, h = self.project.canvas()
        text, ok = QInputDialog.getText(
            self, "自定义画布", "宽×高（像素，64–7680，自动取偶）：",
            text=f"{w}x{h}")
        if not ok or not text.strip():
            return
        raw = text.lower().replace("×", "x").replace("*", "x").replace(" ", "")
        try:
            a, b = raw.split("x", 1)
            nw, nh = int(a), int(b)
        except (ValueError, TypeError):
            QMessageBox.warning(self, "画布", "格式应为 宽x高，例如 1080x1920")
            return
        self.set_canvas(nw, nh)

    def _open_bg_color(self):
        cur = QColor(str(self.project.bg_color or "#ffffff"))
        if not cur.isValid():
            cur = QColor("#ffffff")
        c = QColorDialog.getColor(cur, self, "背景颜色")
        if not c.isValid():
            return
        before_color = str(self.project.bg_color or "#ffffff")
        before_fill = str(self.project.bg_fill or "black")
        cmds = [SetProjectAttr(project=self.project, attr="bg_color",
                               before=before_color, after=c.name())]
        if before_fill != "color":
            cmds.append(SetProjectAttr(project=self.project, attr="bg_fill",
                                       before=before_fill, after="color"))
        self.view.undo_stack.push(cmds[0] if len(cmds) == 1 else BatchCommand(label="背景颜色", cmds=cmds))
        self._mark_dirty(True)
        self._after_canvas_change()
        self._on_status(f"背景色 {c.name()} · 按空格重渲")

    def _open_bg_blur(self):
        val, ok = QInputDialog.getDouble(
            self, "模糊强度", "σ（2–80，越大越糊）：",
            float(getattr(self.project, "bg_blur", 28.0) or 28.0), 2.0, 80.0, 1)
        if not ok:
            return
        before_blur = float(getattr(self.project, "bg_blur", 28.0) or 28.0)
        before_fill = str(self.project.bg_fill or "black")
        cmds = [SetProjectAttr(project=self.project, attr="bg_blur",
                               before=before_blur, after=float(val))]
        if before_fill != "blur":
            cmds.append(SetProjectAttr(project=self.project, attr="bg_fill",
                                       before=before_fill, after="blur"))
        self.view.undo_stack.push(cmds[0] if len(cmds) == 1 else BatchCommand(label="背景模糊", cmds=cmds))
        self._mark_dirty(True)
        self._after_canvas_change()
        self._on_status(f"背景模糊 σ{val:.0f} · 按空格重渲")

    def _open_project_settings(self):
        """v0.7.26：工程帧率。按秒等长折算片段/关键帧/标记，整份可撤销。"""
        old = self._fps_now()
        n = len(self.project.all_clips())
        dlg = QDialog(self)
        dlg.setObjectName("ExportDlg")
        dlg.setWindowTitle("工程设置")
        dlg.setMinimumWidth(420)
        dlg.setStyleSheet(self.styleSheet())
        lay = QVBoxLayout(dlg)
        lay.setContentsMargins(18, 16, 18, 14)
        lay.setSpacing(9)
        tip = QLabel("帧率决定时间轴帧号与成片基准；切换按秒等长换算，片段总时长不变。")
        tip.setObjectName("ExportDlgHint")
        tip.setWordWrap(True)
        lay.addWidget(tip)

        row = QHBoxLayout()
        lb = QLabel("工程帧率")
        lb.setObjectName("ExportDlgHint")
        row.addWidget(lb)
        cb = QComboBox()
        cb.setObjectName("ExportCombo")
        for val, text in ((24, "24 fps · 电影感"), (25, "25 fps · PAL / 通用"),
                          (30, "30 fps · 平台常规"), (50, "50 fps · 高帧"),
                          (60, "60 fps · 高帧")):
            cb.addItem(text, val)
        cb.setCurrentIndex(max(0, cb.findData(old)))
        row.addWidget(cb, 1)
        lay.addLayout(row)

        note = QLabel(f"当前 {n} 段、{self.project.duration / old:.2f} 秒；"
                      "关掉代理/缓存后下次预览按新帧率重渲。源素材不改，导出仍按秒取画面。")
        note.setObjectName("ExportDlgHint")
        note.setWordWrap(True)
        lay.addWidget(note)

        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btns.button(QDialogButtonBox.Ok).setText("转换并应用")
        btns.button(QDialogButtonBox.Cancel).setText("取消")
        btns.accepted.connect(dlg.accept)
        btns.rejected.connect(dlg.reject)
        lay.addWidget(btns)
        if dlg.exec() != QDialog.Accepted:
            return
        new = int(cb.currentData() or old)
        if new == old:
            self._on_status("工程帧率未变化")
            return
        if n and not self._confirm_fps_change(old, new):
            return
        self.view.undo_stack.push(SetProjectFps(self.project, new))
        self.view.fps = new
        self._update_fps_labels()
        self._on_playhead(self.view.playhead, self.project.duration)
        self._refresh_inspector()
        self.view.update()
        self._mark_dirty(True)
        self._on_status(f"工程帧率 {old} → {new} fps · 已按秒等长转换 · 可撤销")

    def _confirm_fps_change(self, old: int, new: int) -> bool:
        r = QMessageBox(self)
        r.setObjectName("ExportDlg")
        r.setWindowTitle("确认切换工程帧率")
        r.setIcon(QMessageBox.Question)
        r.setText(f"把 {old} fps 工程转成 {new} fps？")
        r.setInformativeText(
            "片段起点/时长/源入点、关键帧、转场、淡入淡出、标记都会按秒等长折算；"
            "当前预览缓存会失效并按新帧率重建。此操作可 Ctrl+Z 撤销。")
        r.setStandardButtons(QMessageBox.Ok | QMessageBox.Cancel)
        r.button(QMessageBox.Ok).setText("转换")
        r.button(QMessageBox.Cancel).setText("取消")
        return r.exec() == QMessageBox.Ok

    def _open_proxy_settings(self):
        """v0.7.24：工程级代理规格（高度 + 画质），只影响预览，不影响导出"""
        h0 = int(getattr(self.project, "proxy_height", 540) or 540)
        q0 = int(getattr(self.project, "proxy_crf", 26) or 26)
        dlg = QDialog(self)
        dlg.setObjectName("ExportDlg")          # 复用导出对话框的深色底
        dlg.setWindowTitle("预览代理规格")
        dlg.setMinimumWidth(400)
        dlg.setStyleSheet(self.styleSheet())    # 顶层弹窗不继承主窗 QSS，手动套同一套主题
        lay = QVBoxLayout(dlg)
        lay.setContentsMargins(18, 16, 18, 14)
        lay.setSpacing(9)
        tip = QLabel("代理只用于时间轴预览；导出、封面、GIF 始终读原片。")
        tip.setObjectName("ExportDlgHint")
        tip.setWordWrap(True)
        lay.addWidget(tip)

        row1 = QHBoxLayout()
        lb_h = QLabel("分辨率")
        lb_h.setObjectName("ExportDlgHint")
        row1.addWidget(lb_h)
        cb_h = QComboBox()
        cb_h.setObjectName("ExportCombo")
        for text, val in (("360p · 省内存", 360), ("540p · 均衡（推荐）", 540),
                          ("720p · 更清晰", 720)):
            cb_h.addItem(text, val)
        cb_h.setCurrentIndex(max(0, cb_h.findData(h0)))
        row1.addWidget(cb_h, 1)
        lay.addLayout(row1)

        row2 = QHBoxLayout()
        lb_q = QLabel("画质")
        lb_q.setObjectName("ExportDlgHint")
        row2.addWidget(lb_q)
        cb_q = QComboBox()
        cb_q.setObjectName("ExportCombo")
        for text, val in (("高性能 · CRF 28", 28), ("均衡 · CRF 26", 26),
                          ("更清晰 · CRF 23", 23)):
            cb_q.addItem(text, val)
        cb_q.setCurrentIndex(max(0, cb_q.findData(q0)))
        row2.addWidget(cb_q, 1)
        lay.addLayout(row2)

        note = QLabel("改完会重建工程内大素材的代理；小素材（≤720p）不做代理。")
        note.setWordWrap(True)
        note.setObjectName("ExportDlgHint")
        lay.addWidget(note)

        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btns.button(QDialogButtonBox.Ok).setText("应用并重建")
        btns.button(QDialogButtonBox.Cancel).setText("取消")
        btns.accepted.connect(dlg.accept)
        btns.rejected.connect(dlg.reject)
        lay.addWidget(btns)
        if dlg.exec() != QDialog.Accepted:
            return
        h = int(cb_h.currentData() or 540)
        crf = int(cb_q.currentData() or 26)
        if (h, crf) == (h0, q0):
            self._on_status("代理规格未变化")
            return
        self.project.proxy_height = h
        self.project.proxy_crf = crf
        self.comp.set_proxy_spec(h, crf)
        self._mark_dirty(True)
        if hasattr(self, "proxy_badge"):
            self.proxy_badge.setText(f"代理 {self._proxy_spec_text()}")
        self._on_status(f"代理规格已切换 · {self._proxy_spec_text()} · 正在重建")
        self._warm_proxies(force=True)

    def _warm_proxies(self, force: bool = False):
        if os.environ.get("PIGCUT_NO_PROXY") == "1":
            return                          # 冒烟/无头跑批：别让代理线程掺进来
        if self._proxy_worker is not None and self._proxy_worker.isRunning():
            return
        h = int(getattr(self.project, "proxy_height", 540) or 540)
        crf = int(getattr(self.project, "proxy_crf", 26) or 26)
        self.comp.set_proxy_spec(h, crf)
        srcs = self._proxy_sources()
        if force:
            for s in srcs:
                _p = proxy_mod.path_for(s, ROOT / "runtime" / "cache", h, crf)
                try:
                    _p.unlink(missing_ok=True)
                except OSError:
                    pass
        if not srcs:
            if hasattr(self, "proxy_badge"):
                self.proxy_badge.setText(f"代理 {self._proxy_spec_text()} · 无需")
            return
        if hasattr(self, "proxy_badge"):
            self.proxy_badge.setText(f"代理 0/{len(srcs)}")
        w = _ProxyWarmer(srcs, ROOT, h, crf, self)
        w.tick.connect(self._on_proxy_tick)
        w.done.connect(self._on_proxy_done)
        self._proxy_worker = w
        w.start()

    def _on_proxy_tick(self, i: int, n: int, name: str):
        if hasattr(self, "proxy_badge"):
            self.proxy_badge.setText(f"代理 {i}/{n}")

    def _on_proxy_done(self, made: int):
        self._proxy_worker = None
        if hasattr(self, "proxy_badge"):
            self.proxy_badge.setText(f"代理 {self._proxy_spec_text()} · "
                                     + ("就绪" if made else "原片"))

    def _set_proxy_enabled(self, on: bool):
        self.comp.proxy_enabled = bool(on)
        self._on_status("预览代理已开启 · 大素材拖拽更快"
                        if on else "预览代理已关闭 · 预览读原片")

    # ---------- 工程文件（OTIO JSON） ----------
    def _mark_dirty(self, dirty: bool = True):
        self._dirty = bool(dirty)
        if hasattr(self, "save_state"):
            self.save_state.setText("● 未保存" if dirty else "● 已保存")
            color = P["accent_soft"] if dirty else P["ruler_text"]
            # 局部样式会盖掉 qss 的 #SaveState 规则，字号得跟着写回来
            self.save_state.setStyleSheet(f"font-size:11px;color:{color};")
        if dirty and hasattr(self, "_auto_timer"):
            self._auto_timer.start()          # 改动后 3 s 静默再落槽

    # ---------- 自动保存 / 崩溃恢复 / 最近文件 ----------
    def _autosave_now(self):
        """把当前工程写进自动保存槽。已经保存干净（无未存改动）就不写。"""
        if not getattr(self, "_dirty", False):
            return
        try:
            autosave.write(self.project, self.proj_path, self._media_items())
            self._auto_last = __import__("time").time()
        except Exception as e:                   # 落盘失败不该打断剪辑
            self._on_status(f"自动保存失败 · {e}")
            return
        # v0.7.98b：自动保存不再顺手刷缓存徽标 —— 徽标只是菜单里的一行字，
        # 却要整盘盘点缓存目录（上千文件、4.5 秒 stat），卡在主线程上。
        # 改到打开缓存菜单 / 清理完 / 启动时再算，且 total_mb 自带 10 秒 TTL。

    def _check_recovery(self):
        """启动时查崩溃残留：有比工程新的槽就问一句要不要恢复"""
        try:
            pend = autosave.pending()
        except Exception:
            return
        if not pend:
            return
        r = pend[0]
        box = QMessageBox(self)
        box.setWindowTitle("发现未保存的自动备份")
        box.setText(f"「{r['name']}」有一份 {r['time']} 的自动备份"
                    + ("（原工程文件已找不到）" if r["orphan"] else "，比工程文件新。"))
        box.setInformativeText(f"备份内容：{r['clips']} 段 · 总长 {r['dur']} 帧。\n"
                               "恢复后工程会回到上次自动保存的状态，你可以再保存覆盖。")
        box.setStandardButtons(QMessageBox.Yes | QMessageBox.No | QMessageBox.Discard)
        for btn, text in ((QMessageBox.Yes, "恢复"), (QMessageBox.No, "忽略（本次再问）"),
                          (QMessageBox.Discard, "丢弃备份")):
            b = box.button(btn) if hasattr(box, "button") else None
            if b is not None:
                b.setText(text)
        box.setDefaultButton(QMessageBox.Yes)
        act = box.exec()
        if act == QMessageBox.Yes:
            self._restore_slot(r["slot"])
        elif act == QMessageBox.Discard:
            for item in pend:
                autosave.clear(item["src"] or None)
            self._on_status(f"已丢弃 {len(pend)} 份自动备份")

    def _restore_slot(self, slot_path: str):
        try:
            project, items, src, meta = autosave.restore(slot_path)
        except Exception as e:
            QMessageBox.warning(self, "恢复失败", f"这份备份读不出来：{e}")
            return
        self.proj_path = Path(src) if src else None
        self.load_project(project)
        if hasattr(self, "media_lib"):
            self.media_lib.clear_items()
            self.media_lib.add_items(items or [])
            self._refresh_media_groups()
        self._mark_dirty(True)                    # 恢复出来的东西还没存过
        self._on_status(f"已恢复自动备份 · {len(project.all_clips())} 段"
                        + (f" · 原工程 {Path(src).name}" if src else " · 尚无工程文件"))

    def _recent(self) -> list[str]:
        raw = self.qs.value("recent", "") if hasattr(self, "qs") else ""
        if isinstance(raw, str):
            return [p for p in raw.split("|") if p]
        return [str(p) for p in (raw or [])]

    def _push_recent(self, path):
        p = str(Path(path).resolve())
        lst = [x for x in self._recent() if x != p]
        lst.insert(0, p)
        self.qs.setValue("recent", "|".join(lst[:8]))

    def _rebuild_recent(self):
        m = self._recent_menu
        m.clear()
        lst = [p for p in self._recent() if Path(p).exists()]
        if not lst:
            act = m.addAction("（还没有打开过工程）")
            act.setEnabled(False)
            return
        for p in lst:
            act = m.addAction(Path(p).name)
            act.setToolTip(p)
            act.setData(p)
        m.addSeparator()
        act = m.addAction("清空列表")
        act.setData("")

    def _on_recent(self, act):
        p = act.data()
        if p == "":
            self.qs.setValue("recent", "")
            self._on_status("已清空最近打开列表")
            return
        if p and Path(p).exists():
            self.open_project(p)
        else:
            self._on_status("这个工程文件已经不在了")

    def _refresh_cache_badge(self, force: bool = False):
        """刷新菜单里的「清理缓存…（xx MB）」；3 秒内重复调用直接跳过。

        v0.7.98b：`total_mb()` 原来是「遍历 cache 目录逐文件 stat」，缓存里
        分段代理片上千个文件时要 4 秒多，同步跑在 UI 线程上，拖滑杆时正好
        撞上就整窗卡住。现在扫描走 scandir + 结果缓存，徽标本身也限流。
        """
        import time as _t
        now = _t.time()
        if not force and (now - getattr(self, "_cache_badge_t", 0.0)) < 3.0:
            return
        self._cache_badge_t = now
        try:
            mb = cache_mod.total_mb()
        except Exception:
            return
        if hasattr(self, "_cache_act"):
            self._cache_act.setText(f"清理缓存…（{mb:.0f} MB）" if mb else "清理缓存…")

    def _open_cache_clean(self):
        """缓存盘点 + 清理：列出各类占用，可选"全清"或"只清 30 天前"（明细直接写进正文）"""
        rows = cache_mod.scan()

        def fmt_t(ts):
            return __import__("time").strftime("%Y-%m-%d", __import__("time").localtime(ts)) if ts else "—"

        lines = []
        total = 0.0
        small_mb = 0.0
        small_n = 0
        for r in rows:
            total += r["mb"]
            if not r["files"]:
                continue
            if r["mb"] >= 1.0:
                lines.append(f"{r['label']}：{r['mb']:.1f} MB · {r['files']} 个 · 最旧 {fmt_t(r['oldest'])}")
            else:
                small_mb += r["mb"]
                small_n += 1
        if small_n:
            lines.append(f"其余 {small_n} 类合计 {small_mb:.2f} MB")
        box = QMessageBox(self)
        box.setWindowTitle("缓存")
        box.setText(f"临时文件共 {total:.1f} MB")
        # 明细直接进正文：Qt 内建的"展开/收起明细"按钮是英文，且一点就变 Hide Details
        box.setInformativeText("\n".join(lines) + "\n\n都是删了会自己重建的中间文件。"
                               "推荐清理＝分段/预览 7 天前的，未归类（测试残留）直接清，其余 30 天前的"
                               "（导出临时全清）；AI 转写与智能抠像删了最慢，要重跑。")
        # 标准按钮在没装中文翻译包时会显示英文，且顺序由平台决定 —— 自定义三个按钮按左到右排
        brec = box.addButton("按推荐清理", QMessageBox.AcceptRole)
        ball = box.addButton("全部清空", QMessageBox.DestructiveRole)
        bno = box.addButton("取消", QMessageBox.RejectRole)
        box.setDefaultButton(brec)
        box.setEscapeButton(bno)
        box.exec()
        clicked = box.clickedButton()
        if clicked is None or clicked is bno:
            return
        res = cache_mod.clean(days=None if clicked is brec else 0)
        n = res["files"]
        mb = res["mb"]
        self._refresh_cache_badge()
        self._on_status(f"清理{'推荐策略' if clicked is brec else '全部'}缓存 · 删 {n} 个文件 · 释放 {mb} MB")
        QMessageBox.information(self, "清理完成", f"删了 {n} 个文件，释放 {mb} MB。\n"
                                f"（{res['before_mb']:.1f} MB → {res['after_mb']:.1f} MB）\n" + "\n".join(
                                    f"{cache_mod.label_of(k)}：{v[0]} 个 / {v[1]} MB"
                                    for k, v in res["done"].items() if v[0]))

    def _on_edited(self):
        """撤销栈有变化就代表模型被动过（撤销/重做同样算未保存）"""
        self._mark_dirty(True)

    def _confirm_discard(self) -> bool:
        """有未保存改动时问一句；返回 True 表示可以继续

        v0.7.111：脚本/跑批环境（PIGCUT_NO_CONFIRM=1）里没人点按钮，
        box.exec() 会永远挂住整个关窗流程（以前被误判成 mpv 析构卡死）。
        非交互场景一律按“不保存，直接继续”。
        """
        if not self._dirty:
            return True
        if os.environ.get("PIGCUT_NO_CONFIRM", "") == "1":
            print("[close] PIGCUT_NO_CONFIRM=1：跳过保存确认，按“不保存”处理", flush=True)
            return True
        box = QMessageBox(self)
        box.setWindowTitle("还有未保存的修改")
        box.setText(f"「{self.project.name}」有未保存的修改。")
        box.setInformativeText("先保存再继续吗？")
        box.setStandardButtons(QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel)
        box.setDefaultButton(QMessageBox.Save)
        # 没装 Qt 中文翻译包，标准按钮会显示 Save/Discard/Cancel，手动改成中文
        for btn, text in ((QMessageBox.Save, "保存"),
                          (QMessageBox.Discard, "不保存"),
                          (QMessageBox.Cancel, "取消")):
            b = box.button(btn) if hasattr(box, "button") else None
            if b is not None:
                b.setText(text)
        r = box.exec()
        if r == QMessageBox.Cancel:
            return False
        if r == QMessageBox.Save:
            return bool(self.save_project())
        return True

    def new_project(self):
        if not self._confirm_discard():
            return
        old = self.proj_path                       # 旧工程已经存好，槽没用了
        if old:
            autosave.clear(old)
        self.proj_path = None
        self.load_project(empty_project("未命名工程"))
        autosave.clear(None)                       # 未命名工程上一次的残留
        if hasattr(self, "media_lib"):
            self.media_lib.clear_items()          # 新工程 = 空素材库
            self._refresh_media_groups()
        self._mark_dirty(False)
        self._on_status("新建工程 · 5 条空轨道")

    def open_project(self, path: str | None = None):
        if not self._confirm_discard():
            return
        if not path:
            proj_dir = ROOT / "projects"
            proj_dir.mkdir(parents=True, exist_ok=True)
            path, _ = QFileDialog.getOpenFileName(
                self, "打开工程", str(proj_dir),
                "PigHoush Cut 工程 (*.otio);;JSON (*.json);;所有文件 *")
            if not path:
                return
        try:
            project, items, fixed = otio.load_bundle(path)
        except ValueError as e:
            QMessageBox.warning(self, "打不开这个工程", str(e))
            self._on_status(f"打开失败 · {e}")
            return
        self.proj_path = Path(path)
        self.load_project(project)
        if hasattr(self, "media_lib"):
            self.media_lib.clear_items()
            self.media_lib.add_items(items or [])     # countChanged 会自己刷计数
            self._refresh_media_groups()
        missing = sum(1 for c in project.all_clips()
                      if getattr(c, "matte", None) and not c.is_matte)
        note = (f" · 注意：{missing} 段抠像缓存缺失，已临时回退原片；"
                "检查器点“重新生成”可恢复") if missing else ""
        if fixed:
            self._on_status(f"已打开 {Path(path).name} · 重链 {len(fixed)} 条素材{note}")
        else:
            self._on_status(f"已打开 {Path(path).name} · {len(project.all_clips())} 段"
                            + (f" · {len(items)} 素材" if items else "") + note)
        self._mark_dirty(False)
        autosave.clear(path)              # 刚打开 = 干净，这份槽作废
        self._push_recent(path)
        self._refresh_cache_badge()

    def _media_items(self) -> list:
        return list(getattr(self.media_lib, "items", []) or [])

    def save_project(self, as_new: bool = False, path: str | None = None) -> bool:
        if not path:
            if as_new:
                self.proj_path = None
            path = self.proj_path
        if path is None:
            proj_dir = ROOT / "projects"
            proj_dir.mkdir(parents=True, exist_ok=True)
            suggest = str(proj_dir / f"{otio.safe_stem(self.project.name)}{otio.SUFFIX}")
            path, _ = QFileDialog.getSaveFileName(
                self, "保存工程", suggest, "PigHoush Cut 工程 (*.otio);;所有文件 *")
            if not path:
                return False
        media = self._media_items()          # 素材库随工程存（P2）
        try:
            saved = otio.save(self.project, path, media)
            # 文件名成了工程名，就得把新名字再写回文件的 metadata.name，
            # 否则下次打开会读回旧名（跟标题/顶栏对不上）
            if self.project.name != saved.stem:
                self.project.name = saved.stem
                otio.save(self.project, saved, media)
        except OSError as e:
            QMessageBox.warning(self, "保存失败", f"写不进去：{e}")
            self._on_status(f"保存失败 · {e}")
            return False
        self.proj_path = saved
        self.project.name = saved.stem
        if hasattr(self, "proj_name"):
            self.proj_name.setText(self.project.name)
        self.setWindowTitle(f"PigHoush Cut · {self.project.name}")
        self._mark_dirty(False)
        autosave.clear(saved)                       # 正式存过 = 槽失业
        autosave.clear(None)                        # 从"未命名"存成正式文件时顺手清残留
        self._push_recent(saved)
        self._refresh_cache_badge()
        self._on_status(f"已保存 {saved.name} · {saved.stat().st_size // 1024} KB"
                        + (f" · {len(media)} 素材" if media else ""))
        return True

    # ---------- 素材包（v0.7.7 · P1 #14） ----------
    def export_bundle(self, dest: str | None = None, zip_after: bool = True):
        """把工程 + 用到的素材收成一个可整包搬走的文件夹（另存一份 zip）。

        返回后台线程对象（测试可等它跑完）；被拦截时返回 None。
        """
        if self._pack_worker is not None and self._pack_worker.isRunning():
            self._on_status("素材包正在打包，先等这一趟结束")
            return None
        if not self.project.all_clips():
            self._on_status("时间轴是空的 · 没有可打包的内容")
            return None
        if dest is None:
            parent = QFileDialog.getExistingDirectory(self, "素材包存放位置",
                                                      str(ROOT / "exports"))
            if not parent:
                return None
            stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
            folder = Path(parent) / f"{otio.safe_stem(self.project.name)}_素材包_{stamp}"
        else:
            folder = Path(dest)
        try:
            from ..io import pack
            _items, missing, _dup = pack.plan(self.project, self._media_items(), ROOT)
        except Exception as e:          # noqa: BLE001
            QMessageBox.warning(self, "打包失败", f"预检出错：{e}")
            return None
        if missing:
            r = QMessageBox.question(
                self, "有素材找不到",
                f"{len(missing)} 个素材文件不在原来的位置。\n\n继续打包？"
                "（缺失的片段会留空，清单里会记下来）",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes)
            if r != QMessageBox.Yes:
                return None
        if self._pack_dlg is not None:
            self._pack_dlg.close()
        self._pack_dlg = QProgressDialog("正在收集素材…", "取消", 0, 0, self)
        self._pack_dlg.setWindowTitle("导出素材包")
        self._pack_dlg.setWindowModality(Qt.WindowModal)
        self._pack_dlg.setMinimumDuration(0)
        self._pack_dlg.setAutoClose(False)
        self._pack_dlg.resize(420, 110)
        self._pack_dlg.show()
        w = _PackWorker(self.project, self._media_items(), ROOT, folder, zip_after, self)
        w.tick.connect(self._on_pack_tick)
        w.done.connect(self._on_pack_done)
        w.fail.connect(self._on_pack_fail)
        self._pack_worker = w
        w.start()
        return w

    def _on_pack_tick(self, i: int, n: int, label: str):
        dlg = self._pack_dlg
        if dlg is None:
            return
        try:
            dlg.setMaximum(max(1, n))
            dlg.setValue(min(i, n))
            dlg.setLabelText(f"正在打包 · {label}（{i}/{n}）")
        except RuntimeError:            # 窗口已销毁（取消/完成）后的残余进度信号
            return

    def _on_pack_done(self, res):
        if self._pack_dlg is not None:
            self._pack_dlg.close()
            self._pack_dlg = None
        self._pack_worker = None
        self.tl_stat.setText(f"素材包已导出 · {res.folder.name} · {res.summary}")
        tips = [f"目录：{res.folder}"]
        if res.zip_path:
            tips.append(f"压缩包：{res.zip_path.name}")
        if res.missing:
            tips.append(f"缺文件 {len(res.missing)} 个（清单见 manifest.json）")
        box = QMessageBox(self)
        box.setWindowTitle("素材包已导出")
        box.setText(res.summary)
        box.setInformativeText("\n".join(tips))
        open_btn = box.addButton("打开目录", QMessageBox.ActionRole)
        box.addButton("好", QMessageBox.AcceptRole)
        box.exec()
        if box.clickedButton() is open_btn:
            _open_folder(res.folder)

    def _on_pack_fail(self, msg: str):
        if self._pack_dlg is not None:
            self._pack_dlg.close()
            self._pack_dlg = None
        self._pack_worker = None
        self.tl_stat.setText("素材包导出失败")
        QMessageBox.warning(self, "打包失败", msg)

    def _center_panel(self) -> QWidget:
        p = QWidget()
        p.setObjectName("CenterPanel")
        lay = QVBoxLayout(p)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        stage_wrap = QWidget()
        sl = QVBoxLayout(stage_wrap)
        sl.setContentsMargins(16, 16, 16, 10)
        stage = PreviewStage()
        stage.setMinimumHeight(200)
        self.stage = stage
        self.stage.clipMoved.connect(self._on_clip_moved)
        self.stage.maskPtsChanged.connect(self._on_mask_pts)
        self.stage.maskTanChanged.connect(self._on_mask_tan)
        self.stage.player.posChanged.connect(self._on_player_pos)
        self.stage.player.durChanged.connect(self._on_player_dur)
        self.stage.player.stateChanged.connect(self._on_player_state)
        sl.addWidget(stage)
        lay.addWidget(stage_wrap, 1)

        tr = QWidget()
        tl = QHBoxLayout(tr)
        tl.setContentsMargins(26, 0, 26, 0)
        tl.setSpacing(12)
        self.big_tc = label("00:00:00:00", "Timecode")
        tl.addWidget(self.big_tc)
        self.total_tc = label("/ 00:00:00:00", "TimeTotal")
        tl.addWidget(self.total_tc)
        # 播放进度条（剪映那条）：播放时跟着走，拖它画面跟手，松手接着放
        self.seek_bar = QSlider(Qt.Horizontal)
        self.seek_bar.setObjectName("SeekBar")
        self.seek_bar.setRange(0, 1000)
        self.seek_bar.setValue(0)
        self.seek_bar.setMinimumWidth(140)
        self.seek_bar.setFixedHeight(20)
        self.seek_bar.setMinimumWidth(260)
        self.seek_bar.setCursor(Qt.PointingHandCursor)
        self.seek_bar.setToolTip("拖动定位 · 播放中拖动会先暂停，松手继续")
        self.seek_bar.sliderPressed.connect(self._on_seek_press)
        self.seek_bar.sliderMoved.connect(self._on_seek_move)
        self.seek_bar.sliderReleased.connect(self._on_seek_release)
        self._seeking = False
        self._seek_was_playing = False
        tl.addWidget(self.seek_bar, 1)
        tl.addStretch(0)
        prev_b = icon_btn(0xE100, 14, "上一帧")
        prev_b.clicked.connect(lambda: self._step(-1))
        tl.addWidget(prev_b)
        play = icon_btn(0xE768, 16, "播放 / 暂停")
        self.play_btn = play
        play.clicked.connect(self._toggle_play)
        play.setStyleSheet(
            'font-family:"Segoe MDL2 Assets";font-size:16px;'
            f"background:{P['play_bg']};border-color:{P['play_line']};color:{P['accent']};"
        )
        tl.addWidget(play)
        next_b = icon_btn(0xE101, 14, "下一帧")
        next_b.clicked.connect(lambda: self._step(1))
        tl.addWidget(next_b)
        self.tl_btn = QPushButton("整条时间轴")
        self.tl_btn.setObjectName("GhostBtn")
        self.tl_btn.setToolTip("把 V1 + V2 + 音频压成一条代理片播放，播放头跟着走")
        self.tl_btn.clicked.connect(self.toggle_composite_play)
        tl.addWidget(self.tl_btn)

        # 播放条：倍速 / 音量 / 全屏（原来这三个只是 label）
        self.rate_cb = QComboBox()
        self.rate_cb.setObjectName("ExportCombo")
        self.rate_cb.setFixedWidth(68)
        for r in (0.5, 1.0, 1.5, 2.0):
            self.rate_cb.addItem(f"{r:.1f}x", r)
        self.rate_cb.setCurrentIndex(1)
        self.rate_cb.currentIndexChanged.connect(self._on_rate_changed)
        self.rate_cb.setToolTip("预览倍速（与片段速度叠加）")
        tl.addWidget(self.rate_cb)

        self.vol_btn = QPushButton("♪ 0 dB")
        self.vol_btn.setObjectName("GhostBtn")
        self.vol_btn.setFixedWidth(78)
        self.vol_btn.setToolTip("预览音量 / 静音")
        vmenu = QMenu(self.vol_btn)
        for db in (0, 3, 6, -3, -6, -12, -24):
            act = vmenu.addAction("0 dB" if db == 0 else f"{db:+d} dB")
            act.setData(db)
        vmenu.addSeparator()
        self._mute_act = vmenu.addAction("静音")
        self._mute_act.setCheckable(True)
        vmenu.triggered.connect(self._on_vol_menu)
        self.vol_btn.setMenu(vmenu)
        tl.addWidget(self.vol_btn)

        # v0.7.40 预览辅助线：三分网格 / 安全区
        self.guide_btn = QPushButton("网格 · 关")
        self.guide_btn.setObjectName("GhostBtn")
        self.guide_btn.setFixedWidth(76)
        self.guide_btn.setToolTip("预览辅助线：三分网格 / 安全区（只影响预览，不进成片）")
        gmenu = QMenu(self.guide_btn)
        self._guide_acts = {}
        self._guides = ""
        for key, name in (("", "关闭"), ("grid", "三分网格"), ("safe", "安全区 90% / 80%")):
            act = gmenu.addAction(name)
            act.setCheckable(True)
            act.setData(key)
            act.setChecked(key == "")
            self._guide_acts[key] = act
        gmenu.triggered.connect(lambda a: self._set_guides(a.data()))
        self.guide_btn.setMenu(gmenu)
        tl.addWidget(self.guide_btn)

        self.fs_btn = icon_btn(0xE740, 14, "全屏预览（F11，Esc 退出）")
        self.fs_btn.clicked.connect(self._toggle_fullscreen)
        tl.addWidget(self.fs_btn)
        # v0.7.59：窄窗口不再把控件藏起来，整条放进可横向平移的 PanBox，
        # 溢出时底部浮出 8px 细滑块（可拖），滚轮 / 中键也能平移 —— 剪映那条播控同理
        self._bar_row = tr
        self._bar_extra = (self.total_tc, self.tl_btn, self.rate_cb,
                           self.vol_btn, self.guide_btn, self.fs_btn)
        self._sync_vol_text()
        self.bar_pan = PanBox()
        self.bar_pan.setObjectName("PlayBarPan")
        self.bar_pan.setFixedHeight(56)
        self.bar_pan.set_content(tr)
        # v0.9：播控整条包在卡片里，四周留白，做成设计图那种独立胶囊条
        bar_wrap = QWidget()
        bw = QVBoxLayout(bar_wrap)
        bw.setContentsMargins(16, 0, 16, 14)
        bw.setSpacing(0)
        bw.addWidget(self.bar_pan)
        lay.addWidget(bar_wrap)
        return p

    def _right_panel(self) -> QWidget:
        p = QWidget()
        p.setObjectName("RightPanel")
        p.setMinimumWidth(280)
        p.setMaximumWidth(560)
        lay = QVBoxLayout(p)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        tabs = QWidget()
        # v0.8.32：七颗按钮要塞进最窄 280 px 的右栏，左右留白和内边距都比原来收一点
        tabs.setObjectName("RightTabsBar")
        tabs.setStyleSheet(
            "QWidget#RightTabsBar QPushButton{padding-left:4px;padding-right:4px;}")
        tl = QHBoxLayout(tabs)
        tl.setContentsMargins(8, 10, 8, 0)
        tl.setSpacing(1)
        self.right_tabs = QButtonGroup(tabs)
        # v0.8.32：原来这里是「属性/调色/音频/AI」四个一级页签，点「属性」进去还有一排
        # 「基础/文字/效果/智能」—— 两排八颗按钮看着像平级，还白吃 43 px 高度。
        # 现在合成一排七颗：属性面板那四页直接提到第一层。
        self._flat_names = ["基础", "文字", "效果", "智能", "调色", "音频", "AI"]
        for i, name in enumerate(self._flat_names):
            b = QPushButton(name)
            b.setObjectName("TabBtn")
            b.setCheckable(True)
            b.setChecked(i == 0)
            self.right_tabs.addButton(b, i)
            tl.addWidget(b)
        tl.addStretch(1)
        lay.addWidget(tabs)

        self.inspector = Inspector()
        self.grade = GradePanel()
        self.grade.commit.connect(
            lambda attr, before, after: self._insp_commit(self.grade._clip, attr, before, after))
        self.grade.beautyFaceCommit.connect(self._grade_bf_face)
        self.grade.liveChanged.connect(
            lambda attr, v: self._on_param_live(self.grade._clip, attr, v))
        self.grade.on_lut = self._insp_lut
        self.grade.hsl7Commit.connect(self._insp_hsl7)
        self.grade.wheelsCommit.connect(self._insp_wheels)
        self.grade.curvesCommit.connect(self._insp_curves)
        self.grade.huesatCommit.connect(self._insp_huesat)
        self.grade.on_preset = self._insp_style_preset
        self.grade.presetMessage.connect(self._on_status)
        self.grade.scopeRefresh.connect(self._scope_now)
        # v0.7.66 示波器拖框：框内统计回填
        self.grade.sc_view.regionChanged.connect(self._scope_region)
        # v0.7.64 调色页的关键帧菱形也走同一套打点命令
        self.grade.set_kf_push(self._insp_kf)
        self.audio = AudioPanel()
        self.audio.project = self.project
        self.audio.masterLive.connect(self._on_master_live)
        self.audio.masterCommit.connect(self._on_master_commit)
        self.audio.commit.connect(
            lambda attr, before, after: self._insp_commit(self.audio._clip, attr, before, after))
        self.audio.liveChanged.connect(
            lambda attr, v: self._on_param_live(self.audio._clip, attr, v))

        self.ai = AiCard()
        self.ai.jobRequested.connect(self._on_ai_job)
        self._ai_runner = ai_jobs.AiRunner(self)
        self._ai_runner.progress.connect(self._on_ai_progress)
        self._ai_runner.finished.connect(self._on_ai_done)
        self._ai_runner.failed.connect(self._on_ai_fail)
        self._ai_runner.cancelled.connect(self._on_ai_cancel)
        # 模型 / 语言 / 检测开关：都走工程内模型，默认挑已下齐的最高档（medium 优先）
        self._ai_settings = {"model": ai_jobs.best_model(),
                             "language": ai_jobs.LANGUAGE,
                             "use_silence": True, "use_fillers": True,
                             "scene_threshold": 0.3}
        self.ai.set_model_hint(self._ai_settings["model"])
        self._sync_model_picker()                    # 档位下拉（P4 手动切档）
        self.ai.modelChanged.connect(self._on_model_changed)

        cw = QWidget()
        cl2 = QHBoxLayout(cw)
        cl2.setContentsMargins(12, 12, 12, 12)
        cl2.addWidget(self.ai)

        self.insp_scroll = QScrollArea()
        self.insp_scroll.setObjectName("InspScroll")
        self.insp_scroll.setWidgetResizable(True)
        self.insp_scroll.setFrameShape(QFrame.NoFrame)
        self.insp_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.inspector.setAttribute(Qt.WA_StyledBackground, True)
        self.insp_scroll.setWidget(self.inspector)
        # v0.8.36：QScrollArea 的最小宽不含竖向滚动条占位，内容按 300 排、视口只剩 278，
        # 参数值右边被切掉一截（「0 px」只显示「0 p」）。这里把滚动条那 16px 补回去。
        self.insp_scroll.setMinimumWidth(self.inspector.minimumWidth() + 16)
        # v0.7.60 调色页也上滚动：卡越加越多（示波器 + 调色 + HSL + 曲线 + 色相饱和度 + 色轮 + LUT + 预设），
        # 不滚就会把每张卡压扁到重叠。样式与属性页同一套，避免 qss 级联断开。
        self.grade_scroll = QScrollArea()
        self.grade_scroll.setObjectName("InspScroll")
        self.grade_scroll.setWidgetResizable(True)
        self.grade_scroll.setFrameShape(QFrame.NoFrame)
        self.grade_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.grade.setAttribute(Qt.WA_StyledBackground, True)
        self.grade_scroll.setWidget(self.grade)
        self.right_stack = QStackedWidget()
        self.right_stack.setObjectName("RightStack")
        self.right_stack.addWidget(self.insp_scroll)    # 0 属性
        self.right_stack.addWidget(self.grade_scroll)  # 1 调色（v0.7.60 改成滚动容器）
        self.right_stack.addWidget(self.audio)         # 2 音频
        self.right_stack.addWidget(cw)                 # 3 AI
        self.right_tabs.idClicked.connect(self._switch_flat)
        # 属性面板那四页不再自己画页签条；哪页该置灰由它回报，这里同步到顶上按钮
        self.inspector.pagesEnabledChanged.connect(self._on_pages_enabled)
        lay.addWidget(self.right_stack, 1)
        return p

    def _on_pages_enabled(self, flags):
        """属性面板回报「哪几页有卡可看」，把顶上对应的页签跟着置灰

        注意防递归：切页会触发 inspector.refresh() → _sync_pages() → 再回报一次，
        不设闸就会来回弹页（实测会卡死在 refresh 里）。
        """
        if getattr(self, "_in_pages_sync", False):
            return
        self._in_pages_sync = True
        try:
            for i, ok in enumerate(list(flags or [])[:4]):
                b = self.right_tabs.button(i)
                if b is not None:
                    b.setEnabled(bool(ok))
            cur = self.right_tabs.checkedId()
            if 0 <= cur < 4 and not self.right_tabs.button(cur).isEnabled():
                for i in range(4):
                    if self.right_tabs.button(i).isEnabled():
                        self._switch_flat(i)
                        break
        finally:
            self._in_pages_sync = False

    def _switch_flat(self, idx: int):
        """v0.8.32 七颗平级页签：0–3 是属性面板的四页，4 调色 / 5 音频 / 6 AI"""
        idx = int(idx)
        b = self.right_tabs.button(idx)
        if b is not None:
            b.setChecked(True)
        if 0 <= idx <= 3:
            self.right_stack.setCurrentIndex(0)
            self.inspector._switch_page(idx)
        else:
            self.right_stack.setCurrentIndex(idx - 3)
        self._refresh_side()

    def _switch_right(self, idx: int):
        """老的「属性/调色/音频/AI」四页入口（命令行、脚本、快捷键还在用），
        翻译成上面那排七颗的编号。0 = 属性（保留当前内层页）。"""
        idx = int(idx)
        if idx == 0:
            self._switch_flat(self.inspector._page_stack.currentIndex())
        elif idx == 1:
            self._switch_flat(4)     # 调色
        elif idx == 2:
            self._switch_flat(5)     # 音频
        else:
            self._switch_flat(6)     # AI

    def _refresh_side(self):
        """一次刷新右栏三页（属性 / 调色 / 音频），保证切页时值是最新的"""
        if not hasattr(self, "view"):
            return
        sel = list(getattr(self.view, "selection", []) or [])
        clip = self.project.find_clip(sel[0]) if len(sel) == 1 else None
        clips = [self.project.find_clip(i) for i in sel] if len(sel) > 1 else None
        self.inspector.refresh(clip, len(sel), clips)
        self.grade.refresh(clip, len(sel))
        self.audio.refresh(clip, len(sel))

    # ---------- AI 卡片状态机（P3 真引擎） ----------
    def _sync_model_picker(self):
        """档位下拉：列 TIERS 全档，缺文件的置灰；当前值来自 QSettings（存过的优先）"""
        rows = []
        have = {r["name"]: r for r in ai_jobs.models()}
        for name in ai_jobs.TIERS:
            r = have.get(name)
            if r:
                rows.append({"name": name, "ok": r["ok"], "mb": r["mb"],
                             "missing": r["missing"]})
            else:
                rows.append({"name": name, "ok": False, "mb": 0,
                             "missing": list(ai_jobs.REQUIRED)})
        saved = self.qs.value("ai/model", "") if hasattr(self, "qs") else ""
        pick = self._ai_settings["model"]
        if saved and any(r["name"] == saved and r["ok"] for r in rows):
            pick = str(saved)
            self._ai_settings["model"] = pick
        self.ai.set_models(rows, pick)
        self.ai.set_model_hint(pick)

    def _on_model_changed(self, name: str):
        if not name or name == self._ai_settings.get("model"):
            return
        self._ai_settings["model"] = name
        self.qs.setValue("ai/model", name)
        self.ai.set_model_hint(name)
        self._on_status(f"转写档位切到 {name}")
        if getattr(self, "_ai_runner", None) is not None and any(
                self._ai_runner.is_running(k) for k in
                ("subtitle", "deword", "scene", "script")):
            self._on_status(f"档位已切到 {name} · 正在跑的任务仍用旧档位，下一单生效")

    def _on_ai_job(self, key: str):
        if hasattr(self, "right_tabs"):
            self._switch_flat(6)                  # 任务在哪跑就在哪看，先切到 AI 页
        spec = next((j for j in AI_JOBS if j[0] == key), None)
        if spec is None:
            return
        _k, title, _a, _dur, _done = spec

        if self._ai_runner.is_running(key):        # 运行中再点 = 取消
            self._ai_runner.cancel(key)
            self._on_status(f"{title} · 正在取消…")
            return

        if key == "script":
            path, _ = QFileDialog.getOpenFileName(
                self, "选择台词表", "", "台词 / 字幕表 (*.csv *.txt *.srt);;所有文件 *")
            if not path:
                return
            self._start_ai(key, script_path=path, title=title)
            return
        self._start_ai(key, title=title)

    def _start_ai(self, key: str, title: str = "", **kw):
        if not self.project.all_clips():
            self.ai.set_state(key, FAILED, msg="工程是空的：先铺素材再跑 AI")
            self._on_status("AI · 工程里没有片段")
            return
        try:
            ai_jobs.model_path(self._ai_settings["model"])
        except RuntimeError as e:
            self.ai.set_state(key, FAILED, msg=str(e))
            self._on_status(str(e))
            return
        self.ai.set_state(key, RUNNING, 0, "准备中…")
        ok = self._ai_runner.start(
            key, project=self.project, model=self._ai_settings["model"],
            language=self._ai_settings["language"], fps=self.project.fps,
            use_silence=self._ai_settings["use_silence"],
            use_fillers=self._ai_settings["use_fillers"],
            threshold=self._ai_settings["scene_threshold"], **kw)
        if not ok:
            self.ai.set_state(key, RUNNING, 1, "已在运行…")
            return
        self._on_status(f"{title or key} · 开始（模型 {self._ai_settings['model']}）")

    def _on_ai_progress(self, key: str, pct: int, msg: str):
        self.ai.set_state(key, RUNNING, max(0, min(99, int(pct))), msg or "")

    def _on_ai_done(self, key: str, payload: dict):
        if payload.get("cancelled"):
            self._on_ai_cancel(key)
            return
        if key == "subtitle":
            self._ai_apply_captions(key, payload, "自动字幕")
        elif key == "script":
            self._ai_apply_captions(key, payload, "按脚本对齐")
        elif key == "deword":
            self._ai_apply_deword(key, payload)
        elif key == "scene":
            self._ai_apply_scenes(key, payload)
        else:
            self.ai.set_state(key, DONE)

    # ---- 结果落工程（都包成一条可撤销命令） ----
    def _ai_push(self):
        self.view.refresh()
        self._mark_dirty(True)
        self._refresh_side()
        # 去水词会把总时长改短：头部 时长 / 尾段 total 都得跟着重算，否则还顶着旧值
        self.view.playhead = min(int(self.view.playhead), max(0, self.project.duration - 1))
        self._on_playhead(int(self.view.playhead), self.project.duration)
        self._reload_timeline_after_edit()

    def _ai_apply_captions(self, key: str, payload: dict, tag_name: str):
        # 用户在任务跑的过程中可能把 T1 删了：查不到就回一句明确的提示，别抛 KeyError
        tr = self.project.find_track("T1")
        if tr is None:
            self.ai.set_state(key, FAILED, msg="字幕轨 T1 已被删除：先在 ＋轨道 里加一条字幕轨，再重跑")
            self._on_status(f"{tag_name} · 字幕轨 T1 已被删除，字幕没写进去")
            return
        if tr.locked:
            self.ai.set_state(key, FAILED, msg="T1 已锁定：先解锁再写字幕")
            return
        before = list(tr.clips)
        after = list(payload.get("clips") or [])
        self.view.undo_stack.push(ReplaceTrackClips(track=tr, before=before, after=after))
        if key == "script":
            msg = (f"完成 · {len(after)} 条 · 台词 {payload.get('lines','?')} 行"
                   f"（自动匹配 {payload.get('matched',0)}）")
        else:
            extra = ""
            ch = int(payload.get("chunks") or 1)
            if payload.get("mode") == "chunk" and ch > 1:
                extra = f" · 分 {ch} 块"
            msg = (f"完成 · {len(after)} 条字幕"
                   f" · {payload.get('lang') or ''} · {payload.get('model','')}{extra}")
        self.ai.set_state(key, DONE, msg=msg)
        self._on_status(f"{tag_name} · {msg}")
        self._ai_push()
        if key == "subtitle" and after:
            # v0.7.96：识别完把播放头挪到第一句字幕上并出一张合成静帧。
            # 光把字幕写进 T1 不够 —— 播放头可能停在没字幕的地方，看着就是「没出来」。
            try:
                f0 = min(int(c.start) for c in after) + 1   # 片段 start 已是帧
                self.view.goto(f0)
                self._request_drag_still(force=True)
            except Exception:                                  # noqa: BLE001
                pass

    def _ai_apply_deword(self, key: str, payload: dict):
        before = payload.get("before") or {}
        after = payload.get("edits") or {}
        if not after:
            self.ai.set_state(key, FAILED, msg="没找到可剪的静音或水词")
            return
        pairs = []
        gone = []
        for tag, clips in after.items():
            tr = self.project.find_track(tag)
            if tr is None:                 # 任务跑的过程中轨道被删了：跳过被删的轨，别崩
                gone.append(tag)
                continue
            pairs.append((tr, list(before.get(tag) or []), clips))
        if not pairs:
            self.ai.set_state(key, FAILED, msg=f"目标轨道已被删除（{'、'.join(gone)}）：先加回轨道再重跑")
            return
        self.view.selection.clear()          # 片段被剪短，旧 id 不再有效
        self.view.undo_stack.push(ApplyEdits(
            pairs=pairs, project=self.project,
            scenes_before=list(self.project.scenes),
            scenes_after=list(payload.get("scenes") or [])))
        sec = (payload.get("removed") or 0) / max(1, self.project.fps)
        msg = (f"完成 · 删了 {payload.get('n_cut',0)} 段（静音 {payload.get('n_sil',0)} / 水词 "
               f"{payload.get('n_fill',0)}）· 时间轴短 {sec:.2f}s")
        self.ai.set_state(key, DONE, msg=msg)
        self._on_status(f"去水词 · {msg}")
        self._ai_push()

    def _ai_apply_scenes(self, key: str, payload: dict):
        scenes = list(payload.get("scenes") or [])
        before = payload.get("before") or {}
        after = payload.get("edits") or {}
        pairs = []
        gone = []
        for tag, clips in after.items():
            tr = self.project.find_track(tag)
            if tr is None:                 # 同去水词：轨道被删就跳过，别 KeyError
                gone.append(tag)
                continue
            pairs.append((tr, list(before.get(tag) or []), clips))
        if not pairs:
            self.ai.set_state(key, FAILED, msg=f"目标轨道已被删除（{'、'.join(gone)}）：先加回轨道再重跑")
            return
        self.view.selection.clear()
        self.view.undo_stack.push(ApplyEdits(
            pairs=pairs, project=self.project,
            scenes_before=list(self.project.scenes), scenes_after=scenes))
        n_cut = sum(len(clips) - len(before.get(tag) or []) for tag, clips in after.items())
        msg = f"完成 · {len(scenes)} 个场景切点 · 轨道多 {n_cut} 段"
        self.ai.set_state(key, DONE, msg=msg)
        self._on_status(f"场景切分 · {msg}")
        self._ai_push()

    def _on_ai_fail(self, key: str, msg: str):
        short = (msg or "未知错误").strip()
        self.ai.set_state(key, FAILED, msg=short[:160])
        self._on_status(f"AI 失败 · {short[:160]}")

    def _on_ai_cancel(self, key: str):
        self.ai.set_state(key, IDLE)
        self._on_status("AI · 已取消")

    # ---------- 时间轴 ----------
    def _fit_timeline_height(self):
        """轨道加高/压扁后，时间轴容器跟着长高，底部行不会被裁掉（P2 #23）"""
        if not hasattr(self, "view") or not hasattr(self, "tl_w"):
            return
        h = 50 + self.view.height_hint() + 2
        # 低于 350 保留原留白，超过就按内容长高；上限防极端把所有轨道拉到 140 撑爆
        self.tl_w.setFixedHeight(max(350, min(760, h)))
        self.tl_w.updateGeometry()

    def _timeline(self) -> QWidget:
        tl_w = QWidget()
        tl_w.setObjectName("Timeline")
        tl_w.setFixedHeight(350)
        self.tl_w = tl_w
        lay = QVBoxLayout(tl_w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        bar = QWidget()
        bar.setObjectName("TlBar")
        bar.setFixedHeight(50)
        bl = QHBoxLayout(bar)
        bl.setContentsMargins(16, 8, 16, 8)
        bl.setSpacing(6)
        self._tool_grp = QButtonGroup(bar)
        self.tool_btns = []
        # v0.7.30：动作顺序按剪映专业版时间轴：撤销 / 重做 / 分割 / 删除，
        # 再是反转、镜像、旋转、裁剪，最后才是选择/刀片等模式与轨道动作。
        def tbtn(txt: str, tip: str, wide: int = 0,
                 checkable: bool = False, checked: bool = False) -> QPushButton:
            b = QPushButton(txt)
            b.setObjectName("GhostBtn")
            b.setFixedSize(wide or 28, 28)
            b.setToolTip(tip)
            b.setCheckable(checkable)
            if checked:
                b.setChecked(True)
            b.setStyleSheet('font-family:"Microsoft YaHei UI";font-size:11px;font-weight:600;')
            return b

        # v0.7.84 多时间线：剪映左上角那条"时间线"下拉的对应物。
        # 切换线会走 load_project，等于换一次工程视图（撤销栈 / 播放头都清干净）。
        self.seq_box = QComboBox()
        self.seq_box.setObjectName("InspCombo")
        self.seq_box.setFixedHeight(28)
        self.seq_box.setMinimumWidth(150)
        self.seq_box.setToolTip("时间线：一个工程可以有多条（不同版本互不干扰）")
        self.seq_box.activated.connect(self._on_seq_pick)
        bl.addWidget(self.seq_box)
        self.seq_add_btn = icon_btn(0xE710, 13, "时间线：新建 / 复制 / 重命名 / 删除")
        self.seq_add_btn.clicked.connect(self._seq_menu)
        bl.addWidget(self.seq_add_btn)
        bl.addWidget(vline())

        self.tb_undo = icon_btn(0xE7A7, 13, "撤销（Ctrl+Z）")
        bl.addWidget(self.tb_undo)
        self.tb_redo = icon_btn(0xE7A6, 13, "重做（Ctrl+Shift+Z）")
        bl.addWidget(self.tb_redo)
        bl.addWidget(vline())
        self.tb_split = icon_btn(0xE7C4, 13, "分割：在红线处切开（鼠标在哪切哪，Ctrl+B）")
        bl.addWidget(self.tb_split)
        self.tb_del = icon_btn(0xE74D, 13, "删除选中片段（Del）")
        bl.addWidget(self.tb_del)
        # v0.8.21：定格 / 贴纸 / 花字 / 踩点 这四个一次性动作挪进「工具」菜单，
        # 工具条只留常按的。控件照旧创建（快捷键和冒烟脚本还按属性名找），只是不上条。
        self.tb_freeze = tbtn("定格", "定格：在播放头生成 3 秒静帧并顺延本轨后续", 44)
        # v0.7.42 贴纸 / 基础图形（剪映「贴纸 → 基础」）
        self.tb_sticker = tbtn("贴纸", "贴纸 / 基础图形：箭头、星形、对勾、气泡、编号圆…", 44)
        self.tb_sticker.clicked.connect(lambda: self.open_stickers())
        # v0.7.43 花字 / 艺术字（剪映「文字 → 花字」）
        self.tb_wordart = tbtn("花字", "花字 / 艺术字：金色、火焰、冰蓝、立体、霓虹发光…", 44)
        self.tb_wordart.clicked.connect(lambda: self.open_wordart())
        bl.addWidget(vline())
        self.tb_reverse = icon_btn(0xE72B, 14, "倒放：整段反向播放（右键菜单同款）")
        bl.addWidget(self.tb_reverse)
        self.tb_mirror = icon_btn(0xE8AB, 14, "水平镜像：左右翻转")
        bl.addWidget(self.tb_mirror)
        self.tb_rotate = icon_btn(0xE7AD, 14, "顺时针旋转 90°")
        bl.addWidget(self.tb_rotate)
        self.tb_crop = icon_btn(0xE7A8, 14, "画面裁剪：参数在右栏属性页")
        bl.addWidget(self.tb_crop)
        bl.addWidget(vline())

        for i, (code, tip) in enumerate([
            (0xE8B0, "选择 / 拖拽"), (0xE8C6, "刀片：点片段即切"),
        ]):
            b = icon_btn(code, 13, tip, checkable=True)
            b.setChecked(i == 0)
            self._tool_grp.addButton(b, i)
            bl.addWidget(b)
            self.tool_btns.append(b)
        bl.addWidget(vline())
        self.tb_multi = icon_btn(0xE80A, 13, "多选：点击累加选中（也可 Ctrl 点选）", True)
        self.tb_multi.setChecked(True)
        bl.addWidget(self.tb_multi)
        self.tb_link = icon_btn(0xE71B, 13, "音画联动：拖动/裁切时带着同一段原声", True)
        self.tb_link.setChecked(True)
        bl.addWidget(self.tb_link)
        bl.addWidget(vline())
        # ＋ 轨道：不是"工具"，是动作按钮，不能进互斥组（否则点了就一直亮着）
        add_b = icon_btn(0xE710, 13, "＋ 轨道：在同类轨下方加一条（可撤销）")
        add_b.clicked.connect(self._add_track_menu)
        bl.addWidget(add_b)
        self.add_track_btn = add_b
        # 标记点：MDL2 旗帜图标。之前用文字 "M"，在图标字体里被映射成勾，认不出来
        self.marker_btn = icon_btn(0xE7C1, 13, "在播放头加标记点（M）· 标尺上可拖动 / 右键改名删除")
        self.marker_btn.clicked.connect(lambda: self._add_marker())
        bl.addWidget(self.marker_btn)
        # v0.7.61 自动踩点：读 BGM 重音批量打标记（剪映「自动踩点」）
        self.beat_btn = tbtn("踩点", "自动踩点：读这条音频的重音打成标记点（灵敏度 / 最小间隔 / 上限可调）", 44)
        self.beat_btn.clicked.connect(self._auto_beats)
        self.tb_search = icon_btn(0xE721, 13, "聚焦左栏搜索框")
        bl.addWidget(self.tb_search)
        # v0.9：左边是"编辑动作"，右边是"视图开关 + 缩放"。
        # 中间加弹性空隙，两组不再挤成一长条（原来 20 多个图标平铺连到窗口边）
        bl.addStretch(1)
        self.tb_magnet = tbtn("磁吸", "主轨磁吸：删除主视频 / 人声片段后自动合拢空隙", 44,
                              True, True)
        bl.addWidget(self.tb_magnet)
        self.tb_snap = tbtn("吸附", "自动吸附：拖动时吸附片段边缘 / 播放头 / 标记点", 44,
                            True, True)
        bl.addWidget(self.tb_snap)
        # v0.8.22 播放头跟随：播放时时间轴要不要自动滚。默认开（跟以前一样），
        # 关掉后红线照走、视口不动——拉远看全局、或对着某一段反复看时不会被拽走。
        _f_on = bool(QSettings("PigHoush", "PigHoushCut").value("ui/follow_playhead", True, type=bool))
        self.tb_follow = tbtn("跟随", "播放头跟随：播放时时间轴自动滚到红线位置（关掉后视口不动）",
                              52, True, _f_on)
        self._follow_on = _f_on        # view 在后面的 _timeline 尾部才建，先记着
        bl.addWidget(self.tb_follow)

        # v0.8.21 「工具」▾：收拢一次性低频动作。原来 24 个控件挤在一条 50px 的条里，
        # 找按钮全靠记位置；现在常按的留在条上，其余进这个菜单。
        bl.addWidget(vline())
        self.more_btn = tbtn("工具", "更多一次性动作：定格 / 贴纸 / 花字 / 自动踩点", 68)
        self.more_btn.setToolTip("更多一次性动作：定格 / 贴纸 / 花字 / 自动踩点")
        _tm = QMenu(self.more_btn)
        for _b, _label in ((self.tb_freeze, "定格 3 秒"),
                           (self.tb_sticker, "贴纸 / 基础图形"),
                           (self.tb_wordart, "花字 / 艺术字"),
                           (self.beat_btn, "自动踩点")):
            _act = _tm.addAction(_label)
            _act.setToolTip(_b.toolTip())
            _act.triggered.connect(_b.click)
        self.more_btn.setMenu(_tm)
        bl.addWidget(self.more_btn)

        self.tb_undo.clicked.connect(lambda: self._undo_edit())
        self.tb_redo.clicked.connect(lambda: self._redo_edit())
        self.tb_split.clicked.connect(
            lambda: self.view.split_at_playhead(self.view.hover_frame()))
        self.tb_del.clicked.connect(lambda: self._delete_selected_ui())
        self.tb_freeze.clicked.connect(self._toolbar_freeze)
        self.tb_search.clicked.connect(lambda: self._focus_search())
        self.tb_multi.toggled.connect(lambda on: self._set_multi(on))
        self.tb_link.toggled.connect(lambda on: self._set_link(on))
        self.tb_magnet.toggled.connect(self._toolbar_magnet)
        self.tb_snap.toggled.connect(self._toolbar_snap)
        self.tb_follow.toggled.connect(self._toolbar_follow)
        self.tb_reverse.clicked.connect(
            lambda: self._toolbar_toggle_flag("reverse", "倒放"))
        self.tb_mirror.clicked.connect(
            lambda: self._toolbar_toggle_flag("flip_h", "水平镜像"))
        self.tb_rotate.clicked.connect(self._toolbar_rotate)
        self.tb_crop.clicked.connect(self._toolbar_crop)

        # 缩放组固定在工具条最右端（剪映同款）：窗口变窄时滚轮横滑的是左边那排按钮，
        # 缩放永远看得见，不会跟着滚出去
        self.tl_zoom_box = QWidget()
        rl2 = QHBoxLayout(self.tl_zoom_box)
        rl2.setContentsMargins(8, 8, 16, 8)
        rl2.setSpacing(6)
        rl2.addWidget(vline())
        self.zoom_out = tbtn("−", "缩小时间轴（更长时间可见）")
        rl2.addWidget(self.zoom_out)
        self.zoom = QSlider(Qt.Horizontal)
        self.zoom.setRange(10, 400)
        self.zoom.setValue(48)
        self.zoom.setFixedWidth(110)
        rl2.addWidget(self.zoom)
        self.zoom_in = tbtn("+", "放大时间轴（更精细）")
        rl2.addWidget(self.zoom_in)
        self.zoom_fit = tbtn("适应", "自适应：缩放到整条工程可见", 44)
        rl2.addWidget(self.zoom_fit)
        self.zoom_out.clicked.connect(lambda: self._zoom_step(-12))
        self.zoom_in.clicked.connect(lambda: self._zoom_step(12))
        self.zoom_fit.clicked.connect(self._zoom_fit)
        # v0.9：帧率/吸附状态和时间码原来挤在工具条最右端，和内缩控件抢位置，
        # 现在挪到窗口底部状态栏（和设计图一致），工具条只留操作。
        self.tl_stat = label(f"{getattr(self.project, 'fps', 25)} fps · 帧对齐 · 吸附 8px", "TlNote")
        self.tl_timecode = label("00:00:00:00", "TlNote")
        # v0.7.58 可缩放：这行按钮加起来 ~1400px，直接放布局里窗口就缩不下去。
        # 套一层横向滚动容器，最小宽度交给 viewport，滚轮横滑看后面的按钮。
        self.tl_bar = bar
        self.tl_bar_scroll = HScrollArea()
        self.tl_bar_scroll.setObjectName("TlBarScroll")
        self.tl_bar_scroll.setFixedHeight(50)
        self.tl_bar_scroll.setWidget(bar)
        bar_row = QWidget()
        brl = QHBoxLayout(bar_row)
        brl.setContentsMargins(0, 0, 0, 0)
        brl.setSpacing(0)
        brl.addWidget(self.tl_bar_scroll, 1)
        brl.addWidget(self.tl_zoom_box)
        lay.addWidget(bar_row)
        self._seq_sync()                 # v0.7.84：初始工程的时间线列表

        self.view = TimelineView(self.project)
        # v0.8.22 播放头跟随（工具栏「跟随」）——按钮先建、view 后建，这里把状态交过去
        self.view.follow_enabled = bool(getattr(self, "_follow_on", True))
        lay.addWidget(self.view, 1)

        self.view.playheadChanged.connect(self._on_playhead)
        self.view.playToggleRequested.connect(self._toggle_play)
        self.view.scrubStarted.connect(self._on_scrub_start)
        self.view.scrubFinished.connect(self._on_scrub_end)
        self.view.statusChanged.connect(self._on_status)
        self.view.selectionChanged.connect(self._on_selection)
        self.view.clipActivated.connect(self._on_clip_activated)
        self.view.undoChanged.connect(self._sync_counts)
        self.view.undoChanged.connect(self._on_edited)
        self.view.undoChanged.connect(self._on_undo_enabled)
        self.view.undoChanged.connect(self._sync_project_fps)
        self.view.trackLocked.connect(
            lambda tag, on: self._on_status(f"{tag} 轨道{'锁定' if on else '解锁'}"))
        self.view.trackRemoveRequested.connect(self._on_remove_track)
        self.view.multi_select = bool(self.tb_multi.isChecked())   # 顶栏默认多选开
        self.view.link_enabled = bool(self.tb_link.isChecked())
        self.view.wave_provider = self._wave_for                     # 音频轨波形（P2）
        self.view.audio_lookup = self._src_has_audio                  # 右键「音频分离」是否可用
        self.view.thumb_provider = self.film.pixmap                  # 视频轨胶片缩略图
        self.film.ready.connect(self.view.update)
        self.view.marksChanged.connect(self._on_marks_changed)
        self.view.markerMenuRequested.connect(self._marker_menu)
        self.view.markersEdited.connect(self._on_markers_edited)
        self.view.heightsChanged.connect(self._fit_timeline_height)
        self.view.heightsChanged.connect(lambda: self._mark_dirty(True))
        self.view.compoundRequested.connect(self._on_compound_requested)
        self.view.multicamRequested.connect(self._on_multicam_requested)
        self.view.ungroupRequested.connect(self._on_ungroup_requested)
        # v0.7.65 替换素材 / 重命名片段（右键菜单 → 主窗弹框）
        self.view.replaceRequested.connect(self._on_replace_source)
        self.view.renameRequested.connect(self._rename_clip_ui)
        # v0.7.80 人声分离（右键菜单 → 参数框 → 后台推理 → 落两条音频轨）
        self.view.vocalsRequested.connect(self._on_vocals_requested)
        self._fit_timeline_height()
        self.inspector.set_undo_push(self._insp_commit)
        self.inspector.set_live_hook(self._on_param_live)
        self.inspector.set_name_push(self._insp_name)
        self.inspector.set_text_push(self._insp_text_style)
        self.inspector.set_xfade_hook(self._insp_xfade)
        self.inspector.set_kf_push(self._insp_kf)
        self.inspector.set_ease_push(self._insp_ease)
        self.inspector.set_fx_stack_push(self._insp_fx_stack)
        self.inspector.set_mask_push(self._insp_mask)
        self.inspector.set_chroma_push(self._insp_chroma)
        self.inspector.set_sticker_push(self._insp_sticker)
        self.inspector.set_wordart_push(self._insp_sticker)
        self.inspector.set_batch_push(self._insp_batch_sticker)
        self.inspector.set_wordart_anim_push(self._insp_wordart_anim)
        self.inspector.set_crop_push(self._insp_crop)
        self.inspector.set_duck_push(self._insp_duck)
        self.inspector.set_blend_push(self._insp_blend)
        self.inspector.set_speed_push(self._insp_speed)
        self.inspector.set_multicam_push(self._insp_multicam)
        self.inspector.multicamSyncRequested.connect(self._on_multicam_sync)
        self.inspector.multicamGridRequested.connect(self.open_multicam_grid)
        self.view.multicamGridRequested.connect(self.open_multicam_grid)
        self.inspector.maskEditToggled.connect(self._on_mask_edit)
        self.inspector.maskSmoothToggled.connect(self._on_mask_smooth)
        # v0.7.75 形状关键帧：打点 / 删点 / 清空
        self.inspector.maskShapeKf.connect(self._on_mask_shape_kf)
        self.inspector.set_interp_push(self._insp_interp)
        self.grade.bodyFaceRequested.connect(self._on_body_face)
        self.inspector.matteRequested.connect(self._on_matte_requested)
        self.inspector.matteRemoveRequested.connect(self._on_matte_remove)
        self.inspector.trackGuideRequested.connect(self._on_track_guide)
        self.inspector.stabRequested.connect(self._on_stab_requested)
        self.inspector.stabRemoveRequested.connect(self._on_stab_remove)
        self.inspector.stabRegionChanged.connect(self._on_stab_region)
        # v0.7.94 区域防抖：画面拖框
        self.inspector.stabRegionEditRequested.connect(self._on_stab_region_edit)
        self.inspector.stabAutoFitRequested.connect(self._on_stab_autofit)
        self.stage.stabRegionChanged.connect(self._on_stab_region_from_stage)
        # v0.7.68 智能构图
        self.inspector.reframeDetectRequested.connect(self._on_reframe_detect)
        self.inspector.reframeApplyRequested.connect(self._on_reframe_apply)
        self.inspector.reframeClearRequested.connect(self._on_reframe_clear)
        self.stage.trackPointPicked.connect(self._on_track_point)
        self._matte_job = None
        self._stab_job = None
        self._reframe_job = None
        self._track_job = None
        self._track_target = None
        self.inspector.on_speak = self._tts_speak
        self.zoom.valueChanged.connect(self.view.set_zoom)
        self.view.zoomChanged.connect(self._sync_zoom_slider)   # v0.7.70 内部缩放回写滑杆
        self.view.snapEnabledChanged.connect(self._sync_snap_btn)  # v0.7.70 右键菜单反向同步
        try:                                                       # v0.7.71 吸附距离恢复
            _px = int(self.qs.value("snap_px", 8) or 8)
        except Exception:
            _px = 8
        self.view.snap_px = _px if _px in (4, 8, 16) else 8
        self.view.snapPxChanged.connect(self._save_snap_px)
        self.view.same_kind_snap = str(self.qs.value("snap_same_kind", "0")) in ("1", "true", "True")
        self.view.snapSameKindChanged.connect(
            lambda on: self.qs.setValue("snap_same_kind", "1" if on else "0"))
        self._tool_grp.idClicked.connect(self._on_tool)
        self._on_playhead(0, self.project.duration)
        self._refresh_inspector()
        self._on_undo_enabled(self.view.undo_stack.can_undo, self.view.undo_stack.can_redo)

        self._install_shortcuts()
        return tl_w

    # ---------------- 快捷键：按方案（剪映 / FCPX）建，可整体切换 ----------------
    def _install_shortcuts(self):
        """销毁旧的一组，按当前方案重建。切换方案后直接再调一次即可。"""
        for sc in getattr(self, "_scs", []):
            sc.setEnabled(False)
            # 先摘出子对象树，否则同一次事件循环内 findChildren 仍能摸到旧键
            sc.setParent(None)
            sc.deleteLater()
        self._scs = []
        if not hasattr(self, "view"):
            return
        self._keys = keyscheme.table(self._scheme, self._key_over)

        def add(action, fn, widget=None, ctx=None):
            for seq in self._keys.get(action, []) or []:
                sc = QShortcut(QKeySequence(seq), widget or self, activated=fn)
                if ctx is not None:
                    sc.setContext(ctx)
                self._scs.append(sc)

        add("undo", self._undo_edit)
        add("redo", self._redo_edit)
        add("split", lambda: self.view.split_at_playhead(self.view.hover_frame()))
        add("new", self.new_project)
        add("open", lambda: self.open_project())
        add("save", lambda: self.save_project())
        add("save_as", lambda: self.save_project(as_new=True))
        add("export", self._open_export_settings)
        add("fullscreen", self._toggle_fullscreen)
        add("search", self._open_palette)      # v0.8.26 F1 / Ctrl+K 全局搜索
        add("help", self._show_shortcuts)      # v0.8.26 一览挪到 Shift+F1
        add("play", self._space_toggle)
        # P2 #24：J/K/L 由 keyPressEvent 处理（不用 QShortcut，避免抢掉搜索框里的字母）
        sc = QShortcut(QKeySequence("Esc"), self,
                       activated=lambda: self.showNormal() if self.isFullScreen() else None)
        self._scs.append(sc)
        # 剪贴板类按键只在时间轴聚焦时生效，免得抢掉素材搜索框里的 Ctrl+C/V/A
        wc = Qt.WidgetWithChildrenShortcut
        add("copy", self.view.copy_selected, self.view, wc)
        add("cut", self.view.cut_selected, self.view, wc)
        add("paste", self.view.paste_here, self.view, wc)
        add("select_all", self.view.select_all, self.view, wc)
        # v0.7.40 复制 / 粘贴属性：只在时间轴聚焦时生效
        add("copy_attrs", self.view.copy_attrs, self.view, wc)
        add("paste_attrs", self._paste_attrs_ui, self.view, wc)
        # M＝在播放头加标记点（只在时间轴聚焦时生效，不抢搜索框里的字母）
        add("marker", self._add_marker, self.view, wc)
        # FCPX 专有：A 选择 / B 刀片 / N 吸附开关 / Shift+Delete 波纹删除
        add("tool_select", lambda: self._pick_tool(0), self.view, wc)
        add("tool_blade", lambda: self._pick_tool(1), self.view, wc)
        add("snap_toggle", self._toggle_snap_by_key, self.view, wc)
        add("ripple_delete", self.view.delete_selected, self.view, wc)
        # v0.7.65 基础剪辑：Q/W 删左删右（剪映方案）、Ctrl+D 复制到播放头、F2 重命名
        add("trim_head", lambda: self.view.trim_side_at_playhead("left"), self.view, wc)
        add("trim_tail", lambda: self.view.trim_side_at_playhead("right"), self.view, wc)
        add("dup", self.view.dup_to_playhead, self.view, wc)
        add("rename", self._rename_clip_ui, self.view, wc)

    def _pick_tool(self, idx: int):
        """FCPX 的 A / B：和点工具按钮走同一条路，按钮状态也跟着变。"""
        btn = self._tool_grp.button(idx)
        if btn is not None:
            btn.setChecked(True)
        self._on_tool(idx)

    def _toggle_snap_by_key(self):
        """FCPX 的 N：开 / 关时间轴吸附（截图里按钮状态同步）。"""
        self.view.snap_enabled = not self.view.snap_enabled
        btn = getattr(self, "tb_snap", None)
        if btn is not None:
            btn.setChecked(self.view.snap_enabled)
        self._on_status(f"吸附 {'开' if self.view.snap_enabled else '关'}")

    def set_shortcut_scheme(self, name: str):
        name = keyscheme.normalize(name)
        self._scheme = name
        try:
            self.qs.setValue("shortcut_scheme", name)
        except Exception:
            pass
        self._install_shortcuts()
        self._sync_scheme_menu()
        self._on_status(f"快捷键方案 → {name}")

    def _sync_scheme_menu(self):
        menu = getattr(self, "_scheme_menu", None)
        if menu is None:
            return
        for act in menu.actions():
            act.setChecked(act.data() == self._scheme)

    def _add_track_menu(self):
        """＋ 轨道：弹菜单选类型 → 在同类轨下方插一条，tag 自动续号（两个 V 类共用 V 序列）"""
        from ..model.project import KIND_BASE, KIND_ORDER
        m = QMenu(self)
        for kind in KIND_ORDER:
            name = "调整层（加轨并铺到工程尾）" if kind == "adjust" else f"{KIND_BASE.get(kind, kind)}轨"
            act = m.addAction(name)
            act.setData(kind)
        m.triggered.connect(self._on_add_track)
        m.exec(self.add_track_btn.mapToGlobal(self.add_track_btn.rect().bottomLeft()))

    def _on_add_track(self, act):
        kind = act.data()
        if not kind:
            return
        track, idx = make_track(self.project, kind)
        if kind == "adjust":
            start = max(0, min(int(self.view.playhead), int(self.project.duration)))
            remain = int(self.project.duration) - start
            dur = remain if remain > 0 else 250
            nid = max((c.id for c in self.project.all_clips()), default=0) + 1
            clip = Clip(id=nid, name="调整层", start=start, dur=max(25, dur),
                        track="adjust")
            self.view.undo_stack.push(AddAdjustLayer(
                self.project, track, idx, clip))
            self.view.selection = {clip.id}
            self.view.refresh()
            self._fit_timeline_height()
            self._on_playhead(self.view.playhead, self.project.duration)
            self._refresh_inspector()
            self._mark_dirty(True)
            self._on_status(f"已加调整层 {track.tag} · {start}–{clip.end} 帧（可 Ctrl+Z 撤销）")
            return
        self.view.undo_stack.push(AddTrack(self.project, track, idx))
        self.view.refresh()
        self._fit_timeline_height()
        self._on_playhead(self.view.playhead, self.project.duration)
        self._refresh_inspector()
        self._mark_dirty(True)
        self._on_status(f"已加轨道 {track.tag} · {track.name}（可 Ctrl+Z 撤销）")

    def _on_remove_track(self, tr):
        """轨道头右键「删除轨道」：走命令入撤销栈，选中态里属于这条轨的片段一并摘掉"""
        from ..model.commands import RemoveTrack
        rows = self.project.tracks
        if tr not in rows or len(rows) <= 1:
            return
        idx = rows.index(tr)
        n = len(tr.clips)
        if n:
            r = QMessageBox.question(
                self, "删除轨道",
                f"{tr.tag} {tr.name} 上有 {n} 个片段，删除后一起消失。\n"
                f"（可以 Ctrl+Z 撤销）",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if r != QMessageBox.Yes:
                return
        ids = {c.id for c in tr.clips}
        self.view.undo_stack.push(RemoveTrack(self.project, tr, idx))
        for cid in ids:
            self.view.selection.discard(cid)
        self.view.refresh()
        self._fit_timeline_height()
        self._on_playhead(self.view.playhead, self.project.duration)
        self._on_selection(len(self.view.selection))
        self._refresh_inspector()
        self._mark_dirty(True)
        self._on_status(f"已删除轨道 {tr.tag} · {tr.name}（{n} 段 · Ctrl+Z 可撤销）")

    def _on_tool(self, idx: int):
        blade = idx == 1
        self.view.set_tool(TOOL_BLADE if blade else TOOL_SELECT)
        # v0.7.28：刀片入口已并进时间轴工具组，不再同步顶栏影子按钮
        if hasattr(self, "tool_btns"):
            self.tool_btns[0].setChecked(not blade)
            self.tool_btns[1].setChecked(blade)
        if blade:
            self._on_status("刀片工具：点片段即切")
        else:
            self._on_status("选择工具：拖动 / 拖边缘裁切")

    def _toolbar_toggle_flag(self, attr: str, label: str):
        if self.view.toggle_selected_flag(attr, label):
            self._refresh_inspector()          # 旋转角度 / 镜像状态回填右栏
            self.view.update()

    def _toolbar_rotate(self):
        if self.view.rotate_selected(90):
            self._refresh_inspector()
            self.view.update()

    def _toolbar_crop(self):
        if not self.view.selection:
            self._on_status("先在时间轴选中一段画面片段，再点裁剪")
            return
        self._switch_right(0)
        if hasattr(self.inspector, "crop_on"):
            self.inspector.crop_on.setFocus()
        self._on_status("画面裁剪已在右栏属性页展开")

    def _toolbar_freeze(self):
        if self.view.freeze_at_playhead(3.0):
            self._refresh_inspector()
            self.view.update()

    def _toolbar_magnet(self, on: bool):
        self.view.magnet_enabled = bool(on)
        self._on_status(f"主轨磁吸 · {'开' if on else '关'}")

    def _toolbar_snap(self, on: bool):
        self.view.snap_enabled = bool(on)
        self._on_status(f"自动吸附 · {'开' if on else '关'}")

    def _toolbar_follow(self, on: bool):
        """v0.8.22：播放头跟随开关，状态存盘（下次开还照上次）"""
        self.view.follow_enabled = bool(on)
        QSettings("PigHoush", "PigHoushCut").setValue("ui/follow_playhead", bool(on))
        self._on_status(f"播放头跟随 · {'开' if on else '关'}")

    def _zoom_step(self, delta: int):
        self.zoom.setValue(max(self.zoom.minimum(),
                               min(self.zoom.maximum(), self.zoom.value() + delta)))

    def _sync_zoom_slider(self, pps: int):
        """v0.7.70：时间轴滚轮 / +/- / 适应窗口改了缩放，滑杆跟着走（不回声）"""
        on = max(self.zoom.minimum(), min(self.zoom.maximum(), int(pps)))
        if self.zoom.value() == on:
            return
        self.zoom.blockSignals(True)
        self.zoom.setValue(on)
        self.zoom.blockSignals(False)

    def _sync_snap_btn(self, on: bool):
        """v0.7.70：时间轴右键菜单关掉吸附，顶栏「吸附」按钮跟着灭（不回声）"""
        btn = getattr(self, "tb_snap", None)
        if btn is None or btn.isChecked() == bool(on):
            return
        btn.blockSignals(True)
        btn.setChecked(bool(on))
        btn.blockSignals(False)

    def _save_snap_px(self, px: int):
        """v0.7.71：时间轴右键改了吸附距离，存进 QSettings 下次沿用"""
        try:
            self.qs.setValue("snap_px", int(px))
        except Exception:
            pass

    def _zoom_fit(self):
        """把整条工程缩放到视口宽度：剪映右侧「适应」同款。"""
        dur = max(1, int(self.project.duration))
        pps = int(self.view.canvas_w / max(0.1, dur / max(1, self._fps_now())))
        self.zoom.setValue(max(self.zoom.minimum(), min(self.zoom.maximum(), pps)))
        self.view.scroll_x = 0
        self.view._sync_scrollbar()
        self.view.update()

    def _mc_grid_schedule(self):
        """v0.7.67 打开宫格时跟着播放头；v0.7.91 改成**节流**而不是去抖：
        每 200ms 最多推一帧进去，播放中也在持续跟，不再等停下来才刷一次。
        （去抖会在播放时被无限推迟，看着就是"宫格不动"。）"""
        dlg = getattr(self, "_mc_grid", None)
        if dlg is None or not dlg.isVisible():
            return
        if not getattr(dlg, "follow_on", True):
            return
        t = getattr(self, "_mc_grid_timer", None)
        if t is None:
            t = QTimer(self)
            t.setSingleShot(True)
            t.timeout.connect(self._mc_grid_tick)
            self._mc_grid_timer = t
        if t.isActive():
            return                      # 已经排了，到点自会推最新播放头
        t.start(200)

    def _mc_grid_tick(self):
        dlg = getattr(self, "_mc_grid", None)
        if dlg is None or not dlg.isVisible():
            return
        dlg.follow(int(self.view.playhead))

    def _hold_player_pos(self, frame: int, ms: int = 400):
        """v0.7.97：主动 seek 后短暂锁住"期望帧"。

        mpv 的 seek 是异步的，刚 seek 完它会先回抛一次旧位置。以前这个旧位置
        会经 `_on_player_pos` 写回时间轴，表现为拖到 120 帧又弹回 50 帧（用户
        说的"播放条不跟随"）。这里记下期望帧与截止时间，回抛的旧位置直接丢掉。
        """
        self._seek_expect = int(frame)
        self._seek_hold = time.monotonic() + max(0.05, ms / 1000.0)

    def _on_playhead(self, frame: int, total: int):
        self.tl_timecode.setText(f"{fmt_tc(frame)} / {fmt_tc(total)}")
        # 播放头动了：检查器里"当前帧的关键帧值"要跟着插值刷新
        if hasattr(self, "inspector"):
            self.inspector.set_playhead(frame)
        # v0.7.75 形状关键帧：钢笔编辑中换帧，画布上的形状跟着插值走
        _mc = getattr(self, "_mask_edit_clip", None)
        if _mc is not None and hasattr(self.stage, "set_mask_frame"):
            try:
                if _mc.mask_shape_frames():
                    self.stage.set_mask_frame(*_mc.mask_shape_at(self._mask_rel_of(_mc)))
            except Exception:
                pass
        if hasattr(self, "grade"):
            self.grade.set_playhead(frame)      # v0.7.64 调色页同样跟播放头
        self._sync_drag_target()          # 合成片里播放头离开片段后就不该再能拖
        if hasattr(self, "big_tc"):
            self.big_tc.setText(fmt_tc(frame))
            self.total_tc.setText(f"/ {fmt_tc(total)}")
        self._sync_seek_bar(frame)
        self._scope_schedule()            # v0.7.57 播放头停了就刷一次示波器
        self._mc_grid_schedule()          # v0.7.67 宫格跟着播放头（去抖）
        if self._sync_guard:
            return
        p = getattr(getattr(self, "stage", None), "player", None)
        if self._pmode == "timeline" and (p is None or not p.ready or not self.stage._loaded):
            # 还没有代理片：画面跳不了，但至少别让用户以为点了没反应
            if hasattr(self, "tl_stat"):
                self.tl_stat.setText(f"播放头 {fmt_tc(frame)} · 预览未生成（空格或点播放会先生成）")
            return
        if p is None or not p.ready:
            return
        if self._pmode == "timeline" and self.stage._loaded:
            # 播放中点标尺 / 拖动播放头也要立刻跳过去；以前这里"播放中直接 return"，
            # 结果拖动时画面不跟手，看着就是"点了没反应"
            self._sync_guard = True
            try:
                self._player_seek(max(0.0, frame / max(1, self._fps_now())))
            finally:
                self._sync_guard = False
            self._hold_player_pos(frame)
            return
        c = self._preview_clip_obj()
        if c is not None:
            if self.stage._still is not None:
                # v0.7.96：静帧对不上新位置了，作废它，画面交给 mpv（随后会重新贴合成帧）
                self.stage.clear_still()
            rel = max(0, frame - c.start)
            if hasattr(c, "src_sec_at"):
                sec = max(0.0, c.src_sec_at(rel, self._fps_now()))
            else:
                sec = max(0.0, float(c.src_in) / max(1, self._fps_now())
                          + rel / max(1, self._fps_now()))
            # 和合成模式一样加守卫：否则 seek 回抛 positionChanged，会把刚拖到的
            # 播放头按旧位置又算回去，表现为拖了只前进一两帧。
            self._sync_guard = True
            try:
                p.seek(sec)
            finally:
                self._sync_guard = False
            self._hold_player_pos(frame)
        elif self._pmode != "timeline" and hasattr(self, "tl_stat"):
            # v0.7.85：播放头动了但画面没东西可 seek（还没选中片段、也没生成合成预览），
            # 至少说清楚，别让人以为点时间轴没反应。
            self.tl_stat.setText(
                f"播放头 {fmt_tc(frame)} · 预览未生成（按空格生成整条时间轴的预览）")
        if self._pmode == "clip":
            self._request_drag_still()  # v0.7.96 单片段模式：换帧也贴合成静帧

    # ---------- U4 合成预览 ----------
    def _on_comp_progress(self, pct: int):
        self.tl_stat.setText(f"{getattr(self, '_comp_label', '合成整条时间轴')} · {pct}%")
        # 首播要先渲一条代理片（几十秒的工程约几秒），期间把话说在画面中间，
        # 不然按空格只看到状态栏小字，体感就是「没反应」
        # v0.8.18b：边渲边播期间不能再贴这行字 —— set_busy_text 会藏掉 mpv 子窗并把
        # stage._loaded 置 False，画面立刻黑掉、播放头也拖不动（实测拖 6s 没反应）
        streaming_playing = getattr(self, "_comp_stream", False) and self._stream_played
        if hasattr(self, "stage") and not streaming_playing:
            self.stage.set_busy_text(
                (f"正在生成预览 {pct}%\n前几段已能播放，后面边渲边接" if getattr(self, "_comp_stream", False)
                 else f"正在生成预览 {pct}%\n首播需要先渲一遍，之后拖动/重播都是即时"))
        if hasattr(self, "seek_bar") and not (getattr(self, "_comp_stream", False)
                                              and self._stream_played):
            # 边渲边播时进度条要跟着播放走，别再被渲染百分比抢走
            self.seek_bar.blockSignals(True)
            self.seek_bar.setValue(max(0, min(1000, pct * 10)))
            self.seek_bar.blockSignals(False)

    def _comp_head(self) -> str:
        """状态栏头部：多块工程说清楚命中了几块、要重渲几块"""
        try:
            segs = self.comp.plan(self.project)
        except Exception:
            return "合成整条时间轴"
        n = len(segs)
        if n <= 1:
            return "合成整条时间轴"
        n_hit = sum(1 for s in segs if s["hit"])
        return f"合成整条时间轴 · 分段 {n_hit}/{n} 命中，重渲 {n - n_hit} 段"

    def _on_comp_done(self, path: str):
        streaming = getattr(self, "_comp_stream", False)
        self._comp_busy = False
        if hasattr(self, "stage"):
            self.stage.set_busy_text(None)
        if hasattr(self, "play_btn"):
            self.play_btn.setEnabled(True)
        note = ""
        st = getattr(self, "_comp_stats", None)
        if st and st[1] > 1:
            note = f" · 本次渲染 {st[1] - st[0]}/{st[1]} 段"
        if streaming:
            # 边播边渲：画面早就在放了，这里只是把整条代理片收口，别再回调一次起播
            self._comp_stream = False
            self._stream_pending = None
            self._on_status(f"预览全部渲好{note} · 之后拖动/重播即时")
            return
        self._on_status(f"合成就绪 · {Path(path).name}{note}")
        cb, self._comp_then = self._comp_then, None
        if cb:
            cb(path)
        self._schedule_prefetch()

    def _on_comp_fail(self, msg: str):
        self._comp_busy = False
        self._comp_then = None
        if hasattr(self, "stage"):
            self.stage.set_busy_text(None)
        if hasattr(self, "play_btn"):
            self.play_btn.setEnabled(True)
        self.tl_stat.setText("合成失败")
        print("[compositor]", msg, file=sys.stderr)

    def _ensure_composite(self, then, stream: bool = True):
        """有缓存直接回调，否则后台 ffmpeg 渲染。

        v0.8.18：默认走「边渲边播」—— 从播放头所在的那一块开始渲，第一块落地就先播，
        剩下的块边渲边挂进 mpv 播放列表；等全部渲完再把整条代理片收口，之后拖动即时。
        stream=False 只用于确实要等整条的场景（例如调用方需要一条完整文件）。
        """
        if not self._comp_busy:
            fast = plain_preview_src(self.project)
            if fast is not None:
                # 单段无效果：不烘合成了，直接播原片（和成片画面一致）
                self._comp_stats = None
                self._comp_direct = True
                self._on_status("预览直接播素材 · 单段无效果，不用等合成")
                then(str(fast))
                return
        self._comp_direct = False
        if self._comp_busy:
            self._comp_then = then
            return
        hit = self.comp.cached(self.project)
        if hit:
            self._refresh_comp_stats()
            then(str(hit))
            return
        self._comp_busy = True
        self._comp_then = then
        self.play_btn.setEnabled(False)
        self._comp_label = self._comp_head()
        self._refresh_comp_stats()
        self._on_status(f"{self._comp_label} · 0%")
        if hasattr(self, "stage"):
            txt = ("正在生成预览 0%\n第一段渲好就开播，不用等整条"
                   if stream else "正在生成预览 0%\n首播需要先渲一遍，之后拖动/重播都是即时")
            self.stage.set_busy_text(txt)
        if stream:
            self._stream_segs = self.comp.plan(self.project)
            self._stream_played = False
            self._stream_pending = None
            self._comp_stream = True
            self._stream_frame0 = int(getattr(self.view, "playhead", 0))
            self._stream_autoplay = self._stream_should_play()
            self.comp.start(self.project, stream=True,
                            from_frame=int(getattr(self.view, "playhead", 0)))
        else:
            self._comp_stream = False
            self.comp.start(self.project)

    def _stream_should_play(self) -> bool:
        """这次「边渲边播」渲好第一段后要不要自动开播。

        v0.8.27：以前是一律 play()。合成模式下本来停在某一帧、只是改了句字幕或
        调了个色，渲好后播放头会从那一帧一路跑到片尾 —— 用户要的是"看看这一帧
        改成什么样"，不是要放片。现在只有两种情况自动播：
          1) 本来就在播（改前改后都在放，别打断）；
          2) 还没进合成模式（插入素材 / 刚进合成，A2 的"拖入即播"场景）。
        """
        if str(getattr(self, "_pmode", "")) != "timeline":
            return True
        p = getattr(getattr(self, "stage", None), "player", None)
        return bool(p is not None and not getattr(p, "paused", True))

    def _seg_of_path(self, path: str):
        segs = self._stream_segs or self.comp.plan(self.project)
        for s in segs:
            if str(s["path"]) == str(path):
                return s
        return None

    def _on_seg_ready(self, path: str):
        """某一块渲好了：第一次就开播，之后往播放列表里接着挂。"""
        if not self._comp_stream:
            return
        seg = self._seg_of_path(path)
        if seg is None:
            return
        fps = max(1, self._fps_now())
        base = seg["t0"] / fps
        p = getattr(getattr(self, "stage", None), "player", None)
        if p is None:
            return
        if not self._stream_played:
            self._stream_played = True
            self._pmode = "timeline"
            start = max(0.0, self.view.playhead / fps - base)
            self.stage.set_busy_text(None)      # 揭掉"正在生成预览"，否则 mpv 子窗还藏着
            if not self.stage.play_file(path, start, base=base):
                self._on_status("预览装载失败（mpv 未就绪？）")
                return
            self._comp_then = None       # 已经在播了，finished 时不要再起播一次
            self.stage._look_clip = None
            self._sync_drag_target()
            self._comp_stats = (sum(1 for s in (self._stream_segs or []) if s["hit"]),
                                len(self._stream_segs or []))
            st = self._comp_stats
            if getattr(self, "_stream_autoplay", True):
                p.play()
                self.play_btn.setEnabled(True)
                self._on_status(f"边渲边看 · 已就绪 {st[0]}/{st[1]} 段，后台继续渲")
                return
            # 停着改参数的情况：画面就停在这一帧，别自己往前跑
            p.pause()
            self.play_btn.setEnabled(True)
            self._on_status(f"预览已更新 · 已就绪 {st[0]}/{st[1]} 段，后台继续渲")
            return
        p.append(path, base)
        pend = self._stream_pending
        if pend is not None and p.covers(pend):
            p.seek_abs(pend)
            self._stream_pending = None

    SEEK_MIN_GAP = max(0.0, float(os.environ.get("PIGCUT_SEEK_GAP_MS", "40")) / 1000.0)
    # ^ v0.8.23：拖动时两次 seek 的最小间隔（25 次/秒）。PIGCUT_SEEK_GAP_MS=0 可关掉节流对比。
    #   实测 40ms：每条拖动事件 0.67ms（原来 4.41ms），画面最多落后红线 80ms（不到两帧）。

    def _player_seek(self, sec: float, force: bool = False):
        """时间轴模式下的 seek：分段播放要按工程绝对时间找段，没渲到的先记着。

        v0.8.23：加节流。mpv 的 seek 命令是在 GUI 线程里同步发的，实测每次阻塞
        4~8 ms；拖播放头时鼠标事件 16 ms 一波，全发下去主线程就被 seek 占满
        （60 步实测每条事件 4.41 ms、峰值 12.7 ms，红线开始掉队）。这里只保证
        "最新目标"：拖动中（self._seeking）距上次下发不足 SEEK_MIN_GAP 就攒着，
        由定时器补发；松手时 force=True 立刻落最后一帧。非拖动场景（点标尺、
        按方向键）不节流。节流后每条事件 0.67 ms。
        """
        p = getattr(getattr(self, "stage", None), "player", None)
        if p is None or not p.ready:
            return
        self._seek_want = float(sec)
        if self.SEEK_MIN_GAP <= 0:          # 关掉节流（对比/排障用）
            self._seek_last = time.monotonic()
            self._do_player_seek(float(sec))
            return
        now = time.monotonic()
        if (not force and getattr(self, "_seeking", False)
                and now - getattr(self, "_seek_last", 0.0) < self.SEEK_MIN_GAP):
            if getattr(self, "_seek_timer", None) is None:
                self._seek_timer = QTimer(self)
                self._seek_timer.setSingleShot(True)
                self._seek_timer.timeout.connect(self._flush_seek)
            left = int(max(5.0, (self.SEEK_MIN_GAP - (now - self._seek_last)) * 1000))
            self._seek_timer.start(left)
            return
        if getattr(self, "_seek_timer", None) is not None:
            self._seek_timer.stop()
        self._seek_last = now
        self._do_player_seek(float(sec))

    def _flush_seek(self):
        """把节流攒下的最后一个目标补发（定时器到点 / 松手时调用）。"""
        want = getattr(self, "_seek_want", None)
        if want is None:
            return
        self._seek_last = time.monotonic()
        self._do_player_seek(want)

    def _do_player_seek(self, sec: float):
        p = getattr(getattr(self, "stage", None), "player", None)
        if p is None or not p.ready:
            return
        if len(p.playlist_marks()) > 1 or (self._comp_stream and self._stream_played):
            if p.covers(sec):
                p.seek_abs(sec)
                self._stream_pending = None
            else:
                # 这一段还没渲出来：画面先停在原处，等它渲好了自动跳过去
                self._stream_pending = float(sec)
                self._on_status("目标位置还在渲染 · 渲好自动跳过去")
            return
        p.seek(sec)

    def _refresh_comp_stats(self):
        """(已命中块数, 总块数)，供状态栏说明本次到底渲了几段"""
        try:
            segs = self.comp.plan(self.project)
            self._comp_stats = (sum(1 for s in segs if s["hit"]), len(segs))
        except Exception:
            self._comp_stats = None

    def _play_timeline(self, path: str):
        self._pmode = "timeline"
        start = max(0.0, self.view.playhead / max(1, self._fps_now()))
        if not self.stage.play_file(path, start):
            self._on_status("合成片装载失败（mpv 未就绪？）")
            return
        self.stage._look_clip = None
        self._sync_drag_target()
        self.stage.player.toggle_play()
        note = ""
        st = getattr(self, "_comp_stats", None)
        if st and st[1] > 1:
            note = f" · 本次渲染 {st[1] - st[0]}/{st[1]} 段"
        if getattr(self, "_comp_direct", False):
            self._on_status(f"预览 · 从 {fmt_tc(self.view.playhead)} 起{note}")
        else:
            self._on_status(f"合成预览播放 · 从 {fmt_tc(self.view.playhead)} 起{note}")

    def toggle_composite_play(self):
        """供冒烟/外部调用：开始整条时间轴预览"""
        if self._pmode == "timeline" and self.stage._loaded and self.stage.player.ready:
            self.stage.player.toggle_play()
            return
        if self._comp_busy:
            return
        self._ensure_composite(self._play_timeline)

    # ---------- U4 导出 ----------
    def _open_exports(self):
        d = self.exporter.out_dir
        if d.exists():
            os.startfile(str(d))

    def _on_export_menu(self, act):
        job = act.data()
        if job:
            self.start_export(job)

    def _set_theme(self, key: str):
        """界面主题切换：深色 / 浅色。qss 重载 + QPalette 重设 + logo 换版。"""
        if not pal.set_theme(key):
            return
        self.qs.setValue("ui/theme", pal.THEME)
        text = pal.QSS.read_text(encoding="utf-8")
        self.setStyleSheet(text)
        app = QApplication.instance()
        if app is not None:
            app.setStyleSheet(text)          # 弹窗是顶层窗口，不吃主窗的 QSS
            _apply_palette(app)
            if pal.APP_ICON.exists():
                app.setWindowIcon(QIcon(str(pal.APP_ICON)))
        if hasattr(self, "_logo_mark") and pal.LOGO.exists():
            pm = QPixmap(str(pal.LOGO)).scaled(34, 34, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            self._logo_mark.setPixmap(pm)
            self._logo_mark.setFixedSize(34, 34)
        for act in self._theme_menu.actions():
            act.setChecked(act.text() == pal.P["name"])
        self.update()
        for w in self.findChildren(QWidget):
            w.update()
        self.tl_stat.setText(f"界面主题 · {pal.P['name']}")

    # ---------- v0.7.40 字幕查找替换 ----------
    def _open_caption_find(self):
        """T1 全部字幕的批量查找替换（剪映「字幕」页的查找替换）"""
        from PySide6.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QLabel,
                                       QLineEdit, QVBoxLayout)
        t1 = self.project.find_track("T1")
        if t1 is None or not t1.clips:
            self._on_status("字幕查找替换：T1 还没有字幕")
            return
        dlg = QDialog(self)
        dlg.setWindowTitle("字幕查找替换")
        dlg.setMinimumWidth(400)
        lay = QVBoxLayout(dlg)
        lay.setContentsMargins(16, 14, 16, 12)
        lay.setSpacing(8)
        lab = QLabel(f"T1 共 {len(t1.clips)} 条字幕 · 只改文字，不动时间与样式")
        lab.setObjectName("InspHint")
        lay.addWidget(lab)
        ed_find = QLineEdit()
        ed_find.setPlaceholderText("查找内容")
        ed_find.setObjectName("ExportCombo")
        ed_rep = QLineEdit()
        ed_rep.setPlaceholderText("替换为（留空 = 删除这几个字）")
        ed_rep.setObjectName("ExportCombo")
        ck_case = QCheckBox("区分大小写")
        lay.addWidget(ed_find)
        lay.addWidget(ed_rep)
        lay.addWidget(ck_case)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("全部替换")
        bb.button(QDialogButtonBox.Cancel).setText("取消")
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        lay.addWidget(bb)
        ed_find.setFocus()
        if dlg.exec() != QDialog.Accepted:
            return
        self.replace_captions(ed_find.text(), ed_rep.text(), ck_case.isChecked())

    def replace_captions(self, find: str, repl: str, case: bool = False) -> int:
        """把所有 T1 片段里的 find 换成 repl，整次一条撤销。返回改了几条。"""
        t1 = self.project.find_track("T1")
        if t1 is None or not find:
            return 0
        cmds = []
        for c in t1.clips:
            text = str(c.name or "")
            if case:
                if find not in text:
                    continue
                new = text.replace(find, repl)
            else:
                if find.lower() not in text.lower():
                    continue
                # 不区分大小写：只替换命中的片段，保留原文其余大小写
                new = re.sub(re.escape(find), repl.replace("\\", r"\\"), text, flags=re.I)
            if new != text:
                cmds.append(SetName(clip=c, before=text, after=new))
        if not cmds:
            self._on_status(f"字幕查找替换：没有命中「{find}」")
            return 0
        self.view.undo_stack.push(Group(label="字幕查找替换", cmds=cmds))
        self._mark_dirty(True)
        self._on_status(f"字幕查找替换 · {len(cmds)} 条 · Ctrl+Z 可整体撤销")
        self.view.update()
        if self._pmode == "comp":
            self.toggle_composite_play()       # 台词变了，重渲一次
        return len(cmds)

    # ---------------- v0.7.92 字幕说话人分离 ----------------
    def _caption_clips(self) -> list:
        """T1 上所有非空字幕（分离说话人的输入）"""
        out = []
        for t in self.project.tracks:
            if getattr(t, "kind", "") == "caption" and not getattr(t, "hidden", False):
                out += [c for c in t.clips if (c.name or "").strip()]
        return out

    def _separate_speakers(self, k: int = 0):
        """按音色把字幕分给 1–4 个说话人；k=0 时自动估人数。

        后台线程里跑（逐条 ffmpeg 取音频 + numpy 特征），完成后压一条
        Group(SetClipText) —— 一次 Ctrl+Z 全部退回。
        """
        from ..engine import speakers as sp
        clips = self._caption_clips()
        if len(clips) < 2:
            self._on_status("说话人分离：T1 至少要有 2 条字幕")
            return None
        if getattr(self, "_sep_thread", None) is not None and self._sep_thread.isRunning():
            self._on_status("说话人分离正在跑，先等这一轮结束")
            return None
        w = sp.SeparateWorker(self.project, clips, k)
        self._sep_thread = w
        w.progress.connect(
            lambda i, n: self.tl_stat.setText(f"说话人分离 · 分析音频 {i}/{n}"))
        w.done.connect(lambda res, cs=clips: self._sep_apply(res, cs))
        w.fail.connect(lambda msg: self._on_status(f"说话人分离失败：{msg}"))
        self._on_status(f"说话人分离 · 开始分析 {len(clips)} 条字幕的音色…")
        w.start()
        return w

    def _sep_apply(self, res: dict, clips: list):
        self._sep_thread = None
        if not res:
            self._on_status("说话人分离：没有可用结果")
            return
        labels = res.get("labels") or []
        if not any(labels):
            self._on_status("说话人分离：字幕段都没有可分析的音轨（检查是否静音轨 / 无音频）")
            return
        from ..engine import speakers as sp
        pairs = sp.apply_labels(clips, labels, colorize=True)
        cmds = [SetClipText(clip=c, before=b, after=a) for c, b, a in pairs]
        if cmds:
            self.view.undo_stack.push(Group(label="字幕说话人分离", cmds=cmds))
        self.view.update()
        counts = {}
        for n in labels:
            if n:
                counts[n] = counts.get(n, 0) + 1
        txt = " / ".join(f"说话人{n} {c} 条" for n, c in sorted(counts.items()))
        extra = ""
        if res.get("undetected"):
            extra = f" · {res['undetected']} 条音频取不到（未标）"
        self._on_status(f"说话人分离完成 · {txt}{extra} · Ctrl+Z 可整体撤销")
        if self._pmode == "comp":
            self.toggle_composite_play()       # 字色变了，重渲一次

    def _open_caption_style(self):
        """字幕样式：字体 / 字号 / 字色 / 描边 / 底距，存工程、导出时生效"""
        from .caption_style_dialog import CaptionStyleDialog
        dlg = CaptionStyleDialog(ROOT,
                                 dict(getattr(self.project, "caption", {}) or {}), self)
        if dlg.exec() != CaptionStyleDialog.Accepted:
            return
        self.project.caption = dlg.values()
        self._mark_dirty(True)
        st = self.project.caption
        self.tl_stat.setText(f"字幕样式 · {st['font']} {st['size']}px · "
                             f"描边 {st['outline']}px · 已在下次导出生效")

    # ---------------- v0.7.66 快捷键逐项改绑 ----------------
    def key_binding_rows(self) -> list[tuple[str, str, str, str]]:
        """(分组, 动作, 中文名, 当前键串) —— 供改绑对话框与冒烟测试使用。"""
        out = []
        for action, (group, title) in keyscheme.ACTIONS.items():
            seqs = self._keys.get(action, []) or []
            out.append((group, action, title, " / ".join(seqs) if seqs else "（未绑定）"))
        order = {g: i for i, g in enumerate(keyscheme.GROUP_ORDER)}
        out.sort(key=lambda r: (order.get(r[0], 99), list(keyscheme.ACTIONS).index(r[1])))
        return out

    def key_conflict(self, action: str, seqs: list[str]) -> str:
        """新键是否和别的动作撞：返回撞上的动作中文名，没有返回空串。"""
        want = {str(s).strip().lower() for s in seqs if str(s).strip()}
        if not want:
            return ""
        for other, (_g, title) in keyscheme.ACTIONS.items():
            if other == action:
                continue
            have = {str(s).strip().lower() for s in (self._keys.get(other) or [])}
            if want & have:
                return title
        return ""

    def set_key_binding(self, action: str, seqs) -> bool:
        """改一个动作的键：写 overrides → 存盘 → 重建 QShortcut。seqs 空 = 解绑。"""
        if action not in keyscheme.ACTIONS:
            return False
        seqs = [str(s).strip() for s in (seqs or []) if str(s).strip()]
        base = keyscheme.default_for(action, self._scheme)
        if seqs == base:
            self._key_over.pop(action, None)      # 和出厂一致就别存覆盖
        else:
            self._key_over[action] = seqs
        try:
            self.qs.setValue("shortcut_overrides", keyscheme.dump_overrides(self._key_over))
        except Exception:
            pass
        self._install_shortcuts()
        title = keyscheme.ACTIONS[action][1]
        self._on_status(f"快捷键 {title} → {' / '.join(seqs) if seqs else '未绑定'}")
        return True

    def reset_key_bindings(self) -> None:
        """全部恢复出厂键（清掉所有逐项覆盖）。"""
        self._key_over = {}
        try:
            self.qs.setValue("shortcut_overrides", "")
        except Exception:
            pass
        self._install_shortcuts()
        self._on_status("快捷键已全部恢复默认")

    def _open_key_bindings(self):
        """逐项改键对话框：列全部可改动作，点「改键」后按下新组合即可。"""
        from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QHBoxLayout, QKeySequenceEdit,
                                       QLabel, QPushButton, QScrollArea, QVBoxLayout, QWidget)

        dlg = QDialog(self)
        dlg.setWindowTitle(f"快捷键设置 · {self._scheme}")
        dlg.setMinimumSize(660, 620)
        outer = QVBoxLayout(dlg)
        outer.setContentsMargins(18, 14, 18, 12)
        outer.setSpacing(8)
        tip = QLabel("点「改键」后直接按下想用的组合（Esc 取消）。改完立即生效并记住；"
                     "「恢复默认」把当前动作还原成出厂键。J/K/L、方向键、I/O、Del "
                     "这类逐帧 / 定位键走播放器逻辑，不在这张表里。")
        tip.setWordWrap(True)
        tip.setStyleSheet(f"color:{pal.P['ruler_text']}; font-size:11px;")
        outer.addWidget(tip)

        host = QWidget()
        body = QVBoxLayout(host)
        body.setContentsMargins(0, 0, 6, 0)
        body.setSpacing(2)
        rows: dict[str, QLabel] = {}

        def refresh():
            rows.clear()
            for i in reversed(range(body.count())):
                w = body.itemAt(i).widget()
                if w is not None:
                    w.deleteLater()
            last_group = ""
            for group, action, title, keys in self.key_binding_rows():
                if group != last_group:
                    head = QLabel(group)
                    head.setStyleSheet(f"color:{pal.P['accent']}; font-weight:600; "
                                       f"font-size:12px; padding-top:8px;")
                    body.addWidget(head)
                    last_group = group
                line = QWidget()
                h = QHBoxLayout(line)
                h.setContentsMargins(0, 0, 0, 0)
                h.setSpacing(8)
                nm = QLabel(title)
                nm.setStyleSheet(f"color:{pal.P['text']}; font-size:12px;")
                nm.setMinimumWidth(210)
                kb = QLabel(keys)
                kb.setStyleSheet(
                    f"border:1px solid {pal.P['card_line']}; border-radius:4px; "
                    f"padding:2px 8px; color:{pal.P['text']}; font-size:11px; "
                    f"font-family:Consolas; background:{pal.P['ruler_bg']};")
                kb.setMinimumWidth(150)
                rows[action] = kb
                b_edit = QPushButton("改键")
                b_edit.setObjectName("GhostBtn")
                b_edit.setFixedWidth(62)
                b_edit.clicked.connect(lambda _=False, a=action: pick(a))
                b_clear = QPushButton("清除")
                b_clear.setObjectName("GhostBtn")
                b_clear.setFixedWidth(62)
                b_clear.clicked.connect(lambda _=False, a=action: clear(a))
                b_def = QPushButton("默认")
                b_def.setObjectName("GhostBtn")
                b_def.setFixedWidth(62)
                b_def.clicked.connect(lambda _=False, a=action: to_default(a))
                h.addWidget(nm)
                h.addWidget(kb)
                h.addStretch(1)
                h.addWidget(b_edit)
                h.addWidget(b_clear)
                h.addWidget(b_def)
                body.addWidget(line)
            body.addStretch(1)

        def pick(action: str):
            sub = QDialog(dlg)
            sub.setWindowTitle("按下新的组合键")
            v = QVBoxLayout(sub)
            v.setContentsMargins(16, 14, 16, 12)
            lab = QLabel(f"{keyscheme.ACTIONS[action][1]}：直接按组合键")
            lab.setStyleSheet(f"color:{pal.P['text']}; font-size:12px;")
            v.addWidget(lab)
            ed = QKeySequenceEdit()
            ed.setClearButtonEnabled(True)
            ed.setFixedWidth(240)
            v.addWidget(ed)
            warn = QLabel("")
            warn.setStyleSheet("color:#E5A33A; font-size:11px;")
            warn.setWordWrap(True)
            v.addWidget(warn)
            bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
            bb.button(QDialogButtonBox.Ok).setText("确定")
            bb.button(QDialogButtonBox.Cancel).setText("取消")
            v.addWidget(bb)

            def check():
                s = ed.keySequence().toString()
                name = self.key_conflict(action, [s]) if s else ""
                warn.setText(f"注意：{s} 已经绑给「{name}」，两处会同时响应" if name else "")

            ed.keySequenceChanged.connect(check)
            bb.accepted.connect(sub.accept)
            bb.rejected.connect(sub.reject)
            if sub.exec() != QDialog.Accepted:
                return
            seq = ed.keySequence().toString().strip()
            if not seq:
                return
            self.set_key_binding(action, [seq])
            refresh()

        def clear(action: str):
            self.set_key_binding(action, [])
            refresh()

        def to_default(action: str):
            self._key_over.pop(action, None)
            self.set_key_binding(action, keyscheme.default_for(action, self._scheme))
            refresh()

        refresh()
        sa = QScrollArea()
        sa.setWidgetResizable(True)
        sa.setWidget(host)
        sa.setStyleSheet("QScrollArea{border:none; background:transparent;}")
        outer.addWidget(sa, 1)

        foot = QHBoxLayout()
        b_all = QPushButton("恢复全部默认")
        b_all.setObjectName("GhostBtn")
        b_all.clicked.connect(lambda: (self.reset_key_bindings(), refresh()))
        foot.addWidget(b_all)
        foot.addStretch(1)
        bb = QDialogButtonBox(QDialogButtonBox.Ok)
        bb.button(QDialogButtonBox.Ok).setText("关闭")
        bb.accepted.connect(dlg.accept)
        foot.addWidget(bb)
        outer.addLayout(foot)
        dlg.exec()

    def _show_about(self):
        """文件菜单 → 关于：版本号 / 运行时 / 工程缓存位置。

        以前界面上没有任何版本入口，用户反馈问题只能靠猜是哪一版。
        """
        from ..engine.compositor import ENGINE_TAG as _tag
        import platform as _plat
        import sys as _sys
        from PySide6 import __version__ as _qt
        ver = str(_tag).lstrip("v")
        text = (
            f"<b>PigHoush Cut {ver}</b><br><br>"
            f"本地原生视频剪辑器（Windows 桌面端）<br>"
            f"Python {_sys.version.split()[0]} · Qt {_qt} · {_plat.machine()}<br><br>"
            f"缓存目录：{getattr(self.comp, 'cache_dir', '—')}<br>"
            f"工程格式：OTIO（JSON）"
        )
        box = QMessageBox(self)
        box.setWindowTitle("关于 PigHoush Cut")
        box.setTextFormat(Qt.RichText)
        box.setText(text)
        box.setStandardButtons(QMessageBox.Ok)
        # v0.8.51：版本号旁边就能查新版，不用再翻菜单
        chk = box.addButton("检查更新…", QMessageBox.ActionRole)
        box.exec()
        if box.clickedButton() is chk:
            self._open_update()

    def _open_update(self):
        """文件菜单 → 检查更新（v0.8.51）。"""
        from .update_dialog import open_update_dialog
        dlg = getattr(self, "_update_dlg", None)
        try:
            if dlg is not None and dlg.isVisible():
                dlg.raise_()
                dlg.activateWindow()
                return dlg
        except RuntimeError:                   # 已被 Qt 回收
            self._update_dlg = None
        self._update_dlg = open_update_dialog(self)
        return self._update_dlg

    def _open_palette(self):
        """F1 / Ctrl+K：全局搜索。命令直接从现有菜单里现收，不另维护一份清单。"""
        from . import command_palette
        old = getattr(self, "_palette", None)
        if old is not None:
            try:
                old.close()
            except RuntimeError:          # 已被 Qt 回收
                pass
        self._palette = command_palette.Palette(self, command_palette.collect(self))
        self._palette.show_for(self)
        return self._palette

    def _show_shortcuts(self):
        """F1：快捷键一览（分组列出，键位对齐剪映习惯，本工具自定义的另标）"""
        from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QGridLayout,
                                       QLabel, QVBoxLayout)
        groups = [
            ("播放 / 定位", [
                ("空格", "播放 / 暂停"),
                ("J", "倒放（连按 1× → 2× → 4× → 8×）"),
                ("K", "暂停"),
                ("L", "正放（连按 1× → 2× → 4× → 8×）"),
                ("← / →", "后退 / 前进 1 帧"),
                ("Shift+← / →", "后退 / 前进 1 秒（25 帧）"),
                ("Ctrl+← / →", "跳到上一个 / 下一个剪辑点"),
                ("Home / End", "回到片头 / 片尾"),
                ("I / O", "在播放头设入点 / 出点"),
                ("Shift+I", "清除入点 / 出点"),
                ("M", "在播放头加标记点（标尺上拖动 / 右键改名删除）"),
            ]),
            ("编辑", [
                ("Ctrl+B", "在红色分割线处切开（鼠标在哪切哪；有选中片段时只切选中的）"),
                ("Delete / Backspace", "删除选中片段（视频/人声轨空隙自动闭合）"),
                ("Alt+拖动", "复制片段到拖动位置（原段留在原处）"),
                ("Ctrl+Z", "撤销"),
                ("Ctrl+Shift+Z / Ctrl+Y", "重做"),
                ("Ctrl+C", "复制选中片段"),
                ("Ctrl+X", "剪切选中片段"),
                ("Ctrl+V", "粘贴到播放头（按原相对位置、同轨落位）"),
                ("Ctrl+A", "全选（锁定轨道跳过）"),
                ("Ctrl+Alt+C", "复制属性（调色 / LUT / 特效 / 混合 / 变速 / 音量）"),
                ("Ctrl+Alt+V", "把属性粘贴到选中片段"),
            ]),
            ("视图", [
                ("Ctrl+滚轮", "时间轴放大 / 缩小"),
                ("+ / -", "时间轴放大 / 缩小（1.25× / 0.8×）"),
                ("F11", "全屏 / 退出全屏"),
                ("Esc", "退出全屏"),
                ("F1 / Ctrl+K", "全局搜索（输入功能名直接跳过去）"),
                ("Shift+F1", "打开本快捷键一览"),
            ]),
            ("工程 / 导出", [
                ("Ctrl+N", "新建工程"),
                ("Ctrl+O", "打开工程…"),
                ("Ctrl+S", "保存"),
                ("Ctrl+Shift+S", "另存为…"),
                ("Ctrl+E", "打开导出参数面板"),
            ]),
        ]
        # 当前方案专属：FCPX 有工具栏字母键，剪映没有
        if self._scheme == keyscheme.FCPX:
            groups.insert(2, ("FCPX 工具键", [
                ("A", "选择工具（默认）"),
                ("B", "刀片工具：点哪切哪"),
                ("N", "吸附开 / 关"),
                ("Shift+Delete", "波纹删除（后面片段前移）"),
            ]))
        else:
            groups.insert(2, ("剪映键位", [
                ("Ctrl+B", "在红色分割线处分割"),
                ("（无字母工具键）", "切刀片请点时间轴工具栏的刀片按钮"),
            ]))
        dlg = QDialog(self)
        dlg.setWindowTitle("快捷键一览 · PigHoush Cut")
        dlg.setMinimumWidth(560)
        outer = QVBoxLayout(dlg)
        outer.setContentsMargins(22, 18, 22, 16)
        outer.setSpacing(12)
        tip = QLabel(f"当前方案：{self._scheme}（文件 → 快捷键方案 可切到 FCPX）\n"
                     + keyscheme.NOTES.get(self._scheme, "")
                     + "\n剪贴板类按键（Ctrl+C/X/V/A）需时间轴有焦点，避免抢素材搜索框。")
        tip.setWordWrap(True)
        outer.addWidget(tip)
        from . import palette as pal
        dlg.setStyleSheet(
            f"QDialog{{background:{pal.P['ruler_bg']};}}"
            f"QDialog QLabel{{color:{pal.P['text']};}}")
        tip.setStyleSheet(f"color:{pal.P['ruler_text']}; font-size:11px;")
        for title, rows in groups:
            head = QLabel(title)
            head.setStyleSheet(f"color:{pal.P['accent']}; font-weight:600; "
                               f"font-size:12px; padding-top:4px;")
            outer.addWidget(head)
            grid = QGridLayout()
            grid.setHorizontalSpacing(18)
            grid.setVerticalSpacing(5)
            for r, (key, desc) in enumerate(rows):
                k = QLabel(f"<span style='font-family:Consolas;'>{key}</span>")
                k.setStyleSheet(
                    f"border:1px solid {pal.P['card_line']}; border-radius:4px; "
                    f"padding:2px 7px; color:{pal.P['text']}; font-size:11px;")
                d = QLabel(desc)
                d.setStyleSheet(f"color:{pal.P['ruler_text']}; font-size:11px;")
                grid.addWidget(k, r, 0)
                grid.addWidget(d, r, 1)
            grid.setColumnStretch(1, 1)
            grid.setColumnMinimumWidth(0, 168)     # 键帽列同宽，描述列才对得齐
            outer.addLayout(grid)
        bb = QDialogButtonBox(QDialogButtonBox.Ok)
        bb.button(QDialogButtonBox.Ok).setText("知道了")
        bb.accepted.connect(dlg.accept)
        outer.addWidget(bb)
        dlg.exec()

    def _open_export_settings(self):
        """参数面板：确认后走与菜单快捷项同一条 start_export 链路。
        v0.7.39：导出中也能打开，确认后进队列（不再拦「先等这一趟」）。"""
        if self._comp_busy:
            self.tl_stat.setText("合成预览正在渲染，稍后再导出")
            return
        from .export_dialog import ExportDialog
        dlg = ExportDialog(self.project, self, out_dir=self.exporter.out_dir,
                           playhead=int(self.view.playhead))
        if dlg.exec() != ExportDialog.Accepted:
            return
        v = dlg.values()
        if v["out"] == "gif":
            return self.start_gif_export(v["gif_w"], v["gif_fps"], canvas=v["canvas"],
                                         name=v["name"], out_dir=v["out_dir"],
                                         range_mode=v["range_mode"])
        if v["out"] == "cover":
            return self.start_cover_export(v["frame"], canvas=v["canvas"],
                                           name=v["name"], out_dir=v["out_dir"])
        self.start_export(v["job"], crf=v["crf"], abitrate=v["abitrate"], gop=v["gop"],
                          canvas=v["canvas"], out_fps=v["fps"],
                          container=v["container"], audio_fmt=v["audio_fmt"],
                          vbitrate=v["vbitrate"], asr=v["asr"], ach=v["ach"],
                          audio_on=v["audio_on"], burn_sub=v["burn_sub"],
                          name=v["name"], out_dir=v["out_dir"],
                          range_mode=v["range_mode"], srt_out=v["srt_out"],
                          loudnorm=v.get("loudnorm", False))

    def _export_ready(self) -> bool:
        """导出的公共前置：不并发、不空轴"""
        if self._export_busy:
            self.tl_stat.setText("导出已在进行中")
            return False
        if self._comp_busy:
            self.tl_stat.setText("合成预览正在渲染，稍后再导出")
            return False
        if not self.project.all_clips():
            self.tl_stat.setText("时间轴是空的 · 先铺素材再导出")
            return False
        return True

    # ---------- v0.7.25 批量导出工程 ----------
    def _open_batch_export(self):
        from ..engine.batch_export import BatchExportWorker
        if self._batch_worker is not None and self._batch_worker.isRunning():
            self._on_status("批量导出还在跑 · 先取消当前队列")
            return
        paths, _ = QFileDialog.getOpenFileNames(
            self, "批量导出工程", str(ROOT / "projects"),
            "PigHoush Cut 工程 (*.otio);;所有文件 (*)")
        if not paths:
            return
        out_dir = QFileDialog.getExistingDirectory(
            self, "选择批量导出目录", str(ROOT / "exports"))
        if not out_dir:
            return
        self._batch_errors = []
        dlg = QProgressDialog(f"批量导出 0/{len(paths)}", "取消", 0, len(paths), self)
        dlg.setWindowTitle("批量导出工程")
        dlg.setWindowModality(Qt.WindowModal)
        dlg.setMinimumDuration(0)
        dlg.setAutoClose(False)
        dlg.setAutoReset(False)
        dlg.setValue(0)
        self._batch_dlg = dlg
        w = BatchExportWorker(paths, out_dir, ROOT, self)
        w.tick.connect(self._on_batch_tick)
        w.fileDone.connect(self._on_batch_file)
        w.done.connect(self._on_batch_done)
        dlg.canceled.connect(w.cancel)
        self._batch_worker = w
        w.start()
        dlg.show()

    def _on_batch_tick(self, done: int, total: int, name: str):
        d = self._batch_dlg
        if d is None:
            return
        d.setLabelText(f"批量导出 {done}/{total} · {name}")
        d.setValue(min(done, total))
        if hasattr(self, "tl_stat"):
            self.tl_stat.setText(f"批量导出 {done}/{total} · {name}")

    def _on_batch_file(self, src: str, out: str, ok: bool, msg: str):
        if ok:
            return
        self._batch_errors.append(f"{Path(src).name} · {msg}")

    def _on_batch_done(self, ok: int, fail: int, outs: list):
        d, self._batch_dlg = self._batch_dlg, None
        if d is not None:
            d.setValue(d.maximum())
            d.close()
            d.deleteLater()
        self._batch_worker = None
        if hasattr(self, "tl_stat"):
            self.tl_stat.setText(f"批量导出完成 · 成功 {ok} · 失败 {fail}")
        text = f"批量导出完成：成功 {ok} 个，失败 {fail} 个。"
        if outs:
            text += f"\n\n输出目录：{Path(outs[0]).parent}"
        if self._batch_errors:
            text += "\n\n失败明细：\n" + "\n".join(self._batch_errors[:6])
            if len(self._batch_errors) > 6:
                text += f"\n… 另有 {len(self._batch_errors) - 6} 个"
        QMessageBox.information(self, "批量导出", text)

    def start_gif_export(self, width: int = 480, gfps: int = 12, canvas=None,
                         name: str | None = None, out_dir=None,
                         range_mode: str = "auto"):
        """v0.7.6：动图 GIF —— 同一条合成链，尾接调色板，无音轨"""
        if not self._export_ready():
            return None
        self._export_job = "h264"
        self._export_label = f"GIF 动图 {int(width)}px/{int(gfps)}fps"
        self._export_busy = True
        if hasattr(self, "exp_btn"):
            self.exp_btn.setEnabled(False)
        self.tl_stat.setText(f"导出中 · {self._export_label} 0%")
        span = self.project.span() if self.project.has_marks() else None
        if range_mode == "all":
            span = None
        try:
            out = self.exporter.start_gif(self.project, width=width, gfps=gfps,
                                          span=span, canvas=canvas,
                                          out_dir=out_dir, name=name)
        except RuntimeError as e:
            self._reset_export_ui()
            self.tl_stat.setText(f"导出未开始 · {e}")
            return None
        self._export_out = out
        return out

    def start_cover_export(self, frame: int | None = None, canvas=None,
                           name: str | None = None, out_dir=None, ext: str = "png"):
        """v0.7.6：封面帧 —— 只渲播放头那一帧"""
        if not self._export_ready():
            return None
        f = int(self.view.playhead if frame is None else frame)
        self._export_job = "h264"
        self._export_label = f"封面帧 · 第 {f} 帧"
        self._export_busy = True
        if hasattr(self, "exp_btn"):
            self.exp_btn.setEnabled(False)
        self.tl_stat.setText(f"导出中 · {self._export_label} 0%")
        try:
            out = self.exporter.cover(self.project, f, canvas=canvas,
                                      out_dir=out_dir, name=name, ext=ext)
        except RuntimeError as e:
            self._reset_export_ui()
            self.tl_stat.setText(f"导出未开始 · {e}")
            return None
        self._export_out = out
        return out

    def start_export(self, job: str = "h264", crf: int | None = None,
                     abitrate: int | None = None, gop: int | None = None,
                     canvas=None, out_fps: int | None = None,
                     container: str = "mp4", audio_fmt: str | None = None,
                     vbitrate: float | None = None, asr: int = 48000, ach: int = 2,
                     audio_on: bool = True, burn_sub: bool = True,
                     name: str | None = None, out_dir=None,
                     range_mode: str = "auto", srt_out: bool = False,
                     loudnorm: bool = False, project=None):
        """把整条时间轴落成成片。菜单与参数面板共用这一个入口。
        canvas / out_fps / container / audio_fmt：成片规格；audio_fmt 给了就只导音轨。
        v0.6.3：vbitrate 自定义码率、asr/ach 音频规格、audio_on 静音、burn_sub 烧字幕、
        name/out_dir 覆盖作品名与输出目录。
        v0.6.4：range_mode = auto（有入出点才裁）/ all（忽略入出点）/ marks（强制区间）；
        srt_out 顺带落一份同名 .srt。
        v0.7.39：忙时不再直接拒绝，按参数 + 工程快照入队（project 给队列内部用）。"""
        if self._export_busy:
            self._enqueue_export(dict(
                job=job, crf=crf, abitrate=abitrate, gop=gop, canvas=canvas,
                out_fps=out_fps, container=container, audio_fmt=audio_fmt,
                vbitrate=vbitrate, asr=asr, ach=ach, audio_on=audio_on,
                burn_sub=burn_sub, name=name, out_dir=out_dir,
                range_mode=range_mode, srt_out=srt_out, loudnorm=loudnorm))
            return None
        if self._comp_busy:
            # 两条 ffmpeg 抢同一块 CPU 只会两边都慢，先让预览渲完
            self.tl_stat.setText("合成预览正在渲染，稍后再导出")
            return None
        job = job if job in PROFILES else "h264"
        proj = project if project is not None else self.project
        if not proj.all_clips():
            # 空时间轴导出只会得到一个几十 KB 的黑片，先拦住
            self.tl_stat.setText("时间轴是空的 · 先铺素材再导出")
            return None
        self._export_job = job
        self._export_label = PROFILES[job][0]
        self._export_busy = True
        self._export_pct = 0
        self._export_cancelled = False
        self._export_name = name or proj.name
        if hasattr(self, "exp_btn"):
            self.exp_btn.setEnabled(False)
        self.tl_stat.setText(self._export_lede(f"导出中 · {self._export_label} 0%"))
        span = proj.span() if proj.has_marks() else None
        if range_mode == "all":
            span = None
        try:
            out = self.exporter.start(proj, job, crf=crf,
                                      abitrate=abitrate, gop=gop, span=span,
                                      canvas=canvas, out_fps=out_fps,
                                      container=container, audio_fmt=audio_fmt,
                                      vbitrate=vbitrate, asr=asr, ach=ach,
                                      audio_on=audio_on, burn_sub=burn_sub,
                                      name=name, out_dir=out_dir,
                                      srt_out=srt_out, loudnorm=loudnorm)
        except RuntimeError as e:
            self._export_busy = False
            if hasattr(self, "exp_btn"):
                self.exp_btn.setEnabled(True)
            self.tl_stat.setText(f"导出未开始 · {e}")
            self._pump_export_queue()
            return None
        self._export_out = out
        self._export_name = Path(out).name
        self._refresh_task_ui()
        return out

    # ---------------- 导出队列（v0.7.39：边剪边排，前一条跑完自动接上） ----------------
    def _export_lede(self, text: str) -> str:
        n = len(getattr(self, "_export_queue", []) or [])
        return f"{text}（队列 {n}）" if n else text

    def _enqueue_export(self, args: dict):
        import copy as _copy
        q = getattr(self, "_export_queue", None)
        if q is None:
            q = self._export_queue = []
        if len(q) >= 8:
            self.tl_stat.setText("导出队列已满（8 条）· 等前几条跑完")
            return
        try:
            snap = _copy.deepcopy(self.project)
        except Exception:
            snap = None            # 快照失败就退回"按当前工程跑"
        # v0.7.41：入队时就把目标文件名算出来，任务面板能直接看到要出哪支片
        tpath = None
        try:
            tpath = self.exporter.target(
                snap or self.project, args.get("audio_fmt") or args.get("container") or "mp4",
                name=args.get("name"), out_dir=args.get("out_dir"))
        except Exception:          # noqa: BLE001
            tpath = None
        q.append({"args": args, "project": snap,
                  "name": (tpath.name if tpath else (args.get("name") or "导出")),
                  "path": (str(tpath) if tpath else "")})
        self.tl_stat.setText(f"已排队 · 第 {len(q)} 条（当前任务跑完自动开始）")
        self._refresh_task_ui()

    def _clear_export_queue(self):
        n = len(getattr(self, "_export_queue", []) or [])
        self._export_queue.clear()
        self.tl_stat.setText(f"已清空导出队列（{n} 条）" if n else "导出队列本来就是空的")
        self._refresh_task_ui()

    def _pump_export_queue(self):
        q = getattr(self, "_export_queue", None) or []
        if not q or self._export_busy or self._comp_busy:
            return
        item = q.pop(0)
        self._export_cur = item
        left = len(q)
        self.tl_stat.setText(f"队列开始 · 还剩 {left} 条" if left else "队列执行 · 最后一条")
        self._refresh_task_ui()
        self.start_export(project=item.get("project"), **item["args"])

    # ---------------- v0.7.41 导出任务面板（对齐剪映右上角「导出任务」） ----------------
    def _task_rows(self) -> list[dict]:
        """把「当前 + 排队 + 历史」压成一份快照；状态只在这里算，面板只负责画。"""
        rows = []
        if self._export_busy:
            cur = self._export_cur or {}
            nm = getattr(self, "_export_name", "") or cur.get("name") or "导出中"
            rows.append({"key": "cur", "name": nm,
                         "state": f"导出 {self._export_pct}%",
                         "pct": self._export_pct, "cancellable": True,
                         "path": str(getattr(self, "_export_out", "") or "")})
        for i, it in enumerate(self._export_queue or []):
            rows.append({"key": f"q{i}", "name": it.get("name") or "导出",
                         "state": "排队中", "pct": 0, "cancellable": True,
                         "path": it.get("path") or ""})
        for h in self._task_hist[-12:]:
            rows.append(dict(h))
        return rows

    def _refresh_task_ui(self) -> None:
        n = len(self._export_queue or []) + (1 if self._export_busy else 0)
        if hasattr(self, "queue_btn"):
            self.queue_btn.setText(f"任务 {n}")
            self.queue_btn.setProperty("busy",
                                       "true" if self._export_busy else "false")
            # 动态属性变了要重刷一遍样式，否则 [busy=true] 那档不会生效
            st = self.queue_btn.style()
            st.unpolish(self.queue_btn)
            st.polish(self.queue_btn)
        dlg = self._tasks_dlg
        if dlg is not None and dlg.isVisible():
            dlg.sync(self._task_rows(), out_dir=str(self.exporter.out_dir))

    def open_export_tasks(self) -> None:
        if self._tasks_dlg is None:
            dlg = ExportTasksDialog(self)
            dlg.sig_cancel.connect(self._cancel_export_task)
            dlg.sig_open.connect(lambda p: open_output_dir(p))
            dlg.setModal(False)
            self._tasks_dlg = dlg
        self._tasks_dlg.sync(self._task_rows(), out_dir=str(self.exporter.out_dir))
        self._tasks_dlg.show()
        self._tasks_dlg.raise_()
        self._tasks_dlg.activateWindow()

    def _cancel_export_task(self, key: str) -> None:
        key = str(key or "")
        if key == "cur":
            if not self._export_busy:
                return
            self._export_cancelled = True
            self.exporter.stop()
            self.tl_stat.setText("已取消当前导出 · 队列继续")
        elif key.startswith("q"):
            try:
                idx = int(key[1:])
            except ValueError:
                return
            q = self._export_queue or []
            if 0 <= idx < len(q):
                it = q.pop(idx)
                self.tl_stat.setText(f"移出队列 · {it.get('name') or '导出'}")
        self._refresh_task_ui()

    def _push_task_hist(self, name: str, state: str, path: str = "",
                        pct: int | None = None) -> None:
        self._task_hist.append({"key": f"d{len(self._task_hist)}", "name": name,
                                "state": state, "path": path, "pct": pct,
                                "cancellable": False})
        if len(self._task_hist) > 20:
            del self._task_hist[:len(self._task_hist) - 20]

    def _on_export_progress(self, pct: int):
        self._export_pct = max(0, min(100, int(pct or 0)))
        label = getattr(self, "_export_label", "") or PROFILES[self._export_job][0]
        self.tl_stat.setText(self._export_lede(f"导出中 · {label} {pct}%"))
        self._refresh_task_ui()

    def _reset_export_ui(self):
        self._export_busy = False
        if hasattr(self, "exp_btn"):
            self.exp_btn.setEnabled(True)

    def _on_export_done(self, path: str):
        self._reset_export_ui()
        p = Path(path)
        nbytes = p.stat().st_size if p.exists() else 0
        # 短片只有几十 KB，按 MB 一位小数会显示成 0.0 MB，看着像导出失败
        size = f"{nbytes / 1_048_576:.1f} MB" if nbytes >= 1_048_576 else f"{nbytes // 1024} KB"
        self.tl_stat.setText(f"已导出 {p.name}（{size}）")
        print(f"[export] {path} ({size})")
        self._push_task_hist(p.name, f"完成 · {size}", str(p), 100)
        self._export_cur = None
        self._export_pct = 100
        self._pump_export_queue()
        self._refresh_task_ui()

    def _on_export_fail(self, msg: str):
        cancelled = bool(getattr(self, "_export_cancelled", False))
        self._reset_export_ui()
        name = Path(str(getattr(self, "_export_out", "") or "")).name
        if cancelled:
            self.tl_stat.setText("已取消导出")
            self._push_task_hist(name or getattr(self, "_export_name", "导出"),
                                 "已取消", "", None)
        else:
            self.tl_stat.setText("导出失败")
            print("[export]", msg, file=sys.stderr)
            self._push_task_hist(name or getattr(self, "_export_name", "导出"),
                                 f"失败 · {(msg or '').strip()[:40]}", "", None)
        self._export_cancelled = False
        self._export_cur = None
        self._pump_export_queue()
        self._refresh_task_ui()

    # ---------- 预览播放器 ----------
    def _preview_clip_obj(self):
        sel = list(getattr(self.view, "selection", []) or []) if hasattr(self, "view") else []
        if len(sel) == 1:
            c = self.project.find_clip(sel[0])
            if c is not None and getattr(c, "src", ""):
                return c
        return None

    def _preview_clip(self, clip) -> bool:
        ok = self.stage.play_clip(clip)
        if ok:
            self._pmode = "clip"          # 选中单片做变换时，回到「参数实时落到 mpv」模式
            # v0.7.96：载入即停 —— 画面交给合成静帧，mpv 在后台不许自己跑，
            # 否则它的 positionChanged 会把播放头一路拖走，用户点时间轴也定位不上。
            try:
                self.stage.player.pause()
            except Exception:                                  # noqa: BLE001
                pass
            # mpv 载入的只是原素材，立刻盖一张合成静帧上去，
            # 这样选中片段看到的就是带调色 / 字幕 / 画中画的成片帧
            self._request_drag_still(force=True)
            self._on_status(f"预览片段 {clip.name}（参数可实时调）")
            self.total_tc.setText(f"/ {fmt_tc(int(self.stage.player.duration * self._fps_now()))}")
        return ok

    def _open_compound_editor(self, clip):
        """v0.7.28：双击复合父片段 → 进内层时间轴，保存后一条命令换回父片段。"""
        from ..engine.compound import inner_project
        inner = inner_project(clip, self.project.fps)
        if inner is None:
            self._on_status("这条复合片段没有内层清单（旧工程可能只留了烘好的 mp4）")
            return
        before = {
            "src": str(clip.src), "dur": int(clip.dur),
            "compound": copy.deepcopy(clip.compound) if clip.compound else None,
        }
        dlg = CompoundEditorDialog(inner, clip, self.project.fps,
                                   self.comp.root, self.comp.cache_dir, self)
        if dlg.exec() != QDialog.Accepted or not dlg.result_state:
            return
        after = dlg.result_state
        if after.get("src") == before["src"] and int(after.get("dur", 0)) == before["dur"]:
            self._on_status("复合片段没有变化")
            return
        self.view.undo_stack.push(SetCompoundInner(clip=clip, before=before, after=after))
        self._mark_dirty(True)
        self.view.selection = {clip.id}
        self._refresh_inspector()
        self._reload_timeline_after_edit()
        n = len((clip.compound or {}).get("clips") or [])
        self._on_status(
            f"复合片段已更新 · {n} 段 / {clip.dur / self._fps_now():.2f}s · Ctrl+Z 可回滚")

    def _on_clip_activated(self, clip, frame: int):
        """时间轴双击片段（剪映习惯）：复合片段进内层，其余定位并单片预览"""
        if getattr(clip, "compound", None):
            self._open_compound_editor(clip)
            return
        if not getattr(clip, "src", ""):
            self._on_status(f"{fmt_tc(frame)} · {clip.name}（这条没有素材，只定位播放头）")
            return
        if not self._preview_clip(clip):
            return
        self.view.goto(int(frame))

    def _toggle_play(self):
        # v0.7.96：播 = 播成片。单片段模式下的 mpv 播的是原素材，调色 / 字幕 / 画中画
        # 全都不在，听起来对、看着错，所以统一走合成；合成有分段缓存，第二遍就很快。
        p = getattr(getattr(self, "stage", None), "player", None)
        playing = bool(p is not None and p.ready and not p.paused)
        if playing and self._pmode in ("timeline", "clip"):
            self.stage.player.toggle_play()      # 暂停
            if self._pmode != "timeline":
                # 单片模式 mpv 那是原素材，暂停要贴一张合成静帧才对得上观感。
                # 时间轴模式播的就是合成代理片，mpv 停在当前帧本身就是成片画面，
                # v0.8.9：不再起 ffmpeg 重渲一帧 —— 那会让每次暂停都卡 0.4 s 并闪一个黑窗。
                self._request_drag_still(force=True)
            return
        self._clear_drag_still()                 # 起播：静帧会盖住 mpv
        if self._pmode == "timeline" and self.stage._loaded:
            # 代理片就是成片，已经就绪：直接播，不用再合成一遍
            self.stage.player.toggle_play()
            return
        if self._comp_busy:
            self._on_status("合成中，稍等…")
            return
        self._ensure_composite(self._play_timeline)

    # ---------- 播放条：倍速 / 音量 / 全屏 ----------
    def _stage_ready(self) -> bool:
        return bool(getattr(self.stage, "_loaded", False) and self.stage.player.ready)

    def _on_rate_changed(self, _idx: int):
        r = float(self.rate_cb.currentData() or 1.0)
        self.stage.player.set_rate(r)
        self._on_status(f"预览倍速 {r:.1f}x")

    def _on_vol_menu(self, act):
        data = act.data()
        if data is None:
            self._apply_mute(act.isChecked())
            return
        db = float(data)
        self.stage.player.set_volume_db(db)
        self.stage.player.set_mute(False)
        self._mute_act.setChecked(False)
        self._sync_vol_text()
        self._on_status(f"预览音量 {int(db):+d} dB" if db else "预览音量 0 dB")

    def _apply_mute(self, on: bool):
        self.stage.player.set_mute(bool(on))
        self._sync_vol_text()
        self._on_status("预览静音" if on else "取消静音")

    def _sync_vol_text(self):
        p = self.stage.player
        db = int(round(p.ui_db))
        txt = "静音" if p.ui_mute else ("0 dB" if not db else f"{db:+d} dB")
        self.vol_btn.setText(f"♪ {txt}")

    def _toggle_fullscreen(self):
        if self.isFullScreen():
            self.showNormal()
        else:
            self.showFullScreen()

    def _step(self, frames: int):
        self._sync_guard = True
        try:
            self.view.step(frames)
        finally:
            self._sync_guard = False
        p = self.stage.player
        if not p.ready:
            return
        if self._pmode == "timeline" and self.stage._loaded:
            self._player_seek(max(0.0, self.view.playhead / max(1, self._fps_now())))
        else:
            # 不用 p.step()：它内部重读 mpv time_pos，刚 seek 完可能读到旧的
            # 缓冲位置，导致步进只走几帧。用已对外的 position 做绝对 seek。
            p.seek(max(0.0, float(p.position) + frames / max(1, self._fps_now())))

    def _on_player_pos(self, pos: float):
        if not hasattr(self, "big_tc"):
            return
        f = int(round(pos * self._fps_now()))
        # v0.7.97：主动 seek 后 mpv 先回抛的旧位置丢掉，别把刚拖到的播放头拽回去
        exp = getattr(self, "_seek_expect", None)
        if exp is not None:
            if time.monotonic() > getattr(self, "_seek_hold", 0.0):
                self._seek_expect = None
            elif abs(f - exp) > 2:
                pl = getattr(getattr(self, "stage", None), "player", None)
                if getattr(self, "_seeking", False) or (pl is not None and pl.paused):
                    return
            else:
                self._seek_expect = None
        self.big_tc.setText(fmt_tc(f))
        self._sync_seek_bar(f)
        # 合成模式：mpv 推进 → 时间轴播放头跟着走
        if self._pmode == "timeline" and not self._sync_guard:
            if not self.stage.player.paused:
                self._sync_guard = True
                try:
                    self.view.goto(f)
                    self.view.follow_playhead()
                finally:
                    self._sync_guard = False
        elif self._pmode == "clip" and not self._sync_guard:
            # 单片预览也要带动时间轴红线：暂停时 seek、播放时推进都按当前片段的
            # src_in / 起点折算回工程帧。否则双击插入素材后按播放，画面在走、
            # 红线却钉在原地。
            if pos <= 0 and self.view.playhead > 2:
                # mpv 还没装载 / 刚换片时会先报一次 0，别把停在中段的红线拽回起点
                return
            if self.stage._loaded:
                self._sync_guard = True
                try:
                    self.view.goto(self._clock_frame(pos))
                    self.view.follow_playhead()
                finally:
                    self._sync_guard = False

    def _on_player_dur(self, dur: float):
        if self._pmode == "timeline":
            # v0.8.18：分段播放时 mpv 报的只是"已装载这几段"的长度，
            # 时间轴的时长以工程为准，别让它把总时长越播越短
            return
        if hasattr(self, "total_tc") and dur > 0:
            self.total_tc.setText(f"/ {fmt_tc(int(round(dur * self._fps_now())))}")

    def _on_player_state(self, paused: bool):
        if hasattr(self, "play_btn"):
            self.play_btn.setText("\uE768" if paused else "\uE769")
        if hasattr(self, "tl_stat") and not paused:
            self.tl_stat.setText("播放中")
        elif hasattr(self, "tl_stat") and paused and self._pmode == "timeline":
            self.tl_stat.setText(f"已暂停 · {fmt_tc(int(self.view.playhead))}")

    # ---------- 进度条：播放跟随 / 拖动跟手 / 松手续播 ----------
    def _bar_total(self) -> int:
        """进度条按帧计：时间轴模式用工程全长，单片模式优先用这条片子的全长；
        单片还没装载时退回工程全长，别让进度条变成一根拖不动的死杆"""
        if self._pmode == "timeline":
            return max(0, int(self.project.duration))
        p = getattr(self.stage, "player", None)
        if p is not None and p.ready and p.duration > 0:
            return int(round(p.duration * self._fps_now()))
        return max(0, int(self.project.duration))

    def _sync_seek_bar(self, frame: int):
        if not hasattr(self, "seek_bar") or self._seeking:
            return
        if self._comp_busy and not (getattr(self, "_comp_stream", False) and self._stream_played):
            return                      # 渲染中进度条显示的是渲染百分比
        total = self._bar_total()
        if total <= 0:
            return
        v = int(max(0, min(total, frame)) / total * 1000)
        self.seek_bar.blockSignals(True)
        self.seek_bar.setValue(v)
        self.seek_bar.blockSignals(False)

    def _on_seek_press(self):
        self._seeking = True
        p = getattr(self.stage, "player", None)
        self._seek_was_playing = bool(p and p.ready and not p.paused)
        if self._seek_was_playing:
            p.pause()                    # 拖动时先定住画面，松手再续播

    def _on_seek_move(self, v: int):
        total = self._bar_total()
        if total <= 0:
            return
        frame = int(v / 1000 * total)
        # 时间轴主控：播放头动 → _on_playhead 顺手把 mpv seek 过去
        self._sync_guard = False
        self.view.goto(frame)
        p = getattr(self.stage, "player", None)
        if self._pmode != "timeline" and p is not None and p.ready:
            p.seek(frame / max(1, self._fps_now()))     # 单片模式直接 seek 播放器

    def _on_seek_release(self):
        self._seeking = False
        self._flush_seek()              # v0.8.23：节流攒下的最后一帧立刻落地
        p = getattr(self.stage, "player", None)
        if self._seek_was_playing and p and p.ready:
            p.play()
        self._seek_was_playing = False

    def _on_scrub_start(self):
        """时间轴标尺/播放头上按下：和剪映一样，先暂停再拖"""
        p = getattr(self.stage, "player", None)
        self._scrub_was_playing = bool(p and p.ready and not p.paused)
        self._seeking = True
        if self._scrub_was_playing:
            p.pause()

    def _on_scrub_end(self):
        self._seeking = False
        self._flush_seek()              # v0.8.23：松手先落到最终帧，再决定续播
        p = getattr(self.stage, "player", None)
        if getattr(self, "_scrub_was_playing", False) and p and p.ready:
            p.play()
        self._scrub_was_playing = False
        self._schedule_prefetch()       # v0.8.20：停在哪块就先渲哪块

    def _space_to_widget(self, w) -> bool:
        """空格该归输入控件时把字符塞回去，返回 True＝这次不播放"""
        if isinstance(w, QLineEdit):
            w.insert(" ")
            return True
        if isinstance(w, QAbstractSpinBox):
            le = w.lineEdit()
            if le is not None:
                le.insert(" ")
            return True
        if isinstance(w, (QTextEdit, QPlainTextEdit)):
            return True               # 多行编辑器里空格也要留给文本
        return False

    # ---------- P2 #24：J / K / L 播放 ----------
    def keyPressEvent(self, e):
        """J/K/L 只在焦点不在输入框时接管；输入框会自己吃掉字母，不会走到这里。"""
        if e.key() == Qt.Key_J and not e.modifiers():
            self._jkl_backward()
            return
        if e.key() == Qt.Key_K and not e.modifiers():
            self._jkl_pause()
            return
        if e.key() == Qt.Key_L and not e.modifiers():
            self._jkl_forward()
            return
        super().keyPressEvent(e)

    def _typing_focus(self) -> bool:
        w = QApplication.focusWidget()
        return isinstance(w, (QLineEdit, QAbstractSpinBox, QTextEdit, QPlainTextEdit))

    def _clock_frame(self, pos: float | None = None) -> int:
        """J 倒放的起点：时间轴模式用播放头；单片段模式按 mpv 当前秒换算回时间轴帧。"""
        f = int(self.view.playhead)
        if self._pmode != "clip":
            return f
        p = getattr(getattr(self, "stage", None), "player", None)
        c = self._preview_clip_obj()
        if p is None or not p.ready or c is None:
            return f
        sec = float(p.position if pos is None else pos)
        return max(0, c.start + int(round((sec - c.src_in / float(self._fps_now())) * self._fps_now())))

    def _set_preview_rate(self, r: float):
        self._jkl_rate = float(r)
        p = getattr(getattr(self, "stage", None), "player", None)
        if p is not None and p.ready:
            p.set_rate(float(r))
        if hasattr(self, "rate_cb"):
            for i in range(self.rate_cb.count()):
                try:
                    if abs(float(self.rate_cb.itemData(i)) - float(r)) < 1e-6:
                        self.rate_cb.blockSignals(True)
                        self.rate_cb.setCurrentIndex(i)
                        self.rate_cb.blockSignals(False)
                        break
                except (TypeError, ValueError):
                    continue

    def _stop_reverse(self, reset_rate: bool = True):
        self._reverse_timer.stop()
        if reset_rate:
            self._set_preview_rate(1.0)

    def _reverse_tick(self):
        if not self._reverse_timer.isActive():
            return
        p = getattr(getattr(self, "stage", None), "player", None)
        if p is None or not p.ready:
            self._stop_reverse()
            return
        # 40ms 一跳：1x 退 1 帧，2x/4x/8x 按倍率退；
        step = max(1, int(round(self._jkl_rate * 0.04 * self._fps_now())))
        f = self.view.playhead - step
        if f <= 0:
            self.view._set_playhead(0)
            self._stop_reverse()
            self._on_status("倒放到头 · 00:00:00:00")
            return
        self.view._set_playhead(f)

    def _jkl_backward(self):
        if self._typing_focus():
            return
        p = getattr(getattr(self, "stage", None), "player", None)
        if self._reverse_timer.isActive():
            seq = {1.0: 2.0, 2.0: 4.0, 4.0: 8.0, 8.0: 1.0}
            self._set_preview_rate(seq.get(round(self._jkl_rate, 3), 1.0))
            self._on_status(f"倒放 {self._jkl_rate:.0f}×")
            return
        if p is None or not self._stage_ready():
            if self._pmode == "timeline" and not self._comp_busy:
                self._ensure_composite(self._start_reverse)
                self._on_status("倒放 · 先生成预览，随后自动回放")
            else:
                self._on_status("没有可倒放的预览 · 先双击片段或生成时间轴预览")
            return
        start = self._clock_frame()
        self._start_reverse(start)

    def _start_reverse(self, frame: int | None = None):
        p = getattr(getattr(self, "stage", None), "player", None)
        if p is None or not p.ready:
            return
        p.pause()
        if frame is not None:
            self.view._set_playhead(max(0, int(frame)))
        self._jkl_rate = 1.0
        self._set_preview_rate(1.0)
        self._reverse_timer.start()
        self._on_status(f"倒放 1× · 从 {fmt_tc(self.view.playhead)} 往回")

    def _jkl_pause(self):
        if self._typing_focus():
            return
        self._stop_reverse()
        p = getattr(getattr(self, "stage", None), "player", None)
        if p is not None and p.ready:
            p.pause()
        if hasattr(self, "tl_stat"):
            self.tl_stat.setText(f"已暂停 · {fmt_tc(int(self.view.playhead))}")
        self._on_status(f"暂停 · {fmt_tc(int(self.view.playhead))}")

    def _jkl_forward(self):
        if self._typing_focus():
            return
        if self._reverse_timer.isActive():
            self._stop_reverse()
        p = getattr(getattr(self, "stage", None), "player", None)
        if p is None or not self._stage_ready():
            if self._pmode == "timeline" and not self._comp_busy:
                self._ensure_composite(self._play_timeline)
                self._on_status("正放 · 先生成预览")
            else:
                self._on_status("没有可播放的预览 · 先双击片段")
            return
        if p.paused:
            self._set_preview_rate(1.0)
            p.play()
            self._on_status(f"正放 1× · 从 {fmt_tc(int(self.view.playhead))}")
            return
        seq = {1.0: 2.0, 2.0: 4.0, 4.0: 8.0, 8.0: 1.0}
        nxt = seq.get(round(float(p.ui_rate), 3), 2.0)
        self._set_preview_rate(nxt)
        self._on_status(f"正放 {nxt:.0f}×")

    def _space_toggle(self):
        """空格＝播放/暂停（剪映习惯，不要求时间轴先获得焦点）。
        唯一例外是光标在输入框里：那时候空格该是空格。"""
        if self._space_to_widget(QApplication.focusWidget()):
            return
        if self._reverse_timer.isActive():
            self._jkl_pause()
            return
        self._toggle_play()

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        self._apply_compact()

    def showEvent(self, ev):
        super().showEvent(ev)
        self._apply_compact()

    def _apply_compact(self):
        """v0.7.59：不再隐藏播控条上的控件，改为按宽度调进度条最小宽度。

        播控条整条装在 `bar_scroll`（横向滚动容器）里：窄窗口时进度条收到 260px，
        其余控件照旧铺开，超出中栏宽度就在底部浮出细滚动条（可拖 / 滚轮横滑），
        和剪映那条播控的处理一致 —— 宁可多拖一下，也不要控件凭空消失。
        """
        seek = getattr(self, "seek_bar", None)
        if seek is None:
            return
        try:
            seek.setMinimumWidth(260 if self.width() >= 1530 else 150)
        except RuntimeError:            # 已随窗口销毁
            pass

    def closeEvent(self, ev):
        # 有未保存改动先拦一下：直接退出会把改过的内容全丢掉
        if not self._confirm_discard():
            ev.ignore()
            return
        try:
            dlg = getattr(self, "_mc_grid", None)
            if dlg is not None:
                dlg.close()                 # 宫格抓帧线程先收
        except Exception:
            pass
        self._closing = True                # v0.7.96：关窗路上不再起新的静帧渲染
        self._save_split_sizes()            # v0.8.21：记住三栏宽度
        try:
            tw = getattr(self, "_thumb_worker", None)
            if tw is not None:
                tw.stop()                   # v0.8.10：别再抽新缩略图
        except Exception:
            pass
        try:
            w = getattr(self, "_still_worker", None)
            if w is not None and w.isRunning():
                # 静帧渲染借的是 comp，必须赶在 comp.stop() 之前收手：
                # 合成进程先被拆、worker 还在管道上，退出时直接 0xC0000409
                if hasattr(w, "cancel"):
                    w.cancel()              # 先杀掉它自己的 ffmpeg，线程才会自己退出
                if not w.wait(3000):
                    w.terminate()
                    w.wait(800)
            self._still_worker = None
        except Exception:
            pass
        try:
            if self._batch_worker is not None and self._batch_worker.isRunning():
                self._batch_worker.cancel()
                self._batch_worker.wait(2500)   # 先收批量 ffmpeg，再拆窗口
        except Exception:
            pass
        try:
            self.exporter.stop()
        except Exception:
            pass
        try:
            self.comp.stop()
        except Exception:
            pass
        try:
            self.view.stop_tasks(1500)      # 多机位音频分析线程
        except Exception:
            pass
        try:
            self.stage.close_player()
        except Exception:
            pass
        try:
            self.film._pool.waitForDone(1500)   # 别让抽帧线程拖住退出
        except Exception:
            pass
        try:
            self._scope_timer.stop()            # 示波器 700ms 单次定时，别在退出路上再起渲染
        except Exception:
            pass
        for w in (getattr(self, "_matte_job", None), getattr(self, "_track_job", None),
                  getattr(self, "_stab_job", None), getattr(self, "_reframe_job", None),
                  getattr(self, "_compound_worker", None), getattr(self, "_scope_worker", None),
                  getattr(self, "_proxy_worker", None),
                  getattr(self, "_beat_job", None)):
            try:
                if w is not None and w.isRunning():
                    if hasattr(w, "cancel"):
                        w.cancel()          # 抠像/跟踪在下一帧边界收手
                    if not w.wait(3000):
                        w.terminate()       # 关窗兜底：别让 QThread 带着运行中的线程被销毁
                        w.wait(800)
            except Exception:
                pass
        super().closeEvent(ev)

    def _on_status(self, msg: str):
        self.tl_stat.setText(msg)
        self._refresh_inspector()      # 拖拽/裁切/撤销后参数会变，跟着刷新

    def _on_body_face(self):
        """v0.7.89 美体「识别人脸」：源素材取 5 帧跑 YuNet，框最大的脸写进片段。

        识别结果只存归一化框 + 两只眼，引擎侧据此算形变映射图；
        参数存工程，换机器打开也不用重新识别。
        """
        sel = list(getattr(self.view, "selection", []) or [])
        clip = self.project.find_clip(sel[0]) if len(sel) == 1 else None
        if clip is None:
            self._on_status("先选中一条视频片段再识别人脸")
            return
        src = getattr(clip, "src", "")
        path = self.comp._resolve(clip.visual_src()) if src else None
        if path is None or not Path(path).exists():
            self._on_status("这条片段没有可读的源视频")
            return
        self._on_status(f"{clip.name} · 正在识别人脸…")
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            faces = _bw.detect_faces(path, ROOT, samples=5)
        except Exception as exc:                       # 模型 / 解码异常都只是识别失败
            faces = []
            self._on_status(f"识别人脸失败：{exc}")
        finally:
            QApplication.restoreOverrideCursor()
        if not faces:
            self._on_status("没识别到人脸（正面清晰的中近景最容易成功）")
            self.grade.bd_face_lab.setText("未识别人脸")
            return
        best = faces[0]
        old = str(getattr(clip, "body_face", "") or "")
        new = _bw.face_string(best)
        self.view.undo_stack.push(SetClipAttr(clip=clip, attr="body_face",
                                             before=old, after=new))
        self._mark_dirty(True)
        self._refresh_inspector()
        self._on_status(f"{clip.name} · 已识别人脸（{best['conf'] * 100:.0f}% 置信，"
                        f"脸宽 {best['fw'] * 100:.0f}%）")

    def _on_selection(self, n: int):
        self.tl_stat.setText(f"已选 {n} 段" if n else f"{self._fps_now()} fps · 帧对齐 · 吸附 8px")
        self._refresh_inspector()
        # 单选到带源文件的片段 → 预览换片（不动播放/暂停状态）
        c = self._preview_clip_obj()
        if c is not None and hasattr(self, "stage"):
            self._preview_clip(c)

    def _refresh_inspector(self):
        """把时间轴的选中状态同步到右栏（只读）"""
        if not hasattr(self, "inspector"):
            return
        sel = list(getattr(self.view, "selection", []) or []) if hasattr(self, "view") else []
        clip = self.project.find_clip(sel[0]) if len(sel) == 1 else None
        clips = [self.project.find_clip(i) for i in sel] if len(sel) > 1 else None
        if hasattr(self, "grade"):
            self._refresh_side()
        else:
            self.inspector.refresh(clip, len(sel), clips)
        # 撤销/重做/参数提交后，把模型现状重新压到预览（拖片时滑杆才真的有反应）
        if (clip is not None and getattr(clip, "src", "")
                and self._pmode == "clip" and hasattr(self, "stage")):
            self.stage.player.apply_look(clip)
        self._sync_drag_target()

    def _look_sig(self):
        """画布 + 背景有关的签名：撤销/重做后据此决定要不要重建预览。"""
        return (self.project.canvas(),
                str(getattr(self.project, "bg_fill", "black") or "black"),
                str(getattr(self.project, "bg_color", "") or ""),
                float(getattr(self.project, "bg_blur", 0.0) or 0.0))

    def _undo_depth(self) -> int:
        """v0.8.15：撤销栈深度读 config.json 的 `undo_depth`（默认 200，夹到 20–5000）。"""
        try:
            from .. import config as _cfg
            return _cfg.num("undo_depth", 200, 20, 5000)
        except Exception:                     # noqa: BLE001
            return 200

    def _stab_max_height(self):
        """v0.8.56 防抖吃代理：防抖工作高度取 min(画布高, config.stab_max_height)。

        画布就是最终成片尺寸 —— 按画布高做防抖，合成器再缩到画布时不损失
        可见细节，却省掉「4K 素材 + 1080p 工程」这类最常见的白跑。
        `stab_max_height` 写 config.json（0 = 不限制，按源片原尺寸）。
        取不到任何值时返回 None，退回原片全尺寸（与旧行为一致）。
        """
        try:
            from .. import config as _cfg
            cap = _cfg.num("stab_max_height", 1080, 0, 4320)
        except Exception:                     # noqa: BLE001
            cap = 1080
        try:
            canvas_h = int(self.project.canvas()[1] or 0)
        except Exception:                     # noqa: BLE001
            canvas_h = 0
        if cap <= 0:
            return None
        if canvas_h > 0:
            return max(240, min(cap, canvas_h))
        return max(240, cap)

    def _undo_edit(self):
        """撤销：时间轴重建之外，右栏也要回到模型现状（粘贴属性/分通道调色才回显）"""
        sig = self._look_sig()
        self.view.undo()
        self._refresh_inspector()
        if self._look_sig() != sig:      # v0.8.14：撤回了画布/背景，预览比例得跟着回
            self._after_canvas_change()
            w, h = self.project.canvas()
            self._on_status(f"已撤销到画布 {w}×{h} · 按空格重渲")

    def _redo_edit(self):
        sig = self._look_sig()
        self.view.redo()
        self._refresh_inspector()
        if self._look_sig() != sig:
            self._after_canvas_change()
            w, h = self.project.canvas()
            self._on_status(f"已重做到画布 {w}×{h} · 按空格重渲")

    def _paste_attrs_ui(self):
        """粘贴属性：压完命令后刷右栏，HSL / 调色卡要立刻显示新值"""
        self.view.paste_attrs()
        self._refresh_inspector()

    # ---------- v0.7.65 片段重命名 / 替换素材 ----------
    def _rename_clip_ui(self, clip=None):
        """F2 或右键「重命名片段」：改时间轴显示名（Clip.name），一条撤销。"""
        c = clip if clip is not None else (self.view._sel_clips() or [None])[0]
        if c is None:
            self._on_status("先选中一个片段再重命名")
            return
        text, ok = QInputDialog.getText(self, "重命名片段", "名称：", text=str(c.name))
        if not ok:
            return
        if self.view.rename_clip(c, text):
            self._refresh_inspector()

    def _on_vocals_requested(self, clip):
        """v0.7.80 右键「人声分离…」：参数框 + 后台推理，完成后落音频轨"""
        if clip is None or not getattr(clip, "src", ""):
            self._on_status("这段没有源文件，无法分离人声")
            return
        from .vocals_dialog import VocalsDialog
        p = getattr(self.stage, "player", None)
        if p is not None and p.ready and not p.paused:
            p.pause()                       # 推理时先把预览定住，别一边算一边播
        dlg = VocalsDialog(self, clip, self._fps_now())
        try:
            code = dlg.exec()
        finally:
            dlg.deleteLater()
        res = getattr(dlg, "result_state", None)
        if code != QDialog.Accepted or not res:
            self._on_status("人声分离已取消")
            return
        made = self.view.apply_stems(clip, res.get("mode", "both"), res)
        if not made:
            return
        self._reload_timeline_after_edit()
        self._fit_timeline_height()
        self._mark_dirty(True)
        self._on_playhead(int(self.view.playhead), self.project.duration)
        self._refresh_inspector()
        sec = res.get("sec") or 0
        self._on_status(
            f"人声分离完成 · {len(made)} 条音频轨"
            + ("（缓存）" if res.get("cached") else f" · {sec}s")
            + " · 原片段已静音，Ctrl+Z 可撤")

    def _on_replace_source(self, clip):
        """右键「替换素材」：选同类型文件后换 src，保留时长 / 变换 / 调色 / 关键帧。"""
        if clip is None:
            return
        kind_audio = getattr(clip, "track", "") in ("voice", "bgm")
        filt = ("音频 (*.mp3 *.wav *.m4a *.aac *.flac);;所有文件 (*)"
                if kind_audio else
                "视频/图片 (*.mp4 *.mov *.mkv *.avi *.webm *.png *.jpg *.jpeg *.webp);;所有文件 (*)")
        path, _ = QFileDialog.getOpenFileName(self, "替换素材", "", filt)
        if not path:
            return
        dur = 0
        try:
            item = probe.to_item(Path(path), 1, want_thumb=False)   # 只要时长，不必抽图
            dur = int(getattr(item, "dur", 0) or 0)
        except Exception:                         # noqa: BLE001
            dur = 0
        if self.view.replace_source(clip, path, dur=dur):
            self._refresh_inspector()
            self.view.update()
            self._reload_timeline_after_edit()

    def _reload_preview_soft(self):
        """换源后重渲预览（不改工程结构，走和参数改动同一条软刷新）。"""
        self._reload_timeline_after_edit()

    def _on_param_live(self, clip, attr: str, value: float):
        """检查器拖动中：单片段模式下几何 / 音量每一下都落到 mpv。
        调色等只活在合成链里的参数，靠「合成静帧」节流跟手（v0.7.96）——
        mpv 播的是原素材，apply_look 只认 scale/rot/x/y，调色永远不会体现在它上面。
        合成模式下不能 apply_look：参数已烘进代理片，再落一次会变成双份变换。"""
        if self._pmode == "clip" and hasattr(self, "stage") and self.stage._loaded:
            self.stage.player.apply_look(clip)
        # 只有真的在拖（按着鼠标）才渲静帧跟手：程序化 setValue（脚本 / 预设回填）
        # 每一下都渲会白跑几百毫秒的 ffmpeg，松手的 commit 会重渲一次，不缺这一帧。
        if QApplication.mouseButtons() != Qt.MouseButton.NoButton:
            self._request_drag_still()

    # ---------- 画布拖拽（U3 x/y，v0.7.5：#12 合成预览里也能拖）----------
    def _draggable(self, clip) -> bool:
        """这个片段现在能不能在预览画面里直接拖"""
        if clip is None:
            return False
        if not (getattr(clip, "src", "") or getattr(clip, "track", "") == "caption"
                or (getattr(clip, "text", None) and clip.name)):
            return False
        if self._pmode == "clip":
            return True
        if self._pmode == "timeline":       # 合成片里：播放头要压在片段上才拖得动
            f = float(getattr(self.view, "playhead", 0.0))
            return clip.start - 0.5 <= f <= clip.end + 0.5
        return False

    def _sync_drag_target(self):
        if not hasattr(self, "stage") or not hasattr(self, "view"):
            return
        clip = None
        sel = list(getattr(self.view, "selection", []) or [])
        if len(sel) == 1 and hasattr(self, "project"):
            c = self.project.find_clip(sel[0])
            if self._draggable(c):
                clip = c
        self.stage.set_drag_target(clip)

    def _kf_rel(self, clip) -> int | None:
        """有 x/y 关键帧时，拖拽要落在“播放头那一帧”；否则返回 None（改基础 x/y）"""
        props = clip.kf_props() if hasattr(clip, "kf_props") else []
        if "x" not in props and "y" not in props:
            return None
        rel = int(round(float(getattr(self.view, "playhead", 0.0)) - clip.start))
        return max(0, min(max(0, int(clip.dur) - 1), rel))

    # ---------- 拖动跟手（v0.7.8） ----------
    def _still_canvas(self, final: bool = False):
        """v0.7.98：拖动草稿 640 宽、松手终稿 1280 宽（按工程画布比例算）。

        实测同一帧 1920×1080 要 0.54 s、1280×720 要 0.38 s、640×360 要 0.28 s。
        预览控件本身也就 800 宽左右，草稿降到 640 几乎看不出差别，但帧率能翻一倍；
        松手后再补一张 1280 的，停下来看到的就是接近成片的清晰度。
        """
        try:
            cw, ch = self.project.canvas()
        except Exception:               # noqa: BLE001
            cw, ch = 1920, 1080
        cw, ch = max(2, int(cw)), max(2, int(ch))
        target = 1280 if final else 640
        long_side = max(cw, ch)
        if long_side <= target:
            return (cw, ch)
        k = target / float(long_side)                # 按长边缩，竖屏不会被放大
        w = max(2, int(round(cw * k / 2.0)) * 2)     # 偶数，libx264 要求
        h = max(2, int(round(ch * k / 2.0)) * 2)
        return (w, h)

    def _request_drag_still(self, force: bool = False, final: bool = False):
        """拖动中压低清静帧：同一时刻只跑一个，来新位置就覆盖待渲帧

        v0.7.96：单片段预览（clip）也走这条 —— 暂停态一律显示「合成静帧」，
        这样调色 / 字幕 / 画中画改完立刻能看见，和剪映一样看的是成片。
        """
        if self._pmode not in ("timeline", "clip"):
            return
        if getattr(self, "_closing", False):
            return                  # v0.7.96：关窗中，别再起渲染线程
        p = getattr(getattr(self, "stage", None), "player", None)
        if p is not None and p.ready and not p.paused:
            return                      # 正在播：静帧会盖住 mpv，等暂停再说
        # v0.8.20：这一帧没有任何滤镜/叠加/调色时，mpv 放的源片就是成片。
        # 再渲一张合成帧纯属白花 0.4～1.2 s，而且画面会「源片 → 咔一下跳成成片」。
        if self._still_is_plain():
            if getattr(self, "stage", None) is not None:
                self.stage.clear_still()       # 把上一次的合成帧撤掉，露出源片
            self._still_pending = None
            return
        if self._still_worker is not None and self._still_worker.isRunning():
            self._still_pending = int(self.view.playhead)
            self._still_final = self._still_final or bool(final)
            return
        self._still_pending = int(self.view.playhead)
        self._still_final = bool(final)
        self._start_drag_still()

    def _start_drag_still(self):
        if self._still_pending is None:
            return
        f = int(self._still_pending)
        self._still_pending = None
        final = bool(getattr(self, "_still_final", False))
        self._still_final = False
        self._still_seq += 1
        seq = self._still_seq
        import copy
        proj = copy.deepcopy(self.project)       # 后台线程别碰正在改的模型
        out = ROOT / "runtime" / "cache" / f"_drag_still_{seq}.png"
        w = _StillWorker(self.comp, proj, f, out, seq, self,
                         canvas=self._still_canvas(final=final))
        w.done.connect(self._on_drag_still_done)
        self._still_worker = w
        w.start()

    def _on_drag_still_done(self, seq: int, path: str):
        self._still_worker = None
        if seq != self._still_seq:
            return                              # 旧帧，丢掉
        if path and self._pmode in ("timeline", "clip") and hasattr(self, "stage"):
            self.stage.show_still(path)
        elif path and hasattr(self, "stage") and self.stage.stab_editing():
            self.stage.show_still(path)         # v0.7.94 区域框编辑在帧模式下也要底图
        if self._still_pending is not None:
            self._start_drag_still()

    def _clear_drag_still(self):
        self._still_pending = None
        self._still_seq += 1                    # 让在跑的旧帧作废
        if hasattr(self, "stage"):
            self.stage.clear_still()

    def _still_is_plain(self) -> bool:
        """当前帧能不能直接用 mpv 的画面顶替合成静帧（v0.8.20）。"""
        if getattr(self, "_closing", False) or getattr(self, "comp", None) is None:
            return False
        try:
            return bool(self.comp.frame_is_plain(self.project, int(self.view.playhead)))
        except Exception:               # noqa: BLE001
            return False

    def _schedule_prefetch(self, delay: int = 1400):
        """空闲 1.4 s 后把播放头那一块渲进缓存（v0.8.20）。

        目的只有一个：按空格起播不用等那块 ffmpeg（实测 0.83 s → 一次 loadfile）。
        有别的渲染 / 导出 / 静帧在跑，或正在播，就什么都不做。
        """
        t = getattr(self, "_prefetch_timer", None)
        if t is None:
            t = QTimer(self)
            t.setSingleShot(True)
            t.timeout.connect(self._do_prefetch)
            self._prefetch_timer = t
        t.start(int(delay))

    def _do_prefetch(self):
        if getattr(self, "_closing", False):
            return
        if self._pmode not in ("timeline", "clip"):
            return
        if getattr(self, "_comp_busy", False) or getattr(self, "_export_busy", False):
            return
        p = getattr(getattr(self, "stage", None), "player", None)
        if p is not None and p.ready and not p.paused:
            return
        if self._still_worker is not None and self._still_worker.isRunning():
            return
        try:
            self.comp.prefetch(self.project, int(self.view.playhead))
        except Exception:               # noqa: BLE001
            pass

    def _on_clip_moved(self, clip, x: int, y: int, commit: bool):
        """画布拖拽：拖动中改模型，松手压一条命令（有 x/y 关键帧则改关键帧）"""
        if clip is None:
            return
        if commit:
            kf_before = self._drag_kf.pop(clip.id, None)
            if kf_before:
                rel = self._kf_rel(clip)
                cmds = []
                for p in ("x", "y"):
                    b = [tuple(t) for t in (kf_before.get(p) or [])]
                    a = [tuple(t) for t in ((clip.kf or {}).get(p) or [])]
                    if a != b:
                        cmds.append(SetKeyframe(clip=clip, prop=p,
                                                before=b or None, after=a or None))
                if cmds:
                    self.view.undo_stack.push(
                        Group(label="位置关键帧", cmds=cmds), execute=False)
                    self._on_status(f"{clip.name} · 第 {rel} 帧位置 → {x},{y}（关键帧）")
                self._drag_before.pop(clip.id, None)
            else:
                before = self._drag_before.get(clip.id, (clip.x, clip.y))
                if (x, y) != before:
                    self.view.undo_stack.push(SetXY(clip=clip, before=before, after=(x, y)))
                    self._on_status(f"{clip.name} · 位置 {before[0]},{before[1]} → {x},{y}")
                self._drag_before.pop(clip.id, None)
            self._refresh_inspector()
            self._clear_drag_still()
            if self._pmode == "timeline":
                self._reload_timeline_after_edit()   # 松手才重渲，拖动中看低清静帧
        else:
            self._drag_before.setdefault(clip.id, (clip.x, clip.y))
            rel = self._kf_rel(clip)
            if rel is None:
                clip.x, clip.y = x, y
            else:
                if clip.id not in self._drag_kf:
                    self._drag_kf[clip.id] = {
                        p: [tuple(t) for t in ((clip.kf or {}).get(p) or [])]
                        for p in ("x", "y")}
                if "x" in clip.kf_props():
                    clip.set_kf("x", rel, x)
                if "y" in clip.kf_props():
                    clip.set_kf("y", rel, y)
            if hasattr(self, "inspector") and self.inspector._clip is clip:
                self.inspector.t_pos.set(f"{x} X", f"{y} Y")
            if self._pmode == "clip" and hasattr(self, "stage") and self.stage._loaded:
                self.stage.player.apply_look(clip)
                self._sync_drag_target()
            elif self._pmode == "timeline":
                self._request_drag_still()

    # ---------- 状态栏 ----------
    def _status(self) -> QWidget:
        bar = QWidget()
        bar.setObjectName("StatusBar")
        bar.setFixedHeight(26)
        lay = QHBoxLayout(bar)
        lay.setContentsMargins(14, 0, 14, 0)
        lay.setSpacing(16)
        lay.addWidget(label("● 时间轴可拖拽 · Ctrl+Z 撤销", "StatusOk"))
        lay.addWidget(label("U2 时间轴 · PySide6 6.12", "StatusText"))
        lay.addStretch(1)
        # v0.9：帧率/吸附状态 + 播放时间码从时间线工具条挪到这里，右侧顺序：时码 → 状态 → 工程规格
        if getattr(self, "tl_timecode", None) is not None:
            lay.addWidget(self.tl_timecode)
        if getattr(self, "tl_stat", None) is not None:
            lay.addWidget(self.tl_stat)
        self.fmt_label = label("工程：1920×1080 · 25fps · 立体声 48kHz", "StatusText")
        lay.addWidget(self.fmt_label)
        return bar


def _apply_palette(app: QApplication):
    """按当前主题钉住 QPalette：qss 漏网的控件 / 弹窗 / 菜单底色也不跑偏。"""
    qpal = app.palette()
    m = P["palette"]
    for role, color in (
        (QPalette.Window, m["window"]), (QPalette.WindowText, m["window_text"]),
        (QPalette.Base, m["base"]), (QPalette.AlternateBase, m["alternate"]),
        (QPalette.Text, m["text"]), (QPalette.Button, m["button"]),
        (QPalette.ButtonText, m["button_text"]), (QPalette.BrightText, m["bright"]),
        (QPalette.ToolTipBase, m["tip_base"]), (QPalette.ToolTipText, m["tip_text"]),
        (QPalette.PlaceholderText, m["placeholder"]), (QPalette.Highlight, m["highlight"]),
        (QPalette.HighlightedText, m["highlighted_text"]), (QPalette.Link, P["accent"]),
        (QPalette.Mid, m["mid"]), (QPalette.Dark, m["dark"]),
    ):
        qpal.setColor(role, QColor(color))
    app.setPalette(qpal)


def setup_app(app: QApplication):
    """钉住当前主题的调色板 + Fusion：qss 漏网的控件 / 弹窗 / 菜单也不会出现黑字。
    截图与冒烟脚本必须复用它，否则 Fusion 浅色底会漏出来（滑块槽会变浅灰）。
    另外给 assets 注册一个 QDir 搜索路径：qss 里的图片（勾选框对勾）用
    url(pigcut:check.png) 引用，不依赖启动时的工作目录。"""
    _apply_palette(app)
    app.setStyle("Fusion")     # Fusion 尊重 palette，避免 Windows 原生样式的浅色底
    # v0.8.46：弹窗 / 消息框是独立顶层窗口，不吃 MainWindow 上的 QSS，
    # 于是导出、AI 接口这些对话框一直是系统原生的方角按钮。挂到 QApplication 上
    # 之后所有顶层窗口共用同一套样式（主窗那份保留，切主题时两处一起换）。
    try:
        app.setStyleSheet(pal.QSS.read_text(encoding="utf-8"))
    except Exception:          # noqa: BLE001 —— 样式读不到不能挡住启动
        pass
    from PySide6.QtCore import QDir
    QDir.addSearchPath("pigcut", str(ROOT / "assets"))
    # v0.8.25：对话框里的数字框统一接上「拖拽改值 / 敲算式 / 没焦点不吃滚轮」。
    # 装在 QApplication 上，之后新建的任何 QSpinBox 都自动生效，不用逐个改调用点。
    from . import num_field
    num_field.install(app)


def run():
    app = QApplication(sys.argv)
    # v0.7.111：免安装包分发出去以后，FFmpeg / libmpv 缺了就是“打开全黑、导不出片”。
    # 缺这两样时先弹一次人话提示（PIGCUT_NO_SELFCHECK=1 可跳过，脚本里默认跳过）
    if os.environ.get("PIGCUT_NO_SELFCHECK", "") != "1":
        try:
            from ..selfcheck import critical_missing
            missing = critical_missing()
        except Exception:          # noqa: BLE001 —— 自检本身坏了不能挡住启动
            missing = []
        if missing:
            msg = "\n".join(f"· {m.label}：{m.hint}" for m in missing)
            QMessageBox.warning(
                None, "缺少运行依赖",
                "这台机器上少了下面几样，程序能开但预览/导出会失效：\n\n" + msg
                + "\n\n放好后重启即可，不需要重装。",
            )
    # 主题：环境变量优先（截图/冒烟），否则用上次在界面里选的
    key = (os.environ.get("PIGCUT_THEME") or "").strip().lower()
    if key not in pal.THEMES:
        qs = QSettings("PigHoush", "PigHoushCut")
        key = str(qs.value("ui/theme") or "")
    pal.set_theme(key)
    setup_app(app)
    if pal.APP_ICON.exists():
        app.setWindowIcon(QIcon(str(pal.APP_ICON)))
    win = MainWindow()
    shot = None
    if "--shot" in sys.argv:
        shot = sys.argv[sys.argv.index("--shot") + 1]
    # 截图用：先打开一个工程再抓图（不影响正常启动）
    shot_proj = None
    if "--shot-project" in sys.argv:
        shot_proj = sys.argv[sys.argv.index("--shot-project") + 1]
    # 截图用：把一张静帧贴到预览区（mpv 子窗抓不到像素，截图只能贴帧）
    shot_frame = None
    if "--shot-frame" in sys.argv:
        shot_frame = sys.argv[sys.argv.index("--shot-frame") + 1]
    # 截图用：选中一段（让右栏检查器有内容）
    shot_sel = None
    if "--shot-select" in sys.argv:
        shot_sel = int(sys.argv[sys.argv.index("--shot-select") + 1])
    # 截图用：切右栏页（grade / audio / ai）或抓单独对话框（export）
    shot_ui = ""
    if "--shot-ui" in sys.argv:
        shot_ui = sys.argv[sys.argv.index("--shot-ui") + 1]
    if shot:
        # 只在渲染截图时：让窗口完成布局但不真正显示，避免打扰桌面
        win.setAttribute(Qt.WA_DontShowOnScreen, True)
    win.show()
    app.processEvents()
    if shot and shot_proj:
        win.open_project(shot_proj)
        app.processEvents()
    if shot and shot_sel is not None:
        try:
            win.view.selection = [shot_sel]
            win._on_selection(1)
        except Exception:
            pass
        app.processEvents()
    if shot and shot_frame:
        win.stage.show_still(shot_frame)
        app.processEvents()
    if shot and shot_ui in ("grade", "audio", "ai"):
        idx = {"grade": 1, "audio": 2, "ai": 3}[shot_ui]
        try:
            win._switch_right(idx)      # v0.8.32：勾选也由它一起做（页签编号变了）
        except Exception:
            pass
        app.processEvents()
    if shot:
        from PySide6.QtCore import QTimer

        def grab():
            if shot_ui == "export":
                from .export_dialog import ExportDialog
                dlg = ExportDialog(win.project, win, out_dir="exports",
                                   playhead=int(win.view.playhead))
                dlg.setAttribute(Qt.WA_DontShowOnScreen, True)
                dlg.show()
                app.processEvents()
                dlg.grab().save(shot)
                # 对话框用完后正常退 Qt 会崩在退出清理（0xC0000409），截图模式直接硬退
                import os
                os._exit(0)
            win.grab().save(shot)
            app.quit()

        QTimer.singleShot(900, grab)
    return app.exec()


if __name__ == "__main__":
    sys.exit(run())

