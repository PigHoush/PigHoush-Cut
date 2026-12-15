"""命令总线：所有改动走命令，撤销/重做只认这里。"""
from __future__ import annotations

import copy
import os
from dataclasses import dataclass, field, replace

from .project import XFADE_DISSOLVE, XFADE_NAMES, Clip, Project, Track
from .fps import conform_project_fps, restore_project, snapshot_project


class Command:
    label = ""

    def do(self):
        raise NotImplementedError

    def undo(self):
        raise NotImplementedError


@dataclass
class AddTrack(Command):
    """加一条轨（＋ 轨道）。新轨带着 tag/kind 一起插进来，撤销就是把它摘掉。"""
    label = "新增轨道"
    project: Project
    track: Track
    index: int

    def do(self):
        self.project.tracks.insert(min(self.index, len(self.project.tracks)), self.track)

    def undo(self):
        for i, t in enumerate(self.project.tracks):
            if t is self.track:
                self.project.tracks.pop(i)
                break


@dataclass
class AddAdjustLayer(Command):
    """新增调整层：一条 adjust 轨 + 一个空白调整片段，一步撤销整组消失。"""
    label = "新增调整层"
    project: Project
    track: Track
    index: int
    clip: Clip

    def do(self):
        self.project.tracks.insert(min(self.index, len(self.project.tracks)), self.track)
        self.track.clips.append(self.clip)
        self.track.clips.sort(key=lambda c: c.start)

    def undo(self):
        if self.clip in self.track.clips:
            self.track.clips.remove(self.clip)
        for i, t in enumerate(self.project.tracks):
            if t is self.track:
                self.project.tracks.pop(i)
                break


@dataclass
class RemoveTrack(Command):
    """删轨：连同片段一起摘掉，撤销按原位置塞回（片段对象没动过）"""
    label = "删除轨道"
    project: Project
    track: Track
    index: int

    def do(self):
        for i, t in enumerate(self.project.tracks):
            if t is self.track:
                self.index = i
                self.project.tracks.pop(i)
                break

    def undo(self):
        self.project.tracks.insert(min(self.index, len(self.project.tracks)), self.track)


@dataclass
class MoveClip(Command):
    label = "移动片段"
    track: Track
    clip: Clip
    before_start: int
    after_start: int
    linked: list = field(default_factory=list)   # [(track, clip, before_start)]

    def _set(self, start: int):
        delta = start - self.before_start
        self.clip.start = start
        self.track.clips.sort(key=lambda c: c.start)
        for tr, c, s0 in self.linked:
            c.start = max(0, int(s0) + delta)
            tr.clips.sort(key=lambda x: x.start)

    def do(self):
        self._set(self.after_start)

    def undo(self):
        self._set(self.before_start)


@dataclass
class MoveClipToTrack(Command):
    """跨轨拖动：片段从一条轨搬到另一条轨（V1 ↔ V2、A1 ↔ A2），起点可同时改"""
    label = "跨轨移动"
    track_from: Track
    track_to: Track
    clip: Clip
    before_start: int
    after_start: int
    linked: list = field(default_factory=list)   # [(track, clip, before_start)]

    def _linked(self, start: int):
        delta = start - self.before_start
        for tr, c, s0 in self.linked:
            c.start = max(0, int(s0) + delta)
            tr.clips.sort(key=lambda x: x.start)

    def do(self):
        if self.clip in self.track_from.clips:
            self.track_from.clips.remove(self.clip)
        self.clip.start = self.after_start
        self.clip.track = self.track_to.kind
        if self.clip not in self.track_to.clips:
            self.track_to.clips.append(self.clip)
        self.track_to.clips.sort(key=lambda c: c.start)
        self.track_from.clips.sort(key=lambda c: c.start)
        self._linked(self.after_start)

    def undo(self):
        if self.clip in self.track_to.clips:
            self.track_to.clips.remove(self.clip)
        self.clip.start = self.before_start
        self.clip.track = self.track_from.kind
        if self.clip not in self.track_from.clips:
            self.track_from.clips.append(self.clip)
        self.track_from.clips.sort(key=lambda c: c.start)
        self.track_to.clips.sort(key=lambda c: c.start)
        self._linked(self.before_start)


@dataclass
class MoveClips(Command):
    """整组移动（P2 #22）：多选片段一起平移，可能同时跨轨。

    `pairs` = [(track, before_rows, after_rows), ...]，每行是
    `(clip, start, dur, src_in, track_tag)` 的五元组快照 —— 跨轨要连
    `clip.track` 一起回滚，只存 start/dur 不够。
    """
    label = "整组移动"
    pairs: list = field(default_factory=list)

    def _apply(self, side: int):
        for tr, before, after in self.pairs:
            rows = after if side else before
            tr.clips = [r[0] for r in rows]
            for c, s, d, si, tag in rows:
                c.start, c.dur, c.src_in = s, d, si
                c.track = tag
            tr.clips.sort(key=lambda c: c.start)

    def do(self):
        self._apply(1)

    def undo(self):
        self._apply(0)


@dataclass
class GroupSelection(Command):
    """把选中的多段（可跨轨）收成一个父片段。

    `inner` 里存 (原轨道, 片段对象)，片段对象的时间/轨道字段都没被改，
    do 只是把它们从各轨摘掉、把父片段放到 `parent_track`；undo 反过来。
    复合片段的内层对象另存在 parent.compound 里，解组走 UngroupClip。
    """
    label = "新建复合片段"
    parent: Clip
    parent_track: Track
    inner: list = field(default_factory=list)

    def do(self):
        for tr, c in self.inner:
            if c in tr.clips:
                tr.clips.remove(c)
        if self.parent not in self.parent_track.clips:
            self.parent_track.clips.append(self.parent)
            self.parent_track.clips.sort(key=lambda c: c.start)

    def undo(self):
        if self.parent in self.parent_track.clips:
            self.parent_track.clips.remove(self.parent)
        for tr, c in self.inner:
            if c not in tr.clips:
                tr.clips.append(c)
                tr.clips.sort(key=lambda x: x.start)


@dataclass
class UngroupClip(Command):
    """解组：父片段换回内层片段（时间已按父片段起点还原）。"""
    label = "解组片段"
    parent: Clip
    parent_track: Track
    inner: list = field(default_factory=list)

    def do(self):
        if self.parent in self.parent_track.clips:
            self.parent_track.clips.remove(self.parent)
        for tr, c in self.inner:
            if c not in tr.clips:
                tr.clips.append(c)
                tr.clips.sort(key=lambda x: x.start)

    def undo(self):
        for tr, c in self.inner:
            if c in tr.clips:
                tr.clips.remove(c)
        if self.parent not in self.parent_track.clips:
            self.parent_track.clips.append(self.parent)
            self.parent_track.clips.sort(key=lambda c: c.start)


