"""工程文件读写：OpenTimelineIO（JSON）主线，自定义字段进 metadata["pigcut"]

设计稿第 0 步定的是"OTIO JSON 为主"。这里不引 opentimelineio 依赖，
直接按 OTIO schema 手写字典 —— 只用得到 Timeline / Stack / Track / Clip /
ExternalReference / RationalTime / TimeRange 六种对象，多装一个库不值得。

约定（写死在 metadata 里，读回时按它还原）：
- `metadata["pigcut"]["start"]` = 片段在时间轴上的绝对起点（帧）。
  标准 OTIO 里位置靠 track 内顺序 + Gap 表达，本项目允许轨道留空，
  用绝对帧更直接，也方便和引擎的逐段 pad/setpts 对应。
- `source_range` 仍是"源素材入点 + 时长"，单位帧，rate = 工程 fps。
- 轨道级的 `metadata["pigcut"]` 放 tag / kind / locked，用来还原 5 条固定轨。
"""
from __future__ import annotations

import json
from pathlib import Path

from ..model.media import THUMB_DIR, MediaItem
from ..model.project import (FPS, TRACK_H_DEFAULT, TRACK_H_MAX, TRACK_H_MIN,
                             BG_BLUR_DEFAULT, Clip, Project, Sequence, Track,
                             bg_fill_of, canvas_of)
from ..roots import ROOT  # noqa: E402  —— 打包后根目录由 exe 位置决定

VERSION = 1
CANVAS = (1920, 1080)
SUFFIX = ".otio"
_BAD_CHARS = '\\/:*?"<>|'

_TIMELINE = "Timeline.1"


def _kf_val(v):
    """关键帧值归一：数值存 float，LUT 类参数快照（dict）原样保留。

    v0.7.78 之前所有关键帧都是数值，读写都硬走 float()；加入字典值关键帧后
    再这么转会把参数快照变成字符串。
    """
    if isinstance(v, bool):
        return float(v)
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, dict):
        return dict(v)
    return v
_STACK = "Stack.1"
_TRACK = "Track.1"
_CLIP = "Clip.1"
_EXTREF = "ExternalReference.1"
_RT = "RationalTime.1"
_TR = "TimeRange.1"


# ---------- 基础类型 ----------
def _rt(frame: int, fps: int) -> dict:
    return {"OTIO_SCHEMA": _RT, "rate": float(fps), "value": float(max(0, int(frame)))}


def _range(start: int, dur: int, fps: int) -> dict:
    return {"OTIO_SCHEMA": _TR, "start_time": _rt(start, fps), "duration": _rt(dur, fps)}


def _frames(rational: dict, fallback: int = 0) -> int:
    try:
        return int(round(float(rational.get("value", fallback))))
    except (TypeError, ValueError, AttributeError):
        return fallback


# ---------- 写出 ----------
def _compound_doc(c: Clip, fps: int) -> dict | None:
    raw = getattr(c, "compound", None)
    if not raw:
        return None
    return {
        "range": [int(v) for v in (raw.get("range") or [0, 0])],
        "tracks": [{"tag": str(t.get("tag", "")), "name": str(t.get("name", "")),
                    "kind": str(t.get("kind", "video"))}
                   for t in (raw.get("tracks") or [])],
        "clip_tags": [str(v) for v in (raw.get("clip_tags") or [])],
        "clips": [_clip_doc(inner, fps) for inner in (raw.get("clips") or [])],
    }


def _matte_doc(raw: dict | None) -> dict | None:
    """抠像缓存随工程存：额外记一份相对 runtime 的路径，换机后还能找回。"""
    if not raw:
        return None
    d = dict(raw)
    cache = str(d.get("cache") or "")
    if cache:
        try:
            rel = Path(cache).resolve().relative_to(ROOT.resolve())
            d["cache_rel"] = rel.as_posix()
        except (OSError, ValueError):
            pass
    return d


def _matte_from(raw: dict | None) -> dict | None:
    if not isinstance(raw, dict) or not raw.get("cache"):
        return None
    d = dict(raw)
    cache = Path(str(d["cache"]))
    if not cache.is_file():
        rel = str(d.get("cache_rel") or "")
        if rel:
            cand = ROOT / rel
            if cand.is_file():
                d["cache"] = str(cand)
    return d


def _read_hsl7(raw) -> dict | None:
    """v0.7.53 七色分通道 HSL：只收 7 个合法通道 + 3 个数值，其余丢弃。"""
    if not isinstance(raw, dict):
        return None
    keys = ("red", "orange", "yellow", "green", "cyan", "blue", "purple")
    out = {}
    for k in keys:
        v = raw.get(k)
        if not isinstance(v, (list, tuple)) or len(v) < 3:
            continue
        try:
            t = [max(-100.0, min(100.0, float(v[0]))),
                 max(-100.0, min(100.0, float(v[1]))),
                 max(-100.0, min(100.0, float(v[2])))]
        except (TypeError, ValueError):
            continue
        if max(abs(t[0]), abs(t[1]), abs(t[2])) > 0.5:
            out[k] = t
    return out or None


