"""人脸限定美颜（v0.7.99 · v0.7.104 扩到变速 / 裁剪 / 翻转）

v0.7.81 的美颜是三条**全帧**滤镜（smartblur / eq / colorbalance），整幅画面一起磨皮、
一起提亮上红，背景、衣服、字幕底全跟着变 —— 和剪映「美颜只作用在人脸上」不是一回事。

这里补上跟脸：

1. `track()` / `track_at()`：跑 YuNet 抽脸框轨迹（归一化 cx/cy/fw/fh），结果落
   `runtime/cache/face/*.json`，源没动就只读一次。`track_at()` 收调用方给的
   「输出帧 → 源帧」采样点，用来处理变速（源时间与片段时间不再等比）。
2. `plan()`：把轨迹换成一条「裁脸框 → 只糊这一块 → 羽化椭圆 alpha → 叠回原位」的
   局部链。位置的 x/y 是**逐帧表达式**（crop 与 overlay 用同一个串），所以人在画面里
   走动时美颜跟着走。

v0.7.104 之前只要片段带变速 / 画面裁剪 / 翻转就直接放弃局部链、回落整帧美颜，
用户看到的就还是「整幅画面被提亮上红」。现在采样点按 `src_frames_at` 换算，
脸框也进裁后 / 翻转后的画面坐标，三种情况都能继续跟脸。

为什么不走「整幅美颜再蒙版混合」：那要额外造一条每帧都在动的灰度蒙版流
（lavfi 黑底 + overlay 移动 PNG），每帧多一次全幅 overlay 与 maskedmerge；
crop 方案只处理脸框那一小块，1080p 下省掉大半像素工作量。

边界（`plan()` 返回 None 的情形，调用方回落全帧美颜）：

- 任意角度旋转：脸框要按 ow/oh 重算，容易错位（90° 倍数暂也没接）。
- 倒放 / 定格：输出时间反着走或不动。
- 动态缩放（zoompan 关键帧）：每帧几何都在变，裁剪框跟不上。
- 一帧都没检出脸：没轨迹可用。
"""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path

FACE_MODEL = "face_detection_yunet_2023mar.onnx"

STEP = 0.5          # 轨迹采样步长（秒）
BOX_MAX = 640       # 检测前把长边缩到这个以内（4K 也够用，快很多）
PAD_W = 2.10        # 裁脸框宽 = 脸宽 × 2.1（含耳朵一点边）
PAD_H = 1.90        # 裁脸框高 = 脸高 × 1.9（下巴到额头 + 一点发际）
FEATHER = 0.07      # 椭圆边缘羽化宽度（相对裁框短边）
INNER = 0.04        # 椭圆从裁框四边内缩的比例（0.04 = 留 4% 黑边）
MAX_FACES = 3       # v0.8.3 一帧最多处理几张脸（双人对话取 2，三人同框给 3）
TRACK_RADIUS = 0.12 # 跨帧归并阈值：中心距离（按画面宽归一化）小于它算同一张脸
MIN_HITS = 2        # 只被检出一帧的（误检 / 一闪而过）不建轨迹
FACE_AREA_RATIO = 0.35  # 只处理面积不小于「最大那张脸」35% 的：背景观众 / 路人别糊
FACE_AREA_MIN = 0.004   # 面积下限（占整幅），约等于 0.06×0.065 的框


# ---------------------------------------------------------------- 滤镜（全帧用）

def _smooth(c) -> float:
    return _clamp100(getattr(c, "beauty_smooth", 0.0))


def _whiten(c) -> float:
    return _clamp100(getattr(c, "beauty_whiten", 0.0))


def _rosy(c) -> float:
    return _clamp100(getattr(c, "beauty_rosy", 0.0))


def _clamp100(v) -> float:
    try:
        f = float(v or 0.0)
    except (TypeError, ValueError):
        return 0.0
    if not math.isfinite(f):
        return 0.0
    return max(0.0, min(100.0, f))


def enabled(c) -> bool:
    """三项里任意一项 > 0.5 就要走美颜。"""
    return _smooth(c) > 0.5 or _whiten(c) > 0.5 or _rosy(c) > 0.5


