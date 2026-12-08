"""工程数据模型（U2 起使用；U3 会接入真实素材）"""
from __future__ import annotations

import os
import random
from dataclasses import dataclass, field

FPS = 25
TRACK_H_MIN, TRACK_H_MAX, TRACK_H_DEFAULT = 36, 140, 46

# 转场类型
# 1) 淡化族（fade 实现，段与段贴齐 / 重叠 dur 帧，不需要两路同框）
# 2) 推移族（v0.7.3）：旧段整体推出、新段从另一侧推入，两段同期在画布上滑动
# 3) 擦除族（v0.7.3）：新段用一个随时间移动的软边 alpha 逐渐揭开，旧段原地不动
XFADE_DISSOLVE = "dissolve"
XFADE_BLACK = "dip_black"
XFADE_FLASH = "flash_white"
XFADE_PUSH_LEFT = "push_left"
XFADE_PUSH_RIGHT = "push_right"
XFADE_PUSH_UP = "push_up"
XFADE_PUSH_DOWN = "push_down"
XFADE_WIPE_LR = "wipe_lr"
XFADE_WIPE_RL = "wipe_rl"
XFADE_WIPE_TB = "wipe_tb"
XFADE_WIPE_BT = "wipe_bt"
# 4) 形状揭幕族（v0.7.107）：alpha 掩膜按形状扩张，不走滑动位移
XFADE_CIRCLE = "circle_open"
XFADE_CENTER = "center_open"
XFADE_DIAG_TL = "diag_tl"
XFADE_DIAG_TR = "diag_tr"
XFADE_GLITCH = "glitch"
XFADE_ZOOM_SOFT = "zoom_soft"
XFADE_ZOOM_PUNCH = "zoom_punch"

XFADE_NAMES = {
    XFADE_DISSOLVE: "交叉溶解",
    XFADE_BLACK: "黑场过渡",
    XFADE_FLASH: "白闪",
    XFADE_PUSH_LEFT: "向左推",
    XFADE_PUSH_RIGHT: "向右推",
    XFADE_PUSH_UP: "向上推",
    XFADE_PUSH_DOWN: "向下推",
    XFADE_WIPE_LR: "擦除 · 左→右",
    XFADE_WIPE_RL: "擦除 · 右→左",
    XFADE_WIPE_TB: "擦除 · 上→下",
    XFADE_WIPE_BT: "擦除 · 下→上",
    XFADE_CIRCLE: "圆形扩散",
    XFADE_CENTER: "中心展开",
    XFADE_DIAG_TL: "斜擦 · ↖→↘",
    XFADE_DIAG_TR: "斜擦 · ↗→↙",
    XFADE_GLITCH: "故障抖动",
    XFADE_ZOOM_SOFT: "缩放 · 轻推",
    XFADE_ZOOM_PUNCH: "缩放 · 冲击",
}

# 需要「两段同期滑动」的推移族：out 方向 = 旧段移动方向，in = 新段入画方向
XFADE_PUSH = {
    XFADE_PUSH_LEFT: ("x", -1.0, +1.0),
    XFADE_PUSH_RIGHT: ("x", +1.0, -1.0),
    XFADE_PUSH_UP: ("y", -1.0, +1.0),
    XFADE_PUSH_DOWN: ("y", +1.0, -1.0),
}
# 擦除族：axis + 方向（1 = 从左/上开始揭开，-1 = 从右/下）
XFADE_WIPE = {
    XFADE_WIPE_LR: ("x", +1.0),
    XFADE_WIPE_RL: ("x", -1.0),
    XFADE_WIPE_TB: ("y", +1.0),
    XFADE_WIPE_BT: ("y", -1.0),
}
# 形状揭幕族：alpha 掩膜按几何形状从中心/角上铺开，engine 侧按 mode 拼 geq
XFADE_SHAPE = {
    XFADE_CIRCLE: "circle",
    XFADE_CENTER: "center",
    XFADE_DIAG_TL: "diag_tl",
    XFADE_DIAG_TR: "diag_tr",
}
# 缩放族：新段在自己的开头 d 帧里从缩放值回到 1.0（engine 侧拼 zoompan）
XFADE_ZOOM = {
    XFADE_ZOOM_SOFT: (1.20, 1.0),
    XFADE_ZOOM_PUNCH: (1.75, 1.0),
}
# 故障抖动：新段开头 d 帧做 RGB 错位 + 噪点，之后恢复
XFADE_GLITCHY = {XFADE_GLITCH}

# 剪映式混合模式 → ffmpeg blend 的 all_mode。
# 「正常」不进这张表，仍走原来的 overlay（更快，也没必要混）。
BLEND_MODES = {
    "变暗": "darken",
    "正片叠底": "multiply",
    "颜色减淡": "dodge",
    "滤色": "screen",
    "叠加": "overlay",
    "强光": "hardlight",
    "柔光": "softlight",
    "线性加深": "burn",
    "差值": "difference",
}
BLEND_CHOICES = ["正常"] + list(BLEND_MODES)

# ---- v0.7.9 变速曲线（P2 #16）----
# 5 个控制点，横轴是片段内输出位置 0/25/50/75/100%，纵轴是速度倍率；
# 引擎按 8 段近似（每段取曲线中点速度），积分出的源消耗量与显示一致。
SPEED_MIN, SPEED_MAX = 0.1, 10.0
SPEED_BLOCKS = 8
SPEED_PRESETS = [
    ("原速", None, 1.0),
    ("2× 快放", None, 2.0),
    ("0.5× 慢放", None, 0.5),
    ("蒙太奇", [1.0, 1.4, 2.5, 1.6, 1.0], 1.0),
    ("英雄时刻", [0.6, 0.5, 1.0, 1.8, 1.2], 1.0),
    ("子弹时间", [2.0, 1.2, 0.4, 0.8, 1.6], 1.0),
    ("跳接", [1.0, 3.0, 1.0, 3.0, 1.0], 1.0),
]

# ---- v0.7.10 变声 / 降噪（P2 #17）----
# 变声 = 半音偏移（+ 升高、- 降低）；引擎用 asetrate 改采样率再 atempo 补时长，
# 只挪音高不挪时长，人声会整体变「高/低」，不做共振峰保持（ffmpeg 无内置 formant）。
PITCH_MIN, PITCH_MAX = -12.0, 12.0
VOICE_PRESETS = [
    ("原声", 0),
    ("低沉 -7", -7),
    ("略低 -3", -3),
    ("明亮 +2", 2),
    ("尖细 +6", 6),
    ("卡通 +9", 9),
]
# 降噪档位：0=关；1~100 映射到 afftdn 的噪声抑制量（dB）与噪声底
DENOISE_MAX = 100.0

# ---- v0.7.40 画布比例 + 背景填充（P0 对齐剪映「画面比例」）----
# 画布是工程级参数：换比例只改合成目标尺寸，片段仍按 contain 居中，
# 多出来的区域用背景填充（纯色 / 模糊铺底），不裁掉画面内容。
CANVAS_PRESETS = [
    ("16:9 横屏", 1920, 1080),
    ("9:16 竖屏", 1080, 1920),
    ("1:1 方形", 1080, 1080),
    ("4:3 经典", 1440, 1080),
    ("4:5 竖版", 1080, 1350),
    ("21:9 宽银幕", 1920, 822),
]
CANVAS_MIN, CANVAS_MAX = 64, 7680
# 背景填充：black=纯黑；color=纯色（bg_color）；blur=把 V1 画面放大铺满再模糊压暗
BG_FILLS = [("黑色", "black"), ("白色", "color"), ("模糊铺底", "blur")]
BG_BLUR_DEFAULT = 28.0


