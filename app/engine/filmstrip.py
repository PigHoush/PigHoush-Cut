"""时间轴缩略图（胶片）：按"整秒"抽帧、落盘缓存、后台线程生成。

设计要点：
- 时间点对齐到整秒 —— 缩放变化时缓存键不变，不会因为像素级重绘无限抽帧；
- 一次一格，QThreadPool 并发 3 个 ffmpeg，缺图那一格先留底色，出图后发 ready 让时间轴重绘；
- 缓存按 路径 + mtime + 体积 + 秒 + 高 做键，素材换了内容自动失效。
"""
from __future__ import annotations

import hashlib
from pathlib import Path

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal
from PySide6.QtGui import QPixmap

from ..io import probe


def _cache_dir() -> Path:
    d = probe.THUMB_CACHE / "strip"
    d.mkdir(parents=True, exist_ok=True)
    return d


class _Job(QRunnable):
    def __init__(self, store: "Filmstrip", src: str, sec: int, h: int, dst: Path, key):
        super().__init__()
        self.store, self.src, self.sec, self.h, self.dst, self.key = store, src, sec, h, dst, key

    def run(self):  # 后台线程：只跑 ffmpeg，绝不碰 QPixmap
        try:
            probe.make_thumb(self.src, dst=self.dst, at=float(self.sec), w=max(24, int(self.h * 1.78)))
        except Exception:
            pass
        finally:
            try:
                self.store._pending.discard(self.key)
                self.store.ready.emit()
            except RuntimeError:   # 窗口已销毁（脚本/关窗退出），静默
                pass


class Filmstrip(QObject):
    """给时间轴用的缩略图仓库；UI 线程只做查表 + 读图。"""

    ready = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.cache = _cache_dir()
        self._mem: dict = {}
        self._pending: set = set()
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(3)

    def _key(self, src: str, sec: int, h: int):
        p = Path(src)
        try:
            st = p.stat()
            sig = f"{p}|{int(st.st_mtime)}|{st.st_size}|{sec}|{h}"
        except OSError:
            sig = f"{p}|missing|{sec}|{h}"
        hsh = hashlib.sha1(sig.encode("utf-8")).hexdigest()[:10]
        return (str(p), sec, h), self.cache / f"{p.stem}_{hsh}.jpg"

    def pixmap(self, src: str, sec: int, h: int):
        """有图就返回 QPixmap，没有就排一个后台任务并返回 None（调用方画底色即可）"""
        if not src:
            return None
        key, dst = self._key(src, sec, h)
        pm = self._mem.get(key)
        if pm is not None:
            return pm if not pm.isNull() else None
        if dst.exists():
            pm = QPixmap(str(dst))
            self._mem[key] = pm
            return pm if not pm.isNull() else None
        if key not in self._pending:
            self._pending.add(key)
            self._pool.start(_Job(self, src, sec, h, dst, key))
        return None

    def _finish(self, key):
        self._pending.discard(key)
        try:                       # 窗口已销毁时后台线程可能回来 emit，忽略即可
            self.ready.emit()
        except RuntimeError:
            pass
