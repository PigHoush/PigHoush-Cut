"""v0.7.80 人声分离对话框（ONNX / MDX-Net）

三档：仅人声 / 仅伴奏 / 人声+伴奏（剪映里对应的就是「人声分离」出来的两条轨）。
推理在后台线程跑，进度回主线程；点取消会把 worker 的取消标记置上，
下一次块循环就退出，不留半成品（临时 wav 写在 .part 里）。
"""
from __future__ import annotations

import threading
from pathlib import Path

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (QApplication, QDialog, QHBoxLayout, QLabel,
                               QProgressBar, QPushButton, QRadioButton, QVBoxLayout)

from .palette import P
from ..engine import vocals as V
from . import dlg_memo  # v0.8.24 弹窗记忆


class VocalsWorker(QThread):
    """后台跑分离（模型加载 + 抽音轨 + 分块推理）"""

    tick = Signal(int, str)
    done = Signal(object)
    fail = Signal(str)

    def __init__(self, src: str, src_in: float, dur: float, parent=None):
        super().__init__(parent)
        self._args = (src, src_in, dur)
        self._stop = threading.Event()

    def cancel(self):
        self._stop.set()

    def run(self):
        src, src_in, dur = self._args
        try:
            res = V.separate(src, src_in, dur,
                             report=lambda p, t: self.tick.emit(int(p), str(t)),
                             cancel=self._stop)
        except V.Cancelled:
            self.fail.emit("__cancel__")
            return
        except Exception as e:      # noqa: BLE001 —— 后台异常必须回主线程
            self.fail.emit(str(e))
            return
        self.done.emit(res)


