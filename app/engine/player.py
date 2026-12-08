"""libmpv 播放器封装（U3 预览）

- libmpv-2.dll 放 `runtime/mpv/`，首次用时把该目录塞进 PATH（python-mpv 按文件名加载）
- 渲染进 Qt 子窗口（`wid`），不另开窗口
- 只做：装片、播放/暂停、seek、读时长与位置、音量；时间轴驱动留给 U4
"""
from __future__ import annotations

import math
import os
import sys
from pathlib import Path
from PySide6.QtCore import QObject, QTimer, Signal
from ..roots import ROOT  # noqa: E402  —— 打包后根目录由 exe 位置决定

MPV_DIR = ROOT / "runtime" / "mpv"
DLL = MPV_DIR / "libmpv-2.dll"

# v0.7.106：播放时 33ms 一次（≈30 次/秒，播放头肉眼连续），暂停时降到 150ms 省 CPU
PLAY_POLL_MS = 33
IDLE_POLL_MS = 150


class PlayerError(RuntimeError):
    pass


def ensure_mpv_env():
    """把 runtime/mpv 加进 PATH 并 import mpv。缺 dll 时给出可执行的提示。"""
    if not DLL.exists():
        raise PlayerError(f"缺少 {DLL}，请把 libmpv-2.dll 放到 runtime/mpv/")
    d = str(MPV_DIR)
    if d not in os.environ.get("PATH", ""):
        os.environ["PATH"] = d + os.pathsep + os.environ.get("PATH", "")
    try:
        import mpv  # noqa: WPS433
    except OSError as e:
        raise PlayerError(f"libmpv 加载失败：{e}") from e
    return mpv


