"""v0.7.61 智能踩点：读音频的谱通量，自动找鼓点 / 重音，一次性打成时间轴标记点。

和剪映「自动踩点」同一套思路，但不用模型，纯 numpy：

1. ffmpeg 解码成 22.05 kHz 单声道 s16le；
2. 1024 点汉宁窗、hop 512 的 STFT（≈43 帧/秒，时间分辨率 23 ms）；
3. 幅度谱取 log1p 压缩（压掉电平差异，弱拍不至于被强拍吃掉），
   做半波整流的一阶差分 = 谱通量（spectral flux），只留「能量在涨」的帧；
4. 谱通量按 99 分位归一化，再用滑动中位数 + MAD 做自适应阈值
   （整首歌有前奏很轻、副歌很炸的情况，固定阈值会漏一半）；
5. 峰值拾取：局部最大 + 超过阈值 + 与上一个点间隔 ≥ min_gap；
   点太多时按通量值降序裁剪，保证留下的都是重音。

为什么不用「能量包络差分」：底鼓和贝斯一起响时能量是连续的，包络分不出
击打点；谱通量看的是「各频段同时出现多少新能量」，鼓点、拍手、钢琴击弦
都能落到一个尖峰上。`sync.envelope` 那套是给多机位对齐用的，10 ms 一帧
但只有幅度，踩点会糊成一片。
"""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import numpy as np
from PySide6.QtCore import QThread, Signal
from ..roots import ROOT  # noqa: E402  —— 打包后根目录由 exe 位置决定

SR = 22050        # 解码采样率；踩点只要 11 kHz 以下的信息，22.05 k 够且不吃内存
N_FFT = 1024      # 46 ms 窗，能包住一个底鼓的整个起振
HOP = 512         # 23.2 ms 步进 → 帧率 43.07
FRAME_RATE = SR / HOP            # 43.066...
MAX_SEC = 900     # 最多分析 15 分钟，长片只踩前 15 分钟，够用且不会把内存吃满
BATCH = 2048      # STFT 分块，长音频不要一次铺开
# 峰位校准：半波整流取的是「上升沿」，峰落在起振之后、能量平台的重心偏前，
# 实测（120 BPM 合成鼓点）重心比真实击打点早约 30 ms。加上这段才是击打时刻。
# 不校准的话 30 fps 下每点都偏 1 帧，卡点会整体错半拍。
PEAK_LEAD = 0.030
SENS_MIN, SENS_MAX = 1, 10
SENS_DEFAULT = 5
GAP_MIN, GAP_MAX = 0.10, 3.00
GAP_DEFAULT = 0.40
COUNT_DEFAULT = 120
COUNT_MAX = 600


class BeatError(RuntimeError):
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
    raise BeatError("找不到 ffmpeg（PATH 里没有）")


def _no_window() -> dict:
    kw = {}
    if hasattr(subprocess, "CREATE_NO_WINDOW"):
        kw["creationflags"] = subprocess.CREATE_NO_WINDOW
    return kw


def decode(src: str, max_sec: int = MAX_SEC, start: float = 0.0) -> np.ndarray:
    """解码成 [-1, 1] 的 float32 单声道；没音轨 / 静音抛 BeatError。"""
    args = [_ff(), "-v", "error", "-nostdin"]
    if start > 0:
        args += ["-ss", f"{float(start):.3f}"]
    args += ["-i", str(src), "-vn", "-ac", "1", "-ar", str(SR),
             "-t", str(int(max(1, max_sec))), "-f", "s16le", "pipe:1"]
    r = subprocess.run(args, capture_output=True, **_no_window())
    if r.returncode != 0 or not r.stdout:
        tail = (r.stderr or b"").decode("utf-8", "ignore").strip().splitlines()[-3:]
        raise BeatError(f"{Path(src).name} 没有可用音轨" +
                        (f"：{' | '.join(tail)}" if tail else ""))
    a = np.frombuffer(r.stdout, dtype=np.int16).astype(np.float32) / 32768.0
    if len(a) < SR // 2:
        raise BeatError(f"{Path(src).name} 音频太短（不足 0.5 秒）")
    if float(np.abs(a).max()) < 1e-4:
        raise BeatError(f"{Path(src).name} 音频近似静音")
    return a


