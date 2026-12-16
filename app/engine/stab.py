"""v0.7.67 视频防抖：两遍 vidstab（detect → transform），输出整段缓存 mp4。

为什么两遍：vidstabdetect 只分析运动、把每帧的抖动矩阵写进 .trf；
vidstabtransform 再按这份矩阵平滑轨迹。一遍做不了，所以中间那趟纯分析
（-f null）是必须的。

产物是「和原片同尺寸、同帧率、同方向」的普通 mp4，独立于原片：
- 音频仍走原片（合成器 _mix_clips 用 c.src），缓存只负责画面；
- 合成器只认 visual_src()，有有效缓存就用缓存，和抠像缓存同一套机制；
- 先写 .tmp 再 replace，处理失败 / 取消不会破坏上一份可用缓存。
"""
from __future__ import annotations

import hashlib
import os
import subprocess
from pathlib import Path

from PySide6.QtCore import QThread, Signal

from ..io.probe import display_rotation
from ..proc import run as _proc_run, tool as _tool   # 无控制台黑窗 + 唯一 ffmpeg 定位
from ..roots import ROOT  # noqa: E402  —— 打包后根目录由 exe 位置决定

CACHE = ROOT / "runtime" / "cache" / "stab"
STAB_VERSION = "vidstab-2pass-1"

# 三档预设：剪映的「较平稳 / 推荐 / 最稳定」
# shakiness 越大越认为小位移是抖动；smooth 越大轨迹越平（也越容易漂）；
# zoom 是额外裁切百分比（optzoom=2 时取 max(自动最优, zoom)）。
PRESETS = {
    "light":  {"name": "轻微",  "shakiness": 4, "smooth": 8,  "zoom": 2},
    "medium": {"name": "标准",  "shakiness": 6, "smooth": 15, "zoom": 5},
    "strong": {"name": "强力",  "shakiness": 8, "smooth": 25, "zoom": 9},
}
DEFAULT_PRESET = "medium"
ACCURACY = 9
REGION_MIN = 16          # v0.7.93 区域防抖：裁剪框最小边（像素）


def resolve_params(preset: str = DEFAULT_PRESET, shakiness: int | None = None,
                   smooth: int | None = None, zoom: int | None = None) -> dict:
    """把档位和覆盖值合成一组实际参数（钳到 vidstab 的合法区间）。"""
    base = dict(PRESETS.get(str(preset or ""), PRESETS[DEFAULT_PRESET]))
    sh = int(base["shakiness"] if shakiness is None else shakiness)
    sm = int(base["smooth"] if smooth is None else smooth)
    zm = int(base["zoom"] if zoom is None else zoom)
    return {
        "preset": str(preset or DEFAULT_PRESET),
        "shakiness": max(1, min(10, sh)),
        "smooth": max(1, min(60, sm)),
        "zoom": max(0, min(30, zm)),
        "accuracy": ACCURACY,
    }


def clean_region(region) -> dict | None:
    """v0.7.93 归一化区域 → 干净 dict；None / 无效 / 覆盖整幅 → None（= 全幅防抖）。

    统一夹紧到 [0,1]、最小 10%，并保证 x+w ≤ 1、y+h ≤ 1（超了就把宽高收回）。
    """
    if not isinstance(region, dict) or not region:
        return None
    try:
        # 左 / 上先夹到 ≤0.90：否则宽 / 高被抬到最小 0.10 时 x+w 会超过 1
        x = max(0.0, min(0.90, float(region.get("x", 0.0))))
        y = max(0.0, min(0.90, float(region.get("y", 0.0))))
        w = max(0.0, min(1.0, float(region.get("w", 0.0))))
        h = max(0.0, min(1.0, float(region.get("h", 0.0))))
    except (TypeError, ValueError):
        return None
    if w <= 0 or h <= 0:
        return None
    w = max(0.10, min(w, 1.0 - x))
    h = max(0.10, min(h, 1.0 - y))
    if w >= 0.999 and h >= 0.999:
        return None
    return {"x": round(x, 4), "y": round(y, 4), "w": round(w, 4),
            "h": round(h, 4)}


def region_sig(region) -> str:
    """缓存键用的区域串（无区域写 "full"）。"""
    r = clean_region(region)
    if not r:
        return "full"
    return f"{r['x']:.4f},{r['y']:.4f},{r['w']:.4f},{r['h']:.4f}"


