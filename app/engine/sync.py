"""P1 多机位音频波形同步。

思路：把每条机位的音轨解码成 800 Hz 单声道，取 10 ms 包络，再对包络做归一化
互相关。包络对麦克风差异、相位、电平不敏感，比直接波形相关稳。峰值对应的
时移就是「同一段声音在两条素材里相差多少秒」，据此改各机位的 src_in，并把
父片段裁到所有机位都还有画面的公共长度。

不依赖 numpy 之外的新库；ffmpeg 只做解码。
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import numpy as np
from PySide6.QtCore import QThread, Signal
from ..roots import ROOT  # noqa: E402  —— 打包后根目录由 exe 位置决定

SR = 800          # 解码采样率，只保留包络，不需要高频
FRAME = 8          # 8 个样本 = 10 ms 一帧包络
MAX_SEC = 600      # 最多分析前 10 分钟，避免长片把内存和 FFT 拖爆
MIN_CONF = 0.22    # 归一化互相关低于此值视为没对上


class SyncError(RuntimeError):
    pass


def _ff() -> str:
    """ffmpeg 定位：PIGCUT_FFMPEG 环境变量 → PATH → 工程内 runtime\ffmpeg\bin → 常见安装路径。"""
    exe = os.environ.get("PIGCUT_FFMPEG") or shutil.which("ffmpeg")
    if exe and Path(exe).exists():
        return exe
    root = ROOT
    for p in (root / "runtime" / "ffmpeg" / "bin" / "ffmpeg.exe",
              root / "runtime" / "ffmpeg" / "bin" / "ffmpeg",
              r"C:\ffmpeg\bin\ffmpeg.exe",
              "/usr/bin/ffmpeg"):
        if Path(p).exists():
            return p
    raise SyncError("找不到 ffmpeg（PATH 里没有）")


def _no_window() -> dict:
    kw = {}
    if hasattr(subprocess, "CREATE_NO_WINDOW"):
        kw["creationflags"] = subprocess.CREATE_NO_WINDOW
    return kw


def audio_duration(src: str) -> float:
    """秒；没有音轨 / 读不到返回 0。"""
    exe = shutil.which("ffprobe")
    if not exe:
        cand = Path(_ff()).with_name("ffprobe.exe")
        exe = str(cand) if cand.exists() else "ffprobe"
    try:
        r = subprocess.run([exe, "-v", "error", "-select_streams", "a:0",
                            "-show_entries", "stream=duration:format=duration",
                            "-of", "json", str(src)],
                           capture_output=True, text=True, encoding="utf-8",
                           errors="replace", **_no_window())
        if r.returncode != 0:
            return 0.0
        data = json.loads(r.stdout or "{}")
        for key in ("streams",):
            for s in data.get(key) or []:
                if s.get("duration"):
                    return float(s["duration"])
        return float((data.get("format") or {}).get("duration") or 0)
    except Exception:                                   # noqa: BLE001
        return 0.0


def envelope(src: str, max_sec: int = MAX_SEC) -> np.ndarray:
    """10 ms 一帧的归一化幅度包络；没音轨抛 SyncError。"""
    args = [_ff(), "-v", "error", "-nostdin", "-i", str(src),
            "-vn", "-ac", "1", "-ar", str(SR), "-t", str(int(max_sec)),
            "-f", "s16le", "pipe:1"]
    r = subprocess.run(args, capture_output=True, **_no_window())
    if r.returncode != 0 or not r.stdout:
        tail = (r.stderr or b"").decode("utf-8", "ignore").strip().splitlines()[-3:]
        raise SyncError(f"{Path(src).name} 没有可用音轨" + (f"：{' | '.join(tail)}" if tail else ""))
    a = np.frombuffer(r.stdout, dtype=np.int16).astype(np.float32) / 32768.0
    n = len(a) // FRAME
    if n < 100:
        raise SyncError(f"{Path(src).name} 音频太短")
    a = a[:n * FRAME].reshape(n, FRAME)
    env = np.abs(a).mean(axis=1)
    # 轻度平滑，压掉单帧尖峰；不同麦克风的底噪也一起压
    env = np.convolve(env, np.ones(3, np.float32) / 3.0, mode="same")
    env -= env.mean()
    std = float(env.std())
    if std < 1e-6:
        raise SyncError(f"{Path(src).name} 音频近似静音")
    return env / std


def _xcorr(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """等价 np.correlate(a, b, 'full')，FFT 实现。lags 从 -(len(b)-1) 到 len(a)-1。"""
    n = len(a) + len(b) - 1
    nfft = 1 << (n - 1).bit_length()
    fa = np.fft.rfft(a, nfft)
    fb = np.fft.rfft(b, nfft)
    c = np.fft.irfft(fa * np.conj(fb), nfft)
    return np.concatenate((c[nfft - (len(b) - 1):], c[:len(a)]))


def estimate_offset(ref_src: str, ang_src: str, max_shift: float = 30.0,
                    ref_env: np.ndarray | None = None) -> dict:
    """返回 {"offset": 秒, "conf": 0-1}。

    offset > 0：同一段声音在 ang 的素材时间轴上更靠后（机位晚开机），
    把 ang 的 src_in 加 offset 才能和 ref 对齐。
    """
    er = envelope(ref_src) if ref_env is None else ref_env
    ea = envelope(ang_src)
    corr = _xcorr(er, ea)
    lags = np.arange(-(len(ea) - 1), len(er))
    lim = int(round(max_shift * 100))
    m = np.abs(lags) <= lim
    c = corr[m]
    lg = lags[m]
    denom = float(np.sqrt((er * er).sum() * (ea * ea).sum())) + 1e-9
    conf = float(c.max() / denom) if len(c) else 0.0
    lag = int(lg[int(np.argmax(c))])
    # 抛物线插值，把 10 ms 栅格细化到 ~1 ms
    idx = int(np.argmax(c))
    if 0 < idx < len(c) - 1:
        y0, y1, y2 = float(c[idx - 1]), float(c[idx]), float(c[idx + 1])
        d = (y0 - y2) / (2.0 * (y0 - 2 * y1 + y2)) if (y0 - 2 * y1 + y2) else 0.0
        lag = int(round((lg[idx] + d) * 1000)) / 1000.0
    return {"offset": -float(lag) / 100.0, "conf": conf}


def analyze_angles(angles: list[dict], max_shift: float = 30.0) -> dict:
    """以第 1 个机位为参考，算所有机位相对它的时移。"""
    if len(angles) < 2:
        raise SyncError("至少需要 2 个机位")
    ref_src = str(angles[0].get("src") or "")
    if not ref_src or not Path(ref_src).exists():
        raise SyncError("参考机位源文件不存在")
    er = envelope(ref_src)
    offsets = [{"name": str(a.get("name") or f"机位 {i + 1}"),
                "offset": 0.0, "conf": 1.0}
               for i, a in enumerate(angles)]
    for i, a in enumerate(angles[1:], start=1):
        src = str(a.get("src") or "")
        if not src or not Path(src).exists():
            raise SyncError(f"机位 {i + 1} 源文件不存在")
        r = estimate_offset(ref_src, src, max_shift=max_shift, ref_env=er)
        if r["conf"] < MIN_CONF:
            raise SyncError(
                f"机位 {i + 1} 波形相关度只有 {r['conf']:.2f}，没对上。"
                f"确认这些机位录的是同一场声音，或放宽搜索范围")
        offsets[i].update(offset=r["offset"], conf=r["conf"])
    return {"ref": ref_src, "offsets": offsets}


def plan_sync(angles: list[dict], dur: int, fps: int, speed: float = 1.0,
              max_shift: float = 30.0) -> dict:
    """把分析结果折成新的 angles / 父片段时长。

    src_in 单位是帧。所有机位整体平移到非负，再按最短可用长度裁父片段。
    """
    info = analyze_angles(angles, max_shift=max_shift)
    offs = [float(x["offset"]) for x in info["offsets"]]
    # 最靠前的机位若算出负 src_in，就把所有机位一起后移
    base = max(0.0, -min(int(a.get("src_in", 0) or 0) / fps + offs[i]
                        for i, a in enumerate(angles)))
    new = []
    avail = []
    for i, a in enumerate(angles):
        old = int(a.get("src_in", 0) or 0)
        ni = int(round((old / fps + offs[i] + base) * fps))
        ni = max(0, ni)
        new.append({"name": str(a.get("name") or f"机位 {i + 1}"),
                    "src": str(a.get("src") or ""), "src_in": ni,
                    "offset": round(offs[i], 3),
                    "conf": round(float(info["offsets"][i]["conf"]), 3)})
        sd = audio_duration(str(a.get("src") or ""))
        if sd > 0:
            af = int((sd * fps - ni) / max(1e-6, float(speed)))
            avail.append(af)
    new_dur = int(dur)
    if avail:
        new_dur = min(new_dur, max(2, min(avail)))
    if new_dur < 2:
        raise SyncError("同步后没有公共画面，机位之间可能相差太远")
    return {"angles": new, "dur": new_dur, "base": round(base, 3),
            "offsets": [round(x, 3) for x in offs], "report": info}


class MulticamSyncWorker(QThread):
    """后台分析，别卡住时间轴。"""
    done = Signal(object)
    fail = Signal(str)

    def __init__(self, angles, dur, fps, speed=1.0, max_shift=30.0, parent=None):
        super().__init__(parent)
        self.angles = [dict(a) for a in angles]
        self.dur = int(dur)
        self.fps = int(fps)
        self.speed = float(speed or 1.0)
        self.max_shift = float(max_shift)

    def run(self):
        try:
            self.done.emit(plan_sync(self.angles, self.dur, self.fps,
                                     self.speed, self.max_shift))
        except Exception as e:                          # noqa: BLE001
            self.fail.emit(str(e))
