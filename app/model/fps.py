"""v0.7.26 工程帧率换算：把时间轴上的「帧」按秒等长折算到新帧率。

原则
- 只改帧号，不改秒数；25fps 的 50 帧在 30fps 下变 60 帧，画面仍是 2 秒
- 片段起点 / 时长 / 源入点 / 转场 / 淡入淡出 / 关键帧 / 标记 / 入出点都折算
- 复合片段内层素材、多机位各角度 src_in 一并折算，避免父片段变快内层没变
- 源码素材的帧率不在这里改；引擎按 project.fps 解释帧号，导出时按秒 seek
"""
from __future__ import annotations

import copy

from .project import Clip, Project


def _n(v, r: float) -> int:
    return int(round(float(v) * r))


def _conform_clip(c: Clip, r: float):
    c.start = max(0, _n(c.start, r))
    c.dur = max(1, _n(c.dur, r))
    c.src_in = max(0, _n(c.src_in, r))
    c.xfade_dur = max(0, _n(c.xfade_dur, r))
    c.fade_in = max(0, _n(c.fade_in, r))
    c.fade_out = max(0, _n(c.fade_out, r))
    if c.kf:
        c.kf = {k: [(_n(f, r), v) for f, v in list(pts or [])]
                for k, pts in c.kf.items()}
    raw = c.compound
    if isinstance(raw, dict):
        if raw.get("range"):
            raw["range"] = [_n(x, r) for x in raw["range"][:2]]
        for inner in raw.get("clips") or []:
            if isinstance(inner, Clip):
                _conform_clip(inner, r)
            elif isinstance(inner, dict):
                for key in ("start", "dur", "src_in", "xfade_dur", "fade_in", "fade_out"):
                    if key in inner:
                        inner[key] = _n(inner[key], r)
    mc = c.multicam
    if isinstance(mc, dict):
        for a in mc.get("angles") or []:
            if isinstance(a, dict) and "src_in" in a:
                a["src_in"] = max(0, _n(a["src_in"], r))


def conform_project_fps(project: Project, new_fps: int) -> tuple[int, int]:
    """原地折算工程帧率；返回 (旧帧率, 新帧率)。无片段时只改 fps。"""
    old = int(project.fps or 25)
    new = int(new_fps or old)
    if new <= 0 or new == old:
        project.fps = old
        return old, old
    r = new / float(old)
    for c in project.all_clips():
        _conform_clip(c, r)
    project.mark_in = max(0, _n(project.mark_in, r))
    project.mark_out = max(0, _n(project.mark_out, r))
    project.scenes = sorted({max(0, _n(f, r)) for f in (project.scenes or [])})
    for m in project.markers or []:
        if isinstance(m, dict):
            m["frame"] = max(0, _n(m.get("frame", 0), r))
    project.fps = new
    return old, new


def snapshot_project(project: Project) -> dict:
    """帧率切换的撤销快照：只存会被 conform 改动的字段。"""
    return {
        "fps": int(project.fps or 25),
        "tracks": copy.deepcopy(project.tracks),
        "mark_in": int(project.mark_in or 0),
        "mark_out": int(project.mark_out or 0),
        "scenes": list(project.scenes or []),
        "markers": copy.deepcopy(project.markers or []),
        "selection": list(project.selection or []),
    }


def restore_project(project: Project, snap: dict):
    project.fps = int(snap["fps"])
    project.tracks = copy.deepcopy(snap["tracks"])
    project.mark_in = int(snap["mark_in"])
    project.mark_out = int(snap["mark_out"])
    project.scenes = list(snap["scenes"])
    project.markers = copy.deepcopy(snap["markers"])
    project.selection = list(snap["selection"])
    # v0.7.84：tracks 被整体替换了，让当前时间线的快照跟上新列表
    try:
        project.sync_sequence()
    except AttributeError:
        pass
