"""v0.8.2 素材库空文件夹落盘冒烟（2026-12-09）。

v0.7.88 建的空文件夹只存在 `MediaLibrary.extra_folders` 这个内存 set 里，
关软件 / 换工程就没了。v0.8.2 改成建完即写 QSettings（键 `medialib/extra_folders`）。

跑法：python -u tools\\_smoke_v082_folders.py
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("PIGCUT_NO_PROXY", "1")
os.environ.setdefault("PIGCUT_THEME", "dark")
os.environ.setdefault("OPENCV_LOG_LEVEL", "ERROR")

from PySide6.QtCore import QSettings                       # noqa: E402
from PySide6.QtWidgets import QApplication                 # noqa: E402

from app.ui.media_library import MediaLibrary, FOLDERS_KEY  # noqa: E402

PASS, FAIL = [], []


def ok(cond, name, extra=""):
    (PASS if cond else FAIL).append(name)
    print(("  PASS  " if cond else "  FAIL  ") + name + (f"  {extra}" if extra and not cond else ""))


def main():
    app = QApplication.instance() or QApplication([])
    qs = QSettings("PigHoush", "PigHoushCut")
    old = qs.value(FOLDERS_KEY, None)
    try:
        qs.remove(FOLDERS_KEY)
        lib1 = MediaLibrary([])
        ok(lib1.folder_rows() == [], "干净起点：没有文件夹")

        lib1.add_folder("院景")
        lib1.add_folder("院景/内景")
        lib1.add_folder("   ")                       # 空白名应被清洗掉
        names1 = [r[0] for r in lib1.folder_rows()]
        ok(names1 == ["院景", "院景/内景"], "建完立刻出现在下拉里", str(names1))

        # 模拟「关软件再开」：新实例只能从 QSettings 读
        lib2 = MediaLibrary([])
        names2 = [r[0] for r in lib2.folder_rows()]
        ok(names2 == ["院景", "院景/内景"], "重启后空文件夹仍在（落盘生效）", str(names2))
        ok("" not in names2, "空白名没有落盘", str(names2))

        # 再加一个，再开一次，旧的必须还在（不是覆盖式丢历史）
        lib2.add_folder("外景")
        lib3 = MediaLibrary([])
        names3 = [r[0] for r in lib3.folder_rows()]
        ok(names3 == ["院景", "院景/内景", "外景"] or
           set(names3) == {"院景", "院景/内景", "外景"},
           "追加后旧文件夹不丢", str(names3))
    finally:
        if old is None:
            qs.remove(FOLDERS_KEY)
        else:
            qs.setValue(FOLDERS_KEY, old)
        qs.sync()

    print(f"\n合计 {len(PASS) + len(FAIL)} 项，PASS {len(PASS)}，FAIL {len(FAIL)}")
    for f in FAIL:
        print("  FAIL " + f)
    return 0 if not FAIL else 1


if __name__ == "__main__":
    sys.exit(main())
