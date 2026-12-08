"""缓存盘点与清理。

`runtime/cache/` 下都是"删了会自动重建"的东西，但各自重建代价差别很大：

| 目录            | 内容                     | 重建代价             | 默认策略             |
| waveform        | 音频波形分桶             | 一次 ffmpeg 解码      | 保 30 天             |
| thumbs          | 素材缩略图               | 抽一帧               | 保 30 天             |
| segments        | 分段代理片（占大头）      | 整段重渲             | 保 7 天 / 超限清旧    |
| ai              | 混音 wav + 转写 json      | 重跑 Whisper（很贵）  | 保 30 天             |
| export_*        | 导出用临时 ass           | 下次导出重建          | 直接清               |
| ai_test         | 冒烟素材                 | 跑 _ai_fixture 重建   | 手动                 |
| matte           | 智能抠像透明缓存          | 重跑 u2net（很贵）    | 保 30 天 / 手动全清   |

策略只在"清理"里用，不自动删 —— 用户明确点了才动。
"""
from __future__ import annotations

import time
from pathlib import Path
from ..roots import ROOT  # noqa: E402  —— 打包后根目录由 exe 位置决定

CACHE = ROOT / "runtime" / "cache"

# name → (相对目录/通配, 中文名, 说明)
KINDS = {
    "segments": ("segments", "分段代理片", "改一处只重渲一块用的中间文件，删了下次全量重渲"),
    "ai": ("ai", "AI 转写缓存", "混音 wav + 转写结果，删了下次要重跑 Whisper"),
    "matte": ("matte", "智能抠像缓存", "u2net 生成的透明视频，删了下次要逐帧重新抠像"),
    "waves": ("waves", "音频波形", "删了滚动时间轴时重新解码"),
    "thumbs": ("thumbs", "素材缩略图", "删了素材库重新抽帧"),
    "tmp": ("export_*.ass", "导出临时字幕", "每次导出都会重建，可以随时清"),
}


def _walk_files(root):
    """遍历 root 下所有文件，产出 (size, mtime)。

    v0.7.98b：原来 `p.rglob("*")` + `f.is_file()` + `f.stat()` 每个文件要打
    三次系统调用（rglob 自己还要 stat 一遍），缓存目录上千个分段文件时
    一次盘点 1.6 万次 `nt.stat`、4.5 秒，全压在主线程上 —— 拖滑杆正好撞上
    就整窗卡死。改用 os.scandir：目录项自带类型，`e.stat()` 在 Windows 上
    直接复用 DIR 缓存，一次遍历拿全 size + mtime。
    """
    import os
    stack = [str(root)]
    while stack:
        d = stack.pop()
        try:
            it = os.scandir(d)
        except OSError:
            continue
        with it:
            for e in it:
                try:
                    if e.is_dir(follow_symlinks=False):
                        stack.append(e.path)
                    elif e.is_file(follow_symlinks=False):
                        st = e.stat(follow_symlinks=False)
                        yield st.st_size, st.st_mtime
                except OSError:
                    continue


def _size(paths) -> tuple[int, int]:
    n = 0
    total = 0
    for p in paths:
        p = Path(p)
        try:
            if p.is_dir():
                for sz, _mt in _walk_files(p):
                    total += sz
                    n += 1
            elif p.is_file():
                total += p.stat().st_size
                n += 1
        except OSError:
            continue
    return n, total


def scan() -> list[dict]:
    """逐类盘点：文件数、体积、最旧/最新时间"""
    out = []
    for key, (glob, label, note) in KINDS.items():
        paths = list(CACHE.glob(glob)) if CACHE.exists() else []
        n = 0
        total = 0
        lo = hi = None
        for p in paths:
            p = Path(p)
            try:
                if p.is_dir():
                    got = False
                    for sz, mt in _walk_files(p):
                        got = True
                        total += sz
                        n += 1
                        lo = mt if lo is None or mt < lo else lo
                        hi = mt if hi is None or mt > hi else hi
                    if not got:                     # 空目录也记下它的时间
                        mt = p.stat().st_mtime
                        lo = mt if lo is None or mt < lo else lo
                        hi = mt if hi is None or mt > hi else hi
                elif p.is_file():
                    st = p.stat()
                    total += st.st_size
                    n += 1
                    lo = st.st_mtime if lo is None or st.st_mtime < lo else lo
                    hi = st.st_mtime if hi is None or st.st_mtime > hi else hi
            except OSError:
                continue
        out.append({"key": key, "label": label, "note": note, "files": n,
                    "mb": round(total / 1024 / 1024, 2),
                    "oldest": lo,
                    "newest": hi,
                    "paths": [str(p) for p in paths]})
    return out


# 体积缓存：菜单徽标只在「打开缓存菜单 / 清理完 / 导出完」时用得上，
# 没必要每几秒把整个缓存目录 stat 一遍。10 秒内的重复询问直接给上次的结果。
_TOTAL = {"t": 0.0, "mb": 0.0}


def total_mb(force: bool = False, ttl: float = 10.0) -> float:
    now = time.time()
    if not force and _TOTAL["t"] and (now - _TOTAL["t"]) < ttl:
        return _TOTAL["mb"]
    mb = 0.0
    if CACHE.exists():
        for _key, (glob, _label, _note) in KINDS.items():
            mb += _size(list(CACHE.glob(glob)))[1]
    mb = round(mb / 1024 / 1024, 2)
    _TOTAL["t"] = now
    _TOTAL["mb"] = mb
    return mb


def purge(keys=("segments", "ai", "matte", "waves", "thumbs", "tmp"), older_days: float | None = None) -> dict:
    """删指定类别；`older_days` 非空时只删该天数之前的文件。返回 {key: (删除数, MB)}"""
    import shutil
    cutoff = time.time() - older_days * 86400 if older_days else None
    done = {}
    for key in keys:
        if key not in KINDS:
            continue
        glob = KINDS[key][0]
        n = 0
        freed = 0
        for p in (list(CACHE.glob(glob)) if CACHE.exists() else []):
            try:
                if p.is_dir():
                    if cutoff is None:
                        freed += _size([p])[1]
                        shutil.rmtree(p)
                        n += 1
                    else:
                        for f in list(p.rglob("*")):
                            if f.is_file() and f.stat().st_mtime < cutoff:
                                freed += f.stat().st_size
                                f.unlink()
                                n += 1
                        if not any(p.rglob("*")):
                            shutil.rmtree(p, ignore_errors=True)
                elif p.is_file():
                    if cutoff is None or p.stat().st_mtime < cutoff:
                        freed += p.stat().st_size
                        p.unlink()
                        n += 1
            except OSError:
                pass
        done[key] = (n, round(freed / 1024 / 1024, 2))
    _TOTAL["t"] = 0.0                    # 删完作废体积缓存，下次问到的就是新值
    return done
