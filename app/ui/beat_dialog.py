"""v0.7.61 智能踩点对话框（剪映「自动踩点」的参数面板）。

只收参数，不做分析：分析在主窗后台线程跑，避免 5 分钟 BGM 把界面卡成白屏。
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog,
                               QDialogButtonBox, QDoubleSpinBox, QHBoxLayout, QLabel,
                               QPushButton, QSlider, QSpinBox, QVBoxLayout)

from .palette import P
from ..engine import onset as onset_mod
from . import dlg_memo  # v0.8.24 弹窗记忆


class BeatDialog(QDialog):
    """踩点参数：自动检测（灵敏度 / 间隔 / 点数）或按 BPM 等间隔；是否清掉旧标记。"""

    def __init__(self, parent, clip, fps: int = 30):
        super().__init__(parent)
        self.clip = clip
        self.fps = max(1, int(fps))
        self.result_state: dict | None = None
        self.setWindowTitle("自动踩点")
        self.setMinimumWidth(360)
        self.setStyleSheet(
            f"QDialog{{background:{P['ruler_bg']};}}"
            f"QDialog QLabel{{color:{P['text']};font-family:'Microsoft YaHei UI';font-size:12px;}}"
            f"QDialog QLabel#dim{{color:{P['ruler_text']};}}"
            # 置灰要看得出来，否则切到「按 BPM」会以为灵敏度还在生效
            f"QDialog QLabel:disabled{{color:#5A606C;}}"
            f"QDialog QSpinBox:disabled,QDialog QDoubleSpinBox:disabled"
            f"{{color:#666C78;background:#1A1D23;border:1px solid #262A32;}}"
            f"QDialog QSlider::groove:horizontal:disabled{{background:#2A2E36;}}"
            f"QDialog QSlider::sub-page:horizontal:disabled{{background:#39404C;}}"
            f"QDialog QSlider::handle:horizontal:disabled{{background:#545A66;border:none;}}")

        box = QVBoxLayout(self)
        box.setContentsMargins(16, 14, 16, 12)
        box.setSpacing(10)

        name = Path(str(clip.src or "")).name or clip.name
        head = QLabel(f"<b>{clip.name}</b>　<span style='color:{P['ruler_text']}'>"
                      f"{name} · 片段 {clip.dur / self.fps:.2f}s</span>")
        head.setTextFormat(Qt.RichText)
        head.setWordWrap(True)
        box.addWidget(head)

        # v0.7.62 两档：读重音 / 按 BPM 铺等间隔（剪映「按节拍」那一档）
        row0 = QHBoxLayout()
        row0.addWidget(QLabel("方式"))
        self.mode_box = QComboBox()
        self.mode_box.addItem("读重音（自动检测）", "onset")
        self.mode_box.addItem("按 BPM 等间隔", "grid")
        self.mode_box.setMinimumWidth(160)
        row0.addWidget(self.mode_box, 1)
        box.addLayout(row0)

        hint = QLabel("读重音：读这个片段的音轨找重音（鼓点 / 拍手 / 击弦），"
                      "按段落自适应阈值，点直接打成标记，可拖动、可撤销。")
        hint.setObjectName("dim")
        hint.setWordWrap(True)
        box.addWidget(hint)
        self.hint = hint

        # 灵敏度
        row1 = QHBoxLayout()
        self.sens_lab = QLabel("灵敏度")
        row1.addWidget(self.sens_lab)
        self.sens_slider = QSlider(Qt.Horizontal)
        self.sens_slider.setRange(onset_mod.SENS_MIN, onset_mod.SENS_MAX)
        self.sens_slider.setValue(onset_mod.SENS_DEFAULT)
        self.sens_slider.setMinimumWidth(170)
        row1.addWidget(self.sens_slider, 1)
        self.sens_val = QLabel(str(onset_mod.SENS_DEFAULT))
        self.sens_val.setFixedWidth(22)
        self.sens_val.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        row1.addWidget(self.sens_val)
        box.addLayout(row1)

        self.tip1 = QLabel("低＝只留最强拍，高＝细碎的音头也打上")
        self.tip1.setObjectName("dim")
        box.addWidget(self.tip1)

        # 最小间隔
        row2 = QHBoxLayout()
        self.gap_lab = QLabel("最小间隔")
        row2.addWidget(self.gap_lab)
        self.gap_spin = QDoubleSpinBox()
        self.gap_spin.setRange(onset_mod.GAP_MIN, onset_mod.GAP_MAX)
        self.gap_spin.setSingleStep(0.05)
        self.gap_spin.setDecimals(2)
        self.gap_spin.setSuffix(" 秒")
        self.gap_spin.setValue(onset_mod.GAP_DEFAULT)
        self.gap_spin.setMinimumWidth(96)
        row2.addWidget(self.gap_spin)
        row2.addSpacing(16)
        self.count_lab = QLabel("最多点数")
        row2.addWidget(self.count_lab)
        self.count_spin = QSpinBox()
        self.count_spin.setRange(10, onset_mod.COUNT_MAX)
        self.count_spin.setValue(onset_mod.COUNT_DEFAULT)
        self.count_spin.setMinimumWidth(84)
        row2.addWidget(self.count_spin)
        row2.addStretch(1)
        box.addLayout(row2)

        # BPM 网格
        row3 = QHBoxLayout()
        row3.addWidget(QLabel("BPM"))
        self.bpm_spin = QDoubleSpinBox()
        self.bpm_spin.setRange(40.0, 240.0)
        self.bpm_spin.setDecimals(1)
        self.bpm_spin.setSingleStep(0.5)
        self.bpm_spin.setValue(120.0)
        self.bpm_spin.setMinimumWidth(96)
        row3.addWidget(self.bpm_spin)
        self.est_btn = QPushButton("测速")
        self.est_btn.setObjectName("GhostBtn")
        self.est_btn.setFixedWidth(56)
        self.est_btn.setToolTip("先按重音估一遍速度，再把结果填进 BPM")
        self.est_btn.clicked.connect(self._estimate_bpm)
        row3.addWidget(self.est_btn)
        row3.addSpacing(10)
        row3.addWidget(QLabel("首拍偏移"))
        self.off_spin = QDoubleSpinBox()
        self.off_spin.setRange(0.0, 3.0)
        self.off_spin.setDecimals(2)
        self.off_spin.setSingleStep(0.05)
        self.off_spin.setSuffix(" 秒")
        self.off_spin.setMinimumWidth(90)
        row3.addWidget(self.off_spin)
        row3.addStretch(1)
        box.addLayout(row3)

        self.clear_box = QCheckBox("先清掉时间轴上已有的标记点")
        self.clear_box.setChecked(False)
        box.addWidget(self.clear_box)

        note = QLabel("变速（曲线变速）片段的拍位按常量倍速折算，可能有偏差；"
                      "素材变速后建议单独踩。按 BPM 铺点时，BPM 是时间轴上的速度。")
        note.setObjectName("dim")
        note.setWordWrap(True)
        box.addWidget(note)

        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btns.button(QDialogButtonBox.Ok).setText("分析并打点")
        btns.button(QDialogButtonBox.Cancel).setText("取消")
        btns.accepted.connect(self._ok)
        btns.rejected.connect(self.reject)
        box.addWidget(btns)

        self.sens_slider.valueChanged.connect(lambda v: self.sens_val.setText(str(v)))
        self.mode_box.currentIndexChanged.connect(lambda _i: self._sync_mode())
        self._sync_mode()
        dlg_memo.remember(self, "beat")   # v0.8.24 位置/尺寸记忆

    def mode(self) -> str:
        return str(self.mode_box.currentData() or "onset")

    def _sync_mode(self):
        """网格模式只认 BPM / 偏移，检测那几项置灰（留着数值，切回来还在）"""
        grid = self.mode() == "grid"
        for w in (self.sens_slider, self.sens_lab, self.sens_val,
                  self.gap_spin, self.gap_lab, self.count_spin, self.count_lab):
            w.setEnabled(not grid)
        for w in (self.bpm_spin, self.off_spin, self.est_btn):
            w.setEnabled(grid)
        if grid:
            self.hint.setText("按 BPM 等间隔：不管音轨内容，从「首拍偏移」开始每 60/BPM 秒放一个点，"
                              "铺满整个片段——配卡点混剪、按拍切镜最省事。")
            self.tip1.setText("灵敏度 / 最小间隔 / 最多点数只在「读重音」时生效，数值会保留")
        else:
            self.hint.setText("读重音：读这个片段的音轨找重音（鼓点 / 拍手 / 击弦），"
                              "按段落自适应阈值，点直接打成标记，可拖动、可撤销。")
            self.tip1.setText("低＝只留最强拍，高＝细碎的音头也打上")

    def _estimate_bpm(self):
        src = str(getattr(self.clip, "src", "") or "")
        if not src:
            self.bpm_spin.setToolTip("这段没有源文件，测不了速")
            return
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            res = onset_mod.analyze(src, sens=onset_mod.SENS_DEFAULT,
                                    min_gap=onset_mod.GAP_DEFAULT, max_count=0)
        except Exception:                       # noqa: BLE001 —— 估不出来不算错
            res = {}
        finally:
            QApplication.restoreOverrideCursor()
        bpm = float(res.get("bpm") or 0)
        if bpm >= 40:
            self.bpm_spin.setValue(max(40.0, min(240.0, round(bpm))))
            self.off_spin.setValue(round(float((res.get("beats") or [0])[0]), 2))
        else:
            self.bpm_spin.setToolTip("这段估不出稳定速度，请手填 BPM")

    def _ok(self):
        self.result_state = {
            "mode": self.mode(),
            "sens": int(self.sens_slider.value()),
            "gap": float(self.gap_spin.value()),
            "count": int(self.count_spin.value()),
            "clear": bool(self.clear_box.isChecked()),
            "bpm": float(self.bpm_spin.value()),
            "offset": float(self.off_spin.value()),
        }
        self.accept()