@dataclass
class SetMulticamAngle(Command):
    """多机位切机位：父片段 src/src_in 换成目标角度，位置/时长不动。"""
    label = "切换机位"
    clip: Clip
    before: int
    after: int

    def _apply(self, idx: int):
        angles = self.clip.mc_angles()
        if not angles:
            return
        idx = max(0, min(len(angles) - 1, int(idx)))
        a = angles[idx]
        self.clip.multicam = {**(self.clip.multicam or {}), "active": idx}
        self.clip.src = str(a.get("src") or "")
        # v0.7.91：机位时间码偏移（帧）要算进 src_in，宫格与成片才对得上同一张画面
        try:
            off_f = int(round(float(a.get("off", 0) or 0)))
        except (TypeError, ValueError):
            off_f = 0
        self.clip.src_in = int(a.get("src_in", 0) or 0) + off_f

    def do(self):
        self._apply(self.after)

    def undo(self):
        self._apply(self.before)


@dataclass
class SetMulticamOffset(Command):
    """v0.7.91 多机位时间码对齐：只改 angles[i]["off"]（单位帧），不动 src。

    偏移为 0 时删键（工程文件干净）；切机位时 src_in 会带上它。
    """
    label = "机位时间码偏移"
    clip: Clip
    index: int
    before: float
    after: float

    def _apply(self, val: float):
        angles = [dict(a) for a in self.clip.mc_angles()]
        if not angles:
            return
        i = max(0, min(len(angles) - 1, int(self.index)))
        v = int(round(float(val or 0)))
        if v == 0:
            angles[i].pop("off", None)
        else:
            angles[i]["off"] = v
        self.clip.multicam = {**(self.clip.multicam or {}), "angles": angles}
        # 改的是当前生效机位：src_in 跟着平移，预览立刻对齐
        if int(self.clip.mc_active()) == i:
            base = int(angles[i].get("src_in", 0) or 0)
            self.clip.src_in = base + v

    def do(self):
        self._apply(self.after)

    def undo(self):
        self._apply(self.before)


@dataclass
class SetMulticamSync(Command):
    """多机位音频同步：整份 angles + 父片段时长一起换，一次撤销。"""
    label = "音频同步机位"
    clip: Clip
    before_angles: list
    after_angles: list
    before_dur: int
    after_dur: int
    before_src: str = ""
    after_src: str = ""
    before_src_in: int = 0
    after_src_in: int = 0

    def _apply(self, angles, dur, src, src_in):
        self.clip.multicam = {**(self.clip.multicam or {}),
                              "angles": [dict(a) for a in angles]}
        self.clip.dur = int(dur)
        self.clip.src = str(src or "")
        self.clip.src_in = int(src_in or 0)

    def do(self):
        self._apply(self.after_angles, self.after_dur, self.after_src, self.after_src_in)

    def undo(self):
        self._apply(self.before_angles, self.before_dur, self.before_src, self.before_src_in)


@dataclass
class DuplicateClip(Command):
    """Alt 拖动复制：原片段留在原处，拖出来的是副本。

    覆盖落位会裁/删被压住的片段，所以按轨恢复「对象 + start/dur/src_in/track」
    五元组；跨轨时副本自己的 `clip.track` 类型也要跟着回滚。
    """
    label = "复制片段"
    pairs: list = field(default_factory=list)   # [(track, before_rows, after_rows)]

    def _apply(self, which: int):
        for tr, before, after in self.pairs:
            rows = before if which == 0 else after
            tr.clips = [r[0] for r in rows]
            for c, s, d, si, kind in rows:
                c.start, c.dur, c.src_in, c.track = s, d, si, kind
            tr.clips.sort(key=lambda c: c.start)

    def do(self):
        self._apply(1)

    def undo(self):
        self._apply(0)


@dataclass
class OverwriteTrack(Command):
    """覆盖式落位：拖进来的片段压住谁，就把被压的部分裁掉/整段删掉。

    before/after 都是 [(clip, start, dur, src_in)] 的整轨快照 ——
    覆盖会就地改片段字段、还会新建切段对象，所以不能只存列表引用。
    """
    label = "覆盖剪辑"
    track: Track
    before: list = field(default_factory=list)
    after: list = field(default_factory=list)

    def _apply(self, rows):
        self.track.clips = [r[0] for r in rows]
        for c, s, d, si in rows:
            c.start, c.dur, c.src_in = s, d, si
        self.track.clips.sort(key=lambda c: c.start)

    def do(self):
        self._apply(self.after)

    def undo(self):
        self._apply(self.before)


@dataclass
class TrimClip(Command):
    """左/右边缘裁切：改变 start/dur（左缘同时改 src_in，保证画面对位）"""
    label = "裁切片段"
    track: Track
    clip: Clip
    before: tuple[int, int, int]   # start, dur, src_in
    after: tuple[int, int, int]
    linked: list = field(default_factory=list)   # [(track, clip, before_tuple)]

    def _apply(self, v):
        self.clip.start, self.clip.dur, self.clip.src_in = v
        self.track.clips.sort(key=lambda c: c.start)
        ds = int(v[0]) - int(self.before[0])
        dd = int(v[1]) - int(self.before[1])
        dsi = int(v[2]) - int(self.before[2])
        for tr, c, b in self.linked:
            c.start = max(0, int(b[0]) + ds)
            c.dur = max(1, int(b[1]) + dd)
            c.src_in = max(0, int(b[2]) + dsi)
            tr.clips.sort(key=lambda x: x.start)

    def do(self):
        self._apply(self.after)

    def undo(self):
        self._apply(self.before)


@dataclass
class SplitClip(Command):
    """刀片切分：后半段用 replace 复制前半段的全部属性（源文件/调色/音量/淡入淡出/滤镜/位置），
    只换 id、start、dur、src_in；切口硬切，原片尾淡出与转场跟随后半段。"""
    label = "切割片段"
    track: Track
    original: Clip
    at_frame: int = 0
    project: Project | None = None
    before_dur: int = 0
    before_xfade: str = ""
    before_xfd: int = 0
    before_fout: int = 0
    new_clip: Clip | None = None

    def _next_id(self) -> int:
        if self.project is not None:
            return max([c.id for c in self.project.all_clips()] + [0]) + 1
        return max([c.id for c in self.track.clips] + [0]) + 1

    def do(self):
        o = self.original
        left_dur = self.at_frame - o.start
        self.before_dur = o.dur
        self.before_xfade = o.xfade
        self.before_xfd = o.xfade_dur
        self.before_fout = o.fade_out
        self.new_clip = replace(
            o,
            id=(self.new_clip.id if self.new_clip else self._next_id()),
            start=self.at_frame,
            dur=self.before_dur - left_dur,
            src_in=o.src_in + left_dur,
            fade_in=0,                        # 切口处不该有淡入
        )
        o.dur = left_dur
        o.fade_out = 0                        # 原片尾淡出跟随后半段
        o.xfade = ""                          # 切口改成硬切，原转场由后半段保留
        o.xfade_dur = 0
        self.track.clips.append(self.new_clip)
        self.track.clips.sort(key=lambda c: c.start)

    def undo(self):
        if self.new_clip in self.track.clips:
            self.track.clips.remove(self.new_clip)
        self.original.dur = self.before_dur
        self.original.xfade = self.before_xfade
        self.original.xfade_dur = self.before_xfd
        self.original.fade_out = self.before_fout
        self.track.clips.sort(key=lambda c: c.start)