def canvas_of(project) -> tuple[int, int]:
    """工程画布（宽, 高），一律夹到合法区间并取偶数（libx264 4:2:0 要求）"""
    try:
        w = int(getattr(project, "canvas_w", 1920) or 1920)
        h = int(getattr(project, "canvas_h", 1080) or 1080)
    except (TypeError, ValueError):
        w, h = 1920, 1080
    w = max(CANVAS_MIN, min(CANVAS_MAX, w))
    h = max(CANVAS_MIN, min(CANVAS_MAX, h))
    return w - w % 2, h - h % 2


def bg_fill_of(project) -> str:
    """背景填充模式；未知值回黑底（老工程不带这个字段）"""
    v = str(getattr(project, "bg_fill", "black") or "black")
    return v if v in {k for _n, k in BG_FILLS} else "black"


# v0.7.40 色度键（绿幕）：剪映「抠像 → 色度抠图」同口径
CHROMA_DEFAULT = {"color": "#00FF00", "similarity": 0.25, "blend": 0.10, "spill": 0.35}


def chroma_of(clip) -> dict | None:
    """色度键参数；None = 关。老工程没有这个字段，读回按关闭处理。"""
    ch = getattr(clip, "chroma", None)
    if not isinstance(ch, dict) or not ch:
        return None
    col = str(ch.get("color") or CHROMA_DEFAULT["color"])
    if not (len(col) == 7 and col.startswith("#")):
        col = CHROMA_DEFAULT["color"]
    try:
        sim = float(ch.get("similarity", CHROMA_DEFAULT["similarity"]) or 0.0)
        bl = float(ch.get("blend", CHROMA_DEFAULT["blend"]) or 0.0)
        sp = float(ch.get("spill", CHROMA_DEFAULT["spill"]) or 0.0)
    except (TypeError, ValueError):
        sim, bl, sp = CHROMA_DEFAULT["similarity"], CHROMA_DEFAULT["blend"], \
            CHROMA_DEFAULT["spill"]
    return {"color": col.lower(), "similarity": max(0.0, min(1.0, sim)),
            "blend": max(0.0, min(0.5, bl)), "spill": max(0.0, min(1.0, sp))}


def denoise_params(level: float) -> tuple[float, float] | None:
    """降噪 0~100 → afftdn 的 (nr, nf)；0 返回 None 表示不挂滤镜

    nf 是「噪声底」判定线，越靠近 0 越激进（实测 -30dB / nr40 能把 -35dBFS 的
    白噪压掉 31dB，而 440Hz 主体电平不变）；初档 -45dB 只做轻扫，避免削气声。
    """
    lv = max(0.0, min(DENOISE_MAX, float(level)))
    if lv < 1:
        return None
    nr = 8.0 + lv * 0.42          # 8~50 dB 抑制量
    nf = -45.0 + lv * 0.22        # -45~-23 dB 噪声底
    return round(nr, 1), round(nf, 1)
FX_NAMES = {
    "": "原色",
    "bw": "黑白",
    "warm": "暖调",
    "cool": "冷调",
    "vignette": "暗角",
    "soft": "柔化",
    # ---- v0.7.1 特效扩充 ----
    "sepia": "复古",
    "punch": "高对比",
    "blur": "模糊",
    "sharpen": "锐化",
    "dream": "梦幻",
    "fade": "褪色",
    # ---- v0.7.107 特效扩充 ----
    "grain": "颗粒",
    "chroma": "色差",
    "mosaic": "马赛克",
    "oldfilm": "旧胶片",
    # ---- v0.7.108 特效扩充 ----
    "scanline": "扫描线",
    "softglow": "光晕",
    # ---- v0.7.109 特效扩充 ----
    "bloom": "泛光",
}

# 轨道类型 → (底色, 文字色)，沿用设计稿的轨道配色
TRACK_COLORS = {
    "caption": ("#4A3A26", "#F0C58A"),
    "overlay": ("#3A3450", "#BFAEEC"),
    "adjust": ("#4A3524", "#F2B880"),
    "video": ("#2C3E5A", "#9EC2EC"),
    "voice": ("#21443E", "#8FE0D3"),
    "bgm": ("#21443E", "#8FE0D3"),
}

# 轨道定义（顺序即从上到下）
TRACK_DEFS = [
    ("T1", "字幕", "caption"),
    ("V2", "画中画", "overlay"),
    ("V1", "主视频", "video"),
    ("A1", "人声", "voice"),
    ("A2", "BGM", "bgm"),
]


def ease_fraction(t: float, mode: str = "linear") -> float:
    """关键帧区间缓动：t 为 0..1。in/out/inout 用二次曲线，linear 原样。"""
    u = max(0.0, min(1.0, float(t)))
    m = str(mode or "linear").lower()
    if m == "in":
        return u * u
    if m == "out":
        return 1.0 - (1.0 - u) * (1.0 - u)
    if m == "inout":
        return u * u * (3.0 - 2.0 * u)
    return u


