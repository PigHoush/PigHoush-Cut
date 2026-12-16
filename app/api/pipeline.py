"""阶段 3 · 全自动流水线：一条命令把素材变成成片。

    python -m app.main --pipeline plan.json

plan.json 形状：

    {
      "name": "自动剪辑",
      "media": ["runtime/cache/ai_test/voice.wav", "..."],   // 顺序即时间顺序
      "project": "runtime/cache/pipeline/auto.otio",          // 可选，新工程落盘位置
      "fps": 25,
      "canvas": [1920, 1080],
      "extra_roots": ["D:/素材"],                             // 可选，素材白名单
      "dry_run": false,
      "options": {
        "transcript": {"model": null, "language": "zh", "device": "cpu"},
        "cut":        {"silence": true, "pad_s": 0.08, "min_s": 0.35,
                       "noise_db": "auto", "noise_margin_db": 8,
                       "scenes": false, "threshold": 0.3},
        "caption":    {"enabled": true, "max_chars": 18, "min_frames": 8,
                       "style": {"size": 56, "color": "#FFFFFF", "outline": 2,
                                  "outline_color": "#000000", "align": "center"}},
        "render":     {"enabled": true, "profile": "h264", "out_dir": "runtime/exports",
                       "name": "auto", "burn_sub": true, "audio_on": true}
      }
    }

五段：build（导入 → V1/A1）→ transcribe（逐素材转写）→ cut（按静音剪切 + 可选场景切点）
→ assembly（跨素材转场 / 首尾淡入淡出 / 统一微调）→ caption（字幕入 T1）→ render（出片）。
全程无界面，但**所有改动仍然走 ops.apply_ops**（整批校验、一条不过整批拒绝），
所以流水线自己不做"改一半"的脏写。
"""
from __future__ import annotations

import time
from pathlib import Path

from ..io import otio, probe
from ..model.media import MediaItem
from ..model.project import XFADE_NAMES, empty_project
from . import analysis as analysis_mod
from .ops import apply_ops
from .schema import ApiError

STAGES = ("build", "transcribe", "cut", "assembly", "caption", "render")

# 拼装的调色预设：全片统一、幅度刻意做小（±6 色温、饱和度 1.03~1.06），
# 目的是"几条素材接在一起不像拼的"，不是"给片子上滤镜"。
ASSEMBLY_GRADES = {
    "off": {},
    "neutral": {"contrast": 1.04, "saturation": 1.05},
    "warm": {"temp": 6.0, "contrast": 1.04, "saturation": 1.06},
    "cool": {"temp": -6.0, "contrast": 1.05, "saturation": 1.03},
}

# 拼装层的默认数值 v0.8.56 定稿（契约第 12 节 / 第 20.1 节）：xfade 0.4 s、
# max_ratio 0.2、首尾 fade 0.5/0.6 s、grade=off。这不是"暂时这么写"——
# 它们是从 v0.8.50 起在真实素材上跑出来的口径，agent 拿到
# `/v1/version` 的 `pipeline_defaults` 就该照这个用，别再自己猜。
# 真要改：升版 + CHANGELOG 写清为什么，别静默调数值。
DEFAULT_OPTIONS = {
    "transcript": {},
    "cut":        {"silence": True, "pad_s": 0.08, "min_s": 0.35,
                   "noise_db": "auto", "noise_margin_db": 8,
                   "scenes": False, "threshold": 0.3},
    "assembly": {"enabled": True, "fade": {"in": 0.5, "out": 0.6},
                 "xfade": {"kind": "dissolve", "dur": 0.4, "max_ratio": 0.2},
                 "grade": "off", "audio_fade": 0.12},
    "caption": {"enabled": True, "max_chars": 18, "min_frames": 8,
                "style": {"size": 56, "color": "#FFFFFF", "outline": 2,
                          "outline_color": "#000000", "align": "center"}},
    "render": {"enabled": True, "profile": "h264", "out_dir": "runtime/exports",
               "burn_sub": True, "audio_on": True},
}


