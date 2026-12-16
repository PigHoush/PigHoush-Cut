"""ops 定义与校验 —— 三种入口（`--api` / `--run-plan` / 将来的 GUI 内挂）共用这一份。

事务语义（契约第 6 节，硬规矩）：
- 先 `copy.deepcopy` 一份工程，所有 op 只在副本上改
- 任何一条不过 → 抛 `ApiError`，原工程**一个字节都没动**
- 全过 → 一次性把副本的字段盖回原对象（保住对象身份，GUI 侧引用不失效）

这样就不需要"逐条 undo"的逆向逻辑：失败路径根本不存在半成品。
"""
from __future__ import annotations

import copy
import dataclasses
from pathlib import Path

from ..io import probe
from ..model.commands import (SetMulticamAngle, SetSpeed, plan_transition)
from ..model.project import (KIND_ORDER, SPEED_MAX, SPEED_MIN, SPEED_PRESETS,
                             Clip, Project, Track, XFADE_NAMES, insert_index,
                             make_track)
from .schema import (ApiError, _BOOL, _DICT, _ENUM, _INT_FIELDS, _NUM, _STR,
                     FX_CODES, clip_full, fx_code, project_rev, state_summary)

MAX_OPS = 200           # 一批最多 200 条：再多就该分几次，回包也看得清


# ---------------------------------------------------------------- 小工具
def _int(op: dict, key: str, default=None, lo=None, hi=None) -> int | None:
    if key not in op or op[key] is None:
        return default
    raw = op[key]
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        raise ApiError("bad_request", f"{key} 要是整数帧号，收到 {type(raw).__name__}",
                       {"field": key, "value": raw})
    v = int(raw)
    if v != raw:
        raise ApiError("bad_request", f"{key} 是帧号，不能带小数：{raw}",
                       {"field": key, "value": raw})
    if lo is not None and v < lo:
        raise ApiError("out_of_range", f"{key} 不能小于 {lo}：{v}",
                       {"field": key, "value": v, "min": lo})
    if hi is not None and v > hi:
        raise ApiError("out_of_range", f"{key} 不能大于 {hi}：{v}",
                       {"field": key, "value": v, "max": hi})
    return v


def _num(op: dict, key: str, default=None) -> float | None:
    if key not in op or op[key] is None:
        return default
    raw = op[key]
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        raise ApiError("bad_request", f"{key} 要是数字，收到 {type(raw).__name__}",
                       {"field": key, "value": raw})
    return float(raw)


def _check_range(field: str, value: float) -> float:
    lo, hi = _NUM[field]
    if value < lo or value > hi:
        raise ApiError("out_of_range",
                       f"{field} 超出范围 {lo:g}~{hi:g}：{value:g}",
                       {"field": field, "value": value, "min": lo, "max": hi})
    return value


def _track(project: Project, tag: str) -> Track:
    t = project.find_track(tag) if tag else None
    if t is None:
        raise ApiError("not_found", f"没有这条轨道：{tag}",
                       {"field": "track", "value": tag,
                        "tracks": [x.tag for x in project.tracks]})
    return t


def _clip(project: Project, cid) -> tuple[Clip, Track]:
    if cid is None:
        raise ApiError("bad_request", "缺 clip_id", {"field": "clip_id"})
    if isinstance(cid, bool) or not isinstance(cid, int):
        raise ApiError("bad_request", "clip_id 要是整数", {"field": "clip_id", "value": cid})
    for t in project.tracks:
        for c in t.clips:
            if c.id == cid:
                return c, t
    raise ApiError("not_found", f"没有这个片段：{cid}",
                   {"field": "clip_id", "value": cid})


def _next_id(project: Project) -> int:
    return max([c.id for c in project.all_clips()] + [0]) + 1


def _overlaps(track: Track, start: int, dur: int, skip: Clip | None = None) -> list[Clip]:
    return [c for c in track.clips
            if c is not skip and c.start < start + dur and start < c.end]


def _shift_after(track: Track, at: int, delta: int) -> None:
    for c in track.clips:
        if c.start >= at:
            c.start = max(0, c.start + delta)
    track.clips.sort(key=lambda c: c.start)


def _inside(path: Path, roots: list[Path]) -> bool:
    try:
        p = path.resolve()
    except OSError:
        return False
    for r in roots:
        try:
            p.relative_to(Path(r).resolve())
            return True
        except (ValueError, OSError):
            continue
    return False


def _media_root_error(path: Path, roots: list[Path]) -> ApiError:
    return ApiError("unsupported",
                    f"路径不在白名单里：{path}（允许工程目录与 api_extra_roots）",
                    {"field": "path", "value": str(path),
                     "allowed_roots": [str(r) for r in roots]})


def _kind_ok(track_kind: str, media_kind: str) -> bool:
    """轨道 kind 是模型那六种（caption/adjust/overlay/video/voice/bgm），
    素材 kind 只有 video/still/audio —— 两边不是一套词，必须显式对表。"""
    if media_kind == "audio":
        return track_kind in ("voice", "bgm")
    return track_kind in ("video", "overlay")


_DEFAULT_TAG = {"video": "V1", "still": "V2", "audio": "A1"}


def _default_track(project: Project, media_kind: str) -> Track:
    want = _DEFAULT_TAG.get(media_kind, "V1")
    t = project.find_track(want)
    if t is not None:
        return t
    kinds = ("voice", "bgm") if media_kind == "audio" else ("video", "overlay")
    for t in project.tracks:
        if t.kind in kinds:
            return t
    raise ApiError("not_found", f"工程里没有可用的{kinds[0]}轨",
                   {"field": "track", "tracks": [x.tag for x in project.tracks]})


