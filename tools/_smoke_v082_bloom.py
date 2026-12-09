"""v0.8.2 泛光降级冒烟（2026-12-08）。

泛光（真 bloom）要把一路 split 成「原图 / 模糊提亮」再 screen 叠回（多 pad 链），
只有「V1 + 无蒙版 + 不做 V2 缩放」吃得住；其余情况此前是静默删掉这条特效。
v0.8.2 改为退回光晕近似（softglow）+ UI 提示，这里验三件事：

  [1] bloom_degrade_reason：四种情况（正常 / 蒙版 / 缩放关键帧 / 调整层）判断正确
  [2] filtergraph：正常分支仍是 screen 真 bloom；降级分支出现 gblur=sigma=11，且没有 screen
  [3] 真渲：四条分支都能出帧（不炸图），且降级帧确实比无特效帧亮（不是「没反应」）

跑法：python -u tools\\_smoke_v082_bloom.py
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("PIGCUT_NO_PROXY", "1")
os.environ.setdefault("PIGCUT_THEME", "dark")
os.environ.setdefault("PIGCUT_NO_CONFIRM", "1")
os.environ.setdefault("OPENCV_LOG_LEVEL", "ERROR")

import numpy as np                                              # noqa: E402
from PIL import Image                                           # noqa: E402
from PySide6.QtCore import Qt                                   # noqa: E402
from PySide6.QtWidgets import QApplication                      # noqa: E402

from app.engine import compositor as C                          # noqa: E402
from app.model.project import Clip, Track, empty_project        # noqa: E402

CACHE = ROOT / "runtime" / "cache"
OUTD = CACHE / "_bloomtest"
SRC = CACHE / "_bloom_src.mp4"
PASS, FAIL = [], []


def ok(cond, name, extra=""):
    (PASS if cond else FAIL).append(name)
    print(("  PASS  " if cond else "  FAIL  ") + name + (f"  {extra}" if extra and not cond else ""))


def ensure_src():
    if SRC.exists() and SRC.stat().st_size > 4096:
        return
    SRC.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi",
                    "-i", "testsrc2=size=640x360:rate=25:duration=4",
                    "-pix_fmt", "yuv420p", str(SRC)], check=True)


MASK_ROUND = {"shape": "round", "x": 0.15, "y": 0.15, "w": 0.7, "h": 0.7,
              "feather": 0.0, "rot": 0.0, "radius": 0.15, "invert": False}


def mkproj(kind: str, fx=("bloom",)):
    """kind: plain / mask / zoom / adjust"""
    p = empty_project("bloom-test")
    tr = p.track_by_tag("V1")
    kw = {"track": "video"}
    if kind == "mask":
        kw["mask"] = dict(MASK_ROUND)
    c = Clip(id=1, name="A", start=0, dur=100, src=str(SRC), src_in=0,
             fx_stack=([] if kind == "adjust" else list(fx)), **kw)
    if kind == "zoom":
        tr = p.track_by_tag("V2")
        c.track = "overlay"
        c.scale = 0.5
        c.kf = {"scale": [[0, 0.5], [60, 1.0]]}
    tr.clips.append(c)
    if kind == "adjust":
        adj = Track(tag="V9", name="调整层", kind="adjust")
        p.tracks.append(adj)
        p.sequences[0].tracks = p.tracks
        adj.clips.append(Clip(id=2, name="调色", start=0, dur=100,
                              track="adjust", fx_stack=list(fx)))
    for t in p.tracks:
        t.sorted_clips()
    return p


def graph_of(comp, proj):
    args = comp.build_cmd(proj, OUTD / "_probe.mp4", profile="preview",
                          window=(0, 1), canvas=(320, 180), still=True,
                          audio_on=False, proxy=False)
    return " ".join(args)


def mean_lum(png: Path) -> float:
    return float(np.asarray(Image.open(png).convert("L")).mean())


def main():
    ensure_src()
    OUTD.mkdir(parents=True, exist_ok=True)
    app = QApplication.instance() or QApplication([])
    comp = C.Compositor(ROOT)

    print("[1] bloom_degrade_reason")
    reasons = {k: C.bloom_degrade_reason(mkproj(k).track_by_tag(
        "V9" if k == "adjust" else ("V2" if k == "zoom" else "V1")).clips[0])
        for k in ("plain", "mask", "zoom", "adjust")}
    ok(reasons["plain"] == "", "正常 V1 不降级", reasons["plain"])
    ok(reasons["mask"] == "蒙版", "蒙版 → 降级", reasons["mask"])
    ok(reasons["zoom"] == "缩放关键帧", "V2 缩放关键帧 → 降级", reasons["zoom"])
    ok(reasons["adjust"] == "调整层", "调整层 → 降级", reasons["adjust"])

    print("[2] filtergraph")
    g = graph_of(comp, mkproj("plain"))
    ok("all_mode=screen" in g, "正常分支是真 bloom（screen 叠回）")
    ok("gblur=sigma=11" not in g, "正常分支不串近似链")
    for k in ("mask", "zoom", "adjust"):
        gg = graph_of(comp, mkproj(k))
        ok("all_mode=screen" not in gg, f"{k}：没有真 bloom 的 screen 分支")
        ok("gblur=sigma=11" in gg, f"{k}：退回光晕近似 gblur=sigma=11")


    print("[3] 真渲")
    shots = {}
    for k in ("plain", "mask", "zoom", "adjust", "none"):
        p = mkproj(k, fx=() if k == "none" else ("bloom",))
        out = OUTD / f"_{k}.png"
        good = comp.render_still_sync(p, 10, out, canvas=(320, 180),
                                      proxy=False, timeout=30)
        ok(good and out.exists() and out.stat().st_size > 1024,
           f"{k}：渲帧成功", "" if good else "render_still_sync 返回 False")
        if good and out.exists():
            shots[k] = out
    ok("plain" in shots and "none" in shots
       and mean_lum(shots["plain"]) > mean_lum(shots["none"]) + 2,
       "正常 bloom 比无特效亮（screen 真提亮）",
       f"{mean_lum(shots['plain']):.1f} vs {mean_lum(shots['none']):.1f}"
       if "plain" in shots and "none" in shots else "")
    # 蒙版帧框外是黑底，亮度和「无蒙版无特效」不可比；跟「同蒙版、无特效」比
    pm = mkproj("mask", fx=())
    out_m = OUTD / "_mask_none.png"
    good_m = comp.render_still_sync(pm, 10, out_m, canvas=(320, 180),
                                    proxy=False, timeout=30)
    ok(good_m and out_m.exists(), "mask_none：渲帧成功")
    if good_m and out_m.exists() and "mask" in shots:
        ok(mean_lum(shots["mask"]) > mean_lum(out_m) + 2,
           "mask：降级后画面确实变了（不是静默没反应）",
           f"{mean_lum(shots['mask']):.1f} vs {mean_lum(out_m):.1f}")
    if "adjust" in shots and "none" in shots:
        ok(mean_lum(shots["adjust"]) > mean_lum(shots["none"]) + 2,
           "adjust：降级后画面确实变了（不是静默没反应）",
           f"{mean_lum(shots['adjust']):.1f} vs {mean_lum(shots['none']):.1f}")

    print("[4] 界面提示")
    try:
        from app.ui.main_window import MainWindow, setup_app   # noqa: PLC0415
        setup_app(app)
        win = MainWindow()
        win.setAttribute(Qt.WA_DontShowOnScreen, True)
        win.show()
        app.processEvents()
        pm2 = mkproj("mask")
        win.load_project(pm2)
        app.processEvents()
        c2 = [x for x in win.project.all_clips() if x.track == "video"][0]
        ok(list(getattr(c2, "fx_stack", [])) == ["bloom"] and bool(c2.mask),
           "工程里的片段确实带泛光 + 蒙版", str(getattr(c2, "fx_stack", None)))
        win.inspector.refresh(c2, 1, None)
        app.processEvents()
        txt = win.inspector.fx_stack_lab.text()
        ok("泛光已降级" in txt and "蒙版" in txt, "带蒙版时检查器写明降级原因", txt.replace("\n", " / "))
        c2.mask = None                                  # 去掉蒙版 → 提示应消失
        win.inspector.refresh(c2, 1, None)
        app.processEvents()
        txt2 = win.inspector.fx_stack_lab.text()
        ok("降级" not in txt2, "去掉蒙版后提示消失", txt2.replace("\n", " / "))
        win.close()
    except Exception as e:                              # noqa: BLE001
        ok(False, "界面提示段", repr(e))

    print(f"\n合计 {len(PASS) + len(FAIL)} 项，PASS {len(PASS)}，FAIL {len(FAIL)}")
    for f in FAIL:
        print("  FAIL " + f)
    return 0 if not FAIL else 1


if __name__ == "__main__":
    sys.exit(main())
