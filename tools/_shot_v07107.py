"""v0.7.107 证据图：转场中点帧五联 + 特效四组对照，底栏带实测数字。"""
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(r"D:\PigHoush Tools\PigHoush Cut")
CACHE = ROOT / "runtime" / "cache" / "_audit_transfx"
OUT = ROOT / "docs" / "v0.7.107.png"
FONT = "C:/Windows/Fonts/msyh.ttc"

W = 1600
BG = (18, 20, 26)
FG = (232, 236, 244)
DIM = (150, 158, 172)
ACCENT = (108, 196, 255)

font_title = ImageFont.truetype(FONT, 30)
font_sub = ImageFont.truetype(FONT, 18)
font_label = ImageFont.truetype(FONT, 17)
font_small = ImageFont.truetype(FONT, 14)

canvas = Image.new("RGB", (W, 780), BG)
d = ImageDraw.Draw(canvas)

d.text((24, 20), "PigHoush Cut v0.7.107 · 转场 / 特效扩充", font=font_title, fill=FG)
d.text((24, 60), "转场 11 → 15 种，特效 11 → 15 种；下方均为真实渲帧（合成器 preview 出图，非截图）",
       font=font_sub, fill=DIM)

# ---- 第一排：转场中点帧 ----
TRANS = [
    ("tf_wipe_lr_f40.png", "擦除 · 左→右", "左半揭开，右半仍是旧段"),
    ("tf_circle_open_f40.png", "圆形扩散", "中心圆形揭开，四角仍旧"),
    ("tf_center_open_f40.png", "中心展开", "中心方框揭开，四角仍旧"),
    ("tf_diag_tl_f40.png", "斜擦 ↖→↘", "左上揭开，右下仍旧"),
    ("tf_diag_tr_f40.png", "斜擦 ↗→↙", "右上揭开，左下仍旧"),
]
TY = 100
TW, TH = 288, 162
for i, (fn, name, note) in enumerate(TRANS):
    x = 24 + i * (TW + 18)
    im = Image.open(CACHE / fn).convert("RGB").resize((TW, TH), Image.LANCZOS)
    canvas.paste(im, (x, TY))
    d.rectangle([x, TY, x + TW - 1, TY + TH - 1], outline=(60, 66, 78))
    d.text((x, TY + TH + 8), name, font=font_label, fill=FG)
    d.text((x, TY + TH + 30), note, font=font_small, fill=DIM)

# ---- 第二排：特效对照 ----
FX = [
    ("grain", "颗粒", "整帧差 5.6 · 相邻帧 8.5"),
    ("chroma", "色差", "R +3px / B −3px 错位"),
    ("mosaic", "马赛克", "24×24 块，整帧差 6.9"),
    ("oldfilm", "旧胶片", "褪色 + 噪点，整帧差 24.4"),
]
FY = 400
CW = 372
for i, (code, name, note) in enumerate(FX):
    x = 24 + i * (CW + 18)
    b = Image.open(CACHE / "fx_none_f30.png").convert("RGB").resize((176, 99), Image.LANCZOS)
    a = Image.open(CACHE / f"fx_{code}_f30.png").convert("RGB").resize((176, 99), Image.LANCZOS)
    canvas.paste(b, (x, FY))
    canvas.paste(a, (x + 180, FY))
    d.rectangle([x, FY, x + 176 - 1, FY + 99 - 1], outline=(60, 66, 78))
    d.rectangle([x + 180, FY, x + 356 - 1, FY + 99 - 1], outline=ACCENT)
    d.text((x, FY + 6), "原", font=font_small, fill=(0, 0, 0))
    d.text((x + 180, FY + 6), "开", font=font_small, fill=(0, 0, 0))
    d.text((x, FY + 108), name, font=font_label, fill=FG)
    d.text((x, FY + 130), note, font=font_small, fill=DIM)

d.line([24, 560, W - 24, 560], fill=(48, 52, 62))
d.text((24, 572), "审计：tools\\_audit_transfx_1208.py —— 转场两段各 50 帧、转场 20 帧重叠 30–50，"
                  "取 20 / 40 / 60 帧断言四角与中心归属；特效用 testsrc2，帧 30 开 / 32 关。",
       font=font_small, fill=DIM)
d.text((24, 596), "结果：转场 20 项 PASS，特效 11 项 PASS（含位移相关性与块内一致性），0 FAIL。",
       font=font_small, fill=(140, 220, 160))
d.text((24, 640), "转场常量：XFADE_CIRCLE / XFADE_CENTER / XFADE_DIAG_TL / XFADE_DIAG_TR     "
                  "特效：grain / chroma / mosaic / oldfilm", font=font_small, fill=DIM)
d.text((24, 700), "PigHoush Studio · 2026-12-08", font=font_small, fill=(110, 116, 128))

canvas.save(OUT)
print("saved", OUT, OUT.stat().st_size)