# ---------------------------------------------------------------- 单条 op
def _op_insert_media(project: Project, op: dict, ctx: dict) -> None:
    raw = (op.get("path") or "").strip()
    if not raw:
        raise ApiError("bad_request", "insert_media 缺 path", {"field": "path"})
    p = Path(raw)
    if not p.is_absolute():
        p = Path(ctx["root"]) / p
    if not p.exists():
        raise ApiError("not_found", f"素材文件不存在：{p}", {"field": "path", "value": str(p)})
    if not _inside(p, ctx["roots"]):
        raise _media_root_error(p, ctx["roots"])
    fps = int(project.fps)
    try:
        info = probe.probe(p, fps)
    except Exception as e:                    # noqa: BLE001 —— ffprobe 任何失败都是"这文件用不了"
        raise ApiError("validation_failed", f"ffprobe 读不了这个文件：{e}",
                       {"field": "path", "value": str(p)}) from None
    kind = info.kind
    tag = op.get("track") or ""
    track = _track(project, tag) if tag else _default_track(project, kind)
    if not _kind_ok(track.kind, kind):
        raise ApiError("validation_failed",
                       f"{kind} 素材不能放进 {track.tag}（{track.kind} 轨）",
                       {"field": "track", "value": track.tag,
                        "media_kind": kind, "track_kind": track.kind})
    at = _int(op, "at", 0, lo=0)
    src_in = _int(op, "src_in", 0, lo=0)
    dur = _int(op, "dur", None, lo=1)
    if dur is None:
        dur = info.dur if kind != "still" else max(1, int(round(fps * 5)))
    if dur < 1:
        raise ApiError("out_of_range", "dur 至少 1 帧", {"field": "dur", "value": dur})
    if kind != "still" and info.dur > 0 and src_in + dur > info.dur:
        raise ApiError("out_of_range",
                       f"取用区间超出素材长度：src_in {src_in} + dur {dur} > {info.dur} 帧",
                       {"field": "dur", "value": dur, "available": info.dur})
    speed = _num(op, "speed", 1.0)
    _check_range("speed", speed)
    name = (op.get("name") or p.stem or "素材").strip()

    clash = _overlaps(track, at, dur)
    if clash:
        if op.get("ripple"):
            _shift_after(track, at, dur)
            ctx["warnings"].append({"op_index": ctx["i"],
                                    "message": f"{track.tag} 上 {len(clash)} 段被顺延 {dur} 帧"})
        else:
            raise ApiError("validation_failed",
                           f"{track.tag} 在 {at}~{at + dur} 已有片段，未加 ripple",
                           {"field": "at", "value": at,
                            "conflict_ids": [c.id for c in clash]})
    clip = Clip(id=_next_id(project), name=name, start=at, dur=dur,
                src_in=src_in, src=str(p), track=track.kind, speed=speed)
    track.clips.append(clip)
    track.clips.sort(key=lambda c: c.start)
    ctx["created"].append({"op_index": ctx["i"], "clip_id": clip.id, "track": track.tag})


def _op_remove_clip(project: Project, op: dict, ctx: dict) -> None:
    clip, track = _clip(project, op.get("clip_id"))
    if track.locked:
        raise ApiError("validation_failed", f"{track.tag} 已锁定", {"field": "track", "value": track.tag})
    track.clips.remove(clip)
    if op.get("ripple"):
        _shift_after(track, clip.start, -clip.dur)


def _src_frames(clip: Clip, fps: int, ctx: dict) -> int | None:
    """素材真实长度（帧）；没有源 / 读不到就返回 None（此时不卡上限）。"""
    if not clip.src:
        return None
    key = str(clip.src)
    if key not in ctx["src_cache"]:
        try:
            ctx["src_cache"][key] = probe.probe(clip.src, fps).dur
        except Exception:                      # noqa: BLE001
            ctx["src_cache"][key] = 0
    v = ctx["src_cache"][key]
    return v or None


def _op_trim(project: Project, op: dict, ctx: dict) -> None:
    clip, track = _clip(project, op.get("clip_id"))
    if track.locked:
        raise ApiError("validation_failed", f"{track.tag} 已锁定", {"field": "track", "value": track.tag})
    start, dur, src_in = clip.start, clip.dur, clip.src_in
    if "start" in op:
        new_start = _int(op, "start", None, lo=0)
        delta = new_start - start
        src_in += delta
        dur -= delta
        start = new_start
    if "end" in op:
        end = _int(op, "end", None, lo=0)
        dur = end - start
    if "dur" in op:
        dur = _int(op, "dur", None, lo=1)
    if "src_in" in op:
        src_in = _int(op, "src_in", None, lo=0)
    if dur < 1:
        raise ApiError("out_of_range", f"裁完只剩 {dur} 帧，片段至少要 1 帧",
                       {"field": "dur", "value": dur})
    if src_in < 0:
        raise ApiError("out_of_range", "src_in 不能为负", {"field": "src_in", "value": src_in})
    avail = _src_frames(clip, int(project.fps), ctx)
    if avail and src_in + dur > avail:
        raise ApiError("out_of_range",
                       f"取用区间超出素材长度：{src_in} + {dur} > {avail} 帧",
                       {"field": "dur", "value": dur, "available": avail})
    clash = _overlaps(track, start, dur, skip=clip)
    if clash:
        if op.get("ripple"):
            _shift_after(track, start, dur - clip.dur)
        else:
            raise ApiError("validation_failed",
                           f"{track.tag} 上会与 {[c.id for c in clash]} 重叠；要顶开它们请传 ripple=1",
                           {"field": "dur", "value": dur,
                            "conflict_ids": [c.id for c in clash]})
    clip.start, clip.dur, clip.src_in = start, dur, src_in
    track.clips.sort(key=lambda c: c.start)