def region_px(region, src: str) -> tuple[int, int, int, int] | None:
    """归一化区域 → 实际裁剪像素 (x,y,w,h)；取偶数并夹到画面内；无效返回 None。"""
    r = clean_region(region)
    if not r:
        return None
    W, H, _d = probe_size(src)
    if W <= 0 or H <= 0:
        return None
    # ffmpeg 默认按元数据自动旋转，crop 作用在「旋转后」的画面上；
    # 用户在预览里框的也是旋转后画面 —— 所以这里要换成显示尺寸。
    if display_rotation(src) in (90, 270):
        W, H = H, W

    def even(v: float, lo: int, hi: int) -> int:
        return _even(v, lo, hi)

    x = even(r["x"] * W, 0, max(0, W - REGION_MIN))
    y = even(r["y"] * H, 0, max(0, H - REGION_MIN))
    w = even(r["w"] * W, REGION_MIN, W - x)
    h = even(r["h"] * H, REGION_MIN, H - y)
    if w < REGION_MIN or h < REGION_MIN:
        return None
    return x, y, w, h


def cache_key(src: str, preset: str = DEFAULT_PRESET, shakiness: int | None = None,
              smooth: int | None = None, zoom: int | None = None,
              region=None, max_height: int | None = None) -> str:
    p = resolve_params(preset, shakiness, smooth, zoom)
    rot = display_rotation(src)
    rsig = region_sig(region)
    # v0.8.56 防抖吃代理：分析/编码高度变了缓存必须失效，否则会把 4K 的旧缓存
    # 当成 720 的结果用（画面糊、还看不出原因）。
    hsig = f"h{int(max_height or 0)}"
    try:
        st = os.stat(src)
        sig = (f"{Path(src).resolve()}|{st.st_size}|{int(st.st_mtime)}|"
               f"{p['shakiness']}|{p['smooth']}|{p['zoom']}|{p['accuracy']}|"
               f"rot{rot}|{rsig}|{hsig}|{STAB_VERSION}")
    except OSError:
        sig = (f"{src}|{preset}|{shakiness}|{smooth}|{zoom}|rot{rot}|"
               f"{rsig}|{hsig}|{STAB_VERSION}")
    return hashlib.sha1(sig.encode("utf-8")).hexdigest()[:16]


def _even(v: float, lo: int = 0, hi: int = 10 ** 9) -> int:
    """取偶数并夹到 [lo, hi]（与 region_px 里的那份同算法，v0.8.56 提到模块级）。"""
    n = int(round(v)) // 2 * 2
    if n < lo:
        n = lo + (lo % 2)
    if n > hi:
        n = hi // 2 * 2
    return n


def work_size(src: str, max_height: int | None = None) -> tuple[int, int]:
    """防抖实际工作的画面尺寸（v0.8.56）。

    `max_height` 给定时按高度缩到该值（不放大），宽按比例、两边取偶。
    返回 (0, 0) 表示读不到尺寸 —— 调用方按原片跑，别在这里抛。
    """
    W, H, _d = probe_size(src)
    if W <= 0 or H <= 0:
        return 0, 0
    cap = int(max_height or 0)
    if cap > 0 and H > cap:
        H2 = max(2, _even(cap, 2, H))
        W2 = max(2, _even(W * H2 / float(H), 2, W))
        return W2, H2
    return _even(W), _even(H)


def _ff_cmd(*args: str) -> list[str]:
    return ["ffmpeg", "-hide_banner", "-nostdin", "-y", "-loglevel", "error",
            "-nostats", "-progress", "pipe:1"] + list(args)


def _esc_path(p: Path) -> str:
    """滤镜参数里的 Windows 路径：正斜杠 + 冒号转义 + 单引号包裹。

    项目根叫 `PigHoush Cut`，路径里带空格；不整体加引号 ffmpeg 会把空格
    后面的部分当成别的参数，detect 直接 EINVAL（实测 exit -22）。
    """
    return "'" + str(p).replace("\\", "/").replace(":", "\\:") + "'"


