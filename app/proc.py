"""外部进程统一入口：Windows 下所有 ffmpeg / ffprobe / 命令行子进程都从这里起。

为什么要有这么一个薄层：
`CREATE_NO_WINDOW` 只在父进程**没有**控制台时才有意义——打包后的
`PigHoushCut.exe` 是 GUI 子系统、没有控制台，这时每个不带这个标志的
`subprocess.Popen` 都会新开一个黑色控制台窗口，在导入素材、暂停贴一帧
静帧这类高频路径上就是满屏黑窗闪。

实测（`tools/_diag_console_1209.py`，用 pythonw 当无控制台父进程）：

| 起法 | 可见控制台窗口 |
|---|---|
| `subprocess.Popen(...)` 默认 | 1 个（黑窗闪一下） |
| `subprocess.Popen(..., creationflags=CREATE_NO_WINDOW)` | 0 |
| `QProcess.start(...)` | 0（Qt 自己处理了，不用管） |

所以本模块只做一件事：给所有 subprocess 调用补上这个标志，
不要把调用点各写一份 `hasattr(subprocess, "CREATE_NO_WINDOW")`。
"""
from __future__ import annotations

import os
import subprocess


def no_window() -> dict:
    """返回该补的 kwargs；非 Windows 返回空 dict。"""
    if os.name != "nt":
        return {}
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return {"creationflags": flags} if flags else {}


def _merged(kw: dict) -> dict:
    out = dict(kw)
    for k, v in no_window().items():
        out.setdefault(k, v)
    return out


def run(cmd, **kw):
    """同 subprocess.run，但不弹控制台窗口。"""
    return subprocess.run(cmd, **_merged(kw))


def popen(cmd, **kw):
    """同 subprocess.Popen，但不弹控制台窗口。"""
    return subprocess.Popen(cmd, **_merged(kw))