def _op_move(project: Project, op: dict, ctx: dict) -> None:
    clip, track = _clip(project, op.get("clip_id"))
    if track.locked:
        raise ApiError("validation_failed", f"{track.tag} 已锁定", {"field": "track", "value": track.tag})
    tag = op.get("track")
    tgt = _track(project, tag) if tag else track
    if tgt.locked:
        raise ApiError("validation_failed", f"{tgt.tag} 已锁定", {"field": "track", "value": tgt.tag})
    if tgt is not track:
        k = probe.kind_of(Path(clip.src)) if clip.src and Path(clip.src).exists() else "video"
        if not _kind_ok(tgt.kind, k):
            raise ApiError("validation_failed",
                           f"{clip.id} 是 {k}，不能放进 {tgt.tag}（{tgt.kind} 轨）",
                           {"field": "track", "value": tgt.tag})
    start = _int(op, "start", clip.start, lo=0)
    clash = _overlaps(tgt, start, clip.dur, skip=clip)
    if clash:
        if op.get("ripple"):
            _shift_after(tgt, start, clip.dur)
        else:
            raise ApiError("validation_failed",
                           f"{tgt.tag} 目标位置已被 {[c.id for c in clash]} 占用；要顶开请传 ripple=1",
                           {"field": "start", "value": start,
                            "conflict_ids": [c.id for c in clash]})
    if tgt is not track:
        track.clips.remove(clip)
        tgt.clips.append(clip)
        clip.track = tgt.kind
    clip.start = start
    tgt.clips.sort(key=lambda c: c.start)


def _op_split(project: Project, op: dict, ctx: dict) -> None:
    clip, track = _clip(project, op.get("clip_id"))
    if track.locked:
        raise ApiError("validation_failed", f"{track.tag} 已锁定", {"field": "track", "value": track.tag})
    at = _int(op, "at", None)
    if at is None:
        raise ApiError("bad_request", "split 缺 at（时间轴帧）", {"field": "at"})
    if at <= clip.start or at >= clip.end:
        raise ApiError("out_of_range",
                       f"切点 {at} 必须严格落在片段内部 {clip.start}~{clip.end}",
                       {"field": "at", "value": at,
                        "clip": [clip.start, clip.end]})
    off = at - clip.start
    tail = copy.copy(clip)
    tail.id = _next_id(project)
    tail.start = at
    tail.dur = clip.dur - off
    tail.src_in = clip.src_in + off
    tail.fade_in = 0
    clip.dur = off
    clip.fade_out = 0
    track.clips.append(tail)
    track.clips.sort(key=lambda c: c.start)
    ctx["created"].append({"op_index": ctx["i"], "clip_id": tail.id, "track": track.tag})


def _op_set_attr(project: Project, op: dict, ctx: dict) -> None:
    clip, track = _clip(project, op.get("clip_id"))
    attrs = op.get("attrs")
    if not isinstance(attrs, dict) or not attrs:
        raise ApiError("bad_request", "set_attr 需要非空 attrs 对象", {"field": "attrs"})
    for key, val in attrs.items():
        # `xfade_dur` 只在 `_INT_FIELDS` 里、不在 `_NUM`（它不是关键帧参数），
        # 老代码只认 `_NUM` 就会把「写转场时长」判成 unsupported —— v0.8.50 修补。
        if key in _NUM or key in _INT_FIELDS:
            if isinstance(val, bool) or not isinstance(val, (int, float)):
                raise ApiError("bad_request", f"{key} 要是数字", {"field": key, "value": val})
            if key in _INT_FIELDS:
                if float(val) != int(val):
                    raise ApiError("bad_request", f"{key} 是整数（帧/像素）",
                                   {"field": key, "value": val})
                if key not in _NUM and int(val) < 0:
                    raise ApiError("out_of_range", f"{key} 不能是负数",
                                   {"field": key, "value": val, "min": 0})
                setattr(clip, key, int(val))
            else:
                setattr(clip, key, _check_range(key, float(val)))
        elif key in _BOOL:
            if not isinstance(val, bool):
                raise ApiError("bad_request", f"{key} 要是 true/false", {"field": key, "value": val})
            setattr(clip, key, val)
        elif key in _STR:
            if not isinstance(val, str):
                raise ApiError("bad_request", f"{key} 要是字符串", {"field": key, "value": val})
            setattr(clip, key, val)
        elif key in _ENUM:
            if val not in _ENUM[key]:
                raise ApiError("unsupported", f"{key} 不认识：{val}",
                               {"field": key, "value": val, "allowed": _ENUM[key]})
            setattr(clip, key, val)
        elif key in _DICT:
            if not isinstance(val, (dict, type(None))):
                raise ApiError("bad_request", f"{key} 要是对象或 null", {"field": key, "value": val})
            setattr(clip, key, val)
        elif key == "fx":
            code = fx_code(val if isinstance(val, str) else "")
            clip.fx = code
            if code and code not in clip.fx_stack:
                clip.fx_stack = [code] + list(clip.fx_stack)
        elif key == "fx_stack":
            _apply_fx_stack(clip, val)
        else:
            raise ApiError("unsupported", f"不能通过接口写这个字段：{key}",
                           {"field": key,
                            "allowed": sorted(list(_NUM) + list(_BOOL) + list(_STR)
                                              + list(_ENUM) + list(_DICT)
                                              + ["fx", "fx_stack"])})
    if op.get("lock") and not track.locked:
        track.locked = True