def _run(cmd: list[str], total_s: float, lo: int, hi: int, progress=None,
         stop=None) -> None:
    """跑一条 ffmpeg，按 -progress 的 out_time_us 把进度映射到 [lo, hi]。"""
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, text=True, encoding="utf-8",
                            errors="replace", creationflags=flags)
    span = max(1, hi - lo)
    try:
        for line in proc.stdout or []:
            if stop and stop():
                proc.terminate()
                break
            line = line.strip()
            if line.startswith("out_time_us="):
                try:
                    us = int(line.split("=", 1)[1])
                except ValueError:
                    continue
                if total_s > 0 and progress:
                    frac = max(0.0, min(1.0, us / 1e6 / total_s))
                    progress(int(lo + span * frac))
            elif line == "progress=end" and progress:
                progress(hi)
    finally:
        try:
            proc.stdout and proc.stdout.close()
        except Exception:                                  # noqa: BLE001
            pass
        rc = proc.wait()
    if stop and stop():
        raise RuntimeError("已取消")
    if rc != 0:
        raise RuntimeError(f"ffmpeg 失败（exit {rc}）")


def render_stab(src: str, out: str | None = None, preset: str = DEFAULT_PRESET,
                shakiness: int | None = None, smooth: int | None = None,
                zoom: int | None = None, fps: float = 25.0,
                duration: float = 0.0, progress=None, stop=None,
                region=None, max_height: int | None = None) -> dict:
    """两遍防抖，输出 H.264 缓存；返回缓存元数据。

    region 非空时只在该矩形内分析运动（v0.7.93 区域防抖）：
    detect 前面垫一层 crop，矩阵仍是像素位移，transform 照常作用于全幅 ——
    效果是框内主体被稳住、框外跟着主体一起移动（剪映「区域防抖」的语义）。

    max_height（v0.8.56「防抖吃代理」）：两遍都在这条高度上跑，不读原片像素。
    vidstab 的位移矩阵是**分析那张画面的像素单位**，detect 与 transform
    必须在同一尺寸上，所以整条链一起缩 —— 只缩 detect 会让矩阵对不上、
    画面出现系统性漂移。合成器最终还会把素材缩到画布，工程 1080p 时用
    1080 高做防抖不损失可见细节；工程 4K 就别传这个值。
    """
    p = resolve_params(preset, shakiness, smooth, zoom)
    reg = clean_region(region)
    rpx = region_px(reg, src) if reg else None
    if reg and not rpx:
        reg = None                      # 读不到尺寸 / 区域无效 → 退回全幅
    # 工作尺寸：缩了就把区域框同比缩（区域是原片像素坐标）
    sw, sh = work_size(src, max_height)
    pre = ""
    if rpx and sw and sh:
        W, H, _d = probe_size(src)
        if W and H and (sw != W or sh != H):
            fx, fy = sw / float(W), sh / float(H)
            rpx = (_even(rpx[0] * fx, 0, sw - 2), _even(rpx[1] * fy, 0, sh - 2),
                   max(2, _even(rpx[2] * fx, 2, sw)), max(2, _even(rpx[3] * fy, 2, sh)))
    W0, H0, _d2 = probe_size(src)
    if sw and sh and W0 and H0 and (sw != W0 or sh != H0):
        pre = f"scale={sw}:{sh}:flags=bicubic"
    key = cache_key(src, p["preset"], p["shakiness"], p["smooth"], p["zoom"], reg,
                    max_height)
    CACHE.mkdir(parents=True, exist_ok=True)
    out_p = Path(out) if out else CACHE / f"stab_{key}.mp4"
    trf_p = CACHE / f"stab_{key}.trf"
    tmp_p = out_p.with_name(out_p.stem + ".tmp" + out_p.suffix)
    for f in (tmp_p, trf_p):
        try:
            f.unlink(missing_ok=True)
        except OSError:
            pass

    if progress:
        progress(0)
    # 第一遍：只分析，不编码
    det_vf = (f"vidstabdetect=shakiness={p['shakiness']}:"
              f"accuracy={p['accuracy']}:result={_esc_path(trf_p)}")
    if rpx:
        det_vf = f"crop={rpx[2]}:{rpx[3]}:{rpx[0]}:{rpx[1]}," + det_vf
    if pre:
        det_vf = pre + "," + det_vf
    det = _ff_cmd("-i", str(src), "-map", "0:v:0", "-an",
                  "-vf", det_vf, "-f", "null", "-")
    try:
        _run(det, duration, 0, 40, progress, stop)
        if not trf_p.exists() or trf_p.stat().st_size <= 0:
            raise RuntimeError("没有生成防抖矩阵（vidstabdetect 无输出）")
        # 第二遍：按矩阵平滑 + 裁切编码（尺寸必须与第一遍一致）
        tf = (f"vidstabtransform=input={_esc_path(trf_p)}:smoothing={p['smooth']}:"
              f"zoom={p['zoom']}:optzoom=2:interpol=bicubic")
        if pre:
            tf = pre + "," + tf
        tfps = f",fps={float(fps):.6f}" if fps and fps > 0 else ""
        trans = _ff_cmd("-i", str(src), "-map", "0:v:0", "-an",
                        "-vf", tf + tfps,
                        "-c:v", "libx264", "-preset", "veryfast", "-crf", "15",
                        "-pix_fmt", "yuv420p", "-movflags", "+faststart",
                        str(tmp_p))
        _run(trans, duration, 40, 100, progress, stop)
        if not tmp_p.exists() or tmp_p.stat().st_size <= 1024:
            raise RuntimeError("没有生成有效防抖缓存")
        tmp_p.replace(out_p)
    except BaseException:
        for f in (tmp_p, trf_p):
            try:
                f.unlink(missing_ok=True)
            except OSError:
                pass
        raise
    try:
        trf_p.unlink(missing_ok=True)
    except OSError:
        pass
    return {"cache": str(out_p), "key": key, "src": str(src),
            "preset": p["preset"], "shakiness": p["shakiness"],
            "smooth": p["smooth"], "zoom": p["zoom"], "version": STAB_VERSION,
            "work_w": sw or W0, "work_h": sh or H0,
            "scaled": bool(pre),
            "region": dict(reg) if reg else None}


