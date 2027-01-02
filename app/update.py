"""自查更新 / 一键更新（v0.8.51）。

分三段，各段都能单独用：

1. `check()`   —— 问一句「有没有新版」。优先读 Release 附件 `update.json`（统一更新协议
   schema=1），读不到再退仓库根 `version.json`（raw）与 GitHub API 的 releases/tags。
   **只读，不改任何文件。**
2. `download()` —— 把新版包拉到 `runtime\\updates\\`，有进度回调；清单带 `size` /
   `sha256` 时下载完先校验，不符删掉 `.part` 直接失败。
3. `stage()` / `write_apply_cmd()` / `launch_apply()` —— 解包到 `runtime\\updates\\<版本>\\`，
   校验 `ENGINE_TAG` 真的是这个版本，再生成一个 .cmd：备份要覆盖的文件 → 覆盖 →
   用 `启动 PigHoush Cut.bat` 把程序拉起来。

几条硬规矩（踩过才知道）：

- **只覆盖代码**：`app` / `assets` / `tools` 三个目录 + 几个根文件。`runtime\\`（模型、
  自带 Python、mpv）、`projects\\`、`exports\\`、`backups\\`、`config.json`、`.git` 一律不碰——
  用户的工程和素材不能因为点一下更新就出事。
- **覆盖前先备份**：`backups\\update_<时间戳>\\` 里留一份被替换的目录，更新错了能倒回去。
- **zip 只在白名单站点下**：GitHub 的源码包域名。清单里写别的主机一律拒绝，
  免得哪天清单被改指向别处就成了下载器。
- 版本号只比数字段（`v0.8.50` → `(0, 8, 50)`），前缀 `v`、后缀 `-beta` 都不影响比较。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

from .roots import ROOT

REPO = "PigHoush/PigHoush-Cut"
BRANCH = "main"
# 统一更新协议：Release 附 update.json，检查源优先读它；旧源只在它不可用时兜底
RELEASE_MANIFEST_URL = f"https://github.com/{REPO}/releases/latest/download/update.json"
MANIFEST_URL = f"https://raw.githubusercontent.com/{REPO}/{BRANCH}/version.json"
MANIFEST_TOOL = "cut"
MANIFEST_LAYER = "desktop"
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
PAGE_URL = f"https://github.com/{REPO}/releases"
ZIP_TMPL = "https://codeload.github.com/{repo}/zip/refs/tags/{tag}"
API_LATEST = f"https://api.github.com/repos/{REPO}/releases/latest"
API_TAGS = f"https://api.github.com/repos/{REPO}/tags"

# 覆盖范围：只这几样。加目录前先想清楚「用户的数据会不会在里面」。
COPY_DIRS = ("app", "assets", "tools")
COPY_FILES = ("启动 PigHoush Cut.bat", "requirements.txt", "README.md",
              "CHANGELOG.md", "version.json")

# 允许下载 zip 的主机（GitHub 源码包 + 发行附件）
ZIP_HOSTS = ("codeload.github.com", "github.com", "api.github.com",
             "objects.githubusercontent.com", "github-releases.githubusercontent.com")

UA = "PigHoush-Cut-Updater/1.0"


# ------------------------------------------------------------------ 版本比较
def parse_ver(text) -> tuple[int, ...]:
    """`v0.8.50` / `0.8.50` / `v0.8.50-beta` → (0, 8, 50)。

    只取点分数字段；拿不到数字就抛 ValueError（宁可报错，别把「无法判断」
    当成「有新版本」推给用户）。
    """
    s = str(text or "").strip()
    m = re.search(r"(\d+(?:\.\d+)*)", s)
    if not m:
        raise ValueError(f"看不懂的版本号：{text!r}")
    return tuple(int(x) for x in m.group(1).split("."))


def is_newer(latest, current) -> bool:
    """latest 是否比 current 新。段数不同时短的补 0（0.9 == 0.9.0）。"""
    a, b = parse_ver(latest), parse_ver(current)
    n = max(len(a), len(b))
    a = a + (0,) * (n - len(a))
    b = b + (0,) * (n - len(b))
    return a > b


def current_tag() -> str:
    from .engine.compositor import ENGINE_TAG
    return str(ENGINE_TAG)


# ------------------------------------------------------------------ 网络
def _opener():
    """本机常年挂着代理，但访问 GitHub 时常常要裸连（PIGCUT_NO_PROXY=1）。

    urllib 默认读 http_proxy/https_proxy 环境变量；这里只在显式要求或目标是
    本机时绕过代理，其余照旧走环境变量——别悄悄改掉用户的网络设置。
    """
    host = ""
    try:
        host = urllib.parse.urlsplit(_current_url).hostname or ""
    except Exception:                          # noqa: BLE001
        host = ""
    bypass = os.environ.get("PIGCUT_NO_PROXY") in ("1", "true", "yes")
    if bypass or host in ("127.0.0.1", "localhost", "::1"):
        return urllib.request.build_opener(urllib.request.ProxyHandler({}))
    return urllib.request.build_opener()


_current_url = ""


def _get(url: str, timeout: float = 8.0) -> bytes:
    global _current_url
    _current_url = url
    req = urllib.request.Request(url, headers={"User-Agent": UA,
                                               "Accept": "application/json"})
    with _opener().open(req, timeout=timeout) as r:
        return r.read()


def _release_manifest_from(data: dict) -> dict:
    """解析统一更新协议 update.json（schema=1），只认本工具（cut / desktop）。"""
    if data.get("schema") != 1:
        raise ValueError(f"更新清单 schema 不认识：{data.get('schema')!r}")
    if str(data.get("tool") or "") != MANIFEST_TOOL:
        raise ValueError(f"更新清单不是给 {MANIFEST_TOOL} 的：{data.get('tool')!r}")
    if str(data.get("layer") or "") != MANIFEST_LAYER:
        raise ValueError(f"更新清单层级不对：{data.get('layer')!r}")
    version = str(data.get("version") or "").strip().lstrip("v")
    parse_ver(version)                         # 不合法的版本号直接抛 ValueError
    assets = data.get("assets") or {}
    upd = assets.get("update") if isinstance(assets, dict) else None
    if not isinstance(upd, dict):
        raise ValueError("更新清单缺少 assets.update")
    zip_url = str(upd.get("url") or "").strip()
    if not zip_url:
        raise ValueError("更新清单缺少 assets.update.url")
    sha256 = str(upd.get("sha256") or "").strip().lower()
    if not _SHA256_RE.match(sha256):
        raise ValueError("更新清单 sha256 不是 64 位小写十六进制")
    try:
        size = int(upd.get("size") or 0)
    except (TypeError, ValueError) as e:
        raise ValueError("更新清单 size 不是整数") from e
    if size <= 0:
        raise ValueError(f"更新清单 size 不合法：{size}")
    page = str(data.get("page") or f"{PAGE_URL}/tag/v{version}").strip()
    return {"latest": "v" + version,
            "date": date_of(data)[:10],
            "notes": str(data.get("notes") or "").strip(),
            "zip": zip_url,
            "sha256": sha256,
            "size": size,
            "page": page}


def _manifest_from(data) -> dict:
    """把 version.json / release JSON / update.json 归一成同一个形状。"""
    if isinstance(data, bytes):
        data = json.loads(data.decode("utf-8"))
    if not isinstance(data, dict):
        raise ValueError("清单不是对象")
    if data.get("schema") is not None:
        return _release_manifest_from(data)
    tag = str(data.get("version") or data.get("tag_name") or data.get("name") or "").strip()
    if not tag:
        raise ValueError("清单里没有 version")
    zip_url = str(data.get("zip") or "").strip()
    if not zip_url:
        # 自己拼 tag 源码包：省得每次发布都记得手工贴地址
        zip_url = ZIP_TMPL.format(repo=REPO, tag=tag if tag.startswith("v") else "v" + tag)
    page = str(data.get("page") or PAGE_URL).strip()
    return {"latest": tag if tag.startswith("v") else "v" + tag,
            "date": str(data.get("date") or date_of(data) or "")[:10],
            "notes": str(data.get("notes") or data.get("body") or "").strip(),
            "zip": zip_url,
            "page": page}


def date_of(data: dict) -> str:
    for k in ("published_at", "created_at", "date"):
        v = str(data.get(k) or "")
        if v:
            return v
    return ""


LOOPBACK = ("127.0.0.1", "localhost", "::1")


def _safe_zip_url(url: str) -> str:
    """只放行 https + GitHub 那几个域名。

    本机回环额外允许 http：自建内网镜像/离线包就放在本机时用得上，
    它不经过网络，也就没有「被改指向别的站」的问题。
    """
    parts = urllib.parse.urlsplit(url)
    host = (parts.hostname or "").lower()
    if parts.scheme == "http" and host in LOOPBACK:
        return url
    if parts.scheme != "https":
        raise ValueError("只接受 https 的更新包地址")
    if host not in ZIP_HOSTS:
        raise ValueError(f"更新包地址不在白名单：{host}")
    return url


def check(manifest_url: str | None = None, timeout: float = 8.0,
          current: str | None = None, fallbacks: bool = True) -> dict:
    """查有没有新版。永远返回 dict，`ok` 表示这次检查本身成没成。

    `ok=False` 不代表「没更新」，而是「问不到」——界面上要说清楚，
    别让用户以为已经是最新。
    """
    cur = current or current_tag()
    page_default = PAGE_URL
    if manifest_url is None:
        # 源地址允许写在 config.json（换镜像 / 自建源），默认走仓库根 version.json
        try:
            from . import config as _cfg
            conf = _cfg.load()
            manifest_url = str(conf.get("update_manifest") or "").strip() or None
            page_default = str(conf.get("update_page") or "").strip() or PAGE_URL
        except Exception:                      # noqa: BLE001 —— 配置坏了不该挡住检查
            manifest_url = None
    out = {"ok": False, "current": cur, "latest": "", "has_update": False,
           "notes": "", "date": "", "zip": "", "sha256": "", "size": 0,
           "page": page_default, "source": "", "error": ""}
    errs: list[str] = []

    if manifest_url:
        cands = [("manifest", manifest_url)]
    else:
        # 统一更新协议清单优先；旧的仓库根 version.json 与 API 只在它不可用时兜底
        cands = [("release_manifest", RELEASE_MANIFEST_URL), ("manifest", MANIFEST_URL)]
    if fallbacks:
        # 清单拿不到时再问 API（会吃 GitHub 的匿名配额，所以不是首选）
        cands.append(("api_release", API_LATEST))
        cands.append(("api_tags", API_TAGS))
    for name, url in cands:
        try:
            data = _get(url, timeout)
            if name == "api_tags":
                arr = json.loads(data.decode("utf-8"))
                if not isinstance(arr, list) or not arr:
                    raise ValueError("tags 是空的")
                # tags 不带正文，按版本号挑最大的那个
                best = max(arr, key=lambda t: parse_ver(t.get("name", "0")))
                info = _manifest_from(best)
            else:
                info = _manifest_from(data)
            out.update(info)
            out["zip"] = _safe_zip_url(out["zip"])
            out["has_update"] = is_newer(out["latest"], cur)
            out["ok"] = True
            out["source"] = name
            out["error"] = ""
            return out
        except Exception as e:                 # noqa: BLE001 —— 换下一个源
            errs.append(f"{name}: {short_err(e)}")
    out["error"] = "检查失败（" + "；".join(errs) + "）。可以点「打开下载页」手动看。"
    return out


def short_err(e: BaseException) -> str:
    if isinstance(e, urllib.error.HTTPError):
        return f"HTTP {e.code}"
    if isinstance(e, urllib.error.URLError):
        return f"连不上（{e.reason}）"
    if isinstance(e, TimeoutError):
        return "超时"
    return str(e)[:120] or e.__class__.__name__


# ------------------------------------------------------------------ 下载
def updates_dir(root: Path | None = None) -> Path:
    d = Path(root or ROOT) / "runtime" / "updates"
    d.mkdir(parents=True, exist_ok=True)
    return d


def download(url: str, dest: Path, progress=None, timeout: float = 30.0,
             expected_sha256: str = "", expected_size: int = 0) -> Path:
    """流式下载到 dest（先写 .part，成功才改名）。返回 dest。

    `progress(done, total)`：total 未知时给 0。
    传了 `expected_sha256` / `expected_size` 时，下载完先校验再落成正式文件；
    校验不过删掉 .part，绝不把损坏包交给解包器。
    """
    url = _safe_zip_url(url)
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    global _current_url
    _current_url = url
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    done = 0
    hasher = hashlib.sha256()
    with _opener().open(req, timeout=timeout) as r, open(tmp, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        while True:
            chunk = r.read(65536)
            if not chunk:
                break
            f.write(chunk)
            hasher.update(chunk)
            done += len(chunk)
            if progress:
                progress(done, total)
    # 长度对不上：GitHub 有时候会在中途断，别把半个包当成品
    if total and done != total:
        tmp.unlink(missing_ok=True)
        raise IOError(f"下载不完整：{done}/{total} 字节")
    if done == 0:
        tmp.unlink(missing_ok=True)
        raise IOError("下载到 0 字节")
    if expected_size and done != int(expected_size):
        tmp.unlink(missing_ok=True)
        raise IOError(f"更新包大小不对：收到 {done} 字节，清单写 {expected_size} 字节")
    if expected_sha256:
        got_sha = hasher.hexdigest().lower()
        if got_sha != str(expected_sha256).strip().lower():
            tmp.unlink(missing_ok=True)
            raise ValueError("更新包 SHA256 校验失败，已放弃安装；请重试或挂代理后重新下载")
    tmp.replace(dest)
    return dest


# ------------------------------------------------------------------ 解包 / 覆盖
def _bad_member(name: str) -> bool:
    n = name.replace("\\", "/")
    if n.startswith("/") or re.match(r"^[A-Za-z]:", n):
        return True
    return ".." in n.split("/")


def stage(zip_path: Path, version: str, root: Path | None = None,
          progress=None) -> Path:
    """解包到 `runtime\\updates\\<version>\\`，返回解包后的代码根。

    校验三件：成员路径不许越界、`app/engine/compositor.py` 要在、
    里面的 `ENGINE_TAG` 必须等于 version（包下错/清单写错都会在这拦住）。
    """
    root = Path(root or ROOT)
    tag = version if str(version).startswith("v") else "v" + str(version)
    dest = updates_dir(root) / tag
    if dest.exists():
        shutil.rmtree(dest, ignore_errors=True)
    dest.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path) as z:
        names = z.namelist()
        bad = [n for n in names if _bad_member(n)]
        if bad:
            raise ValueError(f"压缩包里有越界路径：{bad[0]}")
        # GitHub 的源码包多一层 `PigHoush-Cut-0.8.50/`，剥掉
        tops = {n.split("/")[0] for n in names if n and not n.endswith("/")}
        strip = ""
        if len(tops) == 1:
            only = tops.pop()
            if any(n.startswith(only + "/") for n in names):
                strip = only + "/"
        for i, info in enumerate(z.infolist(), 1):
            if info.is_dir():
                continue
            rel = info.filename[len(strip):] if strip and info.filename.startswith(strip) else info.filename
            if not rel:
                continue
            target = (dest / rel).resolve()
            if not str(target).startswith(str(dest.resolve())):
                raise ValueError(f"压缩包里有越界路径：{info.filename}")
            target.parent.mkdir(parents=True, exist_ok=True)
            with z.open(info) as src, open(target, "wb") as out:
                shutil.copyfileobj(src, out)
            if progress and i % 40 == 0:
                progress(i, len(names))
    got = engine_tag_of(dest)
    if not got:
        raise ValueError("包里没找到 app/engine/compositor.py，不像本工程的源码包")
    if got.lstrip("v") != tag.lstrip("v"):
        raise ValueError(f"包内版本 {got} 与清单 {tag} 不一致，已中止")
    return dest


def engine_tag_of(folder: Path) -> str:
    f = Path(folder) / "app" / "engine" / "compositor.py"
    if not f.exists():
        return ""
    try:
        for line in f.read_text(encoding="utf-8", errors="ignore").splitlines():
            if line.startswith("ENGINE_TAG"):
                m = re.search(r'"([^"]+)"', line)
                return m.group(1) if m else ""
    except Exception:                          # noqa: BLE001
        return ""
    return ""


def files_to_copy(staged: Path) -> list[str]:
    """列出真正会被覆盖的相对路径（只在这些范围里）。"""
    staged = Path(staged)
    out: list[str] = []
    for d in COPY_DIRS:
        base = staged / d
        if not base.is_dir():
            continue
        for p in base.rglob("*"):
            if p.is_file():
                out.append(p.relative_to(staged).as_posix())
    for f in COPY_FILES:
        if (staged / f).is_file():
            out.append(f)
    return out


def wait_script(root: Path) -> str:
    """生成「本工程的 Cut 还活着吗」的检查脚本。

    不能只看 `python.exe` 这个名字：这台机器上还常挂着别的 python 工具
    （Tela、Fly 各自带着自己的解释器），按名字判断会永远命中，
    于是覆盖脚本每次都以为主程序没退、等满 60 秒就放弃。
    这里只认两类：命令行里有 `-m app.main` / `app\\main.py`，
    或者解释器就落在本工程 `runtime\\editor-python` 下面。
    """
    r = str(root).replace("'", "''")
    return f"""# 由 PigHoush Cut 自动生成：判断本工程的 PigHoush Cut 是否还在运行。
