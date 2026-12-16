# -*- coding: utf-8 -*-
"""v0.8.56 验收：防抖吃代理（最大工作高度）+ 多机位常驻解码 + 拼装默认值定稿

跑法（仓库根）：
    set PATH=C:\\Users\\Lemonkalily\\Tools\\ffmpeg-9.0.2\\bin;%PATH%
    runtime\\editor-python\\Scripts\\python.exe tools\\_test_v0856_proxy.py

判据只认实测：防抖成片的真实像素尺寸用 ffprobe 读回来，
宫格的帧是 AngleStream 真解码出来的 QImage；不靠"函数返回了就算过"。
"""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")   # 不开真窗口，别抢鼠标
import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

FAIL = []
N = 0


def check(name: str, ok: bool, detail=""):
    global N
    N += 1
    if ok:
        print(f"  PASS {name}")
    else:
        print(f"  FAIL {name}  {detail}")
        FAIL.append(name)


def probe_size(path) -> tuple[int, int]:
    r = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0",
         "-show_entries", "stream=width,height", "-of", "json", str(path)],
        capture_output=True, text=True, timeout=30)
    s = (json.loads(r.stdout or "{}").get("streams") or [{}])[0]
    return int(s.get("width") or 0), int(s.get("height") or 0)


UHD = ROOT / "runtime" / "cache" / "_probe_uhd_4k.mp4"
FHD = ROOT / "runtime" / "cache" / "_diag" / "src_1080.mp4"

print("== 1. work_size / cache_key ==")
from app.engine import stab  # noqa: E402

check("4K 源 + 720 上限 → 1280×720", stab.work_size(str(UHD), 720) == (1280, 720),
      stab.work_size(str(UHD), 720))
check("4K 源 + 不限制 → 原尺寸", stab.work_size(str(UHD), 0) == (3840, 2160),
      stab.work_size(str(UHD), 0))
check("1080 源 + 720 上限 → 1280×720", stab.work_size(str(FHD), 720) == (1280, 720),
      stab.work_size(str(FHD), 720))
k720 = stab.cache_key(str(UHD), max_height=720)
kfull = stab.cache_key(str(UHD))
check("缓存键随工作高度变化", k720 != kfull, f"{k720} vs {kfull}")
check("缓存键稳定", k720 == stab.cache_key(str(UHD), max_height=720))

print("== 2. 真跑防抖：4K 源按 720 高 ==")
t0 = time.perf_counter()
meta = stab.render_stab(str(UHD), preset="medium", fps=25.0, duration=6.0,
                        max_height=720)
dt = time.perf_counter() - t0
w, h = probe_size(meta["cache"])
check("成片确实是 720 高", (w, h) == (1280, 720), f"{w}x{h}")
check("meta.scaled=True", meta.get("scaled") is True, meta.get("scaled"))
check("meta.work_h=720", int(meta.get("work_h") or 0) == 720, meta.get("work_h"))
check("缓存键与 max_height=720 一致", meta["key"] == k720, meta["key"])
print(f"     实测耗时 {dt:.1f}s，成片 {w}x{h}")

print("== 3. 真跑防抖：1080 源不缩 ==")
meta2 = stab.render_stab(str(FHD), preset="medium", fps=30.0, duration=3.0)
w2, h2 = probe_size(meta2["cache"])
check("1080 源成片保持 1920×1080", (w2, h2) == (1920, 1080), f"{w2}x{h2}")
check("meta.scaled=False（不缩就不该标）", meta2.get("scaled") is False,
      meta2.get("scaled"))

print("== 4. 区域 + 缩放：框要同比缩到工作画面 ==")
reg = {"x": 0.25, "y": 0.25, "w": 0.5, "h": 0.5}
kr = stab.cache_key(str(UHD), region=reg, max_height=720)
check("区域 + 高度 都进缓存键", kr not in (k720, kfull, stab.cache_key(str(UHD), region=reg)))

print("== 5. 多机位常驻解码 ==")
from PySide6.QtWidgets import QApplication  # noqa: E402

from app.ui import mc_stream  # noqa: E402

app = QApplication.instance() or QApplication([])
check("4K 源缩到 320 宽 → 320×180", mc_stream.scaled_size(str(UHD)) == (320, 180),
      mc_stream.scaled_size(str(UHD)))
check("1080 源缩到 320 宽 → 320×180", mc_stream.scaled_size(str(FHD)) == (320, 180),
      mc_stream.scaled_size(str(FHD)))

