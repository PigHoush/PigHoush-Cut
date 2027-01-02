#!/usr/bin/env python3
r"""构建 PigHoush Cut 的内置更新包与 update.json（协议 schema=1）。

用法（在 Cut 仓库根目录）：
  runtime\editor-python\Scripts\python.exe tools\build-update-zip.py

产物（默认写到 _dist\）：
  PigHoush-Cut-<版本>-update.zip   只含 app / assets / tools 与清单允许的根文件
  update.json                       清单（size / sha256 自算）

只使用 git 已跟踪文件（含已 git add 的暂存文件），不会把 backups、
runtime、projects、.bak、__pycache__ 等本机杂物打进更新包。
"""

from __future__ import annotations

import argparse
import json
import pathlib
import shutil
import subprocess
import sys
import zipfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
COPY_DIRS = ("app", "assets", "tools")
COPY_FILES = (
    "启动 PigHoush Cut.bat",
    "requirements.txt",
    "README.md",
    "CHANGELOG.md",
    "version.json",
)
REPO = "PigHoush/PigHoush-Cut"


def _read_versions() -> tuple[str, str, dict]:
    data = json.loads((ROOT / "version.json").read_text(encoding="utf-8"))
    tag = str(data.get("version") or "").strip()
    if not tag.startswith("v"):
        raise SystemExit(f"version.json 里的 version 需要 v 开头：{tag!r}")
    comp = (ROOT / "app" / "engine" / "compositor.py").read_text(encoding="utf-8")
    import re
    m = re.search(r'^ENGINE_TAG\s*=\s*"([^"]+)"', comp, re.M)
    if not m:
        raise SystemExit("没在 app/engine/compositor.py 找到 ENGINE_TAG")
    if m.group(1) != tag:
        raise SystemExit(f"版本不同步：version.json={tag}，ENGINE_TAG={m.group(1)}")
    return tag, tag.lstrip("v"), data


def _tracked_files() -> list[str]:
    out = subprocess.check_output(
        ["git", "-C", str(ROOT), "-c", "core.quotepath=false", "ls-files", "--", *COPY_DIRS],
        text=True,
        encoding="utf-8",
    )
    files: list[str] = []
    seen: set[str] = set()
    for rel in out.splitlines():
        rel = rel.strip()
        if rel and rel not in seen and (ROOT / rel).is_file():
            seen.add(rel)
            files.append(rel)
    for rel in COPY_FILES:
        if (ROOT / rel).is_file() and rel not in seen:
            seen.add(rel)
            files.append(rel)
    return files


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Build PigHoush Cut update zip + update.json")
    ap.add_argument("--out-dir", default=str(ROOT / "_dist"), help="输出目录，默认 _dist")
    ap.add_argument("--notes", default="", help="清单 notes，默认取 version.json 的 notes")
    args = ap.parse_args(argv)

    tag, version, vdata = _read_versions()
    files = _tracked_files()
    if not any(rel == "app/engine/compositor.py" for rel in files):
        raise SystemExit("更新包缺少 app/engine/compositor.py，检查 git ls-files 输出")

    out_dir = pathlib.Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    zip_name = f"PigHoush-Cut-{version}-update.zip"
    zip_path = out_dir / zip_name
    stage_base = out_dir / ".update-stage"
    stage_root = stage_base / f"PigHoush-Cut-{version}"
    if stage_root.exists():
        shutil.rmtree(stage_root)
    stage_root.mkdir(parents=True, exist_ok=True)
    try:
        for rel in files:
            src = ROOT / rel
            dst = stage_root / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
        tmp_zip = zip_path.with_suffix(".zip.tmp")
        if tmp_zip.exists():
            tmp_zip.unlink()
        with zipfile.ZipFile(tmp_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=7) as zf:
            for rel in files:
                zf.write(stage_root / rel, f"PigHoush-Cut-{version}/{rel}")
        tmp_zip.replace(zip_path)
    finally:
        shutil.rmtree(stage_root, ignore_errors=True)

    notes = args.notes.strip() or str(vdata.get("notes") or f"v{version}").strip()
    builder = ROOT / "tools" / "build-update-json.py"
    manifest_path = out_dir / "update.json"
    subprocess.check_call(
        [
            sys.executable,
            str(builder),
            "--repo", REPO,
            "--tool", "cut",
            "--layer", "desktop",
            "--version", version,
            "--tag", tag,
            "--zip", str(zip_path),
            "--notes", notes,
            "--out", str(manifest_path),
        ]
    )
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    upd = manifest.get("assets", {}).get("update", {})
    print(f"zip: {zip_path} ({zip_path.stat().st_size} bytes)")
    print(f"update.json: {manifest_path} (size={upd.get('size')} sha256={upd.get('sha256')})")
    print(f"files: {len(files)} (tracked by git; wrapper PigHoush-Cut-{version}/)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