class VocalsDialog(QDialog):
    """三档选择 + 进度。result_state = {"mode","vocals","inst","sec","cached"}"""

    def __init__(self, parent, clip, fps: int = 25):
        super().__init__(parent)
        self.clip = clip
        self.fps = max(1, int(fps))
        self.result_state: dict | None = None
        self._worker: VocalsWorker | None = None
        self._running = False

        self.setWindowTitle("人声分离")
        self.setMinimumWidth(400)
        self.setStyleSheet(
            f"QDialog{{background:{P['ruler_bg']};}}"
            f"QDialog QLabel{{color:{P['text']};font-family:'Microsoft YaHei UI';font-size:12px;}}"
            f"QDialog QLabel#dim{{color:{P['ruler_text']};}}"
            f"QDialog QRadioButton{{color:{P['text']};font-size:12px;spacing:7px;}}"
            f"QDialog QRadioButton::indicator{{width:13px;height:13px;border:1px solid #4A515E;"
            f"border-radius:7px;background:#1A1D23;}}"
            f"QDialog QRadioButton::indicator:checked{{border:4px solid {P['accent']};"
            f"background:#1A1D23;}}"
            f"QDialog QProgressBar{{background:#1A1D23;border:1px solid #262A32;border-radius:3px;"
            f"height:8px;text-align:center;color:{P['ruler_text']};font-size:10px;}}"
            f"QDialog QProgressBar::chunk{{background:{P['accent']};border-radius:3px;}}")

        box = QVBoxLayout(self)
        box.setContentsMargins(16, 14, 16, 12)
        box.setSpacing(11)

        name = Path(str(clip.src or "")).name or clip.name
        sec = clip.dur / self.fps
        head = QLabel(f"<b>{clip.name}</b>　<span style='color:{P['ruler_text']}'>"
                      f"{name} · {sec:.2f}s</span>")
        head.setTextFormat(Qt.RichText)
        head.setWordWrap(True)
        box.addWidget(head)

        box.addWidget(QLabel("产出"))
        self.rb_both = QRadioButton("人声 + 伴奏（两条音频轨，可分别调音量）")
        self.rb_voc = QRadioButton("只保留人声（原声位换成清唱）")
        self.rb_inst = QRadioButton("只保留伴奏（原声位换成纯伴奏）")
        self.rb_both.setChecked(True)
        for rb in (self.rb_both, self.rb_voc, self.rb_inst):
            box.addWidget(rb)

        self.hint = QLabel(
            f"首次使用会下载 {V.MODEL_MB:.0f} MB 模型（hf-mirror），之后离线可用。\n"
            f"CPU 推理约 {sec * 0.7:.0f} 秒；同一段第二次点直接命中缓存。")
        self.hint.setObjectName("dim")
        self.hint.setWordWrap(True)
        box.addWidget(self.hint)

        self.bar = QProgressBar()
        self.bar.setRange(0, 100)
        self.bar.setValue(0)
        self.bar.setVisible(False)
        box.addWidget(self.bar)
        self.stage = QLabel("")
        self.stage.setObjectName("dim")
        self.stage.setVisible(False)
        box.addWidget(self.stage)

        row = QHBoxLayout()
        row.addStretch(1)
        self.btn_cancel = QPushButton("取消")
        self.btn_cancel.clicked.connect(self._on_cancel)
        self.btn_go = QPushButton("开始分离")
        self.btn_go.setDefault(True)
        self.btn_go.clicked.connect(self._start)
        row.addWidget(self.btn_cancel)
        row.addWidget(self.btn_go)
        box.addLayout(row)

        key = V.key_of(clip.src, getattr(clip, "src_in", 0.0), sec)
        if V.has_cache(key):
            self.stage.setText("已有缓存，点「开始分离」直接出结果")
            self.stage.setVisible(True)
        dlg_memo.remember(self, "vocals")   # v0.8.24 位置/尺寸记忆

    # ------------------------------------------------------------ 交互
    def mode(self) -> str:
        if self.rb_voc.isChecked():
            return "vocal"
        if self.rb_inst.isChecked():
            return "inst"
        return "both"

    def _start(self):
        if self._running:
            return
        if not self.clip.src:
            self.stage.setText("这段没有源文件")
            self.stage.setVisible(True)
            return
        self._running = True
        for rb in (self.rb_both, self.rb_voc, self.rb_inst):
            rb.setEnabled(False)
        self.btn_go.setEnabled(False)
        self.bar.setVisible(True)
        self.stage.setVisible(True)
        self.stage.setText("准备…")
        sec = self.clip.dur / self.fps
        self._worker = VocalsWorker(str(self.clip.src),
                                    float(getattr(self.clip, "src_in", 0.0)),
                                    float(sec), self)
        self._worker.tick.connect(self._on_tick)
        self._worker.done.connect(self._on_done)
        self._worker.fail.connect(self._on_fail)
        self._worker.start()

    def _on_tick(self, pct: int, text: str):
        self.bar.setValue(max(0, min(100, pct)))
        self.stage.setText(text)

    def _on_done(self, res: object):
        d = dict(res)                       # type: ignore[arg-type]
        d["mode"] = self.mode()
        self.result_state = d
        self.bar.setValue(100)
        self.stage.setText(f"完成 · {d.get('sec', 0)}s"
                           + ("（缓存）" if d.get("cached") else ""))
        self._worker = None
        self._running = False
        self.accept()

    def _on_fail(self, msg: str):
        self._running = False
        self._worker = None
        for rb in (self.rb_both, self.rb_voc, self.rb_inst):
            rb.setEnabled(True)
        self.btn_go.setEnabled(True)
        self.bar.setVisible(False)
        if msg == "__cancel__":
            self.stage.setText("已取消")
            return
        self.stage.setText(f"失败：{msg[:160]}")
        self.stage.setStyleSheet(f"color:{P.get('warn', '#E8A33D')};")

    def _on_cancel(self):
        if self._running and self._worker is not None:
            self._worker.cancel()
            self.stage.setText("正在停下…")
            return
        self.reject()

    def closeEvent(self, ev):
        if self._running and self._worker is not None:
            self._worker.cancel()
            self._worker.wait(3000)
        super().closeEvent(ev)
