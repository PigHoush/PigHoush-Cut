"""出 v0.7.109 证据图：docs\\v0.7.109.png。

素材全部来自 tools\\_audit_bloom_1208.py 的真渲帧（同一脚本先跑一遍）：
- V1 整帧：无泛光 / 有泛光
- 块上沿 40px 局部放大：看得见「溢」出来的光
- V2 透明卡片：alpha 保真、轮廓不糊
底栏写实测数字与审计结果。
"""
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(r"D:\PigHoush Tools\PigHoush Cut")
CACHE = ROOT / "runtime" / "cache" / "_audit_bloom"
OUT = ROOT / "docs" / "v0.7.109.png"

BG = (24, 26, 30)
CARD = (38, 41, 47)
FG = (236, 238, 242)
DIM = (150, 156, 166)
ACC = (255, 176, 96)

W, PAD, GAP = 1600, 28, 18
TILE_W = (W - PAD * 2 - GAP) // 2
TILE_H = int(TILE_W * 9 / 16)


def font(size, bold=False):
    for name in (("msyhbd.ttc" if bold else "msyh.ttc"), "simhei.ttf"):
        for base in (Path(r"C:\Windows\Fonts"), Path(r"C:\Windows\Fonts\zh")):
            p = base / name
            if p.exists():
                try:
                    return ImageFont.truetype(str(p), size)
                except OSError:
                    continue
    return ImageFont.load_default()


def label_tile(canvas, dr, x, y, img, title, sub=""):
    dr.rounded_rectangle([x, y, x + TILE_W, y + TILE_H + 44], 8, fill=CARD)
    canvas.paste(img, (x, y + 34))
    dr.text((x + 12, y + 8), title, font=font(18, True), fill=FG)
    if sub:
        tw = dr.textlength(title, font=font(18, True))
        dr.text((x + 12 + tw + 12, y + 9), sub, font=font(16), fill=DIM)


def main():
    need = ["v1_none_f10.png", "v1_bloom_f10.png",
            "card_none_f10.png", "card_bloom_f10.png"]
    for n in need:
        if not (CACHE / n).exists():
            sys.exit(f"缺 {n}，先跑 tools\\_audit_bloom_1208.py")

    v1n = Image.open(CACHE / "v1_none_f10.png").convert("RGB").resize((TILE_W, TILE_H), Image.LANCZOS)
    v1b = Image.open(CACHE / "v1_bloom_f10.png").convert("RGB").resize((TILE_W, TILE_H), Image.LANCZOS)
    c0 = Image.open(CACHE / "card_none_f10.png").convert("RGB").resize((TILE_W, TILE_H), Image.LANCZOS)
    c1 = Image.open(CACHE / "card_bloom_f10.png").convert("RGB").resize((TILE_W, TILE_H), Image.LANCZOS)

    # 块上沿 40px 局部：源坐标 1920×1080，裁 (560,280)-(1360,520) 再缩到 tile 宽
    def crop_edge(p):
        im = Image.open(CACHE / p).convert("RGB").crop((560, 280, 1360, 520))
        return im.resize((TILE_W, int(TILE_W * 240 / 800)), Image.LANCZOS)

    e0, e1 = crop_edge("v1_none_f10.png"), crop_edge("v1_bloom_f10.png")
    edge_h = e0.height

    H = 96 + (TILE_H + 44 + GAP) * 3 + 118

    canvas = Image.new("RGB", (W, H), BG)
    dr = ImageDraw.Draw(canvas)

    dr.text((PAD, 24), "v0.7.109 · 泛光（真 bloom）", font=font(34, True), fill=FG)
    dr.text((PAD, 68), "split → gblur(sigma 24) → blend=screen，在 RGB(gbrp) 里做；V2 叠层保留原 alpha，轮廓不糊",
            font=font(18), fill=DIM)

    y = 96
    label_tile(canvas, dr, PAD, y, v1n, "V1 原", "中心 252 / 外侧 40px 16 / 均值 40.6")
    label_tile(canvas, dr, PAD + TILE_W + GAP, y, v1b, "V1 泛光", "中心 252 / 外侧 40px 44 / 均值 55.7")
    y += TILE_H + 44 + GAP

    # 局部行占两格宽度，单图 + 单图并排
    label_tile(canvas, dr, PAD, y, e0, "块上沿局部 · 原", "块外 12px = 16")
    label_tile(canvas, dr, PAD + TILE_W + GAP, y, e1, "块上沿局部 · 泛光", "块外 12px = 87")
    y += TILE_H + 44 + GAP

    label_tile(canvas, dr, PAD, y, c0, "V2 透明卡 · 原", "角 16 / 下沿 246")
    label_tile(canvas, dr, PAD + TILE_W + GAP, y, c1, "V2 透明卡 · 泛光", "角 16 / 下沿 250 / 内部 252")
    y += TILE_H + 44 + GAP

    box = [PAD, y, W - PAD, y + 100]
    dr.rounded_rectangle(box, 8, fill=(30, 44, 34), outline=(90, 170, 110), width=2)
    lines = [
        ("审计 tools\\_audit_bloom_1208.py：PASS 18 / FAIL 0", font(20, True), (150, 226, 168)),
        ("背景 18 → 31 且 R=G=B（在 yuv 平面直接 screen 会整幅偏品红，已避开）· "
         "蒙版 / 调整层走门禁跳过，不留半条 pad 链", font(17), FG),
        ("V2：alpha 取原图（光晕被剪影裁掉，只内部提亮）—— 试过让 alpha 一起模糊，边缘先糊一圈，已放弃",
         font(17), ACC),
    ]
    ty = y + 14
    for txt, f, col in lines:
        dr.text((PAD + 18, ty), txt, font=f, fill=col)
        ty += 28

    canvas.save(OUT)
    print(f"{OUT}  {OUT.stat().st_size:,} B  {canvas.width}×{canvas.height}")


if __name__ == "__main__":
    main()