def filters(c, make_rosy: bool = True) -> list[str]:
    """磨皮 / 美白 / 红润三条滤镜串（v0.7.98 的幂曲线原样搬过来）。

    时间上排在调色之前：先把皮肤底子抹干净、提亮、上红，后面的亮度曲线 / LUT
    再在这个底子上调 —— 这与剪映「美颜页在调色页前面」一致。
    """
    out: list[str] = []
    bs, bw, br = _smooth(c), _whiten(c), _rosy(c)
    if bs > 0.5:
        # smartblur 只模糊「局部反差小于 luma_threshold」的像素，五官轮廓 / 发丝保留。
        _s = (bs / 100.0) ** 0.5
        out.append(f"smartblur=luma_radius={0.60 + 1.70 * _s:.2f}:"
                   f"luma_strength={0.10 + 0.55 * _s:.2f}:"
                   f"luma_threshold={3.0 + 3.0 * _s:.1f}")
    if bw > 0.5:
        _w = (bw / 100.0) ** 0.75
        out.append(f"eq=brightness={0.075 * _w:.4f}:gamma={1.0 + 0.055 * _w:.4f}")
    if br > 0.5 and make_rosy:
        # colorbalance 按亮度分三段加权，只写 rs 对中灰肤色无效，三段都要给
        _r = (br / 100.0) ** 0.75
        _red = 0.046 * _r
        _grn = 0.006 * _r
        _blu = -0.012 * _r
        out.append(f"colorbalance=rs={_red:.4f}:rm={_red:.4f}:rh={_red:.4f}:"
                   f"gs={_grn:.4f}:gm={_grn:.4f}:gh={_grn:.4f}:"
                   f"bs={_blu:.4f}:bm={_blu:.4f}:bh={_blu:.4f}")
    return out


# ---------------------------------------------------------------- 人脸轨迹

def _model(root) -> Path | None:
    p = Path(root) / "runtime" / "models" / "face" / FACE_MODEL
    return p if p.exists() else None


def cache_dir(root) -> Path:
    return Path(root) / "runtime" / "cache" / "face"


def _key(path: Path, f0: int, f1: int, fps: int, step: float) -> str:
    try:
        st = path.stat()
        sig = f"{st.st_size}:{int(st.st_mtime)}"
    except OSError:
        sig = "0:0"
    raw = f"{path.name}|{sig}|{f0}|{f1}|{fps}|{step:g}"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def _stat_sig(p: Path) -> str:
    try:
        st = p.stat()
        return f"{st.st_size}:{int(st.st_mtime)}"
    except OSError:
        return "0:0"


def _detect_frames(p: Path, mp: Path, idxs: list[int],
                   box_max: int = BOX_MAX) -> dict[int, list[list[float]]]:
    """在源文件的这些绝对帧号上跑 YuNet，返回 {帧号: [[cx, cy, fw, fh], ...]}。

    v0.8.3：每帧取**所有**可用脸（按面积降序，最多 MAX_FACES 张），不再只留最大那张。
    框小到 640 宽下不足 20px 的丢掉，免得背景路人的误检让美颜框到处飘。
    """
    import cv2

    out: dict[int, list[list[float]]] = {}
    det = None
    cap = cv2.VideoCapture(str(p))
    if not cap.isOpened():
        return out
    try:
        for idx in idxs:
            cap.set(cv2.CAP_PROP_POS_FRAMES, max(0, int(idx)))
            ok, frame = cap.read()
            if not ok or frame is None:
                continue
            hh, ww = frame.shape[:2]
            mx = max(hh, ww)
            if mx > box_max:
                s = box_max / float(mx)
                frame = cv2.resize(frame, (max(2, int(ww * s)), max(2, int(hh * s))),
                                   interpolation=cv2.INTER_AREA)
            fh_, fw_ = frame.shape[:2]
            if det is None:
                det = cv2.FaceDetectorYN.create(str(mp), "", (fw_, fh_), 0.5, 0.3, 5000)
            det.setInputSize((fw_, fh_))
            try:
                _cnt, faces = det.detect(frame)
            except cv2.error:
                continue
            if faces is None or len(faces) == 0:
                continue
            got: list[list[float]] = []
            for f in faces:
                x, y, bw_, bh_ = (float(f[0]), float(f[1]), float(f[2]), float(f[3]))
                if bw_ < max(12.0, fw_ * 0.02) or bh_ < max(12.0, fh_ * 0.02):
                    continue
                got.append([(x + bw_ / 2.0) / fw_, (y + bh_ / 2.0) / fh_,
                            bw_ / fw_, bh_ / fh_])
            got.sort(key=lambda r: r[2] * r[3], reverse=True)
            if got:
                out[int(idx)] = got[:MAX_FACES]
    finally:
        cap.release()
    return out


