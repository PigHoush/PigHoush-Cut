"""「检查更新」窗口（v0.8.51）。

设计上尽量少占用户时间：进来先显示当前版本，点「检查」才发请求（不在启动时
偷偷联网）；查到新版把版本号、日期、更新说明摆出来，一条「立即更新并重启」
把下载、解包、生成覆盖脚本、关程序、重启全套做完。

联网在 QThread 里跑——GitHub 在国内经常要十几秒，放 GUI 线程就是整窗卡死
（v0.8.38 的 QMediaPlayer 就是这么把界面钉住的）。
"""
from __future__ import annotations

import os
import traceback

from PySide6.QtCore import QThread, QTimer, Qt, Signal
from PySide6.QtWidgets import (QApplication, QDialog, QHBoxLayout, QLabel,
                               QMessageBox, QProgressBar, QPushButton,
                               QTextBrowser, QVBoxLayout)

from .. import update


class _Worker(QThread):
    """查 / 下载都走它，界面只收信号。"""

    done = Signal(object)          # dict
    percent = Signal(int)
    failed = Signal(str)

    def __init__(self, mode: str, info: dict | None = None, parent=None):
        super().__init__(parent)
        self.mode = mode
        self.info = info or {}

    def run(self):
        try:
            if self.mode == "check":
                self.done.emit(update.check())
                return
            info = self.info.copy()
            tag = str(info.get("latest") or "")
            dest = update.updates_dir() / f"{tag}.zip"
            update.download(info["zip"], dest,
                            progress=lambda d, t: self.percent.emit(
                                int(d * 100 / t) if t else 0),
                            expected_sha256=str(info.get("sha256") or ""),
                            expected_size=int(info.get("size") or 0))
            staged = update.stage(dest, tag)
            cmd = update.write_apply_cmd(staged, tag)
            self.done.emit({"ok": True, "version": tag, "staged": str(staged),
                            "cmd": str(cmd),
                            "files": len(update.files_to_copy(staged))})
        except Exception as e:                 # noqa: BLE001 —— 界面只报一句人话
            detail = ""
            if os.environ.get("PIGCUT_UPDATE_DEBUG"):
                detail = "\n" + traceback.format_exc(limit=4)
            self.failed.emit(f"{update.short_err(e)}{detail}")