@dataclass
class DeleteClip(Command):
    label = "删除片段"
    track: Track
    clip: Clip
    index: int = 0

    def do(self):
        self.index = self.track.clips.index(self.clip)
        self.track.clips.remove(self.clip)

    def undo(self):
        self.track.clips.insert(self.index, self.clip)
        self.track.clips.sort(key=lambda c: c.start)


@dataclass
class RippleDelete(Command):
    """剪映式删除：片段拿掉后，同一条轨上位于它后面的片段整体前移填补。

    只对磁吸轨（主视频 / 人声）用；字幕、画中画、BGM 轨删完留空位，跟剪辑习惯一致。
    多条一起删时按"被删片段总时长"逐段扣减，撤销一次性还原。
    """
    label = "删除片段"
    track: Track
    clips: list = field(default_factory=list)
    ripple: bool = True
    shifts: list = field(default_factory=list)    # [(clip, 原 start)]
    removed: list = field(default_factory=list)   # [(原下标, clip)]

    def do(self):
        self.shifts, self.removed = [], []
        gone = sorted(self.clips, key=lambda c: c.start)
        for c in gone:
            if c in self.track.clips:
                self.removed.append((self.track.clips.index(c), c))
                self.track.clips.remove(c)
        if self.ripple:
            for c in self.track.clips:
                shift = sum(d.dur for d in gone if d.start <= c.start)
                if shift:
                    self.shifts.append((c, c.start))
                    c.start = max(0, c.start - shift)
        self.track.clips.sort(key=lambda c: c.start)
        n = len(gone)
        self.label = (f"删除 {n} 段（后面前移 {sum(d.dur for d in gone)} 帧）"
                      if self.ripple else f"删除 {n} 段")

    def undo(self):
        for c, st in self.shifts:
            c.start = st
        for idx, c in self.removed:
            self.track.clips.insert(min(idx, len(self.track.clips)), c)
        self.track.clips.sort(key=lambda c: c.start)
        self.shifts, self.removed = [], []


@dataclass
class InsertClip(Command):
    """从素材库拖/双击插入：新片段落在指定轨道与帧位。

    v0.4.5 起 UI 统一走 RippleInsert（会切开并顺延），这个类已无调用点，
    保留只为兼容历史脚本 / 旧工程回放，新代码不要再接。"""
    label = "插入片段"
    track: Track
    clip: Clip

    def do(self):
        self.track.clips.append(self.clip)
        self.track.clips.sort(key=lambda c: c.start)

    def undo(self):
        if self.clip in self.track.clips:
            self.track.clips.remove(self.clip)


