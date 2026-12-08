"""v0.7.95 区域防抖「吸到主体」：自动给一个主体框，省掉手动拉。

分层策略（全部本地像素，不联网、不建模型）：
1. **YuNet 人脸**（`runtime/models/face/face_detection_yunet_2023mar.onnx`，v0.7.89 已在用）
   → 以脸为锚按人体比例外扩成半身 / 全身框（短剧人像最稳）。
2. 没脸 → **YCbCr 肤色连通域**的最大外接框（和 `reframe.detect_subject` 同一套阈值）。
3. 没肤色 → **前后帧差分**（动的东西）的最大外接框。
4. 都失败 → 画面中心 60%×70%，`conf=0`，`how="中心默认"`（等于上一版的默认框）。

坐标口径：一律返回**源画面归一化、按显示方向**（0–1），和 `Clip.stab_region` /
`stab.region_px`（`probe_size` + `display_rotation` 交换宽高）完全一致 ——
所以取帧后必须先按 `display_rotation` 转正，再检测，不能再让下游猜方向。
"""
from __future__ import annotations

from pathlib import Path

FACE_MODEL = "face_detection_yunet_2023mar.onnx"
BOX_MAX = 960           # 送检长边上限（4K 也够，检测快）
SAMPLES = 3             # 沿片段取几帧投票
DEFAULT_BOX = {"x": 0.20, "y": 0.15, "w": 0.60, "h": 0.70}

# 脸 → 人体框的比例（脸宽 8% 的画面 → 主体框 32% 宽 / 55% 高）
BODY_W = 4.0            # 框宽 = 脸宽 × 4.0
BODY_H = 5.5            # 框高 = 脸高 × 5.5
HEAD_ABOVE = 0.55       # 框顶在脸顶上方 0.55 个脸高的位置（留额头 / 头发）
SIDE_PAD = 0.12         # 肤色 / 运动框外扩 12%


def model_path(root) -> Path | None:
    p = Path(root) / "runtime" / "models" / "face" / FACE_MODEL
    return p if p.exists() else None


def face_to_body(face: dict) -> dict:
    """单张人脸框（归一化）→ 半身主体框（归一化，**未夹紧**）。

    没脸框返回 None。宽高按 BODY_W / BODY_H 外扩，水平以脸中心为轴，
    竖直上沿从脸顶再往上挪 HEAD_ABOVE 个脸高（头顶留空间）。
    """
    if not face:
        return None
    fw = float(face.get("fw") or 0.0)
    fh = float(face.get("fh") or 0.0)
    if fw <= 0 or fh <= 0:
        return None
    cx = float(face.get("cx") or 0.5)
    cy = float(face.get("cy") or 0.5)
    bw = fw * BODY_W
    bh = fh * BODY_H
    return _fbox(cx - bw / 2.0, (cy - fh / 2.0) - fh * HEAD_ABOVE, bw, bh)


def _fbox(x, y, w, h) -> dict:
    """四项一律转 float —— cv2 / numpy 会给 np.float64，直接塞进 clip 会被
    `otio` 的 json.dumps 拒掉（TypeError: Object of type float64 is not JSON serializable）。"""
    return {"x": float(x), "y": float(y), "w": float(w), "h": float(h)}


def _clip_box(x: float, y: float, w: float, h: float) -> dict:
    """夹到 0..1（不压缩：超出就收边，交给 clean_region 再判最小面积）"""
    x0 = max(0.0, float(x))
    y0 = max(0.0, float(y))
    x1 = min(1.0, float(x) + float(w))
    y1 = min(1.0, float(y) + float(h))
    return _fbox(x0, y0, max(0.0, x1 - x0), max(0.0, y1 - y0))


def _grab_rot(src: str, at_sec: float):
    """读一帧并按显示方向转正（复用 reframe 的实现，口径一致）"""
    from .reframe import _grab
    return _grab(src, at_sec)


def _yunet(frame, mp: Path) -> list[dict]:
    """单帧 YuNet → 归一化人脸框列表（按面积降序）"""
    import cv2
    hh, ww = frame.shape[:2]
    mx = max(hh, ww)
    scale = 1.0
    if mx > BOX_MAX:
        scale = BOX_MAX / float(mx)
        frame = cv2.resize(frame, (max(2, int(ww * scale)), max(2, int(hh * scale))),
                           interpolation=cv2.INTER_AREA)
    fh_, fw_ = frame.shape[:2]
    try:
        det = cv2.FaceDetectorYN.create(str(mp), "", (fw_, fh_), 0.6, 0.3, 5000)
    except cv2.error:
        return []
    det.setInputSize((fw_, fh_))
    try:
        _cnt, faces = det.detect(frame)
    except cv2.error:
        return []
    out = []
    if faces is None:
        return out
    for f in faces:
        x, y, bw, bh = float(f[0]), float(f[1]), float(f[2]), float(f[3])
        conf = float(f[14]) if len(f) > 14 else 0.0
        if bw < 8 or bh < 8:
            continue
        out.append({"cx": (x + bw / 2.0) / fw_, "cy": (y + bh / 2.0) / fh_,
                    "fw": bw / fw_, "fh": bh / fh_, "conf": conf})
    out.sort(key=lambda d: d["fw"] * d["fh"], reverse=True)
    return out


