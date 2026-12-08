"""美体（形变）—— 瘦脸 / 大眼 / 长腿。

为什么走「映射图 + ffmpeg remap」而不是逐帧 OpenCV 重渲染：

* 逐帧渲染要新起一个 worker 把整段重编码成中间片，废时间也废盘，还要处理
  变速 / 裁剪 / 成片帧率这些已有的时间轴语义；
* `remap` 滤镜（ffmpeg 5+ 自带，本机 9.0.2 实测可用）用两张 16bit 灰度图
  描述「输出像素 (x, y) 去源图哪里取色」，形变完全在解码线程里完成，
  与其它滤镜串在一条链上，时间轴、变速、转场、调色全都照旧；
* 映射图只跟「参数 + 源尺寸」有关，与时间无关 —— 一个工程里同一组参数
  只算一次，落盘到 runtime\\cache\\warp\\ 复用。

坐标约定（重要，实测确认）：xmap/ymap 里存的是**源坐标**。
把画面内容往右推 30px，要写 `sx = x - 30`（映射量与视觉位移反号）。

参数全部是 0~100 的连续强度，与剪映「美体」页一致；腿线 leg_y 是腰线在画面
里的相对高度（0.30~0.90，默认 0.55）。
"""
from __future__ import annotations

import hashlib
import math
from pathlib import Path

import numpy as np

# 人脸检测（YuNet，OpenCV DNN）。约 227 KB，随工程走，不联网。
FACE_MODEL = "face_detection_yunet_2023mar.onnx"
# 没有脸框时的兜底几何：画面中上部、占宽 20% 的一个方框
DEFAULT_FACE = (0.50, 0.42, 0.20, 0.26)
# 各档最大形变率（100 强度时）
SLIM_MAX = 0.08          # 脸颊最多内收 8% 脸宽（再大低清素材会拉丝）
EYE_MAX = 0.75           # 眼中心最多放大 1.75 倍（剪映「大眼」拉满约 1.5~1.8 倍）
LEG_MAX = 0.30           # 腿最多拉长 30%


def _smoothstep(t: np.ndarray) -> np.ndarray:
    return t * t * (3.0 - 2.0 * t)


def _float(v, lo, hi, dflt=0.0) -> float:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return dflt
    if not math.isfinite(f):
        return dflt
    return max(lo, min(hi, f))


def enabled(clip) -> bool:
    """这个片段要不要走形变（三项都关就不用，省一路 remap）。"""
    return any(_float(getattr(clip, k, 0.0), 0.0, 100.0) > 0.5
               for k in ("body_slim", "body_eye", "body_leg"))


def parse_face(spec) -> tuple[float, ...] | None:
    """把 clip.body_face（'cx,cy,fw,fh[,e1x,e1y,e2x,e2y]'，归一化）解成元组。

    兼容 list / tuple（老工程或手动构造）；不合法返回 None。
    """
    if not spec:
        return None
    if isinstance(spec, (list, tuple)):
        parts = list(spec)
    else:
        parts = str(spec).replace(";", ",").split(",")
    try:
        vals = [float(x) for x in parts if str(x).strip() != ""]
    except (TypeError, ValueError):
        return None
    if len(vals) < 4:
        return None
    for v in vals[:4]:
        if not math.isfinite(v):
            return None
    if vals[2] <= 0.005 or vals[3] <= 0.005:
        return None
    return tuple(vals)


def face_with_eyes(face) -> tuple[float, float, float, float, tuple[float, float], tuple[float, float]]:
    """补齐两只眼睛的中心；没有关键点时按脸框几何估（左右各偏 0.20fw、上偏 0.10fh）。"""
    cx, cy, fw, fh = (face or DEFAULT_FACE)[:4]
    if face and len(face) >= 8:
        lx, ly, rx, ry = face[4:8]
        # 关键点顺序：右眼、左眼（图像坐标下先小后大，取中点更稳）
        ex1, ey1 = (lx, ly)
        ex2, ey2 = (rx, ry)
        if abs(ex1 - ex2) < 1e-4 and abs(ey1 - ey2) < 1e-4:
            ex1, ey1 = cx - 0.20 * fw, cy - 0.10 * fh
            ex2, ey2 = cx + 0.20 * fw, cy - 0.10 * fh
    else:
        ex1, ey1 = cx - 0.20 * fw, cy - 0.10 * fh
        ex2, ey2 = cx + 0.20 * fw, cy - 0.10 * fh
    return cx, cy, fw, fh, (ex1, ey1), (ex2, ey2)


