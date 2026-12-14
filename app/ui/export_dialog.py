"""导出参数面板（v0.6.3）：作品名 / 位置 / 分辨率 / 帧率 / 容器 / 编码 / 画质 /
音频（开关·码率·采样率·声道）/ 关键帧 / 字幕。

只暴露"真的会改变成片"的项：
- 分辨率 4K / 2K / 1080p / 720p / 480p / 竖屏 / 方形；帧率 24–60
- 时间轴帧号永远按 25 fps 解释，改帧率只影响成片重采样，不影响剪辑点
- 色彩空间固定 BT.709：8bit yuv420p 片源标 BT.2020 是错的，给了等于假选择
- 编码 H.264 / HEVC 各有软编与 NVENC 硬编两档，硬编不可用时在提示里说明
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox,
                               QDoubleSpinBox, QFileDialog, QFormLayout, QHBoxLayout,
                               QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget)

from ..engine.exporter import PROFILES, nvenc_available
from ..model.project import FPS, fmt_tc
from ..roots import ROOT  # noqa: E402  —— 打包后根目录由 exe 位置决定
from . import dlg_memo

# 剪映面板的"码率：推荐 / 更高 / 自定义"。三档都是平均码率（ABR），
# 推荐与更高按分辨率算自动值，自定义用用户填的数。
RATE = [
    ("rec", "推荐 · 按分辨率自动"),
    ("high", "更高 · 画质优先"),
    ("custom", "自定义 · 平均码率"),
]
RATE_MULT = {"rec": 1.0, "high": 1.8}      # 1.8× 推荐 ≈ 明显更扎实的观感
RATE_CAP = 120.0

# 剪映的"导出范围"：有入出点时默认只导那一段
RANGE = [
    ("auto", "自动 · 有入出点就只导该段"),
    ("all", "全部 · 忽略入出点"),
    ("marks", "仅入出点区间"),
]

GOP = [(25, "1 秒（25 帧）"), (50, "2 秒（50 帧）"), (100, "4 秒（100 帧）")]

AUDIO = [(128, "128 kbps"), (192, "192 kbps"), (256, "256 kbps"), (320, "320 kbps")]

ASR = [(48000, "48 kHz"), (44100, "44.1 kHz")]

CHANNEL = [(2, "立体声"), (1, "单声道")]

# (画布, 显示名) —— 竖屏按短剧常规 9:16
RES = [
    ((3840, 2160), "4K · 3840×2160"),
    ((2560, 1440), "2K · 2560×1440"),
    ((1920, 1080), "1080p · 横屏 1920×1080"),
    ((1280, 720), "720p · 横屏 1280×720"),
    ((854, 480), "480p · 横屏 854×480"),
    ((2160, 3840), "4K · 竖屏 2160×3840"),
    ((1080, 1920), "1080p · 竖屏 1080×1920"),
    ((1080, 1440), "1080p · 竖屏 3:4 1080×1440"),
    ((720, 1280), "720p · 竖屏 720×1280"),
    ((1080, 1080), "方形 1080×1080"),
    # v0.7.40 补齐工程画布预设，切了 4:3 / 4:5 / 21:9 后导出默认能直接命中
    ((1440, 1080), "4:3 · 1440×1080"),
    ((1080, 1350), "4:5 · 1080×1350"),
    ((1920, 822), "21:9 · 1920×822"),
]

FPS_OPTS = [(24, "24 fps · 电影感"), (25, "25 fps · PAL / 通用"),
            (30, "30 fps · 平台常规"), (50, "50 fps · 高帧"),
            (60, "60 fps · 高帧")]

CONTAINER = [("mp4", "MP4 · 通用"), ("mov", "MOV · 剪辑交换")]

OUTPUT = [("video", "视频 + 音频"), ("mp3", "仅音轨 · MP3"), ("wav", "仅音轨 · WAV"),
          ("gif", "动图 GIF · 无音轨"), ("cover", "封面图 PNG · 播放头那一帧")]

# v0.7.6 平台预设：选了就把分辨率 / 帧率一起改到位，并给一句该平台的交付提示
PLATFORM = [
    ("none", "自定义"),
    ("douyin", "抖音 · 竖屏 1080×1920 / 30fps"),
    ("xiaohongshu", "小红书 · 竖屏 3:4 1080×1440 / 30fps"),
    ("shipinhao", "视频号 · 竖屏 1080×1920 / 30fps"),
    ("bilibili", "B站 · 横屏 1080p / 30fps"),
    ("youtube", "YouTube · 横屏 4K / 30fps"),
]
PLATFORM_SPEC = {
    "douyin": ((1080, 1920), 30, "抖音：竖屏 9:16，前 3 秒定生死，字幕留安全边"),
    "xiaohongshu": ((1080, 1440), 30, "小红书：3:4 竖版，封面和首帧同等重要"),
    "shipinhao": ((1080, 1920), 30, "视频号：竖屏 9:16，朋友圈/聊天窗口首帧会被裁"),
    "bilibili": ((1920, 1080), 30, "B站：横屏 1080p，30fps 足够，弹幕区在顶部"),
    "youtube": ((3840, 2160), 30, "YouTube：4K 横屏，码率给足才有 4K 清晰度"),
}

GIF_W = [(360, "360px · 朋友圈/聊天"), (480, "480px · 公众号"),
         (640, "640px · 详情页"), (720, "720px · 高清动图")]
GIF_FPS = [(10, "10 fps · 体积小"), (12, "12 fps · 常规"),
           (15, "15 fps · 顺滑"), (20, "20 fps · 最顺")]


def suggest_mbps(canvas: tuple[int, int]) -> float:
    """按像素量给一个可用的默认码率（H.264 8bit 的经验值）"""
    w, h = canvas
    px = w * h
    if px >= 3840 * 2160 * 0.95:
        return 40.0
    if px >= 2560 * 1440 * 0.95:
        return 20.0
    if px >= 1920 * 1080 * 0.95:
        return 10.0
    if px >= 1280 * 720 * 0.95:
        return 6.0
    return 3.0


class ExportDialog(QDialog):
    def __init__(self, project, parent=None, out_dir=None, playhead: int = 0):
        super().__init__(parent)
        self.project = project
        self._playhead = max(0, int(playhead or 0))
        self.setObjectName("ExportDlg")
        self.setWindowTitle("导出设置")
        self.setModal(True)
        self.setMinimumWidth(430)
        self._memo = dlg_memo.memo("export")     # v0.8.24：位置 / 尺寸 / 上次的选项
        self._out_dir_arg = str(out_dir) if out_dir else ""

        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 14)
        lay.setSpacing(10)

        head = QLabel("导出设置")
        head.setObjectName("ExportDlgTitle")
        lay.addWidget(head)

        form = QFormLayout()
        form.setHorizontalSpacing(14)
        form.setVerticalSpacing(9)

        # ---- 作品名 + 输出位置（剪映面板的第一行）----
        self.ed_name = QLineEdit()
        self.ed_name.setText(getattr(project, "name", "") or "未命名工程")
        self.ed_name.setObjectName("ExportCombo")

        self.ed_dir = QLineEdit()
        base = Path(out_dir) if out_dir else (ROOT / "exports")
        self.ed_dir.setText(str(base))
        self.ed_dir.setObjectName("ExportCombo")
        self.btn_dir = QPushButton("浏览…")
        self.btn_dir.setObjectName("ExportBrowse")
        self.btn_dir.clicked.connect(self._pick_dir)
        dir_row = QWidget()
        hl = QHBoxLayout(dir_row)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.setSpacing(6)
        hl.addWidget(self.ed_dir, 1)
        hl.addWidget(self.btn_dir)

        self.cb_out = QComboBox()
        for key, name in OUTPUT:
            self.cb_out.addItem(name, key)
        self.cb_out.currentIndexChanged.connect(self._sync_output_mode)

        # 平台预设：只改规格，不改内容；下方各档仍可手动微调
        self.cb_plat = QComboBox()
        for key, name in PLATFORM:
            self.cb_plat.addItem(name, key)
        self.cb_plat.currentIndexChanged.connect(self._apply_platform)

        self.cb_gif_w = QComboBox()
        for px, name in GIF_W:
            self.cb_gif_w.addItem(name, px)
        self.cb_gif_fps = QComboBox()
        for f, name in GIF_FPS:
            self.cb_gif_fps.addItem(name, f)
        self.cb_gif_w.setCurrentIndex(1)
        self.cb_gif_fps.setCurrentIndex(1)

        self.cb_res = QComboBox()
        for i, (_sz, name) in enumerate(RES):
            self.cb_res.addItem(name, i)

        self.cb_fps = QComboBox()
        fps0 = int(getattr(project, "fps", 25) or 25)
        opts = [(fps0, f"{fps0} fps · 工程基准")] + [(f, n) for f, n in FPS_OPTS if f != fps0]
        for fps, name in opts:
            self.cb_fps.addItem(name, fps)

        self.cb_ctn = QComboBox()
        for key, name in CONTAINER:
            self.cb_ctn.addItem(name, key)

        self.cb_job = QComboBox()
        for key, (name, _prof) in PROFILES.items():
            self.cb_job.addItem(name, key)
        self.cb_job.currentIndexChanged.connect(self._sync_quality_label)

        self.cb_q = QComboBox()
        for key, name in RATE:
            self.cb_q.addItem(name, key)
        self.cb_q.currentIndexChanged.connect(self._sync_quality_label)

        self.sp_mbps = QDoubleSpinBox()
        self.sp_mbps.setRange(1.0, RATE_CAP)
        self.sp_mbps.setDecimals(1)
        self.sp_mbps.setSingleStep(1.0)
        self.sp_mbps.setSuffix(" Mbps")
        self.sp_mbps.setObjectName("ExportCombo")
        self.sp_mbps.valueChanged.connect(self._on_mbps_edited)
        self._custom_mbps = 10.0        # 记住用户填过的自定义值，来回切档不丢

        self.cb_range = QComboBox()
        for key, name in RANGE:
            self.cb_range.addItem(name, key)

        self.cb_a = QComboBox()
        for br, name in AUDIO:
            self.cb_a.addItem(name, br)

        self.cb_asr = QComboBox()
        for sr, name in ASR:
            self.cb_asr.addItem(name, sr)

        self.cb_ach = QComboBox()
        for ch, name in CHANNEL:
            self.cb_ach.addItem(name, ch)

        self.cb_g = QComboBox()
        for g, name in GOP:
            self.cb_g.addItem(name, g)

        self.ck_audio = QCheckBox("导出音频")
        self.ck_audio.setChecked(True)
        self.ck_audio.setObjectName("ExportCheck")
        self.ck_audio.toggled.connect(self._sync_output_mode)

        self.ck_sub = QCheckBox("烧录字幕")
        t1 = project.track_by_tag("T1") if hasattr(project, "track_by_tag") else None
        self.ck_sub.setChecked(bool(t1 and t1.clips))
        self.ck_sub.setObjectName("ExportCheck")

        self.ck_srt = QCheckBox("同时导出 SRT 字幕文件")
        self.ck_srt.setChecked(False)
        self.ck_srt.setObjectName("ExportCheck")
        self.ck_loud = QCheckBox("响度统一（-14 LUFS，平台口径）")
        self.ck_loud.setChecked(False)
        self.ck_loud.setObjectName("ExportCheck")
        self.ck_loud.setToolTip("导出前把整条混音拉到 -14 LUFS / 峰值 -1.5 dBTP，"
                                 "多来源素材混剪、口播批量成片时最有用")
        self._has_subs = bool(t1 and t1.clips)
        self.ck_srt.setEnabled(self._has_subs)
        self.ck_srt.setToolTip("同名 .srt，方便交给别的软件或平台做字幕"
                               if (t1 and t1.clips) else "时间轴 T1 轨道没有字幕")

        for cb in (self.cb_out, self.cb_res, self.cb_fps, self.cb_ctn, self.cb_range,
                   self.cb_job, self.cb_q, self.cb_a, self.cb_asr, self.cb_ach, self.cb_g,
                   self.cb_plat, self.cb_gif_w, self.cb_gif_fps):
            cb.setObjectName("ExportCombo")     # 对话框里用默认三角箭头，别复制检查器那套
        # 默认停在「推荐 / 192 / 2 秒」而不是第一项：更高码率与 1 秒关键帧
        # 都更费体积与时间，新用户不该一上手就吃这个默认
        self.cb_q.setCurrentIndex(0)
        self.cb_a.setCurrentIndex(1)
        self.cb_g.setCurrentIndex(1)

        form.addRow("作品名称", self.ed_name)
        form.addRow("平台预设", self.cb_plat)
        form.addRow("导出至", dir_row)
        form.addRow("输出内容", self.cb_out)
        form.addRow("导出范围", self.cb_range)
        # v0.7.6：非当前输出方式的行整行隐藏，别留一排看着能点的死控件
        self._form = form
        self._rows = {}
        for label, w, key in (
                ("分辨率", self.cb_res, "res"),
                ("帧率", self.cb_fps, "fps"),
                ("GIF 宽度", self.cb_gif_w, "gif_w"),
                ("GIF 帧率", self.cb_gif_fps, "gif_fps"),
                ("容器格式", self.cb_ctn, "ctn"),
                ("编码", self.cb_job, "job"),
                ("画质", self.cb_q, "q"),
                ("码率", self.sp_mbps, "mbps"),
                ("关键帧间隔", self.cb_g, "gop"),
                ("音频", self.ck_audio, "audio"),
                ("音频码率", self.cb_a, "abr"),
                ("采样率", self.cb_asr, "asr"),
                ("声道", self.cb_ach, "ach"),
                ("响度", self.ck_loud, "loud"),
                ("字幕", self.ck_sub, "sub"),
                ("外挂字幕", self.ck_srt, "srt")):
            self._rows[key] = form.rowCount()
            form.addRow(label, w)
        lay.addLayout(form)

        self._dur = fmt_tc(int(getattr(project, "duration", 0)))
        self.sum = QLabel("")
        self.sum.setObjectName("ExportDlgHint")
        self.sum.setWordWrap(True)
        lay.addWidget(self.sum)

        self.hint = QLabel("")
        self.hint.setObjectName("ExportDlgHint")
        self.hint.setWordWrap(True)
        lay.addWidget(self.hint)

        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Ok).setText("开始导出")
        bb.button(QDialogButtonBox.Cancel).setText("取消")
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

        for cb in (self.cb_fps, self.cb_ctn, self.cb_range):
            cb.currentIndexChanged.connect(self._sync_summary)
        # 分辨率决定自动码率，必须同时刷码率提示（它内部还会调 _sync_summary）
        self.cb_res.currentIndexChanged.connect(self._sync_quality_label)
        self.cb_asr.currentIndexChanged.connect(self._sync_summary)
        self.cb_ach.currentIndexChanged.connect(self._sync_summary)
        self.cb_gif_w.currentIndexChanged.connect(self._sync_summary)
        self.cb_gif_fps.currentIndexChanged.connect(self._sync_summary)
        self.ck_audio.toggled.connect(self._sync_summary)
        self.ck_sub.toggled.connect(self._sync_summary)
        self.cb_q.currentIndexChanged.connect(self._sync_mbps_row)

        # v0.7.40：默认跟随工程画布（竖屏 / 方形工程不再默认导出横屏）
        want = tuple(project.canvas()) if hasattr(project, "canvas") else (1920, 1080)
        hit = next((i for i, (px, _n) in enumerate(RES) if tuple(px) == want), None)
        self.cb_res.setCurrentIndex(hit if hit is not None else 2)
        self.cb_fps.setCurrentIndex(0)
        self.cb_ctn.setCurrentIndex(0)
        self.cb_range.setCurrentIndex(0)    # 自动：有入出点才只导那一段
        self._sync_output_mode()
        self._sync_quality_label()
        self._restore_memo()            # v0.8.24：上次的目录 / 规格 / 选项
        self._memo.remember(self)       # 关窗时把位置尺寸记下来
        self.finished.connect(self._save_memo)

    # ---------------- 联动 ----------------
    def _pick_dir(self):
        d = QFileDialog.getExistingDirectory(self, "选择导出目录", self.ed_dir.text())
        if d:
            self.ed_dir.setText(d)

    def _audio_only(self) -> bool:
        return self.cb_out.currentData() != "video"

    def _mode(self) -> str:
        return self.cb_out.currentData() or "video"

    def _apply_platform(self, _i=None):
        """平台预设只动规格：画布 + 帧率；其余参数保持用户当前选择"""
        key = self.cb_plat.currentData()
        spec = PLATFORM_SPEC.get(key)
        if not spec:
            self._sync_summary()
            return
        canvas, fps, _tip = spec
        for i, (sz, _n) in enumerate(RES):
            if tuple(sz) == tuple(canvas):
                self.cb_res.setCurrentIndex(i)
                break
        idx = self.cb_fps.findData(int(fps))
        if idx >= 0:
            self.cb_fps.setCurrentIndex(idx)
        self._sync_quality_label()

    def _sync_output_mode(self):
        """按输出内容置灰：只导音轨 / GIF / 封面时，各自只留真正生效的项"""
        fmt = self._mode()
        audio = fmt in ("mp3", "wav")
        gif = fmt == "gif"
        cover = fmt == "cover"
        for w in (self.cb_fps, self.cb_ctn, self.cb_job, self.cb_q,
                  self.cb_g, self.sp_mbps):
            w.setEnabled(fmt == "video")
        # 分辨率决定画布/宽高比：GIF 与封面也要，音频不需要
        self.cb_res.setEnabled(fmt in ("video", "gif", "cover"))
        self.ck_sub.setEnabled(fmt in ("video", "gif", "cover"))
        self.cb_gif_w.setEnabled(gif)
        self.cb_gif_fps.setEnabled(gif)
        self.ck_audio.setEnabled(fmt == "video")
        has_audio = fmt == "video" and self.ck_audio.isChecked()
        for w in (self.cb_a, self.cb_asr, self.cb_ach):
            w.setEnabled(has_audio)
        self.ck_loud.setEnabled(audio or has_audio)
        self.ck_srt.setEnabled(fmt == "video" and self._has_subs)

        # 行级可见性：只留这一种输出真正用到的东西
        show = {
            "res": not audio,
            "fps": fmt == "video",
            "gif_w": gif,
            "gif_fps": gif,
            "ctn": fmt == "video",
            "job": fmt == "video",
            "q": fmt == "video",
            "mbps": False,
            "gop": fmt == "video",
            "audio": fmt == "video",
            "abr": audio or has_audio,
            "asr": audio or has_audio,
            "ach": audio or has_audio,
            "sub": fmt in ("video", "gif"),
            "srt": fmt == "video" and self._has_subs,
        }
        for key, row in self._rows.items():
            if hasattr(self._form, "setRowVisible"):
                self._form.setRowVisible(row, bool(show.get(key, True)))
        self._sync_mbps_row()
        self._sync_quality_label()

    def _sync_mbps_row(self):
        """码率行只在「视频 + 自定义」时出现，自动档不占版面"""
        row = getattr(self, "_rows", {}).get("mbps")
        if row is None or not hasattr(self._form, "setRowVisible"):
            return
        show = self._mode() == "video" and self.cb_q.currentData() == "custom"
        self._form.setRowVisible(row, show)

    def _sync_summary(self):
        fmt = self._mode()
        rng = self._range_hint()
        w, h = RES[self.cb_res.currentData()][0]
        if fmt in ("mp3", "wav"):
            sr = self.cb_asr.currentData()
            ch = "立体声" if self.cb_ach.currentData() == 2 else "单声道"
            br = "" if fmt == "wav" else f" {self.cb_a.currentData()} kbps"
            self.sum.setText(f"只导出音轨 · {fmt.upper()}{br} · {sr / 1000:g} kHz {ch}"
                             f" · {rng}")
            return
        if fmt == "gif":
            sub = " · 烧字幕" if self.ck_sub.isChecked() else ""
            self.sum.setText(f"GIF {self.cb_gif_w.currentData()}px · "
                             f"{self.cb_gif_fps.currentData()} fps · 无限循环"
                             f" · 画布比例 {w}×{h}{sub} · {rng}")
            return
        if fmt == "cover":
            self.sum.setText(f"封面 PNG · 第 {self._playhead} 帧（{fmt_tc(self._playhead)}）"
                             f" · {w}×{h}")
            return
        sr = self.cb_asr.currentData()
        ch = "立体声" if self.cb_ach.currentData() == 2 else "单声道"
        a = f" · 音频 {sr / 1000:g} kHz {ch}" if self.ck_audio.isChecked() else " · 无音轨"
        sub = " · 烧字幕" if self.ck_sub.isChecked() else ""
        mb = self._rate_mbps()
        self.sum.setText(f"输出 {w}×{h} · {self.cb_fps.currentData()} fps · BT.709"
                         f" · {self.cb_ctn.currentData().upper()} · {mb:.1f} Mbps{a}{sub}"
                         f" · {rng}")

    def _range_hint(self) -> str:
        mode = self.cb_range.currentData()
        has = bool(self.project.has_marks()) if hasattr(self.project, "has_marks") else False
        if mode == "all" or not has:
            return f"时长 {self._dur}"
        a, b = self.project.span()
        return (f"入出点 {fmt_tc(int(a))}–{fmt_tc(int(b))}"
                f" · 时长 {fmt_tc(int(b - a))}")

    def _rate_mbps(self) -> float:
        """当前档位对应的真实码率：推荐/更高按分辨率算，自定义取输入框"""
        mode = self.cb_q.currentData()
        if mode == "custom":
            return round(self.sp_mbps.value(), 1)
        sug = suggest_mbps(RES[self.cb_res.currentData()][0])
        return round(min(RATE_CAP, sug * RATE_MULT.get(mode, 1.0)), 1)

    def _on_mbps_edited(self, v):
        """只有用户真的动输入框时才记住自定义值；程序回填走 blockSignals"""
        if self.cb_q.currentData() == "custom":
            self._custom_mbps = round(float(v), 1)
        self._sync_quality_label()

    def _sync_quality_label(self):
        """推荐/更高是自动码率（输入框只做展示），自定义由用户填"""
        if not hasattr(self, "hint"):
            return                      # 构造期 setCurrentIndex 会先触发一次
        mode = self._mode()
        if mode == "gif":
            self.sp_mbps.setEnabled(False)
            self.hint.setText("GIF 走调色板压缩：时长越长、帧率越高，体积涨得越快；"
                              "480px / 12fps 是公众号与朋友圈的稳妥档")
            self._sync_summary()
            return
        if mode == "cover":
            self.sp_mbps.setEnabled(False)
            self.hint.setText(f"只渲播放头第 {self._playhead} 帧的静帧，不产生音轨；"
                              "封面建议挑主角清晰、字幕完整的一帧")
            self._sync_summary()
            return
        if mode in ("mp3", "wav"):
            self.sp_mbps.setEnabled(False)
            self.hint.setText("只导音轨，不渲画面，速度取决于混音链")
            self._sync_summary()
            return
        mode_q = self.cb_q.currentData()
        custom = mode_q == "custom"
        job = self.cb_job.currentData()
        sug = suggest_mbps(RES[self.cb_res.currentData()][0])
        self.sp_mbps.setEnabled(custom)
        # 自动档把算出来的值回填进框里，用户一眼能看到将用什么码率；
        # 切回自定义时还原用户上次填的值，别被自动值覆盖掉
        target = self._custom_mbps if custom else min(RATE_CAP, sug * RATE_MULT.get(mode_q, 1.0))
        self.sp_mbps.blockSignals(True)
        self.sp_mbps.setValue(target)
        self.sp_mbps.blockSignals(False)
        extra = ""
        if job.startswith("hevc"):
            extra = " · HEVC 同画质更省体积"
        if "nvenc" in job:
            extra += " · 显卡编码，速度约为软编 5–10 倍" if nvenc_available() \
                else " · 未检测到可用 NVENC，导出会失败"
        if custom:
            self.hint.setText(f"将使用平均码率 {self._rate_mbps():.1f} Mbps"
                              "（VBR，峰值约 1.4 倍）；画质随片源复杂度浮动" + extra)
            self._sync_summary()
            return
        hi = min(RATE_CAP, sug * RATE_MULT["high"])
        self.hint.setText(f"将使用平均码率 {self._rate_mbps():.1f} Mbps"
                          f"（推荐 {sug:.1f} / 更高 {hi:.1f}）{extra}")
        self._sync_summary()

    # ---------------- v0.8.24 弹窗记忆 ----------------
    def _canvas_idx(self) -> int:
        """工程画布在 RES 里的下标；找不到给 -1。"""
        want = tuple(self.project.canvas()) if hasattr(self.project, "canvas") else (1920, 1080)
        return next((i for i, (px, _n) in enumerate(RES) if tuple(px) == want), -1)

    def _restore_memo(self):
        m = self._memo
        # 目录：上次导到哪，下次还开在哪；没记过才用调用方给的 / exports
        d = m.get("out_dir", "")
        if isinstance(d, str) and d.strip():
            self.ed_dir.setText(d.strip())
        # 纯偏好项：输出内容 / 容器 / 编码 / 画质 / 关键帧 / 音频 / 范围 / 平台 / GIF
        for cb, name in ((self.cb_out, "out"), (self.cb_ctn, "ctn"),
                         (self.cb_job, "job"), (self.cb_q, "q"),
                         (self.cb_g, "gop"), (self.cb_a, "abr"),
                         (self.cb_asr, "asr"), (self.cb_ach, "ach"),
                         (self.cb_range, "range"), (self.cb_plat, "plat"),
                         (self.cb_gif_w, "gif_w"), (self.cb_gif_fps, "gif_fps")):
            m.restore_combo(cb, name)
        # 分辨率 / 帧率：只有用户真改过才还原。上次存的值等于"上次工程推导出来的值"，
        # 说明那次用户根本没动它；现在换了个竖屏工程，就该跟新工程走，不能把横屏硬套上去
        last_res = m.get("res", -1)
        if last_res is not None and last_res != m.get("res_canvas", -2):
            idx = self.cb_res.findData(last_res)
            if idx >= 0 and idx != self.cb_res.currentData():
                self.cb_res.setCurrentIndex(idx)
        if m.get("fps", -1) != m.get("fps_proj", -2):
            idx = self.cb_fps.findData(m.get("fps", -1))
            if idx >= 0:
                self.cb_fps.setCurrentIndex(idx)
        # 勾选：禁用中的项（没有字幕轨）不去盖工程推导出来的默认
        m.restore_check(self.ck_audio, "audio_on")
        if self.ck_sub.isEnabled():
            m.restore_check(self.ck_sub, "burn_sub")
        if self.ck_srt.isEnabled():
            m.restore_check(self.ck_srt, "srt_out")
        m.restore_check(self.ck_loud, "loudnorm")
        v = m.get("custom_mbps", 0.0)
        if v:
            self._custom_mbps = round(float(v), 1)
        self._sync_output_mode()
        self._sync_quality_label()
        self._sync_summary()

    def _save_memo(self, *_):
        m = self._memo
        m.set("out_dir", self.ed_dir.text().strip())
        m.save_all({"out": self.cb_out, "ctn": self.cb_ctn, "job": self.cb_job,
                    "q": self.cb_q, "gop": self.cb_g, "abr": self.cb_a,
                    "asr": self.cb_asr, "ach": self.cb_ach, "range": self.cb_range,
                    "plat": self.cb_plat, "gif_w": self.cb_gif_w,
                    "gif_fps": self.cb_gif_fps, "res": self.cb_res,
                    "fps": self.cb_fps, "audio_on": self.ck_audio,
                    "burn_sub": self.ck_sub, "srt_out": self.ck_srt,
                    "loudnorm": self.ck_loud})
        m.set("res_canvas", self._canvas_idx())
        m.set("fps_proj", int(getattr(self.project, "fps", 25) or 25))
        m.set("custom_mbps", float(self._custom_mbps))
        m.qs.sync()

    # ---------------- 取值 ----------------
    def values(self) -> dict:
        job = self.cb_job.currentData()
        fmt = self._mode()
        return {
            "out": fmt,
            "gif_w": self.cb_gif_w.currentData(),
            "gif_fps": self.cb_gif_fps.currentData(),
            "frame": self._playhead,
            "name": self.ed_name.text().strip(),
            "out_dir": self.ed_dir.text().strip(),
            "job": job,
            "crf": None,                        # 面板走平均码率，CRF 只留给菜单快捷导出
            "vbitrate": self._rate_mbps(),
            "abitrate": self.cb_a.currentData(),
            "gop": self.cb_g.currentData(),
            "canvas": RES[self.cb_res.currentData()][0],
            "fps": self.cb_fps.currentData(),
            "container": self.cb_ctn.currentData(),
            "audio_fmt": None if fmt in ("video", "gif", "cover") else fmt,
            "asr": self.cb_asr.currentData(),
            "ach": self.cb_ach.currentData(),
            "audio_on": bool(self.ck_audio.isChecked()),
            "burn_sub": bool(self.ck_sub.isChecked()),
            "loudnorm": bool(self.ck_loud.isChecked()),
            "srt_out": bool(self.ck_srt.isChecked() and self.ck_srt.isEnabled()),
            "range_mode": self.cb_range.currentData(),
        }
