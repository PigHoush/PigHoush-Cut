"""多机位实时解码（v0.8.56）

v0.7.91 的多机位宫格是「每次跟随播放头就为每一格起一个 ffmpeg 抓一帧」：
一次 seek 是 3 个进程 + 3 次解码器冷启动，1080p/4K 素材上一格 200~600 ms，
播放时宫格永远慢半拍、还会把机械盘 seek 打满。

这里换成**每个机位一条常驻解码管道**：ffmpeg 只起一次，
`-ss` 定位后把 `scale=CELL_W:-2,fps=<cap>` 的 rawvideo 持续吐到管道里，
读线程按帧读、有位移就丢掉旧帧（永远只显示最新一帧）。
改播放头不是重启解码器抓一帧，而是让管道从新时间点重新开始 ——
冷启动从「每帧一次」降到「每次跳转一次」。

几个刻意的取舍：
- 只吃画面（`-an`），宫格不需要声音；
- 上限帧率默认 15（`MAX_FPS`），宫格 320px 宽，再高眼睛看不出、CPU 白烧；
- rawvideo rgb24 不做二次转码，省掉 JPEG 编解码那一趟；
- 所有子进程都带 `CREATE_NO_WINDOW`，不弹黑窗。
"""
from __future__ import annotations

import json
import subprocess

from PySide6.QtCore import QThread, Signal
from PySide6.QtGui import QImage

CELL_W = 320          # 单格解码宽度（与 multicam_grid.CELL_W 同口径）
MAX_FPS = 15          # 宫格刷新上限：够顺、又不至于把三条管道跑满核


def _ffmpeg() -> str:
    """优先用工程自带的 ffmpeg（runtime\\ffmpeg\\bin），找不到再吃 PATH。"""
    try:
        from ..proc import tool          # 延迟 import：单元测试里不需要 Qt
        return tool("ffmpeg")
    except Exception:                    # noqa: BLE001
        return "ffmpeg"


def scaled_size(src: str, width: int = CELL_W) -> tuple[int, int]:
    """源尺寸 → 缩到 `width` 宽后的 (宽, 高)，高取偶；读不到返回 (0, 0)。"""
    try:
        r = subprocess.run(
            [_probe(),
             "-v", "error", "-select_streams", "v:0",
             "-show_entries", "stream=width,height", "-of", "json", str(src)],
            capture_output=True, text=True, timeout=20,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        d = json.loads(r.stdout or "{}")
        s = (d.get("streams") or [{}])[0]
        w, h = int(s.get("width") or 0), int(s.get("height") or 0)
    except Exception:                    # noqa: BLE001
        return 0, 0
    if w <= 0 or h <= 0:
        return 0, 0
    w2 = max(2, int(width) - int(width) % 2)
    h2 = max(2, int(round(h * w2 / float(w))))
    return w2, h2 - h2 % 2


def _probe() -> str:
    try:
        from ..proc import tool
        return tool("ffprobe")
    except Exception:                    # noqa: BLE001
        return "ffprobe"


class AngleStream(QThread):
    """一个机位的常驻解码管道。frame 只在有画面时发（丢掉中间帧）。"""

    frame = Signal(int, QImage)          # (机位序号, 画面)
    failed = Signal(int, str)

    def __init__(self, index: int, src: str, width: int = CELL_W,
                 max_fps: int = MAX_FPS, parent=None):
        super().__init__(parent)
        self.index = int(index)
        self.src = str(src or "")
        self.width = int(width or CELL_W)
        self.max_fps = max(1, int(max_fps or MAX_FPS))
        self._target = 0.0               # 目标起点（秒）
        self._alive = True
        self._proc: subprocess.Popen | None = None

    # ---------- 外部接口 ----------
    def seek(self, sec: float):
        """改起点（秒）。线程在下一帧时发现目标变了就重启管道，不阻塞调用方。"""
        self._target = max(0.0, float(sec))

    def stop(self):
        self._alive = False
        p = self._proc
        if p is not None and p.poll() is None:
            try:
                p.kill()
            except Exception:            # noqa: BLE001
                pass

    # ---------- 线程体 ----------
    def _cmd(self, start: float, w: int, h: int) -> list[str]:
        return [_ffmpeg(), "-hide_banner", "-nostdin", "-loglevel", "error",
                "-ss", f"{max(0.0, start):.3f}", "-i", self.src, "-an",
                "-vf", f"scale={w}:{h},fps={self.max_fps}",
                "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1"]

    def run(self):                       # noqa: C901 —— 一条顺序读循环，拆开更难读
        if not self.src:
            self.failed.emit(self.index, "无机位源文件")
            return
        w, h = scaled_size(self.src, self.width)
        if w <= 0 or h <= 0:
            self.failed.emit(self.index, "读不到机位尺寸")
            return
        nbytes = w * h * 3
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        while self._alive:
            start = self._target
            try:
                proc = subprocess.Popen(
                    self._cmd(start, w, h), stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                    creationflags=flags)
            except Exception as e:       # noqa: BLE001
                self.failed.emit(self.index, f"{type(e).__name__}: {e}")
                return
            self._proc = proc
            try:
                while self._alive and self._target == start:
                    buf = proc.stdout.read(nbytes) if proc.stdout else b""
                    if not buf or len(buf) < nbytes:
                        break            # 到片尾 / 管道断了
                    if self._target != start:
                        break            # 期间又要跳，下一轮从新起点重开
                    img = QImage(buf, w, h, w * 3, QImage.Format_RGB888).copy()
                    self.frame.emit(self.index, img)
            finally:
                try:
                    if proc.poll() is None:
                        proc.kill()
                except Exception:        # noqa: BLE001
                    pass
                try:
                    proc.stdout and proc.stdout.close()
                except Exception:        # noqa: BLE001
                    pass
                self._proc = None
        # 退出