def _op_set_param(project: Project, op: dict, ctx: dict) -> None:
    clip, _track_obj = _clip(project, op.get("clip_id"))
    path = (op.get("path") or "").strip()
    if path not in _NUM:
        raise ApiError("unsupported", f"这个参数不在白名单里：{path or '(空)'}",
                       {"field": "path", "value": path, "allowed": sorted(_NUM)})
    keys = op.get("keys")
    if keys is not None:
        if not isinstance(keys, list) or not keys:
            raise ApiError("bad_request", "keys 要是非空数组", {"field": "keys"})
        pts = []
        for k in keys:
            if not isinstance(k, dict):
                raise ApiError("bad_request", "keys 每项要是 {frame, value}", {"field": "keys"})
            f = _int(k, "frame", None, lo=0, hi=clip.dur)
            v = _num(k, "value", None)
            if f is None or v is None:
                raise ApiError("bad_request", "关键帧缺 frame 或 value", {"field": "keys"})
            pts.append([f, _check_range(path, v)])
        pts.sort(key=lambda p: p[0])
        clip.kf = dict(clip.kf or {})
        clip.kf[path] = pts
        ease = op.get("ease")
        if ease is not None:
            if ease not in ("linear", "in", "out", "inout"):
                raise ApiError("unsupported", f"不认识的缓动：{ease}", {"field": "ease", "value": ease})
            clip.kf_ease = ease
        return
    val = _num(op, "value", None)
    if val is None:
        raise ApiError("bad_request", "set_param 需要 value 或 keys", {"field": "value"})
    setattr(clip, path, _check_range(path, val))


def _apply_fx_stack(clip: Clip, stack) -> None:
    if stack is None:
        stack = []
    if not isinstance(stack, list):
        raise ApiError("bad_request", "fx_stack 要是数组", {"field": "fx_stack"})
    codes = []
    for item in stack:
        c = fx_code(item if isinstance(item, str) else "")
        if c and c not in codes:
            codes.append(c)
    clip.fx_stack = codes
    clip.fx = codes[0] if codes else ""


def _op_fx(project: Project, op: dict, ctx: dict) -> None:
    clip, _t = _clip(project, op.get("clip_id"))
    if "stack" in op:
        _apply_fx_stack(clip, op.get("stack"))
        return
    add = op.get("add")
    rem = op.get("remove")
    if add is None and rem is None:
        raise ApiError("bad_request", "fx 需要 stack 或 add / remove", {"field": "fx"})
    stack = list(clip.fx_stack or ([clip.fx] if clip.fx else []))
    if add is not None:
        for name in ([add] if isinstance(add, str) else list(add)):
            c = fx_code(str(name))
            if c and c not in stack:
                stack.append(c)
    if rem is not None:
        for name in ([rem] if isinstance(rem, str) else list(rem)):
            c = fx_code(str(name))
            while c in stack:
                stack.remove(c)
    _apply_fx_stack(clip, stack)


_TEXT_STYLE = {"size", "color", "outline", "outline_color", "align", "bg"}
_TEXT_ALIGN = {"left", "center", "right", "左", "中", "右"}


def _op_add_text(project: Project, op: dict, ctx: dict) -> None:
    """往字幕轨放一条文字片段（契约第 9 节第 8 步那个 `[{text...}]`）。

    文字片段没有源文件，所以只能走这条 op；`name` 就是文字内容（检查器双击可改）。
    """
    text = str(op.get("text") or "").strip()
    if not text:
        raise ApiError("bad_request", "add_text 缺 text", {"field": "text"})
    if len(text) > 500:
        raise ApiError("out_of_range", f"一条文字最多 500 字，收到 {len(text)}",
                       {"field": "text", "value": len(text), "max": 500})
    track = _track(project, op.get("track") or "T1")
    if track.kind != "caption":
        raise ApiError("validation_failed",
                       f"{track.tag} 是 {track.kind} 轨，文字只能进字幕轨（caption）",
                       {"field": "track", "value": track.tag, "track_kind": track.kind})
    if track.locked:
        raise ApiError("validation_failed", f"{track.tag} 已锁定",
                       {"field": "track", "value": track.tag})
    at = _int(op, "at", 0, lo=0)
    dur = _int(op, "dur", None, lo=1)
    if dur is None:
        raise ApiError("bad_request", "add_text 缺 dur（帧）", {"field": "dur"})

    raw = op.get("style") or {}
    if not isinstance(raw, dict):
        raise ApiError("bad_request", "style 要是对象", {"field": "style"})
    bad = sorted(set(raw) - _TEXT_STYLE)
    if bad:
        raise ApiError("unsupported", f"style 里有不认识的键：{', '.join(bad)}",
                       {"field": "style", "value": bad,
                        "allowed": sorted(_TEXT_STYLE)})
    style = {}
    for key, val in raw.items():
        if key == "size":
            if isinstance(val, bool) or not isinstance(val, (int, float)) or int(val) != val:
                raise ApiError("bad_request", "size 要是整数", {"field": "size", "value": val})
            if not 8 <= int(val) <= 200:
                raise ApiError("out_of_range", f"size 要在 8~200：{val}",
                               {"field": "size", "value": val, "min": 8, "max": 200})
            style[key] = int(val)
        elif key == "outline":
            if isinstance(val, bool) or not isinstance(val, (int, float)):
                raise ApiError("bad_request", "outline 要是数字", {"field": "outline", "value": val})
            if not 0 <= float(val) <= 20:
                raise ApiError("out_of_range", f"outline 要在 0~20：{val}",
                               {"field": "outline", "value": val, "min": 0, "max": 20})
            style[key] = float(val)
        elif key == "bg":
            if isinstance(val, bool) or not isinstance(val, (int, float)) or not 0 <= float(val) <= 1:
                raise ApiError("out_of_range", f"bg 是 0~1 的透明度：{val}",
                               {"field": "bg", "value": val, "min": 0, "max": 1})
            style[key] = float(val)
        elif key in ("color", "outline_color"):
            s = str(val or "").strip()
            if not (s.startswith("#") and len(s) in (4, 7, 9)):
                raise ApiError("bad_request", f"{key} 要是 #RRGGBB：{val}",
                               {"field": key, "value": val})
            style[key] = s
        else:                                   # align
            s = str(val or "").strip()
            if s not in _TEXT_ALIGN:
                raise ApiError("unsupported", f"align 不认识：{val}",
                               {"field": "align", "value": val,
                                "allowed": sorted(_TEXT_ALIGN)})
            # v0.8.53：渲染端（engine\subtitles.py）只认 left/center/right，
            # 中文「左/中/右」以前原样落盘 → ASS 的 \an 查不到键就退回 2（居中），
            # 写「左」也还是居中，静默失效。存盘统一成英文。
            style[key] = {"左": "left", "中": "center", "右": "right"}.get(s, s)

    clash = _overlaps(track, at, dur)
    if clash:
        raise ApiError("validation_failed",
                       f"{track.tag} 在 {at}~{at + dur} 已有文字，会压在一起",
                       {"field": "at", "value": at,
                        "conflict_ids": [c.id for c in clash]})
    clip = Clip(id=_next_id(project), name=text, start=at, dur=dur,
                track=track.kind, text=style)
    track.clips.append(clip)
    track.clips.sort(key=lambda c: c.start)
    ctx["created"].append({"op_index": ctx["i"], "clip_id": clip.id, "track": track.tag})