@dataclass
class Clip:
    id: int
    name: str
    start: int          # 时间轴起点（帧）
    dur: int            # 时长（帧）
    src_in: int = 0     # 源素材入点（帧）
    src: str = ""       # 源文件路径（U3 预览用；空则预览显示占位）
    track: str = "video"
    note: str = ""
    # 变换 / 声音参数（U3 检查器只读联动先用默认值，U4 才可写）
    x: int = 0          # 画面偏移 X（像素）
    y: int = 0          # 画面偏移 Y（像素）
    scale: float = 1.0  # 缩放
    rot: float = 0.0    # 旋转（度）
    speed: float = 1.0  # 速度
    # v0.7.9 变速曲线：5 个控制点（0/25/50/75/100% 处的倍率），空 = 用 speed 常量
    speed_pts: list = field(default_factory=list)
    # v0.7.86 控制点的横向位置（0..1，与 speed_pts 等长，首 0 末 1）；
    # 空 / 长度不符 = 等分，老工程与预设曲线都走等分
    speed_pos: list = field(default_factory=list)
    gain: float = 0.0   # 音量（dB）
    opacity: float = 1.0
    blend: str = "正常"
    # 转场：本片段与「同轨下一段」之间的过渡（U4 第三步）
    # "" = 硬切；加转场时下一段提前入点、整条时间线相应缩短
    xfade: str = ""
    xfade_dur: int = 0  # 转场时长（帧）
    # 画面特效（文字模板同理走 scale / y，不需要新字段）
    # 特效：主特效保留旧字段；v0.7.20 起可在 fx_stack 上继续叠加多个
    fx: str = ""
    fx_stack: list = field(default_factory=list)
    # 调色（P1 右栏「调色」页）：亮度 ±100 / 对比 0.5~1.5 / 饱和 0~2 / 色温 ±100
    brightness: float = 0.0
    contrast: float = 1.0
    saturation: float = 1.0
    temp: float = 0.0
    # ---- v0.7.1 调色补齐 ----
    # 色调（绿-品红轴，±100，替代剪映「色调」）、锐化（0~100）、
    # 曝光（gamma 0.5~2.0，1.0 中性，改中间调不改高光）
    tint: float = 0.0
    sharp: float = 0.0
    gamma: float = 1.0
    # ---- v0.7.41 HSL 三件套（剪映「调节」页下方）----
    # 色相 -180~180°（0 中性）、饱和度 / 明度 -100~100（0 中性）。
    # 与上面 eq 的 saturation 分开：那个是整体增益，这三个是 HSL 轴向的微调。
    hue: float = 0.0
    hsl_sat: float = 0.0
    hsl_light: float = 0.0
    # ---- v0.7.53 七色分通道 HSL（剪映「HSL」面板）----
    # {通道: [色相, 饱和度, 亮度]}，通道键 red/orange/yellow/green/cyan/blue/purple，
    # 每项 -100~100；只存非零通道，全中性为 None（不生成 LUT）。
    hsl7: dict | None = None
    # v0.7.55 三路色轮：{"shadows": [x, y, level], "mids": [...], "highs": [...]}
    # x/y 在单位圆内（圆心不染色），level -100~100；全中性为 None（不生成 LUT）。
    wheels: dict | None = None
    # v0.7.56 四点曲线：{"rgb": [[x, y], ...], "r": [...], "g": [...], "b": [...]}
    # 控制点 x,y ∈ [0, 1]、x 升序；缺省通道 = 恒等直线；全中性为 None（不生成 LUT）。
    curves: dict | None = None
    # v0.7.60 色相饱和度曲线（剪映 HSV 面板）：
    # {"sat"|"hue"|"lum": [[x, y], ...]}，x = 输入色相 0..1（0..360°），y ∈ [0,1]、0.5 中性；
    # 首尾 x=0 与 x=1 是同一个色相（红），两端 y 恒相等；全中性为 None（不生成 LUT）。
    huesat: dict | None = None
    # ---- v0.7.81 美颜（0 = 关，0~100 连续强度；整段静态，不打关键帧，与剪映「美颜」页一致）----
    # 磨皮 smartblur（保边模糊，只抹"局部反差小于 lt"的细微纹理，轮廓不动）
    beauty_smooth: float = 0.0
    # 美白 eq 轻微提亮 + gamma 抬暗部
    beauty_whiten: float = 0.0
    # 红润 colorbalance 红通道略抬、蓝通道略降
    beauty_rosy: float = 0.0
    # v0.7.99 只作用于人脸（剪映的美颜是跟脸走的，不是整幅画面一起上色）。
    # 关掉 = 回到 v0.7.98 的全帧行为（整幅磨皮 / 提亮），留作兜底和对比。
    beauty_face_on: bool = True
    # ---- v0.7.89 美体（瘦脸 / 大眼 / 长腿）：0 = 关，0~100 连续强度 ----
    # 引擎侧是「映射图 + remap」，整段静态（与剪映美体页一致，不打关键帧）
    body_slim: float = 0.0          # 瘦脸：脸颊向中心收，峰值 10% 脸宽
    body_eye: float = 0.0           # 大眼：眼周局部放大，中心最多 1.3 倍
    body_leg: float = 0.0           # 长腿：腰线以下拉长，最多 1.3 倍
    body_leg_y: float = 0.55        # 腰线高度（相对画面 0.30~0.90）
    # 人脸框（瘦脸 / 大眼的作用域）："cx,cy,fw,fh,e1x,e1y,e2x,e2y"，归一化 0~1；
    # 空 = 用画面中部的兜底几何。点「自动识别人脸」由 YuNet 检测后回填。
    body_face: str = ""
    # ---- v0.7.83 画中画描边 / 阴影（剪映「基础」里的边框两项）----
    # 描边：沿片段自身的 alpha 外扩 bw 像素，颜色任意；圆角 / 钢笔 / 椭圆蒙版都自动跟随
    border_on: bool = False
    border_w: float = 4.0
    border_color: str = "#FFFFFF"
    # 阴影：alpha 模糊后按 (dx, dy) 偏移垫在片段下面，opacity 是阴影自身的不透明度
    shadow_on: bool = False
    shadow_blur: float = 10.0
    shadow_dx: float = 8.0
    shadow_dy: float = 8.0
    shadow_opacity: float = 60.0
    shadow_color: str = "#000000"
    # 音频（P1 右栏「音频」页）：整段静音 / 淡入淡出（帧）
    muted: bool = False
    fade_in: int = 0
    fade_out: int = 0
    # ---- v0.7.10 音频处理（P2 #17）----
    # 降噪强度 0~100（0=关；映射到 afftdn 的 nr/nf 两档），变声 = 半音（-12~+12，0=原声）
    denoise: float = 0.0
    pitch: float = 0.0
    # v0.7.62 声像：-1 全左 … 0 居中 … +1 全右（只衰减对侧，不提升同侧；居中 = 原样）
    pan: float = 0.0
    # ---- v0.7.0 关键帧 ----
    # {属性名: [(片段内相对帧, 值), ...]}，相对帧相对 clip.start，
    # 所以拖片段/裁头不会把关键帧甩到别处。属性见 KF_PROPS。
    kf: dict = field(default_factory=dict)
    # 关键帧区间缓动（P1）：linear / in / out / inout，整条曲线统一
    kf_ease: str = "linear"
    # ---- v0.7.0 画面变换 ----
    flip_h: bool = False        # 水平镜像
    flip_v: bool = False        # 垂直镜像
    reverse: bool = False       # 倒放（素材从尾往头走）
    freeze: bool = False        # 定格：整段都取 src_in 那一帧
    # ---- v0.7.0 手动文字 ----
    # {"size": 字号, "color": "#RRGGBB", "stroke": 描边色, "bg": 底块透明度 0~1,
    #  "align": 左/中/右}；name 就是文字内容。空 dict = 用字幕全局样式。
    text: dict = field(default_factory=dict)
    lut: str = ""
    lut_mix: float = 1.0
    # ---- v0.7.0 蒙版 ----
    # None = 无蒙版；否则 {"shape": "rect"|"ellipse", "x"/"y": 中心(0..1),
    # "w"/"h": 尺寸(0..1), "feather": 羽化(相对短边 0..0.5), "invert": bool}
    mask: dict | None = None
    # ---- v0.7.19 画面裁剪：源画面归一化矩形 {"x","y","w","h"}（0..1）----
    # None = 不裁剪；w/h 同时为 1 时按无裁剪处理。裁剪先于缩放/变换/蒙版。
    crop: dict | None = None
    # ---- v0.7.19 音画链接：视频原声与独立音频共享一个 link_id ----
    link_id: str = ""
    # BGM 片段开启后，按对白区间自动压低（ducking）；0=关
    duck: bool = False
    # ---- v0.7.16 复合片段 / 多机位（P2 #25）----
    # compound = {"clips": [相对 0 的内层 Clip]，"tracks": [{"tag","name","kind"}]，
    #             "range": [原起点, 原终点]}；src 指向预渲好的整段 mp4。
    # multicam = {"angles": [{"name","src","src_in"}], "active": int}；src/src_in
    # 跟随当前机位，时间轴起点、时长、变换参数共用父片段。
    compound: dict | None = None
    multicam: dict | None = None
    # ---- v0.7.18 智能抠像 / 补帧 / 跟踪（P2 #26）----
    # matte = {"mode":"ai","cache":透明 ProRes 4444 .mov,"key":缓存键,
    #          "roi":[x,y,w,h],"frames":帧数,"src":原素材}；visual_src 有缓存时指向 cache。
    matte: dict | None = None
    interp: bool = False        # 补帧：导出 50/60fps 时走 minterpolate，25fps 不生效
    # ---- v0.7.67 视频防抖 ----
    # stab = {"cache": 防抖后的 mp4, "key": 缓存键, "preset": 档位,
    #         "shakiness"/"smooth"/"zoom": 实际参数, "version": 缓存版本, "src": 原素材}
    # 有有效缓存时 visual_src 用缓存（抠像优先）；音频仍走原片。
    stab: dict | None = None
    # ---- v0.7.93 区域防抖（只稳框内主体）----
    # {"x","y","w","h"} 归一化 0~1；None / 覆盖整幅 = 全幅防抖。
    # 只影响 detect 阶段的 crop，矩阵仍是像素位移、transform 照常作用于全幅。
    stab_region: dict | None = None
    # ---- v0.7.40 色度键（绿幕）----
    # None = 关；否则 {"color": "#RRGGBB", "similarity": 0~1, "blend": 0~0.5,
    # "spill": 0~1}。spill>0 时叠 despill 抑制绿/蓝溢色。
    chroma: dict | None = None
    # ---- v0.7.42 贴纸 / 基础图形（剪映「贴纸 → 基础」）----
    # {"shape": "arrow"|"star"|..., "fill", "stroke", "stroke_w", "num", "text", "size"}；
    # 非空时 src 指向本地渲染出来的透明 PNG，位置 / 缩放 / 旋转 / 关键帧复用现有变换管线。
    sticker: dict | None = None
    # ---- v0.7.65 基础剪辑补齐----
    # 跨轨编组：同 group_id 的片段点选 / 移动 / 删除都整组走（"" = 未编组）
    group_id: str = ""
    # 片段层级：同一重叠区里数字大的压在上面；0 = 跟随轨道默认顺序
    layer: int = 0
    # 停用：不参与合成（画面不叠、声音不混），时间轴画成灰斜纹
    disabled: bool = False
    # ---- v0.7.68 智能构图（一键竖屏重构）----
    # reframe = {"anchor": {"x","y","conf","how"}, "ratio": "9:16"|"keep",
    #            "follow_y": bool, "scale": 生成时的覆盖倍数,
    #            "before": {"scale","x","y"} 生成前的原始值（清除时还原）}
    reframe: dict | None = None

    @property
    def is_compound(self) -> bool:
        return bool(self.compound)

    @property
    def is_matte(self) -> bool:
        m = self.matte or {}
        cache = str(m.get("cache") or "")
        try:
            # version 是防旧缓存误用的标记；没有版本的旧缓存一律视为失效
            return bool(m.get("version") and cache and os.path.exists(cache)
                        and os.path.getsize(cache) > 1024)
        except OSError:
            return False

    @property
    def is_stabbed(self) -> bool:
        """v0.7.67 防抖缓存是否可用（版本标记 + 文件存在 + 体积过小视为半成品）。"""
        m = self.stab or {}
        cache = str(m.get("cache") or "")
        try:
            return bool(m.get("version") and cache and os.path.exists(cache)
                        and os.path.getsize(cache) > 1024)
        except OSError:
            return False

    def visual_src(self) -> str:
        """画面用素材：抠像缓存优先，其次防抖缓存，否则原片。"""
        if self.is_matte:
            return str(self.matte.get("cache"))
        if self.is_stabbed:
            return str(self.stab.get("cache"))
        return self.src

    @property
    def is_multicam(self) -> bool:
        return bool(self.multicam and self.multicam.get("angles"))

    def mc_angles(self) -> list[dict]:
        return list((self.multicam or {}).get("angles") or [])

    def mc_active(self) -> int:
        n = len(self.mc_angles())
        if not n:
            return 0
        try:
            return max(0, min(n - 1, int((self.multicam or {}).get("active", 0))))
        except (TypeError, ValueError):
            return 0

    def mc_name(self) -> str:
        angles = self.mc_angles()
        if not angles:
            return ""
        return str(angles[self.mc_active()].get("name") or f"机位 {self.mc_active() + 1}")

    @property
    def end(self) -> int:
        return self.start + self.dur

    # ---------- v0.7.9 变速曲线 ----------
    @property
    def uses_curve(self) -> bool:
        pts = list(self.speed_pts or [])
        return len(pts) >= 2 and any(abs(float(v) - 1.0) > 1e-6 for v in pts)

    def speed_pos_norm(self) -> list[float]:
        """v0.7.86 控制点的归一化横坐标（0..1，长度与 speed_pts 一致）。

        空 / 长度不符 / 脏值 → 等分；中间点保序并留 2% 最小间隔，首末固定 0 / 1。
        """
        pts = list(self.speed_pts or [])
        n = len(pts)
        if n < 2:
            return []
        raw = list(self.speed_pos or [])
        if len(raw) != n:
            return [i / (n - 1) for i in range(n)]
        out = [0.0]
        for v in raw[1:-1]:
            try:
                out.append(max(0.0, min(1.0, float(v))))
            except (TypeError, ValueError):
                return [i / (n - 1) for i in range(n)]
        out.append(1.0)
        gap = 0.02 if n > 2 else 0.0
        for i in range(1, n - 1):
            out[i] = max(out[i], out[i - 1] + gap)
        for i in range(n - 2, 0, -1):
            out[i] = min(out[i], out[i + 1] - gap)
        return out

    def speed_at(self, u: float) -> float:
        """曲线在归一化输出位置 u（0..1）处的速度；无曲线返回常量 speed"""
        pts = [max(SPEED_MIN, min(SPEED_MAX, float(v)))
               for v in (self.speed_pts or [])]
        if len(pts) < 2:
            return max(SPEED_MIN, min(SPEED_MAX, float(self.speed)))
        u = max(0.0, min(1.0, float(u)))
        pos = self.speed_pos_norm()
        if pos and abs(pos[-1] - pos[0]) > 1e-6:
            # v0.7.86 按控制点自己的横坐标分段（可横拖改"哪一段快"）
            i = 0
            while i < len(pos) - 2 and u > pos[i + 1]:
                i += 1
            span = max(1e-6, pos[i + 1] - pos[i])
            t = max(0.0, min(1.0, (u - pos[i]) / span))
            return pts[i] + (pts[i + 1] - pts[i]) * t
        n = len(pts) - 1
        x = u * n
        i = min(n - 1, int(x))
        t = x - i
        return pts[i] + (pts[i + 1] - pts[i]) * t

    def speed_blocks(self) -> list[float]:
        """引擎口径：把曲线切成 SPEED_BLOCKS 段，每段取中点速度（分段匀速）"""
        return [self.speed_at((j + 0.5) / SPEED_BLOCKS) for j in range(SPEED_BLOCKS)]

    def src_frames_at(self, out_frames: int | float) -> float:
        """片段从头播到第 out_frames 帧（时间轴口径）时，源素材消耗了多少帧"""
        if not self.uses_curve:
            return max(0.0, float(out_frames)) * max(SPEED_MIN, float(self.speed))
        dur = max(1, int(self.dur))
        u = max(0.0, min(1.0, float(out_frames) / dur))
        blocks = self.speed_blocks()
        step = 1.0 / SPEED_BLOCKS
        used = 0.0
        for j, v in enumerate(blocks):
            a, b = j * step, (j + 1) * step
            if u <= a:
                break
            used += (min(u, b) - a) * dur * v
        return used

    def out_frames_at(self, src_frames: float) -> float:
        """v0.7.76 反解：源素材消耗 src_frames 帧时，片段里走到了第几帧。

        常量速度就是除法；曲线变速按 speed_blocks() 的分段匀速逐段累加，
        与该曲线的正向 `src_frames_at` 严格互逆（误差只来自分块本身）。
        """
        src = max(0.0, float(src_frames))
        if not self.uses_curve:
            return src / max(SPEED_MIN, float(self.speed))
        dur = max(1, int(self.dur))
        blocks = self.speed_blocks()
        step = 1.0 / SPEED_BLOCKS
        used = 0.0
        for j, v in enumerate(blocks):
            seg = step * dur * max(1e-9, float(v))     # 这一段吃掉的源帧
            if src <= used + seg:
                return (j + (src - used) / seg) * step * dur
            used += seg
        return float(dur)

    def src_sec_at(self, out_frames: float, fps: int) -> float:
        """片段内相对帧 → 源素材秒数（带 src_in）。单片段预览定位用，曲线也按积分算。"""
        fps = max(1, int(fps))
        return (float(self.src_in or 0) + self.src_frames_at(out_frames)) / fps

    def valid_speed_pts(self) -> list[float]:
        pts = [max(SPEED_MIN, min(SPEED_MAX, float(v)))
               for v in (self.speed_pts or [])]
        return pts if len(pts) >= 2 else []

    def kf_props(self) -> list[str]:
        return [k for k, v in (self.kf or {}).items() if v]

    def fx_items(self) -> list[str]:
        """主特效 + 叠加特效的顺序列表（过滤空值/重复，保留首次出现顺序）"""
        out = []
        for code in [getattr(self, "fx", "")] + list(getattr(self, "fx_stack", []) or []):
            s = str(code or "").strip()
            if s and s not in out:
                out.append(s)
        return out

    def kf_value(self, prop: str, rel: int, base: float | None = None) -> float:
        """片段内相对帧 rel 处的插值值；没有该属性关键帧时返回 base（或字段原值）

        v0.7.19：按 clip.kf_ease 对每段 0..1 进度做缓动，预览和导出同口径。
        """
        pts = (self.kf or {}).get(prop) or []
        if not pts:
            if base is not None:
                return base
            return float(getattr(self, prop, 0.0))
        if len(pts) == 1:
            return float(pts[0][1])
        f = int(rel)
        if f <= pts[0][0]:
            return float(pts[0][1])
        if f >= pts[-1][0]:
            return float(pts[-1][1])
        for i in range(1, len(pts)):
            a, va = pts[i - 1]
            b, vb = pts[i]
            if a <= f <= b:
                if b == a:
                    return float(vb)
                t = ease_fraction((f - a) / (b - a), getattr(self, "kf_ease", "linear"))
                return float(va) + (float(vb) - float(va)) * t
        return float(pts[-1][1])

    # ---------- v0.7.75 钢笔 / 文字蒙版形状关键帧 ----------
    def mask_shape_frames(self) -> list[int]:
        """有形状关键帧的片段内相对帧（升序）。形状本体存在 mask["shapes"][str(f)]。"""
        pts = (self.kf or {}).get("mask_shape") or []
        return sorted({int(f) for f, _v in pts})

    def mask_shapes(self) -> dict:
        d = (self.mask or {}).get("shapes")
        return d if isinstance(d, dict) else {}

    # ---------- v0.7.77 文字蒙版逐帧变形（旋转 / 斜切 / 字号） ----------
    MASK_XFORM_KEYS = ("mask_rot", "mask_skew", "mask_scale",
                       # v0.7.90 字形逐点变形：弧化 / 波浪 / 波数 / 透视
                       "mask_warp_arc", "mask_warp_wave",
                       "mask_warp_len", "mask_warp_persp")

    def mask_xform_frames(self) -> list[int]:
        """文字蒙版变形（rot / skew / scale）有关键帧的帧号并集，升序"""
        frames: set[int] = set()
        for k in self.MASK_XFORM_KEYS:
            for f, _v in ((self.kf or {}).get(k) or []):
                frames.add(int(f))
        return sorted(frames)

    def mask_xform_at(self, rel: int) -> dict:
        """该相对帧的蒙版副本，rot / skew / text_scale 已按关键帧插值好。

        三个量各自独立插值；没有该属性关键帧就取 mask 字典里的静态值。
        """
        m = dict(self.mask or {})
        m["rot"] = round(self.mask_value("rot", rel), 3)
        m["skew"] = round(self.mask_value("skew", rel), 3)
        m["text_scale"] = round(self.mask_value("scale", rel), 4)
        # v0.7.90 四个逐点变形量各自插值（没打点就取静态值）
        for _k in ("arc", "wave", "len", "persp"):
            m["warp_" + _k] = round(self.mask_value("warp_" + _k, rel), 3)
        return m

    def mask_shape_at(self, rel: int) -> tuple[list, list | None]:
        """该相对帧的形状 (pts, tan)。

        没有形状关键帧 → 用静态 pts/tan；只有 1 帧 → 恒为该帧；
        两帧点数一致 → 逐点线性插值（tan 只在两边都不为 None 时插值）；
        点数不一致 → 阶梯（取前一帧），避免顶点错配把形状拧成麻花。
        """
        m = self.mask or {}
        base_pts = [[float(p[0]), float(p[1])] for p in (m.get("pts") or [])
                    if isinstance(p, (list, tuple)) and len(p) >= 2]
        base_tan = m.get("tan") if isinstance(m.get("tan"), list) else None
        frames = self.mask_shape_frames()
        if not frames:
            return base_pts, base_tan
        shapes = self.mask_shapes()

        def _one(f: int):
            s = shapes.get(str(int(f))) or {}
            p = [[float(q[0]), float(q[1])] for q in (s.get("pts") or [])
                 if isinstance(q, (list, tuple)) and len(q) >= 2]
            t = s.get("tan") if isinstance(s.get("tan"), list) else None
            if not p:
                return base_pts, base_tan
            return p, t

        f = int(rel)
        if f <= frames[0]:
            return _one(frames[0])
        if f >= frames[-1]:
            return _one(frames[-1])
        for i in range(1, len(frames)):
            a, b = frames[i - 1], frames[i]
            if a <= f <= b:
                pa, ta = _one(a)
                pb, tb = _one(b)
                if b == a or len(pa) != len(pb) or not pa:
                    return pa, ta
                u = (f - a) / float(b - a)
                pts = [[pa[k][0] + (pb[k][0] - pa[k][0]) * u,
                        pa[k][1] + (pb[k][1] - pa[k][1]) * u] for k in range(len(pa))]
                tan = None
                if (isinstance(ta, list) and isinstance(tb, list)
                        and len(ta) == len(pa) and len(tb) == len(pb)):
                    tan = []
                    for k in range(len(pa)):
                        a_t, b_t = ta[k], tb[k]
                        if a_t is None or b_t is None:
                            tan.append(None)
                        else:
                            tan.append([float(a_t[0]) + (float(b_t[0]) - float(a_t[0])) * u,
                                        float(a_t[1]) + (float(b_t[1]) - float(a_t[1])) * u])
                return pts, tan
        return base_pts, base_tan

    def mask_value(self, key: str, rel: int) -> float:
        """蒙版属性在片段内相对帧 rel 的值；无 mask_* 关键帧时回退静态字典。

        v0.7.22：蒙版关键帧复用 clip.kf，键名为 mask_x / mask_y / mask_w /
        mask_h / mask_feather / mask_rot，插值与 kf_ease 同口径。
        """
        m = self.mask or {}
        # v0.7.77 文字蒙版的字号存在 text_scale（与 mask 的 x/y 同一层），
        # 但关键帧键名统一叫 mask_scale，这里做一次映射
        if key == "scale":
            base = float(m.get("text_scale", 0.6) or 0.6)
            return self.kf_value("mask_scale", rel, base)
        default = {"x": 0.5, "y": 0.5, "w": 0.9, "h": 0.9,
                   "feather": 0.1, "rot": 0.0, "skew": 0.0,
                   "radius": 0.15,
                   "warp_arc": 0.0, "warp_wave": 0.0,
                   "warp_len": 2.0, "warp_persp": 0.0}.get(key, 0.0)
        base = float(m.get(key, default) or 0.0)
        return self.kf_value(f"mask_{key}", rel, base)

    # ---------- v0.7.78 LUT 类参数关键帧（字典值，阶梯保持） ----------
    # 四点曲线 / 三路色轮 / 七色 HSL / 色相饱和度曲线的参数是整份字典，
    # 中间没法「插值出一个新字典」，所以按剪映的做法：段内保持前一帧的值，
    # 段边界硬切（每段由引擎烘一张 LUT，各自 enable）。
    LUT_KF_PROPS = ("lut_curves", "lut_wheels", "lut_hsl7", "lut_huesat")

    def kf_dict_frames(self, prop: str) -> list[int]:
        """字典值关键帧的帧号（升序）"""
        return sorted({int(f) for f, _v in ((self.kf or {}).get(prop) or [])})

    def kf_dict_at(self, prop: str, rel: int) -> dict | None:
        """该帧生效的参数字典：取 <= rel 的最后一个关键帧；没有帧返回 None。"""
        pts = sorted(((int(f), v) for f, v in ((self.kf or {}).get(prop) or [])),
                     key=lambda p: p[0])
        if not pts:
            return None
        cur = pts[0][1]
        for f, v in pts:
            if f <= int(rel):
                cur = v
            else:
                break
        return dict(cur) if isinstance(cur, dict) else None

    def set_kf_dict(self, prop: str, rel: int, value: dict | None) -> None:
        """在 rel 打/改一个字典值关键帧（同帧覆盖），保持有序"""
        pts = list((self.kf or {}).get(prop) or [])
        v = dict(value) if value else {}
        for i, (f, _old) in enumerate(pts):
            if int(f) == int(rel):
                pts[i] = (int(rel), v)
                break
        else:
            pts.append((int(rel), v))
            pts.sort(key=lambda p: p[0])
        self.kf = {**(self.kf or {}), prop: pts}

    def set_kf(self, prop: str, rel: int, value: float) -> None:
        """在相对帧 rel 打/改一个关键帧（同帧则覆盖），保持列表有序"""
        pts = list((self.kf or {}).get(prop) or [])
        for i, (f, _v) in enumerate(pts):
            if f == rel:
                pts[i] = (rel, float(value))
                break
        else:
            pts.append((rel, float(value)))
            pts.sort(key=lambda p: p[0])
        self.kf = {**(self.kf or {}), prop: pts}

    def del_kf(self, prop: str, rel: int) -> bool:
        pts = list((self.kf or {}).get(prop) or [])
        for i, (f, _v) in enumerate(pts):
            if f == rel:
                pts.pop(i)
                self.kf = {**(self.kf or {}), prop: pts}
                return True
        return False


