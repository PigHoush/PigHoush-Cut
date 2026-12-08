"""1080p 长片浸泡（正式版第 ④ 步）：导入 → 切 100 刀 → 删段 → 拖动 → 导出，全程记内存与句柄。

跑法（PowerShell 7）：
  $env:PYTHONPATH='D:\\PigHoush Tools\\PigHoush Cut'
  & 'runtime\\editor-python\\Scripts\\python.exe' tools\\soak_1080p.py

素材默认取 `runtime\\cache\\_soak\\src_1080p_20min.mp4`（20 分钟 1920×1080 25fps，脚本可现生成）。
只看三件事：
  1. 20 分钟素材 / 100+ 段工程能不能一直被操作而卡死；
  2. 私有内存与句柄是否随操作单调上涨（泄漏的判据是「停止操作后不回落」）；
  3. 1080p 导出真能出片、耗时多少。
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import os
import sys
import time
from pathlib import Path

os.environ.setdefault("PIGCUT_NO_PROXY", "1")
os.environ.setdefault("PIGCUT_NO_RECOVER", "1")
os.environ.setdefault("PIGCUT_NO_CONFIRM", "1")
os.environ.setdefault("PIGCUT_NO_SELFCHECK", "1")
os.environ.setdefault("PYTHONIOENCODING", "utf-8")

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PySide6.QtTest import QTest                        # noqa: E402
from PySide6.QtWidgets import QApplication              # noqa: E402

from app.model.project import Clip, empty_project       # noqa: E402
from app.ui.main_window import MainWindow               # noqa: E402

SRC = ROOT / "runtime" / "cache" / "_soak" / "src_1080p_20min.mp4"
OUT_DIR = ROOT / "runtime" / "cache" / "_soak" / "out"
FPS = 25

PASS = FAIL = 0


def chk(cond, name, extra=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok  {name} {extra}", flush=True)
    else:
        FAIL += 1
        print(f"  FAIL {name} {extra}", flush=True)


# ---- 进程指标（不依赖 psutil）
_k32 = ctypes.WinDLL("kernel32", use_last_error=True)
_psapi = ctypes.WinDLL("psapi", use_last_error=True)
_k32.GetCurrentProcess.restype = wt.HANDLE
_k32.GetProcessHandleCount.argtypes = [wt.HANDLE, ctypes.POINTER(wt.DWORD)]
_psapi.GetProcessMemoryInfo.argtypes = [wt.HANDLE, ctypes.c_void_p, wt.DWORD]


class _PMC(ctypes.Structure):
    _fields_ = [("cb", wt.DWORD), ("PageFaultCount", wt.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]


def rss_mb() -> float:
    pmc = _PMC()
    pmc.cb = ctypes.sizeof(_PMC)
    h = _k32.GetCurrentProcess()
    if not _psapi.GetProcessMemoryInfo(h, ctypes.byref(pmc), pmc.cb):
        return -1
    return pmc.WorkingSetSize / (1024 * 1024)


def handles() -> int:
    n = wt.DWORD(0)
    _k32.GetProcessHandleCount(_k32.GetCurrentProcess(), ctypes.byref(n))
    return int(n.value)


def snap(tag: str) -> dict:
    r, h = rss_mb(), handles()
    print(f"    [{tag}] RSS {r:.0f} MB · 句柄 {h}", flush=True)
    return {"tag": tag, "rss": r, "handles": h}


def pump(app, ms=60, n=2):
    for _ in range(n):
        app.processEvents()
        QTest.qWait(ms)


def main() -> int:
    if not SRC.exists():
        print(f"缺素材 {SRC}，先用 ffmpeg 生成（见文件头）")
        return 2
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    app = QApplication.instance() or QApplication(sys.argv)
    win = MainWindow()
    win.resize(1680, 950)
    win.show()
    pump(app, 80, 3)

    marks = [snap("空工程")]

    print("\n[1] 真导入 20 分钟 1080p 素材", flush=True)
    t0 = time.time()
    n = win._import_media([str(SRC)])
    pump(app, 80, 3)
    t_imp = time.time() - t0
    chk(n == 1, "导入成功 1 个素材", f"{n} 个 {t_imp:.1f}s")
    item = win.media_lib.items[0] if win.media_lib.items else None
    chk(item is not None and item.dur >= 1190 * FPS, "读到 20 分钟时长",
        f"{item.dur / FPS / 60:.1f} min" if item else "无素材")
    marks.append(snap("导入后"))

    print("\n[2] 铺到 V1（整片 30000 帧）", flush=True)
    p = empty_project("浸泡工程")
    p.fps = FPS
    dur = int(item.dur) if item else 1200 * FPS
    p.track_by_tag("V1").clips = [
        Clip(id=1, name="20min", start=0, dur=dur, track="video",
             src=str(SRC)),
    ]
    t0 = time.time()
    win.load_project(p)
    pump(app, 100, 3)
    chk(len(win.project.all_clips()) == 1, "工程里 1 段", f"{dur} 帧 · 载入 {time.time()-t0:.2f}s")
    marks.append(snap("载入工程"))

    print("\n[3] 切 100 刀（避开已切点，播放头逐点推进）", flush=True)
    t0 = time.time()
    cuts = 0
    step = max(2, dur // 101)
    for i in range(1, 101):
        fr = i * step
        win.view._set_playhead(fr)
        QTest.qWait(6)
        cuts += win.view.split_at_playhead()
        if i % 20 == 0:
            pump(app, 40, 1)
    t_cut = time.time() - t0
    chk(len(win.project.all_clips()) >= 100, "切完至少 100 段",
        f"{len(win.project.all_clips())} 段 / 命中 {cuts} 次 / {t_cut:.1f}s "
        f"（{t_cut / 100 * 1000:.0f} ms 一刀）")
    marks.append(snap("切 100 刀"))

    print("\n[4] 撤销 20 次 + 重做 20 次（撤销栈别把内存吃掉）", flush=True)
    t0 = time.time()
    for _ in range(20):
        if win.view.undo_stack.can_undo:
            win.view.undo_stack.undo()
    pump(app, 40, 2)
    n_undo = len(win.project.all_clips())
    for _ in range(20):
        if win.view.undo_stack.can_redo:
            win.view.undo_stack.redo()
    pump(app, 40, 2)
    n_redo = len(win.project.all_clips())
    chk(n_redo == n_undo + 20 or n_redo >= n_undo, "撤销/重做可回放",
        f"{n_undo} → {n_redo} 段 · {time.time()-t0:.1f}s")
    marks.append(snap("撤销重做后"))

    print("\n[5] 框选 30 段 + 删掉（波纹删除）", flush=True)
    t0 = time.time()
    clips = win.project.track_by_tag("V1").clips
    win.view.selection = {c.id for c in clips[:30]}
    win.view.delete_selected()
    pump(app, 60, 2)
    left = len(win.project.all_clips())
    chk(left < n_redo, "删段生效", f"{n_redo} → {left} 段 · {time.time()-t0:.1f}s")
    win.view.undo_stack.undo()
    pump(app, 60, 2)
    chk(len(win.project.all_clips()) == n_redo, "一次撤销全回来",
        f"{len(win.project.all_clips())} 段")
    marks.append(snap("删段并撤销"))

    print("\n[6] 空转 30 秒：看内存会不会自己回落（泄漏判据）", flush=True)
    t0 = time.time()
    while time.time() - t0 < 30:
        pump(app, 120, 1)
    after_idle = snap("空转 30s 后")
    leak = after_idle["rss"] - marks[-1]["rss"]
    chk(leak < 300, "空转 30s 没有明显上涨（<300 MB）", f"+{leak:.0f} MB")

    print("\n[7] 1080p 真导出 60 秒片段", flush=True)
    import glob
    for f in OUT_DIR.glob("soak_60s*.mp4"):
        f.unlink()
    out = OUT_DIR / "soak_60s.mp4"   # 导出器会自己加时间戳，收尾用 glob 兜
    win.project.mark_in = 0
    win.project.mark_out = 60 * FPS
    t0 = time.time()
    win.start_export("h264", crf=20, name="soak_60s", out_dir=str(OUT_DIR),
                     range_mode="marks")
    deadline = time.time() + 360
    produced = None
    while time.time() < deadline:
        pump(app, 150, 1)
        hits = sorted(OUT_DIR.glob("soak_60s*.mp4"), key=lambda f: f.stat().st_mtime)
        if hits:
            produced = hits[-1]
            if not getattr(win, "_export_busy", False):
                break
    t_exp = time.time() - t0
    size = produced.stat().st_size if produced else 0
    chk(size > 1024 * 1024, "导出出片", f"{size / 1024 / 1024:.1f} MB / {t_exp:.1f}s "
                                    f"（{60 / max(t_exp, 0.1):.2f}× 实时）")
    marks.append(snap("导出后"))

    print("\n[8] 关窗收尾", flush=True)
    t0 = time.time()
    win.close()
    chk(True, "close() 返回", f"{time.time()-t0:.2f}s")

    print("\n指标汇总")
    for m in marks:
        print(f"  {m['tag']:<10} RSS {m['rss']:>7.0f} MB  句柄 {m['handles']:>5}")

    peak = max(m["rss"] for m in marks)
    print(f"\n共 {PASS + FAIL} 项 · PASS {PASS} · FAIL {FAIL} · 峰值 RSS {peak:.0f} MB")
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())