@dataclass
class RippleInsert(Command):
    """剪映式插入：新片段落在 at，同轨 at 及之后的片段整体后推 dur 帧。

    at 正好落在某个片段中间时，先把那段一分为二：前半留在原处（切口硬切），
    后半顺延到新片段之后。只动这一条轨，别的轨与时间无关的东西都不动。
    """
    label = "插入片段"
    track: Track
    clip: Clip
    at: int
    project: Project | None = None
    follow: list = field(default_factory=list)          # 跟随顺延的轨（字幕）
    audio_follow: list = field(default_factory=list)    # 只看同源片段的轨（A1 人声）
    tail: Clip | None = None            # at 处被切开的后半段
    split_src: Clip | None = None       # 被切开的前半段（原对象）
    split_orig_dur: int = 0
    split_orig_xfade: str = ""
    split_orig_xfade_dur: int = 0
    split_orig_fade_out: int = 0
    moved: list = field(default_factory=list)   # [(clip, 原 start)]
    splits: list = field(default_factory=list)  # [(前半, 原 dur, 原 xfade, 原 xfade_dur, 原 fade_out, 后半)]
    follow_moved: list = field(default_factory=list)   # [(track, clip, 原 start)]
    follow_split: list = field(default_factory=list)   # [(track, 前半, 原 dur, 切出的后半)]
    audio_moved: list = field(default_factory=list)    # [(track, clip, 原 start)]
    audio_split: list = field(default_factory=list)    # [(track, 前半, 原 dur, 切出的后半)]
    audio_ids: list = field(default_factory=list)      # 参与跟随的人声片段 id（切分/顺延去重）
    mirror: Clip | None = None          # 顺带铺进人声轨的原声片段（视频自带音轨时）
    mirror_track: Track | None = None

    @staticmethod
    def _norm(src: str) -> str:
        """同源判断：统一大小写与绝对路径，避免同一个文件写成两种样子"""
        return os.path.normcase(os.path.abspath(src)) if src else ""
    scenes_before: list = field(default_factory=list)
    scenes_after: list = field(default_factory=list)

    def do(self):
        at, dur = self.at, max(1, int(self.clip.dur))
        self.clip.dur = dur                 # 0 帧片段会让时间轴出现零长块，兜到 1 帧
        # 同轨可能有多条重叠片段同时跨过 at：全部切开，不然没切的那条会盖在新片段上
        cuts = [c for c in self.track.clips if c.start < at < c.start + c.dur]
        self.moved = []
        self.splits = []
        self.tail = None
        self.split_src = None
        for cut in cuts:
            left = at - cut.start
            orig_dur = cut.dur
            o_xfade, o_xfd, o_fout = cut.xfade, cut.xfade_dur, cut.fade_out
            tail = replace(
                cut,
                id=max([c.id for c in self.track.clips] + [self.clip.id]) + 1,
                start=at, dur=orig_dur - left, src_in=cut.src_in + left,
                fade_in=0)                    # 切口处不该有淡入
            cut.dur = left
            cut.fade_out = 0                  # 原本的片尾淡出跟随后半段走
            cut.xfade = ""                    # 切口改成硬切；原转场由后半段保留
            cut.xfade_dur = 0
            self.track.clips.append(tail)
            self.splits.append((cut, orig_dur, o_xfade, o_xfd, o_fout, tail))
            if self.tail is None:             # 旧字段保留，指第一条被切的
                self.tail, self.split_src = tail, cut
                self.split_orig_dur = orig_dur
                self.split_orig_xfade = o_xfade
                self.split_orig_xfade_dur = o_xfd
                self.split_orig_fade_out = o_fout
        # at 及之后的片段（含刚切出的后半）整体后推
        for c in list(self.track.clips):
            if c is self.clip:
                continue
            if c.start >= at:
                self.moved.append((c, c.start))
                c.start += dur
        self.track.clips.append(self.clip)
        self.track.clips.sort(key=lambda c: c.start)
        # 字幕跟着画面走（音乐不跟）：跨插入点的字幕按切点切开（前半留原位），
        # 插入点之后的字幕（含刚切出的后半）同步后推。
        # 字幕文本是整句存在 Clip.name，后半沿用同一句，不做文本截断。
        self.follow_moved = []
        self.follow_split = []
        for ftr in self.follow:
            if ftr is self.track:
                continue
            for c in list(ftr.clips):
                if c.start < at < c.start + c.dur:
                    left = at - c.start
                    orig_dur = c.dur
                    nid = max([x.id for x in self.project.all_clips()] + [0]) + 1 \
                        if self.project is not None else c.id + 1000
                    tailc = replace(c, id=nid, start=at, dur=c.dur - left,
                                    fade_in=0)     # 切口处硬切，不该淡入
                    c.dur = left
                    c.fade_out = 0                  # 原片尾淡出跟随后半段
                    ftr.clips.append(tailc)
                    self.follow_split.append((ftr, c, orig_dur, tailc))
            for c in list(ftr.clips):
                if c.start >= at:
                    self.follow_moved.append((ftr, c, c.start))
                    c.start += dur
            ftr.clips.sort(key=lambda c: c.start)
        # A1 人声：只有和目标轨片段同源的声音才跟（视频自带原声跟、单独配的音不跟）
        self.audio_moved = []
        self.audio_split = []
        self.audio_ids = []
        srcs = {self._norm(x.src) for x in self.track.clips if x.src}
        for atr in self.audio_follow:
            if atr is self.track:
                continue
            same_src = [c for c in list(atr.clips)
                        if c.src and self._norm(c.src) in srcs]
            for c in same_src:
                if c.start < at < c.start + c.dur:
                    left = at - c.start
                    orig_dur = c.dur
                    nid = max([x.id for x in self.project.all_clips()] + [0]) + 1 \
                        if self.project is not None else c.id + 2000
                    tailc = replace(c, id=nid, start=at + dur, dur=c.dur - left,
                                    src_in=c.src_in + left, fade_in=0)
                    c.dur = left
                    c.fade_out = 0            # 切口处硬切，原片尾淡出跟随后半段
                    atr.clips.append(tailc)
                    self.audio_split.append((atr, c, orig_dur, tailc))
                    self.audio_ids.append(c.id)
            for c in same_src:
                if c.start >= at:
                    self.audio_moved.append((atr, c, c.start))
                    self.audio_ids.append(c.id)
                    c.start += dur
            atr.clips.sort(key=lambda c: c.start)
        if self.project is not None:
            self.scenes_before = list(self.project.scenes)
            self.scenes_after = ([s for s in self.scenes_before if s < at]
                                 + [s + dur for s in self.scenes_before if s >= at])
            self.project.scenes = list(self.scenes_after)
        # 视频自带音轨：顺手把原声铺到人声轨（剪映里音画是一体的，导出才不会是默片）
        if self.mirror is not None and self.mirror_track is not None:
            self.mirror.start = at
            self.mirror_track.clips.append(self.mirror)
            self.mirror_track.clips.sort(key=lambda c: c.start)
        # 撤销栈里别全是"插入片段"：带上跟随条数，堆几步也分得清哪步动了字幕
        n_sub = len(self.follow_moved) + len(self.follow_split)
        n_voice = len(set(self.audio_ids))
        bits = [b for b in (f"字幕 {n_sub} 条跟随" if n_sub else "",
                            f"人声 {n_voice} 条跟随" if n_voice else "") if b]
        self.label = "插入片段（" + " · ".join(bits) + "）" if bits else "插入片段"

    def undo(self):
        if self.mirror is not None and self.mirror_track is not None \
                and self.mirror in self.mirror_track.clips:
            self.mirror_track.clips.remove(self.mirror)
        if self.clip in self.track.clips:
            self.track.clips.remove(self.clip)
        for c, old in self.moved:
            c.start = old
        for cut, orig_dur, o_xfade, o_xfd, o_fout, tail in self.splits:
            if tail in self.track.clips:
                self.track.clips.remove(tail)
            cut.dur = orig_dur
            cut.xfade = o_xfade
            cut.xfade_dur = o_xfd
            cut.fade_out = o_fout
        self.track.clips.sort(key=lambda c: c.start)
        for ftr, c, old in self.follow_moved:
            c.start = old
        for ftr, c, orig_dur, tailc in self.follow_split:
            if tailc in ftr.clips:
                ftr.clips.remove(tailc)
            c.dur = orig_dur
        for ftr in self.follow:
            ftr.clips.sort(key=lambda c: c.start)
        for atr, c, old in self.audio_moved:
            c.start = old
        for atr, c, orig_dur, tailc in self.audio_split:
            if tailc in atr.clips:
                atr.clips.remove(tailc)
            c.dur = orig_dur
        for atr in self.audio_follow:
            atr.clips.sort(key=lambda c: c.start)
        if self.project is not None:
            self.project.scenes = list(self.scenes_before)


@dataclass
class SetXY(Command):
    """画布拖拽：x/y 一次改两层，整段拖动只压一条"""
    label = "移动画面"
    clip: Clip
    before: tuple[int, int]
    after: tuple[int, int]

    def do(self):
        self.clip.x, self.clip.y = self.after

    def undo(self):
        self.clip.x, self.clip.y = self.before


@dataclass
class SetSpeed(Command):
    """变速：常量 speed 与 5 点曲线一次改，撤销回整份快照

    v0.7.86：控制点横坐标（`speed_pos`）一起进同一条命令。
    """
    label = "变速"
    clip: Clip
    before_speed: float
    before_pts: list
    after_speed: float
    after_pts: list
    before_pos: list = field(default_factory=list)
    after_pos: list = field(default_factory=list)

    def do(self):
        self.clip.speed = float(self.after_speed)
        self.clip.speed_pts = list(self.after_pts or [])
        self.clip.speed_pos = list(self.after_pos or [])

    def undo(self):
        self.clip.speed = float(self.before_speed)
        self.clip.speed_pts = list(self.before_pts or [])
        self.clip.speed_pos = list(self.before_pos or [])


@dataclass
class SetChroma(Command):
    """色度键（绿幕）：整份参数字典快照，开关 / 改色 / 调阈值都一步撤销。"""
    label = "色度键"
    clip: Clip
    before: dict | None
    after: dict | None

    def do(self):
        self.clip.chroma = copy.deepcopy(self.after)

    def undo(self):
        self.clip.chroma = copy.deepcopy(self.before)