def build_maps(w: int, h: int, slim: float = 0.0, eye: float = 0.0,
               leg: float = 0.0, leg_y: float = 0.55,
               face=None) -> tuple[np.ndarray, np.ndarray]:
    """算一对 uint16 映射图（尺寸 = 源帧 w×h），返回 (xmap, ymap)。"""
    w, h = int(max(2, w)), int(max(2, h))
    xs, ys = np.meshgrid(np.arange(w, dtype=np.float32),
                         np.arange(h, dtype=np.float32))
    sx = xs.copy()
    sy = ys.copy()
    slim = _float(slim, 0.0, 100.0) / 100.0
    eye = _float(eye, 0.0, 100.0) / 100.0
    leg = _float(leg, 0.0, 100.0) / 100.0
    leg_y = _float(leg_y, 0.30, 0.90, 0.55)

    # ---- 1) 长腿：脚底固定，腰线整体上移到 y1，上身按比例缩小、腿拉长 ----
    # 分界点在上移后的腰线 y1（输出空间）：
    #   输出 [0, y1]  ← 源 [0, y0]   sy = y * y0 / y1   （斜率 >1，上身缩小）
    #   输出 [y1, h]  ← 源 [y0, h]   sy = y0 + (y-y1)*(h-y0)/(h-y1)  （腿拉长 1.3×）
    # 两段在 y1 处取值都是 y0，天然连续；交界 ±band 用 smoothstep 混，防折痕。
    if leg > 0.005:
        k = 1.0 + LEG_MAX * leg
        y0 = leg_y * h
        y1 = max(1.0, y0 - (h - y0) * (k - 1.0))
        up = ys * (y0 / y1)
        low = y0 + (ys - y1) * (h - y0) / max(1.0, (h - y1))
        band = max(3.0, 0.035 * h)
        t = np.clip((ys - (y1 - band)) / (2.0 * band), 0.0, 1.0)
        tw = _smoothstep(t)
        sy = up * (1.0 - tw) + low * tw

    # ---- 2) 瘦脸：脸中心左右两侧各把「脸颊内容」往中心推 ----
    # 位移窗 win = u(1-u²)：中心 u=0 与椭圆边缘 u=±1 都不动，u≈0.58 处最大，
    # 保证形变场处处连续（不能整块等比收缩，那样脸会"缩水"且边缘出现折痕）。
    # 椭圆外再乘一圈 mask 平滑淡出，边界不会跳变。
    if slim > 0.005:
        cx, cy, fw, fh = (face or DEFAULT_FACE)[:4]
        cxp, cyp = cx * w, cy * h
        rx = max(6.0, 0.52 * fw * w)
        ry = max(6.0, 0.80 * fh * h)
        u = (xs - cxp) / rx
        v = (ys - cyp) / ry
        d2 = u * u + v * v
        win = u * (1.0 - np.clip(u * u, 0.0, 1.0)) * np.clip(1.0 - v * v, 0.0, 1.0)
        mask = _smoothstep(np.clip((1.0 - d2) / 0.18, 0.0, 1.0))
        amp = SLIM_MAX * slim * fw * w            # 峰值位移按脸宽取比例
        sx = sx + amp * win / 0.385 * mask        # 右侧取更外 → 内容向左收

    # ---- 3) 大眼：眼周按 k(t) 局部放大，中心最大、边界回到 1 ----
    # 输出点 x 采样 e + (x-e)/k：k>1 时采样半径变小 = 画面放大。
    # k 从中心的 1+a 平滑降到边界的 1，所以不会在眼白外缘留下断痕。
    if eye > 0.005:
        cx, cy, fw, fh, e1, e2 = face_with_eyes(face)
        r = max(7.0, 0.20 * fw * w)
        a = EYE_MAX * eye
        for (ex, ey) in (e1, e2):
            exp_, eyp = ex * w, ey * h
            d = np.sqrt((sx - exp_) ** 2 + (sy - eyp) ** 2) / r
            # 平台化：半径 55% 以内吃满 a（眼睛本体整块放大），外侧再平滑回落。
            # 只用纯 smoothstep 的话中心位移太小，8~10px 的眼睛拉满也只有 1~2px，看不出来。
            t = np.clip((1.0 - d) / 0.55, 0.0, 1.0)
            k = 1.0 + a * _smoothstep(t)
            sx = exp_ + (sx - exp_) / k
            sy = eyp + (sy - eyp) / k

    np.clip(sx, 0.0, w - 1, out=sx)
    np.clip(sy, 0.0, h - 1, out=sy)
    return (np.round(sx).astype(np.uint16), np.round(sy).astype(np.uint16))


def maps_sig(w: int, h: int, slim: float, eye: float, leg: float,
             leg_y: float, face=None) -> str:
    parts = [f"{int(w)}x{int(h)}", f"s{slim:.2f}", f"e{eye:.2f}",
             f"l{leg:.2f}", f"y{leg_y:.3f}"]
    if face:
        parts.append("f" + ",".join(f"{v:.4f}" for v in face))
    return hashlib.sha1("|".join(parts).encode("utf-8")).hexdigest()[:12]