# 退出码 1 = 还在跑；0 = 已退出（可以覆盖了）。
$root = '{r}'
$pat = '-m\\s+app\\.main|app[\\/]main\\.pyw?'
$alive = Get-CimInstance Win32_Process -Filter "Name='python.exe' OR Name='pythonw.exe'" |
    Where-Object {{
        if (-not $_.CommandLine) {{ return $false }}
        if ($_.CommandLine -match $pat) {{ return $true }}
        return ($_.ExecutablePath -and
                $_.ExecutablePath.StartsWith($root, 'OrdinalIgnoreCase'))
    }}
if ($alive) {{ exit 1 }}
exit 0
"""


def write_apply_cmd(staged: Path, version: str, root: Path | None = None) -> Path:
    """生成「关掉程序后覆盖」的批处理。

    顺序：等主程序退出 → 备份要换的目录 → 覆盖 → 重启 → 自删。
    只用 copy / xcopy，不用 /MIR：宁可留下新包里没有的旧文件，也不能删用户的东西。
    """
    root = Path(root or ROOT)
    tag = version if str(version).startswith("v") else "v" + str(version)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    bk = root / "backups" / f"update_{stamp}"
    cmd = updates_dir(root) / f"apply_{tag}.cmd"
    wait_ps1 = updates_dir(root) / f"wait_{tag}.ps1"
    job = updates_dir(root) / f"apply_{tag}.json"
    job.write_text(json.dumps({"version": tag, "staged": str(staged),
                               "backup": str(bk), "root": str(root),
                               "files": files_to_copy(staged)},
                              ensure_ascii=False, indent=2), encoding="utf-8")
    wait_ps1.write_text(wait_script(root), encoding="utf-8-sig")
    lines = [
        "@echo off",
        "chcp 65001 >nul",
        "setlocal enabledelayedexpansion",
        f'title PigHoush Cut 更新到 {tag}',
        "echo 正在等待 PigHoush Cut 退出…",
        "set /a _n=0",
        ":wait",
        "timeout /t 1 /nobreak >nul",
        f'powershell -NoProfile -ExecutionPolicy Bypass -File "{wait_ps1}" >nul 2>nul',
        "if errorlevel 1 (",
        "  set /a _n+=1",
        "  if !_n! lss 60 goto wait",
        "  echo 主程序 60 秒内没退出，已放弃（什么都没改）。",
        "  pause",
        "  exit /b 3",
        ")",
        f'echo 备份到 {bk}',
        f'mkdir "{bk}" 2>nul',
    ]
    for d in COPY_DIRS:
        if (root / d).is_dir():
            lines.append(f'xcopy "{root / d}" "{bk / d}\\" /E /I /Y /Q >nul')
    for f in COPY_FILES:
        if (root / f).is_file():
            lines.append(f'copy /Y "{root / f}" "{bk / f}" >nul 2>nul')
    lines.append(f'echo 覆盖代码：{tag}')
    for d in COPY_DIRS:
        if (staged / d).is_dir():
            lines.append(f'xcopy "{staged / d}\\" "{root / d}\\" /E /I /Y /Q >nul')
    for f in COPY_FILES:
        if (staged / f).is_file():
            lines.append(f'copy /Y "{staged / f}" "{root / f}" >nul')
    lines += [
        'echo 已更新到 ' + tag + '，重新启动…',
        f'start "" /D "{root}" "{root / "启动 PigHoush Cut.bat"}"',
        f'del "{wait_ps1}" 2>nul',
        '(goto) 2>nul & del "%~f0"',
    ]
    cmd.write_text("\r\n".join(lines) + "\r\n", encoding="utf-8-sig")
    return cmd


def launch_apply(cmd_path: Path) -> None:
    """把 .cmd 甩到独立窗口去跑，主程序随后可以自己退出。"""
    flags = 0
    if os.name == "nt":
        flags = getattr(subprocess, "DETACHED_PROCESS", 0) | \
                getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) | 0x00000010
    subprocess.Popen(["cmd.exe", "/c", str(cmd_path)],
                     cwd=str(Path(cmd_path).parent), close_fds=True,
                     creationflags=flags)


def apply_now(zip_path: Path, version: str, root: Path | None = None) -> dict:
    """解包 + 生成 .cmd（不启动）。给 CLI / 用例用。"""
    root = Path(root or ROOT)
    staged = stage(zip_path, version, root)
    cmd = write_apply_cmd(staged, version, root)
    return {"ok": True, "version": version, "staged": str(staged),
            "cmd": str(cmd), "files": len(files_to_copy(staged))}


def download_and_stage(info: dict, progress=None, root: Path | None = None) -> dict:
    """按 check() 的回包下载并解包。界面点「立即更新」就是这条。"""
    if not info.get("ok"):
        raise ValueError(info.get("error") or "还没查到可用版本")
    tag = str(info["latest"])
    dest = updates_dir(root) / f"{tag}.zip"
    download(info["zip"], dest, progress=progress,
             expected_sha256=str(info.get("sha256") or ""),
             expected_size=int(info.get("size") or 0))
    return apply_now(dest, tag, root)


def open_page(url: str = "") -> bool:
    """用系统默认浏览器打开下载页。"""
    target = url or PAGE_URL
    try:
        if os.name == "nt":
            os.startfile(target)               # noqa: S606 —— 打开浏览器是既定动作
        else:
            import webbrowser
            webbrowser.open(target)
        return True
    except Exception:                          # noqa: BLE001
        return False


def cli_check() -> int:
    """`--check-update`：打一行 JSON，给脚本/Agent 用。0 = 查到了，1 = 没查到。"""
    info = check()
    print(json.dumps(info, ensure_ascii=False))
    return 0 if info.get("ok") else 1