@dataclass
class SetSticker(Command):
    """贴纸 / 基础图形：参数与渲染出来的 PNG 一起快照。

    改形状 / 换色都会重新画一张图，undo 必须把 src 也换回去，
    否则参数回退了、画面上还是新图。
    """
    label = "贴纸"
    clip: Clip
    before: dict | None
    after: dict | None
    before_src: str = ""
    after_src: str = ""

    def do(self):
        self.clip.sticker = copy.deepcopy(self.after)
        self.clip.src = self.after_src

    def undo(self):
        self.clip.sticker = copy.deepcopy(self.before)
        self.clip.src = self.before_src


@dataclass
class BatchCommand(Command):
    """一组命令当成一步：多选批量改花字 / 贴纸时，N 段必须一次撤销。

    do 按顺序执行，undo 逆序回退（后面的命令可能依赖前面的状态）。
    任一子命令抛错就中止并把已执行的撤回去，不留半改的工程。
    """
    label: str = "批量修改"
    cmds: list = field(default_factory=list)

    def do(self):
        done = []
        try:
            for c in self.cmds:
                c.do()
                done.append(c)
        except Exception:
            for c in reversed(done):
                try:
                    c.undo()
                except Exception:      # noqa: BLE001
                    pass
            raise

    def undo(self):
        for c in reversed(self.cmds):
            c.undo()

    def redo(self):
        self.do()


_PROJ_SCALARS = ("name", "fps", "canvas_w", "canvas_h", "bg_fill", "bg_color",
                 "bg_blur", "master_db", "caption", "proxy_height", "proxy_crf")


def snap_project(project) -> dict:
    """整工程快照（给 AI 接口的批量撤销用）。

    只存"能被 ops 改到"的东西：各条时间线的轨道与片段、画布/背景、主音量、
    字幕样式、入出点/标记/场景。素材库与撤销栈不进快照 —— 它们不在工程对象里，
    也不该被一次 Ctrl+Z 抹掉。
    """
    import copy as _copy
    try:
        project.sync_sequence()             # 让当前线的改动先落进所属序列
    except Exception:                        # noqa: BLE001 —— 老工程没有 sequences
        pass
    snap = {"scalars": {k: _copy.deepcopy(getattr(project, k, None))
                        for k in _PROJ_SCALARS},
            "sequences": _copy.deepcopy(list(getattr(project, "sequences", []) or [])),
            "seq_index": int(getattr(project, "seq_index", 0) or 0),
            "mark_in": int(getattr(project, "mark_in", 0) or 0),
            "mark_out": int(getattr(project, "mark_out", 0) or 0),
            "markers": [dict(m) for m in (getattr(project, "markers", []) or [])],
            "scenes": [int(f) for f in (getattr(project, "scenes", []) or [])]}
    return snap


def restore_from_snapshot(project, snap: dict) -> None:
    """把 `snap_project()` 的快照盖回工程对象（就地改字段，别换对象）。

    名字刻意不叫 `restore_project`：本文件顶部 `from .fps import restore_project`
    是帧率折算那套快照格式，同名会把那一个顶掉 —— `SetProjectFps.undo()`
    会拿这份格式去还原 fps 快照，静默失效（v0.8.43 首跑被 _smoke_fps 抓到）。
    """
    import copy as _copy
    if not snap:
        return
    for k, v in (snap.get("scalars") or {}).items():
        try:
            setattr(project, k, _copy.deepcopy(v))
        except Exception:                    # noqa: BLE001
            pass
    seqs = _copy.deepcopy(list(snap.get("sequences") or []))
    idx = int(snap.get("seq_index", 0) or 0)
    if seqs:
        idx = max(0, min(idx, len(seqs) - 1))
        project.sequences = seqs
        project.seq_index = idx
        cur = seqs[idx]
        project.tracks[:] = cur.tracks        # 就地替换：保住 project.tracks 的列表身份
        cur.tracks = project.tracks
    project.mark_in = int(snap.get("mark_in", 0) or 0)
    project.mark_out = int(snap.get("mark_out", 0) or 0)
    project.markers = [dict(m) for m in (snap.get("markers") or [])]
    project.scenes = [int(f) for f in (snap.get("scenes") or [])]
    project.selection = []


@dataclass
class RestoreProject(Command):
    """v0.8.43 整工程快照式撤销：AI 接口一批 ops 直接改内存工程时用。

    为什么不用一条条 Command：接口的 ops 有 9 种、还会互相牵连（ripple 顶开、
    静音重排），逐条造逆命令既啰嗦又容易漏。改成「改之前/改之后各存一份快照」，
    撤销就是把工程字段整份换回去 —— 时间轴、画布、标记点、字幕样式一起回退，
    Ctrl+Z 一次就回到 AI 动手前的样子。就地换字段（tracks[:] = …）保住对象身份，
    时间轴里缓存的引用不会失效。
    """
    label: str = "AI 批量修改"
    project: object = None
    before: dict = field(default_factory=dict)
    after: dict = field(default_factory=dict)

    def do(self):
        restore_from_snapshot(self.project, self.after)

    def undo(self):
        restore_from_snapshot(self.project, self.before)

    def redo(self):
        self.do()


@dataclass
class SetWordArtAnim(Command):
    """花字出入场动画：关键帧与花字参数（anim_in / anim_out / anim_dur / anim_kf）一起快照。

    动画是"生成关键帧"实现的，撤销必须把 kf 整份换回去，并把 spec 里的记录回退，
    否则下一次重设会按错误的旧点去删。
    """
    label = "花字动画"
    clip: Clip
    before_kf: dict
    after_kf: dict
    before_spec: dict | None
    after_spec: dict | None

    def do(self):
        self.clip.kf = copy.deepcopy(self.after_kf)
        self.clip.sticker = copy.deepcopy(self.after_spec)

    def undo(self):
        self.clip.kf = copy.deepcopy(self.before_kf)
        self.clip.sticker = copy.deepcopy(self.before_spec)


@dataclass
class SetMatte(Command):
    """智能抠像缓存：整份 matte 快照，生成/移除都一步撤销。"""
    label = "智能抠像"
    clip: Clip
    before: dict | None
    after: dict | None
    before_interp: bool = False
    after_interp: bool = False

    def do(self):
        self.clip.matte = copy.deepcopy(self.after)
        self.clip.interp = bool(self.after_interp)

    def undo(self):
        self.clip.matte = copy.deepcopy(self.before)
        self.clip.interp = bool(self.before_interp)


@dataclass
class SetInterp(Command):
    """补帧开关（导出 50/60fps 时生效）。"""
    label = "补帧"
    clip: Clip
    before: bool
    after: bool

    def do(self):
        self.clip.interp = bool(self.after)

    def undo(self):
        self.clip.interp = bool(self.before)


@dataclass
class SetTrackPath(Command):
    """跟踪结果：一次替换 x/y 关键帧整份快照（含起始帧之前保留的点）。"""
    label = "跟踪路径"
    clip: Clip
    before: dict
    after: dict

    def do(self):
        self.clip.kf = copy.deepcopy(self.after)

    def undo(self):
        self.clip.kf = copy.deepcopy(self.before)