# ---------------------------------------------------------------- 小工具
def _ms(t0: float) -> int:
    return int((time.perf_counter() - t0) * 1000)


def _frames(sec: float, fps: int) -> int:
    return int(round(float(sec) * float(fps)))


def _abs(root: Path, p) -> Path:
    q = Path(str(p))
    return q if q.is_absolute() else Path(root) / q


def _tick(report, pct: float, msg: str) -> None:
    if report is None:
        return
    try:
        report(max(0.0, min(100.0, float(pct))), msg)
    except Exception:                       # noqa: BLE001 —— 进度回调不该弄挂流水线
        pass


def _merge(spans):
    out = []
    for a, b in sorted(spans):
        if b <= a:
            continue
        if out and a <= out[-1][1]:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return [(int(a), int(b)) for a, b in out]


def _complement(cuts, total: int):
    """剪切区间取补 → 保留区间（保留区间是"新时间轴"的拼装顺序）。"""
    keep = []
    cur = 0
    for a, b in _merge(cuts):
        a = max(0, min(total, int(a)))
        b = max(0, min(total, int(b)))
        if a > cur:
            keep.append((cur, a))
        cur = max(cur, b)
    if cur < total:
        keep.append((cur, total))
    return keep


def _opts(plan: dict) -> dict:
    raw = plan.get("options") if isinstance(plan.get("options"), dict) else {}
    opts = {}
    for key, base in DEFAULT_OPTIONS.items():
        val = dict(base)
        got = raw.get(key)
        if isinstance(got, dict):
            val.update(got)
        opts[key] = val
    return opts


def _split_text(text: str, max_chars: int):
    """按标点切句，再把超长句按 max_chars 硬切；空串丢弃。"""
    text = (text or "").strip()
    if not text:
        return []
    if max_chars <= 0:
        return [text]
    import re
    parts = [x for x in re.split(r"(?<=[，。！？；,.!?;、])", text) if x.strip()]
    out, buf = [], ""
    for part in parts:
        while len(part) > max_chars:
            if buf:
                out.append(buf)
                buf = ""
            out.append(part[:max_chars])
            part = part[max_chars:]
        if len(buf) + len(part) <= max_chars:
            buf += part
        else:
            if buf:
                out.append(buf)
            buf = part
    if buf:
        out.append(buf)
    return [x.strip() for x in out if x.strip()]


# ---------------------------------------------------------------- 1. build
def _build(plan: dict, root: Path, roots, fps: int, canvas, report) -> tuple:
    media = [str(x) for x in (plan.get("media") or [])]
    if not media:
        raise ApiError("bad_request", "plan.media 要是非空数组", {"field": "media"})
    proj = empty_project(str(plan.get("name") or "自动剪辑"))
    proj.fps = int(fps)
    proj.canvas_w, proj.canvas_h = int(canvas[0]), int(canvas[1])

    ops, items, metas, cursor = [], [], [], 0
    n = max(1, len(media))
    for i, raw in enumerate(media):
        p = _abs(root, raw)
        if not p.exists():
            raise ApiError("not_found", f"素材不存在：{p}",
                           {"field": "media", "value": str(p)})
        info = probe.probe(p, fps)
        track = "A1" if info.kind == "audio" else "V1"
        ops.append({"op": "insert_media", "path": str(p), "track": track,
                    "at": cursor, "name": p.stem})
        metas.append({"path": str(p), "name": p.stem, "kind": info.kind,
                      "dur": int(info.dur), "has_audio": bool(info.has_audio),
                      "track": track, "at": int(cursor)})
        items.append(MediaItem(id=len(items) + 1, name=p.stem, kind=info.kind,
                               dur=int(info.dur), src=str(p),
                               has_audio=bool(info.has_audio)))
        cursor += int(info.dur)
        _tick(report, 2 + 10 * (i + 1) / n, f"导入 {p.name}（{info.dur} 帧）")

    res = apply_ops(proj, ops, root=root, extra_roots=roots,
                    max_ops=max(64, len(ops) + 8))
    created = res.get("clips_created") or []
    if len(created) != len(metas):
        raise ApiError("internal",
                       f"导入后片段数对不上：建了 {len(metas)} 条、回执 {len(created)} 条")
    for meta, c in zip(metas, created):
        meta["clip_id"] = int(c["clip_id"])
    return proj, items, metas, res


