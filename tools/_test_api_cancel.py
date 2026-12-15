r"""v0.8.47 取消渲染后清半成品（`_drop_cancelled`）验收用例。

背景：v0.8.46 及以前，`DELETE /v1/job/{id}` 只改状态、kill ffmpeg，
留下一个 0 字节同名 mp4（实测 `agent_guide_cancel_20261216-004146.mp4` 0 B），
agent 侧容易把它当成品往下传。本用例验三件事：

1. 跑到一半取消 → 半成品被删，`cleaned` 回本趟文件路径
2. 排队中就取消 → 连 ffmpeg 都不起，目录里不多出任何文件
3. 正常跑完 → 成片在、`cleaned` 不出现（别把成功产物也清掉）

只渲 320×180 小画布、短区间，全部软编 libx264，不碰 GPU。
跑：python tools\_test_api_cancel.py
"""
import json
import shutil
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.io import otio  # noqa: E402

PASS = FAIL = 0
TMP = ROOT / "runtime" / "cache" / "_api_cancel"
OUT = TMP / "out"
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
    url = f"http://127.0.0.1:{port}{path}"
    data = None
    if body is not None:
        data = body if isinstance(body, bytes) else json.dumps(body).encode("utf-8")
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("X-PigCut-Token", token)
    req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            payload = resp.read()
            code = resp.status
    except urllib.error.HTTPError as e:
        payload = e.read()
        code = e.code
    try:
        return code, json.loads(payload.decode("utf-8"))
    except Exception:                       # noqa: BLE001
        return code, {"_raw": payload[:200]}


def files(name="_api_cancel_probe"):
    return sorted(OUT.glob(f"{name}_*"))


def wait_status(port, jid, want, timeout=120.0):
    end = time.time() + timeout
    job = {}
    while time.time() < end:
        code, job = http("GET", f"/v1/job/{jid}", port=port)
        if job.get("status") in want:
            return job
        time.sleep(0.1)
    return job


def test_cancel():
    print("\n[1] 跑到一半取消")
    from PySide6.QtCore import QCoreApplication
    app = QCoreApplication.instance() or QCoreApplication(sys.argv[:1])
    _ = app

    from app.api.server import serve
    TMP.mkdir(parents=True, exist_ok=True)
    OUT.mkdir(parents=True, exist_ok=True)
    for old in OUT.glob("*.mp4"):
        old.unlink()
    proj = TMP / "cancel_case.otio"
    shutil.copy2(SRC, proj)
    pr = otio.load(proj)
    dur = int(pr.duration)

    httpd = serve(ROOT, proj, port=0, token="t0k")
    port = httpd.api_info["port"]
    try:
        # 全片 215 帧 1080p 太慢，压到 640×360 让它跑满 2~4 秒，够我们插进去取消
        code, r = http("POST", "/v1/render",
                       {"job": "h264", "span": [0, dur], "canvas": [640, 360],
                        "burn_sub": False, "audio_on": False,
                        "name": "_api_cancel_probe", "out_dir": str(OUT)},
                       port=port)
        check("render 排队 → 202 + job_id", code == 202 and r.get("job_id"), (code, r))
        jid = r.get("job_id")

        # 等 ffmpeg 真把文件建出来（这时文件才是 0 字节或几十 KB 的半成品）
        end = time.time() + 30
        seen = []
        while time.time() < end and not seen:
            seen = files()
            if not seen:
                time.sleep(0.05)
        check("渲染开始后目标文件已出现在导出目录", bool(seen), [str(p) for p in files()])
        size0 = seen[0].stat().st_size if seen else -1
        target = str(seen[0]) if seen else ""

        code, r = http("DELETE", f"/v1/job/{jid}", port=port)
        check("DELETE → cancelled", code == 200 and r.get("status") == "cancelled", (code, r))

        job = wait_status(port, jid, ("cancelled",), timeout=60)
        check("job 状态是 cancelled", job.get("status") == "cancelled", job.get("status"))
        # DELETE 只是同步改状态，清理发生在渲染线程收尾时：等 cleaned 出现
        end = time.time() + 30
        while time.time() < end and "cleaned" not in job:
            time.sleep(0.1)
            code, job = http("GET", f"/v1/job/{jid}", port=port)
        check("回包里带 cleaned（本趟文件路径）", job.get("cleaned") == target,
              (job.get("cleaned"), target))
        check("半成品已被删掉（目录里一个都不剩）", not files(), [str(p) for p in files()])
        check("取消时文件确实还没写完", 0 <= size0 < 200000, size0)
        check("job 回包不暴露 _out_path 等下划线内部件",
              not [k for k in job if str(k).startswith("_")], list(job))

        # ---- [2] 排队中就取消
        print("\n[2] 排队中就取消")
        time.sleep(1.5)          # 等上一趟把 _render_busy 放掉，别撞成 failed
        code, r = http("POST", "/v1/render",
                       {"job": "h264", "span": [0, dur], "canvas": [640, 360],
                        "burn_sub": False, "audio_on": False,
                        "name": "_api_cancel_queued", "out_dir": str(OUT)},
                       port=port)
        jid2 = r.get("job_id")
        code, r = http("DELETE", f"/v1/job/{jid2}", port=port)
        check("立刻 DELETE → cancelled", code == 200 and r.get("status") == "cancelled", (code, r))
        time.sleep(2.5)
        code, job2 = http("GET", f"/v1/job/{jid2}", port=port)
        check("2.5 秒后仍是 cancelled（worker 没把它顶回 running）",
              job2.get("status") == "cancelled", job2.get("status"))
        check("排队取消不产文件", not list(OUT.glob("_api_cancel_queued_*")),
              [str(p) for p in OUT.glob("_api_cancel_queued_*")])

        # ---- [3] 正常跑完别误删
        print("\n[3] 正常跑完")
        code, r = http("POST", "/v1/render",
                       {"job": "h264", "span": [0, 6], "canvas": [320, 180],
                        "burn_sub": False, "audio_on": False,
                        "name": "_api_cancel_ok", "out_dir": str(OUT)},
                       port=port)
        jid3 = r.get("job_id")
        job3 = wait_status(port, jid3, ("done", "failed", "cancelled"), timeout=120)
        check("正常跑到 done", job3.get("status") == "done",
              (job3.get("status"), str(job3.get("log_tail"))[-300:]))
        out3 = Path(str(job3.get("out_path") or ""))
        check("成片在且非空", out3.is_file() and out3.stat().st_size > 1000,
              (str(out3), out3.stat().st_size if out3.is_file() else 0))
        check("成功任务不带 cleaned", not job3.get("cleaned"), job3.get("cleaned"))
    finally:
        httpd.shutdown()
        info = ROOT / "runtime" / "cache" / "api.json"
        try:
            info.unlink()
        except OSError:
            pass

    # 静态约束：清理只走白名单，别写成无条件 unlink
    src = (ROOT / "app" / "api" / "server.py").read_text(encoding="utf-8")
    seg = src[src.index("def _drop_cancelled"):src.index("def _num")]
    check("清理前先过导出白名单", "_inside_export(p)" in seg, seg[:200])
    check("清理前先比 mtime（不误删旧文件）", "st_mtime" in seg, seg[:200])


def main() -> int:
    if not SRC.exists():
        print(f"缺工程：{SRC}")
        return 2
    test_cancel()
    print(f"\n结果：{PASS} 通过 / {FAIL} 失败")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())