def probe_size(path: str) -> tuple[int, int, float]:
    """读缓存的实际尺寸与时长（ffprobe），失败返回 (0,0,0)。

    v0.8.29：这里原来调 `_run(...)`，而本文件第 151 行又定义了同名的
    `_run(cmd, total_s, lo, hi, ...)`（跑 ffmpeg 记进度那条）—— 模块级重名把
    `proc.run` 覆盖掉了，于是每次调用都 TypeError 被 except 吞成 (0,0,0)。
    表现是 region_px() 永远返回 None：用户在预览里拖的防抖框被静默丢掉，
    整段按全画面防抖。现在子进程入口改叫 `_proc_run`，并且用 `tool()` 定位
    ffprobe（PATH 里没有 ffmpeg 时也能用）。
    """
    import json
    try:
        r = _proc_run(
            [_tool("ffprobe"), "-v", "error", "-select_streams", "v:0",
             "-show_entries", "stream=width,height:format=duration", "-of", "json",
             str(path)], capture_output=True, text=True, timeout=20)
        d = json.loads(r.stdout or "{}")
        s = (d.get("streams") or [{}])[0]
        return int(s.get("width") or 0), int(s.get("height") or 0), \
            float((d.get("format") or {}).get("duration") or 0)
    except Exception:                                      # noqa: BLE001
        return 0, 0, 0.0


class StabWorker(QThread):
    done = Signal(object)
    fail = Signal(str)
    progress = Signal(int)

    def __init__(self, src: str, preset: str = DEFAULT_PRESET, fps: float = 25.0,
                 duration: float = 0.0, out: str | None = None,
                 shakiness: int | None = None, smooth: int | None = None,
                 zoom: int | None = None, region=None, parent=None,
                 max_height: int | None = None):
        super().__init__(parent)
        self.src = str(src)
        self.preset = preset
        self.fps = float(fps or 25.0)
        self.duration = float(duration or 0.0)
        self.out = out
        self.shakiness = shakiness
        self.smooth = smooth
        self.zoom = zoom
        self.region = clean_region(region)
        self.max_height = max_height
        self._stop = False

    def cancel(self):
        self._stop = True

    def run(self):
        try:
            meta = render_stab(self.src, self.out, self.preset, self.shakiness,
                               self.smooth, self.zoom, self.fps, self.duration,
                               self.progress.emit, lambda: self._stop,
                               self.region, self.max_height)
            self.done.emit(meta)
        except Exception as e:                             # noqa: BLE001
            if not self._stop:
                self.fail.emit(f"{type(e).__name__}: {e}")