def _op_transition(project: Project, op: dict, ctx: dict) -> None:
    """片段尾与同轨下一段之间加 / 改 / 清转场（v0.8.53）。

    和界面上那颗转场下拉走的是同一条路：`plan_transition()` 算出要动谁，
    然后真执行那条 `SetTransition` —— 也就是**本段尾部淡出、下一段提前入画
    并淡入**，两段真的重叠 dur 帧，所以出来的是叠化而不是"淡到黑再淡起"。

    v0.8.52 之前 agent 只能 `set_attr` 写 `xfade` 字段：字段对、但没有重叠，
    成片是一段暗场（实测第 99~111 帧逐帧量：先变黑再到下一段）。这条 op 补的
    就是这个洞。
    """
    clip, track = _clip(project, op.get("clip_id"))
    if track.locked:
        raise ApiError("validation_failed", f"{track.tag} 已锁定",
                       {"field": "track", "value": track.tag})
    kind = str(op.get("kind") or "dissolve").strip()
    dur = _int(op, "dur", 12, lo=0, hi=10000)
    cur = int(clip.xfade_dur) if clip.xfade else 0

    cmd, why = plan_transition(project, track, clip, kind, dur)
    if cmd is None:
        raise ApiError("validation_failed", why,
                       {"field": "dur" if "帧" in why else "clip_id",
                        "value": dur, "clip_id": clip.id,
                        "allowed": sorted(XFADE_NAMES)})
    cmd.do()
    shift = int(dur) - cur
    if shift:
        ctx["warnings"].append({
            "op_index": ctx["i"],
            "message": f"{track.tag} 上 {len(cmd.moved)} 段随转场前移 {shift} 帧"})
    ctx.setdefault("transitions", []).append(
        {"op_index": ctx["i"], "clip_id": clip.id, "track": track.tag,
         "kind": kind if dur else "", "dur": int(dur), "shift": shift})


