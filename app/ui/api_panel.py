"""v0.8.43 GUI 内挂的 AI 接口服务面板（工具 › AI 接口服务…）。

三件事：
1. **一套工程，不是两份**：服务挂到 GUI 里正在编辑的那个 `Project` 对象上
   （`ApiServer.attach_live()`），AI 读到的就是屏幕上这条时间线 —— 不是另外
   load 的一份工程文件，所以不会出现「接口说 5 段、界面显示 4 段」。
2. **改动可撤销**：每批 ops 跑完压一条 `RestoreProject`（整工程前后快照），
   Ctrl+Z 一下就回到 AI 动手之前的样子。改动只进内存、标脏，落盘仍归用户的
   Ctrl+S —— 接口不替用户覆盖他还没保存的工程。
3. **令牌与端口可看可控**：端口读 `config.json` 的 `api_port`（0=随机），令牌沿用
   `resolve_token()` 那套（env → config → runtime\\cache\\api_token.txt 自动生成），
   面板里能看、能复制、能重新生成。
"""
from __future__ import annotations

import copy
import threading

from PySide6.QtCore import QCoreApplication, QMetaObject, QObject, QThread, Qt, Slot
from PySide6.QtWidgets import (QCheckBox, QDialog, QHBoxLayout, QLabel, QLineEdit,
                               QPlainTextEdit, QPushButton, QSpinBox, QVBoxLayout)

import secrets

from .. import config
from ..api import server as api_server
from ..roots import ROOT
from ..api.schema import ApiError


# ---------------------------------------------------------------- 桥（HTTP 线程 → GUI 线程）
class ApiBridge(QObject):
    """`ApiServer.live` 的实现：所有碰工程的动作都排队到 GUI 线程执行。

    为什么必须这样：工程对象归 GUI 线程所有（时间轴、预览、检查器都抓它的引用），
    HTTP 线程直接改会和用户手上的拖动/改参数撞在一起。`run()` 用
    `BlockingQueuedConnection` 把闭包送回 GUI 线程跑完再取结果，调用方（HTTP 线程）
    同步等，语义上跟普通函数没区别。
    """

    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self._lock = threading.Lock()
        self._fn = None
        self._out = None
        self._err = None

    # ---- ApiServer 认的五个口
    def project(self):
        return self.win.project

    def media(self):
        try:
            return list(self.win._media_items())
        except Exception:                     # noqa: BLE001
            return []

    def path(self):
        p = getattr(self.win, "proj_path", None)
        return str(p) if p else ""

    def snapshot(self):
        """给渲染 / 抽帧 / 分析用的只读副本（在 GUI 线程抓，后台线程慢慢用）。"""
        return self.run(lambda: copy.deepcopy(self.win.project))

    def apply(self, ops, dry_run=False, root=None, extra_roots=None, path=""):
        return self.run(lambda: self._apply(ops, dry_run, root, extra_roots, path))

    def restore(self, snap):
        """v0.8.45：`/v1/undo` 用 —— 把工程盖回某个批次"改之前"的样子。

        必须回 GUI 线程做（`restore_from_snapshot` 会就地替换轨道列表，用户
        手上的时间轴正拿着那些引用），盖完压一条 `RestoreProject` 让 Ctrl+Z
        还能反悔这次撤销。
        """
        return self.run(lambda: self._restore(snap))

    # ---- 线程调度
    def run(self, fn):
        app = QCoreApplication.instance()
        if app is None or QThread.currentThread() is app.thread():
            return fn()                        # 已经在 GUI 线程（或没有事件循环）：直接跑
        with self._lock:
            self._fn, self._out, self._err = fn, None, None
            QMetaObject.invokeMethod(self, "_exec", Qt.BlockingQueuedConnection)
            if self._err is not None:
                raise self._err
            return self._out

    @Slot()
    def _exec(self):                          # 一定跑在 GUI 线程
        try:
            self._out = self._fn()
        except BaseException as e:             # noqa: BLE001 —— 原样抛回 HTTP 线程
            self._err = e
        finally:
            self._fn = None

    # ---- 真正改工程（GUI 线程）
    def _apply(self, ops, dry_run, root, extra_roots, path):
        from ..api.ops import apply_ops
        from ..model.commands import RestoreProject, snap_project

        proj = self.win.project
        before = snap_project(proj)
        res = apply_ops(proj, ops, dry_run=bool(dry_run), root=root or ROOT,
                        extra_roots=extra_roots, path=path or "")
        if dry_run:
            return res
        after = snap_project(proj)
        n = int(res.get("applied") or 0)
        cmd = RestoreProject(label=f"AI 批量修改（{n} 条）", project=proj,
                             before=before, after=after)
        pushed = False
        try:
            self.win.view.undo_stack.push(cmd, execute=False)   # 已经改完了，别再执行一遍
            pushed = True
        except Exception:                      # noqa: BLE001 —— 撤销栈坏了不该弄丢改动
            pass
        try:
            self.win._mark_dirty(True)
            self.win.view.refresh()
            self.win._refresh_inspector()
            self.win._reload_timeline_after_edit()
            tip = "Ctrl+Z 可整批撤销" if pushed else "（撤销没压进去）"
            self.win._on_status(f"AI 改了 {n} 条 · {tip}")
        except Exception:                      # noqa: BLE001
            pass
        res["undo"] = pushed
        return res

    def _restore(self, snap):
        from ..model.commands import RestoreProject, restore_from_snapshot, snap_project

        proj = self.win.project
        before = snap_project(proj)
        restore_from_snapshot(proj, snap)
        after = snap_project(proj)
        pushed = False
        try:
            self.win.view.undo_stack.push(
                RestoreProject(label="AI 撤销某批", project=proj,
                               before=before, after=after), execute=False)
            pushed = True
        except Exception:                      # noqa: BLE001
            pass
        try:
            self.win._mark_dirty(True)
            self.win.view.refresh()
            self.win._refresh_inspector()
            self.win._reload_timeline_after_edit()
            self.win._on_status("AI 撤销了一批改动 · Ctrl+Z 可反悔" if pushed
                                else "AI 撤销了一批改动")
        except Exception:                      # noqa: BLE001
            pass
        return {"undo": pushed}


