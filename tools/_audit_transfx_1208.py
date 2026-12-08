"""v0.7.107 转场 / 特效扩充审计：真渲帧看像素，不看字符串。

关键口径（容易搞错）：转场存在「前一段」上，且后一段要往前挤 dur 帧与它重叠，
即 nxt.start = clip.end - dur（plan_transition 的 gap 校验就是这么定的）。
所以两段各 50 帧、转场 20 帧时：clip1 0–50，clip2 30–80，转场窗口 30–50，
取 20（转场前）/ 40（中点）/ 60（转场后）三帧断言。

做法：按完整时间轴渲 mp4（window=None，前后两段才会都进滤镜图），再抽帧判像素。
单帧 still 走 window=(f,f+1) 会把前一段裁掉、转场先验失效，所以不用 render_still_sync。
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

from app.model.project import (empty_project, Clip, XFADE_CIRCLE, XFADE_CENTER,
                               XFADE_DIAG_TL, XFADE_DIAG_TR, XFADE_NAMES,
                               XFADE_WIPE_LR)
from app.engine.compositor import Compositor

CACHE = ROOT / "runtime" / "cache" / "_audit_transfx"
CACHE.mkdir(parents=True, exist_ok=True)
FPS, W, H = 25, 1920, 1080
XF_DUR = 20
comp = Compositor(ROOT)


def ff(*args):
    r = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                       text=True)
    if r.returncode != 0:
        raise RuntimeError(f"{args[0]} 失败: {r.stderr[-600:]}")


def make_src(path: Path, synth: str):
    if path.exists() and path.stat().st_size > 1024:
        return path
    ff("ffmpeg", "-y", "-f", "lavfi", "-i",
       f"{synth}=size={W}x{H}:duration=4:rate={FPS}",
       "-pix_fmt", "yuv420p", "-c:v", "libx264", "-crf", "16", str(path))
    return path


RED = make_src(CACHE / "red.mp4", "color=c=0xC01010")
BLUE = make_src(CACHE / "blue.mp4", "color=c=0x1010C0")
BARS = make_src(CACHE / "testsrc2.mp4", "testsrc2")


def two_clips(kind: str):
    p = empty_project("audit")
    v1 = [t for t in p.tracks if t.tag == "V1"][0]
    v1.clips += [
        Clip(id=1, name="旧段", start=0, dur=50, src=str(RED), track=v1.kind,
             xfade=kind, xfade_dur=XF_DUR),
        Clip(id=2, name="新段", start=50 - XF_DUR, dur=50, src=str(BLUE),
             track=v1.kind),
    ]
    return p


def one_clip(fx: str = "", dur: int = 75):
    p = empty_project("audit-fx")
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


RED_C, BLUE_C = (188, 16, 16), (16, 16, 188)
FAIL = []


def check(name, cond, detail):
    print(("PASS " if cond else "FAIL ") + f"{name}: {detail}")
    if not cond:
        FAIL.append(name)


print(f"=== 转场（转场窗口 30–50，中点帧 40；{XF_DUR} 帧）===")
for kind in (XFADE_WIPE_LR, XFADE_CIRCLE, XFADE_CENTER,
             XFADE_DIAG_TL, XFADE_DIAG_TR):
    p = two_clips(kind)
    got = render(p, [20, 40, 60], f"tf_{kind}")
    label = XFADE_NAMES[kind]
    check(f"{label} 前段全旧色", near(px(got[20], 960, 540), RED_C),
          f"中心={px(got[20], 960, 540)}")
    check(f"{label} 后段全新色", near(px(got[60], 960, 540), BLUE_C),
          f"中心={px(got[60], 960, 540)}")
    mid = got[40]
    c = px(mid, 960, 540)
    tl, tr, bl, br = px(mid, 60, 60), px(mid, 1860, 60), px(mid, 60, 1020), px(mid, 1860, 1020)
    if kind == XFADE_WIPE_LR:
        check("擦除左→右 中点左侧已揭开", near(px(mid, 300, 540), BLUE_C),
              f"x=300 {px(mid, 300, 540)}")
        check("擦除左→右 中点右侧仍旧", near(px(mid, 1700, 540), RED_C),
              f"x=1700 {px(mid, 1700, 540)}")
    elif kind in (XFADE_CIRCLE, XFADE_CENTER):
        check(f"{label} 中点中心已揭开", near(c, BLUE_C), f"中心={c}")
        check(f"{label} 中点四角仍旧", all(near(v, RED_C) for v in (tl, tr, bl, br)),
              f"角={tl}{tr}{bl}{br}")
    elif kind == XFADE_DIAG_TL:
        check(f"{label} 中点左上已揭开", near(tl, BLUE_C), f"tl={tl}")
        check(f"{label} 中点右下仍旧", near(br, RED_C), f"br={br}")
    else:
        check(f"{label} 中点右上已揭开", near(tr, BLUE_C), f"tr={tr}")
        check(f"{label} 中点左下仍旧", near(bl, RED_C), f"bl={bl}")

print("\n=== 特效（testsrc2，帧 30 开 / 32 关）===")
base = render(one_clip(""), [30, 32], "fx_none")
for fx, label in (("grain", "颗粒"), ("chroma", "色差"),
                  ("mosaic", "马赛克"), ("oldfilm", "旧胶片")):
    arr = render(one_clip(fx), [30, 32], f"fx_{fx}")
    d = float(np.abs(arr[30] - base[30]).mean())
    check(f"{fx} 画面有变化", d > 2.0, f"{label} 平均像素差 {d:.2f}")
    if fx in ("grain", "oldfilm"):
        d2 = float(np.abs(arr[30] - arr[32]).mean())
        check(f"{fx} 颗粒逐帧变化", d2 > 2.0, f"同段落两帧差 {d2:.2f}")
    if fx == "mosaic":
        b0 = arr[30][600, 600]
        same = all(np.abs(arr[30][600 + dy, 600 + dx] - b0).max() <= 8
                   for dx, dy in ((3, 3), (7, 9), (12, 4), (18, 15)))
        check("mosaic 24×24 块内一致", same, f"块内 {arr[30][603,603].tolist()} vs {b0.tolist()}")
        # 块与块之间应有台阶：相邻两块的平均色不该一样
        b1 = arr[30][600, 640].astype(np.int16)
        check("mosaic 块间有台阶", np.abs(b1 - b0).max() >= 6,
              f"块0={b0.tolist()} 块1={b1.tolist()}")
    if fx == "chroma":
        # rgbashift rh=3 bh=-3：R 应等于原 R 右移 3px，B 等于原 B 左移 3px
        def best_shift(ch):
            best = (1e9, 0)
            for k in range(-5, 6):
                if k >= 0:
                    dd = np.abs(arr[30][:, k:, ch] - base[30][:, :W - k, ch]).mean()
                else:
                    dd = np.abs(arr[30][:, :W + k, ch] - base[30][:, -k:, ch]).mean()
                best = min(best, (float(dd), k))
            return best
        r_s = best_shift(0)
        b_s = best_shift(2)
        check("chroma R 右移 3px", r_s[1] == 3, f"R 最优位移 {r_s[1]}px 残差 {r_s[0]:.2f}")
        check("chroma B 左移 3px", b_s[1] == -3, f"B 最优位移 {b_s[1]}px 残差 {b_s[0]:.2f}")
    if fx == "oldfilm":
        sat = float((arr[30].max(axis=2) - arr[30].min(axis=2)).mean())
        bs = float((base[30].max(axis=2) - base[30].min(axis=2)).mean())
        check("oldfilm 褪色", sat < bs, f"饱和度 原={bs:.1f} 旧={sat:.1f}")

print("\n" + ("ALL PASS" if not FAIL else f"FAIL {len(FAIL)}: {FAIL}"))
sys.exit(0 if not FAIL else 1)
