"""素材库数据（U3 起：假数据，字段与真实导入对齐）。

真实导入后只需把 `mock_media()` 换成扫描目录 + ffprobe：
MediaItem 的 name / dur / kind / thumb 四项语义不变，栅格与时间轴无需改动。
"""
from __future__ import annotations

import random
from dataclasses import dataclass
from pathlib import Path
from ..roots import ROOT  # noqa: E402  —— 打包后根目录由 exe 位置决定

THUMB_DIR = ROOT / "assets" / "thumbs"

# kind → 插入到哪条轨
KIND_TRACK = {"video": "V1", "still": "V2", "audio": "A1"}
# 素材卡拖到时间轴的自定义 MIME（同进程内传 JSON，不依赖临时文件）
MEDIA_MIME = "application/x-pighoush-media"


@dataclass
class MediaItem:
    id: int
    name: str          # 显示名（也作为片段名）
    kind: str          # video | still | audio
    dur: int           # 时长（帧）
    thumb: Path | None = None
    tag: str = ""      # 场景 / 道具 / 人声 / 音乐
    src: str = ""      # 源文件路径（真实导入后填）
    has_audio: bool = False   # 视频是否自带音轨（插主轨时据此顺带铺一条 A1 原声）
    fav: bool = False  # 收藏（v0.7.62）：卡片右上角星标，随工程存
    folder: str = ""   # 素材分组名（v0.7.62，空 = 未分组）


SPEC = [
    ("S12_C01_院景_全景", "video", 150, "院落 · 全景"),
    ("S12_C02_廊下_中景", "video", 96, "廊下 · 中景"),
    ("S12_C03_李景洲_特写", "video", 68, "李景洲 · 特写"),
    ("S12_C04_春桃_过肩", "video", 74, "春桃 · 过肩"),
    ("S12_C05_收势_远景", "video", 112, "收势 · 远景"),
    ("S12_C06_土墙_小全", "video", 130, "土墙 · 小全"),
    ("S11_C02_井台_近景", "video", 88, "井台 · 近景"),
    ("S11_C05_院门_外景", "video", 104, "院门 · 外景"),
    ("AI_井台特写", "still", 75, "AI 生成 · 井台"),
    ("黄瓜特写_道具", "still", 60, "黄瓜 · 道具"),
    ("石凳_空镜", "still", 90, "石凳 · 空镜"),
    ("人声_C01", "audio", 110, "人声 · 单人"),
    ("人声_C02-C03", "audio", 240, "人声 · 对话"),
    ("人声_C04-C05", "audio", 210, "人声 · 对话"),
    ("人声_C06", "audio", 84, "人声 · 单人"),
    ("BGM_古风_轻快_01", "audio", 900, "古风 · 轻快"),
    ("BGM_院内_氛围", "audio", 760, "院内 · 氛围"),
    ("BGM_尾段_收", "audio", 420, "尾段 · 收"),
]


def mock_media() -> list[MediaItem]:
    items: list[MediaItem] = []
    samples = sorted((ROOT / "assets" / "samples").glob("*.mp4")) if (ROOT / "assets" / "samples").exists() else []
    for i, (name, kind, dur, tag) in enumerate(SPEC, start=1):
        thumb = THUMB_DIR / f"{name}.png"
        src = ""
        if samples and kind != "audio" and i <= len(samples):
            # 演示用：前几条视频挂上已生成的样片（C01→院景、C02→廊下、C03→李景洲）
            src = str(samples[i - 1])
        items.append(MediaItem(id=i, name=name, kind=kind, dur=dur,
                               thumb=thumb if thumb.exists() else None, tag=tag,
                               src=src))
    rnd = random.Random(3)
    # 轻微抖动，模拟真实导入的参差时长（不影响既有断言）
    for it in items:
        it.dur = max(24, it.dur + rnd.randint(-6, 6))
    return items


def fmt_dur(frames: int, fps: int = 25) -> str:
    s, ff = divmod(max(0, int(frames)), fps)
    m, ss = divmod(s, 60)
    if m:
        return f"{m}:{ss:02d}"
    return f"0:{ss:02d}" if ss else "0:00"