def _read_wheels(raw) -> dict | None:
    """v0.7.55 三路色轮：只收 shadows/mids/highs，x/y 钳到单位圆、level 钳 ±100。"""
    if not isinstance(raw, dict):
        return None
    out = {}
    for k in ("shadows", "mids", "highs"):
        v = raw.get(k)
        if not isinstance(v, (list, tuple)) or len(v) < 2:
            continue
        try:
            x, y = float(v[0]), float(v[1])
        except (TypeError, ValueError):
            continue
        r = (x * x + y * y) ** 0.5
        if r > 1.0:
            x, y = x / r, y / r
        try:
            lv = max(-100.0, min(100.0, float(v[2]))) if len(v) >= 3 else 0.0
        except (TypeError, ValueError):
            lv = 0.0
        if max(abs(x), abs(y)) > 0.01 or abs(lv) > 0.5:
            out[k] = [round(x, 4), round(y, 4), round(lv, 2)]
    return out or None


def _read_curves(raw) -> dict | None:
    """v0.7.56 四点曲线：只收 rgb/r/g/b，点钳 0..1、按 x 升序；直线通道丢弃。"""
    if not isinstance(raw, dict):
        return None
    from ..engine.curves import norm as _norm
    out = _norm(raw)
    return out or None


def _read_huesat(raw) -> dict | None:
    """v0.7.60 色相饱和度曲线：只收 sat/hue/lum，点钳 0..1、首尾闭环；中性曲线丢弃。"""
    if not isinstance(raw, dict):
        return None
    from ..engine.huesat import norm as _norm
    out = _norm(raw)
    return out or None


def _read_beauty(val) -> float:
    """v0.7.81 美颜强度：钳 0..100，缺省 / 脏值一律归 0（= 关）。"""
    try:
        return max(0.0, min(100.0, float(val or 0.0)))
    except (TypeError, ValueError):
        return 0.0


def _read_kf(raw) -> dict:
    """v0.7.100 关键帧读回：坏点跳过，不让一个畸形工程文件彻底打不开。

    旧实现直接 `for f, v in points` —— 手改过的工程里凡是 points 不是
    [[帧, 值], ...] 就会抛 TypeError，整个工程报废。这里逐点容错：
    只收能转成 (int, float) 的点，其余丢弃；某个属性整条坏掉就整条丢。
    """
    out: dict = {}
    if not isinstance(raw, dict):
        return out
    for k, points in raw.items():
        if not isinstance(points, (list, tuple)):
            continue
        pts = []
        for p in points:
            try:
                f, v = p[0], p[1]
                pts.append((int(f), _kf_val(v)))
            except (TypeError, ValueError, IndexError, KeyError):
                continue
        if pts:
            out[str(k)] = pts
    return out


