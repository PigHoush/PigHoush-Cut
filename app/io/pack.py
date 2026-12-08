"""素材包（v0.7.7 · P1 #14）：把工程 + 用到的素材收成一个能整包搬走的文件夹

为什么不是简单「另存为」：工程里 `src` 都是绝对路径，换台机器 / 换个盘就全断链。
这里把每个被引用到的素材复制进 `<工程名>_素材包/`，重写工程里的 src 为 `media/xxx`，
再配一份 `manifest.json` 记录「谁来自哪里」——对方打开包里的 .otio 就能直接用。

约定
- 目录结构：`<工程名>.otio` / `media/`（去重后的素材） / `fonts/`（工程字体） / `manifest.json` / `说明.txt`
- 素材名保持原文件名，重名加 `_2`、`_3`；同一文件被多条片段引用只拷一份
- 缺文件不阻断：记进 manifest 的 missing，工程里那几条 src 置空（打开时显示占位），
  不把死路径写进包里
- zip 是「另存一份压缩包」，原文件夹保留（用户可能马上要打开检查）
"""
from __future__ import annotations

import json
import shutil
import zipfile
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

MEDIA_DIR = "media"
FONT_DIR = "fonts"
MANIFEST = "manifest.json"
README = "说明.txt"
_BAD_CHARS = '\\/:*?"<>|'


def _safe_stem(name: str, limit: int = 80) -> str:
    s = "".join("_" if ch in _BAD_CHARS else ch for ch in (name or ""))
    s = "_".join(s.split()).strip("._")
    return (s or "未命名素材")[:limit]


def _resolve(src: str, root: Path) -> Path | None:
    """src → 真实文件。相对路径按工程根解释（包里就是相对 otio 所在目录的上一级）。"""
    if not src:
        return None
    p = Path(src)
    if not p.is_absolute():
        p = Path(root) / p
    try:
        p = p.resolve()
    except OSError:
        p = p.absolute()
    return p if p.exists() and p.is_file() else None


@dataclass
class PackItem:
    """一份要进包的素材"""
    src: str                     # 工程里原来的写法
    path: Path | None            # 找到的真实文件；None = 缺文件
    name: str = ""               # 包内文件名（media/ 下）
    size: int = 0
    used_by: list[str] = field(default_factory=list)   # 哪几条片段/素材条目在用它


@dataclass
class PackResult:
    folder: Path
    project_path: Path | None = None
    zip_path: Path | None = None
    copied: list[PackItem] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    total_bytes: int = 0
    duplicates: int = 0          # 被合并掉的重复引用次数
    fonts: int = 0

    @property
    def summary(self) -> str:
        mb = self.total_bytes / 1_048_576
        size = f"{mb:.1f} MB" if mb >= 1 else f"{self.total_bytes // 1024} KB"
        s = f"{len(self.copied)} 个素材 · {size}"
        if self.duplicates:
            s += f" · 合并重复 {self.duplicates}"
        if self.missing:
            s += f" · 缺 {len(self.missing)}"
        return s


def _collect(project, media, root: Path) -> list[PackItem]:
    """按真实路径去重，给出稳定的包内文件名"""
    by_key: dict[str, PackItem] = {}
    items: list[PackItem] = []

    def add(src: str, who: str):
        p = _resolve(src, root)
        key = str(p).lower() if p else f"missing::{src}".lower()
        if key in by_key:
            it = by_key[key]
            if who not in it.used_by:
                it.used_by.append(who)
            return
        it = PackItem(src=src, path=p)
        if p:
            it.name = p.name
        by_key[key] = it
        items.append(it)

    for c in project.all_clips():
        if getattr(c, "src", ""):
            add(c.src, f"{c.track}:{c.name}")
    for m in media or []:
        if getattr(m, "src", ""):
            add(m.src, f"素材库:{getattr(m, 'name', '')}")

    # 同名不同文件 → 加序号，避免互相覆盖
    used: dict[str, int] = {}
    for it in items:
        if not it.name:
            continue
        base = Path(it.name)
        stem, suffix = base.stem, base.suffix
        n = used.get(it.name.lower(), 0)
        if n:
            it.name = f"{stem}_{n + 1}{suffix}"
        used[it.name.lower()] = n + 1
    return items


def plan(project, media, root: Path) -> tuple[list[PackItem], list[str], int]:
    """只算不动盘：返回 (条目, 缺失列表, 重复次数)。给 UI 预检与测试用。"""
    items = _collect(project, media, root)
    missing = [it.src for it in items if it.path is None]
    dup = sum(len(it.used_by) - 1 for it in items if len(it.used_by) > 1)
    return items, missing, dup