# ---------------------------------------------------------------- 2. transcribe
def _transcribe(metas, fps: int, t_opts: dict, work: Path, report, flag=None) -> list:
    """逐素材转写；返回 [(meta, segments 源时间)]。视频没音轨 / 静帧直接跳过。"""
    todo = [m for m in metas
            if m["kind"] == "audio" or (m["kind"] == "video" and m["has_audio"])]
    out = []
    n = max(1, len(todo))
    for i, m in enumerate(todo):
        _tick(report, 15 + 25 * (i + 1) / n, f"转写 {m['name']}")
        d = analysis_mod.run(
            "transcript", fps=fps, src=m["path"],
            params={"model": t_opts.get("model"),
                    "language": (t_opts.get("language") or None),
                    "device": (t_opts.get("device") or None),
                    "words": True},
            report=None, flag=flag, work=work / "wav")
        out.append((m, list(d.get("segments") or [])))
    return out


# ---------------------------------------------------------------- 3. cut
def _silence_spans(metas, fps: int, c_opts: dict, work: Path, report) -> list:
    """各素材的静音段 → 时间轴帧区间（已按 pad_s 收边）。"""
    pad = max(0.0, float(c_opts.get("pad_s", 0.08)))
    pad_f = _frames(pad, fps)
    raw_db = c_opts.get("noise_db", "auto")
    auto = raw_db is None or str(raw_db).strip().lower() in ("auto", "", "none")
    margin = float(c_opts.get("noise_margin_db", 8.0))
    spans = []
    todo = [m for m in metas
            if m["kind"] == "audio" or (m["kind"] == "video" and m["has_audio"])]
    n = max(1, len(todo))
    for i, m in enumerate(todo):
        _tick(report, 42 + 8 * (i + 1) / n, f"找静音 {m['name']}")
        d = analysis_mod.run(
            "silence", fps=fps, src=m["path"],
            params={"noise_db": "auto" if auto else int(raw_db),
                    "noise_margin_db": margin,
                    "min_s": float(c_opts.get("min_s", 0.35))},
            work=work / "wav")
        if auto and report is not None:
            report.append(f"静音阈值 {m['name']}：底噪 {d.get('floor_db')} dB "
                          f"→ 阈值 {d.get('noise_db')} dB（+{int(margin)}）")
        for a, b in (d.get("spans") or []):
            a_f = m["at"] + _frames(a, fps) + pad_f
            b_f = m["at"] + _frames(b, fps) - pad_f
            if b_f - a_f >= 1:
                spans.append((a_f, b_f))
    return _merge(spans)