# 可打关键帧的属性 → (滑杆下限, 上限, 显示名)。bools 之类不进来。
KF_PROPS = {
    "x": (-960.0, 960.0, "位置 X"),
    "y": (-540.0, 540.0, "位置 Y"),
    "scale": (0.2, 3.0, "缩放"),
    "rot": (-180.0, 180.0, "旋转"),
    "opacity": (0.0, 1.0, "不透明度"),
    "gain": (-24.0, 24.0, "音量"),
    # v0.7.22 蒙版关键帧：沿用同一套 kf 容器，键名带 mask_ 前缀
    "mask_x": (0.0, 1.0, "蒙版中心 X"),
    "mask_y": (0.0, 1.0, "蒙版中心 Y"),
    "mask_w": (0.05, 1.0, "蒙版宽度"),
    "mask_h": (0.05, 1.0, "蒙版高度"),
    "mask_feather": (0.0, 0.5, "蒙版羽化"),
    "mask_rot": (-180.0, 180.0, "蒙版旋转"),
    # v0.7.64 调色关键帧：参数名与 Clip 字段同名，直接复用 _kf_expr / kf_value
    "brightness": (-100.0, 100.0, "亮度"),
    "contrast": (0.5, 1.5, "对比"),
    "saturation": (0.0, 2.0, "饱和"),
    "temp": (-100.0, 100.0, "色温"),
    "tint": (-100.0, 100.0, "色调"),
    "sharp": (0.0, 100.0, "锐化"),
    "gamma": (0.5, 2.0, "曝光"),
    "hue": (-180.0, 180.0, "色相"),
    "hsl_sat": (-100.0, 100.0, "彩度"),
    "hsl_light": (-100.0, 100.0, "明度"),
}