def _op_switch_angle(project: Project, op: dict, ctx: dict) -> None:
    """多机位切机位（v0.8.55）：换的是父片段的 src / src_in，位置时长不动。

    和界面宫格点格子、检查器下拉走的是同一条 `SetMulticamAngle`：
    `src` 换成目标机位素材，`src_in = 该机位 src_in + 时间码偏移 off`。
    agent 以前只能看着 `multicam.angles` 干瞪眼 —— `set_attr` 没有 multicam 白名单，
    写 `src` 又会把 angles 的账算乱。
    """
    clip, track = _clip(project, op.get("clip_id"))
    if track.locked:
        raise ApiError("validation_failed", f"{track.tag} 已锁定",
                       {"field": "track", "value": track.tag})
    if not clip.is_multicam:
        raise ApiError("validation_failed",
                       f"{clip.id} 不是多机位片段（没有 angles）",
                       {"field": "clip_id", "value": clip.id})
    angles = clip.mc_angles()
    n = len(angles)
    names = [str(a.get("name") or f"机位 {i + 1}") for i, a in enumerate(angles)]
    idx = _int(op, "angle", None)
    if idx is None:
        key = str(op.get("name") or "").strip()
        if not key:
            raise ApiError("bad_request", "switch_angle 要给 angle（序号，0 起）或 name（机位名）",
                           {"field": "angle", "angles": names})
        # 名字 / 「机位 2」/ 从 1 起的序号，都认
        for i, a in enumerate(angles):
            if key == names[i] or key == str(i + 1):
                idx = i
                break
        if idx is None:
            raise ApiError("not_found", f"没有这个机位：{key}",
                           {"field": "name", "value": key, "angles": names})
    if idx < 0 or idx >= n:
        raise ApiError("out_of_range", f"机位序号 {idx} 超出 0~{n - 1}",
                       {"field": "angle", "value": idx, "count": n, "angles": names})
    before = int(clip.mc_active())
    if idx == before:
        ctx["warnings"].append({"op_index": ctx["i"],
                                "message": f"已经是机位「{names[idx]}」，未改动"})
        ctx.setdefault("angles", []).append(
            {"op_index": ctx["i"], "clip_id": clip.id, "from": before, "to": idx,
             "name": names[idx], "changed": False})
        return
    src_before, src_in_before = str(clip.src or ""), int(clip.src_in or 0)
    SetMulticamAngle(clip=clip, before=before, after=idx).do()
    if not clip.src:
        ctx["warnings"].append({"op_index": ctx["i"],
                                "message": f"机位「{names[idx]}」没有素材路径，切过去是空画面"})
    elif not Path(clip.src).exists():
        ctx["warnings"].append({"op_index": ctx["i"],
                                "message": f"机位「{names[idx]}」的素材不在盘上：{clip.src}"})
    ctx.setdefault("angles", []).append(
        {"op_index": ctx["i"], "clip_id": clip.id, "from": before, "to": idx,
         "name": names[idx], "changed": True,
         "src": str(clip.src or ""), "src_in": int(clip.src_in or 0),
         "src_before": src_before, "src_in_before": src_in_before})


# 变速曲线的点数量上限：界面上是 5 点预设 + 可拖，agent 给到 12 点足够，
# 再多也没有一条曲线画不出来的形状
_SPEED_POINTS_MAX = 12


def _op_speed_curve(project: Project, op: dict, ctx: dict) -> None:
    """曲线变速（v0.8.55）：写 `speed_pts` + 横坐标 `speed_pos`。

    以前 agent 只能 `set_attr` 写 `speed`（整段匀速），曲线这条一直在界面上。
    参数：`pts`（2~12 个速度值，0.1~10.0）或 `preset`（`SPEED_PRESETS` 里的名字）；
    可选 `pos`（与 pts 等长的归一化横坐标 0~1，省略 = 等分）。

    注意：变速**不改 `dur`** —— 片段时间轴长度不动，变的是"这段吃掉多少源素材"。
    所以快放后可能超出素材长度，这里只报警告并给出需要的帧数，不擅自改时长。
    """
    clip, track = _clip(project, op.get("clip_id"))
    if track.locked:
        raise ApiError("validation_failed", f"{track.tag} 已锁定",
                       {"field": "track", "value": track.tag})
    raw = op.get("pts")
    preset = str(op.get("preset") or "").strip()
    if not raw and preset:
        hit = next((p for p in SPEED_PRESETS if p[0] == preset), None)
        if hit is None:
            raise ApiError("not_found", f"没有这个变速预设：{preset}",
                           {"field": "preset", "value": preset,
                            "allowed": [p[0] for p in SPEED_PRESETS]})
        if not hit[1]:
            raise ApiError("unsupported",
                           f"「{preset}」是常量速度 {hit[2]:g}x，用 set_attr 写 speed",
                           {"field": "preset", "value": preset, "speed": hit[2]})
        raw = list(hit[1])
    if not isinstance(raw, list) or len(raw) < 2:
        raise ApiError("bad_request", "speed_curve 要给 pts（至少 2 个速度值）或 preset",
                       {"field": "pts"})
    if len(raw) > _SPEED_POINTS_MAX:
        raise ApiError("bad_request", f"pts 最多 {_SPEED_POINTS_MAX} 个点，收到 {len(raw)}",
                       {"field": "pts", "max": _SPEED_POINTS_MAX})
    pts = []
    for v in raw:
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            raise ApiError("bad_request", f"pts 里要是数字，收到 {type(v).__name__}",
                           {"field": "pts", "value": v})
        f = float(v)
        if f < SPEED_MIN or f > SPEED_MAX:
            raise ApiError("out_of_range",
                           f"速度 {f:g} 超出 {SPEED_MIN:g}~{SPEED_MAX:g}",
                           {"field": "pts", "value": f,
                            "min": SPEED_MIN, "max": SPEED_MAX})
        pts.append(f)
    if all(abs(v - 1.0) < 1e-9 for v in pts):
        raise ApiError("validation_failed",
                       "整条曲线都是 1.0x，等于原速；要原速就清掉曲线（speed_pts=[]）",
                       {"field": "pts"})
    pos = op.get("pos") or []
    if pos:
        if not isinstance(pos, list) or len(pos) != len(pts):
            raise ApiError("bad_request",
                           f"pos 要与 pts 等长（{len(pts)} 个），收到 {len(pos) if isinstance(pos, list) else type(pos).__name__}",
                           {"field": "pos"})
        clean = []
        for v in pos:
            if isinstance(v, bool) or not isinstance(v, (int, float)):
                raise ApiError("bad_request", f"pos 里要是数字，收到 {type(v).__name__}",
                               {"field": "pos", "value": v})
            f = float(v)
            if f < 0 or f > 1:
                raise ApiError("out_of_range", f"pos 要在 0~1 之间：{f:g}",
                               {"field": "pos", "value": f})
            clean.append(f)
        pos = clean

    before_pts = list(clip.speed_pts or [])
    before_pos = list(clip.speed_pos or [])
    cmd = SetSpeed(clip=clip, before_speed=float(clip.speed),
                   before_pts=before_pts, after_speed=float(clip.speed),
                   after_pts=pts, before_pos=before_pos, after_pos=pos)
    cmd.do()
    need = float(clip.src_frames_at(clip.dur))
    avail = _src_frames(clip, int(project.fps), ctx)
    if avail is not None and int(clip.src_in) + need > avail + 1:
        ctx["warnings"].append({
            "op_index": ctx["i"],
            "message": f"曲线要吃掉 {need:.0f} 帧源素材，{clip.src_in}+{need:.0f} 超出 "
                       f"{avail} 帧，段尾会提前没画面；建议缩短 dur 或降低速度"})
    blocks = clip.speed_blocks()
    ctx.setdefault("speed_curves", []).append(
        {"op_index": ctx["i"], "clip_id": clip.id, "pts": pts,
         "pos": list(clip.speed_pos or []), "from_pts": before_pts,
         "from_pos": before_pos,
         "avg": round(sum(blocks) / max(1, len(blocks)), 3),
         "src_frames_needed": int(round(need)),
         "src_frames_available": avail})


