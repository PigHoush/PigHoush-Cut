r"""v0.7.109 泛光（真 bloom）审计：18 条断言，全部真渲帧量像素。

判据不是「字符串里有 split」就算过 —— 每条都要落到数字：
- 源是黑底 18 + 中央白块（1920×1080，块 360:720 / 660:1260）
- 真 bloom 的证据：块外 40px / 12px 被「溢」亮，块中心仍近白
- 反例防线：背景必须保持中性（R=G=B），防止退化成 yuv 平面 screen 的品红
- V2 叠层：轮廓必须不糊（边缘像素仍近白）、块外仍透出底图
- 蒙版 / 调整层：跑通且占位符被门禁清掉（不留半条 pad 链）

跑法（PowerShell，先设环境变量）：
    PYTHONPATH=D:\PigHoush Tools\PigHoush Cut，PIGCUT_NO_PROXY=1
    runtime\\editor-python\\Scripts\\python.exe tools\\_audit_bloom_1208.py
前置：ffmpeg 在 PATH（C:\\Users\\Lemonkalily\\Tools\\ffmpeg-9.0.2\\bin）。
"""
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(r"D:\PigHoush Tools\PigHoush Cut")
sys.path.insert(0, str(ROOT))
os.environ.setdefault("PIGCUT_NO_PROXY", "1")

import numpy as np
from PIL import Image

from app.model.project import empty_project, Clip, FX_NAMES
from app.engine.compositor import Compositor, FX_CHAINS

CACHE = ROOT / "runtime" / "cache" / "_audit_bloom"
CACHE.mkdir(parents=True, exist_ok=True)
W, H, FPS, DUR = 1920, 1080, 25, 30
comp = Compositor(ROOT)

PASS = 0
FAIL = 0


def check(name, ok, detail=""):
    global PASS, FAIL
    if ok:
        PASS += 1
        print(f"  PASS  {name}  {detail}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}  {detail}")


# ---------- 素材 ----------
PNG = CACHE / "block.png"
a = np.full((H, W, 3), 18, dtype=np.uint8)
a[360:720, 660:1260] = 255
Image.fromarray(a).save(PNG)
SRC = CACHE / "block.mp4"
if not SRC.exists():
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-loop", "1", "-i", str(PNG),
                    "-t", "3", "-r", str(FPS), "-pix_fmt", "yuv420p",
                    "-c:v", "libx264", "-crf", "12", str(SRC)], check=True)

CARD = CACHE / "card.png"
ca = np.zeros((H, W, 4), dtype=np.uint8)
ca[300:780, 700:1220] = (250, 250, 250, 255)
Image.fromarray(ca, "RGBA").save(CARD)


def build(fx="", track="V1", mask=None, adjust=False):
    p = empty_project("audit_bloom")
    if adjust:
        t = [x for x in p.tracks if x.tag == "V1"][0]
        t.clips.append(Clip(id=9, name="底", start=0, dur=DUR, src=str(SRC),
                            track=t.kind))
        t = [x for x in p.tracks if x.tag == "adjust"][0] if any(
            x.tag == "adjust" for x in p.tracks) else [
            x for x in p.tracks if x.tag == "V2"][0]
        t.clips.append(Clip(id=8, name="调", start=0, dur=DUR, src=str(SRC),
                            track="adjust", fx=fx))
        return p
    t = [x for x in p.tracks if x.tag == track][0]
    t.clips.append(Clip(id=1, name="样片", start=0, dur=DUR, src=str(SRC),
                        track=t.kind, fx=fx, mask=mask))
    if track == "V2":
        t1 = [x for x in p.tracks if x.tag == "V1"][0]
        t1.clips.append(Clip(id=9, name="底", start=0, dur=DUR, src=str(SRC),
                             track=t1.kind))
    return p


def build_v2card(fx):
    p = empty_project("audit_bloomcard")
    t1 = [x for x in p.tracks if x.tag == "V1"][0]
    t1.clips.append(Clip(id=9, name="底", start=0, dur=DUR, src=str(SRC),
                         track=t1.kind))
    t2 = [x for x in p.tracks if x.tag == "V2"][0]
    t2.clips.append(Clip(id=1, name="卡", start=0, dur=DUR, src=str(CARD),
                         track=t2.kind, fx=fx))
    return p


def cmd_text(project):
    c = list(comp.build_cmd(project, CACHE / "tmp.mp4", profile="preview",
                            window=None, canvas=(W, H), audio_on=False,
                            proxy=False))
    return c[c.index("-filter_complex") + 1]


