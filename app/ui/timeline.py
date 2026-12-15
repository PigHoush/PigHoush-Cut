"""U2 时间轴：自绘轨道、片段拖拽 / 边缘裁切 / 吸附 / 播放头 / 刀片。

坐标约定：内部一律用帧（int），只有绘制与命中测试时换算成像素。
裁剪路径：只看视口内的片段，1500 段也能稳住帧率。
"""
from __future__ import annotations

import copy
import json
import time
from bisect import bisect_left
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (QColor, QFont, QFontMetrics, QPainter, QPainterPath, QPen,
                           QPixmap, QPolygon)
from PySide6.QtWidgets import QMenu, QScrollBar, QWidget

_STILL_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}

from ..engine.compound import build_multicam, build_spec, make_parent
from ..model.commands import (ApplyClipAttrs, ApplyEdits, BatchCommand, DeleteClip, DetachAudio,
                              DuplicateClip, Group,
                              GroupSelection,
                              InsertClip, MoveClip, MoveClipToTrack, MoveClips, OverwriteTrack,
                              RippleDelete, ReplaceTrackClips, SetClipAttr, SetFlag, SetName,
                              SetMulticamAngle,
                              SetMulticamSync, SetTrackFlag,
                              RippleInsert, SetParam, SplitClip, TrimClip, UndoStack, UngroupClip)
from ..model.commands import max_id
from ..model.media import KIND_TRACK, MEDIA_MIME, MediaItem
from ..model.project import (FPS, TRACK_COLORS, TRACK_H_DEFAULT, TRACK_H_MAX,
                             TRACK_H_MIN, Clip, Project, Track, fmt_tc)
from ..roots import ROOT  # noqa: E402  —— 打包后根目录由 exe 位置决定

RULER_H = 26
ROW_H = TRACK_H_DEFAULT      # 标准行高（每轨可在 TRACK_H_MIN..MAX 间单独调）
ROW_HOVER = 5                # 轨道头下沿拖拽带宽度
FADE_HANDLE_W = 9            # v0.7.65 淡入淡出拖柄命中宽（居中在片段左右上角）
GAIN_HIT = 3                 # v0.7.65 音量线命中半径（px，只对音频轨）
GAIN_MIN_DB, GAIN_MAX_DB = -24.0, 12.0
GAIN_TOP_PCT = 0.10          # +12dB 落在片段顶部 10% 处（0dB 因此避开垂直中线）
HEAD_W = 124
SCROLL_H = 12
EDGE_PX = 6
SNAP_PX = 8
SNAP_PX_TIERS = (4, 8, 16)   # v0.7.71 可调吸附距离（像素）：精细 / 标准 / 宽松
# v0.7.71 吸附源样式：类型 → (颜色, 图形)。片段=磁铁、播放头=竖条、标记=小旗、入出点=方括号
SNAP_STYLES = {
    "clip":     ("#6FDAFF", "magnet"),
    "playhead": ("#E8EDF3", "bar"),
    "marker":   ("#FFC661", "flag"),
    "inout":    ("#7EE0A8", "bracket"),
    "zero":     ("#9AB4D6", "magnet"),
}
INSERT_SNAP = 6          # 插入落点吸附阈值（帧，25fps 下约 0.24 s）

TOOL_SELECT = "select"
TOOL_BLADE = "blade"


def _kind_group(kind: str) -> str:
    """v0.7.72 轨道大类：视频（主轨 / 画中画）、音频（人声 / BGM）、其他按原名。

    「跨轨吸附只吸同类轨」用它判断：拖视频别被 BGM 的切点粘住。
    """
    if kind in ("video", "overlay"):
        return "video"
    if kind in ("voice", "bgm"):
        return "audio"
    return kind


# v0.8.35：浅色映射表已并进 palette.py（P["tl_map"] / P["tl_map_rgba"] /
# P["track_colors"]），换肤只改一处；这里只留取色函数。
# 片段圆角：原来 4px 偏硬，47px 高的轨道里看着像色块，收到 6px 才有"卡片"感。
_CLIP_R = 6


def _tc(kind: str) -> tuple[str, str]:
    """轨道配色：主题给了覆盖表就用（浅色柔和版），否则用项目里的深色常量。"""
    from . import palette as pal
    table = pal.P.get("track_colors") or TRACK_COLORS
    return table.get(kind, TRACK_COLORS[kind])


def _c(hexv: str) -> QColor:
    """按当前主题取自绘颜色：深色原值（映射表为空），浅色走映射表。"""
    from . import palette as pal
    m = pal.P.get("tl_map") or {}
    return QColor(m.get(hexv.upper(), hexv))


def _c4(r: int, g: int, b: int, a: int = 255) -> QColor:
    from . import palette as pal
    m = pal.P.get("tl_map_rgba") or {}
    r, g, b, a = m.get((r, g, b, a), (r, g, b, a))
    return QColor(r, g, b, a)