def _clip_doc(c: Clip, fps: int) -> dict:
    return {
        "OTIO_SCHEMA": _CLIP,
        "name": c.name,
        "source_range": _range(c.src_in, c.dur, fps),
        "media_reference": {
            "OTIO_SCHEMA": _EXTREF,
            "target_url": c.src or "",
            "available_range": _range(0, c.dur, fps),
            "metadata": {"pigcut": {"id": c.id}},
        },
        "metadata": {
            "pigcut": {
                "id": c.id,
                "start": int(c.start),
                "dur": int(c.dur),
                "src_in": int(c.src_in),
                "track": c.track,
                "note": c.note,
                "x": int(c.x),
                "y": int(c.y),
                "scale": float(c.scale),
                "rot": float(c.rot),
                "speed": float(c.speed),
                "speed_pts": [float(v) for v in (getattr(c, "speed_pts", None) or [])],
                # v0.7.86 控制点横坐标（空 = 等分，老工程读回就是空）
                "speed_pos": [float(v) for v in (getattr(c, "speed_pos", None) or [])],
                "gain": float(c.gain),
                "opacity": float(c.opacity),
                "blend": c.blend,
                "xfade": c.xfade,
                "xfade_dur": int(c.xfade_dur),
                "fx": c.fx,
                "fx_stack": [str(x) for x in (getattr(c, "fx_stack", []) or []) if x],
                # P1 新字段：调色 + 音频处理（旧工程缺省即中性）
                "brightness": float(c.brightness),
                "contrast": float(c.contrast),
                "saturation": float(c.saturation),
                "temp": float(c.temp),
                "tint": float(getattr(c, "tint", 0.0)),
                "sharp": float(getattr(c, "sharp", 0.0)),
                "gamma": float(getattr(c, "gamma", 1.0)),
                # v0.7.41 HSL 三件套（旧工程缺省即中性）
                "hue": float(getattr(c, "hue", 0.0)),
                "hsl_sat": float(getattr(c, "hsl_sat", 0.0)),
                "hsl_light": float(getattr(c, "hsl_light", 0.0)),
                # v0.7.53 七色分通道 HSL：只写非零通道，老工程缺键即中性
                "hsl7": (dict(getattr(c, "hsl7", None) or {}) or None),
                # v0.7.55 三路色轮：同上，只写非零轮子
                "wheels": (dict(getattr(c, "wheels", None) or {}) or None),
                # v0.7.56 四点曲线：同上，只写偏离直线的通道
                "curves": (dict(getattr(c, "curves", None) or {}) or None),
                # v0.7.60 色相饱和度曲线：同上，只写偏离中线的曲线
                "huesat": (dict(getattr(c, "huesat", None) or {}) or None),
                # v0.7.81 美颜：三项都是 0~100 的浮点，0 就是关，写进工程便于换机器复现
                "beauty_smooth": float(getattr(c, "beauty_smooth", 0.0) or 0.0),
                "beauty_whiten": float(getattr(c, "beauty_whiten", 0.0) or 0.0),
                "beauty_rosy": float(getattr(c, "beauty_rosy", 0.0) or 0.0),
        "beauty_face_on": bool(getattr(c, "beauty_face_on", True)),
                # v0.7.89 美体
                "body_slim": float(getattr(c, "body_slim", 0.0) or 0.0),
                "body_eye": float(getattr(c, "body_eye", 0.0) or 0.0),
                "body_leg": float(getattr(c, "body_leg", 0.0) or 0.0),
                "body_leg_y": float(getattr(c, "body_leg_y", 0.55) or 0.55),
                "body_face": str(getattr(c, "body_face", "") or ""),
                # v0.7.83 描边 / 阴影
                "border_on": bool(getattr(c, "border_on", False)),
                "border_w": float(getattr(c, "border_w", 4.0) or 0.0),
                "border_color": str(getattr(c, "border_color", "#FFFFFF") or "#FFFFFF"),
                "shadow_on": bool(getattr(c, "shadow_on", False)),
                "shadow_blur": float(getattr(c, "shadow_blur", 10.0) or 0.0),
                "shadow_dx": float(getattr(c, "shadow_dx", 8.0) or 0.0),
                "shadow_dy": float(getattr(c, "shadow_dy", 8.0) or 0.0),
                "shadow_opacity": float(getattr(c, "shadow_opacity", 60.0) or 0.0),
                "shadow_color": str(getattr(c, "shadow_color", "#000000") or "#000000"),
                "muted": bool(c.muted),
                "fade_in": int(c.fade_in),
                "fade_out": int(c.fade_out),
                # v0.7.10 音频处理
                "denoise": float(getattr(c, "denoise", 0.0)),
                "pitch": float(getattr(c, "pitch", 0.0)),
                "pan": float(getattr(c, "pan", 0.0)),
                # v0.7.0：关键帧 / 定格倒放镜像 / 手动文字样式
                "kf": {k: [[int(f), _kf_val(v)] for f, v in points]
                       for k, points in (c.kf or {}).items() if points},
                "kf_ease": str(getattr(c, "kf_ease", "linear") or "linear"),
                "flip_h": bool(getattr(c, "flip_h", False)),
                "flip_v": bool(getattr(c, "flip_v", False)),
                "reverse": bool(getattr(c, "reverse", False)),
                "freeze": bool(getattr(c, "freeze", False)),
                "text": dict(getattr(c, "text", None) or {}),
                "mask": dict(c.mask) if c.mask else None,
                "crop": dict(getattr(c, "crop", None) or {}) or None,
                "link_id": str(getattr(c, "link_id", "") or ""),
                "duck": bool(getattr(c, "duck", False)),
                "lut": str(getattr(c, "lut", "") or ""),
                "lut_mix": round(float(getattr(c, "lut_mix", 1.0) or 0.0), 3),
                # v0.7.16 #25
                "compound": _compound_doc(c, fps),
                "multicam": dict(c.multicam) if getattr(c, "multicam", None) else None,
                # v0.7.18 #26
                "matte": _matte_doc(c.matte) if getattr(c, "matte", None) else None,
                "interp": bool(getattr(c, "interp", False)),
                # v0.7.67 视频防抖（缓存文件可重建，仍随工程存路径与参数）
                "stab": dict(getattr(c, "stab", None) or {}) or None,
                # v0.7.93 区域防抖（归一化矩形；空 = 全幅）
                "stab_region": dict(getattr(c, "stab_region", None) or {}) or None,
                # v0.7.68 智能构图：只记主体点与生成参数，几何本身在 scale / kf 里
                "reframe": dict(getattr(c, "reframe", None) or {}) or None,
                # v0.7.40 色度键（绿幕）
                "chroma": dict(getattr(c, "chroma", None) or {}) or None,
                # v0.7.42 贴纸 / 基础图形
                "sticker": dict(getattr(c, "sticker", None) or {}) or None,
                # v0.7.65 编组 / 层级 / 停用（老工程缺键按未编组、层级 0、启用读回）
                "group_id": str(getattr(c, "group_id", "") or ""),
                "layer": int(getattr(c, "layer", 0) or 0),
                "disabled": bool(getattr(c, "disabled", False)),
            }
        },
    }


def _media_doc(m) -> dict:
    """素材条目 → 纯字典（只用 MediaItem 的公共字段，缩略图可重建）"""
    return {
        "name": str(getattr(m, "name", "") or ""),
        "kind": str(getattr(m, "kind", "") or ""),
        "dur": int(getattr(m, "dur", 0) or 0),
        "tag": str(getattr(m, "tag", "") or ""),
        "src": str(getattr(m, "src", "") or ""),
        "has_audio": bool(getattr(m, "has_audio", False)),
        "fav": bool(getattr(m, "fav", False)),
        "folder": str(getattr(m, "folder", "") or ""),
    }


