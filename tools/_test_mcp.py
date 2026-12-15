r"""MCP 壳验收（阶段 3 第一块）：真起服务 + 真起 `python -m app.api.mcp` 子进程，走 stdio 收发。

覆盖：
1. 握手：initialize / ping / tools/list（12 个 tool，schema 齐全）
2. 读：version / state / media / clip
3. 抽帧：inline 回 image/png（base64 解出来真是 PNG），inline=false 只回 meta
4. 分析：scenes 同步 200；transcript 转 job → pigcut_job 轮询到 done
5. 写：ops 先 dry_run（不落盘、dur 不变），再真写（dur 真的变了）
6. 错误路径：未知 method → -32601、未知 tool → -32602、坏 JSON → -32700、
   不存在的 clip / job 走 isError 而不是把进程打崩
7. 服务不在时：不起 --spawn 就调 tool → isError 里写清怎么起

跑：python tools\_test_mcp.py
"""
import base64
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

PASS = FAIL = 0
TMP = ROOT / "runtime" / "cache" / "_mcp_test"
SRC = ROOT / "projects" / "存读演示.otio"
VOICE = ROOT / "runtime" / "cache" / "ai_test" / "voice.wav"


def check(name, cond, extra=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok  {name}")
    else:
        FAIL += 1
        print(f"  FAIL {name}   <<{extra}")


class Mcp:
    """一个 MCP 子进程 + 逐行 JSON-RPC。"""

    def __init__(self, args=()):
        env = dict(__import__("os").environ)
        env["PYTHONPATH"] = str(ROOT)
        env["PYTHONIOENCODING"] = "utf-8"
        env["PIGCUT_NO_PROXY"] = "1"
        cmd = [sys.executable, "-m", "app.api.mcp"] + list(args)
        self.p = subprocess.Popen(cmd, cwd=str(ROOT), env=env,
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE)
        self.i = 0

    def send_raw(self, text: str):
        self.p.stdin.write((text + "\n").encode("utf-8"))
        self.p.stdin.flush()

    def recv(self, timeout=30.0):
        end = time.time() + timeout
        while time.time() < end:
            line = self.p.stdout.readline()
            if line:
                return json.loads(line.decode("utf-8"))
            if self.p.poll() is not None:
                err = self.p.stderr.read().decode("utf-8", "replace")
                raise RuntimeError(f"MCP 进程退出：\n{err[-1500:]}")
        raise TimeoutError("等 MCP 回应超时")

    def call(self, method, params=None, timeout=180.0):
        self.i += 1
        msg = {"jsonrpc": "2.0", "id": self.i, "method": method}
        if params is not None:
            msg["params"] = params
        self.send_raw(json.dumps(msg, ensure_ascii=False))
        return self.recv(timeout)

    def tool(self, name, args=None, timeout=180.0):
        r = self.call("tools/call", {"name": name, "arguments": args or {}}, timeout)
        return r.get("result") or {}

    def text_of(self, result):
        for c in result.get("content") or []:
            if c.get("type") == "text":
                return c.get("text") or ""
        return ""

    def json_of(self, result):
        try:
            return json.loads(self.text_of(result))
        except Exception:                       # noqa: BLE001
            return {}

    def close(self):
        try:
            self.p.stdin.close()
        except Exception:                       # noqa: BLE001
            pass
        try:
            self.p.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.p.kill()


def main() -> int:
    print("PigHoush Cut —— MCP 壳验收")
    if not SRC.exists():
        print(f"缺工程：{SRC}")
        return 2
    TMP.mkdir(parents=True, exist_ok=True)
    proj = TMP / "mcp_case.otio"
    shutil.copy2(SRC, proj)

    from PySide6.QtCore import QCoreApplication
    QCoreApplication.instance() or QCoreApplication(sys.argv[:1])
    from app.api.server import serve
    httpd = serve(ROOT, proj, port=0, token="t0k")
    port = httpd.api_info["port"]

    m = Mcp()

    # ---------- 1 握手
    print("\n[1] 握手 / 能力")
    r = m.call("initialize", {"protocolVersion": "2025-03-26",
                              "capabilities": {}, "clientInfo": {"name": "test"}})
    res = r.get("result") or {}
    check("initialize 回 protocolVersion + serverInfo",
          res.get("protocolVersion") == "2024-11-05"
          and res.get("serverInfo", {}).get("name") == "pighoush-cut", res)
    check("声明 tools 能力", "tools" in (res.get("capabilities") or {}), res.get("capabilities"))
    check("ping → {}", (m.call("ping").get("result") or {}) == {}, "非空")

    tools = (m.call("tools/list").get("result") or {}).get("tools") or []
    names = [t["name"] for t in tools]
    check("tools/list 有 12 个 tool", len(tools) == 12, names)
    check("12 个名字都对得上",
          names == ["pigcut_version", "pigcut_state", "pigcut_clip", "pigcut_media",
                    "pigcut_frame", "pigcut_analysis", "pigcut_ops", "pigcut_history",
                    "pigcut_undo", "pigcut_job",
                    "pigcut_render", "pigcut_pipeline"], names)
    check("每个 tool 都有 inputSchema",
          all(isinstance(t.get("inputSchema"), dict) and "properties" in t["inputSchema"]
              for t in tools), [t["name"] for t in tools if "inputSchema" not in t])
    check("pigcut_analysis 的 kind 是枚举",
          (next(t for t in tools if t["name"] == "pigcut_analysis")["inputSchema"]
           ["properties"]["kind"].get("enum")) == ["transcript", "silence", "scenes", "beats"],
          "枚举丢了")

    # ---------- 2 读
    print("\n[2] 读接口")
    r = m.tool("pigcut_version")
    v = m.json_of(r)
    check("version 连上了真服务", r.get("isError") is False and v.get("engine", "").startswith("v0."),
          r)
    r = m.tool("pigcut_state")
    s = m.json_of(r)
    check("state 回 5 轨 / 4 段",
          s.get("counts", {}).get("tracks") == 5 and s.get("counts", {}).get("clips") == 4, s.get("counts"))
    cid = s["tracks"][0]["clips"][0]["id"] if s.get("tracks") else None
    r = m.tool("pigcut_clip", {"clip_id": cid})
    c = m.json_of(r)
    check("clip 全字段（含 kf / fx_stack）", "kf" in (c.get("clip") or {}), list(c)[:4])
    r = m.tool("pigcut_clip", {"clip_id": 999999})
    check("不存在的 clip → isError（不崩）", r.get("isError") is True, r.get("isError"))
    r = m.tool("pigcut_media")
    check("media 回 200 且带 items 列表", r.get("isError") is False and isinstance(m.json_of(r).get("items"), list), m.text_of(r)[:160])

    # ---------- 3 抽帧
    print("\n[3] 抽帧（含 image content）")
    r = m.tool("pigcut_frame", {"t": 1})
    imgs = [x for x in (r.get("content") or []) if x.get("type") == "image"]
    check("inline=true 回 image/png 内容块", len(imgs) == 1 and imgs[0]["mimeType"] == "image/png",
          [x.get("type") for x in r.get("content") or []])
    png = base64.b64decode(imgs[0]["data"]) if imgs else b""
    check("base64 解出来真是 PNG 且 > 1KB", png[:4] == b"\x89PNG" and len(png) > 1024,
          (png[:4], len(png)))
    meta = m.json_of(r)
    check("文本块给的是 meta（frame=25 / 路径存在）",
          meta.get("frame") == 25 and Path(meta.get("path", "")).exists(), meta)

    time.sleep(1.2)
    r = m.tool("pigcut_frame", {"frame": 0, "inline": False})
    check("inline=false 只回文本、不带 image 块",
          all(x.get("type") == "text" for x in (r.get("content") or [])),
          [x.get("type") for x in r.get("content") or []])
    r = m.tool("pigcut_frame", {})
    check("t / frame 都不给 → isError 且写明原因",
          r.get("isError") is True and "t（秒）或 frame" in m.text_of(r), m.text_of(r))

    # ---------- 4 分析
    print("\n[4] 分析（同步 + job 两条路）")
    r = m.tool("pigcut_analysis", {"kind": "scenes"})
    sc = m.json_of(r)
    check("scenes 同步回 frames", r.get("isError") is False
          and isinstance((sc.get("result") or {}).get("frames"), list), m.text_of(r)[:200])
    if VOICE.exists():
        r = m.tool("pigcut_analysis", {"kind": "transcript", "src": str(VOICE)}, timeout=300)
        tr = m.json_of(r)
        if tr.get("job_id"):
            jid = tr["job_id"]
            print(f"       （转写转 job {jid}，用 pigcut_job 轮询）")
            got = None
            for _ in range(300):
                rj = m.json_of(m.tool("pigcut_job", {"job_id": jid}))
                if rj.get("status") in ("done", "failed", "cancelled"):
                    got = rj
                    break
                time.sleep(0.5)
            check("job 轮询到 done", got is not None and got.get("status") == "done", got)
            check("job 里带转写结果", bool(((got or {}).get("result") or {}).get("count")), got)
        else:
            check("transcript 直接同步返回", (tr.get("result") or {}).get("count", 0) >= 1, m.text_of(r)[:300])
    else:
        print("  --  没有 voice.wav，跳过转写（不影响 MCP 结论）")

    # ---------- 5 写
    print("\n[5] 改工程（dry_run → 真写）")
    r = m.tool("pigcut_state")
    before = (m.json_of(m.tool("pigcut_clip", {"clip_id": cid})).get("clip") or {}).get("dur")
    ops = [{"op": "trim", "clip_id": cid, "end": 30}]
    r = m.tool("pigcut_ops", {"ops": ops, "dry_run": True})
    d = m.json_of(r)
    check("dry_run 回 applied=1 且标了 dry_run", d.get("applied") == 1 and d.get("dry_run") is True, d)
    dur_mid = (m.json_of(m.tool("pigcut_clip", {"clip_id": cid})).get("clip") or {}).get("dur")
    check("dry_run 没落盘（这段 dur 没变）", dur_mid == before, (before, dur_mid))
    r = m.tool("pigcut_ops", {"ops": ops, "request_id": "mcp-w-1"})
    w = m.json_of(r)
    check("真写 committed=true", w.get("committed") is True, w)
    dur_after = (m.json_of(m.tool("pigcut_clip", {"clip_id": cid})).get("clip") or {}).get("dur")
    check("真写后这段 dur 真的变了（215→30 那一刀）", dur_after != before, (before, dur_after))
    r = m.tool("pigcut_ops", {"ops": [{"op": "trim", "clip_id": cid, "end": -5}]})
    check("非法 op → isError（整批拒绝）", r.get("isError") is True, m.text_of(r)[:160])

    # ---------- 6 流水线（子进程跑 plan）
    print("\n[6] 全自动流水线 pigcut_pipeline")
    plan = {
        "name": "_mcp_pipe",
        "media": [str(VOICE)],
        "fps": 25, "canvas": [640, 360],
        "options": {"transcript": {"enabled": False},
                    "cut": {"silence": False},
                    "caption": {"enabled": False},
                    "render": {"enabled": True, "profile": "h264",
                               "out_dir": str(ROOT / "runtime" / "exports" / "_mcp_test")}},
    }
    r = m.tool("pigcut_pipeline", {"plan": plan, "timeout_s": 240}, timeout=300)
    pl = m.json_of(r)
    check("pipeline 跑通（ok=true，有 stages）", r.get("isError") is False
          and pl.get("ok") is True and isinstance(pl.get("stages"), dict), m.text_of(r)[:300])
    out = (pl.get("render") or {}).get("path") or ""
    check("pipeline 出片文件存在", bool(out) and Path(out).exists(), out)
    check("pipeline 报告里带工程路径",
          bool(pl.get("project")) and Path(pl["project"]).exists(), pl.get("project"))
    r = m.tool("pigcut_pipeline", {"plan": {"media": []}})
    check("空 plan → isError（不崩）", r.get("isError") is True, m.text_of(r)[:160])

    # ---------- 7 错误路径
    print("\n[7] 协议级错误")
    r = m.call("nope/nothing")
    check("未知 method → -32601", (r.get("error") or {}).get("code") == -32601, r)
    r = m.call("tools/call", {"name": "pigcut_nope", "arguments": {}})
    check("未知 tool → -32602", (r.get("error") or {}).get("code") == -32602, r)
    m.send_raw("{这不是 json}")
    r = m.recv()
    check("坏 JSON → -32700 且进程还活着", (r.get("error") or {}).get("code") == -32700, r)
    r = m.tool("pigcut_job", {"job_id": "nope-9"})
    check("不存在的 job → isError（服务回 404）", r.get("isError") is True, r.get("isError"))
    m.call("notifications/initialized", {})
    check("通知不回应、进程仍可用", m.call("ping").get("result") == {}, "挂了")

    m.close()
    httpd.shutdown()
    httpd.server_close()

    # ---------- 7 服务不在
    print("\n[7] 服务不在时的自解释")
    dead = Mcp(["--port", "1"])            # 1 号端口肯定没人
    r = dead.tool("pigcut_state")
    check("连不上 → isError 且写明连不上",
          r.get("isError") is True and "连不上" in dead.text_of(r), dead.text_of(r)[:160])
    dead.close()

    print(f"\n合计：{PASS} 通过 / {FAIL} 失败")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())