class Player(QObject):
    posChanged = Signal(float)     # 秒
    durChanged = Signal(float)
    stateChanged = Signal(bool)    # True = 暂停
    errorRaised = Signal(str)

    def __init__(self, host, parent=None):
        super().__init__(parent)
        self._host = host
        self._mpv = None
        self._loaded = False
        self._pending_seek = 0.0
        self._seek_tries = 0
        self._timer = QTimer(self)
        self._timer.setInterval(IDLE_POLL_MS)
        self._timer.timeout.connect(self._poll)
        # 播放条上的全局倍速 / 音量偏移（与片段自身的 speed / gain 叠加）
        self._ui_rate = 1.0
        self._ui_db = 0.0
        self._ui_mute = False
        self._look_clip = None
        self._guides = ""            # v0.7.40 预览辅助线："" | grid | safe

    # ---------- 生命周期 ----------
    @property
    def ready(self) -> bool:
        return self._mpv is not None

    def ensure(self) -> bool:
        if self._mpv is not None:
            return True
        try:
            mpv = ensure_mpv_env()
            self._mpv = mpv.MPV(
                wid=str(int(self._host.winId())),
                vo="gpu",
                ao="wasapi",
                osc=False,
                osd_level=0,
                input_default_bindings=False,
                input_vo_keyboard=False,
                keep_open="yes",
                hr_seek="yes",
                pause=True,
                loglevel="error",
            )
        except Exception as e:                      # 任何时候都不该把主界面拖崩
            self.errorRaised.emit(str(e))
            return False
        self._timer.start()
        return True

    def close(self):
        self._timer.stop()
        if self._mpv is not None:
            try:
                self._mpv.terminate()
            finally:
                self._mpv = None

    # ---------- v0.7.40 预览辅助线（三分网格 / 安全区）----------
    GUIDE_VF = {
        "grid": ("lavfi=[drawbox=x=iw/3:y=0:w=2:h=ih:color=white@0.45:t=fill,"
                 "drawbox=x=iw*2/3:y=0:w=2:h=ih:color=white@0.45:t=fill,"
                 "drawbox=x=0:y=ih/3:w=iw:h=2:color=white@0.45:t=fill,"
                 "drawbox=x=0:y=ih*2/3:w=iw:h=2:color=white@0.45:t=fill]"),
        "safe": ("lavfi=[drawbox=x=iw*0.05:y=ih*0.05:w=iw*0.9:h=ih*0.9:"
                 "color=white@0.55:t=2,"
                 "drawbox=x=iw*0.10:y=ih*0.10:w=iw*0.8:h=ih*0.8:"
                 "color=white@0.35:t=2]"),
    }

    def set_guides(self, kind: str = "") -> bool:
        """给 mpv 挂 / 摘辅助线滤镜。kind: "" | grid | safe。"""
        self._guides = kind if kind in self.GUIDE_VF else ""
        if self._mpv is None:
            return False
        try:
            self._mpv.vf = self.GUIDE_VF.get(self._guides, "")
            return True
        except Exception as e:                       # 老显卡不支持 lavfi 时只是画不出线
            self.errorRaised.emit(f"辅助线不可用：{e}")
            return False

    # ---------- 播放 ----------
    def load(self, path: str | Path, start: float = 0.0) -> bool:
        if not self.ensure():
            return False
        p = str(path)
        if not Path(p).exists():
            self.errorRaised.emit(f"素材不存在：{p}")
            return False
        self._mpv.play(p)
        self._loaded = True
        # 刚 play 时文件还没加载完，直接 seek 会抛 -12（Error running mpv command）；
        # 记下来，等 _poll 里 duration 有值再补一次
        self._pending_seek = float(start) if start else 0.0
        self._seek_tries = 0
        self._mpv.pause = True
        self._sync_poll_rate()
        if self._guides:                     # 换片后把辅助线滤镜重新挂上
            try:
                self._mpv.vf = self.GUIDE_VF.get(self._guides, "")
            except Exception:
                pass
        self.stateChanged.emit(True)
        self._poll()
        return True

    def toggle_play(self):
        if self._mpv is None or not self._loaded:
            return
        self._mpv.pause = not bool(self._mpv.pause)
        self._sync_poll_rate()
        self.stateChanged.emit(bool(self._mpv.pause))

    def pause(self):
        if self._mpv is not None:
            self._mpv.pause = True
            self._sync_poll_rate()
            self.stateChanged.emit(True)

    def play(self):
        """从外部恢复播放（拖动进度条后接着放）"""
        if self._mpv is not None and self._loaded:
            self._mpv.pause = False
            self._sync_poll_rate()
            self.stateChanged.emit(False)

    def _sync_poll_rate(self):
        """v0.7.106：播放中 33ms、暂停 150ms 轮询，播放头才能走得顺。"""
        try:
            playing = self._mpv is not None and self._loaded and not bool(self._mpv.pause)
        except Exception:
            playing = False
        self._timer.setInterval(PLAY_POLL_MS if playing else IDLE_POLL_MS)

    def step(self, seconds: float):
        if self._mpv is None or not self._loaded:
            return
        try:
            cur = float(self._mpv.time_pos or 0.0)
        except Exception:
            cur = 0.0
        self.seek(cur + seconds)

    def seek(self, seconds: float):
        if self._mpv is None or not self._loaded:
            return
        # 注意：python-mpv 的 MPV.seek(reference=...) 在暂停态会静默跳到 0，必须走 command
        self._mpv.command("seek", max(0.0, float(seconds)), "absolute")
        self._poll()

    @property
    def duration(self) -> float:
        try:
            return float(self._mpv.duration or 0.0) if self._mpv else 0.0
        except Exception:
            return 0.0

    @property
    def position(self) -> float:
        try:
            return float(self._mpv.time_pos or 0.0) if self._mpv else 0.0
        except Exception:
            return 0.0

    @property
    def paused(self) -> bool:
        try:
            return bool(self._mpv.pause) if self._mpv else True
        except Exception:
            return True

    # ---------- 变换 / 音量（U3 第二步：拖滑杆画面真的变）----------
    def apply_look(self, clip) -> None:
        """把片段的 scale / rot / gain / x / y 落到 mpv 属性上。

        - scale  (0.5–2.0 倍) → video-zoom = log2(scale)，以画面中心为基准缩放
        - rot    (度)         → video-rotate（0–360，mpv 逆时针为正）
        - gain   (dB)         → volume = 100 * 10^(dB/20)
        - x / y  (像素, 画布 1920×1080) → video-pan-x/y = 像素 / 画布宽高
        """
        if self._mpv is None or clip is None:
            return
        self._look_clip = clip
        try:
            scale = max(0.05, float(getattr(clip, "scale", 1.0)))
            self._mpv.video_zoom = math.log2(scale)
            self._mpv.video_rotate = int(round(float(getattr(clip, "rot", 0.0)) % 360.0))
            db = float(getattr(clip, "gain", 0.0)) + self._ui_db
            self._mpv.volume = 100.0 * (10.0 ** (db / 20.0))
            self._mpv.video_pan_x = float(getattr(clip, "x", 0)) / (1920.0 * scale)
            self._mpv.video_pan_y = float(getattr(clip, "y", 0)) / (1080.0 * scale)
            # 总是写，否则从 2.0x 切到 1.0x 的片段会继续按 2.0x 播
            self._mpv.speed = max(0.05, float(getattr(clip, "speed", 1.0))) * self._ui_rate
            self._mpv.mute = self._ui_mute
        except Exception as e:
            self.errorRaised.emit(f"apply_look: {e}")

    # ---------- 播放条：倍速 / 音量 / 静音 ----------
    @property
    def ui_rate(self) -> float:
        return self._ui_rate

    @property
    def ui_db(self) -> float:
        return self._ui_db

    @property
    def ui_mute(self) -> bool:
        return self._ui_mute

    def set_rate(self, rate: float) -> None:
        self._ui_rate = max(0.1, min(8.0, float(rate)))
        if self._mpv is not None:
            try:
                base = float(getattr(self._look_clip, "speed", 1.0)) if self._look_clip else 1.0
                self._mpv.speed = max(0.05, base) * self._ui_rate
            except Exception as e:
                self.errorRaised.emit(f"set_rate: {e}")

    def set_volume_db(self, db: float) -> None:
        self._ui_db = float(db)
        if self._mpv is not None:
            try:
                base = float(getattr(self._look_clip, "gain", 0.0)) if self._look_clip else 0.0
                self._mpv.volume = 100.0 * (10.0 ** ((base + self._ui_db) / 20.0))
            except Exception as e:
                self.errorRaised.emit(f"set_volume_db: {e}")

    def set_mute(self, on: bool) -> None:
        self._ui_mute = bool(on)
        if self._mpv is not None:
            try:
                self._mpv.mute = self._ui_mute
            except Exception as e:
                self.errorRaised.emit(f"set_mute: {e}")

    def read_look(self) -> dict:
        """调参冒烟用：读回 mpv 侧真实生效值（注意 command('get_property') 在 python-mpv 里会报 -4，必须走属性）"""
        if self._mpv is None:
            return {}
        out = {}
        for k in ("video_zoom", "video_rotate", "volume", "video_pan_x", "video_pan_y", "speed"):
            try:
                out[k.replace("_", "-")] = getattr(self._mpv, k)
            except Exception:
                pass
        return out

    def snapshot(self, path: str | Path, mode: str = "video") -> bool:
        """把当前画面存成图片。

        mode="video"  → 解码后的原始帧（不含 zoom/rotate/pan 等播放期变换）
        mode="window" → 窗口实际渲染结果（含变换，裁切与字幕都在），调参验证用这个
        """
        if self._mpv is None or not self._loaded:
            return False
        try:
            self._mpv.command("screenshot-to-file", str(path), mode)
            return Path(path).exists()
        except Exception as e:
            self.errorRaised.emit(str(e))
            return False

    def _poll(self):
        if self._mpv is None or not self._loaded:
            return
        try:
            pos = float(self._mpv.time_pos or 0.0)
            dur = float(self._mpv.duration or 0.0)
        except Exception:
            return
        if getattr(self, "_pending_seek", 0.0) and dur > 0:
            want = self._pending_seek
            if abs(pos - want) > 0.5 and self._seek_tries < 12:
                try:
                    self._mpv.command("seek", max(0.0, want), "absolute")
                    self._seek_tries += 1
                except Exception:
                    self._seek_tries += 1
            elif abs(pos - want) <= 0.5:
                self._pending_seek = 0.0
                self._seek_tries = 0
            elif self._seek_tries >= 12:
                self._pending_seek = 0.0
                self._seek_tries = 0
        self.posChanged.emit(pos)
        if dur:
            self.durChanged.emit(dur)
        # 播到尾巴：mpv 自己会停，但 pause 属性不一定会跟着变，
        # 播放按钮图标就会一直停在"暂停中"。这里主动收口一次。
        try:
            if self._mpv.eof_reached and not self._mpv.pause:
                self._mpv.pause = True
                self._sync_poll_rate()
                self.stateChanged.emit(True)
        except Exception:               # noqa: BLE001
            pass
