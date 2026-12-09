"""撤销栈深度（config.json `undo_depth`）冒烟。

规矩：不污染用户 config.json —— 全程备份，end 恢复；真窗口那一段才临时写盘。

跑：python tools/_smoke_undo_depth.py
"""
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import config as cfgmod  # noqa: E402
from app.model.commands import UndoStack  # noqa: E402
from app.model.project import empty_project  # noqa: E402

PASS = FAIL = 0
CFG_PATH = ROOT / "config.json"


def chk(name, ok, extra=""):
    global PASS, FAIL
    if ok:
        PASS += 1
        print(f"  ok  {name} {extra}")
    else:
        FAIL += 1
        print(f"  FAIL {name} {extra}")


def main() -> int:
    backup = CFG_PATH.read_text(encoding="utf-8") if CFG_PATH.exists() else None

    def fake(values):
        """绕过磁盘：直接替换 lru_cache 里的文件内容。"""
        cfgmod._file_values = lambda: dict(values)

    print("\n=== 1. num() 取值 / 夹取 / 坏值 ===")
    fake({"undo_depth": 200})
    chk("默认 200", cfgmod.num("undo_depth", 200, 20, 5000) == 200)
    fake({"undo_depth": 50})
    chk("读 50", cfgmod.num("undo_depth", 200, 20, 5000) == 50)
    fake({"undo_depth": 10})
    chk("太小夹到 20", cfgmod.num("undo_depth", 200, 20, 5000) == 20)
    fake({"undo_depth": 99999})
    chk("太大夹到 5000", cfgmod.num("undo_depth", 200, 20, 5000) == 5000)
    fake({"undo_depth": "abc"})
    chk("坏值回默认 200", cfgmod.num("undo_depth", 200, 20, 5000) == 200)
    fake({"undo_depth": " 120 "})
    chk("字符串 + 空格也认", cfgmod.num("undo_depth", 200, 20, 5000) == 120)
    fake({})
    chk("缺字段回默认", cfgmod.num("undo_depth", 200, 20, 5000) == 200)

    print("\n=== 2. 环境变量优先 ===")
    fake({"undo_depth": 50})
    os.environ["PIGCUT_UNDO_DEPTH"] = "120"
    try:
        chk("env 120 盖过文件 50", cfgmod.num("undo_depth", 200, 20, 5000) == 120)
    finally:
        os.environ.pop("PIGCUT_UNDO_DEPTH", None)
    chk("env 去掉后回文件值", cfgmod.num("undo_depth", 200, 20, 5000) == 50)

    print("\n=== 3. 栈真的按 depth 截断 ===")
    st = UndoStack(depth=50)
    proj = empty_project("undo")
    from app.model.commands import SetProjectAttr
    for i in range(60):
        st.push(SetProjectAttr(project=proj, attr="fps", before=float(i), after=float(i + 1)), execute=False)
    chk("压 60 条只留 50", len(st._undo) == 50, len(st._undo))
    chk("留下的是最新的（早的 10 条被挤掉）", st._undo[0].after == 11.0, st._undo[0].after)
    chk("栈尾是最新一条", st._undo[-1].after == 60.0, st._undo[-1].after)

    print("\n=== 4. 真窗口接线（临时写 config.json） ===")
    try:
        # 前面用 lambda 顶掉过 _file_values，先重新 import 拿回 lru_cache 版
        import importlib
        import app.config as _c
        cfg2 = importlib.reload(_c)

        CFG_PATH.write_text(json.dumps({"undo_depth": 120}, ensure_ascii=False, indent=2) + "\n",
                            encoding="utf-8", newline="\n")
        cfg2.reload()

        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QApplication
        import app.ui.main_window as mw
        app = QApplication.instance() or QApplication(sys.argv)
        mw.setup_app(app)
        win = mw.MainWindow()
        win.setAttribute(Qt.WA_DontShowOnScreen, True)
        win.resize(1680, 1010)
        win.show()
        win.load_project(empty_project("undo2"))
        chk("load_project 后栈深 120", win.view.undo_stack.depth == 120, win.view.undo_stack.depth)

        CFG_PATH.write_text(json.dumps({"undo_depth": 40}, ensure_ascii=False, indent=2) + "\n",
                            encoding="utf-8", newline="\n")
        cfg2.reload()
        chk("_undo_depth() 跟着读 40", win._undo_depth() == 40, win._undo_depth())
        win.load_project(empty_project("undo3"))
        chk("再载工程栈深 40", win.view.undo_stack.depth == 40, win.view.undo_stack.depth)
        win.hide()
    finally:
        if backup is None:
            CFG_PATH.write_text(json.dumps({"undo_depth": 200}, ensure_ascii=False, indent=2) + "\n",
                                encoding="utf-8", newline="\n")
        else:
            CFG_PATH.write_text(backup, encoding="utf-8", newline="")
        cfgmod.reload()
        print("\n  config.json 已恢复：undo_depth =", json.loads(CFG_PATH.read_text(encoding="utf-8")).get("undo_depth"))

    print(f"\nPASS={PASS} FAIL={FAIL}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    code = main()
    sys.exit(code)
