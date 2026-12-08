"""v0.7.92 字幕说话人分离：按音色把 T1 的字幕分成 1–4 个人，本地跑，不联网。

剪映的「识别说话人」是 ASR 侧带 speaker embedding 的模型；本机没有 torch，
装一个 demucs / pyannote 级别的模型不现实，所以这里走**纯 numpy 的声学特征聚类**：

1. 每条字幕按自己的时间区间从「画面/音频轨上覆盖这段的片段」取音频
   （ffmpeg 解码成 16 kHz 单声道，单条最多 12 秒）；
2. 25 ms 窗 / 10 ms 跳，算三个量：
   - **基频中位数**（自相关 F0，60–400 Hz）：男女声分得最开的一维；
   - **频谱质心**：音色亮/暗，区分同性别不同人；
   - **MFCC 1–6 维均值**：声道形状，补足前两项分不开的情况；
3. 三个量标准化（F0 取对数并加倍权重）后跑 k-means，多起点取畸变最小；
4. 按簇中心 F0 从低到高编号，低音 = 说话人 1，写进 `clip.text["speaker"]`，
   顺手按说话人给一个字色（可在检查器里改回来）。

为什么不用「按句间停顿 + 交替」估：短剧 / 访谈里经常一人连说三句，
交替假设会把同一人拆成两个；音色聚类不看顺序，连说也不会错。

已知局限（写清楚，不假装）：
* 全是同一人时也会被强行分成 k 类 —— 调用方给 k 前先看聚类畸变，
  畸变下降不明显时 `suggest_k()` 会返回 1；
* 有背景音乐 / 音效的段落 F0 会偏，建议先把音乐轨静音再跑。
"""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import numpy as np
from PySide6.QtCore import QThread, Signal
from ..roots import ROOT  # noqa: E402  —— 打包后根目录由 exe 位置决定

SR = 16000          # 说话人特征只要 8 kHz 以下的信息，16 k 够且解码快
WIN = 400           # 25 ms 窗
HOP = 160           # 10 ms 跳
N_FFT = 512
F0_MIN, F0_MAX = 60.0, 400.0
MAX_SEC = 12.0      # 单条字幕最多取这么长的音频
MFCC_N = 6          # 取 MFCC 1..6 维（0 维是总能量，跟音量耦合，不用）
PITCH_WEIGHT = 2.0  # F0 那一维加权：男女声差异比音色差异可靠

# 说话人配色（1–4 号）：白 / 黄 / 青 / 紫，与剪映多说话人字幕的观感一致
SPEAKER_COLORS = ("#FFFFFF", "#FFD24A", "#7FD8C0", "#B98BFF")
SPEAKER_NAMES = ("说话人1", "说话人2", "说话人3", "说话人4")


class SpeakerError(RuntimeError):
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
    raise SpeakerError("找不到 ffmpeg（PATH 里没有）")


def _no_window() -> dict:
    kw = {}
    if hasattr(subprocess, "CREATE_NO_WINDOW"):
        kw["creationflags"] = subprocess.CREATE_NO_WINDOW
    return kw


# ---------- 取音频 ----------
def audio_source_at(project, t0: float, t1: float):
    """在工程里找覆盖 [t0, t1] 的画面/音频片段，返回 (源文件, 源内起始秒)。

    优先取重叠最长的；字幕轨、静音轨、隐藏轨、停用片段都跳过。
    """
    fps = float(getattr(project, "fps", 25) or 25)
    best = None
    best_ov = 0.0
    for tr in project.tracks:
        if getattr(tr, "kind", "") == "caption":
            continue
        if getattr(tr, "hidden", False) or getattr(tr, "muted", False):
            continue
        for c in getattr(tr, "clips", []):
            if not getattr(c, "src", ""):
                continue
            if getattr(c, "disabled", False):
                continue
            a = c.start / fps
            b = c.end / fps
            ov = min(b, t1) - max(a, t0)
            if ov <= 0.02:
                continue
            if ov > best_ov:
                best_ov = ov
                # 源内起点 = src_in（帧）/fps + 片段内偏移（秒）× 速度
                speed = float(getattr(c, "speed", 1.0) or 1.0)
                start = float(getattr(c, "src_in", 0) or 0) / fps \
                    + (max(a, t0) - a) * speed
                best = (str(c.src), max(0.0, start))
    return best


