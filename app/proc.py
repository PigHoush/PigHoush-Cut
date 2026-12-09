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

所以本模块做两件事：
1. 给所有 subprocess 调用补上这个标志（`run` / `popen`）；
2. **唯一的 ffmpeg / ffprobe 定位**（`tool()`）——以前 onset / speakers / sync /
   ai_jobs / selfcheck / io.probe 各抄一份，语义还不一致（有的只查 PATH，有的
   回退到 runtime\ffmpeg，而那个目录长期是空的）。
"""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path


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


# ---------- 外部工具定位（唯一一份） ----------
def _exe(name: str) -> str:
    return f"{name}.exe" if os.name == "nt" else name


def tool_candidates(name: str):
    """按优先级产出候选路径：环境变量/config.json → 工程内 runtime\ffmpeg\bin → PATH → 常见安装位。"""
    from .config import load as _load_cfg   # 局部 import：避免模块级循环
    from .roots import ROOT

    exe = _exe(name)
    env = (os.environ.get("PIGCUT_FFMPEG") or "").strip().strip('"')
    if not env:
        try:
            env = str(_load_cfg().get("ffmpeg") or "").strip().strip('"')
        except Exception:                   # noqa: BLE001 —— 配置读不出来就走默认链
            env = ""
    if env:
        p = Path(env)
        if p.is_dir():
            yield p / exe
        else:
            # 指向 ffmpeg.exe 时，ffprobe 取同目录同名不同工具
            yield p.with_name(exe) if p.name.lower() != exe.lower() else p
    yield ROOT / "runtime" / "ffmpeg" / "bin" / exe
    w = shutil.which(name)
    if w:
        yield Path(w)
    if os.name == "nt":
        yield Path(r"C:\ffmpeg\bin") / exe
    else:
        yield Path("/usr/bin") / name


def tool_or_none(name: str) -> str | None:
    """找得到就返回绝对路径，找不到返回 None（自检用，不抛）。"""
    for p in tool_candidates(name):
        try:
            if p.exists() and p.is_file():
                return str(p)
        except OSError:
            continue
    return None


def tool(name: str) -> str:
    """同 tool_or_none，但找不到直接抛 RuntimeError（调用点只接一种异常）。"""
    got = tool_or_none(name)
    if got:
        return got
    raise RuntimeError(
        f"找不到 {name}：请把 ffmpeg.exe/ffprobe.exe 放到 "
        f"{os.path.join('runtime', 'ffmpeg', 'bin')}，或设环境变量 PIGCUT_FFMPEG 指向它")
