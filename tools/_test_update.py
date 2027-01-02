# -*- coding: utf-8 -*-
"""v0.8.51 检查更新 / 一键更新（offline 部分）。

全部走本机 HTTP 服务，不碰真 GitHub——用例要能在没网时也全绿。
覆盖：版本比较 / 清单归一 / 地址白名单 / 查到/没查到/查不到 / 下载完整性与
断包 / 解包越界与版本不符 / 覆盖清单 / 生成的 .cmd 内容 / CLI 输出。

跑法（工程根）：
    runtime\\editor-python\\Scripts\\python.exe tools\\_test_update.py
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
import socket
import sys
import threading
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("PIGCUT_NO_PROXY", "1")

from app import update as U  # noqa: E402

FAIL = 0
PASS = 0


def ok(cond, msg):
    global FAIL, PASS
    if cond:
        PASS += 1
        print(f"  ok  {msg}")
    else:
        FAIL += 1
        print(f"  FAIL {msg}")


def eq(got, want, msg):
    ok(got == want, f"{msg}（得到 {got!r}）" if got != want else msg)


# ------------------------------------------------------------------ 1 版本比较
print("[1] 版本号比较")
eq(U.parse_ver("v0.8.50"), (0, 8, 50), "v0.8.50 → (0,8,50)")
eq(U.parse_ver("0.8.5"), (0, 8, 5), "无前缀");
eq(U.parse_ver("v1.2.3-beta"), (1, 2, 3), "后缀不影响")
try:
    U.parse_ver("latest")
    ok(False, "看不懂的版本号要抛错")
except ValueError:
    ok(True, "看不懂的版本号抛 ValueError")
ok(U.is_newer("v0.8.51", "v0.8.50"), "0.8.51 > 0.8.50")
ok(not U.is_newer("v0.8.50", "v0.8.50"), "同版不算新")
ok(not U.is_newer("v0.8.9", "v0.8.10"), "按数字比不按字符串比（0.8.9 < 0.8.10）")
ok(U.is_newer("v0.9", "v0.8.99"), "段数不同时短的补 0")
ok(U.current_tag().startswith("v"), "当前版本取自 ENGINE_TAG")

# ------------------------------------------------------------------ 2 清单归一
print("[2] 清单归一")
m = U._manifest_from({"version": "0.9.0", "notes": "说明", "date": "2026-12-16"})
eq(m["latest"], "v0.9.0", "没有 v 前缀自动补")
eq(m["zip"], U.ZIP_TMPL.format(repo=U.REPO, tag="v0.9.0"), "没给 zip 就按 tag 拼源码包")
eq(m["notes"], "说明", "notes 透传")
m2 = U._manifest_from({"tag_name": "v1.0.0", "body": "release 正文",
                       "published_at": "2026-12-01T10:00:00Z"})
eq(m2["notes"], "release 正文", "release 的 body 当说明")
eq(m2["date"], "2026-12-01", "published_at 取日期")
try:
    U._manifest_from({"notes": "没有版本"})
    ok(False, "缺 version 要抛错")
except ValueError:
    ok(True, "缺 version 抛 ValueError")

proto = {
    "schema": 1, "tool": "cut", "layer": "desktop",
    "version": "0.8.99", "tag": "v0.8.99",
    "published_at": "2027-01-02T10:00:00+08:00", "notes": "协议清单说明",
    "page": "https://github.com/PigHoush/PigHoush-Cut/releases/tag/v0.8.99",
    "assets": {"update": {
        "url": "https://github.com/PigHoush/PigHoush-Cut/releases/download/v0.8.99/PigHoush-Cut-0.8.99-update.zip",
        "mirrors": [], "size": 123, "sha256": "a" * 64,
    }},
}
pm = U._manifest_from(proto)
eq(pm["latest"], "v0.8.99", "协议清单：版本归一为 v0.8.99")
eq(pm["sha256"], "a" * 64, "协议清单：带上 sha256")
eq(pm["size"], 123, "协议清单：带上 size")
eq(pm["date"], "2027-01-02", "协议清单：published_at 取日期")
eq(pm["notes"], "协议清单说明", "协议清单：notes 透传")
for label, patch in (
    ("schema!=1", {"schema": 2}),
    ("tool 不对", {"tool": "tela"}),
    ("layer 不对", {"layer": "webui"}),
    ("sha256 不合法", {"assets": {"update": {**proto["assets"]["update"], "sha256": "xyz"}}}),
    ("size 不合法", {"assets": {"update": {**proto["assets"]["update"], "size": 0}}}),
):
    badm = {**proto, **patch}
    try:
        U._manifest_from(badm)
        ok(False, f"协议清单应拒：{label}")
    except ValueError:
        ok(True, f"协议清单拒绝：{label}")

# ------------------------------------------------------------------ 3 地址白名单
print("[3] 更新包地址白名单")
eq(U._safe_zip_url("https://codeload.github.com/a/b/zip/x"), "https://codeload.github.com/a/b/zip/x",
   "codeload 放行")
for bad in ("http://codeload.github.com/x.zip",
            "https://evil.example.com/x.zip",
            "https://raw.githubusercontent.com/x.zip"):
    try:
        U._safe_zip_url(bad)
        ok(False, f"应拒绝 {bad}")
    except ValueError:
        ok(True, f"拒绝 {bad}")

# ------------------------------------------------------------------ 4 清单可达性
print("[4] check()：本地清单")


class Srv:
    """一个能按路径吐不同内容的小服务；/short 故意少发字节。"""

    def __init__(self):
        self.routes: dict[str, tuple[int, dict, bytes]] = {}
        outer = self

        class H(BaseHTTPRequestHandler):
            def do_GET(self):                      # noqa: N802
                code, headers, body = outer.routes.get(self.path, (404, {}, b"no"))
                self.send_response(code)
                for k, v in headers.items():
                    self.send_header(k, v)
                self.end_headers()
                if headers.get("X-Lie-Length"):
                    self.wfile.write(body[: max(0, len(body) // 2)])
                else:
                    self.wfile.write(body)

            def log_message(self, *a):             # 静音
                pass

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def url(self, path):
        return f"http://127.0.0.1:{self.port}{path}"

    def close(self):
        self.httpd.shutdown()


srv = Srv()
newer = {"version": "v9.9.9", "date": "2026-12-20", "notes": "新版本说明"}
srv.routes["/version.json"] = (200, {"Content-Type": "application/json"},
                               json.dumps(newer).encode())
res = U.check(srv.url("/version.json"), timeout=3, current="v0.8.51", fallbacks=False)
ok(res["ok"], "查到清单：ok=True")
eq(res["latest"], "v9.9.9", "latest 正确")
ok(res["has_update"], "9.9.9 比 0.8.51 新 → has_update")
eq(res["source"], "manifest", "来源标 manifest")
eq(res["notes"], "新版本说明", "说明带上")
ok(res["zip"].startswith("https://codeload.github.com/"), "zip 来自白名单")

same = {"version": "v0.8.51"}
srv.routes["/same.json"] = (200, {"Content-Type": "application/json"},
                            json.dumps(same).encode())
res = U.check(srv.url("/same.json"), timeout=3, current="v0.8.51", fallbacks=False)
ok(res["ok"] and not res["has_update"], "同版本：查到但没更新")

res = U.check(srv.url("/nope.json"), timeout=3, current="v0.8.51", fallbacks=False)
ok(not res["ok"], "清单 404：ok=False（不能当成已是最新）")
ok("检查失败" in res["error"] and "404" in res["error"], "报错里带 HTTP 码")
ok(not res["has_update"], "查不到时 has_update=False")

# 关掉的端口：连不上
s = socket.socket(); s.bind(("127.0.0.1", 0)); dead_port = s.getsockname()[1]; s.close()
res = U.check(f"http://127.0.0.1:{dead_port}/version.json", timeout=1.5,
              current="v0.8.51", fallbacks=False)
ok(not res["ok"] and res["error"], "连不上：ok=False 且有说明")

# 清单里的 zip 指向别处 → 整条拒绝
srv.routes["/evil.json"] = (200, {"Content-Type": "application/json"},
                            json.dumps({"version": "v9.9.9",
                                        "zip": "https://evil.example.com/x.zip"}).encode())
res = U.check(srv.url("/evil.json"), timeout=3, current="v0.8.51", fallbacks=False)
ok(not res["ok"], "清单里的外站 zip 地址被拒（不能变成下载器）")

srv.routes["/protocol.json"] = (200, {"Content-Type": "application/json"},
                                json.dumps(proto, ensure_ascii=False).encode())
res = U.check(srv.url("/protocol.json"), timeout=3, current="v0.8.51", fallbacks=False)
ok(res["ok"] and res["has_update"], "协议清单：查到 v0.8.99 比 v0.8.51 新")
eq(res["source"], "manifest", "协议清单来源标 manifest")
eq(res["sha256"], "a" * 64, "协议清单：check() 带回 sha256")
eq(res["size"], 123, "协议清单：check() 带回 size")

_old_release_manifest, _old_legacy_manifest = U.RELEASE_MANIFEST_URL, U.MANIFEST_URL
try:
    U.RELEASE_MANIFEST_URL = srv.url("/protocol.json")
    U.MANIFEST_URL = srv.url("/nope.json")
    res = U.check(timeout=3, current="v0.8.51", fallbacks=False)
    ok(res["ok"] and res["source"] == "release_manifest",
       "默认检查源优先 release_manifest（update.json）")
    U.RELEASE_MANIFEST_URL = srv.url("/nope.json")
    U.MANIFEST_URL = srv.url("/version.json")
    res = U.check(timeout=3, current="v0.8.51", fallbacks=False)
    ok(res["ok"] and res["latest"] == "v9.9.9" and res["source"] == "manifest",
       "update.json 404 时退回旧 version.json")
finally:
    U.RELEASE_MANIFEST_URL, U.MANIFEST_URL = _old_release_manifest, _old_legacy_manifest

# ------------------------------------------------------------------ 5 下载
print("[5] download()：进度与完整性")
payload = b"PK" + b"\x00" * 2048
srv.routes["/ok.zip"] = (200, {"Content-Type": "application/zip"}, payload)
tmp = ROOT / "runtime" / "cache" / "_upd_test"
tmp.mkdir(parents=True, exist_ok=True)
seen = []
p = U.download(srv.url("/ok.zip"), tmp / "ok.zip",
               progress=lambda d, t: seen.append((d, t)), timeout=5)
eq(p.stat().st_size, len(payload), "落盘大小与内容一致")
ok(any(d == len(payload) for d, _ in seen), "进度回调收到最终字节数")
ok(not (tmp / "ok.zip.part").exists(), "成功时不留下 .part")

payload_sha = hashlib.sha256(payload).hexdigest()
p2 = U.download(srv.url("/ok.zip"), tmp / "ok-sha.zip", timeout=5,
                expected_sha256=payload_sha, expected_size=len(payload))
eq(p2.stat().st_size, len(payload), "带 sha256/size 校验：下载通过并落盘")
try:
    U.download(srv.url("/ok.zip"), tmp / "bad-sha.zip", timeout=5,
               expected_sha256="0" * 64, expected_size=len(payload))
    ok(False, "sha256 不符应报错")
except ValueError as e:
    ok("SHA256" in str(e), "sha256 不符报「SHA256 校验失败」")
ok(not (tmp / "bad-sha.zip").exists() and not (tmp / "bad-sha.zip.part").exists(),
   "sha256 不符不留下半成品")
try:
    U.download(srv.url("/ok.zip"), tmp / "bad-size.zip", timeout=5,
               expected_sha256=payload_sha, expected_size=len(payload) + 1)
    ok(False, "size 不符应报错")
except IOError as e:
    ok("大小不对" in str(e), "size 不符报「更新包大小不对」")
ok(not (tmp / "bad-size.zip").exists(), "size 不符不留下半成品")

srv.routes["/short.zip"] = (200, {"Content-Type": "application/zip",
                                  "Content-Length": "4096", "X-Lie-Length": "1"}, payload)
try:
    U.download(srv.url("/short.zip"), tmp / "short.zip", timeout=5)
    ok(False, "断包应报错")
except IOError as e:
    ok("不完整" in str(e), "断包报「下载不完整」")
ok(not (tmp / "short.zip").exists(), "断包不留下半成品")

# ------------------------------------------------------------------ 6 解包
print("[6] stage()：剥顶层目录 / 越界 / 版本校验")


def make_zip(path: Path, files: dict, top: str = "PigHoush-Cut-0.8.99"):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, data in files.items():
            z.writestr(f"{top}/{name}" if top else name,
                       data if isinstance(data, bytes) else data.encode("utf-8"))
    path.write_bytes(buf.getvalue())
    return path


good = make_zip(tmp / "good.zip", {
    "app/engine/compositor.py": 'ENGINE_TAG = "v0.8.99"  # x\n',
    "app/main.py": "print(1)\n",
    "assets/theme_dark.qss": "/* q */\n",
    "README.md": "readme\n",
    "runtime/cache/ignore.txt": "不该被拷\n",
    "启动 PigHoush Cut.bat": "@echo off\n",
})
st = U.stage(good, "v0.8.99", root=tmp)
ok((st / "app" / "engine" / "compositor.py").exists(), "剥掉顶层目录后 app/ 在预期位置")
eq(U.engine_tag_of(st), "v0.8.99", "包内 ENGINE_TAG 读得到")
ok(not (st / "PigHoush-Cut-0.8.99").exists(), "顶层目录没被嵌套留下")

files = U.files_to_copy(st)
ok("app/main.py" in files and "assets/theme_dark.qss" in files, "覆盖清单含 app 与 assets")
ok("runtime/cache/ignore.txt" not in files, "runtime/ 不进覆盖清单")
ok("README.md" in files and "启动 PigHoush Cut.bat" in files, "根文件按白名单进清单")

wrong = make_zip(tmp / "wrong.zip", {
    "app/engine/compositor.py": 'ENGINE_TAG = "v0.8.50"\n'})
try:
    U.stage(wrong, "v0.8.99", root=tmp)
    ok(False, "版本不服应中止")
except ValueError as e:
    ok("不一致" in str(e), "包内版本与清单不符 → 中止")

escape = make_zip(tmp / "escape.zip", {"app/main.py": "x\n", "../../evil.py": "x\n"})
try:
    U.stage(escape, "v0.8.99", root=tmp)
    ok(False, "越界路径应中止")
except ValueError as e:
    ok("越界" in str(e), "zip 里的 ../ 被拒")

noapp = make_zip(tmp / "noapp.zip", {"README.md": "x\n"})
try:
    U.stage(noapp, "v0.8.99", root=tmp)
    ok(False, "不像源码包应中止")
except ValueError as e:
    ok("compositor" in str(e), "缺 compositor.py → 报「不像本工程源码包」")

# ------------------------------------------------------------------ 7 覆盖脚本
print("[7] write_apply_cmd()：脚本内容")
st = U.stage(good, "v0.8.99", root=tmp)
cmd = U.write_apply_cmd(st, "v0.8.99", root=tmp)
txt = cmd.read_text(encoding="utf-8-sig")
ok(cmd.exists() and cmd.suffix == ".cmd", ".cmd 生成了")
ok("xcopy" in txt.lower(), "用 xcopy 覆盖")
ok("/MIR" not in txt, "不用 /MIR（绝不删用户文件）")
ok("del /s" not in txt.lower(), "没有递归删除")
ok(":wait" in txt.lower(), "先等主程序退出（有轮询段）")
ok("tasklist" not in txt.lower(),
   "不再按 python.exe 这个名字认进程（本机还跑着别的 python 工具，会一直误判）")
_ps1 = U.updates_dir(tmp) / "wait_v0.8.99.ps1"
ok(_ps1.is_file(), "等待检查用独立 .ps1")
_ptxt = _ps1.read_text(encoding="utf-8-sig") if _ps1.is_file() else ""
ok("app" in _ptxt and "main" in _ptxt, "只认本工程的 app.main")
ok("OrdinalIgnoreCase" in _ptxt, "解释器路径按本工程目录比对")
ok("backups" in txt and "update_" in txt, "覆盖前备份到 backups/update_*")
ok("启动 PigHoush Cut.bat" in txt, "最后重启启动脚本")
ok("del \"%~f0\"" in txt, "脚本跑完自删")
ok(re.search(r'xcopy ".*?app\\\\"', txt) is not None or 'app\\"' in txt,
   "app 目录的 xcopy 指向安装目录")
job = json.loads((U.updates_dir(tmp) / "apply_v0.8.99.json").read_text(encoding="utf-8"))
eq(job["version"], "v0.8.99", "伴随的 json 记了版本")
ok(job["files"] and "app/main.py" in job["files"], "json 里列了要覆盖的文件")

# ------------------------------------------------------------------ 8 CLI
print("[8] --check-update 输出")
import contextlib  # noqa: E402

buf = io.StringIO()
real = U.check
U.check = lambda *a, **k: {"ok": True, "current": "v0.8.51", "latest": "v9.9.9",
                           "has_update": True, "notes": "", "date": "", "zip": "",
                           "page": U.PAGE_URL, "source": "manifest", "error": ""}
try:
    with contextlib.redirect_stdout(buf):
        code = U.cli_check()
finally:
    U.check = real
out = json.loads(buf.getvalue().strip())
eq(code, 0, "查到时退出码 0")
ok(out["has_update"] and out["latest"] == "v9.9.9", "JSON 里带 has_update / latest")

buf2 = io.StringIO()
U.check = lambda *a, **k: {"ok": False, "current": "v0.8.51", "latest": "",
                           "has_update": False, "error": "检查失败（连不上）"}
try:
    with contextlib.redirect_stdout(buf2):
        code2 = U.cli_check()
finally:
    U.check = real
eq(code2, 1, "查不到时退出码 1（不假装已是最新）")

main_py = (ROOT / "app" / "main.py").read_text(encoding="utf-8")
ok('"--check-update"' in main_py and "cli_check" in main_py, "main.py 接了 --check-update")

# ------------------------------------------------------------------ 9 界面接线
print("[9] 界面接线（静态）")
mw = (ROOT / "app" / "ui" / "main_window.py").read_text(encoding="utf-8")
ok('fmenu.addAction("检查更新…")' in mw, "文件菜单有「检查更新…」")
ok("def _open_update" in mw, "主窗有 _open_update")
ok('box.addButton("检查更新…"' in mw, "关于框里有检查更新按钮")
dlg = (ROOT / "app" / "ui" / "update_dialog.py").read_text(encoding="utf-8")
ok("QThread" in dlg and "class _Worker" in dlg, "联网走 QThread，不卡界面")
ok("_dirty" in dlg, "有未保存改动时先问用户")
ok("update.launch_apply" in dlg, "最后一步真去启动覆盖脚本")

ver = json.loads((ROOT / "version.json").read_text(encoding="utf-8"))
ok(ver.get("version", "").startswith("v"), "仓库根 version.json 有版本号")
ok(ver.get("zip", "").startswith("https://codeload.github.com/"), "version.json 的 zip 指向 codeload")
ok(U.parse_ver(ver["version"]) == U.parse_ver(U.current_tag()),
   "version.json 与 ENGINE_TAG 同步（不同步就成「自己永远有新版本」）")

srv.close()
print(f"\nTOTAL {PASS + FAIL}  PASS {PASS}  FAIL {FAIL}")
sys.exit(0 if FAIL == 0 else 1)