def maps_for(clip, w: int, h: int, cache_dir: Path) -> tuple[Path, Path] | None:
    """按片段参数取（必要时生成）两张映射图；三项都关返回 None。

    cache_dir 一般是 runtime\\cache\\warp；文件名 = 参数的 sha1 前缀，
    参数一变自然换文件，不会读到旧图。
    """
    if not enabled(clip):
        return None
    slim = _float(getattr(clip, "body_slim", 0.0), 0.0, 100.0)
    eye = _float(getattr(clip, "body_eye", 0.0), 0.0, 100.0)
    leg = _float(getattr(clip, "body_leg", 0.0), 0.0, 100.0)
    leg_y = _float(getattr(clip, "body_leg_y", 0.55), 0.30, 0.90, 0.55)
    face = parse_face(getattr(clip, "body_face", None))
    if (slim > 0.5 or eye > 0.5) and not face:
        face = DEFAULT_FACE
    sig = maps_sig(w, h, slim if slim > 0.5 else 0.0,
                   eye if eye > 0.5 else 0.0,
                   leg if leg > 0.5 else 0.0, leg_y, face)
    d = Path(cache_dir)
    d.mkdir(parents=True, exist_ok=True)
    xp = d / f"warp_{sig}_x.png"
    yp = d / f"warp_{sig}_y.png"
    if xp.exists() and yp.exists() and xp.stat().st_size > 1024 and yp.stat().st_size > 1024:
        return xp, yp
    import cv2                                    # 局部导入，主窗启动不拖慢

    xm, ym = build_maps(w, h, slim, eye, leg, leg_y, face)
    for path, arr in ((xp, xm), (yp, ym)):
        tmp = path.with_suffix(".tmp.png")
        if not cv2.imwrite(str(tmp), arr):
            raise RuntimeError(f"写映射图失败：{tmp}")
        tmp.replace(path)
    return xp, yp


# ---------------------------------------------------------------- 人脸检测

def model_path(root: Path | str) -> Path | None:
    p = Path(root) / "runtime" / "models" / "face" / FACE_MODEL
    return p if p.exists() else None


def detect_faces(path, root: Path | str, samples: int = 5,
                 box_max: int = 960) -> list[dict]:
    """在文件里均匀取 samples 帧跑 YuNet，返回按面积降序的人脸列表。

    每项：{"cx","cy","fw","fh","conf","eyes":[(x,y),(x,y)]}，全部归一化到 0~1。
    box_max 限制送检的短边像素，检测快且对 4K 素材也够用。
    """
    import cv2

    mp = model_path(root)
    if mp is None:
        return []
    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        return []
    try:
        n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        det = None
        found: list[dict] = []
        idxs = [int(n * (i + 1) / (samples + 1)) for i in range(samples)] if n > 0 else [0]
        for idx in idxs:
            cap.set(cv2.CAP_PROP_POS_FRAMES, max(0, idx))
            ok, frame = cap.read()
            if not ok or frame is None:
                continue
            hh, ww = frame.shape[:2]
            scale = 1.0
            mx = max(hh, ww)
            if mx > box_max:
                scale = box_max / float(mx)
                frame = cv2.resize(frame, (max(2, int(ww * scale)), max(2, int(hh * scale))),
                                   interpolation=cv2.INTER_AREA)
            fh_, fw_ = frame.shape[:2]
            if det is None:
                det = cv2.FaceDetectorYN.create(str(mp), "", (fw_, fh_), 0.6, 0.3, 5000)
            det.setInputSize((fw_, fh_))
            try:
                _cnt, faces = det.detect(frame)
            except cv2.error:
                continue
            if faces is None:
                continue
            for f in faces:
                x, y, bw, bh, conf = (float(f[0]), float(f[1]), float(f[2]),
                                      float(f[3]), float(f[14]) if len(f) > 14 else 0.0)
                if bw < 8 or bh < 8:
                    continue
                lm = f[4:14].reshape(5, 2)
                e1 = (float(lm[0][0]) / fw_, float(lm[0][1]) / fh_)
                e2 = (float(lm[1][0]) / fw_, float(lm[1][1]) / fh_)
                found.append({
                    "cx": (x + bw / 2.0) / fw_, "cy": (y + bh / 2.0) / fh_,
                    "fw": bw / fw_, "fh": bh / fh_,
                    "conf": conf, "eyes": [e1, e2],
                })
        found.sort(key=lambda d: d["fw"] * d["fh"], reverse=True)
        return found
    finally:
        cap.release()


def face_string(item: dict) -> str:
    """detect_faces 的一项 → clip.body_face 的字符串形式。"""
    e1, e2 = item.get("eyes") or ((0.0, 0.0), (0.0, 0.0))
    vals = [item["cx"], item["cy"], item["fw"], item["fh"],
            e1[0], e1[1], e2[0], e2[1]]
    return ",".join(f"{float(v):.4f}" for v in vals)


def describe(clip) -> str:
    """检查器里的一行摘要（给「自动识别人脸」按钮后面显示状态用）。"""
    face = parse_face(getattr(clip, "body_face", None))
    if not face:
        return "未识别人脸（按画面中部估算）"
    cx, cy, fw, fh, e1, e2 = face_with_eyes(face)
    return f"脸框 {fw * 100:.0f}% 宽 · 中心 {cx * 100:.0f}% , {cy * 100:.0f}%"