def _cluster(frames: dict[int, list[list[float]]],
             idxs: list[int]) -> list[list[list[float]]]:
    """跨帧把脸归并成轨迹：同一条轨迹相邻采样点的中心距离小于 TRACK_RADIUS。

    返回 [[ [帧号, cx, cy, fw, fh], ... ], ...]，一条 = 一个人。
    一帧里同一轨迹只收一张脸（两张脸贴到阈值内时按面积大的优先）。
    """
    tracks: list[list[list[float]]] = []
    for idx in idxs:
        faces = frames.get(int(idx), [])
        if not faces:
            continue
        used: set[int] = set()
        for cx, cy, fw, fh in faces:
            best, bd = -1, TRACK_RADIUS
            for ti, tr in enumerate(tracks):
                if ti in used:
                    continue
                lx, ly = tr[-1][1], tr[-1][2]
                d = math.hypot(cx - lx, cy - ly)
                if d < bd:
                    best, bd = ti, d
            if best < 0:
                tracks.append([[float(idx), cx, cy, fw, fh]])
            else:
                tracks[best].append([float(idx), cx, cy, fw, fh])
                used.add(best)
    # 只出现一帧的多半是误检；按平均面积排，并丢掉明显比主体小的脸
    # （背景观众 / 走廊路人），否则双人对话会顺手把群众也糊了。
    keep = [t for t in tracks if len(t) >= MIN_HITS]
    keep.sort(key=lambda t: -sum(r[3] * r[4] for r in t) / float(len(t)))
    if keep:
        top = sum(r[3] * r[4] for r in keep[0]) / float(len(keep[0]))
        keep = [t for t in keep
                if sum(r[3] * r[4] for r in t) / float(len(t))
                >= max(FACE_AREA_MIN, top * FACE_AREA_RATIO)]
    return keep[:MAX_FACES]


def _detect(p: Path, mp: Path, idxs: list[int],
            box_max: int = BOX_MAX) -> list[list[float]]:
    """单脸版（v0.7.x 的 track()/track_at() 仍在用）：只取每帧面积最大那张。"""
    frames = _detect_frames(p, mp, idxs, box_max)
    rows: list[list[float]] = []
    for idx in idxs:
        got = frames.get(int(idx))
        if not got:
            continue
        r = got[0]
        rows.append([float(idx), r[0], r[1], r[2], r[3]])
    return _median3(rows)


def _rows_multi_for(p: Path, mp: Path, idxs: list[int], tmap: dict[int, float],
                    cf: Path, box_max: int) -> list[list[list[float]]]:
    """多脸版缓存趟：命中读 JSON（嵌套数组），否则检测 + 归并 + 把 t 贴上去。"""
    if cf.exists():
        try:
            got = json.loads(cf.read_text(encoding="utf-8"))
            if isinstance(got, list) and got:
                tracks = [[[float(v) for v in r] for r in tr
                           if isinstance(r, (list, tuple)) and len(r) >= 5]
                          for tr in got if isinstance(tr, (list, tuple))]
                tracks = [t for t in tracks if t]
                if tracks:
                    return tracks
        except (OSError, ValueError):
            pass
    frames = _detect_frames(p, mp, idxs, box_max)
    tracks = _cluster(frames, idxs)
    rows = [[[tmap.get(int(r[0]), 0.0), r[1], r[2], r[3], r[4]] for r in tr]
            for tr in tracks]
    rows = [_median3(tr) for tr in rows]
    if rows:
        try:
            cf.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass
    return rows


