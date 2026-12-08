"""花字 / 艺术字（v0.7.43，剪映「文字 → 花字」同口径）。

和贴纸同一套思路：本地用 Qt 把文字按模板画成透明 PNG，缓存进
`runtime/cache/wordart/`，工程里只存参数；时间轴上就是一条普通片段
（`Clip.sticker` 里 `kind = "wordart"`），位置 / 缩放 / 旋转 / 关键帧 /
混合模式全部复用现有变换管线。

与贴纸的区别只有两点：画布不是固定 512×512（按文字实测宽度出图），
以及填充支持渐变 / 多层描边 / 硬阴影 / 外发光。
"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path

# 模板键 → 中文名（顺序即面板里的排列顺序）
STYLES: dict[str, str] = {
    "solid": "实心",
    "pop": "描边",
    "outline": "空心",
    "shadow3d": "立体",
    "gold": "金色",
    "fire": "火焰",
    "ice": "冰蓝",
    "neon": "霓虹",
    "glass": "玻璃",
    "stripe": "双色",
}

WORDART_DEFAULT = {
    "kind": "wordart",
    "text": "花字",
    "style": "pop",
    "fill": "#FFD84D",          # 主色（渐变起点）
    "fill2": "#FF5A5A",         # 副色（渐变终点 / 双色下半）
    "stroke": "#111111",
    "stroke_w": 10,             # 以 120px 字号为基准
    "shadow": "#000000",
    "font": "Microsoft YaHei UI",
    "bold": True,
    "size": 120,                # 字号（像素）
    "line_gap": 1.15,           # v0.7.87 行距（相对字号）
    "align": "center",          # v0.7.87 多行对齐 left / center / right
}

MAX_LEN = 24
MAX_LINES = 3            # v0.7.87 多行上限
LINE_GAP_DEFAULT = 1.15  # 行距（相对字号）


def _hex_ok(s: str) -> bool:
    return len(s) == 7 and s.startswith("#")


def _norm(v: dict | None) -> dict:
    out = dict(WORDART_DEFAULT)
    for k, val in (v or {}).items():
        if k in out:
            out[k] = val
    raw = str(out.get("text") or "").replace("\r", "")
    lines = [ln.strip() for ln in raw.split("\n")][:MAX_LINES]     # v0.7.87 最多 3 行
    lines = [ln[:MAX_LEN] for ln in lines]
    while len(lines) > 1 and not lines[-1]:
        lines.pop()                                                # 去掉尾部空行
    txt = "\n".join(lines).strip("\n")
    out["text"] = txt or "花字"
    out.setdefault("line_gap", LINE_GAP_DEFAULT)
    out.setdefault("align", "center")
    if out["style"] not in STYLES:
        out["style"] = "pop"
    for key in ("fill", "fill2", "stroke", "shadow"):
        s = str(out.get(key) or "")
        if not _hex_ok(s):
            out[key] = WORDART_DEFAULT[key]
    try:
        out["stroke_w"] = max(0, min(30, int(out.get("stroke_w") or 0)))
        out["size"] = max(24, min(400, int(out.get("size") or 120)))
        out["line_gap"] = max(0.8, min(2.0, float(out.get("line_gap") or LINE_GAP_DEFAULT)))
    except (TypeError, ValueError):
        out["stroke_w"], out["size"], out["line_gap"] = 10, 120, LINE_GAP_DEFAULT
    if out["align"] not in ("left", "center", "right"):
        out["align"] = "center"
    out["bold"] = bool(out.get("bold", True))
    if not str(out.get("font") or "").strip():
        out["font"] = WORDART_DEFAULT["font"]
    return out


def cache_dir(root: Path) -> Path:
    d = Path(root) / "runtime" / "cache" / "wordart"
    d.mkdir(parents=True, exist_ok=True)
    return d


def key_of(spec: dict | None) -> str:
    s = _norm(spec)
    raw = "|".join(str(s[k]) for k in
                   ("text", "style", "fill", "fill2", "stroke", "stroke_w",
                    "shadow", "font", "bold", "size", "line_gap", "align"))
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def _color(hexv: str, alpha: int = 255):
    from PySide6.QtGui import QColor
    c = QColor(hexv)
    if not c.isValid():
        c = QColor("#FFD84D")
    c.setAlpha(alpha)
    return c


def _grad(rect, c1, c2, hard: bool = False):
    from PySide6.QtGui import QLinearGradient
    g = QLinearGradient(rect.topLeft(), rect.bottomLeft())
    if hard:
        g.setColorAt(0.0, c1)
        g.setColorAt(0.499, c1)
        g.setColorAt(0.5, c2)
        g.setColorAt(1.0, c2)
    else:
        g.setColorAt(0.0, c1)
        g.setColorAt(1.0, c2)
    return g


def _brush_for(style: str, rect, s: dict):
    from PySide6.QtGui import QBrush
    fill = _color(str(s["fill"]))
    fill2 = _color(str(s["fill2"]))
    if style == "gold":
        from PySide6.QtGui import QColor
        g = _grad(rect, QColor("#FFF6B0"), QColor("#B8730A"))
        g.setColorAt(0.45, QColor("#F2C230"))
        return QBrush(g)
    if style == "fire":
        from PySide6.QtGui import QColor
        g = _grad(rect, QColor("#FFE68A"), QColor("#D02A00"))
        g.setColorAt(0.5, QColor("#FF8A00"))
        return QBrush(g)
    if style == "ice":
        from PySide6.QtGui import QColor
        g = _grad(rect, QColor("#F2FBFF"), QColor("#1C6FD0"))
        g.setColorAt(0.5, QColor("#67C7FF"))
        return QBrush(g)
    if style == "stripe":
        return QBrush(_grad(rect, fill, fill2, hard=True))
    if style in ("neon", "glass"):
        return QBrush(fill)
    if style == "outline":
        return QBrush(_color(str(s["fill"]), 0))
    return QBrush(fill)


def _text_path(text: str, font):
    """返回 (path, bbox)，path 的 baseline 在 y=0。"""
    from PySide6.QtGui import QPainterPath
    p = QPainterPath()
    p.addText(0.0, 0.0, font, text)
    return p, p.boundingRect()


def _fm_advance(font, text: str) -> float:
    from PySide6.QtGui import QFontMetricsF
    return float(QFontMetricsF(font).horizontalAdvance(text))


def _lines_of(s: dict) -> list[str]:
    return [ln for ln in str(s["text"]).split("\n")] or [""]


def _layout(spec: dict):
    """按参数算出画布几何。返回 dict（font / path / bbox / pad / w / h / dx / dy / lines）。

    v0.7.87：支持最多 3 行 + 行距；`lines` 是 [(行文本, x 起点, baseline 的 y)]，
    x 起点按对齐（左 / 中 / 右）在"整段最宽行"的宽度内摆，保证多行不左歪右歪。
    """
    from PySide6.QtGui import QFont, QFontMetricsF, QPainterPath

    s = _norm(spec)
    f = QFont(str(s["font"]))
    f.setPixelSize(int(s["size"]))
    f.setBold(bool(s["bold"]))
    fm = QFontMetricsF(f)
    em = float(s["size"])
    sw = float(s["stroke_w"]) * em / 120.0          # 描边宽按字号等比

    texts = _lines_of(s)
    widths = [max(0.0, float(fm.horizontalAdvance(t))) for t in texts]
    max_w = max(widths) if widths else 0.0
    step = em * float(s["line_gap"])                # 行距按字号
    align = str(s["align"])

    lines: list[tuple[str, float, float]] = []
    path = QPainterPath()
    for i, t in enumerate(texts):
        if align == "left":
            x0 = 0.0
        elif align == "right":
            x0 = max_w - widths[i]
        else:
            x0 = (max_w - widths[i]) / 2.0
        y0 = i * step                               # baseline 递增（第 0 行在 y=0）
        lines.append((t, x0, y0))
        if t:
            path.addText(x0, y0, f, t)

    bbox = path.boundingRect()
    pad = int(em * 0.30 + sw * 1.4 + (em * 0.14 if s["style"] == "shadow3d" else 0))
    w = max(8, int(bbox.width()) + pad * 2)
    h = max(8, int(bbox.height()) + pad * 2)
    return {"s": s, "font": f, "path": path, "bbox": bbox, "em": em, "sw": sw,
            "pad": pad, "w": w, "h": h, "lines": lines,
            "dx": pad - bbox.left(), "dy": pad - bbox.top()}


def _prefix_path(g: dict, upto: str) -> tuple["object", "object"]:
    """v0.7.87：按字符（含换行）截到 upto 的 path + 该部分 bbox。

    每行的 x 起点与整段布局一致（居中行也是按整行宽居中），所以打字机
    从左到右推进时后面的字不会左右跳；换行算一个字符。
    """
    from PySide6.QtGui import QPainterPath

    lines = g["lines"]
    want = str(upto)
    path = QPainterPath()
    used = 0
    for li, (text, x0, y0) in enumerate(lines):
        if li:
            if used >= len(want):
                break
            used += 1                               # 吃掉换行符
        room = len(want) - used
        if room <= 0:
            break
        piece = text[:room]
        used += len(piece)
        if piece:
            path.addText(x0, y0, g["font"], piece)
    return path, path.boundingRect()


def _paint(p, path, s: dict, em: float, sw: float, body):
    """把一条字形 path 按模板画到已 translate 过原点的 painter 上。"""
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QColor, QPainterPath, QPen

    style = str(s["style"])
    stroke_col = _color(str(s["stroke"]))
    shadow_col = _color(str(s["shadow"]), 200)

    def stroke_path(width: float, col, offset=(0.0, 0.0)):
        q = QPainterPath(path)
        q.translate(offset[0], offset[1])
        pen = QPen(col, width)
        pen.setJoinStyle(Qt.RoundJoin)
        pen.setCapStyle(Qt.RoundCap)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        p.drawPath(q)

    def fill_path(brush, offset=(0.0, 0.0)):
        q = QPainterPath(path)
        q.translate(offset[0], offset[1])
        p.setPen(Qt.NoPen)
        p.setBrush(brush)
        p.drawPath(q)

    if style == "shadow3d":
        # 挤出：从右下往左上叠多层深色影子，最后一层盖填充
        step = max(1.5, em * 0.035)
        layers = 6
        for i in range(layers, 0, -1):
            k = i / layers
            col = QColor(_color(str(s["stroke"])))
            col.setAlphaF(0.55 + 0.45 * (1 - k))
            fill_path(col, (step * i, step * i))
    if style == "neon":
        glow = _color(str(s["fill"]))
        for mult, alpha in ((3.2, 46), (2.2, 70), (1.4, 100)):
            gc = QColor(glow)
            gc.setAlpha(alpha)
            stroke_path(sw * mult + em * 0.02, gc)
        fill_path(_brush_for(style, body, s))
    elif style == "outline":
        # 空心：只留一圈细描边，内部保持透明（宽度不乘 2，否则笔画间隙会被堵死）
        stroke_path(max(2.0, sw * 0.5), _color(str(s["fill"])))
    elif style == "glass":
        fill_path(_color(str(s["fill"]), 210))
        stroke_path(sw * 0.9, _color(str(s["stroke"]), 230))
        p.setPen(Qt.NoPen)
        p.setBrush(_color("#FFFFFF", 80))
        p.drawPath(path)
    else:
        if style in ("pop", "gold", "fire", "ice", "solid"):
            shadow = style in ("pop", "gold", "fire", "ice")
            if shadow:
                fill_path(shadow_col, (em * 0.055, em * 0.075))
            if sw > 0:
                stroke_path(sw * 2, stroke_col)
        fill_path(_brush_for(style, body, s))

    if style in ("pop", "gold", "fire", "ice") and sw <= 0:
        stroke_path(max(2.0, em * 0.02), stroke_col)


def _render_full(spec: dict) -> "QImage":
    """整行渲染到一张 ARGB 图（不落盘），供 render / render_chars 共用。"""
    from PySide6.QtCore import QRectF
    from PySide6.QtGui import QColor, QImage, QPainter

    g = _layout(spec)
    img = QImage(g["w"], g["h"], QImage.Format_ARGB32_Premultiplied)
    img.fill(QColor(0, 0, 0, 0))
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.setRenderHint(QPainter.TextAntialiasing, True)
    try:
        p.translate(g["dx"], g["dy"])
        _paint(p, g["path"], g["s"], g["em"], g["sw"], QRectF(g["bbox"]))
    finally:
        p.end()
    return img


def render(spec: dict | None, root: Path) -> Path:
    """按参数生成（或复用）一张透明 PNG，返回路径。宽度随文字长度变化。"""
    s = _norm(spec)
    d = cache_dir(root)
    out = d / f"{s['style']}_{key_of(s)}.png"
    if out.exists() and out.stat().st_size > 512:
        return out

    img = _render_full(s)
    tmp = out.with_suffix(".tmp.png")
    img.save(str(tmp), "PNG")
    os.replace(tmp, out)
    return out


# ---- v0.7.47 逐字（打字机）：把整行按字符切成同尺寸的叠层 ----
MAX_CHAR_LAYERS = 12     # 多于这么多个字就按字均分（一个字一层太吃输入数）


def char_layers(spec: dict | None) -> list[tuple[str, str]]:
    """把文字切成若干「层」：返回 [(层文字, 层 key)]，层数 ≤ MAX_CHAR_LAYERS。

    中文按单字切；英文按单字符切（近似打字机）。
    v0.7.87：多行时按「整行」切层（每层多显示一行），换行符不计入——单行行为不变。
    """
    s = _norm(spec)
    text = str(s["text"])
    if not text:
        return []
    if "\n" in text:
        out: list[tuple[str, str]] = []
        acc = ""
        for li, ln in enumerate(text.split("\n")):
            acc = ln if li == 0 else f"{acc}\n{ln}"
            out.append((acc, ln))
        return out
    step = 1
    if len(text) > MAX_CHAR_LAYERS:
        step = -(-len(text) // MAX_CHAR_LAYERS)     # 向上取整，每层几个字
    out: list[tuple[str, str]] = []
    for i in range(0, len(text), step):
        out.append((text[: i + step], text[i:i + step]))
    return out


def render_chars(spec: dict | None, root: Path) -> list[Path]:
    """逐字动画用：每层一张图。

    每张图都是整行画布的尺寸，只保留「到本层为止已出现」的那部分字形、
    其余透明 —— 这样缩放 / 位置 / 时间全部沿用整行的几何，层层叠上去就是
    从左往右一个个蹦出来的打字机效果。
    """
    s = _norm(spec)
    layers = char_layers(s)
    if not layers:
        return []
    g = _layout(s)
    d = cache_dir(root)
    base = key_of(s)
    outs: list[Path] = []
    for k, (upto, _piece) in enumerate(layers, start=1):
        out = d / f"char{k}_{s['style']}_{base}.png"
        if not (out.exists() and out.stat().st_size > 200):
            _write_prefix(g, s, upto, out)
        outs.append(out)
    return outs


def _write_prefix(g: dict, s: dict, upto: str, out: Path) -> None:
    """画「前 upto 个字符」这一层（v0.7.87 支持多行前缀）。"""
    from PySide6.QtCore import QRectF
    from PySide6.QtGui import QColor, QImage, QPainter

    path, _pb = _prefix_path(g, upto)

    img = QImage(g["w"], g["h"], QImage.Format_ARGB32_Premultiplied)
    img.fill(QColor(0, 0, 0, 0))
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.setRenderHint(QPainter.TextAntialiasing, True)
    try:
        p.translate(g["dx"], g["dy"])
        _paint(p, path, s, g["em"], g["sw"], QRectF(g["bbox"]))
    finally:
        p.end()
    tmp = out.with_suffix(".tmp.png")
    img.save(str(tmp), "PNG")
    os.replace(tmp, out)


# ---- v0.7.66 逐字缩放：每层只画自己那几个字，小图贴合字形，便于各自缩放 ----
def render_pieces(spec: dict | None, root: Path) -> list[tuple[Path, float, float, int, int]]:
    """逐字缩放用：每层一张「只含本层字形」的小图 + 它在整行画布里的中心点。

    返回 [(路径, cx, cy, w, h), ...]，cx/cy 是整行画布坐标（左上为 0），w/h 是小图尺寸。
    以小图自身为中心缩放，才不会把已经出现的字一起带着缩。
    """
    from PySide6.QtCore import QRectF
    from PySide6.QtGui import QColor, QImage, QPainter

    s = _norm(spec)
    if "\n" in str(s["text"]):
        return []                    # v0.7.87 多行不做逐字缩放，退回整段静态
    layers = char_layers(s)
    if not layers:
        return []
    g = _layout(s)
    text = str(s["text"])
    d = cache_dir(root)
    base = key_of(s)
    outs: list[tuple[Path, float, float]] = []
    prev = 0
    for k, (_upto, piece) in enumerate(layers, start=1):
        out = d / f"pz{k}_{s['style']}_{base}.png"
        x_off = float(_fm_advance(g["font"], text[:prev]))
        prev += len(piece)
        path_p, _bb = _text_path(piece, g["font"])
        path_p.translate(x_off, 0.0)
        bbox_p = path_p.boundingRect()
        if bbox_p.isEmpty():
            continue
        pad_p = int(g["em"] * 0.30 + g["sw"] * 1.4)
        pw = max(4, int(bbox_p.width()) + pad_p * 2)
        ph = max(4, int(bbox_p.height()) + pad_p * 2)
        if not (out.exists() and out.stat().st_size > 200):
            img = QImage(pw, ph, QImage.Format_ARGB32_Premultiplied)
            img.fill(QColor(0, 0, 0, 0))
            p = QPainter(img)
            p.setRenderHint(QPainter.Antialiasing, True)
            p.setRenderHint(QPainter.TextAntialiasing, True)
            try:
                p.translate(pad_p - bbox_p.left(), pad_p - bbox_p.top())
                _paint(p, path_p, s, g["em"], g["sw"], QRectF(g["bbox"]))
            finally:
                p.end()
            tmp = out.with_suffix(".tmp.png")
            img.save(str(tmp), "PNG")
            os.replace(tmp, out)
        # 该层在整行画布里的中心：整行左上平移 dx/dy，再加本层 bbox
        cx = g["dx"] + bbox_p.center().x()
        cy = g["dy"] + bbox_p.center().y()
        outs.append((out, float(cx), float(cy), pw, ph))
    return outs

