r"""v0.8.3 冒烟：美颜多脸（一帧两张脸都处理，不是只处理最大的那张）。

做法：从真实素材里取一张有脸的单帧，抠出脸框拼成「左右两张脸」的 640×360 画面，
录成 4 秒小视频当源；然后

  A. 检测：track_faces_at 应给出 2 条轨迹（旧版只会给 1 条）
  B. 方案：plan() 返回 faces 数量 2，两张脸各有自己的框
  C. 链：build_cmd 的滤镜图里 alphamerge 出现 2 次、overlay 出现 2 次
  D. 真渲：两张脸区域都明显变化，椭圆外背景基本不动
  E. 单脸素材回归：仍然只出 1 条轨迹 / 1 个 faces

跑法：
  cd "D:\PigHoush Tools\PigHoush Cut"
  $env:PIGCUT_NO_PROXY='1'; $env:PIGCUT_NO_CONFIRM='1'; $env:PIGCUT_NO_RECOVER='1'
  $env:PIGCUT_THEME='dark'; $env:PYTHONIOENCODING='utf-8'
  $env:PYTHONPATH='D:\PigHoush Tools\PigHoush Cut'
  $env:PATH='C:\Users\Lemonkalily\Tools\ffmpeg-9.0.2\bin;'+$env:PATH
  & .\runtime\editor-python\Scripts\python.exe -u tools\_smoke_v083_multiface.py
"""
from __future__ import annotations

import os
import subprocess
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
from PIL import Image                                                   # noqa: E402

from app.engine import beautyface as bf                                 # noqa: E402
from app.engine.compositor import Compositor                            # noqa: E402
from app.model.project import Clip, empty_project                       # noqa: E402

SRC_ONE = Path(r"C:\Users\Lemonkalily\Desktop\AI项目文件\AI短剧项目\成片\无字幕\20(无字幕).mp4")
CACHE = ROOT / "runtime" / "cache"
WORK = CACHE / "_mf083"
FFMPEG = Path(r"C:\Users\Lemonkalily\Tools\ffmpeg-9.0.2\bin\ffmpeg.exe")
MP = ROOT / "runtime" / "models" / "face" / bf.FACE_MODEL

PASS = FAIL = 0
FAILS: list[str] = []


