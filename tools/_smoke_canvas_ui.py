"""画布比例 UI 层冒烟（补 #433 的 UI 部分）。

`_smoke_canvas.py` 已覆盖引擎侧（成片尺寸 / 留边 / 背景三态 / 序列化 / 缓存签名），
本脚本补 UI 那一半：

1. 菜单「画面比例」入口 -> set_canvas 生效，预览舞台尺寸同步
2. 一步撤销（BatchCommand 包 canvas_w/canvas_h，不是两步）
3. undo / redo 连预览一起回
4. 奇数取偶、越界夹取、同值不压栈
5. 背景填充一条撤销
6. 菜单勾选同步
7. 拖动静帧按画布比例缩（竖屏不被拉成横版）

跑：python tools/_smoke_canvas_ui.py
"""
import os
import sys

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from app.ui.main_window import MainWindow, setup_app  # noqa: E402

PASS = 0
FAIL = 0


def check(name, cond, extra=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok  {name} {extra}")
    else:
        FAIL += 1
        print(f"  FAIL {name} {extra}")


def main() -> int:
    app = QApplication(sys.argv)
    setup_app(app)
    win = MainWindow()
    win.setAttribute(Qt.WA_DontShowOnScreen, True)
    win.resize(1680, 1010)
    win.show()
    proj = win.project
    stack = win.view.undo_stack

    print("\n=== 1. 初始 ===")
    check("默认 1920×1080", proj.canvas() == (1920, 1080), str(proj.canvas()))
    depth0 = len(stack._undo)
    check("菜单有画面比例子项", len(win._canvas_menu.actions()) >= 2,
          f"{len(win._canvas_menu.actions())} 项")

    print("\n=== 2. 切 9:16 ===")
    win.set_canvas(1080, 1920)
    check("工程画布变了", proj.canvas() == (1080, 1920), str(proj.canvas()))
    check("预览舞台跟着变", (win.stage._cw, win.stage._ch) == (1080, 1920),
          f"{win.stage._cw}×{win.stage._ch}")

    print("\n=== 3. 撤销栈 ===")
    check("只压一条", len(stack._undo) == depth0 + 1, f"+{len(stack._undo) - depth0}")

    print("\n=== 4. undo / redo ===")
    win._undo_edit()
    check("撤销回 1920×1080", proj.canvas() == (1920, 1080), str(proj.canvas()))
    check("舞台跟着回", (win.stage._cw, win.stage._ch) == (1920, 1080),
          f"{win.stage._cw}×{win.stage._ch}")
    win._redo_edit()
    check("重做回 1080×1920", proj.canvas() == (1080, 1920), str(proj.canvas()))

    print("\n=== 5. 夹取 ===")
    win.set_canvas(1081, 1921)
    check("奇数取偶", proj.canvas() == (1080, 1920), str(proj.canvas()))
    win.set_canvas(20, 9999)
    check("越界夹到 64..7680", proj.canvas() == (64, 7680), str(proj.canvas()))

    print("\n=== 6. 同值不压栈 ===")
    n_before = len(stack._undo)
    win.set_canvas(*proj.canvas())
    check("同值不压栈", len(stack._undo) == n_before, f"{len(stack._undo)} == {n_before}")

    print("\n=== 7. 背景填充一条撤销 ===")
    win.set_canvas(1080, 1920)
    n_after_canvas = len(stack._undo)
    win.set_bg_fill("blur")
    check("背景改 blur", str(proj.bg_fill) == "blur", str(proj.bg_fill))
    check("背景只压一条", len(stack._undo) == n_after_canvas + 1,
          f"+{len(stack._undo) - n_after_canvas}")
    win._undo_edit()
    check("撤销回原背景", str(proj.bg_fill) == "black", str(proj.bg_fill))
    win._redo_edit()
    check("重做回 blur", str(proj.bg_fill) == "blur", str(proj.bg_fill))

    print("\n=== 8. 菜单勾选同步 ===")
    win._sync_canvas_menu()
    hit = [a.text() for a in win._canvas_menu.actions() if a.isChecked()]
    check("当前画布被勾上", len(hit) == 1 and "1080×1920" in hit[0], str(hit))

    print("\n=== 9. 拖动静帧比例 ===")
    w_draft, h_draft = win._still_canvas(final=False)
    check("草稿长边 640", max(w_draft, h_draft) == 640, f"{w_draft}×{h_draft}")
    check("竖屏不被拉横", h_draft > w_draft, f"{w_draft}×{h_draft}")
    w_final, h_final = win._still_canvas(final=True)
    check("终稿长边 1280", max(w_final, h_final) == 1280, f"{w_final}×{h_final}")

    win.hide()
    print(f"\nPASS={PASS} FAIL={FAIL}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
