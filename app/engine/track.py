"""P2 #26 点跟踪：OpenCV 模板匹配，把目标在画面里的位移转成 x/y 关键帧。

只做「点跟一块纹理」的正向跟踪，跟丢就保持上一点，不硬猜；输出单位是
1920×1080 画布像素，直接喂给 Clip.kf 的 x / y。
"""
from __future__ import annotations

from PySide6.QtCore import QThread, Signal

from ..io.probe import display_rotation

CANVAS_W, CANVAS_H = 1920, 1080


def _rotate_frame(frame, deg: int):
    import cv2
    if deg == 90:
        return cv2.rotate(frame, cv2.ROTATE_90_CLOCKWISE)
    if deg == 180:
        return cv2.rotate(frame, cv2.ROTATE_180)
    if deg == 270:
        return cv2.rotate(frame, cv2.ROTATE_90_COUNTERCLOCKWISE)
    return frame


def track_patch(src: str, point_norm, start_sec: float, speed: float, samples: int,
                timeline_fps: int = 25, progress=None, stop=None) -> dict:
    import cv2

    cap = cv2.VideoCapture(src)
    if not cap.isOpened():
        raise RuntimeError(f"打不开素材：{src}")
    # 关掉 OpenCV 的自动显示旋转，避免与 _rotate_frame 重复转两次
    try:
        cap.set(cv2.CAP_PROP_ORIENTATION_AUTO, 0)
    except Exception:                                      # noqa: BLE001
        pass
    rot = display_rotation(src)
    src_fps = cap.get(cv2.CAP_PROP_FPS) or 25
    w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
    h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    if rot in (90, 270):
        w, h = h, w              # 显示宽高；下面每帧同样要 rotate
    if w <= 0 or h <= 0:
        raise RuntimeError("素材尺寸无效")
    start_frame = max(0, int(round(float(start_sec) * src_fps)))
    # 时间轴一帧对应源帧数：原速 1×25fps 时 1，2×60fps 源时 4.8
    step = max(0.05, float(speed) * src_fps / max(1, float(timeline_fps)))
    cap.set(cv2.CAP_PROP_POS_FRAMES, start_frame)
    ok, frame = cap.read()
    if not ok:
        raise RuntimeError("起点帧读取失败")
    frame = _rotate_frame(frame, rot)
    x0 = int(max(0, min(1, point_norm[0])) * w)
    y0 = int(max(0, min(1, point_norm[1])) * h)
    half = max(10, int(min(w, h) * 0.055))
    x0 = min(max(half + 1, x0), w - half - 2)
    y0 = min(max(half + 1, y0), h - half - 2)
    gray0 = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    tpl = gray0[y0 - half:y0 + half, x0 - half:x0 + half]
    search = max(24, int(min(w, h) * 0.16))
    pts = []
    px, py = x0, y0
    lost = 0
    for i in range(max(1, samples)):
        if stop and stop():
            break
        idx = int(round(start_frame + i * max(0.05, step)))
        cap.set(cv2.CAP_PROP_POS_FRAMES, idx)
        ok, frame = cap.read()
        if not ok:
            break
        frame = _rotate_frame(frame, rot)
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        sx0 = max(0, px - search)
        sy0 = max(0, py - search)
        sx1 = min(w, px + search + 1)
        sy1 = min(h, py + search + 1)
        roi = gray[sy0:sy1, sx0:sx1]
        score = 0.0
        if roi.shape[0] >= tpl.shape[0] and roi.shape[1] >= tpl.shape[1]:
            res = cv2.matchTemplate(roi, tpl, cv2.TM_CCOEFF_NORMED)
            _mn, mx, _ml, ml = cv2.minMaxLoc(res)
            score = float(mx)
            nx = sx0 + int(ml[0]) + half
            ny = sy0 + int(ml[1]) + half
            if score >= 0.45:
                px, py = nx, ny
                lost = 0
                # 纹理最近变化明显时，低频重取模板，避免整段跟成背景；
                # 目标贴边时新模板会越界，跳过这次刷新
                if i % 12 == 0 and score > 0.7:
                    tx0, ty0 = px - half, py - half
                    tx1, ty1 = px + half, py + half
                    if tx0 >= 0 and ty0 >= 0 and tx1 <= w and ty1 <= h:
                        tpl = gray[ty0:ty1, tx0:tx1]
            else:
                lost += 1
        dx = (px - x0) / w * CANVAS_W
        dy = (py - y0) / h * CANVAS_H
        pts.append((i, round(dx, 2), round(dy, 2), round(score, 3)))
        if progress and i % 8 == 0:
            progress(int(100 * i / max(1, samples)))
    cap.release()
    return {"points": pts, "src_fps": src_fps, "lost": lost,
            "size": [w, h], "start": int(start_frame), "rot": int(rot)}


class TrackWorker(QThread):
    done = Signal(object)
    fail = Signal(str)
    progress = Signal(int)

    def __init__(self, src: str, point_norm, start_sec: float, speed: float,
                 samples: int, timeline_fps: int = 25, parent=None):
        super().__init__(parent)
        self.src = str(src)
        self.point_norm = (float(point_norm[0]), float(point_norm[1]))
        self.start_sec = float(start_sec)
        self.speed = float(speed)
        self.samples = int(samples)
        self.timeline_fps = int(timeline_fps or 25)
        self._stop = False

    def cancel(self):
        self._stop = True

    def run(self):
        try:
            self.done.emit(track_patch(self.src, self.point_norm, self.start_sec,
                                       self.speed, self.samples, self.timeline_fps, self.progress.emit,
                                       lambda: self._stop))
        except Exception as e:                       # noqa: BLE001
            if not self._stop:
                self.fail.emit(f"{type(e).__name__}: {e}")