@dataclass
class Track:
    kind: str
    name: str
    tag: str
    clips: list[Clip] = field(default_factory=list)
    locked: bool = False
    hidden: bool = False        # 眼睛关掉：画面/字幕不参与合成，时间轴仍可编辑
    muted: bool = False         # 喇叭关掉：这条轨的声音不进成片
    height: int = 46            # 时间轴行高（v0.7.15 · 每轨独立，28–140）

    def sorted_clips(self) -> list[Clip]:
        self.clips.sort(key=lambda c: c.start)
        return self.clips


@dataclass
class Sequence:
    """v0.7.84 一条时间线（剪映的「时间线 / 序列」）。

    一个工程可以有多条时间线：同一批素材剪出不同版本，切换时互不干扰。
    `tracks` 里的轨道 + 片段是这条线的全部内容；入出点 / 标记点 / 场景切分
    也跟着线走（不同版本的分段本来就不同）。
    """
    name: str = "时间线 1"
    tracks: list[Track] = field(default_factory=list)
    mark_in: int = 0
    mark_out: int = 0
    markers: list[dict] = field(default_factory=list)
    scenes: list[int] = field(default_factory=list)


@dataclass
class Project:
    fps: int = FPS
    name: str = "未命名工程"
    tracks: list[Track] = field(default_factory=list)
    # v0.7.84 多时间线：`tracks` 永远是"当前激活那条线"的列表本体（同一对象），
    # 切换时用就地替换（tracks[:] = ...）保住对象身份，时间轴缓存的引用才不会失效。
    sequences: list[Sequence] = field(default_factory=list)
    seq_index: int = 0
    selection: list[int] = field(default_factory=list)
    # 入点 / 出点（P2）：0 表示未设 —— 入点默认 0，出点默认为工程结尾
    mark_in: int = 0
    mark_out: int = 0
    # 场景切分打点（P3 · AI 场景检测）：时间轴帧号列表，只画线不动片段
    scenes: list[int] = field(default_factory=list)
    # 手动标记点（P2 #21）：[{"frame": int, "name": str, "color": str}]，只画旗不动片段
    markers: list[dict] = field(default_factory=list)
    # 全局字幕样式（字体 / 字号 / 字色 / 描边 / 底距），空 dict = 用引擎默认值。
    # 存工程而不是存设置：同一套字体配不同片子，重开工程样式要跟着回来。
    caption: dict = field(default_factory=dict)
    # v0.7.24 预览代理规格：高度 360/540/720，CRF 低=更清晰但更大，高=更省
    proxy_height: int = 540
    proxy_crf: int = 26
    # v0.7.40 画布（工程级）：宽高 + 背景填充模式与颜色/模糊强度
    canvas_w: int = 1920
    canvas_h: int = 1080
    bg_fill: str = "black"          # black / color / blur
    bg_color: str = "#ffffff"       # bg_fill=color 时用
    bg_blur: float = BG_BLUR_DEFAULT
    # v0.7.40 工程主音量（dB）：所有轨道混完之后统一加减，-24~+12
    master_db: float = 0.0

    def canvas(self) -> tuple[int, int]:
        return canvas_of(self)

    def canvas_name(self) -> str:
        w, h = self.canvas()
        for name, pw, ph in CANVAS_PRESETS:
            if (pw, ph) == (w, h):
                return name
        return f"自定义 {w}×{h}"

    def track_by_tag(self, tag: str) -> Track:
        for t in self.tracks:
            if t.tag == tag:
                return t
        raise KeyError(tag)

    def find_track(self, tag: str) -> Track | None:
        """轨道可能被用户删掉（v0.4.1 起支持删轨）：查不到返回 None，不抛异常。
        写轨功能（插入素材 / 写字幕 / 去水词回包）必须先走这个再决定提示。"""
        for t in self.tracks:
            if t.tag == tag:
                return t
        return None

    def all_clips(self) -> list[Clip]:
        return [c for t in self.tracks for c in t.clips]

    def find_clip(self, cid: int) -> Clip | None:
        for t in self.tracks:
            for c in t.clips:
                if c.id == cid:
                    return c
        return None

    def track_of(self, clip: Clip) -> Track:
        for t in self.tracks:
            if clip in t.clips:
                return t
        raise KeyError(clip.id)

    @property
    def duration(self) -> int:
        return max([c.end for c in self.all_clips()] + [0])

    def span(self) -> tuple[int, int]:
        """入点到出点的导出区间（两端都夹在工程长度里，空工程给 0,0）"""
        total = self.duration
        a = max(0, min(int(self.mark_in or 0), total))
        b = max(0, min(int(self.mark_out or 0) or total, total))
        if b <= a:
            b = total
            a = min(a, b)
        return a, b

    def has_marks(self) -> bool:
        a, b = self.span()
        return a > 0 or b < self.duration

    # ---------------------------------------------------------------- v0.7.84 多时间线
    def cur_sequence(self) -> "Sequence | None":
        if 0 <= self.seq_index < len(self.sequences):
            return self.sequences[self.seq_index]
        return None

    def sync_sequence(self):
        """把当前的轨道引用 + 入出点 / 标记 / 场景写回所属时间线。

        幂等：切换、保存、新建前都可以随手调一次。老工程 `sequences` 为空时
        会自动补一条（把现有 tracks 收进去），不会丢内容。
        """
        if not self.sequences:
            self.sequences = [Sequence(name="时间线 1", tracks=self.tracks[:],
                                       mark_in=int(self.mark_in or 0),
                                       mark_out=int(self.mark_out or 0),
                                       markers=[dict(m) for m in (self.markers or [])],
                                       scenes=[int(f) for f in (self.scenes or [])])]
            self.seq_index = 0
            return
        i = max(0, min(int(self.seq_index or 0), len(self.sequences) - 1))
        self.seq_index = i
        s = self.sequences[i]
        # 永远存"列表副本"：Track 对象各序列本来就不共享，只有 list 需要断开，
        # 否则切走后原地编辑会把旧快照一起改掉。
        s.tracks = self.tracks[:]
        s.mark_in, s.mark_out = int(self.mark_in or 0), int(self.mark_out or 0)
        s.markers = [dict(m) for m in (self.markers or [])]
        s.scenes = [int(f) for f in (self.scenes or [])]

    def switch_sequence(self, i: int) -> bool:
        """切到第 i 条时间线。就地替换 tracks 内容，保住各组件手里的列表引用。"""
        if not self.sequences:
            self.sync_sequence()
        if not (0 <= i < len(self.sequences)) or i == self.seq_index:
            return False
        self.sync_sequence()
        s = self.sequences[i]
        self.tracks[:] = s.tracks
        self.mark_in, self.mark_out = int(s.mark_in or 0), int(s.mark_out or 0)
        self.markers = [dict(m) for m in (s.markers or [])]
        self.scenes = [int(f) for f in (s.scenes or [])]
        self.seq_index = i
        self.selection = []
        s.tracks = self.tracks            # 让当前序列与活数据是同一份列表
        return True

    def new_sequence(self, name: str = "", copy_current: bool = False) -> int:
        """新建一条空时间线（轨道名 / 高度照当前线，片段不复制），返回下标。

        `copy_current=True` 走「复制时间线」：整条线 deepcopy，片段 id 重新编号，
        免得两条线里的局部 id 撞在一起影响选中与查找。
        """
        import copy as _copy
        self.sync_sequence()
        if copy_current:
            tr = _copy.deepcopy(self.tracks)
            nid = 0
            for t in tr:
                for c in t.clips:
                    nid += 1
                    c.id = nid
        else:
            tr = [Track(kind=t.kind, name=t.name, tag=t.tag,
                        height=t.height)
                  for t in self.tracks]
        nm = name or f"时间线 {len(self.sequences) + 1}"
        seq = Sequence(name=nm, tracks=tr)
        if copy_current:
            # 剪映的「复制时间线」是整条线搬一份：入出点 / 标记 / 场景切分跟着走
            seq.mark_in, seq.mark_out = int(self.mark_in or 0), int(self.mark_out or 0)
            seq.markers = [dict(m) for m in (self.markers or [])]
            seq.scenes = [int(f) for f in (self.scenes or [])]
        self.sequences.append(seq)
        return len(self.sequences) - 1

    def delete_sequence(self, i: int) -> bool:
        """删一条时间线；只剩一条时拒绝（工程至少得有一条）。"""
        if len(self.sequences) <= 1 or not (0 <= i < len(self.sequences)):
            return False
        self.sync_sequence()
        self.sequences.pop(i)
        if i < self.seq_index:
            self.seq_index -= 1
        elif i == self.seq_index:
            self.seq_index = min(i, len(self.sequences) - 1)
            s = self.sequences[self.seq_index]
            self.tracks[:] = s.tracks
            self.mark_in, self.mark_out = int(s.mark_in or 0), int(s.mark_out or 0)
            self.markers = [dict(m) for m in (s.markers or [])]
            self.scenes = [int(f) for f in (s.scenes or [])]
            self.selection = []
            s.tracks = self.tracks
        return True

    def rename_sequence(self, i: int, name: str) -> bool:
        if not (0 <= i < len(self.sequences)):
            return False
        nm = str(name or "").strip()
        if not nm:
            return False
        self.sequences[i].name = nm
        return True


