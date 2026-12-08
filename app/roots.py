"""工程根定位：源码跑用仓库根，PyInstaller 打包后用一个可写的“程序根”。

背景：全工程原来到处写 `Path(__file__).resolve().parents[2]`。打包成 exe 后
`__file__` 落在 PyInstaller 的内部目录里，这样算出来的根既不在用户看得见的
位置、也未必可写（Program Files 下更是只读）。所以统一走这里：

1. 环境变量 `PIGCUT_ROOT`（便携版/绿色版用户自定位置）
2. 冻结态（`sys.frozen`）→ exe 所在目录（runtime/、exports/、assets/ 都在旁边）
3. 源码态 → 仓库根（app/ 的上一级）

注意：本模块不 import app 内任何东西，避免循环。
"""
from __future__ import annotations

import os
import sys
from pathlib import Path


def _detect() -> Path:
    env = (os.environ.get("PIGCUT_ROOT") or "").strip().strip('"')
    if env:
        return Path(env).expanduser().resolve()
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[1]


ROOT = _detect()
