"""多机位宫格预览（v0.7.67 起，v0.7.91 加实时跟随 + 时间码对齐）

剪映里多机位是「切机位 + 宫格预览」两件事：时间轴只放一个父片段，
双击进多机位查看器看全部角度。这里把查看器做成独立对话框：
- 打开时按当前播放头把每个机位各抓一帧（ffmpeg 快速 seek，三路并发）；
- 当前生效机位描黄框，点任意一格立刻切过去（走 SetMulticamAngle，可撤销）；
- v0.7.91「跟随播放头」：主窗播放 / 拖动时不停把新帧推进来，节流在
  ``follow()`` 里做（上一批还没抓完就只记一个 pending，抓完补最新一帧），
  所以是持续跟着画面走，而不是停下来才刷一次；
- v0.7.91 时间码对齐：每格左下角显示该机位**源时间码**（MM:SS:FF），
  角标带各机位偏移量；右键格子可对单个机位做 ±1 帧 / ±0.5s 偏移或清零，
  偏移存在 ``multicam.angles[i]["off"]``（秒），走 SetMulticamOffset 可撤销。
抓帧落在 runtime/cache/_mcgrid/，按 源文件/时间/宽度 做键，重开复用。
"""
from __future__ import annotations

import hashlib
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PySide6.QtCore import QPoint, QRect, QSize, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPalette, QPen, QPixmap
from PySide6.QtWidgets import (QDialog, QGridLayout, QHBoxLayout, QLabel, QMenu,
                               QPushButton, QVBoxLayout, QWidget)

from .palette import P as PAL
from ..roots import ROOT  # noqa: E402  —— 打包后根目录由 exe 位置决定
from . import dlg_memo  # v0.8.24 弹窗记忆
from . import mc_stream  # v0.8.56 常驻解码管道（多机位实时）

CELL_W = 320          # 单格抓帧宽度（px），高度按源比例
GRID_CACHE = ROOT / "runtime" / "cache" / "_mcgrid"
MAX_PAR = 3           # 同时跑几个 ffmpeg（再多会把机械盘 seek 打满，反而更慢）


def grid_shape(n: int) -> tuple[int, int]:
    """机位数 → (列, 行)：2 个横排，≤4 个 2×2，其余 3×3。"""
    if n <= 1:
        return 1, 1
    if n == 2:
        return 2, 1
    if n <= 4:
        return 2, 2
    return 3, 3


def grab_time(angle: dict, clip, playhead: int, fps: float) -> float:
    """父片段播放头帧 → 该机位源文件里的秒数（含逐机位偏移 off，单位=帧）。

    偏移按帧存，是为了和切机位时的 src_in 用同一口径：
    切过去以后父片段 src_in = 机位 src_in + off，画面和宫格才是同一张。
    """
    base = int(angle.get("src_in", 0) or 0)
    try:
        off_f = float(angle.get("off", 0.0) or 0.0)
    except (TypeError, ValueError):
        off_f = 0.0
    frames = base + int(round(off_f)) + (int(playhead) - int(clip.start))
    return max(0.0, frames / max(1.0, fps))


def fmt_tc(sec: float, fps: float) -> str:
    """秒 → MM:SS:FF（宫格角标用；小时位省掉，多机位素材不会跨小时）"""
    fps_i = max(1, int(round(fps or 25)))
    f = max(0, int(round(max(0.0, float(sec)) * fps_i)))
    s, fr = divmod(f, fps_i)
    m, s = divmod(s, 60)
    return f"{m:02d}:{s:02d}:{fr:02d}"


def grab_frame(src: str, t: float, out: Path) -> bool:
    """在 t 秒抓一帧，缩到 CELL_W 宽；成功返回 True。"""
    out.parent.mkdir(parents=True, exist_ok=True)
    cmd = ["ffmpeg", "-hide_banner", "-nostdin", "-y", "-loglevel", "error",
           "-ss", f"{max(0.0, t):.3f}", "-i", str(src),
           "-frames:v", "1", "-vf", f"scale={CELL_W}:-2",
           "-q:v", "4", str(out)]
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        r = subprocess.run(cmd, capture_output=True, timeout=40, creationflags=flags)
    except Exception:                                      # noqa: BLE001
        return False
    return r.returncode == 0 and out.exists() and out.stat().st_size > 512


