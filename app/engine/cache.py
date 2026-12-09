"""缓存盘点与清理。

`runtime/cache/` 下都是"删了会自动重建"的东西，但各自重建代价差别很大：

| 目录            | 内容                    | 重建代价              | 默认策略             |
| waveform(waves) | 音频波形分桶            | 一次 ffmpeg 解码      | 保 30 天             |
| thumbs          | 素材缩略图              | 抽一帧                | 保 30 天             |
| segments        | 分段代理片（占大头）     | 整段重渲              | 保 7 天              |
| preview_*.mp4   | 合成预览代理片           | 重渲整条预览          | 保 7 天（孤儿可清）  |
| proxy           | 低清代理片              | 重生成                | 保 30 天             |
| lut             | 调色 LUT 烘焙 .cube     | 下次合成重新烘        | 保 30 天             |
| stab            | 防抖分析结果            | 重跑分析              | 保 30 天             |
| vocals          | 人声分离 wav            | 重跑分离模型          | 保 30 天             |
| ai              | 混音 wav + 转写 json    | 重跑 Whisper（很贵）  | 保 30 天             |
| matte           | 智能抠像透明缓存         | 重跑 u2net（很贵）    | 保 30 天 / 手动全清  |
| export_*.ass    | 导出用临时字幕           | 下次导出重建          | 直接清               |
| 未归类(misc)    | `_` 开头的测试/诊断产物  | 无需重建（脚本产物）  | 直接清，可保留 legacy |

策略只在"清理"里用，不自动删 —— 用户明确点了才动。

v0.8.13（基座 C）：原来 `KINDS` 只认 6 类，`runtime/cache` 实测 4396 文件 / 3439 MB
里只有 145.9 MB（4.2%）被认领 —— 徽标写着「145 MB」而目录实际 3.4 GB，用户按这个数字
去做清理决策必然失准。现在把 lut / stab / vocals / proxy / preview 五类补进来，
**未归类项单独一类 misc**（`runtime/cache/legacy/` 是搬过来的历史证据，永远不动），
体积统计也改成整个目录实算。另外补了 `clean()`（按类策略 / 体积上限 / dry-run），
CLI 入口是 `python -m app.main --clean-cache`。
"""
from __future__ import annotations

import os
import shutil
import time
from pathlib import Path

from ..roots import ROOT  # noqa: E402  —— 打包后根目录由 exe 位置决定

CACHE = ROOT / "runtime" / "cache"

# name → (相对目录/通配, 中文名, 说明)
KINDS = {
    "segments": ("segments", "分段代理片", "改一处只重渲一块用的中间文件，删了下次全量重渲"),
    "preview": ("preview_*.mp4", "预览代理片", "合成预览 mp4，按工程签名命名；换工程/改参数会留下孤儿"),
    "proxy": ("proxy", "代理片", "低清代理，删了下次重生成"),
    "lut": ("lut", "调色 LUT 烘焙", "调色链的 .cube，删了下次合成重新烘；旧引擎签名的孤儿都堆在这"),
    "stab": ("stab", "防抖缓存", "防抖分析结果，删了下次重跑分析"),
    "vocals": ("vocals", "人声分离缓存", "mix/vocals/inst wav，删了要重跑分离模型"),
    "ai": ("ai", "AI 转写缓存", "混音 wav + 转写结果，删了下次要重跑 Whisper"),
    "matte": ("matte", "智能抠像缓存", "u2net 生成的透明视频，删了下次要逐帧重新抠像"),
    "waves": ("waves", "音频波形", "删了滚动时间轴时重新解码"),
    "thumbs": ("thumbs", "素材缩略图", "删了素材库重新抽帧"),
    "tmp": ("export_*.ass", "导出临时字幕", "每次导出都会重建，可以随时清"),
}

MISC_KEY = "misc"
MISC_LABEL = "未归类（测试/诊断产物）"
# 这些顶层项永远不碰：legacy 是搬过来的历史残留证据。
# v0.8.16 还加了三个"诊断产物"：它们是 --selftest / --gui-smoke / --clean-cache 自己写的报告，
# 固定文件名、每次覆盖，不会累积；但 misc 的天数策略是 0，一键清理会把刚生成的报告顺手删掉，
# 用户回头想看时已经没了（实测 16 个 misc 条目里就有这 4 个）。
MISC_KEEP = {
    "legacy",
    "selftest.txt",      # --selftest 报告
    "gui-smoke.png",     # --gui-smoke 截图
    "gui-smoke.log",     # --gui-smoke 日志
    "cache-clean.log",   # --clean-cache 报告
}

# 默认保留天数（清理时按类取；0 = 直接清空该类）
POLICY_DAYS = {
    "segments": 7,
    "preview": 7,
    MISC_KEY: 0,          # `_` 开头的测试/诊断产物，脚本随时能重跑，不必留
    "proxy": 30,
    "lut": 30,
    "stab": 30,
    "vocals": 30,
    "ai": 30,
    "matte": 30,
    "waves": 30,
    "thumbs": 30,
    "tmp": 0,
}