def pcm(src: str, start: float, dur: float) -> np.ndarray:
    """解码 [start, start+dur] 成 [-1,1] float32 单声道。"""
    dur = max(0.2, min(MAX_SEC, float(dur)))
    args = [_ff(), "-v", "error", "-nostdin",
            "-ss", f"{max(0.0, float(start)):.3f}", "-i", str(src),
            "-t", f"{dur:.3f}", "-vn", "-ac", "1", "-ar", str(SR),
            "-f", "s16le", "pipe:1"]
    r = subprocess.run(args, capture_output=True, **_no_window())
    if r.returncode != 0 or not r.stdout:
        tail = (r.stderr or b"").decode("utf-8", "ignore").strip().splitlines()[-2:]
        raise SpeakerError(f"{Path(src).name} 取音频失败" +
                           (f"：{' | '.join(tail)}" if tail else ""))
    a = np.frombuffer(r.stdout, dtype=np.int16).astype(np.float32) / 32768.0
    if len(a) < SR // 4:
        raise SpeakerError("音频太短")
    return a


# ---------- 特征 ----------
def _frames(x: np.ndarray) -> np.ndarray:
    if len(x) < WIN:
        x = np.pad(x, (0, WIN - len(x)))
    n = 1 + (len(x) - WIN) // HOP
    idx = np.arange(WIN)[None, :] + HOP * np.arange(n)[:, None]
    return x[idx]


def f0_of(x: np.ndarray) -> tuple[float, float]:
    """(基频中位数 Hz, 浊音比例)。自相关法，60–400 Hz 之外丢弃。"""
    fr = _frames(x)
    fr = fr - fr.mean(axis=1, keepdims=True)
    energy = (fr ** 2).mean(axis=1)
    if energy.size == 0:
        return 0.0, 0.0
    loud = energy > max(1e-6, float(np.percentile(energy, 70)) * 0.15)
    if loud.sum() < 5:
        return 0.0, 0.0
    fr = fr[loud]
    win = np.hanning(WIN)
    fr = fr * win
    # 一次 FFT 算整批自相关，比逐帧 np.correlate 快一个量级
    spec = np.fft.rfft(fr, n=2 * WIN, axis=1)
    ac = np.fft.irfft(np.abs(spec) ** 2, axis=1)[:, :WIN]
    ac = ac / (np.maximum(ac[:, :1], 1e-9))
    lo = int(SR / F0_MAX)
    hi = min(WIN - 2, int(SR / F0_MIN))
    seg = ac[:, lo:hi]
    if seg.size == 0:
        return 0.0, 0.0
    best = seg.argmax(axis=1)
    peak = seg[np.arange(len(seg)), best]
    voiced = peak > 0.30
    if voiced.sum() < 3:
        return 0.0, 0.0
    lags = (best[voiced] + lo).astype(np.float32)
    f0 = SR / np.maximum(lags, 1.0)
    return float(np.median(f0)), float(voiced.mean())