frames = []
msgs = []


def on_frame(idx, img):
    frames.append((time.perf_counter(), idx, img.width(), img.height(),
                   int(img.pixel(160, 90))))


def on_fail(idx, msg):
    msgs.append(msg)


st = mc_stream.AngleStream(0, str(UHD))
st.frame.connect(on_frame)
st.failed.connect(on_fail)
st.start()
t_wait = time.perf_counter() + 6.0
while time.perf_counter() < t_wait and not frames:
    app.processEvents()
    time.sleep(0.02)
check("实时管道出画面（没有报错）", bool(frames) and not msgs, f"frames={len(frames)} msgs={msgs}")
if frames:
    check("画面尺寸 320×180", (frames[0][2], frames[0][3]) == (320, 180),
          (frames[0][2], frames[0][3]))
    n_before = len(frames)
    st.seek(4.0)                       # 跳到 4s，应该是另一帧画面
    t_wait = time.perf_counter() + 6.0
    while time.perf_counter() < t_wait and len(frames) == n_before:
        app.processEvents()
        time.sleep(0.02)
    check("seek 之后继续出画面", len(frames) > n_before, len(frames))

st.stop()
st.wait(3000)
check("stop() 之后线程退出", not st.isRunning())

print("== 6. 拼装默认值定稿 + /v1/version 暴露 ==")
from app.api import pipeline, server  # noqa: E402

asm = pipeline.DEFAULT_OPTIONS["assembly"]
check("xfade.dur=0.4", abs(float(asm["xfade"]["dur"]) - 0.4) < 1e-9, asm["xfade"])
check("xfade.max_ratio=0.2", abs(float(asm["xfade"]["max_ratio"]) - 0.2) < 1e-9, asm["xfade"])
check("fade 0.5/0.6", (asm["fade"]["in"], asm["fade"]["out"]) == (0.5, 0.6), asm["fade"])
check("grade=off", asm["grade"] == "off", asm["grade"])
d = server._pipeline_defaults()
check("/v1/version 能给出 assembly 默认值", d.get("assembly") == asm, d.get("assembly"))
d["assembly"]["xfade"]["dur"] = 9.9
check("深拷贝：改回包不污染 DEFAULT_OPTIONS",
      abs(pipeline.DEFAULT_OPTIONS["assembly"]["xfade"]["dur"] - 0.4) < 1e-9)
check("features 声明 assembly_defaults", "assembly_defaults" in server.FEATURES)

print("== 7. 宫格弹窗端到端（offscreen，不开真窗口）==")
from app.model.project import Clip, Project, Track  # noqa: E402
from app.ui.multicam_grid import MulticamGridDialog  # noqa: E402

proj = Project(name="宫格用例", fps=25, canvas_w=1280, canvas_h=720)
tr = Track(kind="video", name="V1", tag="V1")
clip = Clip(id=1, name="多机位片段", track="video", start=0, dur=100,
            multicam={"angles": [{"name": "机位A", "src": str(UHD), "src_in": 0},
                                 {"name": "机位B", "src": str(FHD), "src_in": 0}],
                      "active": 0})
tr.clips.append(clip)
proj.tracks.append(tr)

dlg = MulticamGridDialog(clip, 10, 25.0)
check("弹窗默认走实时解码", dlg.live_on is True)
check("每个机位一条管道", len(dlg.streams) == 2, len(dlg.streams))

t_wait = time.perf_counter() + 10.0
while time.perf_counter() < t_wait and any(c.pix is None for c in dlg.cells):
    app.processEvents()
    time.sleep(0.02)
check("两格都出画面", all(c.pix is not None for c in dlg.cells),
      [c.note for c in dlg.cells])

dlg.follow(60)                          # 跟一次播放头
t_wait = time.perf_counter() + 3.0
while time.perf_counter() < t_wait:
    app.processEvents()
    time.sleep(0.02)
check("follow 之后仍是实时、没退回抓帧", dlg.live_on and bool(dlg.streams))
check("播放头已对齐", dlg.playhead == 60, dlg.playhead)

dlg.close()
app.processEvents()
check("关窗后管道全部停掉", not any(s.isRunning() for s in dlg.streams) and
      len(dlg.streams) == 0, len(dlg.streams))

print(f"\nTOTAL {N} PASS {N - len(FAIL)} FAIL {len(FAIL)}")
if FAIL:
    for f in FAIL:
        print("  -", f)
sys.exit(1 if FAIL else 0)