@dataclass
class SetParam(Command):
    """检查器改单个参数：拖动中只改模型，松手才压这一条"""
    label = "调整参数"
    clip: Clip
    attr: str
    before: float
    after: float

    def do(self):
        setattr(self.clip, self.attr, self.after)

    def undo(self):
        setattr(self.clip, self.attr, self.before)


@dataclass
class SetClipAttr(Command):
    """v0.7.65 片段级的整值属性：源文件 / 名字 / 编组 / 层级 / 停用 / 链接。

    这几个都是"一次换一个值"而不是拖动连续量，所以存前后值就够，
    不需要像 SetParam 那样区分拖动中 / 松手。类型保持原样（str / int / bool）。
    """
    label = "修改片段"
    clip: Clip
    attr: str
    before: object = None
    after: object = None

    def do(self):
        setattr(self.clip, self.attr, self.after)

    def undo(self):
        setattr(self.clip, self.attr, self.before)


@dataclass
class ApplyStylePreset(Command):
    """v0.7.27：把一条外观预设写到片段；整份前后快照一条撤销。"""
    label = "应用外观预设"
    clip: Clip
    before: dict = field(default_factory=dict)
    after: dict = field(default_factory=dict)

    def do(self):
        from .style_presets import apply_style
        apply_style(self.clip, self.after)

    def undo(self):
        from .style_presets import apply_style
        apply_style(self.clip, self.before)


@dataclass
class ApplyClipAttrs(Command):
    """v0.7.40 粘贴属性：调色/LUT/特效/混合/变速/音量整份前后快照，一条撤销。"""
    label = "粘贴属性"
    clip: Clip
    before: dict = field(default_factory=dict)
    after: dict = field(default_factory=dict)

    def do(self):
        from .style_presets import apply_attrs
        apply_attrs(self.clip, self.after)

    def undo(self):
        from .style_presets import apply_attrs
        apply_attrs(self.clip, self.before)


@dataclass
class SetCompoundInner(Command):
    """v0.7.28：内层时间轴保存 → 父片段换新 baked + 清单；一条撤销回旧版。

    父片段时长跟内层总时长走。这里不动同轨后续片段：复合片段被改短会留空，
    改长可能压到后面，留给用户明确看到后自己挪，避免偷偷 ripple 打乱多轨同步。
    """
    label = "编辑复合片段"
    clip: Clip
    before: dict = field(default_factory=dict)
    after: dict = field(default_factory=dict)

    def _apply(self, st: dict):
        self.clip.src = str(st.get("src") or "")
        self.clip.dur = max(1, int(st.get("dur") or 1))
        self.clip.compound = st.get("compound")
        raw = self.clip.compound or {}
        rng = list(raw.get("range") or [])
        if len(rng) == 2:
            rng[1] = int(rng[0]) + self.clip.dur
            raw["range"] = rng

    def do(self):
        self._apply(self.after)

    def undo(self):
        self._apply(self.before)


@dataclass
class SetName(Command):
    """改片段名（字幕轨的 name 就是台词文本），可撤销"""
    label = "修改文本"
    clip: Clip
    before: str
    after: str

    def do(self):
        self.clip.name = self.after

    def undo(self):
        self.clip.name = self.before


@dataclass
class SetFlag(Command):
    """片段上的布尔开关（倒放 / 定格 / 水平镜像 / 垂直镜像）"""
    label = "切换开关"
    clip: Clip
    attr: str
    before: bool
    after: bool

    def do(self):
        setattr(self.clip, self.attr, bool(self.after))

    def undo(self):
        setattr(self.clip, self.attr, bool(self.before))


@dataclass
class SetMask(Command):
    """蒙版参数（形状 / 位置 / 尺寸 / 羽化 / 反转）：整份快照，撤销整体换回"""
    label = "蒙版"
    clip: Clip
    before: dict | None
    after: dict | None

    def do(self):
        self.clip.mask = dict(self.after) if self.after else None

    def undo(self):
        self.clip.mask = dict(self.before) if self.before else None


@dataclass
class SetMaskShape(Command):
    """v0.7.75 形状关键帧：蒙版整份 + kf 里 mask_shape 的帧表一起换（撤销要两边都回）"""
    label = "形状关键帧"
    clip: Clip
    before_mask: dict | None
    after_mask: dict | None
    before_kf: list
    after_kf: list

    def _set_kf(self, frames):
        kf = dict(self.clip.kf or {})
        if frames:
            kf["mask_shape"] = [(int(f), 0.0) for f in frames]
        else:
            kf.pop("mask_shape", None)
        self.clip.kf = kf

    def do(self):
        self.clip.mask = dict(self.after_mask) if self.after_mask else None
        self._set_kf(self.after_kf)

    def undo(self):
        self.clip.mask = dict(self.before_mask) if self.before_mask else None
        self._set_kf(self.before_kf)


@dataclass
class SetHsl7(Command):
    """七色分通道 HSL：整份快照（只含非零通道），撤销整体换回"""
    label = "分通道调色"
    clip: Clip
    before: dict | None
    after: dict | None

    def do(self):
        self.clip.hsl7 = dict(self.after) if self.after else None

    def undo(self):
        self.clip.hsl7 = dict(self.before) if self.before else None


@dataclass
class SetWheels(Command):
    """三路色轮：整份快照（只含非零轮子），撤销整体换回"""
    label = "色轮"
    clip: Clip
    before: dict | None
    after: dict | None

    def do(self):
        self.clip.wheels = dict(self.after) if self.after else None

    def undo(self):
        self.clip.wheels = dict(self.before) if self.before else None


@dataclass
class SetCurves(Command):
    """四点曲线：整份快照（只含偏离直线的通道），撤销整体换回"""
    label = "曲线"
    clip: Clip
    before: dict | None
    after: dict | None

    def do(self):
        self.clip.curves = dict(self.after) if self.after else None

    def undo(self):
        self.clip.curves = dict(self.before) if self.before else None


@dataclass
class SetHueSat(Command):
    """v0.7.60 色相饱和度曲线：整份快照（只含偏离中线的曲线），撤销整体换回"""
    label = "色相饱和度曲线"
    clip: Clip
    before: dict | None
    after: dict | None

    def do(self):
        self.clip.huesat = dict(self.after) if self.after else None

    def undo(self):
        self.clip.huesat = dict(self.before) if self.before else None


@dataclass
class SetCrop(Command):
    """画面裁剪矩形（归一化 x/y/w/h）：整份快照，撤销整体换回"""
    label = "画面裁剪"
    clip: Clip
    before: dict | None
    after: dict | None

    def do(self):
        self.clip.crop = dict(self.after) if self.after else None

    def undo(self):
        self.clip.crop = dict(self.before) if self.before else None


