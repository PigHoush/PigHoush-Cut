r"""人声分离（ONNX / MDX-Net）——把一条音轨拆成「人声」和「伴奏」两轨

为什么是 ONNX 而不是 demucs：demucs 要装 torch（+2.5 GB），这里用 onnxruntime
（工程里已有，rembg 在用）+ 一个 63.7 MB 的 MDX-Net 模型，零新依赖。

模型：Kim_Vocal_2.onnx（UVR / MDX-Net 2-stem 人声模型）
      输入输出都是 [batch, 4, 3072, 256]
      4 通道 = 立体声 × (实部, 虚部)，频率 3072 bin、时间 256 帧

处理链（与 UVR 一致）：
    44.1k 立体声 → STFT(n_fft=6144, hop=1024) 取前 3072 bin
    → 按 256 帧分块喂模型 → 输出重建复数谱 → 补 Nyquist → iSTFT
    → vocals；inst = mix − vocals（时域相减，两者相加严格等于原音）

分块：每块 256 帧（≈5.94 s）前进 240 帧，保留 16 帧重叠做线性交叉，
     内存恒定（长片不会因为整段 STFT 吃掉几个 GB）。

自带缓存：runtime\cache\vocals\<key>\{mix,vocals,inst}.wav
     key = 源路径 + 源大小 + src_in + 时长 的 sha1 前 16 位
     同一段第二次点「人声分离」直接复用，不再推理。
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import threading
import wave
from pathlib import Path

import numpy as np
from ..proc import popen as _popen, run as _run   # 无控制台黑窗
from ..roots import ROOT  # noqa: E402  —— 打包后根目录由 exe 位置决定

SR = 44100
N_FFT = 6144
HOP = 1024
DIM_F = 3072          # rfft 的 3073 个 bin 丢掉最后一个（Nyquist）
DIM_T = 256
KEEP_FRAMES = 16      # 块间重叠帧数（16 × 1024 ≈ 0.37 s）
MODEL_NAME = "Kim_Vocal_2.onnx"
MODEL_MB = 63.7
MODEL_URL = ("https://hf-mirror.com/seanghay/uvr_models/resolve/main/"
             "Kim_Vocal_2.onnx")
MIN_STEM_BYTES = 2048


class Cancelled(Exception):
    """用户中途取消"""


# ---------------------------------------------------------------- 路径
def model_dir() -> Path:
    return ROOT / "runtime" / "models" / "vocals"


def model_path() -> Path:
    return model_dir() / MODEL_NAME


def cache_root() -> Path:
    return ROOT / "runtime" / "cache" / "vocals"


def have_model() -> bool:
    p = model_path()
    return p.is_file() and p.stat().st_size > 10 * 1024 * 1024


def ff() -> str:
    """工程里统一的 ffmpeg 路径（与 ai_jobs / compositor 一致）"""
    from .ai_jobs import ff as _ff
    return _ff()


# ---------------------------------------------------------------- 模型下载
def ensure_model(report=None, cancel=None) -> Path:
    """模型不在就下（hf-mirror，63.7 MB）。report(pct, text)"""
    p = model_path()
    if have_model():
        return p
    model_dir().mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".part")
    if report:
        report(2, f"下载人声模型 {MODEL_MB:.0f} MB…")
    try:
        env = dict(os.environ)
        env["NO_PROXY"] = "*"
        env["no_proxy"] = "*"
        with _popen(
                ["curl.exe", "-L", "--fail", "--silent", "--show-error",
                 "--max-time", "900", "-o", str(tmp), MODEL_URL],
                env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as pr:
            while pr.poll() is None:
                if cancel is not None and cancel.is_set():
                    pr.kill()
                    raise Cancelled()
                if tmp.exists():
                    frac = min(0.99, tmp.stat().st_size / (MODEL_MB * 1024 * 1024))
                    if report:
                        report(2 + int(frac * 8),
                               f"下载人声模型 {tmp.stat().st_size / 1e6:.0f}/"
                               f"{MODEL_MB:.0f} MB")
                threading.Event().wait(0.4)
            if pr.returncode != 0:
                err = (pr.stderr.read() or b"").decode("utf-8", "ignore")[:300]
                raise RuntimeError(f"模型下载失败（curl {pr.returncode}）：{err}")
        if not tmp.exists() or tmp.stat().st_size < 10 * 1024 * 1024:
            raise RuntimeError("模型下载不完整，请重试")
        tmp.replace(p)
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass
    if report:
        report(10, "人声模型就绪")
    return p


def _session():
    """进程内复用同一个 InferenceSession（加载一次约 0.7 s）"""
    global _SESS
    if _SESS is None:
        import onnxruntime as ort
        so = ort.SessionOptions()
        so.intra_op_num_threads = max(1, (os.cpu_count() or 8) - 1)
        so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        _SESS = ort.InferenceSession(str(model_path()), so,
                                     providers=["CPUExecutionProvider"])
    return _SESS


_SESS = None


# ---------------------------------------------------------------- 缓存
def key_of(src: str | Path, src_in: float = 0.0, dur: float | None = None) -> str:
    p = Path(src)
    try:
        st = p.stat()
        size, mtime = st.st_size, int(st.st_mtime)
    except OSError:
        size, mtime = 0, 0
    raw = json.dumps([str(p.resolve()).lower(), size, mtime,
                      round(float(src_in), 3),
                      None if dur is None else round(float(dur), 3)],
                     ensure_ascii=False)
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def cache_dir(key: str) -> Path:
    return cache_root() / key


def stems_of(key: str) -> dict:
    """已缓存的两条 wav（不存在返回空 dict）"""
    d = cache_dir(key)
    v, i = d / "vocals.wav", d / "inst.wav"
    out = {}
    if v.is_file() and v.stat().st_size > MIN_STEM_BYTES:
        out["vocals"] = v
    if i.is_file() and i.stat().st_size > MIN_STEM_BYTES:
        out["inst"] = i
    return out


def has_cache(key: str) -> bool:
    s = stems_of(key)
    return "vocals" in s and "inst" in s


def clear_cache(key: str) -> int:
    """删掉一份缓存，返回删掉的字节数"""
    d = cache_dir(key)
    if not d.is_dir():
        return 0
    n = 0
    for p in d.glob("*"):
        try:
            n += p.stat().st_size
            p.unlink()
        except OSError:
            pass
    try:
        d.rmdir()
    except OSError:
        pass
    return n


# ---------------------------------------------------------------- WAV 读写
def read_wav(p: Path) -> tuple[np.ndarray, int]:
    with wave.open(str(p), "rb") as w:
        ch, sw, sr, n = (w.getnchannels(), w.getsampwidth(),
                         w.getframerate(), w.getnframes())
        raw = w.readframes(n)
    if sw == 2:
        a = np.frombuffer(raw, np.int16).astype(np.float32) / 32768.0
    elif sw == 3:
        b = np.frombuffer(raw, np.uint8).reshape(-1, 3)
        v = (b[:, 0].astype(np.int32) | (b[:, 1].astype(np.int32) << 8)
             | (b[:, 2].astype(np.int32) << 16))
        v = np.where(v >= 1 << 23, v - (1 << 24), v)
        a = v.astype(np.float32) / float(1 << 23)
    elif sw == 4:
        a = np.frombuffer(raw, np.int32).astype(np.float32) / float(1 << 31)
    else:
        raise RuntimeError(f"不支持的位深 {sw * 8} bit")
    return a.reshape(-1, ch).T.astype(np.float32), sr


def write_wav(p: Path, a: np.ndarray, sr: int = SR) -> None:
    """a: [ch, n] float，写 16bit PCM"""
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".part.wav")
    x = np.clip(a, -1.0, 1.0).T
    x = (x * 32767.0).astype(np.int16)
    with wave.open(str(tmp), "wb") as w:
        w.setnchannels(x.shape[1])
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(x.tobytes())
    tmp.replace(p)


def extract_mix(src: str | Path, out: Path, src_in: float = 0.0,
                dur: float | None = None, report=None) -> Path:
    """源文件里抽一段 → 44.1k 立体声 wav"""
    out.parent.mkdir(parents=True, exist_ok=True)
    if report:
        report(10, "抽取音轨…")
    cmd = [ff(), "-y", "-v", "error"]
    if src_in > 0:
        cmd += ["-ss", f"{src_in:.3f}"]
    if dur is not None:
        cmd += ["-t", f"{dur:.3f}"]
    cmd += ["-i", str(src), "-vn", "-ac", "2", "-ar", str(SR),
            "-c:a", "pcm_s16le", str(out)]
    r = _run(cmd, capture_output=True, timeout=1800)
    if r.returncode != 0 or not out.is_file():
        raise RuntimeError("抽音轨失败：" +
                           (r.stderr or b"").decode("utf-8", "ignore")[:300])
    return out


# ---------------------------------------------------------------- DSP
def _hann(n: int) -> np.ndarray:
    return np.hanning(n + 1)[:-1].astype(np.float32)


_WIN = _hann(N_FFT)
_W2_INV = None


def _block(x: np.ndarray, sess) -> np.ndarray:
    """一块 [2, DIM_T*HOP + 2*PAD] → 人声 [2, 同长]

    输入要求正好 256 帧 STFT（前后各补 PAD）。
    """
    pad = N_FFT // 2
    ch, n = x.shape
    n_fr = DIM_T
    idx = np.arange(N_FFT)[None, :] + HOP * np.arange(n_fr)[:, None]
    frames = x[:, idx] * _WIN
    spec = np.fft.rfft(frames, axis=-1)                       # [ch, T, F]
    spec = spec[:, :, :DIM_F]                                 # 丢 Nyquist
    inp = np.stack([spec[0].real, spec[0].imag,
                    spec[1].real, spec[1].imag], axis=0)      # [4, T, F]
    inp = inp.transpose(0, 2, 1)[None].astype(np.float32)     # [1,4,F,T]
    y = sess.run(None, {sess.get_inputs()[0].name: inp})[0][0]
    comp = np.stack([y[0] + 1j * y[1], y[2] + 1j * y[3]], axis=0)   # [2, F, T]
    full = np.concatenate([comp, np.zeros((2, 1, n_fr), np.complex64)], axis=1)
    frames = np.fft.irfft(full.transpose(0, 2, 1), n=N_FFT, axis=-1) * _WIN
    out = np.zeros((ch, N_FFT + HOP * (n_fr - 1)), np.float32)
    wsum = np.zeros(N_FFT + HOP * (n_fr - 1), np.float32)
    w2 = _WIN * _WIN
    for t in range(n_fr):
        s = t * HOP
        out[:, s:s + N_FFT] += frames[:, t, :]
        wsum[s:s + N_FFT] += w2
    wsum[wsum < 1e-8] = 1e-8
    out /= wsum
    return out[:, pad:pad + n]                                # 与输入同长


def separate_array(x: np.ndarray, report=None, cancel=None) -> np.ndarray:
    """x: [ch, n] float32 → 人声 [ch, n]；inst 由调用方 mix − vocals 得到"""
    sess = _session()
    if x.shape[0] == 1:
        x = np.vstack([x, x])
    ch, n = x.shape
    pad = N_FFT // 2
    blk_hop = (DIM_T - KEEP_FRAMES) * HOP          # 每块前进的样本数
    blk_len = DIM_T * HOP                          # 每块覆盖的样本数
    out = np.zeros((ch, n), np.float32)
    got = np.zeros(n, np.float32)                  # 已写入的交叉淡化权重
    n_blk = max(1, int(np.ceil((n - KEEP_FRAMES * HOP) / blk_hop)))
    for b in range(n_blk):
        if cancel is not None and cancel.is_set():
            raise Cancelled()
        a = b * blk_hop
        z = min(n, a + blk_len)
        seg = x[:, max(0, a - pad):min(n, z + pad)]
        left = a - max(0, a - pad)
        seg = np.pad(seg, ((0, 0), (pad - left, 0)))
        right = (z + pad) - min(n, z + pad)
        seg = np.pad(seg, ((0, 0), (0, pad + right)))
        seg = seg[:, :blk_len + 2 * pad]
        if seg.shape[1] < blk_len + 2 * pad:
            seg = np.pad(seg, ((0, 0), (0, blk_len + 2 * pad - seg.shape[1])))
        y = _block(seg, sess)[:, :z - a]
        if b > 0 and KEEP_FRAMES:                  # 与上一块尾部交叉淡化
            k = min(KEEP_FRAMES * HOP, z - a)
            w = np.linspace(0.0, 1.0, k, dtype=np.float32)
            out[:, a:a + k] = out[:, a:a + k] * (1 - w) + y[:, :k] * w
            got[a:a + k] = 1.0
            out[:, a + k:z] = y[:, k:z - a]
        else:
            out[:, a:z] = y
        got[a:z] = 1.0
        if report:
            report(10 + int((b + 1) / n_blk * 80),
                   f"分离 {min(z / SR, n / SR):.1f}s / {n / SR:.1f}s")
    return out


# ---------------------------------------------------------------- 对外入口
def separate(src: str | Path, src_in: float = 0.0, dur: float | None = None,
             report=None, cancel=None, force: bool = False) -> dict:
    """返回 {"vocals": Path, "inst": Path, "cached": bool, "sec": float}

    src 可以是视频或音频；src_in / dur 是要处理的片段区间（秒）。
    """
    key = key_of(src, src_in, dur)
    d = cache_dir(key)
    if not force and has_cache(key):
        s = stems_of(key)
        if report:
            report(94, "命中缓存")
        return {"vocals": s["vocals"], "inst": s["inst"], "cached": True,
                "key": key, "sec": 0.0}

    import time as _t
    t0 = _t.time()
    ensure_model(report=report, cancel=cancel)
    if report:
        report(10, "抽取音轨…")
    mix_wav = d / "mix.wav"
    if not (mix_wav.is_file() and mix_wav.stat().st_size > MIN_STEM_BYTES):
        extract_mix(src, mix_wav, src_in, dur, report=report)
    x, sr = read_wav(mix_wav)
    if sr != SR:
        raise RuntimeError(f"抽样率 {sr} 不是 {SR}，抽音轨环节有问题")
    voc = separate_array(x, report=report, cancel=cancel)
    inst = x - voc
    if report:
        report(92, "写回 wav…")
    vpath, ipath = d / "vocals.wav", d / "inst.wav"
    write_wav(vpath, voc)
    write_wav(ipath, inst)
    if report:
        report(96, "完成")
    return {"vocals": vpath, "inst": ipath, "cached": False, "key": key,
            "sec": round(_t.time() - t0, 1)}


def mode_paths(res: dict, mode: str) -> list[tuple[str, Path]]:
    """mode: vocal / inst / both → [(标签, wav)]"""
    if mode == "vocal":
        return [("人声", res["vocals"])]
    if mode == "inst":
        return [("伴奏", res["inst"])]
    return [("人声", res["vocals"]), ("伴奏", res["inst"])]


def wav_seconds(p: Path) -> float:
    with wave.open(str(p), "rb") as w:
        return w.getnframes() / float(w.getframerate() or SR)
