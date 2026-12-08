from PIL import Image, ImageDraw, ImageFont

F = "C:/Windows/Fonts/msyh.ttc"
f_title = ImageFont.truetype(F, 24)
f_label = ImageFont.truetype(F, 15)
f_small = ImageFont.truetype(F, 12)

sky = Image.open("D:/WebUI工作流/PigHoush Cut/docs/tmp_sky.png")
pow_ = Image.open("D:/WebUI工作流/PigHoush Cut/docs/tmp_powder.png")

COL = 600
spots = [
    ("顶栏 · 品牌", (10, 6, 460, 50)),
    ("顶栏 · 右端（代理 / 队列 / 导出）", (1700, 4, 1914, 50)),
    ("右栏 · AI 助手卡", (1602, 330, 1910, 566)),
    ("时间轴 · 工具栏与轨道头", (0, 716, 300, 900)),
]

def h_of(box):
    return int((box[3] - box[1]) * COL / (box[2] - box[0]))

total_h = 100 + sum(24 + h_of(b) + 22 for _, b in spots)
canvas = Image.new("RGB", (COL * 2 + 54, total_h), (10, 14, 20))
d = ImageDraw.Draw(canvas)

d.text((20, 20), "A  天蓝 sky", font=f_title, fill=(110, 178, 255))
d.text((COL + 34, 20), "B  粉蓝 powder", font=f_title, fill=(176, 208, 255))
d.text((20, 56), "深底 + 高饱和天蓝强调色，选中/强调更跳", font=f_small, fill=(110, 122, 140))
d.text((COL + 34, 56), "深底 + 淡粉蓝强调色，整体更柔、更偏冷", font=f_small, fill=(110, 122, 140))

y = 100
for name, box in spots:
    d.text((20, y), name, font=f_label, fill=(138, 150, 168))
    d.text((COL + 34, y), name, font=f_label, fill=(138, 150, 168))
    y += 24
    rh = h_of(box)
    for i, img in enumerate((sky, pow_)):
        x = 20 + i * (COL + 14)
        canvas.paste(img.crop(box).resize((COL, rh), Image.LANCZOS), (x, y))
        d.rectangle([x, y, x + COL - 1, y + rh - 1], outline=(38, 50, 66))
    y += rh + 22

canvas.save("D:/WebUI工作流/PigHoush Cut/docs/theme_compare.png")
print(canvas.size)
