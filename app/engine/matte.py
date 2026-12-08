"""P2 #26 智能抠像：u2net 主体分割 → 带 alpha 的 ProRes 4444 缓存。

本地 venv 里跑 rembg 的 u2net ONNX 模型（CPU 推理约 0.5s/帧），比 GrabCut
更适应真实人像/物体；缓存是独立视频，合成器照常按 src_in / 变速处理，
原片仍负责音频，互不干扰。模型缺失或不可用时回退 GrabCut。

2026-12-03 修复：缓存输出按原片宽高比缩进 960×540 以内，不再强行拉成
16:9；竖屏 / 4:3 素材的抠像不再被横向压扁。先写临时文件，成功后再替换，
编码失败不会破坏上一份可用缓存。
"""
from __future__ import annotations

import hashlib
import os
import subprocess
from pathlib import Path

from PySide6.QtCore import QThread, Signal

from ..io.probe import display_rotation
from ..roots import ROOT  # noqa: E402  —— 打包后根目录由 exe 位置决定

CACHE = ROOT / "runtime" / "cache" / "matte"
OUT_W, OUT_H = 960, 540
DEFAULT_ROI = (0.16, 0.03, 0.68, 0.94)
MATTE_MODEL = "u2net"
MATTE_VERSION = "u2net-rgba4-aspect-rot2"


def _rotate_frame(frame, deg: int):
    """OpenCV 不会读显示矩阵；按 ffmpeg 的显示方向把帧转正。"""
    import cv2
    if deg == 90:
        return cv2.rotate(frame, cv2.ROTATE_90_CLOCKWISE)
    if deg == 180:
        return cv2.rotate(frame, cv2.ROTATE_180)
    if deg == 270:
        return cv2.rotate(frame, cv2.ROTATE_90_COUNTERCLOCKWISE)
    return frame


def output_size(src_w: int, src_h: int) -> tuple[int, int]:
    """抠像缓存尺寸：等比缩进 960×540，禁止把竖屏/4:3 拉成 16:9。"""
    if src_w <= 0 or src_h <= 0:
        return OUT_W, OUT_H
    fit = min(OUT_W / src_w, OUT_H / src_h)
    w = max(2, int(round(src_w * fit)) // 2 * 2)
    h = max(2, int(round(src_h * fit)) // 2 * 2)
    return w, h


def cache_key(src: str, roi=DEFAULT_ROI, fps: int = 25) -> str:
    rot = display_rotation(src)
    try:
        st = os.stat(src)
        sig = (f"{Path(src).resolve()}|{st.st_size}|{int(st.st_mtime)}|{roi}|{fps}|"
               f"{OUT_W}x{OUT_H}|rot{rot}|{MATTE_VERSION}")
    except OSError:
        sig = f"{src}|{roi}|{fps}|rot{rot}|{MATTE_VERSION}"
    return hashlib.sha1(sig.encode("utf-8")).hexdigest()[:16]


def _refine_alpha(a, proc_w: int, proc_h: int):
    import cv2
    import numpy as np
    k = max(3, int(min(proc_w, proc_h) * 0.012) * 2 + 1)
    ker = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))
    a = cv2.morphologyEx(a, cv2.MORPH_CLOSE, ker, iterations=1)
    a = cv2.morphologyEx(a, cv2.MORPH_OPEN, ker, iterations=1)
    a = cv2.GaussianBlur(a, (0, 0), max(1.0, min(proc_w, proc_h) * 0.006))
    return np.clip(a, 0, 255).astype(np.uint8)