def _track_docs(tracks, fps: int) -> list[dict]:
    """一组轨道 → OTIO Track 文档列表（保存时多次复用：当前线 + 其余各条线）。"""
    out = []
    for t in tracks:
        # OTIO 的 kind 只有 Video / Audio 两种，字幕轨按视频轨走
        okind = "Audio" if t.kind in ("voice", "bgm") else "Video"
        out.append({
            "OTIO_SCHEMA": _TRACK,
            "name": t.name,
            "kind": okind,
            "metadata": {"pigcut": {"tag": t.tag, "kind": t.kind, "locked": bool(t.locked),
                                   "hidden": bool(getattr(t, "hidden", False)),
                                   "muted": bool(getattr(t, "muted", False)),
                                   "height": int(getattr(t, "height", TRACK_H_DEFAULT))}},
            "children": [_clip_doc(c, fps) for c in sorted(t.clips, key=lambda c: c.start)],
        })
    return out


def _tracks_from(children, fps: int) -> list[Track]:
    """OTIO Track 文档列表 → 一组轨道（含片段）。顶层线与各条时间线共用这一份解析。"""
    out: list[Track] = []
    for tdoc in children or []:
        if not isinstance(tdoc, dict):
            continue
        tm = (tdoc.get("metadata") or {}).get("pigcut") or {}
        tag = str(tm.get("tag") or "")
        kind = str(tm.get("kind") or "")
        if not tag or not kind:
            raise ValueError("轨道缺少 metadata.pigcut.tag / kind")
        try:
            h = int(tm.get("height", TRACK_H_DEFAULT))
        except (TypeError, ValueError):
            h = TRACK_H_DEFAULT
        tr = Track(kind=kind, name=str(tdoc.get("name") or tag), tag=tag,
                   locked=bool(tm.get("locked", False)),
                   hidden=bool(tm.get("hidden", False)),
                   muted=bool(tm.get("muted", False)),
                   height=max(TRACK_H_MIN, min(TRACK_H_MAX, h)))
        for cdoc in (tdoc.get("children") or []):
            if cdoc.get("OTIO_SCHEMA") != _CLIP:
                continue                      # Gap / Transition 暂不接收
            tr.clips.append(_clip_from(cdoc, kind, fps))
        tr.clips.sort(key=lambda c: c.start)
        out.append(tr)
    return out


def to_otio(project: Project, media=None) -> dict:
    """工程 → OTIO 文档（纯字典，可直接 json.dump）。

    `media` 是左栏素材库的条目列表（MediaItem）。P2 起素材库随工程一起存，
    存在 `metadata["pigcut"]["media"]`，读回时由 load_bundle 还原。
    """
    fps = int(project.fps or FPS)
    project.sync_sequence()          # v0.7.84：先把当前线状态写回，再统一导出
    tracks = _track_docs(project.tracks, fps)
    pmeta = {
        "version": VERSION,
        "fps": fps,
        "canvas": list(canvas_of(project)),
        "app": "PigHoush Cut",
        "mark_in": int(project.mark_in or 0),
        "mark_out": int(project.mark_out or 0),
        # v0.7.40 背景填充：老版本读到时按黑底处理
        "bg": {"fill": bg_fill_of(project),
               "color": str(getattr(project, "bg_color", "#ffffff") or "#ffffff"),
               "blur": float(getattr(project, "bg_blur", BG_BLUR_DEFAULT)
                             or BG_BLUR_DEFAULT)},
        "proxy": {"height": int(getattr(project, "proxy_height", 540) or 540),
                  "crf": int(getattr(project, "proxy_crf", 26) or 26)},
        # v0.7.40 工程主音量（dB）；老工程缺这个字段按 0 dB
        "master_db": float(getattr(project, "master_db", 0.0) or 0.0),
    }
    if media:
        pmeta["media"] = [_media_doc(m) for m in media]
    if project.scenes:
        pmeta["scenes"] = [int(f) for f in project.scenes]
    if project.markers:
        pmeta["markers"] = [{"frame": int(m.get("frame", 0)),
                             "name": str(m.get("name", "")),
                             "color": str(m.get("color", ""))}
                            for m in project.markers]
    if project.caption:
        pmeta["caption"] = dict(project.caption)
    # v0.7.84 多时间线：把每条线的轨道快照一起写进去（当前线在 tracks 里已经有一份，
    # 但不做去重——文件里多这一份换来的好处是读回逻辑只有一条路径）。
    if project.sequences:
        pmeta["sequences"] = [
            {"name": s.name,
             "mark_in": int(s.mark_in or 0),
             "mark_out": int(s.mark_out or 0),
             "markers": [{"frame": int(m.get("frame", 0)),
                          "name": str(m.get("name", "")),
                          "color": str(m.get("color", ""))}
                         for m in (s.markers or [])],
             "scenes": [int(f) for f in (s.scenes or [])],
             "tracks": _track_docs(s.tracks if s.tracks else project.tracks, fps)}
            for s in project.sequences
        ]
        pmeta["seq_index"] = int(project.seq_index or 0)
    return {
        "OTIO_SCHEMA": _TIMELINE,
        "name": project.name,
        "global_start_time": _rt(0, fps),
        "metadata": {"pigcut": pmeta},
        "tracks": {"OTIO_SCHEMA": _STACK, "name": "tracks", "children": tracks},
    }


