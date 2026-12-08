"""文本朗读（P2 #18）：走 Windows 自带 SAPI 语音，离线、零依赖、不联网。

对标的剪映「文本朗读」：字幕片段一键读成一条人声，落到 A1。
这里只用系统已安装的语音（本机 zh-CN 有 Huihui / Kangkang / Yaoyao），
合成走 PowerShell 的 System.Speech，产物是 48k 单声道 wav，混音链直接吃。

缓存：同一段文本 + 同一语音 + 同一语速 → 同一份 wav（runtime\\cache\\tts）。
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import shutil
import subprocess
from pathlib import Path
from ..roots import ROOT  # noqa: E402  —— 打包后根目录由 exe 位置决定

CACHE = ROOT / "runtime" / "cache" / "tts"
VOICE_CACHE = ROOT / "runtime" / "cache" / "tts_voices.json"

# 语速档位 → SAPI Rate(-10..10)，1.0 为系统默认
SPEEDS = (("0.8×", 0.8), ("1.0×", 1.0), ("1.2×", 1.2), ("1.5×", 1.5))

_VOICES: list[dict] | None = None


def _powershell() -> str:
    # 必须优先 PowerShell 7：Windows 自带的 32 位 powershell.exe 只注册了
    # 「Huihui Desktop / Zira」两个语音，完整的中文语音（Huihui/Kangkang/Yaoyao）
    # 只在 64 位宿主里可见。
    for exe in ("pwsh.exe", "powershell.exe"):
        p = shutil.which(exe)
        if p:
            return p
    raise RuntimeError("找不到 PowerShell，无法调用系统语音")


def voices(refresh: bool = False) -> list[dict]:
    """系统已安装语音：[{name, culture, gender, zh}]，按中文优先排序"""
    global _VOICES
    if _VOICES is not None and not refresh:
        return _VOICES
    if VOICE_CACHE.exists() and not refresh:
        try:
            data = json.loads(VOICE_CACHE.read_text(encoding="utf-8"))
            if isinstance(data, list) and data:
                _VOICES = data
                return _VOICES
        except Exception:       # noqa: BLE001
            pass
    script = (
        "Add-Type -AssemblyName System.Speech;"
        "$s=New-Object System.Speech.Synthesis.SpeechSynthesizer;"
        "$s.GetInstalledVoices()|ForEach-Object{"
        "$i=$_.VoiceInfo;"
        "[pscustomobject]@{name=$i.Name;culture=$i.Culture.Name;gender=$i.Gender.ToString()}"
        "}|ConvertTo-Json -Compress;"
        "$s.Dispose()"
    )
    try:
        r = subprocess.run([_powershell(), "-NoProfile", "-NonInteractive", "-Command", script],
                           capture_output=True, text=True, timeout=30,
                           encoding="utf-8", errors="replace",
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        raw = (r.stdout or "").strip()
        data = json.loads(raw) if raw.startswith(("[", "{")) else []
        if isinstance(data, dict):
            data = [data]
    except Exception:           # noqa: BLE001
        data = []
    out = []
    for v in data:
        name = str(v.get("name") or "")
        culture = str(v.get("culture") or "")
        if not name:
            continue
        out.append({"name": name, "culture": culture,
                    "gender": str(v.get("gender") or ""),
                    "zh": culture.lower().startswith("zh")})
    out.sort(key=lambda v: (not v["zh"], v["name"]))
    _VOICES = out
    try:
        VOICE_CACHE.parent.mkdir(parents=True, exist_ok=True)
        VOICE_CACHE.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    except Exception:           # noqa: BLE001
        pass
    return out


def _rate(speed: float) -> int:
    """1.0× 不动，每 0.1× 约 ±0.5 档；钳到 SAPI 的 ±10"""
    return max(-10, min(10, int(round((float(speed) - 1.0) * 5))))


def _key(text: str, voice: str, speed: float) -> str:
    raw = f"{text}|{voice}|{float(speed):.3f}"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def say(text: str, voice: str, speed: float = 1.0, out: Path | None = None) -> Path:
    """合成一句 → wav 路径（48k / mono / 16bit）。失败抛 RuntimeError。"""
    text = (text or "").strip()
    if not text:
        raise RuntimeError("这段字幕没有文字，读不出来")
    CACHE.mkdir(parents=True, exist_ok=True)
    out = Path(out) if out else CACHE / f"{_key(text, voice, speed)}.wav"
    if out.exists() and out.stat().st_size > 1024:
        return out
    # 走 -EncodedCommand（base64 UTF-16LE）：中文路径 / 文本都绕开命令行编码与
    # 临时 .ps1 被占用的两类坑
    b64 = base64.b64encode(text.encode("utf-8")).decode("ascii")
    q = lambda s: "'" + str(s).replace("'", "''") + "'"          # noqa: E731
    script = "\n".join([
        "Add-Type -AssemblyName System.Speech",
        "$ErrorActionPreference='Stop'",
        f"$t=[Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('{b64}'))",
        "$s=New-Object System.Speech.Synthesis.SpeechSynthesizer",
        f"$s.SelectVoice({q(voice)})" if voice else "",
        f"$s.Rate={_rate(speed)}",
        f"$s.SetOutputToWaveFile({q(out)},"
        " (New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo("
        "48000,[System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen,"
        "[System.Speech.AudioFormat.AudioChannel]::Mono)))",
        "$s.Speak($t)",
        "$s.Dispose()",
    ])
    enc = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    r = subprocess.run([_powershell(), "-NoProfile", "-NonInteractive",
                        "-ExecutionPolicy", "Bypass", "-EncodedCommand", enc],
                       capture_output=True, text=True, timeout=120,
                       encoding="utf-8", errors="replace",
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if r.returncode != 0 or not out.exists() or out.stat().st_size < 1024:
        detail = ((r.stderr or "") + (r.stdout or "")).strip()[-400:]
        raise RuntimeError(f"系统语音合成失败：{detail or '没有产出音频'}")
    return out


def seconds(wav: Path) -> float:
    """只读 wav 头拿时长（48k mono s16）"""
    import wave
    with wave.open(str(wav), "rb") as w:
        return w.getnframes() / max(1, w.getframerate())


def cache_dir() -> Path:
    CACHE.mkdir(parents=True, exist_ok=True)
    return CACHE
