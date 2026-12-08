"""花字出入场动画（v0.7.44 / v0.7.45，剪映「花字 → 动画」同口径）。

不做逐字动画（那需要把一张 PNG 拆成多图层），这里做整块动画。
三条通道，都能被现有合成链吃到：

- **淡入 / 淡出**：写成 spec["fade_in"] / ["fade_out"]（帧），合成时对画布叠层
  走 `fade=...,alpha=1`。不写 opacity 关键帧——V2 的 opacity 目前只有静态值，
  `colorchannelmixer=aa=` 吃不了表达式。
- **滑动 / 弹入**：写成 Clip.kf 的 x / y 关键帧（overlay 的 x/y 本来就是逐帧表达式）。
- **放大 / 缩小**（v0.7.45）：写成 Clip.kf 的 scale 关键帧。值语义是「相对满画布
  fit 的绝对缩放」，所以直接取 clip.scale 的倍数——这样 V1 的 zoompan 和
  V2 的新通道读同一份曲线。V2 由 compositor 走「pad + RGB/alpha 双路 zoompan」，
  zoompan 丢 alpha 的老问题在那里解决。

生成过哪些点记在 spec["anim_kf"]，重设时先按记录删旧点，不会越叠越多。
"""
from __future__ import annotations

import math

# 入场 / 出场下拉：键 → 显示名（顺序即下拉顺序）
IN_ANIMS: dict[str, str] = {
    "none": "无",
    "fade": "淡入",
    "rise": "上滑",
    "pop": "弹入",
    "slide": "左滑",
    "zoom_in": "放大",
    "zoom_out": "缩小",
    "typewriter": "打字机",     # v0.7.47 逐字：合成时按字分层依次出现
    "char_rise": "逐字飞入",    # v0.7.48 逐字 + 每字从下方淡入
    "char_zoom": "逐字缩放",    # v0.7.66 逐字 + 每字从 40% 弹到原大
}
# 走「按字分层」的入场档（合成侧共用一条分层通道）
CHAR_ANIMS = ("typewriter", "char_rise", "char_zoom")
OUT_ANIMS: dict[str, str] = {
    "none": "无",
    "fade": "淡出",
    "sink": "下滑",
    "slide_r": "右滑",
    "shrink": "缩小",
    "grow": "放大",
}
# v0.7.46 循环动画：整段反复，和出入场互不占用同一段帧
LOOP_ANIMS: dict[str, str] = {
    "none": "无",
    "breathe": "呼吸",
    "sway": "摇摆",
}

# 时长档（秒）→ 显示文本
DUR_CHOICES: list[tuple[float, str]] = [(0.2, "0.2 秒"), (0.3, "0.3 秒"), (0.5, "0.5 秒")]

# v0.7.49 动画幅度档：乘在位移（上滑 / 左右滑 / 弹入 / 逐字飞入）与缩放起止上
AMT_CHOICES: list[tuple[float, str]] = [(0.5, "小"), (1.0, "标准"),
                                        (1.5, "大"), (2.0, "特大")]
# v0.7.49 循环周期档（秒）
LOOP_SEC_CHOICES: list[tuple[float, str]] = [(0.8, "0.8 秒"), (1.5, "1.5 秒"),
                                             (2.5, "2.5 秒"), (4.0, "4 秒")]

ANIM_DEFAULT = {"anim_in": "none", "anim_out": "none", "anim_dur": 0.3}

RISE_PX = 90        # 上滑 / 下滑 / 左右滑的位移（1080 画布像素）
POP_PX = 150        # 弹入起点再低一点
POP_OVER = 18       # 弹入的回弹过冲
ZOOM_IN_FROM = 0.55     # 放大入场：从 55% 起（出场「缩小」收到 55%）
ZOOM_OUT_FROM = 1.45    # 缩小入场：从 145% 起（出场「放大」放到 145%）

# v0.7.46 循环动画：一个完整周期 1.5 秒，用正弦采样成关键帧
LOOP_PERIOD = 1.5
BREATHE_AMP = 0.03      # 呼吸：缩放 ±3%
SWAY_PX = 12.0          # 摇摆：横向 ±12 画布像素
LOOP_MAX_PTS = 40       # 长片段最多铺这么多点，避免关键帧爆炸

