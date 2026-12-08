"""首次启动自检：把“能不能用”需要的三样东西一次查清。

免安装包分发出去以后，用户最容易踩的坑就是：
- 没装 FFmpeg（或没放进 runtime\\ffmpeg\\bin）
- 漏了 libmpv-2.dll（预览整块黑）
- 模型包没下（AI 页四张卡全按不了）

设计原则：**只查不装、缺了说清楚、给能直接照做的话**。
命令行 `PigHoushCut.exe --selftest` 会把结果打出来并以退出码汇报（0 = 全齐），
方便打包后自动验证；GUI 启动时只在缺东西的情况下弹一次提示。
"""
from __future__ import annotations

import os
import shutil
from dataclasses import dataclass
from pathlib import Path

from .roots import ROOT


@dataclass
class Item:
    key: str
    label: str
    ok: bool
    detail: str
    hint: str


def find_ffmpeg() -> str | None:
    """与 onset/speakers/sync 同一套顺序，但只做查找、不抛异常。"""
    exe = os.environ.get("PIGCUT_FFMPEG") or shutil.which("ffmpeg")
    if exe and Path(exe).exists():
        return exe
    for p in (ROOT / "runtime" / "ffmpeg" / "bin" / "ffmpeg.exe",
              ROOT / "runtime" / "ffmpeg" / "bin" / "ffmpeg",
              r"C:\ffmpeg\bin\ffmpeg.exe",
              "/usr/bin/ffmpeg"):
        if Path(p).exists():
            return str(p)
    return None


def find_ffprobe() -> str | None:
    ff = find_ffmpeg()
    if not ff:
        return None
    cand = Path(ff).with_name("ffprobe.exe" if ff.lower().endswith(".exe") else "ffprobe")
    return str(cand) if cand.exists() else None


MODELS = (
    ("face", "runtime/models/face/face_detection_yunet_2023mar.onnx", "美颜 / 追脸"),
    ("vocals", "runtime/models/vocals/Kim_Vocal_2.onnx", "人声分离"),
    ("whisper_small", "runtime/models/whisper/small", "字幕（small 模型）"),
    ("whisper_medium", "runtime/models/whisper/medium", "字幕（medium 模型，可不装）"),
)


def check_models() -> tuple[bool, str]:
    """返回（核心模型在不在, 说明）。whisper/medium 只算加分项。"""
    missing = []
    have = []
    for key, rel, label in MODELS:
        p = ROOT / rel
        exists = p.exists() and (p.is_dir() and any(p.iterdir()) if p.is_dir() else p.stat().st_size > 0)
        if exists:
            have.append(label)
        elif key != "whisper_medium":
            missing.append(label)
    if missing:
        return False, "缺：" + "、".join(missing) + f"（放到 {ROOT / 'runtime' / 'models'})"
    extra = "（含 medium）" if any("medium" in h for h in have) else ""
    return True, "、".join(have) + extra


def run_checks() -> list[Item]:
    items: list[Item] = []

    ff = find_ffmpeg()
    items.append(Item(
        "ffmpeg", "FFmpeg", bool(ff),
        ff or "未找到",
        "把 ffmpeg.exe / ffprobe.exe 放进 runtime\\ffmpeg\\bin，或设环境变量 PIGCUT_FFMPEG 指向它",
    ))

    probe = find_ffprobe()
    items.append(Item(
        "ffprobe", "ffprobe", bool(probe),
        probe or "未找到",
        "与 ffmpeg 同目录放一份 ffprobe.exe（导入素材读时长要用）",
    ))

    dll = ROOT / "runtime" / "mpv" / "libmpv-2.dll"
    mpv_ok = dll.exists()
    mpv_detail = str(dll) if mpv_ok else "未找到 runtime\\mpv\\libmpv-2.dll"
    if mpv_ok:
        try:
            # 先塞 PATH 再 import：python-mpv 在 import 期就按文件名去找 dll
            os.environ["PATH"] = str(dll.parent) + os.pathsep + os.environ.get("PATH", "")
            import mpv  # noqa: F401
            mpv_detail += "（可加载）"
        except Exception as e:      # noqa: BLE001
            mpv_ok = False
            mpv_detail += f"（加载失败：{e}）"
    items.append(Item("libmpv", "libmpv 预览引擎", mpv_ok, mpv_detail,
                      "把 libmpv-2.dll 放到 runtime\\mpv\\（预览黑屏、播放键没反应都是缺它）"))

    mok, mdetail = check_models()
    items.append(Item("models", "AI 模型包", mok, mdetail,
                      f"下载模型包解压到 {ROOT / 'runtime' / 'models'}（whisper 目录下按 small/medium 分）"))

    for mod, label, hint in (
        ("PySide6", "Qt 运行库", "重装完整包（不要只拷 exe）"),
        ("numpy", "numpy", "重装完整包"),
        ("cv2", "OpenCV", "重装完整包"),
        ("onnxruntime", "onnxruntime", "AI 功能需要，缺了只影响 AI 页"),
    ):
        try:
            __import__(mod)
            items.append(Item(mod, label, True, "已安装", hint))
        except Exception as e:      # noqa: BLE001
            items.append(Item(mod, label, False, f"导入失败：{e}", hint))
    return items


def format_report(items: list[Item]) -> str:
    lines = [f"PigHoush Cut 自检 · 根目录 {ROOT}"]
    for it in items:
        mark = "OK  " if it.ok else "缺  "
        lines.append(f"[{mark}] {it.label}：{it.detail}")
        if not it.ok:
            lines.append(f"        → {it.hint}")
    bad = sum(1 for i in items if not i.ok)
    lines.append(f"合计 {len(items)} 项，缺 {bad} 项")
    return "\n".join(lines)


def critical_missing() -> list[Item]:
    """影响“能不能打开就用”的项：这里只挑三样，别的缺了只降级不拦人。"""
    keep = {"ffmpeg", "libmpv"}
    bad = [i for i in run_checks() if not i.ok and i.key in keep]
    return bad