# 允许 agent 造的轨道类型：调整层要同时铺一段片子，交给界面更省事
_ADD_TRACK_KINDS = ("video", "overlay", "voice", "bgm", "caption")


def _op_add_track(project: Project, op: dict, ctx: dict) -> None:
    """加一条空轨（v0.8.53）：叠轨画中画、多轨人声、双语字幕都靠它。

    参数：`kind`（video/overlay/voice/bgm/caption）、可选 `tag`（默认按同前缀
    续号 V3/A3…）、可选 `name`。插入位置与界面「＋ 轨道」同一个函数
    `insert_index()`，所以新轨落在同类轨下面，不会跑到字幕底下。
    """
    kind = str(op.get("kind") or "").strip()
    if kind not in KIND_ORDER:
        raise ApiError("unsupported", f"不认识的轨道类型：{kind}",
                       {"field": "kind", "value": kind,
                        "allowed": list(_ADD_TRACK_KINDS)})
    if kind not in _ADD_TRACK_KINDS:
        raise ApiError("unsupported",
                       "调整层轨道要同时铺一段片段，请用界面「＋ 轨道 › 调整层」",
                       {"field": "kind", "value": kind,
                        "allowed": list(_ADD_TRACK_KINDS)})
    track, idx = make_track(project, kind)
    tag = str(op.get("tag") or "").strip()
    if tag:
        if project.find_track(tag) is not None:
            raise ApiError("validation_failed", f"已经有这条轨道：{tag}",
                           {"field": "tag", "value": tag})
        track.tag = tag
    name = str(op.get("name") or "").strip()
    if name:
        track.name = name
    project.tracks.insert(idx, track)
    ctx.setdefault("tracks", []).append(
        {"op_index": ctx["i"], "tag": track.tag, "kind": track.kind,
         "name": track.name, "index": idx})


OPS = {
    "insert_media": _op_insert_media,
    "remove_clip": _op_remove_clip,
    "trim": _op_trim,
    "move": _op_move,
    "split": _op_split,
    "set_attr": _op_set_attr,
    "set_param": _op_set_param,
    "fx": _op_fx,
    "add_text": _op_add_text,
    "transition": _op_transition,
    "add_track": _op_add_track,
    # v0.8.55：多机位切机位 / 曲线变速 —— agent 剪片的两条真缺口
    "switch_angle": _op_switch_angle,
    "speed_curve": _op_speed_curve,
}


# ---------------------------------------------------------------- 批量
def _commit(project: Project, fresh: Project) -> None:
    """把副本的字段盖回原对象（保住对象身份，不打散外部持有的引用）。"""
    for f in dataclasses.fields(Project):
        setattr(project, f.name, getattr(fresh, f.name))


# ---------------------------------------------------------------- 改动明细
# 只比"能看见"的字段：位置、时长、所在轨、素材、名字（= 字幕文字）、速度、静音、
# 特效数、文字样式。关键帧 / 调色这些深字段不进 diff —— 它们是 set_param 的产物，
# 原 op 本身就写清了改了什么，diff 里再铺一遍只会把回包撑大。
_DIFF_FIELDS = ("tag", "start", "dur", "src_in", "name", "src",
                "speed", "muted", "fx", "text",
                # v0.8.53：转场 / 首尾淡变也进 diff —— 否则 `transition` 干跑
                # 回一个 changes 全 0，agent 看不出这一步到底动了什么
                "xfade", "xfade_dur", "fade_in", "fade_out",
                # 几何也进 diff：`set_attr` 改缩放 / 位置 / 旋转 / 不透明度 / 翻转
                # 以前干跑 changes 是空的（实测画中画写完 applied=2、changed=[]），
                # agent 只能凭回执"相信"自己改对了，看不出从多少变成了多少
                "x", "y", "scale", "rot", "opacity", "flip_h", "flip_v",
                # v0.8.55：切机位改的是 src/src_in（上面已有），但"现在第几号机位"
                # 不在字段里，干跑只看到 src 变了对不齐；曲线变速同理，pts 才是本体
                "mc_active", "speed_pts", "speed_pos")
_DIFF_CAP = 200          # 单类清单最多列这么多条，剩下的只给数量