@dataclass
class SetClipText(Command):
    """单条字幕 / 文字的样式快照（字号 / 字色 / 描边 / 字体 / 粗斜下划线 / 阴影 / 字距 / 对齐）

    注意与下面的 SetTextStyle（文字模板改 scale+y）区分，两者字段含义不同。
    """
    label = "字幕样式"
    clip: Clip
    before: dict | None
    after: dict | None

    def do(self):
        self.clip.text = dict(self.after) if self.after else {}

    def undo(self):
        self.clip.text = dict(self.before) if self.before else {}


@dataclass
class SetTrackFlag(Command):
    """轨道头开关（隐藏 / 静音 / 锁定）"""
    label = "切换轨道"
    track: Track
    attr: str
    before: bool
    after: bool

    def do(self):
        setattr(self.track, self.attr, bool(self.after))

    def undo(self):
        setattr(self.track, self.attr, bool(self.before))


@dataclass
class SetEase(Command):
    """关键帧缓动模式（整条曲线）：linear / in / out / inout"""
    label = "关键帧缓动"
    clip: Clip
    before: str = "linear"
    after: str = "linear"

    def do(self):
        self.clip.kf_ease = str(self.after or "linear")

    def undo(self):
        self.clip.kf_ease = str(self.before or "linear")


@dataclass
class SetKeyframe(Command):
    """关键帧增删：存该属性整条曲线的前后快照，撤销就是整体换回。

    不存单个点是因为"同帧覆盖 / 删点后排序"都会改变列表结构，
    单点级别的 inverse 容易错位；曲线通常只有十几个点，整条存代价很低。
    """
    label = "关键帧"
    clip: Clip
    prop: str
    before: list | None
    after: list | None

    def _apply(self, rows):
        kf = dict(self.clip.kf or {})
        if rows:
            # v0.7.78：LUT 类参数的值是整份字典（曲线 / 色轮 / HSL / 色相饱和度），
            # 不能 float() 强转；数值仍按 float 存，保持旧行为
            kf[self.prop] = [(int(f), float(v) if isinstance(v, (int, float))
                              and not isinstance(v, bool) else dict(v) if isinstance(v, dict) else v)
                             for f, v in rows]
        else:
            kf.pop(self.prop, None)
        self.clip.kf = kf

    def do(self):
        self._apply(self.after)

    def undo(self):
        self._apply(self.before)


@dataclass
class SetTextAttrs(Command):
    """手动文字片段的单条样式（字号 / 字色 / 描边 / 对齐），存在 Clip.text"""
    label = "文字样式"
    clip: Clip
    before: dict
    after: dict

    def do(self):
        self.clip.text = dict(self.after or {})

    def undo(self):
        self.clip.text = dict(self.before or {})


@dataclass
class DetachAudio(Command):
    """音频分离：把视频片段的原声摘成一条独立音频片段（剪映的「音频分离」）。

    本工程的视频片段本来就不混音（只有 voice/bgm 轨进音频链），
    所以这里等于"把原声搬进 A 轨让它出声"；撤销就是把新片段摘掉。
    """
    label = "音频分离"
    track: Track
    clip: Clip
    index: int = -1

    def do(self):
        if self.clip not in self.track.clips:
            self.track.clips.append(self.clip)
            self.track.clips.sort(key=lambda c: c.start)
            self.index = self.track.clips.index(self.clip)

    def undo(self):
        if self.clip in self.track.clips:
            self.track.clips.remove(self.clip)


@dataclass
class AddAudioClip(Command):
    """文本朗读：把合成好的一条 wav 落到音频轨。

    与 DetachAudio 的差别只在语义（撤销历史里显示「文本朗读」而不是「音频分离」），
    入轨规则一致：按起点排序插进去，撤销就摘掉。
    """
    label = "文本朗读"
    track: Track
    clip: Clip

    def do(self):
        if self.clip not in self.track.clips:
            self.track.clips.append(self.clip)
            self.track.clips.sort(key=lambda c: c.start)

    def undo(self):
        if self.clip in self.track.clips:
            self.track.clips.remove(self.clip)


@dataclass
class SetBlend(Command):
    """混合模式（V2 叠层的 Clip.blend），撤销只回滚这一个字符串。"""
    label = "混合模式"
    clip: Clip
    before: str
    after: str

    def do(self):
        self.clip.blend = self.after

    def undo(self):
        self.clip.blend = self.before


@dataclass
class SetLut(Command):
    """给画面片段挂 / 换 / 清 LUT（.cube），clip.lut + lut_mix 一起记。"""
    label = "LUT 调色"
    clip: Clip
    before: str
    after: str
    before_mix: float = 1.0
    after_mix: float = 1.0

    def do(self):
        self.clip.lut = self.after
        self.clip.lut_mix = self.after_mix

    def undo(self):
        self.clip.lut = self.before
        self.clip.lut_mix = self.before_mix


@dataclass
class SetFxStack(Command):
    """叠加特效列表（不含主特效 fx）：整份快照撤销"""
    label = "特效叠加"
    clip: Clip
    before: list = field(default_factory=list)
    after: list = field(default_factory=list)

    def do(self):
        self.clip.fx_stack = [str(x) for x in (self.after or []) if x]

    def undo(self):
        self.clip.fx_stack = [str(x) for x in (self.before or []) if x]


@dataclass
class SetFx(Command):
    """给画面片段套 / 换 / 清一段特效（Clip.fx），撤销只回滚这一个字段。"""
    label = "设置特效"
    clip: Clip
    before: str
    after: str

    def do(self):
        self.clip.fx = self.after

    def undo(self):
        self.clip.fx = self.before


@dataclass
class SetTextStyle(Command):
    """文字模板：一次改字号(scale)+位置(y)，撤销算一条，不拆成两条命令"""
    label = "套用文字模板"
    clip: Clip
    before: tuple
    after: tuple

    def do(self):
        self.clip.scale, self.clip.y = self.after

    def undo(self):
        self.clip.scale, self.clip.y = self.before


@dataclass
class ReplaceTrackClips(Command):
    """AI 改写整条轨（字幕整轨替换 / 去水词切分）：撤销恢复原片段列表。

    片段对象本身保留引用，撤销后 id、参数、来源都在，不会丢东西。
    """
    label = "AI 改写轨道"
    track: Track
    before: list = field(default_factory=list)
    after: list = field(default_factory=list)

    def do(self):
        self.track.clips = list(self.after)
        self.track.clips.sort(key=lambda c: c.start)

    def undo(self):
        self.track.clips = list(self.before)
        self.track.clips.sort(key=lambda c: c.start)