# ---------- 读回 ----------
def _clip_from(doc: dict, tag_kind: str, fps: int) -> Clip:
    meta = (doc.get("metadata") or {}).get("pigcut") or {}
    src_range = doc.get("source_range") or {}
    src_in = _frames(src_range.get("start_time") or {}, int(meta.get("src_in", 0)) or 0)
    dur = _frames(src_range.get("duration") or {}, int(meta.get("dur", 0)) or 0)
    ref = doc.get("media_reference") or {}
    c = Clip(
        id=int(meta.get("id", 0) or 0),
        name=str(doc.get("name") or ""),
        start=int(meta.get("start", 0) or 0),
        dur=dur,
        src_in=src_in,
        src=str(ref.get("target_url") or ""),
        track=str(meta.get("track") or tag_kind),
        note=str(meta.get("note") or ""),
        x=int(meta.get("x", 0) or 0),
        y=int(meta.get("y", 0) or 0),
        scale=float(meta.get("scale", 1.0) or 1.0),
        rot=float(meta.get("rot", 0.0) or 0.0),
        speed=float(meta.get("speed", 1.0) or 1.0),
        speed_pts=[float(v) for v in (meta.get("speed_pts") or [])],
        speed_pos=[float(v) for v in (meta.get("speed_pos") or [])],
        gain=float(meta.get("gain", 0.0) or 0.0),
        opacity=float(meta.get("opacity", 1.0) or 1.0),
        blend=str(meta.get("blend") or "正常"),
        xfade=str(meta.get("xfade") or ""),
        xfade_dur=int(meta.get("xfade_dur", 0) or 0),
        fx=str(meta.get("fx") or ""),
        fx_stack=[str(x) for x in (meta.get("fx_stack") or []) if x],
        brightness=float(meta.get("brightness", 0.0) or 0.0),
        contrast=float(meta.get("contrast", 1.0) or 1.0),
        saturation=float(meta.get("saturation", 1.0) or 1.0),
        temp=float(meta.get("temp", 0.0) or 0.0),
        tint=float(meta.get("tint", 0.0) or 0.0),
        sharp=float(meta.get("sharp", 0.0) or 0.0),
        gamma=float(meta.get("gamma", 1.0) or 1.0),
        hue=float(meta.get("hue", 0.0) or 0.0),
        hsl_sat=float(meta.get("hsl_sat", 0.0) or 0.0),
        hsl_light=float(meta.get("hsl_light", 0.0) or 0.0),
        hsl7=_read_hsl7(meta.get("hsl7")),
        wheels=_read_wheels(meta.get("wheels")),
        curves=_read_curves(meta.get("curves")),
        huesat=_read_huesat(meta.get("huesat")),
        beauty_smooth=_read_beauty(meta.get("beauty_smooth")),
        beauty_whiten=_read_beauty(meta.get("beauty_whiten")),
        beauty_rosy=_read_beauty(meta.get("beauty_rosy")),
    beauty_face_on=bool(meta.get("beauty_face_on", True)),
        body_slim=_read_beauty(meta.get("body_slim")),
        body_eye=_read_beauty(meta.get("body_eye")),
        body_leg=_read_beauty(meta.get("body_leg")),
        body_leg_y=max(0.30, min(0.90, float(meta.get("body_leg_y", 0.55) or 0.55))),
        body_face=str(meta.get("body_face") or ""),
        border_on=bool(meta.get("border_on", False)),
        border_w=max(0.0, min(20.0, float(meta.get("border_w", 4.0) or 0.0))),
        border_color=str(meta.get("border_color") or "#FFFFFF"),
        shadow_on=bool(meta.get("shadow_on", False)),
        shadow_blur=max(0.0, min(50.0, float(meta.get("shadow_blur", 10.0) or 0.0))),
        shadow_dx=max(-200.0, min(200.0, float(meta.get("shadow_dx", 8.0) or 0.0))),
        shadow_dy=max(-200.0, min(200.0, float(meta.get("shadow_dy", 8.0) or 0.0))),
        shadow_opacity=max(0.0, min(100.0, float(meta.get("shadow_opacity", 60.0) or 0.0))),
        shadow_color=str(meta.get("shadow_color") or "#000000"),
        muted=bool(meta.get("muted", False)),
        fade_in=int(meta.get("fade_in", 0) or 0),
        fade_out=int(meta.get("fade_out", 0) or 0),
        denoise=float(meta.get("denoise", 0.0) or 0.0),
        pitch=float(meta.get("pitch", 0.0) or 0.0),
        pan=max(-1.0, min(1.0, float(meta.get("pan", 0.0) or 0.0))),
        kf=_read_kf(meta.get("kf")),
        kf_ease=str(meta.get("kf_ease") or "linear"),
        flip_h=bool(meta.get("flip_h", False)),
        flip_v=bool(meta.get("flip_v", False)),
        reverse=bool(meta.get("reverse", False)),
        freeze=bool(meta.get("freeze", False)),
        text=dict(meta.get("text") or {}),
        mask=dict(meta["mask"]) if meta.get("mask") else None,
        crop=dict(meta["crop"]) if meta.get("crop") else None,
        link_id=str(meta.get("link_id") or ""),
        duck=bool(meta.get("duck", False)),
        lut=str(meta.get("lut") or ""),
        lut_mix=float(meta.get("lut_mix", 1.0) or 0.0),
        # v0.7.65 编组 / 层级 / 停用
        group_id=str(meta.get("group_id") or ""),
        layer=int(meta.get("layer", 0) or 0),
        disabled=bool(meta.get("disabled", False)),
    )
    if isinstance(meta.get("chroma"), dict) and meta["chroma"]:
        c.chroma = dict(meta["chroma"])      # 数值钳制交给 chroma_of()
    if isinstance(meta.get("sticker"), dict) and meta["sticker"]:
        c.sticker = dict(meta["sticker"])    # v0.7.42 贴纸参数（src 丢了可重画）
    raw_cmp = meta.get("compound")
    if isinstance(raw_cmp, dict) and raw_cmp.get("clips"):
        c.compound = {
            "range": [int(v) for v in (raw_cmp.get("range") or [0, 0])],
            "tracks": [dict(t) for t in (raw_cmp.get("tracks") or []) if isinstance(t, dict)],
            "clip_tags": [str(v) for v in (raw_cmp.get("clip_tags") or [])],
            "clips": [_clip_from(d, "video", fps)
                      for d in (raw_cmp.get("clips") or [])
                      if isinstance(d, dict) and d.get("OTIO_SCHEMA") == _CLIP],
        }
    raw_mc = meta.get("multicam")
    if isinstance(raw_mc, dict) and raw_mc.get("angles"):
        c.multicam = {
            "active": int(raw_mc.get("active", 0) or 0),
            "angles": [{"name": str(a.get("name", "")),
                        "src": str(a.get("src", "")),
                        "src_in": int(a.get("src_in", 0) or 0)}
                       for a in raw_mc.get("angles") or [] if isinstance(a, dict)],
        }
    raw_matte = meta.get("matte")
    if isinstance(raw_matte, dict) and raw_matte.get("cache"):
        c.matte = _matte_from(raw_matte)
    raw_stab = meta.get("stab")
    if isinstance(raw_stab, dict) and raw_stab.get("cache"):
        c.stab = dict(raw_stab)
    raw_sr = meta.get("stab_region")
    if isinstance(raw_sr, dict) and raw_sr:
        try:
            # 左 / 上先夹到 ≤0.90，否则宽 / 高被抬到 0.10 时 x+w 会超过 1
            x = max(0.0, min(0.90, float(raw_sr.get("x", 0.0))))
            y = max(0.0, min(0.90, float(raw_sr.get("y", 0.0))))
            w = max(0.10, min(1.0 - x, float(raw_sr.get("w", 0.0))))
            h = max(0.10, min(1.0 - y, float(raw_sr.get("h", 0.0))))
            if w >= 0.999 and h >= 0.999:
                c.stab_region = None
            else:
                c.stab_region = {"x": round(x, 4), "y": round(y, 4),
                                 "w": round(w, 4), "h": round(h, 4)}
        except (TypeError, ValueError):
            c.stab_region = None
    raw_rf = meta.get("reframe")
    if isinstance(raw_rf, dict) and raw_rf.get("anchor"):
        c.reframe = dict(raw_rf)
    c.interp = bool(meta.get("interp", False))
    return c


