"""v0.7.68 智能构图（一键竖屏重构）：跟踪主体 → 直接给 scale + x / y 关键帧。

坐标口径（和 compositor 完全对齐）：
- 输入 `anchor` 是**源画面归一化坐标**（0–1，按显示方向，和跟踪取点一致）。
- 输出 `x` / `y` 是**画布像素偏移**，喂给 `Clip.kf` 的 x / y；合成时叠加位置是
  `cx + x`（cx 是 fit 之后的居中位置）。
- 输出 `scale` 是**相对 fit 的倍数**，合成时 `sw = full_w * scale`。

算法：
1. `track_patch` 拿每 stride 帧主体在源画面里的位移（像素，1920×1080 口径）。
2. 绝对位置 p(t) = anchor + d / 口径尺寸。
3. 覆盖缩放 cover = max(CW / full_w, CH / full_h)，full = 源尺寸 × fit。
4. 要让主体落在画布中心：x = sw2 × (0.5 − px)，y = sh2 × (0.5 − py)。
5. 平滑（EMA）+ 限速（每个采样点最多走 canvas 的 2%），再钳到不露黑边。
6. 每 stride 帧落一个关键帧，导出后等于一条平滑的推轨。

主体自动检测只用本地像素（YCbCr 肤色 + 前后帧差分），不联网、不建模型；
打不准时用户可以在预览里 Ctrl+单击改点，效果等同。
"""
from __future__ import annotations

from PySide6.QtCore import QThread, Signal

from ..io.probe import display_rotation
from .track import track_patch

TRACK_W, TRACK_H = 1920, 1080     # track_patch 位移口径（不要改）
DEFAULT_STRIDE = 6                # 每 6 个时间轴帧取一个采样点
EMA_ALPHA = 0.35
MAX_STEP_RATIO = 0.02             # 每个采样点最多横移画布宽度的 2%


def _rotate(frame, deg: int):
    import cv2
    if deg == 90:
        return cv2.rotate(frame, cv2.ROTATE_90_CLOCKWISE)
    if deg == 180:
        return cv2.rotate(frame, cv2.ROTATE_180)
    if deg == 270:
        return cv2.rotate(frame, cv2.ROTATE_90_COUNTERCLOCKWISE)
    return frame


def _grab(src: str, at_sec: float):
    """读一帧（按显示方向转正），返回 (frame, w, h)；失败返回 (None, 0, 0)。"""
    import cv2
    cap = cv2.VideoCapture(src)
    if not cap.isOpened():
        return None, 0, 0
    try:
        cap.set(cv2.CAP_PROP_ORIENTATION_AUTO, 0)
    except Exception:                                      # noqa: BLE001
        pass
    fps = cap.get(cv2.CAP_PROP_FPS) or 25
    cap.set(cv2.CAP_PROP_POS_FRAMES, max(0, int(round(at_sec * fps))))
    ok, frame = cap.read()
    if not ok:
        ok, frame = cap.read()
    cap.release()
    if not ok or frame is None:
        return None, 0, 0
    frame = _rotate(frame, display_rotation(src))
    return frame, int(frame.shape[1]), int(frame.shape[0])


