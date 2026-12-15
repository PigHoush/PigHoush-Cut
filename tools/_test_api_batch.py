r"""批次账本 / 按批撤销 / SSE 进度 验收用例（v0.8.45）。

验四件事：
1. 每批成功写入都记进账本，回包带 batch_id，`/v1/history` 新的在前
2. `/v1/undo` 真的把工程盖回那一批之前，后面的批次一起 dropped
3. 渲染进行中查 job 不会 500（job 字典里的 Exporter 实例必须被剥掉）
4. `/v1/job/{id}/events` 能持续推 SSE，收尾发 `event: end`

跑：python tools\_test_api_batch.py
"""
import json
import shutil
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

PASS = FAIL = 0
TMP = ROOT / "runtime" / "cache" / "_api_batch"
SRC = ROOT / "projects" / "存读演示.otio"


def check(name, cond, extra=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok  {name}")
    else:
        FAIL += 1
        print(f"  FAIL {name}   <<{extra}")


def http(method, path, body=None, token="t0k", port=0):
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}",
                                 data=None if body is None else json.dumps(body).encode("utf-8"),
                                 method=method)
    if token:
        req.add_header("X-PigCut-Token", token)
    req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            payload, code = resp.read(), resp.status
    except urllib.error.HTTPError as e:
        payload, code = e.read(), e.code
    try:
        return code, json.loads(payload.decode("utf-8"))
    except Exception:                       # noqa: BLE001
        return code, {"_raw": payload[:200]}


def clips_now(port):
    code, st = http("GET", "/v1/state", port=port)
    return (st.get("counts") or {}).get("clips"), st.get("rev")


def names_in_state(port):
    code, st = http("GET", "/v1/state", port=port)
    return [c.get("name") for t in st.get("tracks") or [] for c in t.get("clips") or []]


def sse_lines(port, jid, token="t0k", timeout=8.0):
    """裸读 SSE：一直读到 `event: end` 或超时，返回收到的原始行。"""
    req = urllib.request.Request(f"http://127.0.0.1:{port}/v1/job/{jid}/events")
    if token:
        req.add_header("X-PigCut-Token", token)
    lines, t0 = [], time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            while time.time() - t0 < timeout:
                raw = resp.readline()
                if not raw:
                    break
                line = raw.decode("utf-8", "replace").rstrip("\r\n")
                lines.append(line)
                if line.strip() == "event: end":
                    break
    except urllib.error.HTTPError as e:
        lines.append(f"_HTTP_{e.code}")
    except Exception as e:                  # noqa: BLE001
        lines.append(f"_ERR_{type(e).__name__}")
    return lines