def from_otio(doc: dict) -> Project:
    """OTIO 文档 → 工程。缺失字段一律回默认值，尽早抛可读的错误。"""
    if not isinstance(doc, dict):
        raise ValueError("不是 OTIO 文档：顶层不是对象")
    if doc.get("OTIO_SCHEMA") != _TIMELINE:
        raise ValueError(f"不是 OTIO Timeline：{doc.get('OTIO_SCHEMA')!r}")

    pmeta = (doc.get("metadata") or {}).get("pigcut") or {}
    fps = int(pmeta.get("fps") or FPS)
    proxy = pmeta.get("proxy") if isinstance(pmeta.get("proxy"), dict) else {}
    try:
        proxy_h = max(240, min(1080, int(proxy.get("height", 540) or 540)))
        proxy_crf = max(16, min(34, int(proxy.get("crf", 26) or 26)))
    except (TypeError, ValueError):
        proxy_h, proxy_crf = 540, 26
    # v0.7.40 画布 + 背景填充：老工程没有这两段，回 1920×1080 / 黑底
    raw_canvas = pmeta.get("canvas") if isinstance(pmeta.get("canvas"), list) else []
    try:
        cw = int(raw_canvas[0]) if len(raw_canvas) >= 2 else 1920
        ch = int(raw_canvas[1]) if len(raw_canvas) >= 2 else 1080
    except (TypeError, ValueError):
        cw, ch = 1920, 1080
    raw_bg = pmeta.get("bg") if isinstance(pmeta.get("bg"), dict) else {}
    try:
        b_blur = float(raw_bg.get("blur", BG_BLUR_DEFAULT) or BG_BLUR_DEFAULT)
    except (TypeError, ValueError):
        b_blur = BG_BLUR_DEFAULT
    project = Project(fps=fps, name=str(doc.get("name") or "未命名工程"),
                      mark_in=int(pmeta.get("mark_in", 0) or 0),
                      mark_out=int(pmeta.get("mark_out", 0) or 0),
                      scenes=[int(f) for f in (pmeta.get("scenes") or [])],
                      markers=[{"frame": int(m.get("frame", 0)),
                                "name": str(m.get("name", "")),
                                "color": str(m.get("color", ""))}
                               for m in (pmeta.get("markers") or [])
                               if isinstance(m, dict)],
                      caption=dict(pmeta.get("caption") or {}),
                      proxy_height=proxy_h, proxy_crf=proxy_crf,
                      canvas_w=cw, canvas_h=ch,
                      bg_fill=str(raw_bg.get("fill", "black") or "black"),
                      bg_color=str(raw_bg.get("color", "#ffffff") or "#ffffff"),
                      bg_blur=b_blur)
    try:
        project.master_db = max(-24.0, min(12.0, float(pmeta.get("master_db", 0.0) or 0.0)))
    except (TypeError, ValueError):
        project.master_db = 0.0
    project.canvas_w, project.canvas_h = canvas_of(project)

    stack = doc.get("tracks") or {}
    children = stack.get("children") or []
    if not isinstance(children, list) or not children:
        raise ValueError("OTIO 里没有轨道（tracks.children 为空）")

    project.tracks.clear()
    project.tracks.extend(_tracks_from(children, fps))

    # v0.7.84 多时间线：文件里带了 sequences 就以它为准（顶层 tracks 只当备份 /
    # 给不认扩展字段的纯 OTIO 工具看），每条的入出点 / 标记 / 场景各自还原。
    seqs = pmeta.get("sequences") if isinstance(pmeta.get("sequences"), list) else []
    built = []
    for sdoc in seqs:
        if not isinstance(sdoc, dict):
            continue
        trs = _tracks_from(sdoc.get("tracks") or [], fps)
        if not trs:
            continue
        mk = [{"frame": int(m.get("frame", 0)),
               "name": str(m.get("name", "")),
               "color": str(m.get("color", ""))}
              for m in (sdoc.get("markers") or []) if isinstance(m, dict)]
        built.append(Sequence(name=str(sdoc.get("name") or f"时间线 {len(built) + 1}"),
                              tracks=trs,
                              mark_in=int(sdoc.get("mark_in", 0) or 0),
                              mark_out=int(sdoc.get("mark_out", 0) or 0),
                              markers=mk,
                              scenes=[int(f) for f in (sdoc.get("scenes") or [])]))
    if built:
        try:
            idx = int(pmeta.get("seq_index", 0) or 0)
        except (TypeError, ValueError):
            idx = 0
        idx = max(0, min(idx, len(built) - 1))
        host = built[idx]
        # 顶层 tracks 与当前线内容一致时直接用"同一份"，避免工程里存在两份互不同步的轨道
        same = len(host.tracks) == len(project.tracks) and all(
            a.tag == b.tag and len(a.clips) == len(b.clips)
            for a, b in zip(host.tracks, project.tracks))
        if same:
            host.tracks = project.tracks
        else:
            project.tracks = host.tracks
        project.sequences = built
        project.seq_index = idx
        project.mark_in, project.mark_out = host.mark_in, host.mark_out
        project.markers = [dict(m) for m in host.markers]
        project.scenes = [int(f) for f in host.scenes]
    else:
        project.sequences = [Sequence(name="时间线 1", tracks=project.tracks,
                                      mark_in=int(project.mark_in or 0),
                                      mark_out=int(project.mark_out or 0),
                                      markers=[dict(m) for m in (project.markers or [])],
                                      scenes=[int(f) for f in (project.scenes or [])])]
        project.seq_index = 0

    # 不补默认轨：v0.4.1 起用户可以删轨，重开时按文件里真实存在的轨道还原。
    # （以前这里会把文件里没有的 5 条默认轨补回来，用户删掉的 T1/A2 一重开就"复活"。）

    # id 去重（同一 id 出现两次会让 find_clip 命中错的那条）
    used: set[int] = set()
    nxt = 1
    for t in project.tracks:
        for c in t.clips:
            if c.id in used or c.id <= 0:
                while nxt in used:
                    nxt += 1
                c.id = nxt
            used.add(c.id)
            nxt = max(nxt, c.id + 1)
    return project