def _clip_table(project: Project) -> dict:
    out = {}
    for t in project.tracks:
        for c in t.clips:
            out[int(c.id)] = {
                "tag": t.tag, "kind": t.kind,
                "start": int(c.start), "dur": int(c.dur),
                "src_in": int(c.src_in), "name": c.name,
                "src": str(c.src or ""), "speed": round(float(c.speed), 4),
                "muted": bool(c.muted), "fx": str(c.fx or ""),
                "text": dict(c.text or {}),
                "xfade": str(c.xfade or ""), "xfade_dur": int(c.xfade_dur or 0),
                "fade_in": int(c.fade_in or 0), "fade_out": int(c.fade_out or 0),
                # v0.8.53：几何字段（浮点统一取 4 位，避免 0.32000000001 这类脏 diff）
                "x": int(c.x or 0), "y": int(c.y or 0),
                "scale": round(float(c.scale), 4), "rot": round(float(c.rot), 3),
                "opacity": round(float(c.opacity), 3),
                "flip_h": bool(c.flip_h), "flip_v": bool(c.flip_v),
                # v0.8.55：机位号与曲线控制点（列表按元组比，diff 里能看出形状变了）
                "mc_active": int(c.mc_active()) if c.is_multicam else -1,
                "speed_pts": [round(float(v), 4) for v in (c.speed_pts or [])],
                "speed_pos": [round(float(v), 4) for v in (c.speed_pos or [])],
            }
    return out


def diff_clips(before: Project, after: Project) -> dict:
    """两个工程按片段 id 对比，回"这批 ops 到底动了什么"。

    干跑时客户端拿它自检：新增了谁、删了谁、哪个片段的哪个字段从多少变成多少。
    没有这个，AI 只能看到 `applied: 7`，等于蒙着眼写盘。
    """
    b, a = _clip_table(before), _clip_table(after)

    def brief(k: int, v: dict) -> dict:
        return {"id": k, "name": v["name"], "track": v["tag"],
                "start": v["start"], "dur": v["dur"]}

    added = [brief(k, v) for k, v in sorted(a.items()) if k not in b]
    removed = [brief(k, v) for k, v in sorted(b.items()) if k not in a]
    changed = []
    for k, v in sorted(a.items()):
        old = b.get(k)
        if old is None:
            continue
        fields = {f: [old[f], v[f]] for f in _DIFF_FIELDS if old[f] != v[f]}
        if fields:
            changed.append({"id": k, "name": v["name"], "fields": fields})

    total = {"added": len(added), "removed": len(removed), "changed": len(changed)}
    return {
        "added": added[:_DIFF_CAP],
        "removed": removed[:_DIFF_CAP],
        "changed": changed[:_DIFF_CAP],
        "counts": total,
        "truncated": any(n > _DIFF_CAP for n in total.values()),
    }


def apply_ops(project: Project, ops, *, dry_run: bool = False,
              root=None, extra_roots=None, path: str = "",
              max_ops: int = MAX_OPS) -> dict:
    """校验并应用一批 ops；返回契约第 6 节那个形状的回包。

    `dry_run=True` 时也真的在副本上跑一遍（否则算不出"总长 215→58 秒"），
    只是最后不盖回原工程。
    """
    if not isinstance(ops, list) or not ops:
        raise ApiError("bad_request", "ops 要是非空数组", {"field": "ops"})
    if max_ops and len(ops) > max_ops:
        raise ApiError("bad_request", f"一批最多 {max_ops} 条，收到 {len(ops)}",
                       {"field": "ops", "max": max_ops})
    root_p = Path(root) if root else Path.cwd()
    roots = [root_p] + [Path(p) for p in (extra_roots or [])]
    before_dur = int(project.duration)
    rev_before = project_rev(project)

    fresh = copy.deepcopy(project)
    ctx = {"root": root_p, "roots": roots, "created": [], "warnings": [],
           "src_cache": {}, "i": 0}
    for i, op in enumerate(ops):
        ctx["i"] = i
        if not isinstance(op, dict):
            raise ApiError("bad_request", f"第 {i + 1} 条不是对象", {"op_index": i})
        name = op.get("op")
        fn = OPS.get(name) if isinstance(name, str) else None
        if fn is None:
            raise ApiError("unsupported", f"不认识的 op：{name}",
                           {"op_index": i, "field": "op", "value": name,
                            "allowed": sorted(OPS)})
        try:
            fn(fresh, op, ctx)
        except ApiError as e:
            e.detail.setdefault("op_index", i)
            e.detail.setdefault("op", name)
            raise

    changes = diff_clips(project, fresh)      # 必须在 _commit 之前比，盖回去就没"前"了
    rev_after = project_rev(fresh)
    if not dry_run:
        _commit(project, fresh)

    state = state_summary(fresh, path)
    return {
        "ok": True,
        "applied": len(ops),
        "dry_run": bool(dry_run),
        "committed": not dry_run,
        # 干跑回的是"现在这份"的指纹（可直接当 if_rev 用）；真写回的是写后的指纹。
        # 下一版指纹单列在 rev_after，客户端要串下一批就用它。
        "rev": rev_before if dry_run else rev_after,
        "rev_after": rev_after,
        "changes": changes,
        "clips_created": ctx["created"],
        # v0.8.53：add_track / transition 这两个 op 不产片段，靠这两个键回执
        "tracks_created": ctx.get("tracks", []),
        "transitions": ctx.get("transitions", []),
        # v0.8.55：切机位 / 曲线变速的回执（干跑也回，agent 能先看切到哪、均速多少）
        "angles": ctx.get("angles", []),
        "speed_curves": ctx.get("speed_curves", []),
        "warnings": ctx["warnings"],
        "duration": {"before": before_dur, "after": int(fresh.duration)},
        "fps": int(fresh.fps),
        "state": state,
    }