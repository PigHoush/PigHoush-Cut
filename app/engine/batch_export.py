"""v0.7.25 批量导出：把多个 .otio 工程按同一套 H.264 参数顺序导出。

设计
- 每个工程独立 `otio.load`，输出名取工程名；重名自动 `_2/_3`，绝不覆盖已有文件
- 复用 `Compositor.build_cmd(profile="export")`，与单工程导出同一条渲染链
- 后台 QThread 串行跑 ffmpeg，支持取消当前任务；失败工程跳过，不影响后续
- 失败或取消会删掉半成品，避免留下打不开的 mp4
"""
from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Iterable

from PySide6.QtCore import QThread, Signal

from .compositor import Compositor
from ..io import otio


def _safe_stem(name: str) -> str:
    bad = '<>:"/\\|?*'
    s = "".join("_" if ch in bad else ch for ch in str(name or "").strip())
    s = " ".join(s.split()).strip(" .")
    return s[:80] or "未命名工程"


def _unique_out(out_dir: Path, stem: str) -> Path:
    out = out_dir / f"{stem}.mp4"
    n = 2
    while out.exists():
        out = out_dir / f"{stem}_{n}.mp4"
        n += 1
    return out


class BatchExportWorker(QThread):
    tick = Signal(int, int, str)              # 已完成, 总数, 当前工程名
    fileDone = Signal(str, str, bool, str)    # 源工程, 成片, 成功?, 错误
    done = Signal(int, int, list)             # 成功数, 失败数, 成片列表

    def __init__(self, paths: Iterable[str | Path], out_dir: str | Path,
                 root: str | Path, parent=None):
        super().__init__(parent)
        self.paths = [Path(p) for p in paths]
        self.out_dir = Path(out_dir)
        self.root = Path(root)
        self._cancel = False
        self._proc: subprocess.Popen | None = None
        self.outs: list[str] = []

    def cancel(self):
        self._cancel = True
        p = self._proc
        if p is not None and p.poll() is None:
            try:
                p.terminate()
            except OSError:
                pass

    def _run_one(self, i: int, path: Path) -> tuple[bool, str, str]:
        name = path.stem
        try:
            project = otio.load(path)
            name = project.name or path.stem
            self.out_dir.mkdir(parents=True, exist_ok=True)
            out = _unique_out(self.out_dir, _safe_stem(name))
            ass = self.root / "runtime" / "cache" / f"batch_{out.stem}.ass"
            comp = Compositor(self.root, self.root / "runtime" / "cache")
            args = comp.build_cmd(project, out, profile="export", ass_out=ass)
            kw = {}
            if hasattr(subprocess, "CREATE_NO_WINDOW"):
                kw["creationflags"] = subprocess.CREATE_NO_WINDOW
            self._proc = subprocess.Popen(args, stdout=subprocess.DEVNULL,
                                          stderr=subprocess.PIPE, text=True,
                                          encoding="utf-8", errors="replace", **kw)
            _stdout, err = self._proc.communicate()
            rc = self._proc.returncode
            self._proc = None
            if self._cancel:
                out.unlink(missing_ok=True)
                return False, str(out), "已取消"
            if rc != 0:
                out.unlink(missing_ok=True)
                tail = " | ".join((err or "").strip().splitlines()[-4:])
                return False, str(out), f"ffmpeg 失败：{tail or rc}"
            if not out.exists() or out.stat().st_size <= 1024:
                out.unlink(missing_ok=True)
                return False, str(out), "输出为空"
            self.outs.append(str(out))
            return True, str(out), ""
        except Exception as e:                        # noqa: BLE001
            if self._proc is not None:
                try:
                    self._proc.terminate()
                except OSError:
                    pass
                self._proc = None
            return False, "", f"{type(e).__name__}: {e}"

    def run(self):
        total = len(self.paths)
        ok_n = fail_n = 0
        for i, path in enumerate(self.paths):
            if self._cancel:
                break
            self.tick.emit(i, total, path.stem)
            ok, out, msg = self._run_one(i, path)
            if ok:
                ok_n += 1
            else:
                fail_n += 1
            self.fileDone.emit(str(path), out, ok, msg)
            self.tick.emit(i + 1, total, path.stem)
            if self._cancel:
                break
        self.done.emit(ok_n, fail_n, list(self.outs))