def cache_key(src: str, t: float, w: int = CELL_W) -> str:
    key = f"{Path(src).resolve()}|{t:.3f}|{w}"
    return hashlib.sha1(key.encode("utf-8")).hexdigest()[:16]


class GrabWorker(QThread):
    """抓帧线程：v0.7.91 起三路并发，谁先好先发 one(index, path)，全部结束发 done。"""
    one = Signal(int, str)
    fail = Signal(int, str)
    done = Signal()

    def __init__(self, jobs: list[tuple[int, str, float]], parent=None):
        super().__init__(parent)
        self.jobs = list(jobs)
        self._stop = False

    def cancel(self):
        self._stop = True

    def _one(self, idx: int, src: str, t: float):
        out = GRID_CACHE / f"mc_{cache_key(src, t)}.jpg"
        if out.exists() and out.stat().st_size > 512:
            return idx, str(out), False
        try:
            if grab_frame(src, t, out):
                return idx, str(out), False
            return idx, "抓帧失败", True
        except Exception as e:                             # noqa: BLE001
            return idx, f"{type(e).__name__}: {e}", True

    def run(self):
        if not self.jobs:
            self.done.emit()
            return
        workers = max(1, min(MAX_PAR, len(self.jobs)))
        try:
            with ThreadPoolExecutor(max_workers=workers) as pool:
                futs = [pool.submit(self._one, idx, src, t)
                        for idx, src, t in self.jobs]
                for fu in futs:
                    if self._stop:
                        break
                    try:
                        idx, val, err = fu.result()
                    except Exception as e:                 # noqa: BLE001
                        idx, val, err = -1, f"{type(e).__name__}: {e}", True
                    if err:
                        self.fail.emit(idx, val)
                    else:
                        self.one.emit(idx, val)
        finally:
            self.done.emit()