# 体积超限时优先清这些（都是可重建、丢了不心疼的）
ORPHAN_KEYS = ("segments", "preview", "lut", "proxy", MISC_KEY)

# 按天数清完还要按"个数"收口的类：这两类按 hash/签名命名，参数一变就新增一个文件，
# 从不过期 —— 实测 lut 274 个 cube 906.7 MB、preview 201 个 135.6 MB，全是最近两天生成的，
# 靠天数一条也删不掉。保留最近的 N 个（正在用的就在最近几个里），其余删。
POLICY_KEEP = {"lut": 50, "preview": 3}


def label_of(key: str) -> str:
    if key == MISC_KEY:
        return MISC_LABEL
    return KINDS[key][1] if key in KINDS else key


def _walk_files(root):
    """遍历 root 下所有文件，产出 (size, mtime)。

    v0.7.98b：原来 `p.rglob("*")` + `f.is_file()` + `f.stat()` 每个文件要打
    三次系统调用（rglob 自己还要 stat 一遍），缓存目录上千个分段文件时
    一次盘点 1.6 万次 `nt.stat`、4.5 秒，全压在主线程上 —— 拖滑杆正好撞上
    就整窗卡死。改用 os.scandir：目录项自带类型，`e.stat()` 在 Windows 上
    直接复用 DIR 缓存，一次遍历拿全 size + mtime。
    """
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


def _walk_entries(root):
    """同 `_walk_files`，但产出 (path, size, mtime)，清理时要按文件删就得有路径。"""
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
                        yield Path(e.path), st.st_size, st.st_mtime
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


def _claimed_names() -> set[str]:
    """已被 KINDS 的 glob 认领的顶层名字。"""
    names: set[str] = set()
    if not CACHE.exists():
        return names
    for _key, (glob, _label, _note) in KINDS.items():
        for p in CACHE.glob(glob):
            names.add(p.name)
    return names


def misc_paths() -> list[Path]:
    """未被 KINDS 认领的顶层项（`_soak` / `_audit_*` / `ai_test` …）；`legacy` 永远排除。"""
    out: list[Path] = []
    if not CACHE.exists():
        return out
    claimed = _claimed_names()
    try:
        it = os.scandir(CACHE)
    except OSError:
        return out
    with it:
        for e in it:
            if e.name in claimed or e.name in MISC_KEEP:
                continue
            out.append(Path(e.path))
    return out


def _paths_of(key: str) -> list[Path]:
    if key == MISC_KEY:
        return misc_paths()
    if key not in KINDS:
        return []
    return list(CACHE.glob(KINDS[key][0])) if CACHE.exists() else []


def scan() -> list[dict]:
    """逐类盘点：文件数、体积、最旧/最新时间。末尾附一条"未归类"。"""
    out = []
    for key in list(KINDS) + [MISC_KEY]:
        paths = _paths_of(key)
        n = 0
        total = 0
        lo = hi = None
        for p in paths:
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
        out.append({"key": key, "label": label_of(key),
                    "note": KINDS[key][2] if key in KINDS else "`_` 开头的测试/诊断脚本产物，或没归类的旧目录",
                    "files": n,
                    "mb": round(total / 1024 / 1024, 2),
                    "oldest": lo,
                    "newest": hi,
                    "paths": [str(p) for p in paths]})
    return out


# 体积缓存：菜单徽标只在「打开缓存菜单 / 清理完 / 导出完」时用得上，
# 没必要每几秒把整个缓存目录 stat 一遍。10 秒内的重复询问直接给上次的结果。
_TOTAL = {"t": 0.0, "mb": 0.0}


def total_mb(force: bool = False, ttl: float = 10.0) -> float:
    """整目录实算（v0.8.13：以前只加 KINDS 认领的 6 类，显示会比实际小一个量级）。"""
    now = time.time()
    if not force and _TOTAL["t"] and (now - _TOTAL["t"]) < ttl:
        return _TOTAL["mb"]
    mb = 0.0
    if CACHE.exists():
        mb = sum(sz for sz, _mt in _walk_files(CACHE)) / 1024 / 1024
    mb = round(mb, 2)
    _TOTAL["t"] = now
    _TOTAL["mb"] = mb
    return mb