def _write_manifest(folder: Path, project, items, missing, fonts, engine_tag: str = ""):
    doc = {
        "app": "PigHoush Cut",
        "engine": engine_tag,
        "created": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "project": project.name,
        "fps": int(getattr(project, "fps", 25) or 25),
        "canvas": [1920, 1080],
        "items": [
            {
                "packed": f"{MEDIA_DIR}/{it.name}" if it.path else "",
                "original": it.src,
                "size": it.size,
                "used_by": it.used_by,
            }
            for it in items
        ],
        "missing": missing,
        "fonts": fonts,
    }
    (folder / MANIFEST).write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n",
                                   encoding="utf-8")


def _write_readme(folder: Path, project, res: PackResult):
    lines = [
        f"PigHoush Cut 素材包 · {project.name}",
        "",
        "怎么用：用 PigHoush Cut 打开本目录下的 .otio 工程，素材链路会按包内 media/ 自动接上。",
        "整包可以复制到别的机器 / U 盘，不需要原来的素材目录。",
        "",
        f"素材：{len(res.copied)} 个，共 {res.total_bytes / 1_048_576:.1f} MB",
        "工程字体：fonts/（有导入字体时才会出现）",
        "明细：manifest.json（每个素材的原始路径与使用位置）",
    ]
    if res.missing:
        lines += ["", f"缺文件 {len(res.missing)} 个（工程里对应片段已留空，需要手动补素材）："]
        lines += [f"  · {s}" for s in res.missing[:50]]
        if len(res.missing) > 50:
            lines.append(f"  … 还有 {len(res.missing) - 50} 个，见 manifest.json")
    (folder / README).write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_bundle(project, media, root: Path, dest: str | Path, *,
                 zip_after: bool = True, copy_fonts: bool = True,
                 progress=None, engine_tag: str = "") -> PackResult:
    """把工程 + 素材落到 `dest` 目录（dest 必须不存在或为空），可选再压一个 zip。"""
    from . import otio

    folder = Path(dest)
    if folder.exists() and any(folder.iterdir()):
        raise RuntimeError(f"目标目录已存在且不为空：{folder}")
    folder.mkdir(parents=True, exist_ok=True)
    (folder / MEDIA_DIR).mkdir(exist_ok=True)

    items, missing, dup = plan(project, media, root)
    res = PackResult(folder=folder, missing=missing, duplicates=dup)
    total = len(items) + (1 if zip_after else 0)
    done = 0

    def tick(label: str):
        nonlocal done
        done += 1
        if progress:
            progress(done, total, label)

    for it in items:
        if it.path is None:
            continue
        dst = folder / MEDIA_DIR / it.name
        shutil.copy2(it.path, dst)
        it.size = dst.stat().st_size
        res.total_bytes += it.size
        res.copied.append(it)
        tick(it.name)

    # 字体：只搬工程里真正有的那些（assets/fonts 一般就几个文件，全量搬最省心）
    if copy_fonts:
        src_fonts = Path(root) / "assets" / "fonts"
        if src_fonts.is_dir():
            files = [f for f in src_fonts.iterdir()
                     if f.is_file() and f.suffix.lower() in (".ttf", ".otf", ".ttc")]
            if files:
                (folder / FONT_DIR).mkdir(exist_ok=True)
                for f in files:
                    shutil.copy2(f, folder / FONT_DIR / f.name)
                res.fonts = len(files)

    # 工程本身：深拷贝后把 src 改写成包内相对路径
    import copy as _copy
    proj = _copy.deepcopy(project)
    media_items = _copy.deepcopy(list(media or []))
    name_of = {it.src: it for it in items}

    def rewrite(obj):
        src = getattr(obj, "src", "")
        it = name_of.get(src)
        if not it:
            return
        obj.src = f"{MEDIA_DIR}/{it.name}" if it.path else ""

    for c in proj.all_clips():
        rewrite(c)
    for m in media_items:
        rewrite(m)

    proj_path = otio.save(proj, folder / f"{otio.safe_stem(project.name)}{otio.SUFFIX}",
                          media_items)
    res.project_path = proj_path
    _write_manifest(folder, project, items, missing, res.fonts, engine_tag)
    _write_readme(folder, project, res)

    if zip_after:
        zpath = folder.with_suffix(".zip")
        with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
            for f in sorted(folder.rglob("*")):
                if f.is_file():
                    z.write(f, f.relative_to(folder.parent))
        res.zip_path = zpath
        tick(zpath.name)
    else:
        if progress:
            progress(total, total, "完成")
    return res
