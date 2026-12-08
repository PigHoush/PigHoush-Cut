"""自动保存与崩溃恢复槽位。

每个工程对应一个槽（`runtime/autosave/<sha1(工程路径)[:12]>.json`），内容是完整的
OTIO 文档 —— 和 `io/otio.save` 同一个格式，恢复时直接走 `otio.from_otio`，
不用维护第二套序列化。

三条规则决定"槽里到底算不算丢东西"：
1. 正常保存 / 关闭工程 → 立刻清掉本工程的槽（`clear`）。
2. 进程被强杀 → 槽还在，且比工程文件新 → 启动时算"可能丢东西"（`pending`）。
3. 工程文件本身比槽新（用户手动存过） → 槽作废，不算丢。

写盘一律走 `临时文件 + replace`，避免写一半被杀留下半截 JSON。
"""
from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from ..roots import ROOT  # noqa: E402  —— 打包后根目录由 exe 位置决定

DIR = ROOT / "runtime" / "autosave"
META_KEY = "pigcut_autosave"
MAX_KEEP = 12                     # 槽文件最多留这么多，多了按时间淘汰最旧


def _key(path: str | Path | None) -> str:
    raw = str(Path(path).resolve()) if path else "untitled"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]


def slot(path: str | Path | None) -> Path:
    return DIR / f"{_key(path)}.json"


def write(project, path: str | Path | None, media=None) -> Path:
    """把当前工程写进槽（原子替换）。media 一并存，恢复后素材库不空。"""
    from . import otio
    DIR.mkdir(parents=True, exist_ok=True)
    doc = otio.to_otio(project, media)
    meta = doc.setdefault("metadata", {})
    meta[META_KEY] = {
        "path": str(Path(path).resolve()) if path else "",
        "name": project.name,
        "time": time.strftime("%Y-%m-%d %H:%M:%S"),
        "stamp": time.time(),
        "dur": project.duration,
        "clips": len(project.all_clips()),
    }
    s = slot(path)
    tmp = s.with_suffix(".tmp")
    tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(s)
    _trim()
    return s


def _trim():
    files = sorted(DIR.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    for p in files[MAX_KEEP:]:
        try:
            p.unlink()
        except OSError:
            pass


def clear(path: str | Path | None) -> bool:
    s = slot(path)
    try:
        s.unlink()
        return True
    except OSError:
        return False


def read(path: str | Path) -> dict | None:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def pending() -> list[dict]:
    """启动时调：列出"槽比工程新"的槽（即真的可能丢了东西）"""
    out = []
    if not DIR.exists():
        return out
    for f in DIR.glob("*.json"):
        doc = read(f)
        if not doc:
            continue
        meta = (doc.get("metadata") or {}).get(META_KEY) or {}
        src = meta.get("path") or ""
        stamp = float(meta.get("stamp") or f.stat().st_mtime)
        newer = True
        if src:
            p = Path(src)
            if p.exists():
                newer = p.stat().st_mtime < stamp - 1
            else:
                newer = True       # 工程文件都没了，槽里就是唯一副本
        out.append({"slot": str(f), "src": src, "name": meta.get("name") or "未命名工程",
                    "time": meta.get("time") or "", "stamp": stamp,
                    "dur": meta.get("dur"), "clips": meta.get("clips"),
                    "orphan": (not src) or (not Path(src).exists()),
                    "newer": newer})
    out.sort(key=lambda r: -r["stamp"])
    return [r for r in out if r["newer"]]


def restore(slot_path: str | Path):
    """从槽还原：返回 (工程, 素材条目, 原工程路径, 槽元信息)"""
    from . import otio
    doc = read(slot_path) or {}
    src = ((doc.get("metadata") or {}).get(META_KEY) or {}).get("path") or ""
    project = otio.from_otio(doc)
    items = otio.media_from(doc)
    otio._fill_thumbs(items)                       # noqa: SLF001 同包内部工具
    return project, items, src, (doc.get("metadata") or {}).get(META_KEY) or {}
