"""接口层的数据形状与白名单。

字段名一律与 `app/model/project.py` 的 dataclass 同名，客户端不需要翻译层。
数值上下界取模型注释里写死的那套（关键帧属性直接复用 `KF_PROPS`），
不在这里另造一套"接口专用"的宽松范围 —— 否则 AI 塞进 3.0 的 contrast，
检查器滑杆夹回 1.5，两边谁说了算就说不清了。
"""
from __future__ import annotations

import dataclasses
import hashlib
import json
from pathlib import Path
from typing import Any

from ..model.project import (BLEND_CHOICES, FX_NAMES, KF_PROPS, Clip,
                             Project, Track, XFADE_NAMES)

# 接口版本：与 ENGINE_TAG（画面/引擎版本）互不影响，见契约第 13 节
API_VERSION = 1

# 业务码 → HTTP 码（契约第 8 节）。`internal` 是契约表外补的一条：
# 写盘失败、otio 坏了这类"不怪客户端"的错，用 500 而不是硬塞 422
HTTP_OF = {
    "bad_token": 401,
    "forbidden": 403,        # v0.8.43：面板里关掉了「允许 AI 修改工程」
    "bad_request": 400,
    "not_found": 404,
    "busy": 409,
    "stale": 409,            # v0.8.44：if_rev 与当前工程不一致，让客户端重读再算
    "validation_failed": 422,
    "out_of_range": 422,
    "unsupported": 422,
    "rate_limited": 429,
    "render_failed": 500,
    "timeout": 504,
    "internal": 500,
}


