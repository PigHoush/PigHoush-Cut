"""右栏检查器 · 属性页

选中时间轴片段 → 回填真实参数；未选中全部「—」。
可写参数：缩放 / 旋转 / 音量 / 字幕上下位置。拖动中只改模型不压栈，松手才记一条 SetParam。
字幕（T1）额外给一个文本框 —— T1 片段的 name 就是台词，改字走 SetName 命令。
"""
from __future__ import annotations

import copy
import shutil
from pathlib import Path

from PySide6.QtCore import QEvent, QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (QBrush, QColor, QConicalGradient, QFontDatabase, QFontMetrics,
                          QLinearGradient, QPainter, QPainterPath, QPen, QRadialGradient)
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QFileDialog, QFrame,
                               QGridLayout,
                               QHBoxLayout, QInputDialog, QLabel, QLineEdit, QMessageBox,
                               QPushButton, QSlider, QStackedWidget, QStyle, QToolButton,
                               QVBoxLayout, QWidget)

from ..model.project import (BLEND_CHOICES, CHROMA_DEFAULT, FX_NAMES, get_ui_fps, SPEED_PRESETS,
                             VOICE_PRESETS,
                             XFADE_NAMES, Clip, fmt_tc)
from ..model.style_presets import StylePresetStore, apply_style, capture_style
from ..engine.tts import SPEEDS as TTS_SPEEDS, voices as tts_voices
from ..engine import stickers as stk
from ..engine import wordart as wa
from ..engine import wordanim as wan
from ..engine import bodywarp as _bw
from ..engine.compositor import bloom_degrade_reason

LAB_W = 44
from .palette import P
from .num_field import NumField          # v0.8.25 数字可拖可敲算式
from .speed_curve import SpeedCurve, preset_icon
from .scopes import MODES as SC_MODES, ScopeView
from ..roots import ROOT  # noqa: E402  —— 打包后根目录由 exe 位置决定
KIND_TAG = {"caption": "T1", "overlay": "V2", "video": "V1", "voice": "A1",
            "bgm": "A2", "adjust": "全局"}
# v0.7.67 视频防抖档位（与 engine/stab.PRESETS 对齐，裁切量写在标签上）
STAB_PRESETS = [("light", "轻微 · 裁切 2%"),
                ("medium", "标准 · 裁切 5%"),
                ("strong", "强力 · 裁切 9%")]
# v0.7.93 区域防抖：滑杆 attr → 矩形键；默认框（居中 60% 宽 × 70% 高）
_STAB_R_KEYS = {"stab_rx": "x", "stab_ry": "y", "stab_rw": "w", "stab_rh": "h"}
DEFAULT_STAB_REGION = {"x": 0.20, "y": 0.15, "w": 0.60, "h": 0.70}

# 可写参数：属性名 → (下限, 上限, 显示格式)
PARAMS = {
    "scale": (0.5, 3.0, lambda v: f"{int(round(v * 100))}%"),
    "rot": (-180.0, 180.0, lambda v: f"{v:g}°"),
    "gain": (-24.0, 24.0, lambda v: "0 dB" if abs(v) < 0.5 else f"{v:+.0f} dB"),
    # v0.7.40 工程主音量（所有轨道混音后再统一加减）
    "master_db": (-24.0, 12.0, lambda v: "0 dB" if abs(v) < 0.5 else f"{v:+.0f} dB"),
    "x": (-960.0, 960.0, lambda v: "0 px" if abs(v) < 0.5 else f"{v:+.0f} px"),
    "y": (-300.0, 300.0, lambda v: "0 px" if abs(v) < 0.5 else f"{v:+.0f} px"),
    # v0.7.93 区域防抖：框的左 / 上 / 宽 / 高（百分比，0~100）
    "stab_rx": (0.0, 85.0, lambda v: f"{v:.0f}%"),
    "stab_ry": (0.0, 85.0, lambda v: f"{v:.0f}%"),
    "stab_rw": (10.0, 100.0, lambda v: f"{v:.0f}%"),
    "stab_rh": (10.0, 100.0, lambda v: f"{v:.0f}%"),
    # 调色页
    "brightness": (-100.0, 100.0, lambda v: "0" if abs(v) < 0.5 else f"{v:+.0f}"),
    "contrast": (0.5, 1.5, lambda v: f"{v:.2f}"),
    "saturation": (0.0, 2.0, lambda v: f"{v:.2f}"),
    "temp": (-100.0, 100.0, lambda v: "中性 6500K" if abs(v) < 0.5 else f"{6500 + int(v) * 35}K"),
    # v0.7.1 调色补齐：色调（绿-品红）/ 锐化 / 曝光（gamma）
    "tint": (-100.0, 100.0, lambda v: "中性" if abs(v) < 0.5 else
             ("偏绿 %+.0f" % v if v > 0 else "偏品红 %+.0f" % v)),
    "sharp": (0.0, 100.0, lambda v: "关" if v < 0.5 else f"{v:.0f}"),
    "gamma": (0.5, 2.0, lambda v: "1.00" if abs(v - 1.0) < 0.005 else f"{v:.2f}"),
    # v0.7.41 HSL 三件套（色相走色轮，饱和度 / 明度 ±100）
    "hue": (-180.0, 180.0, lambda v: "0°" if abs(v) < 0.5 else f"{v:+.0f}°"),
    "hsl_sat": (-100.0, 100.0, lambda v: "0" if abs(v) < 0.5 else f"{v:+.0f}"),
    "hsl_light": (-100.0, 100.0, lambda v: "0" if abs(v) < 0.5 else f"{v:+.0f}"),
    # 音频页（淡入淡出按帧，0~50 帧 = 0~2s）
    "fade_in": (0.0, 50.0, lambda v: "关" if v < 1 else f"{v / get_ui_fps():.2f}s"),
    "fade_out": (0.0, 50.0, lambda v: "关" if v < 1 else f"{v / get_ui_fps():.2f}s"),
    # v0.7.10 降噪（0=关，其余按强度百分比显示）
    # v0.7.81 美颜三件套（0 = 关，0~100 连续强度，整段生效不打关键帧）
    "beauty_smooth": (0.0, 100.0, lambda v: "关" if v < 0.5 else f"{v:.0f}"),
    "beauty_whiten": (0.0, 100.0, lambda v: "关" if v < 0.5 else f"{v:.0f}"),
    "beauty_rosy": (0.0, 100.0, lambda v: "关" if v < 0.5 else f"{v:.0f}"),
    # v0.7.89 美体（0 = 关，0~100 连续强度；腰线是相对画面的高度）
    "body_slim": (0.0, 100.0, lambda v: "关" if v < 0.5 else f"{v:.0f}"),
    "body_eye": (0.0, 100.0, lambda v: "关" if v < 0.5 else f"{v:.0f}"),
    "body_leg": (0.0, 100.0, lambda v: "关" if v < 0.5 else f"{v:.0f}"),
    "body_leg_y": (0.30, 0.90, lambda v: f"{v * 100:.0f}%"),
    "denoise": (0.0, 100.0, lambda v: "关" if v < 1 else f"{v:.0f}%"),
    "pitch": (-12.0, 12.0, lambda v: "原声" if abs(v) < 0.5 else f"{v:+.0f} 半音"),
    # v0.7.62 声像：-1 全左 / 0 居中 / +1 全右（只衰减对侧声道）
    "pan": (-1.0, 1.0, lambda v: "居中" if abs(v) < 0.005 else
            (f"右 {v * 100:.0f}" if v > 0 else f"左 {-v * 100:.0f}")),
    # 蒙版（v0.7.0）：位置/尺寸是相对画面的 0~1，羽化相对短边
    "mask_x": (0.0, 1.0, lambda v: f"{v * 100:.0f}%"),
    "mask_y": (0.0, 1.0, lambda v: f"{v * 100:.0f}%"),
    "mask_w": (0.05, 1.0, lambda v: f"{v * 100:.0f}%"),
    "mask_h": (0.05, 1.0, lambda v: f"{v * 100:.0f}%"),
    "mask_feather": (0.0, 0.5, lambda v: "硬边" if v < 0.005 else f"{v * 100:.0f}%"),
    "mask_rot": (-180.0, 180.0, lambda v: f"{v:.0f}°"),
    # v0.7.82 圆角矩形：半径按短边百分比（0 = 直角，50% = 胶囊）
    "mask_radius": (0.0, 0.5, lambda v: "直角" if v < 0.005 else f"{v * 100:.0f}%"),
    # v0.7.77 文字蒙版斜切（水平错切，±45° 之外字形会糊成一片）
    "mask_skew": (-45.0, 45.0, lambda v: "0°" if abs(v) < 0.5 else f"{v:+.0f}°"),
    # v0.7.90 文字蒙版字形逐点变形：弧化 / 波浪 / 波数 / 透视
    "mask_warp_arc": (-100.0, 100.0,
                      lambda v: "0" if abs(v) < 0.5 else f"{v:+.0f}"),
    "mask_warp_wave": (0.0, 100.0, lambda v: "关" if v < 0.5 else f"{v:.0f}"),
    "mask_warp_len": (1.0, 10.0, lambda v: f"{v:.1f}"),
    "mask_warp_persp": (-100.0, 100.0,
                        lambda v: "0" if abs(v) < 0.5 else f"{v:+.0f}"),
    # 画面裁剪（v0.7.19）：归一化 x/y/w/h
    "crop_x": (0.0, 1.0, lambda v: f"{v * 100:.0f}%"),
    "crop_y": (0.0, 1.0, lambda v: f"{v * 100:.0f}%"),
    "crop_w": (0.05, 1.0, lambda v: f"{v * 100:.0f}%"),
    "crop_h": (0.05, 1.0, lambda v: f"{v * 100:.0f}%"),
    # 贴纸描边（v0.7.42，以 512 画布为基准）
    "sticker_w": (0.0, 40.0, lambda v: "无" if v < 0.5 else f"{v:.0f} px"),
    # 花字描边（v0.7.43，以 120px 字号为基准）
    "wordart_w": (0.0, 30.0, lambda v: "无" if v < 0.5 else f"{v:.0f} px"),
    # 色度键（v0.7.40）：相似度 0~1、边缘融合 0~0.5（存 0~1 用一半）、溢色抑制 0~1
    "chroma_similarity": (0.01, 0.9, lambda v: f"{v:.2f}"),
    "chroma_blend": (0.0, 0.5, lambda v: f"{v:.2f}"),
    "chroma_spill": (0.0, 1.0, lambda v: "关" if v < 0.01 else f"{v:.2f}"),
    # v0.7.83 画中画描边 / 阴影（描边宽按输出像素，阴影偏移可负）
    "border_w": (0.0, 20.0, lambda v: "无" if v < 0.5 else f"{v:.0f} px"),
    "shadow_blur": (0.0, 50.0, lambda v: "硬边" if v < 0.5 else f"{v:.0f} px"),
    "shadow_dx": (-100.0, 100.0, lambda v: "0" if abs(v) < 0.5 else f"{v:+.0f}"),
    "shadow_dy": (-100.0, 100.0, lambda v: "0" if abs(v) < 0.5 else f"{v:+.0f}"),
    "shadow_opacity": (0.0, 100.0, lambda v: "关闭" if v < 0.5 else f"{v:.0f}%"),
}

# v0.7.98 双击滑杆回中性值（剪映同一手势：双击刻度条，参数回 0 / 1）。
# 只列「有中性值」的调色 / 音频 / 变换参数；蒙版、裁剪、防抖框这类是「摆在哪儿」
# 而不是「调多少」，没有中性值，双击不动作。
NEUTRAL = {
    "scale": 1.0, "rot": 0.0, "gain": 0.0, "master_db": 0.0, "x": 0.0, "y": 0.0,
    "brightness": 0.0, "contrast": 1.0, "saturation": 1.0,
    "temp": 0.0, "tint": 0.0, "sharp": 0.0, "gamma": 1.0,
    "hue": 0.0, "hsl_sat": 0.0, "hsl_light": 0.0,
    "beauty_smooth": 0.0, "beauty_whiten": 0.0, "beauty_rosy": 0.0,
    "body_slim": 0.0, "body_eye": 0.0, "body_leg": 0.0,
    "denoise": 0.0, "pitch": 0.0, "pan": 0.0,
    "fade_in": 0.0, "fade_out": 0.0,
    "chroma_similarity": 0.1, "chroma_blend": 0.0, "chroma_spill": 0.0,
    "border_w": 0.0, "shadow_blur": 0.0, "shadow_dx": 0.0, "shadow_dy": 0.0,
    "shadow_opacity": 0.0,
}

# v0.8.25 显示成百分比的参数：数字上写的 150 就是 150%，不是 1.5
# （否则双击输入时「屏幕上写着 150%，框里却要填 1.5」，跟剪映手感相反）
PERCENT_ATTRS = {"scale", "mask_x", "mask_y", "mask_w", "mask_h", "mask_feather",
                 "mask_radius", "crop_x", "crop_y", "crop_w", "crop_h", "body_leg_y",
                 "stab_rx", "stab_ry", "stab_rw", "stab_rh"}

# 蒙版缺省：铺满、居中、10% 羽化；圆角半径按短边 15%
MASK_DEFAULT = {"x": 0.5, "y": 0.5, "w": 0.9, "h": 0.9, "feather": 0.1,
                "rot": 0.0, "skew": 0.0, "radius": 0.15}
MASK_SHAPES = {"无": None, "矩形": "rect", "圆角矩形": "round", "椭圆": "ellipse",
               "线性": "linear", "钢笔": "poly", "文字": "text"}
MASK_SHAPE_NAMES = {v: k for k, v in MASK_SHAPES.items()}
# v0.7.64 可打关键帧的调色属性（与 model/project.py 的 KF_PROPS 调色段一致）
GRADE_KF_ATTRS = ("brightness", "contrast", "saturation", "temp", "tint",
                  "sharp", "gamma", "hue", "hsl_sat", "hsl_light")
# v0.7.68 智能构图的目标画布：keep = 不改工程画布，只按当前比例算 cover
REFRAME_RATIOS = [("跟随工程画布", "keep"), ("竖屏 9:16 · 1080×1920", "9:16"),
                  ("竖屏 4:5 · 1080×1350", "4:5"), ("方图 1:1 · 1080×1080", "1:1"),
                  ("横屏 16:9 · 1920×1080", "16:9")]
REFRAME_CANVAS = {"9:16": (1080, 1920), "4:5": (1080, 1350),
                  "1:1": (1080, 1080), "16:9": (1920, 1080)}


def _fix_region(r: dict) -> dict:
    """v0.7.93 区域矩形夹紧：左/上 ≤90%、宽/高 ≥10% 且不越界"""
    x = max(0.0, min(0.90, float(r.get("x", 0.0))))
    y = max(0.0, min(0.90, float(r.get("y", 0.0))))
    w = max(0.10, min(1.0 - x, float(r.get("w", 0.6))))
    h = max(0.10, min(1.0 - y, float(r.get("h", 0.7))))
    return {"x": round(x, 4), "y": round(y, 4), "w": round(w, 4), "h": round(h, 4)}


# v0.7.98：滑杆分辨率从 101 档提到 1001 档。
# 原来所有参数都挤在 0..100 整数档上，亮度一格 = 2、磨皮一格 = 1，
# 细调时「要么不动、要么跳一格」，和剪映那种能慢慢推的手感差很远。
# 现在内部按 0..1000 走，亮度一格 0.2、对比 0.001、磨皮 0.1。
SLIDER_STEPS = 1000


def _pct(attr: str, v: float) -> int:
    lo, hi, _ = PARAMS[attr]
    return int(round((v - lo) / (hi - lo) * SLIDER_STEPS))


def _value(attr: str, pct: int) -> float:
    lo, hi, _ = PARAMS[attr]
    return lo + (hi - lo) * (pct / float(SLIDER_STEPS))


def _fmt(attr: str, v: float) -> str:
    return PARAMS[attr][2](v)


def _name(text: str) -> QLabel:
    w = QLabel(text)
    w.setObjectName("ParamName")          # 颜色交给 qss，切主题自动跟着变
    w.setFixedWidth(LAB_W)
    return w


def _val(text: str = "—", width: int = 54, dim: bool = False) -> QLabel:
    w = QLabel(text)
    w.setObjectName("InspValDim" if dim else "InspVal")
    w.setFixedWidth(width)
    w.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
    return w


def _lut_kf_btn(label: str) -> QPushButton:
    """v0.7.78 LUT 类卡片的打点按钮（◇ = 本帧没帧 / ◆ = 本帧有帧）"""
    b = QPushButton("◇")
    b.setObjectName("GhostBtn")
    b.setFixedSize(26, 26)
    b.setCursor(Qt.PointingHandCursor)
    b.setToolTip(f"在播放头这一帧给「{label}」打 / 删快照关键帧")
    return b


# v0.7.53 七色分通道 HSL：通道键 / 中文名 / 色块色（与剪映 HSL 页一致）
HSL7_CH = (("red", "红", "#E5484D"), ("orange", "橙", "#F08A24"),
           ("yellow", "黄", "#E3C33C"), ("green", "绿", "#3FB36B"),
           ("cyan", "青", "#2FB8C6"), ("blue", "蓝", "#3D7BEA"),
           ("purple", "紫", "#9B5DE5"))
HSL7_NAMES = {k: n for k, n, _ in HSL7_CH}

# v0.7.55 三路色轮：键 / 中文名（与 app/engine/wheels.py 一致）
WH_KEYS = ("shadows", "mids", "highs")
WH_NAMES = {"shadows": "阴影", "mids": "中间调", "highs": "高光"}


class Row(QWidget):
    """名称 + 数值（+ 可选滑杆）。带 attr 的行是可写的。

    key=True 时名称和滑杆之间多一个菱形秒表按钮：琥珀=该属性已有关键帧。
    """

    def __init__(self, name: str, slider: bool = False, val_w: int = 54,
                 attr: str | None = None, key: bool = False, parent=None,
                 label_w: int = 0):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        # v0.9：上下各留 3px，参数行从 26 拉到 32 左右，和设计图的疏密对齐
        lay.setContentsMargins(0, 3, 0, 3)
        lay.setSpacing(8)
        nm = _name(name)
        if label_w:                      # v0.8.31：两列网格里给时间码腾宽度
            nm.setFixedWidth(label_w)
        lay.addWidget(nm)
        self.attr = attr
        self.key = None
        self.slider = None
        self.on_key = None       # callable(attr) —— 点菱形
        if slider:
            if key:
                self.key = QPushButton("◆")
                self.key.setFixedSize(16, 18)
                self.key.setCursor(Qt.PointingHandCursor)
                self.key.setToolTip("在当前帧打 / 删关键帧")
                self.key.clicked.connect(
                    lambda _=False: self.on_key(self.attr) if self.on_key else None)
                lay.addWidget(self.key)
            self.slider = QSlider(Qt.Horizontal)
            self.slider.setObjectName("InspSlider")
            self.slider.setRange(0, SLIDER_STEPS)     # v0.7.98：1001 档细调
            self.slider.setSingleStep(1)
            self.slider.setPageStep(25)
            self.slider.setEnabled(False)
            self.slider.installEventFilter(self)      # v0.7.98 双击回中性值
            lay.addWidget(self.slider, 1)
        else:
            lay.addStretch(1)
        # v0.8.25：可写参数的数字本身能拖、能双击敲算式（原来只是块只读文字）
        if attr in PARAMS:
            lo, hi, _f = PARAMS[attr]
            _unit = 100.0 if attr in PERCENT_ATTRS else 1.0
            self.val = NumField("—", val_w, fmt=_f, unit=_unit,
                                step=(hi - lo) / SLIDER_STEPS * _unit,
                                get=lambda: _value(self.attr, self.slider.value())
                                if self.slider is not None else 0.0,
                                put=self._type_value,
                                begin=lambda: self._press() if self.slider is not None else None,
                                end=lambda: self._release() if self.slider is not None else None,
                                active=lambda: self.slider is not None and self.slider.isEnabled())
        else:
            self.val = _val(width=val_w)
        lay.addWidget(self.val)

        self.on_live = None      # callable(attr, value) —— 拖动中
        self.on_commit = None    # callable(attr, before, after) —— 松手
        self.before_of = None    # callable(attr) -> 模型里的真值
        self._before = None
        if self.key is not None:
            self.set_kf_on(False)
        if self.slider is not None and attr:
            self.slider.sliderPressed.connect(self._press)
            self.slider.valueChanged.connect(self._move)
            self.slider.sliderReleased.connect(self._release)

    def set_kf_on(self, on: bool):
        """菱形颜色：琥珀=有关键帧，灰=没有"""
        if self.key is None:
            return
        col = "#F0A64A" if on else "#7C8798"
        self.key.setStyleSheet(
            "QPushButton{border:none;background:transparent;padding:0;"
            f"color:{col};font-size:13px;}}"
            "QPushButton:hover{color:#FFC15E;}")

    # ---- 滑杆交互 ----
    def eventFilter(self, obj, ev):
        """v0.7.98：双击滑杆回中性值（剪映同一手势），压一条撤销。"""
        if (obj is self.slider and ev.type() == QEvent.MouseButtonDblClick
                and self.attr in NEUTRAL and self.slider.isEnabled()):
            self.reset_to_neutral()
            return True
        return super().eventFilter(obj, ev)

    def reset_to_neutral(self):
        """回到中性值：拖动中也会先把 on_live 走一遍，画面跟着回来。"""
        if self.attr not in NEUTRAL:
            return
        self._press()
        self.slider.setValue(_pct(self.attr, NEUTRAL[self.attr]))   # 触发 _move
        self._release()

    def _press(self):
        # 必须取模型真值：滑杆只有 101 档，按 pct 反算会引入 0.005 级误差，
        # 撤销时就会跳到 0.995 这种脏数
        if self.before_of:
            self._before = self.before_of(self.attr)
        else:
            self._before = _value(self.attr, self.slider.value())

    def _move(self, pct: int):
        v = _value(self.attr, pct)
        self.val.setText(_fmt(self.attr, v))
        if self.on_live:
            self.on_live(self.attr, v)

    def _type_value(self, v: float):
        """v0.8.25：拖数字 / 敲算式进来的值 —— 夹到范围内再落到滑杆上。

        走 `slider.setValue()` 是为了复用 `_move`：画面实时跟、关键帧、撤销一条都不少；
        撤销的起止由 NumField 的 begin/end（`_press` / `_release`）包住，一次拖拽 = 一条撤销。
        """
        if self.slider is None or self.attr not in PARAMS:
            return
        lo, hi, _ = PARAMS[self.attr]
        v = max(lo, min(hi, float(v)))
        pct = _pct(self.attr, v)
        if pct != self.slider.value():
            self.slider.setValue(pct)          # 触发 _move → on_live
        else:
            self.val.setText(_fmt(self.attr, v))   # 值没动也要刷新显示（算式可能改了精度）

    def _release(self):
        v = _value(self.attr, self.slider.value())
        if self.on_commit and abs(v - self._before) > 1e-6:
            self.on_commit(self.attr, self._before, v)
        self.val.setText(_fmt(self.attr, v))

    # ---- 外部赋值 ----
    def set(self, text: str, pct: int | None = None, dim: bool = False):
        self.val.setText(text)
        self.val.setObjectName("InspValDim" if dim else "InspVal")
        self.val.style().unpolish(self.val)
        self.val.style().polish(self.val)
        if self.slider is not None:
            self.slider.blockSignals(True)
            if pct is not None:
                self.slider.setValue(max(0, min(SLIDER_STEPS, int(pct))))
            self.slider.blockSignals(False)

    def set_param(self, v: float, writable: bool):
        self.set(_fmt(self.attr, v), _pct(self.attr, v))
        if self.slider is not None:
            self.slider.setEnabled(writable)

    # ---- 0..100 语义的读写（v0.7.98）----
    # 内部档位是 0..SLIDER_STEPS，历史上外部脚本 / 测试都按 0..100 的百分比操作滑杆，
    # 直接 setValue(70) 现在只有 7%。这两个方法保留旧语义，避免调用方到处写 *10。
    def set_pct100(self, v: float) -> None:
        if self.slider is None:
            return
        v = max(0.0, min(100.0, float(v)))
        self.slider.setValue(int(round(v / 100.0 * SLIDER_STEPS)))

    def pct100(self) -> float:
        if self.slider is None:
            return 0.0
        return self.slider.value() / float(SLIDER_STEPS) * 100.0


def _wrap_row(name: str, w: QWidget) -> QWidget:
    """名称 + 任意控件的单行（下拉/勾选这类非滑杆控件用）"""
    box = QWidget()
    lay = QHBoxLayout(box)
    lay.setContentsMargins(0, 0, 0, 0)
    lay.setSpacing(8)
    lay.addWidget(_name(name))
    lay.addWidget(w, 1)
    return box