def purge(keys=None, older_days: float | None = None, days_map: dict | None = None,
          dry_run: bool = False) -> dict:
    """删指定类别；`older_days` 非空时只删该天数之前的文件。

    `days_map` 可以按类给不同天数（`{key: 天数}`，0 或 None 表示整类清空），
    优先级高于 `older_days`。`dry_run` 只统计不删。返回 {key: (删除数, MB)}。
    """
    keys = list(KINDS) + [MISC_KEY] if keys is None else list(keys)
    done: dict[str, tuple[int, float]] = {}
    for key in keys:
        if key != MISC_KEY and key not in KINDS:
            continue
        if days_map is not None:
            days = days_map.get(key, None)
        else:
            days = older_days
        cutoff = time.time() - days * 86400 if days else None
        n = 0
        freed = 0
        for p in _paths_of(key):
            try:
                if p.is_dir():
                    if cutoff is None:
                        c_n, c_sz = _size([p])
                        freed += c_sz
                        if not dry_run:
                            shutil.rmtree(p, ignore_errors=True)
                        n += c_n or 1          # 按文件数记，报告才和"1911 个文件"对得上
                    else:
                        had_old = False
                        for f, sz, mt in _walk_entries(p):
                            if mt < cutoff:
                                had_old = True
                                freed += sz
                                if not dry_run:
                                    try:
                                        f.unlink()
                                    except OSError:
                                        continue
                                n += 1
                        if had_old and not dry_run:
                            # 目录空了就顺手删掉，省得下次盘点又是一堆空壳
                            try:
                                if not any(os.scandir(p)):
                                    shutil.rmtree(p, ignore_errors=True)
                            except OSError:
                                pass
                elif p.is_file():
                    if cutoff is None or p.stat().st_mtime < cutoff:
                        freed += p.stat().st_size
                        if not dry_run:
                            p.unlink()
                        n += 1
            except OSError:
                pass
        done[key] = (n, round(freed / 1024 / 1024, 2))
    if not dry_run:
        _TOTAL["t"] = 0.0                # 删完作废体积缓存，下次问到的就是新值
    return done


def _trim_to_budget(budget_mb: float, dry_run: bool = False) -> tuple[int, float]:
    """超限就按「最旧先删」从孤儿类里删，直到总量落回 budget_mb 以内。"""
    total = total_mb(force=True)
    if budget_mb <= 0 or total <= budget_mb:
        return 0, 0.0
    cands: list[tuple[float, Path, int]] = []
    for key in ORPHAN_KEYS:
        for p in _paths_of(key):
            try:
                if p.is_dir():
                    for f, sz, mt in _walk_entries(p):
                        cands.append((mt, f, sz))
                elif p.is_file():
                    st = p.stat()
                    cands.append((st.st_mtime, p, st.st_size))
            except OSError:
                continue
    cands.sort(key=lambda t: t[0])
    n = 0
    freed = 0
    for _mt, f, sz in cands:
        if total - freed / 1024 / 1024 <= budget_mb:
            break
        if not dry_run:
            try:
                f.unlink()
            except OSError:
                continue
        n += 1
        freed += sz
    if not dry_run:
        _TOTAL["t"] = 0.0
    return n, round(freed / 1024 / 1024, 2)


def _trim_by_count(key: str, keep: int, dry_run: bool = False) -> tuple[int, float]:
    """按类保留最近 `keep` 个文件，其余删（最新=mtime 最大，正在用的就在里面）。"""
    if keep < 0:
        return 0, 0.0
    files: list[tuple[float, Path, int]] = []
    for p in _paths_of(key):
        try:
            if p.is_dir():
                for f, sz, mt in _walk_entries(p):
                    files.append((mt, f, sz))
            elif p.is_file():
                st = p.stat()
                files.append((st.st_mtime, p, st.st_size))
        except OSError:
            continue
    if len(files) <= keep:
        return 0, 0.0
    files.sort(key=lambda t: t[0], reverse=True)
    n = 0
    freed = 0
    for _mt, f, sz in files[keep:]:
        if not dry_run:
            try:
                f.unlink()
            except OSError:
                continue
        n += 1
        freed += sz
    return n, round(freed / 1024 / 1024, 2)


def clean(days: float | None = None, max_mb: float = 0.0,
          keys=None, dry_run: bool = False) -> dict:
    """一次清理：先按类天数清，再按体积上限兜底。

    - `days=None` → 用 `POLICY_DAYS` 的逐类默认（推荐）
    - `days=N`    → 所有类统一按 N 天（0 = 全清）
    - `max_mb>0`  → 清完仍超过就按最旧优先继续删（只动孤儿类）
    """
    if days is None:
        days_map = dict(POLICY_DAYS)
    else:
        days_map = {key: days for key in list(KINDS) + [MISC_KEY]}
    before = total_mb(force=True)
    done = purge(keys=keys, days_map=days_map, dry_run=dry_run)
    # 天数清完再按个数收口（lut / preview 这类"参数一变就多一个"的缓存）
    for key, keep in POLICY_KEEP.items():
        if keys is not None and key not in keys:
            continue
        c_n, c_mb = _trim_by_count(key, keep, dry_run=dry_run)
        if c_n:
            prev = done.get(key, (0, 0.0))
            done[key] = (prev[0] + c_n, round(prev[1] + c_mb, 2))
    files = sum(v[0] for v in done.values())
    freed = sum(v[1] for v in done.values())
    extra_n, extra_mb = 0, 0.0
    if max_mb and max_mb > 0:
        extra_n, extra_mb = _trim_to_budget(max_mb, dry_run=dry_run)
        files += extra_n
        freed += extra_mb
    after = total_mb(force=True) if not dry_run else round(before - freed, 2)
    return {"done": done, "files": files, "mb": round(freed, 2),
            "before_mb": before, "after_mb": after,
            "budget_files": extra_n, "budget_mb": extra_mb,
            "max_mb": max_mb, "dry_run": dry_run}
