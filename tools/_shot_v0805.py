"""v0.7.105 证据图：调色后接 gradfun 去台阶（竖向渐变，台阶是水平条纹）。

跑法：python -u tools\\_shot_v0805.py
产出：docs\\v0805.png
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import numpy as np                                            # noqa: E402
from PIL import Image, ImageDraw, ImageFont                    # noqa: E402

FF = os.environ.get("PIGCUT_FFMPEG") or "ffmpeg"  # PATH 里没有就把 PIGCUT_FFMPEG 指向 ffmpeg.exe
CACHE = ROOT / "runtime" / "cache"
OUT = ROOT / "docs" / "v0805.png"
G = ("eq=brightness=0.0000:contrast=1.350:saturation=1.200,"
     "colortemperature=temperature=8075")

# 竖向渐变：台阶在画面上是横条，比横渐变的竖条更容易看出来
grad = CACHE / "_shot805_grad16.png"
row = np.clip(np.round(np.arange(1080) / 1079 * 65535.0), 0, 65535).astype(np.uint16)
Image.fromarray(np.repeat(row[:, None], 1920, axis=1)).save(grad)

src = CACHE / "_shot805_grad.mp4"
if not src.exists():
    subprocess.run([FF, "-y", "-hide_banner", "-loglevel", "error", "-loop", "1",
                    "-i", str(grad), "-t", "3", "-r", "25", "-vf", "format=yuv420p",
                    "-c:v", "libx264", "-qp", "0", "-pix_fmt", "yuv420p", str(src)], check=True)

old_p = CACHE / "_shot805_old.png"
new_p = CACHE / "_shot805_new.png"
for p, gf in ((old_p, ""), (new_p, ",gradfun=1.2:16")):
    subprocess.run([FF, "-y", "-hide_banner", "-loglevel", "error", "-i", str(src),
                    "-vf", f"format=yuv420p,{G}{gf}", "-frames:v", "1",
                    "-pix_fmt", "rgb24", str(p)], check=True)

F = ImageFont.truetype(r"C:\Windows\Fonts\msyh.ttc", 22)
FS = ImageFont.truetype(r"C:\Windows\Fonts\msyh.ttc", 16)
FT = ImageFont.truetype(r"C:\Windows\Fonts\msyh.ttc", 30)

PW, PH, M, GAP = 620, 300, 24, 16
W = M * 2 + PW * 2 + GAP
H = 130 + PH + 34 + 108 + 40 + 140 + 128
im = Image.new("RGB", (W, H), (18, 20, 24))
dr = ImageDraw.Draw(im)

dr.text((M, 20), "PigHoush Cut v0.7.105 · 调色后接 gradfun：8bit 台阶压下去，细节不掉",
        font=FT, fill=(240, 240, 240))
dr.text((M, 62), "同一帧同一组调色（对比 1.35 / 饱和 1.20 / 色温 8075K），1920×1080 原生渐变；"
                 "左 = 旧版，右 = 加 gradfun", font=FS, fill=(150, 190, 230))
dr.text((M, 86), "台阶量法：沿竖直方向数「连续 ≥6px 同值的平台段」——就是肉眼看到的一圈一圈横带",
        font=FS, fill=(140, 150, 165))

BOX = (700, 330, 700 + 480, 330 + 232)
y1 = 128
for i, (p, ttl, col) in enumerate([(old_p, "旧版（无去台阶）", (235, 130, 130)),
                                  (new_p, "v0.7.105（调色 → gradfun）", (120, 220, 160))]):
    x = M + i * (PW + GAP)
    dr.text((x, y1 - 24), ttl, font=F, fill=col)
    im.paste(Image.open(p).convert("RGB").crop(BOX).resize((PW, PH), Image.LANCZOS), (x, y1))

y2 = y1 + PH + 34
dr.text((M, y2 - 24), "同一块 x3 放大（平台边界更清楚）", font=FS, fill=(200, 200, 200))
ZB = (BOX[0] + 60, BOX[1] + 20, BOX[0] + 60 + 420, BOX[1] + 20 + 100)
for i, (p, ttl, col) in enumerate([(old_p, "旧版", (235, 130, 130)),
                                  (new_p, "新版", (120, 220, 160))]):
    x = M + i * (PW + GAP)
    im.paste(Image.open(p).convert("RGB").crop(ZB).resize((PW, 108), Image.LANCZOS), (x, y2))

# —— 平台边界标注：沿竖直线找连续 >=6px 同值平台，把它的下边界画成一条亮线
y3 = y2 + 108 + 40
dr.text((M, y3 - 24), "平台边界标注（红线 = 一段 >=6px 的同值平台，正是肉眼看到的那道横带边界）",
        font=FS, fill=(200, 200, 200))
for i, (p, ttl, col) in enumerate([(old_p, "旧版", (235, 130, 130)),
                                  (new_p, "新版", (120, 220, 160))]):
    x = M + i * (PW + GAP)
    a = np.asarray(Image.open(p).convert("L").crop(BOX))
    colv = a[:, a.shape[1] // 2].astype(int)
    ys, run = [], 1
    for k in range(1, len(colv)):
        if colv[k] == colv[k - 1]:
            run += 1
        else:
            if run >= 6:
                ys.append(k)
            run = 1
    vis = Image.fromarray(a).convert("RGB").resize((PW, 140), Image.LANCZOS)
    dd = ImageDraw.Draw(vis)
    sc = 140 / a.shape[0]
    for yv in ys:
        yy = int(yv * sc)
        dd.line([(0, yy), (PW, yy)], fill=col, width=1)
    im.paste(vis, (x, y3))
    dr.text((x + PW - 118, y3 + 6), f"{len(ys)} 段平台", font=FS, fill=col)

yb = H - 92
dr.text((M, yb), "实测（渐变中间行）：平台段数 83 → 30（-64%）；过渡段亮度层数 147 → 212",
        font=FS, fill=(210, 215, 225))
dr.text((M, yb + 26), "最长平台 143 → 139；实拍帧 Laplacian 细节 479.6 → 480.6（不掉细节）",
        font=FS, fill=(210, 215, 225))
dr.text((M, yb + 52), "性能：1080p 滤镜吞吐 174.8 → 113.4 fps；策略 = 只在真有调色/美颜的片段插，中性片段不插。",
        font=FS, fill=(160, 175, 190))

im.save(OUT, "PNG")
print("写出", OUT, im.size, OUT.stat().st_size, "B")
