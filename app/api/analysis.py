"""`/v1/analysis` 的四条分析链（阶段 2）：transcript / silence / scenes / beats。

约束：
- 不 import 任何 `app/ui/*` —— 接口层要能脱离 GUI 直接跑
- 转写等长任务由 server 放进 job 线程；本模块只负责"跑一次、给结果"
- 素材路径白名单由 server 判（这里只当真拿到路径）
"""
from __future__ import annotations

import hashlib
import subprocess
from pathlib import Path

from ..engine import ai_jobs, onset

KINDS = ("transcript", "silence", "scenes", "beats")
# 需要 src 的三种；scenes 走工程 V1
NEED_SRC = ("transcript", "silence", "beats")


def extract_wav(src: Path, work: Path) -> Path:
    """把任意素材抽成 16k 单声道 wav（按「路径 + mtime + 大小」缓存，重跑不重抽）。"""
    src = Path(src)
    work = Path(work)
    work.mkdir(parents=True, exist_ok=True)
    try:
        st = src.stat()
        key = hashlib.sha1(
            f"{src.resolve()}|{st.st_mtime_ns}|{st.st_size}".encode("utf-8")
        ).hexdigest()[:12]
    except OSError as e:
        raise RuntimeError(f"读不到素材：{src}（{e}）") from None
    out = work / f"{src.stem}-{key}.wav"
    if out.exists() and out.stat().st_size > 1024:
        return out
    cmd = [ai_jobs.ff(), "-v", "error", "-y", "-i", str(src), "-vn",
           "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(out)]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=300,
                           creationflags=0x08000000)      # CREATE_NO_WINDOW
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"抽音轨超时（300s）：{src}") from None
    if r.returncode != 0 or not out.exists():
        msg = (r.stderr or "").strip().splitlines()
        raise RuntimeError(f"抽音轨失败：{msg[-1] if msg else 'ffmpeg 无输出'}")
    return out


def run(kind: str, *, project=None, fps: int = 25, src: str | None = None,
        params: dict | None = None, report=None, flag=None,
        work: Path | None = None) -> dict:
    """跑一次分析，返回结果字典（结构按契约第 5 节）。

    `report(pct, msg)` / `flag{"stop":bool}` 与 `ai_jobs` 的约定一致；
    取消时抛 `ai_jobs.Cancelled`，由调用方转成 cancelled。
    """
    p = dict(params or {})
    fps = max(1, int(fps or 25))
    work = Path(work or ".")

    if kind == "scenes":
        if project is None:
            raise ValueError("scenes 需要工程")
        frames = ai_jobs.detect_scenes(project, fps=fps,
                                       threshold=float(p.get("threshold", 0.3)),
                                       report=report, flag=flag)
        out = [int(x) for x in frames]
        return {"kind": kind, "frames": out, "count": len(out), "fps": fps}

    if kind not in NEED_SRC:
        raise ValueError(f"不认识的分析类型：{kind}")

    path = Path(str(src or ""))
    if kind == "beats":
        d = onset.analyze(str(path),
                          sens=int(p.get("sens", onset.SENS_DEFAULT)),
                          min_gap=float(p.get("min_gap", onset.GAP_DEFAULT)))
        beats = [round(float(x), 3) for x in (d.get("beats") or [])]
        return {"kind": kind, "beats": beats,
                "frames": [int(round(b * fps)) for b in beats],
                "bpm": d.get("bpm"), "sec": d.get("sec"), "fps": fps,
                "count": len(beats)}

    wav = extract_wav(path, work)
    if kind == "transcript":
        d = ai_jobs.transcribe(wav, model=p.get("model"),
                               language=(p.get("language") or None),
                               report=report, flag=flag,
                               device=p.get("device"))
        # 词级时间（whisper word_timestamps）默认不回，一条 1 分钟的口播光 words
        # 就有上万字；要精确字幕的调用方（pipeline 的字幕段）显式带 words=1 才给。
        want_words = bool(p.get("words"))
        segs = []
        for s in (d.get("segments") or []):
            txt = str(s.get("text") or "").strip()
            if not txt:
                continue
            seg = {"start": round(float(s["start"]), 3),
                   "end": round(float(s["end"]), 3), "text": txt}
            if want_words:
                seg["words"] = [[round(float(w[0]), 3), round(float(w[1]), 3), str(w[2])]
                                for w in (s.get("words") or [])
                                if isinstance(w, (list, tuple)) and len(w) >= 3]
            segs.append(seg)
        return {"kind": kind, "segments": segs, "count": len(segs),
                "language": d.get("language"), "duration": d.get("duration"),
                "model": d.get("model"), "cached": bool(d.get("cached")),
                "words": want_words}

    # silence
    raw_db = p.get("noise_db", -32)
    auto = raw_db is None or str(raw_db).strip().lower() in ("auto", "", "none")
    info = {}
    if auto:
        # 阈值跟着素材底噪走：min(底噪峰值 + margin, 说话电平 - guard)，夹在 -50 ~ -18（v0.8.49）
        info = ai_jobs.auto_noise_db(wav, margin=float(p.get("noise_margin_db", 8.0)))
        noise_db = int(info["noise_db"])
    else:
        noise_db = int(raw_db)
    spans = ai_jobs.detect_silence(wav, noise_db=noise_db,
                                   min_s=float(p.get("min_s", 0.35)))
    out = [[round(float(a), 3), round(float(b), 3)] for a, b in spans]
    res = {"kind": kind, "spans": out, "count": len(out), "noise_db": noise_db,
           "noise_auto": bool(auto)}
    if auto:
        res["floor_db"] = info.get("floor_db")
        res["speech_db"] = info.get("speech_db")
        res["margin"] = info.get("margin")
        res["windows"] = info.get("windows")
    return res