# ---------------------------------------------------------------- 服务控制
class ApiService(QObject):
    """起停 `ThreadingHTTPServer`，并把 `runtime\\cache\\api.json` 一起维护好。"""

    def __init__(self, win, parent=None):
        super().__init__(parent or win)
        self.win = win
        self.bridge = ApiBridge(win)
        self.httpd = None
        self.api = None
        self.allow_write = True

    @property
    def running(self) -> bool:
        return self.httpd is not None

    @property
    def info(self) -> dict:
        return dict(getattr(self.httpd, "api_info", {}) or {})

    def start(self, port: int = 0) -> dict:
        if self.running:
            return self.info
        tok = api_server.resolve_token()
        try:
            cfg = config.load()
        except Exception:                      # noqa: BLE001
            cfg = {}
        extra = cfg.get("api_extra_roots") or [] if isinstance(cfg, dict) else []
        api = api_server.ApiServer(ROOT, None, port=int(port),
                                   token=tok, extra_roots=extra, live=self.bridge)
        api.allow_write = bool(self.allow_write)
        self.api = api
        self.httpd = api_server.serve(ROOT, None, port=int(port), token=tok, api=api)
        return self.info

    def stop(self) -> None:
        httpd, self.httpd = self.httpd, None
        self.api = None
        if httpd is not None:
            try:
                httpd.shutdown()
                httpd.server_close()
            except Exception:                  # noqa: BLE001
                pass

    def restart(self, port: int = 0) -> dict:
        old = self.info.get("port")
        self.stop()
        return self.start(port or old or 0)

    def set_allow_write(self, on: bool) -> None:
        self.allow_write = bool(on)
        if self.api is not None:
            self.api.allow_write = bool(on)