class TimelineView(QWidget):
    playheadChanged = Signal(int, int)      # 当前帧, 总帧数
    selectionChanged = Signal(int)         # 选中数量
    undoChanged = Signal(bool, bool)       # can_undo, can_redo
    statusChanged = Signal(str)
    trackLocked = Signal(str, bool)       # 轨道 tag, 是否锁定
    trackRemoveRequested = Signal(object) # 轨道头右键「删除轨道」→ 交给主窗入撤销栈
    marksChanged = Signal()               # 入点 / 出点改动
    heightsChanged = Signal()             # 轨道高度改动（主窗跟着调时间轴容器高度）
    playToggleRequested = Signal()        # 时间轴里按空格 → 主窗播放/暂停
    scrubStarted = Signal()               # 按住播放头 / 点标尺开始拖 → 主窗先暂停
    scrubFinished = Signal()              # 松手 → 原来在播就接着播
    clipActivated = Signal(object, int)   # 双击片段（片段, 双击处的帧）→ 主窗定位并预览
    markerMenuRequested = Signal(int, object)   # 右键标记点（帧, 全局坐标）→ 主窗弹菜单
    markersEdited = Signal(object, object, str) # 标记点整份前后快照 → 主窗压撤销
    compoundRequested = Signal()          # 右键「新建复合片段」→ 主窗预渲染后回填
    multicamRequested = Signal()          # 右键「新建多机位片段」
    multicamGridRequested = Signal(object) # v0.7.67 右键多机位父片段 → 宫格预览
    ungroupRequested = Signal(object)     # 右键「解组」→ 主窗/时间轴还原内层
    replaceRequested = Signal(object)     # v0.7.65 右键「替换素材」→ 主窗弹文件框
    renameRequested = Signal(object)      # v0.7.65 右键「重命名片段」→ 主窗弹输入框
    snapEnabledChanged = Signal(bool)     # v0.7.70 右键菜单改吸附 → 顶栏按钮同步
    zoomChanged = Signal(int)             # v0.7.70 时间轴内部缩放（滚轮 / +/- / 适应）→ 滑杆同步
    snapPxChanged = Signal(int)           # v0.7.71 吸附距离改了 → 主窗存 QSettings
    snapSameKindChanged = Signal(bool)    # v0.7.72 同类轨限制改了 → 主窗存 QSettings
    vocalsRequested = Signal(object)      # v0.7.80 右键「人声分离…」→ 主窗弹参数框

    def __init__(self, project: Project, parent=None):
        super().__init__(parent)
        self.project = project
        self.fps = project.fps
        self.px_per_sec = 48.0
        self.scroll_x = 0.0
        self.playhead = 0
        self.tool = TOOL_SELECT
        self._hover_frame = None      # 鼠标在轨道区所指的帧：画红色分割预览线，Ctrl+B 用它
        self.multi_select = False     # 顶栏「多选」按钮：单击累加而不是替换选中
        # 音频轨波形：主窗注入 callable(clip) -> {"peaks":[...], "total":帧}；None 则不画
        self.wave_provider = None
        # 视频轨缩略图：主窗注入 callable(src, 源内整秒, 行高) -> QPixmap|None
        self.thumb_provider = None
        self.selection: set[int] = set()
        # v0.7.69 Shift 连选：锚点片段 id（每次普通点击更新，Shift 点击时用它算区间）
        self._sel_anchor_id: int | None = None
        # v0.7.69 拖动浮标：光标旁显示时间码 / 时长 / 增量
        self._hint_text = ""
        self._hint_pos = None
        self._clipboard: list[tuple[str, Clip]] = []   # 复制/剪切出来的片段（轨 tag + 快照）
        self._paste_count = 0                          # 粘贴过几次，状态栏提示用
        self._attr_clip: dict = {}                     # v0.7.40 属性剪贴板
        try:
            from .. import config as _cfg
            _depth = _cfg.num("undo_depth", 200, 20, 5000)
        except Exception:                 # noqa: BLE001
            _depth = 200
        self.undo_stack = UndoStack(depth=_depth)
        self.undo_stack.changed = self._on_undo_changed
        self._mc_sync_worker = None      # 多机位音频同步分析线程

        # 交互状态
        self._mode = None            # scrub | move | trim_l | trim_r | marker
        self._marker_drag = None     # 拖动标记点：{before, frame, moved}
        self._active: Clip | None = None
        self._press_x = 0
        self._orig = (0, 0, 0)
        self._drag_delta = 0
        self._snap_line: int | None = None   # 吸附时高亮的帧位置
        self._snap_kind = ""                # v0.7.71 吸附源类型：clip / playhead / marker / inout / zero
        self._snap_label = ""               # v0.7.71 吸附源描述（「贴纸 2 起点」）
        self.snap_px = SNAP_PX              # v0.7.71 吸附距离（像素，可调 4 / 8 / 16）
        self.same_kind_snap = False         # v0.7.72 跨轨吸附只吸同类轨（视频/音频/其他）
        self._insert_kind = ""              # v0.7.72 插入落点吸到的来源类型
        self._insert_label = ""             # v0.7.72 插入落点吸到的来源描述
        self.link_enabled = True            # 音画联动总开关（关闭后拖动/裁切不再带音频）
        self.snap_enabled = True            # 自动吸附（片段边缘 / 播放头 / 标记）
        # v0.7.70：吸附反馈与范围
        self.cross_snap = True              # 跨轨吸附（关掉只吸本轨边界）
        self.snap_sound = True              # 吸附提示音（assets/snap.wav）
        self._snap_snd = None               # 懒加载 QSoundEffect（False = 不可用）
        self._beep_line: int | None = None  # 上次响过的吸附帧（同一目标不连响）
        self._beep_ms = 0.0
        self._press_snap = None             # 按下前的全轨快照（Esc 取消拖动用）
        self._press_playhead = 0            # 按下时的播放头（Esc 取消 scrub 用）
        self._scrub_click = False           # v0.7.85 点轨道 / 点片段时的定位收尾标记
        self._seek_click_head = None        # v0.7.85 点击定位出来的播放头（本次拖动不拿它吸附）
        self.magnet_enabled = True          # 主轨磁吸：主视频 / 人声轨删除后自动合拢空隙
        # v0.8.22 播放头跟随：播放 / 推进时时间轴要不要自动滚，用户可关。
        # 关掉后红线照样走、只是视口不动（拉远看全局 / 对着某段反复看时更稳）。
        self.follow_enabled = True
        self._over_row: int | None = None    # 跨轨拖动时的目标轨行（None=留在原轨）
        # 整组移动（P2 #22）：多选一起拖
        self._group: list[Clip] = []
        self._group_orig: dict[int, tuple] = {}   # clip.id -> (start, row)
        self._group_row_delta = 0
        self._group_before: list = []             # 全轨快照，松手压 MoveClips
        self._pending_deselect: int | None = None # 多选模式点已选：松手没拖才取消
        # 轨道高度拖拽（P2 #23）
        self._height_row: int | None = None
        self._height_orig = ROW_H
        self._height_press_y = 0
        # Alt 拖动复制（P2 #24）
        self._alt_copy = False
        self._alt_before: list = []       # [(clip,start,dur,src_in,track_kind)] 源轨按下前
        self._alt_source: Track | None = None
        self._alt_orig_id = 0
        # 素材卡从库拖进时间轴：落点虚影 + 目标轨/帧
        self._drop_preview: dict | None = None
        # 素材库查音轨：callable(src) -> bool|None；返回 False 时右键「音频分离」置灰
        self.audio_lookup = None
        # v0.7.65 时间轴直拖：音量线 / 淡入淡出拖柄
        self._gain_drag: dict | None = None    # {clip, before, closing}
        self._fade_drag: dict | None = None    # {clip, side, before_in, before_out}
        # 边缘自动横滚（剪映手感）：拖到时间轴左右边缘时持续滚动
        self._press_scroll = 0.0     # 按下时的横向滚动量，补偿滚动造成的位移
        self._last_pos = None        # 最近一次鼠标位置（滚动 tick 里重算拖动）
        self._auto_dir = 0
        self._auto_speed = 1.0       # 越贴边越快：0.8x ~ 5x 基准步长
        self._auto_timer = QTimer(self)
        self._auto_timer.setInterval(40)
        self._auto_timer.timeout.connect(self._auto_tick)
        # 框选（空白处拉矩形）：{x0,y0,x1,y1,on,add,base}
        self._mband: dict | None = None

        self.setMouseTracking(True)
        self.setAcceptDrops(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMinimumHeight(self.height_hint())
        self._fill_cache: dict[str, QColor] = {}
        self._hl = _c4(255, 255, 255, 18)
        self._fg_cache: dict[str, QColor] = {}
        # 索引 / 概览缓存：避免每帧遍历 1500 段
        self._idx: dict[str, list[int]] = {}
        self._maxdur: dict[str, int] = {}
        self._row_map: dict[int, int] = {}     # v0.7.106 clip.id → 行号（_index 时重建）
        self._ov: dict[str, list[tuple[int, int]]] = {}
        self._ov_pps = 0.0
        self._dirty = True
        # v0.7.106 行几何缓存：row_top/row_height 原来每次都跑 sum()，重绘时被调上万次
        self._row_sig: tuple | None = None
        self._row_tops: list[int] = []
        self._row_hs: list[int] = []
        # v0.7.106 字体/省略文本缓存（drawText 与 elidedText 在 profile 里排前几）
        self._fonts: dict[tuple, QFont] = {}
        self._elide: dict[tuple, str] = {}
        self._last_dirty = None                # 上一次 paintEvent 的脏矩形（调试用）

        self.sbar = QScrollBar(Qt.Horizontal, self)
        self.sbar.setFixedHeight(SCROLL_H)
        self.sbar.valueChanged.connect(self._on_scroll)
        self._sync_scrollbar()

    # ---------------- 尺寸 / 滚动 ----------------
    def rows(self) -> list[Track]:
        return self.project.tracks

    @property
    def canvas_w(self) -> int:
        return max(1, self.width() - HEAD_W - 2)

    def content_width(self) -> int:
        return int(self.project.duration / self.fps * self.px_per_sec) + 400

    def _sync_scrollbar(self):
        span = max(1, self.content_width() - self.canvas_w)
        self.sbar.setRange(0, span)
        self.sbar.setPageStep(self.canvas_w)
        self.sbar.setSingleStep(int(self.px_per_sec))
        self.sbar.setValue(int(self.scroll_x))

    def _on_scroll(self, v: int):
        self.scroll_x = float(v)
        self.update()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.sbar.setGeometry(HEAD_W, self.height() - SCROLL_H, self.width() - HEAD_W, SCROLL_H)
        self._sync_scrollbar()

    # ---------------- 坐标换算 ----------------
    def x_to_frame(self, x: int) -> int:
        return max(0, int((x - HEAD_W + self.scroll_x) / self.px_per_sec * self.fps))

    def frame_to_x(self, f: int) -> float:
        return HEAD_W + f / self.fps * self.px_per_sec - self.scroll_x

    def _row_geom(self):
        """v0.7.106：行高/行顶一次算好缓存起来（原来 row_top 每次都 sum 全轨）。"""
        if not hasattr(self, "_row_sig"):
            self._row_sig = None
            self._row_tops = []
            self._row_hs = []
        rows = self.rows()
        sig = tuple(int(getattr(r, "height", ROW_H)) for r in rows)
        if sig != getattr(self, "_row_sig", None):
            tops, hs = [], []
            t = RULER_H
            for h in sig:
                hh = max(TRACK_H_MIN, min(TRACK_H_MAX, int(h)))
                tops.append(t)
                hs.append(hh)
                t += hh
            self._row_sig, self._row_tops, self._row_hs = sig, tops, hs
        return self._row_tops, self._row_hs

    def row_height(self, i: int) -> int:
        tops, hs = self._row_geom()
        if 0 <= i < len(hs):
            return hs[i]
        return ROW_H

    def row_top(self, i: int) -> int:
        tops, _hs = self._row_geom()
        if 0 <= i < len(tops):
            return tops[i]
        if i <= 0:
            return RULER_H
        return tops[-1] + _hs[-1] if tops else RULER_H

    def rows_bottom(self) -> int:
        return self.row_top(len(self.rows()))

    def height_hint(self) -> int:
        """时间轴控件的自然高度：标尺 + 所有行 + 横向滚动条"""
        return self.rows_bottom() + SCROLL_H + 2

    def row_at(self, y: int) -> int:
        if y < RULER_H:
            return -1
        rows = self.rows()
        top = RULER_H
        for i in range(len(rows)):
            h = self.row_height(i)
            if y < top + h:
                return i
            top += h
        return len(rows) - 1

    def row_rect(self, i: int) -> QRect:
        return QRect(0, self.row_top(i), self.width(), self.row_height(i))

    def clip_rect(self, clip: Clip, row: int) -> QRect:
        x0 = self.frame_to_x(clip.start)
        x1 = self.frame_to_x(clip.end)
        h = self.row_height(row)
        return QRect(int(x0), self.row_top(row) + 3, max(1, int(x1 - x0)), max(14, h - 7))

    def resize_row_at(self, pos) -> int | None:
        """轨道头下沿 5px 是高度拖拽带（只认左栏，避免和片段边缘抢）"""
        if pos.x() >= HEAD_W or pos.y() < RULER_H:
            return None
        row = self.row_at(pos.y())
        if row < 0:
            return None
        bottom = self.row_top(row) + self.row_height(row)
        return row if bottom - ROW_HOVER <= pos.y() < bottom else None

    def set_track_height(self, row: int, height: int, notify: bool = True):
        rows = self.rows()
        if not (0 <= row < len(rows)):
            return
        h = max(TRACK_H_MIN, min(TRACK_H_MAX, int(height)))
        if h == self.row_height(row):
            return
        rows[row].height = h
        self.setMinimumHeight(self.height_hint())
        self.update()
        if notify:
            self.heightsChanged.emit()
            self.statusChanged.emit(
                f"{rows[row].tag} 行高 {h}px（{TRACK_H_MIN}–{TRACK_H_MAX}）")

    def clip_at(self, pos: QPoint) -> tuple[Track, int, Clip] | None:
        row = self.row_at(pos.y())
        if row < 0:
            return None
        tr = self.rows()[row]
        f = self.x_to_frame(pos.x())
        for c in tr.clips:                  # 已按 start 排序，越过光标即停
            if c.start > f:
                break
            r = self.clip_rect(c, row)
            if r.left() - 2 <= pos.x() <= r.right() + 2:
                return tr, row, c
        return None

    # ---------------- 吸附 ----------------
    def _snap_targets_typed(self, tr: Track, ignore: Clip | None) -> dict[int, tuple[str, str]]:
        """v0.7.71 带来源的吸附目标：帧 → (类型, 描述)。

        类型：clip / marker / inout / playhead / zero。同一帧多个来源时按
        「片段 > 标记 > 入出点 > 播放头 > 序列起点」保留优先级高的那个，
        这样徽标和浮标提示说的是最贴近直觉的那个（片段边）。
        """
        out: dict[int, tuple[str, str]] = {}
        out[0] = ("zero", "序列起点")      # 0 是序列起点，优先级高于压在 0 上的片段
        lo, hi = self._view_lo() - 200, self._view_hi() + 200
        tracks = self.rows() if self.cross_snap else [tr]
        if self.cross_snap and self.same_kind_snap:
            grp = _kind_group(tr.kind)
            tracks = [t for t in tracks if _kind_group(t.kind) == grp]
        for t in tracks:
            for c in t.clips:
                if c is ignore or c.start < lo or c.start > hi:
                    continue
                nm = (getattr(c, "name", "") or "片段").strip()
                out.setdefault(int(c.start), ("clip", f"{nm} 起点"))
                out.setdefault(int(c.end), ("clip", f"{nm} 终点"))
        for m in getattr(self.project, "markers", []) or []:
            nm = str(m.get("name", "") or "").strip()
            out.setdefault(int(m.get("frame", 0)), ("marker", f"标记 {nm}" if nm else "标记点"))
        for f, label in ((getattr(self.project, "mark_in", 0), "入点"),
                         (getattr(self.project, "mark_out", 0), "出点")):
            if f:
                out.setdefault(int(f), ("inout", label))
        # v0.7.85：点击定位出来的播放头不参与本次拖动的吸附——它就在鼠标底下，
        # 拖片段时被它吸住会平白少一帧（_smoke_v0770 的 96px=50 帧会飘成 49）。
        if int(self.playhead) != getattr(self, "_seek_click_head", None):
            out.setdefault(int(self.playhead), ("playhead", "播放头"))
        return out

    def _snap_targets(self, tr: Track, ignore: Clip | None) -> list[int]:
        """吸附目标帧列表：0 / 播放头 / 标记点 / 入出点 / **所有轨道**的片段边界。

        v0.7.69：原来只取本轨边界，拖 V1 吸不到字幕轨、音乐轨的切点；
        剪映默认是跨轨吸附，这里补上（被拖的片段本身仍排除）。
        v0.7.71：实际候选由 `_snap_targets_typed()` 给出，这里只取帧号。
        """
        return list(self._snap_targets_typed(tr, ignore).keys())


    def _view_lo(self) -> int:
        return int(self.scroll_x / self.px_per_sec * self.fps)

    def _view_hi(self) -> int:
        return int((self.scroll_x + self.canvas_w) / self.px_per_sec * self.fps)

    def _snap_insert(self, at: int) -> tuple[int, bool]:
        """插入落点吸附：看所有轨道的片段边界（含 0），阈值 INSERT_SNAP 帧。

        点在片段中间（离两端都远）时原样返回，保留"从中间切开"的能力。
        v0.7.72：内部走 typed 候选，顺带记下吸到谁（`_insert_kind/_insert_label`）。
        """
        f, snapped, kind, label = self._snap_insert_info(at)
        self._insert_kind = kind
        self._insert_label = label
        return f, snapped

    def _snap_insert_info(self, at: int) -> tuple[int, bool, str, str]:
        """v0.7.72 插入落点：返回 (帧, 是否吸附, 来源类型, 来源描述)"""
        if not self.snap_enabled:
            return max(0, int(at)), False, "", ""
        if at <= 0:
            return 0, at != 0, "zero", "序列起点"
        cands: dict[int, tuple[str, str]] = {0: ("zero", "序列起点")}
        for tr in self.rows():
            for c in tr.clips:
                nm = (getattr(c, "name", "") or "片段").strip()
                cands.setdefault(int(c.start), ("clip", f"{nm} 起点"))
                cands.setdefault(int(c.end), ("clip", f"{nm} 终点"))
        best = None
        bkind, blabel = "", ""
        for f, (kind, label) in cands.items():
            d = abs(f - at)
            if d <= INSERT_SNAP and (best is None or d < abs(best - at)):
                best, bkind, blabel = f, kind, label
        if best is None:
            return at, False, "", ""
        return best, best != at, bkind, blabel

    def _snap(self, frame: int, tr: Track, ignore: Clip | None, moving_end: bool = False) -> int:
        """按像素阈值吸附，命中时记录吸附线（帧）+ 来源（v0.7.71）"""
        self._snap_line = None
        self._snap_kind = ""
        self._snap_label = ""
        if not self.snap_enabled:
            return frame
        if frame <= 0:
            self._snap_line = 0
            self._snap_kind = "zero"
            self._snap_label = "序列起点"
            return 0
        tol = int(self.snap_px / self.px_per_sec * self.fps) + 1
        best = None
        bkind, blabel = "", ""
        for cand, (kind, label) in self._snap_targets_typed(tr, ignore).items():
            d = abs(cand - frame)
            if d <= tol and (best is None or d < abs(best - frame)):
                best, bkind, blabel = cand, kind, label
        if best is not None:
            self._snap_line = best
            self._snap_kind = bkind
            self._snap_label = blabel
            self._snap_beep(best)
            return best
        return frame


    # ---------------- v0.7.70 吸附反馈 ----------------
    def _snap_line_w(self) -> float:
        """v0.7.72 吸附线宽度：吸附距离越大线越粗，一眼看出当前"松紧"（4→0.9 / 8→1.1 / 16→1.5）"""
        return 0.9 + (max(4, min(16, int(self.snap_px))) - 4) * 0.05

    def _paint_snap_badge(self, p: QPainter, sx: int, col: str):
        """v0.7.71 吸附徽标：14×13 圆角块，按来源画不同图形。

        clip=磁铁（两道竖线） · playhead=竖条 · marker=小旗 · inout=方括号 · zero=磁铁
        """
        shape = SNAP_STYLES.get(self._snap_kind, SNAP_STYLES["clip"])[1]
        bx, by = sx - 7.0, RULER_H + 3.0
        p.setPen(Qt.NoPen)
        p.setBrush(_c(col))
        p.drawRoundedRect(QRectF(bx, by, 14, 13), 3, 3)
        pen = QPen(_c("#0C1117"), 2.0, Qt.SolidLine, Qt.FlatCap)
        p.setPen(pen)
        if shape == "magnet":
            p.drawLine(QPointF(bx + 4.2, by + 3.0), QPointF(bx + 4.2, by + 9.6))
            p.drawLine(QPointF(bx + 9.8, by + 3.0), QPointF(bx + 9.8, by + 9.6))
        elif shape == "bar":
            p.drawLine(QPointF(bx + 7.0, by + 2.6), QPointF(bx + 7.0, by + 10.4))
        elif shape == "flag":
            p.drawLine(QPointF(bx + 4.6, by + 2.6), QPointF(bx + 4.6, by + 10.4))
            p.setBrush(_c("#0C1117"))
            p.setPen(Qt.NoPen)
            path = QPainterPath()
            path.moveTo(bx + 4.6, by + 2.8)
            path.lineTo(bx + 10.2, by + 4.9)
            path.lineTo(bx + 4.6, by + 7.0)
            path.closeSubpath()
            p.drawPath(path)
        elif shape == "bracket":
            p.drawLine(QPointF(bx + 3.6, by + 3.0), QPointF(bx + 3.6, by + 9.6))
            p.drawLine(QPointF(bx + 3.6, by + 3.0), QPointF(bx + 6.0, by + 3.0))
            p.drawLine(QPointF(bx + 3.6, by + 9.6), QPointF(bx + 6.0, by + 9.6))
            p.drawLine(QPointF(bx + 10.4, by + 3.0), QPointF(bx + 10.4, by + 9.6))
            p.drawLine(QPointF(bx + 10.4, by + 3.0), QPointF(bx + 8.0, by + 3.0))
            p.drawLine(QPointF(bx + 10.4, by + 9.6), QPointF(bx + 8.0, by + 9.6))
        # v0.7.72 强度：徽标右侧写当前吸附距离（4 / 8 / 16 px），一眼看出吸附"松紧"
        f = QFont("Microsoft YaHei UI", 7)
        f.setBold(True)
        p.setFont(f)
        tx, ty = bx + 17.0, by + 10.0
        p.setPen(QPen(_c("#0C1117"), 3.0))
        p.drawText(QPointF(tx, ty), str(int(self.snap_px)))
        p.setPen(QColor(col))
        p.drawText(QPointF(tx, ty), str(int(self.snap_px)))

    def _snap_effect(self):
        """懒加载吸附提示音；环境没有音频后端时静默降级（不抛异常）。"""
        if self._snap_snd is None:
            try:
                from PySide6.QtCore import QUrl
                from PySide6.QtMultimedia import QSoundEffect
                eff = QSoundEffect(self)
                wav = ROOT / "assets" / "snap.wav"
                eff.setSource(QUrl.fromLocalFile(str(wav)))
                eff.setVolume(0.35)
                self._snap_snd = eff
            except Exception:
                self._snap_snd = False
        return self._snap_snd or None

    def _snap_beep(self, line: int):
        """同一吸附目标只响一次（600ms 内不重复），避免拖动时连成一片。"""
        if not self.snap_sound:
            return
        now = time.monotonic() * 1000.0
        if self._beep_line == line and now - self._beep_ms < 600:
            return
        self._beep_line = line
        self._beep_ms = now
        eff = self._snap_effect()
        if eff is not None and eff.isLoaded():
            eff.play()

    # ---------------- 绘制 ----------------
    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.TextAntialiasing)
        # v0.7.106：只在脏矩形里做实际绘制。播放头推进时只重画那一条竖带，
        # 不必每帧把全部片段/缩略图/波形重画一遍（原来 720 段要 40–50 ms）。
        dr = ev.rect()
        self._last_dirty = dr
        full = dr.width() >= self.width() - 2 or dr.height() >= self.height() - 2
        p.fillRect(self.rect(), _c("#0C1117"))

        lo, hi = self._view_lo() - 100, self._view_hi() + 100
        rows = self.rows()

        # 轨道底纹 + 横线
        for i, tr in enumerate(rows):
            rr = self.row_rect(i)
            if not full and not dr.intersects(rr):
                continue
            p.fillRect(QRect(HEAD_W, rr.top(), self.width() - HEAD_W, rr.height()),
                       _c("#0E141D") if i % 2 == 0 else _c("#0B1016"))
            p.setPen(_c("#1B2532"))
            p.drawLine(HEAD_W, rr.bottom(), self.width(), rr.bottom())

        # 片段时间刻度竖线
        p.setPen(_c("#16202C"))
        step_s = self._tick_step()
        f0 = self._view_lo() // (step_s * self.fps) * (step_s * self.fps)
        f = f0
        while f <= hi:
            x = int(self.frame_to_x(f))
            if full or dr.left() - 2 <= x <= dr.right() + 2:
                p.drawLine(x, RULER_H, x, self.rows_bottom())
            f += step_s * self.fps

        # 片段
        # 起点带「转入」的片段，名字要避开接缝上的转场图标
        self._incoming = set()
        for tr in rows:
            prev = None
            for c in tr.clips:
                if prev is not None and prev.xfade and prev.xfade_dur > 0:
                    self._incoming.add(c.id)
                prev = c
        rows_n = len(rows)
        if self.px_per_sec < 24:
            # 远缩放（概览档）：按轨道合并成少量区间块，避免逐段换算
            ov = self._overview(self.px_per_sec)
            p.setPen(Qt.NoPen)
            for i, tr in enumerate(rows):
                if not full and not dr.intersects(self.row_rect(i)):
                    continue
                top = self.row_rect(i).top() + 4
                brush = self._fill_of(tr.kind)
                for s, e in ov.get(tr.tag, ()):
                    if e < lo or s > hi:
                        continue
                    x0 = int(self.frame_to_x(s))
                    x1 = int(self.frame_to_x(e))
                    rr = QRect(x0, top, max(2, x1 - x0), max(8, self.row_height(i) - 8))
                    if not full and not dr.intersects(rr):
                        continue
                    p.setBrush(brush)
                    p.drawRoundedRect(rr, 3, 3)          # 概览块也给圆角，不是硬色板
                    if rr.width() > 6:
                        p.setBrush(self._hl)
                        p.drawRect(rr.x() + 2, rr.y() + 1, rr.width() - 4, 1)
            for c in self._selected_clips():
                ri = self._row_of_clip(c)
                if ri is not None:
                    self._paint_clip(p, c, ri, self.clip_rect(c, ri))
        else:
            simple: dict[str, list[QRect]] = {}
            idx, maxdur = self._index()
            for i, tr in enumerate(rows):
                if not full and not dr.intersects(self.row_rect(i)):
                    continue
                starts = idx.get(tr.tag, [])
                i0 = bisect_left(starts, lo - maxdur.get(tr.tag, 0))
                for c in tr.clips[i0:]:
                    if c.start > hi:
                        break
                    if c.end < lo:
                        continue
                    r = self.clip_rect(c, i)
                    if not full and not dr.intersects(r):
                        continue
                    if r.width() <= 5 and c.id not in self.selection:
                        simple.setdefault(c.track, []).append(r)
                        continue
                    self._paint_clip(p, c, i, r)
            p.setPen(Qt.NoPen)
            for kind, rects in simple.items():
                p.setBrush(self._fill_of(kind))
                p.drawRects([r for r in rects if full or dr.intersects(r)])

        # 转场标记（压在最上层）
        self._paint_xfades(p, dr, full)

        # 跨轨拖动：在目标轨上画落位虚影（松手才真正搬过去）
        if self._over_row is not None and self._active is not None:
            rr = self.row_rect(self._over_row)
            x0 = int(self.frame_to_x(self._active.start))
            x1 = int(self.frame_to_x(self._active.end))
            box = QRect(x0, rr.top() + 3, max(4, x1 - x0), max(10, rr.height() - 7))
            p.setPen(QPen(_c("#6FDAFF"), 1, Qt.DashLine))
            p.setBrush(_c4(111, 218, 255, 40))
            p.drawRoundedRect(box, 4, 4)

        # 素材卡拖入 / 外部文件拖入：目标轨上的落位虚影 + 插入线
        d = self._drop_preview
        if d:
            rr = self.row_rect(d["row"])
            dur = int(d.get("dur") or getattr(d.get("item"), "dur", 0) or 6)
            x0 = int(self.frame_to_x(d["frame"]))
            x1 = int(self.frame_to_x(d["frame"] + max(6, dur)))
            box = QRect(x0, rr.top() + 3, max(8, x1 - x0), max(10, rr.height() - 7))
            ok = bool(d.get("valid"))
            line = _c("#6FDAFF") if ok else _c("#E87979")
            fill = _c4(111, 218, 255, 44) if ok else _c4(232, 121, 121, 36)
            p.setPen(QPen(line, 1, Qt.DashLine))
            p.setBrush(fill)
            p.drawRoundedRect(box, 4, 4)
            p.setPen(QPen(line, 1))
            p.drawLine(box.left(), rr.top(), box.left(), rr.bottom())
            p.setPen(line)
            f = QFont("Microsoft YaHei UI", 8)
            p.setFont(f)
            txt = (d.get("name") or getattr(d.get("item"), "name", "")) if ok \
                else (d.get("why") or "不可放置")
            p.drawText(box.adjusted(6, 0, -4, 0), Qt.AlignVCenter | Qt.AlignLeft,
                       QFontMetrics(f).elidedText(txt or "拖入", Qt.ElideRight,
                                                  max(1, box.width() - 10)))
            # v0.7.72 落点吸到了谁 / v0.7.73 会压住谁：卡片下方一行小字
            bits = []
            if ok and d.get("snapped") and (d.get("snap_label") or ""):
                bits.append(f"吸附 {d.get('snap_label')} · {int(self.snap_px)}px")
            if ok and d.get("cover_label"):
                bits.append(d["cover_label"])
            if bits:
                f2 = QFont("Microsoft YaHei UI", 7)
                p.setFont(f2)
                kind = d.get("snap_kind") or "clip"
                col = (QColor("#F2A45C") if d.get("cover_label")
                       else QColor(SNAP_STYLES.get(kind, SNAP_STYLES["clip"])[0]))
                p.setPen(col)
                txt2 = QFontMetrics(f2).elidedText(
                    " ｜ ".join(bits), Qt.ElideRight, max(120, box.width() + 60))
                p.drawText(QRect(box.left() + 4, box.bottom() + 1, max(120, box.width() + 60), 13),
                           Qt.AlignLeft | Qt.AlignVCenter, txt2)

        # 轨道头
        if full or dr.left() < HEAD_W:
            p.fillRect(QRect(0, 0, HEAD_W, self.height()), _c("#0B1019"))
            p.setPen(_c("#2A3B52"))
            p.drawLine(HEAD_W - 1, 0, HEAD_W - 1, self.height())
            self._paint_heads(p, rows)

        # 标尺
        if full or dr.top() < RULER_H:
            self._paint_ruler(p)

        # 入点 / 出点（P2）
        self._paint_marks(p, rows)

        # 场景切分打点（P3 · AI 场景检测）
        self._paint_scenes(p, rows)

        # 手动标记点（P2 #21）
        self._paint_markers(p, rows)

        # 吸附高亮（v0.7.70 线 + 磁铁徽标；v0.7.71 按来源换色换形；v0.7.72 线宽随吸附距离）
        if self._snap_line is not None:
            sx = int(self.frame_to_x(self._snap_line))
            col = SNAP_STYLES.get(self._snap_kind, SNAP_STYLES["clip"])[0]
            lw = self._snap_line_w()   # 4px→0.9 · 8px→1.1 · 16px→1.5
            p.setPen(QPen(_c(col), lw, Qt.DashLine))
            p.drawLine(sx, RULER_H, sx, self.rows_bottom())
            if sx > HEAD_W:
                self._paint_snap_badge(p, sx, col)



        # 分割预览线：鼠标停在轨道上时跟随鼠标，Ctrl+B 就切这条线（剪映同款）
        if self._hover_frame is not None and not self._mode:
            hx = int(self.frame_to_x(self._hover_frame))
            if hx > HEAD_W:
                p.setPen(QPen(_c("#FF5570"), 1.2, Qt.DashLine))
                p.drawLine(hx, RULER_H, hx, self.rows_bottom())
                p.setBrush(_c("#FF7A90"))
                p.setPen(Qt.NoPen)
                path = QPainterPath()
                path.moveTo(hx - 4, RULER_H)
                path.lineTo(hx + 4, RULER_H)
                path.lineTo(hx, RULER_H - 6)
                path.closeSubpath()
                p.drawPath(path)

        # 框选：空白处拉出的矩形（剪映里按住空白拖就是框选），圈中的片段实时描边
        if self._mband and self._mband.get("on"):
            r = self._mband_rect()
            hitting = self._mband_ids(r)
            for row, tr in enumerate(rows):
                for c in tr.clips:
                    if c.id in hitting:
                        cr = self.clip_rect(c, row)
                        p.setPen(QPen(_c("#6FDAFF"), 1.4))
                        p.setBrush(Qt.NoBrush)
                        p.drawRoundedRect(cr.adjusted(1, 1, -1, -1), 4, 4)
            p.setPen(QPen(_c("#6FDAFF"), 1, Qt.DashLine))
            p.setBrush(_c4(111, 218, 255, 30))
            p.drawRect(r)

        # 播放头
        px = int(self.frame_to_x(self.playhead))
        if HEAD_W <= px <= self.width():
            p.setPen(QPen(_c("#E9F3FF"), 1))
            p.drawLine(px, 0, px, self.height() - SCROLL_H)
            p.setBrush(_c("#E9F3FF"))
            path = QPainterPath()
            path.moveTo(px - 5, 0)
            path.lineTo(px + 5, 0)
            path.lineTo(px, 9)
            p.drawPath(path)

        # v0.7.69 拖动浮标（最后画，压在所有内容之上）
        self._paint_hint(p)

    def _paint_scenes(self, p: QPainter, rows: list[Track]):
        """场景切分线：紫罗兰色细虚线 + 顶部小菱形，只作标记不动片段。"""
        scenes = list(getattr(self.project, "scenes", []) or [])
        if not scenes:
            return
        ya = RULER_H
        yb = self.rows_bottom()
        p.setPen(QPen(_c("#BFA8FF"), 1, Qt.DashLine))
        for f in scenes:
            x = int(self.frame_to_x(f))
            if x < HEAD_W or x > self.width():
                continue
            p.drawLine(x, ya, x, yb)
            p.setPen(Qt.NoPen)
            p.setBrush(_c("#BFA8FF"))
            p.drawEllipse(QRect(x - 3, ya - 7, 6, 6))
            p.setPen(QPen(_c("#BFA8FF"), 1, Qt.DashLine))

    def _paint_markers(self, p: QPainter, rows: list[Track]):
        """手动标记点：标尺里的小旗 + 一条淡竖线，颜色按顺序循环。"""
        markers = list(getattr(self.project, "markers", []) or [])
        if not markers:
            return
        ya = RULER_H
        yb = self.rows_bottom()
        for m in markers:
            x = int(self.frame_to_x(int(m.get("frame", 0))))
            if x < HEAD_W or x > self.width():
                continue
            col = _c(m.get("color") or "#4E9BE8")
            # 轨道区淡竖线：只提示位置，不抢片段
            c2 = QColor(col)
            c2.setAlpha(110)
            p.setPen(QPen(c2, 1, Qt.DashLine))
            p.drawLine(x, ya, x, yb)
            # 标尺里的小旗（旗杆 + 三角旗面）
            p.setPen(QPen(col, 1))
            p.drawLine(x, 2, x, 12)
            p.setBrush(col)
            p.setPen(Qt.NoPen)
            p.drawPolygon(QPolygon([
                QPoint(x + 1, 2), QPoint(x + 9, 5), QPoint(x + 1, 9),
            ]))

    def _update_marker_tip(self, pos: QPoint):
        """悬停到标尺小旗上时给个名字提示，其他位置清掉。"""
        if pos.y() < RULER_H:
            m = self._marker_hit(pos.x())
            if m is not None:
                self.setToolTip(f"{m.get('name') or '标记'} · {fmt_tc(int(m.get('frame', 0)))}")
                return
        if self.toolTip():
            self.setToolTip("")

    def _marker_hit(self, x: int):
        """标尺命中测试：7px 内取最近的一条，没有返回 None"""
        best = None
        best_d = 9
        for m in getattr(self.project, "markers", []) or []:
            d = abs(int(self.frame_to_x(int(m.get("frame", 0)))) - x)
            if d <= best_d:
                best, best_d = m, d
        return best

    def _paint_marks(self, p: QPainter, rows: list[Track]):
        """入点 / 出点：区间外压暗 + 两条竖虚线 + 顶部小三角。"""
        if not self.project.has_marks():
            return
        a, b = self.project.span()
        ya = RULER_H
        yb = self.rows_bottom()
        xa = int(self.frame_to_x(a))
        xb = int(self.frame_to_x(b))

        p.setPen(Qt.NoPen)
        p.setBrush(_c4(0, 0, 0, 96))
        if xa > HEAD_W:
            p.drawRect(QRect(HEAD_W, ya, min(xa, self.width()) - HEAD_W, yb - ya))
        if xb < self.width():
            p.drawRect(QRect(max(HEAD_W, xb), ya, self.width() - max(HEAD_W, xb), yb - ya))

        for x, col, down in ((xa, _c("#35D0BA"), True), (xb, _c("#F0A64A"), False)):
            if not (HEAD_W <= x <= self.width()):
                continue
            p.setPen(QPen(col, 1, Qt.DashLine))
            p.drawLine(x, ya, x, yb)
            p.setPen(Qt.NoPen)
            p.setBrush(col)
            path = QPainterPath()
            if down:
                path.moveTo(x - 6, 1)
                path.lineTo(x + 6, 1)
                path.lineTo(x, 9)
            else:
                path.moveTo(x - 6, RULER_H - 2)
                path.lineTo(x + 6, RULER_H - 2)
                path.lineTo(x, RULER_H - 10)
            p.drawPath(path)

    def _tick_step(self) -> int:
        for s in (1, 2, 5, 10, 15, 30, 60, 120, 300):
            if s * self.px_per_sec >= 64:
                return s
        return 600

    def _paint_ruler(self, p: QPainter):
        p.fillRect(QRect(0, 0, self.width(), RULER_H), _c("#0B1019"))
        p.setPen(_c("#223043"))
        p.drawLine(0, RULER_H - 1, self.width(), RULER_H - 1)

        step = self._tick_step()
        f = self._view_lo() // (step * self.fps) * (step * self.fps)
        f_hi = self._view_hi()
        p.setFont(QFont("Microsoft YaHei UI", 8))
        while f <= f_hi + step * self.fps:
            x = int(self.frame_to_x(f))
            if HEAD_W <= x <= self.width():
                p.setPen(_c("#3C4E66"))
                p.drawLine(x, RULER_H - 8, x, RULER_H - 1)
                p.setPen(_c("#FFFFFF"))
                s = f // self.fps
                m, ss = divmod(s, 60)
                p.drawText(x + 4, RULER_H - 9, f"{m:02d}:{ss:02d}")
            f += step * self.fps

    def _paint_heads(self, p: QPainter, rows: list[Track]):
        p.setFont(QFont("Microsoft YaHei UI", 8))
        for i, tr in enumerate(rows):
            y = self.row_top(i)
            row_h = self.row_height(i)
            bg, fg = _tc(tr.kind)
            # 标签：v0.9 改成胶囊（圆角 = 半高），字加粗一号，和设计图的轨道标签一致
            r = QRect(10, y + (row_h - 20) // 2, 32, 20)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(bg))
            p.drawRoundedRect(r, 10, 10)
            p.setFont(QFont("Microsoft YaHei UI", 9, QFont.DemiBold))
            p.setPen(QColor(fg))
            p.drawText(r, Qt.AlignCenter, tr.tag)
            # 名称（右侧留出 24px 给三个小开关：眼睛 / 喇叭 / 锁）
            p.setPen(_c("#FFFFFF" if not tr.hidden else "#54657C"))
            p.setFont(QFont("Microsoft YaHei UI", 9))
            name_w = HEAD_W - 50 - 26
            p.drawText(QRect(50, y + (row_h - 20) // 2, name_w, 20),
                       Qt.AlignVCenter | Qt.AlignLeft,
                       QFontMetrics(p.font()).elidedText(tr.name, Qt.ElideRight, name_w))

            # 三个自绘开关竖排在右缘：眼睛（隐藏）/ 喇叭（静音）/ 锁。
            # 轨道头没有真实控件，命中区在 mousePressEvent 里按坐标算。
            p.setFont(QFont("Microsoft YaHei UI", 8))
            # 眼睛
            er = self._eye_rect(i)
            on = not tr.hidden
            col = _c("#8FB0D4") if on else _c("#54657C")
            p.setPen(QPen(col, 1.1))
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(QRect(er.x() + 2, er.y() + 3, 10, 6))
            if on:
                p.setBrush(col)
                p.drawEllipse(QRect(er.x() + 6, er.y() + 5, 3, 3))
            else:
                p.setPen(QPen(_c("#F0A64A"), 1.2))
                p.drawLine(er.x() + 2, er.y() + 10, er.x() + 12, er.y() + 2)
            # 喇叭（只有音频类轨才有）
            if tr.kind in ("voice", "bgm"):
                ar = self._ear_rect(i)
                col = _c("#8FB0D4") if not tr.muted else _c("#54657C")
                p.setPen(QPen(col, 1.1))
                p.setBrush(Qt.NoBrush)
                p.drawPolygon(QPolygon([
                    QPoint(ar.x() + 2, ar.y() + 4), QPoint(ar.x() + 6, ar.y() + 4),
                    QPoint(ar.x() + 10, ar.y() + 1), QPoint(ar.x() + 10, ar.y() + 11),
                    QPoint(ar.x() + 6, ar.y() + 8), QPoint(ar.x() + 2, ar.y() + 8)]))
                if not tr.muted:
                    p.drawArc(QRect(ar.x() + 6, ar.y() + 3, 8, 8), -45 * 16, 90 * 16)
                else:
                    p.setPen(QPen(_c("#F0A64A"), 1.2))
                    p.drawLine(ar.x() + 1, ar.y() + 11, ar.x() + 13, ar.y() + 1)
            # 锁
            lr = self._lock_rect(i)
            col = _c("#F0A64A") if tr.locked else _c("#54657C")
            p.setPen(QPen(col, 1.1))
            p.setBrush(Qt.NoBrush)
            p.drawArc(QRect(lr.x() + 3, lr.y() + 1, 8, 8), 0, 180 * 16)
            p.setPen(Qt.NoPen)
            p.setBrush(col)
            p.drawRoundedRect(QRect(lr.x() + 1, lr.y() + 5, 12, 7), 2, 2)
            p.setPen(_c("#223043"))
            p.drawLine(0, y + row_h - 1, HEAD_W, y + row_h - 1)
            # 高度拖拽提示：左下角三点抓握（压扁时也保留在最底部）
            p.setPen(QPen(_c("#5F7896"), 1))
            for k in range(3):
                p.drawPoint(6 + k * 4, y + row_h - 3)

    def _icon_tops(self, row: int) -> tuple[int, int, int, int]:
        """轨道头三个开关的纵向位置：标准高度沿用旧排版，压扁时均匀三段。"""
        y = self.row_top(row)
        h = self.row_height(row)
        if h >= ROW_H:
            return y + 4, y + 20, y + 36, 14
        step = max(8, (h - 4) // 3)
        return y + 3, y + 3 + step, y + 3 + step * 2, max(8, step - 1)

    def _eye_rect(self, row: int) -> QRect:
        """轨道头「眼睛」命中矩形（第 row 行）"""
        y, _, _, ih = self._icon_tops(row)
        return QRect(HEAD_W - 21, y, 16, ih)

    def _ear_rect(self, row: int) -> QRect:
        """轨道头「喇叭」命中矩形（第 row 行）"""
        _, y, _, ih = self._icon_tops(row)
        return QRect(HEAD_W - 21, y, 16, ih)

    def _lock_rect(self, row: int) -> QRect:
        """轨道头小锁的命中矩形（第 row 行）"""
        _, _, y, ih = self._icon_tops(row)
        return QRect(HEAD_W - 21, y, 16, ih)

    def _index(self):
        """按轨缓存 start 数组（用于 bisect 定位可见区间）与最长时长（回看量）。"""
        if self._dirty:
            self._idx = {}
            self._maxdur = {}
            self._row_map = {}
            for i, tr in enumerate(self.rows()):
                self._idx[tr.tag] = [c.start for c in tr.clips]
                self._maxdur[tr.tag] = max((c.dur for c in tr.clips), default=0)
                for c in tr.clips:
                    self._row_map[c.id] = i
            self._ov = {}
            self._elide.clear()
            self._dirty = False
        return self._idx, self._maxdur

    def _overview(self, pps: float):
        """概览档（pps<24）把同轨相邻片段并成区间，绘制量从 1500 降到几十。"""
        self._index()
        if self._ov and abs(self._ov_pps - pps) < 0.5:
            return self._ov
        gap = 2.0 / pps * self.fps          # 2px 以内的缝直接并掉
        cache: dict[str, list[tuple[int, int]]] = {}
        for tr in self.rows():
            iv: list[tuple[int, int]] = []
            for c in tr.clips:
                if iv and c.start <= iv[-1][1] + gap:
                    if c.end > iv[-1][1]:
                        iv[-1] = (iv[-1][0], c.end)
                else:
                    iv.append((c.start, c.end))
            cache[tr.tag] = iv
        self._ov = cache
        self._ov_pps = pps
        return cache

    def _selected_clips(self) -> list[Clip]:
        out: list[Clip] = []
        for tr in self.rows():
            for c in tr.clips:
                if c.id in self.selection:
                    out.append(c)
        return out

    def _row_of_clip(self, c: Clip) -> int | None:
        self._index()                     # v0.7.106：走 id→行映射，不再逐轨线性扫
        return self._row_map.get(c.id)

    def _font(self, size: int, bold: bool = False) -> QFont:
        """v0.7.106：字体对象按 (字号,粗体) 缓存，别每段 new 一个。"""
        key = (int(size), bool(bold))
        f = self._fonts.get(key)
        if f is None:
            f = QFont("Microsoft YaHei UI", int(size))
            if bold:
                f.setBold(True)
            self._fonts[key] = f
        return f

    def _elided(self, size: int, text: str, width: int) -> str:
        """省略文本按 (字号,原文,宽度) 缓存；宽度或文字变了下一次再算。"""
        key = (int(size), text, int(width))
        v = self._elide.get(key)
        if v is None:
            v = QFontMetrics(self._font(size)).elidedText(text, Qt.ElideRight, int(width))
            if len(self._elide) > 4096:
                self._elide.clear()
            self._elide[key] = v
        return v

    def _fill_of(self, kind: str) -> QColor:
        # v0.9：缓存键带上主题，运行中切深浅色时不会留着上一套的轨道色
        from . import palette as pal
        key = (kind, pal.THEME)
        c = self._fill_cache.get(key)
        if c is None:
            c = QColor(_tc(kind)[0])
            self._fill_cache[key] = c
        return c

    def _fg_of(self, kind: str) -> QColor:
        from . import palette as pal
        key = (kind, pal.THEME)
        c = self._fg_cache.get(key)
        if c is None:
            c = QColor(_tc(kind)[1])
            self._fg_cache[key] = c
        return c

    def _row_of(self, clip: Clip) -> int:
        for i, tr in enumerate(self.rows()):
            if clip in tr.clips:
                return i
        return -1

    # ---- v0.7.65 片段上直拖：音量线 / 淡入淡出拖柄的几何与命中 ----
    def _gain_y(self, r: QRect, db: float) -> float:
        """gain(dB) → 片段内的像素 y：GAIN_MAX 在顶部 10%，GAIN_MIN 在底边上方 4px。

        注意：0dB 必须避开片段垂直中线（默认行高 46 → 内容高 39 时中线在 50%），
        否则点片段正中会命中音量线，把「拖片段」全吃掉。
        """
        g = max(GAIN_MIN_DB, min(GAIN_MAX_DB, float(db)))
        top = r.top() + r.height() * GAIN_TOP_PCT
        bot = r.bottom() - 4.0
        t = (GAIN_MAX_DB - g) / (GAIN_MAX_DB - GAIN_MIN_DB)
        return top + (bot - top) * t

    def _y_to_gain(self, r: QRect, y: int) -> float:
        top = r.top() + r.height() * GAIN_TOP_PCT
        bot = r.bottom() - 4.0
        if bot <= top:
            return 0.0
        t = (float(y) - top) / (bot - top)
        t = max(0.0, min(1.0, t))
        return GAIN_MAX_DB - t * (GAIN_MAX_DB - GAIN_MIN_DB)

    def _fade_handle_x(self, c: Clip, r: QRect, side: str) -> float:
        f = (int(c.start) + int(c.fade_in)) if side == "l" else (int(c.start + c.dur) - int(c.fade_out))
        x = self.frame_to_x(f)
        return max(r.left() + 2, min(r.right() - 2, float(x)))

    def _fade_hit(self, c: Clip, r: QRect, pos) -> str:
        """淡入淡出拖柄命中：片段顶部 10px 内、距左右两个圆点 <= FADE_HANDLE_W。"""
        if c.track not in ("voice", "bgm") or r.width() < 24:
            return ""
        if not (r.top() - 3 <= pos.y() <= r.top() + 12):
            return ""
        if abs(pos.x() - self._fade_handle_x(c, r, "l")) <= FADE_HANDLE_W:
            return "l"
        if abs(pos.x() - self._fade_handle_x(c, r, "r")) <= FADE_HANDLE_W:
            return "r"
        return ""

    def _gain_hit(self, c: Clip, r: QRect, pos) -> bool:
        """音量线命中：只对音频轨（voice / bgm），且必须点到线附近 GAIN_HIT 像素内。"""
        if r.width() < 18 or c.track not in ("voice", "bgm"):
            return False
        return abs(pos.y() - self._gain_y(r, c.gain)) <= GAIN_HIT

    def _paint_gain_line(self, p: QPainter, c: Clip, r: QRect):
        y = self._gain_y(r, c.gain)
        x0, x1 = r.left() + 3, r.right() - 3
        p.setPen(QPen(QColor(255, 255, 255, 135), 1))
        p.drawLine(int(x0), int(y), int(x1), int(y))
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(255, 255, 255, 210))
        p.drawEllipse(QRectF(x0 - 2.5, y - 2.5, 5, 5))
        if abs(float(c.gain)) > 0.05 and r.width() > 52:
            f = QFont("Microsoft YaHei UI", 7)
            p.setFont(f)
            p.setPen(QColor(255, 255, 255, 190))
            p.drawText(QRect(r.left() + 6, int(y) - 13, 46, 12),
                       Qt.AlignLeft | Qt.AlignVCenter, f"{c.gain:+.1f} dB")

    def _paint_fade_handles(self, p: QPainter, c: Clip, r: QRect):
        """淡入淡出：顶部一条连线 + 一个可拖圆点，横拖改时长（剪映手感）。"""
        y = r.top() + 5
        for side in ("l", "r"):
            fx = self._fade_handle_x(c, r, side)
            x_from = r.left() + 2 if side == "l" else fx
            x_to = fx if side == "l" else r.right() - 2
            p.setPen(QPen(QColor(255, 255, 255, 150), 1))
            p.drawLine(int(x_from), y, int(x_to), y)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(255, 255, 255, 215))
            p.drawEllipse(QPointF(fx, y), 3.2, 3.2)

    def _paint_clip(self, p: QPainter, c: Clip, row: int, r: QRect):
        """片段外层：先按圆角裁一刀，再交给 _paint_clip_body 画内容。

        v0.8.35：原来只有底色那块是圆角，铺上去的胶片缩略图、音量线、静音斜纹
        全是方的，一有素材就把四个角重新涂成直角，圆角等于白设。
        统一裁一刀后，里面画什么都不可能漏出圆角外。
        """
        if r.width() < 2 or r.height() < 2:
            return
        p.save()
        path = QPainterPath()
        path.addRoundedRect(QRectF(r), _CLIP_R, _CLIP_R)
        p.setClipPath(path, Qt.IntersectClip)
        try:
            self._paint_clip_body(p, c, row, r)
        finally:
            p.restore()

    def _paint_clip_body(self, p: QPainter, c: Clip, row: int, r: QRect):
        bg, fg = _tc(c.track)
        selected = c.id in self.selection

        p.setPen(Qt.NoPen)
        p.setBrush(self._fill_of(c.track))
        p.drawRoundedRect(r, _CLIP_R, _CLIP_R)
        # v0.8.35：1px 内描边。片段底色和轨道底色挨得近时边界是糊的，
        # 描一圈 30/255 的白（浅色主题自动映射成深灰）就分得清了。
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(_c4(255, 255, 255, 30), 1))
        p.drawRoundedRect(r.adjusted(0, 0, -1, -1), _CLIP_R, _CLIP_R)
        p.setPen(Qt.NoPen)

        # 视频 / 画中画轨铺胶片缩略图：不缩放也能一眼看出这段拍的是什么
        # 极窄片段也给 1 格（原来 >12px 才画，缩短到 1 秒内会整段变纯色）
        if c.track in ("video", "overlay") and r.width() > 4:
            self._paint_film(p, c, r)

        if r.width() > 16:
            p.setBrush(self._hl)
            # 顶部高光要内缩进圆角里，不然会把两个上角"切平"
            p.drawRoundedRect(QRect(r.x() + 6, r.y() + 1, max(0, r.width() - 12), 2), 1, 1)

        if selected:
            p.setPen(QPen(_c("#6FDAFF"), 2))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(r.adjusted(1, 1, -1, -1), _CLIP_R - 1, _CLIP_R - 1)
            # v0.8.35：删掉左右两条 3px 实心竖条。它们是旧版"拖拽把手"的遗留，
            # 画在矩形边上会把圆角的两端盖成直角，选中框看着像贴了创可贴。

        if r.width() > 34:
            p.setPen(self._fg_of(c.track))
            f = self._font(8)
            p.setFont(f)
            fm = QFontMetrics(f)
            text = c.name
            # v0.7.80：片段级静音要看得见（人声分离后原片段会自动静音）
            if getattr(c, "muted", False):
                text = "〔静音〕" + text
            off = 22 if getattr(c, "id", None) in getattr(self, "_incoming", ()) else 0
            avail = r.width() - (16 if selected else 12) - off
            ty, th = r.y(), r.height()
            if c.track in ("voice", "bgm"):
                # v0.8.37：原来 ty=r.y()、th=15，字的顶端正好压在片段上沿的圆角裁切上，
                # 名字被削掉一截，还和 0 dB 音量线糊在一起。下移 3px 留出呼吸位。
                ty, th = r.y() + 3, 15
            # 有胶片时名字压在画面上，垫一层半透明底 + 白字保证可读
            # v0.8.37：底色和字色原来写死黑白，浅色主题下变成一块纯黑药丸。
            # 改走主题映射：深色仍是半透明黑 + 白字，浅色是半透明白 + 深字。
            # 音频轨也用同一块药丸——否则字直接压在波形和音量线上，等于没底。
            if c.track in ("video", "overlay", "voice", "bgm") and (
                c.track in ("voice", "bgm") or (self.thumb_provider is not None and c.src)
            ):
                tw = min(fm.horizontalAdvance(text) + 12, max(24, r.width() - 10))
                p.setPen(Qt.NoPen)
                p.setBrush(_c4(0, 0, 0, 230))
                # v0.8.37：药丸原来固定画在 r.y()+3、高 17，而文字是按整行 46px 垂直居中，
                # 两者中线差 11 px —— 药丸顶在片段上沿、字飘在下面，等于没垫底。
                # 改成跟着文字那一段一起居中。
                p.drawRoundedRect(
                    QRect(r.x() + 4 + off, max(r.y() + 1, ty + (th - 17) // 2), tw, 17), 3, 3)
                p.setPen(_c("#FFFFFF"))
            p.drawText(QRect(r.x() + 6 + off, ty, avail, th),
                       Qt.AlignVCenter | Qt.AlignLeft,
                       self._elided(8, text, avail))

        # 复合 / 多机位角标（右下角小胶囊，不抢名字）
        badge = ""
        if c.is_compound:
            badge = "复合"
        elif c.is_multicam:
            badge = f"多机位 {c.mc_active() + 1}/{len(c.mc_angles())}"
        if badge and r.width() > 58:
            bf = QFont("Microsoft YaHei UI", 7)
            p.setFont(bf)
            bw = QFontMetrics(bf).horizontalAdvance(badge) + 10
            bx = r.right() - bw - 5
            by = r.bottom() - 15
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(0, 0, 0, 165))
            p.drawRoundedRect(QRect(bx, by, bw, 13), 6, 6)
            p.setPen(QColor("#9ED8FF"))
            p.drawText(QRect(bx, by, bw, 13), Qt.AlignCenter, badge)

        # 波形：音频轨画满下半部；视频 / 画中画片段把自带原声的包络叠在缩略图上（剪映同款）
        if self.wave_provider is not None and (
                c.track in ("voice", "bgm") or c.track in ("video", "overlay")):
            try:
                self._paint_wave(p, c, r, overlay=c.track in ("video", "overlay"))
            except Exception:
                pass

        # v0.7.65 速度曲线：片段上半部一条折线（0.25x 底 / 1x 中线 / 4x 顶），剪映同款
        if getattr(c, "uses_curve", False) and r.width() > 24:
            self._paint_speed_line(p, c, r)

        # v0.7.65 音量线：音频轨上一条可上下拖的白线
        # （只画 voice / bgm；视频片段画了会跟「拖片段」抢命中区，音量走检查器）
        if c.track in ("voice", "bgm") and r.width() > 18:
            self._paint_gain_line(p, c, r)

        # v0.7.65 淡入淡出拖柄：音频轨顶部两个小圆点，横拖改时长
        if c.track in ("voice", "bgm") and r.width() > 24:
            self._paint_fade_handles(p, c, r)

        # v0.7.65 编组：组内片段画一圈同色虚线边（点任意一段整组选中）
        gid = str(getattr(c, "group_id", "") or "")
        if gid and not selected:
            p.setPen(QPen(QColor(140, 220, 170, 175), 1, Qt.DashLine))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(r.adjusted(1, 1, -1, -1), _CLIP_R, _CLIP_R)

        # 关键帧：片段底部一排琥珀菱形，按各属性的相对帧画（同帧多个只画一个）
        if c.kf and r.width() > 20:
            frames = sorted({int(f) for pts in c.kf.values() for f, _v in (pts or [])})
            p.setPen(QPen(_c("#F0A64A"), 1))
            p.setBrush(_c("#F0A64A"))
            cy = r.bottom() - 6
            for f in frames:
                if f < 0 or f > c.dur:
                    continue
                x = self.frame_to_x(c.start + f)
                if x < r.left() - 4 or x > r.right() + 4:
                    continue
                path = QPainterPath()
                path.moveTo(x, cy - 4)
                path.lineTo(x + 3.5, cy)
                path.lineTo(x, cy + 4)
                path.lineTo(x - 3.5, cy)
                path.closeSubpath()
                p.drawPath(path)

        # v0.7.65 停用：最上层压灰 + 斜纹，一眼看出这段不参与合成
        if getattr(c, "disabled", False):
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(12, 14, 18, 150))
            p.drawRoundedRect(r, _CLIP_R, _CLIP_R)
            p.save()
            p.setClipRect(r)
            p.setPen(QPen(QColor(255, 255, 255, 30), 1))
            step, x = 9, r.left() - r.height()
            while x < r.right():
                p.drawLine(int(x), r.bottom(), int(x + r.height()), r.top())
                x += step
            p.restore()
            if r.width() > 40:
                f = QFont("Microsoft YaHei UI", 7)
                p.setFont(f)
                p.setPen(QColor(255, 255, 255, 200))
                p.drawText(QRect(r.left() + 6, r.bottom() - 16, r.width() - 12, 14),
                           Qt.AlignLeft | Qt.AlignVCenter, "已停用")

        # 转场标记必须在所有片段画完之后单独一遍，
        # 否则后一段会把前一段右端的重叠区整块盖掉，标记永远看不见
    def _paint_film(self, p: QPainter, c: Clip, r: QRect):
        """在片段里铺等宽缩略图，时间点对齐到源内整秒（缩放变化只换格子大小）"""
        prov = self.thumb_provider
        src = getattr(c, "src", "")
        if not src:
            return
        inner_h = max(8, r.height() - 2)

        # v0.7.42 贴纸 / 静图：不走 ffmpeg 抽帧，直接在片段中间画一张等比小图
        if Path(src).suffix.lower() in _STILL_EXTS:
            pm = QPixmap(src)
            if pm.isNull():
                return
            iw = max(6, int(inner_h * pm.width() / max(1, pm.height())))
            iw = min(iw, max(6, r.width() - 2))
            x = r.center().x() - iw // 2
            p.save()
            path = QPainterPath()
            path.addRoundedRect(QRectF(r.adjusted(1, 1, -1, -1)), _CLIP_R - 1, _CLIP_R - 1)
            p.setClipPath(path)
            p.setRenderHint(QPainter.SmoothPixmapTransform, True)
            p.drawPixmap(QRect(x, r.y() + 1, iw, inner_h), pm)
            p.restore()
            p.setRenderHint(QPainter.SmoothPixmapTransform, False)
            return

        if prov is None:
            return
        cell = max(34, int(inner_h * 1.78))
        x = int(max(r.left() + 1, HEAD_W))
        right = int(r.right()) - 1
        if right <= x:
            return
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        clip = QPainterPath()
        clip.addRoundedRect(QRectF(r.adjusted(1, 1, -1, -1)), _CLIP_R - 1, _CLIP_R - 1)
        p.save()
        p.setClipPath(clip)
        while x < right:
            off = self.x_to_frame(x) - c.start
            if off < 0:
                x += cell
                continue
            sec = int((c.src_in + max(0, off)) / max(1, self.fps))
            w = min(cell, right - x)
            pm = prov(src, sec, inner_h)
            if pm is not None and not pm.isNull():
                p.drawPixmap(QRect(x, r.y() + 1, w, inner_h), pm)
            x += cell
        p.restore()
        p.setRenderHint(QPainter.SmoothPixmapTransform, False)

    def _paint_speed_line(self, p: QPainter, c: Clip, r: QRect):
        """速度曲线折线 + 1x 虚线基准，横向 24 段采样与引擎分段口径一致"""
        import math
        top = float(r.top() + 2)
        h = max(8.0, min(r.height() * 0.5, r.height() - 20.0))
        lo, hi = 0.25, 4.0

        def y_of(v: float) -> float:
            v = max(lo, min(hi, float(v)))
            t = math.log(v / lo) / math.log(hi / lo)
            return top + (1.0 - t) * h

        x0, x1 = float(r.left()) + 1, float(r.right()) - 1
        if x1 <= x0:
            return
        # 1x 基准
        p.setPen(QPen(QColor(255, 255, 255, 60), 1, Qt.DashLine))
        p.drawLine(QPoint(int(x0), int(y_of(1.0))), QPoint(int(x1), int(y_of(1.0))))
        # 曲线
        n = 24
        path = QPainterPath()
        for i in range(n + 1):
            u = i / n
            x = x0 + (x1 - x0) * u
            y = y_of(c.speed_at(u))
            if i == 0:
                path.moveTo(x, y)
            else:
                path.lineTo(x, y)
        col = QColor("#6ED3B8")
        p.setPen(QPen(col, 1.8))
        p.setBrush(Qt.NoBrush)
        p.drawPath(path)

    def _paint_wave(self, p: QPainter, c: Clip, r: QRect, overlay: bool = False):
        data = self.wave_provider(c)
        if not data:
            return
        peaks = data.get("peaks") or []
        if not peaks or max(peaks) <= 0.001:
            return          # 无音轨的视频：make_wave 返回全 0，别在缩略图上画一条假线
        total = max(1, int(data.get("total") or c.dur))
        n = len(peaks)
        # 归一化到本片段峰值：有些素材整体电平很低（纯测试音只有 0.12），
        # 不归一化画出来就是一条细线，看不出节奏
        mx = max(peaks) or 1.0
        top = r.y() + r.height() * 0.44
        h = max(4.0, r.height() * 0.44)
        mid = top + h / 2.0
        x0 = max(r.left() + 2, HEAD_W - 2)
        x1 = min(r.right() - 2, int(self.canvas_w))
        if x1 <= x0:
            return
        if overlay:
            # 视频片段：波形压在半透明黑底上，缩略图再花也看得清
            p.fillRect(QRect(int(x0), int(top - 1), int(x1 - x0), int(h + 2)),
                       QColor(0, 0, 0, 90))
            p.setPen(QPen(QColor(255, 255, 255, 205), 1))
        else:
            p.setPen(QPen(_c("#CFE8FF" if c.track == "voice" else "#9FB6D0"), 1))
        # 逐像素取"该像素覆盖的时间段内最大峰值"：缩到 100% 时一像素跨好几个桶，
        # 只取单点会漏掉峰、画成一条细虚线，所以按区间做 max 聚合
        x = int(x0)
        while x < x1:
            f0 = self.x_to_frame(x) - c.start
            f1 = self.x_to_frame(x + 1) - c.start
            if f0 > c.dur:
                break
            a = max(0, min(int(c.dur), f0))
            b = max(a + 1, min(int(c.dur), f1))
            k0 = int(max(0.0, min(0.9999, (c.src_in + a) / total)) * n)
            k1 = int(max(0.0, min(0.9999, (c.src_in + b) / total)) * n)
            seg = peaks[k0:max(k1 + 1, k0 + 1)]
            arm = (max(seg) if seg else 0.0) / mx * h / 2.0
            if arm <= 0.4:
                p.drawPoint(x, int(mid))
            else:
                p.drawLine(x, int(mid - arm), x, int(mid + arm))
            x += 1

    def _paint_xfades(self, p, dr: QRect | None = None, full: bool = True):
        """转场：在接缝处画浅青胶囊 + X（剪映同款观感），居中于后一段的入点

        v0.7.106：只扫可见区间的片段（原来每帧把 720 段的 xfade 全查一遍），
        并跳过脏矩形外的标记。
        """
        lo, hi = self._view_lo() - 100, self._view_hi() + 100
        idx, maxdur = self._index()
        for i, tr in enumerate(self.rows()):
            if dr is not None and not full and not dr.intersects(self.row_rect(i)):
                continue
            starts = idx.get(tr.tag, [])
            i0 = bisect_left(starts, lo - maxdur.get(tr.tag, 0))
            for c in tr.clips[i0:]:
                if c.start > hi:
                    break
                if not (c.xfade and c.xfade_dur > 0):
                    continue
                x = int(self.frame_to_x(c.end - c.xfade_dur))
                rr = self.row_rect(i)
                box = QRect(x - 11, rr.top() + 5, 22, max(10, rr.height() - 10))
                if dr is not None and not full and not dr.intersects(box):
                    continue
                # 转场靠底色区分：青=溶解、深灰=黑场、白=白闪、紫=形状揭幕、蓝绿=擦除
                edge, fill = {
                    "dip_black": ("#CDD6E4", _c4(20, 22, 26, 210)),
                    "flash_white": ("#FFFFFF", _c4(255, 255, 255, 200)),
                    "circle_open": ("#B79BFF", _c4(150, 120, 255, 90)),
                    "center_open": ("#B79BFF", _c4(150, 120, 255, 90)),
                    "diag_tl": ("#7FE9D2", _c4(60, 220, 190, 80)),
                    "diag_tr": ("#7FE9D2", _c4(60, 220, 190, 80)),
                    # v0.7.108：故障抖转动场（橙红）/ 缩放推拉（蓝紫）
                    "glitch": ("#FF8A6B", _c4(255, 120, 90, 96)),
                    "zoom_soft": ("#8FB4FF", _c4(110, 150, 255, 88)),
                    "zoom_punch": ("#8FB4FF", _c4(110, 150, 255, 88)),
                }.get(c.xfade, ("#6FDAFF", _c4(111, 218, 255, 72)))
                p.setPen(QPen(QColor(edge), 1))
                p.setBrush(fill)
                p.drawRoundedRect(box, 3, 3)
                if c.xfade != "flash_white":
                    p.setPen(QPen(_c("#E9F3FF"), 1))
                    p.drawLine(box.left() + 5, box.bottom() - 5, box.right() - 4, box.top() + 4)
                    p.drawLine(box.left() + 5, box.top() + 4, box.right() - 4, box.bottom() - 5)

    # ---------------- 鼠标 ----------------
    def _toggle_lock(self, row: int):
        rows = self.rows()
        if not (0 <= row < len(rows)):
            return
        tr = rows[row]
        tr.locked = not tr.locked
        self.trackLocked.emit(tr.tag, bool(tr.locked))
        self.statusChanged.emit(
            f"{tr.tag} {tr.name} · {'已锁定（拖动/裁切/删除/插入都不再生效）' if tr.locked else '已解锁'}")
        self.update()

    def _toggle_track_flag(self, row: int, attr: str):
        """轨道头眼睛 / 喇叭：走撤销栈（隐藏只影响成片，不影响时间轴可编辑）"""
        rows = self.rows()
        if not (0 <= row < len(rows)):
            return
        tr = rows[row]
        before = bool(getattr(tr, attr, False))
        self.undo_stack.push(SetTrackFlag(track=tr, attr=attr, before=before, after=not before))
        self._dirty = True
        if attr == "hidden":
            self.statusChanged.emit(
                f"{tr.tag} {tr.name} · {'已隐藏（画面/字幕不进成片）' if not before else '已显示'}")
        else:
            self.statusChanged.emit(
                f"{tr.tag} {tr.name} · {'已静音（不进混音）' if not before else '已开启声音'}")
        self.update()

    def _timeline_menu(self, global_pos):
        """v0.7.70 时间轴空白 / 标尺右键菜单：选择、编辑、吸附开关、缩放。"""
        m = self._timeline_menu_obj()
        m.exec(global_pos)

    def _timeline_menu_obj(self):
        """菜单构造（不 exec，冒烟里直接取 actions 校验文案）"""
        m = QMenu(self)
        act_all = m.addAction("全选")
        act_all.setEnabled(bool(self.project.all_clips()))
        act_all.triggered.connect(lambda _=False: self.select_all())
        act_copy = m.addAction("复制")
        act_copy.setEnabled(bool(self.selection))
        act_copy.triggered.connect(lambda _=False: self.copy_selected())
        act_paste = m.addAction(f"粘贴到播放头 · {fmt_tc(self.playhead)}")
        act_paste.setEnabled(bool(self._clipboard))
        act_paste.triggered.connect(lambda _=False: self.paste_here())
        act_del = m.addAction("删除选中片段")
        act_del.setEnabled(bool(self.selection))
        act_del.triggered.connect(lambda _=False: self.delete_selected())
        m.addSeparator()
        act_split = m.addAction(f"在播放头分割 · {fmt_tc(self.playhead)}")
        act_split.triggered.connect(lambda _=False: self.split_at_playhead())
        m.addSeparator()
        a_snap = m.addAction("自动吸附")
        a_snap.setCheckable(True)
        a_snap.setChecked(bool(self.snap_enabled))
        a_snap.triggered.connect(lambda on: self._set_snap_flags(snap=bool(on)))
        a_cross = m.addAction("跨轨吸附（其他轨道的剪辑点）")
        a_cross.setCheckable(True)
        a_cross.setChecked(bool(self.cross_snap))
        a_cross.triggered.connect(lambda on: self._set_snap_flags(cross=bool(on)))
        a_same = m.addAction("　↳ 只吸同类轨道（视频 / 音频分开）")
        a_same.setCheckable(True)
        a_same.setChecked(bool(self.same_kind_snap))
        a_same.setEnabled(bool(self.cross_snap))
        a_same.triggered.connect(lambda on: self._set_snap_flags(same_kind=bool(on)))
        a_snd = m.addAction("吸附提示音")
        a_snd.setCheckable(True)
        a_snd.setChecked(bool(self.snap_sound))
        a_snd.triggered.connect(lambda on: self._set_snap_flags(sound=bool(on)))
        dist = m.addMenu("吸附距离")
        for px, label in ((4, "精细 4px"), (8, "标准 8px"), (16, "宽松 16px")):
            a_d = dist.addAction(label)
            a_d.setCheckable(True)
            a_d.setChecked(int(self.snap_px) == px)
            a_d.triggered.connect(lambda _=False, p=px: self._set_snap_px(p))
        m.addSeparator()
        act_zin = m.addAction("放大时间轴")
        act_zin.triggered.connect(lambda _=False: self.zoom_step(1))
        act_zout = m.addAction("缩小时间轴")
        act_zout.triggered.connect(lambda _=False: self.zoom_step(-1))
        act_zfit = m.addAction("适应窗口")
        act_zfit.triggered.connect(lambda _=False: self.zoom_fit())
        return m

    def _set_snap_flags(self, snap=None, cross=None, sound=None, same_kind=None):
        """三个吸附开关 + v0.7.72 同类轨限制统一入口：改状态 + 状态栏回话"""
        if snap is not None:
            self.snap_enabled = bool(snap)
            self.snapEnabledChanged.emit(self.snap_enabled)
        if cross is not None:
            self.cross_snap = bool(cross)
        if sound is not None:
            self.snap_sound = bool(sound)
        if same_kind is not None:
            self.same_kind_snap = bool(same_kind)
            self.snapSameKindChanged.emit(self.same_kind_snap)
        bits = [f"吸附 {'开' if self.snap_enabled else '关'}"]
        if not self.cross_snap:
            bits.append("仅本轨")
        elif self.same_kind_snap:
            bits.append("跨轨·同类")
        else:
            bits.append("跨轨·全部")
        bits.append("提示音" if self.snap_sound else "静音")
        self.statusChanged.emit(" · ".join(bits))

    def _set_snap_px(self, px: int):
        """v0.7.71 吸附距离（像素）：4 精细 / 8 标准 / 16 宽松"""
        self.snap_px = max(1, min(48, int(px)))
        self.snapPxChanged.emit(self.snap_px)
        self.statusChanged.emit(f"吸附距离 {self.snap_px}px")

    def zoom_fit(self):
        """适应窗口：把整条时间线塞进可视宽度（最短 8px/s，最长 400px/s）

        v0.8.30：布局还没算出来（canvas_w 为 0 / 只剩边距）时直接不动 ——
        以前这时候算出来的是负的 fit，被 max(8, ...) 兜成 8px/s，等于把用户
        刚调好的缩放打回最小。
        """
        if self.canvas_w <= 24:
            return
        total = max(1.0, self.project.duration / max(1, self.fps))
        fit = (self.canvas_w - 24) / total
        self.set_zoom(int(max(8, min(400, fit))))

    def _track_menu(self, row: int):
        """轨道头右键菜单（不 exec，冒烟里直接取 actions 校验文案）"""
        rows = self.rows()
        if not (0 <= row < len(rows)):
            return None
        tr = rows[row]
        m = QMenu(self)
        act_hide = m.addAction("显示轨道" if tr.hidden else "隐藏轨道（画面不进成片）")
        act_hide.triggered.connect(lambda _=False: self._toggle_track_flag(row, "hidden"))
        if tr.kind in ("voice", "bgm"):
            act_mute = m.addAction("开启声音" if tr.muted else "静音轨道（不进混音）")
            act_mute.triggered.connect(lambda _=False: self._toggle_track_flag(row, "muted"))
        act_lock = m.addAction("解锁轨道" if tr.locked else "锁定轨道")
        act_lock.triggered.connect(lambda _=False: self._toggle_lock(row))
        m.addSeparator()
        hm = m.addMenu("轨道高度")
        for label, h in (("紧凑 36", 36), ("标准 46", ROW_H), ("加高 72", 72), ("超高 110", 110)):
            act_h = hm.addAction(label)
            act_h.setCheckable(True)
            act_h.setChecked(self.row_height(row) == h)
            act_h.triggered.connect(lambda _=False, hh=h, rr=row: self.set_track_height(rr, hh))
        m.addSeparator()
        n = len(tr.clips)
        tail = f"（{n} 个片段）" if n else "（空轨）"
        act_del = m.addAction(f"删除轨道 · {tr.tag} {tr.name}{tail}")
        # 最后一条轨道不给删：工程没有轨道就彻底空了，加回来还要走 ＋轨道，不如留着
        act_del.setEnabled(len(rows) > 1)
        act_del.triggered.connect(lambda _=False: self.trackRemoveRequested.emit(tr))
        return m

    def split_clip_at(self, clip, frame: int) -> bool:
        """在 frame 处把 clip 切成两段（刀片工具与右键菜单共用）。返回是否真的切了"""
        tr = self.project.track_of(clip)
        if tr is None or not (clip.start < frame < clip.end):
            return False
        self.undo_stack.push(SplitClip(track=tr, original=clip, at_frame=frame,
                                       project=self.project))
        self.statusChanged.emit(f"切割 {clip.name} @ {fmt_tc(frame)}")
        self._dirty = True
        self.update()
        return True

    def _clip_menu(self, clip, frame: int):
        """片段右键菜单（剪映里最常用的那几项）"""
        m = QMenu(self)
        act_split = m.addAction("分割（此处）")
        act_split.setEnabled(bool(clip.start < frame < clip.end))
        act_split.triggered.connect(lambda _=False: self.split_clip_at(clip, frame))
        m.addSeparator()
        act_copy = m.addAction("复制（Ctrl+C）")
        act_copy.triggered.connect(lambda _=False: self.copy_selected())
        act_cut = m.addAction("剪切（Ctrl+X）")
        act_cut.triggered.connect(lambda _=False: self.cut_selected())
        act_paste = m.addAction(f"粘贴到此（{fmt_tc(frame)}）")
        act_paste.triggered.connect(lambda _=False: self._paste_at(frame))
        m.addSeparator()
        act_marks = m.addAction("以播放头设入点 / 出点")
        act_marks.triggered.connect(self._marks_from_selection)
        # ---- v0.7.40：复制 / 粘贴属性（剪映同一位置）----
        act_cattr = m.addAction("复制属性（Ctrl+Alt+C）")
        act_cattr.triggered.connect(lambda _=False: self.copy_attrs(clip))
        n_attrs = len(self.selection)
        act_pattr = m.addAction(f"粘贴属性到选中 {n_attrs} 段（Ctrl+Alt+V）"
                                if n_attrs > 1 else "粘贴属性（Ctrl+Alt+V）")
        act_pattr.setEnabled(bool(self._attr_clip))
        act_pattr.triggered.connect(lambda _=False: self.paste_attrs())
        # ---- v0.7.0：定格 / 倒放 / 镜像 / 音频分离 ----
        if clip.track in ("video", "overlay"):
            m.addSeparator()
            act_freeze = m.addAction("取消定格" if clip.freeze else "定格（冻结当前帧）")
            act_freeze.triggered.connect(
                lambda _=False: self._toggle_flag(clip, "freeze", "定格"))
            act_rev = m.addAction("取消倒放" if clip.reverse else "倒放")
            act_rev.triggered.connect(
                lambda _=False: self._toggle_flag(clip, "reverse", "倒放"))
            act_fh = m.addAction("取消水平镜像" if clip.flip_h else "水平镜像")
            act_fh.triggered.connect(
                lambda _=False: self._toggle_flag(clip, "flip_h", "水平镜像"))
            act_fv = m.addAction("取消垂直镜像" if clip.flip_v else "垂直镜像")
            act_fv.triggered.connect(
                lambda _=False: self._toggle_flag(clip, "flip_v", "垂直镜像"))
            probe = (self.audio_lookup(clip.src)
                     if (self.audio_lookup is not None and clip.src) else None)
            act_au = m.addAction("音频分离（源文件没有音轨）" if probe is False
                                 else "音频分离（原声落到音频轨）")
            act_au.setEnabled(bool(clip.src) and probe is not False)
            act_au.triggered.connect(lambda _=False: self.detach_audio(clip))
        # ---- v0.7.80：人声分离（人声 / 伴奏），视频段和音频段都能用 ----
        if clip.track in ("video", "overlay", "voice", "bgm") and clip.src:
            probe_v = (self.audio_lookup(clip.src)
                       if self.audio_lookup is not None else None)
            act_voc = m.addAction("人声分离…（人声 / 伴奏）")
            act_voc.setEnabled(probe_v is not False)
            act_voc.triggered.connect(lambda _=False: self.vocalsRequested.emit(clip))
        n_sel = len(self.selection)
        # ---- v0.7.65：替换素材 / 重命名 / 复制到播放头 ----
        m.addSeparator()
        if clip.track in ("video", "overlay", "voice", "bgm") and not clip.is_compound:
            act_rep = m.addAction("替换素材…（保留变换 / 调色 / 关键帧）")
            act_rep.triggered.connect(lambda _=False: self.replaceRequested.emit(clip))
        act_dup = m.addAction(f"复制到播放头（Ctrl+D · {fmt_tc(self.playhead)}）")
        act_dup.triggered.connect(lambda _=False: self.dup_to_playhead())
        act_ren = m.addAction("重命名片段…")
        act_ren.triggered.connect(lambda _=False: self.renameRequested.emit(clip))
        # ---- v0.7.65：停用 / 编组 / 解链 / 层级 ----
        act_dis = m.addAction("启用片段" if getattr(clip, "disabled", False) else "停用片段")
        act_dis.triggered.connect(lambda _=False: self.toggle_disabled(clip))
        m.addSeparator()
        act_grp = m.addAction(f"编组（选中 {n_sel} 段）" if n_sel > 1 else "编组（先多选片段）")
        act_grp.setEnabled(n_sel > 1)
        act_grp.triggered.connect(lambda _=False: self.group_selection())
        act_ugrp = m.addAction("解除编组")
        act_ugrp.setEnabled(any(str(getattr(c, "group_id", "") or "") for c in self._sel_clips()))
        act_ugrp.triggered.connect(lambda _=False: self.ungroup_selection())
        act_unlink = m.addAction("解除音画链接")
        act_unlink.setEnabled(bool(str(getattr(clip, "link_id", "") or "")))
        act_unlink.triggered.connect(lambda _=False: self.unlink_selection())
        sub = m.addMenu("片段层级")
        act_l_up = sub.addAction("上移一层")
        act_l_up.triggered.connect(lambda _=False: self.set_layer(clip, delta=1))
        act_l_dn = sub.addAction("下移一层")
        act_l_dn.triggered.connect(lambda _=False: self.set_layer(clip, delta=-1))
        act_l_top = sub.addAction("置顶")
        act_l_top.triggered.connect(lambda _=False: self.set_layer(clip, mode="top"))
        act_l_bot = sub.addAction("置底")
        act_l_bot.triggered.connect(lambda _=False: self.set_layer(clip, mode="bottom"))
        sub.addSeparator()
        sub.addAction(f"当前层级 {int(getattr(clip, 'layer', 0) or 0)}").setEnabled(False)
        # ---- v0.7.66：字幕合并 / 拆分（只在字幕轨出现）----
        if clip.track == "caption":
            m.addSeparator()
            act_mg = (m.addAction(f"合并字幕（选中 {n_sel} 段）") if n_sel > 1
                      else m.addAction("合并字幕（先多选同一轨的两段以上）"))
            act_mg.setEnabled(n_sel > 1)
            act_mg.triggered.connect(lambda _=False: self.merge_captions())
            act_sp = m.addAction(f"按播放头拆分字幕（{fmt_tc(self.playhead)}）")
            act_sp.triggered.connect(lambda _=False: self.split_caption_at_playhead())

        if n_sel > 1:
            m.addSeparator()
            act_cmp = m.addAction(f"新建复合片段（选中 {n_sel} 段）")
            act_cmp.triggered.connect(lambda _=False: self.compoundRequested.emit())
            act_mc = m.addAction(f"新建多机位片段（选中 {n_sel} 段）")
            act_mc.triggered.connect(lambda _=False: self.multicamRequested.emit())
        if clip.is_compound:
            m.addSeparator()
            act_ung = m.addAction("解组复合片段")
            act_ung.triggered.connect(lambda _=False: self.ungroupRequested.emit(clip))
        # ---- v0.7.67：多机位宫格预览 ----
        if clip.is_multicam:
            m.addSeparator()
            act_grid = m.addAction(f"多机位宫格预览（{len(clip.mc_angles())} 个机位）")
            act_grid.triggered.connect(
                lambda _=False, c=clip: self.multicamGridRequested.emit(c))
        m.addSeparator()
        act_del = m.addAction("删除（后面自动前移）")
        act_del.triggered.connect(lambda _=False: self.delete_selected())
        return m

    # ---------------- v0.7.16 复合 / 多机位 ----------------
    def make_compound_spec(self, name: str = ""):
        return build_spec(self.project, self.selection, name=name)

    def _next_clip_id(self) -> int:
        return max([0] + [c.id for c in self.project.all_clips()]) + 1

    def commit_compound(self, spec, baked: str) -> Clip | None:
        if spec is None:
            return None
        parent = make_parent(spec, baked, self._next_clip_id())
        self.undo_stack.push(GroupSelection(parent=parent,
                                            parent_track=spec.parent_track,
                                            inner=list(spec.inner)))
        self.selection = {parent.id}
        self.selectionChanged.emit(1)
        self._dirty = True
        self.statusChanged.emit(
            f"复合片段已生成 · {len(spec.inner)} 段 / {spec.dur / self.fps:.1f}s · 右键可解组")
        self.update()
        return parent

    def make_multicam_spec(self, name: str = ""):
        return build_multicam(self.project, self.selection, name=name)

    def commit_multicam(self, spec) -> Clip | None:
        if not spec:
            return None
        angles = list(spec["multicam"].get("angles") or [])
        first = angles[0] if angles else {"src": "", "src_in": 0}
        parent = Clip(id=self._next_clip_id(), name=spec["name"],
                      start=int(spec["start"]), dur=int(spec["dur"]),
                      src=str(first.get("src") or ""),
                      src_in=int(first.get("src_in", 0) or 0),
                      track=spec["parent_track"].kind)
        parent.multicam = {"active": 0, "angles": angles}
        self.undo_stack.push(GroupSelection(parent=parent,
                                            parent_track=spec["parent_track"],
                                            inner=list(spec["inner"])))
        self.selection = {parent.id}
        self.selectionChanged.emit(1)
        self._dirty = True
        self.statusChanged.emit(
            f"多机位片段已建立 · {len(angles)} 机位 / {parent.dur / self.fps:.1f}s · 右栏切机位")
        self.update()
        return parent

    def ungroup(self, parent: Clip) -> bool:
        raw = getattr(parent, "compound", None)
        if not parent.is_compound or not raw:
            self.statusChanged.emit("这段不是复合片段")
            return False
        tr = self.project.track_of(parent)
        tags = list(raw.get("clip_tags") or [])
        clips = list(raw.get("clips") or [])
        inner = []
        used = {c.id for c in self.project.all_clips() if c is not parent}
        nxt = max([0] + list(used)) + 1
        for i, src in enumerate(clips):
            c = copy.deepcopy(src)
            c.start = int(parent.start) + int(getattr(src, "start", 0))
            tag = tags[i] if i < len(tags) else ""
            target = self.project.find_track(tag)
            if target is None:
                target = next((x for x in self.project.tracks if x.kind == c.track), tr)
            c.track = target.kind
            if c.id in used or c.id <= 0:
                while nxt in used:
                    nxt += 1
                c.id = nxt
            used.add(c.id)
            inner.append((target, c))
        self.undo_stack.push(UngroupClip(parent=parent, parent_track=tr, inner=inner))
        self.selection = {c.id for _t, c in inner}
        self.selectionChanged.emit(len(self.selection))
        self._dirty = True
        self.statusChanged.emit(f"已解组 · 还原 {len(inner)} 段 · 原复合父片段已移除")
        self.update()
        return True

    def switch_multicam(self, clip: Clip, idx: int, push: bool = True) -> bool:
        if not clip.is_multicam:
            return False
        before = clip.mc_active()
        n = len(clip.mc_angles())
        idx = max(0, min(n - 1, int(idx)))
        if idx == before:
            return False
        cmd = SetMulticamAngle(clip=clip, before=before, after=idx)
        if push:
            self.undo_stack.push(cmd)
        else:
            cmd.do()
        self._dirty = True
        self.statusChanged.emit(f"机位 → {clip.mc_name()}（{idx + 1}/{n}）")
        self.update()
        return True

    # ---- v0.7.23 多机位音频波形同步 ----
    def sync_multicam_audio(self, clip: Clip) -> bool:
        """后台分析各机位音轨包络，按互相关偏移改 src_in 并裁公共时长。"""
        if not clip.is_multicam:
            self.statusChanged.emit("这段不是多机位片段")
            return False
        w = self._mc_sync_worker
        if w is not None and w.isRunning():
            self.statusChanged.emit("音频同步正在分析，请稍候")
            return False
        from ..engine.sync import MulticamSyncWorker
        worker = MulticamSyncWorker(clip.mc_angles(), clip.dur, self.fps,
                                    getattr(clip, "speed", 1.0), parent=self)
        self._mc_sync_worker = worker
        worker.done.connect(lambda plan, c=clip: self._mc_sync_done(c, plan))
        worker.fail.connect(lambda msg: self.statusChanged.emit(f"音频同步失败：{msg}"))
        self.statusChanged.emit(f"正在分析 {len(clip.mc_angles())} 个机位的音频波形…")
        worker.start()
        return True

    def _mc_sync_done(self, clip: Clip, plan: dict):
        # 分析期间可能换工程 / 删片段
        if clip not in self.project.all_clips() or not clip.is_multicam:
            self.statusChanged.emit("音频同步结果已丢弃（片段已不在工程里）")
            return
        before_angles = [dict(a) for a in clip.mc_angles()]
        active = clip.mc_active()
        after_angles = [{"name": str(a.get("name") or ""),
                         "src": str(a.get("src") or ""),
                         "src_in": int(a.get("src_in", 0) or 0)}
                        for a in plan["angles"]]
        active = max(0, min(len(after_angles) - 1, active))
        a = after_angles[active]
        cmd = SetMulticamSync(clip=clip,
                              before_angles=before_angles, after_angles=after_angles,
                              before_dur=int(clip.dur), after_dur=int(plan["dur"]),
                              before_src=str(clip.src), after_src=str(a["src"]),
                              before_src_in=int(clip.src_in),
                              after_src_in=int(a["src_in"]))
        self.undo_stack.push(cmd)
        self._dirty = True
        offs = [f"{x:+.2f}s" if abs(x) >= 0.005 else "0s" for x in plan["offsets"]]
        trimmed = int(clip.dur) - int(plan["dur"])
        tail = f" · 裁短 {trimmed / self.fps:.2f}s" if trimmed > 0 else ""
        self.statusChanged.emit("音频同步完成 · 机位偏移 " + " / ".join(offs) + tail)
        self.update()

    def stop_tasks(self, wait_ms: int = 3000):
        """关窗前停掉分析线程，避免 QThread 带着运行中的线程被销毁。"""
        w = self._mc_sync_worker
        if w is not None and w.isRunning():
            if not w.wait(int(wait_ms)):
                w.terminate()
                w.wait(600)
        self._mc_sync_worker = None

    def _toggle_flag(self, clip: Clip, attr: str, label: str):
        before = bool(getattr(clip, attr, False))
        self.undo_stack.push(SetFlag(clip=clip, attr=attr, before=before, after=not before))
        self._dirty = True
        self.statusChanged.emit(f"{clip.name} · {label}{'已取消' if before else '已开启'}")
        self.update()

    # ---------------- v0.7.30 时间轴顶部编辑动作 ----------------
    def _one_video_clip(self):
        """顶部反转 / 镜像 / 旋转只作用于当前唯一选中的画面片段。"""
        sel = list(self.selection)
        if len(sel) != 1:
            self.statusChanged.emit("先在时间轴选中一段画面片段")
            return None
        c = self.project.find_clip(sel[0])
        if c is None or c.track not in ("video", "overlay"):
            self.statusChanged.emit("这条不是画面片段 · 该操作只对视频 / 画中画生效")
            return None
        return c

    def toggle_selected_flag(self, attr: str, label: str) -> bool:
        c = self._one_video_clip()
        if c is None:
            return False
        self._toggle_flag(c, attr, label)
        return True

    def rotate_selected(self, step: float = 90.0) -> bool:
        c = self._one_video_clip()
        if c is None:
            return False
        before = float(c.rot or 0.0)
        after = before + float(step)
        while after > 180:
            after -= 360
        while after < -180:
            after += 360
        self.undo_stack.push(SetParam(clip=c, attr="rot", before=before, after=after))
        self._dirty = True
        self.statusChanged.emit(f"{c.name} · 旋转 {after:.0f}°")
        self.update()
        return True

    def freeze_at_playhead(self, seconds: float = 3.0) -> bool:
        """剪映式「定格」：在播放头把选中画面切成左 / 静帧 / 右三段，静帧默认 3 秒。

        静帧复用原片段全部外观参数（调色 / 特效 / 变换 / 蒙版），只把 freeze 打开、
        src_in 定位到播放头那一帧；同轨后续片段整体后移，一条命令可撤销。
        """
        c = self._one_video_clip()
        if c is None:
            return False
        tr = self.project.track_of(c)
        if tr is None or tr.locked:
            self.statusChanged.emit("轨道已锁定 · 先解锁再定格")
            return False
        p = int(self.playhead)
        if not (c.start < p < c.end):
            self.statusChanged.emit("把播放头放到选中片段内部再定格（不能在片段起止点）")
            return False
        fps = max(1, int(self.fps))
        dur = max(1, int(round(float(seconds) * fps)))
        local = p - c.start
        if local >= c.dur or c.dur - local <= 0:
            self.statusChanged.emit("播放头太靠近片段末尾 · 没有可保留的后半段")
            return False
        next_id = max([x.id for x in self.project.all_clips()] + [0]) + 1
        before = list(tr.clips)
        # 左段保留原 id，免得选中的 id 在替换后失效；右段从播放头继续走源
        left = replace(c, dur=local, fade_out=0, xfade="", xfade_dur=0)
        right = replace(c, id=next_id, start=p + dur, dur=c.dur - local,
                        src_in=c.src_in + local, fade_in=0)
        still = replace(c, id=next_id + 1, start=p, dur=dur,
                        src_in=c.src_in + local, freeze=True,
                        fade_in=0, fade_out=0, xfade="", xfade_dur=0)
        after = []
        for x in tr.clips:
            if x is c:
                after.extend([left, still, right])
            elif x.start >= p:
                after.append(replace(x, start=x.start + dur))
            else:
                after.append(x)
        pairs = [(tr, before, after)]
        # 从这段分离出来的原声（同 link_id）跟着右移，免得画面和声音错位；
        # 文字轨 / 独立 BGM 不动（剪映里只有磁性主轨会被定帧推动）
        lid = str(getattr(c, "link_id", "") or "")
        if lid:
            nid = next_id + 2
            for other in self.rows():
                if other is tr or other.locked:
                    continue
                new, touched = [], False
                for x in other.clips:
                    if str(getattr(x, "link_id", "") or "") != lid:
                        new.append(x)
                        continue
                    if x.start >= p:
                        new.append(replace(x, start=x.start + dur))
                        touched = True
                    elif x.start < p < x.start + x.dur:
                        # 原声跨过播放头：在播放头切片，后半段跟着右移，音画仍对齐
                        cut = p - x.start
                        new.append(replace(x, dur=cut, fade_out=0, xfade="", xfade_dur=0))
                        new.append(replace(x, id=nid, start=p + dur, dur=x.dur - cut,
                                           src_in=x.src_in + cut, fade_in=0))
                        nid += 1
                        touched = True
                    else:
                        new.append(x)
                if touched:
                    pairs.append((other, list(other.clips), new))
        cmd = ApplyEdits(pairs=pairs)
        cmd.label = f"定格 {float(seconds):g} 秒"
        self.undo_stack.push(cmd)
        self._dirty = True
        self.selection = {still.id}
        self.selectionChanged.emit(1)
        self.statusChanged.emit(f"{c.name} · 已定格 {float(seconds):g} 秒（{dur} 帧）")
        self.update()
        return True

    def detach_audio(self, clip: Clip) -> Clip | None:
        """音频分离：视频片段的原声摘成一条独立音频片段，落在第一条音频轨上"""
        if not clip.src:
            self.statusChanged.emit("这段没有源文件，无法分离音频")
            return None
        if self.audio_lookup is not None and self.audio_lookup(clip.src) is False:
            self.statusChanged.emit(f"{clip.name} 的源文件没有音轨 · 无需分离")
            return None
        target = None
        for tr in self.rows():
            if tr.kind in ("voice", "bgm"):
                target = tr
                break
        if target is None:
            self.statusChanged.emit("没有音频轨，先 ＋ 一条人声轨再分离")
            return None
        if target.locked:
            self.statusChanged.emit(f"{target.tag} 已锁定 · 解锁后再分离")
            return None
        new_id = max((c.id for c in self.project.all_clips()), default=0) + 1
        nc = Clip(id=new_id, name=f"原声 · {clip.name}", start=clip.start, dur=clip.dur,
                  src_in=clip.src_in, src=clip.src, track=target.kind,
                  gain=clip.gain, fade_in=clip.fade_in, fade_out=clip.fade_out,
                  muted=clip.muted)
        lid = str(getattr(clip, "link_id", "") or f"L{new_id}")
        clip.link_id = lid
        nc.link_id = lid
        self.undo_stack.push(DetachAudio(track=target, clip=nc))
        self._dirty = True
        self.statusChanged.emit(f"已分离原声 → {target.tag} · {nc.name}")
        self.update()
        return nc

    # ------------------------------------------------------------ v0.7.80 人声分离
    def apply_stems(self, clip: Clip, mode: str, res: dict) -> list:
        """人声分离结果落轨（一条撤销能撤干净）

        mode: vocal 只留人声 / inst 只留伴奏 / both 两条轨
        落法：新片段按原片段起点、同长度贴到音频轨；原片段静音（不删，方便回退）。
        音频轨不够就现造一条（放进同一个 BatchCommand，撤销一起消失）。
        """
        from ..model.commands import AddAudioClip, AddTrack
        from ..model.project import make_track
        from ..engine import vocals as V

        pairs = V.mode_paths(res, mode)
        if not pairs:
            return []
        rows = self.rows()
        audio = [t for t in rows if t.kind in ("voice", "bgm") and not t.locked]
        if not audio:
            self.statusChanged.emit("没有可用的音频轨，先 ＋ 一条人声轨再分离")
            return []

        cmds = []
        made: list = []
        nid = max((c.id for c in self.project.all_clips()), default=0)
        for i, (label, wav) in enumerate(pairs):
            if i < len(audio):
                tr = audio[i]
            else:
                tr, idx = make_track(self.project, "bgm")
                cmds.append(AddTrack(self.project, tr, idx))
                audio.append(tr)
            nid += 1
            nc = Clip(id=nid, name=f"{clip.name} · {label}", start=int(clip.start),
                      dur=int(clip.dur), src_in=0.0, src=str(wav), track=tr.kind,
                      gain=clip.gain)
            cmds.append(AddAudioClip(track=tr, clip=nc))
            made.append(nc)

        if not getattr(clip, "muted", False):
            cmds.insert(0, SetFlag(clip, "muted", False, True))
        self.undo_stack.push(BatchCommand(label="人声分离", cmds=cmds))
        self._dirty = True
        tags = "、".join(f"{c.name.split(' · ')[-1]}→{c.track}" for c in made)
        self.statusChanged.emit(f"人声分离完成：{tags}（原片段已静音，Ctrl+Z 可撤）")
        self.update()
        return made

    def _linked_snaps(self, clip: Clip) -> list:
        """同一 link_id 的其他片段（原声/分离音频），返回 (track, clip, start) 快照。"""
        lid = str(getattr(clip, "link_id", "") or "")
        if not lid or not getattr(self, "link_enabled", True):
            return []
        out = []
        for tr in self.rows():
            for o in tr.clips:
                if o is not clip and str(getattr(o, "link_id", "") or "") == lid:
                    out.append((tr, o, int(o.start)))
        return out

    def _paste_at(self, frame: int):
        self._set_playhead(frame)
        self.paste_here()

    def _marks_from_selection(self):
        """选中一段 → 入点=起点、出点=终点（剪映习惯：I/O 打在这段上）"""
        sel = self._selected_clips()
        if not sel:
            self.statusChanged.emit("先选中要标入出点的片段")
            return
        a = min(c.start for c in sel)
        b = max(c.end for c in sel)
        self.set_marks(a, b)
        self.statusChanged.emit(f"入出点 = {fmt_tc(a)} – {fmt_tc(b)}")

    def contextMenuEvent(self, e):
        pos = e.pos()
        if pos.x() < HEAD_W and pos.y() >= RULER_H:
            row = self.row_at(pos.y())
            m = self._track_menu(row)
            if m:
                m.exec(e.globalPos())
            return
        hit = self.clip_at(pos)
        if not hit:
            # v0.7.70：空白 / 标尺右键 → 时间轴菜单（剪映同位置也是这些项）
            self._timeline_menu(e.globalPos())
            return
        tr, row, c = hit
        if tr.locked:
            self.statusChanged.emit(f"{tr.tag} 轨道已锁定 · 点轨道头小锁解锁")
            return
        if c.id not in self.selection:
            self.selection = self._group_expand({c.id})
            self.selectionChanged.emit(len(self.selection))
            self.update()
        m = self._clip_menu(c, self.x_to_frame(pos.x()))
        m.exec(e.globalPos())

    def mouseDoubleClickEvent(self, e):
        """双击片段：选中 + 播放头落到双击那一帧 + 进单片预览（剪映同习惯）"""
        pos = e.position().toPoint()
        hit = self.clip_at(pos)
        if not hit:
            return
        tr, row, c = hit
        if tr.locked:
            return
        self.selection = {c.id}
        self.selectionChanged.emit(1)
        frame = self.x_to_frame(pos.x())
        self._set_playhead(frame)
        self.clipActivated.emit(c, frame)
        self.update()

    # ---------------- 素材卡拖放 ----------------
    def _cover_info(self, tr, start: int, dur: int, skip=None) -> tuple[list[str], int]:
        """v0.7.73 落位会压住谁：返回 ([被压片段名...], 总重叠帧数)。

        覆盖语义与 `_overwrite_rows()` 一致——压住中段就劈成两段，所以这里按
        「重叠帧数」而不是「被压片段数」报，用户看到的时长才和实际删掉的一致。
        """
        skip = skip or set()
        end = start + max(1, int(dur))
        names, frames = [], 0
        for o in tr.clips:
            if o.id in skip:
                continue
            lo, hi = max(o.start, start), min(o.end, end)
            if hi > lo:
                names.append(o.name)
                frames += hi - lo
        return names, frames

    def _cover_label(self, tr, start: int, dur: int, skip=None) -> str:
        """覆盖预告的中文短语：「覆盖 镜头 2 · 00:00:01:10」/「覆盖 2 段 · …」"""
        names, frames = self._cover_info(tr, start, dur, skip)
        if not names:
            return ""
        who = names[0] if len(names) == 1 else f"{len(names)} 段"
        return f"覆盖 {who} · {fmt_tc(frames)}"

    @staticmethod
    def _media_from_mime(md) -> MediaItem | None:
        raw = md.data(MEDIA_MIME)
        if raw.isEmpty():
            return None
        try:
            d = json.loads(bytes(raw).decode("utf-8"))
            return MediaItem(
                id=int(d.get("id") or 0), name=str(d.get("name") or "素材"),
                kind=str(d.get("kind") or "video"), dur=max(6, int(d.get("dur") or 25)),
                thumb=Path(d["thumb"]) if d.get("thumb") else None,
                tag=str(d.get("tag") or ""), src=str(d.get("src") or ""),
                has_audio=bool(d.get("has_audio")))
        except (ValueError, TypeError, KeyError, UnicodeDecodeError):
            return None

    def _drop_target(self, pos, md) -> dict | None:
        """素材卡落点：吸附到剪辑点；目标轨不匹配时自动吸到最近的可放轨。"""
        item = self._media_from_mime(md)
        return self._drop_target_for_item(item, pos) if item is not None else None

    def _drop_target_for_item(self, item: MediaItem, pos) -> dict | None:
        rows = self.rows()
        if item is None or not rows:
            return None
        frame = self.playhead if pos.x() < HEAD_W else self.x_to_frame(pos.x())
        at, snapped = self._snap_insert(max(0, frame))
        row = self.row_at(pos.y()) if pos.y() >= RULER_H else 0
        row = max(0, min(len(rows) - 1, row))
        compat = ("voice", "bgm") if item.kind == "audio" else ("video", "overlay")
        good = [i for i, tr in enumerate(rows) if tr.kind in compat and not tr.locked]
        if not good:
            return {"item": item, "frame": at, "row": row, "track": None,
                    "valid": False, "snapped": snapped,
                    "snap_kind": self._insert_kind, "snap_label": self._insert_label,
                    "cover_label": "",
                    "why": "没有可用的音频轨" if item.kind == "audio" else "没有可用的视频轨"}
        track = rows[row]
        if row not in good:
            row = min(good, key=lambda i: abs(i - row))
            track = rows[row]
        dur = max(6, int(getattr(item, "dur", 0) or 6))
        return {"item": item, "frame": at, "row": row, "track": track,
                "valid": True, "snapped": snapped, "why": "",
                "snap_kind": self._insert_kind, "snap_label": self._insert_label,
                "cover_label": self._cover_label(track, at, dur)}

    # 卡片手动拖拽（不依赖 QDrag）：主窗把全局点换算到时间轴坐标后调这两个
    def preview_media_at(self, item: MediaItem, pos):
        target = self._drop_target_for_item(item, pos)
        self._drop_preview = target
        self.update()
        return target

    def clear_drop_preview(self):
        if self._drop_preview is not None:
            self._drop_preview = None
            self.update()

    def preview_external_at(self, pos, name: str = "", dur: int = 0, kind: str = "video"):
        """外部文件（资源管理器）拖进时间轴：还没导入，只能画个轨道 + 插入线虚影。
        音轨用 tag 猜（A1/A2 收音频，其余收视频），落点与真落轨走同一套换算。"""
        rows = self.rows()
        if not rows:
            return None
        dur = max(12, int(dur or 0) or self.fps * 2)   # 没探时长时按 2 秒画，能看清名字
        frame = self.playhead if pos.x() < HEAD_W else self.x_to_frame(pos.x())
        at, snapped = self._snap_insert(max(0, frame))
        row = self.row_at(pos.y()) if pos.y() >= RULER_H else 0
        row = max(0, min(len(rows) - 1, row))
        compat = ("voice", "bgm") if kind == "audio" else ("video", "overlay")
        good = [i for i, tr in enumerate(rows) if tr.kind in compat and not tr.locked]
        if not good:
            self._drop_preview = {"item": None, "name": name or "拖入", "dur": dur,
                                  "frame": at, "row": row, "track": None,
                                  "valid": False, "snapped": snapped,
                                  "why": "没有可用的轨道"}
            self.update()
            return self._drop_preview
        if row not in good:
            row = min(good, key=lambda i: abs(i - row))
        self._drop_preview = {"item": None, "name": name or "拖入", "dur": dur,
                              "frame": at, "row": row, "track": rows[row],
                              "valid": True, "snapped": snapped, "why": "",
                              "external": True}
        self.update()
        return self._drop_preview

    def drop_media_at(self, item: MediaItem, pos) -> bool:
        target = self._drop_target_for_item(item, pos)
        self._drop_preview = None
        self.update()
        if not target or not target.get("valid"):
            self.statusChanged.emit((target or {}).get("why") or "素材拖放目标无效")
            return False
        at, tr = int(target["frame"]), target["track"]
        self.insert_media(item, at=at, track_tag=tr.tag)
        note = f" · 已吸附到 {at} 帧" if target.get("snapped") else ""
        self.statusChanged.emit(f"拖入 {item.name} → {tr.tag} @ {fmt_tc(at)}{note}")
        return True

    def dragEnterEvent(self, e):                       # noqa: N802
        if self._media_from_mime(e.mimeData()) is not None:
            e.acceptProposedAction()
        else:
            e.ignore()

    def dragMoveEvent(self, e):                        # noqa: N802
        target = self._drop_target(e.position().toPoint(), e.mimeData())
        self._drop_preview = target
        if target and target.get("valid"):
            e.acceptProposedAction()
        else:
            e.ignore()
        self.update()

    def dragLeaveEvent(self, e):                       # noqa: N802
        self._drop_preview = None
        self.update()

    def dropEvent(self, e):                            # noqa: N802
        target = self._drop_target(e.position().toPoint(), e.mimeData())
        self._drop_preview = None
        self.update()
        if not target or not target.get("valid"):
            e.ignore()
            self.statusChanged.emit((target or {}).get("why") or "素材拖放目标无效")
            return
        e.acceptProposedAction()
        item, at, tr = target["item"], int(target["frame"]), target["track"]
        snapped = bool(target.get("snapped"))
        self.insert_media(item, at=at, track_tag=tr.tag)
        note = f" · 已吸附到 {at} 帧" if snapped else ""
        self.statusChanged.emit(f"拖入 {item.name} → {tr.tag} @ {fmt_tc(at)}{note}")

    def _begin_click_seek(self, pos):
        """v0.7.85 点轨道 / 点片段：按下即把播放头放到鼠标处（不用等松手）。

        配对：松手（或真的拉出框选）时 emit `scrubFinished`，让主窗解除 `_seeking`
        并恢复原播放状态。`_press_playhead` 里存着按下前的位置，框选成立时还原。
        """
        if getattr(self, "_scrub_click", False):
            return
        self._scrub_click = True
        self.scrubStarted.emit()
        self._set_playhead(self.x_to_frame(pos.x()), clamp=False)
        # v0.7.85：定位出来的播放头不做本次拖动的吸附源；定位引起的自动横滚
        # 也不算进拖动位移，否则拖同样的像素会因为滚动补偿多/少一两帧。
        self._seek_click_head = int(self.playhead)
        if hasattr(self, "_press_scroll"):
            self._press_scroll = self.scroll_x

    def mousePressEvent(self, e):
        pos = e.position().toPoint()
        if e.button() == Qt.RightButton:
            # 标尺上的标记点右键：交给主窗弹「跳转 / 重命名 / 删除」
            if pos.y() < RULER_H:
                m = self._marker_hit(pos.x())
                if m is not None:
                    self.markerMenuRequested.emit(int(m.get("frame", 0)),
                                                  e.globalPosition().toPoint())
            return
        if e.button() != Qt.LeftButton:
            return
        self.setFocus()
        self._press_scroll = self.scroll_x     # 自动横滚补偿的基准
        self._last_pos = pos
        self._press_snap = self._snapshot_press()   # v0.7.70 Esc 取消用
        self._press_playhead = int(self.playhead)

        if pos.y() < RULER_H:
            m = self._marker_hit(pos.x())
            if m is not None:
                self._mode = "marker"
                self._marker_drag = {"before": copy.deepcopy(self.project.markers),
                                     "frame": int(m.get("frame", 0)), "moved": False}
                self._set_playhead(int(m.get("frame", 0)))
                self.statusChanged.emit(
                    f"{m.get('name', '标记点')} · {fmt_tc(int(m.get('frame', 0)))}")
                return
            self._mode = "scrub"
            self.scrubStarted.emit()
            self._set_playhead(self.x_to_frame(pos.x()), clamp=False)
            return

        # 轨道头：点小锁切换锁定，点眼睛隐藏，点喇叭静音；点空白只把轨道高亮
        if pos.x() < HEAD_W and pos.y() >= RULER_H:
            row = self.row_at(pos.y())
            rows = self.rows()
            if 0 <= row < len(rows):
                tr = rows[row]
                if self._lock_rect(row).adjusted(-2, -2, 2, 2).contains(pos):
                    self._toggle_lock(row)
                elif self._eye_rect(row).adjusted(-2, -2, 2, 2).contains(pos):
                    self._toggle_track_flag(row, "hidden")
                elif (tr.kind in ("voice", "bgm")
                      and self._ear_rect(row).adjusted(-2, -2, 2, 2).contains(pos)):
                    self._toggle_track_flag(row, "muted")
                elif self.resize_row_at(pos) == row:
                    self._mode = "track_h"
                    self._height_row = row
                    self._height_orig = self.row_height(row)
                    self._height_press_y = pos.y()
                    self.setCursor(Qt.SizeVerCursor)
            return

        hit = self.clip_at(pos)
        if not hit:
            # 空白处按下：先起一条待定框选；没拖动就按老行为（清空 + 播放头跳过来），
            # 拖出 4px 才变成框选（剪映手感）
            # v0.7.63：矩形按「内容坐标」（x + scroll_x）记，滚着拉框时起点不会跟着漂
            self._mband = {"x0": pos.x() + self.scroll_x, "y0": pos.y(),
                           "x1": pos.x() + self.scroll_x, "y1": pos.y(),
                           "on": False, "add": bool(e.modifiers() & Qt.ControlModifier),
                           "base": set(self.selection)}
            self._mode = "marquee"
            # v0.7.85：按下就定位（剪映：点轨道即到点），真拉出框再还原播放头
            self._begin_click_seek(pos)
            return

        tr, row, c = hit
        if tr.locked:
            self.selection = {c.id}
            self.selectionChanged.emit(1)
            self._mode = None
            self.statusChanged.emit(f"{tr.tag} 轨道已锁定 · 点轨道头小锁解锁")
            self.update()
            return
        if self.tool == TOOL_BLADE:
            self.split_clip_at(c, self.x_to_frame(pos.x()))
            return

        clicked_selected = c.id in self.selection
        toggle = bool(self.multi_select or (e.modifiers() & Qt.ControlModifier))
        alt = bool(e.modifiers() & Qt.AltModifier)
        shift = bool(e.modifiers() & Qt.ShiftModifier)
        # v0.7.69 Shift 连选（剪映）：从上一个点击的片段连到当前片段；
        # 同轨按片段顺序取区间，跨轨按两段时间并集的相交片段。Ctrl+Shift 追加。
        if shift and self._sel_anchor_id is not None and self._sel_anchor_id != c.id:
            ids = self._range_select(tr, c)
            self.selection = (self.selection | ids) if toggle else ids
            self._pending_deselect = None
            self.selectionChanged.emit(len(self.selection))
            self._mode = None                       # 连选不进入拖动
            self.update()
            return
        self._pending_deselect = None
        if not shift:
            self._sel_anchor_id = c.id
        if toggle:
            if clicked_selected:
                # 多选模式点已选：先保留选中，松手没拖动才真正取消。
                # 原来只有多选超过 1 段才 pending，单选时按下即取消，
                # 导致默认多选模式下拖边缘会变成移动、拖已选片段也被清空。
                self._pending_deselect = c.id
            else:
                self.selection |= self._group_expand({c.id})
        elif not clicked_selected:
            self.selection = self._group_expand({c.id})
        self.selectionChanged.emit(len(self.selection))

        r = self.clip_rect(c, row)
        # v0.7.65 先认片段上的两个直拖手柄（优先级高于边缘裁切）
        fh = self._fade_hit(c, r, pos)
        if fh:
            self._mode = "fade_" + fh
            self._fade_drag = {"clip": c, "side": fh, "moved": False,
                               "before_in": int(c.fade_in), "before_out": int(c.fade_out)}
            self._active = c
            self._press_x = pos.x()
            self._press_scroll = self.scroll_x
            self.setCursor(Qt.SizeHorCursor)
            self.update()
            return
        if self._gain_hit(c, r, pos):
            self._mode = "gain"
            self._gain_drag = {"clip": c, "before": float(c.gain), "moved": False}
            self._active = c
            self._press_x = pos.x()
            self._press_scroll = self.scroll_x
            self.setCursor(Qt.SizeVerCursor)
            self.update()
            return
        if pos.x() - r.left() <= EDGE_PX and r.width() > 12:
            self._mode = "trim_l"
        elif r.right() - pos.x() <= EDGE_PX and r.width() > 12:
            self._mode = "trim_r"
        else:
            self._mode = "move"
        self._over_row = None
        self._active = c
        self._orig = (c.start, c.dur, c.src_in)
        self._press_x = pos.x()
        self._drag_delta = 0
        # v0.7.85：点片段本体（不是把手 / 边缘）也把播放头挪到点击处。
        # 剪映里点轨道就是定位；以前只有标尺能点，标尺又窄，按不准。
        if self._mode == "move" and not alt:
            self._begin_click_seek(pos)

        # 多选整组：点住任意已选片段（Ctrl 加选后也成立），整组一起拖
        self._group = []
        self._group_before = []
        self._group_row_delta = 0
        if alt and self._mode == "move":
            self._start_alt_copy(c)
        elif self._mode == "move" and c.id in self.selection and len(self.selection) > 1:
            self._start_group(press_row=row)
        self.update()

    def _start_alt_copy(self, c: Clip):
        """Alt 按下：原片段不动，克隆一份放到同位置，拖的是克隆。"""
        tr = self.project.track_of(c)
        if tr is None:
            return
        self._alt_before = self._snapshot_all()     # 克隆入轨前的全轨状态
        nid = max((o.id for o in self.project.all_clips()), default=0) + 1
        clone = copy.deepcopy(c)
        clone.id = nid
        tr.clips.append(clone)
        tr.clips.sort(key=lambda o: o.start)
        self._alt_copy = True
        self._alt_source = tr
        self._alt_orig_id = c.id
        self._active = clone
        self._orig = (clone.start, clone.dur, clone.src_in)
        self.selection = {clone.id}
        self.selectionChanged.emit(1)
        self._dirty = True
        self.statusChanged.emit(f"Alt 拖动复制 · 松手落位，原段留在原处")


    def _start_group(self, press_row):
        sel = self._selected_clips()
        # 音画链接：只选了画面但没选原声时，把同 link_id 的音频一起带进整组
        seen = {c.id for c in sel}
        for c in list(sel):
            for _tr, o, _s in self._linked_snaps(c):
                if o.id not in seen:
                    sel.append(o)
                    seen.add(o.id)
        if len(sel) < 2:
            return
        self._group = sel
        self._group_orig = {c.id: (c.start, self._row_of_clip(c)) for c in sel}
        self._group_before = self._snapshot_all()
        self.statusChanged.emit(f"整组拖动 · {len(sel)} 段 · 松手落位（覆盖原有内容）")

    def _snapshot_all(self) -> list:
        """全轨快照：[(track, [(clip, start, dur, src_in, tag), ...]), ...]"""
        out = []
        for tr in self.project.tracks:
            rows = [(c, c.start, c.dur, c.src_in, c.track) for c in tr.clips]
            out.append((tr, rows))
        return out

    def _snapshot_now(self):
        return self._snapshot_all()

    # ---------------- v0.7.70 Esc 取消拖动 ----------------
    def _snapshot_press(self) -> list:
        """按下瞬间的全轨状态：[(clip, track, start, dur, src_in, fade_in, fade_out, gain)]"""
        out = []
        for tr in self.rows():
            for c in tr.clips:
                out.append((c, tr, int(c.start), int(c.dur), int(c.src_in),
                            int(c.fade_in), int(c.fade_out), float(c.gain)))
        return out

    def _cancel_drag(self) -> bool:
        """Esc：把正在进行的拖动 / 裁切 / 淡入淡出 / 音量 / 框选 / 标记拖拽全部还原。"""
        if self._mode is None and not self._mband:
            return False
        mode = self._mode
        snap = self._press_snap
        if snap:
            alive = {id(c) for c, *_ in snap}
            for tr in self.rows():                      # 删掉 Alt 复制出来的克隆 / 新片段
                tr.clips = [c for c in tr.clips if id(c) in alive]
            for c, tr, s, d, si, fi, fo, g in snap:
                if c not in tr.clips:
                    tr.clips.append(c)
                c.start, c.dur, c.src_in = s, d, si
                c.fade_in, c.fade_out, c.gain = fi, fo, g
                c.track = tr.kind
            for tr in self.rows():
                tr.clips.sort(key=lambda x: x.start)
        if mode == "marker" and self._marker_drag:
            before = self._marker_drag.get("before")
            if before:
                self.project.markers = copy.deepcopy(before)
        if mode == "scrub":
            self._set_playhead(int(self._press_playhead))
            self.scrubFinished.emit()
        self._mode = None
        self._active = None
        self._over_row = None
        self._snap_line = None
        self._group = []
        self._group_orig = {}
        self._group_before = []
        self._alt_copy = False
        self._alt_source = None
        self._alt_before = []
        self._alt_orig_id = 0
        self._gain_drag = None
        self._fade_drag = None
        self._mband = None
        self._height_row = None
        self._marker_drag = None
        self._pending_deselect = None
        self._press_snap = None
        self._seek_click_head = None        # v0.7.85 Esc 取消后恢复播放头吸附
        self._auto_set(0)
        self._hint_clear()
        self.setCursor(Qt.ArrowCursor)
        self._dirty = True
        self.statusChanged.emit("已取消（Esc）")
        self.update()
        return True

    def mouseMoveEvent(self, e):
        pos = e.position().toPoint()
        self._last_pos = pos
        if self._mode is None:
            self._hover_frame = (max(0, self.x_to_frame(pos.x()))
                                 if pos.y() >= RULER_H and pos.x() >= HEAD_W else None)
            self._auto_set(0)
            self._update_marker_tip(pos)
            self._update_cursor(pos)
            self.update()
            return

        if self._mode == "marquee":
            self._auto_update(pos)     # v0.7.63：拉框也吃边缘横滚（矩形按内容坐标记）
            b = self._mband
            if b:
                b["x1"], b["y1"] = pos.x() + self.scroll_x, pos.y()
                if not b["on"] and (abs(b["x1"] - b["x0"]) >= 4
                                    or abs(b["y1"] - b["y0"]) >= 4):
                    b["on"] = True
                    # v0.7.85：真开始框选了，把刚才"点一下就跳过来"的播放头还回去，
                    # 否则拉着框画面跟着乱窜、松手还停在框的终点。
                    if getattr(self, "_scrub_click", False):
                        self._scrub_click = False
                        self._set_playhead(int(self._press_playhead))
                        self.scrubFinished.emit()
            self.update()
            return
        self._auto_update(pos)
        self._drag_to(pos)

    # ---------------- 边缘自动横滚（剪映：拖到左右边缘一直滚） ----------------
    EDGE_ROLL = 30

    def _auto_update(self, pos):
        """拖动中鼠标贴近左右边缘 → 开自动滚动；越靠边越快（剪映手感）。"""
        x = pos.x()
        if x <= HEAD_W + self.EDGE_ROLL:
            d = -1
            ratio = (HEAD_W + self.EDGE_ROLL - x) / float(self.EDGE_ROLL)
        elif x >= self.width() - self.EDGE_ROLL:
            d = 1
            ratio = (x - (self.width() - self.EDGE_ROLL)) / float(self.EDGE_ROLL)
        else:
            d, ratio = 0, 0.0
        self._auto_speed = 0.8 + 2.7 * max(0.0, min(1.6, ratio))
        self._auto_set(d)

    def _auto_set(self, d: int):
        if d == self._auto_dir:
            return
        self._auto_dir = d
        if not d:
            self._auto_speed = 1.0
            self._auto_timer.stop()
        else:
            self._auto_timer.start()

    def _auto_tick(self):
        if not self._auto_dir or self._mode is None or self._last_pos is None:
            self._auto_set(0)
            return
        step = max(8.0, self.canvas_w * 0.03) * self._auto_speed * self._auto_dir
        new = max(0.0, self.scroll_x + step)
        if abs(new - self.scroll_x) < 0.5:
            return                      # 已经到头
        self.scroll_x = new
        self._sync_scrollbar()
        if self._mode == "marquee":
            # 框选：矩形右缘粘住鼠标、左缘跟着内容滚；不要走 _drag_to（那条路是拖片段/裁剪的）
            b = self._mband
            if b:
                b["x1"] = self._last_pos.x() + self.scroll_x
            self.update()
            return
        self._drag_to(self._last_pos)   # 用同一鼠标位置重算，滚动即位移
        self.update()

    def nudge_scroll(self, x: int) -> bool:
        """外部拖放时按边缘滚一步（按距离加速，和内部拖动同一套手感）。"""
        if x <= HEAD_W + self.EDGE_ROLL:
            d = -1
            ratio = (HEAD_W + self.EDGE_ROLL - x) / float(self.EDGE_ROLL)
        elif x >= self.width() - self.EDGE_ROLL:
            d = 1
            ratio = (x - (self.width() - self.EDGE_ROLL)) / float(self.EDGE_ROLL)
        else:
            return False
        speed = 0.8 + 2.7 * max(0.0, min(1.6, ratio))
        step = max(8.0, self.canvas_w * 0.03) * speed * d
        new = max(0.0, self.scroll_x + step)
        if abs(new - self.scroll_x) < 0.5:
            return False
        self.scroll_x = new
        self._sync_scrollbar()
        self.update()
        return True

    def _drag_to(self, pos):
        if self._mode == "scrub":
            self._set_playhead(self.x_to_frame(pos.x()), clamp=False)
            return

        if self._mode == "track_h" and self._height_row is not None:
            self.set_track_height(self._height_row,
                                  self._height_orig + (pos.y() - self._height_press_y))
            return

        if self._mode == "marker" and self._marker_drag:
            f = max(0, self.x_to_frame(pos.x()))
            if f != self._marker_drag["frame"]:
                for m in self.project.markers:
                    if int(m.get("frame", 0)) == self._marker_drag["frame"]:
                        m["frame"] = f
                        break
                self.project.markers.sort(key=lambda x: int(x.get("frame", 0)))
                self._marker_drag["frame"] = f
                self._marker_drag["moved"] = True
                self._set_playhead(f)
                self.statusChanged.emit(f"标记点 → {fmt_tc(f)}")
                self.update()
            return

        if self._mode == "move" and self._group:
            self._move_group(pos)
            return

        # v0.7.65 时间轴直拖：音量线上下拖 / 淡入淡出拖柄横向拖
        if self._mode == "gain" and self._gain_drag:
            c = self._gain_drag["clip"]
            row = self._row_of(c)
            if row >= 0:
                g = self._y_to_gain(self.clip_rect(c, row), pos.y())
                if abs(g - float(c.gain)) > 0.04:
                    c.gain = round(g, 1)
                    self._gain_drag["moved"] = True
                    self.statusChanged.emit(
                        f"{c.name} · 音量 {c.gain:+.1f} dB")
                    self._hint(f"音量 {c.gain:+.1f} dB")
                    self.update()
            return
        if self._mode in ("fade_l", "fade_r") and self._fade_drag:
            d = self._fade_drag
            c = d["clip"]
            f = max(0, int(self.x_to_frame(pos.x())))
            if d["side"] == "l":
                v = max(0, min(int(c.dur), f - int(c.start)))
                if v != int(c.fade_in):
                    c.fade_in = v
                    d["moved"] = True
                    self.statusChanged.emit(f"{c.name} · 淡入 {v / self.fps:.2f}s")
                    self._hint(f"淡入 {v / self.fps:.2f}s")
                    self.update()
            else:
                v = max(0, min(int(c.dur), int(c.start + c.dur) - f))
                if v != int(c.fade_out):
                    c.fade_out = v
                    d["moved"] = True
                    self.statusChanged.emit(f"{c.name} · 淡出 {v / self.fps:.2f}s")
                    self._hint(f"淡出 {v / self.fps:.2f}s")
                    self.update()
            return

        c = self._active
        tr = self.project.track_of(c)
        delta = self._drag_frames(pos)
        self._drag_delta = delta
        if self._mode == "move":
            new_start = max(0, self._orig[0] + delta)
            new_start = self._snap(new_start, tr, c)
            c.start = new_start
            self.statusChanged.emit(f"{c.name} → {new_start}f")
            self._track_over(pos)        # 鼠标在别的轨上？记下目标轨（类型兼容才收）
            # v0.7.73 落位预告：压住谁、压掉多长（同轨或换轨都算）
            rows = self.rows()
            tgt = (rows[self._over_row] if self._over_row is not None
                   and 0 <= self._over_row < len(rows) else tr)
            cov = self._cover_label(tgt, new_start, c.dur, {c.id})
            tip = f"{fmt_tc(new_start)}  {self._fmt_signed(new_start - self._orig[0])}"
            if cov:
                tip += f" ｜ {cov}"
            self._hint(tip)
            tr.clips.sort(key=lambda x: x.start)
        elif self._mode == "trim_l":
            ns = self._snap(max(0, self._orig[0] + delta), tr, c)
            ns = min(ns, self._orig[0] + self._orig[1] - 2)
            shift = ns - self._orig[0]
            c.start = ns
            c.dur = self._orig[1] - shift
            c.src_in = max(0, self._orig[2] + shift)
            self.statusChanged.emit(f"左裁 → {c.dur}f")
            self._hint(f"{fmt_tc(c.start)} · 时长 {fmt_tc(c.dur)}")
            tr.clips.sort(key=lambda x: x.start)
        elif self._mode == "trim_r":
            ne = self._snap(self._orig[0] + self._orig[1] + delta, tr, c)
            c.dur = max(2, ne - c.start)
            self.statusChanged.emit(f"右裁 → {c.dur}f")
            self._hint(f"{fmt_tc(c.start + c.dur)} 末 · 时长 {fmt_tc(c.dur)}")
        self.update()

    def _drag_frames(self, pos) -> int:
        """拖动位移（帧）：鼠标位移 + 横向滚动补偿，自动横滚时也能继续拖。"""
        dx = pos.x() - self._press_x + (self.scroll_x - self._press_scroll)
        return int(dx / self.px_per_sec * self.fps)

    # ---------------- 跨轨 / 覆盖 ----------------
    KIND_OK = {
        "video": ("video", "overlay"),
        "overlay": ("video", "overlay"),
        "voice": ("voice", "bgm"),
        "bgm": ("voice", "bgm"),
        "caption": ("caption",),
    }

    def _track_over(self, pos):
        """拖动中判断目标轨：类型兼容且未锁定才收，否则留在原轨"""
        c = self._active
        if c is None:
            return
        tr = self.project.track_of(c)
        rows = self.rows()
        row = self.row_at(pos.y())
        if row < 0 or row >= len(rows):
            self._over_row = None
            return
        to = rows[row]
        if to is tr or to.locked or to.kind not in self.KIND_OK.get(tr.kind, (tr.kind,)):
            self._over_row = None
            return
        if self._over_row != row:
            self._over_row = row
            self.statusChanged.emit(f"拖到 {to.tag} · 松手落位（覆盖原有内容）")

    def _has_overlap(self, tr, c) -> bool:
        return any(o is not c and o.start < c.end and o.end > c.start for o in tr.clips)

    # ---------------- 整组移动（P2 #22） ----------------
    def _group_row_shift(self, pos_y: int) -> int:
        """整组竖直位移：所有片段都要有兼容且未锁的同位移目标轨，否则原地不动"""
        rows = self.rows()
        anchor = self._group_orig[self._active.id][1]
        shift = self.row_at(pos_y) - anchor
        if not shift:
            return 0
        for c in self._group:
            src_i = self._group_orig[c.id][1]
            dst_i = src_i + shift
            if not (0 <= dst_i < len(rows)):
                return 0
            src, dst = rows[src_i], rows[dst_i]
            if dst.locked or dst.kind not in self.KIND_OK.get(src.kind, (src.kind,)):
                return 0
        return shift

    def _move_group(self, pos):
        rows = self.rows()
        raw = self._drag_frames(pos)
        min_start = min(s for s, _r in self._group_orig.values())
        delta = max(raw, -min_start)          # 不让任何一段被推到 0 帧左边
        shift = self._group_row_shift(pos.y())
        self._group_row_delta = shift

        for c in self._group:
            start0, row0 = self._group_orig[c.id]
            to = rows[row0 + shift]
            for tr in rows:                    # 先摘出当前所在轨（可能在别的轨上）
                if c in tr.clips and tr is not to:
                    tr.clips.remove(c)
            if c not in to.clips:
                to.clips.append(c)
            c.track = to.kind
            c.start = max(0, start0 + delta)
        for tr in rows:
            tr.clips.sort(key=lambda x: x.start)

        tag = rows[self._group_orig[self._active.id][1] + shift].tag
        self.statusChanged.emit(f"整组 {len(self._group)} 段 → {tag} · {delta:+d}f")
        self._hint(f"{len(self._group)} 段 · {self._fmt_signed(delta)} · {tag}")
        self.update()

    @staticmethod
    def _subtract_spans(s: int, e: int, spans) -> list:
        parts = [(s, e)]
        for a, b in spans:
            if b <= s or a >= e:
                continue
            tmp = []
            for p, q in parts:
                if b <= p or a >= q:
                    tmp.append((p, q))
                    continue
                if p < a:
                    tmp.append((p, a))
                if q > b:
                    tmp.append((b, q))
            parts = tmp
        return parts

    def _group_after_rows(self, tr) -> list:
        """落位后的整轨快照：本组片段保留，其他片段被压到就裁头/裁尾/劈段"""
        protected = {c.id for c in self._group}
        mine = [c for c in tr.clips if c.id in protected]
        spans = [(c.start, c.end) for c in mine]
        rows = []
        nid = max_id(tr)
        for o in tr.clips:
            if o.id in protected:
                continue
            if not spans or not any(a < o.end and b > o.start for a, b in spans):
                rows.append((o, o.start, o.dur, o.src_in, o.track))
                continue
            parts = self._subtract_spans(o.start, o.end, spans)
            base_src, orig_start = o.src_in, o.start
            for i, (p, q) in enumerate(parts):
                if q - p < 2:                  # 被压得只剩 1 帧的碎段直接丢掉
                    continue
                src = base_src + (p - orig_start)
                if i == 0:                     # 首段复用原对象，保留 id / 转场
                    o.start, o.dur, o.src_in = p, q - p, src
                    rows.append((o, p, q - p, src, o.track))
                else:
                    nid += 1
                    piece = copy.copy(o)
                    piece.id = nid
                    piece.start, piece.dur, piece.src_in = p, q - p, src
                    piece.xfade = None
                    piece.xfade_dur = 0
                    rows.append((piece, p, q - p, src, piece.track))
        for c in mine:
            rows.append((c, c.start, c.dur, c.src_in, c.track))
        rows.sort(key=lambda r: r[1])
        return rows

    def _commit_group(self) -> bool:
        moved = self._group_row_delta != 0 or any(
            c.start != self._group_orig[c.id][0] for c in self._group)
        if not moved:
            self.statusChanged.emit("整组未移动")
            return False
        pairs = []
        for tr, before in self._group_before:
            pairs.append((tr, before, self._group_after_rows(tr)))
        self.undo_stack.push(MoveClips(pairs=pairs))
        self.statusChanged.emit(f"整组移动 · {len(self._group)} 段")
        return True


    def _overwrite_rows(self, tr, c) -> list:
        """覆盖后的整轨状态：被压住的片段裁头/裁尾/整段删，横跨两侧就劈成两段"""
        s, e = c.start, c.end
        rows = []
        nid = max([o.id for o in tr.clips] + [0])
        for o in tr.clips:
            if o is c or o.end <= s or o.start >= e:
                rows.append((o, o.start, o.dur, o.src_in))
                continue
            if o.start < s and o.end > e:          # 被压中段：劈成左右两半
                right = copy.copy(o)
                nid += 1
                right.id = nid
                right.xfade = None
                right.xfade_dur = 0
                rows.append((o, o.start, s - o.start, o.src_in))
                rows.append((right, e, o.end - e, o.src_in + (e - o.start)))
                continue
            if o.start < s:                        # 只压住后半：裁尾
                rows.append((o, o.start, s - o.start, o.src_in))
            elif o.end > e:                        # 只压住前半：裁头（入点同步）
                shift = e - o.start
                rows.append((o, e, o.end - e, o.src_in + shift))
            # 其余情况：整段被盖住 → 丢掉
        rows.sort(key=lambda r: r[1])
        return rows

    def _rows5(self, tr) -> list:
        return [(c, c.start, c.dur, c.src_in, c.track) for c in tr.clips]

    def _commit_alt_copy(self):
        """Alt 拖动落位：克隆留在目标位置，原段不动；没拖动就取消这次复制。"""
        c = self._active
        src = self._alt_source
        if c is None or src is None:
            return
        moved = c.start != self._orig[0]
        rows = self.rows()
        to = rows[self._over_row] if self._over_row is not None and 0 <= self._over_row < len(rows) else src
        if to is not src:
            moved = True

        if not moved:
            if c in src.clips:
                src.clips.remove(c)
            self.selection = {self._alt_orig_id}
            self._alt_copy = False
            self._alt_source = None
            self._alt_before = []
            self._alt_orig_id = 0
            self.selectionChanged.emit(len(self.selection))
            self._dirty = True
            self.statusChanged.emit("Alt 复制取消 · 原地松手不生副本")
            self.update()
            return

        if to is not src:
            if c in src.clips:
                src.clips.remove(c)
            c.track = to.kind
            to.clips.append(c)
            to.clips.sort(key=lambda o: o.start)
        if self._has_overlap(to, c):
            rows4 = self._overwrite_rows(to, c)
            to.clips = [r[0] for r in rows4]
            for o, st, du, si in rows4:
                o.start, o.dur, o.src_in = st, du, si
            to.clips.sort(key=lambda o: o.start)
            note = "（覆盖原有内容）"
        else:
            note = ""

        pairs = []
        targets = (src, to) if to is not src else (src,)
        seen = []
        for target in targets:
            if any(target is s for s in seen):
                continue
            seen.append(target)
            before = next((rows for tr, rows in self._alt_before if tr is target), None)
            if before is not None:
                pairs.append((target, before, self._rows5(target)))
        self.undo_stack.push(DuplicateClip(pairs=pairs))
        self.selection = {c.id}
        self.selectionChanged.emit(1)
        self._dirty = True
        tag = to.tag if to is not src else src.tag
        self.statusChanged.emit(f"复制片段 · {c.name} → {tag} · {c.start}f{note}")

    def _commit_move(self):
        c = self._active
        if c is None:
            return
        tr_from = self.project.track_of(c)
        before, after = self._orig[0], c.start
        rows = self.rows()
        tr_to = rows[self._over_row] if self._over_row is not None and 0 <= self._over_row < len(rows) else tr_from

        if tr_to is tr_from:
            c.start = before
            snap = [(o, o.start, o.dur, o.src_in) for o in tr_from.clips]
            c.start = after
            if self._has_overlap(tr_from, c):
                self.undo_stack.push(OverwriteTrack(track=tr_from, before=snap,
                                                    after=self._overwrite_rows(tr_from, c)))
                self.statusChanged.emit(f"覆盖落位 · {c.name}")
            else:
                c.start = before
                self.undo_stack.push(MoveClip(track=tr_from, clip=c,
                                              before_start=before, after_start=after,
                                              linked=self._linked_snaps(c)))
        else:
            c.start = before                       # 先复位，交给命令 do 一次性落地
            self.undo_stack.push(MoveClipToTrack(track_from=tr_from, track_to=tr_to,
                                                 clip=c, before_start=before,
                                                 after_start=after,
                                                 linked=self._linked_snaps(c)))
            snap = [(o, o.start, o.dur, o.src_in) for o in tr_to.clips]
            if self._has_overlap(tr_to, c):
                self.undo_stack.push(OverwriteTrack(track=tr_to, before=snap,
                                                    after=self._overwrite_rows(tr_to, c)))
            self.statusChanged.emit(f"{c.name} → {tr_to.tag} · {after}f")
        self._over_row = None

    # ---------------- 框选（空白处拉框，剪映同款） ----------------
    def _mband_rect(self) -> QRect:
        b = self._mband or {}
        # x 存的是内容坐标（按下时 x + scroll_x），这里换回当前屏幕坐标，
        # 所以滚动后矩形左缘跟着内容走、右缘跟着鼠标走（v0.7.63 自动横滚）
        sx = self.scroll_x
        x0 = int(b.get("x0", 0) - sx)
        x1 = int(b.get("x1", b.get("x0", 0)) - sx)
        y0, y1 = int(b.get("y0", 0)), int(b.get("y1", b.get("y0", 0)))
        r = QRect(QPoint(min(x0, x1), min(y0, y1)),
                  QPoint(max(x0, x1), max(y0, y1))).normalized()
        # 只允许在轨道区内画（别盖到轨道头和标尺上）
        r.setLeft(max(HEAD_W, r.left()))
        r.setTop(max(RULER_H, r.top()))
        return r

    def _mband_ids(self, r: QRect) -> set[int]:
        """矩形命中的片段 id（锁定轨不算，和 select_all 一致）"""
        sel: set[int] = set()
        for row, tr in enumerate(self.rows()):
            if tr.locked:
                continue
            for c in tr.clips:
                if r.intersects(self.clip_rect(c, row)):
                    sel.add(c.id)
        return sel

    def _marquee_select(self, b: dict) -> set[int]:
        self._mband = b
        r = self._mband_rect()
        self._mband = None
        sel = self._mband_ids(r)
        if b.get("add"):
            sel |= set(b.get("base") or ())
        self.selection = sel
        self.selectionChanged.emit(len(sel))
        if sel:
            self.statusChanged.emit(f"框选 {len(sel)} 段")
        return sel

    def mouseReleaseEvent(self, e):
        self._auto_set(0)          # 松手即停边缘横滚
        if getattr(self, "_scrub_click", False):
            # v0.7.85 点轨道 / 点片段定位：这里配对收尾（播放头已经放好了）
            self._scrub_click = False
            self.scrubFinished.emit()
        # v0.7.85：本次点击定位出来的播放头，松手后恢复成正常吸附源
        self._seek_click_head = None
        if self._mode == "marquee":
            b = self._mband
            self._mband = None
            self._mode = None
            if b and b.get("on"):
                self._marquee_select(b)
            else:
                # 空白处单击：清空选择；播放头已在按下时定位好（v0.7.85）
                self.selection.clear()
                self._sel_anchor_id = None
                self.selectionChanged.emit(0)
            self._press_snap = None
            self.update()
            return
        if self._mode == "marker":
            d = self._marker_drag or {}
            self._mode = None
            self._marker_drag = None
            self._press_snap = None
            if d.get("moved"):
                self.markersEdited.emit(d.get("before", []),
                                        copy.deepcopy(self.project.markers),
                                        "移动标记点")
            self.update()
            return
        if self._mode == "scrub":
            self._mode = None
            self._active = None
            self._snap_line = None
            self._press_snap = None
            self.scrubFinished.emit()
            self.update()
            return
        if self._mode == "track_h":
            self._mode = None
            self._height_row = None
            self._press_snap = None
            self.heightsChanged.emit()
            self.update()
            return
        if self._mode == "move" and self._alt_copy:
            self._commit_alt_copy()
            self._alt_copy = False
            self._alt_source = None
            self._alt_before = []
            self._alt_orig_id = 0
        elif self._mode == "move" and self._group:
            moved = self._commit_group()
            if self._pending_deselect and not moved:
                self.selection.discard(self._pending_deselect)
                self.selectionChanged.emit(len(self.selection))
        elif self._mode == "move" and self._active:
            c = self._active
            before = (c.start, c.dur, c.src_in)
            self._commit_move()
            if self._pending_deselect and (c.start, c.dur, c.src_in) == before:
                self.selection.discard(self._pending_deselect)
                self.selectionChanged.emit(len(self.selection))
        elif self._mode in ("trim_l", "trim_r") and self._active:
            c = self._active
            tr = self.project.track_of(c)
            after = (c.start, c.dur, c.src_in)
            if after != self._orig:
                c.start, c.dur, c.src_in = self._orig
                cmd = TrimClip(track=tr, clip=c, before=self._orig, after=after,
                               linked=[(t, o, (int(o.start), int(o.dur), int(o.src_in)))
                                       for t, o, _s in self._linked_snaps(c)])
                self.undo_stack.push(cmd)
        elif self._mode == "gain" and self._gain_drag:
            d = self._gain_drag
            self._gain_drag = None
            if d.get("moved") and abs(float(d["clip"].gain) - float(d["before"])) > 0.04:
                self.undo_stack.push(SetParam(clip=d["clip"], attr="gain",
                                              before=float(d["before"]),
                                              after=float(d["clip"].gain)))
            self.setCursor(Qt.ArrowCursor)
        elif self._mode in ("fade_l", "fade_r") and self._fade_drag:
            d = self._fade_drag
            self._fade_drag = None
            c = d["clip"]
            bi, bo = int(d["before_in"]), int(d["before_out"])
            ci, co = int(c.fade_in), int(c.fade_out)
            cmds = []
            if ci != bi:
                cmds.append(SetParam(clip=c, attr="fade_in", before=bi, after=ci))
            if co != bo:
                cmds.append(SetParam(clip=c, attr="fade_out", before=bo, after=co))
            if cmds:
                cmd = cmds[0] if len(cmds) == 1 else BatchCommand(cmds=cmds)
                cmd.label = "调整淡入淡出"
                self.undo_stack.push(cmd)
            self.setCursor(Qt.ArrowCursor)
        self._mode = None
        self._active = None
        self._over_row = None
        self._snap_line = None
        self._group = []
        self._group_orig = {}
        self._group_before = []
        self._group_row_delta = 0
        self._pending_deselect = None
        self._hint_clear()          # v0.7.69 松手收起拖动浮标
        self._press_snap = None     # v0.7.70 本次拖动已提交，快照作废
        self._dirty = True          # 数据变了，索引/概览缓存作废
        self.update()

    def leaveEvent(self, e):
        if self._hover_frame is not None:
            self._hover_frame = None
            self.update()
        if self._mode is None:
            self._auto_set(0)
        super().leaveEvent(e)

    def _update_cursor(self, pos: QPoint):
        if pos.y() < RULER_H:
            self.setCursor(Qt.PointingHandCursor)
            return
        if self.resize_row_at(pos) is not None:
            self.setCursor(Qt.SizeVerCursor)
            return
        hit = self.clip_at(pos)
        if not hit:
            self.setCursor(Qt.ArrowCursor)
            return
        if self.tool == TOOL_BLADE:
            self.setCursor(Qt.CrossCursor)
            return
        _, row, c = hit
        r = self.clip_rect(c, row)
        if pos.x() - r.left() <= EDGE_PX or r.right() - pos.x() <= EDGE_PX:
            self.setCursor(Qt.SizeHorCursor)
        else:
            self.setCursor(Qt.OpenHandCursor)

    # ---------------- 公共操作 ----------------

    def refresh(self):
        """外部（AI 落工程、批量替换轨道）改完数据后，作废索引缓存并重画"""
        self._dirty = True
        self.setMinimumHeight(self.height_hint())
        self.update()
    def _set_playhead(self, f: int, clamp: bool = True):
        """clamp=True：不许越过工程末尾（程序驱动 / 播放跟随）。

        v0.7.97：用户手动定位（点轨道、拖标尺、方向键）传 clamp=False —— 剪映里
        播放头可以停在内容之外的空白处，方便在尾部排素材、量结尾留白。以前一律
        钳到 project.duration，点末尾以后的位置会"跳回去"，看着像点不中。
        """
        f = max(0, int(f))
        if clamp:
            f = min(f, max(self.project.duration, 0))
        if f != self.playhead:
            old = self.playhead
            self.playhead = f
            self.playheadChanged.emit(f, self.project.duration)
            # v0.7.106：只重画新旧两条竖带，播放时不再整块重绘（40 ms → 几 ms）
            self._update_playhead_band(old, f)
        else:
            self.update()

    def _update_playhead_band(self, old_f: int, new_f: int):
        """重画播放头所在的窄带（含顶部三角），其余区域不动。"""
        h = self.height()
        w = self.width()
        for f in (old_f, new_f):
            x = int(self.frame_to_x(f))
            if x < -10 or x > w + 10:
                continue
            self.update(QRect(max(0, x - 8), 0, 17, h))

    def step(self, frames: int):
        self._set_playhead(self.playhead + frames, clamp=False)

    def goto(self, frame: int):
        """外部驱动播放头（合成预览时由 mpv 时间推进）。

        v0.7.97：不钳到工程末尾 —— 用户可以把播放头停在空白处，mpv 回写的位置
        也不该把他拽回来（以前点末尾之后的位置会立刻弹回 duration）。
        """
        self._set_playhead(int(frame), clamp=False)

    def set_tool(self, tool: str):
        self.tool = tool
        self.setCursor(Qt.CrossCursor if tool == TOOL_BLADE else Qt.ArrowCursor)

    def set_zoom(self, px_per_sec: int):
        """围绕播放头缩放，避免缩放后跳到别处"""
        self.px_per_sec = float(max(10, px_per_sec))
        anchor = self.playhead
        self.scroll_x = max(0.0, anchor / self.fps * self.px_per_sec - self.canvas_w / 3)
        self._sync_scrollbar()
        self.zoomChanged.emit(int(self.px_per_sec))
        self.update()

    def insert_media(self, item, at: int | None = None, track_tag: str | None = None) -> Clip | None:
        """素材落轨（双击 / 拖放共用）：默认落播放头，也可指定帧与目标轨。

        剪映式插入：压到已有片段不拒绝，而是把这条轨上插入点之后的片段整体后推；
        插入点正好落在片段中间时先一分为二，后半顺延到新片段之后。
        """
        tag = track_tag or KIND_TRACK.get(item.kind, "V1")
        tr = self.project.find_track(tag)
        if tr is None:
            # 用户把目标轨删了：给明确提示，别抛 KeyError
            self.statusChanged.emit(f"{tag} 轨道已被删除 · 先用 ＋轨道 加一条再插素材")
            return None
        if tr.locked:
            self.statusChanged.emit(f"{tag} 轨道已锁定 · 先点轨道头小锁解锁再插入")
            return None
        # 插入点吸附到最近的剪辑点：播放头贴着某段末尾时不会切出 1 帧碎片
        if at is None:
            # v0.8.9：素材库双击 / 右键「插入到时间轴」按剪映习惯左对齐——
            # 这条轨有内容就接在最后一段末尾，整条轨空就从 0 帧起。
            # 以前一律落播放头：播放头停在中间时插出来的片子左边空一截，
            # 用起来就是「素材没有自动靠左」。
            at = max((int(c.end) for c in tr.clips), default=0)
        else:
            at = max(0, int(at))
        if not self.project.all_clips():
            # 空时间线：无论双击还是从资源管理器拖进来，第一段一律落 0，
            # 不按鼠标落点留空隙
            at = 0
        at, snapped = self._snap_insert(at)
        move_head = snapped or at != self.playhead
        nid = max([c.id for c in self.project.all_clips()] + [0]) + 1
        dur = max(6, int(item.dur))
        c = Clip(id=nid, name=item.name, start=at,
                 dur=dur, track=tr.kind,
                 src=getattr(item, "src", "") or "")
        # 字幕跟画面走、音乐不跟：插到主视频轨时把 T1 一起后推；
        # 人声轨只在"与目标轨片段同源"时才跟（视频自带原声跟，单独配的音不跟）。
        # 画中画（V2）是叠加层，插入不动主轨，也不动字幕 / 人声，跟剪映一致。
        follow, audio_follow, sub_note = [], [], ""
        if tr.kind == "video":
            t1 = self.project.find_track("T1")
            if t1 is not None and t1 is not tr:
                if t1.locked:
                    sub_note = " · 字幕轨锁定未跟随"
                else:
                    follow.append(t1)
            voice_locked = False
            for atr in [t for t in self.project.tracks
                        if t.kind == "voice" and t is not tr]:
                if atr.locked:
                    voice_locked = True
                else:
                    audio_follow.append(atr)
            if voice_locked:
                sub_note += " · 人声轨锁定未跟随"
        # 视频自带音轨：剪映里音画是一体的——原声跟着 V 轨片段走，不另起一条
        # 独立音频段（那样看着像"自动分离了音频"）。导出时由合成器从 V 轨片段
        # 直接抽声；真要单独拿一条音频段，用右键「分离音频」。
        mirror = mirror_track = None
        # v0.8.30：空轨插第一段之后按窗口自适应 —— 原来固定 8px/s，5 秒素材
        # 只占左边一小截、右边半屏空白，看着像没插进去
        first_clip = not self.project.all_clips()
        cmd = RippleInsert(track=tr, clip=c, at=at,
                           project=self.project, follow=follow,
                           audio_follow=audio_follow,
                           mirror=mirror, mirror_track=mirror_track)
        self.undo_stack.push(cmd)
        # 播放头等工程时长更新后再落，否则拖到末尾外会被旧时长钳回去
        if move_head:
            self._set_playhead(at)
        # 用 start > playhead + dur 判断会漏掉正好落在插入点之后的段
        n_after = len(cmd.moved)
        n_sub = len(cmd.follow_moved)
        n_voice = len(set(getattr(cmd, "audio_ids", [])))
        self.selection = {c.id}
        self._dirty = True
        self.selectionChanged.emit(len(self.selection))
        bits = []
        if n_after:
            bits.append(f"后面 {n_after} 段顺延 {dur} 帧")
        if n_sub:
            bits.append(f"字幕 {n_sub} 条跟随")
        if n_voice:
            bits.append(f"同源人声 {n_voice} 条跟随")
        if mirror is not None:
            bits.append(f"原声已铺到 {mirror_track.tag}")
        note = f"（{' · '.join(bits)}）" if bits else ""
        snap_note = f" · 已吸附到 {at} 帧" if snapped else ""
        self.statusChanged.emit(f"插入 {item.name} → {tag}{note}{snap_note}{sub_note}")
        self._scroll_to_show(c.start, c.end)
        if first_clip:
            self.zoom_fit()
        self.update()
        return c

    def add_text_clip(self, text: str = "新文字", dur: int = 75) -> Clip | None:
        """新建一条手动文字（剪映的「默认文本」）：落在播放头，撞到已有字幕就往后挪"""
        tr = self.project.find_track("T1") or next(
            (t for t in self.project.tracks if t.kind == "caption"), None)
        if tr is None:
            self.statusChanged.emit("没有字幕轨 · 先用「＋ 轨道」加一条 T 轨")
            return None
        if tr.locked:
            self.statusChanged.emit(f"{tr.tag} 已锁定 · 解锁后再新建文字")
            return None
        at = int(self.playhead)
        dur = max(6, int(dur))
        # 找一个不压住已有字幕的空位：撞上了就排到那段末尾
        for _ in range(24):
            hit = next((c for c in tr.clips if c.start < at + dur and c.end > at), None)
            if hit is None:
                break
            at = int(hit.end)
        nid = max([c.id for c in self.project.all_clips()] + [0]) + 1
        c = Clip(id=nid, name=text, start=at, dur=dur, track="caption",
                 text={"size": 56, "color": "#FFFFFF", "outline": 2,
                       "outline_color": "#000000", "align": "center"})
        self.undo_stack.push(InsertClip(track=tr, clip=c, at=at))
        self.selection = {c.id}
        self._dirty = True
        self.selectionChanged.emit(len(self.selection))
        self.statusChanged.emit(f"新建文字 → {tr.tag} · {at} 帧起 {dur} 帧（可双击改名）")
        self._scroll_to_show(c.start, c.end)
        self.update()
        return c

    def add_sticker_clip(self, spec: dict, png: str, dur: int = 100) -> Clip | None:
        """v0.7.42 贴纸 / 基础图形：落在播放头，进 V2 叠层。

        位置 / 缩放 / 旋转 / 不透明度 / 关键帧都走现有变换管线，引擎那边只需要
        把这张 PNG 当「单帧输入」叠上去。
        """
        from ..engine import stickers as stk
        tr = self.project.find_track("V2") or next(
            (t for t in self.project.tracks if t.kind == "overlay"), None)
        if tr is None:
            self.statusChanged.emit("没有画中画轨 · 先用「＋ 轨道」加一条 V2 轨")
            return None
        if tr.locked:
            self.statusChanged.emit(f"{tr.tag} 已锁定 · 解锁后再加贴纸")
            return None
        at = int(self.playhead)
        dur = max(6, int(dur))
        nid = max([c.id for c in self.project.all_clips()] + [0]) + 1
        sp = dict(spec or {})
        if str(sp.get("kind") or "") == "wordart":
            name = (str(sp.get("text") or "").strip() or "花字")[:8]
        else:
            name = stk.SHAPES.get(str(sp.get("shape") or ""), "贴纸")
        c = Clip(id=nid, name=name, start=at, dur=dur, track="overlay",
                 src=png, sticker=sp,
                 scale=0.30, x=0, y=0)
        self.undo_stack.push(RippleInsert(track=tr, clip=c, at=at,
                                         project=self.project))
        self.selection = {c.id}
        self._dirty = True
        self.selectionChanged.emit(len(self.selection))
        self.statusChanged.emit(f"{name} → {tr.tag} · {at} 帧起 {dur} 帧（拖画布调位置）")
        self._scroll_to_show(c.start, c.end)
        self.update()
        return c

    def _scroll_to_show(self, start: int, end: int):
        """把 [start, end] 拉进视口；已经看得见就不动，避免每次都强制滚动"""
        x0 = start / self.fps * self.px_per_sec
        x1 = end / self.fps * self.px_per_sec
        lo, hi = self.scroll_x, self.scroll_x + self.canvas_w
        if x0 < lo + 40:
            self.scroll_x = max(0, x0 - 60)
        elif x1 > hi - 40:
            self.scroll_x = max(0, x1 - self.canvas_w + 80)
        else:
            return
        self._sync_scrollbar()
        self.update()

    def follow_playhead(self):
        """播放时让红线保持在视口内：越过右侧留白就整页跟着走。

        v0.8.22：受 `follow_enabled` 控制，关掉后视口不动（红线自己会画）。
        """
        if not self.follow_enabled:
            return
        x = self.frame_to_x(self.playhead)
        lo, hi = self.scroll_x, self.scroll_x + self.canvas_w
        if x < lo + 70:
            self.scroll_x = max(0.0, x - 70)
        elif x > hi - 70:
            self.scroll_x = max(0.0, x - self.canvas_w + 70)
        else:
            return
        self._sync_scrollbar()
        self.update()

    def delete_selected(self) -> int:
        """删除选中片段。主视频 / 人声轨是磁吸轨：删完后面片段前移填补；
        字幕 / 画中画 / BGM 不动位置（跟剪映一致，留出空位）。"""
        groups: dict[int, tuple] = {}
        skipped = 0
        for cid in list(self.selection):
            c = self.project.find_clip(cid)
            if not c:
                continue
            tr = self.project.track_of(c)
            if tr is None:
                continue
            if tr.locked:
                skipped += 1
                continue
            groups.setdefault(id(tr), (tr, []))[1].append(c)
        n = 0
        moved = 0
        for tr, clips in groups.values():
            cmd = RippleDelete(track=tr, clips=clips,
                               ripple=self.magnet_enabled and tr.kind in ("video", "voice"))
            self.undo_stack.push(cmd)
            n += len(clips)
            moved += len(cmd.shifts)
        self.selection.clear()
        self.selectionChanged.emit(0)
        if n:
            tail = f" · 后面 {moved} 段前移" if moved else ""
            self.statusChanged.emit(f"删除 {n} 段{tail}")
        if skipped:
            self.statusChanged.emit(f"跳过 {skipped} 段：所在轨道已锁定")
        self._dirty = True
        self.update()
        return n

    def hover_frame(self) -> int | None:
        """鼠标当前在轨道区所指的帧（分割线），不在时间轴内时为 None"""
        return self._hover_frame

    def split_at_playhead(self, frame: int | None = None) -> int:
        """Ctrl+B / 工具条「分割」：在分割线处切开片段。

        分割线 = 鼠标在轨道区时跟随鼠标的那条红线；鼠标不在时间轴上时用播放头。
        有选中片段时只切选中的（剪映语义），没选中才切该位置所有未锁轨片段。
        """
        f = self.playhead if frame is None else int(frame)
        f = max(0, f)
        rows = self.rows()
        # 选中 id 可能已被删除 / 撤销，先按"当前还在时间轴上"过滤一遍
        sel = {c.id for tr in rows for c in tr.clips if c.id in self.selection}
        hits = [(tr, c) for tr in rows if not tr.locked
                for c in list(tr.clips) if c.start < f < c.end]
        if sel:
            picked = [(tr, c) for tr, c in hits if c.id in sel]
            if picked:
                hits = picked        # 有选中的跨过分割线：只切选中的
        # 一次分割只压一条撤销：跨多条轨（视频 + 原声，或整摞片段）时用 Group 打包。
        # 以前是逐段 push，按一次 Ctrl+B 要按两三次 Ctrl+Z 才回到分割前。
        cmds = [SplitClip(track=tr, original=c, at_frame=f, project=self.project)
                for tr, c in hits]
        if cmds:
            self.undo_stack.push(cmds[0] if len(cmds) == 1
                                 else Group(label=f"分割 {len(cmds)} 段", cmds=cmds))
        n = len(hits)
        if n:
            self._dirty = True
            self.statusChanged.emit(f"已分割 {n} 段 @ {fmt_tc(f)}")
        elif sel:
            self.statusChanged.emit(
                f"选中片段在 {fmt_tc(f)} 处没有跨过 · 把鼠标移到片段上再分割")
        else:
            self.statusChanged.emit(f"{fmt_tc(f)} 处没有可切的片段（锁定的轨道已跳过）")
        self.update()
        return n

    # ---------------- v0.7.65 基础剪辑补齐----------------

    def _range_select(self, tr, c) -> set[int]:
        """v0.7.69 Shift 连选：锚点片段 ↔ 当前片段的区间。

        - 同轨：按开始时间排序后取 [i0, i1] 之间的全部片段
        - 跨轨：取两段时间并集，收两条轨道上与之相交的片段
        """
        anchor = None
        a_tr = None
        for t in self.rows():
            for x in t.clips:
                if x.id == self._sel_anchor_id:
                    anchor, a_tr = x, t
                    break
            if anchor is not None:
                break
        if anchor is None:
            return self._group_expand({c.id})
        if a_tr is tr:
            clips = sorted(tr.clips, key=lambda x: (x.start, x.id))
            i0 = next((i for i, x in enumerate(clips) if x.id == anchor.id), None)
            i1 = next((i for i, x in enumerate(clips) if x.id == c.id), None)
            if i0 is None or i1 is None:
                return self._group_expand({c.id})
            lo, hi = sorted((i0, i1))
            return self._group_expand({x.id for x in clips[lo:hi + 1]})
        lo = min(anchor.start, c.start)
        hi = max(anchor.end, c.end)
        out = {anchor.id, c.id}
        for t in (a_tr, tr):
            for x in t.clips:
                if x.end > lo and x.start < hi:
                    out.add(x.id)
        return self._group_expand(out)

    def _fmt_signed(self, frames: int) -> str:
        """有符号时间码：+00:00:02:03 / -00:00:00:12"""
        f = int(frames)
        return ("-" if f < 0 else "+") + fmt_tc(abs(f))

    def _hint(self, text: str):
        """v0.7.69 拖动浮标：文本 + 光标位置（松手清空）"""
        self._hint_text = text or ""
        self._hint_pos = QPoint(self._last_pos) if self._last_pos is not None else None

    def _hint_clear(self):
        self._hint_text = ""
        self._hint_pos = None

    def _paint_hint(self, p: QPainter):
        """光标右下角的小浮标：时间码 / 时长 / 增量；吸附时第二行写吸附到哪（v0.7.71）"""
        if not self._hint_text or self._hint_pos is None:
            return
        p.setRenderHint(QPainter.TextAntialiasing)
        sub = ""
        sub_col = "#6FDAFF"
        if self._snap_line is not None and self._snap_label:
            sub = "吸附 " + self._snap_label
            sub_col = SNAP_STYLES.get(self._snap_kind, SNAP_STYLES["clip"])[0]
        fm = p.fontMetrics()
        f2 = QFont(p.font())
        f2.setPointSizeF(max(7.0, f2.pointSizeF() - 1.0))
        fm2 = QFontMetrics(f2)
        tw = fm.horizontalAdvance(self._hint_text) + 16
        th = fm.height() + 8
        if sub:
            tw = max(tw, fm2.horizontalAdvance(sub) + 16)
            th += fm2.height() + 1
        x = min(self._hint_pos.x() + 16, self.width() - tw - 6)
        y = self._hint_pos.y() + 18
        if y + th > self.height() - 6:
            y = self._hint_pos.y() - th - 10
        r = QRectF(x, y, tw, th)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(18, 22, 29, 235))
        p.drawRoundedRect(r, 4, 4)
        p.setPen(QPen(QColor(255, 255, 255, 26), 1))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(r, 4, 4)
        p.setPen(QColor("#E8EDF3"))
        main_r = QRectF(x, y + 4, tw, fm.height())
        p.drawText(main_r, Qt.AlignCenter, self._hint_text)
        if sub:
            p.setFont(f2)
            p.setPen(QColor(sub_col))
            p.drawText(QRectF(x, y + 4 + fm.height(), tw, fm2.height()),
                       Qt.AlignCenter, sub)


    def _group_expand(self, ids) -> set[int]:
        """把编组展开：选到组里任意片段，整组一起进选择。"""
        ids = set(int(i) for i in ids)
        gids = {str(getattr(c, "group_id", "") or "")
                for c in self.project.all_clips() if c.id in ids}
        gids.discard("")
        if not gids:
            return ids
        for c in self.project.all_clips():
            if str(getattr(c, "group_id", "") or "") in gids:
                ids.add(c.id)
        return ids

    # ---- Q / W：以播放头为界删左 / 删右（剪映 Q / W）----
    def _trim_side_targets(self) -> list[tuple[Track, Clip]]:
        """Q/W 的作用对象：优先选中的、被播放头穿过的未锁片段；没选中就取播放头下所有。"""
        f = self.playhead
        rows = self.rows()
        sel = {c.id for tr in rows for c in tr.clips if c.id in self.selection}
        hits = [(tr, c) for tr in rows if not tr.locked
                for c in tr.clips if c.start < f < c.end]
        if sel:
            picked = [(tr, c) for tr, c in hits if c.id in sel]
            if picked:
                return picked
        return hits

    def trim_side_at_playhead(self, side: str) -> int:
        """side="left"：删播放头左边那截（起点挪到播放头）；"right"：删右边那截。

        和剪映一致：删完片段变短，主轨 / 人声轨后面的片段自动前移补位。
        一次操作只压一条撤销（多段时合成 BatchCommand）。
        """
        f = max(0, int(self.playhead))
        targets = self._trim_side_targets()
        if not targets:
            self.statusChanged.emit(f"{fmt_tc(f)} 处没有跨过播放头的片段")
            return 0
        cmds = []
        for tr, c in targets:
            before = (int(c.start), int(c.dur), int(c.src_in))
            if side == "left":
                cut = f - c.start
                after = (f, c.dur - cut, c.src_in + cut)
            else:
                cut = (c.start + c.dur) - f
                after = (c.start, f - c.start, c.src_in)
            if after[1] < 2 or cut <= 0:
                continue
            cmds.append(TrimClip(track=tr, clip=c, before=before, after=after, linked=[]))
            # 主轨 / 人声轨：后面还没被带动过的片段整体前移，补掉删掉的这截（剪映手感）
            if tr.kind in ("video", "voice"):
                for o in list(tr.clips):
                    if o is c or o.start < before[0] + before[1]:
                        continue
                    cmds.append(MoveClip(track=tr, clip=o, before_start=int(o.start),
                                         after_start=max(0, int(o.start) - cut)))
        if not cmds:
            self.statusChanged.emit("再删就删没了 · 播放头离片段边缘太近")
            return 0
        if len(cmds) == 1:
            cmd = cmds[0]
        else:
            cmd = BatchCommand(cmds=cmds)
            cmd.label = "删左" if side == "left" else "删右"
        self.undo_stack.push(cmd)
        self._dirty = True
        self.statusChanged.emit(
            f"{'删左' if side == 'left' else '删右'} {len(targets)} 段 @ {fmt_tc(f)}")
        self.update()
        return len(targets)

    # ---- Ctrl+D：复制选中片段到播放头 ----
    def dup_to_playhead(self) -> int:
        """复制选中片段，落到播放头处；目标位置被占就往后推到该轨第一个空位。"""
        src = self._sel_clips()
        src = [c for c in src if self.project.track_of(c) is not None]
        if not src:
            self.statusChanged.emit("Ctrl+D：先选中要复制的片段")
            return 0
        base = min(c.start for c in src)
        off = int(self.playhead) - base
        nid = max([c.id for c in self.project.all_clips()] + [0]) + 1
        pairs, placed = [], []
        for c in sorted(src, key=lambda x: x.start):
            tr = self.project.track_of(c)
            if tr is None or tr.locked:
                continue
            nc = copy.deepcopy(c)
            nc.id = nid
            nid += 1
            nc.start = max(0, c.start + off)
            nc.start = self._free_start(tr, nc.start, nc.dur)
            before = [(o, o.start, o.dur, o.src_in, o.track) for o in tr.clips]
            tr.clips.append(nc)
            tr.clips.sort(key=lambda x: x.start)
            after = [(o, o.start, o.dur, o.src_in, o.track) for o in tr.clips]
            pairs.append((tr, before, after))
            placed.append(nc)
        if not placed:
            self.statusChanged.emit("Ctrl+D：选中片段所在轨道都锁着")
            return 0
        cmd = DuplicateClip(pairs=pairs)
        cmd.label = f"复制到播放头 {float(off) / max(1, self.fps):g}s"
        self.undo_stack.push(cmd)
        self._dirty = True
        self.selection = {c.id for c in placed}
        self.selectionChanged.emit(len(self.selection))
        self.statusChanged.emit(f"已复制 {len(placed)} 段到 {fmt_tc(self.playhead)}")
        self.update()
        return len(placed)

    def _free_start(self, tr: Track, start: int, dur: int) -> int:
        """从 start 起找该轨第一个不重叠的落点（不覆盖别人）。"""
        s = max(0, int(start))
        for _ in range(200):
            clash = [o for o in tr.clips if o.start < s + dur and o.end > s]
            if not clash:
                return s
            s = max(o.end for o in clash)
        return s

    # ---- 片段重命名 ----
    def rename_clip(self, clip: Clip | None = None, name: str | None = None) -> bool:
        """改片段在时间轴上的显示名；name 为空时由主窗弹输入框。"""
        c = clip if clip is not None else (self._sel_clips() or [None])[0]
        if c is None:
            self.statusChanged.emit("先选中一个片段再重命名")
            return False
        if name is None:
            return False
        new = str(name).strip()
        if not new or new == c.name:
            return False
        cmd = SetName(clip=c, before=c.name, after=new)
        cmd.label = "重命名片段"
        self.undo_stack.push(cmd)
        self.statusChanged.emit(f"重命名 → {new}")
        self.update()
        return True

    # ---- 替换素材 ----
    def replace_source(self, clip: Clip, src: str, dur: int = 0) -> bool:
        """换源：保留时长 / 变换 / 调色 / 蒙版 / 关键帧，只换文件与入点。"""
        src = str(src or "")
        if not clip or not src or src == clip.src:
            return False
        before_src, before_in = clip.src, int(clip.src_in)
        after_in = 0
        # 新源比原入点短：入点钳到源尾前 2 帧
        if dur > 1:
            after_in = max(0, min(int(clip.src_in), int(dur) - 2))
        cmds = [SetClipAttr(clip=clip, attr="src", before=before_src, after=src),
                SetClipAttr(clip=clip, attr="src_in", before=before_in, after=after_in)]
        cmd = BatchCommand(cmds=cmds)
        cmd.label = "替换素材"
        self.undo_stack.push(cmd)
        self._dirty = True
        self.statusChanged.emit(f"{clip.name} · 已替换素材 → {Path(src).name}")
        self.update()
        return True

    # ---- 编组 / 解链 / 层级 / 停用 ----
    def group_selection(self) -> str:
        """把选中片段收进同一个 group_id（跨轨）；已编组的会并入新组。"""
        clips = self._sel_clips()
        if len(clips) < 2:
            self.statusChanged.emit("编组至少需要选中 2 段（可跨轨）")
            return ""
        gid = f"G{max([c.id for c in self.project.all_clips()] + [0]) + 1}"
        cmds = [SetClipAttr(clip=c, attr="group_id", before=str(getattr(c, "group_id", "") or ""),
                            after=gid) for c in clips]
        cmd = BatchCommand(cmds=cmds)
        cmd.label = f"编组 {len(clips)} 段"
        self.undo_stack.push(cmd)
        self.selection = {c.id for c in clips}
        self.selectionChanged.emit(len(self.selection))
        self.statusChanged.emit(f"已编组 {len(clips)} 段 · 点任意一段整组选中")
        self.update()
        return gid

    def ungroup_selection(self) -> int:
        """只解编组（不是解复合片段）：把组内片段的 group_id 清空。"""
        clips = [c for c in self._sel_clips() if str(getattr(c, "group_id", "") or "")]
        if not clips:
            self.statusChanged.emit("选中片段没有编组")
            return 0
        gids = {str(c.group_id) for c in clips}
        targets = [c for c in self.project.all_clips()
                   if str(getattr(c, "group_id", "") or "") in gids]
        cmds = [SetClipAttr(clip=c, attr="group_id", before=str(c.group_id), after="")
                for c in targets]
        cmd = BatchCommand(cmds=cmds)
        cmd.label = "解除编组"
        self.undo_stack.push(cmd)
        self.statusChanged.emit(f"已解除编组 {len(targets)} 段")
        self.update()
        return len(targets)

    def unlink_selection(self) -> int:
        """解除音画链接：清掉选中片段及其同 link_id 伙伴的 link_id。"""
        clips = [c for c in self._sel_clips() if str(getattr(c, "link_id", "") or "")]
        if not clips:
            self.statusChanged.emit("选中片段没有音画链接")
            return 0
        lids = {str(c.link_id) for c in clips}
        targets = [c for c in self.project.all_clips()
                   if str(getattr(c, "link_id", "") or "") in lids]
        cmds = [SetClipAttr(clip=c, attr="link_id", before=str(c.link_id), after="")
                for c in targets]
        cmd = BatchCommand(cmds=cmds)
        cmd.label = "解除链接"
        self.undo_stack.push(cmd)
        self.statusChanged.emit(f"已解除音画链接 {len(targets)} 段 · 之后拖动不再跟随")
        self.update()
        return len(targets)

    def set_layer(self, clip: Clip | None, delta: int | None = None, mode: str = "") -> bool:
        """片段层级：delta 上/下移一层；mode 置顶 / 置底。数字大的压在上面。"""
        c = clip if clip is not None else (self._sel_clips() or [None])[0]
        if c is None:
            self.statusChanged.emit("先选中一个片段")
            return False
        before = int(getattr(c, "layer", 0) or 0)
        rows = self.rows()
        layers = [int(getattr(o, "layer", 0) or 0) for tr in rows for o in tr.clips]
        if mode == "top":
            after = (max(layers) if layers else 0) + 1
        elif mode == "bottom":
            after = (min(layers) if layers else 0) - 1
        else:
            after = before + int(delta or 0)
        if after == before:
            return False
        cmd = SetClipAttr(clip=c, attr="layer", before=before, after=after)
        cmd.label = "调整层级"
        self.undo_stack.push(cmd)
        self.statusChanged.emit(f"{c.name} · 层级 {before} → {after}")
        self.update()
        return True

    def toggle_disabled(self, clip: Clip | None = None) -> bool:
        """停用 / 启用片段：停用后不进画面、不出声，时间轴上变灰斜纹。"""
        c = clip if clip is not None else (self._sel_clips() or [None])[0]
        if c is None:
            self.statusChanged.emit("先选中一个片段")
            return False
        cmd = SetFlag(clip=c, attr="disabled", before=bool(getattr(c, "disabled", False)),
                      after=not bool(getattr(c, "disabled", False)))
        cmd.label = "停用片段" if not getattr(c, "disabled", False) else "启用片段"
        self.undo_stack.push(cmd)
        self._dirty = True
        self.statusChanged.emit(
            f"{c.name} · {'已停用' if c.disabled else '已启用'}")
        self.update()
        return True

    # ---------------- v0.7.66 字幕合并 / 拆分（剪映「合并字幕」「拆分字幕」）----------------
    def _caption_targets(self) -> list[tuple[Track, Clip]]:
        """选中片段里的字幕段，按时间排好；跨轨或不足两段都不算。"""
        pairs = []
        for tr in self.rows():
            for c in tr.clips:
                if c.id in self.selection and tr.kind == "caption":
                    pairs.append((tr, c))
        pairs.sort(key=lambda p: p[1].start)
        return pairs

    def merge_captions(self) -> int:
        """把选中的多段字幕并成一条：区间取首尾，文本用换行连接（成片里是两行）。"""
        import copy as _copy

        pairs = self._caption_targets()
        if len(pairs) < 2:
            self.statusChanged.emit("合并字幕：先多选同一字幕轨上的两段以上")
            return 0
        tr = pairs[0][0]
        if any(p[0] is not tr for p in pairs):
            self.statusChanged.emit("合并字幕：只能在同一条字幕轨上合并")
            return 0
        clips = [p[1] for p in pairs]
        start = min(int(c.start) for c in clips)
        end = max(int(c.end) for c in clips)
        text = "\n".join((c.name or "").strip() for c in clips if (c.name or "").strip())
        merged = _copy.deepcopy(clips[0])
        merged.id = max((c.id for c in self.project.all_clips()), default=0) + 1
        merged.start, merged.dur = start, max(1, end - start)
        merged.name = text
        before = list(tr.clips)
        after = [c for c in before if c not in clips] + [merged]
        after.sort(key=lambda c: c.start)
        cmd = ReplaceTrackClips(track=tr, before=before, after=after)
        cmd.label = "合并字幕"
        self.undo_stack.push(cmd)
        self.selection = {merged.id}
        self.selectionChanged.emit(1)
        self._dirty = True
        self.statusChanged.emit(
            f"已合并 {len(clips)} 段字幕 → {fmt_tc(start)}–{fmt_tc(end)}（文本换行保留）")
        self.update()
        return len(clips)

    def split_caption_at_playhead(self) -> bool:
        """按播放头把一条字幕拆两条：文本按时间比例切，两半各自的样式都保留。"""
        import copy as _copy

        f = max(0, int(self.playhead))
        hit = None
        for tr in self.rows():
            if tr.kind != "caption" or tr.locked:
                continue
            for c in tr.clips:
                if c.start < f < c.end and (c.id in self.selection or not self.selection):
                    hit = (tr, c)
                    break
            if hit:
                break
        if hit is None:
            self.statusChanged.emit(f"拆分字幕：{fmt_tc(f)} 处没有字幕（或未选中该段）")
            return False
        tr, c = hit
        text = c.name or ""
        chars = [ch for ch in text if ch not in "\r\n"]
        if len(chars) < 2:
            self.statusChanged.emit("拆分字幕：这段只有 1 个字，切不开")
            return False
        # 按时间比例换算到字数位置（至少各留 1 个字）
        ratio = (f - c.start) / max(1, c.dur)
        cut = int(round(len(chars) * min(0.95, max(0.05, ratio))))
        cut = max(1, min(len(chars) - 1, cut))
        left_text = "".join(chars[:cut]).strip()
        right_text = "".join(chars[cut:]).strip()
        if not left_text or not right_text:
            self.statusChanged.emit("拆分字幕：空白太多，切不出两段文字")
            return False
        a = _copy.deepcopy(c)
        b = _copy.deepcopy(c)
        nid = max((o.id for o in self.project.all_clips()), default=0) + 1
        b.id = nid
        a.name, a.dur = left_text, max(1, f - int(c.start))
        b.start, b.dur, b.name = f, max(1, int(c.end) - f), right_text
        before = list(tr.clips)
        after = [o for o in before if o is not c] + [a, b]
        after.sort(key=lambda o: o.start)
        cmd = ReplaceTrackClips(track=tr, before=before, after=after)
        cmd.label = "拆分字幕"
        self.undo_stack.push(cmd)
        self.selection = {a.id, b.id}
        self.selectionChanged.emit(2)
        self._dirty = True
        self.statusChanged.emit(
            f"已拆分字幕 @ {fmt_tc(f)} →「{left_text}」/「{right_text}」")
        self.update()
        return True


    # ---------------- 剪贴板（Ctrl+C / X / V） ----------------

    def select_all(self) -> int:
        """Ctrl+A：选中所有未锁轨道的片段；有锁轨就提示跳过了多少段"""
        picked, skipped = 0, 0
        self.selection.clear()
        for tr in self.rows():
            for c in tr.clips:
                if tr.locked:
                    skipped += 1
                    continue
                self.selection.add(c.id)
                picked += 1
        self.selectionChanged.emit(len(self.selection))
        note = f"全选 {picked} 段" + (f" · 跳过 {skipped} 段（轨道锁定）" if skipped else "")
        self.statusChanged.emit(note)
        self.update()
        return picked

    # ---------------- v0.7.40 复制 / 粘贴属性（剪映 Ctrl+Alt+C / Ctrl+Alt+V）----------------
    def _sel_clips(self) -> list[Clip]:
        out = []
        for tr in self.rows():
            for c in tr.clips:
                if c.id in self.selection:
                    out.append(c)
        return out

    def copy_attrs(self, clip: Clip | None = None) -> int:
        """把当前片段的调色 / LUT / 特效 / 混合 / 变速 / 音量收进属性剪贴板。"""
        from ..model.style_presets import capture_attrs
        c = clip if clip is not None else (self._sel_clips() or [None])[0]
        if c is None:
            self.statusChanged.emit("复制属性：先在时间轴选中一个片段")
            return 0
        self._attr_clip = capture_attrs(c)
        self.statusChanged.emit(
            f"已复制属性 · {c.name}（调色 / LUT / 特效 / 混合 / 变速 / 音量）")
        return 1

    def paste_attrs(self) -> int:
        """把属性剪贴板套到所有选中片段，整次一条撤销。"""
        from ..model.style_presets import capture_attrs
        if not self._attr_clip:
            self.statusChanged.emit("属性剪贴板为空 · 先 Ctrl+Alt+C 复制属性")
            return 0
        targets = self._sel_clips()
        if not targets:
            self.statusChanged.emit("粘贴属性：先选中要接收属性的片段")
            return 0
        cmds = []
        for c in targets:
            if getattr(c, "is_compound", False):
                continue
            cmds.append(ApplyClipAttrs(clip=c, before=capture_attrs(c),
                                       after=copy.deepcopy(self._attr_clip)))
        if not cmds:
            self.statusChanged.emit("粘贴属性：选中的都是复合片段，跳过")
            return 0
        self.undo_stack.push(Group(label="粘贴属性", cmds=cmds))
        self._dirty = True
        self.statusChanged.emit(f"已把属性粘贴到 {len(cmds)} 段")
        self.update()
        return len(cmds)

    def copy_selected(self) -> int:
        """Ctrl+C：把选中片段按轨道收进剪贴板（深拷贝，之后改原片段不影响粘贴）"""
        items = []
        for tr in self.rows():
            for c in tr.clips:
                if c.id in self.selection:
                    items.append((tr.tag, replace(c)))
        if not items:
            self.statusChanged.emit("没有选中片段 · 先点一下时间轴上的片段")
            return 0
        self._clipboard = items
        self._paste_count = 0
        self.statusChanged.emit(f"已复制 {len(items)} 段")
        return len(items)

    def cut_selected(self) -> int:
        """Ctrl+X：先复制再删除；删除走磁吸规则（视频/人声轨后面会前移）"""
        n = self.copy_selected()
        if n:
            self.delete_selected()
            self.statusChanged.emit(f"已剪切 {n} 段")
        return n

    def paste_here(self) -> int:
        """Ctrl+V：以播放头为锚，把剪贴板按原相对位置贴回各自轨道。

        做法（和剪映一致）：每条轨先按整块的跨度在块起点腾出空间（一次涟漪），
        再把副本逐条就地放进去；整次粘贴合成一条撤销记录。
        """
        if not self._clipboard:
            self.statusChanged.emit("剪贴板为空 · 先 Ctrl+C 复制片段")
            return 0
        # 按轨分组，同时算出整块的起点偏移
        by_track: dict[str, list[Clip]] = {}
        for tag, snap in self._clipboard:
            by_track.setdefault(tag, []).append(snap)
        base = min(s.start for tag, s in self._clipboard)
        cmds, placed, skipped = [], [], []
        block0 = self.playhead
        nid = max([c.id for c in self.project.all_clips()] + [0]) + 1
        for tag, snaps in by_track.items():
            tr = self.project.find_track(tag)
            if tr is None:
                skipped.append(tag)
                continue
            if tr.locked:
                skipped.append(f"{tag}（锁定）")
                continue
            snaps.sort(key=lambda x: x.start)
            lo = min(s.start for s in snaps)
            start0 = max(0, block0 + (lo - base))
            # 用第一条做涟漪把整块位置腾空，后面几条直接落位（区间已空）
            first = replace(snaps[0], id=nid, start=start0, track=tr.kind)
            nid += 1
            cmd = RippleInsert(track=tr, clip=first, at=start0, project=self.project)
            cmds.append(cmd)
            placed.append(first)
            for s in snaps[1:]:
                cp = replace(s, id=nid, start=max(0, block0 + (s.start - base)), track=tr.kind)
                nid += 1
                # 落点被第一条的涟漪推过之后仍可能压住尾巴，这里直接放并保持先后
                cmds.append(InsertClip(track=tr, clip=cp))
                placed.append(cp)
        if not cmds:
            self.statusChanged.emit(f"粘贴失败：{', '.join(skipped)} 找不到或已锁定")
            return 0
        self.undo_stack.push(Group(label=f"粘贴 {len(placed)} 段", cmds=cmds))
        self.selection = {c.id for c in placed}
        self.selectionChanged.emit(len(self.selection))
        self._paste_count += 1
        self._dirty = True
        self.statusChanged.emit(f"粘贴 {len(placed)} 段 → {fmt_tc(block0)}"
                                + (f" · 跳过 {', '.join(skipped)}" if skipped else ""))
        for c in placed:
            self._scroll_to_show(c.start, c.end)
        self.update()
        return len(placed)

    def zoom_step(self, direction: int) -> None:
        """+ / - 键：按 1.25 倍缩放时间轴

        v0.8.30：用 round 而不是 int 截断 —— 原来 149 → ×1.25 = 186.25 截成 186，
        再 ×0.8 = 148.8 截成 148，按一下 + 再按一下 - 回不到原来的 149。
        """
        self.set_zoom(int(round(self.px_per_sec * (1.25 if direction > 0 else 0.8))))

    def jump_to(self, where: str) -> None:
        self._set_playhead(0 if where == "start" else max(0, self.project.duration))

    def _cut_points(self) -> list[int]:
        """所有剪辑点（片段首尾 + 工程首尾），Ctrl+←/→ 用来跳段"""
        pts = {0, max(0, self.project.duration)}
        for c in self.project.all_clips():
            pts.add(c.start)
            pts.add(c.end)
        return sorted(pts)

    def _jump_prev_cut(self):
        cur = self.playhead
        prev = [p for p in self._cut_points() if p < cur]
        if prev:
            self._set_playhead(prev[-1])
            self.statusChanged.emit(f"上一剪辑点 → {fmt_tc(self.playhead)}")

    def _jump_next_cut(self):
        cur = self.playhead
        nxt = [p for p in self._cut_points() if p > cur]
        if nxt:
            self._set_playhead(nxt[0])
            self.statusChanged.emit(f"下一剪辑点 → {fmt_tc(self.playhead)}")

    def undo(self):
        if self.undo_stack.undo():
            self._prune_selection()
            self.statusChanged.emit("撤销")
            self._dirty = True
            self.update()

    def redo(self):
        if self.undo_stack.redo():
            self._prune_selection()
            self.statusChanged.emit("重做")
            self._dirty = True
            self.update()

    def _prune_selection(self):
        """撤销/重做后，选中里已经不存在的片段要摘掉，右栏才不会指着一个空对象"""
        alive = {c.id for c in self.project.all_clips()}
        if not set(self.selection) <= alive:
            self.selection = {i for i in self.selection if i in alive}
            self.selectionChanged.emit(len(self.selection))

    def _on_undo_changed(self):
        self.undoChanged.emit(self.undo_stack.can_undo, self.undo_stack.can_redo)

    # ---------------- 键盘 / 滚轮 ----------------
    def keyPressEvent(self, e):
        # v0.7.70 Esc：取消正在进行的拖动 / 裁切 / 框选，回到按下前
        if e.key() == Qt.Key_Escape:
            if self._cancel_drag():
                return
        if e.key() in (Qt.Key_Delete, Qt.Key_Backspace):
            self.delete_selected()
            return
        if e.key() == Qt.Key_Space:
            # 剪映空格的语义：播放 / 暂停；时间轴有焦点时由主窗接管播放器
            self.playToggleRequested.emit()
            return
        # 逐帧微调：←/→ 一帧，Shift+←/→ 一秒（25 帧）；Ctrl+←/→ 吸附到相邻剪辑点
        if e.key() == Qt.Key_Left:
            if e.modifiers() & Qt.ControlModifier:
                self._jump_prev_cut()
            else:
                self.step(-self.fps if e.modifiers() & Qt.ShiftModifier else -1)
            return
        if e.key() == Qt.Key_Right:
            if e.modifiers() & Qt.ControlModifier:
                self._jump_next_cut()
            else:
                self.step(self.fps if e.modifiers() & Qt.ShiftModifier else 1)
            return
        if e.key() == Qt.Key_Home:
            self.jump_to("start")
            return
        if e.key() == Qt.Key_End:
            self.jump_to("end")
            return
        # 时间轴缩放：+ / = 放大，- 缩小（与 Ctrl+滚轮同一档位）
        if e.key() in (Qt.Key_Plus, Qt.Key_Equal):
            self.zoom_step(1)
            return
        if e.key() in (Qt.Key_Minus, Qt.Key_Underscore):
            self.zoom_step(-1)
            return
        # 入点 / 出点（P2）：I / O 设在播放头，Shift+I 清空
        if e.key() == Qt.Key_I:
            if e.modifiers() & Qt.ShiftModifier:
                self.set_marks(0, 0)
                self.statusChanged.emit("已清除入点 / 出点")
            else:
                self.set_marks(self.playhead, self.project.mark_out)
                self.statusChanged.emit(f"入点 → {fmt_tc(self.playhead)}")
            return
        if e.key() == Qt.Key_O:
            self.set_marks(self.project.mark_in, self.playhead)
            self.statusChanged.emit(f"出点 → {fmt_tc(self.playhead)}")
            return
        super().keyPressEvent(e)

    def set_marks(self, mark_in: int | None = None, mark_out: int | None = None):
        total = max(0, self.project.duration)
        if mark_in is not None:
            self.project.mark_in = max(0, min(int(mark_in), total))
        if mark_out is not None:
            self.project.mark_out = max(0, min(int(mark_out), total))
        a, b = self.project.span()
        if b < a:                       # 出点被拖到入点左边：把出点顶到结尾
            self.project.mark_out = 0
        self.marksChanged.emit()
        self.update()

    def wheelEvent(self, e):
        if e.modifiers() & Qt.ControlModifier:
            step = 12 if e.angleDelta().y() > 0 else -12
            self.set_zoom(int(self.px_per_sec + step))
            self.statusChanged.emit(f"缩放 {int(self.px_per_sec)} px/s")
            return
        dx = e.angleDelta().y() or e.angleDelta().x()
        self.scroll_x = max(0.0, min(self.scroll_x - dx * 2, max(0, self.content_width() - self.canvas_w)))
        self._sync_scrollbar()
        self.update()