# v0.7.73 逐字间隔：打字机 / 逐字飞入 / 逐字缩放共用。0 = 自动（总时长按字数均分）
GAP_CHOICES = ((0.0, "自动"), (0.03, "0.03s"), (0.05, "0.05s"),
               (0.08, "0.08s"), (0.12, "0.12s"), (0.20, "0.20s"))
GAP_MIN, GAP_MAX = 0.02, 0.30


def char_gap(spec: dict) -> float:
    """逐字间隔（秒）。0 / 非法值 → 0，表示按 anim_dur 均分。"""
    try:
        v = float((spec or {}).get("char_gap") or 0.0)
    except (TypeError, ValueError):
        return 0.0
    return max(GAP_MIN, min(GAP_MAX, v)) if v > 0 else 0.0


def amt(spec: dict) -> float:
    """v0.7.49 动画幅度倍率（0.25–3）：位移与缩放起止都乘它。缺省 1.0。"""
    try:
        a = float((spec or {}).get("anim_amt") or 1.0)
    except (TypeError, ValueError):
        a = 1.0
    return max(0.25, min(3.0, a))


def loop_period(spec: dict) -> float:
    """v0.7.49 循环周期（秒，0.4–8）：缺省还是老值 1.5 秒。"""
    try:
        s = float((spec or {}).get("loop_sec") or LOOP_PERIOD)
    except (TypeError, ValueError):
        s = LOOP_PERIOD
    return max(0.4, min(8.0, s))


def dur_frames(fps: int, sec: float) -> int:
    """秒 → 帧，至少 3 帧（弹入要三个点）"""
    try:
        f = int(round(float(sec) * max(1, int(fps))))
    except (TypeError, ValueError):
        f = int(round(0.3 * max(1, int(fps))))
    return max(3, f)


def _anim(d: dict, key: str, table: dict, fallback: str) -> str:
    v = str((d or {}).get(key) or fallback)
    return v if v in table else fallback


