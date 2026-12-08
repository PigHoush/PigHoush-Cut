"""字幕轨（T1）→ ASS 字幕文件（U4 第二步）

为什么走 ASS 而不是 drawtext：ASS 由 libass 渲染，自带样式表、描边、阴影、
底部居中定位、自动换行、淡入淡出；drawtext 要一条条手算坐标和换行，中文长句
必翻车。导出阶段也能直接复用这份文件。

坐标语义：字幕以 `\\an2`（底部居中）为锚点，
    pos_x = 960 + clip.x  →  clip.x 正数向右
    pos_y = 1080 - 80 - clip.y  →  clip.y 正数向上（与检查器「Y 负值上移」互补）

样式：全局一份，存在 `project.caption`（字体族名 / 字号 / 字色 / 描边宽 / 描边色 /
加粗 / 底距），空 dict 时用下面的默认值（与 v0.5 之前写死的样子完全一致）。
"""
from __future__ import annotations

from pathlib import Path

CANVAS_W, CANVAS_H = 1920, 1080

# 默认字幕样式（1080p 下的常用值：雅黑 66px、白字、3px 黑边、2px 阴影）
STYLE_NAME = "Cut"
FONT_NAME = "Microsoft YaHei"
FONT_SIZE = 66
MARGIN_V = 80          # 底部留白（像素）
FADE_MS = 120          # 每条字幕的淡入淡出时长
OUTLINE_W = 3          # 描边宽度（1080p）
SHADOW_W = 2           # 阴影偏移（1080p）
FONT_COLOR = "#FFFFFF"
OUTLINE_COLOR = "#000000"

STYLE_DEFAULT = {
    "font": FONT_NAME,       # 字体族名（libass 按 fontsdir 里的字体内部族名匹配）
    "size": FONT_SIZE,       # 基准字号（1080p 下）
    "color": FONT_COLOR,     # #RRGGBB
    "outline": OUTLINE_W,    # 描边宽度（1080p），0 = 无描边
    "outline_color": OUTLINE_COLOR,
    "bold": 0,
    "margin": MARGIN_V,      # 底部留白（1080p）
}

_HEADER_TMPL = """[Script Info]
ScriptType: v4.00+
PlayResX: {w}
PlayResY: {h}
WrapStyle: 0
ScaledBorderAndShadow: yes
YCbCr Matrix: TV.709

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: {_name},{_name2},{size},{primary},&H000000FF,{outline_col},&H00000000,{bold},0,0,0,100,100,0,0,1,{outline},{shadow},2,40,40,{mv},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


def style_of(project) -> dict:
    """工程里的字幕样式 + 默认值兜底；脏数据（空串 / 负数）一律退回默认。"""
    raw = dict(getattr(project, "caption", None) or {})
    out = dict(STYLE_DEFAULT)
    for key, lo, hi in (("size", 8, 400), ("outline", 0, 40), ("margin", 0, 800),
                        ("bold", 0, 1)):
        if key in raw:
            try:
                out[key] = max(lo, min(hi, int(raw[key])))
            except (TypeError, ValueError):
                pass
    for key in ("font", "color", "outline_color"):
        if isinstance(raw.get(key), str) and raw[key].strip():
            out[key] = raw[key].strip()
    return out


def ass_color(hex_rgb: str, alpha: int = 0) -> str:
    """#RRGGBB → ASS 的 &HAABBGGRR（ASS 是 BGR 倒序 + 透明度前置）"""
    s = (hex_rgb or "").lstrip("#")
    if len(s) != 6:
        s = "FFFFFF"
    try:
        r, g, b = int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)
    except ValueError:
        r = g = b = 255
    return f"&H{max(0, min(255, int(alpha))):02X}{b:02X}{g:02X}{r:02X}"


def ts(frames: float, fps: int = 25) -> str:
    """帧号 → ASS 时间戳 H:MM:SS.cc（centisecond）"""
    cs = max(0, int(round(frames * 100 / fps)))
    s, c = divmod(cs, 100)
    m, s = divmod(s, 60)
    h, m = divmod(m, 60)
    return f"{h}:{m:02d}:{s:02d}.{c:02d}"


def escape(text: str) -> str:
    """ASS 正文转义：花括号是标签区，反斜杠是标签引导符，换行要写成 \\N"""
    out = (text or "").replace("\\", r"\\").replace("{", r"\{").replace("}", r"\}")
    return out.replace("\r\n", r"\N").replace("\n", r"\N").replace("\r", r"\N")