def _mel_bank(n_mels: int = 24) -> np.ndarray:
    """简版 mel 三角滤波器组（HTK 刻度），(n_mels, N_FFT//2+1)。"""
    def hz2mel(f):
        return 2595.0 * np.log10(1.0 + f / 700.0)

    def mel2hz(m):
        return 700.0 * (10.0 ** (m / 2595.0) - 1.0)
    fmax = SR / 2.0
    pts = mel2hz(np.linspace(hz2mel(60.0), hz2mel(fmax), n_mels + 2))
    bins = np.floor((N_FFT + 1) * pts / SR).astype(int)
    bank = np.zeros((n_mels, N_FFT // 2 + 1), dtype=np.float32)
    for i in range(n_mels):
        a, b, c = bins[i], bins[i + 1], bins[i + 2]
        if b <= a or c <= b:
            continue
        for j in range(a, b):
            bank[i, j] = (j - a) / float(b - a)
        for j in range(b, c):
            bank[i, j] = (c - j) / float(c - b)
    return bank


_BANK = None


def _dct(n_in: int, n_out: int) -> np.ndarray:
    k = np.arange(n_out)[:, None]
    i = np.arange(n_in)[None, :]
    return np.cos(np.pi * k * (2 * i + 1) / (2.0 * n_in)) * np.sqrt(2.0 / n_in)


def timbre_of(x: np.ndarray) -> tuple[float, np.ndarray]:
    """(频谱质心中位数 Hz, MFCC 1..6 均值)。"""
    global _BANK
    if _BANK is None:
        _BANK = _mel_bank()
    fr = _frames(x)
    fr = fr - fr.mean(axis=1, keepdims=True)
    mag = np.abs(np.fft.rfft(fr * np.hanning(WIN), n=N_FFT, axis=1))
    energy = (fr ** 2).mean(axis=1)
    keep = energy > max(1e-8, float(np.percentile(energy, 60)) * 0.2)
    if keep.sum() < 3:
        keep = np.ones(len(mag), dtype=bool)
    mag = mag[keep]
    freqs = np.fft.rfftfreq(N_FFT, 1.0 / SR)
    csum = mag.sum(axis=1)
    centroid = (mag * freqs).sum(axis=1) / np.maximum(csum, 1e-9)
    mel = np.log1p(mag @ _BANK.T)
    mfcc = mel @ _dct(_BANK.shape[0], MFCC_N + 1).T
    return float(np.median(centroid)), mfcc[:, 1:].mean(axis=0)


def features(src: str, start: float, dur: float) -> dict | None:
    """一条字幕的声学特征；取不到音频 / 全静音返回 None。"""
    try:
        x = pcm(src, start, dur)
    except SpeakerError:
        return None
    if float(np.abs(x).max()) < 1e-4:
        return None
    f0, voiced = f0_of(x)
    cent, mfcc = timbre_of(x)
    if voiced < 0.05:
        return None
    return {"f0": f0, "voiced": voiced, "centroid": cent,
            "mfcc": [float(v) for v in mfcc]}


def feature_vector(feat: dict) -> np.ndarray:
    """特征 → 聚类向量：log F0（加权）+ 质心 + MFCC1..6，全部标准化。"""
    f0 = max(40.0, float(feat.get("f0") or 0.0))
    v = [np.log2(f0) * PITCH_WEIGHT,
         float(feat.get("centroid") or 0.0) / 3000.0]
    v += [float(x) for x in (feat.get("mfcc") or [0.0] * MFCC_N)][:MFCC_N]
    return np.asarray(v, dtype=np.float64)


# ---------- 聚类 ----------
def _kmeans(X: np.ndarray, k: int, seed: int = 7, iters: int = 40):
    """简易 k-means（k-means++ 初始化 + 空簇修复），返回 (labels, centers, inertia)。"""
    rng = np.random.default_rng(seed)
    n = len(X)
    if k <= 1 or n <= 1:
        return np.zeros(n, dtype=int), X[:1].copy(), float(((X - X[:1]) ** 2).sum())
    # k-means++
    centers = [X[rng.integers(n)]]
    for _ in range(1, k):
        d2 = np.min(((X[:, None, :] - np.asarray(centers)[None, :, :]) ** 2).sum(axis=2),
                    axis=1)
        tot = d2.sum()
        if tot <= 1e-12:
            centers.append(X[rng.integers(n)])
        else:
            centers.append(X[rng.choice(n, p=d2 / tot)])
    C = np.asarray(centers, dtype=np.float64)
    labels = np.zeros(n, dtype=int)
    for _ in range(iters):
        d2 = ((X[:, None, :] - C[None, :, :]) ** 2).sum(axis=2)
        new = d2.argmin(axis=1)
        if np.array_equal(new, labels):
            break
        labels = new
        for j in range(k):
            sel = labels == j
            if sel.any():
                C[j] = X[sel].mean(axis=0)
            else:                       # 空簇：挪到离自己中心最远的点
                far = d2[np.arange(n), labels].argmax()
                C[j] = X[far]
    d2 = ((X[:, None, :] - C[None, :, :]) ** 2).sum(axis=2)
    labels = d2.argmin(axis=1)
    return labels, C, float(d2[np.arange(n), labels].sum())


def cluster_feats(feats: list[dict], k: int = 2) -> tuple[list[int], float]:
    """把特征聚成 k 类，返回 (每条字幕的说话人序号 1..k, 畸变)。

    序号按簇中心 F0 从低到高排（低音是说话人 1）。
    多起点（3 个种子）取畸变最小的那次，避免两个人是同一人。
    """
    n = len(feats)
    if n == 0:
        return [], 0.0
    k = max(1, min(int(k), n))
    X = np.asarray([feature_vector(f) for f in feats])
    if k == 1:
        return [1] * n, float(((X - X.mean(axis=0)) ** 2).sum())
    best = None
    for seed in (7, 23, 101):
        labels, C, inertia = _kmeans(X, k, seed=seed)
        if best is None or inertia < best[2]:
            best = (labels, C, inertia)
    labels, C, inertia = best
    # 按簇中心 F0 排序（向量第 0 维就是 log2(f0)*权重）
    order = list(np.argsort(C[:, 0]))
    remap = {int(c): i + 1 for i, c in enumerate(order)}
    return [remap[int(l)] for l in labels], float(inertia)


def cluster_score(feats: list[dict], k: int) -> float:
    """k 类的可分性：最小簇间中心距 / 平均簇内半径。

    >1 说明簇比簇内散得开；同一人被硬切时这个值必然很小（中心挤在一起、
    每个点各自成一簇），所以比"畸变下降多少"稳 —— 4 个点分 4 类时畸变恒为 0，
    用畸变判据会一路判到底。
    """
    n = len(feats)
    if n < 2 or k < 2:
        return 0.0
    k = min(k, n)
    X = np.asarray([feature_vector(f) for f in feats])
    labels, C, _ = _kmeans(X, k, seed=7)
    if len(np.unique(labels)) < 2:
        return 0.0
    radii = []
    for j in np.unique(labels):
        sel = labels == j
        if not sel.any():
            continue
        radii.append(float(np.sqrt(((X[sel] - C[int(j)]) ** 2).sum(axis=1)).mean()))
    if not radii:
        return 0.0
    dmin = np.inf
    for a in range(k):
        for b in range(a + 1, k):
            dmin = min(dmin, float(np.sqrt(((C[a] - C[b]) ** 2).sum())))
    if not np.isfinite(dmin):
        return 0.0
    return float(dmin / max(0.15, float(np.mean(radii))))


def suggest_k(feats: list[dict], kmax: int = 4, min_score: float = 1.5) -> int:
    """猜几个人：逐个 k 算可分性，取可分性最好的那个；一上来就分不开就判 1 人。"""
    n = len(feats)
    if n < 3:
        return 1
    kmax = max(2, min(int(kmax), n))
    best_k, best = 1, 0.0
    for k in range(2, kmax + 1):
        sc = cluster_score(feats, k)
        if sc < min_score:
            break                   # 再分只会把同一人切碎
        if sc > best:
            best_k, best = k, sc
    return best_k


# ---------- 落到字幕 ----------
def speaker_of(clip) -> int:
    """字幕片段当前标的是第几个说话人（0 = 未标）。"""
    tx = dict(getattr(clip, "text", None) or {})
    try:
        return max(0, min(4, int(tx.get("speaker") or 0)))
    except (TypeError, ValueError):
        return 0


def speaker_name(n: int) -> str:
    n = max(1, min(len(SPEAKER_NAMES), int(n or 1)))
    return SPEAKER_NAMES[n - 1]


def speaker_color(n: int) -> str:
    if not n:
        return "#FFFFFF"
    return SPEAKER_COLORS[(int(n) - 1) % len(SPEAKER_COLORS)]


def apply_labels(clips: list, labels: list[int], colorize: bool = True) -> list[tuple]:
    """把说话人序号写进 clip.text，返回 [(clip, before_text, after_text)] 供压撤销。"""
    out = []
    for c, n in zip(clips, labels):
        before = dict(getattr(c, "text", None) or {})
        after = dict(before)
        after["speaker"] = int(n)
        if colorize:
            after["color"] = speaker_color(int(n))
        if after != before:
            out.append((c, before, after))
    return out


def separate(project, clips: list | None = None, k: int = 2,
             colorize: bool = True, on_step=None) -> dict:
    """跑一遍说话人分离。返回 {labels, feats, k, clips, undetected}。

    clips 为空时取字幕轨上所有非空字幕；k<=0 时按畸变自动估人数。
    少于 2 条有特征的条目直接全标 1。
    """
    fps = float(getattr(project, "fps", 25) or 25)
    if clips is None:
        clips = [c for t in project.tracks if getattr(t, "kind", "") == "caption"
                 and not getattr(t, "hidden", False) for c in t.clips]
    clips = [c for c in clips if (c.name or "").strip()]
    total = len(clips)
    results, feats, used = [], [], []
    for i, c in enumerate(clips):
        t0 = c.start / fps
        t1 = c.end / fps
        src = audio_source_at(project, t0, t1)
        if src is None:
            results.append(None)
            used.append(c)
        else:
            f = features(src[0], src[1], min(MAX_SEC, max(0.4, t1 - t0)))
            results.append(f)
            used.append(c)
            if f is not None:
                feats.append(f)
        if on_step:
            on_step(i + 1, total)
    # 只对有特征的条目聚类，没特征的不标
    idx = [i for i, f in enumerate(results) if f is not None]
    labels = [0] * len(results)
    used_k = max(1, int(k or 0))
    if len(idx) >= 2:
        if not k or int(k) <= 0:
            used_k = suggest_k([results[i] for i in idx])
        got, _ = cluster_feats([results[i] for i in idx], used_k)
        for j, i in enumerate(idx):
            labels[i] = got[j]
    elif idx:
        used_k = 1
        labels[idx[0]] = 1
    return {"labels": labels, "feats": feats, "k": used_k, "clips": used,
            "undetected": sum(1 for f in results if f is None)}


class SeparateWorker(QThread):
    """后台跑分离：逐条发 progress(i, n)，结束发 done(result) / fail(msg)。"""
    progress = Signal(int, int)
    done = Signal(object)
    fail = Signal(str)

    def __init__(self, project, clips: list, k: int = 0, parent=None):
        super().__init__(parent)
        self.project = project
        self.clips = list(clips)
        self.k = int(k or 0)

    def run(self):
        try:
            res = separate(self.project, self.clips, self.k,
                           on_step=lambda i, n: self.progress.emit(int(i), int(n)))
        except SpeakerError as e:
            self.fail.emit(str(e))
            return
        except Exception as e:                             # noqa: BLE001
            self.fail.emit(f"{type(e).__name__}: {e}")
            return
        self.done.emit(res)