def plan(clip, spec: dict, fps: int = 25) -> dict[str, list[tuple[int, float]]]:
    """算出这段花字该有哪些位移关键帧（不含淡入淡出）。返回 {prop: [(rel, value)]}。"""
    fps = max(1, int(fps or 25))
    n = dur_frames(fps, (spec or {}).get("anim_dur", 0.3))
    L = max(2, int(getattr(clip, "dur", 0) or 0))
    n = min(n, max(1, L // 2))          # 出入场各占一半，别把整段吃掉
    ain = _anim(spec, "anim_in", IN_ANIMS, "none")
    aout = _anim(spec, "anim_out", OUT_ANIMS, "none")
    x = float(getattr(clip, "x", 0) or 0)
    y = float(getattr(clip, "y", 0) or 0)
    k = max(0.02, float(getattr(clip, "scale", 1.0) or 1.0))   # 静态缩放即「正常」态
    # v0.7.49 幅度倍率：只放大「偏差量」，a=1.0 时与旧行为逐值相同
    amt_v = amt(spec)
    rise = RISE_PX * amt_v
    pop = POP_PX * amt_v
    over = POP_OVER * amt_v
    z_in = 1 - (1 - ZOOM_IN_FROM) * amt_v
    z_out = 1 + (ZOOM_OUT_FROM - 1) * amt_v

    out: dict[str, list[tuple[int, float]]] = {}

    def add(prop: str, pts: list[tuple[int, float]]):
        out.setdefault(prop, []).extend(pts)

    # ---- 入场（片段头 n 帧）----
    if ain == "rise":
        add("y", [(0, y + rise), (n, y)])
    elif ain == "pop":
        mid = max(1, int(n * 0.65))
        add("y", [(0, y + pop), (mid, y - over), (n, y)])
    elif ain == "slide":
        add("x", [(0, x - rise), (n, x)])
    elif ain == "zoom_in":
        add("scale", [(0, round(k * z_in, 4)), (n, round(k, 4))])
    elif ain == "zoom_out":
        add("scale", [(0, round(k * z_out, 4)), (n, round(k, 4))])

    # ---- 出场（片段尾 n 帧，末点落在 L-1）----
    if aout == "sink":
        add("y", [(L - 1 - n, y), (L - 1, y + rise)])
    elif aout == "slide_r":
        add("x", [(L - 1 - n, x), (L - 1, x + rise)])
    elif aout == "shrink":
        add("scale", [(L - 1 - n, round(k, 4)), (L - 1, round(k * z_in, 4))])
    elif aout == "grow":
        add("scale", [(L - 1 - n, round(k, 4)), (L - 1, round(k * z_out, 4))])

    # ---- 循环（v0.7.46）：只在出入场都没占的那一段中间反复 ----
    loop = _anim(spec, "loop", LOOP_ANIMS, "none")
    if loop != "none":
        per = loop_period(spec)                 # v0.7.49 周期可调
        lo0 = n if ain != "none" else 0
        lo1 = (L - 1 - n) if aout != "none" else (L - 1)
        span = lo1 - lo0
        if span >= 4:                       # 太短就摆动不起来了，不如不摆
            q = max(2, int(round(fps * per / 4)))     # 四分之一周期一个点
            if span / q > LOOP_MAX_PTS:
                q = max(2, -(-span // max(1, LOOP_MAX_PTS - 1)))   # 向上取整，留一位给端点
            fs = list(range(lo0, lo1, q))      # 不含 lo1：那帧留给入场 / 出场自己的端点
            if fs and fs[-1] < lo1 - 1:
                fs.append(lo1 - 1)
            amp = BREATHE_AMP * amt_v if loop == "breathe" else 1.0
            sw = SWAY_PX * amt_v
            for f in fs:
                s = math.sin(2 * math.pi * (f - lo0) / max(1e-6, fps * per))
                if loop == "breathe":
                    add("scale", [(f, round(k * (1 + amp * s), 4))])
                else:
                    add("x", [(f, round(x + sw * s, 4))])

    # 同一属性里按帧排序去重（入场左滑 + 出场右滑会并在一起）
    for prop, pts in list(out.items()):
        seen: dict[int, float] = {}
        for f, v in pts:
            seen[int(f)] = round(float(v), 4)
        out[prop] = sorted(seen.items())
    return out


def fades(clip, spec: dict, fps: int = 25) -> tuple[int, int]:
    """淡入 / 淡出各多少帧（0 = 不做）"""
    fps = max(1, int(fps or 25))
    n = dur_frames(fps, (spec or {}).get("anim_dur", 0.3))
    L = max(2, int(getattr(clip, "dur", 0) or 0))
    n = min(n, max(1, L // 2))
    fi = n if _anim(spec, "anim_in", IN_ANIMS, "none") == "fade" else 0
    fo = n if _anim(spec, "anim_out", OUT_ANIMS, "none") == "fade" else 0
    return fi, fo


def build(clip, spec: dict, fps: int = 25) -> tuple[dict, dict]:
    """生成新 kf 快照。

    返回 (new_kf, new_anim_kf)：
    - new_kf 是整份 Clip.kf（含用户自己打的点）
    - new_anim_kf 要写回 spec["anim_kf"]，下次重设时按它删旧点
    淡入淡出不进 kf，由 compositor 读 spec["fade_in"] / ["fade_out"]。
    """
    old_anim = dict((spec or {}).get("anim_kf") or {})
    kf = {k: [tuple(p) for p in (list(v or []))] for k, v in (getattr(clip, "kf", None) or {}).items()}

    # 1) 清掉上一轮生成的点
    for prop, pts in old_anim.items():
        keep = []
        drop = {(int(f), round(float(v), 4)) for f, v in (pts or [])}
        for f, v in kf.get(prop, []):
            if (int(f), round(float(v), 4)) in drop:
                continue
            keep.append((int(f), float(v)))
        if keep:
            kf[prop] = keep
        else:
            kf.pop(prop, None)

    # 2) 写入新手算的点
    new_anim: dict[str, list[list]] = {}
    for prop, pts in plan(clip, spec, fps).items():
        cur = [(int(f), float(v)) for f, v in kf.get(prop, [])]
        for f, v in pts:
            for i, (cf, _cv) in enumerate(cur):
                if cf == f:
                    cur[i] = (f, float(v))
                    break
            else:
                cur.append((f, float(v)))
        cur.sort(key=lambda p: p[0])
        kf[prop] = cur
        new_anim[prop] = [[f, float(v)] for f, v in pts]

    return kf, new_anim