def track_faces_at(path, root, pairs, box_max: int = BOX_MAX) -> list[list[list[float]]]:
    """v0.8.3：按 (片段内秒, 源帧) 采样，返回**多条**轨迹。

    每条 = 一个人的 [[t, cx, cy, fw, fh], ...]；没人脸时返回 []。
    缓存键带 `m_` 前缀 + 采样点串，与单脸版的 `a_` 缓存互不干扰。
    """
    p = Path(path)
    mp = _model(root)
    if mp is None or not p.exists() or not pairs:
        return []
    idxs = [max(0, int(round(float(f)))) for _t, f in pairs]
    if not idxs:
        return []
    cdir = cache_dir(root)
    cdir.mkdir(parents=True, exist_ok=True)
    raw = (f"m|{p.name}|{_stat_sig(p)}|{'/'.join(map(str, idxs))}|{box_max}"
           f"|{MAX_FACES}:{TRACK_RADIUS:g}:{MIN_HITS}:{FACE_AREA_RATIO:g}:{FACE_AREA_MIN:g}")
    cf = cdir / ("m_" + hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16] + ".json")
    tmap = {max(0, int(round(float(f)))): float(t) for t, f in pairs}
    return _rows_multi_for(p, mp, idxs, tmap, cf, box_max)


def _rows_for(p: Path, mp: Path, idxs: list[int], tmap: dict[int, float],
              cf: Path, box_max: int) -> list[list[float]]:
    """带缓存的一趟：命中就直接读 JSON，否则跑检测再把 t 贴上去。"""
    if cf.exists():
        try:
            got = json.loads(cf.read_text(encoding="utf-8"))
            if isinstance(got, list):
                rows = [[float(v) for v in r] for r in got
                        if isinstance(r, (list, tuple)) and len(r) >= 5]
                if rows:
                    return rows
        except (OSError, ValueError):
            pass
    det_rows = _detect(p, mp, idxs, box_max)
    rows = [[tmap.get(int(r[0]), 0.0), r[1], r[2], r[3], r[4]] for r in det_rows]
    if rows:
        try:
            cf.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass
    return rows


def track(path, root, fps: int, f0: int, f1: int,
          step: float = STEP, box_max: int = BOX_MAX) -> list[list[float]]:
    """在源区间 [f0, f1) 里按 step 秒采样，返回 [[t, cx, cy, fw, fh], ...]。

    t 是相对 f0 的秒数；cx/cy/fw/fh 归一化到源画面 0~1。
    丢帧（seek 失败 / 没检出）沿用上一个有效框；整段一个都没检出就返回 []。
    """
    p = Path(path)
    mp = _model(root)
    if mp is None or not p.exists():
        return []
    fps = max(1, int(fps or 25))
    f0, f1 = max(0, int(f0)), max(1, int(f1))
    if f1 <= f0:
        return []

    cdir = cache_dir(root)
    cdir.mkdir(parents=True, exist_ok=True)
    cf = cdir / f"t_{_key(p, f0, f1, fps, step)}.json"

    span = (f1 - f0) / float(fps)
    n = max(2, int(round(span / max(0.05, step))) + 1)
    idxs = [f0 + int(round((f1 - f0) * i / float(n - 1))) for i in range(n)]
    tmap = {idx: (idx - f0) / float(fps) for idx in idxs}
    return _rows_for(p, mp, idxs, tmap, cf, box_max)


def track_at(path, root, pairs, box_max: int = BOX_MAX) -> list[list[float]]:
    """按调用方给的 (片段内秒, 源绝对帧) 采样，返回 [[t, cx, cy, fw, fh], ...]。

    v0.7.104：变速片段里「片段时间」和「源时间」不再等比，只有 compositor
    知道第 n 帧输出对应源第几帧，所以采样点由调用方算好传进来。
    """
    p = Path(path)
    mp = _model(root)
    if mp is None or not p.exists() or not pairs:
        return []
    idxs = [max(0, int(round(float(f)))) for _t, f in pairs]
    if not idxs:
        return []
    cdir = cache_dir(root)
    cdir.mkdir(parents=True, exist_ok=True)
    raw = f"{p.name}|{_stat_sig(p)}|{'/'.join(map(str, idxs))}|{box_max}"
    cf = cdir / ("a_" + hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16] + ".json")
    tmap = {max(0, int(round(float(f)))): float(t) for t, f in pairs}
    return _rows_for(p, mp, idxs, tmap, cf, box_max)