def media_from(doc: dict) -> list:
    """读回素材库条目。缩略图按 name 从 assets/thumbs 找回，不走磁盘扫描。"""
    items = []
    pmeta = (doc.get("metadata") or {}).get("pigcut") or {}
    raw = pmeta.get("media") or []
    if not isinstance(raw, list):
        return items
    for i, m in enumerate(raw, start=1):
        if not isinstance(m, dict):
            continue
        name = str(m.get("name") or "")
        if not name:
            continue
        thumb = THUMB_DIR / f"{name}.png"
        items.append(MediaItem(id=i, name=name,
                               kind=str(m.get("kind") or "video"),
                               dur=int(m.get("dur", 0) or 0),
                               thumb=thumb if thumb.exists() else None,
                               tag=str(m.get("tag") or ""),
                               src=str(m.get("src") or ""),
                               # 老工程没这个字段：按 False 读，插主轨时不自动铺原声（不炸）
                               has_audio=bool(m.get("has_audio", False)),
                               fav=bool(m.get("fav", False)),
                               folder=str(m.get("folder") or "")))
    return items

def _walk_limited(root: Path, cap: int = 4000):
    """有限广度地找文件，避免拿盘符根目录去 rglob 把 UI 卡死"""
    root = Path(root)
    if not root.exists():
        return
    n = 0
    for p in root.rglob("*"):
        if p.is_file():
            yield p
            n += 1
            if n >= cap:
                return


