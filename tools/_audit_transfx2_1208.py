"""v0.7.108 第二批转场（故障抖动 / 缩放·轻推 / 缩放·冲击）+ 特效（扫描线 / 光晕）审计。

口径沿用 v0.7.107：转场挂「前一段」，后一段前挤 dur 帧重叠；
两段各 50 帧、转场 20 帧 → clip1 0–50、clip2 30–80、窗口 30–50。
必须整段渲 mp4（window=None）再抽帧，否则前一段被裁掉。

本批判法（都是「量边界」，不是「看字符串」）：
- 缩放：源用静态 smptebars，竖条边界固定；把窗口初帧的条边界按
  中心 960 缩放 k 后与窗口末帧（zoom=1）的边界配对，最优 k 应等于该帧缩放值。
  本机 zoompan 的 z 不能小于 1，所以这族统一是「从放大态回到正常」，
  两档强度不同（轻推 1.20→1 / 冲击 1.75→1），不是「画面变大」。
- 故障抖动：源换成灰度彩条（R=G=B），R/G 边界配对位移应 ≈ ±9px，
  窗口结束后回到 0。alpha 揭幕让第 1 帧仍以旧段为主。
- 扫描线：每 4 行压 1 行黑，行均值按 y%4 分组应呈 1 暗 3 亮。
- 光晕：高频能量（拉普拉斯均值）下降 + 均值亮度上升。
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

from app.model.project import (empty_project, Clip, XFADE_GLITCH, XFADE_ZOOM_SOFT,
                               XFADE_ZOOM_PUNCH, XFADE_ZOOM, XFADE_NAMES, FX_NAMES)
from app.engine.compositor import Compositor

CACHE = ROOT / "runtime" / "cache" / "_audit_transfx2"
CACHE.mkdir(parents=True, exist_ok=True)
FPS, W, H = 25, 1920, 1080
XF_DUR = 20
comp = Compositor(ROOT)


def ff(*args):
    r = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                       text=True)
    if r.returncode != 0:
        raise RuntimeError(f"{args[0]} 失败: {r.stderr[-600:]}")


def make_src(path: Path, desc: str, vf: str = ""):
    if path.exists() and path.stat().st_size > 1024:
        return path
    args = ["ffmpeg", "-y", "-f", "lavfi", "-i", desc]
    if vf:
        args += ["-vf", vf]
    args += ["-pix_fmt", "yuv420p", "-c:v", "libx264", "-crf", "16", str(path)]
    ff(*args)
    return path


RED = make_src(CACHE / "red.mp4", f"color=c=0xC01010:s={W}x{H}:d=4:r={FPS}")
BARS = make_src(CACHE / "testsrc2.mp4", f"testsrc2=size={W}x{H}:duration=4:rate={FPS}")
# 静态彩条：竖条边界固定，缩放 / 通道错位都能靠边界位置量出来
SMPTE = make_src(CACHE / "smptebars.mp4", f"smptebars=size={W}x{H}:duration=4:rate={FPS}")
# 灰度硬条（R=G=B、20/235 硬边）：rgbashift 后边界位移就是纯错位像素
_GRAY_PNG = CACHE / "grayhard.png"
if not _GRAY_PNG.exists():
    arr = np.zeros((H, W, 3), dtype=np.uint8)
    for i in range(8):
        arr[:, i * 240:(i + 1) * 240] = 235 if i % 2 else 20
    Image.fromarray(arr).save(_GRAY_PNG)
GRAY = CACHE / "grayhard.mp4"
if not GRAY.exists():
    ff("ffmpeg", "-y", "-v", "error", "-loop", "1", "-i", str(_GRAY_PNG),
       "-t", "4", "-r", str(FPS), "-pix_fmt", "yuv420p", "-c:v", "libx264",
       "-crf", "12", str(GRAY))


def two_clips(kind: str, new_src: Path = SMPTE):
    p = empty_project("audit2")
    v1 = [t for t in p.tracks if t.tag == "V1"][0]
    v1.clips += [
        Clip(id=1, name="旧段", start=0, dur=50, src=str(RED), track=v1.kind,
             xfade=kind, xfade_dur=XF_DUR),
        Clip(id=2, name="新段", start=50 - XF_DUR, dur=50, src=str(new_src),
             track=v1.kind),
    ]
    return p


def one_clip(fx: str = "", dur: int = 75):
    p = empty_project("audit2-fx")
    v1 = [t for t in p.tracks if t.tag == "V1"][0]
    v1.clips.append(Clip(id=1, name="样片", start=0, dur=dur, src=str(BARS),
                         track=v1.kind, fx=fx))
    return p


def render(project, frames, tag: str):
    mp4 = CACHE / f"{tag}.mp4"
    if mp4.exists():
        mp4.unlink()
    ff(*comp.build_cmd(project, mp4, profile="preview", window=None,
                       canvas=(W, H), audio_on=False, proxy=False))
    out = {}
    for f in frames:
        png = CACHE / f"{tag}_f{f}.png"
        if png.exists():
            png.unlink()
        ff("ffmpeg", "-y", "-v", "error", "-i", str(mp4),
           "-vf", f"select=eq(n\\,{f})", "-frames:v", "1", str(png))
        out[f] = np.asarray(Image.open(png).convert("RGB")).astype(np.int16)
    return out


def px(a, x, y):
    return tuple(int(v) for v in a[y, x])


def near(c, t, tol=45):
    return all(abs(c[i] - t[i]) <= tol for i in range(3))


RED_C = (188, 16, 16)
FAIL = []


def check(name, cond, detail):
    print(("PASS " if cond else "FAIL ") + f"{name}: {detail}")
    if not cond:
        FAIL.append(name)


def edges(frame, ch=None, row0=500, row1=580, thr=25):
    """行带内竖条边界 x（逐列均值压噪），ch=None 取灰度。"""
    band = frame[row0:row1].astype(np.float32)
    v = band.mean(axis=(0, 2)) if ch is None else band[:, :, ch].mean(axis=0)
    d = np.abs(np.diff(v))
    ids = np.where(d > thr)[0]
    out: list[int] = []
    for i in ids:
        if out and i - out[-1] <= 3:
            continue
        out.append(int(i))
    return out


def zoom_k(early, late):
    """early 相对 late 的中心缩放比：k = 1 + (x_e - 960)/(x_l - 960)。"""
    e_late = edges(late)
    e_early = edges(early)
    best = (1e9, 1.0)
    for k in np.arange(0.9, 2.1, 0.002):
        pred = [960 + (y - 960) * k for y in e_late]
        errs = [min(abs(x - pr) for pr in pred) for x in e_early]
        ok = [x for x in errs if x < 12]
        if len(ok) >= max(2, len(e_early) - 1):
            score = sum(ok) / len(ok)
            if score < best[0]:
                best = (score, float(k))
    return best


print(f"=== 缩放族（窗口 30–50；帧 31 on=1 / 45 on=15 / 60 on=30）===")
for kind in (XFADE_ZOOM_SOFT, XFADE_ZOOM_PUNCH):
    p = two_clips(kind)
    got = render(p, [20, 31, 45, 60, 70], f"tf_{kind}")
    label = XFADE_NAMES[kind]
    z0, z1 = XFADE_ZOOM[kind]
    check(f"{label} 窗口前仍是旧段", near(px(got[20], 960, 540), RED_C),
          f"中心={px(got[20], 960, 540)}")
    exp1 = z0 + (z1 - z0) * 1 / XF_DUR      # on=1
    exp15 = z0 + (z1 - z0) * 15 / XF_DUR
    d1, k1 = zoom_k(got[31], got[60])
    d15, k15 = zoom_k(got[45], got[60])
    check(f"{label} 第 1 帧缩放≈{exp1:.2f}", abs(k1 - exp1) <= 0.05,
          f"实测 k={k1:.3f} 边界残差 {d1:.1f}px")
    check(f"{label} 第 15 帧缩放≈{exp15:.2f}", abs(k15 - exp15) <= 0.05,
          f"实测 k={k15:.3f} 边界残差 {d15:.1f}px")
    d60, k60 = zoom_k(got[60], got[70])
    check(f"{label} 窗口结束后回到 1.0", abs(k60 - 1.0) <= 0.04,
          f"帧60 相对帧70 反推 k={k60:.3f} 残差 {d60:.1f}px")

print("\n=== 故障抖动（灰度彩条源，帧 31 开头 / 40 抖动中 / 60 结束后）===")
p = two_clips(XFADE_GLITCH, GRAY)
got = render(p, [20, 31, 40, 60], "tf_glitch")
label = XFADE_NAMES[XFADE_GLITCH]
check(f"{label} 窗口前仍是旧段", near(px(got[20], 960, 540), RED_C),
      f"中心={px(got[20], 960, 540)}")


BARS_X = [240 * i for i in range(1, 8)]


def edge_pos(frame, ch, x0, rad=16):
    """在第 x0 根条边界附近取梯度峰值位置（行带均值压噪，亚像素级取整即可）。"""
    band = frame[500:580, :, ch].astype(np.float32).mean(axis=0)
    lo, hi = max(0, x0 - rad), min(W - 2, x0 + rad)
    seg = np.abs(np.diff(band))
    return lo + int(np.argmax(seg[lo:hi]))


def chan_off(frame, src_ch, ref_ch):
    """src 通道每条边界相对 ref 通道的位移中位数（px，正 = 内容向右错）。"""
    ds = [edge_pos(frame, src_ch, x) - edge_pos(frame, ref_ch, x) for x in BARS_X]
    return int(round(float(np.median(ds))))


c31 = px(got[31], 960, 540)
check(f"{label} 开头 alpha 揭幕（仍以旧段为主）", c31[0] > 120 and c31[0] > c31[2] + 60,
      f"帧31 中心={c31}")
r_off, b_off = chan_off(got[40], 0, 1), chan_off(got[40], 2, 1)
check(f"{label} 抖动中 R/B 各错开 ≈9px",
      r_off is not None and b_off is not None
      and abs(abs(r_off) - 9) <= 2 and abs(abs(b_off) - 9) <= 2 and r_off * b_off < 0,
      f"R 位移 {r_off}px / B 位移 {b_off}px")
r60 = chan_off(got[60], 0, 1)
check(f"{label} 结束后无错位", r60 is not None and abs(r60) <= 1, f"帧60 R 位移 {r60}px")

print("\n=== 特效（testsrc2，帧 30）===")
base = render(one_clip(""), [30], "fx_none")

scan = render(one_clip("scanline"), [30], "fx_scanline")
g = scan[30].astype(np.float32).mean(axis=2)
bands = [float(g[k::4].mean()) for k in range(4)]
check(f"{FX_NAMES['scanline']} 每 4 行压暗 1 行",
      bands[0] < bands[1] - 8 and bands[0] < bands[2] - 8,
      f"行均值 y%4=0..3 → {[round(b, 1) for b in bands]}")
check(f"{FX_NAMES['scanline']} 亮行三档一致",
      abs(bands[1] - bands[3]) < 1.2 and abs(bands[2] - bands[3]) < 1.2,
      f"{[round(b, 1) for b in bands[1:]]}")

glow = render(one_clip("softglow"), [30], "fx_softglow")
gb = base[30].astype(np.float32).mean(axis=2)
gg = glow[30].astype(np.float32).mean(axis=2)


def lap(a):
    return float(np.abs(4 * a[1:-1, 1:-1] - a[:-2, 1:-1] - a[2:, 1:-1]
                        - a[1:-1, :-2] - a[1:-1, 2:]).mean())


check(f"{FX_NAMES['softglow']} 高频细节下降（扩散）", lap(gg) < lap(gb) * 0.75,
      f"拉普拉斯 原={lap(gb):.2f} 光晕={lap(gg):.2f}")
check(f"{FX_NAMES['softglow']} 亮度上升", float(gg.mean()) > float(gb.mean()) + 8,
      f"均值 原={gb.mean():.1f} 光晕={gg.mean():.1f}")

print("\n" + ("ALL PASS" if not FAIL else f"FAIL {len(FAIL)}: {FAIL}"))
sys.exit(0 if not FAIL else 1)