class _Cell(QWidget):
    """一个机位格：画面 + 序号/名称 + 源时间码 + 选中黄框；右键出偏移菜单。"""
    clicked = Signal(int)
    menuRequested = Signal(int, QPoint)

    def __init__(self, index: int, name: str, parent=None):
        super().__init__(parent)
        self.index = index
        self.name = name
        self.pix: QPixmap | None = None
        self.active = False
        self.note = "抓帧中…"
        self.tc = "--:--:--"
        self.off = 0.0
        self.setMinimumSize(200, 120)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip(f"点击切到机位 {index + 1}：{name}；右键调整该机位时间码偏移")
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(
            lambda pt: self.menuRequested.emit(self.index, self.mapToGlobal(pt)))

    def set_pixmap(self, path: str):
        p = QPixmap(path)
        if not p.isNull():
            self.pix = p
            self.note = ""
            self.setMinimumSize(QSize(min(CELL_W, p.width()), p.height()))
            self.updateGeometry()
        self.update()

    def set_image(self, pix: QPixmap):
        """v0.8.56 实时管道直接给画面（不落盘、不读文件）。"""
        if pix is None or pix.isNull():
            return
        self.pix = pix
        self.note = ""
        self.setMinimumSize(QSize(min(CELL_W, pix.width()), pix.height()))
        self.updateGeometry()
        self.update()

    def set_note(self, text: str):
        self.note = text
        self.update()

    def set_tc(self, text: str):
        self.tc = text
        self.update()

    def set_off(self, sec: float):
        self.off = float(sec or 0.0)
        self.update()

    def set_active(self, on: bool):
        self.active = bool(on)
        self.update()

    def paintEvent(self, ev):                              # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        r = self.rect()
        p.fillRect(r, QColor("#0e1116"))
        inner = r.adjusted(1, 1, -1, -1)
        img = self.pix
        if img is not None and not img.isNull():
            scaled = img.scaled(inner.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation)
            x = inner.x() + (inner.width() - scaled.width()) // 2
            y = inner.y() + (inner.height() - scaled.height()) // 2
            p.drawPixmap(x, y, scaled)
        else:
            p.setPen(QColor("#5a6472"))
            p.drawText(inner, Qt.AlignCenter, self.note or "—")
        fm = p.fontMetrics()
        # 角标：序号 + 名称（左上）
        tag = f"{self.index + 1}  {self.name}"
        tw = min(inner.width() - 12, fm.horizontalAdvance(tag) + 12)
        tr = QRect(inner.x() + 6, inner.y() + 6, tw, 22)
        p.fillRect(tr, QColor(0, 0, 0, 150))
        p.setPen(QColor("#e8eef7"))
        p.drawText(tr.adjusted(6, 0, 0, 0), Qt.AlignVCenter | Qt.AlignLeft, tag)
        # 源时间码（左下），偏移非 0 时在后面追一个 +3f（单位帧）
        tc = self.tc if abs(self.off) < 1e-6 else f"{self.tc}  {self.off:+.0f}f"
        tw2 = fm.horizontalAdvance(tc) + 14
        br2 = QRect(inner.x() + 6, inner.bottom() - 26, min(inner.width() - 12, tw2), 20)
        p.fillRect(br2, QColor(0, 0, 0, 160))
        p.setPen(QColor("#9fd0ff" if abs(self.off) < 1e-6 else "#ffd24a"))
        p.drawText(br2.adjusted(6, 0, 0, 0), Qt.AlignVCenter | Qt.AlignLeft, tc)
        # 选中：黄框 + 右上「当前」；未选中不描边（避免系统 focus 色混进来）
        if self.active:
            pen = QPen(QColor("#ffd24a"))
            pen.setWidth(3)
            p.setPen(pen)
            p.drawRect(inner.adjusted(1, 1, -1, -1))
            badge = "当前"
            bw = fm.horizontalAdvance(badge) + 14
            br = QRect(inner.right() - bw - 8, inner.y() + 8, bw, 22)
            p.fillRect(br, QColor("#ffd24a"))
            p.setPen(QColor("#14181f"))
            p.drawText(br, Qt.AlignCenter, badge)

    def mousePressEvent(self, ev):                         # noqa: N802
        if ev.button() == Qt.LeftButton:
            self.clicked.emit(self.index)
        super().mousePressEvent(ev)


