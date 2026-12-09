"""素材探测与缩略图（ffprobe / ffmpeg）。

只做三件事：
1. `probe(path)`  → 拿真实时长、分辨率、帧率、有无音轨；
2. `make_thumb()` → 视频抽一帧、音频画波形、图片直接缩放，落 `runtime/cache/thumbs`；
3. `to_item()`    → 组装成素材库认识的 `MediaItem`。

刻意不引第三方媒体库：ffprobe/ffmpeg 是工程本来就依赖的外部工具，
`--shot` 与导出链路已经在用，这里只复用，不新增任何 pip 依赖。
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

from ..model.media import MediaItem
from ..model.project import FPS
from ..proc import run as _run      # 无控制台黑窗（打包后是 GUI 父进程）
from ..proc import tool as _tool_path    # v0.8.11：唯一的 ffmpeg/ffprobe 定位
from ..roots import ROOT  # noqa: E402  —— 打包后根目录由 exe 位置决定

THUMB_CACHE = ROOT / "runtime" / "cache" / "thumbs"

VIDEO_EXT = {".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v", ".wmv", ".flv", ".ts", ".mts", ".m2ts"}
AUDIO_EXT = {".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg", ".opus", ".wma"}
STILL_EXT = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff"}
ALL_EXT = VIDEO_EXT | AUDIO_EXT | STILL_EXT

STILL_FRAMES = 75          # 静帧默认给 3 秒（25 fps），和时间轴默认手感一致
THUMB_W = 256


@dataclass
class MediaInfo:
    path: Path
    kind: str              # video | still | audio
    dur: int               # 帧（按工程 fps 换算）
    w: int = 0
    h: int = 0
    fps: float = 0.0       # 源文件真实帧率（不是工程帧率）
    has_audio: bool = False
    codec: str = ""

    @property
    def name(self) -> str:
        return self.path.stem


def _tool(name: str) -> str:
    return _tool_path(name)     # v0.8.11：定位只留 app.proc.tool 一处


def kind_of(path: Path) -> str:
    ext = path.suffix.lower()
    if ext in VIDEO_EXT:
        return "video"
    if ext in AUDIO_EXT:
        return "audio"
    if ext in STILL_EXT:
        return "still"
    raise ValueError(f"不支持的素材格式：{ext or '无扩展名'}")


def probe(path: str | Path, fps: int = FPS) -> MediaInfo:
    """读真实媒体信息。任何失败都转成带原因的 ValueError（界面只接一种异常）。"""
    p = Path(path)
    if not p.exists():
        raise ValueError(f"文件不存在：{p}")
    if not p.is_file():
        raise ValueError(f"不是文件：{p}")
    kind = kind_of(p)
    if kind == "still":
        # 静帧也走一次 ffprobe：要拿到真实像素尺寸（竖图/横图决定卡片比例）
        info = _ffprobe(p)
        w, h, _rate_src = _wh(info)
        return MediaInfo(path=p, kind="still", dur=STILL_FRAMES, w=w, h=h)

    info = _ffprobe(p)
    w, h, rate = _wh(info)
    has_audio = any(s.get("codec_type") == "audio" for s in info.get("streams", []))
    sec = _duration(info)
    if sec <= 0:
        raise ValueError(f"读不到时长：{p.name}")
    if kind == "video" and not any(s.get("codec_type") == "video" for s in info.get("streams", [])):
        raise ValueError(f"{p.name} 没有视频流（可能只是封面音频）")
    return MediaInfo(path=p, kind=kind, dur=max(1, round(sec * fps)),
                     w=w, h=h, fps=rate, has_audio=has_audio,
                     codec=_codec(info))


def _ffprobe(p: Path) -> dict:
    cmd = [_tool("ffprobe"), "-v", "error", "-print_format", "json",
           "-show_format", "-show_streams", str(p)]
    r = _run(cmd, capture_output=True, text=True,
             encoding="utf-8", errors="replace")
    if r.returncode != 0:
        msg = (r.stderr or "").strip().splitlines()
        raise ValueError(f"ffprobe 读不了 {p.name}：{msg[-1] if msg else '未知错误'}")
    try:
        return json.loads(r.stdout or "{}")
    except json.JSONDecodeError as e:
        raise ValueError(f"ffprobe 输出不是 JSON：{e}") from e


def _rotation(s: dict) -> int:
    """显示方向（度）：优先读 Display Matrix，再看老式 tags.rotate。

    ffmpeg / mpv 解码时会自动按这个角度旋转，所以对外报的 w/h 必须是
    旋转后的显示尺寸；OpenCV 不会自动转，抠像/跟踪要自己补 rotate。
    """
    r = 0
    for sd in (s.get("side_data_list") or []):
        if not isinstance(sd, dict):
            continue
        if sd.get("rotation") is not None:
            r = sd.get("rotation")
            break
    if not r:
        tags = s.get("tags") or {}
        if tags.get("rotate") is not None:
            r = tags.get("rotate")
    try:
        r = int(round(float(r))) % 360
    except (TypeError, ValueError):
        return 0
    return r if r in (0, 90, 180, 270) else 0


def _wh(info: dict) -> tuple[int, int, float]:
    for s in info.get("streams", []):
        if s.get("codec_type") == "video":
            rate = _rate(s.get("avg_frame_rate") or s.get("r_frame_rate") or "0/1")
            w, h = int(s.get("width") or 0), int(s.get("height") or 0)
            if _rotation(s) in (90, 270):
                w, h = h, w          # 显示尺寸：竖拍手机素材宽高互换
            return w, h, rate
    return 0, 0, 0.0


def display_rotation(path: str | Path) -> int:
    """读视频的显示旋转角（0/90/180/270），失败按 0 处理。"""
    try:
        info = _ffprobe(Path(path))
    except (ValueError, OSError):
        return 0
    for s in info.get("streams", []):
        if s.get("codec_type") == "video":
            return _rotation(s)
    return 0


def _rate(txt: str) -> float:
    try:
        if "/" in txt:
            a, b = txt.split("/", 1)
            return round(float(a) / float(b), 3) if float(b) else 0.0
        return round(float(txt), 3)
    except (ValueError, ZeroDivisionError):
        return 0.0


def _duration(info: dict) -> float:
    fmt = info.get("format") or {}
    try:
        if fmt.get("duration"):
            return float(fmt["duration"])
    except ValueError:
        pass
    for s in info.get("streams", []):
        try:
            if s.get("duration"):
                return float(s["duration"])
        except ValueError:
            continue
    return 0.0


def _codec(info: dict) -> str:
    for s in info.get("streams", []):
        if s.get("codec_type") == "video":
            return str(s.get("codec_name") or "")
    return ""


# ---------- 缩略图 ----------
def thumb_path(src: Path, w: int = THUMB_W) -> Path:
    """按 路径 + mtime + 体积 做键：文件换了内容，缩略图自动失效"""
    try:
        st = src.stat()
        sig = f"{src}|{int(st.st_mtime)}|{st.st_size}|{w}"
    except OSError:
        sig = f"{src}|missing|{w}"
    h = hashlib.sha1(sig.encode("utf-8")).hexdigest()[:10]
    ext = ".png" if kind_of(src) == "audio" else ".jpg"
    return THUMB_CACHE / f"{src.stem}_{h}{ext}"


def make_thumb(src: str | Path, dst: Path | None = None, at: float | None = None,
               w: int = THUMB_W, force: bool = False) -> Path:
    """视频/图片抽一帧、音频画波形。返回缩略图路径（已存在则直接复用）。"""
    p = Path(src)
    if not p.exists():
        raise ValueError(f"文件不存在：{p}")
    dst = Path(dst) if dst else thumb_path(p, w)
    if dst.exists() and not force:
        return dst
    dst.parent.mkdir(parents=True, exist_ok=True)
    kind = kind_of(p)
    if kind == "audio":
        cmd = [_tool("ffmpeg"), "-y", "-v", "error", "-i", str(p), "-filter_complex",
               f"showwavespic=s={w}x144:colors=0x8FBDF5", "-frames:v", "1", str(dst)]
    else:
        if at is None:
            sec = _duration(_ffprobe(p)) if kind == "video" else 0.0
            at = min(max(sec * 0.2, 0.0), max(sec - 0.1, 0.0)) if sec else 0.0
        cmd = [_tool("ffmpeg"), "-y", "-v", "error"]
        if at > 0:
            cmd += ["-ss", f"{at:.3f}"]
        cmd += ["-i", str(p), "-frames:v", "1",
                "-vf", f"scale={w}:-2", str(dst)]
    r = _run(cmd, capture_output=True, text=True,
             encoding="utf-8", errors="replace")
    if r.returncode != 0 or not dst.exists():
        msg = (r.stderr or "").strip().splitlines()
        raise ValueError(f"抽缩略图失败 {p.name}：{msg[-1] if msg else '未知错误'}")
    return dst


def to_item(path: str | Path, idx: int, tag: str = "",
            want_thumb: bool = True) -> MediaItem:
    """一个文件 → 素材卡片数据（探测 + 缩略图，任一失败都抛 ValueError）

    v0.8.10：`want_thumb=False` 只探测、不出缩略图（92 ms/个），卡片先用占位图，
    缩略图交给后台线程补（见 main_window._gen_thumbs_async）。
    """
    info = probe(path)
    thumb = make_thumb(info.path) if want_thumb else None
    return MediaItem(id=idx, name=info.name, kind=info.kind, dur=info.dur,
                     thumb=thumb, tag=tag or _tag_of(info), src=str(info.path),
                     has_audio=bool(info.has_audio))


def _tag_of(info: MediaInfo) -> str:
    """卡片只有一行副标题的宽度（约 84px），这里只放最短也最有用的信息"""
    if info.kind == "audio":
        return "音频"
    if info.w and info.h:
        return f"{info.w}×{info.h}"
    return "静帧" if info.kind == "still" else "视频"


# ---------- 波形峰值（时间轴音频轨用） ----------
WAVE_CACHE = ROOT / "runtime" / "cache" / "waves"
WAVE_RATE = 8000          # 只为取形状，8 kHz 单声道足够
WAVE_BUCKETS = 2048       # 一条素材缓存的峰值点数


def wave_path(src: Path) -> Path:
    try:
        st = src.stat()
        sig = f"{src}|{int(st.st_mtime)}|{st.st_size}|wave"
    except OSError:
        sig = f"{src}|missing|wave"
    h = hashlib.sha1(sig.encode("utf-8")).hexdigest()[:10]
    return WAVE_CACHE / f"{src.stem}_{h}.json"


def make_wave(src: str | Path, buckets: int = WAVE_BUCKETS,
              force: bool = False) -> list[float]:
    """解 PCM 抽峰值，0~1 归一化。结果按 路径+mtime+体积 缓存成 json。"""
    p = Path(src)
    if not p.exists():
        raise ValueError(f"文件不存在：{p}")
    dst = wave_path(p)
    if dst.exists() and not force:
        try:
            data = json.loads(dst.read_text(encoding="utf-8"))
            return [float(x) for x in data]
        except (OSError, ValueError, TypeError):
            pass                                    # 缓存坏了就重算
    dst.parent.mkdir(parents=True, exist_ok=True)
    r = _run(
        [_tool("ffmpeg"), "-v", "error", "-i", str(p), "-vn", "-sn",
         "-ac", "1", "-ar", str(WAVE_RATE), "-f", "s16le", "pipe:1"],
        capture_output=True)
    if r.returncode != 0 or not r.stdout:
        # 没有音轨（纯彩条样片就是这样）不该让时间轴绘制报错，落空表即可
        dst.write_text("[]", encoding="utf-8")
        return []
    import numpy as np
    pcm = np.frombuffer(r.stdout, dtype=np.int16).astype(np.float32)
    n = int(pcm.size)
    if n == 0:
        peaks = [0.0] * buckets
    else:
        buckets = max(8, min(int(buckets), n))
        step = n / buckets
        # 每段取绝对值最大值 —— 比平均更接近"看得见"的包络
        arr = np.abs(pcm) / 32768.0
        idx = (np.arange(buckets) * step).astype(np.int64)
        ends = np.minimum((idx + int(np.ceil(step))).clip(1), n)
        starts = np.minimum(idx, n - 1)
        peaks = []
        for a, b in zip(starts, ends):
            seg = arr[a:b] if b > a else arr[a:a + 1]
            peaks.append(round(float(seg.max()) if seg.size else 0.0, 4))
    dst.write_text(json.dumps(peaks), encoding="utf-8")
    return peaks


def scan_folder(folder: str | Path, start_id: int = 1, recursion: bool = False,
                want_thumb: bool = True) -> list[MediaItem]:
    """扫一个目录里的素材（默认不递归）。坏文件跳过，不整批失败。"""
    d = Path(folder)
    if not d.is_dir():
        raise ValueError(f"不是目录：{d}")
    files = sorted(p for p in (d.rglob("*") if recursion else d.glob("*"))
                   if p.is_file() and p.suffix.lower() in ALL_EXT)
    items: list[MediaItem] = []
    idx = start_id
    for f in files:
        try:
            items.append(to_item(f, idx, want_thumb=want_thumb))
        except ValueError:
            continue
        idx += 1
    return items