def empty_project(name: str = "未命名工程") -> Project:
    p = Project(name=name)
    p.tracks = [Track(tag=tag, name=name, kind=kind) for tag, name, kind in TRACK_DEFS]
    # v0.7.84：新工程自带一条时间线，后面新建的线才能跟上
    p.sequences = [Sequence(name="时间线 1", tracks=p.tracks)]
    p.seq_index = 0
    return p


# ---------------------------------------------------------------- 加 / 删轨道（P4）
# adjust = 调整层：不绑素材，整段对下方已合成画面统一施加调色 / LUT / 特效。
# 不放进默认 TRACK_DEFS，由「＋ 轨道 → 调整层」按需创建。
KIND_ORDER = ["caption", "adjust", "overlay", "video", "voice", "bgm"]
KIND_BASE = {"caption": "字幕", "overlay": "画中画", "video": "主视频",
             "voice": "人声", "bgm": "BGM", "adjust": "调整层"}
TAG_PREFIX = {"caption": "T", "overlay": "V", "video": "V", "voice": "A",
              "bgm": "A", "adjust": "V"}


def next_tag(project: Project, kind: str) -> str:
    """给新轨排号：同前缀的轨共用一个序列（V1/V2 → V3，A1/A2 → A3）"""
    pre = TAG_PREFIX.get(kind, "X")
    nums = []
    for t in project.tracks:
        if not t.tag.startswith(pre):
            continue
        tail = t.tag[len(pre):]
        if tail.isdigit():
            nums.append(int(tail))
    return f"{pre}{max(nums) + 1 if nums else 1}"