class MulticamGridDialog(QDialog):
    """多机位宫格查看器。anglePicked 交给主窗走 SetMulticamAngle。"""
    anglePicked = Signal(int)
    syncRequested = Signal()
    offsetChanged = Signal(int, float)      # v0.7.91 (机位序号, 新偏移秒)

    def __init__(self, clip, playhead: int, fps: float, parent=None):
        super().__init__(parent)
        self.clip = clip
        self.playhead = int(playhead)
        self.fps = float(fps or 25.0)
        self.angles = [dict(a) for a in clip.mc_angles()]   # 本地副本：改 off 不碰工程
        self.active = clip.mc_active()
        self.worker: GrabWorker | None = None
        self.follow_on = True               # v0.7.91 默认跟着播放头走
        self._pending = False
        self._have_pix = False
        # ---- v0.8.56 常驻解码（实时宫格）----
        self.live_on = True                 # 默认实时；失败/关掉退回逐帧抓图
        self.streams: list[mc_stream.AngleStream] = []
        self._by_index: dict = {}
        self._live_timer = QTimer(self)      # 拖动时合并 seek，别一次拖出几十个重启
        self._live_timer.setSingleShot(True)
        self._live_timer.setInterval(60)
        self._live_timer.timeout.connect(self._apply_seek)
        self.setWindowTitle(f"多机位 · {clip.name}（frame {self.playhead}）")
        self.setModal(False)
        self.setMinimumWidth(760)
        # 弹窗底色：qss 没覆盖 QDialog，不显式刷会露出系统浅色底（格子缝隙发白）
        self.setAutoFillBackground(True)
        pal = self.palette()
        pal.setColor(QPalette.Window, QColor(PAL["palette"]["window"]))
        pal.setColor(QPalette.WindowText, QColor(PAL["palette"]["window_text"]))
        self.setPalette(pal)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(10)
        self.head = QLabel(self._head_text())
        self.head.setObjectName("InspHint")
        lay.addWidget(self.head)

        self.grid = QGridLayout()
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setSpacing(8)
        cols, rows = grid_shape(len(self.angles))
        self.cells: list[_Cell] = []
        for i, a in enumerate(self.angles):
            cell = _Cell(i, str(a.get("name") or f"机位 {i + 1}"))
            cell.clicked.connect(self._pick)
            cell.menuRequested.connect(self._cell_menu)
            cell.set_active(i == self.active)
            cell.set_off(self._off_of(a))
            self.grid.addWidget(cell, i // cols, i % cols)
            self.cells.append(cell)
        # 空格补占位，保证宫格不被拉伸
        total = cols * rows
        for k in range(len(self.angles), total):
            self.grid.addWidget(QLabel(""), k // cols, k % cols)
        lay.addLayout(self.grid)

        btns = QHBoxLayout()
        btns.setSpacing(8)
        self.follow_btn = QPushButton("跟随播放头")
        self.follow_btn.setCheckable(True)
        self.follow_btn.setChecked(True)
        self.follow_btn.setToolTip("播放 / 拖动时持续刷新宫格；关掉后只在手动点刷新时更新")
        self.follow_btn.toggled.connect(self._on_follow_toggled)
        self.live_btn = QPushButton("实时解码")
        self.live_btn.setCheckable(True)
        self.live_btn.setChecked(True)
        self.live_btn.setToolTip(
            "每个机位常驻一条解码管道，跟随播放头只重定位不重启；\n"
            "关掉则退回「每次抓一帧」（慢、但进程用完就退）")
        self.live_btn.toggled.connect(self._on_live_toggled)
        self.refresh_btn = QPushButton("按播放头刷新")
        self.refresh_btn.clicked.connect(lambda: self.reload())
        self.sync_btn = QPushButton("按音频波形同步")
        self.sync_btn.clicked.connect(self.syncRequested.emit)
        self.close_btn = QPushButton("关闭")
        self.close_btn.setObjectName("GhostBtn")
        self.close_btn.clicked.connect(self.close)
        btns.addWidget(self.follow_btn)
        btns.addWidget(self.live_btn)
        btns.addWidget(self.refresh_btn)
        btns.addWidget(self.sync_btn)
        btns.addStretch(1)
        btns.addWidget(self.close_btn)
        lay.addLayout(btns)

        self._update_tcs()
        if self.live_on:
            self._start_streams()            # v0.8.56 直接开常驻管道
        else:
            self.reload()
        dlg_memo.remember(self, "multicam")   # v0.8.24 位置/尺寸记忆

    # ---------- 头部 / 时间码 ----------
    def _head_text(self) -> str:
        f = max(1, int(round(self.fps)))
        s, fr = divmod(int(self.playhead), f)
        m, s = divmod(s, 60)
        tip = "· 正在跟随播放头" if self.follow_on else "· 跟随已暂停"
        return (f"共 {len(self.angles)} 个机位 · 点格子即切机位（可撤销）· "
                f"时间码 {m:02d}:{s:02d}:{fr:02d} {tip}")

    def _update_tcs(self):
        for i, a in enumerate(self.angles):
            t = grab_time(a, self.clip, self.playhead, self.fps)
            self.cells[i].set_tc(fmt_tc(t, self.fps))

    @staticmethod
    def _off_of(angle: dict) -> float:
        try:
            return float(angle.get("off", 0.0) or 0.0)
        except (TypeError, ValueError):
            return 0.0

    # ---------- 抓帧 ----------
    def reload(self, playhead: int | None = None):
        """强制按（新的）播放头重抓每一格；实时模式下只重定位管道。"""
        if playhead is not None:
            self.playhead = int(playhead)
        if self._live_ok():
            self.head.setText(self._head_text())
            self._update_tcs()
            self._apply_seek()
            return
        if self.worker is not None and self.worker.isRunning():
            self.worker.cancel()
            self.worker.wait(1500)
        self._pending = False
        self._start_jobs()

    # ---------- v0.8.56 实时解码 ----------
    def _live_ok(self) -> bool:
        return bool(self.live_on and self.streams)

    def _start_streams(self):
        """为每个机位起一条常驻解码管道；缺源文件的格子只留提示。"""
        self._stop_streams()
        self._by_index = {}
        for i, a in enumerate(self.angles):
            src = str(a.get("src") or "")
            if not src:
                self.cells[i].set_note("无机位源文件")
                continue
            st = mc_stream.AngleStream(i, src, parent=self)
            st.frame.connect(self._on_stream_frame)
            st.failed.connect(self._on_stream_fail)
            self.cells[i].set_note("接入解码…")
            self._by_index[i] = st
            self.streams.append(st)
        for st in self.streams:
            st.start()
        self._apply_seek()

    def _stop_streams(self):
        for st in self.streams:
            st.stop()
        for st in self.streams:
            st.wait(1500)
        self.streams = []

    def _apply_seek(self):
        """把当前播放头换算成每个机位的源时间，交给各自管道重定位。"""
        if not self.streams:
            return
        for i, a in enumerate(self.angles):
            st = self._by_index.get(i)
            if st is None:
                continue
            st.seek(grab_time(a, self.clip, self.playhead, self.fps))

    def _on_stream_frame(self, index: int, img):
        if 0 <= index < len(self.cells):
            self.cells[index].set_image(QPixmap.fromImage(img))
            self._have_pix = True

    def _on_stream_fail(self, index: int, msg: str):
        if 0 <= index < len(self.cells):
            self.cells[index].set_note(msg)
        # 任一路解码失败就整体退回逐帧抓图，别让片子半黑着
        if self.live_on:
            self.live_on = False
            try:
                self.live_btn.setChecked(False)
            except RuntimeError:
                pass
            self._stop_streams()
            self._start_jobs()

    def _on_live_toggled(self, on: bool):
        self.live_on = bool(on)
        self.head.setText(self._head_text())
        if self.live_on:
            self._stop_worker()
            self._start_streams()
        else:
            self._stop_streams()
            self._start_jobs()

    def _stop_worker(self):
        if self.worker is not None and self.worker.isRunning():
            self.worker.cancel()
            self.worker.wait(1500)
        self._pending = False

    def _start_jobs(self):
        self.head.setText(self._head_text())
        self._update_tcs()
        jobs = []
        for i, a in enumerate(self.angles):
            src = str(a.get("src") or "")
            self.cells[i].set_note("抓帧中…")
            if not src:
                self.cells[i].set_note("无机位源文件")
                continue
            jobs.append((i, src, grab_time(a, self.clip, self.playhead, self.fps)))
        self.worker = GrabWorker(jobs, self)
        self.worker.one.connect(self._on_one)
        self.worker.fail.connect(self._on_fail)
        self.worker.done.connect(self._on_done)
        self.worker.start()

    def follow(self, frame: int):
        """v0.7.91 主窗播放 / 拖动播放头时推进来的一帧。

        实时模式：只更新目标时间并让 60 ms 内的连续拖动合并成一次重定位；
        抓帧模式：上一批还没抓完就只记 pending —— 抓完立刻补最新那一帧。
        """
        if not self.follow_on:
            return
        frame = int(frame)
        if frame == self.playhead and self._have_pix:
            return
        self.playhead = frame
        self.head.setText(self._head_text())
        self._update_tcs()
        if self._live_ok():
            self._live_timer.start()         # 合并拖动
            return
        if self.worker is not None and self.worker.isRunning():
            self._pending = True
            return
        self._start_jobs()

    def _on_follow_toggled(self, on: bool):
        self.follow_on = bool(on)
        self.head.setText(self._head_text())
        if self.follow_on:
            self.follow(self.playhead)

    def _on_one(self, index: int, path: str):
        if 0 <= index < len(self.cells):
            self.cells[index].set_pixmap(path)
            self.cells[index].set_active(index == self.active)
            self._have_pix = True

    def _on_fail(self, index: int, msg: str):
        if 0 <= index < len(self.cells):
            self.cells[index].set_note(msg)

    def _on_done(self):
        if self._pending:
            self._pending = False
            self._start_jobs()

    # ---------- 切机位 ----------
    def _pick(self, index: int):
        if index == self.active:
            return
        self.active = int(index)
        for i, c in enumerate(self.cells):
            c.set_active(i == self.active)
        self.anglePicked.emit(self.active)

    def set_active(self, index: int):
        """主窗切机位成功后回填高亮（撤销时也会调）。"""
        self.active = int(index)
        for i, c in enumerate(self.cells):
            c.set_active(i == self.active)

    # ---------- v0.7.91 时间码偏移 ----------
    def _cell_menu(self, index: int, gpos: QPoint):
        if not (0 <= index < len(self.cells)):
            return
        cur = self._off_of(self.angles[index])
        m = QMenu(self)
        m.setObjectName("CutMenu")
        m.addAction(f"机位 {index + 1} · 当前偏移 {cur:+.0f} 帧").setEnabled(False)
        m.addSeparator()
        half = max(1, int(round(self.fps / 2.0)))
        acts = [
            ("前进 1 帧", 1.0),
            ("后退 1 帧", -1.0),
            (f"前进半秒（{half} 帧）", float(half)),
            (f"后退半秒（{half} 帧）", float(-half)),
        ]
        for text, delta in acts:
            a = m.addAction(text)
            a.triggered.connect(
                lambda _=False, d=delta: self._bump(index, cur + d))
        m.addSeparator()
        a0 = m.addAction("对齐到该机位源入点")
        a0.triggered.connect(lambda _=False: self._bump(index, self._to_src_in(index)))
        a1 = m.addAction("偏移清零")
        a1.triggered.connect(lambda _=False: self._bump(index, 0.0))
        m.exec(gpos)

    def _to_src_in(self, index: int) -> float:
        """让该格显示的正好是它自己的 src_in（帧）：off = -(playhead-start)"""
        return float(int(self.clip.start) - int(self.playhead))

    def _bump(self, index: int, off: float):
        off = round(max(-750.0, min(750.0, float(off))), 3)
        a = self.angles[index]
        if abs(self._off_of(a) - off) < 1e-6:
            return
        self._apply_off(index, off)        # 先改本地副本重画，主窗随后把模型对齐过来
        self.offsetChanged.emit(index, off)
        self.reload()

    def _apply_off(self, index: int, off: float):
        try:
            self.angles[index]["off"] = float(off)
        except Exception:                                  # noqa: BLE001
            pass
        self.cells[index].set_off(off)

    def set_offsets(self, angles: list | None = None):
        """主窗压完撤销后回填（撤销会改 clip.multicam，按最新角度重画）。"""
        if angles is not None:
            self.angles = [dict(a) for a in angles]
        else:
            self.angles = self.clip.mc_angles()
        for i, a in enumerate(self.angles[:len(self.cells)]):
            self.cells[i].set_off(self._off_of(a))
        self._update_tcs()

    def closeEvent(self, ev):                              # noqa: N802
        try:
            self._live_timer.stop()
        except RuntimeError:
            pass
        self._stop_streams()                 # v0.8.56 关窗必须收管道，别留孤儿 ffmpeg
        if self.worker is not None and self.worker.isRunning():
            self.worker.cancel()
            self.worker.wait(1500)
        super().closeEvent(ev)
