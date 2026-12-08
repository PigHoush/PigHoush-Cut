"""音乐 / 音效库（P2 #19）：内置合成音效 + 本地素材目录。

剪映的音效库是在线素材，这里不联网，改成两条腿：
1. **内置 8 个音效**：numpy 现场合成（叮 / 错误 / 嗖 / 咔嚓 / 心跳 / 上升 / 下降 / 金币），
   落到 runtime\\cache\\sfx，随点随用，不依赖任何外部素材。
2. **本地音乐库**：扫 runtime\\media\\music 与 runtime\\media\\sfx，
   放什么文件就列什么（wav/mp3/m4a/flac/ogg），时长用 wave 头或 ffprobe。

只负责"有什么、多长、在哪"，生成与入轨由 UI / 主窗负责。
"""
from __future__ import annotations

import subprocess
import wave
from pathlib import Path

import numpy as np
from ..roots import ROOT  # noqa: E402  —— 打包后根目录由 exe 位置决定

CACHE = ROOT / "runtime" / "cache" / "sfx"
MUSIC_DIR = ROOT / "runtime" / "media" / "music"
SFX_DIR = ROOT / "runtime" / "media" / "sfx"
SR = 48000
AUDIO_EXT = (".wav", ".mp3", ".m4a", ".flac", ".ogg", ".aac", ".wma")

# 内置音效：key, 显示名, 描述, 时长（秒）
BUILTIN = (
    ("ding", "提示叮", "消息 / 成功提示", 0.42),
    ("error", "错误嘟", "失败 / 警告", 0.55),
    ("whoosh", "转场嗖", "镜头切换 / 快甩", 0.50),
    ("click", "咔嚓", "快门 / 打板", 0.14),
    ("heart", "心跳", "紧张 / 悬疑", 1.20),
    ("rise", "上升音", "揭晓 / 蓄力", 0.80),
    ("fall", "下降音", "泄气 / 反转", 0.80),
    ("coin", "金币", "奖励 / 到账", 0.45),
)


def _t(dur: float) -> np.ndarray:
    return np.arange(int(SR * dur)) / SR


def _env(n: int, fade_in: float = 0.03, fade_out: float = 0.08) -> np.ndarray:
    e = np.ones(n, dtype="float32")
    a, b = int(SR * fade_in), int(SR * fade_out)
    if a:
        e[:a] = np.linspace(0, 1, a, dtype="float32")
    if b:
        e[-b:] = np.linspace(1, 0, b, dtype="float32")
    return e


def _sine(freq, dur, amp=0.35, fade_in=0.03, fade_out=0.08):
    t = _t(dur)
    x = amp * np.sin(2 * np.pi * freq * t)
    return (x * _env(len(t), fade_in, fade_out)).astype("float32")


def _noise(dur, amp=0.35, fade_in=0.05, fade_out=0.12):
    rng = np.random.default_rng(20261203)
    x = rng.normal(0, amp, int(SR * dur))
    x = np.convolve(x, np.ones(8) / 8, mode="same")       # 粗低通，去掉刺耳高频
    return (x * _env(len(x), fade_in, fade_out)).astype("float32")


def _chirp(f0, f1, dur, amp=0.32):
    t = _t(dur)
    phase = 2 * np.pi * (f0 * t + (f1 - f0) * t * t / (2 * dur))
    x = amp * np.sin(phase)
    return (x * _env(len(t), 0.05, 0.12)).astype("float32")


def _heart(dur=1.2):
    t = _t(dur)
    x = np.zeros_like(t, dtype="float32")
    for at in (0.18, 0.48, 0.78):
        m = (t >= at) & (t < at + 0.22)
        x[m] += 0.45 * np.sin(2 * np.pi * 55 * (t[m] - at)) * np.exp(-14 * (t[m] - at))
    return (x * _env(len(t), 0.01, 0.15)).astype("float32")


def _coin(dur=0.45):
    t = _t(dur)
    x = 0.4 * np.sin(2 * np.pi * 1180 * t) + 0.3 * np.sin(2 * np.pi * 1760 * t)
    gate = np.zeros_like(t)
    gate[(t < 0.18)] = 1.0
    gate[(t >= 0.22) & (t < 0.45)] = 1.0
    return (x * gate * _env(len(t), 0.01, 0.1)).astype("float32")


def _write(path: Path, data: np.ndarray):
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((np.clip(data, -1, 1) * 32767).astype("<i2").tobytes())


def _gen(key: str):
    if key == "ding":
        return _sine(1046, 0.42, 0.33, 0.01, 0.30)
    if key == "error":
        return _sine(196, 0.55, 0.30, 0.02, 0.35)
    if key == "whoosh":
        return _noise(0.50, 0.32)
    if key == "click":
        return _noise(0.14, 0.45, 0.005, 0.12)
    if key == "heart":
        return _heart()
    if key == "rise":
        return _chirp(220, 880, 0.80)
    if key == "fall":
        return _chirp(880, 260, 0.80)
    if key == "coin":
        return _coin()
    return _sine(440, 0.4)


def ensure(key: str) -> Path:
    """内置音效按需生成 wav；已存在直接复用"""
    p = CACHE / f"{key}.wav"
    if p.exists() and p.stat().st_size > 1024:
        return p
    _write(p, _gen(key))
    return p


def _wav_sec(p: Path) -> float | None:
    try:
        with wave.open(str(p), "rb") as w:
            return w.getnframes() / max(1, w.getframerate())
    except Exception:       # noqa: BLE001
        pass
    exe = "ffprobe.exe"
    try:
        r = subprocess.run([exe, "-v", "error", "-show_entries", "format=duration",
                            "-of", "csv", str(p)],
                           capture_output=True, text=True, timeout=10,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return float((r.stdout or "").strip().splitlines()[-1])
    except Exception:       # noqa: BLE001
        return None


def _scan(folder: Path, kind: str) -> list[dict]:
    out = []
    if not folder.exists():
        return out
    for p in sorted(folder.rglob("*")):
        if not p.is_file() or p.suffix.lower() not in AUDIO_EXT:
            continue
        dur = _wav_sec(p)
        out.append({"id": f"{kind}:{p}", "name": p.stem, "kind": kind,
                    "path": str(p), "dur": round(dur, 2) if dur else 0.0,
                    "builtin": False, "size": p.stat().st_size})
    return out


def items(refresh: bool = False) -> list[dict]:
    """内置音效 + 本地音乐/音效；每项 {id,name,kind,path,dur,builtin,size}"""
    got = [{"id": f"sfx:{k}", "name": n, "kind": "sfx", "path": str(CACHE / f"{k}.wav"),
            "dur": d, "builtin": True, "desc": desc, "key": k, "size": 0}
           for k, n, desc, d in BUILTIN]
    got += _scan(MUSIC_DIR, "music")
    got += _scan(SFX_DIR, "sfx")
    return got


def ensure_dirs():
    for d in (MUSIC_DIR, SFX_DIR):
        d.mkdir(parents=True, exist_ok=True)
    for d, txt in ((MUSIC_DIR, "把音乐放这里（wav / mp3 / m4a / flac / ogg），"
                    "左侧「音乐」页会自动列出。"),
                   (SFX_DIR, "把音效放这里，左侧「音乐」页会自动列出。")):
        note = d / "放这里.txt"
        if not note.exists():
            try:
                note.write_text(txt, encoding="utf-8")
            except Exception:   # noqa: BLE001
                pass
