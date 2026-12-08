"""AI 助手卡片：状态机 + 进度条（U3 第三步）

状态：idle → running → done / failed
- 真引擎没接之前用 `FakeRunner` 模拟进度，UI 与回调签名按真引擎设计，
  后面把 `FakeRunner.run()` 换成 whisper / ffmpeg 子进程即可。
"""
from __future__ import annotations

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtGui import QStandardItem, QStandardItemModel
from PySide6.QtWidgets import (QComboBox, QFrame, QHBoxLayout, QLabel, QProgressBar,
                               QPushButton, QVBoxLayout, QWidget)

from .palette import P

IDLE, RUNNING, DONE, FAILED = "idle", "running", "done", "failed"

# key, 标题, 按钮文案（idle 时）, 模拟耗时(s)（P3 起仅保留结构）, 说明
JOBS = [
    ("subtitle", "自动字幕（Whisper）", "执行", 0, "整条音轨转写 → T1 字幕"),
    ("deword", "一键去水词 / 静音", "执行", 0, "静音 + 填充词 → 音频轨断点"),
    ("scene", "场景切分 & 打标", "执行", 0, "V1 源检测 → 时间轴场景线"),
    ("script", "按脚本对齐", "导入", 0, "台词表与转写对齐 → T1 字幕"),
]


class AiRow(QFrame):
    """一行任务：标题 + 状态 + 进度条 + 动作按钮"""

    actionClicked = Signal(str)

    def __init__(self, key: str, title: str, action: str, parent=None):
        super().__init__(parent)
        self.key = key
        self.setObjectName("AiRow")
        self._action_text = action
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(4)

        head = QHBoxLayout()
        head.setSpacing(8)
        self.title = QLabel(title)
        self.title.setObjectName("AiRowTitle")
        head.addWidget(self.title, 1)
        self.btn = QPushButton(action)
        self.btn.setObjectName("AiAction")
        self.btn.setCursor(Qt.PointingHandCursor)
        self.btn.clicked.connect(lambda: self.actionClicked.emit(self.key))
        head.addWidget(self.btn, 0)
        lay.addLayout(head)

        self.state = QLabel("未运行")
        self.state.setObjectName("AiState")
        lay.addWidget(self.state)

        self.bar = QProgressBar()
        self.bar.setObjectName("AiBar")
        self.bar.setRange(0, 100)
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(4)
        self.bar.hide()
        lay.addWidget(self.bar)

        self._st = IDLE

    # ---------- 状态 ----------
    @property
    def status(self) -> str:
        return self._st

    def set_state(self, st: str, pct: int = 0, msg: str = ""):
        self._st = st
        if st == RUNNING:
            self.bar.show()
            self.bar.setValue(max(0, min(100, pct)))
            self.state.setText(msg or f"运行中 {pct}%")
            self.btn.setEnabled(True)      # 运行中仍可点，按钮变「取消」
            self.btn.setText("取消")
        elif st == DONE:
            self.bar.hide()
            self.state.setText(msg or "完成")
            self.btn.setEnabled(True)
            self.btn.setText("重新对齐" if self.key == "script" else "重跑")
        elif st == FAILED:
            self.bar.hide()
            self.state.setText(msg or "失败 · 点按钮重试")
            self.btn.setEnabled(True)
            self.btn.setText("重试")
        else:                                   # IDLE
            self.bar.hide()
            self.state.setText("未运行")
            self.btn.setEnabled(True)
            self.btn.setText(self._action_text)