def _median3(rows: list[list[float]]) -> list[list[float]]:
    """3 点中值滤波：检测偶发跳点（侧脸、手挡）不至于让美颜框瞬移。"""
    if len(rows) < 3:
        return rows
    out = [list(r) for r in rows]
    for i in range(1, len(rows) - 1):
        for k in range(1, 5):
            out[i][k] = sorted((rows[i - 1][k], rows[i][k], rows[i + 1][k]))[1]
    return out


# ---------------------------------------------------------------- 椭圆蒙版

def mask_png(cw: int, ch: int, root) -> Path:
    """cw×ch 的椭圆羽化灰度图（白=美颜全开），按尺寸缓存。"""
    cw, ch = max(8, int(cw)), max(8, int(ch))
    d = cache_dir(root) / "mask"
    d.mkdir(parents=True, exist_ok=True)
    p = d / f"e{cw}x{ch}.png"
    if p.exists() and p.stat().st_size > 200:
        return p
    from PIL import Image, ImageDraw, ImageFilter
    S = 4                                     # 超采样，边缘更干净
    img = Image.new("L", (cw * S, ch * S), 0)
    # 椭圆不是铺满裁框：内缩到 92%，裁框四角留纯黑，人像周围不会拖一圈糊边
    m = INNER
    ImageDraw.Draw(img).ellipse((cw * S * m, ch * S * m,
                                 cw * S * (1 - m) - 1, ch * S * (1 - m) - 1),
                                fill=255)
    img = img.resize((cw, ch), Image.LANCZOS)
    r = max(1.0, min(cw, ch) * FEATHER)
    img = img.filter(ImageFilter.GaussianBlur(r))
    img.save(p, "PNG")
    return p


# ---------------------------------------------------------------- 局部方案