def insert_index(project: Project, kind: str) -> int:
    """新轨插哪：紧跟在同类最后一条之后；没有同类就按 KIND_ORDER 落到该段末尾"""
    idx = [i for i, t in enumerate(project.tracks) if t.kind == kind]
    if idx:
        return idx[-1] + 1
    order = KIND_ORDER.index(kind) if kind in KIND_ORDER else len(KIND_ORDER)
    for i, t in enumerate(project.tracks):
        if t.kind in KIND_ORDER and KIND_ORDER.index(t.kind) > order:
            return i
    return len(project.tracks)


def make_track(project: Project, kind: str) -> tuple[Track, int]:
    """造一条新轨并返回 (轨, 该插的下标)。只造不插，插入交给 AddTrack 命令。"""
    tag = next_tag(project, kind)
    same = len([t for t in project.tracks if t.kind == kind])
    name = KIND_BASE.get(kind, kind)
    if same:
        name = f"{name} {same + 1}"
    return Track(tag=tag, name=name, kind=kind), insert_index(project, kind)


def mock_project(count_per_track: int = 300, seed: int = 7) -> Project:
    """量级真实的假数据：每轨 count_per_track 段，用于压测 55fps 目标。"""
    rnd = random.Random(seed)
    p = empty_project("示例工程 · 第12集 · 粗剪")
    _id = 1
    names = {
        "caption": ["这瓜……哪来的？", "我从后院摘的，新鲜着呢", "你，怎么就能进到院子里", "门开着，我就进来了", "谁啊！"],
        "overlay": ["S12 黄瓜特写", "石凳 · 远景", "AI 生成 · 井台特写", "B02_院内_雨滴"],
        "video": ["S12_C01_院景_全景", "S12_C02_廊下_中景", "S12_C03_李景洲_特写",
                  "S12_C04_春桃_过肩", "S12_C05_收势_远景", "S12_C06_土墙_小全"],
        "voice": ["人声_C01", "人声_C02-C03", "人声_C04-C05", "人声_C06"],
        "bgm": ["BGM_古风_轻快_01", "BGM_院内_氛围", "BGM_尾段_收"],
    }
    for tag, tname, kind in TRACK_DEFS:
        tr = p.track_by_tag(tag)
        pool = names[kind]
        cur = rnd.randint(0, 25) * 25
        for i in range(count_per_track):
            if kind == "bgm":
                dur = rnd.randint(150, 400)
            elif kind == "voice":
                dur = rnd.randint(35, 130)
            elif kind == "caption":
                dur = rnd.randint(40, 90)
            else:
                dur = rnd.randint(45, 180)
            tr.clips.append(Clip(id=_id, name=f"{pool[i % len(pool)]}", start=cur,
                                 dur=dur, src_in=rnd.randint(0, 25) * 25, track=kind))
            _id += 1
            gap = rnd.choice([0, 0, 0, 5, 12, 25, 50]) if kind != "bgm" else rnd.choice([0, 0, 8])
            cur += dur + gap
    for t in p.tracks:
        t.clips.sort(key=lambda c: c.start)
    return p