def render_matte(src: str, out: str | None = None, roi=DEFAULT_ROI,
                 progress=None, stop=None) -> dict:
    """逐帧 u2net 分割，输出等比缩放的 yuva444p10le ProRes 4444；返回缓存元数据。"""
    import cv2
    import numpy as np

    key = cache_key(src, roi)
    CACHE.mkdir(parents=True, exist_ok=True)
    out_p = Path(out) if out else CACHE / f"matte_{key}.mov"
    cap = cv2.VideoCapture(src)
    if not cap.isOpened():
        raise RuntimeError(f"打不开素材：{src}")
    # OpenCV 4.5+ 默认按显示矩阵自动转帧（CAP_PROP_ORIENTATION_AUTO=1），
    # 会和下面的 _rotate_frame 重复旋转；这里关掉，统一由我们按 rot 转一次。
    try:
        cap.set(cv2.CAP_PROP_ORIENTATION_AUTO, 0)
    except Exception:                                      # noqa: BLE001
        pass
    rot = display_rotation(src)
    src_fps = cap.get(cv2.CAP_PROP_FPS) or 25
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    ow, oh = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    if rot in (90, 270):
        ow, oh = oh, ow          # 与播放器/合成器一致，用显示宽高
    if ow <= 0 or oh <= 0:
        raise RuntimeError("素材尺寸无效")
    # 竖屏 1080×1920 → 304×540，4:3 → 720×540；16:9 仍是 960×540
    out_w, out_h = output_size(ow, oh)

    try:
        from rembg import new_session, remove
        session = new_session(MATTE_MODEL)
        infer = lambda frame: remove(frame, session=session)  # noqa: E731
    except Exception:                                      # noqa: BLE001
        infer = None

    # 先写临时文件：中途失败不覆盖上一份可用缓存
    tmp_p = out_p.with_name(out_p.stem + ".tmp" + out_p.suffix)
    err_p = tmp_p.with_suffix(".stderr.txt")
    for p in (tmp_p, err_p):
        try:
            p.unlink(missing_ok=True)
        except OSError:
            pass
    cmd = [
        "ffmpeg", "-y", "-loglevel", "error",
        "-f", "rawvideo", "-pix_fmt", "rgba",
        "-s", f"{out_w}x{out_h}", "-r", f"{float(src_fps):.6f}",
        "-i", "pipe:0", "-an",
        "-vf", "format=yuva444p10le",
        "-c:v", "prores_ks", "-profile:v", "4", "-pix_fmt", "yuva444p10le",
        "-vendor", "apl0", str(tmp_p),
    ]
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    # stderr 落临时文件，不挂 PIPE：编码报错多时管道写满会反过来卡住 stdin
    err_f = open(err_p, "wb")
    try:
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                stderr=err_f, creationflags=flags)
    except Exception:
        err_f.close()
        raise
    bgd = np.zeros((1, 65), np.float64)
    fgd = np.zeros((1, 65), np.float64)
    mask_prev = None
    n = 0
    stopped = False
    proc_w = 640
    proc_h = max(2, int(round(proc_w * oh / ow / 2)) * 2)
    rx, ry, rw, rh = roi
    rect = (int(rx * proc_w), int(ry * proc_h),
            max(4, int(rw * proc_w)), max(4, int(rh * proc_h)))
    try:
        while True:
            if stop and stop():
                stopped = True
                break
            ok, frame = cap.read()
            if not ok:
                break
            frame = _rotate_frame(frame, rot)
            if infer is not None:
                bgra = infer(frame)
                # rembg 返回的是 BGR(A)，rawvideo 走 rgba，需要换回 RGB
                rgba = cv2.resize(bgra, (out_w, out_h), interpolation=cv2.INTER_AREA)[..., [2, 1, 0, 3]]
                rgba = np.ascontiguousarray(rgba)
                rgba[..., 3] = _refine_alpha(rgba[..., 3], out_w, out_h)
            else:
                # 回退：GrabCut 首帧定 ROI，后续掩码继承 + 边缘钉背景
                small = cv2.resize(frame, (proc_w, proc_h), interpolation=cv2.INTER_AREA)
                if mask_prev is None:
                    mask = np.zeros((proc_h, proc_w), np.uint8)
                    cv2.grabCut(small, mask, rect, bgd, fgd, 5, cv2.GC_INIT_WITH_RECT)
                else:
                    mask = mask_prev.copy()
                    mask[mask == cv2.GC_FGD] = cv2.GC_PR_FGD
                    mask[mask == cv2.GC_PR_BGD] = cv2.GC_BGD
                    b = max(2, int(min(proc_w, proc_h) * 0.03))
                    mask[:b, :] = cv2.GC_BGD
                    mask[-b:, :] = cv2.GC_BGD
                    mask[:, :b] = cv2.GC_BGD
                    mask[:, -b:] = cv2.GC_BGD
                    cv2.grabCut(small, mask, None, bgd, fgd, 3, cv2.GC_INIT_WITH_MASK)
                mask_prev = mask.copy()
                a = np.where((mask == cv2.GC_FGD) | (mask == cv2.GC_PR_FGD), 255, 0).astype(np.uint8)
                a = cv2.resize(a, (out_w, out_h), interpolation=cv2.INTER_LINEAR)
                a = _refine_alpha(a, out_w, out_h)
                rgb = cv2.resize(frame, (out_w, out_h), interpolation=cv2.INTER_AREA)[..., ::-1]
                rgba = np.dstack([rgb, a])
            proc.stdin.write(np.ascontiguousarray(rgba).tobytes())
            n += 1
            if progress and n % 5 == 0:
                progress(int(100 * n / max(1, total)))
    except BaseException:
        try:
            tmp_p.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    finally:
        cap.release()
        try:
            proc.stdin.close()
        except Exception:
            pass
        try:
            err_f.close()
        except Exception:
            pass
        err = b""
        try:
            err = err_p.read_bytes() if err_p.exists() else b""
        except Exception:
            pass
        rc = proc.wait()
        try:
            err_p.unlink(missing_ok=True)
        except OSError:
            pass
    if stopped:
        try:
            tmp_p.unlink(missing_ok=True)
        except OSError:
            pass
        raise RuntimeError("已取消")
    if rc != 0:
        try:
            tmp_p.unlink(missing_ok=True)
        except OSError:
            pass
        raise RuntimeError("alpha 编码失败：" + err.decode("utf-8", "replace")[-400:])
    if n == 0 or not tmp_p.exists() or tmp_p.stat().st_size <= 0:
        try:
            tmp_p.unlink(missing_ok=True)
        except OSError:
            pass
        raise RuntimeError("没有生成有效抠像缓存")
    tmp_p.replace(out_p)
    return {"mode": "u2net" if infer is not None else "grabcut",
            "cache": str(out_p), "key": key, "roi": list(roi),
            "frames": n, "src": str(src), "w": out_w, "h": out_h,
            "rot": int(rot), "version": MATTE_VERSION}


class MatteWorker(QThread):
    done = Signal(object)
    fail = Signal(str)
    progress = Signal(int)

    def __init__(self, src: str, out: str | None = None, roi=DEFAULT_ROI, parent=None):
        super().__init__(parent)
        self.src, self.out, self.roi = str(src), out, tuple(roi)
        self._stop = False

    def cancel(self):
        """请求在下一帧边界停止；关窗时先调它再 wait。"""
        self._stop = True

    def run(self):
        try:
            meta = render_matte(self.src, self.out, self.roi, self.progress.emit,
                                lambda: self._stop)
            self.done.emit(meta)
        except Exception as e:                       # noqa: BLE001
            if not self._stop:
                self.fail.emit(f"{type(e).__name__}: {e}")