def _blob_box(frame) -> dict | None:
    """肤色 / 运动兜底：最大连通域的外接框（源归一化，已外扩）"""
    import cv2
    import numpy as np
    hh, ww = frame.shape[:2]
    k = 320.0 / max(1, ww)
    small = cv2.resize(frame, (320, max(2, int(hh * k))), interpolation=cv2.INTER_AREA)
    sw, sh = small.shape[1], small.shape[0]
    area = float(sw * sh)

    ycc = cv2.cvtColor(small, cv2.COLOR_BGR2YCrCb)
    skin = cv2.inRange(ycc, (0, 135, 80), (255, 175, 130))
    skin = cv2.morphologyEx(skin, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
    n, _lab, stats, _c = cv2.connectedComponentsWithStats(skin, 8)
    best, best_a = -1, 0
    for i in range(1, n):
        a = int(stats[i, cv2.CC_STAT_AREA])
        if a > best_a:
            best, best_a = i, a
    if best > 0 and best_a >= area * 0.004:
        x = stats[best, cv2.CC_STAT_LEFT]
        y = stats[best, cv2.CC_STAT_TOP]
        w = stats[best, cv2.CC_STAT_WIDTH]
        h = stats[best, cv2.CC_STAT_HEIGHT]
        return _pad(x / sw, y / sh, w / sw, h / sh, SIDE_PAD)
    return None


def _pad(x: float, y: float, w: float, h: float, p: float) -> dict:
    return _clip_box(x - w * p / 2.0, y - h * p / 2.0,
                     w * (1.0 + p), h * (1.0 + p))


def detect_subject_box(src, at_sec: float = 0.0, root=None,
                       samples: int = SAMPLES) -> dict:
    """猜主体框（源归一化、按显示方向）。返回 {x,y,w,h,conf,how,faces}。

    `faces` 是投到最大那张脸的次数（0 = 没检出脸），方便界面提示。
    """
    p = Path(src) if src else None
    if p is None or not p.exists():
        return dict(DEFAULT_BOX, conf=0.0, how="无源文件", faces=0)

    mp = model_path(root) if root is not None else None
    frames = []
    try:
        # 沿片段取 samples 帧（相隔 1 秒），第一帧就是播放头位置
        for i in range(max(1, samples)):
            f, w, h = _grab_rot(str(p), max(0.0, at_sec + i * 1.0))
            if w > 0:
                frames.append(f)
    except Exception:                                       # noqa: BLE001
        frames = []

    # 1 人脸 —— **以播放头这一帧为准**：第 1 帧检出就用它，后面几帧只做兜底。
    # 不能拿全部帧里"面积最大的脸"投票：短片里常有特写帧，会把框一路撑到铺满，
    # 用户在 20s 点一下却得到 21s 那张大特写的框，位置全错。
    if mp is not None and frames:
        for f in frames:
            faces = _yunet(f, mp)
            if not faces:
                continue
            best_face = faces[0]
            body = face_to_body(best_face)
            box = _clip_box(body["x"], body["y"], body["w"], body["h"])
            return dict(box, conf=round(float(best_face.get("conf") or 0.0), 3),
                        how="人脸", faces=len(faces))

    # 2 肤色
    for f in frames:
        box = _blob_box(f)
        if box:
            return dict(box, conf=0.6, how="肤色", faces=0)

    # 3 运动差分
    if len(frames) >= 1:
        try:
            import cv2
            import numpy as np
            hh, ww = frames[0].shape[:2]
            k = 320.0 / max(1, ww)
            a = cv2.resize(frames[0], (320, max(2, int(hh * k))),
                           interpolation=cv2.INTER_AREA)
            src2 = frames[1] if len(frames) > 1 else _grab_rot(str(p), at_sec + 0.25)[0]
            if src2 is not None:
                b = cv2.resize(src2, (a.shape[1], a.shape[0]),
                               interpolation=cv2.INTER_AREA)
                d = cv2.absdiff(cv2.cvtColor(a, cv2.COLOR_BGR2GRAY),
                                cv2.cvtColor(b, cv2.COLOR_BGR2GRAY))
                _t, diff = cv2.threshold(d, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
                diff = cv2.morphologyEx(diff, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
                n2, _l2, s2, _c2 = cv2.connectedComponentsWithStats(diff, 8)
                bb, aa = -1, 0
                for i in range(1, n2):
                    aa2 = int(s2[i, cv2.CC_STAT_AREA])
                    if aa2 > aa:
                        bb, aa = i, aa2
                if bb > 0 and aa >= a.shape[0] * a.shape[1] * 0.004:
                    return dict(_pad(s2[bb, cv2.CC_STAT_LEFT] / a.shape[1],
                                     s2[bb, cv2.CC_STAT_TOP] / a.shape[0],
                                     s2[bb, cv2.CC_STAT_WIDTH] / a.shape[1],
                                     s2[bb, cv2.CC_STAT_HEIGHT] / a.shape[0],
                                     SIDE_PAD),
                                conf=0.4, how="运动", faces=0)
        except Exception:                                   # noqa: BLE001
            pass

    return dict(DEFAULT_BOX, conf=0.0, how="中心默认", faces=0)


def describe(box: dict, how=None, conf=None) -> str:
    """状态栏 / 检查器提示用的一行摘要。

    `box` 只要带 x/y/w/h 就够（`clean_region` 夹过的那种也吃）；
    how / conf 单独传，因为夹紧后它们不在字典里了。
    """
    if not box:
        return "未识别"
    h = how if how is not None else (box.get("how") or "")
    c = conf if conf is not None else float(box.get("conf") or 0.0)
    head = f"{h} · " if h else ""
    tail = f" · 置信 {c:.2f}" if c > 0 else ""
    return (f"{head}框 {box['w'] * 100:.0f}%×{box['h'] * 100:.0f}%"
            f"（左 {box['x'] * 100:.0f}% / 上 {box['y'] * 100:.0f}%）{tail}")
