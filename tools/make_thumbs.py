"""生成本地假素材缩略图（U3 素材库用）。

真实导入接上后，`assets/thumbs/*.png` 会被 ffmpeg 抽帧结果替换；
这里先给栅格提供量级与观感一致占位图：128x72（16:9），深底 + 场景码 + 小标题。
"""
from __future__ import annotations

import math
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "assets" / "thumbs"
FONT = "C:/Windows/Fonts/msyh.ttc"

# (文件名, 场景码, 小标题, 主色, 类型)
ITEMS = [
    ("S12_C01_院景_全景", "S12_C01", "院落 · 全景", (52, 78, 112), "video"),
    ("S12_C02_廊下_中景", "S12_C02", "廊下 · 中景", (46, 70, 100), "video"),
    ("S12_C03_李景洲_特写", "S12_C03", "李景洲 · 特写", (62, 58, 96), "video"),
    ("S12_C04_春桃_过肩", "S12_C04", "春桃 · 过肩", (74, 62, 78), "video"),
    ("S12_C05_收势_远景", "S12_C05", "收势 · 远景", (42, 76, 96), "video"),
    ("S12_C06_土墙_小全", "S12_C06", "土墙 · 小全", (70, 64, 48), "video"),
    ("S11_C02_井台_近景", "S11_C02", "井台 · 近景", (40, 84, 90), "video"),
    ("S11_C05_院门_外景", "S11_C05", "院门 · 外景", (44, 66, 72), "video"),
    ("AI_井台特写", "AI_GEN", "AI 生成 · 井台", (58, 50, 104), "still"),
    ("黄瓜特写_道具", "PROP", "黄瓜 · 道具", (54, 92, 58), "still"),
    ("石凳_空镜", "EMPTY", "石凳 · 空镜", (76, 74, 66), "still"),
    ("人声_C01", "VO_C01", "人声 · 单人", (30, 74, 68), "audio"),
    ("人声_C02-C03", "VO_C02", "人声 · 对话", (30, 74, 68), "audio"),
    ("人声_C04-C05", "VO_C04", "人声 · 对话", (30, 74, 68), "audio"),
    ("人声_C06", "VO_C06", "人声 · 单人", (30, 74, 68), "audio"),
    ("BGM_古风_轻快_01", "BGM_01", "古风 · 轻快", (26, 62, 84), "audio"),
    ("BGM_院内_氛围", "BGM_02", "院内 · 氛围", (26, 62, 84), "audio"),
    ("BGM_尾段_收", "BGM_03", "尾段 · 收", (26, 62, 84), "audio"),
]

W, H = 128, 72


def grad(base, y):
    k = 0.55 + 0.75 * (y / H)          # 上暗下亮
    return tuple(min(255, int(c * k)) for c in base)


def make(path: Path, code: str, title: str, base, kind: str):
    im = Image.new("RGB", (W, H), (10, 14, 22))
    d = ImageDraw.Draw(im)
    for y in range(H):
        d.line([(0, y), (W, y)], fill=grad(base, y))
    # 对角光斑，让缩略图不至于死板
    for i in range(0, W, 2):
        pass
    if kind == "audio":
        # 波形柱
        for i in range(0, W - 8, 5):
            n = 6 + int(10 * abs(math.sin(i * 0.11 + len(title))))
            top = H // 2 - n // 2
            d.rectangle([i + 4, top, i + 7, top + n], fill=(120, 210, 200))
    else:
        # 底部压暗，让文字压得住
        tint = tuple(int(c * 0.32) for c in base)
        d.rectangle([0, H - 20, W, H], fill=tint)
    try:
        f_big = ImageFont.truetype(FONT, 14)
        f_sm = ImageFont.truetype(FONT, 9)
    except OSError:
        f_big = f_sm = ImageFont.load_default()
    d.text((7, 4), code, font=f_big, fill=(245, 250, 255))
    d.text((7, H - 16), title, font=f_sm, fill=(228, 238, 252))
    im.save(path, optimize=True)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    for name, code, title, base, kind in ITEMS:
        make(OUT / f"{name}.png", code, title, base, kind)
    print(f"thumbs ok · {len(ITEMS)} 张 → {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