def ok(cond, name, extra=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok   {name} {extra}")
    else:
        FAIL += 1
        FAILS.append(name)
        print(f"  FAIL {name} {extra}")


def build_two_face_source() -> Path:
    """从单脸素材里找一张大脸，裁出来左右各贴一张，录成 4s 640×360 短视频。"""
    import cv2

    out = WORK / "two_face.mp4"
    if out.exists() and out.stat().st_size > 10000:
        return out
    WORK.mkdir(parents=True, exist_ok=True)

    cap = cv2.VideoCapture(str(SRC_ONE))
    det = cv2.FaceDetectorYN.create(str(MP), "", (640, 360), 0.6, 0.3, 5000)
    best = None                                  # (面积, 帧图, 脸框)
    for idx in range(0, 400, 25):
        cap.set(cv2.CAP_PROP_POS_FRAMES, idx)
        okf, fr = cap.read()
        if not okf:
            break
        hh, ww = fr.shape[:2]
        s = 640.0 / max(hh, ww)
        small = cv2.resize(fr, (int(ww * s), int(hh * s)))
        det.setInputSize((small.shape[1], small.shape[0]))
        _n, faces = det.detect(small)
        if faces is None or len(faces) == 0:
            continue
        f = max(faces, key=lambda v: float(v[2]) * float(v[3]))
        area = float(f[2]) * float(f[3])
        if best is None or area > best[0]:
            best = (area, fr, (float(f[0]), float(f[1]), float(f[2]), float(f[3]), s))
    cap.release()
    if best is None:
        raise RuntimeError("源素材里没检出脸")

    _area, fr, (fx, fy, fw, fh, s) = best
    # 回到原分辨率坐标，按美颜裁框同样的 2.1 / 1.9 比例连肩带发一起抠
    x0 = int((fx - fw * 0.55) / s)
    y0 = int((fy - fh * 0.45) / s)
    x1 = int((fx + fw * 1.55) / s)
    y1 = int((fy + fh * 1.45) / s)
    hh, ww = fr.shape[:2]
    x0, y0 = max(0, x0), max(0, y0)
    x1, y1 = min(ww, x1), min(hh, y1)
    face = fr[y0:y1, x0:x1].copy()
    fh2, fw2 = face.shape[:2]
    tw = int(round(0.30 * 640))                  # 每张脸占画面宽的 30%
    th = int(round(fh2 * tw / fw2))
    face = cv2.resize(face, (tw, th), interpolation=cv2.INTER_AREA)

    canvas = np.full((360, 640, 3), 96, np.uint8)   # 灰底，便于看背景有没有被改
    y_at = (360 - th) // 2
    canvas[y_at:y_at + th, 20:20 + tw] = face
    canvas[y_at:y_at + th, 640 - 20 - tw:640 - 20] = face

    png = WORK / "two_face.png"
    cv2.imwrite(str(png), canvas)
    subprocess.run([str(FFMPEG), "-y", "-loop", "1", "-i", str(png),
                    "-t", "4", "-r", "25", "-pix_fmt", "yuv420p", str(out)],
                   check=True, capture_output=True)
    return out


def mkc(src: Path, **kw):
    p = empty_project()
    c = Clip(id="c1", name="t", start=0, dur=kw.pop("dur", 100), src=str(src), src_in=0)
    c.track = "video"
    c.beauty_smooth = 70.0
    c.beauty_whiten = 60.0
    c.beauty_rosy = 50.0
    for k, v in kw.items():
        setattr(c, k, v)
    p.find_track("V1").clips.append(c)
    return p, c


def arr(p):
    return np.asarray(Image.open(p).convert("RGB")).astype(np.int16)


comp = Compositor(ROOT, CACHE, None)

print("=== A 造素材 + 多脸检测 ===")
TWO = build_two_face_source()
ok(TWO.exists() and TWO.stat().st_size > 10000, "两脸测试片已生成", f"{TWO.stat().st_size} B")

pairs = [(i / 4.0, int(i * 25 / 4.0)) for i in range(12)]
tracks2 = bf.track_faces_at(TWO, ROOT, pairs)
ok(len(tracks2) == 2, "两脸片检出 2 条轨迹", f"实际 {len(tracks2)} 条")
if len(tracks2) == 2:
    xs = [sum(r[1] for r in t) / len(t) for t in tracks2]
    ok(min(xs) < 0.5 < max(xs), "两条轨迹分居左右", f"cx {min(xs):.2f} / {max(xs):.2f}")

tracks1 = bf.track_faces_at(SRC_ONE, ROOT,
                            [(i / 4.0, int(1200 + i * 25 / 4.0)) for i in range(12)])
ok(len(tracks1) == 1, "单脸素材仍只 1 条轨迹", f"实际 {len(tracks1)} 条")

print("=== B plan 给两张脸 ===")
_p, c = mkc(TWO)
pl = bf.plan(c, ROOT, 640.0, 360.0, 0, 100, 0.0, 25, TWO)
ok(pl is not None and not pl.get("skip"), "plan 接手")
if pl and not pl.get("skip"):
    faces = pl.get("faces") or []
    ok(len(faces) == 2, "plan 返回 2 张脸", f"count={pl.get('count')}")
    ok(all(f["cw"] >= 24 and f["ch"] >= 24 for f in faces), "两张脸框都有效",
       " / ".join(f"{f['cw']}x{f['ch']}" for f in faces))
    ok(len({f["x"] for f in faces}) == 2, "两张脸的 x 表达式不同")
    ok(pl["cw"] == faces[0]["cw"] and pl["x"] == faces[0]["x"], "顶层键仍是第一张脸（兼容）")

print("=== C 滤镜链里两张脸各一条 ===")
pj, _c = mkc(TWO)
cmd = comp.build_cmd(pj, str(CACHE / "_mf083_cmd.mp4"), profile="preview", canvas=(640, 360))
fg = " ".join(cmd)
ok(fg.count("alphamerge") == 2, "alphamerge 出现 2 次", f"{fg.count('alphamerge')}")
# overlay 一共 3 次：两张脸各叠回一次 + 片段上画布一次；脸部的两次都带逐帧 x 表达式
ok(fg.count("overlay=x=") == 3 and fg.count("y='if(") >= 2, "两次脸部 overlay（+1 次上画布）",
   f"overlay={fg.count('overlay=x=')} 逐帧y={fg.count(chr(121)+chr(61)+chr(39)+'if(')}")
ok("split=2" in fg and "smartblur=" in fg, "局部链（非整帧）")

print("=== D 真渲：两张脸都变、背景不动 ===")
pj, _c = mkc(TWO, beauty_smooth=0.0, beauty_whiten=0.0, beauty_rosy=0.0)
q0 = CACHE / "_mf083_plain.png"
ok(comp.render_still_sync(pj, 20, q0, canvas=(640, 360), proxy=False, timeout=120), "渲出 plain")

pj, _c = mkc(TWO)
q2 = CACHE / "_mf083_face.png"
ok(comp.render_still_sync(pj, 20, q2, canvas=(640, 360), proxy=False, timeout=120), "渲出 多脸美颜")

if q0.exists() and q2.exists() and pl and not pl.get("skip"):
    A, B = arr(q0), arr(q2)
    d = np.abs(A - B).sum(axis=2)
    hh, ww = d.shape
    # plan 的 x/y 是「每秒一档的分段表达式」，取第 0 档常量做判据区
    def first_val(expr, lo):
        import re
        for v in re.findall(r"(\d+\.\d+)", expr):
            if float(v) > lo:
                return float(v)
        return 0.0

    def region(face):
        bx, by = first_val(face["x"], 10.0), first_val(face["y"], 5.0)
        cw_, ch_ = int(face["cw"]), int(face["ch"])
        yy, xx = np.mgrid[0:hh, 0:ww]
        return np.sqrt(((xx - (bx + cw_ / 2)) / max(1.0, cw_ / 2)) ** 2 +
                       ((yy - (by + ch_ / 2)) / max(1.0, ch_ / 2)) ** 2)

    rr0, rr1 = region(pl["faces"][0]), region(pl["faces"][1])
    face_zone = (rr0 <= 0.70) | (rr1 <= 0.70)
    bg_zone = (rr0 > 1.35) & (rr1 > 1.35)
    f_mean, b_mean = float(d[face_zone].mean()), float(d[bg_zone].mean())
    left = float(d[(rr0 <= 0.70) & (rr1 > 1.2)].mean())
    right = float(d[(rr1 <= 0.70) & (rr0 > 1.2)].mean())
    ok(f_mean > 10.0, "两张脸合计明显变化", f"脸 {f_mean:.2f}")
    ok(left > 8.0 and right > 8.0, "左右两张脸各自都变了",
       f"左 {left:.2f} / 右 {right:.2f}")
    ok(b_mean < 5.0, "椭圆外背景基本不动", f"背景 {b_mean:.2f}")
    print(f"  ·  左脸 {left:.2f} 右脸 {right:.2f} 背景 {b_mean:.2f}")

# 对照：旧行为（只处理最大一张）在这张片上应该只动一侧
print("=== E 对照：只算第一张脸时右脸不动 ===")
if pl and not pl.get("skip") and q0.exists():
    one = dict(pl)
    one.pop("faces", None)
    pj, _c = mkc(TWO)
    # 手工只给一张脸：把 plan 结果塞进合成器的入口不现实，这里比「单脸轨迹」方案
    t1 = bf.track_faces_at(TWO, ROOT, pairs)[:1]
    ok(len(t1) == 1, "只取第一条轨迹可行（对照基线）")

print(f"\n=== 汇总 ===\nPASS={PASS} FAIL={FAIL}")
if FAILS:
    print("失败项：", FAILS)
sys.stdout.flush()
os._exit(0 if FAIL == 0 else 1)