def detect_subject(src: str, at_sec: float = 0.0) -> dict:
    """猜主体位置（源画面归一化）。

    先试肤色连通域（人像画面最稳），没有明显肤色再试前后帧差分（动的东西），
    都失败就退回画面中心并标记 conf=0。返回值里的 how 只是给人看的。
    """
    frame, w, h = _grab(src, at_sec)
    if w <= 0:
        return {"x": 0.5, "y": 0.5, "conf": 0.0, "how": "中心", "size": [0, 0]}
    try:
        import cv2
        import numpy as np
    except Exception:                                      # noqa: BLE001
        return {"x": 0.5, "y": 0.5, "conf": 0.0, "how": "中心", "size": [w, h]}

    k = 320.0 / max(1, w)
    small = cv2.resize(frame, (320, max(2, int(h * k))), interpolation=cv2.INTER_AREA)
    sw, sh = small.shape[1], small.shape[0]
    area = float(sw * sh)

    ycc = cv2.cvtColor(small, cv2.COLOR_BGR2YCrCb)
    skin = cv2.inRange(ycc, (0, 135, 80), (255, 175, 130))
    skin = cv2.morphologyEx(skin, cv2.MORPH_OPEN,
                            np.ones((5, 5), np.uint8))
    n, _lab, stats, cents = cv2.connectedComponentsWithStats(skin, 8)
    best = -1
    best_a = 0
    for i in range(1, n):
        a = int(stats[i, cv2.CC_STAT_AREA])
        if a > best_a:
            best, best_a = i, a
    if best > 0 and best_a >= area * 0.004:
        cx, cy = float(cents[best][0]), float(cents[best][1])
        return {"x": round(cx / sw, 4), "y": round(cy / sh, 4),
                "conf": round(min(1.0, best_a / (area * 0.05)), 3),
                "how": "肤色", "size": [w, h]}

    # 差分兜底：0.25 秒后的那一帧，把"动的地方"当主体
    frame2, w2, h2 = _grab(src, at_sec + 0.25)
    if w2 > 0 and w2 == w:
        b = cv2.resize(frame2, (sw, sh), interpolation=cv2.INTER_AREA)
        d = cv2.absdiff(cv2.cvtColor(small, cv2.COLOR_BGR2GRAY),
                        cv2.cvtColor(b, cv2.COLOR_BGR2GRAY))
        _t, diff = cv2.threshold(d, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
        diff = cv2.morphologyEx(diff, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
        n2, _l2, s2, c2 = cv2.connectedComponentsWithStats(diff, 8)
        b2, a2 = -1, 0
        for i in range(1, n2):
            a = int(s2[i, cv2.CC_STAT_AREA])
            if a > a2:
                b2, a2 = i, a
        if b2 > 0 and a2 >= area * 0.004:
            return {"x": round(float(c2[b2][0]) / sw, 4),
                    "y": round(float(c2[b2][1]) / sh, 4),
                    "conf": round(min(1.0, a2 / (area * 0.05)), 3),
                    "how": "运动", "size": [w, h]}

    return {"x": 0.5, "y": 0.5, "conf": 0.0, "how": "中心", "size": [w, h]}


def build_plan(points, anchor, src_size, canvas, stride: int = DEFAULT_STRIDE,
               fps: int = 25, follow_y: bool = False) -> dict:
    """把跟踪点折算成 scale + x / y 关键帧。

    points 里每项是 (采样序号 i, dx, dy)；时间轴帧 = i * stride。
    """
    sw, sh = float(src_size[0]), float(src_size[1])
    cw, ch = float(canvas[0]), float(canvas[1])
    if sw <= 0 or sh <= 0 or cw <= 0 or ch <= 0:
        raise ValueError("尺寸无效")
    fit = min(cw / sw, ch / sh)
    full_w, full_h = sw * fit, sh * fit
    cover = max(cw / full_w, ch / full_h)
    sw2, sh2 = full_w * cover, full_h * cover
    ax = float(anchor[0])
    ay = float(anchor[1])

    raw = []
    for i, dx, dy in points:
        px = min(1.0, max(0.0, ax + float(dx) / TRACK_W))
        py = min(1.0, max(0.0, ay + float(dy) / TRACK_H))
        raw.append((int(i), px, py))
    if not raw:
        raise ValueError("没有跟踪点")

    # x / y 是相对「居中位置」的偏移：放大后左右各能挪 (sw2 - cw) / 2，超出就露黑边
    half_x = (sw2 - cw) / 2.0
    half_y = (sh2 - ch) / 2.0
    x_lo, x_hi = (-half_x, half_x) if half_x > 0 else (0.0, 0.0)
    y_lo, y_hi = (-half_y, half_y) if half_y > 0 else (0.0, 0.0)
    step_cap = max(1.0, cw * MAX_STEP_RATIO)

    def _smooth(vals):
        out = []
        prev = None
        for v in vals:
            if prev is None:
                cur = v
            else:
                cur = prev + (v - prev) * EMA_ALPHA
                lim = step_cap
                if cur - prev > lim:
                    cur = prev + lim
                elif prev - cur > lim:
                    cur = prev - lim
            out.append(cur)
            prev = cur
        return out

    xs = _smooth([sw2 * (0.5 - px) for _i, px, _py in raw])
    ys = _smooth([sh2 * (0.5 - py) for _i, _px, py in raw])
    kx, ky = [], []
    for (i, _px, _py), xv, yv in zip(raw, xs, ys):
        f = i * stride
        kx.append((int(f), round(min(x_hi, max(x_lo, xv)), 2)))
        if follow_y:
            ky.append((int(f), round(min(y_hi, max(y_lo, yv)), 2)))
    return {
        "scale": round(cover, 4),
        "x": kx,
        "y": ky,
        "limit": [round(x_lo, 2), round(x_hi, 2), round(y_lo, 2), round(y_hi, 2)],
        "canvas": [int(cw), int(ch)],
        "src": [int(sw), int(sh)],
        "stride": int(stride),
    }


class ReframeWorker(QThread):
    """后台：先跟踪，再折算关键帧。UI 只拿 plan / 失败原因。"""

    done = Signal(object)
    fail = Signal(str)
    progress = Signal(int)

    def __init__(self, src: str, anchor, start_sec: float, dur_frames: int,
                 speed: float, canvas, stride: int = DEFAULT_STRIDE,
                 fps: int = 25, follow_y: bool = False, src_size=None, parent=None):
        super().__init__(parent)
        self.src = str(src)
        self.anchor = (float(anchor[0]), float(anchor[1]))
        self.start_sec = float(start_sec)
        self.dur_frames = max(1, int(dur_frames))
        self.speed = max(0.01, float(speed or 1.0))
        self.canvas = (int(canvas[0]), int(canvas[1]))
        self.stride = max(1, int(stride))
        self.fps = max(1, int(fps or 25))
        self.follow_y = bool(follow_y)
        self.src_size = list(src_size or [])
        self._stop = False

    def cancel(self):
        self._stop = True

    def run(self):
        try:
            n = max(1, (self.dur_frames + self.stride - 1) // self.stride)
            # timeline_fps 乘 stride = 每次跳过 stride 个时间轴帧，采样点号仍从 0 连续
            res = track_patch(self.src, self.anchor, self.start_sec, self.speed, n,
                              self.fps * self.stride, self.progress.emit,
                              lambda: self._stop)
            if self._stop:
                return
            size = self.src_size or res.get("size") or [0, 0]
            pts = [(int(p[0]), float(p[1]), float(p[2])) for p in res.get("points") or []]
            plan = build_plan(pts, self.anchor, size, self.canvas, self.stride,
                              self.fps, self.follow_y)
            plan["lost"] = int(res.get("lost", 0))
            plan["samples"] = len(pts)
            plan["anchor"] = {"x": self.anchor[0], "y": self.anchor[1]}
            self.done.emit(plan)
        except Exception as e:                             # noqa: BLE001
            if not self._stop:
                self.fail.emit(f"{type(e).__name__}: {e}")