_UI_FPS = FPS


def set_ui_fps(fps: int):
    """时间码显示的当前工程帧率；仅 UI 线程用，切换工程/切帧率时更新。"""
    global _UI_FPS
    _UI_FPS = max(1, int(fps or FPS))


def get_ui_fps() -> int:
    return int(_UI_FPS or FPS)


def fmt_tc(frames: int, fps: int | None = None) -> str:
    f = max(0, int(frames))
    fps = int(fps or _UI_FPS or FPS)
    s, ff = divmod(f, fps)
    m, ss = divmod(s, 60)
    h, mm = divmod(m, 60)
    return f"{h:02d}:{mm:02d}:{ss:02d}:{ff:02d}"


# ---- v0.7.13 手动标记点（P2 #21）----
MARKER_COLORS = ("#4E9BE8", "#F0B35A", "#6FD39A", "#BFA8FF", "#FF7A7A")


def marker_at(project: Project, frame: int, tol: int = 2) -> dict | None:
    """同一帧附近已有标记就返回它（避免叠出一堆同名旗子）"""
    for m in project.markers:
        if abs(int(m.get("frame", 0)) - int(frame)) <= tol:
            return m
    return None


def add_marker(project: Project, frame: int, name: str = "") -> dict:
    """在指定帧加一个标记；同一帧已有则直接返回旧的。颜色按顺序循环。"""
    old = marker_at(project, frame)
    if old is not None:
        return old
    n = len(project.markers) + 1
    if not name:
        used = {m.get("name") for m in project.markers}
        while f"标记 {n}" in used:
            n += 1
        name = f"标记 {n}"
    m = {"frame": max(0, int(frame)), "name": name,
         "color": MARKER_COLORS[len(project.markers) % len(MARKER_COLORS)]}
    project.markers.append(m)
    project.markers.sort(key=lambda x: int(x.get("frame", 0)))
    return m