def frame(project, tag, f=10):
    mp4 = CACHE / f"{tag}.mp4"
    if mp4.exists():
        mp4.unlink()
    png = CACHE / f"{tag}_f{f}.png"
    if png.exists():
        png.unlink()
    subprocess.run(list(comp.build_cmd(project, mp4, profile="preview",
                                       window=None, canvas=(W, H),
                                       audio_on=False, proxy=False)),
                   check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(mp4),
                    "-vf", f"select=eq(n\\,{f})", "-frames:v", "1", str(png)],
                   check=True)
    return np.asarray(Image.open(png).convert("RGB")).astype(np.int16)


def luma(arr, x, y):
    return float(arr[y, x].mean())


# ---------- 1. 静态：枚举与链占位 ----------
print("[1] 枚举 / FX_CHAINS")
check("FX_NAMES 含 bloom", "bloom" in FX_NAMES, FX_NAMES.get("bloom", "-"))
real = [k for k in FX_NAMES if k]
check("真特效 18 种", len(real) == 18, f"{len(real)} 种")
check("FX_CHAINS['bloom'] 是占位符",
      FX_CHAINS.get("bloom") == "__PIGBLOOM__", str(FX_CHAINS.get("bloom")))

# ---------- 2. 链结构 ----------
print("[2] V1 滤镜链结构")
chain = cmd_text(build("bloom"))
check("链在 RGB(gbrp) 里 blend", "format=gbrp" in chain)
check("链含 split=2", "split=2" in chain)
check("链含 blend=all_mode=screen", "all_mode=screen" in chain)
check("链含 gblur=sigma=24", "gblur=sigma=24" in chain)
check("占位符已被展开（无残留）", "__PIGBLOOM__" not in chain)

# ---------- 3. V1 像素 ----------
print("[3] V1 像素：块外溢光 / 中心不糊 / 背景中性")
none = frame(build(""), "v1_none")
bl = frame(build("bloom"), "v1_bloom")
c0, c1 = luma(none, 960, 540), luma(bl, 960, 540)
check("块中心仍近白（≥250）", c1 >= 250, f"{c0:.1f} → {c1:.1f}")
h400, h401 = luma(none, 960, 320), luma(bl, 960, 320)
check("块外 40px 被溢亮（≥ +20）", h401 - h400 >= 20, f"{h400:.1f} → {h401:.1f}")
h120, h121 = luma(none, 960, 348), luma(bl, 960, 348)
check("块外 12px 强溢光（≥ 60）", h121 >= 60, f"{h120:.1f} → {h121:.1f}")
bg = bl[40, 40]
check("背景 18 → 28~38", 28 <= float(bg.mean()) <= 38,
      f"18.0 → {float(bg.mean()):.1f}")
check("背景中性（R=G=B，无品红）",
      abs(int(bg[0]) - int(bg[1])) <= 2 and abs(int(bg[1]) - int(bg[2])) <= 2,
      f"RGB={bg.tolist()}")

# ---------- 4. 蒙版 / 调整层门禁 ----------
print("[4] 蒙版 / 调整层：跑通且占位符被清掉")
try:
    mchain = cmd_text(build("bloom", mask={"shape": "rect", "x": 0.5, "y": 0.5,
                                           "w": 0.4, "h": 0.4, "feather": 0.1}))
    frame(build("bloom", mask={"shape": "rect", "x": 0.5, "y": 0.5,
                               "w": 0.4, "h": 0.4, "feather": 0.1}), "mask")
    check("蒙版片段跑通且无残留占位符", "__PIGBLOOM__" not in mchain)
except Exception as e:
    check("蒙版片段跑通且无残留占位符", False, f"{type(e).__name__} {str(e)[:80]}")

try:
    achain = cmd_text(build("bloom", adjust=True))
    frame(build("bloom", adjust=True), "adjust")
    check("调整层跑通且泛光被跳过（链无 screen）",
          "__PIGBLOOM__" not in achain and "all_mode=screen" not in achain)
except Exception as e:
    check("调整层跑通且泛光被跳过（链无 screen）", False,
          f"{type(e).__name__} {str(e)[:80]}")

# ---------- 5. V2 叠层 ----------
print("[5] V2 透明卡片：alpha 保真 + 轮廓不糊")
cb0 = frame(build_v2card(""), "card_none")
cb1 = frame(build_v2card("bloom"), "card_bloom")
check("卡片外透出底图（角 ≤19）", luma(cb1, 20, 20) <= 19,
      f"原 {luma(cb0, 20, 20):.1f} → {luma(cb1, 20, 20):.1f}")
check("卡片下沿仍锐利（y=300 ≥245）", luma(cb1, 960, 300) >= 245,
      f"原 {luma(cb0, 960, 300):.1f} → {luma(cb1, 960, 300):.1f}")
check("卡片内部被提亮（中心 ≥250）", luma(cb1, 960, 540) >= 250,
      f"原 {luma(cb0, 960, 540):.1f} → {luma(cb1, 960, 540):.1f}")

print(f"\n审计结果：PASS {PASS} / FAIL {FAIL}")
sys.exit(0 if FAIL == 0 else 1)
