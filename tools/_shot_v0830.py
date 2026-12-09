r"""v0.8.3 证据图：多脸美颜（两张脸都处理 vs 原图）。

落盘 docs\v0830.png：左「原图」右「多脸美颜」，两张脸框用细线标出，底栏写实测像素差。
跑法见 tools\_smoke_v083_multiface.py 头部环境变量。
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("PIGCUT_NO_PROXY", "1")
os.environ.setdefault("PIGCUT_NO_CONFIRM", "1")
os.environ.setdefault("PIGCUT_NO_RECOVER", "1")
os.environ.setdefault("PIGCUT_THEME", "dark")
os.environ.setdefault("OPENCV_LOG_LEVEL", "ERROR")

from PySide6.QtWidgets import QApplication                              # noqa: E402

APP = QApplication.instance() or QApplication(sys.argv)

import numpy as np                                                      # noqa: E402
from PIL import Image, ImageDraw                                        # noqa: E402

sys.path.insert(0, str(ROOT / "tools"))
from app.engine import beautyface as bf                                 # noqa: E402
from app.engine.compositor import Compositor                            # noqa: E402
from app.model.project import Clip, empty_project                       # noqa: E402

CACHE = ROOT / "runtime" / "cache"
TWO = CACHE / "_mf083" / "two_face.mp4"
OUT = ROOT / "docs" / "v0830.png"


def mkc(**kw):
    p = empty_project()
    c = Clip(id="c1", name="t", start=0, dur=100, src=str(TWO), src_in=0)
    c.track = "video"
    c.beauty_smooth = 70.0
    c.beauty_whiten = 60.0
    c.beauty_rosy = 50.0
    for k, v in kw.items():
        setattr(c, k, v)
    p.find_track("V1").clips.append(c)
    return p, c


comp = Compositor(ROOT, CACHE, None)
pj, _ = mkc(beauty_smooth=0.0, beauty_whiten=0.0, beauty_rosy=0.0)
plain = CACHE / "_mf083_ev_plain.png"
comp.render_still_sync(pj, 20, plain, canvas=(640, 360), proxy=False, timeout=120)

pj, c = mkc()
beauty = CACHE / "_mf083_ev_face.png"
comp.render_still_sync(pj, 20, beauty, canvas=(640, 360), proxy=False, timeout=120)

plan = bf.plan(c, ROOT, 640.0, 360.0, 0, 100, 0.0, 25, TWO)
A = Image.open(plain).convert("RGB")
B = Image.open(beauty).convert("RGB")
a, b = np.asarray(A).astype(np.int16), np.asarray(B).astype(np.int16)
d = np.abs(a - b).sum(axis=2)

draw = ImageDraw.Draw(B)
boxes = []
if plan and not plan.get("skip"):
    import re
    for f in plan["faces"]:
        def first(expr, lo):
            for v in re.findall(r"(\d+\.\d+)", expr):
                if float(v) > lo:
                    return float(v)
            return 0.0
        x, y = first(f["x"], 10.0), first(f["y"], 5.0)
        boxes.append((x, y, x + f["cw"], y + f["ch"]))
        draw.rectangle([x, y, x + f["cw"] - 1, y + f["ch"] - 1], outline=(255, 210, 60), width=2)

left = right = bg = 0.0
if boxes:
    yy, xx = np.mgrid[0:d.shape[0], 0:d.shape[1]]
    def rr(box):
        return np.sqrt(((xx - (box[0] + box[2]) / 2) / max(1, (box[2] - box[0]) / 2)) ** 2 +
                       ((yy - (box[1] + box[3]) / 2) / max(1, (box[3] - box[1]) / 2)) ** 2)
    r0, r1 = rr(boxes[0]), rr(boxes[1])
    left = float(d[(r0 <= 0.7) & (r1 > 1.2)].mean())
    right = float(d[(r1 <= 0.7) & (r0 > 1.2)].mean())
    bg = float(d[(r0 > 1.35) & (r1 > 1.35)].mean())

W, H = A.size
BAR = 64
sheet = Image.new("RGB", (W * 2 + 24, H + BAR + 16), (24, 26, 30))
sheet.paste(A, (8, 8))
sheet.paste(B, (W + 16, 8))
dr = ImageDraw.Draw(sheet)
dr.text((8, H + 14), "原图（美颜 0）", fill=(200, 205, 215))
dr.text((W + 16, H + 14), "多脸美颜：两张脸各裁各叠（黄框=实际裁框）", fill=(200, 205, 215))
dr.text((8, H + 38), f"实测像素差：左脸 {left:.1f} / 右脸 {right:.1f} / 椭圆外背景 {bg:.1f}"
                     f"　faces={plan.get('count') if plan else 0}　v0.8.3", fill=(255, 210, 60))
OUT.parent.mkdir(parents=True, exist_ok=True)
sheet.save(OUT)
print(f"证据图 {OUT}  {OUT.stat().st_size} B  左 {left:.1f} 右 {right:.1f} 背景 {bg:.1f}")
sys.stdout.flush()
os._exit(0)