def spectral_flux(a: np.ndarray) -> np.ndarray:
    """半波整流的谱通量，长度 = 帧数 - 1；每个值对应「这一帧比上一帧多了多少能量」。"""
    if len(a) < N_FFT + HOP:
        raise BeatError("音频太短，做不了频谱分析")
    view = np.lib.stride_tricks.sliding_window_view(a, N_FFT)[::HOP]
    n_frames = len(view)
    win = np.hanning(N_FFT).astype(np.float32)
    flux = np.zeros(max(0, n_frames - 1), dtype=np.float32)
    prev = None
    for i in range(0, n_frames, BATCH):
        seg = view[i:i + BATCH] * win                   # 只复制本块，不铺开整段
        mag = np.abs(np.fft.rfft(seg, axis=1)).astype(np.float32)
        lg = np.log1p(mag * 8.0)                        # 压动态，弱拍不被强拍淹没
        if prev is not None:
            lg = np.vstack([prev[None, :], lg])
        d = np.diff(lg, axis=0)
        np.maximum(d, 0.0, out=d)
        f = d.sum(axis=1)
        at = max(0, i - (1 if prev is not None else 0))
        f = f[:max(0, len(flux) - at)]
        if len(f):
            flux[at:at + len(f)] = f
        prev = lg[-1]
    # 3 帧滑动平均：单帧的谱泄漏尖峰很窄，不平一下会出双重峰
    if len(flux) >= 3:
        flux = np.convolve(flux, np.ones(3, np.float32) / 3.0, mode="same")
    return flux


def _adaptive_thr(flux: np.ndarray, sens: int) -> np.ndarray:
    """滑动中位数 + MAD 的自适应阈值。

    sens 1→严格（阈值高、点少），10→宽松。窗口 2 秒，够跟住段落变化
    又不会把一整个副歌当局部噪声。
    """
    w = max(9, int(round(2.0 * FRAME_RATE)))
    if w % 2 == 0:
        w += 1
    pad = w // 2
    padded = np.pad(flux, pad, mode="edge")
    view = np.lib.stride_tricks.sliding_window_view(padded, w)
    med = np.median(view, axis=1).astype(np.float32)
    mad = np.median(np.abs(view - med[:, None]), axis=1).astype(np.float32)
    k = 3.2 - 0.24 * (int(sens) - 1)          # sens 1 → 3.2σ；sens 10 → 1.04σ
    return med + np.maximum(mad * 1.4826, 1e-6) * max(0.6, k)


def pick(flux: np.ndarray, sens: int = SENS_DEFAULT, min_gap: float = GAP_DEFAULT,
         max_count: int = COUNT_DEFAULT, offset: float = 0.0) -> list[float]:
    """谱通量 → 拍点秒数（升序）。

    offset 是解码起点，用于把结果加回源素材时间。
    """
    if len(flux) < 8:
        return []
    norm = float(np.percentile(flux, 99.0)) or 1.0
    f = flux / norm
    thr = _adaptive_thr(f, sens)
    gap = max(1, int(round(max(GAP_MIN, min(GAP_MAX, float(min_gap))) * FRAME_RATE)))
    # 局部最大：比左右各 2 帧都高（平台型取中间那个）
    n = len(f)
    cand = []
    for i in range(1, n - 1):
        v = f[i]
        if v < thr[i]:
            continue
        if v < f[i - 1] or v < f[i + 1]:
            continue
        if v == f[i - 1] and i >= 2 and f[i - 2] == v:
            continue                               # 平台只取第一个
        cand.append((i, float(v)))
    if not cand:
        return []
    want = int(max_count) if max_count and int(max_count) > 0 else 0
    if want and len(cand) > want:
        # 点太多：按强度降序挑，再按间隔回收。先贪心做大间隔，避免全挤在前半段
        cand.sort(key=lambda x: -x[1])
        kept: list[int] = []
        for i, _v in cand:
            if all(abs(i - j) >= gap for j in kept):
                kept.append(i)
            if want and len(kept) >= want:
                break
        if len(kept) < want:
            # 强度挑选被间隔卡住不够数：退回按时间顺序等间隔扫
            kept = []
            for i, v in sorted(cand):
                if not kept or i - kept[-1] >= gap:
                    kept.append(i)
                if len(kept) >= want:
                    break
        idx = sorted(kept)
    else:
        idx = []
        for i, _v in cand:
            if not idx or i - idx[-1] >= gap:
                idx.append(i)
    out = []
    for i in idx:
        if i < 3:
            # 开头的点重心被截断（左侧没有帧可加权），会整体偏晚 2–3 帧；
            # 这种情况直接按帧号减一点，宁可贴 0 也不要晚 100 ms
            t = max(0.0, (i + 1) / FRAME_RATE - 0.010)
        else:
            t = (_centroid(f, i) + 1) / FRAME_RATE + PEAK_LEAD
        out.append(max(0.0, offset + t))
    return [round(t, 4) for t in out]


def _centroid(f: np.ndarray, i: int, r: int = 2) -> float:
    """峰附近 ±r 帧的通量加权重心，把整帧分辨率细化到亚帧。

    平台型峰（连续两帧同值）靠这个才不会固定吃左/右那一个。
    """
    lo = max(0, i - r)
    hi = min(len(f), i + r + 1)
    w = f[lo:hi]
    s = float(w.sum())
    if s <= 0:
        return float(i)
    return float((np.arange(lo, hi) * w).sum() / s)