# ---------------------------------------------------------------- 面板
class ApiPanel(QDialog):
    def __init__(self, win, service: ApiService):
        super().__init__(win)
        self.win = win
        self.svc = service
        self.setWindowTitle("AI 接口服务")
        self.setMinimumWidth(560)
        v = QVBoxLayout(self)
        v.setContentsMargins(18, 16, 18, 16)
        v.setSpacing(10)

        self.state = QLabel("● 未启动")
        self.state.setStyleSheet("font-size:13px;")
        v.addWidget(self.state)

        row = QHBoxLayout()
        row.addWidget(QLabel("端口"))
        self.spin = QSpinBox()
        self.spin.setRange(0, 65535)           # 0 = 随机
        self.spin.setSpecialValueText("随机")
        try:
            self.spin.setValue(int(config.load().get("api_port", 8765) or 0))
        except Exception:                      # noqa: BLE001
            self.spin.setValue(8765)
        row.addWidget(self.spin)
        row.addSpacing(12)
        row.addWidget(QLabel("令牌"))
        self.tok = QLineEdit()
        self.tok.setReadOnly(True)
        self.tok.setEchoMode(QLineEdit.Password)
        row.addWidget(self.tok, 1)
        self.show_tok = QCheckBox("显示")
        self.show_tok.toggled.connect(
            lambda on: self.tok.setEchoMode(QLineEdit.Normal if on else QLineEdit.Password))
        row.addWidget(self.show_tok)
        self.copy_btn = QPushButton("复制")
        self.copy_btn.clicked.connect(self._copy_token)
        row.addWidget(self.copy_btn)
        v.addLayout(row)

        self.allow = QCheckBox("允许 AI 修改工程（每批改动压一条撤销，Ctrl+Z 整批回退）")
        self.allow.setChecked(True)
        self.allow.toggled.connect(self._toggle_allow)
        v.addWidget(self.allow)

        self.hint = QLabel("改动只进内存并标「未保存」，落盘仍走你的 Ctrl+S。")
        self.hint.setWordWrap(True)
        v.addWidget(self.hint)

        btns = QHBoxLayout()
        self.btn = QPushButton("启动服务")
        self.btn.clicked.connect(self._toggle_run)
        btns.addWidget(self.btn)
        self.regen = QPushButton("重新生成令牌")
        self.regen.clicked.connect(self._regen_token)
        btns.addWidget(self.regen)
        btns.addStretch(1)
        close = QPushButton("关闭")
        close.clicked.connect(self.close)
        btns.addWidget(close)
        v.addLayout(btns)

        self.cfg = QPlainTextEdit()
        self.cfg.setReadOnly(True)
        self.cfg.setMinimumHeight(190)
        v.addWidget(self.cfg)

        self._sync()

    # ---- 显示
    def _sync(self):
        info = self.svc.info
        if self.svc.running:
            self.state.setText(f"● 运行中 · http://127.0.0.1:{info.get('port')} · "
                               f"{'可写' if self.svc.allow_write else '只读'}")
            self.btn.setText("停止服务")
            self.spin.setEnabled(False)
            self.tok.setText(str(info.get("token") or ""))
            self.cfg.setPlainText(self._snippet(info))
        else:
            self.state.setText("● 未启动")
            self.btn.setText("启动服务")
            self.spin.setEnabled(True)
            try:
                self.tok.setText(api_server.resolve_token())
            except Exception:                  # noqa: BLE001
                self.tok.setText("")
            self.cfg.setPlainText(
                "启动后这里会给出 MCP 配置与 curl 示例。\n\n"
                "· MCP 客户端（Claude Desktop / 自研 agent）连 stdio：\n"
                "    python -m app.api.mcp\n"
                "· 也可以直接打 HTTP：端口与令牌见上一行（--api 同样的端点）")

    def _snippet(self, info: dict) -> str:
        port = info.get("port")
        tok = info.get("token") or ""
        return (
            f"# MCP（stdio，自己会连本机服务）\n"
            f"python -m app.api.mcp --port {port}\n\n"
            f"# HTTP\n"
            f'curl -H "X-PigCut-Token: {tok}" http://127.0.0.1:{port}/v1/state?limit=20\n\n'
            f"# 改过的批次 / 按批退回\n"
            f'curl -H "X-PigCut-Token: {tok}" http://127.0.0.1:{port}/v1/history\n'
            f'curl -X POST -H "X-PigCut-Token: {tok}" -H "Content-Type: application/json" '
            f'-d \'{{"batch_id":"b1"}}\' http://127.0.0.1:{port}/v1/undo\n\n'
            f"# 出片进度（SSE，边跑边推）\n"
            f'curl -N -H "X-PigCut-Token: {tok}" http://127.0.0.1:{port}/v1/job/j1/events\n\n'
            f"# 全自动流水线（不改当前工程，另起工程出片）\n"
            f'python -m app.main --pipeline plan.json\n\n'
            f"# 服务信息\n"
            f"runtime\\cache\\api.json")

    # ---- 动作
    def _toggle_run(self):
        try:
            if self.svc.running:
                self.svc.stop()
                self.win._on_status("AI 接口服务已停止")
            else:
                info = self.svc.start(self.spin.value())
                self.win._on_status(
                    f"AI 接口服务已启动 · http://127.0.0.1:{info.get('port')} · "
                    f"{'可写' if self.svc.allow_write else '只读'}")
        except ApiError as e:
            self.state.setText(f"● 起不来：{e.message}")
        except Exception as e:                 # noqa: BLE001
            self.state.setText(f"● 起不来：{e}")
        self._sync()

    def _toggle_allow(self, on: bool):
        self.svc.set_allow_write(bool(on))
        self._sync()

    def _copy_token(self):
        from PySide6.QtWidgets import QApplication
        QApplication.clipboard().setText(self.tok.text())
        self.win._on_status("令牌已复制到剪贴板")

    def _regen_token(self):
        from pathlib import Path
        p = Path(ROOT) / "runtime" / "cache" / "api_token.txt"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(secrets.token_urlsafe(24), encoding="utf-8")
        was = self.svc.running
        if was:
            self.svc.restart(self.spin.value())
        self._sync()
        self.win._on_status("令牌已重新生成" + ("，服务已跟着重启" if was else ""))


def open_panel(win) -> ApiPanel:
    """主窗口入口：有就复用，没有就建一个（服务跟着面板活，关面板不停服务）。"""
    panel = getattr(win, "_api_panel", None)
    svc = getattr(win, "_api_svc", None)
    if svc is None:
        svc = ApiService(win)
        win._api_svc = svc
    if panel is None or not panel.isVisible():
        panel = ApiPanel(win, svc)
        win._api_panel = panel
    panel._sync()
    panel.show()
    panel.raise_()
    return panel