class ApiError(Exception):
    """一条 op / 一个请求不成立。`detail` 直接回给客户端，必须说清是哪一条哪个字段。"""

    def __init__(self, code: str, message: str, detail: dict | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.detail = detail or {}

    @property
    def http(self) -> int:
        return HTTP_OF.get(self.code, 422)

    def as_dict(self, request_id: str = "") -> dict:
        out = {"ok": False,
               "error": {"code": self.code, "message": self.message,
                         "detail": self.detail}}
        if request_id:
            out["error"]["request_id"] = request_id
        return out


# ---------------------------------------------------------------- 数值白名单
# 关键帧能打的属性（x/y/scale/rot/opacity/gain …）与检查器滑杆同源
_NUM: dict[str, tuple[float, float]] = {
    k: (float(v[0]), float(v[1])) for k, v in KF_PROPS.items()
}

# 其余"能写但不打关键帧"的数值参数，范围照模型注释
_NUM.update({
    "speed": (0.1, 10.0),          # SPEED_MIN / SPEED_MAX
    "brightness": (-100.0, 100.0),
    "contrast": (0.5, 1.5),
    "saturation": (0.0, 2.0),
    "temp": (-100.0, 100.0),
    "tint": (-100.0, 100.0),
    "sharp": (0.0, 100.0),
    "gamma": (0.5, 2.0),
    "hue": (-180.0, 180.0),
    "hsl_sat": (-100.0, 100.0),
    "hsl_light": (-100.0, 100.0),
    "beauty_smooth": (0.0, 100.0),
    "beauty_whiten": (0.0, 100.0),
    "beauty_rosy": (0.0, 100.0),
    "body_slim": (0.0, 100.0),
    "body_eye": (0.0, 100.0),
    "body_leg": (0.0, 100.0),
    "body_leg_y": (0.30, 0.90),
    "border_w": (0.0, 200.0),
    "shadow_blur": (0.0, 200.0),
    "shadow_dx": (-200.0, 200.0),
    "shadow_dy": (-200.0, 200.0),
    "shadow_opacity": (0.0, 100.0),
    "fade_in": (0.0, 100000.0),
    "fade_out": (0.0, 100000.0),
    "denoise": (0.0, 100.0),
    "pitch": (-12.0, 12.0),
    "pan": (-1.0, 1.0),
    "lut_mix": (0.0, 1.0),
})

# 整数型（帧号 / 像素）字段：写接口按 int 收，浮点值拒掉而不是静默取整
_INT_FIELDS = {"x", "y", "fade_in", "fade_out", "xfade_dur"}

# 布尔开关
_BOOL = {"muted", "flip_h", "flip_v", "reverse", "freeze",
         "border_on", "shadow_on", "beauty_face_on"}

# 字符串 / 枚举 / 结构化
_STR = {"name", "note", "lut"}
_DICT = {"text", "mask", "crop"}
_ENUM = {
    "blend": list(BLEND_CHOICES),
    "xfade": [""] + sorted(XFADE_NAMES.keys()),
}

# fx 用代码表（`project.FX_NAMES` 的键就是引擎吃的 code，"原色"= 空串）
FX_CODES = [c for c in FX_NAMES if c]


def fx_code(value: str) -> str:
    """把特效代码或中文名统一成代码；认不出就报 422（不静默当原色）。"""
    v = (value or "").strip()
    if v in FX_CODES or v == "":
        return v
    for code, label in FX_NAMES.items():
        if label == v:
            return code
    raise ApiError("unsupported", f"不认识的特效：{value}",
                   {"field": "fx", "value": value,
                    "allowed": FX_CODES})


# ---------------------------------------------------------------- 序列化
def _jsonable(value: Any) -> Any:
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, dict):
        return {k: _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    return value


def clip_full(clip: Clip) -> dict:
    """片段全字段（含 hsl7 / wheels / curves / kf / fx_stack / speed_pts …）。

    用户自定义字段将来加进 dataclass 也会自动出现在这里 —— 不维护第二份清单。
    """
    d = dataclasses.asdict(clip)
    d["end"] = clip.end
    return _jsonable(d)


def clip_brief(clip: Clip) -> dict:
    return {"id": clip.id, "name": clip.name, "start": clip.start,
            "dur": clip.dur, "end": clip.end, "src_in": clip.src_in,
            "speed": round(float(clip.speed), 4), "gain": round(float(clip.gain), 2),
            "fx": clip.fx, "xfade": clip.xfade,
            # v0.8.53：转场时长也进摘要 —— agent 读 state 就能判断"这段有没有转场、
            # 多长"，不用再逐段 /v1/clip 拉全字段
            "xfade_dur": int(clip.xfade_dur or 0),
            # v0.8.55：曲线变速与多机位在摘要里就该看得见 —— agent 判断
            # "这段是不是变速曲线 / 有几个机位、现在第几个" 不必逐段拉全字段
            "speed_pts": [round(float(v), 3) for v in (clip.speed_pts or [])],
            "speed_pos": [round(float(v), 3) for v in (clip.speed_pos or [])],
            "mc_live": bool(clip.is_multicam),
            "mc_active": int(clip.mc_active()) if clip.is_multicam else -1,
            "mc_angles": [str(a.get("name") or f"机位 {i + 1}")
                          for i, a in enumerate(clip.mc_angles())],
            "muted": bool(clip.muted), "has_src": bool(clip.src)}


def track_brief(track: Track, clips: list[dict]) -> dict:
    return {"tag": track.tag, "kind": track.kind, "name": track.name,
            "hidden": bool(track.hidden), "muted": bool(track.muted),
            "locked": bool(track.locked), "clips": clips}


def project_rev(project: Project) -> str:
    """工程指纹（10 位十六进制）：内容变一个字段就变，与 path / 文件名无关。

    为什么不用自增计数器：GUI 里用户手也在改，计数器得在每条编辑路径上手动加一，
    漏一处就静默失效；算指纹是"读的人自己算"，不会漏。

    纳入指纹的只有"能影响画面/时间轴"的东西：轨道顺序与开关、每个片段的全部字段
    （`asdict` 递归，将来加字段自动进来）、工程级 fps / 画布 / 入出点 / 主音量 /
    当前序列。序列列表里非激活序列的内容也算 —— 切序列不换指纹但换内容会出问题，
    宁可让它"多算一次"。
    """
    def seq_pack(seq_list) -> list:
        return [{"name": getattr(s, "name", ""),
                 "tracks": [{"tag": t.tag, "kind": t.kind,
                             "hidden": bool(t.hidden), "muted": bool(t.muted),
                             "locked": bool(t.locked),
                             "clips": [dataclasses.asdict(c) for c in t.clips]}
                            for t in (getattr(s, "tracks", []) or [])]}
                for s in (seq_list or [])]

    blob = {
        "fps": int(project.fps),
        "canvas": list(project.canvas()),
        "mark": [int(project.mark_in or 0), int(project.mark_out or 0)],
        "master": round(float(project.master_db or 0.0), 3),
        "seq_index": int(project.seq_index or 0),
        "tracks": [{"tag": t.tag, "kind": t.kind, "name": t.name,
                    "hidden": bool(t.hidden), "muted": bool(t.muted),
                    "locked": bool(t.locked),
                    "clips": [dataclasses.asdict(c) for c in t.clips]}
                   for t in project.tracks],
        "sequences": seq_pack(project.sequences),
    }
    raw = json.dumps(_jsonable(blob), sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.blake2s(raw.encode("utf-8"), digest_size=5).hexdigest()


def state_summary(project: Project, path: str = "", full: bool = False,
                  limit: int = 0, cursor: int = 0) -> dict:
    """`/v1/state` 的返回：默认摘要，`full=1` 才带全字段，可 `limit/cursor` 分页。

    分页按"片段总数"切，游标是片段序号而不是 id —— 客户端只管一路 next 到底，
    中途工程被改也不会漏段（帧号会变，序号不会跳）。
    """
    all_clips = project.all_clips()
    total = len(all_clips)
    start = max(0, int(cursor or 0))
    page = all_clips[start:start + int(limit)] if limit else all_clips[start:]
    picked = {id(c) for c in page}
    tracks = []
    for t in project.tracks:
        rows = [c for c in t.clips if id(c) in picked]
        if not rows and limit:
            continue
        rows.sort(key=lambda c: c.start)
        if full:
            tracks.append(track_brief(t, [clip_full(c) for c in rows]))
        else:
            tracks.append(track_brief(t, [clip_brief(c) for c in rows]))
    nxt = start + len(page)
    seqs = [s.name for s in (project.sequences or [])]
    return {
        "ok": True,
        "rev": project_rev(project),
        "project": {
            "name": project.name,
            "path": str(path or ""),
            "fps": int(project.fps),
            "canvas": list(project.canvas()),
            "duration": int(project.duration),
            "mark_in": int(project.mark_in or 0),
            "mark_out": int(project.mark_out or 0),
            "master_db": float(project.master_db or 0.0),
            "bg_fill": project.bg_fill,
            "seq_index": int(project.seq_index or 0),
            "sequences": seqs,
        },
        "selection": list(project.selection or []),
        "tracks": tracks,
        "counts": {"tracks": len(project.tracks), "clips": total,
                   "scenes": len(project.scenes or []),
                   "markers": len(project.markers or [])},
        "next_cursor": nxt if (limit and nxt < total) else None,
        "truncated": bool(limit and nxt < total),
    }