def bpm_of(flux: np.ndarray) -> float:
    """从谱通量自相关估 BPM（只做显示用，±2 的误差可接受）。

    在 60–200 BPM 的滞后区间里找自相关峰值；找不到明显周期返回 0。
    """
    if len(flux) < int(4 * FRAME_RATE):
        return 0.0
    x = flux - float(flux.mean())
    nfft = 1 << (len(x) * 2 - 1).bit_length()
    c = np.fft.irfft(np.abs(np.fft.rfft(x, nfft)) ** 2, nfft)[:len(x)]
    if c[0] <= 0:
        return 0.0
    c = c / c[0]
    lo = int(round(FRAME_RATE * 60.0 / 200.0))      # 200 BPM
    hi = int(round(FRAME_RATE * 60.0 / 60.0))       # 60 BPM
    hi = min(hi, len(c) - 1)
    if hi <= lo:
        return 0.0
    seg = c[lo:hi]
    k = int(np.argmax(seg))
    if seg[k] < 0.18:
        return 0.0
    lag = lo + k
    # 抛物线插值细化
    if 0 < lag < len(c) - 1:
        y0, y1, y2 = c[lag - 1], c[lag], c[lag + 1]
        d = (y0 - y2) / (2.0 * (y0 - 2 * y1 + y2)) if (y0 - 2 * y1 + y2) else 0.0
        lag = lag + d
    bpm = 60.0 * FRAME_RATE / max(1e-6, lag)
    while bpm < 70:
        bpm *= 2
    while bpm > 190:
        bpm /= 2
    return round(float(bpm), 1)


def analyze(src: str, sens: int = SENS_DEFAULT, min_gap: float = GAP_DEFAULT,
            max_count: int = COUNT_DEFAULT, start: float = 0.0,
            max_sec: int = MAX_SEC) -> dict:
    """一站式：解码 → 谱通量 → 拾取。

    返回 {"beats": [相对 src 的秒数], "bpm": float, "frames": int, "sec": float}
    """
    a = decode(src, max_sec=max_sec, start=start)
    flux = spectral_flux(a)
    beats = pick(flux, sens=sens, min_gap=min_gap, max_count=max_count, offset=start)
    return {"beats": beats, "bpm": bpm_of(flux),
            "frames": int(len(flux)), "sec": round(len(a) / SR, 3)}


class BeatWorker(QThread):
    """后台分析：几分钟的 BGM 解码 + STFT 要 1–4 秒，不能卡 UI 线程。"""

    done = Signal(object)
    fail = Signal(str)

    def __init__(self, src: str, sens: int = SENS_DEFAULT,
                 min_gap: float = GAP_DEFAULT, max_count: int = COUNT_DEFAULT,
                 start: float = 0.0, parent=None):
        super().__init__(parent)
        self.src = str(src)
        self.sens = int(sens)
        self.min_gap = float(min_gap)
        self.max_count = int(max_count)
        self.start = float(start)

    def run(self):
        try:
            self.done.emit(analyze(self.src, sens=self.sens, min_gap=self.min_gap,
                                   max_count=self.max_count, start=self.start))
        except Exception as e:                          # noqa: BLE001
            self.fail.emit(str(e))


def to_timeline(beats: list[float], clip, fps: int) -> list[int]:
    """源素材拍点秒数 → 时间轴帧号（按片段的 src_in / speed 曲线 / start 折算）。

    v0.7.76：曲线变速（speed_pts）不再是"按常量 speed 近似"，改用
    `clip.out_frames_at()` 逐段反解——2× 起步 0.5× 收尾这类曲线也能落在对的位置。
    片段对象缺这个 API 时退回原来的常量折算。
    """
    fps = max(1, int(fps))
    start = int(getattr(clip, "start", 0) or 0)
    dur = int(getattr(clip, "dur", 0) or 0)
    src_in = int(getattr(clip, "src_in", 0) or 0)
    speed = float(getattr(clip, "speed", 1.0) or 1.0)
    speed = speed if speed > 1e-3 else 1.0
    rev = getattr(clip, "out_frames_at", None)
    out = []
    for sec in beats:
        src_frames = float(sec) * fps - src_in
        if callable(rev):
            rel = float(rev(max(0.0, src_frames)))
        else:
            rel = src_frames / speed
        if rel < -0.5 or rel > dur:
            continue
        f = start + int(round(max(0.0, rel)))
        if f < start or f >= start + dur:
            continue
        if not out or f - out[-1] >= 1:
            out.append(f)
    return out