class UpdateDialog(QDialog):
    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.info: dict = {}
        self.worker: _Worker | None = None
        self.staged: dict = {}
        self.setWindowTitle("检查更新")
        self.setMinimumWidth(520)

        v = QVBoxLayout(self)
        v.setContentsMargins(18, 16, 18, 16)
        v.setSpacing(10)

        self.head = QLabel("")
        self.head.setStyleSheet("font-size:14px;")
        v.addWidget(self.head)
        self.sub = QLabel("")
        self.sub.setStyleSheet("font-size:11px; opacity:0.75;")
        self.sub.setWordWrap(True)
        v.addWidget(self.sub)

        self.notes = QTextBrowser()
        # 弹窗里的说明区做成卡片，别让一大片文字直接糊在窗口底色上
        self.notes.setObjectName("UpdNotes")
        self.notes.setStyleSheet(
            "QTextBrowser#UpdNotes { background: rgba(127,127,127,0.08);"
            " border: 1px solid rgba(127,127,127,0.18); border-radius: 12px;"
            " padding: 8px 10px; }")
        self.notes.setMinimumHeight(130)
        self.notes.setOpenExternalLinks(True)
        self.notes.setPlaceholderText("点「检查更新」后，这里显示这一版改了什么")
        v.addWidget(self.notes, 1)

        self.bar = QProgressBar()
        self.bar.setObjectName("AiBar")     # 与 AI 面板同一条细进度条
        self.bar.setRange(0, 100)
        self.bar.setValue(0)
        self.bar.setVisible(False)
        v.addWidget(self.bar)

        row = QHBoxLayout()
        self.check_btn = QPushButton("检查更新")
        self.check_btn.setObjectName("GhostBtn")
        self.check_btn.setMinimumHeight(28)
        self.check_btn.clicked.connect(self.do_check)
        row.addWidget(self.check_btn)
        self.apply_btn = QPushButton("立即更新并重启")
        self.apply_btn.setObjectName("UpdApply")
        # 实心蓝同顶栏「导出」，但必须自带禁用态：否则查到新版前那颗按钮
        # 看着一样亮，点下去没反应
        self.apply_btn.setStyleSheet(
            "QPushButton#UpdApply { background: #4E9BE8; color: #04121F; border: none;"
            " border-radius: 14px; font-size: 12px; font-weight: 600; padding: 0 16px; }"
            "QPushButton#UpdApply:hover { background: #6FB0F0; }"
            "QPushButton#UpdApply:disabled { background: rgba(127,127,127,0.14);"
            " color: rgba(127,127,127,0.65); }")
        self.apply_btn.setMinimumHeight(28)
        self.apply_btn.setEnabled(False)
        self.apply_btn.clicked.connect(self.do_apply)
        row.addWidget(self.apply_btn)
        self.page_btn = QPushButton("打开下载页")
        self.page_btn.setObjectName("GhostBtn")
        self.page_btn.setMinimumHeight(28)
        self.page_btn.clicked.connect(lambda: update.open_page(self.info.get("page", "")))
        row.addWidget(self.page_btn)
        row.addStretch(1)
        close = QPushButton("关闭")
        close.setObjectName("GhostBtn")
        close.setMinimumHeight(28)
        close.clicked.connect(self.reject)
        row.addWidget(close)
        v.addLayout(row)

        self._render(current=update.current_tag(), state="idle")
        QTimer.singleShot(200, self.do_check)      # 打开就查一次，省一次点击

    # ---------------------------------------------------------------- 渲染
    def _render(self, current="", state="", info=None):
        info = info or self.info
        cur = current or info.get("current") or update.current_tag()
        if state == "checking":
            self.head.setText(f"当前版本 {cur} · 正在检查…")
            self.sub.setText("连接 GitHub 取最新版本号，通常几秒；网络慢可能在等超时。")
        elif state == "offline":
            self.head.setText(f"当前版本 {cur} · 检查失败")
            self.sub.setText(info.get("error") or "网络不通，稍后再试。")
        elif state == "new":
            self.head.setText(f"当前 {cur}  →  最新 {info.get('latest')}")
            self.sub.setText((info.get("date") or "") + " 发布" if info.get("date")
                             else "有新版本可用")
        elif state == "latest":
            self.head.setText(f"当前 {cur} · 已是最新")
            self.sub.setText("仓库里没有更新的版本。")
        else:
            self.head.setText(f"当前版本 {cur}")
            self.sub.setText("点「检查更新」问一下 GitHub 上有没有新版。")

    # ---------------------------------------------------------------- 查
    def do_check(self):
        if self.worker and self.worker.isRunning():
            return
        self.info = {"current": update.current_tag()}
        self._render(state="checking")
        self.check_btn.setEnabled(False)
        self.apply_btn.setEnabled(False)
        self.notes.setPlainText("")
        self.worker = _Worker("check", parent=self)
        self.worker.done.connect(self._on_checked)
        self.worker.failed.connect(self._on_failed)
        self.worker.start()

    def _on_checked(self, info: dict):
        self.check_btn.setEnabled(True)
        self.info = info
        if not info.get("ok"):
            self._render(state="offline")
            self.notes.setPlainText("")
            self.notes.setPlaceholderText("没取到更新说明——三条源都没连上，原因见上面那行。")
            return
        if info.get("has_update"):
            self._render(state="new")
            self.notes.setPlainText(info.get("notes") or "（这版没写说明）")
            self.apply_btn.setEnabled(True)
        else:
            self._render(state="latest")
            self.notes.setPlainText("")
            self.notes.setPlaceholderText("已经是最新版，没有新说明。")

    def _on_failed(self, msg: str):
        self.check_btn.setEnabled(True)
        self.bar.setVisible(False)
        self.sub.setText(msg)
        self.head.setText("出错了")

    # ---------------------------------------------------------------- 更新
    def do_apply(self):
        if not self.info.get("has_update"):
            return
        if getattr(self.win, "_dirty", False):
            r = QMessageBox.question(
                self, "还有未保存的改动",
                "工程里还有没保存的改动。更新会重启程序，未保存的内容会丢。\n\n先保存再更新，还是继续？",
                QMessageBox.Save | QMessageBox.Cancel | QMessageBox.Discard,
                QMessageBox.Save)
            if r == QMessageBox.Cancel:
                return
            if r == QMessageBox.Save:
                if not self.win.save_project():
                    return
        self.apply_btn.setEnabled(False)
        self.check_btn.setEnabled(False)
        self.bar.setVisible(True)
        self.bar.setValue(0)
        self.sub.setText(f"正在下载 {self.info.get('latest')}…")
        self.worker = _Worker("apply", self.info, parent=self)
        self.worker.percent.connect(self.bar.setValue)
        self.worker.done.connect(self._on_staged)
        self.worker.failed.connect(self._on_failed)
        self.worker.start()

    def _on_staged(self, res: dict):
        self.staged = res
        self.bar.setValue(100)
        self.sub.setText(f"已准备 {res.get('version')}（{res.get('files')} 个文件）。"
                         "关掉程序后会自动覆盖并重启。")
        r = QMessageBox.question(
            self, "更新就绪",
            f"准备把代码更新到 {res.get('version')}。\n\n"
            f"· 只替换 app / assets / tools 与几个说明文件\n"
            f"· 原文件先备份到 backups\\update_…\\\n"
            f"· runtime（模型/Python）、projects、exports、config.json 都不动\n\n"
            "现在关掉程序并重启吗？",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes)
        if r != QMessageBox.Yes:
            self.sub.setText("更新包已准备好，需要时再点「立即更新并重启」。")
            self.apply_btn.setEnabled(True)
            return
        try:
            update.launch_apply(res["cmd"])
        except Exception as e:                 # noqa: BLE001
            QMessageBox.warning(self, "启动更新脚本失败",
                                f"{update.short_err(e)}\n\n脚本在：{res.get('cmd')}")
            self.apply_btn.setEnabled(True)
            return
        self.accept()
        QTimer.singleShot(150, QApplication.instance().quit)


def open_update_dialog(win) -> UpdateDialog:
    dlg = UpdateDialog(win)
    dlg.setAttribute(Qt.WA_DeleteOnClose, True)
    dlg.show()
    return dlg