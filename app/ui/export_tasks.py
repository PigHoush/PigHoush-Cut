"""导出任务面板（v0.7.41，对齐剪映右上角「导出任务」）。

主窗口把「当前任务 + 排队任务 + 已完成」压成一份快照喂进来：
    [{"key": "cur" / "q3" / "d2", "name": "成片", "state": "导出 42%" /
      "排队" / "完成 12.3 MB" / "失败" / "已取消", "pct": 42,
      "path": "D:\\out\\成片.mp4", "cancellable": True}]
面板只负责显示 + 发信号，状态仍由主窗口单点维护（避免两处真相）。
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (QAbstractItemView, QDialog, QHBoxLayout,
                               QHeaderView, QTreeWidget, QTreeWidgetItem,
                               QVBoxLayout, QWidget)
from PySide6.QtWidgets import QPushButton

from . import palette as pal
from . import dlg_memo  # v0.8.24 弹窗记忆


class ExportTasksDialog(QDialog):
    """导出任务列表：当前/排队/历史，可取消排队项或中止当前导出。"""

    sig_cancel = Signal(str)        # key：cur / q3 …
    sig_open = Signal(str)          # 输出文件路径
    sig_open_dir = Signal(str)
    sig_clear = Signal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("ExportTasksDlg")
        self.setWindowTitle("导出任务")
        self.setMinimumSize(560, 340)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)

        self.tree = QTreeWidget()
        self.tree.setObjectName("TaskTree")
        self.tree.setRootIsDecorated(False)
        self.tree.setAlternatingRowColors(False)
        self.tree.setSelectionMode(QAbstractItemView.SingleSelection)
        self.tree.setUniformRowHeights(True)
        self.tree.setHeaderLabels(["任务", "状态", "进度"])
        self.tree.header().setSectionResizeMode(0, QHeaderView.Stretch)
        self.tree.header().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.tree.header().setSectionResizeMode(2, QHeaderView.Fixed)
        self.tree.setColumnWidth(2, 64)
        self.tree.itemDoubleClicked.connect(self._dbl)
        lay.addWidget(self.tree, 1)

        row = QHBoxLayout()
        row.setSpacing(8)
        self.btn_cancel = QPushButton("取消选中")
        self.btn_cancel.setObjectName("GhostBtn")
        self.btn_cancel.clicked.connect(self._cancel)
        self.btn_open = QPushButton("打开文件")
        self.btn_open.setObjectName("GhostBtn")
        self.btn_open.clicked.connect(self._open)
        self.btn_clear = QPushButton("清空排队")
        self.btn_clear.setObjectName("GhostBtn")
        self.btn_clear.clicked.connect(self.sig_clear.emit)
        row.addWidget(self.btn_cancel)
        row.addWidget(self.btn_open)
        row.addWidget(self.btn_clear)
        row.addStretch(1)
        close = QPushButton("关闭")
        close.setObjectName("GhostBtn")
        close.clicked.connect(self.reject)
        row.addWidget(close)
        lay.addLayout(row)

        self._rows: dict[str, dict] = {}
        self.sync([])
        dlg_memo.remember(self, "tasks")   # v0.8.24 位置/尺寸记忆

    # ---------- 外部入口 ----------
    def sync(self, tasks: list[dict], out_dir: str | None = None) -> None:
        """按最新快照重建列表（数量很小，重建比增量同步更不容易出错）。"""
        self._out_dir = out_dir or ""
        keep = self.tree.currentItem()
        keep_key = (keep.data(0, Qt.UserRole) or "") if keep is not None else ""
        self.tree.clear()
        self._rows.clear()
        for t in tasks or []:
            key = str(t.get("key") or "")
            # 前景色显式给：QSS 对 QTreeWidgetItem 的 color 在部分平台不生效，
            # 深色主题下会退回灰字，任务名看着像禁用
            fg = QBrush(QColor(pal.P.get("text", "#FFFFFF")))
            sub = QBrush(QColor(pal.P.get("ruler_text", "#9aa1ad")))
            it = QTreeWidgetItem([str(t.get("name") or "导出"),
                                  str(t.get("state") or ""),
                                  f"{int(t.get('pct') or 0)}%"
                                  if t.get("pct") is not None else ""])
            it.setForeground(0, fg)
            it.setForeground(1, sub)
            it.setForeground(2, sub)
            it.setData(0, Qt.UserRole, key)
            it.setData(0, Qt.UserRole + 1, str(t.get("path") or ""))
            it.setData(0, Qt.UserRole + 2, bool(t.get("cancellable")))
            it.setToolTip(0, str(t.get("path") or ""))
            it.setToolTip(1, str(t.get("state") or ""))
            if key == "cur":
                f = it.font(0)
                f.setBold(True)
                for c in range(3):
                    it.setFont(c, f)
            self.tree.addTopLevelItem(it)
            self._rows[key] = t
            if key == keep_key:
                self.tree.setCurrentItem(it)
        if not tasks:
            empty = QTreeWidgetItem(["暂无导出任务", "", ""])
            empty.setDisabled(True)
            self.tree.addTopLevelItem(empty)
        self._sync_buttons()

    def _sync_buttons(self) -> None:
        cur = self.tree.currentItem()
        can = bool(cur is not None and cur.data(0, Qt.UserRole + 2))
        has_path = bool(cur is not None and (cur.data(0, Qt.UserRole + 1) or ""))
        self.btn_cancel.setEnabled(can)
        self.btn_open.setEnabled(has_path)
        self.btn_clear.setEnabled(any(k.startswith("q") for k in self._rows))

    # ---------- 交互 ----------
    def _cancel(self) -> None:
        it = self.tree.currentItem()
        if it is None:
            return
        key = str(it.data(0, Qt.UserRole) or "")
        if not key or not it.data(0, Qt.UserRole + 2):
            return
        self.sig_cancel.emit(key)

    def _open(self) -> None:
        it = self.tree.currentItem()
        if it is None:
            return
        p = str(it.data(0, Qt.UserRole + 1) or "")
        if p:
            self.sig_open.emit(p)

    def _dbl(self, *_) -> None:
        self._open()

    def select(self, key: str) -> None:
        for i in range(self.tree.topLevelItemCount()):
            it = self.tree.topLevelItem(i)
            if str(it.data(0, Qt.UserRole) or "") == key:
                self.tree.setCurrentItem(it)
                break
        self._sync_buttons()

    def keyPressEvent(self, e):        # Delete 直接取消选中项
        if e.key() in (Qt.Key_Delete, Qt.Key_Backspace):
            self._cancel()
            return
        super().keyPressEvent(e)


def open_output_dir(path: str) -> bool:
    """在系统文件管理器里定位到文件；文件没了就退一层到目录。"""
    import os

    p = Path(path)
    if not p.exists():
        if p.parent.exists():
            os.startfile(str(p.parent))     # noqa: S606  Windows 专用
            return True
        return False
    try:
        import subprocess
        subprocess.Popen(["explorer", "/select,", str(p)])
        return True
    except Exception:                      # noqa: BLE001
        os.startfile(str(p.parent))         # noqa: S606
        return True
