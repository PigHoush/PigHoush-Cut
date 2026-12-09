"""v0.8.9 端到端：真主窗里单段素材应不再烘合成，直接播源片。

跑：runtime\\editor-python\\Scripts\\python.exe tools\\_audit_direct_ui_1209.py
"""
import os
import sys
import time
from pathlib import Path

os.environ.setdefault("PIGCUT_NO_RECOVER", "1")
os.environ.setdefault("PIGCUT_NO_PROXY", "1")
os.environ.setdefault("PIGCUT_NO_CONFIRM", "1")

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QEventLoop, Qt, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from app.model.project import empty_project  # noqa: E402
from app.ui.main_window import MainWindow, setup_app  # noqa: E402

SRC = ROOT / "runtime" / "cache" / "_diag" / "src_1080.mp4"
PASS = FAIL = 0


def ensure_src():
    """v0.8.14：素材不再寄存在 runtime\\cache 顶层（v0.8.13 的 misc 会清掉 `_` 开头的测试产物），
    每次自己生成 1920×1080 / 30fps / 20s。"""
    if SRC.exists() and SRC.stat().st_size > 0:
        return
    from app import proc
    SRC.parent.mkdir(parents=True, exist_ok=True)
    proc.run([proc.tool("ffmpeg"), "-y", "-hide_banner", "-loglevel", "error",
              "-f", "lavfi", "-i", "testsrc2=size=1920x1080:rate=30:duration=20",
              "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "23", str(SRC)], timeout=120)


def chk(name, cond, extra=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok  {name} {extra}")
    else:
        FAIL += 1
        print(f"  FAIL {name} {extra}")


def pump(ms):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def main():
    ensure_src()
    app = QApplication(sys.argv)
    setup_app(app)
    win = MainWindow()
    win.setAttribute(Qt.WA_DontShowOnScreen, True)
    win.resize(1680, 1010)
    win.show()
    pump(150)

    p = empty_project("direct")
    p.fps = 30
    win.view.project = p
    win.project = p
    win.view.fps = 30
    win.comp.project = p

    it = type("I", (), {})()
    it.name, it.dur, it.src, it.path, it.kind = "s", 600, str(SRC), str(SRC), "video"
    it.offset, it.in_, it.id, it.w, it.h, it.fps = 0, 0, None, 1920, 1080, 30
    c = win.view.insert_media(it)
    chk("插入到 V1 且起点 0", c is not None and int(c.start) == 0)

    t0 = time.perf_counter()
    got = []
    win._ensure_composite(lambda path: got.append(path))
    dt = time.perf_counter() - t0
    chk("走直通（未烘合成）", bool(getattr(win, "_comp_direct", False)), f"{dt * 1000:.0f} ms")
    chk("回调拿到的是源片", bool(got) and str(SRC).lower() in got[0].lower(), got[:1])
    chk("耗时 < 400 ms（原来要 4 s 级）", dt < 0.4, f"{dt * 1000:.0f} ms")

    win._play_timeline(got[0])
    pump(300)
    pl = win.stage.player
    chk("mpv 已装片", pl.ready and win.stage._loaded)
    pos0 = pl.position
    t_end = time.time() + 5.0
    while time.time() < t_end:
        pump(120)
        if pl.position > pos0 + 0.2:
            break
    chk("直通也能播", pl.position > pos0 + 0.2, f"{pos0:.2f}→{pl.position:.2f}")

    # 暂停：时间轴模式不该再起 ffmpeg 渲静帧
    def stills():
        d = ROOT / "runtime" / "cache"
        return len([p for p in d.rglob("*") if p.is_file() and p.stem.startswith("still")]) if d.exists() else 0

    n_still0 = stills()
    t1 = time.perf_counter()
    win._toggle_play()
    pump(250)
    dt2 = time.perf_counter() - t1
    chk("暂停没新建静帧文件", stills() == n_still0, f"{n_still0}→{stills()}")
    chk("暂停没起合成任务", not win._comp_busy)
    chk("暂停耗时 < 450 ms（mpv 停帧+UI 刷新抖动）", dt2 < 0.45, f"{dt2 * 1000:.0f} ms")

    # 加一点调色 → 必须退回合成
    c.saturation = 0.6
    from app.engine.compositor import plain_preview_src
    chk("加调色后退回合成", plain_preview_src(p) is None)

    win.hide()
    print(f"PASS={PASS} FAIL={FAIL}")
    os._exit(0 if FAIL == 0 else 1)


if __name__ == "__main__":
    main()
