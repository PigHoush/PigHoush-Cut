"""v0.7.28 复合片段内层编辑器。

双击父片段进入：内层时间轴支持拖 / 裁 / 切 / 撤销 / 复制粘贴，右侧预览按
播放头渲当前帧。保存时用 export 档整段重建 baked mp4，再把新清单和时长交回
主窗压一条 `SetCompoundInner` 命令。

第一版明确边界：父片段外部的特效、位置、缩放、关键帧、蒙版都留在父片段上，
不会被内层覆盖；内层改长改短后父片段时长跟着变，但**不自动 ripple 同轨后续
片段**，避免悄悄打乱其他轨的同步。
"""
from __future__ import annotations

import time
import uuid
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QDialog, QFrame, QHBoxLayout, QLabel, QMessageBox, QPushButton, QSlider,
    QVBoxLayout, QWidget,
)

from .palette import P
from ..engine.compound import RenderWorker, capture_inner
from ..engine.compositor import CANVAS_H, CANVAS_W, Compositor
from .preview import PreviewStage
from .timeline import TimelineView
from . import dlg_memo  # v0.8.24 弹窗记忆


def label(text: str, name: str = "") -> QLabel:
    lb = QLabel(text)
    if name:
        lb.setObjectName(name)
    return lb


def vline() -> QFrame:
    f = QFrame()
    f.setFixedWidth(1)
    f.setStyleSheet(f"background:{P['card_line']};border:none;")
    return f