@dataclass
class ApplyEdits(Command):
    """多条轨一次性改写（去水词整轴收缩用）：一条命令撤销全部轨道。

    `pairs` = [(track, before_list, after_list), ...]，按轨整体替换。
    `project` 可选，给了就一并改 scenes（场景切分切完顺手清掉旧打点）。
    """
    label = "AI 整轴改写"
    pairs: list = field(default_factory=list)
    project: Project | None = None
    scenes_before: list = field(default_factory=list)
    scenes_after: list = field(default_factory=list)

    def do(self):
        for tr, _b, after in self.pairs:
            tr.clips = list(after)
            tr.clips.sort(key=lambda c: c.start)
        if self.project is not None:
            self.project.scenes = list(self.scenes_after)

    def undo(self):
        for tr, before, _a in self.pairs:
            tr.clips = list(before)
            tr.clips.sort(key=lambda c: c.start)
        if self.project is not None:
            self.project.scenes = list(self.scenes_before)


@dataclass
class SetScenes(Command):
    """场景切分打点（Project.scenes：时间轴帧号列表）"""
    label = "场景打点"
    project: Project
    before: list = field(default_factory=list)
    after: list = field(default_factory=list)

    def do(self):
        self.project.scenes = list(self.after)

    def undo(self):
        self.project.scenes = list(self.before)


@dataclass
class SetTransition(Command):
    """片段尾与「同轨下一段」之间加 / 改 / 清转场。

    交叉溶解的实现方式：本段尾部 dur 帧淡出、下一段提前 dur 帧入点并淡入，
    所以整条时间线缩短 dur 帧 —— 所有起点 >= 下一段当前起点的片段一起前移。
    `moved` 逐条记下前后起点，撤销时原样还原。
    """
    label = "设置转场"
    clip: Clip
    before: tuple = ("", 0)          # (kind, frames)
    after: tuple = ("", 0)
    moved: list = field(default_factory=list)   # [(clip, before_start, after_start)]

    def do(self):
        self.clip.xfade, self.clip.xfade_dur = self.after
        for c, _b, a in self.moved:
            c.start = a

    def undo(self):
        self.clip.xfade, self.clip.xfade_dur = self.before
        for c, b, _a in self.moved:
            c.start = b


def next_clip(track: Track, clip: Clip) -> Clip | None:
    """同轨上紧跟在 clip 后面的那一段"""
    cand = [c for c in track.clips if c.id != clip.id and c.start > clip.start]
    return min(cand, key=lambda c: c.start) if cand else None


def plan_transition(project: Project, track: Track, clip: Clip,
                    kind: str, dur: int):
    """算出加转场要动谁，返回 (SetTransition | None, 失败原因)。"""
    nxt = next_clip(track, clip)
    if nxt is None:
        return None, "这一段后面没有相邻片段，无法加转场"
    cur = clip.xfade_dur if clip.xfade else 0
    gap = nxt.start - clip.end
    if gap != -cur:
        return None, f"两段之间有 {gap + cur:+d} 帧空隙，先让它们贴齐再加转场"

    dur = max(0, int(dur))
    if dur > 0:
        if kind not in XFADE_NAMES:
            return None, "未知转场类型"
        if dur > min(clip.dur, nxt.dur):
            return None, f"转场不能长于任一段（最长 {min(clip.dur, nxt.dur)} 帧）"

    shift = dur - cur                      # 正数：再往前挤 dur-cur 帧
    moved = [(c, c.start, c.start - shift)
             for c in project.all_clips() if c.start >= nxt.start]
    before = (clip.xfade, cur)
    after = ((kind, dur) if dur > 0 else ("", 0))
    return SetTransition(clip=clip, before=before, after=after, moved=moved), ""


def max_id(track: Track) -> int:
    return max([c.id for c in track.clips] + [0])


@dataclass
class Group(Command):
    """把一串命令打包成一步撤销（粘贴多段、批量移动这类）。

    do 顺序执行，undo 逆序回滚——和事务一样，中间不对外暴露。
    """
    label: str = "批量操作"
    cmds: list = field(default_factory=list)

    def do(self):
        for c in self.cmds:
            c.do()

    def undo(self):
        for c in reversed(self.cmds):
            c.undo()


@dataclass
class SetMarkers(Command):
    """手动标记点整份快照：加 / 删 / 改名 / 拖动都压这一条，撤销回到改前列表"""
    label = "标记点"
    project: Project
    before: list
    after: list
    # v0.7.61 自动踩点要自己的撤销标签；留空仍叫「标记点」，不动老行为
    tag: str = ""

    def __post_init__(self):
        if self.tag:
            self.label = self.tag

    def _apply(self, data: list):
        self.project.markers = copy.deepcopy(data)

    def do(self):
        self._apply(self.after)

    def undo(self):
        self._apply(self.before)


@dataclass
class SetProjectAttr(Command):
    """v0.7.40 工程级单参数（主音量这类）：一条撤销。"""
    label = "工程参数"
    project: Project
    attr: str = ""
    before: object = None
    after: object = None

    def do(self):
        setattr(self.project, self.attr, self.after)

    def undo(self):
        setattr(self.project, self.attr, self.before)


@dataclass
class SetProjectFps(Command):
    """工程帧率切换：按秒等长折算所有帧号，整份工程一次撤销。

    do 每次都从当前状态拍 before，再 conform；undo 直接回快照，因此反复
    撤销/重做不会因为二次折算累积误差（0.5 帧被 round 两次）。
    """
    label = "工程帧率"
    project: Project
    fps: int
    _before: dict = field(init=False, default_factory=dict)
    _after: dict = field(init=False, default_factory=dict)

    def do(self):
        self._before = snapshot_project(self.project)
        conform_project_fps(self.project, self.fps)
        self._after = snapshot_project(self.project)

    def undo(self):
        if self._before:
            restore_project(self.project, self._before)

    def redo(self):
        if self._after:
            restore_project(self.project, self._after)


class UndoStack:
    """线性撤销栈；不做分支。深度来自 config.json `undo_depth`（默认 200），夹到 20–5000。"""

    def __init__(self, depth: int = 200):
        self.depth = depth
        self._undo: list[Command] = []
        self._redo: list[Command] = []
        self.changed = None   # callable，栈变化时回调

    def push(self, cmd: Command, execute: bool = True):
        if execute:
            cmd.do()
        self._undo.append(cmd)
        if len(self._undo) > self.depth:
            self._undo.pop(0)
        self._redo.clear()
        self._notify()

    def undo(self) -> bool:
        if not self._undo:
            return False
        cmd = self._undo.pop()
        cmd.undo()
        self._redo.append(cmd)
        self._notify()
        return True

    def redo(self) -> bool:
        if not self._redo:
            return False
        cmd = self._redo.pop()
        cmd.do()
        self._undo.append(cmd)
        self._notify()
        return True

    @property
    def can_undo(self) -> bool:
        return bool(self._undo)

    @property
    def can_redo(self) -> bool:
        return bool(self._redo)

    def _notify(self):
        if self.changed:
            self.changed()