def relink(project: Project, items, base_dir: Path, roots=None) -> list[str]:
    """src 断链修复：先看原路径，再在工程目录 / 项目 assets 里按文件名找。

    返回修好的名字（给状态栏用）。只在同名同后缀、且原路径确实不存在时才改，
    不会把两条素材指到同一个文件。
    """
    from ..model.media import ROOT as PROJECT_ROOT

    search = [Path(base_dir)] if base_dir else []
    if roots:
        search += [Path(r) for r in roots]
    search += [PROJECT_ROOT / "assets", PROJECT_ROOT / "assets" / "samples"]

    fixed: list[str] = []
    seen: set[str] = set()

    # 素材包里的 src 是相对工程的 `media/xxx`：能就地接上就静默转成绝对路径，
    # 别在状态栏报"修复"——那本来就不是断链
    for obj in list(items or []) + list(project.all_clips()):
        src = getattr(obj, "src", "")
        if not src or Path(src).is_absolute():
            continue
        cand = Path(base_dir) / src
        if cand.exists():
            obj.src = str(cand)

    # 抠像缓存也可能从旧机器路径带过来：按文件名在工程目录 / 本地 matte 缓存里找回
    base = Path(base_dir) if base_dir else None
    for c in project.all_clips():
        m = getattr(c, "matte", None)
        if not isinstance(m, dict) or not m.get("cache"):
            continue
        cache = Path(str(m["cache"]))
        if cache.is_file():
            continue
        name = cache.name
        cands = [PROJECT_ROOT / "runtime" / "cache" / "matte" / name]
        if base is not None:
            cands = [base / name, base / "matte" / name,
                     base / "runtime" / "cache" / "matte" / name] + cands
        hit = next((p for p in cands if p.is_file()), None)
        if hit is not None:
            m["cache"] = str(hit)
            m.pop("cache_rel", None)

    def _find(src: str) -> str:
        if not src:
            return ""
        p = Path(src)
        # v0.7.7：素材包里 src 是相对 otio 的 `media/xxx`，先按工程目录解释；
        # 命中就返回绝对路径，后续缩略图 / 合成都吃绝对路径
        if not p.is_absolute():
            cand = Path(base_dir) / p
            if cand.exists():
                return str(cand)
        if p.exists():
            return src
        name = p.name
        if not name or name in seen:
            return ""
        for root in search:
            for f in _walk_limited(root, 1500):
                if f.name.lower() == name.lower():
                    seen.add(name)
                    return str(f)
        return ""

    for m in items or []:
        src = getattr(m, "src", "")
        if not src or Path(src).exists():
            continue
        new = _find(src)
        if new:
            m.src = new
            fixed.append(f"{m.name} → {Path(new).name}")

    def _nested(root: Project):
        stack = list(root.all_clips())
        while stack:
            c = stack.pop()
            yield c
            stack += list((getattr(c, "compound", None) or {}).get("clips") or [])

    for c in _nested(project):
        if c.src and not Path(c.src).exists():
            new = _find(c.src)
            if new:
                c.src = new
                fixed.append(f"{c.name} → {Path(new).name}")
        for a in (getattr(c, "multicam", None) or {}).get("angles") or []:
            src = str(a.get("src") or "")
            if not src or Path(src).exists():
                continue
            new = _find(src)
            if new:
                a["src"] = new
                fixed.append(f"{a.get('name') or c.name} → {Path(new).name}")
    return fixed


# ---------- 文件 ----------
def safe_stem(name: str, limit: int = 60) -> str:
    """工程名 → 合法文件名（去 Windows 非法字符，空白转下划线）"""
    s = "".join("_" if ch in _BAD_CHARS else ch for ch in (name or ""))
    s = "_".join(s.split())
    s = s.strip("._") or "未命名工程"
    return s[:limit]


def save(project: Project, path: str | Path, media=None) -> Path:
    """写 .otio（JSON，UTF-8，两空格缩进）。目录不存在则创建。

    `media` 为素材库条目列表；P2 起随工程一起存，打开时由 load_bundle 还原。
    """
    p = Path(path)
    if p.suffix.lower() != SUFFIX:
        p = p.with_suffix(SUFFIX)
    p.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(to_otio(project, media), ensure_ascii=False, indent=2) + "\n"
    p.write_text(text, encoding="utf-8")
    return p


def _read_doc(path: str | Path) -> dict:
    p = Path(path)
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ValueError(f"文件不存在：{p}") from None
    except json.JSONDecodeError as e:
        raise ValueError(f"不是合法 JSON（第 {e.lineno} 行）：{p}") from None


def _fill_thumbs(items) -> None:
    """缩略图不在工程里存（体积大且可重建），按 src 重算；有缓存时毫秒级返回。"""
    if not items:
        return
    from . import probe
    for m in items:
        if getattr(m, "thumb", None) and Path(m.thumb).exists():
            continue
        if not getattr(m, "src", ""):
            continue
        try:
            m.thumb = probe.make_thumb(m.src)
        except Exception:
            m.thumb = None


def load_bundle(path: str | Path) -> tuple[Project, list, list[str]]:
    """打开工程：返回 (工程, 素材库条目, 断链修复记录)。"""
    p = Path(path)
    doc = _read_doc(p)
    project = from_otio(doc)
    items = media_from(doc)
    fixed = relink(project, items, p.parent)
    _fill_thumbs(items)
    return project, items, fixed


def load(path: str | Path) -> Project:
    p = Path(path)
    return from_otio(_read_doc(p))