class PairRow(QWidget):
    """名称 + 两个紧挨的数值（位置 X / Y，只读）"""

    def __init__(self, name: str, parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        lay.addWidget(_name(name))
        lay.addStretch(1)
        self.a = _val(width=46)
        self.b = _val(width=46)
        lay.addWidget(self.a)
        lay.addWidget(self.b)

    def set(self, a: str, b: str, dim: bool = False):
        for w, txt in ((self.a, a), (self.b, b)):
            w.setText(txt)
            w.setObjectName("InspValDim" if dim else "InspVal")
            w.style().unpolish(w)
            w.style().polish(w)


class TextRow(QWidget):
    """字幕文本：单行输入，回车或失焦提交"""

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        self.edit = QLineEdit()
        self.edit.setObjectName("InspEdit")
        self.edit.setPlaceholderText("输入台词…")
        self.edit.setFixedHeight(26)
        lay.addWidget(self.edit, 1)
        self.edited = None            # callable(text)
        self.edit.returnPressed.connect(self._emit)
        self.edit.editingFinished.connect(self._emit)

    def _emit(self):
        if self.edited and self.edit.isEnabled():
            self.edited(self.edit.text())

    def set(self, text: str, editable: bool = True):
        self.edit.blockSignals(True)
        self.edit.setText(text)
        self.edit.blockSignals(False)
        self.edit.setEnabled(editable)


class XfadeRow(QWidget):
    """转场：类型下拉 + 时长滑杆。

    改转场时长不只是改一个数，它会把下一段提前、把整条时间线缩短，
    所以不能走 SetParam，必须走带涟漪的 SetTransition —— 松手才提交。
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        self.cb = QComboBox()
        self.cb.setObjectName("InspCombo")
        self.cb.setFixedWidth(126)   # v0.7.3 名字变长（擦除 · 左→右），104 会被省略号吃掉
        self.cb.addItem("无转场", "")
        for key, name in XFADE_NAMES.items():
            self.cb.addItem(name, key)
        lay.addWidget(self.cb)
        self.slider = QSlider(Qt.Horizontal)
        self.slider.setObjectName("InspSlider")
        self.slider.setRange(1, 50)
        self.slider.setEnabled(False)
        lay.addWidget(self.slider, 1)
        self.val = _val(width=44)
        lay.addWidget(self.val)

        self.on_change = None          # callable(kind, frames)
        self.cb.currentIndexChanged.connect(self._kind_changed)
        self.slider.sliderReleased.connect(self._dur_released)

    def _kind(self) -> str:
        return self.cb.currentData() or ""

    def _kind_changed(self, _idx: int):
        kind = self._kind()
        self.slider.setEnabled(bool(kind))
        frames = int(self.slider.value()) if kind else 0
        self._show(frames)
        if self.on_change:
            self.on_change(kind, frames)

    def _dur_released(self):
        kind = self._kind()
        if not kind:
            return
        frames = int(self.slider.value())
        self._show(frames)
        if self.on_change:
            self.on_change(kind, frames)

    def _show(self, frames: int):
        self.val.setText(f"{frames / get_ui_fps():.2f}s" if frames else "—")

    def set(self, kind: str, frames: int):
        self.cb.blockSignals(True)
        self.slider.blockSignals(True)
        idx = self.cb.findData(kind or "")
        self.cb.setCurrentIndex(idx if idx >= 0 else 0)
        self.slider.setValue(max(1, min(50, int(frames or 10))))
        self.cb.blockSignals(False)
        self.slider.blockSignals(False)
        self.slider.setEnabled(bool(kind))
        self._show(int(frames or 0))


TEXT_FONTS = [("", "跟随全局"), ("Microsoft YaHei", "微软雅黑"), ("SimHei", "黑体"),
              ("SimSun", "宋体"), ("KaiTi", "楷体"), ("FangSong", "仿宋")]
FONT_DIR = ROOT / "assets" / "fonts"
LUT_DIR = ROOT / "assets" / "luts"


class ColorBtn(QPushButton):
    """颜色小方块：点开取色器，文字显示 #RRGGBB"""

    def __init__(self, label: str, default: str, parent=None):
        super().__init__(parent)
        self._label = label
        self.setObjectName("ColorBtn")
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedHeight(24)
        self._hex = default
        self.set_color(default, emit=False)
        self.clicked.connect(self._pick)

    def set_color(self, hexv: str, emit: bool = True):
        self._hex = hexv if len(hexv.lstrip("#")) == 6 else self._hex
        fg = "#111" if _luma(self._hex) > 0.6 else "#fff"
        self.setText(f"{self._label} {self._hex.upper()}")
        # 注意：后半段是普通字符串，末尾的 } 只写一个。以前写成 "}}"，
        # 拼出来是 }} ，Qt 解析失败 → 整个样式被丢弃，颜色块全变透明底。
        self.setStyleSheet(
            f"QPushButton{{background:{self._hex};color:{fg};"
            "border:1px solid rgba(0,0,0,0.25);"
            "border-radius:12px;font-size:11px;padding:0 6px;text-align:left;}")
        if emit and self._on_pick:
            self._on_pick(self._label, self._hex)

    _on_pick = None

    def _pick(self):
        from PySide6.QtWidgets import QColorDialog
        from PySide6.QtGui import QColor
        c = QColorDialog.getColor(QColor(self._hex), self, f"选择{self._label}")
        if c.isValid():
            self.set_color(c.name())


def _luma(hexv: str) -> float:
    h = hexv.lstrip("#")
    if len(h) != 6:
        return 0.0
    r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    return (0.299 * r + 0.587 * g + 0.114 * b) / 255.0


class TextStylePanel(QWidget):
    """单条字幕 / 文字样式（v0.7.4）：字体 / 字号 / 字色 / 描边 / 粗斜下划线 / 阴影 / 字距 / 对齐。

    改动先落到 clip.text（拖动中即时可见），松手 / 切换时才把「改前整份快照」交给
    主窗压一条 SetTextStyle —— 一次拖动只留一条撤销。
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self._clip: Clip | None = None
        self._before: dict = {}
        self.on_change = None      # callable(clip, before, after)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)

        # 字体
        fw = QWidget()
        fh = QHBoxLayout(fw)
        fh.setContentsMargins(0, 0, 0, 0)
        fh.setSpacing(8)
        fh.addWidget(_name("字体"))
        self.font_box = QComboBox()
        self.font_box.setObjectName("InspCombo")
        for key, label in TEXT_FONTS:
            self.font_box.addItem(label, key)
        self.font_box.currentIndexChanged.connect(self._font_changed)
        fh.addWidget(self.font_box, 1)
        self.font_add = QPushButton("导入")
        self.font_add.setObjectName("GhostBtn")
        self.font_add.setFixedHeight(24)
        self.font_add.setToolTip("导入 .ttf/.otf 到 assets/fonts，随工程一起用")
        self.font_add.clicked.connect(self._import_font)
        fh.addWidget(self.font_add)
        lay.addWidget(fw)
        self._scan_fonts()

        # 字号 / 描边 / 阴影 / 字距（滑杆，松手提交）
        self._sl: dict[str, tuple[QSlider, QLabel]] = {}
        for key, label, lo, hi in (("size", "字号", 8, 160),
                                   ("outline", "描边", 0, 20),
                                   ("shadow", "阴影", 0, 12),
                                   ("spacing", "字距", -5, 20)):
            lay.addWidget(self._slider_row(key, label, lo, hi))

        # 字色 / 描边色
        cw = QWidget()
        ch = QHBoxLayout(cw)
        ch.setContentsMargins(0, 0, 0, 0)
        ch.setSpacing(8)
        self.c_color = ColorBtn("字色", "#FFFFFF")
        self.c_outline = ColorBtn("描边色", "#000000")
        self.c_color._on_pick = self._color_changed
        self.c_outline._on_pick = self._color_changed
        ch.addWidget(self.c_color, 1)
        ch.addWidget(self.c_outline, 1)
        lay.addWidget(cw)

        # 粗 / 斜 / 下划线
        tw = QWidget()
        th = QHBoxLayout(tw)
        th.setContentsMargins(0, 0, 0, 0)
        th.setSpacing(12)
        th.addWidget(_name("字形"))
        self.cb_bold = QCheckBox("加粗")
        self.cb_italic = QCheckBox("斜体")
        self.cb_under = QCheckBox("下划线")
        for cb, key in ((self.cb_bold, "bold"), (self.cb_italic, "italic"),
                        (self.cb_under, "underline")):
            cb.toggled.connect(lambda on, k=key: self._toggle_changed(k, on))
            th.addWidget(cb)
        th.addStretch(1)
        lay.addWidget(tw)

        # 对齐
        aw = QWidget()
        ah = QHBoxLayout(aw)
        ah.setContentsMargins(0, 0, 0, 0)
        ah.setSpacing(8)
        ah.addWidget(_name("对齐"))
        self.align_box = QComboBox()
        self.align_box.setObjectName("InspCombo")
        for key, label in (("left", "左对齐"), ("center", "居中"), ("right", "右对齐")):
            self.align_box.addItem(label, key)
        self.align_box.currentIndexChanged.connect(self._align_changed)
        ah.addWidget(self.align_box, 1)
        lay.addWidget(aw)

        # 入场动效 / 逐字高亮
        mw = QWidget()
        mh = QHBoxLayout(mw)
        mh.setContentsMargins(0, 0, 0, 0)
        mh.setSpacing(8)
        mh.addWidget(_name("入场"))
        self.anim_box = QComboBox()
        self.anim_box.setObjectName("InspCombo")
        for key, label in (("fade", "淡入"), ("pop", "弹入"), ("up", "上浮"),
                           ("none", "无")):
            self.anim_box.addItem(label, key)
        self.anim_box.currentIndexChanged.connect(self._anim_changed)
        mh.addWidget(self.anim_box, 1)
        self.karaoke_cb = QCheckBox("逐字高亮")
        self.karaoke_cb.toggled.connect(
            lambda on: self._toggle_cb("karaoke", on))
        mh.addWidget(self.karaoke_cb)
        lay.addWidget(mw)

        # 复位
        self.reset_btn = QPushButton("恢复跟随全局")
        self.reset_btn.setObjectName("GhostBtn")
        self.reset_btn.setFixedHeight(24)
        self.reset_btn.clicked.connect(self._reset)
        lay.addWidget(self.reset_btn)

    def _scan_fonts(self):
        """把 assets/fonts 里带进来的字体注册进下拉，重开工程也能选回。"""
        if not FONT_DIR.exists():
            return
        seen = {self.font_box.itemData(i) for i in range(self.font_box.count())}
        for p in sorted(FONT_DIR.iterdir()):
            if p.suffix.lower() not in (".ttf", ".otf", ".ttc"):
                continue
            fid = QFontDatabase.addApplicationFont(str(p))
            if fid < 0:
                continue
            for fam in QFontDatabase.applicationFontFamilies(fid):
                if fam and fam not in seen:
                    self.font_box.addItem(fam, fam)
                    seen.add(fam)

    def _import_font(self):
        exts = "字体 (*.ttf *.otf *.ttc)"
        path, _ = QFileDialog.getOpenFileName(self, "导入字体", str(FONT_DIR.parent),
                                             exts)
        if not path:
            return
        src = Path(path)
        FONT_DIR.mkdir(parents=True, exist_ok=True)
        dst = FONT_DIR / src.name
        if src.resolve() != dst.resolve():
            shutil.copy2(src, dst)
        fid = QFontDatabase.addApplicationFont(str(dst))
        fams = QFontDatabase.applicationFontFamilies(fid) if fid >= 0 else []
        fam = fams[0] if fams else dst.stem
        if self.font_box.findData(fam) < 0:
            self.font_box.addItem(fam, fam)
        self.font_box.setCurrentIndex(self.font_box.findData(fam))
        self._put("font", fam)
        self._commit()
        self.font_add.setToolTip(f"已导入 {dst.name} · 字体族 {fam}")

    def _slider_row(self, key: str, label: str, lo: int, hi: int) -> QWidget:
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(8)
        h.addWidget(_name(label))
        sl = QSlider(Qt.Horizontal)
        sl.setObjectName("InspSlider")
        sl.setRange(lo, hi)
        val = _val("—", width=52)
        h.addWidget(sl, 1)
        h.addWidget(val)
        self._sl[key] = (sl, val)
        sl.valueChanged.connect(lambda v, k=key: self._slider_moved(k, v))
        sl.sliderReleased.connect(lambda k=key: self._commit())
        return w

    # ---------- 回填 ----------
    def bind(self, clip: Clip):
        from ..engine.subtitles import STYLE_DEFAULT
        self._clip = clip
        tx = dict(getattr(clip, "text", None) or {})
        self._before = dict(tx)
        g = STYLE_DEFAULT
        size = int(tx.get("size") or g["size"])
        outline = int(tx.get("outline", g["outline"]))
        shadow = int(tx.get("shadow", 2))
        spacing = int(tx.get("spacing", 0))
        for key, v in (("size", size), ("outline", outline),
                       ("shadow", shadow), ("spacing", spacing)):
            sl, lab = self._sl[key]
            sl.blockSignals(True)
            sl.setValue(max(sl.minimum(), min(sl.maximum(), v)))
            sl.blockSignals(False)
            lab.setText(f"{v:.0f}px" if key in ("size", "outline") else f"{v}")
        self.font_box.blockSignals(True)
        idx = self.font_box.findData(str(tx.get("font") or ""))
        self.font_box.setCurrentIndex(idx if idx >= 0 else 0)
        self.font_box.blockSignals(False)
        self.align_box.blockSignals(True)
        ai = self.align_box.findData(str(tx.get("align") or "center"))
        self.align_box.setCurrentIndex(ai if ai >= 0 else 1)
        self.align_box.blockSignals(False)
        self.anim_box.blockSignals(True)
        ai = self.anim_box.findData(str(tx.get("anim") or "fade"))
        self.anim_box.setCurrentIndex(ai if ai >= 0 else 0)
        self.anim_box.blockSignals(False)
        self.karaoke_cb.blockSignals(True)
        self.karaoke_cb.setChecked(bool(tx.get("karaoke")))
        self.karaoke_cb.blockSignals(False)
        for cb, key in ((self.cb_bold, "bold"), (self.cb_italic, "italic"),
                        (self.cb_under, "underline")):
            cb.blockSignals(True)
            cb.setChecked(bool(tx.get(key)))
            cb.blockSignals(False)
        self.c_color.set_color(str(tx.get("color") or g["color"]), emit=False)
        self.c_outline.set_color(str(tx.get("outline_color") or g["outline_color"]),
                                 emit=False)

    def clear(self):
        self._clip = None
        self._before = {}

    # ---------- 改动 ----------
    def _put(self, key: str, value):
        if self._clip is None:
            return
        tx = dict(getattr(self._clip, "text", None) or {})
        tx[key] = value
        self._clip.text = tx

    def _slider_moved(self, key: str, v: int):
        self._put(key, int(v))
        lab = self._sl[key][1]
        lab.setText(f"{int(v):.0f}px" if key in ("size", "outline") else f"{int(v)}")

    def _font_changed(self, _i):
        key = self.font_box.currentData() or ""
        self._put("font", key)
        self._commit()

    def _align_changed(self, _i):
        self._put("align", self.align_box.currentData() or "center")
        self._commit()

    def _anim_changed(self, _i):
        self._put("anim", self.anim_box.currentData() or "fade")
        self._commit()

    def _toggle_cb(self, key: str, on: bool):
        self._put(key, bool(on))
        self._commit()

    def _toggle_changed(self, key: str, on: bool):
        self._put(key, bool(on))
        self._commit()

    def _color_changed(self, label: str, hexv: str):
        self._put("color" if label == "字色" else "outline_color", hexv)
        self._commit()

    def _reset(self):
        if self._clip is None:
            return
        self._clip.text = {}
        self._before = dict(self._before)
        self._commit()
        self.bind(self._clip)

    def _commit(self):
        if self._clip is None or not self.on_change:
            return
        after = dict(getattr(self._clip, "text", None) or {})
        if after == self._before:
            return
        self.on_change(self._clip, dict(self._before), after)
        self._before = dict(after)


class Card(QWidget):
    """带分组标题的检查器分区"""

    def __init__(self, title: str, rows: list[QWidget], parent=None):
        super().__init__(parent)
        self.setObjectName("InspectorSection")
        lay = QVBoxLayout(self)
        # v0.8.36：右边留 24 而不是 14。右栏是 QScrollArea，竖向滚动条一出现就吃掉
        # 8px（实测视口 278 而内容宽 300），参数值「0 px」的尾巴正好被切在可视区外。
        # 卡片右内边距补 10px，把数值挪进可视区，顺便不再贴着滚动条。
        lay.setContentsMargins(14, 12, 24, 12)
        lay.setSpacing(8)
        self.title = QLabel(title)
        self.title.setObjectName("SectionTitle")
        lay.addWidget(self.title)
        for r in rows:
            lay.addWidget(r)
        self._rows = rows

    def set_title(self, text: str):
        fm = QFontMetrics(self.title.font())
        self.title.setText(fm.elidedText(text, Qt.ElideRight, 286))
        self.title.setToolTip(text)


class _PageStack(QStackedWidget):
    """v0.8.31：高度只跟"当前这一页"走

    QStackedWidget 默认的 sizeHint / minimumSizeHint 取所有页里最大的那个 ——
    属性页塞进滚动区以后，「效果」页 6 张卡把整个栈撑到 1200 多，于是站在
    「基础」页也能滚一大截空白。这里改成只问当前页要高度。
    """

    def sizeHint(self):
        w = self.currentWidget()
        return w.sizeHint() if w is not None else super().sizeHint()

    def minimumSizeHint(self):
        w = self.currentWidget()
        return w.minimumSizeHint() if w is not None else super().minimumSizeHint()


class Inspector(QWidget):
    """属性页全部内容"""

    matteRequested = Signal(object)        # 生成智能抠像（clip）
    matteRemoveRequested = Signal(object)  # 移除抠像缓存（clip）
    trackGuideRequested = Signal(object)   # 提示用户 Ctrl+单击预览选跟踪点
    multicamSyncRequested = Signal(object) # v0.7.23 按音频波形同步机位
    multicamGridRequested = Signal(object) # v0.7.67 多机位宫格预览（clip）
    stabRequested = Signal(object, str)    # v0.7.67 视频防抖：clip, 档位
    stabRegionChanged = Signal(object, object, object)   # v0.7.93 clip, before, after
    stabRegionEditRequested = Signal(object, bool)       # v0.7.94 clip, 是否进入画面拖框
    stabAutoFitRequested = Signal(object)                # v0.7.95 clip, 自动识别主体
    stabRemoveRequested = Signal(object)   # 移除防抖缓存（clip）
    reframeDetectRequested = Signal(object)          # v0.7.68 智能构图：检测主体
    reframeApplyRequested = Signal(object, str, bool)  # clip, 画布比例码, 是否跟随 Y
    reframeClearRequested = Signal(object)           # 清除智能构图（还原 scale / x / y）
    maskEditToggled = Signal(object, bool) # v0.7.51 钢笔蒙版：片段, 是否进入画点模式
    maskShapeKf = Signal(object, str)      # v0.7.75 形状关键帧：片段, add / del / clear
    maskSmoothToggled = Signal(bool)       # v0.7.68 钢笔曲线段：预览切平滑/折线
    # v0.8.32：内层页签条不再自己显示，改由右栏那一排统一管（8 个按钮变 7 个）。
    # 哪一页「一张卡都不显示」就在这里告诉外面，让外面的按钮跟着置灰。
    pagesEnabledChanged = Signal(list)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("RightPanel")
        self._clip: Clip | None = None
        self._undo_push = None      # callable(clip, attr, before, after)
        self._live_hook = None      # callable(clip, attr, value) —— 拖动中实时给预览
        self._name_push = None      # callable(clip, before, after) —— 改字幕文本
        self._xfade_push = None     # callable(clip, kind, frames) —— 改转场
        self._kf_push = None        # callable(clip, attr, before_curve, after_curve)
        self._ease_push = None      # callable(clip, before_mode, after_mode)
        self._fx_stack_push = None  # callable(clip, before_list, after_list)
        self._mask_push = None      # callable(clip, before_mask, after_mask)
        self._crop_push = None      # callable(clip, before_crop, after_crop)
        self._duck_push = None      # callable(clip, before_bool, after_bool)
        self._blend_push = None     # callable(clip, before_str, after_str)
        self._mc_push = None        # callable(clip, before_idx, after_idx)
        self._interp_push = None    # callable(clip, before_bool, after_bool)
        self._chroma_push = None    # callable(clip, before_dict, after_dict)
        self._wordart_anim_push = None  # callable(clip, b_kf, a_kf, b_spec, a_spec)
        self._playhead = 0          # 当前播放头帧（打关键帧要用）
        self._kf_rows: dict[str, Row] = {}

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        # v0.8.30：内容自然宽 294px，右栏被拖到 300 时视口只剩 292 —— 差 2px，
        # 卡片被压掉右边一截（滑块末端 / 数值框边框发虚）。给一个下限，
        # 让 QSplitter 拖不到「压坏内容」的宽度。
        self.setMinimumWidth(300)

        self.sel_bar = QLabel("未选中片段")
        self.sel_bar.setObjectName("InspSel")
        self.sel_bar.setContentsMargins(14, 10, 14, 2)
        self.sel_bar.setTextInteractionFlags(Qt.NoTextInteraction)
        lay.addWidget(self.sel_bar)

        self.t_text = TextRow()
        self.t_text.edited = self._name_edited
        self.t_y = Row("上下", slider=True, attr="y")
        # v0.7.92 说话人（0 = 未标注）：菜单「字幕说话人分离」自动标，这里可手改
        self.sp_box = QComboBox()
        self.sp_box.setObjectName("InspCombo")
        self.sp_box.addItem("未标注", 0)
        for _i in range(1, 5):
            self.sp_box.addItem(f"说话人{_i}", _i)
        self.sp_box.currentIndexChanged.connect(self._speaker_changed)
        self.caption_card = Card("字幕", [self.t_text, self.t_y,
                                          _wrap_row("说话人", self.sp_box)])
        self.caption_card.setVisible(False)
        lay.addWidget(self.caption_card)
        # v0.7.4 单条字幕样式面板（只对字幕/文字片段显示）
        self.text_panel = TextStylePanel()
        self.text_card = Card("字幕样式", [self.text_panel])
        self.text_card.setVisible(False)
        lay.addWidget(self.text_card)

        # ---- v0.7.11 文本朗读（P2 #18）：系统语音离线合成，落到 A1 ----
        self.on_speak = None       # callable(clip, voice, speed)
        self._voices_filled = False
        self.tts_voice = QComboBox()
        self.tts_voice.setObjectName("InspCombo")
        self.tts_voice.addItem("（读取系统语音…）")
        self.tts_speed = QComboBox()
        self.tts_speed.setObjectName("InspCombo")
        for label, val in TTS_SPEEDS:
            self.tts_speed.addItem(label, val)
        self.tts_speed.setCurrentIndex(max(0, self.tts_speed.findData(1.0)))
        self.tts_btn = QPushButton("朗读这段 → A1")
        self.tts_btn.setObjectName("PrimaryBtn")
        self.tts_btn.setFixedHeight(28)
        self.tts_btn.clicked.connect(self._speak_clicked)
        vw = _wrap_row("声音", self.tts_voice)
        sw = _wrap_row("语速", self.tts_speed)
        self.tts_card = Card("文本朗读", [vw, sw, self.tts_btn])
        self.tts_card.setVisible(False)
        lay.addWidget(self.tts_card)

        self.t_pos = PairRow("位置")
        self.t_x = Row("X", slider=True, attr="x", key=True)
        self.t_y2 = Row("Y", slider=True, attr="y", key=True)
        self.t_scale = Row("缩放", slider=True, attr="scale", key=True)
        self.t_rot = Row("旋转", slider=True, attr="rot", key=True)
        self.t_speed = Row("速度", val_w=92)
        # v0.7.9 变速曲线：预设下拉（原速 / 快慢 / 蒙太奇 / 英雄时刻 / 子弹时间 / 跳接）
        self.speed_box = QComboBox()
        self.speed_box.setObjectName("InspCombo")
        self.speed_box.addItems([p[0] for p in SPEED_PRESETS] + ["自定义"])
        self.speed_box.currentTextChanged.connect(self._speed_changed)
        self._speed_push = None
        speed_w = QWidget()
        speed_h = QHBoxLayout(speed_w)
        speed_h.setContentsMargins(0, 0, 0, 0)
        speed_h.setSpacing(10)
        speed_h.addWidget(_name("变速"))
        speed_h.addWidget(self.speed_box, 1)
        # v0.7.86 预设曲线缩略图：一排小按钮，点一下直接应用（剪映的曲线预设条）
        self._preset_btns = []
        preset_row = QWidget()
        preset_h = QHBoxLayout(preset_row)
        preset_h.setContentsMargins(0, 0, 0, 0)
        preset_h.setSpacing(4)
        for _pn, _pp, _pf in SPEED_PRESETS:
            _b = QToolButton()
            _b.setObjectName("GhostBtn")
            _b.setCheckable(True)
            _b.setAutoExclusive(False)
            _b.setIcon(preset_icon(_pp, _pf))
            _b.setIconSize(QSize(34, 20))
            _b.setFixedSize(QSize(42, 26))
            _b.setToolTip(_pn)
            _b.clicked.connect(lambda _=False, n=_pn: self._speed_changed(n))
            preset_h.addWidget(_b)
            self._preset_btns.append((_pn, _b))
        preset_h.addStretch(1)
        # v0.7.40：曲线变速编辑器 —— 选「自定义」时展开，拖动控制点改速度
        self.speed_curve = SpeedCurve(self)
        self.speed_curve.setVisible(False)
        self.speed_curve.live.connect(self._curve_live)
        self.speed_curve.committed.connect(self._curve_commit)
        speed_col = QWidget()
        speed_v = QVBoxLayout(speed_col)
        speed_v.setContentsMargins(0, 0, 0, 0)
        speed_v.setSpacing(6)
        speed_v.addWidget(speed_w)
        speed_v.addWidget(self.t_speed)      # 实际速度读数（曲线变速时显示均速）
        speed_v.addWidget(preset_row)
        speed_v.addWidget(self.speed_curve)
        self.t_gain = Row("音量", slider=True, attr="gain", key=True)
        self.duck_cb = QCheckBox("BGM 自动闪避（对白区间压低）")
        self.duck_cb.setObjectName("InspCheck")
        self.duck_cb.toggled.connect(self._duck_toggled)
        self.t_blend = Row("不透明度", val_w=140)
        # ---- v0.7.2 混合模式：V2 的下拉，选中后压一条 SetBlend ----
        self.blend_box = QComboBox()
        self.blend_box.setObjectName("InspCombo")
        self.blend_box.addItems(BLEND_CHOICES)
        self.blend_box.currentTextChanged.connect(self._blend_changed)
        blend_w = QWidget()
        blend_h = QHBoxLayout(blend_w)
        blend_h.setContentsMargins(0, 0, 0, 0)
        blend_h.setSpacing(10)
        blend_h.addWidget(_name("模式"))
        blend_h.addWidget(self.blend_box, 1)
        self.ease_box = QComboBox()
        self.ease_box.setObjectName("InspCombo")
        for name, code in (("线性", "linear"), ("缓入", "in"),
                           ("缓出", "out"), ("缓入缓出", "inout")):
            self.ease_box.addItem(name, code)
        self.ease_box.currentIndexChanged.connect(self._kf_ease_changed)
        self.ease_row = _wrap_row("缓动", self.ease_box)
        # v0.8.32：「位置 0 X / 0 Y」那一行和下面的 X / Y 滑块说的是同一个数
        # （滑块右侧本来就写着 px），两行摆着只是重复；去掉这一行，基础页再省 26 px。
        self.transform = Card("变换", [self.t_x, self.t_y2,
                                       self.t_scale, self.t_rot, self.ease_row])
        lay.addWidget(self.transform)

        # ---- v0.7.83 画中画描边 / 阴影（对应剪映「基础」里的边框两项）----
        # 都是从片段自身的 alpha 做形态学：圆角、钢笔、椭圆、抠像后的轮廓都能跟着，
        # 所以这里不需要再给一套几何参数。整段静态，没有菱形。
        self.eg_on = QCheckBox("描边")
        self.eg_on.setObjectName("InspCheck")
        self.eg_on.toggled.connect(self._edge_toggled)
        self.eg_w = Row("粗细", slider=True, attr="border_w", key=False)
        self.eg_color = ColorBtn("颜色", "#FFFFFF")
        self.eg_color._on_pick = lambda _l, h: self._edge_color_changed("border_color", h)
        self.sd_on = QCheckBox("阴影")
        self.sd_on.setObjectName("InspCheck")
        self.sd_on.toggled.connect(self._edge_toggled)
        self.sd_blur = Row("模糊", slider=True, attr="shadow_blur", key=False)
        self.sd_dx = Row("偏移 X", slider=True, attr="shadow_dx", key=False)
        self.sd_dy = Row("偏移 Y", slider=True, attr="shadow_dy", key=False)
        self.sd_op = Row("不透明度", slider=True, attr="shadow_opacity", key=False)
        self.sd_color = ColorBtn("颜色", "#000000")
        self.sd_color._on_pick = lambda _l, h: self._edge_color_changed("shadow_color", h)
        edge_hint = QLabel("描边 / 阴影都长在画面外侧，只影响画中画；"
                           "主轨道满屏片段看不到，缩小后才有")
        edge_hint.setObjectName("InspHint")
        edge_hint.setWordWrap(True)
        self.edge_card = Card("边框 / 阴影", [self.eg_on, self.eg_w, self.eg_color,
                                            self.sd_on, self.sd_blur, self.sd_dx,
                                            self.sd_dy, self.sd_op, self.sd_color,
                                            edge_hint])
        lay.addWidget(self.edge_card)
        self.edge_card.setVisible(False)
        for _r in (self.eg_w, self.sd_blur, self.sd_dx, self.sd_dy, self.sd_op):
            _r.before_of = self._edge_before
            _r.on_live = self._live
            _r.on_commit = self._commit

        # ---- v0.7.16 多机位：下拉切机位，父片段位置/时长不动 ----
        self.mc_angle = QComboBox()
        self.mc_angle.setObjectName("InspCombo")
        self.mc_angle.currentIndexChanged.connect(self._mc_changed)
        self.mc_note = QLabel("切机位只换源，位置与时长保持")
        self.mc_note.setObjectName("InspHint")
        self.mc_note.setWordWrap(True)
        self.mc_sync = QPushButton("按音频波形同步")
        self.mc_sync.setObjectName("ExportBtn")
        self.mc_sync.setToolTip("分析各机位音轨的幅度包络，按互相关偏移重算入点，\n"
                                "并把父片段裁到所有机位都还有画面的公共长度。")
        self.mc_sync.clicked.connect(self._mc_sync_clicked)
        self.mc_sync_note = QLabel("同一场声音的不同机位，可自动对齐到同一帧")
        self.mc_sync_note.setObjectName("InspHint")
        self.mc_sync_note.setWordWrap(True)
        mc_w = _wrap_row("机位", self.mc_angle)
        self.mc_grid = QPushButton("宫格预览…")
        self.mc_grid.setObjectName("ExportBtn")
        self.mc_grid.setToolTip("按播放头给每个机位抓一帧，点格子直接切机位")
        self.mc_grid.clicked.connect(
            lambda _=False: self.multicamGridRequested.emit(self._clip))
        self.mc_card = Card("多机位", [mc_w, self.mc_grid, self.mc_sync,
                                       self.mc_note, self.mc_sync_note])
        self.mc_card.setVisible(False)
        lay.addWidget(self.mc_card)

        # ---- v0.7.18 智能抠像 / 补帧 / 跟踪 ----
        self.matte_btn = QPushButton("智能抠像")
        self.matte_btn.clicked.connect(self._matte_clicked)
        self.track_btn = QPushButton("跟踪：Ctrl+单击预览选点")
        self.track_btn.clicked.connect(
            lambda _=False: self.trackGuideRequested.emit(self._clip))
        # ---- v0.7.67 视频防抖：三档分段按钮（轻微 / 标准 / 强力）----
        self.stab_seg = QButtonGroup(self)
        self.stab_seg.setExclusive(True)
        seg_w = QWidget()
        seg_h = QHBoxLayout(seg_w)
        seg_h.setContentsMargins(0, 0, 0, 0)
        seg_h.setSpacing(6)
        for code, label in STAB_PRESETS:
            b = QPushButton(label.split(" · ")[0])
            b.setObjectName("GhostBtn")
            b.setCheckable(True)
            b.setFixedHeight(26)
            b.setProperty("stabCode", code)
            b.setToolTip(label)
            self.stab_seg.addButton(b)
            seg_h.addWidget(b, 1)
            if code == "medium":
                b.setChecked(True)
        self.stab_btn = QPushButton("应用视频防抖")
        self.stab_btn.clicked.connect(self._stab_clicked)
        self.stab_remove = QPushButton("移除防抖")
        self.stab_remove.setObjectName("GhostBtn")
        self.stab_remove.setFixedHeight(26)
        self.stab_remove.clicked.connect(self._stab_remove_clicked)
        self.stab_remove.setVisible(False)
        self.stab_state = QLabel("未防抖 · 两遍分析，长片按秒数等")
        self.stab_state.setObjectName("InspHint")
        self.stab_state.setWordWrap(True)
        stab_row = seg_w
        self.stab_seg_w = seg_w
        stab_btns = QWidget()
        sb = QHBoxLayout(stab_btns)
        sb.setContentsMargins(0, 0, 0, 0)
        sb.setSpacing(8)
        sb.addWidget(self.stab_btn, 1)
        sb.addWidget(self.stab_remove)
        self.stab_title = QLabel("视频防抖")
        self.stab_title.setObjectName("InspHint")
        # ---- v0.7.93 区域防抖：只稳框内主体（勾选后四个滑杆可调）----
        self.stab_region_cb = QCheckBox("区域防抖（只稳框内主体）")
        self.stab_region_cb.setToolTip(
            "框内主体被稳住，框外跟着主体一起移动 —— 和剪映的「区域防抖」一致。\n"
            "默认居中 60%×70%，改完要重新点「应用视频防抖」才生效。")
        self.stab_region_cb.toggled.connect(self._stab_region_toggled)
        self.sr_x = Row("左", slider=True, attr="stab_rx")
        self.sr_y = Row("上", slider=True, attr="stab_ry")
        self.sr_w = Row("宽", slider=True, attr="stab_rw")
        self.sr_h = Row("高", slider=True, attr="stab_rh")
        self.stab_region_rows = (self.sr_x, self.sr_y, self.sr_w, self.sr_h)
        for _r in self.stab_region_rows:
            _r.on_live = self._stab_region_live
            _r.on_commit = self._stab_region_commit
            _r.before_of = self._stab_region_before
            _r.set_param(DEFAULT_STAB_REGION[_STAB_R_KEYS[_r.attr]] * 100.0, False)
        self.stab_region_box = QWidget()
        _rb = QVBoxLayout(self.stab_region_box)
        _rb.setContentsMargins(0, 0, 0, 0)
        _rb.setSpacing(4)
        _rb.addWidget(self.stab_region_cb)
        for _r in self.stab_region_rows:
            _rb.addWidget(_r)
        # v0.7.94 在预览画面上直接拖框
        self.sr_edit = QPushButton("在画面上调整区域")
        self.sr_edit.setObjectName("GhostBtn")
        self.sr_edit.setCheckable(True)
        self.sr_edit.setToolTip("在预览画面里拖框：拖四角改大小、拖框内移动；再点一次结束")
        self.sr_edit.toggled.connect(self._stab_edit_toggled)
        # v0.7.95 吸到主体：本地检测直接给一个框
        self.sr_fit = QPushButton("自动识别主体")
        self.sr_fit.setObjectName("GhostBtn")
        self.sr_fit.setToolTip(
            "本地识别人脸 / 肤色 / 运动，直接框住主体（不需要联网、不装模型）。\n"
            "识别的是播放头这一帧，结果还会写进左 / 上 / 宽 / 高四根滑杆。")
        self.sr_fit.clicked.connect(self._stab_fit_clicked)
        _rb.addWidget(self.sr_fit)
        _rb.addWidget(self.sr_edit)
        self.stab_region_box.setVisible(False)
        # ---- v0.7.68 智能构图：横屏素材一键竖屏 + 主体跟随 ----
        self.rf_ratio = QComboBox()
        self.rf_ratio.setObjectName("InspCombo")
        for name, code in REFRAME_RATIOS:
            self.rf_ratio.addItem(name, code)
        rf_row = _wrap_row("画布", self.rf_ratio)
        self.rf_follow_y = QCheckBox("同时跟随上下")
        self.rf_follow_y.setToolTip("只跟水平时纵向保持居中；主体上下起伏明显时再打开")
        self.rf_detect = QPushButton("检测主体")
        self.rf_detect.setObjectName("GhostBtn")
        self.rf_detect.setFixedHeight(26)
        self.rf_detect.setToolTip("按肤色 / 运动猜主体位置（不打准可在预览里 Ctrl+单击改点）")
        self.rf_detect.clicked.connect(
            lambda _=False: self.reframeDetectRequested.emit(self._clip))
        self.rf_apply = QPushButton("生成智能构图")
        self.rf_apply.clicked.connect(
            lambda _=False: self.reframeApplyRequested.emit(
                self._clip, str(self.rf_ratio.currentData() or "keep"),
                bool(self.rf_follow_y.isChecked())))
        self.rf_clear = QPushButton("清除构图")
        self.rf_clear.setObjectName("GhostBtn")
        self.rf_clear.setFixedHeight(26)
        self.rf_clear.setVisible(False)
        self.rf_clear.clicked.connect(
            lambda _=False: self.reframeClearRequested.emit(self._clip))
        rf_btns = QWidget()
        rb = QHBoxLayout(rf_btns)
        rb.setContentsMargins(0, 0, 0, 0)
        rb.setSpacing(8)
        rb.addWidget(self.rf_detect)
        rb.addWidget(self.rf_clear)
        self.rf_state = QLabel("横屏素材一键竖屏：自动跟主体推轨，可撤销")
        self.rf_state.setObjectName("InspHint")
        self.rf_state.setWordWrap(True)
        self.rf_title = QLabel("智能构图")
        self.rf_title.setObjectName("InspHint")
        self.interp_cb = QCheckBox("补帧（导出 50/60fps 生效）")
        self.interp_cb.toggled.connect(self._interp_toggled)
        self.matte_state = QLabel("未抠像")
        self.matte_state.setObjectName("InspHint")
        self.matte_state.setWordWrap(True)
        smart_w = QWidget()
        sl = QVBoxLayout(smart_w)
        sl.setContentsMargins(0, 0, 0, 0)
        sl.setSpacing(6)
        sl.addWidget(self.matte_btn)
        sl.addWidget(self.matte_state)
        sl.addWidget(self.interp_cb)
        sl.addWidget(self.track_btn)
        sl.addSpacing(4)
        sl.addWidget(self.stab_title)
        sl.addWidget(stab_row)
        sl.addWidget(stab_btns)
        sl.addWidget(self.stab_state)
        sl.addWidget(self.stab_region_box)
        sl.addSpacing(4)
        sl.addWidget(self.rf_title)
        sl.addWidget(rf_row)
        sl.addWidget(self.rf_follow_y)
        sl.addWidget(rf_btns)
        sl.addWidget(self.rf_apply)
        sl.addWidget(self.rf_state)
        self.smart_card = Card("智能工具", [smart_w])
        self.smart_card.setVisible(False)
        lay.addWidget(self.smart_card)

        # 关键帧秒表：只有画面片段能打点（字幕/音频走静态参数）
        self._kf_rows = {"x": self.t_x, "y": self.t_y2,
                         "scale": self.t_scale, "rot": self.t_rot,
                         "gain": self.t_gain}
        for r in self._kf_rows.values():
            r.on_key = self._kf_toggle

        self.t_xfade = XfadeRow()
        self.t_xfade.on_change = self._xfade_changed
        self.xfade_card = Card("转场 · 与下一段", [self.t_xfade])
        self.xfade_card.setVisible(False)
        lay.addWidget(self.xfade_card)

        self.d_start = Row("起点", val_w=92, label_w=30)
        self.d_dur = Row("时长", val_w=92, label_w=30)
        self.d_in = Row("入点", val_w=92, label_w=30)
        self.d_out = Row("出点", val_w=92, label_w=30)
        # v0.8.31：起止/入出点四行改两列两行，基础页一屏能收完
        self.timing_grid = QWidget()
        tg = QGridLayout(self.timing_grid)
        tg.setContentsMargins(0, 0, 0, 0)
        tg.setHorizontalSpacing(8)
        tg.setVerticalSpacing(6)
        tg.addWidget(self.d_start, 0, 0)
        tg.addWidget(self.d_dur, 0, 1)
        tg.addWidget(self.d_in, 1, 0)
        tg.addWidget(self.d_out, 1, 1)
        tg.setColumnStretch(0, 1)
        tg.setColumnStretch(1, 1)
        # v0.8.31：变速并进「时间轴」卡 —— 原来变速挂在「声音」卡里，概念上就不对，
        # 而且让基础页多出一整张卡的高度。
        self.speed_col = speed_col
        self.timing = Card("时间轴 · 变速", [self.timing_grid, self.speed_col])
        lay.addWidget(self.timing)

        self.av = Card("声音", [self.t_gain, self.duck_cb])
        lay.addWidget(self.av)

        self.blend_card = Card("混合", [blend_w, self.t_blend])
        lay.addWidget(self.blend_card)

        # ---- v0.7.20 特效叠加：主特效之后按顺序再串多个节点 ----
        self.fx_pick = QComboBox()
        self.fx_pick.setObjectName("InspCombo")
        for code, name in FX_NAMES.items():
            if code:
                self.fx_pick.addItem(name, code)
        self.fx_add = QPushButton("添加")
        self.fx_add.setObjectName("GhostBtn")
        self.fx_add.setFixedHeight(26)
        self.fx_add.clicked.connect(self._fx_add)
        self.fx_pop = QPushButton("移除末项")
        self.fx_pop.setObjectName("GhostBtn")
        self.fx_pop.setFixedHeight(26)
        self.fx_pop.clicked.connect(self._fx_pop)
        fx_w = QWidget()
        fxl = QHBoxLayout(fx_w)
        fxl.setContentsMargins(0, 0, 0, 0)
        fxl.setSpacing(8)
        fxl.addWidget(self.fx_pick, 1)
        fxl.addWidget(self.fx_add)
        fxl.addWidget(self.fx_pop)
        self.fx_stack_lab = QLabel("无叠加特效")
        self.fx_stack_lab.setObjectName("InspHint")
        self.fx_stack_lab.setWordWrap(True)
        self.fx_card = Card("特效叠加", [fx_w, self.fx_stack_lab])
        self.fx_card.setVisible(False)
        lay.addWidget(self.fx_card)

        # ---- v0.7.0 蒙版：形状 + 位置/尺寸/羽化 + 反转 ----
        self.m_shape = QComboBox()
        self.m_shape.setObjectName("InspCombo")
        for name in MASK_SHAPES:
            self.m_shape.addItem(name)
        self.m_shape.currentTextChanged.connect(self._mask_shape_changed)
        self.m_invert = QCheckBox("反转（只保留蒙版外）")
        self.m_invert.setObjectName("InspCheck")
        self.m_invert.toggled.connect(self._mask_invert_changed)
        self.m_kf_hint = QLabel("◆ 当前帧打点后，拖动滑杆改的是曲线；未打点的属性仍改整体静态值")
        self.m_kf_hint.setObjectName("InspHint")
        self.m_kf_hint.setWordWrap(True)
        self.m_shape_row = _wrap_row("形状", self.m_shape)
        # ---- v0.7.51 钢笔（多边形）蒙版：画点 / 点数 / 清空 ----
        self.m_edit = QPushButton("在画面画点")
        self.m_edit.setObjectName("GhostBtn")
        self.m_edit.setCheckable(True)
        self.m_edit.setFixedHeight(26)
        self.m_edit.toggled.connect(self._mask_edit_toggled)
        self.m_clear_pts = QPushButton("清空点")
        self.m_clear_pts.setObjectName("GhostBtn")
        self.m_clear_pts.setFixedHeight(26)
        self.m_clear_pts.clicked.connect(self._mask_clear_pts)
        self.m_pts_lab = QLabel("尚未打点 · 至少 3 点围成区域")
        self.m_pts_lab.setObjectName("InspHint")
        self.m_pts_lab.setWordWrap(True)
        # ---- v0.7.68 钢笔曲线段：点之间走 Catmull-Rom 平滑 ----
        self.m_smooth = QCheckBox("曲线边缘（点之间平滑过渡，可拖手柄改弧度）")
        self.m_smooth.setObjectName("InspCheck")
        self.m_smooth.toggled.connect(self._mask_smooth_changed)
        # ---- v0.7.75 形状关键帧：把当前点集记成一张关键帧，点之间自动变形 ----
        self.m_shape_kf = QPushButton("打形状关键帧")
        self.m_shape_kf.setObjectName("GhostBtn")
        self.m_shape_kf.setFixedHeight(26)
        self.m_shape_kf.setToolTip("把当前点集记到播放头位置；两个以上关键帧之间逐点线性变形")
        self.m_shape_kf.clicked.connect(lambda: self.maskShapeKf.emit(self._clip, "add"))
        self.m_shape_del = QPushButton("删此帧")
        self.m_shape_del.setObjectName("GhostBtn")
        self.m_shape_del.setFixedHeight(26)
        self.m_shape_del.clicked.connect(lambda: self.maskShapeKf.emit(self._clip, "del"))
        self.m_shape_clr = QPushButton("清空")
        self.m_shape_clr.setObjectName("GhostBtn")
        self.m_shape_clr.setFixedHeight(26)
        self.m_shape_clr.clicked.connect(lambda: self.maskShapeKf.emit(self._clip, "clear"))
        self.m_shape_lab = QLabel("形状关键帧 0 个（静态）")
        self.m_shape_lab.setObjectName("InspHint")
        self.m_shape_lab.setWordWrap(True)
        kf_w = QWidget()
        kfl = QHBoxLayout(kf_w)
        kfl.setContentsMargins(0, 0, 0, 0)
        kfl.setSpacing(6)
        kfl.addWidget(self.m_shape_kf)
        kfl.addWidget(self.m_shape_del)
        kfl.addWidget(self.m_shape_clr)
        kfl.addStretch(1)
        pts_w = QWidget()
        ptsl = QHBoxLayout(pts_w)
        ptsl.setContentsMargins(0, 0, 0, 0)
        ptsl.setSpacing(8)
        ptsl.addWidget(self.m_edit, 1)
        ptsl.addWidget(self.m_clear_pts)
        self.m_poly_w = QWidget()
        poly_l = QVBoxLayout(self.m_poly_w)
        poly_l.setContentsMargins(0, 0, 0, 0)
        poly_l.setSpacing(6)
        poly_l.addWidget(pts_w)
        poly_l.addWidget(self.m_smooth)
        poly_l.addWidget(kf_w)
        poly_l.addWidget(self.m_shape_lab)
        poly_l.addWidget(self.m_pts_lab)
        self.m_poly_w.setVisible(False)
        # ---- v0.7.52 文字蒙版：文字内容 + 字号（相对画幅高） ----
        self.m_text = QLineEdit()
        self.m_text.setObjectName("InspEdit")
        self.m_text.setPlaceholderText("输入文字，回车生效")
        self.m_text.setMaxLength(40)
        self.m_text.editingFinished.connect(self._mask_text_changed)
        self.m_t_scale = QSlider(Qt.Horizontal)
        self.m_t_scale.setObjectName("InspSlider")
        self.m_t_scale.setRange(10, 120)
        self.m_t_scale.setSingleStep(5)
        self.m_t_scale.setPageStep(10)
        self.m_t_scale.setValue(60)
        self.m_t_scale.sliderReleased.connect(self._mask_scale_changed)
        self.m_t_scale.valueChanged.connect(self._sync_text_scale_lab)
        self.m_t_scale_lab = QLabel("60% 画幅高")
        self.m_t_scale_lab.setObjectName("InspVal")
        self.m_t_scale_lab.setFixedWidth(72)
        self.m_t_scale_lab.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        # v0.7.77：字号也能打关键帧（逐帧放大 / 缩小的"文字呼吸"效果）
        self.m_t_kf = QPushButton("◇")
        self.m_t_kf.setObjectName("GhostBtn")
        self.m_t_kf.setFixedWidth(30)
        self.m_t_kf.setToolTip("在当前帧打 / 删字号关键帧")
        self.m_t_kf.clicked.connect(lambda: self._kf_text_scale())
        scale_w = QWidget()
        sc_l = QHBoxLayout(scale_w)
        sc_l.setContentsMargins(0, 0, 0, 0)
        sc_l.setSpacing(8)
        sc_l.addWidget(self.m_t_scale, 1)
        sc_l.addWidget(self.m_t_kf)
        sc_l.addWidget(self.m_t_scale_lab)
        self.m_text_w = QWidget()
        txt_l = QVBoxLayout(self.m_text_w)
        txt_l.setContentsMargins(0, 0, 0, 0)
        txt_l.setSpacing(6)
        txt_l.addWidget(_wrap_row("文字", self.m_text))
        txt_l.addWidget(_wrap_row("字号", scale_w))
        self.m_text_w.setVisible(False)
        self.m_x = Row("中心 X", slider=True, attr="mask_x", key=True)
        self.m_y = Row("中心 Y", slider=True, attr="mask_y", key=True)
        self.m_w = Row("宽度", slider=True, attr="mask_w", key=True)
        self.m_h = Row("高度", slider=True, attr="mask_h", key=True)
        self.m_f = Row("羽化", slider=True, attr="mask_feather", key=True)
        # v0.7.82 圆角矩形半径（只对「圆角矩形」显示，不做关键帧）
        self.m_r = Row("圆角", slider=True, attr="mask_radius")
        self.m_r.setVisible(False)
        self.m_rot = Row("旋转", slider=True, attr="mask_rot", key=True)
        # v0.7.77 文字蒙版斜切（只对文字字形有意义，矩形蒙版隐藏）
        self.m_skew = Row("斜切", slider=True, attr="mask_skew", key=True)
        self.m_skew.setVisible(False)
        # v0.7.90 字形逐点变形（弧化 / 波浪 / 波数 / 透视），同样只对文字蒙版
        self.m_arc = Row("弯曲", slider=True, attr="mask_warp_arc", key=True)
        self.m_wave = Row("波浪", slider=True, attr="mask_warp_wave", key=True)
        self.m_wlen = Row("波数", slider=True, attr="mask_warp_len")
        self.m_persp = Row("透视", slider=True, attr="mask_warp_persp", key=True)
        self.m_warp_rows = (self.m_arc, self.m_wave, self.m_wlen, self.m_persp)
        for r in self.m_warp_rows:
            r.setVisible(False)
        self._mask_rows = (self.m_x, self.m_y, self.m_w, self.m_h, self.m_f,
                           self.m_r, self.m_rot, self.m_skew) + self.m_warp_rows
        for r in self._mask_rows:
            r.on_key = self._kf_toggle
            self._kf_rows[r.attr] = r
        self.mask_card = Card("蒙版", [self.m_shape_row, self.m_poly_w, self.m_text_w,
                                       self.m_x, self.m_y,
                                       self.m_w, self.m_h, self.m_f, self.m_r,
                                       self.m_rot, self.m_skew,
                                       *self.m_warp_rows,
                                       self.m_kf_hint, self.m_invert])
        self.mask_card.setVisible(False)
        lay.addWidget(self.mask_card)
        for r in self._mask_rows:
            r.before_of = self._mask_before
            r.on_commit = self._mask_commit
            # 蒙版只改模型不实时重渲：预览是缓存合成，拖动中重渲会把界面卡住
            r.on_live = None

        # ---- v0.7.40 色度键（绿幕）：剪映「抠像 → 色度抠图」----
        self.ch_on = QCheckBox("启用色度键（绿幕）")
        self.ch_on.setObjectName("InspCheck")
        self.ch_on.toggled.connect(self._chroma_toggled)
        self.ch_color = ColorBtn("抠像色", "#00FF00")
        self.ch_color._on_pick = self._chroma_color_changed
        self.ch_sim = Row("相似度", slider=True, attr="chroma_similarity")
        self.ch_blend = Row("边缘融合", slider=True, attr="chroma_blend")
        self.ch_spill = Row("溢色抑制", slider=True, attr="chroma_spill")
        self.ch_hint = QLabel("绿幕素材先抠像，再叠到画中画轨道；边缘发绿就加溢色抑制")
        self.ch_hint.setObjectName("InspHint")
        self.ch_hint.setWordWrap(True)
        self.chroma_card = Card("色度键", [self.ch_on, self.ch_color, self.ch_sim,
                                          self.ch_blend, self.ch_spill, self.ch_hint])
        self.chroma_card.setVisible(False)
        lay.addWidget(self.chroma_card)
        for r in (self.ch_sim, self.ch_blend, self.ch_spill):
            r.before_of = self._chroma_before
            r.on_commit = self._chroma_commit
            r.on_live = None

        # ---- v0.7.42 贴纸 / 基础图形：形状 / 颜色 / 描边 / 文字 ----
        self._sticker_push = None
        self.sk_shape = QComboBox()
        self.sk_shape.setObjectName("InspCombo")
        for k, v in stk.SHAPES.items():
            self.sk_shape.addItem(v, k)
        self.sk_shape.currentIndexChanged.connect(self._sticker_shape_changed)
        self.sk_fill = ColorBtn("颜色", "#FFD84D")
        self.sk_fill._on_pick = self._sticker_fill_changed
        self.sk_stroke = ColorBtn("描边", "#111111")
        self.sk_stroke._on_pick = self._sticker_stroke_changed
        self.sk_w = Row("描边粗", slider=True, attr="sticker_w")
        self.sk_text = QLineEdit()
        self.sk_text.setPlaceholderText("编号 / 气泡里的字（可留空）")
        self.sk_text.setObjectName("InspEdit")
        self.sk_text.editingFinished.connect(self._sticker_text_changed)
        self.sk_hint = QLabel("贴纸落在 V2 轨：拖画布改位置，属性页改缩放 / 旋转 / 不透明度")
        self.sk_hint.setObjectName("InspHint")
        self.sk_hint.setWordWrap(True)
        self.sticker_card = Card("贴纸", [self.sk_shape, self.sk_fill, self.sk_stroke,
                                        self.sk_w, self.sk_text, self.sk_hint])
        self.sticker_card.setVisible(False)
        lay.addWidget(self.sticker_card)
        self.sk_w.before_of = self._sticker_before
        self.sk_w.on_commit = self._sticker_commit
        self.sk_w.on_live = None

        # ---- v0.7.43 花字 / 艺术字：只对 kind=wordart 的片段显示 ----
        # v0.7.87 多行：三个输入框 = 第 1/2/3 行；回车按 1→2→3 跳行，第 3 行回车提交
        self.wa_text = QLineEdit()
        self.wa_text.setPlaceholderText("花字内容 · 第 1 行（每行最多 24 字）")
        self.wa_text.setObjectName("InspEdit")
        self.wa_text.editingFinished.connect(self._wa_text_changed)
        self.wa_text.returnPressed.connect(lambda: self.wa_text2.setFocus())
        self.wa_text2 = QLineEdit()
        self.wa_text2.setPlaceholderText("第 2 行（可留空）")
        self.wa_text2.setObjectName("InspEdit")
        self.wa_text2.editingFinished.connect(self._wa_text_changed)
        self.wa_text2.returnPressed.connect(lambda: self.wa_text3.setFocus())
        self.wa_text3 = QLineEdit()
        self.wa_text3.setPlaceholderText("第 3 行（可留空）")
        self.wa_text3.setObjectName("InspEdit")
        self.wa_text3.editingFinished.connect(self._wa_text_changed)
        # v0.7.87 行距：0.80×–2.00×（相对字号）
        lgap_row = QWidget()
        lgh = QHBoxLayout(lgap_row)
        lgh.setContentsMargins(0, 0, 0, 0)
        lgh.setSpacing(6)
        lgh.addWidget(_name("行距"))
        self.wa_lgap = QSlider(Qt.Horizontal)
        self.wa_lgap.setObjectName("InspSlider")
        self.wa_lgap.setRange(80, 200)
        self.wa_lgap.setSingleStep(5)
        self.wa_lgap.setPageStep(10)
        self.wa_lgap.setValue(115)
        self.wa_lgap.setFixedWidth(118)
        self.wa_lgap.setToolTip("多行行距 0.80×–2.00×（相对字号）；单行不受影响")
        self.wa_lgap.valueChanged.connect(self._wa_layout_changed)
        lgh.addWidget(self.wa_lgap)
        self.wa_lgap_lab = QLabel("1.15×")
        self.wa_lgap_lab.setObjectName("InspVal")
        self.wa_lgap_lab.setFixedWidth(46)
        self.wa_lgap_lab.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        lgh.addWidget(self.wa_lgap_lab)
        lgh.addStretch(1)
        # v0.7.87 对齐：左 / 中 / 右（多行之间互相对齐）
        self.wa_align_row_w = QWidget()
        alh = QHBoxLayout(self.wa_align_row_w)
        alh.setContentsMargins(0, 0, 0, 0)
        alh.setSpacing(6)
        alh.addWidget(_name("对齐"))
        self.wa_align_btns = {}
        ag = QButtonGroup(self)
        ag.setExclusive(True)
        for key, label, tip in (("left", "左", "各行左边对齐"),
                                ("center", "中", "各行居中（默认）"),
                                ("right", "右", "各行右边对齐")):
            b = QToolButton()
            b.setObjectName("GhostBtn")
            b.setText(label)
            b.setCheckable(True)
            b.setFixedSize(42, 26)
            b.setToolTip(tip)
            b.clicked.connect(lambda _=False, k=key: self._wa_align_pick(k))
            ag.addButton(b)
            alh.addWidget(b)
            self.wa_align_btns[key] = b
        self.wa_align_btns["center"].setChecked(True)
        alh.addStretch(1)
        self.wa_style = QComboBox()
        self.wa_style.setObjectName("InspCombo")
        for k, v in wa.STYLES.items():
            self.wa_style.addItem(v, k)
        self.wa_style.currentIndexChanged.connect(self._wa_style_changed)
        self.wa_fill = ColorBtn("文字色", "#FFD84D")
        self.wa_fill._on_pick = self._wa_fill_changed
        self.wa_fill2 = ColorBtn("副色", "#FF5A5A")
        self.wa_fill2._on_pick = self._wa_fill2_changed
        self.wa_stroke = ColorBtn("描边", "#111111")
        self.wa_stroke._on_pick = self._wa_stroke_changed
        self.wa_w = Row("描边粗", slider=True, attr="wordart_w")
        # v0.7.44 出入场动画：写成关键帧，预览与导出同一条曲线
        arow = QWidget()
        ah = QHBoxLayout(arow)
        ah.setContentsMargins(0, 0, 0, 0)
        ah.setSpacing(6)
        ah.addWidget(_name("入场"))
        self.wa_in = QComboBox()
        self.wa_in.setObjectName("InspCombo")
        for k, v in wan.IN_ANIMS.items():
            self.wa_in.addItem(v, k)
        self.wa_in.currentIndexChanged.connect(self._wa_anim_changed)
        ah.addWidget(self.wa_in, 1)
        ah.addWidget(_name("出场"))
        self.wa_out = QComboBox()
        self.wa_out.setObjectName("InspCombo")
        for k, v in wan.OUT_ANIMS.items():
            self.wa_out.addItem(v, k)
        self.wa_out.currentIndexChanged.connect(self._wa_anim_changed)
        ah.addWidget(self.wa_out, 1)
        self.wa_dur = QComboBox()
        self.wa_dur.setObjectName("InspCombo")
        self.wa_dur.setFixedWidth(74)
        for sec, txt in wan.DUR_CHOICES:
            self.wa_dur.addItem(txt, sec)
        self.wa_dur.currentIndexChanged.connect(self._wa_anim_changed)
        ah.addWidget(self.wa_dur)
        # v0.7.46 循环动画：单独一行，和出入场互不抢
        lrow = QWidget()
        lh = QHBoxLayout(lrow)
        lh.setContentsMargins(0, 0, 0, 0)
        lh.setSpacing(6)
        lh.addWidget(_name("循环"))
        self.wa_loop = QComboBox()
        self.wa_loop.setObjectName("InspCombo")
        for k, v in wan.LOOP_ANIMS.items():
            self.wa_loop.addItem(v, k)
        self.wa_loop.currentIndexChanged.connect(self._wa_anim_changed)
        lh.addWidget(self.wa_loop, 1)
        # v0.7.49 循环周期：一个完整来回用多久
        self.wa_sec = QComboBox()
        self.wa_sec.setObjectName("InspCombo")
        self.wa_sec.setFixedWidth(74)
        self.wa_sec.setToolTip("循环速度：一个完整来回（一个周期）用多少秒")
        for sec, txt in wan.LOOP_SEC_CHOICES:
            self.wa_sec.addItem(txt, sec)
        self.wa_sec.setCurrentIndex(max(0, self.wa_sec.findData(wan.LOOP_PERIOD)))
        self.wa_sec.currentIndexChanged.connect(self._wa_anim_changed)
        lh.addWidget(self.wa_sec)
        # v0.7.49 动画幅度：只放大「偏差量」，标准 = 旧版手感
        mrow = QWidget()
        mh = QHBoxLayout(mrow)
        mh.setContentsMargins(0, 0, 0, 0)
        mh.setSpacing(6)
        mh.addWidget(_name("幅度"))
        # v0.7.74 连续滑杆：0.25×–3.00×（原来只有 0.5/1/1.5/2 四档）
        self.wa_amt = QSlider(Qt.Horizontal)
        self.wa_amt.setObjectName("InspSlider")
        self.wa_amt.setRange(25, 300)
        self.wa_amt.setSingleStep(5)
        self.wa_amt.setPageStep(25)
        self.wa_amt.setValue(100)
        self.wa_amt.setFixedWidth(118)
        self.wa_amt.setToolTip("动画幅度 0.25×–3.00×：影响上滑 / 左滑 / 弹入 / 逐字飞人的位移，"
                               "以及放大 / 缩小的起止比例；方向键微调 0.05×")
        self.wa_amt.valueChanged.connect(self._wa_anim_changed)
        mh.addWidget(self.wa_amt)
        self.wa_amt_lab = QLabel("1.00×")
        self.wa_amt_lab.setObjectName("InspVal")
        self.wa_amt_lab.setFixedWidth(46)
        self.wa_amt_lab.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        mh.addWidget(self.wa_amt_lab)
        self.wa_loop_hint = QLabel("循环整段反复，出入场那几帧不参与")
        self.wa_loop_hint.setObjectName("InspHint")
        mh.addWidget(self.wa_loop_hint, 1)
        # v0.7.73 逐字间隔：打字机 / 逐字飞入 / 逐字缩放共用
        grow = QWidget()
        gh = QHBoxLayout(grow)
        gh.setContentsMargins(0, 0, 0, 0)
        gh.setSpacing(6)
        gh.addWidget(_name("逐字"))
        self.wa_gap = QComboBox()
        self.wa_gap.setObjectName("InspCombo")
        self.wa_gap.setFixedWidth(74)
        self.wa_gap.setToolTip("逐字间隔：打字机 / 逐字飞入 / 逐字缩放里，相邻两个字出现的间隔；"
                               "\n「自动」= 入场时长按字数均分（旧版手感）")
        for sec, txt in wan.GAP_CHOICES:
            self.wa_gap.addItem(txt, sec)
        self.wa_gap.currentIndexChanged.connect(self._wa_anim_changed)
        gh.addWidget(self.wa_gap)
        self.wa_gap_hint = QLabel("只对逐字档生效；字数越多整体越长")
        self.wa_gap_hint.setObjectName("InspHint")
        gh.addWidget(self.wa_gap_hint, 1)
        self.wa_hint = QLabel("花字是透明 PNG 片段：拖画布改位置，属性页改缩放 / 旋转 / "
                              "不透明度；金色 / 火焰 / 冰蓝 / 双色吃「副色」。\n"
                              "入场选「打字机」时，时长就是打完所有字用的时间（最多拆 12 层）；"
                              "「幅度」只改动画偏差量，不影响字号。")
        self.wa_hint.setObjectName("InspHint")
        self.wa_hint.setWordWrap(True)
        self.wordart_card = Card("花字", [self.wa_text, self.wa_text2, self.wa_text3,
                                        lgap_row, self.wa_align_row_w,
                                        self.wa_style, self.wa_fill,
                                        self.wa_fill2, self.wa_stroke, self.wa_w,
                                        arow, lrow, mrow, grow, self.wa_hint])
        self.wordart_card.setVisible(False)
        lay.addWidget(self.wordart_card)

        # ---- v0.7.50 多选批量：花字 / 贴纸一起换模板与配色 ----
        # 多选时不显示单段参数（上面 clear），但换模板 / 统一配色是批量活。
        self.ba_style = QComboBox()
        self.ba_style.setObjectName("InspCombo")
        self.ba_style.currentIndexChanged.connect(self._ba_style_changed)
        self.ba_fill = ColorBtn("主色", "#FFD84D")
        self.ba_fill._on_pick = lambda _l, v: self._ba_color_changed("fill", v)
        self.ba_fill2 = ColorBtn("副色", "#FF5A5A")
        self.ba_fill2._on_pick = lambda _l, v: self._ba_color_changed("fill2", v)
        self.ba_stroke = ColorBtn("描边", "#111111")
        self.ba_stroke._on_pick = lambda _l, v: self._ba_color_changed("stroke", v)
        self.ba_hint = QLabel("一次撤销；改哪个字段就重画哪张图，文字与动画不变")
        self.ba_hint.setObjectName("InspHint")
        self.ba_hint.setWordWrap(True)
        self.batch_card = Card("批量", [self.ba_style, self.ba_fill, self.ba_fill2,
                                       self.ba_stroke, self.ba_hint])
        self.batch_card.setVisible(False)
        lay.addWidget(self.batch_card)
        self._sel_clips: list = []
        self._ba_mode = ""
        self._batch_caption = False       # v0.7.73 多选字幕批量改样式
        self.wa_w.before_of = self._wa_before
        self.wa_w.on_commit = self._wa_commit
        self.wa_w.on_live = None

        # ---- v0.7.19 画面裁剪：源画面归一化矩形，竖屏重构用 ----
        self.crop_on = QCheckBox("启用裁剪")
        self.crop_on.setObjectName("InspCheck")
        self.crop_on.toggled.connect(self._crop_toggled)
        self.crop_x = Row("裁切 X", slider=True, attr="crop_x")
        self.crop_y = Row("裁切 Y", slider=True, attr="crop_y")
        self.crop_w = Row("裁切宽", slider=True, attr="crop_w")
        self.crop_h = Row("裁切高", slider=True, attr="crop_h")
        self._crop_rows = (self.crop_x, self.crop_y, self.crop_w, self.crop_h)
        self.crop_reset = QPushButton("恢复满幅")
        self.crop_reset.setObjectName("GhostBtn")
        self.crop_reset.setFixedHeight(26)
        self.crop_reset.clicked.connect(self._crop_reset_clicked)
        self.crop_hint = QLabel("按源画面比例裁切，之后再做缩放/位置；竖屏可从 16:9 里裁出人像")
        self.crop_hint.setObjectName("InspHint")
        self.crop_hint.setWordWrap(True)
        self.crop_card = Card("画面裁剪", [self.crop_on, self.crop_x, self.crop_y,
                                            self.crop_w, self.crop_h, self.crop_reset,
                                            self.crop_hint])
        self.crop_card.setVisible(False)
        lay.addWidget(self.crop_card)
        self._build_pages(lay, with_bar=False)   # v0.8.32：页签搬到右栏顶上，不再自带一条
        for r in self._crop_rows:
            r.before_of = self._crop_before
            r.on_commit = self._crop_commit
            r.on_live = None

        self.hint = QLabel("在时间轴点选一段后显示参数")
        self.hint.setObjectName("InspHint")
        self.hint.setContentsMargins(14, 10, 14, 0)
        self.hint.setWordWrap(True)
        lay.addWidget(self.hint)
        lay.addStretch(1)

        for r in (self.t_x, self.t_y2, self.t_scale, self.t_rot, self.t_gain, self.t_y):
            r.on_live = self._live
            r.on_commit = self._commit
            r.before_of = self._model_value

    # ---------- v0.8.21 属性页内分组：15 张卡分 4 页 ----------
    # 以前一屏纵向堆到底：选一段视频要滚过字幕/贴纸/花字/批量那些用不上的卡才摸到裁剪。
    # 现在按「会一起改的东西」分页，页签按钮沿用右栏 TabBtn 的样式（不新增 qss 类）。
    _PAGES = (
        ("基础", ("transform", "timing", "av", "blend_card")),
        ("文字", ("caption_card", "text_card", "tts_card", "wordart_card",
                  "sticker_card", "batch_card")),
        ("效果", ("fx_card", "edge_card", "crop_card", "mask_card",
                  "chroma_card", "xfade_card")),
        ("智能", ("smart_card", "mc_card")),
    )
    # v0.8.37：页签 tooltip 说清「这页什么时候能用」，置灰时鼠标停上去也知道原因
    _PAGE_TIP = {
        "基础": "变换 / 时间 / 音画 / 混合 —— 所有片段通用",
        "文字": "文字样式、花字、贴纸、配音 —— 只对字幕 / 花字 / 贴纸片段开放",
        "效果": "特效链、描边、裁切、蒙版、抠色、转场 —— 只对视频 / 画中画 / 调整层开放",
        "智能": "智能构图、防抖、抠像、多机位 —— 只对视频 / 画中画片段开放",
    }

    def _build_pages(self, lay, with_bar: bool = True):
        # v0.8.30：这层页签是「属性」大页里的二级分类，和顶上「属性/调色/音频/AI」
        # 那排一级页签原来长得一模一样、还紧挨着，看着像 8 个平级按钮。
        # 给二级条加一条底槽（比卡片底色更深）+ 上下细线，一眼能看出层级。
        # v0.8.32：再进一步 —— 二级条整条不显示了（with_bar=False）。右栏顶部那一排
        # 直接把「基础/文字/效果/智能」和「调色/音频/AI」并成 7 个平级页签，
        # 少一排按钮、少 43 px 高度，基础页在小窗里也能一屏放下。
        # 按钮还是要建（置灰/勾选/快捷键都靠它），只是塞进一个隐藏容器里。
        if with_bar:
            bar = QFrame()
            bar.setObjectName("InspPagesBar")
            bar.setStyleSheet(
                f"QFrame#InspPagesBar{{background:{P['card_soft']};"
                f"border-bottom:1px solid {P['card_line']};}}")
        else:
            bar = QWidget()
            bar.setObjectName("InspPagesBar")
            bar.setVisible(False)
        bl = QHBoxLayout(bar)
        bl.setContentsMargins(10, 6, 10, 6)
        bl.setSpacing(2)
        self._page_btns: list[QPushButton] = []
        self._page_stack = _PageStack()
        self._page_stack.setObjectName("InspPages")
        self._pages: list[tuple] = []          # (名字, 按钮, 页, 卡列表)
        self._pinned_h = -1                    # v0.8.31 子页栈当前钉住的高度
        self._page_of: dict[str, int] = {}     # 卡片属性名 → 页号
        group = QButtonGroup(self)
        for i, (name, attrs) in enumerate(self._PAGES):
            page = QWidget()
            # 页面内部长高长矮（切到「描边」多出几行、特效链变长）时也要重算高度，
            # 否则钉住的最大高度会把新内容截掉。
            page.installEventFilter(self)
            pl = QVBoxLayout(page)
            pl.setContentsMargins(0, 0, 0, 0)
            pl.setSpacing(0)
            cards = []
            for a in attrs:
                w = getattr(self, a, None)
                if w is None:                  # 老版本没有这张卡时别炸
                    continue
                lay.removeWidget(w)            # 从原来的纵向堆里摘出来
                pl.addWidget(w)
                self._page_of[a] = i
                cards.append(w)
            pl.addStretch(1)
            b = QPushButton(name)
            b.setObjectName("TabBtn")
            b.setToolTip(self._PAGE_TIP.get(name, ""))
            b.setCheckable(True)
            b.setChecked(i == 0)
            group.addButton(b, i)
            bl.addWidget(b)
            self._page_stack.addWidget(page)
            self._pages.append((name, b, page, cards))
            self._page_btns.append(b)
        bl.addStretch(1)
        group.idClicked.connect(self._switch_page)
        self._page_group = group
        wrap = QVBoxLayout()
        wrap.setContentsMargins(0, 0, 0, 0)
        wrap.setSpacing(0)
        if with_bar:
            wrap.addWidget(bar)
        else:
            # 隐藏的按钮容器还是要挂到 self 上，_page_btns 的 parent 才在
            bar.setParent(self)
        wrap.addWidget(self._page_stack, 1)
        lay.addLayout(wrap)
        self.page_names = [n for n, _a in self._PAGES]
        self._sync_pages()

    def _switch_page(self, idx: int):
        if not getattr(self, "_pages", None):
            return
        idx = max(0, min(int(idx), len(self._pages) - 1))
        # v0.8.37：置灰的页不许切过去。命令面板、快捷键是绕过按钮 setEnabled 直接
        # 调这个方法的，原来能切到一页一张卡都没有的空白页，看着像界面坏了。
        btn = self._page_btns[idx] if idx < len(self._page_btns) else None
        if (btn is not None and not btn.isEnabled()
                and idx != self._page_stack.currentIndex()):
            return
        self._page_stack.setCurrentIndex(idx)
        # 换页后高度跟着换（_PageStack 只报当前页），要让上层滚动区重算一次
        self._page_stack.updateGeometry()
        self.updateGeometry()
        if self.layout() is not None:
            # 立刻把新高度算出来；只 updateGeometry 的话滚动区有时要到下次
            # 窗口尺寸变化才肯重算，表现就是换到矮页面后仍能往下滚一大段空白。
            self.layout().activate()
        self._page_btns[idx].setChecked(True)
        self._sync_page_height()

    def eventFilter(self, obj, ev):
        """子页内容尺寸变了（LayoutRequest）就重钉一次高度，避免被最大高度截断"""
        if ev.type() == QEvent.LayoutRequest and getattr(self, "_pages", None):
            if any(obj is p for _n, _b, p, _c in self._pages):
                QTimer.singleShot(0, self._sync_page_height)
        return super().eventFilter(obj, ev)

    def _sync_page_height(self):
        """v0.8.31：把子页栈的最小高度钉成「当前页高度」

        _PageStack 改了 sizeHint 还不够 —— 外层布局会缓存，滚动区有时仍按
        最高那页（效果页 1200+）算，于是站在基础页也能滚进一大片空白。
        直接把最小高度设成当前页的，滚动条就跟着页走；页面自身再长也能撑开。
        """
        if not getattr(self, "_pages", None):
            return
        i = self._page_stack.currentIndex()
        if not (0 <= i < len(self._pages)):
            return
        page = self._pages[i][2]
        h = max(0, page.sizeHint().height())
        if h == self._pinned_h:
            return                      # 没变就别动，避免 LayoutRequest 自我循环
        self._pinned_h = h
        self._page_stack.setMinimumHeight(h)
        # 光设最小高度不够：外层布局会缓存旧的 sizeHint，滚动区仍按最高那页算。
        # 这里把最大高度也钉住，子页栈就只能是"当前页那么高"，滚动条随之收敛。
        self._page_stack.setMaximumHeight(h)

    def _sync_pages(self):
        """哪一页里一张卡都不显示，就把那个页签置灰（点不到空页）。

        「基础」永远可点 —— 没选中片段时它是入口。
        """
        if not getattr(self, "_pages", None):
            return
        first_ok = None
        enabled: list[bool] = []
        for i, (_name, btn, _page, cards) in enumerate(self._pages):
            vis = (i == 0) or any(not w.isHidden() for w in cards)
            btn.setEnabled(vis)
            enabled.append(bool(vis))
            if vis and first_ok is None:
                first_ok = i
        # v0.8.32：页签条搬去右栏顶上了，谁该置灰得通知外面
        self.pagesEnabledChanged.emit(enabled)
        cur = self._page_stack.currentIndex()
        if first_ok is not None and not self._page_btns[cur].isEnabled():
            self._switch_page(first_ok)
        self._sync_page_height()

    def _model_value(self, attr: str) -> float:
        return float(getattr(self._clip, attr)) if self._clip is not None else 0.0

    # ---------- 关键帧 ----------
    def set_playhead(self, frame: int):
        """播放头变了：关键帧的"当前帧"随之改变，重新回填插值值"""
        self._playhead = int(frame)
        if self._clip is not None:
            self._refresh_kf_rows()

    def set_kf_push(self, fn):
        """提交关键帧改动：callable(clip, attr, before_curve, after_curve)"""
        self._kf_push = fn

    def set_ease_push(self, fn):
        """提交缓动模式：callable(clip, before_mode, after_mode)"""
        self._ease_push = fn

    def set_fx_stack_push(self, fn):
        """提交叠加特效：callable(clip, before_list, after_list)"""
        self._fx_stack_push = fn

    def _fx_set(self, new_list):
        c = self._clip
        if c is None:
            return
        before = [str(x) for x in (getattr(c, "fx_stack", []) or [])]
        after = [str(x) for x in new_list if x]
        if before == after:
            return
        if self._fx_stack_push:
            self._fx_stack_push(c, before, after)
        self._fx_refresh(c)

    def _fx_add(self):
        code = str(self.fx_pick.currentData() or "")
        c = self._clip
        if c is None or not code:
            return
        self._fx_set(list(getattr(c, "fx_stack", []) or []) + [code])

    def _fx_pop(self):
        c = self._clip
        if c is None:
            return
        cur = list(getattr(c, "fx_stack", []) or [])
        if cur:
            self._fx_set(cur[:-1])

    def _fx_refresh(self, clip):
        items = [str(x) for x in (getattr(clip, "fx_stack", []) or []) if x]
        if not items:
            self.fx_stack_lab.setText("无叠加特效（主特效在左侧模板设置）")
        else:
            names = " → ".join(FX_NAMES.get(x, x) for x in items)
            text = f"{len(items)} 层 · {names}"
            # v0.8.2：泛光在蒙版 / 缩放 / 调整层这些链上只能降级，必须让用户看见
            reason = bloom_degrade_reason(clip) if "bloom" in items else ""
            if reason:
                text += (f"\n⚠ 泛光已降级为光晕近似：当前片段是{reason}，"
                         f"真泛光要多路 split→screen，这条链跑不了")
            self.fx_stack_lab.setText(text)

    def _kf_ease_changed(self, _idx: int):
        c = self._clip
        if c is None or not (c.kf or {}):
            return
        after = str(self.ease_box.currentData() or "linear")
        before = str(getattr(c, "kf_ease", "linear") or "linear")
        if after == before:
            return
        if self._ease_push:
            self._ease_push(c, before, after)

    def _rel(self, clip: Clip | None = None) -> int:
        c = clip or self._clip
        if c is None:
            return 0
        return max(0, min(int(c.dur) - 1, int(self._playhead) - int(c.start)))

    def _shown(self, clip: Clip, attr: str) -> float:
        """当前帧该属性的显示值：有关键帧读插值，否则读静态字段"""
        if attr.startswith("mask_"):
            return clip.mask_value(attr.split("_", 1)[1], self._rel(clip))
        if (clip.kf or {}).get(attr):
            return clip.kf_value(attr, self._rel(clip))
        return float(getattr(clip, attr, 0.0))

    def _refresh_kf_rows(self):
        c = self._clip
        if c is None:
            return
        for attr, r in self._kf_rows.items():
            writable = self._kf_writable(c, attr)
            v = self._shown(c, attr)
            r.set_param(v, writable=writable)
            r.set_kf_on(bool((c.kf or {}).get(attr)) and writable)
        mode = str(getattr(c, "kf_ease", "linear") or "linear")
        self.ease_box.blockSignals(True)
        self.ease_box.setCurrentIndex(max(0, self.ease_box.findData(mode)))
        self.ease_box.blockSignals(False)
        self.ease_box.setEnabled(bool(c.kf))

    @staticmethod
    def _kf_writable(clip: Clip, attr: str) -> bool:
        if attr == "gain":
            return True
        if attr.startswith("mask_"):
            return bool(clip.track in ("video", "overlay")
                        and (clip.mask or {}).get("shape"))
        if attr in GRADE_KF_ATTRS:
            # 调色十项：调整层也能打点（作用在整条合成流上）
            return clip.track in ("video", "overlay", "adjust")
        return clip.track in ("video", "overlay")

    def _kf_toggle(self, attr: str):
        """点菱形：当前帧已有该属性关键帧就删掉，没有就用当前值打一个"""
        c = self._clip
        if c is None:
            return
        rel = self._rel(c)
        before = list((c.kf or {}).get(attr) or [])
        after = list(before)
        if any(f == rel for f, _v in before):
            after = [p for p in before if p[0] != rel]
        else:
            v = self._shown(c, attr)
            after.append((rel, float(v)))
            after.sort(key=lambda p: p[0])
        if self._kf_push:
            self._kf_push(c, attr, before or None, after or None)
        self._refresh_kf_rows()

    # ---------- 写回回调 ----------
    def set_undo_push(self, fn):
        self._undo_push = fn

    def set_live_hook(self, fn):
        """拖动中把新值实时推给预览画布"""
        self._live_hook = fn

    def set_name_push(self, fn):
        """提交字幕文本：callable(clip, before, after)"""
        self._name_push = fn

    def set_text_push(self, fn):
        """提交单条字幕样式：callable(clip, before_text, after_text)"""
        self._text_push = fn
        self.text_panel.on_change = fn

    def set_xfade_hook(self, fn):
        """提交转场：callable(clip, kind, frames)"""
        self._xfade_push = fn

    def set_mask_push(self, fn):
        """提交蒙版：callable(clip, before_mask, after_mask)"""
        self._mask_push = fn

    def set_crop_push(self, fn):
        """提交画面裁剪：callable(clip, before_crop, after_crop)"""
        self._crop_push = fn


    def set_duck_push(self, fn):
        """提交 BGM 自动闪避：callable(clip, before_bool, after_bool)"""
        self._duck_push = fn

    def set_blend_push(self, fn):
        """提交混合模式：callable(clip, before_str, after_str)"""
        self._blend_push = fn

    def set_speed_push(self, fn):
        """提交变速：callable(clip, before_speed, before_pts, after_speed, after_pts)"""
        self._speed_push = fn

    def set_multicam_push(self, fn):
        """切换机位：callable(clip, before_idx, after_idx)"""
        self._mc_push = fn

    def set_interp_push(self, fn):
        """补帧开关：callable(clip, before_bool, after_bool)"""
        self._interp_push = fn

    def _matte_clicked(self):
        c = self._clip
        if c is None:
            return
        if c.is_matte:
            self.matteRemoveRequested.emit(c)
        else:
            self.matteRequested.emit(c)

    def _stab_preset(self) -> str:
        b = self.stab_seg.checkedButton()
        return str(b.property("stabCode") or "medium") if b is not None else "medium"

    def _set_stab_preset(self, code: str):
        for b in self.stab_seg.buttons():
            if str(b.property("stabCode")) == str(code):
                b.setChecked(True)
                return
        self.stab_seg.buttons()[1].setChecked(True)   # 未知档回到「标准」

    def _stab_clicked(self):
        c = self._clip
        if c is None or not c.src:
            return
        preset = self._stab_preset()
        self.stab_btn.setEnabled(False)
        self.stab_btn.setText("防抖处理中…")
        self.stabRequested.emit(c, preset)

    def _stab_remove_clicked(self):
        c = self._clip
        if c is None:
            return
        self.stabRemoveRequested.emit(c)

    def set_stab_progress(self, value: int):
        """主窗后台线程推进度：0–100，<0 表示空闲/结束。"""
        if value is None or int(value) < 0:
            self.stab_btn.setEnabled(True)
            self.stab_btn.setText("应用视频防抖")
            return
        self.stab_btn.setEnabled(False)
        self.stab_btn.setText(f"防抖处理中 {int(value)}%")

    # ---------- v0.7.93 区域防抖 ----------
    def _sync_stab_region(self, clip):
        """把片段的 stab_region 回填到勾选 + 四滑杆"""
        r = dict(getattr(clip, "stab_region", None) or {})
        on = bool(r)
        b = self.stab_region_cb.blockSignals(True)
        self.stab_region_cb.setChecked(on)
        self.stab_region_cb.blockSignals(b)
        cur = r if on else dict(DEFAULT_STAB_REGION)
        writable = bool(on and clip.src)
        for row in self.stab_region_rows:
            k = _STAB_R_KEYS[row.attr]
            row.set_param(float(cur.get(k, DEFAULT_STAB_REGION[k])) * 100.0, writable)

    def _stab_fit_clicked(self):
        """v0.7.95 吸到主体：没勾区域防抖就先勾上，再交给主窗检测。

        「勾选」这一步**不发命令**：整个动作（从无框 → 识别出的框）由主窗压成
        一条撤销，用户按一次 Ctrl+Z 就回到点之前，不用撤两次。
        """
        if self._clip is None:
            return
        if not self.stab_region_cb.isChecked():
            b = self.stab_region_cb.blockSignals(True)
            self.stab_region_cb.setChecked(True)
            self.stab_region_cb.blockSignals(b)
            self._stab_rows_enabled(True)
        self.stabAutoFitRequested.emit(self._clip)

    def _stab_rows_enabled(self, on: bool):
        """滑杆使能 + 整块显隐（toggled 与「识别主体」共用）"""
        c = self._clip
        for row in self.stab_region_rows:
            if row.slider is not None:
                row.slider.setEnabled(bool(on and c is not None and c.src))
        self.stab_region_box.setVisible(bool(c is not None and c.src
                                             and c.track in ("video", "overlay")))

    def set_stab_fit_hint(self, text: str):
        """主窗检测完回写一行提示（不新增控件，复用按钮的 tooltip + 状态行）"""
        self.sr_fit.setToolTip(text)

    def _stab_edit_toggled(self, on: bool):
        """v0.7.94 在画面上调整区域：交给主窗进出预览编辑态"""
        self.stabRegionEditRequested.emit(self._clip, bool(on))

    def set_stab_edit_on(self, on: bool):
        """主窗退出编辑时同步按钮状态（不触发信号）"""
        b = self.sr_edit.blockSignals(True)
        self.sr_edit.setChecked(bool(on))
        self.sr_edit.blockSignals(b)

    def _stab_region_toggled(self, on: bool):
        self._stab_rows_enabled(bool(on))
        c = self._clip
        if c is None:
            return
        before = dict(getattr(c, "stab_region", None) or {}) or None
        after = (dict(DEFAULT_STAB_REGION) if on else None)
        if after == before:
            return
        c.stab_region = dict(after) if after else None
        self.stabRegionChanged.emit(c, before, after)
        self._sync_stab_region(c)

    def _stab_region_before(self, attr: str) -> float:
        c = self._clip
        r = (getattr(c, "stab_region", None) or {}) if c is not None else {}
        k = _STAB_R_KEYS.get(attr, "x")
        return float(r.get(k, DEFAULT_STAB_REGION[k])) * 100.0

    def _stab_region_live(self, attr: str, v: float):
        c = self._clip
        if c is None:
            return
        r = dict(getattr(c, "stab_region", None) or dict(DEFAULT_STAB_REGION))
        r[_STAB_R_KEYS[attr]] = round(max(0.0, min(1.0, float(v) / 100.0)), 4)
        c.stab_region = _fix_region(r)

    def _stab_region_commit(self, attr: str, before: float, after: float):
        c = self._clip
        if c is None:
            return
        k = _STAB_R_KEYS[attr]
        base = dict(getattr(c, "stab_region", None) or dict(DEFAULT_STAB_REGION))
        b = dict(base)
        b[k] = round(float(before) / 100.0, 4)
        a = dict(base)
        a[k] = round(float(after) / 100.0, 4)
        b = _fix_region(b)
        a = _fix_region(a)
        if a == b:
            return
        c.stab_region = dict(a)
        self.stabRegionChanged.emit(c, b, a)
        self._sync_stab_region(c)

    def set_reframe_state(self, text: str | None = None):
        """v0.7.68 智能构图状态：None = 回到按片段刷新，字符串 = 显示进度。"""
        if text is None:
            self.rf_apply.setEnabled(True)
            if self._clip is not None:
                self.refresh(self._clip)
            return
        self.rf_apply.setEnabled(False)
        self.rf_state.setText(str(text))

    def _interp_toggled(self, on: bool):
        c = self._clip
        if c is None or bool(getattr(c, "interp", False)) == bool(on):
            return
        before = bool(getattr(c, "interp", False))
        if self._interp_push:
            self._interp_push(c, before, bool(on))
        else:
            c.interp = bool(on)

    def _mc_sync_clicked(self):
        c = self._clip
        if c is None or not c.is_multicam:
            return
        self.mc_sync.setEnabled(False)
        self.mc_sync.setText("正在分析音频…")
        self.multicamSyncRequested.emit(c)

    def _mc_changed(self, index: int):
        c = self._clip
        if c is None or not c.is_multicam or index < 0:
            return
        idx = self.mc_angle.itemData(index)
        if idx is None:
            return
        idx = int(idx)
        before = c.mc_active()
        if idx == before:
            return
        if self._mc_push:
            self._mc_push(c, before, idx)
        else:
            angles = c.mc_angles()
            c.multicam["active"] = idx
            c.src = str(angles[idx].get("src") or "")
            c.src_in = int(angles[idx].get("src_in", 0) or 0)

    @staticmethod
    def _speed_preset_name(c) -> str:
        pts = [round(float(v), 3) for v in (getattr(c, "speed_pts", None) or [])]
        for name, preset, fixed in SPEED_PRESETS:
            if preset and pts == [round(v, 3) for v in preset]:
                return name
            if not preset and not pts and abs(float(c.speed) - fixed) < 1e-6:
                return name
        return "自定义"

    def _push_speed(self, c, s0, p0, s1, p1, pos0, pos1) -> bool:
        """v0.7.86 兼容两种回调：老的 5 参（无横坐标）与新的 7 参。"""
        fn = self._speed_push
        if not fn:
            return False
        argn = 7
        try:
            import inspect
            argn = len(inspect.signature(fn).parameters)
        except (TypeError, ValueError):
            argn = 7
        if argn >= 7:
            fn(c, s0, p0, s1, p1, list(pos0 or []), list(pos1 or []))
        else:
            fn(c, s0, p0, s1, p1)
        return True

    def _speed_changed(self, name: str):
        c = self._clip
        if c is None:
            return
        preset = next((p for p in SPEED_PRESETS if p[0] == name), None)
        if preset is None:                 # 切到「自定义」：展开曲线图，不改进度
            self._sync_curve_ui(c)
            return
        _n, pts, fixed = preset
        before = (float(c.speed), list(c.speed_pts or []))
        after = (float(fixed), list(pts or []))
        if before == after and not c.speed_pos:
            return
        # 预设曲线一律等分：清掉横坐标（v0.7.86）
        if not self._push_speed(c, before[0], before[1], after[0], after[1],
                                list(c.speed_pos or []), []):
            c.speed, c.speed_pts, c.speed_pos = after[0], list(after[1]), []
        self._sync_curve_ui(c)

    # ---------- v0.7.40 曲线变速编辑器 ----------
    def _curve_live(self, pts):
        """拖动中只改模型，不压栈"""
        c = self._clip
        if c is None:
            return
        c.speed_pts = [max(0.1, min(10.0, float(v))) for v in pts]
        c.speed_pos = list(self.speed_curve.pos())      # v0.7.86 横坐标一起实时落
        blocks = c.speed_blocks()
        self.t_speed.set(f"曲线 · 均速 {sum(blocks) / max(1, len(blocks)):.2f}x")

    def _curve_commit(self, before, after):
        """松手才记一条 SetSpeed，撤销回到拖动前（含控制点横坐标）"""
        c = self._clip
        if c is None:
            return
        after_pos = list(self.speed_curve.pos())
        before_pos = list(self.speed_curve.before_pos()) or list(c.speed_pos or [])
        c.speed_pts = list(before)          # 先还原，让命令的 do 真正生效
        c.speed_pos = list(before_pos)
        self._push_speed(c, float(c.speed), list(before), float(c.speed),
                         list(after), before_pos, after_pos)
        c.speed_pts = list(after)           # push 已 do 过；重复赋同值无害
        c.speed_pos = list(after_pos)
        self._sync_curve_ui(c)

    def _sync_curve_ui(self, c):
        """选了「自定义」才展开曲线图；其余预设收起"""
        show = c is not None and self.speed_box.currentText() == "自定义"
        self.speed_curve.setVisible(bool(show))
        if show:
            self.speed_curve.set_curve(list(getattr(c, "speed_pts", None) or []),
                                       float(getattr(c, "speed", 1.0) or 1.0),
                                       list(getattr(c, "speed_pos", None) or []))
        # v0.7.86 预设缩略图选中态
        if c is not None:
            cur = self._speed_preset_name(c)
            for name, btn in getattr(self, "_preset_btns", []):
                btn.setChecked(name == cur)
            # 自定义时不显示单一速度，改显示曲线均速（v0.7.86）
            if show:
                blocks = c.speed_blocks()
                self.t_speed.set(f"曲线 · 均速 {sum(blocks) / max(1, len(blocks)):.2f}x")

    def _blend_changed(self, mode: str):
        c = self._clip
        if c is None or mode == c.blend:
            return
        before = c.blend
        if self._blend_push:
            self._blend_push(c, before, mode)
        else:
            c.blend = mode

    def _xfade_changed(self, kind: str, frames: int):
        if self._clip is not None and self._xfade_push:
            self._xfade_push(self._clip, kind, frames)

    # ---------- 蒙版 ----------
    def _mask_before(self, attr: str) -> float:
        if self._clip is None:
            return 0.0
        return self._shown(self._clip, attr)

    def _mask_commit(self, attr: str, before: float, after: float):
        """蒙版滑杆松手：有关键帧就改当前帧的曲线，否则拼一份新字典压 SetMask"""
        c = self._clip
        if c is None or abs(after - before) < 1e-6:
            return
        # v0.7.22：该属性已经打过菱形 → 松手写曲线，不再偷偷改静态字典
        if (c.kf or {}).get(attr):
            before_k = list((c.kf or {}).get(attr) or [])
            after_k = [(f, float(after) if f == self._rel(c) else v)
                       for f, v in before_k]
            if not any(f == self._rel(c) for f, _v in before_k):
                after_k.append((self._rel(c), float(after)))
                after_k.sort(key=lambda p: p[0])
            if self._kf_push:
                self._kf_push(c, attr, before_k or None, after_k or None)
            self._refresh_kf_rows()
            return
        before_m = dict(c.mask) if c.mask else None
        after_m = dict(c.mask) if c.mask else dict(MASK_DEFAULT, shape="rect")
        after_m[attr.split("_", 1)[1]] = round(float(after), 4)
        if self._mask_push:
            self._mask_push(c, before_m, after_m)

    # ---------- v0.7.42 贴纸 / 基础图形 ----------
    def set_sticker_push(self, fn):
        """提交贴纸参数：callable(clip, before_spec, after_spec, before_src, after_src)"""
        self._sticker_push = fn

    def _sticker_spec(self) -> dict:
        c = self._clip
        return dict(getattr(c, "sticker", None) or {}) if c is not None else {}

    def _sticker_before(self, attr: str) -> float:
        return float(self._sticker_spec().get("stroke_w", 0) or 0)

    def _sticker_commit(self, attr: str, before: float, after: float):
        if abs(after - before) < 1e-6:
            return
        spec = self._sticker_spec()
        spec["stroke_w"] = int(round(float(after)))
        self._push_sticker(spec)

    def _push_sticker(self, after: dict):
        """after 已经是「改完的整份 spec」，这里负责重画 PNG 并压一条命令。"""
        c = self._clip
        if c is None or not after:
            return
        before = self._sticker_spec()
        before_src = str(getattr(c, "src", "") or "")
        try:
            new_src = str(stk.render(after, ROOT))
        except Exception:            # noqa: BLE001  渲染失败就别改，保持旧图
            return
        if self._sticker_push:
            self._sticker_push(c, before, after, before_src, new_src)
        c.sticker = dict(after)
        c.src = new_src
        self._sync_sticker_ui(c)

    def _sticker_shape_changed(self, _idx: int):
        if self._clip is None:
            return
        key = self.sk_shape.currentData()
        spec = self._sticker_spec()
        if key and key != spec.get("shape"):
            spec["shape"] = str(key)
            self._push_sticker(spec)

    def _sticker_fill_changed(self, _label: str, hexv: str):
        if self._clip is None:
            return
        spec = self._sticker_spec()
        spec["fill"] = hexv.lower()
        self._push_sticker(spec)

    def _sticker_stroke_changed(self, _label: str, hexv: str):
        if self._clip is None:
            return
        spec = self._sticker_spec()
        spec["stroke"] = hexv.lower()
        self._push_sticker(spec)

    def _sticker_text_changed(self):
        if self._clip is None:
            return
        txt = self.sk_text.text().strip()
        spec = self._sticker_spec()
        shape = str(spec.get("shape") or "")
        if shape == "num":
            spec["num"] = txt or "1"
        else:
            spec["text"] = txt
        if spec == self._sticker_spec():
            return
        self._push_sticker(spec)

    def _sync_sticker_ui(self, c):
        spec = dict(getattr(c, "sticker", None) or {})
        key = str(spec.get("shape") or "arrow")
        i = self.sk_shape.findData(key)
        self.sk_shape.blockSignals(True)
        self.sk_shape.setCurrentIndex(max(0, i))
        self.sk_shape.blockSignals(False)
        self.sk_fill.set_color(str(spec.get("fill") or "#FFD84D"), emit=False)
        self.sk_stroke.set_color(str(spec.get("stroke") or "#111111"), emit=False)
        try:
            self.sk_w.set_param(float(spec.get("stroke_w") or 0), writable=True)
        except Exception:            # noqa: BLE001
            pass
        self.sk_text.blockSignals(True)
        self.sk_text.setText(str(spec.get("num") if key == "num"
                                 else (spec.get("text") or "") or ""))
        self.sk_text.blockSignals(False)

    # ---------- v0.7.43 花字 / 艺术字 ----------
    def set_wordart_push(self, fn):
        """提交花字：callable(clip, before_dict, after_dict, before_src, after_src)"""
        self._wordart_push = fn

    def _wordart_spec(self) -> dict:
        c = self._clip
        if c is None:
            return {}
        spec = dict(getattr(c, "sticker", None) or {})
        return spec if str(spec.get("kind") or "") == "wordart" else {}

    def _push_wordart(self, after: dict):
        """改完的整份 spec → 重画 PNG → 压一条 SetSticker。"""
        c = self._clip
        if c is None or not after:
            return
        before = self._wordart_spec()
        before_src = str(getattr(c, "src", "") or "")
        try:
            new_src = str(stk.render(after, ROOT))
        except Exception:            # noqa: BLE001  渲染失败就别改，保持旧图
            return
        if getattr(self, "_wordart_push", None):
            self._wordart_push(c, before, after, before_src, new_src)
        c.sticker = dict(after)
        c.src = new_src
        self._sync_wordart_ui(c)

    def _wa_text_changed(self):
        if self._clip is None:
            return
        spec = self._wordart_spec()
        if not spec:
            return
        txt = self._wa_text_join()
        if txt == (spec.get("text") or ""):
            return
        spec["text"] = txt
        self._push_wordart(spec)

    def _wa_text_join(self) -> str:
        """v0.7.87：三个输入框 → 多行文本（末尾空行去掉，每行 ≤ MAX_LEN）。"""
        parts = [w.text().strip() for w in (self.wa_text, self.wa_text2, self.wa_text3)]
        parts = [p[: wa.MAX_LEN] for p in parts[: wa.MAX_LINES]]
        while len(parts) > 1 and not parts[-1]:
            parts.pop()
        return "\n".join(parts).strip() or "花字"

    def _wa_layout_changed(self, *_):
        """v0.7.87：行距滑杆 → 重建 PNG。"""
        if self._clip is None:
            return
        spec = self._wordart_spec()
        if not spec:
            return
        self.wa_lgap_lab.setText(f"{self.wa_lgap.value() / 100.0:.2f}×")
        gap = round(self.wa_lgap.value() / 100.0, 2)
        if abs(float(spec.get("line_gap") or 1.15) - gap) < 1e-6:
            return
        spec["line_gap"] = gap
        self._push_wordart(spec)

    def _wa_align_pick(self, key: str):
        """v0.7.87：对齐按钮 → 重建 PNG。"""
        if self._clip is None:
            return
        self.wa_align_btns[key].setChecked(True)
        spec = self._wordart_spec()
        if not spec or str(spec.get("align") or "center") == key:
            return
        spec["align"] = key
        self._push_wordart(spec)

    def _wa_style_changed(self, _idx: int):
        if self._clip is None:
            return
        key = self.wa_style.currentData()
        spec = self._wordart_spec()
        if not spec or not key or key == spec.get("style"):
            return
        spec["style"] = str(key)
        self._push_wordart(spec)

    def _wa_fill_changed(self, _label: str, hexv: str):
        spec = self._wordart_spec()
        if not spec:
            return
        spec["fill"] = hexv.lower()
        self._push_wordart(spec)

    def _wa_fill2_changed(self, _label: str, hexv: str):
        spec = self._wordart_spec()
        if not spec:
            return
        spec["fill2"] = hexv.lower()
        self._push_wordart(spec)

    def _wa_stroke_changed(self, _label: str, hexv: str):
        spec = self._wordart_spec()
        if not spec:
            return
        spec["stroke"] = hexv.lower()
        self._push_wordart(spec)

    def _wa_before(self, attr: str) -> float:
        return float(self._wordart_spec().get("stroke_w", 0) or 0)

    def _wa_commit(self, attr: str, before: float, after: float):
        if abs(after - before) < 1e-6:
            return
        spec = self._wordart_spec()
        if not spec:
            return
        spec["stroke_w"] = int(round(float(after)))
        self._push_wordart(spec)

    def _sync_wordart_ui(self, c):
        spec = self._wordart_spec()
        if not spec:
            return
        i = self.wa_style.findData(str(spec.get("style") or "pop"))
        self.wa_style.blockSignals(True)
        self.wa_style.setCurrentIndex(max(0, i))
        self.wa_style.blockSignals(False)
        self.wa_text.blockSignals(True)
        self.wa_text2.blockSignals(True)
        self.wa_text3.blockSignals(True)
        rows = str(spec.get("text") or "").split("\n")[: wa.MAX_LINES]
        for w, i in ((self.wa_text, 0), (self.wa_text2, 1), (self.wa_text3, 2)):
            w.setText(rows[i] if i < len(rows) else "")
        self.wa_text.blockSignals(False)
        self.wa_text2.blockSignals(False)
        self.wa_text3.blockSignals(False)
        # v0.7.87 行距 / 对齐回显
        self.wa_lgap.blockSignals(True)
        try:
            lv = float(spec.get("line_gap") or 1.15)
        except (TypeError, ValueError):
            lv = 1.15
        lv = max(self.wa_lgap.minimum() / 100.0, min(self.wa_lgap.maximum() / 100.0, lv))
        self.wa_lgap.setValue(int(round(lv * 100)))
        self.wa_lgap_lab.setText(f"{self.wa_lgap.value() / 100.0:.2f}×")
        self.wa_lgap.blockSignals(False)
        al = str(spec.get("align") or "center")
        if al not in self.wa_align_btns:
            al = "center"
        self.wa_align_btns[al].setChecked(True)
        self.wa_fill.set_color(str(spec.get("fill") or "#FFD84D"), emit=False)
        self.wa_fill2.set_color(str(spec.get("fill2") or "#FF5A5A"), emit=False)
        self.wa_stroke.set_color(str(spec.get("stroke") or "#111111"), emit=False)
        try:
            self.wa_w.set_param(float(spec.get("stroke_w") or 0), writable=True)
        except Exception:            # noqa: BLE001
            pass
        # v0.7.44 动画三个下拉
        for box, key, table in ((self.wa_in, "anim_in", wan.IN_ANIMS),
                                (self.wa_out, "anim_out", wan.OUT_ANIMS),
                                (self.wa_loop, "loop", wan.LOOP_ANIMS)):
            box.blockSignals(True)
            j = box.findData(str(spec.get(key) or "none"))
            box.setCurrentIndex(j if j >= 0 else 0)
            box.blockSignals(False)
        self.wa_dur.blockSignals(True)
        try:
            d = float(spec.get("anim_dur") or 0.3)
        except (TypeError, ValueError):
            d = 0.3
        k = min(range(self.wa_dur.count()),
                key=lambda n: abs(float(self.wa_dur.itemData(n) or 0) - d))
        self.wa_dur.setCurrentIndex(k)
        self.wa_dur.blockSignals(False)
        # v0.7.49 幅度 / 循环周期：按最接近档位回显（v0.7.73 加逐字间隔；v0.7.74 幅度改连续滑杆）
        self.wa_amt.blockSignals(True)
        try:
            av = float(spec.get("anim_amt") or 1.0)
        except (TypeError, ValueError):
            av = 1.0
        av = max(self.wa_amt.minimum() / 100.0, min(self.wa_amt.maximum() / 100.0, av))
        self.wa_amt.setValue(int(round(av * 100)))
        self.wa_amt_lab.setText(f"{self.wa_amt.value() / 100.0:.2f}×")
        self.wa_amt.blockSignals(False)
        for box, key, default in ((self.wa_sec, "loop_sec", wan.LOOP_PERIOD),
                                  (self.wa_gap, "char_gap", 0.0)):
            box.blockSignals(True)
            try:
                v = float(spec.get(key) or default)
            except (TypeError, ValueError):
                v = default
            j = min(range(box.count()),
                    key=lambda n: abs(float(box.itemData(n) or 0) - v))
            box.setCurrentIndex(j)
            box.blockSignals(False)

    # ---------- v0.7.44 花字出入场动画 ----------
    def set_wordart_anim_push(self, fn):
        """提交动画：callable(clip, before_kf, after_kf, before_spec, after_spec)"""
        self._wordart_anim_push = fn

    def _wa_anim_changed(self, _i: int = 0):
        c = self._clip
        # 滑杆数值先回显，无选中时也要能给到反馈
        self.wa_amt_lab.setText(f"{float(self.wa_amt.value()) / 100.0:.2f}×")
        spec = self._wordart_spec()
        if c is None or not spec:
            return
        after = dict(spec)
        after["anim_in"] = str(self.wa_in.currentData() or "none")
        after["anim_out"] = str(self.wa_out.currentData() or "none")
        after["loop"] = str(self.wa_loop.currentData() or "none")
        try:
            after["anim_dur"] = float(self.wa_dur.currentData() or 0.3)
        except (TypeError, ValueError):
            after["anim_dur"] = 0.3
        # v0.7.49 幅度 / 循环周期：等于默认值就不写进 spec，老工程字段不膨胀
        try:
            a_v = float(self.wa_amt.value()) / 100.0
        except (TypeError, ValueError):
            a_v = 1.0
        self.wa_amt_lab.setText(f"{a_v:.2f}×")
        if abs(a_v - 1.0) < 1e-6:
            after.pop("anim_amt", None)
        else:
            after["anim_amt"] = a_v
        try:
            s_v = float(self.wa_sec.currentData() or wan.LOOP_PERIOD)
        except (TypeError, ValueError):
            s_v = wan.LOOP_PERIOD
        if abs(s_v - wan.LOOP_PERIOD) < 1e-6:
            after.pop("loop_sec", None)
        else:
            after["loop_sec"] = s_v
        # v0.7.73 逐字间隔：0（自动）不写进 spec
        try:
            g_v = float(self.wa_gap.currentData() or 0.0)
        except (TypeError, ValueError):
            g_v = 0.0
        if g_v <= 0:
            after.pop("char_gap", None)
        else:
            after["char_gap"] = round(g_v, 3)
        fps = max(1, int(get_ui_fps() or 25))
        before_kf = copy.deepcopy(c.kf or {})
        fi, fo = wan.fades(c, after, fps)
        if fi:
            after["fade_in"] = int(fi)
        else:
            after.pop("fade_in", None)
        if fo:
            after["fade_out"] = int(fo)
        else:
            after.pop("fade_out", None)
        new_kf, new_anim = wan.build(c, after, fps)
        after["anim_kf"] = new_anim
        if not new_anim:
            after.pop("anim_kf", None)
        if new_kf == before_kf and after == spec:
            return
        if getattr(self, "_wordart_anim_push", None):
            self._wordart_anim_push(c, before_kf, new_kf, spec, after)
        c.kf = copy.deepcopy(new_kf)
        c.sticker = dict(after)
        self._sync_wordart_ui(c)

    # ---------- v0.7.50 多选批量（花字 / 贴纸 统一换模板与配色）----------
    def set_batch_push(self, fn):
        """提交批量：callable(pairs, field)，pairs=[(clip, before, after, b_src, a_src)]"""
        self._batch_push = fn

    @staticmethod
    def _kind_of(c) -> str:
        spec = getattr(c, "sticker", None) or {}
        if str(spec.get("kind") or "") == "wordart":
            return "wordart"
        return "sticker" if spec else ""

    def _sync_batch_ui(self, count: int = 0):
        """多选且全是花字 / 全是贴纸时才亮批量卡；混选或含普通片段就收起。"""
        clips = [c for c in self._sel_clips if self._kind_of(c)]
        kinds = {self._kind_of(c) for c in clips}
        mode = ""
        if count > 1 and len(clips) == count:
            if kinds == {"wordart"}:
                mode = "wordart"
            elif kinds == {"sticker"}:
                mode = "sticker"
        self._ba_mode = mode
        self.batch_card.setVisible(bool(mode))
        if not mode:
            return
        table = wa.STYLES if mode == "wordart" else stk.SHAPES
        cur = dict(getattr(clips[0], "sticker", None) or {})
        # 下拉重建：保留用户上一次的选择，没有就用第一段的值
        want = self.ba_style.currentData() if self.ba_style.count() else None
        if not want:
            want = cur.get("style") if mode == "wordart" else cur.get("shape")
        self.ba_style.blockSignals(True)
        self.ba_style.clear()
        for k, v in table.items():
            self.ba_style.addItem(v, k)
        j = self.ba_style.findData(str(want or ""))
        self.ba_style.setCurrentIndex(j if j >= 0 else 0)
        self.ba_style.blockSignals(False)
        self.ba_fill.set_color(str(cur.get("fill") or "#FFD84D"), emit=False)
        self.ba_fill2.set_color(str(cur.get("fill2") or "#FF5A5A"), emit=False)
        self.ba_stroke.set_color(str(cur.get("stroke") or "#111111"), emit=False)
        self.ba_fill2.setVisible(mode == "wordart")
        self.ba_hint.setText(("一次撤销；改哪个字段就重画哪张图，文字与动画不变"
                              if mode == "wordart" else
                              "一次撤销；改形状 / 颜色会重画图片，位置与关键帧不变"))
        self.hint.setText(f"已选 {count} 段"
                          f"{'花字' if mode == 'wordart' else '贴纸'}："
                          "下面可批量换模板与配色；单段参数请单选查看")

    def _sync_caption_batch(self, count: int = 0):
        """v0.7.73 多选字幕：只亮「字幕样式」卡，样式改动由主窗扩散到全部。

        与花字 / 贴纸的批量卡互斥——那两类走 `_sync_batch_ui`，形态不同：
        字幕的多选就是同一张样式面板在改，不需要另做一张批量卡。
        """
        caps = [c for c in self._sel_clips if getattr(c, "track", "") == "caption"]
        if not (count > 1 and len(caps) == count) or self._ba_mode:
            return
        self._batch_caption = True
        self.text_card.setVisible(True)
        # 多选字幕只调样式：变换 / 声音 / 混合对整组没意义，收起免得误改单条
        self.transform.setVisible(False)
        self.av.setVisible(False)
        self.blend_card.setVisible(False)
        self.text_panel.bind(caps[0])
        self.sel_bar.setText(f"{count} 段字幕")
        self.sel_bar.setToolTip("多选字幕：样式统一改")
        self.hint.setVisible(True)
        self.hint.setText(f"已选 {count} 段字幕：这里的样式改动会应用到全部，一次撤销")

    def _apply_batch(self, field: str, value):
        """把 field=value 应用到同类的全部选中片段：逐段重画 PNG → 一条批量命令。"""
        clips = [c for c in self._sel_clips if self._kind_of(c) == self._ba_mode]
        if not clips:
            return
        root = ROOT
        pairs = []
        for c in clips:
            before = dict(getattr(c, "sticker", None) or {})
            if before.get(field) == value:
                continue
            after = dict(before)
            after[field] = value
            try:
                src = str(stk.render(after, root))
            except Exception:            # noqa: BLE001  单段画失败就跳过，别毁整批
                continue
            pairs.append((c, before, after, str(getattr(c, "src", "") or ""), src))
        if not pairs:
            return
        if getattr(self, "_batch_push", None):
            self._batch_push(pairs, field)
        for c, _b, a, _bs, s in pairs:
            c.sticker = dict(a)
            c.src = s
        c0 = pairs[0][0]
        self.ba_fill.set_color(str((c0.sticker or {}).get("fill") or "#FFD84D"),
                               emit=False)
        self.ba_fill2.set_color(str((c0.sticker or {}).get("fill2") or "#FF5A5A"),
                                emit=False)
        self.ba_stroke.set_color(str((c0.sticker or {}).get("stroke") or "#111111"),
                                 emit=False)

    def _ba_style_changed(self, _i: int = 0):
        key = self.ba_style.currentData()
        if not key or not self._ba_mode:
            return
        self._apply_batch("style" if self._ba_mode == "wordart" else "shape", str(key))

    def _ba_color_changed(self, field: str, hexv: str):
        if not self._ba_mode:
            return
        self._apply_batch(field, str(hexv))

    # ---------- v0.7.40 色度键（绿幕）----------
    def set_chroma_push(self, fn):
        """提交色度键：callable(clip, before_dict, after_dict)"""
        self._chroma_push = fn

    def _chroma_dict(self):
        c = self._clip
        return dict(c.chroma) if (c is not None and c.chroma) else None

    def _chroma_before(self, attr: str) -> float:
        d = self._chroma_dict() or dict(CHROMA_DEFAULT)
        return float(d.get(attr.split("_", 1)[1], 0.0) or 0.0)

    def _chroma_commit(self, attr: str, before: float, after: float):
        c = self._clip
        if c is None or abs(after - before) < 1e-6:
            return
        before_d = self._chroma_dict()
        after_d = dict(before_d or CHROMA_DEFAULT)
        after_d[attr.split("_", 1)[1]] = round(float(after), 3)
        self._push_chroma(before_d, after_d)

    def _push_chroma(self, before, after):
        c = self._clip
        if c is None:
            return
        if self._chroma_push:
            self._chroma_push(c, before, after)
        c.chroma = dict(after) if after else None   # push 已 do 过，这里兜底对齐
        self._sync_chroma_ui(c)

    def _chroma_toggled(self, on: bool):
        c = self._clip
        if c is None:
            return
        before = self._chroma_dict()
        after = dict(before or CHROMA_DEFAULT) if on else None
        self._push_chroma(before, after)

    # ---------- v0.7.83 边框 / 阴影 ----------
    def _edge_before(self, attr: str) -> float:
        if self._clip is None:
            return 0.0
        return float(getattr(self._clip, attr, 0.0) or 0.0)

    def _edge_toggled(self, _on: bool = False):
        """两个复选框共用一个槽：对当前控件状态各压一条 SetParam（只压真正变了的那项）。"""
        c = self._clip
        if c is None or not self._undo_push:
            return
        for attr, box in (("border_on", self.eg_on), ("shadow_on", self.sd_on)):
            now = bool(box.isChecked())
            old = bool(getattr(c, attr, False))
            if now == old:
                continue
            self._undo_push(c, attr, old, now)
        self._sync_edge_ui(c)

    def _edge_color_changed(self, attr: str, hexv: str):
        c = self._clip
        if c is None or not self._undo_push:
            return
        old = str(getattr(c, attr, "") or "")
        new = str(hexv or "").lower()
        if not new or old.lower() == new:
            return
        self._undo_push(c, attr, old, new)

    def _sync_edge_ui(self, c):
        on_b = bool(c is not None and getattr(c, "border_on", False))
        on_s = bool(c is not None and getattr(c, "shadow_on", False))
        for box, val in ((self.eg_on, on_b), (self.sd_on, on_s)):
            box.blockSignals(True)
            box.setChecked(val)
            box.blockSignals(False)
        rows = (("border_w", self.eg_w, on_b), ("shadow_blur", self.sd_blur, on_s),
                ("shadow_dx", self.sd_dx, on_s), ("shadow_dy", self.sd_dy, on_s),
                ("shadow_opacity", self.sd_op, on_s))
        for attr, r, writable in rows:
            try:
                r.set_param(float(getattr(c, attr, 0.0) or 0.0) if c is not None else 0.0,
                            bool(writable))
            except Exception:            # noqa: BLE001 —— 控件未就绪时忽略
                pass
        self.eg_color.set_color(str(getattr(c, "border_color", "#FFFFFF")
                                    if c is not None else "#FFFFFF"), emit=False)
        self.sd_color.set_color(str(getattr(c, "shadow_color", "#000000")
                                    if c is not None else "#000000"), emit=False)
        # 没开的时候行也留着（剪映是常显，只灰掉），避免整卡高度来回跳
        for w in (self.eg_w, self.eg_color):
            w.setEnabled(on_b)
        for w in (self.sd_blur, self.sd_dx, self.sd_dy, self.sd_op, self.sd_color):
            w.setEnabled(on_s)

    def _chroma_color_changed(self, _label: str, hexv: str):
        c = self._clip
        if c is None:
            return
        before = self._chroma_dict()
        after = dict(before or CHROMA_DEFAULT)
        after["color"] = hexv.lower()
        self._push_chroma(before, after)

    def _sync_chroma_ui(self, c):
        on = bool(c is not None and getattr(c, "chroma", None))
        d = dict((getattr(c, "chroma", None) or CHROMA_DEFAULT)) if c is not None \
            else dict(CHROMA_DEFAULT)
        self.ch_on.blockSignals(True)
        self.ch_on.setChecked(on)
        self.ch_on.blockSignals(False)
        for r, k in ((self.ch_sim, "similarity"), (self.ch_blend, "blend"),
                     (self.ch_spill, "spill")):
            try:
                r.set_param(float(d.get(k, 0.0) or 0.0), writable=on)
            except Exception:            # noqa: BLE001 —— 控件未就绪时忽略
                pass
        self.ch_color.set_color(str(d.get("color") or "#00FF00"), emit=False)
        for w in (self.ch_color, self.ch_sim, self.ch_blend, self.ch_spill):
            w.setEnabled(on)

    def _mask_shape_changed(self, name: str):
        c = self._clip
        if c is None:
            return
        shape = MASK_SHAPES.get(name)
        before = dict(c.mask) if c.mask else None
        if shape is None:
            after = None
        else:
            after = dict(before or MASK_DEFAULT)
            after["shape"] = shape
            # v0.7.82：从「无」直接切圆角矩形时铺满画面（剪映圆角是对整个画中画切角，
            # 不是给 90% 的框切角），羽化归零，半径给 15%
            if shape == "round" and before is None:
                after.update({"x": 0.5, "y": 0.5, "w": 1.0, "h": 1.0,
                              "feather": 0.0, "rot": 0.0, "radius": 0.15})
            if shape == "poly" and not after.get("pts"):
                after["pts"] = []
            if shape != "poly":
                after.pop("pts", None)
            if shape == "text":
                after.setdefault("text", "文字")
                after.setdefault("text_scale", 0.6)
            else:
                after.pop("text", None)
                after.pop("text_scale", None)
        self.m_poly_w.setVisible(shape == "poly")
        self.m_text_w.setVisible(shape == "text")
        # v0.7.77：斜切只在文字蒙版下有意义（矩形/钢笔走 geq，没有错切支持）
        self.m_skew.setVisible(shape == "text")
        self.m_r.setVisible(shape == "round")
        if shape != "poly" and self.m_edit.isChecked():
            self.m_edit.setChecked(False)
        if shape == "poly":
            self._sync_poly_lab(after or {})
        if shape == "text":
            self._sync_text_ui(after or {})
        if self._mask_push:
            self._mask_push(c, before, after)
            # v0.8.2：加/去蒙版会让泛光在「真 bloom / 光晕近似」之间切换，提示要跟着变
            self._fx_refresh(c)

    # ---------- v0.7.51 钢笔（多边形）蒙版 ----------
    def _sync_poly_lab(self, mask: dict | None):
        n = len((mask or {}).get("pts") or [])
        self.m_smooth.blockSignals(True)
        self.m_smooth.setChecked(bool((mask or {}).get("smooth")))
        self.m_smooth.blockSignals(False)
        # v0.7.75 形状关键帧计数
        _c = self._clip
        _kf = _c.mask_shape_frames() if (_c is not None and hasattr(_c, "mask_shape_frames")) else []
        if len(_kf) >= 2:
            self.m_shape_lab.setText(
                f"形状关键帧 {len(_kf)} 个 · 帧 "
                + "、".join(str(f) for f in _kf[:6]) + ("…" if len(_kf) > 6 else "")
                + "（点之间逐点线性变形）")
            self.m_shape_lab.setStyleSheet("color:#4E9BE8;")
        elif len(_kf) == 1:
            self.m_shape_lab.setText(f"形状关键帧 1 个（帧 {_kf[0]}）· 再加一个才会动")
            self.m_shape_lab.setStyleSheet("color:#E8A33D;")
        else:
            self.m_shape_lab.setText("形状关键帧 0 个（静态形状）")
            self.m_shape_lab.setStyleSheet("")
        self.m_shape_del.setEnabled(bool(_kf))
        self.m_shape_clr.setEnabled(bool(_kf))
        if n < 3:
            self.m_pts_lab.setText(f"{n} 个点 · 至少 3 点才围成区域")
            self.m_pts_lab.setStyleSheet("color:#E8A33D;")
        else:
            tan = (mask or {}).get("tan")
            tuned = 0
            if isinstance(tan, list) and len(tan) == n:
                tuned = len([t for t in tan
                             if t is not None and abs(float(t[0])) + abs(float(t[1])) > 1e-9])
            extra = f" · 手调手柄 {tuned} 个" if tuned else " · 手柄未手调（自动平滑）"
            self.m_pts_lab.setText(f"{n} 个点 · 已闭合（首尾自动相连）{extra}")
            self.m_pts_lab.setStyleSheet("")

    def _mask_edit_toggled(self, on: bool):
        c = self._clip
        if c is None or not c.mask:
            self.m_edit.setChecked(False)
            return
        self.m_edit.setText("结束画点" if on else "在画面画点")
        self.maskEditToggled.emit(c, bool(on))

    def _mask_clear_pts(self):
        c = self._clip
        if c is None or not c.mask:
            return
        before = dict(c.mask)
        after = dict(c.mask, pts=[])
        if self._mask_push:
            self._mask_push(c, before, after)
        self._sync_poly_lab(after)

    def _mask_smooth_changed(self, on: bool):
        """v0.7.68 钢笔曲线段：点之间用 Catmull-Rom 平滑，关闭则回到折线"""
        c = self._clip
        if c is None or not c.mask:
            return
        before = dict(c.mask)
        after = dict(c.mask)
        if on:
            after["smooth"] = True
        else:
            after.pop("smooth", None)
        if self._mask_push:
            self._mask_push(c, before, after)
        self.maskSmoothToggled.emit(bool(on))

    def apply_mask_pts(self, pts: list, commit: bool = True):
        """画布上加点 / 拖点 / 删点后由主窗口回灌（pts 为整幅画布归一化坐标）"""
        c = self._clip
        if c is None or not c.mask:
            return
        clean = [[round(float(p[0]), 5), round(float(p[1]), 5)]
                 for p in pts if p is not None and len(p) >= 2]
        if commit:
            before = dict(c.mask)
            base = dict(c.mask)
            tan = base.get("tan")
            if isinstance(tan, list) and len(tan) != len(clean):
                base.pop("tan", None)      # 点数变了，手柄表对不上就退回自动
            after = dict(base, pts=clean)
            if self._mask_push:
                self._mask_push(c, before, after)
        self._sync_poly_lab(dict(c.mask or {}, pts=clean))

    def mask_pts(self) -> list:
        c = self._clip
        return list((c.mask or {}).get("pts") or []) if c is not None else []

    # ---------- v0.7.52 文字蒙版 ----------
    def _sync_text_scale_lab(self, v: int):
        self.m_t_scale_lab.setText(f"{int(v)}% 画幅高")

    def _sync_text_ui(self, mask: dict | None):
        m = mask or {}
        self.m_text.blockSignals(True)
        self.m_text.setText(str(m.get("text") or "文字"))
        self.m_text.blockSignals(False)
        c = self._clip
        # v0.7.77：已打字号关键帧时，滑杆显示"当前帧"的字号而不是静态基线
        scale = float(m.get("text_scale", 0.6) or 0.6)
        if c is not None and (c.kf or {}).get("mask_scale"):
            scale = float(c.mask_value("scale", self._rel(c)))
        self.m_t_scale.blockSignals(True)
        self.m_t_scale.setValue(int(round(scale * 100)))
        self.m_t_scale.blockSignals(False)
        self._sync_text_scale_lab(self.m_t_scale.value())
        self._sync_text_kf_btn()

    def _sync_text_kf_btn(self):
        c = self._clip
        has = bool(c is not None and (c.kf or {}).get("mask_scale"))
        self.m_t_kf.setText("◆" if has else "◇")
        self.m_t_kf.setToolTip("字号已有关键帧：点一下删掉当前帧" if has
                               else "在当前帧打 / 删字号关键帧")
        self.m_t_kf.setEnabled(bool(c is not None))

    def _kf_text_scale(self):
        """字号关键帧打点 / 删点（复用通用菱形逻辑，键名 mask_scale）"""
        self._kf_toggle("mask_scale")
        self.m_t_scale.blockSignals(True)
        if self._clip is not None:
            self.m_t_scale.setValue(
                int(round(self._clip.mask_value("scale", self._rel(self._clip)) * 100)))
        self.m_t_scale.blockSignals(False)
        self._sync_text_scale_lab(self.m_t_scale.value())
        self._sync_text_kf_btn()

    def _mask_text_changed(self):
        c = self._clip
        if c is None or not c.mask or c.mask.get("shape") != "text":
            return
        txt = self.m_text.text().strip()
        if txt == str(c.mask.get("text") or ""):
            return
        before = dict(c.mask)
        after = dict(c.mask, text=txt)
        if self._mask_push:
            self._mask_push(c, before, after)

    def _mask_scale_changed(self):
        c = self._clip
        if c is None or not c.mask or c.mask.get("shape") != "text":
            return
        val = round(self.m_t_scale.value() / 100.0, 2)
        # v0.7.77：字号已有关键帧 → 写当前帧曲线（不再覆盖静态基线）
        if (c.kf or {}).get("mask_scale"):
            before_k = list(c.kf.get("mask_scale") or [])
            after_k = [(f, float(val) if f == self._rel(c) else v) for f, v in before_k]
            if not any(f == self._rel(c) for f, _v in before_k):
                after_k.append((self._rel(c), float(val)))
                after_k.sort(key=lambda p: p[0])
            if self._kf_push:
                self._kf_push(c, "mask_scale", before_k or None, after_k or None)
            self._sync_text_kf_btn()
            return
        if abs(val - float(c.mask.get("text_scale", 0.6) or 0.6)) < 1e-6:
            return
        before = dict(c.mask)
        after = dict(c.mask, text_scale=val)
        if self._mask_push:
            self._mask_push(c, before, after)

    def _mask_invert_changed(self, on: bool):
        c = self._clip
        if c is None or not c.mask:
            return
        before = dict(c.mask)
        after = dict(c.mask, invert=bool(on))
        if self._mask_push:
            self._mask_push(c, before, after)

    # ---------- 画面裁剪（v0.7.19）----------
    @staticmethod
    def _crop_dict(clip: Clip) -> dict:
        raw = dict(getattr(clip, "crop", None) or {})
        return {"x": float(raw.get("x", 0.0)), "y": float(raw.get("y", 0.0)),
                "w": float(raw.get("w", 1.0)), "h": float(raw.get("h", 1.0))}

    def _crop_before(self, attr: str) -> float:
        if self._clip is None:
            return 0.0
        return self._crop_dict(self._clip)[attr.split("_", 1)[1]]

    def _crop_commit(self, attr: str, before: float, after: float):
        c = self._clip
        if c is None or abs(after - before) < 1e-6:
            return
        before_c = dict(c.crop) if c.crop else None
        after_c = self._crop_dict(c)
        key = attr.split("_", 1)[1]
        after_c[key] = round(float(after), 4)
        # 约束：裁切框不能越出源画面
        after_c["w"] = min(after_c["w"], max(0.05, 1.0 - after_c["x"]))
        after_c["h"] = min(after_c["h"], max(0.05, 1.0 - after_c["y"]))
        if self._crop_push:
            self._crop_push(c, before_c, after_c)

    def _crop_toggled(self, on: bool):
        c = self._clip
        if c is None:
            return
        before = dict(c.crop) if c.crop else None
        after = self._crop_dict(c) if on else None
        if self._crop_push:
            self._crop_push(c, before, after)


    def _duck_toggled(self, on: bool):
        c = self._clip
        if c is None:
            return
        before = bool(getattr(c, "duck", False))
        if before == bool(on):
            return
        if self._duck_push:
            self._duck_push(c, before, bool(on))
        else:
            c.duck = bool(on)

    def _crop_reset_clicked(self):
        c = self._clip
        if c is None:
            return
        before = dict(c.crop) if c.crop else None
        after = {"x": 0.0, "y": 0.0, "w": 1.0, "h": 1.0}
        if self._crop_push:
            self._crop_push(c, before, after)
        self.crop_on.blockSignals(True)
        self.crop_on.setChecked(False)
        self.crop_on.blockSignals(False)

    def _mask_edited(self, before: dict | None, after: dict | None):
        """外部提交（main_window 的 SetMask 命令）"""
        if self._mask_push:
            self._mask_push(self._clip, before, after)

    # ---------- v0.7.92 字幕说话人 ----------
    def _sync_speaker(self, clip):
        """把片段的 speaker 回填到下拉（0 = 未标注）"""
        from ..engine import speakers as _sp
        n = _sp.speaker_of(clip)
        idx = 0
        for i in range(self.sp_box.count()):
            if int(self.sp_box.itemData(i) or 0) == n:
                idx = i
                break
        self.sp_box.blockSignals(True)
        self.sp_box.setCurrentIndex(idx)
        self.sp_box.blockSignals(False)
        self.sp_box.setEnabled(not self._batch_caption)

    def _speaker_changed(self, _idx: int):
        """手改说话人：一条 SetClipText；字色若是自动配的（在配色表里）就跟着换"""
        c = self._clip
        if c is None or self._batch_caption:
            return
        from ..engine import speakers as _sp
        n = int(self.sp_box.currentData() or 0)
        before = dict(getattr(c, "text", None) or {})
        after = dict(before)
        if n:
            after["speaker"] = n
            cur_col = str(before.get("color") or "")
            if not cur_col or cur_col.upper() in [s.upper() for s in _sp.SPEAKER_COLORS]:
                after["color"] = _sp.speaker_color(n)
        else:
            after.pop("speaker", None)
        if after == before:
            return
        if getattr(self, "_text_push", None):
            self._text_push(c, before, after)
        else:
            c.text = after

    def _name_edited(self, text: str):
        if self._clip is None:
            return
        before = self._clip.name or ""
        if text == before:          # 回车 + 失焦会各触发一次，靠这条去重
            return
        if self._name_push:
            self._name_push(self._clip, before, text)
        else:
            self._clip.name = text

    # ---------- 文本朗读（v0.7.11 · P2 #18）----------
    def _ensure_voices(self):
        """第一次选中字幕时才去问系统要语音列表（子进程约 0.5s，不拖慢启动）"""
        if self._voices_filled:
            return
        self._voices_filled = True
        self.tts_voice.blockSignals(True)
        self.tts_voice.clear()
        got = tts_voices()
        zh = [v for v in got if v.get("zh")]
        for v in (zh or got):
            tag = v["name"].replace("Microsoft ", "")
            if not v.get("zh"):
                tag += "（英文）"
            self.tts_voice.addItem(tag, v["name"])
        if not self.tts_voice.count():
            self.tts_voice.addItem("系统没有可用语音", "")
        self.tts_voice.blockSignals(False)

    def _speak_clicked(self):
        c = self._clip
        if c is None:
            return
        if not (c.name or "").strip():
            return
        if self.on_speak:
            self.on_speak(c, self.tts_voice.currentData() or "",
                          float(self.tts_speed.currentData() or 1.0))

    def _live(self, attr: str, value: float):
        """拖动中：直接改模型，让预览/后续渲染能读到，但不记历史。

        该属性已有关键帧时，改值等于"在当前帧打点"（剪映行为），
        否则才是改静态字段。
        """
        if self._clip is None:
            return
        if (self._clip.kf or {}).get(attr):
            self._clip.set_kf(attr, self._rel(self._clip), float(value))
        else:
            setattr(self._clip, attr, value)
        if self._live_hook:
            self._live_hook(self._clip, attr, value)

    def _commit(self, attr: str, before: float, after: float):
        c = self._clip
        if c is None:
            return
        if (c.kf or {}).get(attr):
            # 拖动过程已经把值写进"当前帧"这条关键帧（见 _live）。
            # 拖动前的曲线 = 当前曲线去掉当前帧那一条，撤销才是原样。
            rel = self._rel(c)
            now = list(c.kf.get(attr) or [])
            base = [(f, v) for f, v in now if f != rel]
            if self._kf_push:
                self._kf_push(c, attr, base or None, now or None)
            return
        if self._undo_push:
            self._undo_push(c, attr, before, after)
    # ---------- 状态 ----------
    def clear(self, count: int = 0):
        self._clip = None
        self.sel_bar.setText("未选中片段" if not count else f"已选 {count} 段")
        self.caption_card.setVisible(False)
        self.text_card.setVisible(False)
        self.text_panel.clear()
        self.tts_card.setVisible(False)
        self.tts_btn.setEnabled(False)
        self.mc_card.setVisible(False)
        self.t_text.set("", editable=False)
        self.xfade_card.setVisible(False)
        self.smart_card.setVisible(False)
        self.fx_card.setVisible(False)
        self.sticker_card.setVisible(False)
        self.wordart_card.setVisible(False)
        self.batch_card.setVisible(False)
        self.t_xfade.set("", 0)
        for r in (self.t_x, self.t_y2, self.t_scale, self.t_rot, self.t_gain, self.t_y):
            r.set("—", 50, dim=True)
            r.slider.setEnabled(False)
            r.set_kf_on(False)
        self.t_pos.set("—", "—", dim=True)
        self.t_speed.set("—", dim=True)
        self.speed_box.blockSignals(True)
        self.speed_box.setCurrentText("原速")
        self.speed_box.blockSignals(False)
        self.speed_box.setEnabled(False)
        self.t_blend.set("—", dim=True)
        self.duck_cb.setVisible(False)
        self.blend_box.blockSignals(True)
        self.blend_box.setCurrentText("正常")
        self.blend_box.blockSignals(False)
        self.blend_box.setEnabled(False)
        self.mask_card.setVisible(False)
        self.edge_card.setVisible(False)
        self.stab_region_box.setVisible(False)
        self.m_shape.blockSignals(True)
        self.m_shape.setCurrentIndex(0)
        self.m_shape.blockSignals(False)
        self.m_invert.blockSignals(True)
        self.m_invert.setChecked(False)
        self.m_invert.blockSignals(False)
        for r in self._mask_rows:
            r.set("—", 50, dim=True)
            r.slider.setEnabled(False)
            r.set_kf_on(False)
            if r.key is not None:
                r.key.setEnabled(False)
        self.crop_card.setVisible(False)
        self.crop_on.blockSignals(True)
        self.crop_on.setChecked(False)
        self.crop_on.blockSignals(False)
        for r in self._crop_rows:
            r.set("—", 50, dim=True)
            r.slider.setEnabled(False)
        for r in (self.d_start, self.d_dur, self.d_in, self.d_out):
            r.set("—", dim=True)
        self.hint.setText("在时间轴点选一段后显示参数" if not count
                          else "多选时不显示单段参数，改成单选查看")
        self._sync_pages()          # v0.8.21：卡全收了，只留「基础」可点

    def refresh(self, clip: Clip | None, count: int = 0, clips: list | None = None):
        # v0.7.50 多选批量要拿到整组片段；老调用不传就退化成「不显示批量卡」
        self._sel_clips = [c for c in (clips or []) if c is not None]
        self._ba_mode = ""
        self._batch_caption = False
        if clip is None:
            self.clear(count)
            self._sync_batch_ui(count)
            self._sync_caption_batch(count)      # v0.7.73 多选字幕：只开样式卡
            # v0.8.37：clear() 里的 _sync_pages 是在「批量卡还没点亮」时算的，
            # 于是多选花字/贴纸时「文字」页签被判成空页置了灰 —— 卡片明明已经
            # 显示出来了，页签却点不进去（v0.8.37 给 _switch_page 加护栏后变成
            # 真的进不去）。批量卡 / 字幕批量卡状态定下来之后再同步一次。
            self._sync_pages()
            self.hint.setVisible(True)
            return
        self._clip = clip
        self.batch_card.setVisible(False)
        if clip.track == "adjust":
            self.hint.setText("调整层：对下方所有已合成画面统一施加调色 / LUT / 特效；"
                              "自身不参与变换、蒙版、裁剪与声音")
            self.hint.setVisible(True)
        else:
            self.hint.setVisible(False)
        label = f"{clip.name} · {KIND_TAG.get(clip.track, clip.track)}"
        self.sel_bar.setText(label)
        self.sel_bar.setToolTip(label)

        self.t_pos.set(f"{clip.x} X", f"{clip.y} Y")
        is_cap = clip.track == "caption"
        self.caption_card.setVisible(is_cap)
        self.text_card.setVisible(is_cap)
        self.tts_card.setVisible(is_cap)
        if is_cap:
            self.t_text.set(clip.name, editable=True)
            self.t_y.set_param(float(clip.y), writable=True)
            self._sync_speaker(clip)
            self.text_panel.bind(clip)
            self._ensure_voices()
            self.tts_btn.setEnabled(bool((clip.name or "").strip())
                                    and bool(self.tts_voice.currentData()))
        else:
            self.t_text.set("", editable=False)
            self.text_panel.clear()
            self.tts_btn.setEnabled(False)
        is_vis = clip.track in ("video", "overlay")
        is_adj = clip.track == "adjust"
        is_fx = is_vis or is_adj
        # v0.7.42 贴纸卡只对贴纸片段显示；v0.7.43 花字单独一张卡
        _sk_spec = getattr(clip, "sticker", None) or {}
        is_wordart = str(_sk_spec.get("kind") or "") == "wordart"
        is_sk = bool(_sk_spec) and not is_wordart
        self.sticker_card.setVisible(is_sk)
        self.wordart_card.setVisible(is_wordart)
        if is_sk:
            self._sync_sticker_ui(clip)
        elif is_wordart:
            self._sync_wordart_ui(clip)
        self.transform.setVisible(not is_adj)
        self.av.setVisible(not is_adj)
        self.blend_card.setVisible(not is_adj)
        self.xfade_card.setVisible(is_vis)
        self.smart_card.setVisible(is_vis)
        self.fx_card.setVisible(is_fx)
        if is_fx:
            self._fx_refresh(clip)
        if is_vis:
            self.interp_cb.blockSignals(True)
            self.interp_cb.setChecked(bool(getattr(clip, "interp", False)))
            self.interp_cb.blockSignals(False)
            self.interp_cb.setEnabled(not clip.is_matte)
            self.interp_cb.setToolTip("抠像片段是透明视频，补帧会丢 alpha，已禁用"
                                      if clip.is_matte else "导出 50/60fps 时对原速片段插帧")
            if clip.is_matte:
                self.matte_btn.setText("移除智能抠像")
                self.matte_state.setText(
                    f"已抠像 · {int((clip.matte or {}).get('frames', 0) or 0)} 帧 alpha 缓存 · 补帧不适用")
            else:
                self.matte_btn.setText("智能抠像（自动主体）")
                has_meta = bool(getattr(clip, "matte", None))
                self.matte_state.setText("缓存缺失，点上方重新生成" if has_meta
                                         else "AI 主体分割（u2net）；首次生成自动下载约 176 MB 模型")
            self.track_btn.setEnabled(bool(clip.src))
            # v0.7.67 防抖状态：已防抖显示档位与裁切，按钮变「重新防抖」
            m = getattr(clip, "stab", None) or {}
            self.stab_remove.setVisible(bool(clip.is_stabbed))
            self.stab_btn.setEnabled(bool(clip.src))
            self.stab_btn.setText("应用视频防抖")
            if clip.is_stabbed:
                pname = dict(STAB_PRESETS).get(str(m.get("preset") or ""), str(m.get("preset") or ""))
                self.stab_btn.setText("重新防抖")
                self.stab_state.setText(
                    f"已防抖 · {pname.split(' · ')[0]} · 平滑 {int(m.get('smooth', 0) or 0)} · "
                    f"裁切 {int(m.get('zoom', 0) or 0)}%")
                self._set_stab_preset(str(m.get("preset") or "medium"))
            elif m:
                self.stab_state.setText("防抖缓存缺失，点「重新防抖」重建")
            else:
                self.stab_state.setText("未防抖 · 两遍分析，长片按秒数等")
            # v0.7.93 区域防抖：只有视频片段且有源文件才显示
            self.stab_region_box.setVisible(bool(clip.src))
            self._sync_stab_region(clip)
            # v0.7.68 智能构图：有 x 关键帧 + 放大过就当成"已构图"
            has_rf = bool((clip.kf or {}).get("x")) and float(getattr(clip, "scale", 1.0) or 1.0) > 1.001
            self.rf_clear.setVisible(has_rf)
            self.rf_detect.setEnabled(bool(clip.src))
            self.rf_apply.setEnabled(bool(clip.src))
            self.rf_apply.setText("重新构图" if has_rf else "生成智能构图")
            if has_rf:
                self.rf_state.setText(
                    f"已构图 · 缩放 {float(clip.scale):.2f}× · "
                    f"{len((clip.kf or {}).get('x') or [])} 个位置关键帧")
            else:
                a = (getattr(clip, "reframe", None) or {}).get("anchor") or {}
                if a.get("x"):
                    self.rf_state.setText(
                        f"主体 X {float(a['x']):.0%} / Y {float(a['y']):.0%}"
                        f"（{a.get('how') or '手动'}，把握 {float(a.get('conf') or 0):.0%}）")
                else:
                    self.rf_state.setText("横屏素材一键竖屏：自动跟主体推轨，可撤销")
        else:
            self.stab_region_box.setVisible(False)
        # 多机位父片段：下拉列全部角度，选中即切源
        self.mc_card.setVisible(bool(clip.is_multicam))
        if clip.is_multicam:
            angles = clip.mc_angles()
            self.mc_angle.blockSignals(True)
            self.mc_angle.clear()
            for i, a in enumerate(angles):
                self.mc_angle.addItem(f"{i + 1}. {a.get('name') or f'机位 {i + 1}'}", i)
            self.mc_angle.setCurrentIndex(max(0, min(len(angles) - 1, clip.mc_active())))
            self.mc_angle.blockSignals(False)
            self.mc_note.setText(f"共 {len(angles)} 个机位 · 切机位只换源，位置与时长保持")
            # 分析失败时状态栏会报错，这里把按钮恢复，允许重试
            self.mc_sync.setEnabled(True)
            self.mc_sync.setText("按音频波形同步")
            base = int((angles[0] or {}).get("src_in", 0) or 0)
            offs = [int(a.get("src_in", 0) or 0) - base for a in angles]
            if any(offs):
                self.mc_sync_note.setText(
                    "当前机位入点偏移 " + " / ".join(f"{x:+d} 帧" for x in offs))
        if is_vis:
            self.t_xfade.set(clip.xfade, clip.xfade_dur)
        # 变换四项：有关键帧时显示的是"播放头处"的插值，滑杆仍可拖（等于该帧打点）
        for attr, r in self._kf_rows.items():
            writable = self._kf_writable(clip, attr)
            r.set_param(self._shown(clip, attr), writable=writable)
            r.set_kf_on(bool((clip.kf or {}).get(attr)) and writable)
            if r.key is not None:
                r.key.setEnabled(writable)
        mode = str(getattr(clip, "kf_ease", "linear") or "linear")
        idx = self.ease_box.findData(mode)
        self.ease_box.blockSignals(True)
        self.ease_box.setCurrentIndex(max(0, idx))
        self.ease_box.blockSignals(False)
        self.ease_box.setEnabled(bool(clip.kf))
        if clip.uses_curve:
            avg = sum(clip.speed_blocks()) / max(1, len(clip.speed_blocks()))
            self.t_speed.set(f"曲线 · 均速 {avg:.2f}x")
        else:
            self.t_speed.set(f"{clip.speed:.2f}x")
        self.speed_box.blockSignals(True)
        self.speed_box.setCurrentText(self._speed_preset_name(clip))
        self.speed_box.blockSignals(False)
        self.speed_box.setEnabled(is_vis)
        self._sync_curve_ui(clip)
        self.t_gain.set_param(clip.gain, writable=True)
        self.duck_cb.setVisible(clip.track == "bgm")
        self.duck_cb.blockSignals(True)
        self.duck_cb.setChecked(bool(getattr(clip, "duck", False)))
        self.duck_cb.blockSignals(False)
        self.t_blend.set(f"{int(round(clip.opacity * 100))}%")
        # 混合模式只对 V2 有实际意义（V1 是底图），下拉按工程里的合法值回填
        self.blend_box.blockSignals(True)
        self.blend_box.setCurrentText(
            clip.blend if clip.blend in BLEND_CHOICES else "正常")
        self.blend_box.blockSignals(False)
        self.blend_box.setEnabled(clip.track == "overlay")

        # 蒙版（只对画面片段）：形状「无」时滑杆置灰但保留上次的值
        self.mask_card.setVisible(is_vis)
        self.chroma_card.setVisible(is_vis)
        self.edge_card.setVisible(is_vis)
        if is_vis:
            self._sync_chroma_ui(clip)
            self._sync_edge_ui(clip)
            m = dict(getattr(clip, "mask", None) or {})
            shape = m.get("shape")
            self.m_shape.blockSignals(True)
            self.m_shape.setCurrentText(MASK_SHAPE_NAMES.get(shape, "无"))
            self.m_shape.blockSignals(False)
            self.m_invert.blockSignals(True)
            self.m_invert.setChecked(bool(m.get("invert", False)))
            self.m_invert.blockSignals(False)
            self.m_invert.setEnabled(bool(shape))
            self.m_poly_w.setVisible(shape == "poly")
            self.m_text_w.setVisible(shape == "text")
            self.m_skew.setVisible(shape == "text")   # v0.7.77 只在文字蒙版下出现
            for _r in self.m_warp_rows:               # v0.7.90 同上
                _r.setVisible(shape == "text")
            if shape == "poly":
                self._sync_poly_lab(m)
            elif self.m_edit.isChecked():
                self.m_edit.setChecked(False)
            if shape == "text":
                self._sync_text_ui(m)
            is_poly = shape == "poly"
            is_txt = shape == "text"
            is_round = shape == "round"
            self.m_r.setVisible(is_round)
            for r in self._mask_rows:
                # 钢笔由点决定形状：只留羽化可调
                # 文字由内容决定形状，但中心 X/Y 可以挪字形（v0.7.63）：留羽化 + 中心
                if is_poly:
                    writable = r is self.m_f
                elif is_txt:
                    # v0.7.77：文字蒙版的旋转 / 斜切 / 位置 / 羽化都能打关键帧
                    # v0.7.90：四个逐点变形量（弯曲 / 波浪 / 波数 / 透视）同样可调可打点
                    writable = r in (self.m_f, self.m_x, self.m_y,
                                     self.m_rot, self.m_skew) \
                        or r in self.m_warp_rows
                elif r is self.m_r:
                    writable = is_round
                else:
                    writable = bool(shape)
                r.set_param(self._shown(clip, r.attr), writable=writable)
                # 钢笔不支持关键帧动画（走形状关键帧）；文字蒙版的旋转/斜切可以打点
                r.set_kf_on(bool((clip.kf or {}).get(r.attr)) and writable and not is_poly)
                if r.key is not None:
                    r.key.setEnabled(writable and not is_poly)
            self.m_kf_hint.setText(
                "钢笔蒙版由点决定形状：拖动点即可改形，羽化/反转可用；打两个以上形状关键帧，"
                "点集随时间逐点变形（文字蒙版走中心 X/Y 关键帧）"
                if is_poly else
                "文字蒙版：中心 X/Y 挪位置，旋转 / 斜切绕字形中心变换，字号点 ◇ 打关键帧；"
                "任一变形打两个以上关键帧，字形就会逐帧变形（2 帧一档，与钢笔形状关键帧同一条通道）"
                if is_txt else
                "◆ 当前帧打点后，拖动滑杆改的是曲线；未打点的属性仍改整体静态值")

        # 画面裁剪（只对画面片段）：满幅/None 时勾选框关闭，四项灰但保留值
        self.crop_card.setVisible(is_vis)
        if is_vis:
            crop = self._crop_dict(clip)
            enabled = bool(getattr(clip, "crop", None))
            self.crop_on.blockSignals(True)
            self.crop_on.setChecked(enabled)
            self.crop_on.blockSignals(False)
            for r in self._crop_rows:
                key = r.attr.split("_", 1)[1]
                r.set_param(crop[key], writable=enabled)

        self.d_start.set(fmt_tc(clip.start))
        self.d_dur.set(fmt_tc(clip.dur))
        self.d_start.val.setToolTip(f"{clip.start} 帧")
        self.d_dur.val.setToolTip(f"{clip.dur} 帧")
        self.d_in.set(fmt_tc(clip.src_in))
        self.d_out.set(fmt_tc(clip.src_in + clip.dur))
        self._sync_pages()          # v0.8.21：按当前可见卡决定哪几个页签可点


# ---------------------------------------------------------------------------
# 右栏「调色」页 / 「音频」页（P1）
# 两页都遵循和属性页一样的约定：拖动只改模型（live），松手才压一条撤销。
# ---------------------------------------------------------------------------
CV_CH = (("rgb", "RGB", "#E8EEF6"), ("r", "红", "#FF5C6C"),
         ("g", "绿", "#4CD07D"), ("b", "蓝", "#5B9CFF"))
# v0.7.60 色相饱和度曲线：三条曲线的键与配色（横轴都是色相环）
HS_KEYS = ("sat", "hue", "lum")
HS_NAMES = {"sat": "饱和", "hue": "色相", "lum": "亮度"}
HS_COLS = {"sat": "#E8EEF6", "hue": "#B98BFF", "lum": "#7FD8C0"}


class CurveEditor(QWidget):
    """v0.7.56 四点曲线编辑器：方格 + 对角参考 + 单调三次曲线，左键加/拖点、右键删点。

    坐标口径与引擎（`app/engine/curves.py`）一致：x / y 都在 [0, 1]，x 升序，
    屏幕 y 向下（y=1 在顶部）。拖动过程发 live，松手才发 commit。
    """

    live = Signal(dict)
    commit = Signal(dict)

    PAD = 10
    HIT = 9          # 命中半径（像素）

    def __init__(self, parent=None, size: int = 226):
        super().__init__(parent)
        self._ch = "rgb"
        self._pts = {k: [[0.0, 0.0], [1.0, 1.0]] for k, _n, _c in CV_CH}
        self._drag = -1
        self._armed = False
        self._hist = None       # v0.7.60 背景直方图（画面亮度的 256 bin）
        self.setFixedSize(size, size)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip("拖动控制点调曲线 · 空白处点击加点 · 右键删点 · 双击复位")

    # ---- 数据 ----
    def set_hist(self, arr):
        """曲线背后垫一层素材亮度分布（剪映曲线页也有一条淡淡的底图）。

        传 None 清空；数据来自示波器同一帧统计的 `hist["l"]`，所以和示波器看到的一致。
        """
        if arr is None:
            self._hist = None
        else:
            try:
                v = [float(x) for x in arr]
            except (TypeError, ValueError):
                self._hist = None
            else:
                self._hist = v if len(v) >= 8 else None
        self.update()
    def arm(self, on: bool):
        self._armed = bool(on)
        self.setCursor(Qt.PointingHandCursor if on else Qt.ArrowCursor)
        self.update()

    def channel(self) -> str:
        return self._ch

    def set_channel(self, ch: str):
        if ch in self._pts:
            self._ch = ch
            self.update()

    def curves(self) -> dict:
        return {k: [[round(x, 4), round(y, 4)] for x, y in v]
                for k, v in self._pts.items()}

    def set_curves(self, d: dict | None):
        for k, _n, _c in CV_CH:
            pts = (d or {}).get(k) if isinstance(d, dict) else None
            if isinstance(pts, (list, tuple)) and len(pts) >= 2:
                q = [[max(0.0, min(1.0, float(p[0]))), max(0.0, min(1.0, float(p[1])))]
                     for p in pts if isinstance(p, (list, tuple)) and len(p) >= 2]
                q.sort(key=lambda a: a[0])
                self._pts[k] = q if len(q) >= 2 else [[0.0, 0.0], [1.0, 1.0]]
            else:
                self._pts[k] = [[0.0, 0.0], [1.0, 1.0]]
        self.update()

    def reset_channel(self):
        self._pts[self._ch] = [[0.0, 0.0], [1.0, 1.0]]
        self.update()

    # ---- 坐标 ----
    def _to_px(self, x: float, y: float):
        w, h, pad = self.width(), self.height(), self.PAD
        return (pad + x * (w - 2 * pad), pad + (1.0 - y) * (h - 2 * pad))

    def _to_val(self, px: float, py: float):
        w, h, pad = self.width(), self.height(), self.PAD
        x = (px - pad) / max(1.0, w - 2 * pad)
        y = 1.0 - (py - pad) / max(1.0, h - 2 * pad)
        return max(0.0, min(1.0, x)), max(0.0, min(1.0, y))

    def _hit(self, px: float, py: float) -> int:
        for i, (x, y) in enumerate(self._pts[self._ch]):
            hx, hy = self._to_px(x, y)
            if abs(hx - px) <= self.HIT and abs(hy - py) <= self.HIT:
                return i
        return -1

    # ---- 画笔 ----
    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        w, h = self.width(), self.height()
        p.fillRect(0, 0, w, h, QColor("#11151B"))
        # 网格 4×4
        p.setPen(QPen(QColor("#232B36"), 1))
        for i in range(1, 4):
            gx = self.PAD + (w - 2 * self.PAD) * i / 4.0
            gy = self.PAD + (h - 2 * self.PAD) * i / 4.0
            p.drawLine(int(gx), self.PAD, int(gx), h - self.PAD)
            p.drawLine(self.PAD, int(gy), w - self.PAD, int(gy))
        p.setPen(QPen(QColor("#39414F"), 1))
        p.drawRect(self.PAD, self.PAD, w - 2 * self.PAD - 1, h - 2 * self.PAD - 1)
        # 对角恒等参考
        p.setPen(QPen(QColor("#2C3542"), 1, Qt.DashLine))
        p.drawLine(int(self.PAD), h - self.PAD, w - self.PAD, int(self.PAD))

        self._paint_hist(p)

        col = dict((k, c) for k, _n, c in CV_CH)[self._ch]
        # 其它通道淡显（帮着看是不是偏色）
        for k, _n, c in CV_CH:
            if k == self._ch:
                continue
            pc = QColor(c)
            pc.setAlpha(70)
            self._draw_curve(p, self._pts[k], pc, 1.0)
        self._draw_curve(p, self._pts[self._ch], QColor(col), 2.0)

        # 控制点
        for i, (x, y) in enumerate(self._pts[self._ch]):
            hx, hy = self._to_px(x, y)
            r = 4.0 if 0 < i < len(self._pts[self._ch]) - 1 else 3.4
            p.setPen(QPen(QColor("#0E1116"), 1.5))
            p.setBrush(QBrush(QColor(col) if self._armed else QColor("#6B7684")))
            p.drawEllipse(QPointF(hx, hy), r, r)
        if not self._armed:
            p.fillRect(0, 0, w, h, QColor(14, 17, 22, 130))
            p.setPen(QColor("#6B7684"))
            p.drawText(self.rect(), Qt.AlignCenter, "未选中片段")
        p.end()

    def _paint_hist(self, p: QPainter):
        """背景直方图：只垫一层很淡的灰，不挡网格和曲线（v0.7.60）"""
        if not self._hist:
            return
        w, h = self.width(), self.height()
        x0, x1 = self.PAD, w - self.PAD
        y0, y1 = self.PAD, h - self.PAD
        bw = max(1.0, (x1 - x0) / len(self._hist))
        top = max(self._hist) or 1.0
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(190, 205, 225, 40))
        for i, v in enumerate(self._hist):
            if v <= 0:
                continue
            # 开方压纵轴：大片暗部时中间调才看得见（与示波器同一处理）
            hh = (v / top) ** 0.5 * (y1 - y0) * 0.92
            p.drawRect(QRectF(x0 + i * bw, y1 - hh, max(1.0, bw), hh))

    def _draw_curve(self, p: QPainter, pts, col: QColor, width: float):
        from ..engine.curves import _clean_pts, _monotone
        q = _clean_pts(pts) or [[0.0, 0.0], [1.0, 1.0]]
        ys = _monotone(q, 96)
        path = QPainterPath()
        for i, y in enumerate(ys):
            x = i / 95.0
            px, py = self._to_px(x, float(y))
            if i == 0:
                path.moveTo(px, py)
            else:
                path.lineTo(px, py)
        p.setPen(QPen(col, width))
        p.drawPath(path)

    # ---- 交互 ----
    def mousePressEvent(self, ev):
        if not self._armed:
            return
        px, py = ev.position().x(), ev.position().y()
        i = self._hit(px, py)
        if ev.button() == Qt.RightButton:
            pts = self._pts[self._ch]
            if 0 < i < len(pts) - 1:
                pts.pop(i)
                self.update()
                self.commit.emit(self.curves())
            return
        if ev.button() != Qt.LeftButton:
            return
        if i < 0:
            x, y = self._to_val(px, py)
            pts = self._pts[self._ch]
            if x <= 1e-3 or x >= 1 - 1e-3:
                return          # 端点只能拖不能新增
            j = 0
            while j < len(pts) and pts[j][0] < x:
                j += 1
            pts.insert(j, [x, y])
            i = j
        self._drag = i
        self._move_to(px, py)
        self.live.emit(self.curves())

    def mouseMoveEvent(self, ev):
        if self._drag >= 0:
            self._move_to(ev.position().x(), ev.position().y())

    def mouseReleaseEvent(self, ev):
        if self._drag < 0:
            return
        self._drag = -1
        self.update()
        self.commit.emit(self.curves())

    def mouseDoubleClickEvent(self, ev):
        if not self._armed:
            return
        self.reset_channel()
        self.commit.emit(self.curves())

    def _move_to(self, px: float, py: float):
        x, y = self._to_val(px, py)
        pts = self._pts[self._ch]
        i = self._drag
        if i == 0:
            x = 0.0
        elif i == len(pts) - 1:
            x = 1.0
        else:
            lo = pts[i - 1][0] + 0.005
            hi = pts[i + 1][0] - 0.005
            x = max(lo, min(hi, x))
        pts[i] = [x, y]
        self.update()


class HueCurveEditor(QWidget):
    """v0.7.60 色相饱和度曲线：横轴 = 色相环（红→黄→绿→青→蓝→品→红），纵轴 0.5 中性。

    三条曲线共用一套交互（左键加点/拖点、右键删点、双击复位本曲线）：
      sat 饱和度倍率 / hue 色相偏移 / lum 亮度倍率，口径见 `app/engine/huesat.py`。
    色相环是闭环，所以左端（0°）与右端（360°）永远同步 —— 拖任一头另一头跟着动。
    """

    live = Signal(dict)
    commit = Signal(dict)

    PAD = 10
    HIT = 9
    NEUTRAL = 0.5

    def __init__(self, parent=None, size: int = 226):
        super().__init__(parent)
        self._ch = "sat"
        self._pts = {k: [[0.0, self.NEUTRAL], [1.0, self.NEUTRAL]] for k in HS_KEYS}
        self._drag = -1
        self._armed = False
        self._hist = None
        self.setFixedSize(size, size)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip("拖动控制点：某个色相加 / 减饱和度、偏色或明度 · 空白处点击加点 · 右键删点 · 双击复位")

    # ---- 数据 ----
    def arm(self, on: bool):
        self._armed = bool(on)
        self.setCursor(Qt.PointingHandCursor if on else Qt.ArrowCursor)
        self.update()

    def channel(self) -> str:
        return self._ch

    def set_channel(self, ch: str):
        if ch in self._pts:
            self._ch = ch
            self.update()

    def set_hist(self, arr):
        if arr is None:
            self._hist = None
        else:
            try:
                v = [float(x) for x in arr]
            except (TypeError, ValueError):
                self._hist = None
            else:
                self._hist = v if len(v) >= 8 else None
        self.update()

    def curves(self) -> dict:
        return {k: [[round(x, 4), round(y, 4)] for x, y in v]
                for k, v in self._pts.items()}

    def set_curves(self, d: dict | None):
        from ..engine.huesat import _clean_pts
        for k in HS_KEYS:
            q = _clean_pts((d or {}).get(k) if isinstance(d, dict) else None)
            self._pts[k] = q if q else [[0.0, self.NEUTRAL], [1.0, self.NEUTRAL]]
        self.update()

    def reset_channel(self):
        self._pts[self._ch] = [[0.0, self.NEUTRAL], [1.0, self.NEUTRAL]]
        self.update()

    # ---- 坐标 ----
    def _to_px(self, x: float, y: float):
        w, h, pad = self.width(), self.height(), self.PAD
        return (pad + x * (w - 2 * pad), pad + (1.0 - y) * (h - 2 * pad))

    def _to_val(self, px: float, py: float):
        w, h, pad = self.width(), self.height(), self.PAD
        x = (px - pad) / max(1.0, w - 2 * pad)
        y = 1.0 - (py - pad) / max(1.0, h - 2 * pad)
        return max(0.0, min(1.0, x)), max(0.0, min(1.0, y))

    def _hit(self, px: float, py: float) -> int:
        for i, (x, y) in enumerate(self._pts[self._ch]):
            hx, hy = self._to_px(x, y)
            if abs(hx - px) <= self.HIT and abs(hy - py) <= self.HIT:
                return i
        return -1

    # ---- 画笔 ----
    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        w, h = self.width(), self.height()
        x0, x1 = self.PAD, w - self.PAD
        y0, y1 = self.PAD, h - self.PAD
        p.fillRect(0, 0, w, h, QColor("#11151B"))

        # 色相彩虹底：横轴就是色相环，用户一眼知道哪段是绿、哪段是蓝
        p.setPen(Qt.NoPen)
        strip = QLinearGradient(QPointF(x0, 0), QPointF(x1, 0))
        for i, col in enumerate(("#F04A4A", "#F0DE3C", "#4AE06A",
                                 "#3CD6E0", "#4A6CF0", "#E04AD0", "#F04A4A")):
            strip.setColorAt(i / 6.0, QColor(col))
        p.setOpacity(0.42)
        p.setBrush(QBrush(strip))
        p.drawRect(QRectF(x0, y0, x1 - x0, y1 - y0))
        p.setOpacity(1.0)

        if self._hist:
            self._paint_hist(p)

        # 横向网格 + 中性线（0.5 那条最重要）
        p.setPen(QPen(QColor("#232B36"), 1))
        for i in range(1, 4):
            gy = y0 + (y1 - y0) * i / 4.0
            p.drawLine(x0, int(gy), x1, int(gy))
        p.setPen(QPen(QColor("#3D4756"), 1, Qt.DashLine))
        p.drawLine(x0, int((y0 + y1) / 2), x1, int((y0 + y1) / 2))
        p.setPen(QPen(QColor("#39414F"), 1))
        p.drawRect(x0, y0, x1 - x0 - 1, y1 - y0 - 1)

        # 其它两条曲线淡显
        col = HS_COLS[self._ch]
        for k in HS_KEYS:
            if k == self._ch:
                continue
            pc = QColor(HS_COLS[k])
            pc.setAlpha(70)
            self._draw_curve(p, self._pts[k], pc, 1.0)
        self._draw_curve(p, self._pts[self._ch], QColor(col), 2.0)

        pts = self._pts[self._ch]
        for i, (x, y) in enumerate(pts):
            hx, hy = self._to_px(x, y)
            r = 4.0 if 0 < i < len(pts) - 1 else 3.4
            p.setPen(QPen(QColor("#0E1116"), 1.5))
            p.setBrush(QBrush(QColor(col) if self._armed else QColor("#6B7684")))
            p.drawEllipse(QPointF(hx, hy), r, r)
        if not self._armed:
            p.fillRect(0, 0, w, h, QColor(14, 17, 22, 130))
            p.setPen(QColor("#6B7684"))
            p.drawText(self.rect(), Qt.AlignCenter, "未选中片段")
        p.end()

    def _paint_hist(self, p: QPainter):
        w, h = self.width(), self.height()
        x0, x1 = self.PAD, w - self.PAD
        y0, y1 = self.PAD, h - self.PAD
        bw = max(1.0, (x1 - x0) / len(self._hist))
        top = max(self._hist) or 1.0
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(200, 214, 232, 32))
        for i, v in enumerate(self._hist):
            if v <= 0:
                continue
            hh = (v / top) ** 0.5 * (y1 - y0) * 0.92
            p.drawRect(QRectF(x0 + i * bw, y1 - hh, max(1.0, bw), hh))

    def _draw_curve(self, p: QPainter, pts, col: QColor, width: float):
        from ..engine.huesat import _clean_pts
        q = _clean_pts(pts) or [[0.0, self.NEUTRAL], [1.0, self.NEUTRAL]]
        xs = [a[0] for a in q]
        ys = [a[1] for a in q]
        path = QPainterPath()
        n = 96
        for i in range(n + 1):
            t = i / float(n)
            # 与引擎一致：线性插值（色相轴上不做样条外溢）
            j = 0
            while j < len(xs) - 2 and xs[j + 1] < t:
                j += 1
            x_a, x_b = xs[j], xs[j + 1]
            y_a, y_b = ys[j], ys[j + 1]
            k = 0.0 if x_b - x_a < 1e-9 else (t - x_a) / (x_b - x_a)
            y = max(0.0, min(1.0, y_a + (y_b - y_a) * max(0.0, min(1.0, k))))
            px, py = self._to_px(t, y)
            if i == 0:
                path.moveTo(px, py)
            else:
                path.lineTo(px, py)
        p.setPen(QPen(col, width))
        p.drawPath(path)

    # ---- 交互 ----
    def mousePressEvent(self, ev):
        if not self._armed:
            return
        px, py = ev.position().x(), ev.position().y()
        i = self._hit(px, py)
        if ev.button() == Qt.RightButton:
            pts = self._pts[self._ch]
            if 0 < i < len(pts) - 1:
                pts.pop(i)
                self.update()
                self.commit.emit(self.curves())
            return
        if ev.button() != Qt.LeftButton:
            return
        if i < 0:
            x, y = self._to_val(px, py)
            pts = self._pts[self._ch]
            if x <= 1e-3 or x >= 1 - 1e-3:
                return          # 端点只能拖不能新增
            j = 0
            while j < len(pts) and pts[j][0] < x:
                j += 1
            pts.insert(j, [x, y])
            i = j
        self._drag = i
        self._move_to(px, py)
        self.live.emit(self.curves())

    def mouseMoveEvent(self, ev):
        if self._drag >= 0:
            self._move_to(ev.position().x(), ev.position().y())

    def mouseReleaseEvent(self, ev):
        if self._drag < 0:
            return
        self._drag = -1
        self.update()
        self.commit.emit(self.curves())

    def mouseDoubleClickEvent(self, ev):
        if not self._armed:
            return
        self.reset_channel()
        self.commit.emit(self.curves())

    def _move_to(self, px: float, py: float):
        x, y = self._to_val(px, py)
        pts = self._pts[self._ch]
        i = self._drag
        if i == 0:
            x = 0.0
        elif i == len(pts) - 1:
            x = 1.0
        else:
            lo = pts[i - 1][0] + 0.005
            hi = pts[i + 1][0] - 0.005
            x = max(lo, min(hi, x))
        pts[i] = [x, y]
        # 首尾闭环：拖端点时另一头跟着走
        if i == 0:
            pts[-1] = [1.0, y]
        elif i == len(pts) - 1:
            pts[0] = [0.0, y]
        self.update()


class ColorWheel(QWidget):
    """v0.7.55 一档色轮：锥形色相盘 + 径向灰罩，拖点 = 染色方向 + 强度。

    坐标口径与引擎（`app/engine/wheels.py`）一致：x = r·cosθ、y = r·sinθ（数学坐标，
    y 向上为正）→ 屏幕上红 0° 在右、绿 120° 左上、蓝 240° 左下；松手才发 commit。
    """

    live = Signal(float, float)
    commit = Signal(float, float)

    def __init__(self, parent=None, size: int = 78):
        super().__init__(parent)
        self._x = 0.0
        self._y = 0.0
        self._drag = False
        self._armed = False
        self.setFixedSize(size, size)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip("拖动染色 · 双击复位")

    def arm(self, on: bool):
        """有片段才可拖；置灰时画一层暗罩"""
        self._armed = bool(on)
        self.setCursor(Qt.PointingHandCursor if on else Qt.ArrowCursor)
        self.update()

    def set_pos(self, x: float, y: float):
        self._x = max(-1.0, min(1.0, float(x)))
        self._y = max(-1.0, min(1.0, float(y)))
        self.update()

    def pos(self) -> tuple[float, float]:
        return round(self._x, 4), round(self._y, 4)

    def _radius(self) -> float:
        return min(self.width(), self.height()) / 2.0 - 2.0

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        c = QPointF(self.width() / 2.0, self.height() / 2.0)
        r = self._radius()
        # Qt 锥形渐变 0° 在 3 点方向、逆时针增长；屏幕 y 向下 ⇒ 与 HSV 色相一致
        con = QConicalGradient(c, 0.0)
        for i, col in enumerate(("#F04A4A", "#F0DE3C", "#4AE06A",
                                 "#3CD6E0", "#4A6CF0", "#E04AD0")):
            con.setColorAt(i / 6.0, QColor(col))
        con.setColorAt(1.0, QColor("#F04A4A"))
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(con))
        p.drawEllipse(c, r, r)
        # 径向灰罩：圆心 = 不染色，边缘 = 纯色相
        rad = QRadialGradient(c, r)
        rad.setColorAt(0.0, QColor(126, 132, 142, 242))
        rad.setColorAt(0.72, QColor(126, 132, 142, 64))
        rad.setColorAt(1.0, QColor(126, 132, 142, 0))
        p.setBrush(QBrush(rad))
        p.drawEllipse(c, r, r)
        p.setPen(QPen(QColor(255, 255, 255, 46), 1))
        p.drawLine(QPointF(c.x() - 4, c.y()), QPointF(c.x() + 4, c.y()))
        p.drawLine(QPointF(c.x(), c.y() - 4), QPointF(c.x(), c.y() + 4))
        dot = QPointF(c.x() + self._x * r, c.y() - self._y * r)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor("#0E1116"), 3))
        p.drawEllipse(dot, 5.5, 5.5)
        p.setPen(QPen(QColor("#FFFFFF"), 1.6))
        p.drawEllipse(dot, 5.5, 5.5)
        if not self._armed:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(14, 17, 22, 140))
            p.drawEllipse(c, r, r)
        p.end()

    def _set_from(self, ev):
        r = self._radius()
        if r <= 1.0:
            return
        c = QPointF(self.width() / 2.0, self.height() / 2.0)
        x = (ev.position().x() - c.x()) / r
        y = (c.y() - ev.position().y()) / r
        d = (x * x + y * y) ** 0.5
        if d > 1.0:
            x, y = x / d, y / d
        self.set_pos(x, y)
        self.live.emit(*self.pos())

    def mousePressEvent(self, ev):
        if not self._armed or ev.button() != Qt.LeftButton:
            return
        self._drag = True
        self._set_from(ev)

    def mouseMoveEvent(self, ev):
        if self._drag:
            self._set_from(ev)

    def mouseReleaseEvent(self, ev):
        if not self._drag:
            return
        self._drag = False
        self.commit.emit(*self.pos())

    def mouseDoubleClickEvent(self, ev):
        if not self._armed:
            return
        self.set_pos(0.0, 0.0)
        self.commit.emit(0.0, 0.0)


class GradePanel(QWidget):
    """亮度 / 对比 / 饱和度 / 色温 —— 只作用于 V1 / V2。"""

    commit = Signal(str, float, float)      # attr, before, after
    liveChanged = Signal(str, float)        # attr, value
    presetMessage = Signal(str)             # v0.7.27 预设保存 / 应用 / 删除提示
    hsl7Commit = Signal(dict, dict)         # v0.7.53 分通道调色 (before, after)
    wheelsCommit = Signal(dict, dict)       # v0.7.55 三路色轮 (before, after)
    curvesCommit = Signal(dict, dict)       # v0.7.56 四点曲线 (before, after)
    huesatCommit = Signal(dict, dict)       # v0.7.60 色相饱和度曲线 (before, after)
    scopeRefresh = Signal()                 # v0.7.57 示波器：请主窗渲一帧喂数据
    bodyFaceRequested = Signal()             # v0.7.89 美体：请主窗跑一次人脸识别
    beautyFaceCommit = Signal(bool)          # v0.7.99 美颜：只作用于人脸 on/off

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("RightPanel")
        self._clip: Clip | None = None
        # v0.7.64 调色关键帧：本面板独立于「属性」页，所以自己维护一份打点状态
        self._playhead = 0
        self._kf_push = None        # callable(clip, attr, before_curve, after_curve)
        self._kf_rows: dict[str, Row] = {}
        # v0.7.78 四张 LUT 卡的拖动前关键帧快照：有帧时改参数写当前帧，
        # 撤销要拿"拖动前的那条曲线"，所以按下时先存一份
        self._lut_kfb: dict[str, list | None] = {}
        # v0.7.78：播放头节流签名。四张卡是阶梯保持，同一段内每帧显示的值都一样，
        # 25fps 下每帧重建四张卡（含曲线/色轮/直方图重绘）会拖播放，只在跨段时重载
        self._lut_last_sig = None

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        self.bar = QLabel("未选中片段")
        self.bar.setObjectName("InspSel")
        self.bar.setContentsMargins(14, 10, 14, 2)
        lay.addWidget(self.bar)

        # ---- v0.7.57 示波器（直方图 / 波形 / 矢量），统计的是调色后的成片画面 ----
        # 数据由主窗渲一帧 still 再回填，这里只负责画和切图；播放中不自动刷新。
        self.sc_mode = "hist"
        self.sc_data = None
        self.sc_chips: dict[str, QPushButton] = {}
        sw = QWidget()
        sl = QHBoxLayout(sw)
        sl.setContentsMargins(14, 0, 14, 2)
        sl.setSpacing(4)
        for k, nm in SC_MODES:
            b = QPushButton(nm)
            b.setObjectName("H7Chip")
            b.setCheckable(True)
            b.setFixedHeight(22)
            # 四个 chip 加起来会把右栏最小宽顶到 398（右栏只有 322），
            # 这里收掉 min-width / 内边距，让它们按 322 分成四份
            b.setStyleSheet("QPushButton{padding:0 6px;min-width:0px;}")
            b.setMinimumWidth(0)
            b.setCursor(Qt.PointingHandCursor)
            b.setChecked(k == self.sc_mode)
            b.clicked.connect(lambda _=False, kk=k: self._sc_pick(kk))
            sl.addWidget(b)
            self.sc_chips[k] = b
        sl.addStretch(1)
        self.sc_btn = QPushButton()
        self.sc_btn.setObjectName("GhostBtn")
        # 22 高时 12px 圆角超半高会被 Qt 丢掉（画成方角），统一到 24 跟着其它小按钮走
        self.sc_btn.setFixedSize(26, 24)
        self.sc_btn.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_BrowserReload))
        self.sc_btn.setIconSize(QSize(12, 12))
        self.sc_btn.setToolTip("重新读当前帧")
        self.sc_btn.clicked.connect(self.scopeRefresh.emit)
        sl.addWidget(self.sc_btn)

        self.sc_view = ScopeView()
        self.sc_view.set_mode(self.sc_mode)
        self.sc_info = QLabel("—")
        self.sc_info.setObjectName("InspHint")
        iw = QWidget()
        il = QHBoxLayout(iw)
        il.setContentsMargins(14, 0, 14, 2)
        il.addWidget(self.sc_info, 1)
        self.sc_items = [sw, self.sc_view, iw]
        lay.addWidget(Card("示波器", self.sc_items))

        # v0.8.5：亮度滑杆改成线性空间的「曝光」（乘性 ±2.5 EV），
        # 原来的 gamma 滑杆改叫「中间调」，避免两个「曝光」并排。
        self.r_b = Row("曝光", slider=True, attr="brightness", key=True)
        self.r_c = Row("对比", slider=True, attr="contrast", key=True)
        self.r_s = Row("饱和", slider=True, attr="saturation", key=True)
        self.r_t = Row("色温", slider=True, attr="temp", key=True)
        # v0.7.1：色调 / 锐化 / 曝光，与剪映「调节」页对齐
        self.r_ti = Row("色调", slider=True, attr="tint", key=True)
        self.r_sh = Row("锐化", slider=True, attr="sharp", key=True)
        self.r_g = Row("中间调", slider=True, attr="gamma", key=True)
        # v0.7.41 HSL 三件套：色相 / 饱和 / 明度，与剪映「调节」页下半段对齐
        self.r_hue = Row("色相", slider=True, attr="hue", key=True)
        self.r_hs = Row("彩度", slider=True, attr="hsl_sat", key=True)
        self.r_hl = Row("明度", slider=True, attr="hsl_light", key=True)
        self.rows = (self.r_b, self.r_c, self.r_s, self.r_t,
                     self.r_ti, self.r_sh, self.r_g,
                     self.r_hue, self.r_hs, self.r_hl)
        # v0.7.64 调色十项也能打关键帧：并进统一的关键帧行表，菱形/播放头插值
        # 与变换行完全同一套逻辑（_kf_toggle / _live / _commit 都认 kf）
        for _r in self.rows:
            self._kf_rows[_r.attr] = _r
            _r.on_key = self._kf_toggle
        self.grade_kf_hint = QLabel(
            "◆ 打点后滑杆改的是当前帧；曝光 / 对比 / 饱和 / 中间调 / 明度逐帧平滑，"
            "色温 / 色调 / 锐化 / 色相 / 彩度按 0.5 秒一档切换")
        self.grade_kf_hint.setObjectName("InspHint")
        self.grade_kf_hint.setWordWrap(True)
        lay.addWidget(Card("调色", list(self.rows) + [self.grade_kf_hint]))

        # ---- v0.7.81 美颜（剪映「美颜」页）：磨皮 / 美白 / 红润 ----
        # 三项都是整段静态强度，没有菱形；拖动时 _live 实时刷预览，松手走 _commit 一条撤销。
        self.bs_s = Row("磨皮", slider=True, attr="beauty_smooth", key=False)
        self.bs_w = Row("美白", slider=True, attr="beauty_whiten", key=False)
        self.bs_r = Row("红润", slider=True, attr="beauty_rosy", key=False)
        self.brows = (self.bs_s, self.bs_w, self.bs_r)
        for _r in self.brows:
            _r.on_live = self._live
            _r.on_commit = self._commit
            _r.before_of = (lambda attr, _self=self: float(getattr(_self._clip, attr, 0.0) or 0.0)
                            if _self._clip is not None else 0.0)
        # v0.7.99：美颜跟着人脸走。之前三项是全帧滤镜，会把背景、衣服一起磨皮提亮，
        # 和剪映完全不像。勾上后引擎按 YuNet 抽的脸框轨迹只处理那一小块。
        self.bs_face = QCheckBox("只作用于人脸（跟随人物移动）")
        self.bs_face.setObjectName("InspCheck")
        self.bs_face.toggled.connect(self._beauty_face_toggled)
        self.bs_face.setChecked(True)      # 与 Clip.beauty_face_on 默认一致
        self.bs_face.setEnabled(False)     # 没选片段前不可点
        beauty_hint = QLabel("磨皮只抹皮肤纹理、不动五官轮廓；与「锐化」相反，两项同时开时锐化会被削弱。\n"
                             "多脸：画面里最多 3 张主要人脸各算各的（双人同框两个人都处理），"
                             "比主体小很多的路人不算")
        beauty_hint.setObjectName("InspHint")
        beauty_hint.setWordWrap(True)
        lay.addWidget(Card("美颜", list(self.brows) + [self.bs_face, beauty_hint]))

        # ---- v0.7.89 美体（剪映「美体」页）：瘦脸 / 大眼 / 长腿 ----
        # 引擎侧不是滤镜而是「映射图 + remap」：三项都是整段静态强度，
        # 瘦脸 / 大眼以 clip.body_face 为作用域，所以配一个「识别人脸」按钮。
        self.bd_s = Row("瘦脸", slider=True, attr="body_slim", key=False)
        self.bd_e = Row("大眼", slider=True, attr="body_eye", key=False)
        self.bd_l = Row("长腿", slider=True, attr="body_leg", key=False)
        self.bd_y = Row("腰线", slider=True, attr="body_leg_y", key=False)
        self.bd_rows = (self.bd_s, self.bd_e, self.bd_l, self.bd_y)
        for _r in self.bd_rows:
            _r.on_live = self._live
            _r.on_commit = self._commit
            _r.before_of = (lambda attr, _self=self: float(getattr(_self._clip, attr, 0.0) or 0.0)
                            if _self._clip is not None else 0.0)
        _fw = QWidget()
        _fl = QHBoxLayout(_fw)
        _fl.setContentsMargins(0, 0, 0, 0)
        _fl.setSpacing(8)
        self.bd_face_btn = QPushButton("识别人脸")
        self.bd_face_btn.setObjectName("GhostBtn")
        self.bd_face_btn.setFixedHeight(24)
        self.bd_face_btn.setCursor(Qt.PointingHandCursor)
        self.bd_face_btn.setToolTip("在源素材里取 5 帧跑 YuNet，框出最大的脸并记住两只眼睛的位置")
        self.bd_face_btn.clicked.connect(lambda: self.bodyFaceRequested.emit())
        _fl.addWidget(self.bd_face_btn)
        self.bd_face_lab = QLabel("未识别人脸")
        self.bd_face_lab.setObjectName("InspHint")
        _fl.addWidget(self.bd_face_lab, 1)
        bd_hint = QLabel("瘦脸 / 大眼按识别到的脸框定位；没识别就按画面中部估算。"
                         "长腿在腰线以下按比例拉伸，脚底固定。三项都只作用于本条片段。")
        bd_hint.setObjectName("InspHint")
        bd_hint.setWordWrap(True)
        lay.addWidget(Card("美体", list(self.bd_rows) + [_fw, bd_hint]))

        # ---- v0.7.53 七色分通道 HSL（剪映「HSL」页）----
        # 7 个色块切通道，下面三根杆只作用当前通道；松手整份快照提交，
        # 撤销按 SetHsl7 整体回滚（一次拖动一条）。
        self.h7_cur = "red"
        self.h7_data: dict[str, list[float]] = {}
        self.h7_before = None
        self.h7_ok = False

        self.h7_chips: dict[str, QPushButton] = {}
        chip_w = QWidget()
        chip_lay = QGridLayout(chip_w)
        chip_lay.setContentsMargins(14, 0, 14, 0)
        chip_lay.setSpacing(6)
        for i, (k, nm, col) in enumerate(HSL7_CH):
            b = QPushButton(nm)
            b.setObjectName("H7Chip")
            b.setCheckable(True)
            b.setFixedHeight(24)
            b.setCursor(Qt.PointingHandCursor)
            b.setToolTip(f"{nm}色通道")
            b.setStyleSheet(
                "QPushButton{border:1px solid %s;border-radius:12px;color:%s;"
                "background:transparent;font-size:12px;}"
                "QPushButton:checked{background:%s;color:#0E1116;font-weight:600;}"
                "QPushButton:disabled{color:#5A6577;border-color:#39414F;}" % (col, col, col))
            b.clicked.connect(lambda _=False, kk=k: self._h7_pick(kk))
            chip_lay.addWidget(b, i // 4, i % 4)
            self.h7_chips[k] = b
        self.h7_items = [chip_w]

        self.h7_sliders: list[QSlider] = []
        self.h7_vals: list[QLabel] = []
        for nm in ("色相", "饱和度", "亮度"):
            rw = QWidget()
            rl = QHBoxLayout(rw)
            rl.setContentsMargins(14, 0, 14, 0)
            rl.setSpacing(8)
            rl.addWidget(_name(nm))
            s = QSlider(Qt.Horizontal)
            s.setObjectName("InspSlider")
            s.setRange(-100, 100)
            s.setValue(0)
            s.setEnabled(False)
            v = _val(width=46)
            v.setText("0")
            rl.addWidget(s, 1)
            rl.addWidget(v)
            self.h7_sliders.append(s)
            self.h7_vals.append(v)
            self.h7_items.append(rw)
            s.sliderPressed.connect(self._h7_press)
            s.sliderReleased.connect(self._h7_release)
            s.valueChanged.connect(
                lambda val, i=len(self.h7_sliders) - 1: self._h7_move(i, int(val)))

        self.h7_reset = QPushButton("重置本通道")
        self.h7_reset.setObjectName("GhostBtn")
        self.h7_reset.setFixedHeight(26)
        self.h7_reset.clicked.connect(self._h7_reset)
        self.h7_kf = _lut_kf_btn("HSL 分通道")
        self.h7_kf.clicked.connect(lambda _=False: self._lut_kf_toggle("hsl7"))
        rw = QWidget()
        rl = QHBoxLayout(rw)
        rl.setContentsMargins(14, 2, 14, 0)
        rl.setSpacing(6)
        rl.addWidget(self.h7_reset, 1)
        rl.addWidget(self.h7_kf)
        self.h7_items.append(rw)
        lay.addWidget(Card("HSL 分通道", self.h7_items))
        self._h7_sync_ui()

        # ---- v0.7.56 四点曲线（剪映「曲线」页：RGB 主曲线 + R/G/B 单通道）----
        # 左键空白加点并拖动、右键删点、双击复位本通道；拖动只改模型，松手整份快照提交。
        self.cv_cur = "rgb"
        self.cv_data: dict = {}
        self.cv_before = None
        self.cv_ok = False

        cw = QWidget()
        cl = QGridLayout(cw)
        cl.setContentsMargins(14, 0, 14, 4)
        cl.setSpacing(6)
        self.cv_chips: dict[str, QPushButton] = {}
        for i, (k, nm, col) in enumerate(CV_CH):
            b = QPushButton(nm)
            b.setObjectName("H7Chip")
            b.setCheckable(True)
            b.setFixedHeight(24)
            b.setCursor(Qt.PointingHandCursor)
            b.setToolTip(f"{nm}通道曲线")
            b.setStyleSheet(
                "QPushButton{border:1px solid %s;border-radius:12px;color:%s;"
                "background:transparent;font-size:12px;}"
                "QPushButton:checked{background:%s;color:#0E1116;font-weight:600;}"
                "QPushButton:disabled{color:#5A6577;border-color:#39414F;}" % (col, col, col))
            b.clicked.connect(lambda _=False, kk=k: self._cv_pick(kk))
            cl.addWidget(b, 0, i)
            self.cv_chips[k] = b
        self.cv_chips["rgb"].setChecked(True)

        self.cv_editor = CurveEditor()
        self.cv_editor.arm(False)
        self.cv_editor.live.connect(self._cv_live)
        self.cv_editor.commit.connect(self._cv_commit)
        ew = QWidget()
        el = QHBoxLayout(ew)
        el.setContentsMargins(14, 0, 14, 2)
        el.addStretch(1)
        el.addWidget(self.cv_editor)
        el.addStretch(1)

        bw = QWidget()
        bl2 = QHBoxLayout(bw)
        bl2.setContentsMargins(14, 0, 14, 2)
        bl2.setSpacing(6)
        self.cv_reset = QPushButton("重置本通道")
        self.cv_reset.setObjectName("GhostBtn")
        self.cv_reset.setFixedHeight(26)
        self.cv_reset.clicked.connect(self._cv_reset_one)
        self.cv_reset_all = QPushButton("全部重置")
        self.cv_reset_all.setObjectName("GhostBtn")
        self.cv_reset_all.setFixedHeight(26)
        self.cv_reset_all.clicked.connect(self._cv_reset_all)
        self.cv_kf = _lut_kf_btn("曲线")
        self.cv_kf.clicked.connect(lambda _=False: self._lut_kf_toggle("curves"))
        bl2.addWidget(self.cv_reset, 1)
        bl2.addWidget(self.cv_reset_all, 1)
        bl2.addWidget(self.cv_kf)

        self.cv_items = [cw, ew, bw]
        lay.addWidget(Card("曲线", self.cv_items))
        self._cv_sync_ui()

        # ---- v0.7.60 色相饱和度曲线（剪映「HSV」/ 色相 vs 饱和 · 色相 vs 色相 · 色相 vs 亮度）----
        # 横轴是色相环，纵轴 0.5 中性；引擎烘 33³ LUT，与 HSL 分通道同理但连续到每一度。
        self.hs_cur = "sat"
        self.hs_data: dict = {}
        self.hs_before = None
        self.hs_ok = False

        hw = QWidget()
        hl = QGridLayout(hw)
        hl.setContentsMargins(14, 0, 14, 4)
        hl.setSpacing(6)
        self.hs_chips: dict[str, QPushButton] = {}
        for i, k in enumerate(HS_KEYS):
            nm, col = HS_NAMES[k], HS_COLS[k]
            b = QPushButton(nm)
            b.setObjectName("H7Chip")
            b.setCheckable(True)
            b.setFixedHeight(24)
            b.setCursor(Qt.PointingHandCursor)
            b.setToolTip(f"{nm}：某个色相上的{nm}加强 / 减弱（中线不动）")
            b.setStyleSheet(
                "QPushButton{border:1px solid %s;border-radius:12px;color:%s;"
                "background:transparent;font-size:12px;}"
                "QPushButton:checked{background:%s;color:#0E1116;font-weight:600;}"
                "QPushButton:disabled{color:#5A6577;border-color:#39414F;}" % (col, col, col))
            b.clicked.connect(lambda _=False, kk=k: self._hs_pick(kk))
            hl.addWidget(b, 0, i)
            self.hs_chips[k] = b
        self.hs_chips["sat"].setChecked(True)

        self.hs_editor = HueCurveEditor()
        self.hs_editor.arm(False)
        self.hs_editor.live.connect(self._hs_live)
        self.hs_editor.commit.connect(self._hs_commit)
        hew = QWidget()
        hel = QHBoxLayout(hew)
        hel.setContentsMargins(14, 0, 14, 2)
        hel.addStretch(1)
        hel.addWidget(self.hs_editor)
        hel.addStretch(1)

        hbw = QWidget()
        hbl = QHBoxLayout(hbw)
        hbl.setContentsMargins(14, 0, 14, 2)
        hbl.setSpacing(6)
        self.hs_reset = QPushButton("重置本曲线")
        self.hs_reset.setObjectName("GhostBtn")
        self.hs_reset.setFixedHeight(26)
        self.hs_reset.clicked.connect(self._hs_reset_one)
        self.hs_reset_all = QPushButton("全部重置")
        self.hs_reset_all.setObjectName("GhostBtn")
        self.hs_reset_all.setFixedHeight(26)
        self.hs_reset_all.clicked.connect(self._hs_reset_all)
        self.hs_kf = _lut_kf_btn("色相饱和度曲线")
        self.hs_kf.clicked.connect(lambda _=False: self._lut_kf_toggle("huesat"))
        hbl.addWidget(self.hs_reset, 1)
        hbl.addWidget(self.hs_reset_all, 1)
        hbl.addWidget(self.hs_kf)

        self.hs_items = [hw, hew, hbw]
        lay.addWidget(Card("色相饱和度曲线", self.hs_items))
        self._hs_sync_ui()

        # ---- v0.7.55 三路色轮（剪映「色轮」页：阴影 / 中间调 / 高光）----
        # 每个轮一个自绘色盘 + 亮度滑杆 + 复位；松手整份快照提交，撤销按 SetWheels 回滚。
        self.wh_data: dict[str, list[float]] = {}
        self.wh_before = None
        self.wh_ok = False
        self.wh_wheels: dict[str, ColorWheel] = {}
        self.wh_level: dict[str, QSlider] = {}
        self.wh_lvals: dict[str, QLabel] = {}
        self.wh_items = []
        for k in WH_KEYS:
            row = QWidget()
            rl = QHBoxLayout(row)
            rl.setContentsMargins(14, 3, 14, 3)
            rl.setSpacing(10)

            w = ColorWheel()
            w.arm(False)
            w.commit.connect(lambda x, y, kk=k: self._wh_commit(kk, x, y))
            self.wh_wheels[k] = w
            rl.addWidget(w)

            box = QWidget()
            bl = QVBoxLayout(box)
            bl.setContentsMargins(0, 0, 0, 0)
            bl.setSpacing(4)
            nm = QLabel(WH_NAMES[k])
            nm.setObjectName("InspLabel")
            bl.addWidget(nm)
            lvw = QWidget()
            ll = QHBoxLayout(lvw)
            ll.setContentsMargins(0, 0, 0, 0)
            ll.setSpacing(6)
            ll.addWidget(_name("亮度"))
            s = QSlider(Qt.Horizontal)
            s.setObjectName("InspSlider")
            s.setRange(-100, 100)
            s.setValue(0)
            s.setEnabled(False)
            v = _val(width=40)
            v.setText("0")
            ll.addWidget(s, 1)
            ll.addWidget(v)
            bl.addWidget(lvw)
            self.wh_level[k] = s
            self.wh_lvals[k] = v
            rl.addWidget(box, 1)

            rs = QPushButton()
            rs.setObjectName("GhostBtn")
            rs.setFixedSize(26, 26)
            # ↺ 在雅黑下缺字形会显示成「>」，改用标准 reload 图标
            rs.setIcon(rs.style().standardIcon(QStyle.StandardPixmap.SP_BrowserReload))
            rs.setIconSize(QSize(13, 13))
            rs.setToolTip(f"复位{WH_NAMES[k]}")
            rs.clicked.connect(lambda _=False, kk=k: self._wh_reset_one(kk))
            rl.addWidget(rs)

            self.wh_items.append(row)
            s.sliderPressed.connect(self._wh_press)
            s.sliderReleased.connect(lambda kk=k: self._wh_commit_level(kk))
            s.valueChanged.connect(
                lambda val, kk=k: self._wh_level_live(kk, int(val)))
        self.wh_reset = QPushButton("全部复位")
        self.wh_reset.setObjectName("GhostBtn")
        self.wh_reset.setFixedHeight(26)
        self.wh_reset.clicked.connect(self._wh_reset_all)
        self.wh_kf = _lut_kf_btn("三路色轮")
        self.wh_kf.clicked.connect(lambda _=False: self._lut_kf_toggle("wheels"))
        rw = QWidget()
        rl2 = QHBoxLayout(rw)
        rl2.setContentsMargins(14, 2, 14, 0)
        rl2.setSpacing(6)
        rl2.addWidget(self.wh_reset, 1)
        rl2.addWidget(self.wh_kf)
        self.wh_items.append(rw)
        lay.addWidget(Card("色轮", self.wh_items))
        self._wh_sync_ui()

        # LUT：导入 .cube 后按 mix 叠加，撤销只回滚 lut/lut_mix
        self.on_lut = None      # callable(clip, before_path, after_path, before_mix, after_mix)
        lw = QWidget()
        lh = QHBoxLayout(lw)
        lh.setContentsMargins(14, 0, 14, 0)
        lh.setSpacing(8)
        self.lut_btn = QPushButton("导入 LUT …")
        self.lut_btn.setObjectName("GhostBtn")
        self.lut_btn.setFixedHeight(26)
        self.lut_btn.clicked.connect(self._pick_lut)
        self.lut_clear = QPushButton("清除")
        self.lut_clear.setObjectName("GhostBtn")
        self.lut_clear.setFixedHeight(26)
        self.lut_clear.clicked.connect(self._clear_lut)
        lh.addWidget(self.lut_btn, 1)
        lh.addWidget(self.lut_clear)
        lay.addWidget(lw)
        self.lut_lab = QLabel("未挂 LUT")
        self.lut_lab.setObjectName("InspHint")
        self.lut_lab.setContentsMargins(14, 4, 14, 0)
        self.lut_lab.setWordWrap(True)
        lay.addWidget(self.lut_lab)

        # v0.7.27 我的外观预设：调色 / LUT / 特效 / 不透明度 / 混合整份存取
        self.on_preset = None       # callable(clip, before_dict, after_dict)
        self.preset_store = StylePresetStore()
        p1w = QWidget()
        p1 = QHBoxLayout(p1w)
        p1.setContentsMargins(14, 0, 14, 0)
        p1.setSpacing(8)
        self.preset_box = QComboBox()
        self.preset_box.setMinimumWidth(120)
        self.preset_apply = QPushButton("应用")
        self.preset_apply.setObjectName("GhostBtn")
        self.preset_apply.setFixedHeight(26)
        self.preset_apply.clicked.connect(self._apply_preset)
        p1.addWidget(self.preset_box, 1)
        p1.addWidget(self.preset_apply)
        p2w = QWidget()
        p2 = QHBoxLayout(p2w)
        p2.setContentsMargins(14, 0, 14, 0)
        p2.setSpacing(8)
        self.preset_save = QPushButton("保存当前为预设")
        self.preset_save.setObjectName("GhostBtn")
        self.preset_save.setFixedHeight(26)
        self.preset_save.clicked.connect(self._save_preset)
        self.preset_del = QPushButton("删除")
        self.preset_del.setObjectName("GhostBtn")
        self.preset_del.setFixedHeight(26)
        self.preset_del.clicked.connect(self._delete_preset)
        p2.addWidget(self.preset_save, 1)
        p2.addWidget(self.preset_del)
        self.preset_lab = QLabel("保存当前片段的调色 / LUT / 特效 / 混合，跨工程复用")
        self.preset_lab.setObjectName("InspHint")
        self.preset_lab.setWordWrap(True)
        lay.addWidget(Card("我的外观预设", [p1w, p2w, self.preset_lab]))
        self.refresh_presets()

        self.hint = QLabel("调色只作用于 V1 / V2 视频片段与调整层；字幕与音频片段不适用")
        self.hint.setObjectName("InspHint")
        self.hint.setWordWrap(True)
        self.hint.setContentsMargins(14, 10, 14, 0)
        lay.addWidget(self.hint)
        lay.addStretch(1)

        for r in self.rows:
            r.on_live = self._live
            r.on_commit = self._commit
            # 撤销前值必须取"当前帧"的值：有关键帧时模型里的静态字段并不是滑杆显示的数
            r.before_of = (lambda attr, _self=self: float(_self._shown(_self._clip, attr))
                           if _self._clip is not None else 0.0)

    # ---------- v0.7.64 调色关键帧 ----------
    def set_playhead(self, frame: int):
        """主窗播放头变化：有关键帧的行要跟着显示插值"""
        self._playhead = int(frame)
        if any((self._clip.kf or {}).get(r.attr) for r in self.rows) if self._clip else False:
            self._refresh_kf_rows()
        # v0.7.78：四张 LUT 卡也按帧回显（快照关键帧段保持）
        self._lut_reload_at_playhead()

    def set_kf_push(self, fn):
        self._kf_push = fn

    def _rel(self) -> int:
        c = self._clip
        if c is None:
            return 0
        return max(0, min(int(c.dur) - 1, int(self._playhead) - int(c.start)))

    def _shown(self, clip, attr: str) -> float:
        if (clip.kf or {}).get(attr):
            return clip.kf_value(attr, self._rel())
        return float(getattr(clip, attr, 0.0))

    def _refresh_kf_rows(self):
        c = self._clip
        if c is None:
            return
        for r in self.rows:
            w = bool(c.track in ("video", "overlay", "adjust"))
            r.set_param(self._shown(c, r.attr), writable=w)
            r.set_kf_on(bool((c.kf or {}).get(r.attr)))
            if r.key is not None:
                r.key.setEnabled(w)

    def _kf_toggle(self, attr: str):
        """点菱形：当前帧已有该属性关键帧就删，没有就用当前值打一个"""
        c = self._clip
        if c is None:
            return
        rel = self._rel()
        before = list((c.kf or {}).get(attr) or [])
        after = list(before)
        if any(f == rel for f, _v in before):
            after = [p for p in before if p[0] != rel]
        else:
            after.append((rel, float(self._shown(c, attr))))
            after.sort(key=lambda p: p[0])
        if self._kf_push:
            self._kf_push(c, attr, before or None, after or None)
        self._refresh_kf_rows()

    def _beauty_face_toggled(self, on: bool):
        """v0.7.99 美颜限定人脸：和滑杆分开走布尔信号，主窗压一条 SetFlag"""
        c = self._clip
        if c is None:
            return
        if bool(getattr(c, "beauty_face_on", True)) == bool(on):
            return
        self.beautyFaceCommit.emit(bool(on))

    def _live(self, attr: str, v: float):
        if self._clip is not None:
            # 已有关键帧时改滑杆 = 在当前帧打点（剪映行为），否则改静态字段
            if (self._clip.kf or {}).get(attr):
                self._clip.set_kf(attr, self._rel(), float(v))
            else:
                setattr(self._clip, attr, float(v))
            self.liveChanged.emit(attr, float(v))

    def _commit(self, attr: str, before: float, after: float):
        c = self._clip
        if c is None:
            return
        if (c.kf or {}).get(attr):
            # 拖动过程已写进当前帧；撤销前曲线 = 去掉当前帧那一条
            rel = self._rel()
            now = list(c.kf.get(attr) or [])
            base = [(f, v) for f, v in now if f != rel]
            if self._kf_push:
                self._kf_push(c, attr, base or None, now or None)
            return
        self.commit.emit(attr, before, after)

    # ---------- v0.7.78 LUT 类参数关键帧（曲线 / 色轮 / 七色 HSL / 色相饱和度） ----------
    # 这四类参数是整份字典，中间插不出新字典：关键帧按段保持（剪映同款），
    # 段边界由引擎各烘一张 LUT 硬切。卡片上的 ◇ 就是"在播放头这一帧存一份快照"。
    LUT_FIELD_PROP = {"hsl7": "lut_hsl7", "curves": "lut_curves",
                      "huesat": "lut_huesat", "wheels": "lut_wheels"}
    LUT_FIELD_NAME = {"hsl7": "HSL 分通道", "curves": "曲线",
                      "huesat": "色相饱和度曲线", "wheels": "三路色轮"}

    def _lut_prop(self, field: str) -> str:
        return self.LUT_FIELD_PROP.get(field, "lut_" + field)

    def _lut_btn(self, field: str):
        return {"hsl7": getattr(self, "h7_kf", None),
                "curves": getattr(self, "cv_kf", None),
                "huesat": getattr(self, "hs_kf", None),
                "wheels": getattr(self, "wh_kf", None)}.get(field)

    def _lut_frames(self, field: str) -> list[int]:
        c = self._clip
        if c is None or not hasattr(c, "kf_dict_frames"):
            return []
        return c.kf_dict_frames(self._lut_prop(field))

    def _lut_src(self, field: str, clip=None) -> dict:
        """播放头这一帧生效的参数字典：有帧取帧，没有帧回静态字段"""
        c = clip if clip is not None else self._clip
        if c is None:
            return {}
        prop = self._lut_prop(field)
        if hasattr(c, "kf_dict_at"):
            v = c.kf_dict_at(prop, self._rel())
            if v is not None:
                return v
        return dict(getattr(c, field, None) or {})

    def _lut_has_kf(self, field: str) -> bool:
        c = self._clip
        return bool(c is not None and (c.kf or {}).get(self._lut_prop(field)))

    def _lut_write(self, field: str, data) -> None:
        """参数写回：有该参数关键帧时写播放头这一帧，否则写静态字段"""
        c = self._clip
        if c is None:
            return
        d = dict(data) if data else None
        if self._lut_has_kf(field):
            c.set_kf_dict(self._lut_prop(field), self._rel(), d)
            self._lut_last_sig = None      # 数据变了，下一帧必须重载
        else:
            setattr(c, field, d)

    def _lut_kf_rows(self, field: str) -> list | None:
        c = self._clip
        if c is None:
            return None
        pts = (c.kf or {}).get(self._lut_prop(field)) or []
        return [(int(f), dict(v)) for f, v in pts] or None

    def _lut_kf_toggle(self, field: str) -> None:
        """◇：当前帧没有就存一份现在的参数快照，有就删掉这一帧"""
        c = self._clip
        if c is None or c.track not in ("video", "overlay", "adjust"):
            return
        prop = self._lut_prop(field)
        rel = self._rel()
        before = list((c.kf or {}).get(prop) or [])
        after = [p for p in before if int(p[0]) != rel]
        if len(after) == len(before):
            # 新打点：值 = 当前帧生效值（打了点再改，改的就是这一帧）
            after = [(int(f), v) for f, v in before]
            after.append((rel, dict(self._lut_src(field))))
            after.sort(key=lambda p: p[0])
        if self._kf_push:
            self._kf_push(c, prop, before or None, after or None)
        self._lut_last_sig = None
        self._lut_sync_btn(field)

    def _lut_sync_btn(self, field: str) -> None:
        b = self._lut_btn(field)
        if b is None:
            return
        frames = self._lut_frames(field)
        rel = self._rel()
        on = rel in frames
        # v0.7.106：播放时每帧都会走到这里，状态没变就别再 setText/setToolTip
        sig = (on, len(frames), self._clip is not None,
               self._clip.track if self._clip else None, id(self._clip))
        cache = getattr(self, "_lut_btn_sig", None)
        if cache is None:
            cache = self._lut_btn_sig = {}
        if cache.get(field) == sig:
            return
        cache[field] = sig
        b.setText("◆" if on else "◇")
        b.setEnabled(self._clip is not None
                     and self._clip.track in ("video", "overlay", "adjust"))
        name = self.LUT_FIELD_NAME.get(field, field)
        if frames:
            b.setToolTip(f"{name}：本参数 {len(frames)} 个快照帧"
                         + ("（当前帧已打点，点一下删除）" if on else "（点一下在当前帧打点）"))
        else:
            b.setToolTip(f"{name}：在当前帧打快照关键帧"
                         "（段内保持，段边界切换；每段烘一张 LUT）")

    def _lut_sync_all(self) -> None:
        for f in self.LUT_FIELD_PROP:
            self._lut_sync_btn(f)

    # 四张卡的数据装载：静态字段与关键帧两条来源共用同一套解析
    def _h7_from(self, d: dict) -> None:
        self.h7_data = {k: [float(x) for x in v[:3]]
                        for k, v in (d or {}).items()
                        if isinstance(v, (list, tuple)) and len(v) >= 3}

    def _wh_from(self, d: dict) -> None:
        self.wh_data = {}
        for k, v in (d or {}).items():
            if k in WH_KEYS and isinstance(v, (list, tuple)) and len(v) >= 2:
                try:
                    self.wh_data[k] = [float(v[0]), float(v[1]),
                                       float(v[2]) if len(v) >= 3 else 0.0]
                except (TypeError, ValueError):
                    continue

    def _cv_from(self, d: dict) -> None:
        self.cv_data = {}
        for k, v in (d or {}).items():
            if k in ("rgb", "r", "g", "b") and isinstance(v, (list, tuple)):
                pts = [[float(p[0]), float(p[1])] for p in v
                       if isinstance(p, (list, tuple)) and len(p) >= 2]
                if len(pts) >= 2:
                    self.cv_data[k] = pts

    def _hs_from(self, d: dict) -> None:
        self.hs_data = {}
        for k, v in (d or {}).items():
            if k in HS_KEYS and isinstance(v, (list, tuple)):
                pts = [[float(p[0]), float(p[1])] for p in v
                       if isinstance(p, (list, tuple)) and len(p) >= 2]
                if len(pts) >= 2:
                    self.hs_data[k] = pts

    def _lut_reload_at_playhead(self) -> None:
        """切帧：这四张卡跟着显示当前帧生效的参数（只动这四张卡，不重建整份面板）"""
        c = self._clip
        if c is None:
            self._lut_last_sig = None
            return
        if not any((c.kf or {}).get(self._lut_prop(f)) for f in self.LUT_FIELD_PROP):
            self._lut_last_sig = None
            self._lut_sync_all()
            return
        # 阶梯保持：同一段内每帧生效值相同，只有跨段（生效帧号变了）才需要重载四张卡
        rel = self._rel()
        sig = []
        for f in self.LUT_FIELD_PROP:
            pts = (c.kf or {}).get(self._lut_prop(f)) or []
            eff = 0
            for fr, _v in pts:
                if int(fr) <= rel:
                    eff = int(fr)
            sig.append((f, len(pts), eff))
        sig.append(id(c))
        if sig == self._lut_last_sig:
            self._lut_sync_all()
            return
        self._lut_last_sig = sig
        self._h7_from(self._lut_src("hsl7"))
        self._h7_sync_ui()
        self._wh_from(self._lut_src("wheels"))
        self.wh_before = dict(self.wh_data)
        self._wh_sync_ui()
        self._cv_from(self._lut_src("curves"))
        self.cv_before = None
        self._cv_sync_ui()
        self._hs_from(self._lut_src("huesat"))
        self.hs_before = None
        self._hs_sync_ui()
        self._lut_sync_all()

    # ---- v0.7.53 七色分通道 HSL ----
    def _h7_pick(self, key: str):
        self.h7_cur = key
        self._h7_sync_ui()

    def _h7_sync_ui(self):
        """按当前通道回填三根杆 + 色块选中态（信号全屏蔽）"""
        for k, b in self.h7_chips.items():
            b.blockSignals(True)
            b.setChecked(k == self.h7_cur)
            b.setEnabled(self.h7_ok)
            b.blockSignals(False)
        vals = list(self.h7_data.get(self.h7_cur) or [0.0, 0.0, 0.0])
        for i, s in enumerate(self.h7_sliders):
            v = float(vals[i]) if i < len(vals) else 0.0
            s.blockSignals(True)
            s.setValue(int(round(max(-100.0, min(100.0, v)))))
            s.blockSignals(False)
            s.setEnabled(self.h7_ok)
            self.h7_vals[i].setText("0" if abs(v) < 0.5 else f"{v:+.0f}")
            self.h7_vals[i].setObjectName("InspVal" if abs(v) > 0.5 else "InspValDim")
            self.h7_vals[i].style().unpolish(self.h7_vals[i])
            self.h7_vals[i].style().polish(self.h7_vals[i])
        self.h7_reset.setEnabled(self.h7_ok and bool(self.h7_data.get(self.h7_cur)))

    def _h7_press(self):
        self.h7_before = dict(self._clip.hsl7 or {}) if self._clip is not None else None
        # v0.7.78：有快照关键帧时，拖动前先留一份曲线（撤销要回到这里）
        self._lut_kfb["hsl7"] = self._lut_kf_rows("hsl7")
        # 拖动前把"当前通道的原值"留一份，_h7_move 只在副本上改
        if self._clip is not None and self.h7_cur not in self.h7_data:
            self.h7_data[self.h7_cur] = [0.0, 0.0, 0.0]

    def _h7_move(self, idx: int, val: int):
        if not self.h7_ok:
            return
        cur = list(self.h7_data.get(self.h7_cur) or [0.0, 0.0, 0.0])
        while len(cur) < 3:
            cur.append(0.0)
        cur[idx] = float(val)
        self.h7_data[self.h7_cur] = cur
        self.h7_vals[idx].setText("0" if abs(val) < 0.5 else f"{val:+d}")
        self.h7_vals[idx].setObjectName("InspVal" if abs(val) > 0.5 else "InspValDim")
        self.h7_vals[idx].style().unpolish(self.h7_vals[idx])
        self.h7_vals[idx].style().polish(self.h7_vals[idx])
        self.h7_reset.setEnabled(True)

    def _h7_snapshot(self) -> dict | None:
        out = {}
        for k, v in self.h7_data.items():
            try:
                t = [float(v[0]), float(v[1]), float(v[2])]
            except (IndexError, TypeError, ValueError):
                continue
            if max(abs(t[0]), abs(t[1]), abs(t[2])) > 0.5:
                out[k] = t
        return out or None

    def _h7_release(self):
        if not self.h7_ok or self._clip is None:
            return
        after = self._h7_snapshot()
        before = self.h7_before
        if (before or None) == (after or None):
            self._h7_sync_ui()
            return
        # v0.7.78：有快照关键帧 → 写播放头这一帧，撤销走 SetKeyframe；
        # 没有关键帧 → 老路径，改静态字段并压 SetHsl7
        if self._lut_has_kf("hsl7"):
            self._lut_write("hsl7", after)
            if self._kf_push:
                self._kf_push(self._clip, self._lut_prop("hsl7"),
                              self._lut_kfb.get("hsl7"), self._lut_kf_rows("hsl7"))
            self._lut_kfb.pop("hsl7", None)
            self._h7_sync_ui()
            self._lut_sync_all()
            return
        self._lut_write("hsl7", after)
        # 同 wheelsCommit：dict 信号不收 None，空档用空字典
        self.hsl7Commit.emit(dict(before) if before else {},
                             dict(after) if after else {})
        self._h7_sync_ui()

    def _h7_reset(self):
        if not self.h7_ok or self._clip is None:
            return
        before = self._lut_src("hsl7")
        kfb = self._lut_kf_rows("hsl7")
        self.h7_data.pop(self.h7_cur, None)
        after = self._h7_snapshot()
        self._lut_write("hsl7", after)
        if (before or None) != (after or None):
            if self._lut_has_kf("hsl7"):
                if self._kf_push:
                    self._kf_push(self._clip, self._lut_prop("hsl7"),
                                  kfb, self._lut_kf_rows("hsl7"))
            else:
                self.hsl7Commit.emit(before or {}, dict(after) if after else {})
        self._h7_sync_ui()
        self._lut_sync_all()

    # ---- v0.7.56 四点曲线 ----
    def _cv_pick(self, k: str):
        self.cv_cur = k
        for kk, b in self.cv_chips.items():
            b.blockSignals(True)
            b.setChecked(kk == k)
            b.blockSignals(False)
        self.cv_editor.set_channel(k)

    def _cv_sync_ui(self):
        self.cv_editor.set_curves(self.cv_data)
        self.cv_editor.set_channel(self.cv_cur)
        self.cv_editor.arm(self.cv_ok)
        for b in self.cv_chips.values():
            b.setEnabled(self.cv_ok)
        self.cv_reset.setEnabled(self.cv_ok)
        self.cv_reset_all.setEnabled(self.cv_ok)

    def _cv_live(self, d: dict):
        """拖动中：只把规整后的曲线写进模型（预览跟着变），不压撤销"""
        if not self.cv_ok or self._clip is None:
            return
        if self.cv_before is None:
            self.cv_before = self._lut_src("curves")
            self._lut_kfb["curves"] = self._lut_kf_rows("curves")
        from ..engine.curves import norm as _norm
        self._lut_write("curves", _norm(d))
        self.cv_data = dict(d)

    def _cv_commit(self, d: dict):
        """松手 / 删点 / 复位：整份快照提交一条撤销"""
        if not self.cv_ok or self._clip is None:
            return
        from ..engine.curves import norm as _norm
        if self.cv_before is None:
            self.cv_before = self._lut_src("curves")
            self._lut_kfb["curves"] = self._lut_kf_rows("curves")
        before = dict(self.cv_before or {})
        after = _norm(d)
        self.cv_data = dict(d)
        has_kf = self._lut_has_kf("curves")
        self._lut_write("curves", after)
        self.cv_before = None
        if has_kf:
            if self._kf_push:
                self._kf_push(self._clip, self._lut_prop("curves"),
                              self._lut_kfb.get("curves"), self._lut_kf_rows("curves"))
            self._lut_kfb.pop("curves", None)
        elif (before or None) != (after or None):
            # 同 wheels：dict 信号收不了 None，空档传空字典
            self.curvesCommit.emit(before, dict(after))
        self._cv_sync_ui()
        self._lut_sync_all()

    def _cv_reset_one(self):
        if not self.cv_ok or self._clip is None:
            return
        self.cv_before = self._lut_src("curves")
        self._lut_kfb["curves"] = self._lut_kf_rows("curves")
        self.cv_editor.reset_channel()
        self._cv_commit(self.cv_editor.curves())

    def _cv_reset_all(self):
        if not self.cv_ok or self._clip is None:
            return
        self.cv_before = self._lut_src("curves")
        self._lut_kfb["curves"] = self._lut_kf_rows("curves")
        self.cv_editor.set_curves(None)
        self._cv_commit(self.cv_editor.curves())

    # ---- v0.7.60 色相饱和度曲线 ----
    def _hs_pick(self, k: str):
        self.hs_cur = k
        for kk, b in self.hs_chips.items():
            b.blockSignals(True)
            b.setChecked(kk == k)
            b.blockSignals(False)
        self.hs_editor.set_channel(k)

    def _hs_sync_ui(self):
        self.hs_editor.set_curves(self.hs_data)
        self.hs_editor.set_channel(self.hs_cur)
        self.hs_editor.arm(self.hs_ok)
        for b in self.hs_chips.values():
            b.setEnabled(self.hs_ok)
        self.hs_reset.setEnabled(self.hs_ok)
        self.hs_reset_all.setEnabled(self.hs_ok)

    def _hs_live(self, d: dict):
        if not self.hs_ok or self._clip is None:
            return
        if self.hs_before is None:
            self.hs_before = self._lut_src("huesat")
            self._lut_kfb["huesat"] = self._lut_kf_rows("huesat")
        from ..engine.huesat import norm as _norm
        self._lut_write("huesat", _norm(d))
        self.hs_data = dict(d)

    def _hs_commit(self, d: dict):
        if not self.hs_ok or self._clip is None:
            return
        from ..engine.huesat import norm as _norm
        if self.hs_before is None:
            self.hs_before = self._lut_src("huesat")
            self._lut_kfb["huesat"] = self._lut_kf_rows("huesat")
        before = dict(self.hs_before or {})
        after = _norm(d)
        self.hs_data = dict(d)
        has_kf = self._lut_has_kf("huesat")
        self._lut_write("huesat", after)
        self.hs_before = None
        if has_kf:
            if self._kf_push:
                self._kf_push(self._clip, self._lut_prop("huesat"),
                              self._lut_kfb.get("huesat"), self._lut_kf_rows("huesat"))
            self._lut_kfb.pop("huesat", None)
        elif (before or None) != (after or None):
            self.huesatCommit.emit(before, dict(after))
        self._hs_sync_ui()
        self._lut_sync_all()

    def _hs_reset_one(self):
        if not self.hs_ok or self._clip is None:
            return
        self.hs_before = self._lut_src("huesat")
        self._lut_kfb["huesat"] = self._lut_kf_rows("huesat")
        self.hs_editor.reset_channel()
        self._hs_commit(self.hs_editor.curves())

    def _hs_reset_all(self):
        if not self.hs_ok or self._clip is None:
            return
        self.hs_before = self._lut_src("huesat")
        self._lut_kfb["huesat"] = self._lut_kf_rows("huesat")
        self.hs_editor.set_curves(None)
        self._hs_commit(self.hs_editor.curves())

    # ---- v0.7.57 示波器 ----
    def _sc_pick(self, k: str):
        """切图：只换画法，不动数据；顺手请主窗刷一帧（当前帧可能已经变了）"""
        self.sc_mode = k
        for kk, b in self.sc_chips.items():
            b.setChecked(kk == k)
        self.sc_view.set_mode(k)
        self.sc_view.set_data(self.sc_data)
        self.scopeRefresh.emit()

    def set_scope(self, data: dict | None):
        """主窗渲完一帧后回填统计结果"""
        self.sc_data = data
        self.sc_view.set_data(data)
        # v0.7.60 曲线卡背后的素材直方图：与示波器同源（调色后成片的亮度 256 bin）
        lum = hue = None
        if data:
            hist = data.get("hist") or {}
            if isinstance(hist, dict):
                lum = hist.get("l")
            hue = data.get("hue")
        # 四点曲线的横轴是输入亮度 → 垫亮度直方图；
        # 色相饱和度曲线的横轴是色相 → 垫色相分布（拿亮度去垫会读错）
        self.cv_editor.set_hist(lum)
        self.hs_editor.set_hist(hue)
        if not data:
            self.sc_info.setText("—")
            return
        self.sc_info.setText(
            f"亮度 {data.get('mean', 0) * 100:.0f}% · "
            f"暗部 {data.get('lo', 0) * 100:.1f}% · "
            f"高光 {data.get('hi', 0) * 100:.1f}%")

    def clear_scope(self, text: str = "无画面"):
        self.sc_data = None
        self.sc_view.set_empty(text)
        self.sc_info.setText("—")
        self.cv_editor.set_hist(None)
        self.hs_editor.set_hist(None)

    # ---- v0.7.66 示波器选区统计 ----
    def set_region_stats(self, d: dict | None):
        """主窗算完框内统计后回填：框里画读数，底部那行换成框内读数"""
        self.sc_view.set_region(d)
        if not d:
            if self.sc_data:
                self.set_scope(self.sc_data)
            else:
                self.sc_info.setText("—")
            return
        self.sc_info.setText(
            f"框内 {d['w']}×{d['h']} · "
            f"亮度 {d['luma_mean'] * 100:.0f}% "
            f"({d['luma_min'] * 100:.0f}–{d['luma_max'] * 100:.0f}%，"
            f"5–95% {d['luma_p5'] * 100:.0f}–{d['luma_p95'] * 100:.0f}%) · "
            f"RGB {d['r'] * 100:.0f}/{d['g'] * 100:.0f}/{d['b'] * 100:.0f} · "
            f"饱和 {d['sat_mean'] * 100:.0f}% · "
            f"黑场 {d['clip_lo'] * 100:.1f}% · 白场 {d['clip_hi'] * 100:.1f}%")

    # ---- v0.7.55 三路色轮 ----
    def _wh_snapshot(self) -> dict:
        """从控件现值拼一份 {轮: [x, y, level]}，全零轮子不写"""
        out = {}
        for k in WH_KEYS:
            x, y = self.wh_wheels[k].pos()
            lv = float(self.wh_level[k].value())
            if max(abs(x), abs(y)) > 0.01 or abs(lv) > 0.5:
                out[k] = [round(x, 4), round(y, 4), round(lv, 2)]
        return out

    def _wh_sync_ui(self):
        """按 self.wh_data 回填三个轮与亮度滑杆（信号全屏蔽，不给提交）"""
        for k in WH_KEYS:
            x, y, lv = (self.wh_data.get(k) or [0.0, 0.0, 0.0])
            w = self.wh_wheels[k]
            w.set_pos(x, y)
            w.arm(self.wh_ok)
            s = self.wh_level[k]
            s.blockSignals(True)
            s.setValue(int(round(lv)))
            s.blockSignals(False)
            s.setEnabled(self.wh_ok)
            lab = self.wh_lvals[k]
            lab.setText("0" if abs(lv) < 0.5 else f"{lv:+.0f}")
            lab.setObjectName("InspVal" if abs(lv) > 0.5 else "InspValDim")
        self.wh_reset.setEnabled(self.wh_ok)

    def _wh_press(self):
        if self._clip is not None:
            # 有快照关键帧时 before 取当前帧生效值，撤销也走 SetKeyframe
            self.wh_before = self._lut_src("wheels")
            self._lut_kfb["wheels"] = self._lut_kf_rows("wheels")

    def _wh_level_live(self, k, val: int):
        lab = self.wh_lvals[k]
        lab.setText("0" if abs(val) < 0.5 else f"{val:+d}")
        lab.setObjectName("InspVal" if abs(val) > 0.5 else "InspValDim")

    def _wh_apply(self):
        """把控件现值与 before 比对后压一条提交（松手 / 双击复位共用）"""
        if not self.wh_ok or self._clip is None:
            return
        before = dict(self.wh_before or {})
        after = self._wh_snapshot()
        self.wh_data = dict(after)
        if (before or None) == (after or None):
            self._wh_sync_ui()
            return
        has_kf = self._lut_has_kf("wheels")
        self._lut_write("wheels", after)
        self.wh_before = dict(after)
        if has_kf:
            if self._kf_push:
                self._kf_push(self._clip, self._lut_prop("wheels"),
                              self._lut_kfb.get("wheels"), self._lut_kf_rows("wheels"))
            self._lut_kfb.pop("wheels", None)
        else:
            # Signal(dict, dict) 不能收 None（Qt 侧报 Cannot copy-convert NoneType），
            # 空档用空字典表示，主窗侧再折回 None
            self.wheelsCommit.emit(before, dict(after))
        self._wh_sync_ui()
        self._lut_sync_all()

    def _wh_commit(self, k, x: float, y: float):
        """色盘松手 / 双击：控件已经是最新位置，直接提交"""
        if not self.wh_ok or self._clip is None:
            return
        if self.wh_before is None:
            self.wh_before = self._lut_src("wheels")
            self._lut_kfb["wheels"] = self._lut_kf_rows("wheels")
        self._wh_apply()

    def _wh_commit_level(self, k):
        if self.wh_before is None and self._clip is not None:
            self.wh_before = self._lut_src("wheels")
            self._lut_kfb["wheels"] = self._lut_kf_rows("wheels")
            # 滑杆拖动过程中 valueChanged 已改过数值，before 必须用拖动前的快照；
            # 没有 press 时（键盘/滚轮）退化成「当前模型值」，此时不会产生假撤销。
        self._wh_apply()

    def _wh_reset_one(self, k: str):
        if not self.wh_ok or self._clip is None:
            return
        self.wh_before = self._lut_src("wheels")
        self._lut_kfb["wheels"] = self._lut_kf_rows("wheels")
        self.wh_wheels[k].set_pos(0.0, 0.0)
        s = self.wh_level[k]
        s.blockSignals(True)
        s.setValue(0)
        s.blockSignals(False)
        self._wh_level_live(k, 0)
        self._wh_apply()

    def _wh_reset_all(self):
        if not self.wh_ok or self._clip is None:
            return
        self.wh_before = self._lut_src("wheels")
        self._lut_kfb["wheels"] = self._lut_kf_rows("wheels")
        for k in WH_KEYS:
            self.wh_wheels[k].set_pos(0.0, 0.0)
            s = self.wh_level[k]
            s.blockSignals(True)
            s.setValue(0)
            s.blockSignals(False)
            self._wh_level_live(k, 0)
        self._wh_apply()

    def _pick_lut(self):
        c = self._clip
        if c is None:
            return
        p, _ = QFileDialog.getOpenFileName(self, "选择 LUT", str(LUT_DIR),
                                           "LUT (*.cube *.3dl)")
        if not p:
            return
        src = Path(p)
        LUT_DIR.mkdir(parents=True, exist_ok=True)
        dst = LUT_DIR / src.name
        if src.resolve() != dst.resolve():
            shutil.copy2(src, dst)
        rel = f"assets/luts/{dst.name}"
        if self.on_lut:
            self.on_lut(c, str(getattr(c, "lut", "") or ""), rel,
                        float(getattr(c, "lut_mix", 1.0) or 0.0), 1.0)

    def _clear_lut(self):
        c = self._clip
        if c is None or not str(getattr(c, "lut", "") or ""):
            return
        if self.on_lut:
            self.on_lut(c, str(getattr(c, "lut", "") or ""), "",
                        float(getattr(c, "lut_mix", 1.0) or 0.0), 1.0)

    # ---- v0.7.27 外观预设 ----
    def refresh_presets(self, keep: str = ""):
        """重读预设库；保留当前选择，空库时给一行占位并禁用应用。"""
        cur = keep or str(self.preset_box.currentData() or "")
        names = self.preset_store.names()
        self.preset_box.blockSignals(True)
        self.preset_box.clear()
        for n in names:
            self.preset_box.addItem(n, n)
        if not names:
            self.preset_box.addItem("（暂无预设）", "")
        if cur in names:
            self.preset_box.setCurrentIndex(names.index(cur))
        self.preset_box.blockSignals(False)
        self.preset_box.setEnabled(bool(names))
        can_apply = bool(names) and self._clip is not None \
            and self._clip.track in ("video", "overlay", "adjust")
        can_save = self._clip is not None and self._clip.track in ("video", "overlay", "adjust")
        self.preset_apply.setEnabled(can_apply)
        self.preset_save.setEnabled(can_save)
        self.preset_del.setEnabled(bool(names))

    def _save_preset(self):
        c = self._clip
        if c is None:
            return
        name, ok = QInputDialog.getText(self, "保存外观预设", "预设名（最多 24 字）：")
        name = str(name or "").strip()
        if not ok or not name:
            return
        if self.preset_store.has(name):
            r = QMessageBox.question(self, "覆盖预设", f"「{name}」已存在，覆盖吗？")
            if r != QMessageBox.Yes:
                return
        try:
            saved = self.preset_store.save(name, capture_style(c))
        except (OSError, ValueError) as e:
            QMessageBox.warning(self, "保存失败", f"{type(e).__name__}: {e}")
            return
        self.refresh_presets(saved)
        self.presetMessage.emit(f"外观预设已保存 · {saved}")

    def _apply_preset(self):
        c = self._clip
        name = str(self.preset_box.currentData() or "")
        if c is None or not name:
            return
        data = self.preset_store.get(name)
        if not data:
            self.presetMessage.emit(f"预设不存在 · {name}")
            self.refresh_presets()
            return
        before = capture_style(c)
        apply_style(c, data)
        after = capture_style(c)
        self.refresh(c, 1)
        if self.on_preset:
            self.on_preset(c, before, after)
        self.presetMessage.emit(f"{c.name} · 已应用预设「{name}」")

    def _delete_preset(self):
        name = str(self.preset_box.currentData() or "")
        if not name:
            return
        r = QMessageBox.question(self, "删除预设", f"删除「{name}」？")
        if r != QMessageBox.Yes:
            return
        if self.preset_store.delete(name):
            self.refresh_presets()
            self.presetMessage.emit(f"已删除预设「{name}」")

    def clear(self, count: int = 0):
        self._clip = None
        self.bar.setText("未选中片段" if not count else f"已选 {count} 段")
        for r in self.rows:
            r.set("—", 50, dim=True)
            r.slider.setEnabled(False)
            r.set_kf_on(False)
            if r.key is not None:
                r.key.setEnabled(False)
        for r in self.brows:
            r.set("—", 50, dim=True)
            r.slider.setEnabled(False)
        self.bs_face.setEnabled(False)
        for r in self.bd_rows:
            r.set("—", 50, dim=True)
            r.slider.setEnabled(False)
        self.bd_face_btn.setEnabled(False)
        self.bd_face_lab.setText("未识别人脸")
        self.lut_lab.setText("未选中片段")
        self.lut_btn.setEnabled(False)
        self.lut_clear.setEnabled(False)
        self.h7_ok = False
        self.h7_data = {}
        self._h7_sync_ui()
        self.wh_ok = False
        self.wh_data = {}
        self._wh_sync_ui()
        self.cv_ok = False
        self.cv_data = {}
        self._cv_sync_ui()
        self.hs_ok = False
        self.hs_data = {}
        self._hs_sync_ui()
        self._lut_last_sig = None
        self._lut_sync_all()
        self.refresh_presets()
        self.hint.setVisible(True)

    def refresh(self, clip: Clip | None, count: int = 0):
        if clip is None:
            self.clear(count)
            return
        self._clip = clip
        self.bar.setText(f"{clip.name} · {KIND_TAG.get(clip.track, clip.track)}")
        ok = clip.track in ("video", "overlay", "adjust")
        self._lut_last_sig = None      # 换片段 / 重新刷新：强制下一次重载四张卡
        for r in self.rows:
            # v0.7.64：有关键帧时显示播放头处的插值，菱形点亮
            w = bool(ok)
            r.set_param(self._shown(clip, r.attr), writable=w)
            r.set_kf_on(bool((clip.kf or {}).get(r.attr)))
            if r.key is not None:
                r.key.setEnabled(w)
        # v0.7.81 美颜三项：整段静态值，直接回填
        self.bs_face.blockSignals(True)
        self.bs_face.setChecked(bool(getattr(clip, "beauty_face_on", True)))
        self.bs_face.blockSignals(False)
        self.bs_face.setEnabled(bool(ok))
        for r in self.brows:
            r.set_param(float(getattr(clip, r.attr, 0.0) or 0.0), writable=bool(ok))
        # v0.7.89 美体四项 + 人脸状态
        for r in self.bd_rows:
            dflt = 0.55 if r.attr == "body_leg_y" else 0.0
            r.set_param(float(getattr(clip, r.attr, dflt) or dflt), writable=bool(ok))
        self.bd_face_btn.setEnabled(bool(ok and getattr(clip, "src", "")))
        self.bd_face_lab.setText(_bw.describe(clip) if ok else "—")
        lut = str(getattr(clip, "lut", "") or "")
        self.lut_lab.setText(f"LUT · {Path(lut).name}" if lut else "未挂 LUT · 可导入 .cube")
        self.lut_btn.setEnabled(ok)
        self.lut_clear.setEnabled(ok and bool(lut))
        self.h7_ok = ok
        self._h7_from(self._lut_src("hsl7", clip))
        self._h7_sync_ui()
        # v0.7.55 三路色轮回填
        self.wh_ok = ok
        self._wh_from(self._lut_src("wheels", clip))
        self.wh_before = dict(self.wh_data)
        self._wh_sync_ui()
        # v0.7.56 四点曲线回填
        self.cv_ok = ok
        self._cv_from(self._lut_src("curves", clip))
        self.cv_before = None
        self._cv_sync_ui()
        # v0.7.60 色相饱和度曲线回填
        self.hs_ok = ok
        self._hs_from(self._lut_src("huesat", clip))
        self.hs_before = None
        self._hs_sync_ui()
        self._lut_sync_all()
        self.refresh_presets()
        self.hint.setVisible(not ok)


class AudioPanel(QWidget):
    """整段音量 / 静音 / 淡入淡出（A1、A2 与带声音的视频片段）。"""

    commit = Signal(str, object, object)
    liveChanged = Signal(str, object)
    masterLive = Signal(float)          # v0.7.40 主音量拖动中
    masterCommit = Signal(float, float)  # v0.7.40 主音量松手（before, after）

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("RightPanel")
        self._clip: Clip | None = None

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        self.bar = QLabel("未选中片段")
        self.bar.setObjectName("InspSel")
        self.bar.setContentsMargins(14, 10, 14, 2)
        lay.addWidget(self.bar)

        self.r_gain = Row("音量", slider=True, attr="gain")
        self.mute_btn = QPushButton("静音这一段")
        self.mute_btn.setObjectName("GhostBtn")
        self.mute_btn.setCheckable(True)
        self.mute_btn.setFixedHeight(26)
        self.mute_btn.toggled.connect(self._mute_toggled)
        self.r_in = Row("淡入", slider=True, attr="fade_in")
        self.r_out = Row("淡出", slider=True, attr="fade_out")
        # v0.7.10 音频处理：降噪滑杆 + 变声预设下拉
        self.r_denoise = Row("降噪", slider=True, attr="denoise")
        # v0.7.62 声像 / 立体声平衡：左 ← 居中 → 右
        self.r_pan = Row("声像", slider=True, attr="pan")
        self.voice_box = QComboBox()
        self.voice_box.setObjectName("InspCombo")
        self.voice_box.addItems([v[0] for v in VOICE_PRESETS] + ["自定义"])
        self.voice_box.currentTextChanged.connect(self._voice_changed)
        voice_w = QWidget()
        voice_h = QHBoxLayout(voice_w)
        voice_h.setContentsMargins(0, 0, 0, 0)
        voice_h.setSpacing(10)
        voice_h.addWidget(_name("变声"))
        voice_h.addWidget(self.voice_box, 1)
        self.slider_rows = (self.r_gain, self.r_in, self.r_out, self.r_denoise, self.r_pan)
        # v0.7.40 工程主音量：所有轨道混完之后统一加减，不随片段走
        self.project = None
        self._master_db = 0.0
        self.r_master = Row("主音量", slider=True, attr="master_db")
        self.r_master.on_live = lambda _a, v: self.masterLive.emit(float(v))
        self.r_master.on_commit = lambda _a, b, v: self.masterCommit.emit(float(b), float(v))
        self.r_master.before_of = lambda _a: self._master_db
        self.r_master.set_param(0.0, True)
        lay.addWidget(Card("音频", [self.r_in, self.r_out, self.r_gain,
                                    self.r_denoise, self.r_pan, voice_w, self.mute_btn,
                                    self.r_master]))

        self.hint = QLabel("只作用于 A1 人声 / A2 音乐轨；淡入淡出按帧计（按工程帧率，最多 2 秒）；"
                           "降噪强度越高越干净但会削掉气声；变声只挪音高不动时长（共振峰不保持）；"
                           "声像只衰减对侧声道，居中 = 原样不增益")
        self.hint.setObjectName("InspHint")
        self.hint.setWordWrap(True)
        self.hint.setContentsMargins(14, 10, 14, 0)
        lay.addWidget(self.hint)
        lay.addStretch(1)

        for r in self.slider_rows:
            r.on_live = self._live
            r.on_commit = self._commit
            r.before_of = lambda attr: float(getattr(self._clip, attr, 0.0)) \
                if self._clip is not None else 0.0

    def _live(self, attr: str, v: float):
        if self._clip is None:
            return
        val = int(round(v)) if attr.startswith("fade_") else float(v)
        setattr(self._clip, attr, val)
        self.liveChanged.emit(attr, val)

    def _commit(self, attr: str, before: float, after: float):
        if self._clip is None:
            return
        if attr.startswith("fade_"):
            self.commit.emit(attr, int(round(before)), int(round(after)))
        else:
            self.commit.emit(attr, float(before), float(after))

    def _mute_toggled(self, on: bool):
        if self._clip is None:
            self.mute_btn.blockSignals(True)
            self.mute_btn.setChecked(False)
            self.mute_btn.blockSignals(False)
            return
        before = bool(self._clip.muted)
        if before == bool(on):
            return
        self._clip.muted = bool(on)
        self.mute_btn.setText("已静音（点此取消）" if on else "静音这一段")
        self.commit.emit("muted", before, bool(on))

    def _voice_changed(self, name: str):
        if self._clip is None:
            return
        preset = next((v for v in VOICE_PRESETS if v[0] == name), None)
        if preset is None:
            return
        half = float(preset[1])
        before = float(getattr(self._clip, "pitch", 0.0) or 0.0)
        if abs(before - half) < 1e-6:
            return
        self._clip.pitch = half
        self.commit.emit("pitch", before, half)

    def _voice_name(self, clip: Clip) -> str:
        p = float(getattr(clip, "pitch", 0.0) or 0.0)
        for name, half in VOICE_PRESETS:
            if abs(float(half) - p) < 1e-6:
                return name
        return "自定义"

    def clear(self, count: int = 0):
        self._clip = None
        self.bar.setText("未选中片段" if not count else f"已选 {count} 段")
        for r in self.slider_rows:
            r.set("—", 50, dim=True)
            r.slider.setEnabled(False)
        self.voice_box.blockSignals(True)
        self.voice_box.setCurrentText("原声")
        self.voice_box.blockSignals(False)
        self.voice_box.setEnabled(False)
        self.mute_btn.blockSignals(True)
        self.mute_btn.setChecked(False)
        self.mute_btn.blockSignals(False)
        self.mute_btn.setEnabled(False)
        self.hint.setVisible(True)
        self._sync_master()

    def _sync_master(self):
        """主音量跟工程走：有没有选中片段都能调"""
        p = self.project
        db = float(getattr(p, "master_db", 0.0) or 0.0)
        self._master_db = db
        self.r_master.set_param(db, p is not None)
        self.r_master.set(PARAMS["master_db"][2](db), _pct("master_db", db))
        self.r_master.val.setObjectName("InspVal")
        self.r_master.val.style().unpolish(self.r_master.val)
        self.r_master.val.style().polish(self.r_master.val)

    def refresh(self, clip: Clip | None, count: int = 0):
        if clip is None:
            self.clear(count)
            return
        self._clip = clip
        self.bar.setText(f"{clip.name} · {KIND_TAG.get(clip.track, clip.track)}")
        ok = clip.track != "caption"
        for r in self.slider_rows:
            r.set_param(float(getattr(clip, r.attr)), writable=ok)
        self.voice_box.blockSignals(True)
        self.voice_box.setCurrentText(self._voice_name(clip))
        self.voice_box.blockSignals(False)
        self.voice_box.setEnabled(ok)
        self.mute_btn.setEnabled(ok)
        self.mute_btn.blockSignals(True)
        self.mute_btn.setChecked(bool(clip.muted))
        self.mute_btn.blockSignals(False)
        self.mute_btn.setText("已静音（点此取消）" if clip.muted else "静音这一段")
        self.hint.setVisible(not ok)
        self._sync_master()