class CompoundEditorDialog(QDialog):
    """一个父片段的独立内层编辑器；Accepted 后 result_state 可交给命令栈。"""

    def __init__(self, project, clip, fps: int, root: Path, cache_dir: Path, parent=None):
        super().__init__(parent)
        self.project = project
        self.clip = clip
        self.fps = max(1, int(fps or 25))
        self.root = Path(root)
        self.cache_dir = Path(cache_dir)
        self.out_dir = self.cache_dir / "compound"
        self.out_dir.mkdir(parents=True, exist_ok=True)
        self.comp = Compositor(self.root, self.cache_dir)
        self.result_state: dict | None = None
        self._workers: list[RenderWorker] = []
        self._still_busy = False
        self._pending_frame: int | None = None
        self._dirty = False
        self._saving = False

        self.setObjectName("CompoundEditor")
        self.setWindowTitle("复合片段 · 内层编辑")
        self.resize(1280, 860)
        self.setMinimumSize(960, 680)
        bg = (P.get("palette") or {}).get("window", "#121419")
        base = parent.styleSheet() if parent is not None else ""
        self.setStyleSheet(base + f"\nQDialog#CompoundEditor {{ background:{bg}; }}\n")

        root_lay = QVBoxLayout(self)
        root_lay.setContentsMargins(18, 14, 18, 14)
        root_lay.setSpacing(10)

        head = QHBoxLayout()
        head.setSpacing(8)
        title = label(f"内层编辑 · {clip.name or '复合片段'}", "ExportDlgTitle")
        head.addWidget(title)
        meta = label(
            f"{len((clip.compound or {}).get('clips') or [])} 段 · "
            f"{max(1, clip.dur) / self.fps:.2f}s · {self.fps} fps",
            "TlNote",
        )
        head.addWidget(meta)
        head.addStretch(1)
        hint = label("双击片段定位 · 拖边缘裁切 · K 刀片 · Ctrl+Z 撤销", "TlNote")
        head.addWidget(hint)
        root_lay.addLayout(head)

        self.stage = PreviewStage()
        self.stage.setMinimumHeight(300)
        root_lay.addWidget(self.stage, 1)

        bar = QWidget()
        bar.setObjectName("TlBar")
        bar.setFixedHeight(40)
        bl = QHBoxLayout(bar)
        bl.setContentsMargins(10, 0, 10, 0)
        bl.setSpacing(6)
        self.undo_b = QPushButton("撤销")
        self.undo_b.setObjectName("GhostBtn")
        self.redo_b = QPushButton("重做")
        self.redo_b.setObjectName("GhostBtn")
        self.del_b = QPushButton("删除选中")
        self.del_b.setObjectName("GhostBtn")
        for b in (self.undo_b, self.redo_b, self.del_b):
            b.setFixedHeight(26)
            bl.addWidget(b)
        self.undo_b.clicked.connect(lambda: self.view.undo())
        self.redo_b.clicked.connect(lambda: self.view.redo())
        self.del_b.clicked.connect(lambda: self.view.delete_selected())
        bl.addWidget(vline())
        bl.addWidget(label("缩放", "TlNote"))
        self.zoom = QSlider(Qt.Horizontal)
        self.zoom.setRange(10, 400)
        self.zoom.setValue(48)
        self.zoom.setFixedWidth(120)
        bl.addWidget(self.zoom)
        bl.addStretch(1)
        self.stat = label("内层时间轴", "TlNote")
        bl.addWidget(self.stat)
        self.tc = label("00:00:00:00", "TlNote")
        bl.addWidget(self.tc)
        root_lay.addWidget(bar)

        self.view = TimelineView(project)
        self.view.setMinimumHeight(230)
        root_lay.addWidget(self.view, 0)
        self.view.setFocusPolicy(Qt.StrongFocus)
        self._still_timer = QTimer(self)
        self._still_timer.setSingleShot(True)
        self._still_timer.timeout.connect(self._render_still_at)
        self.zoom.valueChanged.connect(self.view.set_zoom)
        self.view.playheadChanged.connect(self._on_playhead)
        self.view.undoChanged.connect(self._on_undo)
        self.view.statusChanged.connect(self._on_status)
        self.view.selectionChanged.connect(self._on_selection)
        self._ready = True
        self._on_undo(self.view.undo_stack.can_undo, self.view.undo_stack.can_redo)
        self._dirty = False

        foot = QHBoxLayout()
        foot.setSpacing(8)
        self.foot_stat = label("改完点「保存并重建」；父片段外观参数保持不动", "TlNote")
        foot.addWidget(self.foot_stat, 1)
        self.preview_b = QPushButton("预览当前帧")
        self.preview_b.setObjectName("GhostBtn")
        self.preview_b.setToolTip("按播放头重新渲一帧；拖动/裁切后自动刷新")
        self.preview_b.clicked.connect(lambda: self._schedule_still(force=True))
        foot.addWidget(self.preview_b)
        self.cancel_b = QPushButton("取消")
        self.cancel_b.setObjectName("GhostBtn")
        self.cancel_b.clicked.connect(self.reject)
        foot.addWidget(self.cancel_b)
        self.save_b = QPushButton("保存并重建")
        self.save_b.setObjectName("GhostBtn")
        self.save_b.setDefault(True)
        self.save_b.clicked.connect(self._save)
        foot.addWidget(self.save_b)
        root_lay.addLayout(foot)

        self._render_still_at(0)
        dlg_memo.remember(self, "compound")   # v0.8.24 位置/尺寸记忆

    # ---------- 预览 ----------
    def _on_playhead(self, frame: int, total: int):
        self.tc.setText(f"{self._tc(frame)} / {self._tc(total)}")
        self._schedule_still()

    def _tc(self, frame: int) -> str:
        f = max(0, int(frame))
        s, fr = divmod(f, self.fps)
        m, s = divmod(s, 60)
        h, m = divmod(m, 60)
        return f"{h:02d}:{m:02d}:{s:02d}:{fr:02d}"

    def _schedule_still(self, force: bool = False):
        self._still_timer.start(180)

    def _render_still_at(self, frame: int | None = None):
        frame = self.view.playhead if frame is None else int(frame)
        if self._still_busy:
            self._pending_frame = frame
            return
        dur = self._duration()
        if dur <= 0:
            return
        frame = max(0, min(frame, dur - 1))
        out = self.out_dir / f"_still_{self.clip.id}_{frame}.png"
        try:
            args = self.comp.build_cmd(
                self.project, out, profile="preview", window=(frame, frame + 1),
                canvas=(960, 540), still=True, audio_on=False, proxy=True)
        except Exception as e:                       # noqa: BLE001
            self._on_status(f"预览失败：{e}")
            return
        self._still_busy = True
        self.foot_stat.setText(f"预览渲染中 · 帧 {frame}")
        w = RenderWorker(args, str(out), self)
        self._workers.append(w)
        w.done.connect(lambda p, f=frame: self._still_done(p, f))
        w.fail.connect(self._still_fail)
        w.finished.connect(lambda w=w: self._worker_done(w))
        w.start()

    def _still_done(self, path: str, frame: int):
        self._still_busy = False
        if self.stage.show_still(path):
            self.foot_stat.setText(f"当前帧 {self._tc(frame)} · 预览已更新")
        if self._pending_frame is not None:
            f, self._pending_frame = self._pending_frame, None
            QTimer.singleShot(0, lambda: self._render_still_at(f))

    def _still_fail(self, msg: str):
        self._still_busy = False
        self.foot_stat.setText(f"预览失败：{msg[:120]}")

    def _worker_done(self, w: RenderWorker):
        if w in self._workers:
            self._workers.remove(w)

    # ---------- 状态 ----------
    def _duration(self) -> int:
        ends = [int(c.end) for tr in self.project.tracks for c in tr.clips]
        return max(ends) if ends else 0

    def _on_undo(self, can_undo: bool, can_redo: bool):
        self.undo_b.setEnabled(bool(can_undo))
        self.redo_b.setEnabled(bool(can_redo))
        if not self._saving:
            self._dirty = True
            self._schedule_still()

    def _on_status(self, text: str):
        self.stat.setText(text or "内层时间轴")

    def _on_selection(self, n: int):
        self.del_b.setEnabled(n > 0)

    # ---------- 保存 ----------
    def _save(self):
        if self._saving:
            return
        dur = self._duration()
        if dur <= 0:
            QMessageBox.warning(self, "复合片段", "内层没有片段，不能保存为空。")
            return
        if dur != int(self.clip.dur):
            self.foot_stat.setText(
                f"时长 {self.clip.dur / self.fps:.2f}s → {dur / self.fps:.2f}s，"
                "父片段会跟随；同轨后续片段不会自动顺移")
        name = f"inner_{self.clip.id}_{int(time.time())}_{uuid.uuid4().hex[:6]}.mp4"
        out = self.out_dir / name
        try:
            args = self.comp.build_cmd(
                self.project, out, profile="export", canvas=(CANVAS_W, CANVAS_H),
                proxy=False, audio_on=True, burn_sub=True)
        except Exception as e:                       # noqa: BLE001
            QMessageBox.critical(self, "复合片段", f"构建渲染命令失败：{e}")
            return
        self._saving = True
        self.save_b.setEnabled(False)
        self.cancel_b.setEnabled(False)
        self.foot_stat.setText("正在重建复合片段 · export 档 1920×1080 …")
        w = RenderWorker(args, str(out), self)
        self._workers.append(w)
        w.done.connect(lambda p, d=dur: self._save_done(p, d))
        w.fail.connect(self._save_fail)
        w.finished.connect(lambda w=w: self._worker_done(w))
        w.start()

    def _save_done(self, path: str, dur: int):
        data = capture_inner(self.project)
        data["range"] = [int(self.clip.start), int(self.clip.start) + int(dur)]
        self.result_state = {
            "src": str(path), "dur": int(dur), "compound": data,
        }
        self._saving = False
        self._dirty = False
        self.accept()

    def _save_fail(self, msg: str):
        self._saving = False
        self.save_b.setEnabled(True)
        self.cancel_b.setEnabled(True)
        self.foot_stat.setText(f"重建失败：{msg[:160]}")

    def _stop_workers(self):
        """关闭时别让 QThread 带着 ffmpeg 子进程一起被销毁。"""
        for w in list(self._workers):
            if w.isRunning():
                if not w.wait(2500):
                    w.terminate()
                    w.wait(500)
        self._workers.clear()

    def reject(self):
        """Esc / 取消也走未保存确认，不能绕过 closeEvent。"""
        if self._saving:
            return
        if self._dirty:
            r = QMessageBox.question(
                self, "放弃内层改动？", "内层时间轴还有未保存的改动，关闭会丢弃。",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if r != QMessageBox.Yes:
                return
            self._dirty = False
        self._stop_workers()
        super().reject()

    def closeEvent(self, ev):                            # noqa: N802
        if self._saving:
            ev.ignore()
            return
        if self._dirty:
            r = QMessageBox.question(
                self, "放弃内层改动？", "内层时间轴还有未保存的改动，关闭会丢弃。",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if r != QMessageBox.Yes:
                ev.ignore()
                return
        self._stop_workers()
        ev.accept()
