"""AI 真引擎（P3）：自动字幕 / 去水词 / 场景切分 / 按脚本对齐

设计约束（用户明确要求）：
- **模型只认工程内一份** `runtime\\models\\whisper\\<档位>\\`，`local_files_only=True`，
  不联网、不读 HF 缓存、不依赖别处的模型目录。
- 四项能力都是真的：Whisper 转写（faster-whisper / CTranslate2）、ffmpeg 静音检测、
  ffmpeg 场景切换检测、difflib 文本对齐。
- 整条「时间轴混音」先落一条 16 kHz 单声道 wav（按片段 start/src_in/dur 摆位），
  转写回来的时间戳就是时间轴绝对秒，可直接换算成帧。

UI 侧只负责状态机与落工程；重活都在 `AiRunner` 的后台线程里，可取消。
"""
from __future__ import annotations

import copy
import hashlib
import inspect
import json
import os
import re
import shutil
import subprocess
import threading
from difflib import SequenceMatcher
from pathlib import Path

from PySide6.QtCore import QObject, Signal
from ..proc import run as _run      # 无控制台黑窗
from ..proc import tool as _tool_path   # v0.8.11：唯一的 ffmpeg/ffprobe 定位
from ..roots import ROOT  # noqa: E402  —— 打包后根目录由 exe 位置决定

MODEL_ROOT = ROOT / "runtime" / "models" / "whisper"
CACHE = ROOT / "runtime" / "cache" / "ai"

# 一个档位目录里必须齐全的文件（faster-whisper CT2 格式）
REQUIRED = ("model.bin", "config.json", "tokenizer.json", "vocabulary.txt")

DEFAULT_MODEL = os.environ.get("PIGCUT_WHISPER", "medium")
LANGUAGE = os.environ.get("PIGCUT_WHISPER_LANG", "zh")
SR = 16000

# 精度从高到低；默认走最靠前的那个"工程里真下齐了"的档位
TIERS = ("large-v3", "medium", "small", "base", "tiny")

# 中文填充词（去水词用，按长词优先匹配）
FILLERS = ("就是说", "然后呢", "那个", "这个", "就是", "然后", "其实", "所以",
           "呃", "嗯", "啊", "哦", "唉", "呀", "嘛")

_MODELS: dict = {}
_PROBE_CACHE: dict = {}


class Cancelled(Exception):
    pass


# ---------------------------------------------------------------- 模型 / 工具
def models() -> list[dict]:
    """工程内已有、且文件齐全的档位"""
    out = []
    if not MODEL_ROOT.exists():
        return out
    for d in sorted(MODEL_ROOT.iterdir()):
        if not d.is_dir():
            continue
        miss = [f for f in REQUIRED if not (d / f).exists()]
        size = sum(p.stat().st_size for p in d.rglob("*") if p.is_file())
        out.append({"name": d.name, "path": str(d), "ok": not miss,
                    "missing": miss, "mb": round(size / 1024 / 1024, 1)})
    return out


def model_path(name: str | None = None) -> Path:
    name = (name or DEFAULT_MODEL).strip()
    p = MODEL_ROOT / name
    miss = [f for f in REQUIRED if not (p / f).exists()]
    if miss:
        raise RuntimeError(
            f"缺少 Whisper 模型：{p}\\ 缺 {' / '.join(miss)}。"
            f"把整套模型目录放进 runtime\\models\\whisper\\{name}\\ 即可（不联外网）。")
    return p


def best_model() -> str:
    """按精度优先挑一个工程里已经下齐的档位；一个都没有就返回默认名（随后会报缺模型）"""
    for name in TIERS:
        p = MODEL_ROOT / name
        if all((p / f).exists() for f in REQUIRED):
            return name
    return DEFAULT_MODEL


def ff() -> str:
    """ffmpeg 定位（v0.8.11 起统一走 app.proc.tool，不再只看 PATH）。"""
    return _tool_path("ffmpeg")


def _probe(src: str):
    from ..io import probe
    key = (src, os.path.getmtime(src) if os.path.exists(src) else 0)
    if key not in _PROBE_CACHE:
        _PROBE_CACHE[key] = probe.probe(src)
    return _PROBE_CACHE[key]