def main() -> int:
    print(f"批次账本用例 · {SRC.name}")
    from PySide6.QtCore import QCoreApplication
    QCoreApplication.instance() or QCoreApplication(sys.argv[:1])

    from app.api.server import serve

    TMP.mkdir(parents=True, exist_ok=True)
    proj = TMP / "batch_case.otio"
    shutil.copy2(SRC, proj)
    for old in TMP.glob("batch_case.bak.*.otio"):
        old.unlink()
    httpd = serve(ROOT, proj, port=0, token="t0k")
    api = httpd.api
    port = httpd.api_info["port"]
    try:
        print("\n[1] features 与批次账本")
        code, r = http("GET", "/v1/version", token="", port=port)
        feats = r.get("features") or []
        check("features 有 batch_undo / sse",
              "batch_undo" in feats and "sse" in feats, feats)

        n0, rev0 = clips_now(port)
        code, r = http("POST", "/v1/ops",
                       {"ops": [{"op": "add_text", "text": "第一批", "at": 400, "dur": 25}]},
                       port=port)
        b1 = r.get("batch_id")
        check("真写回包带 batch_id", code == 200 and b1 == "b1", (code, b1))
        n1, rev1 = clips_now(port)
        check("第一批真的加了片段", n1 == n0 + 1 and rev1 != rev0, (n0, n1))

        code, r = http("POST", "/v1/ops",
                       {"ops": [{"op": "add_text", "text": "第二批", "at": 430, "dur": 25}]},
                       port=port)
        b2 = r.get("batch_id")
        check("第二批 batch_id 递增", b2 == "b2", b2)
        n2, rev2 = clips_now(port)

        code, h = http("GET", "/v1/history", port=port)
        ids = [b["batch_id"] for b in h.get("items") or []]
        check("history 新的在前", ids == ["b2", "b1"], ids)
        first = (h.get("items") or [{}])[-1]
        check("账本记着 rev_before / rev_after",
              first.get("rev_before") == rev0 and first.get("rev_after") == rev1, first)
        check("账本记着条数与 changes", first.get("ops") == 1
              and (first.get("changes") or {}).get("added") == 1, first)
        check("undoable 列出可撤批次", h.get("undoable") == ["b2", "b1"], h.get("undoable"))

        code, h = http("GET", "/v1/history?limit=1", port=port)
        check("limit 生效", len(h.get("items") or []) == 1, h.get("items"))

        print("\n[2] 按批撤销")
        code, r = http("POST", "/v1/undo", {"batch_id": "b1"}, port=port)
        check("撤 b1 → 200", code == 200, (code, r))
        check("后面批次一起 dropped", r.get("dropped") == ["b1", "b2"], r.get("dropped"))
        check("撤销后 rev 回到 rev0", r.get("rev") == rev0, (r.get("rev"), rev0))
        n3, rev3 = clips_now(port)
        check("撤销后片段数回到改前", n3 == n0 and rev3 == rev0, (n3, rev3))
        check("两批字幕都没了",
              "第一批" not in names_in_state(port) and "第二批" not in names_in_state(port),
              names_in_state(port))

        code, h = http("GET", "/v1/history", port=port)
        check("撤销后账本清空", h.get("count") == 0 and not h.get("items"), h)

        code, r = http("POST", "/v1/undo", {"batch_id": "b1"}, port=port)
        check("再撤已消失的批次 → 404 not_found",
              code == 404 and (r.get("error") or {}).get("code") == "not_found", (code, r))

        code, r = http("POST", "/v1/undo", {}, port=port)
        check("不给 batch_id → 400", code == 400, (code, r))

        # 只读闸门
        api.allow_write = False
        code, r = http("POST", "/v1/undo", {"batch_id": "b9"}, port=port)
        check("只读模式撤 → 403 forbidden",
              code == 403 and (r.get("error") or {}).get("code") == "forbidden", (code, r))
        api.allow_write = True

        # 撤完还能继续写，编号接着走（不重复用 b1，避免旧 batch_id 被误认）
        code, r = http("POST", "/v1/ops",
                       {"ops": [{"op": "add_text", "text": "第三批", "at": 470, "dur": 25}]},
                       port=port)
        check("撤销后再写 → batch_id 不复用", r.get("batch_id") == "b3", r.get("batch_id"))

        print("\n[3] 渲染中查 job 不能 500")
        jid = "jtest1"
        api.jobs[jid] = {"ok": True, "id": jid, "kind": "render", "status": "running",
                         "progress": 0.25, "out_path": None, "log_tail": "frame 10\n",
                         "started_at": time.time(), "ended_at": None, "elapsed_s": 0.0,
                         "_exporter": object(), "_flag": {"stop": False}}
        code, r = http("GET", f"/v1/job/{jid}", port=port)
        check("带 Exporter 的 job 也能查", code == 200 and r.get("status") == "running",
              (code, r))
        check("回包里没有下划线私有键",
              not any(str(k).startswith("_") for k in r), sorted(r))
        check("elapsed_s 在跑的时候会算", isinstance(r.get("elapsed_s"), (int, float))
              and r["elapsed_s"] >= 0, r.get("elapsed_s"))

        print("\n[4] SSE 进度流")
        code, r = http("GET", f"/v1/job/{jid}/events", token="", port=port)
        check("SSE 不带令牌 → 401", code == 401, (code, r))
        code, r = http("GET", "/v1/job/nope/events", port=port)
        check("SSE 未知 job → 404", code == 404, (code, r))

        def _drive():
            time.sleep(0.5)
            api.jobs[jid]["progress"] = 0.55
            api.jobs[jid]["log_tail"] = "frame 40\n"
            time.sleep(0.5)
            api.jobs[jid]["status"] = "done"
            api.jobs[jid]["progress"] = 1.0
            api.jobs[jid]["out_path"] = "runtime/exports/x.mp4"
            api.jobs[jid]["ended_at"] = time.time()

        threading.Thread(target=_drive, daemon=True).start()
        lines = sse_lines(port, jid)
        datas = [json.loads(x[6:]) for x in lines if x.startswith("data: ") and x[6:].strip() != "{}"]
        check("SSE 收到多条 data", len(datas) >= 3, len(datas))
        check("进度是递增的",
              [d.get("status") for d in datas].count("running") >= 2
              and datas[-1].get("status") == "done",
              [d.get("status") for d in datas])
        check("最后一帧带 out_path", datas[-1].get("out_path") == "runtime/exports/x.mp4",
              datas[-1])
        check("收尾发 event: end", any(x.strip() == "event: end" for x in lines), lines[-3:])

        print("\n[5] MCP 侧新工具")
        from app.api import mcp
        tools = {t["name"]: t for t in mcp.TOOLS}
        check("有 pigcut_history", "pigcut_history" in tools)
        check("有 pigcut_undo", "pigcut_undo" in tools)
        props = (tools.get("pigcut_job") or {}).get("inputSchema", {}).get("properties") or {}
        check("pigcut_job 支持 wait_s", "wait_s" in props, sorted(props))
        for kw in ("batch_id", "pigcut_undo", "history"):
            check(f"instructions 提到「{kw}」", kw in mcp.INSTRUCTIONS)

        cli = mcp.Client(port=port, token="t0k")
        out = mcp.call_tool(cli, "pigcut_history", {})
        check("MCP pigcut_history 能通", out.get("isError") is False,
              out["content"][0]["text"][:120])
        out = mcp.call_tool(cli, "pigcut_undo", {"batch_id": "b3"})
        check("MCP pigcut_undo 能通", out.get("isError") is False,
              out["content"][0]["text"][:120])
        out = mcp.call_tool(cli, "pigcut_job", {"job_id": jid, "wait_s": 2})
        check("MCP pigcut_job 等到终态", out.get("isError") is False
              and '"done"' in out["content"][0]["text"], out["content"][0]["text"][:120])
    finally:
        httpd.shutdown()
        httpd.server_close()

    print(f"\nPASS {PASS}  FAIL {FAIL}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())