def plan(c, root, sw: float, sh: float, out0: float, out1: float,
         t_off: float, fps: int, src, crop=None,
         flip_h: bool = False, flip_v: bool = False,
         geom_ok: bool = True) -> dict | None:
    """给这一块算「局部美颜」方案；None = 调用方回落全帧。

    sw/sh  本链处理画面尺寸（crop / scale 之后、overlay 之前）
    out0/out1  本块覆盖的「片段内输出帧」区间（0 = 片段第一帧）
    t_off  本块起点在片段内的秒数（表达式要加它才是片段内时间）
    crop   画面裁剪的归一化框 (x, y, w, h)，脸框要换算进裁后画布
    flip_h/flip_v  翻转，脸框坐标要镜像
    geom_ok  本链几何逐帧稳定（动态缩放 / 任意角度旋转时为 False）

    v0.7.104：原来遇到变速 / 裁剪 / 翻转就直接放弃、回落整帧美颜 —— 结果整幅
    画面一起被提亮上红，正是「美颜在改全画面颜色」的观感。现在采样点改成按
    「片段内输出帧 → 源帧」换算（src_frames_at），脸框也换算进裁后 / 翻转后的
    画面坐标，三种情况都能继续跟脸。只有任意角度旋转、倒放 / 定格、动态缩放
    这几类几何本身在变的仍然回落。
    """
    if not enabled(c) or not getattr(c, "beauty_face_on", True):
        return None
    if abs(float(getattr(c, "rot", 0.0) or 0.0)) > 0.01:
        return None                            # 旋转画面：框会转，先不接
    if getattr(c, "reverse", False) or getattr(c, "freeze", False):
        return None                            # 倒放 / 定格：输出时间反着走
    if not geom_ok:
        return None                            # 动态缩放：每帧几何都在变
    if isinstance(crop, dict):
        try:
            crop = (float(crop.get("x", 0.0)), float(crop.get("y", 0.0)),
                    float(crop.get("w", 1.0)), float(crop.get("h", 1.0)))
        except (TypeError, ValueError):
            crop = None
    if crop and (crop[2] <= 0.02 or crop[3] <= 0.02):
        return None
    if src is None:
        return None

    fps = max(1, int(fps or 25))
    span = max(1, int(round(out1 - out0)))
    n = max(2, min(400, int(round((span / float(fps)) / STEP)) + 1))
    pairs = []
    for i in range(n):
        of = out0 + int(round((span - 1) * i / float(max(1, n - 1))))
        sf = float(getattr(c, "src_in", 0) or 0) + c.src_frames_at(of)
        pairs.append(((of - out0) / float(fps), int(round(sf))))
    rows = track_at(src, root, pairs)
    tracks = track_faces_at(src, root, pairs)
    if not tracks:
        return None

    sw_i, sh_i = max(2, int(round(sw))), max(2, int(round(sh)))
    _flo = filters(c)
    faces: list[dict] = []

    for rows in tracks:
        # 脸框从「源画面归一化」换算到「本链处理画面归一化」
        mapped = []
        for t, cx, cy, fw, fh in rows:
            if crop:
                bx, by, bw, bh = crop
                cx = (cx - bx) / bw
                cy = (cy - by) / bh
                fw = fw / bw
                fh = fh / bh
            if flip_h:
                cx = 1.0 - cx
            if flip_v:
                cy = 1.0 - cy
            if not (-0.15 <= cx <= 1.15 and -0.15 <= cy <= 1.15):
                continue                       # 裁完已经不在画面里的脸不管
            mapped.append([t, max(0.0, min(1.0, cx)), max(0.0, min(1.0, cy)),
                           min(1.0, fw), min(1.0, fh)])
        if not mapped:
            continue

        # 脸框尺寸取 90 分位：人脸走近时框会变大，按最大值会糊到背景，
        # 按中位数又会裁掉鼻子；九成位置都罩得住的那档最稳。
        fws = sorted(r[3] for r in mapped)
        fhs = sorted(r[4] for r in mapped)
        fw = fws[min(len(fws) - 1, int(len(fws) * 0.9))]
        fh = fhs[min(len(fhs) - 1, int(len(fhs) * 0.9))]
        # 远景全身（人脸不到画面宽 5%）时，放大到 2.1 倍的框会盖住半个身子，
        # 糊出来是一片雾。这一张脸跳过，别的脸照旧处理。
        if fw < 0.05 or fh < 0.05:
            continue
        cw = int(max(24, min(sw_i, round(fw * sw_i * PAD_W))))
        ch = int(max(24, min(sh_i, round(fh * sh_i * PAD_H))))
        cw -= cw % 2
        ch -= ch % 2

        xs, ys = [], []
        for _t, cx, cy, _fw, _fh in mapped:
            px = float(cx) * sw_i - cw / 2.0
            py = float(cy) * sh_i - ch / 2.0
            xs.append(max(0.0, min(float(sw_i - cw), px)))
            ys.append(max(0.0, min(float(sh_i - ch), py)))

        faces.append({"mask": mask_png(cw, ch, root), "cw": cw, "ch": ch,
                      "x": _steps_expr([r[0] for r in mapped], xs, t_off),
                      "y": _steps_expr([r[0] for r in mapped], ys, t_off),
                      "filters": _flo})

    if not faces:
        # 检出了脸但都太小：既不整帧糊，也不加局部链
        return {"skip": True}
    # 顶层键沿用「最大那张脸」的字段（v0.7.x 的调用与测试不必改），
    # faces 才是 v0.8.3 真正要逐个叠回的全部脸。
    out = dict(faces[0])
    out["faces"] = faces
    out["count"] = len(faces)
    return out


def _steps_expr(ts: list[float], vs: list[float], t_off: float) -> str:
    """把「采样点 → 坐标」编成分段常量表达式。

    overlay / crop 的 x 支持用 t 求值，但只认表达式不认数组，所以写成
    嵌套 if：`if(lt(t,a1),v0, if(lt(t,a2),v1, ...))`。0.5 秒一档，
    人脸匀速走动时台阶 ≈ 半个身位以内，肉眼看是连续的；比线性插值省字符。
    """
    if not ts:
        return "0"
    n = len(ts)
    # 每段起点取相邻采样中点，避免前后段各偏半格
    cuts = [(ts[i] + ts[i + 1]) / 2.0 for i in range(n - 1)]
    parts = []
    for i, cut in enumerate(cuts):
        parts.append(f"if(lt(T,{cut + t_off:.3f}),{vs[i]:.1f},")
    parts.append(f"{vs[-1]:.1f}")
    parts.append(")" * len(cuts))
    return "".join(parts)
