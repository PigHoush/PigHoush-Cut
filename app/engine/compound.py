"""P2 #25 复合片段：把跨轨选段收成一个预渲染父片段。

不递归改合成器：选中区间先按现有合成链渲成一条 mp4，再作为普通片段放回
时间轴。这样父片段能正常拖动/裁切/加特效/导出，代价是创建后内层不可直接改，
需要「解组 → 改 → 再复合」。
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, field

from PySide6.QtCore import QThread, Signal

from ..model.project import Clip, Project, Track


@dataclass
class CompoundSpec:
    start: int
    end: int
    parent_track: Track
    inner: list = field(default_factory=list)       # [(原 Track, 原 Clip)]
    clips: list = field(default_factory=list)       # 相对 0 的深拷贝
    tags: list = field(default_factory=list)        # 与 clips 同序的轨道 tag
    tracks: list = field(default_factory=list)      # [{"tag","name","kind"}]
    project: Project | None = None
    name: str = ""

    @property
    def dur(self) -> int:
        return max(1, self.end - self.start)

    def compound_dict(self) -> dict:
        return {
            "range": [int(self.start), int(self.end)],
            "tracks": [dict(t) for t in self.tracks],
            "clip_tags": list(self.tags),
            "clips": self.clips,
        }


def build_spec(project: Project, ids, name: str = "") -> CompoundSpec | None:
    """选中片段（可跨轨）→ 可渲染规格；没有画面片段返回 None。"""
    chosen = [c for c in project.all_clips() if c.id in set(ids)]
    picture = [c for c in chosen if c.track in ("video", "overlay")]
    if not chosen or not picture:
        return None
    start = min(c.start for c in chosen)
    end = max(c.end for c in chosen)
    if end <= start:
        return None

    # 父片段优先落主视频轨；只有画中画时留画中画（保持叠层语义）
    parent_tr = project.track_of(picture[0])
    if any(c.track == "video" for c in picture):
        parent_tr = project.track_of(next(c for c in picture if c.track == "video"))

    used_tracks = []
    for tr in project.tracks:
        if any(c in tr.clips for c in chosen):
            used_tracks.append(tr)

    spec = CompoundSpec(start=start, end=end, parent_track=parent_tr,
                        inner=[(project.track_of(c), c) for c in chosen],
                        name=name or f"复合片段 · {len(chosen)} 段")
    for tr in used_tracks:
        spec.tracks.append({"tag": tr.tag, "name": tr.name, "kind": tr.kind})

    sub = Project(fps=project.fps, name=spec.name, caption=dict(project.caption or {}))
    made: dict[str, Track] = {}
    for tr in used_tracks:
        nt = Track(kind=tr.kind, name=tr.name, tag=tr.tag,
                   locked=False, hidden=bool(tr.hidden), muted=bool(tr.muted),
                   height=tr.height)
        made[tr.tag] = nt
        sub.tracks.append(nt)
    for tr in used_tracks:
        for c in tr.clips:
            if c not in chosen:
                continue
            rc = copy.deepcopy(c)
            rc.start = max(0, int(c.start - start))
            rc.track = tr.kind
            spec.clips.append(rc)
            spec.tags.append(tr.tag)
            made[tr.tag].clips.append(rc)
    for nt in sub.tracks:
        nt.clips.sort(key=lambda c: c.start)
    # 内层片段清单按时间排序（轨序仍原样保留，合成层级由 track kind 决定）
    pairs = sorted(zip(spec.clips, spec.tags), key=lambda x: x[0].start)
    spec.clips = [p[0] for p in pairs]
    spec.tags = [p[1] for p in pairs]
    spec.project = sub
    return spec


def inner_project(clip: Clip, fps: int = 25) -> Project | None:
    """父片段里的 compound 清单 → 可在独立时间轴编辑的内层工程。

    v0.7.28：复合片段不再是「只能解组」的黑盒，双击父片段直接用这个工程
    进入内层编辑器。清单里保存的是相对 0 帧的深拷贝，这里只补轨道容器。
    """
    raw = getattr(clip, "compound", None) or {}
    rows = list(raw.get("clips") or [])
    if not rows:
        return None
    p = Project(fps=int(fps or 25), name=f"{clip.name or '复合片段'} · 内层")
    tracks = list(raw.get("tracks") or [])
    tags = list(raw.get("clip_tags") or [])
    made: dict[str, Track] = {}
    for i, t in enumerate(tracks):
        if not isinstance(t, dict):
            continue
        kind = str(t.get("kind") or "video")
        tag = str(t.get("tag") or f"V{i + 1}")
        nt = Track(kind=kind, name=str(t.get("name") or tag), tag=tag, height=70)
        made[tag] = nt
        p.tracks.append(nt)
    for i, c in enumerate(rows):
        if not isinstance(c, Clip):
            continue
        c = copy.deepcopy(c)
        tag = tags[i] if i < len(tags) else ""
        tr = made.get(tag)
        if tr is None:
            # 清单缺轨道时按片段 track 兜底新建，绝不静默丢片段
            kind = c.track if c.track in ("video", "overlay", "audio") else "video"
            tr = next((x for x in p.tracks if x.kind == kind), None)
            if tr is None:
                tr = Track(kind=kind, name=f"{kind.upper()}1", tag=f"{kind[0].upper()}1")
                p.tracks.append(tr)
                made[tr.tag] = tr
        c.start = max(0, int(c.start))
        c.track = tr.kind
        tr.clips.append(c)
    for tr in p.tracks:
        tr.clips.sort(key=lambda x: x.start)
    if not any(tr.clips for tr in p.tracks):
        return None
    return p


def capture_inner(project: Project) -> dict:
    """把内层工程收回 compound 清单（clip.start 相对 0，轨道顺序原样保留）。"""
    tracks = [{"tag": tr.tag, "name": tr.name, "kind": tr.kind} for tr in project.tracks]
    clips: list[Clip] = []
    tags: list[str] = []
    for tr in project.tracks:
        for c in tr.clips:
            cc = copy.deepcopy(c)
            cc.start = max(0, int(cc.start))
            cc.track = tr.kind
            clips.append(cc)
            tags.append(tr.tag)
    pairs = sorted(zip(clips, tags), key=lambda x: (x[0].start, x[1]))
    return {
        "tracks": tracks,
        "clip_tags": [p[1] for p in pairs],
        "clips": [p[0] for p in pairs],
    }


def make_parent(spec: CompoundSpec, baked: str, new_id: int) -> Clip:
    c = Clip(id=int(new_id), name=spec.name, start=spec.start, dur=spec.dur,
             src=str(baked), src_in=0, track=spec.parent_track.kind)
    c.compound = spec.compound_dict()
    return c


def build_multicam(project: Project, ids, name: str = "") -> dict | None:
    """选中 2+ 段画面 → 多机位父片段规格。

    父片段起点取所有角度最早起点，时长取最短一条的剩余长度（保证每个
    机位都有画面，不会切过去就黑）。
    """
    chosen = [c for c in project.all_clips()
              if c.id in set(ids) and c.track in ("video", "overlay")]
    if len(chosen) < 2:
        return None
    start = min(c.start for c in chosen)
    end = min(c.end for c in chosen)
    if end - start < 2:
        return None
    parent_tr = project.track_of(next((c for c in chosen if c.track == "video"), chosen[0]))
    angles = []
    for c in sorted(chosen, key=lambda x: x.start):
        # 让所有角度都从父片段的同一时刻对齐：晚开机的角度源入点要往前补
        # v0.7.76：用 src_frames_at() 按变速曲线积分，别再拿常量 speed 乘
        _lag = max(0, c.start - start)
        if hasattr(c, "src_frames_at"):
            src_in = int(c.src_in + c.src_frames_at(_lag))
        else:
            src_in = int(c.src_in + _lag * float(c.speed or 1.0))
        angles.append({"name": c.name or f"机位 {len(angles) + 1}",
                       "src": c.src, "src_in": max(0, src_in)})
    return {
        "parent_track": parent_tr,
        "inner": [(project.track_of(c), c) for c in chosen],
        "start": start,
        "dur": max(2, end - start),
        "name": name or f"多机位 · {len(chosen)} 机位",
        "multicam": {"active": 0, "angles": angles},
    }


class RenderWorker(QThread):
    """ffmpeg 预渲染复合片段（不占 UI 线程）。"""
    done = Signal(str)
    fail = Signal(str)

    def __init__(self, args: list[str], out: str, parent=None):
        super().__init__(parent)
        self.args = list(args)
        self.out = str(out)

    def run(self):
        import subprocess
        try:
            kw = {}
            if hasattr(subprocess, "CREATE_NO_WINDOW"):
                kw["creationflags"] = subprocess.CREATE_NO_WINDOW
            r = subprocess.run(self.args, capture_output=True, text=True,
                               encoding="utf-8", errors="replace", **kw)
            if r.returncode != 0:
                tail = (r.stderr or "").strip().splitlines()[-6:]
                self.fail.emit("ffmpeg 失败：" + " | ".join(tail))
                return
            from pathlib import Path
            p = Path(self.out)
            if not p.exists() or p.stat().st_size <= 0:
                self.fail.emit("复合片段输出为空")
                return
            self.done.emit(str(p))
        except Exception as e:                       # noqa: BLE001
            self.fail.emit(f"{type(e).__name__}: {e}")