def caption_clips(project) -> list:
    """可见字幕轨上的片段。轨道头「眼睛」关掉的（track.hidden）不进成片也不进 SRT。"""
    return [c for t in project.tracks
            if t.kind == "caption" and not getattr(t, "hidden", False)
            for c in t.clips]


def _canvas_of(canvas) -> tuple[int, int]:
    """导出可选非 1080p 画布：字幕的 PlayRes / 字号 / 边距都按画布等比缩放"""
    return tuple(canvas) if canvas else (CANVAS_W, CANVAS_H)


def _scale_of(w: int, h: int) -> float:
    """字幕缩放系数。

    横屏按高度等比（1080p=1.0）；竖屏/方形若也按高度放大，一行字会顶满整幅宽
    （1080×1920 会到 117px、约 1500px 宽），所以再按宽度收一档（1080 竖屏约 0.9 → 59px）。
    """
    k = h / CANVAS_H
    if w < h * 1.2:
        k = min(k, (w / CANVAS_W) * 1.6)
    return k


def dialogue_line(clip, fps: int = 25, canvas=None, style=None) -> str | None:
    """一个字幕片段 → 一行 Dialogue。空文本返回 None。

    clip.text 是手动文字片段的单条样式（字号 / 字色 / 描边色 / 对齐），
    为空则整条用全局字幕样式 —— 自动字幕走的就是这条路径。
    """
    text = (clip.name or "").strip()
    if not text:
        return None
    st = style or STYLE_DEFAULT
    tx = dict(getattr(clip, "text", None) or {})
    w, h = _canvas_of(canvas)
    k = _scale_of(w, h)
    # 单条字号优先（按画布缩放），否则全局字号 × 片段缩放
    raw_size = tx.get("size")
    try:
        base_size = int(round(float(raw_size) * k)) if raw_size else \
            int(round(int(st["size"]) * k))
    except (TypeError, ValueError):
        base_size = int(round(int(st["size"]) * k))
    size = max(8, int(round((base_size) * max(0.05, clip.scale))))
    al = str(tx.get("align") or "center")
    an = {"left": 1, "center": 2, "right": 3}.get(al, 2)
    if an == 1:
        px = int(0 + 80 * k + clip.x * k)
    elif an == 3:
        px = int(w - 80 * k + clip.x * k)
    else:
        px = int(w // 2 + clip.x * k)
    py = int(h - int(st["margin"]) * k - clip.y * k)

    tags = [f"\\an{an}"]
    anim = str(tx.get("anim") or "fade")
    if anim == "up":
        tags.append(f"\\move({px},{py + int(38 * k)},{px},{py},0,260)")
    else:
        tags.append(f"\\pos({px},{py})")
    if abs(size - base_size) > 1:
        tags.append(f"\\fs{size}")
    # v0.7.4 单条字幕样式：字体 / 粗斜下划线 / 阴影 / 字间距
    fn = str(tx.get("font") or "").strip()
    if fn:
        tags.append(f"\\fn{fn}")
    if tx.get("bold"):
        tags.append("\\b1")
    if tx.get("italic"):
        tags.append("\\i1")
    if tx.get("underline"):
        tags.append("\\u1")
    col = str(tx.get("color") or "").strip()
    if len(col.lstrip("#")) == 6:
        tags.append(f"\\c{ass_color(col)}")
    ocol = str(tx.get("outline_color") or "").strip()
    if len(ocol.lstrip("#")) == 6:
        tags.append(f"\\3c{ass_color(ocol)}")
    try:
        if "outline" in tx:                      # 0 也要下发：显式关掉描边
            ow = max(0, int(tx.get("outline") or 0))
            tags.append(f"\\bord{int(round(ow * k))}")
        elif st.get("outline"):
            pass                                  # 没写就不覆盖全局
    except (TypeError, ValueError):
        pass
    if "shadow" in tx:
        try:
            sh = max(0, int(tx.get("shadow") or 0))
            tags.append(f"\\shad{int(round(sh * k))}")
        except (TypeError, ValueError):
            pass
    if "spacing" in tx:
        try:
            sp = int(tx.get("spacing") or 0)
            tags.append(f"\\fsp{int(round(sp * k))}")
        except (TypeError, ValueError):
            pass
    if clip.opacity < 0.999:
        aa = int(round(255 * max(0.0, min(1.0, 1.0 - clip.opacity))))
        tags.append(f"\\alpha&H{aa:02X}&")
    if FADE_MS > 0 and anim != "pop":
        tags.append(f"\\fad({FADE_MS},{FADE_MS})")
    # 入场动效：pop 从 0 弹到 100，up 由下方 38px 上浮；两者都带淡入
    if anim == "pop":
        tags += ["\\fscx0", "\\fscy0", "\\fad(80,180)",
                 "\\t(0,180,\\fscx100\\fscy100)"]
    elif anim == "up":
        tags.append("\\fad(160,80)")
    # 逐字高亮：\kf 让每个字依次扫过；\2c 是未读部分的颜色
    karaoke = bool(tx.get("karaoke"))
    body = escape(text)
    if karaoke:
        hl = str(tx.get("hl_color") or "#FFD400")
        tags.append(f"\\2c{ass_color(hl)}")
        total = max(1, int(round(clip.dur * 100 / max(1, fps))))
        chars = [ch for ch in (clip.name or "") if ch not in "\r\n"]
        per = max(1, total // max(1, len(chars)))
        parts = []
        for ch in (clip.name or ""):
            if ch in "\r\n":
                parts.append(r"\N")
            else:
                parts.append(f"{{\\kf{per}}}" + escape(ch))
        body = "".join(parts)

    return (f"Dialogue: 0,{ts(clip.start, fps)},{ts(clip.end, fps)},"
            f"{STYLE_NAME},,0,0,0,,{{{''.join(tags)}}}{body}")


def ass_text(project, canvas=None, fps: int | None = None) -> str:
    st = style_of(project)
    w, h = _canvas_of(canvas)
    k = _scale_of(w, h)
    header = _HEADER_TMPL.format(
        w=w, h=h, _name=STYLE_NAME, _name2=st["font"],
        size=int(round(int(st["size"]) * k)),
        primary=ass_color(st["color"]),
        outline_col=ass_color(st["outline_color"]),
        bold=int(st["bold"]),
        outline=max(0, int(round(int(st["outline"]) * k))),
        shadow=max(0, int(round(SHADOW_W * k))),
        mv=int(round(int(st["margin"]) * k)))
    fps = int(fps or getattr(project, "fps", 25) or 25)
    lines = [ln for ln in (dialogue_line(c, fps=fps, canvas=canvas, style=st)
                           for c in caption_clips(project)) if ln]
    if not lines:
        return ""
    return header + "\n".join(lines) + "\n"


def write_ass(project, path: Path, canvas=None, fps: int | None = None) -> Path | None:
    """写 ASS 文件。没有字幕则返回 None（调用方好判断要不要挂 ass 滤镜）。
    canvas=(w,h) 时按画布重构 PlayRes 与字号，竖屏 / 720p 导出字幕比例才对。"""
    if not project_has_caption(project):
        return None
    body = ass_text(project, canvas=canvas, fps=fps)
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(body, encoding="utf-8")   # 无 BOM，libass 直接识别
    return Path(path)


def project_has_caption(project) -> bool:
    return any((c.name or "").strip() for c in caption_clips(project))


def srt_stamp(frames: float, fps: int = 25) -> str:
    """帧号 → SRT 时间戳 HH:MM:SS,mmm"""
    ms = max(0, int(round(frames / fps * 1000)))
    h, ms = divmod(ms, 3600 * 1000)
    m, ms = divmod(ms, 60 * 1000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def srt_text(project, window: tuple[int, int] | None = None, fps: int | None = None) -> str:
    """导出外挂字幕（剪映面板的"同时导出字幕文件"）。纯文本，不带样式。

    window=(t0,t1) 时跟着成片裁：时间戳从 0 起，超出窗口的片段截断而不是丢掉
    （半句被裁总比整句消失好解释）。"""
    fps = int(fps or getattr(project, "fps", 25) or 25)
    t0, t1 = (max(0, int(window[0])), int(window[1])) if window else (0, None)
    blocks, n = [], 0
    for c in caption_clips(project):
        text = (c.name or "").strip()
        if not text:
            continue
        a, b = int(c.start), int(c.end)
        if t1 is not None:
            a, b = max(a, t0), min(b, t1)
        if b <= a:
            continue
        n += 1
        blocks.append(f"{n}\n{srt_stamp(a - t0, fps)} --> {srt_stamp(b - t0, fps)}\n{text}\n")
    return "\n".join(blocks)


def write_srt(project, path: Path, window: tuple[int, int] | None = None, fps: int | None = None) -> Path | None:
    """写 SRT。没有字幕返回 None，调用方不用建空文件。"""
    body = srt_text(project, window=window, fps=fps)
    if not body.strip():
        return None
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(body, encoding="utf-8")
    return Path(path)


def ff_path_filter(arg_path: Path) -> str:
    """filter 图里的路径转义：Windows 盘符冒号要写成 \\: ，反斜杠转正斜杠。"""
    s = str(arg_path).replace("\\", "/")
    return s.replace(":", "\\:").replace("'", "\\'")
