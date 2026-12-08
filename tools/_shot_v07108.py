"""v0.7.108 证据图：故障抖动 / 缩放两档转场帧 + 扫描线 / 光晕对照，底栏带实测数字。"""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(r"D:\PigHoush Tools\PigHoush Cut")
CACHE = ROOT / "runtime" / "cache" / "_audit_transfx2"
OUT = ROOT / "docs" / "v0.7.108.png"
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

canvas = Image.new("RGB", (W, 788), BG)
d = ImageDraw.Draw(canvas)

d.text((24, 20), "PigHoush Cut v0.7.108 · 转场 / 特效扩充（第二批）",
       font=font_title, fill=FG)
d.text((24, 60), "转场 15 → 18 种，特效 15 → 17 种；下方均为真实渲帧（合成器 preview 出图，非截图）",
       font=font_sub, fill=DIM)

# ---- 第一排：转场窗内帧（三列） ----
TRANS = [
    ("tf_glitch_f40.png", "故障抖动", "RGB 错位 ±9px + 逐帧噪点，前 45% 做 alpha 揭幕"),
    ("tf_zoom_soft_f31.png", "缩放 · 轻推", "新段开头 20 帧从 1.20 收到 1.00"),
    ("tf_zoom_punch_f31.png", "缩放 · 冲击", "新段开头 20 帧从 1.75 收到 1.00"),
]
TY = 104
TW, TH = 500, 281
for i, (fn, name, note) in enumerate(TRANS):
    x = 24 + i * (TW + 24)
    im = Image.open(CACHE / fn).convert("RGB").resize((TW, TH), Image.LANCZOS)
    canvas.paste(im, (x, TY))
    d.rectangle([x, TY, x + TW - 1, TY + TH - 1], outline=(60, 66, 78))
    d.text((x, TY + TH + 8), name, font=font_label, fill=FG)
    d.text((x, TY + TH + 30), note, font=font_small, fill=DIM)

# ---- 第二排：特效对照（原 / 开） ----
FX = [
    ("scanline", "扫描线", "每 4 行压 1 行，行均值 84 / 124"),
    ("softglow", "光晕", "扩散近似，拉普拉斯 2.54 → 0.48"),
]
FY = 452
CW = 372
for i, (code, name, note) in enumerate(FX):
    x = 24 + i * (CW + 24)
    b = Image.open(CACHE / "fx_none_f30.png").convert("RGB").resize((176, 99), Image.LANCZOS)
    a = Image.open(CACHE / f"fx_{code}_f30.png").convert("RGB").resize((176, 99), Image.LANCZOS)
    canvas.paste(b, (x, FY))
    canvas.paste(a, (x + 180, FY))
    d.rectangle([x, FY, x + 176 - 1, FY + 99 - 1], outline=(60, 66, 78))
    d.rectangle([x + 180, FY, x + 356 - 1, FY + 99 - 1], outline=ACCENT)
    for xx, tag in ((x, "原"), (x + 180, "开")):
        d.rectangle([xx + 2, FY + 4, xx + 30, FY + 24], fill=(12, 14, 18))
        d.text((xx + 8, FY + 6), tag, font=font_small, fill=(240, 240, 240))
    d.text((x, FY + 108), name, font=font_label, fill=FG)
    d.text((x, FY + 130), note, font=font_small, fill=DIM)

d.text((24 + 2 * (CW + 24), FY + 92), "为什么「光晕」不是真 bloom",
       font=font_label, fill=FG)
for k, line in enumerate([
    "本机 ffmpeg 9.0.2 没有 glow / bloom 滤镜，",
    "FX_CHAINS 又是线性链，拆不出 split → screen 双路；",
    "所以走 gblur + 提亮降对比的扩散近似，观感是柔光晕开、不是高光溢出。",
]):
    d.text((24 + 2 * (CW + 24), FY + 118 + k * 19), line, font=font_small, fill=DIM)

d.line([24, 626, W - 24, 626], fill=(48, 52, 62))
d.text((24, 638), "审计：tools\\_audit_transfx2_1208.py —— 两段各 50 帧、转场 20 帧重叠 30–50；"
                  "缩放量竖条边界（帧 31/45 对帧 60 反推 k），抖动量彩条边界通道位移；特效用 testsrc2 帧 30。",
       font=font_small, fill=DIM)
d.text((24, 662), "结果：缩放 8 项、抖动 4 项、特效 4 项，共 16 项 PASS / 0 FAIL。",
       font=font_small, fill=(140, 220, 160))
d.text((24, 706), "转场常量：XFADE_GLITCH / XFADE_ZOOM_SOFT / XFADE_ZOOM_PUNCH     "
                  "特效：scanline / softglow", font=font_small, fill=DIM)
d.text((24, 746), "PigHoush Studio · 2026-12-08", font=font_small, fill=(110, 116, 128))

canvas.save(OUT)
print("saved", OUT, OUT.stat().st_size)
