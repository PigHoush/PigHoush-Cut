"""v0.7.38 快捷键方案切换：剪映（默认）/ FCPX（A 选择 / B 刀片 / N 吸附 / Shift+Delete 波纹删除）。

跑：runtime\\editor-python\\Scripts\\python.exe tools\\_smoke_keyscheme.py
"""
import os
import sys
from pathlib import Path

os.environ.setdefault("PIGCUT_NO_RECOVER", "1")
os.environ.setdefault("PIGCUT_NO_PROXY", "1")

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from app.model.project import Clip  # noqa: E402
from app.ui import keyscheme  # noqa: E402
from app.ui.main_window import MainWindow  # noqa: E402
from app.ui.timeline import TOOL_BLADE, TOOL_SELECT  # noqa: E402

app = QApplication.instance() or QApplication(sys.argv)
PASS = FAIL = 0


def chk(name, cond, extra=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok  {name} {extra}")
    else:
        FAIL += 1
        print(f"  FAIL {name} {extra}")


def keys_of(win, seq):
    """当前方案里有没有这个键序列（用于判断重建结果）"""
    from PySide6.QtGui import QKeySequence
    want = QKeySequence(seq).toString()
    return any(sc.key().toString() == want for sc in win._scs)


def pump(ms=25, times=3):
    """把事件循环抽干净：全量回归时机器被别的用例占满，单次 processEvents 不够。"""
    for _ in range(times):
        app.processEvents()
        QTest.qWait(ms)


def press(win, key, mods=Qt.NoModifier, check=None, tries=4):
    """按键 + 抽事件；check 没达成就在同一个键上重试。

    只重试「按键没生效」，不改键位、不改断言，避免把真回归重试成绿。
    """
    for _ in range(tries):
        win.view.setFocus()
        QTest.keyClick(win.view, key, mods)
        pump()
        if check is None or check():
            return True
    return check() if check else False


def main():
    print("\n=== 1. 表本身 ===")
    chk("默认是剪映", keyscheme.DEFAULT == keyscheme.JIANYING, keyscheme.DEFAULT)
    jy = keyscheme.table(keyscheme.JIANYING)
    fc = keyscheme.table(keyscheme.FCPX)
    chk("剪映没有字母工具键", "tool_blade" not in jy and "tool_select" not in jy)
    chk("FCPX 有 B 刀片", fc["tool_blade"] == ["B"], fc.get("tool_blade"))
    chk("FCPX 有 A 选择", fc["tool_select"] == ["A"], fc.get("tool_select"))
    chk("FCPX 有 N 吸附", fc["snap_toggle"] == ["N"], fc.get("snap_toggle"))
    chk("两套都有 Ctrl+B 分割", jy["split"] == ["Ctrl+B"] and fc["split"] == ["Ctrl+B"])
    chk("未知方案回落剪映", keyscheme.normalize("达芬奇") == keyscheme.JIANYING)

    print("\n=== 2. 主窗默认按剪映建键 ===")
    win = MainWindow()
    win.resize(1500, 900)
    win.show()
    app.processEvents()
    win.view.setFocus()
    chk("方案 = 剪映", win._scheme == keyscheme.JIANYING, win._scheme)
    chk("有 Ctrl+B", keys_of(win, "Ctrl+B"))
    chk("没有单键 B", not keys_of(win, "B"))
    chk("没有单键 A", not keys_of(win, "A"))

    print("\n=== 3. 切到 FCPX：键重建 ===")
    n_before = len(win._scs)
    win.set_shortcut_scheme("FCPX")
    app.processEvents()
    chk("方案 = FCPX", win._scheme == keyscheme.FCPX, win._scheme)
    chk("多了 B", keys_of(win, "B"))
    chk("多了 A", keys_of(win, "A"))
    chk("多了 N", keys_of(win, "N"))
    chk("多了 Shift+Delete", keys_of(win, "Shift+Delete"))
    chk("旧的没泄漏（数量变多）", len(win._scs) > n_before, f"{n_before}->{len(win._scs)}")

    print("\n=== 4. FCPX 键真的生效 ===")
    win._pick_tool(0)
    chk("先回选择工具", win.view.tool == TOOL_SELECT, win.view.tool)
    win.view.setFocus()
    press(win, Qt.Key_B, check=lambda: win.view.tool == TOOL_BLADE)
    chk("按 B 切刀片", win.view.tool == TOOL_BLADE, win.view.tool)
    chk("工具按钮同步选中", win._tool_grp.button(1).isChecked())
    press(win, Qt.Key_A, check=lambda: win.view.tool == TOOL_SELECT)
    chk("按 A 切回选择", win.view.tool == TOOL_SELECT, win.view.tool)
    snap0 = win.view.snap_enabled
    press(win, Qt.Key_N, check=lambda: win.view.snap_enabled != snap0)
    chk("按 N 切吸附", win.view.snap_enabled != snap0, win.view.snap_enabled)

    # Shift+Delete 波纹删除
    win.view.project.track_by_tag("V1").clips = [
        Clip(id=1, name="A", start=0, dur=50, track="video"),
        Clip(id=2, name="B", start=50, dur=50, track="video"),
    ]
    win.view.selection = {1}
    win.view.selectionChanged.emit(1)
    win.view.setFocus()
    press(win, Qt.Key_Delete, Qt.ShiftModifier,
          check=lambda: [(c.start, c.dur)
                         for c in win.view.project.track_by_tag("V1").clips] == [(0, 50)])
    left = [(c.start, c.dur) for c in win.view.project.track_by_tag("V1").clips]
    chk("Shift+Delete 删掉并前移", left == [(0, 50)], left)
    win.view.undo()
    chk("可撤销", len(win.view.project.track_by_tag("V1").clips) == 2)

    print("\n=== 5. 切回剪映：B/A/N 失效，Ctrl+B 还在 ===")
    win.set_shortcut_scheme("剪映")
    app.processEvents()
    chk("方案 = 剪映", win._scheme == keyscheme.JIANYING)
    chk("B 没了", not keys_of(win, "B"))
    chk("Ctrl+B 还在", keys_of(win, "Ctrl+B"))
    win._pick_tool(0)
    win.view.setFocus()
    QTest.keyClick(win.view, Qt.Key_B)
    pump()
    chk("按 B 不再切刀片", win.view.tool == TOOL_SELECT, win.view.tool)

    print("\n=== 6. 方案写进 QSettings ===")
    chk("存的是剪映", win.qs.value("shortcut_scheme") == "剪映",
        win.qs.value("shortcut_scheme"))
    win.set_shortcut_scheme("FCPX")
    chk("存的是 FCPX", win.qs.value("shortcut_scheme") == "FCPX",
        win.qs.value("shortcut_scheme"))
    win.set_shortcut_scheme("剪映")      # 收尾恢复默认，别把用户设置改掉
    win._dirty = False
    win.close()

    print(f"\nPASS {PASS} / FAIL {FAIL}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
