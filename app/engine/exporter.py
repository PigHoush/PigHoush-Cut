"""导出引擎（U4）：把整条时间轴落成可在任何播放器打开的成片

和 Compositor 的关系：**共用同一条 filter_complex，只换编码档与输出位置**。
预览是 `veryfast/crf 20` 的代理片，导出是 `slow/crf 18`（或 HEVC）的交付片，
画面构图、转场、字幕、混音逻辑完全一致 —— 这样"预览看到的"就是"导出的"。
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QObject, Signal

from .compositor import Compositor

# job → (显示名, build_cmd 的 profile)
# v0.6.3：编码器拆成 4 档，NVENC 两档走显卡（同画质更快，但需要驱动支持）
PROFILES = {
    "h264": ("H.264 · 通用", "export"),
    "hevc": ("HEVC · 体积小", "export_hevc"),
    "h264_nvenc": ("H.264 · 显卡加速", "export"),
    "hevc_nvenc": ("HEVC · 显卡加速", "export_hevc"),
}

# 硬件编码器是否可用（导入期探一次，别让用户等到导出才报错）
def nvenc_available() -> bool:
    try:
        import subprocess
        out = subprocess.run(["ffmpeg", "-hide_banner", "-encoders"],
                             capture_output=True, text=True, timeout=20).stdout
        return "h264_nvenc" in out
    except Exception:          # noqa: BLE001
        return False


def safe_name(name: str) -> str:
    bad = '\\/:*?"<>|'
    s = "".join(ch for ch in (name or "") if ch not in bad).strip()
    return (s or "未命名工程").replace(" ", "_")


class Exporter(QObject):
    progress = Signal(int)      # 0–100
    finished = Signal(str)      # 成片路径
    failed = Signal(str)        # 错误文本

    def __init__(self, root: Path, out_dir: Path | None = None, parent=None):
        super().__init__(parent)
        self.root = Path(root)
        self.out_dir = Path(out_dir or (self.root / "exports"))
        self.out_dir.mkdir(parents=True, exist_ok=True)
        # 独立实例：导出和预览可以各自持有一条 ffmpeg，互不打断
        self.comp = Compositor(self.root)
        self.comp.progress.connect(self.progress)
        self.comp.finished.connect(self.finished)
        self.comp.failed.connect(self.failed)
        self._out: Path | None = None
        self._running = False
        # 只连一次：成功/失败都算这一趟结束（反复 start 不会把回调叠起来）
        self.comp.finished.connect(self._settle)
        self.comp.failed.connect(self._settle)

    def _settle(self, *_a):
        self._running = False

    @property
    def running(self) -> bool:
        return self._running

    def target(self, project, ext: str = "mp4", name: str | None = None,
               out_dir=None) -> Path:
        ts = datetime.now().strftime("%Y%m%d-%H%M%S")
        ext = (ext or "mp4").lstrip(".").lower()
        d = Path(out_dir) if out_dir else self.out_dir
        d.mkdir(parents=True, exist_ok=True)
        return d / f"{safe_name(name or project.name)}_{ts}.{ext}"

    def start(self, project, job: str = "h264",
              crf: int | None = None, abitrate: int | None = None,
              gop: int | None = None, span: tuple[int, int] | None = None,
              canvas: tuple[int, int] | None = None, out_fps: int | None = None,
              container: str = "mp4", audio_fmt: str | None = None,
              vbitrate: float | None = None, asr: int = 48000, ach: int = 2,
              audio_on: bool = True, burn_sub: bool = True,
              name: str | None = None, out_dir=None,
              srt_out: bool = False, loudnorm: bool = False,
              loud_i: float = -14.0) -> Path:
        """canvas / out_fps：成片画布与帧率；container：mp4 / mov；
        audio_fmt：给了 mp3 / wav 就只导音轨（不渲画面）。

        v0.6.3：job 可含 nvenc 两档；vbitrate（Mbps）给了就走平均码率，
        asr / ach 输出采样率与声道；audio_on=False 只出画面；
        burn_sub=False 不烧字幕；name / out_dir 覆盖文件名与输出目录；
        srt_out=True 时把字幕另存为同名 .srt（跟随 span 区间裁时间戳）。"""
        if self._running:
            raise RuntimeError("导出已在进行中")
        fmt = (audio_fmt or "").lower()
        ext = fmt if fmt in ("mp3", "wav") else (container or "mp4").lower()
        out = self.target(project, ext, name=name, out_dir=out_dir)
        # 入点/出点时按区间渲：window 让引擎只处理 [a,b) 并在出口归零，
        # 出来的成片从 0 开始、长度正好是 (b-a)，不用二次裁切
        win = None
        if span:
            a, b = int(span[0]), int(span[1])
            if b > a and (a > 0 or b < project.duration):
                win = (a, b)
        if fmt in ("mp3", "wav"):
            args = self.comp.build_audio_cmd(project, out, fmt=fmt,
                                             abitrate=abitrate, window=win,
                                             asr=asr, ach=ach,
                                             loudnorm=loudnorm, loud_i=loud_i)
        else:
            job = job if job in PROFILES else "h264"
            # 导出的字幕单独落一份，避免和预览缓存共用同一个 .ass
            ass = self.root / "runtime" / "cache" / f"export_{out.stem}.ass"
            args = self.comp.build_cmd(project, out, profile=PROFILES[job][1], ass_out=ass,
                                       crf=crf, abitrate=abitrate, gop=gop, window=win,
                                       canvas=canvas, out_fps=out_fps,
                                       codec=job, vbitrate=vbitrate,
                                       asr=asr, ach=ach,
                                       burn_sub=burn_sub, audio_on=audio_on,
                                       loudnorm=loudnorm, loud_i=loud_i)
            if srt_out:
                # 外挂字幕比成片先落盘：ffmpeg 就算中途失败，文本也不至于白等一趟
                from .subtitles import write_srt
                write_srt(project, out.with_suffix(".srt"), window=win)
        if not self.comp.run(args, out):
            raise RuntimeError("ffmpeg 忙")
        self._out = out
        self._running = True
        return out

    def stop(self) -> None:
        self.comp.stop()
        self._running = False

    # ---------- v0.7.6：动图 GIF / 封面图 ----------
    def _win(self, project, span) -> tuple[int, int] | None:
        if not span:
            return None
        a, b = int(span[0]), int(span[1])
        if b > a and (a > 0 or b < project.duration):
            return (a, b)
        return None

    def start_gif(self, project, width: int = 480, gfps: int = 12,
                  span=None, canvas=None, out_dir=None,
                  name: str | None = None) -> Path:
        """动图：复用同一条合成链，尾接 palettegen/paletteuse，无音轨、无限循环"""
        if self._running:
            raise RuntimeError("导出已在进行中")
        out = self.target(project, "gif", name=name, out_dir=out_dir)
        args = self.comp.build_cmd(project, out, profile="preview",
                                   window=self._win(project, span),
                                   canvas=canvas, out_fps=int(gfps),
                                   burn_sub=True, audio_on=False, proxy=False,
                                   gif=(int(width), int(gfps)))
        if not self.comp.run(args, out):
            raise RuntimeError("ffmpeg 忙")
        self._out = out
        self._running = True
        return out

    def cover(self, project, frame: int, canvas=None, out_dir=None,
              name: str | None = None, ext: str = "png") -> Path:
        """封面图：只渲播放头那一帧，PNG（或 JPG）直接落盘"""
        if self._running:
            raise RuntimeError("导出已在进行中")
        f = max(0, min(int(frame), max(0, int(project.duration) - 1)))
        out = self.target(project, ext, name=name, out_dir=out_dir)
        ext = (ext or "png").lstrip(".").lower()
        args = self.comp.build_cmd(project, out, profile="preview",
                                   window=(f, f + 1), canvas=canvas,
                                   burn_sub=True, audio_on=False, still=True, proxy=False)
        if not self.comp.run(args, out):
            raise RuntimeError("ffmpeg 忙")
        self._out = out
        self._running = True
        return out

