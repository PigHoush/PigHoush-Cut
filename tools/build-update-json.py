#!/usr/bin/env python3
"""生成 PigHoush Release 更新清单 update.json（协议 schema=1）。

用法示例：
  python build-update-json.py --repo PigHoush/PigHoush-Tela --tool tela --layer webui ^
    --version 1.0.35 --zip _dist\\PigHoush-Tela-1.0.35-update.zip ^
    --changelog CHANGELOG.md --out _dist\\update.json

只依赖 Python 标准库；脚本自算 zip 的字节数与 SHA256，避免手抄。
"""

from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import json
import pathlib
import re
import sys

VERSION_RE = re.compile(r"^[0-9]+(?:\.[0-9]+){1,2}(?:[-+][0-9A-Za-z.-]+)?$")
TOOL_RE = re.compile(r"^[a-z0-9][a-z0-9_-]*$")
SLUG_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")


def _sha256_and_size(path: pathlib.Path) -> tuple[str, int]:
    h = hashlib.sha256()
    size = 0
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
            size += len(chunk)
    return h.hexdigest(), size


def _section_from_changelog(text: str, version: str) -> str:
    """取 CHANGELOG 里 `## v<version>` 开头的一段直到下一个 `## `。"""
    lines = text.splitlines()
    want = re.compile(rf"^##\s+v?{re.escape(version)}(?:\s|·|$)")
    out: list[str] = []
    inside = False
    for line in lines:
        if not inside:
            if want.match(line):
                inside = True
            continue
        if line.startswith("## "):
            break
        out.append(line)
    return "\n".join(out).strip()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Build PigHoush update.json (schema=1)")
    ap.add_argument("--repo", required=True, help="owner/repo")
    ap.add_argument("--tool", required=True, help="tool short name, e.g. tela / cut")
    ap.add_argument("--layer", required=True, choices=["webui", "desktop"])
    ap.add_argument("--version", required=True, help="version without leading v")
    ap.add_argument("--tag", default="", help="release tag, default v<version>")
    ap.add_argument("--zip", required=True, help="path to <tool>-<version>-update.zip")
    ap.add_argument("--asset-name", default="", help="asset name in Release, default zip filename")
    ap.add_argument("--url", default="", help="override asset download URL")
    ap.add_argument("--mirrors", action="append", default=[], help="mirror URL, repeatable")
    ap.add_argument("--published-at", default="", help="ISO time, default now (UTC+8)")
    ap.add_argument("--notes", default="", help="release notes text")
    ap.add_argument("--notes-file", default="", help="read release notes from file")
    ap.add_argument("--changelog", default="", help="extract notes from CHANGELOG.md section")
    ap.add_argument("--min-version", default="", help="minimum version allowed to apply")
    ap.add_argument("--out", required=True, help="output update.json path")
    args = ap.parse_args(argv)

    version = args.version.strip().lstrip("v")
    if not VERSION_RE.match(version):
        ap.error(f"version 格式不对（不带 v，例如 1.0.35）：{args.version!r}")
    if not TOOL_RE.match(args.tool):
        ap.error(f"tool 只能是小写短名：{args.tool!r}")
    if not SLUG_RE.match(args.repo):
        ap.error(f"repo 需要 owner/name：{args.repo!r}")
    tag = (args.tag or f"v{version}").strip()
    if not tag.startswith("v"):
        ap.error(f"tag 需要以 v 开头：{tag!r}")

    zip_path = pathlib.Path(args.zip)
    if not zip_path.is_file():
        ap.error(f"找不到 zip：{zip_path}")
    sha, size = _sha256_and_size(zip_path)
    asset_name = (args.asset_name or zip_path.name).strip()
    url = (args.url or f"https://github.com/{args.repo}/releases/download/{tag}/{asset_name}").strip()
    if not url.startswith("https://"):
        ap.error(f"更新包地址必须是 HTTPS：{url}")
    mirrors = []
    for m in args.mirrors:
        m = m.strip()
        if m:
            if not m.startswith("https://"):
                ap.error(f"镜像地址必须是 HTTPS：{m}")
            mirrors.append(m)

    notes = args.notes.strip()
    if args.notes_file:
        notes = pathlib.Path(args.notes_file).read_text(encoding="utf-8").strip()
    if not notes and args.changelog:
        notes = _section_from_changelog(
            pathlib.Path(args.changelog).read_text(encoding="utf-8"), version)
    if not notes:
        notes = f"v{version}"

    published = args.published_at.strip()
    if not published:
        published = _dt.datetime.now(_dt.timezone(_dt.timedelta(hours=8))).isoformat(timespec="seconds")

    manifest = {
        "schema": 1,
        "tool": args.tool,
        "layer": args.layer,
        "version": version,
        "tag": tag,
        "published_at": published,
        "notes": notes,
        "page": f"https://github.com/{args.repo}/releases/tag/{tag}",
        "min_version": args.min_version.strip(),
        "assets": {
            "update": {
                "url": url,
                "mirrors": mirrors,
                "size": size,
                "sha256": sha,
            }
        },
    }
    out_path = pathlib.Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"已生成 {out_path}（{asset_name}，{size} 字节，sha256 {sha[:12]}…）")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001
        print(f"生成失败：{exc}", file=sys.stderr)
        raise SystemExit(1)