class AiCard(QFrame):
    """右边这整张卡"""

    jobRequested = Signal(str)
    modelChanged = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("AiCard")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 12, 12, 12)
        lay.setSpacing(6)

        head = QHBoxLayout()
        ico = QLabel("✦")
        ico.setObjectName("AiIco")
        ico.setAlignment(Qt.AlignCenter)
        head.addWidget(ico)
        t = QLabel("AI 助手")
        t.setObjectName("AiTitle")
        head.addWidget(t)
        head.addStretch(1)
        note = QLabel("本地运行")
        note.setObjectName("AiNote")
        head.addWidget(note)
        lay.addLayout(head)

        self.rows: dict[str, AiRow] = {}
        for key, title, action, _dur, _done in JOBS:
            r = AiRow(key, title, action)
            r.actionClicked.connect(self.jobRequested)
            self.rows[key] = r
            lay.addWidget(r)

        # 转写档位（P4）：手动切档，缺文件的档位置灰
        mrow = QHBoxLayout()
        mrow.setContentsMargins(2, 2, 2, 0)
        mlab = QLabel("转写档位")
        mlab.setObjectName("AiNote")
        mrow.addWidget(mlab)
        self.model_box = QComboBox()
        self.model_box.setObjectName("AiModel")
        self.model_box.setToolTip("faster-whisper 模型档位：越大越准、越慢；只列工程内已有的")
        self._model_model = QStandardItemModel(self.model_box)
        self.model_box.setModel(self._model_model)
        self.model_box.currentIndexChanged.connect(self._on_model_pick)
        mrow.addWidget(self.model_box, 1)
        self.model_row = QWidget()
        self.model_row.setLayout(mrow)
        lay.addWidget(self.model_row)

        self.hint = QLabel("本地引擎 · 模型 runtime\\models\\whisper\\ · 不联网")
        self.hint.setObjectName("AiNote")
        lay.addWidget(self.hint)

    # ---------- 档位 ----------
    def set_models(self, rows: list[dict], current: str = ""):
        """rows 来自 ai_jobs.models()：name / ok / mb / missing。

        全部档位都列出来（缺文件的置灰显示），用户才知道"想要高精度该下哪个"。
        """
        self._model_model.clear()
        self.model_box.blockSignals(True)          # 重填列表期间别触发 modelChanged
        # 速度写实测区间，下限取真实成片、上限取连续纯人声：
        # 真实短剧成片（10 min，空镜/BGM/停顿都在）medium 0.50×、small 0.20×；
        # 243 s 短剧成片 medium 0.89×、small 0.32×；而"每 6 秒都在说话"的循环素材
        # 能到 medium 5.31×、small 1.65×。真实片子永远比合成素材快，区间要两头都兜住。
        # large-v3 / base / tiny 本机没跑过长片，按 medium、small 的相对倍率估算。
        speed = {"large-v3": "0.3–2×", "medium": "0.5–5×", "small": "0.2–1.7×",
                 "base": "0.3×", "tiny": "0.15×"}
        for r in rows:
            name = r["name"]
            tail = f"{r['mb']:.0f} MB" if r.get("mb") else "未下载"
            sp = speed.get(name)
            text = f"{name} · {sp} 实时 · {tail}" if sp else f"{name} · {tail}"
            item = QStandardItem(text)
            item.setData(name, Qt.UserRole)
            item.setEnabled(bool(r.get("ok")))
            if not r.get("ok"):
                item.setToolTip("缺文件：" + " / ".join(r.get("missing") or []))
            self._model_model.appendRow(item)
        self._pick(current)
        ok_any = any(r.get("ok") for r in rows)
        self.model_box.setEnabled(ok_any)
        if not ok_any:
            self.hint.setText("本地引擎 · 工程里还没有完整的 Whisper 模型")
        self.model_box.blockSignals(False)

    def _pick(self, name: str):
        for i in range(self._model_model.rowCount()):
            if self._model_model.item(i).data(Qt.UserRole) == name:
                self.model_box.setCurrentIndex(i)
                return

    def current_model(self) -> str:
        i = self.model_box.currentIndex()
        if i < 0:
            return ""
        return self._model_model.item(i).data(Qt.UserRole) or ""

    def _on_model_pick(self, _i: int):
        name = self.current_model()
        if not name:
            return
        self.set_model_hint(name)
        self.modelChanged.emit(name)

    def set_model_hint(self, name: str):
        """脚注写清当前用的档位与大致速度（实测：真实成片与合成纯人声差一个档，区间取两头）"""
        tip = {"large-v3": "≈0.3–2× 实时", "medium": "≈0.5–5× 实时", "small": "≈0.2–1.7× 实时",
               "base": "≈0.3× 实时", "tiny": "≈0.15× 实时"}.get(name, "")
        tail = f"（{tip}）" if tip else ""
        self.hint.setText(f"本地引擎 · 模型 {name}{tail} · 不联网")

    def set_state(self, key: str, st: str, pct: int = 0, msg: str = ""):
        row = self.rows.get(key)
        if row is not None:
            row.set_state(st, pct, msg)

    def state_of(self, key: str) -> str:
        row = self.rows.get(key)
        return row.status if row else ""


class FakeRunner(QObject):
    """假引擎：按计划时长推进度，100% 后发 finished。

    真接入时把 `start()` 换成起子进程 + 读 stdout 进度，其余不用动。
    """

    progress = Signal(str, int)     # key, pct
    finished = Signal(str)          # key
    failed = Signal(str, str)       # key, msg

    def __init__(self, parent=None):
        super().__init__(parent)
        self._jobs: dict[str, tuple[QTimer, int]] = {}

    def is_running(self, key: str) -> bool:
        return key in self._jobs

    def start(self, key: str, duration: float):
        if key in self._jobs:
            return
        interval = 120
        steps = max(1, int(duration * 1000 / interval))
        pct = {"v": 0}
        timer = QTimer(self)

        def tick():
            pct["v"] += max(1, int(100 / steps + 0.6))
            if pct["v"] >= 100:
                timer.stop()
                self._jobs.pop(key, None)
                self.progress.emit(key, 100)
                self.finished.emit(key)
            else:
                self.progress.emit(key, pct["v"])

        timer.timeout.connect(tick)
        timer.start(interval)
        self._jobs[key] = (timer, 0)
        self.progress.emit(key, 0)

    def cancel(self, key: str):
        job = self._jobs.pop(key, None)
        if job:
            job[0].stop()

    def stop_all(self):
        for key in list(self._jobs):
            self.cancel(key)
