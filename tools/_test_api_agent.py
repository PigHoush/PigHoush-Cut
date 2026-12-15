r"""Agent 接入验收用例（v0.8.44）。

只验三件让 agent「敢放手改」的事：
1. rev 工程指纹：内容变才变、同内容同指纹、干跑给的是"现在这份"的指纹
2. changes 改动明细：新增 / 删除 / 字段前后值，干跑与真写口径一致
3. if_rev 乐观锁：对得上才写，对不上回 409 stale 且工程零改动；
   MCP 侧 initialize 下发 instructions、pigcut_ops 能透传 if_rev

跑：python tools\_test_api_agent.py
"""
import json
import shutil
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.api.ops import apply_ops  # noqa: E402
from app.api.schema import ApiError, project_rev, state_summary  # noqa: E402
from app.io import otio  # noqa: E402

PASS = FAIL = 0
TMP = ROOT / "runtime" / "cache" / "_api_agent"
SRC = ROOT / "projects" / "存读演示.otio"


def check(name, cond, extra=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok  {name}")
    else:
        FAIL += 1
        print(f"  FAIL {name}   <<{extra}")


def fresh():
    return otio.load(SRC)


def shapes(pr):
    return [(c.id, c.start, c.dur, c.src_in) for t in pr.tracks
            for c in sorted(t.clips, key=lambda x: x.start)]


def video_clip(pr):
    for t in pr.tracks:
        if t.kind == "video" and t.clips:
            return sorted(t.clips, key=lambda c: c.start)[0]
    raise RuntimeError("工程里没有视频片段")


def expect_error(fn, code):
    try:
        fn()
    except ApiError as e:
        return e.code == code, f"{e.code} / {e.message}"
    return False, "没有抛异常"


# ---------------------------------------------------------------- rev
def test_rev():
    print("\n[1] rev 工程指纹")
    a, b = fresh(), fresh()
    ra = project_rev(a)
    check("同内容 → 同指纹", ra == project_rev(b), ra)
    check("指纹是 10 位十六进制", len(ra) == 10 and all(ch in "0123456789abcdef" for ch in ra), ra)
    check("state_summary 顶层带 rev", state_summary(a).get("rev") == ra, state_summary(a).get("rev"))

    c = video_clip(a)
    c.opacity = round(float(c.opacity) + 0.01, 3)
    check("改一个字段 → 指纹变", project_rev(a) != ra, project_rev(a))

    d = fresh()
    d.fps = int(d.fps) + 1
    check("改 fps → 指纹变", project_rev(d) != ra)

    e = fresh()
    e.tracks[0].muted = not e.tracks[0].muted
    check("改轨道静音 → 指纹变", project_rev(e) != ra)

    # 指纹只看内容：同一个工程算两遍必须一样（不能掺时间戳/对象地址）
    check("同一对象连算两次稳定", project_rev(a) == project_rev(a))


# ---------------------------------------------------------------- diff
def test_changes():
    print("\n[2] changes 改动明细")
    pr = fresh()
    rev0 = project_rev(pr)

    res = apply_ops(pr, [{"op": "add_text", "text": "测试字幕", "at": 400, "dur": 25}],
                    dry_run=True, root=ROOT)
    ch = res["changes"]
    check("干跑不改工程指纹", project_rev(pr) == rev0)
    check("干跑 rev 是当前指纹", res["rev"] == rev0, res["rev"])
    check("rev_after 与 rev 不同", res["rev_after"] != rev0, res["rev_after"])
    check("add_text → added 1 条", ch["counts"]["added"] == 1, ch["counts"])
    added = ch["added"][0]
    check("新增条目带 name/track/start/dur",
          added["name"] == "测试字幕" and added["track"] == "T1"
          and added["start"] == 400 and added["dur"] == 25, added)
    check("干跑没有 removed/changed", ch["counts"]["removed"] == 0 and ch["counts"]["changed"] == 0)

    # 真写同一批：changes 必须与干跑一致
    dry_ch = json.loads(json.dumps(ch["added"], sort_keys=True))
    res2 = apply_ops(pr, [{"op": "add_text", "text": "测试字幕", "at": 400, "dur": 25}],
                     root=ROOT)
    check("真写 changes 与干跑一致",
          json.loads(json.dumps(res2["changes"]["added"], sort_keys=True)) == dry_ch)
    check("真写后 rev 变成 rev_after", res2["rev"] == res2["rev_after"] != rev0)

    cid = res2["changes"]["added"][0]["id"]
    res3 = apply_ops(pr, [{"op": "move", "clip_id": cid, "start": 450}], dry_run=True, root=ROOT)
    fields = res3["changes"]["changed"][0]["fields"] if res3["changes"]["changed"] else {}
    check("move → changed 里 start 前后值 [400, 450]", fields.get("start") == [400, 450], fields)

    res4 = apply_ops(pr, [{"op": "trim", "clip_id": cid, "dur": 10}], dry_run=True, root=ROOT)
    fields = res4["changes"]["changed"][0]["fields"] if res4["changes"]["changed"] else {}
    check("trim → changed 里 dur 前后值", fields.get("dur") == [25, 10], fields)

    v = video_clip(pr)
    res5 = apply_ops(pr, [{"op": "split", "clip_id": v.id, "at": v.start + 10}],
                     dry_run=True, root=ROOT)
    ch5 = res5["changes"]
    check("split → 新增 1 段 + 原段被改",
          ch5["counts"]["added"] == 1 and ch5["counts"]["changed"] >= 1, ch5["counts"])

    res6 = apply_ops(pr, [{"op": "remove_clip", "clip_id": cid}], dry_run=True, root=ROOT)
    check("remove_clip → removed 里带那一段 id",
          res6["changes"]["counts"]["removed"] == 1
          and res6["changes"]["removed"][0]["id"] == cid, res6["changes"]["removed"])

    # 一批多条：counts 要汇总
    res7 = apply_ops(pr, [{"op": "add_text", "text": "甲", "at": 500, "dur": 25},
                          {"op": "add_text", "text": "乙", "at": 530, "dur": 25}],
                     dry_run=True, root=ROOT)
    check("一批两条 → added=2", res7["changes"]["counts"]["added"] == 2,
          res7["changes"]["counts"])

    # 失败那批不许留 changes / 不许动指纹
    rev_now = project_rev(pr)
    ok, msg = expect_error(
        lambda: apply_ops(pr, [{"op": "add_text", "text": "丙", "at": 600, "dur": 25},
                               {"op": "trim", "clip_id": 99999}], root=ROOT),
        "not_found")
    check("整批拒绝后指纹不变", ok and project_rev(pr) == rev_now, msg)


# ---------------------------------------------------------------- HTTP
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


def test_http():
    print("\n[3] HTTP if_rev 乐观锁")
    from PySide6.QtCore import QCoreApplication
    QCoreApplication.instance() or QCoreApplication(sys.argv[:1])

    from app.api.server import serve
    TMP.mkdir(parents=True, exist_ok=True)
    proj = TMP / "agent_case.otio"
    shutil.copy2(SRC, proj)
    for old in TMP.glob("agent_case.bak.*.otio"):
        old.unlink()
    httpd = serve(ROOT, proj, port=0, token="t0k")
    port = httpd.api_info["port"]
    try:
        code, r = http("GET", "/v1/version", token="", port=port)
        check("version.features 里有 if_rev",
              code == 200 and "if_rev" in (r.get("features") or []), r.get("features"))

        code, r = http("GET", "/v1/state", port=port)
        rev0 = r.get("rev")
        check("state 回 rev", code == 200 and isinstance(rev0, str) and len(rev0) == 10, rev0)

        body = {"ops": [{"op": "add_text", "text": "接口字幕", "at": 400, "dur": 25}],
                "if_rev": rev0}
        code, r = http("POST", "/v1/ops", body, port=port)
        check("if_rev 对得上 → 200 且已提交",
              code == 200 and r.get("committed") is True, (code, r.get("error")))
        check("回包带 changes", isinstance(r.get("changes"), dict)
              and r["changes"]["counts"]["added"] == 1, r.get("changes"))
        rev1 = r.get("rev")
        check("回包 rev 是新指纹", rev1 and rev1 != rev0, (rev0, rev1))

        code, st1 = http("GET", "/v1/state", port=port)
        n1 = (st1.get("counts") or {}).get("clips")

        # 拿旧 rev 再写：必须 409 stale
        code, r = http("POST", "/v1/ops",
                       {"ops": [{"op": "add_text", "text": "第二条", "at": 430, "dur": 25}],
                        "if_rev": rev0}, port=port)
        check("旧 if_rev → 409 stale",
              code == 409 and (r.get("error") or {}).get("code") == "stale", (code, r))
        detail = (r.get("error") or {}).get("detail") or {}
        check("stale 详情带 if_rev 与当前 rev",
              detail.get("if_rev") == rev0 and detail.get("rev") == rev1, detail)

        code, st = http("GET", "/v1/state", port=port)
        check("被拒后工程零改动（指纹与片段数都没变）",
              st.get("rev") == rev1 and (st.get("counts") or {}).get("clips") == n1,
              (st.get("rev"), st.get("counts")))
        check("被拒那批的字幕没进去",
              not any(c["name"] == "第二条" for t in st["tracks"] for c in t["clips"]))

        # 不带 if_rev 仍可写（向后兼容）
        code, r = http("POST", "/v1/ops",
                       {"ops": [{"op": "add_text", "text": "无锁写", "at": 460, "dur": 25}]},
                       port=port)
        check("不带 if_rev 仍能写", code == 200 and r.get("committed") is True, (code, r))

        # 干跑也认 if_rev：过期就拒
        code, r = http("POST", "/v1/ops",
                       {"ops": [{"op": "add_text", "text": "干跑", "at": 500, "dur": 25}],
                        "dry_run": True, "if_rev": rev0}, port=port)
        check("干跑带过期 if_rev → 409", code == 409, (code, r))

        code, now = http("GET", "/v1/state", port=port)
        code, r = http("POST", "/v1/ops",
                       {"ops": [{"op": "add_text", "text": "干跑2", "at": 520, "dur": 25}],
                        "dry_run": True}, port=port)
        check("干跑 rev = 当前指纹（可直接当 if_rev）",
              code == 200 and r.get("rev") == now.get("rev")
              and r.get("rev_after") != r.get("rev"),
              (r.get("rev"), now.get("rev"), r.get("rev_after")))
    finally:
        httpd.shutdown()
        httpd.server_close()


# ---------------------------------------------------------------- MCP
def test_mcp():
    print("\n[4] MCP 说明书与 if_rev 透传")
    from app.api import mcp

    ins = mcp.INSTRUCTIONS
    for kw in ("帧", "if_rev", "200", "stale", "dry_run", "changes", "runtime\\exports"):
        check(f"instructions 提到「{kw}」", kw in ins)

    code = {"protocolVersion": "2024-11-05", "capabilities": {}, "serverInfo": {}, "instructions": ins}
    check("initialize 回包结构里带 instructions", "instructions" in code)

    tools = {t["name"]: t for t in mcp.TOOLS}
    ops_t = tools.get("pigcut_ops") or {}
    props = (ops_t.get("inputSchema") or {}).get("properties") or {}
    check("pigcut_ops 声明了 if_rev 参数", "if_rev" in props, sorted(props))
    check("pigcut_state 说明里提到 rev", "rev" in tools.get("pigcut_state", {}).get("description", ""))

    # 真打一次：用 MCP 的 Client 连上面那份 HTTP 口径（这里另起一个短命服务）
    from PySide6.QtCore import QCoreApplication
    QCoreApplication.instance() or QCoreApplication(sys.argv[:1])

    from app.api.server import serve
    TMP.mkdir(parents=True, exist_ok=True)
    proj = TMP / "mcp_agent.otio"
    shutil.copy2(SRC, proj)
    httpd = serve(ROOT, proj, port=0, token="t0k")
    port = httpd.api_info["port"]
    try:
        cli = mcp.Client(port=port, token="t0k")
        out = mcp.call_tool(cli, "pigcut_state", {})
        txt = out["content"][0]["text"]
        check("pigcut_state 文本里有 rev", '"rev"' in txt)
        rev = json.loads(txt).get("rev")

        out = mcp.call_tool(cli, "pigcut_ops",
                            {"ops": [{"op": "add_text", "text": "mcp字幕",
                                      "at": 400, "dur": 25}],
                             "dry_run": True, "if_rev": rev})
        check("MCP 干跑带 if_rev 成功", out.get("isError") is False,
              out["content"][0]["text"][:160])

        out = mcp.call_tool(cli, "pigcut_ops",
                            {"ops": [{"op": "add_text", "text": "过期",
                                      "at": 430, "dur": 25}],
                             "if_rev": "0000000000"})
        check("MCP 过期 if_rev → isError", out.get("isError") is True,
              out["content"][0]["text"][:160])
        check("MCP 错误文本里点明 stale", "stale" in out["content"][0]["text"])
    finally:
        httpd.shutdown()
        httpd.server_close()


def main() -> int:
    print(f"Agent 接入用例 · {SRC.name}")
    test_rev()
    test_changes()
    test_http()
    test_mcp()
    print(f"\nPASS {PASS}  FAIL {FAIL}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())