"""预览代理（v0.7.8 · P1 #15；v0.7.24 工程级规格）：大素材压成轻量副本，预览只读代理

为什么需要：4K / 长 GOP 素材在预览里每次 seek 都要解大帧，播放头一拖就卡；
分段渲染也慢。代理片只是"看清构图和字幕"，导出永远走原片。

设计
- 一份源一个代理，路径按「绝对路径 + 文件大小 + mtime + 目标高 + 非默认 CRF」哈希
- 目标高度默认 540（宽按比例、偶数对齐），工程可切 360/540/720；源 ≤720p 的按目标高判断
- 生成用 libx264 veryfast / CRF 26（可切 23/26/28）/ 无音轨 / faststart
- 只在 `profile=preview` 且用户没关代理时替换；GIF / 封面 / 导出永远原片
- 生成失败或文件损坏就当没有代理，静默回退原片，不影响出片
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from ..proc import run as _run      # 无控制台黑窗

PROXY_HEIGHT = 540
PROXY_CRF = 26          # v0.7.24：默认仍走 CRF 26，老代理缓存继续命中
MIN_BYTES = 1024
VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v", ".flv", ".wmv",
              ".ts", ".mts", ".m2ts", ".mpg", ".mpeg", ".3gp"}


def is_video(p: str | Path) -> bool:
    return Path(p).suffix.lower() in VIDEO_EXTS


def _stat_key(p: Path, height: int, crf: int = PROXY_CRF) -> str:
    try:
        st = p.stat()
        stamp = f"{st.st_size}:{int(st.st_mtime)}"
    except OSError:
        stamp = "0:0"
    # 默认 CRF 不加进键，老版本生成的代理还能直接命中
    raw = f"{str(p).lower()}|{stamp}|{height}" + ("" if int(crf) == PROXY_CRF else f"|c{int(crf)}")
    return hashlib.sha1(raw.encode()).hexdigest()[:16]


def proxy_dir(cache_root: Path) -> Path:
    d = Path(cache_root) / "proxy"
    d.mkdir(parents=True, exist_ok=True)
    return d


def path_for(src: str | Path, cache_root: Path, height: int = PROXY_HEIGHT,
             crf: int = PROXY_CRF) -> Path:
    p = Path(src).resolve()
    tail = f"{int(height)}" if int(crf) == PROXY_CRF else f"{int(height)}_c{int(crf)}"
    return proxy_dir(cache_root) / f"px_{_stat_key(p, height, crf)}_{tail}.mp4"


def ready(src: str | Path, cache_root: Path, height: int = PROXY_HEIGHT,
          crf: int = PROXY_CRF) -> Path | None:
    """已有可用代理就返回路径，否则 None（调用方回退原片）"""
    p = Path(src)
    if not p.exists() or not is_video(p):
        return None
    out = path_for(p, cache_root, height, crf)
    return out if out.exists() and out.stat().st_size > MIN_BYTES else None


def _probe_h(src: Path) -> int:
    try:
        r = _run(
            ["ffprobe", "-v", "error", "-select_streams", "v:0",
             "-show_entries", "stream=height", "-of", "json", str(src)],
            capture_output=True, text=True, timeout=20)
        data = json.loads(r.stdout or "{}")
        return int((data.get("streams") or [{}])[0].get("height") or 0)
    except Exception:               # noqa: BLE001
        return 0


def needs_proxy(src: str | Path, height: int = PROXY_HEIGHT) -> bool:
    """源是视频且明显比目标高；≤720p 的解码本来就快，不值得再压一遍"""
    p = Path(src)
    if not p.exists() or not is_video(p):
        return False
    h = _probe_h(p)
    if not h:
        # 探测不到高度：仍做一份，反正预览回退逻辑能兜
        return True
    return h > max(int(height * 1.05), 720)


def make(src: str | Path, cache_root: Path, height: int = PROXY_HEIGHT,
         crf: int = PROXY_CRF, timeout: int = 1800, progress=None) -> Path | None:
    """生成代理（可被 UI 后台线程调用）；返回代理路径或 None（不需要/失败）"""
    p = Path(src)
    if not needs_proxy(p, height):
        return None
    out = path_for(p, cache_root, height, crf)
    if out.exists() and out.stat().st_size > MIN_BYTES:
        return out
    tmp = out.with_suffix(".tmp.mp4")
    if tmp.exists():
        tmp.unlink()
    args = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-i", str(p),
            "-vf", f"scale=-2:{int(height)}:flags=bicubic,setsar=1",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", str(max(16, min(34, int(crf)))),
            "-pix_fmt", "yuv420p", "-an", "-movflags", "+faststart",
            str(tmp)]
    try:
        r = _run(args, capture_output=True, text=True, timeout=timeout)
        if r.returncode != 0 or not tmp.exists() or tmp.stat().st_size <= MIN_BYTES:
            if tmp.exists():
                tmp.unlink(missing_ok=True)
            return None
        tmp.replace(out)
        return out
    except Exception:               # noqa: BLE001
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass
        return None
    finally:
        if progress:
            progress()