def _load(name: str | None, device: str | None = None):
    """按档位缓存 WhisperModel；CPU 默认 int8，CUDA 默认 float16"""
    path = model_path(name)
    device = device or os.environ.get("PIGCUT_AI_DEVICE", "cpu")
    key = (str(path), device)
    if key in _MODELS:
        return _MODELS[key]
    from faster_whisper import WhisperModel
    compute = os.environ.get("PIGCUT_AI_COMPUTE") or (
        "float16" if device.startswith("cuda") else "int8")
    m = WhisperModel(str(path), device=device, compute_type=compute,
                     cpu_threads=max(4, (os.cpu_count() or 8) // 2))
    _MODELS[key] = m
    return m


# ---------------------------------------------------------------- 整条混音
def _audio_parts(project, fps: int):
    """时间轴上所有"有声"的片段：音频轨 + 带音轨的视频/画中画"""
    parts = []
    for c in project.all_clips():
        if c.muted or not c.src:
            continue
        if c.track not in ("voice", "bgm", "video", "overlay"):
            continue
        if not Path(c.src).exists():
            continue
        try:
            info = _probe(c.src)
        except Exception:
            continue
        if not info.has_audio:
            continue
        a = c.src_in / fps
        b = (c.src_in + c.dur) / fps
        parts.append((c, max(0.0, a), max(0.02, b - a), c.start * 1000 / fps, c.gain))
    return parts


def timeline_signature(project, fps: int = 25) -> str:
    """决定缓存命中的签名：谁、从哪、多长、放在哪、多响"""
    rows = []
    for c in project.all_clips():
        if c.track in ("voice", "bgm", "video", "overlay") and c.src and not c.muted:
            rows.append([c.src, c.src_in, c.dur, c.start, round(c.gain, 2)])
    rows.sort()
    raw = json.dumps(rows, ensure_ascii=False) + f"|{fps}"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]


def mix_audio(project, out: Path, fps: int = 25, report=None) -> Path | None:
    """把整条时间轴的可用音轨混成 16 kHz 单声道 wav；没有任何声音返回 None"""
    parts = _audio_parts(project, fps)
    if not parts:
        return None
    out.parent.mkdir(parents=True, exist_ok=True)
    cmd = [ff(), "-y", "-v", "error"]
    for c, a, ln, _ms, _g in parts:
        cmd += ["-ss", f"{a:.3f}", "-t", f"{ln:.3f}", "-i", str(c.src)]
    chains = []
    for i, (c, _a, ln, ms, g) in enumerate(parts):
        f = (f"[{i}:a]aresample={SR},aformat=sample_fmts=s16:channel_layouts=mono,")
        f += f"atrim=0:{ln:.3f},asetpts=PTS-STARTPTS,"
        if abs(g) > 0.01:
            f += f"volume={g:+.2f}dB,"
        f += f"adelay={int(ms)}"
        chains.append(f + f"[a{i}]")
    mix = (f"{''.join(f'[a{i}]' for i in range(len(parts)))}"
           f"amix=inputs={len(parts)}:duration=longest:normalize=0[out]")
    cmd += ["-filter_complex", ";".join(chains + [mix]), "-map", "[out]",
            "-ac", "1", "-ar", str(SR), "-c:a", "pcm_s16le", str(out)]
    if report:
        report(6, "混出整条音轨…")
    r = _run(cmd, capture_output=True, text=True)
    if r.returncode != 0 or not out.exists() or out.stat().st_size < 1024:
        raise RuntimeError(f"混音失败：{(r.stderr or '').strip()[-500:]}")
    return out


def _ensure_mix(project, report=None, fps: int = 25) -> Path:
    sig = timeline_signature(project, fps)
    wav = CACHE / f"{sig}.wav"
    if wav.exists() and wav.stat().st_size > 1024:
        return wav
    got = mix_audio(project, wav, fps, report)
    if got is None:
        raise RuntimeError("工程里没有可转写的声音（音频轨为空，或视频素材都没有音轨）")
    return wav


# ---------------------------------------------------------------- 转写
CHUNK_AFTER = 90.0      # 音轨超过这个秒数才分块（短视频行走旧逻辑，行为不变）
CHUNK_SEC = 60.0        # 目标块长
CHUNK_SEEK = 8.0        # 在目标边界前后这么多秒里找最安静的位置

def read_16k(wav: Path):
    """把 16k 单声道 PCM 读成 float32 数组。

    为什么不直接让 faster-whisper 读文件：它走 av 解码，而 av 19 起删了
    `metadata_errors` 参数，1.2.1 的 decode_audio 会直接 TypeError。
    我们混出来的 wav 本来就是 16k/mono/s16，用标准库读最稳、也少一个依赖面。
    """
    import numpy as np
    import wave
    with wave.open(str(wav), "rb") as w:
        if w.getframerate() != SR or w.getnchannels() != 1:
            raise RuntimeError(f"混音格式不对：{w.getframerate()}Hz / {w.getnchannels()}ch")
        raw = w.readframes(w.getnframes())
    if not raw:
        raise RuntimeError("混出的音轨是空的")
    return np.frombuffer(raw, dtype="<i2").astype("float32") / 32768.0


def _wav_sec(wav: Path) -> float:
    """只读 wav 头拿时长（不解码），用来决定要不要分块"""
    import wave
    with wave.open(str(wav), "rb") as w:
        return w.getnframes() / max(1, w.getframerate())


def _quiet_cuts(audio, chunk_sec: float = CHUNK_SEC, seek: float = CHUNK_SEEK) -> list[int]:
    """在目标块边界附近找最安静的 20 ms 帧当切点。

    为什么不是硬按 60 s 切：切点落在词中间会把一句话劈成两截，前块只剩半句、
    后块凭空多出半句。往 ±8 s 里找能量最低处，绝大多数片子都能落在句间停顿上。
    """
    import numpy as np
    hop = int(SR * 0.02)
    total = len(audio)
    dur = total / SR
    if dur <= chunk_sec + seek * 2:
        return []
    nf = total // hop
    rms = np.abs(audio[:nf * hop]).reshape(nf, hop).mean(axis=1)
    cuts, target = [], chunk_sec
    while target < dur - chunk_sec / 2:
        lo = max(0, int((target - seek) * SR) // hop)
        hi = min(nf, int((target + seek) * SR) // hop)
        if hi - lo < 3:
            break
        k = lo + int(np.argmin(rms[lo:hi]))
        if k * hop <= 0:
            break
        cuts.append(k * hop)
        target = k * hop / SR + chunk_sec
    return cuts


def _dedup_join(segs: list[dict]) -> list[dict]:
    """块边界上万一重复报了同一句（静音点不明显时），丢掉后一条"""
    out: list[dict] = []
    for s in segs:
        if out:
            p = out[-1]
            if (s["start"] < p["end"] - 0.02
                    and _norm(s["text"]) == _norm(p["text"])):
                continue
        out.append(s)
    return out


def transcribe(wav: Path, model: str | None = None, language: str | None = LANGUAGE,
               report=None, flag=None, cached=True,
               chunk_after: float | None = None,
               device: str | None = None) -> dict:
    """faster-whisper 转写：返回 {segments, language, duration, cached, mode, chunks}

    超过 `CHUNK_AFTER` 秒的音轨自动分块（每块约 60 s，切点取静音）：
    实测 5 min 素材 small 整段 317.88 s → 分 5 块 249.18 s（快 22%），
    而且进度按块推进，长片上不会长时间停在一个数字。
    短视频（≤90 s）仍走整段路径，行为和以前完全一致；`chunk_after=0` 可强制整段。
    """
    try:
        dur0 = _wav_sec(wav)
    except Exception:
        dur0 = 0.0
    lim = CHUNK_AFTER if chunk_after is None else chunk_after
    want_chunk = bool(lim) and dur0 > lim
    if cached:
        js = wav.with_suffix(".json")
        if js.exists():
            try:
                data = json.loads(js.read_text(encoding="utf-8"))
                mode = data.get("mode", "full")
                if (data.get("segments") and data.get("model") == (model or DEFAULT_MODEL)
                        and data.get("lang_req") == (language or "auto")
                        and mode == ("chunk" if want_chunk else "full")):
                    if report:
                        report(30, "命中转写缓存…")
                    return data
            except Exception:
                pass
    m = _load(model, device)
    audio = read_16k(wav)
    if report:
        report(12, "加载模型…")
    kw = dict(language=(language or None), beam_size=5, vad_filter=True,
              vad_parameters={"min_silence_duration_ms": 300},
              word_timestamps=True, condition_on_previous_text=False)
    segs: list[dict] = []
    lang = language
    n_chunks = 1
    if want_chunk:
        spans = [0] + _quiet_cuts(audio) + [len(audio)]
        while len(spans) > 2 and spans[-1] - spans[-2] < SR * 1.0:
            spans.pop(-2)                      # 尾巴不足 1 s 就并进上一块，别单开一小块
        n_chunks = len(spans) - 1
        for i in range(n_chunks):
            a, b = spans[i], spans[i + 1]
            base = a / SR
            part = (b - a) / SR
            it, info = m.transcribe(audio[a:b], **kw)
            lang = getattr(info, "language", lang)
            for s in it:
                if flag is not None and flag.get("stop"):
                    raise Cancelled()
                txt = (s.text or "").strip()
                if txt:
                    segs.append({
                        "start": round(base + float(s.start), 3),
                        "end": round(base + float(s.end), 3), "text": txt,
                        "words": [[round(base + float(w.start), 3),
                                   round(base + float(w.end), 3),
                                   (w.word or "").strip()] for w in (s.words or [])],
                    })
                if report:
                    frac = (i + min(1.0, float(s.end) / max(0.1, part))) / n_chunks
                    report(min(92, 20 + int(frac * 70)),
                           f"转写 {base + float(s.end):.1f}s（第 {i + 1}/{n_chunks} 块）…")
        segs = _dedup_join(segs)
    else:
        segs_iter, info = m.transcribe(audio, **kw)
        lang = getattr(info, "language", lang)
        total = float(getattr(info, "duration", 0) or 0) or 1.0
        for s in segs_iter:
            if flag is not None and flag.get("stop"):
                raise Cancelled()
            txt = (s.text or "").strip()
            if txt:
                segs.append({
                    "start": round(float(s.start), 3), "end": round(float(s.end), 3),
                    "text": txt,
                    "words": [[round(float(w.start), 3), round(float(w.end), 3),
                               (w.word or "").strip()] for w in (s.words or [])],
                })
            if report:
                report(min(92, 20 + int(float(s.end) / total * 70)), f"转写 {s.end:.1f}s…")
    data = {"segments": segs, "language": lang,
            "duration": round(len(audio) / SR, 3), "model": (model or DEFAULT_MODEL),
            "lang_req": (language or "auto"),
            "mode": "chunk" if want_chunk else "full", "chunks": n_chunks}
    try:
        wav.with_suffix(".json").write_text(json.dumps(data, ensure_ascii=False),
                                            encoding="utf-8")
    except Exception:
        pass
    return data


def segments_to_clips(segs: list[dict], fps: int = 25, track: str = "caption",
                      start_id: int = 1) -> list:
    from ..model.project import Clip
    clips, cid = [], start_id
    for s in segs:
        a = int(round(s["start"] * fps))
        b = int(round(s["end"] * fps))
        if b - a < 4:
            b = a + 4
        clips.append(Clip(id=cid, name=s["text"], start=a, dur=b - a, track=track))
        cid += 1
    return clips


# ---------------------------------------------------------------- 静音 / 水词
def noise_floor(wav: Path) -> dict:
    """量素材底噪：按 0.1 s 一窗取 RMS + Peak，用一维 2-means 分出「非说话窗 / 说话窗」，
    低簇的**峰值中位数**当底噪，高簇的 RMS 中位数当说话电平。

    为什么要量：`silencedetect` 的阈值写死 -32 dB，碰上小音量录音会把整条人声都算成
    「静音」（一刀全剪），碰上响 BGM 又检不到停顿。底噪是素材自己的属性，得先量。

    为什么看 Peak 而不是 RMS：`silencedetect` 判的是窗内幅度是否低于阈值，实测对一个
    底噪 -48.6 dB（RMS）的素材，-39 dB 只检到 0.5 s、-32 dB 却能检满 4.8 s —— 决定检出
    的是峰而不是均值。所以阈值取在底噪峰值之上。
    返回 `{"floor_db", "speech_db", "windows", "split_db"}`。
    """
    cmd = [ff(), "-v", "info", "-nostats", "-i", str(wav), "-af",
           "asetnsamples=n=1600:p=0,astats=metadata=1:reset=1,ametadata=print",
           "-f", "null", "-"]
    r = _run(cmd, capture_output=True, text=True)
    err = r.stderr or ""

    def _nums(key):
        # 纯静音窗 ffmpeg 打的是 -inf / nan，必须当成极低值接住：
        # 直接丢掉会把「最安静的那几窗」从统计里摘掉，底噪就量高了。
        out = []
        for x in re.findall(rf"Overall\.{key}=(-?inf|-?nan|-?\d+(?:\.\d+)?)", err):
            x = x.strip()
            if x in ("-inf", "inf", "nan", "-nan"):
                out.append(-120.0)
            else:
                out.append(float(x))
        return out

    rms = _nums("RMS_level")
    peak = _nums("Peak_level")
    n = min(len(rms), len(peak))
    if n == 0:
        return {"floor_db": -70.0, "speech_db": -20.0, "windows": 0, "split_db": None}
    rms, peak = rms[:n], peak[:n]
    order = sorted(range(n), key=lambda i: rms[i])
    if n < 8:
        return {"floor_db": round(max(peak[i] for i in order[:max(1, n // 2)]), 1),
                "speech_db": round(max(rms), 1), "windows": n, "split_db": None}
    # 在 RMS 上分两簇（初始化取 10% / 90% 分位）
    cl = rms[order[int(n * 0.1)]]
    ch = rms[order[min(n - 1, int(n * 0.9))]]
    for _ in range(20):
        mid = (cl + ch) / 2.0
        low = [i for i in range(n) if rms[i] <= mid]
        high = [i for i in range(n) if rms[i] > mid]
        if not low or not high:
            break
        nl = sum(rms[i] for i in low) / len(low)
        nh = sum(rms[i] for i in high) / len(high)
        if abs(nl - cl) < 0.01 and abs(nh - ch) < 0.01:
            cl, ch = nl, nh
            break
        cl, ch = nl, nh
    mid = (cl + ch) / 2.0
    low = [i for i in range(n) if rms[i] <= mid]
    high = [i for i in range(n) if rms[i] > mid] or low
    def _median(xs):
        xs = sorted(xs)
        m = len(xs) // 2
        return xs[m] if len(xs) % 2 else (xs[m - 1] + xs[m]) / 2.0
    floor = max(-90.0, _median([peak[i] for i in low]))   # 全数字静音时别报 -120
    return {"floor_db": round(floor, 1),
            "speech_db": round(_median([rms[i] for i in high]), 1),
            "windows": n, "split_db": round(mid, 1)}


def auto_noise_db(wav: Path, margin: float = 8.0, guard: float = 6.0,
                  lo: float = -50.0, hi: float = -18.0) -> dict:
    """静音阈值 = 底噪峰值 + `margin`，但必须比说话电平低 `guard` dB，夹在 [lo, hi]。

    两条约束缺一不可：只抬 margin，响 BGM 会把阈值抬到人声之上、整条全剪；
    只看说话电平，安静素材又切不干净停顿。
    """
    d = noise_floor(wav)
    by_floor = d["floor_db"] + float(margin)
    by_speech = d["speech_db"] - float(guard)
    db = max(lo, min(hi, min(by_floor, by_speech)))
    d.update(noise_db=int(round(db)), margin=float(margin), guard=float(guard),
             by_floor=round(by_floor, 1), by_speech=round(by_speech, 1))
    return d


def detect_silence(wav: Path, noise_db: int = -32, min_s: float = 0.35) -> list[tuple]:
    cmd = [ff(), "-v", "info", "-i", str(wav), "-af",
           f"silencedetect=noise={noise_db}dB:d={min_s}", "-f", "null", "-"]
    r = _run(cmd, capture_output=True, text=True)
    err = r.stderr or ""
    starts = [float(x) for x in re.findall(r"silence_start:\s*([-\d.]+)", err)]
    ends = [float(x) for x in re.findall(r"silence_end:\s*([-\d.]+)", err)]
    out = []
    for i, a in enumerate(starts):
        b = ends[i] if i < len(ends) else None
        if b is not None and b - a >= min_s and b > 0:
            out.append((max(0.0, a), b))
    return out


def find_fillers(segs: list[dict]) -> list[tuple]:
    """在词级时间戳里挑出填充词，返回 [(start, end, word)]"""
    hits = []
    for s in segs:
        words = s.get("words") or []
        if not words:
            # 没有词时间戳就退回段内文本搜索，按段内比例均分
            for f in FILLERS:
                idx = s["text"].find(f)
                if idx >= 0:
                    ln = max(1, len(s["text"]))
                    a = s["start"] + (s["end"] - s["start"]) * idx / ln
                    b = a + (s["end"] - s["start"]) * len(f) / ln
                    hits.append((a, b, f))
            continue
        for a, b, w in words:
            clean = w.strip("，。！？、,.!? ")
            if clean and any(clean == f or clean.startswith(f) for f in FILLERS):
                hits.append((a, b, clean))
    return hits


def _merge_cuts(spans: list[tuple], fps: int = 25, pad_s: float = 0.04,
                min_len: int = 3) -> list[tuple]:
    """秒区间 → 合并后的帧区间。

    两端各内收 `pad_s`（留一口气，剪得太齐会听到"咔"），短于 `min_len` 帧的丢弃，
    相邻/重叠的合并 —— 否则同一段静音会被 VAD 和 silencedetect 各报一次。
    """
    cuts = []
    for a, b in spans:
        a2, b2 = a + pad_s, b - pad_s
        if b2 - a2 <= 0.02:
            continue
        fa, fb = int(round(a2 * fps)), int(round(b2 * fps))
        if fb - fa < min_len:
            continue
        cuts.append((fa, fb))
    cuts.sort()
    merged: list[tuple] = []
    for a, b in cuts:
        if merged and a <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], b))
        else:
            merged.append((a, b))
    return merged


def _gone(cuts: list[tuple], t: int) -> int:
    """到时刻 t 为止，已经被删掉多少帧"""
    return sum(max(0, min(b, t) - a) for a, b in cuts if a < t)


def _map_time(cuts: list[tuple], t: int) -> int:
    """把一个时间轴时刻映射到删完之后的时间轴；落在被删区间里就贴到区间起点"""
    for a, b in cuts:
        if a <= t < b:
            return max(0, a - _gone(cuts, a))
    return max(0, t - _gone(cuts, t))


def drop_spans(project, spans: list[tuple], fps: int = 25,
               kinds=("voice", "bgm", "video", "overlay"),
               follow=("caption",), min_piece: int = 8) -> dict:
    """「删除空白 / 去水词」：把静音与水词**真的剪掉**。

    两条规则：
    - `kinds` 里的轨（画面、人声、BGM、画中画）：片段被区间裁开，删掉被覆盖的部分，
      剩下的片按累计删除量 ripple 前移 —— 整条时间轴变短，各轨同步，音画不错位。
    - `follow` 里的轨（字幕）：只做同一套位移、不裁，否则一句话会被劈成两半。
    返回 `{"edits": {tag: clips}, "before": {tag: clips}, "removed": 帧, "scenes": 新打点}`
    """
    from ..model.project import Clip
    cuts = _merge_cuts(spans, fps)
    if not cuts:
        raise RuntimeError("没找到够长的静音或水词，这条轴已经很干净")
    edits, before = {}, {}
    truncated = 0
    nid = max([c.id for c in project.all_clips()] + [0]) + 1
    for tr in project.tracks:
        if tr.locked or (tr.kind not in kinds and tr.kind not in follow):
            continue
        out = []
        if tr.kind in kinds:
            for c in sorted(copy.deepcopy(list(tr.clips)), key=lambda x: x.start):
                c0, end0, src0 = c.start, c.start + c.dur, c.src_in
                cur, segs = c0, []
                for a, b in cuts:
                    if b <= cur:
                        continue
                    if a >= end0:
                        break
                    if a > cur:
                        segs.append((cur, min(a, end0)))
                    cur = max(cur, b)
                    if cur >= end0:
                        break
                if cur < end0:
                    segs.append((cur, end0))
                for p, q in segs:
                    if q - p < min_piece:        # 剩不到 0.3 秒的碎渣不留，剪映也是这么收的
                        truncated += q - p
                        continue
                    nc = copy.copy(c)
                    nc.id = nid
                    nid += 1
                    nc.start = p - _gone(cuts, p)
                    nc.dur = q - p
                    nc.src_in = src0 + (p - c0)
                    nc.fade_in = nc.fade_out = 0
                    out.append(nc)
            # 收尾补齐：丢掉碎渣后轨上会剩几帧空洞，把后面的段前移填平。
            # 宁可跳过去几帧（0.3 秒以内），也不要留黑场 —— 跟剪映剪完的观感一致。
            pos = 0
            for nc in out:
                if nc.start != pos:
                    nc.start = pos
                pos = nc.start + nc.dur
        else:
            for c in sorted(copy.deepcopy(list(tr.clips)), key=lambda x: x.start):
                if c.start + c.dur <= cuts[0][0]:
                    out.append(c)                    # 整段在被删区间之前，原样留着
                    continue
                nc = copy.copy(c)
                nc.start = _map_time(cuts, c.start)
                out.append(nc)
        same = (len(out) == len(tr.clips) and
                all((a.id, a.start, a.dur) == (b.id, b.start, b.dur)
                    for a, b in zip(out, tr.clips)))
        if same:
            continue
        edits[tr.tag] = out
        before[tr.tag] = copy.deepcopy(list(tr.clips))
    removed = sum(b - a for a, b in cuts)
    scenes = sorted({_map_time(cuts, f) for f in (project.scenes or [])})
    return {"edits": edits, "before": before, "removed": removed + truncated,
            "scenes": scenes, "n_cut": len(cuts), "truncated": truncated}


def split_track(track, points: dict) -> list:
    """按切点把轨道片段拆开，返回新的片段列表（不删任何东西，全部可撤销）

    注意两点：
    - 在**深拷贝**上切，绝不改动工程里现有的片段对象；否则 after 与 before 会共享
      同一个对象，撤销时"改前"也跟着变，而且同一次会话里后续任务会拿到被切碎的轨。
    - 末尾坐标必须先存 `end0`：`left.dur` 一旦被改，`c.end` 就跟着变小，后面几刀全错。
    """
    from ..model.project import Clip
    clips = []
    next_id = max([c.id for c in track.clips] + [0]) + 1
    for c in sorted(copy.deepcopy(list(track.clips)), key=lambda x: x.start):
        cuts = [p for p in points.get(c.id, []) if c.start < p < c.start + c.dur]
        if not cuts:
            clips.append(c)
            continue
        end0, src0 = c.start + c.dur, c.src_in
        cur = c.start
        left = c
        for p in sorted(cuts):
            left.dur = p - cur
            clips.append(left)
            new = Clip(id=next_id, name=c.name, start=p, dur=end0 - p,
                       src_in=src0 + (p - c.start), track=c.track,
                       note=c.note, gain=c.gain, muted=c.muted,
                       fade_in=0, fade_out=0)
            next_id += 1
            left = new
            cur = p
        clips.append(left)
    return clips


def split_at_frames(project, frames: list[int], kinds=("video", "overlay"),
                    min_gap: int = 6) -> dict:
    """把一组时间轴帧号落到轨道上切开（「智能分割」）

    返回 `{tag: 新片段列表}`；只处理 `kinds` 内的轨，锁轨跳过。
    """
    edits = {}
    for tr in project.tracks:
        if tr.kind not in kinds or tr.locked:
            continue
        pts = {}
        for c in tr.clips:
            hit = [f for f in frames if c.start + min_gap < f < c.end - min_gap]
            if hit:
                pts[c.id] = sorted(set(hit))
        if pts:
            edits[tr.tag] = split_track(tr, pts)
    return edits


# ---------------------------------------------------------------- 场景切分
def detect_scenes(project, fps: int = 25, threshold: float = 0.3,
                  report=None, flag=None) -> list[int]:
    """对 V1 每段的源做场景切换检测，映射回时间轴帧号"""
    frames = set()
    clips = [c for c in project.all_clips()
             if c.track == "video" and c.src and Path(c.src).exists()]
    if not clips:
        raise RuntimeError("V1 上没有可检测的视频片段")
    for i, c in enumerate(clips):
        if flag is not None and flag.get("stop"):
            raise Cancelled()
        if report:
            report(min(90, 8 + int(i / max(1, len(clips)) * 82)),
                   f"扫描场景 {i+1}/{len(clips)}…")
        a = c.src_in / fps
        ln = c.dur / fps
        cmd = [ff(), "-v", "info", "-nostdin", "-ss", f"{a:.3f}", "-t", f"{ln:.3f}",
               "-i", str(c.src), "-vf",
               f"select=gt(scene\\,{threshold}),showinfo", "-an", "-f", "null", "-"]
        try:
            r = _run(cmd, capture_output=True, text=True, timeout=300)
        except subprocess.TimeoutExpired:
            continue
        for t in re.findall(r"pts_time:[0-9.]+", r.stderr or ""):
            sec = float(t.split(":")[1])
            f = c.start + int(round(sec * fps))
            if c.start + 6 < f < c.end - 6:
                frames.add(f)
    return sorted(frames)


# ---------------------------------------------------------------- 台词表 / 对齐
def parse_script(path: str | Path) -> list[str]:
    """台词表 → 行列表；支持 .srt / .csv / .txt"""
    p = Path(path)
    raw = p.read_text(encoding="utf-8-sig", errors="ignore")
    ext = p.suffix.lower()
    if ext == ".srt":
        lines = []
        for block in re.split(r"\n\s*\n", raw.replace("\r", "")):
            rows = [r for r in block.split("\n") if r.strip()]
            if len(rows) >= 3 and re.match(r"^\d+$", rows[0].strip()):
                lines.append(" ".join(rows[2:]).strip())
        return [x for x in lines if x]
    out = []
    for ln in raw.splitlines():
        ln = ln.strip().strip('"')
        if not ln:
            continue
        if ext == ".csv":
            cells = [c.strip().strip('"') for c in ln.split(",")]
            cells = [c for c in cells if c]
            if not cells:
                continue
            out.append(max(cells, key=len))     # 最长那格通常就是台词
        else:
            out.append(ln)
    if ext == ".csv" and out and any(k in out[0] for k in
                                     ("台词", "镜号", "序号", "文本", "text", "line")):
        out = out[1:]
    return out


def _norm(s: str) -> str:
    return re.sub(r"[\s，。！？、,.!?“”\"'：:；;（）()\-]", "", s or "")


def align_lines(lines: list[str], segs: list[dict], fps: int = 25) -> tuple[list[dict], int]:
    """台词行 → 已用时间（difflib 顺序贪心匹配），返回 (segs, 命中数)"""
    if not segs:
        return [], 0
    used = [False] * len(segs)
    out, hit = [], 0
    pos = 0
    for ln in lines:
        a = _norm(ln)
        if not a:
            continue
        best, best_score = None, 0.0
        for i in range(pos, len(segs)):
            if used[i]:
                continue
            b = _norm(segs[i]["text"])
            score = SequenceMatcher(None, a, b).ratio()
            if score > best_score:
                best, best_score = i, score
            if score > 0.93:
                break
        if best is not None and best_score >= 0.35:
            used[best] = True
            pos = best + 1
            hit += 1
            out.append({"start": segs[best]["start"], "end": segs[best]["end"], "text": ln})
    if hit < max(2, len(lines) // 3):
        # 命中率太低（台词表和音频对不上）：按段数线性铺，保留文本顺序
        out = []
        n = min(len(lines), len(segs))
        for i in range(n):
            out.append({"start": segs[i]["start"], "end": segs[i]["end"], "text": lines[i]})
        hit = 0
    return out, hit


# ---------------------------------------------------------------- 四个任务
def _next_id(project) -> int:
    return max([c.id for c in project.all_clips()] + [0]) + 1


def job_subtitle(report, flag, project, model=None, language=LANGUAGE, fps=25):
    wav = _ensure_mix(project, report, fps)
    if report:
        report(10, "整条音轨就绪…")
    data = transcribe(wav, model, language, report, flag)
    clips = segments_to_clips(data["segments"], fps, start_id=_next_id(project))
    return {"clips": clips, "n": len(clips), "lang": data.get("language"),
            "model": (model or DEFAULT_MODEL), "dur": data.get("duration"),
            "mode": data.get("mode", "full"), "chunks": data.get("chunks", 1)}


def job_deword(report, flag, project, model=None, language=LANGUAGE, fps=25,
               use_fillers=True, use_silence=True):
    wav = _ensure_mix(project, report, fps)
    spans: list[tuple] = []
    n_sil = n_fill = 0
    if use_silence:
        if report:
            report(16, "检测静音…")
        sil = detect_silence(wav)
        for a, b in sil:
            if b - a >= 0.35:
                spans.append((a, b, "sil"))
                n_sil += 1
    if use_fillers:
        if report:
            report(24, "转写定位水词…")
        data = transcribe(wav, model, language, report, flag)
        for a, b, w in find_fillers(data["segments"]):
            if b - a >= 0.08:
                spans.append((a, b, "fill"))
                n_fill += 1
    if report:
        report(88, "剪掉静音与水词…")
    got = drop_spans(project, [(a, b) for a, b, _k in spans], fps)
    got.update({"n_sil": n_sil, "n_fill": n_fill})
    return got


def job_scene(report, flag, project, fps=25, threshold=0.3):
    scenes = detect_scenes(project, fps, threshold, report, flag)
    if not scenes:
        raise RuntimeError("没找到场景切换点（画面太连续，或阈值太低/太高）")
    if report:
        report(92, "按场景切开轨道…")
    edits = split_at_frames(project, scenes, ("video", "overlay"))
    before = {tag: copy.deepcopy(project.track_by_tag(tag).clips) for tag in edits}
    return {"scenes": scenes, "edits": edits, "before": before, "n": len(scenes)}


def job_script(report, flag, project, script_path=None, model=None,
               language=LANGUAGE, fps=25):
    lines = parse_script(script_path)
    if not lines:
        raise RuntimeError("台词表读不出内容")
    if report:
        report(8, f"台词 {len(lines)} 行…")
    wav = _ensure_mix(project, report, fps)
    data = transcribe(wav, model, language, report, flag)
    segs, hit = align_lines(lines, data["segments"], fps)
    clips = segments_to_clips(segs, fps, start_id=_next_id(project))
    return {"clips": clips, "n": len(clips), "matched": hit, "lines": len(lines),
            "file": Path(script_path).name}


HANDLERS = {
    "subtitle": job_subtitle,
    "deword": job_deword,
    "scene": job_scene,
    "script": job_script,
}


# ---------------------------------------------------------------- 线程跑手
class AiRunner(QObject):
    """后台跑四项任务；进度/完成/失败/取消都走信号回主线程"""

    progress = Signal(str, int, str)
    finished = Signal(str, dict)
    failed = Signal(str, str)
    cancelled = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._jobs: dict[str, dict] = {}

    def is_running(self, key: str) -> bool:
        return key in self._jobs

    def start(self, key: str, **kw) -> bool:
        if key in self._jobs:
            return False
        flag = {"stop": False}
        self._jobs[key] = flag

        def _run():
            # v0.8.39：先出队再发结果信号。原来 finally 里 pop，主线程收到 finished
            # 时工作线程可能还没 pop，is_running 仍为 True，立刻再点会被 start 拒
            payload, err, was_cancelled = None, None, False
            try:
                fn = HANDLERS[key]
                sig = inspect.signature(fn)
                keep = {k: v for k, v in kw.items() if k in sig.parameters}
                payload = fn(lambda p, m="": self.progress.emit(key, int(p), m),
                             flag, **keep)
                if flag.get("stop"):
                    raise Cancelled()
            except Cancelled:
                was_cancelled = True
            except Exception as e:      # noqa: BLE001
                err = f"{type(e).__name__}: {e}"
            finally:
                self._jobs.pop(key, None)
            if was_cancelled:
                self.cancelled.emit(key)
            elif err is not None:
                self.failed.emit(key, err)
            else:
                self.finished.emit(key, payload or {})

        threading.Thread(target=_run, name=f"ai-{key}", daemon=True).start()
        return True

    def cancel(self, key: str):
        flag = self._jobs.get(key)
        if flag:
            flag["stop"] = True

    def stop_all(self):
        for k in list(self._jobs):
            self.cancel(k)
