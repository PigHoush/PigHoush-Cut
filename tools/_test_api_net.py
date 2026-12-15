r"""v0.8.46 接入范围 / 写权限持久化 验收用例。

验五件事：
1. 默认只绑本机：api.json 的 host 是 127.0.0.1，urls 只有回环
2. `0.0.0.0` 能绑上：urls 里带局域网 IP，且**真的能通过那个 IP 连进来**（不是只写个字符串）
3. 对外监听但令牌为空 → 直接拒绝启动（`forbidden`），不许出现"谁都能改"
4. `config.set()` 只动指定键：其余字段原样、令牌仍是空串；`config.flag()` 认 1/0/true/false
5. MCP Client 认 `PIGCUT_API_HOST` / api.json 的 host，通配绑定不会拿 0.0.0.0 去连

跑：python tools\_test_api_net.py
"""
import json
import shutil
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import config  # noqa: E402
from app.api import server as api_server  # noqa: E402
from app.api.schema import ApiError  # noqa: E402

PASS = FAIL = 0
TMP = ROOT / "runtime" / "cache" / "_api_net"
SRC = ROOT / "projects" / "存读演示.otio"


def check(name, cond, extra=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok  {name}")
    else:
        FAIL += 1
        print(f"  FAIL {name}   <<{extra}")


def get(url, token="t0k", timeout=10):
    req = urllib.request.Request(url, headers={"X-PigCut-Token": token})
    op = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with op.open(req, timeout=timeout) as r:
            return r.status, json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return e.code, {}
    except Exception as e:                  # noqa: BLE001
        return -1, {"_err": f"{type(e).__name__}: {e}"}


def main() -> int:
    print("接入范围用例")
    from PySide6.QtCore import QCoreApplication
    QCoreApplication.instance() or QCoreApplication(sys.argv[:1])

    TMP.mkdir(parents=True, exist_ok=True)
    proj = TMP / "net_case.otio"
    shutil.copy2(SRC, proj)

    cfg_before = (ROOT / "config.json").read_text(encoding="utf-8")

    # ---- 1. 默认只给本机
    httpd = api_server.serve(ROOT, proj, port=0, token="t0k")
    info = httpd.api_info
    port = info["port"]
    try:
        check("默认 host=127.0.0.1", info.get("host") == "127.0.0.1", info.get("host"))
        check("默认 urls 只有回环",
              info.get("urls") == [f"http://127.0.0.1:{port}"], info.get("urls"))
        code, r = get(f"http://127.0.0.1:{port}/v1/version", token="")
        check("回环能连（version 免令牌）", code == 200 and r.get("ok") is True, (code, r))
        check("api.json 里也写了 host",
              json.loads((ROOT / "runtime" / "cache" / "api.json")
                         .read_text(encoding="utf-8")).get("host") == "127.0.0.1")
    finally:
        httpd.shutdown()
        httpd.server_close()

    # ---- 3. 对外绑但没令牌 → 拒绝
    ok, msg = False, "没有抛异常"
    try:
        api_server.serve(ROOT, proj, port=0, token="", host="0.0.0.0")
    except ApiError as e:
        ok, msg = e.code == "forbidden", f"{e.code} / {e.message}"
    check("对外监听 + 空令牌 → forbidden", ok, msg)

    # ---- 2. 绑 0.0.0.0：局域网 IP 真能连
    ips = api_server.local_ips()
    httpd = api_server.serve(ROOT, proj, port=0, token="t0k", host="0.0.0.0")
    info = httpd.api_info
    port = info["port"]
    try:
        check("绑定 host=0.0.0.0 记进 api.json", info.get("host") == "0.0.0.0", info.get("host"))
        urls = info.get("urls") or []
        check("urls 首项仍是回环，方便本机脚本", urls and urls[0] == f"http://127.0.0.1:{port}", urls)
        if not ips:
            check("本机有局域网 IP（没网卡就跳过连通性）", True, "no lan ip")
        else:
            check("urls 里有局域网地址",
                  any(ip in " ".join(urls) for ip in ips), (urls, ips))
            code, r = get(f"http://{ips[0]}:{port}/v1/version", token="")
            check(f"从 {ips[0]} 真能连进来", code == 200 and r.get("ok") is True, (code, r))
            code, r = get(f"http://{ips[0]}:{port}/v1/state")
            check("局域网地址带令牌能读工程", code == 200 and r.get("ok") is True, (code, r))
            code, r = get(f"http://{ips[0]}:{port}/v1/state", token="")
            check("局域网地址不带令牌被拒", code == 401, code)
    finally:
        httpd.shutdown()
        httpd.server_close()

    # ---- 5. MCP Client 认 host
    from app.api import mcp
    cli2 = mcp.Client(port=port, token="t0k", host="0.0.0.0")
    check("通配绑定不拿 0.0.0.0 去连", cli2.info()["host"] == "127.0.0.1", cli2.info())

    httpd = api_server.serve(ROOT, proj, port=0, token="t0k")
    port2 = httpd.api_info["port"]
    try:
        cli3 = mcp.Client(port=port2, token="t0k", host="127.0.0.1")
        code, r = cli3.request("GET", "/v1/version")
        check("MCP Client 用 host 能读到 version", code == 200 and r.get("ok") is True, (code, r))
        cli4 = mcp.Client(port=port2, token="t0k", host="0.0.0.0")
        code, r = cli4.request("GET", "/v1/version")
        check("通配 host 也能落到回环连上", code == 200 and r.get("ok") is True, (code, r))
    finally:
        httpd.shutdown()
        httpd.server_close()

    # ---- 4. config.set / flag
    try:
        config.set("api_allow_write", 0)
        raw = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
        check("set 写进去了", raw.get("api_allow_write") == 0, raw.get("api_allow_write"))
        check("token 还是空（没被顺手写脏）", raw.get("api_token") == "", raw.get("api_token"))
        check("其余字段没丢", "api_port" in raw and "api_host" in raw, sorted(raw)[:6])
        check("flag 认 0", config.flag("api_allow_write", True) is False)
        config.set("api_allow_write", 1)
        check("flag 认 1", config.flag("api_allow_write", False) is True)
        config.set("api_host", "0.0.0.0")
        check("api_host 持久化", str(config.load().get("api_host")) == "0.0.0.0")
        config.set("api_host", "127.0.0.1")
    finally:
        (ROOT / "config.json").write_text(cfg_before, encoding="utf-8")
        config.reload()
    check("用例把 config.json 复原了",
          (ROOT / "config.json").read_text(encoding="utf-8") == cfg_before)

    print(f"\nPASS {PASS}  FAIL {FAIL}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())