def _assembly_ops(proj, a_opts: dict, fps: int, report) -> tuple:
    """拼装：跨素材接点插转场、首尾淡入淡出、全片统一微调。返回 (ops, info)。

    只在「不同素材贴齐」的接点插转场。同一个素材被静音切出来的接点不能让画面溶解：
    前后是同一场景的连续两拍，一溶解就是「画面糊了一下」，比硬切更假。
    相邻片段之间有空隙也不插——那种接点要的是黑场，不是溶解，别替用户猜。

    转场时长三重夹：设定值、相邻片段各自 `max_ratio`（默认 20%）。短片段（3 帧花字）
    扛不住 10 帧溶解，夹不住就跳过这一次，宁可硬切。
    """
    v1 = proj.track_by_tag("V1")
    clips = sorted(list(v1.clips), key=lambda c: c.start) if v1 else []
    info = {"clips": len(clips), "xfade": 0, "xfade_skipped": 0,
            "fade_in": 0, "fade_out": 0, "grade": "off", "audio_fade": 0}
    ops: list = []
    if not clips:
        return ops, info
    note = report.append if report is not None else (lambda *_a: None)

    def _clamp(fr: int, dur: int) -> int:
        """淡变不超过片段的三分之一，否则整段就没了。"""
        if dur <= 0:
            return 0
        return max(0, min(int(fr), max(1, int(dur) // 3)))

    # a) 首尾淡入淡出（黑场起、黑场落，成片才有「起落」）
    fade = a_opts.get("fade") or {}
    fin = _clamp(_frames(max(0.0, float(fade.get("in", 0.0))), fps), clips[0].dur)
    fout = _clamp(_frames(max(0.0, float(fade.get("out", 0.0))), fps), clips[-1].dur)
    if fin:
        ops.append({"op": "set_attr", "clip_id": int(clips[0].id),
                    "attrs": {"fade_in": int(fin)}})
        info["fade_in"] = fin
        note(f"开场淡入 {fin} 帧（{fin / fps:.2f}s）")
    if fout:
        ops.append({"op": "set_attr", "clip_id": int(clips[-1].id),
                    "attrs": {"fade_out": int(fout)}})
        info["fade_out"] = fout
        note(f"收尾淡出 {fout} 帧（{fout / fps:.2f}s）")

    # b) 跨素材转场
    xf = a_opts.get("xfade") or {}
    kind = str(xf.get("kind") or "").strip()
    if kind:
        if kind not in XFADE_NAMES:
            raise ApiError("unsupported", f"转场不认识：{kind}",
                           {"field": "assembly.xfade.kind", "value": kind,
                            "allowed": sorted(XFADE_NAMES)})
        base = max(2, _frames(float(xf.get("dur", 0.4)), fps))
        ratio = min(0.5, max(0.05, float(xf.get("max_ratio", 0.2))))
        for prev, cur in zip(clips, clips[1:]):
            if prev.src == cur.src or int(prev.end) != int(cur.start):
                info["xfade_skipped"] += 1
                continue
            d = min(base, int(cur.dur * ratio), int(prev.dur * ratio))
            if d < 2:
                info["xfade_skipped"] += 1
                continue
            ops.append({"op": "set_attr", "clip_id": int(cur.id),
                        "attrs": {"xfade": kind, "xfade_dur": int(d)}})
            info["xfade"] += 1
        if info["xfade"]:
            note(f"跨素材接点插{XFADE_NAMES[kind]} {info['xfade']} 处"
                          f"（每次 ≤{base} 帧且 ≤ 相邻片段 {int(ratio * 100)}%，"
                          f"跳过 {info['xfade_skipped']} 处）")

    # c) 全片统一微调（幅度刻意小，只为「不像拼的」）
    g = str(a_opts.get("grade") or "off").strip().lower()
    if g not in ASSEMBLY_GRADES:
        raise ApiError("unsupported", f"调色预设不认识：{g}",
                       {"field": "assembly.grade", "value": g,
                        "allowed": sorted(ASSEMBLY_GRADES)})
    attrs = ASSEMBLY_GRADES[g]
    if attrs:
        for c in clips:
            ops.append({"op": "set_attr", "clip_id": int(c.id), "attrs": dict(attrs)})
        info["grade"] = g
        note("全片统一微调 " + g + "：" +
                      ", ".join(f"{k}={v}" for k, v in attrs.items()))

    # d) 音频首尾淡变，切掉起播/收尾那一下爆音
    af = _frames(max(0.0, float(a_opts.get("audio_fade", 0.0))), fps)
    a1 = proj.track_by_tag("A1")
    aclips = sorted(list(a1.clips), key=lambda c: c.start) if a1 else []
    if af and aclips:
        fi = _clamp(af, aclips[0].dur)
        fo = _clamp(max(af, _frames(0.16, fps)), aclips[-1].dur)
        if len(aclips) == 1:
            one = {}
            if fi:
                one["fade_in"] = int(fi)
            if fo:
                one["fade_out"] = int(fo)
            if one:
                ops.append({"op": "set_attr", "clip_id": int(aclips[0].id),
                            "attrs": one})
                info["audio_fade"] = 1
        else:
            if fi:
                ops.append({"op": "set_attr", "clip_id": int(aclips[0].id),
                            "attrs": {"fade_in": int(fi)}})
            if fo:
                ops.append({"op": "set_attr", "clip_id": int(aclips[-1].id),
                            "attrs": {"fade_out": int(fo)}})
            info["audio_fade"] = (1 if fi else 0) + (1 if fo else 0)
        if info["audio_fade"]:
            note(f"音频首尾淡变 {max(fi, fo)} 帧（防爆音）")

    return ops, info


def _rebuild_ops(proj, keep, report) -> list:
    """把每条轨按保留区间重排：先删原片段，再按新位置重新插。

    只重排"有源文件"的片段；文字 / 调整层不参与静音剪切（本来也没有声音）。
    """
    total = int(proj.duration)
    new_starts, pos = [], 0
    for a, b in keep:
        new_starts.append((a, b, pos))
        pos += (b - a)
    if not new_starts:
        raise ApiError("validation_failed",
                       "静音剪切把整条时间线切空了（检查 noise_db / min_s）")

    ops = []
    for t in proj.tracks:
        for c in list(t.clips):
            if not c.src:
                continue
            ops.append({"op": "remove_clip", "clip_id": int(c.id)})

    skipped = 0
    for t in proj.tracks:
        for c in list(t.clips):
            if not c.src:
                if c.start < total:
                    skipped += 1
                continue
            for a, b, new in new_starts:
                s, e = max(int(c.start), a), min(int(c.end), b)
                if e - s < 1:
                    continue
                ops.append({"op": "insert_media", "path": c.src, "track": t.tag,
                            "at": new + (s - a), "src_in": int(c.src_in) + (s - int(c.start)),
                            "dur": e - s, "name": c.name})
    if skipped:
        report.append(f"{skipped} 条无源片段（文字/调整层）没参与静音剪切")
    return ops


def _map_range(f0: int, f1: int, keep) -> list:
    """旧时间轴区间 → 新时间轴区间（穿过剪切点就断成多段）。"""
    out = []
    pos = 0
    for a, b in keep:
        s, e = max(int(f0), a), min(int(f1), b)
        if e - s >= 1:
            out.append((pos + (s - a), pos + (e - a)))
        pos += (b - a)
    return out


# ---------------------------------------------------------------- 4. caption
def _word_rows(words, pieces, fps: int) -> list:
    """按词级时间把字幕块逐个落到 [起, 止]（秒）。

    words 是 whisper 的 `[[start, end, word], ...]`；按字符数把块和词对上：
    够 chars 就收口，所以块边界落在词边界上（中文里一个词通常是 1~2 个字）。
    词表比正文短时，剩下的块用 0.4 s 兜底，不再乱猜时间。
    """
    rows, wi, n = [], 0, len(words)
    for piece in pieces:
        need, got, a, b = len(piece), 0, None, None
        while wi < n and got < need:
            w = words[wi]
            wlen = max(1, len(str(w[2])))
            if a is None:
                a = float(w[0])
            b = float(w[1])
            got += wlen
            wi += 1
        if a is None:
            a = rows[-1][1] if rows else 0.0
            b = a + 0.4
        rows.append((a, max(a, b), piece))
    return rows


def _cue_rows(seg, base: int, fps: int, src_frames: int, max_chars: int) -> list:
    """一条 segment → 字幕块 [(起帧, 止帧, 文字)]（绝对时间轴帧）。

    优先用词级时间（ai_jobs 的 word_timestamps）；没有词表、或词表字符数与正文
    差得太多（老缓存来自别的引擎）就退回按字数均分 —— 以前就是这么算的。
    """
    t0 = max(0.0, float(seg.get("start") or 0.0))
    t1 = min(src_frames / float(fps), float(seg.get("end") or 0.0))
    text = str(seg.get("text") or "")
    if t1 <= t0 or not text.strip():
        return []
    pieces = _split_text(text, max_chars)
    if not pieces:
        return []
    f0 = base + _frames(t0, fps)
    f1 = max(f0 + 1, base + _frames(t1, fps))

    words = [w for w in (seg.get("words") or [])
             if isinstance(w, (list, tuple)) and len(w) >= 3]
    wchars = sum(len(str(w[2])) for w in words)
    if words and wchars >= max(1, int(len(text) * 0.8)):
        rows = _word_rows(words, pieces, fps)
        if rows:
            out = []
            for a, b, t in rows:
                fa = base + _frames(a, fps)
                fb = max(fa + 1, base + _frames(b, fps))
                if fa >= f1:                     # 词级时间越过了片段实际结束点
                    continue
                out.append((max(fa, f0), min(fb, f1), t))
            if out:
                return out

    weight = sum(len(x) for x in pieces) or 1
    span = max(1, f1 - f0)
    rows, at = [], f0
    for i, piece in enumerate(pieces):
        share = max(1, int(round(span * len(piece) / weight)))
        dur = share if i < len(pieces) - 1 else max(1, f1 - at)
        rows.append((at, at + dur, piece))
        at += dur
    return rows


def _caption_ops(segments, keep, fps: int, c_opts: dict) -> tuple:
    if not c_opts.get("enabled", True):
        return [], 0
    max_chars = int(c_opts.get("max_chars", 18))
    min_frames = max(1, int(c_opts.get("min_frames", 8)))
    style = dict(DEFAULT_OPTIONS["caption"]["style"])
    if isinstance(c_opts.get("style"), dict):
        style.update(c_opts["style"])

    rows = []
    for m, segs in segments:
        base = int(m["at"])
        src_frames = int(m["dur"])
        for s in segs:
            rows.extend(_cue_rows(s, base, fps, src_frames, max_chars))

    rows.sort(key=lambda r: r[0])
    ops, prev_end, dropped = [], 0, 0
    total = _timeline_len(keep)
    for a, b, text in rows:
        for (na, nb) in _map_range(a, max(a + 1, b), keep):
            at = max(na, prev_end)                   # 后一条不许压住前一条
            if at >= total:
                dropped += 1
                continue
            dur = max(min_frames, nb - na)
            ops.append({"op": "add_text", "text": text, "at": at, "dur": max(1, dur),
                        "track": "T1", "style": style})
            prev_end = at + max(1, dur)
    return ops, dropped


def _timeline_len(keep) -> int:
    return sum(b - a for a, b in keep)


# ---------------------------------------------------------------- 5. render
def _render(proj, root: Path, r_opts: dict, report, timeout_s: float = 3600.0) -> dict:
    from PySide6.QtCore import QCoreApplication, QEventLoop, QTimer
    from ..engine.exporter import Exporter, PROFILES

    if QCoreApplication.instance() is None:
        raise ApiError("internal",
                       "出片要有 QCoreApplication 事件循环（--pipeline 入口已经建了）")
    profile = str(r_opts.get("profile") or "h264")
    if profile not in PROFILES:
        raise ApiError("unsupported", f"不认识的编码档：{profile}",
                       {"field": "render.profile", "value": profile,
                        "allowed": sorted(PROFILES)})
    out_dir = r_opts.get("out_dir") or (root / "runtime" / "exports")
    out_dir = _abs(root, out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    exp = Exporter(root)
    loop = QEventLoop()
    done = {"path": "", "msg": "", "ok": False}

    def on_done(path=""):
        done["ok"], done["path"] = True, str(path or "")
        loop.quit()

    def on_fail(msg=""):
        done["msg"] = str(msg or "")
        loop.quit()

    exp.progress.connect(lambda p: _tick(report, 75 + 20 * max(0.0, min(1.0, float(p) / 100.0)),
                                         f"出片 {int(p)}%"))
    exp.finished.connect(on_done)
    exp.failed.connect(on_fail)
    kwargs = dict(job=profile,
                  out_dir=out_dir,
                  burn_sub=bool(r_opts.get("burn_sub", True)),
                  audio_on=bool(r_opts.get("audio_on", True)))
    if r_opts.get("name"):
        kwargs["name"] = str(r_opts["name"])
    if r_opts.get("canvas"):
        kwargs["canvas"] = (int(r_opts["canvas"][0]), int(r_opts["canvas"][1]))
    t0 = time.perf_counter()
    exp.start(proj, **kwargs)
    guard = QTimer()
    guard.setSingleShot(True)
    guard.timeout.connect(loop.quit)
    guard.start(int(timeout_s * 1000))
    loop.exec()
    sec = round(time.perf_counter() - t0, 1)
    if not done["ok"]:
        raise ApiError("render_failed",
                       f"出片失败：{done['msg'] or '超时或被取消'}", {"ms": int(sec * 1000)})
    p = Path(done["path"])
    return {"path": str(p), "bytes": p.stat().st_size if p.exists() else 0, "sec": sec}


# ---------------------------------------------------------------- 主流程
def run(plan: dict, *, root, work=None, dry_run: bool = False,
        report=None, flag=None) -> dict:
    """跑一遍流水线，返回报告（可直接 json.dumps）。"""
    if not isinstance(plan, dict):
        raise ApiError("bad_request", "plan 要是对象")
    root = Path(root)
    work = Path(work or (root / "runtime" / "cache" / "pipeline"))
    work.mkdir(parents=True, exist_ok=True)
    fps = max(1, int(plan.get("fps") or 25))
    canvas = plan.get("canvas") or [1920, 1080]
    if (not isinstance(canvas, (list, tuple)) or len(canvas) != 2):
        raise ApiError("bad_request", "canvas 要是 [w, h]", {"field": "canvas"})
    canvas = (int(canvas[0]), int(canvas[1]))
    roots = [Path(x) for x in (plan.get("extra_roots") or [])]
    opts = _opts(plan)
    dry = bool(dry_run or plan.get("dry_run"))
    notes: list[str] = []
    stages: dict = {}

    # 1) build
    t0 = time.perf_counter()
    proj, items, metas, res = _build(plan, root, roots, fps, canvas, report)
    stages["build"] = {"ms": _ms(t0), "clips": len(metas),
                       "frames": int(proj.duration), "sec": round(proj.duration / fps, 2)}
    _tick(report, 15, "导入完成")

    # 2) transcribe
    t0 = time.perf_counter()
    if opts["transcript"].get("enabled", True):
        segments = _transcribe(metas, fps, opts["transcript"], work, report, flag)
    else:
        segments = []
        notes.append("options.transcript.enabled=false：没转写，字幕段为空")
    stages["transcribe"] = {"ms": _ms(t0),
                            "sources": len(segments),
                            "segments": sum(len(s) for _, s in segments)}

    # 3) cut
    t0 = time.perf_counter()
    before = int(proj.duration)
    keep = [(0, before)]
    cuts = []
    if opts["cut"].get("silence", True):
        cuts = _silence_spans(metas, fps, opts["cut"], work, report)
        if cuts:
            keep = _complement(cuts, before)
            ops = _rebuild_ops(proj, keep, notes)
            apply_ops(proj, ops, root=root, extra_roots=roots, max_ops=10 ** 6)
    if opts["cut"].get("scenes"):
        _tick(report, 52, "找场景切点")
        d = analysis_mod.run("scenes", project=proj, fps=fps,
                             params={"threshold": float(opts["cut"].get("threshold", 0.3))})
        frames = sorted({int(x) for x in (d.get("frames") or []) if 0 < int(x) < proj.duration})
        sop = []
        for f in frames:
            hit = next((c for c in proj.track_by_tag("V1").clips
                        if c.start < f < c.end), None) if proj.track_by_tag("V1") else None
            if hit is not None:
                sop.append({"op": "split", "clip_id": int(hit.id), "at": f})
        if sop:
            apply_ops(proj, sop, root=root, extra_roots=roots, max_ops=10 ** 6)
        stages["scenes"] = {"frames": len(frames), "splits": len(sop)}
    stages["cut"] = {"ms": _ms(t0), "cuts": len(cuts),
                     "before": before, "after": int(proj.duration),
                     "removed": before - int(proj.duration)}

    # 3.5) assembly：拼装设计（转场 / 首尾淡变 / 统一微调）
    t0 = time.perf_counter()
    if opts["assembly"].get("enabled", True):
        asm_ops, asm_info = _assembly_ops(proj, opts["assembly"], fps, notes)
        if asm_ops:
            _tick(report, 58, f"拼装 {len(asm_ops)} 项")
            apply_ops(proj, asm_ops, root=root, extra_roots=roots, max_ops=10 ** 6)
        stages["assembly"] = {"ms": _ms(t0), **asm_info}
    else:
        notes.append("options.assembly.enabled=false：不做转场 / 淡入淡出 / 调色")
        stages["assembly"] = {"ms": _ms(t0), "clips": 0}

    # 4) caption
    t0 = time.perf_counter()
    cap_ops, dropped = _caption_ops(segments, keep, fps, opts["caption"])
    if cap_ops:
        _tick(report, 60, f"字幕入轨 {len(cap_ops)} 条")
        apply_ops(proj, cap_ops, root=root, extra_roots=roots, max_ops=10 ** 6)
    stages["caption"] = {"ms": _ms(t0), "count": len(cap_ops), "dropped": dropped}

    project_path = _abs(root, plan.get("project")
                        or (work / f"{proj.name}-{time.strftime('%H%M%S')}.otio"))
    render_info = {}
    if dry:
        notes.append("dry_run：工程与成片都没落盘")
    else:
        t0 = time.perf_counter()
        from .server import save_with_backup
        save_with_backup(proj, items, project_path)
        stages["save"] = {"ms": _ms(t0), "path": str(project_path)}
        if opts["render"].get("enabled", True):
            t0 = time.perf_counter()
            render_info = _render(proj, root, opts["render"], report)
            stages["render"] = {"ms": _ms(t0), **render_info}
            _tick(report, 100, "完成")
        else:
            notes.append("options.render.enabled=false：只出工程，不出片")

    return {
        "ok": True,
        "dry_run": bool(dry),
        "project": str(project_path),
        "fps": fps,
        "canvas": list(canvas),
        "media": [{k: m[k] for k in ("path", "kind", "dur", "track", "at", "clip_id")
                   if k in m} for m in metas],
        "timeline": {"frames": int(proj.duration), "sec": round(proj.duration / fps, 2),
                     "before_frames": before, "before_sec": round(before / fps, 2)},
        "cuts": [list(c) for c in cuts],
        "render": render_info,
        "stages": stages,
        "notes": notes,
        "engine": _engine_tag(),
    }


def _engine_tag() -> str:
    try:
        from ..engine.compositor import ENGINE_TAG
        return ENGINE_TAG
    except Exception:                       # noqa: BLE001
        return ""