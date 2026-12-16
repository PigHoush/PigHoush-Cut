r"""AI 接口阶段 1 验收用例（契约第 11 节）。

覆盖四块：
1. ops 层：8 条 op 的正常路径 + 越界 / 类型错 / 不存在 / 白名单外
2. 事务语义：一批里第 N 条不过 → 整批拒绝，工程一个字节都不改
3. dry_run：真的算出"会怎么改"，但不落回工程
4. HTTP 层：令牌、401/400/404/422、幂等（同一 request_id 重发不重复应用）、
   `/v1/render` 出片、`/v1/job` 轮询、接口层不 import 任何 `app.ui.*`

跑：python tools\_test_api_v1.py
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

from app.api import ops as ops_mod  # noqa: E402
from app.api.ops import apply_ops  # noqa: E402
from app.api.schema import ApiError, state_summary  # noqa: E402
from app.io import otio  # noqa: E402

PASS = FAIL = 0
TMP = ROOT / "runtime" / "cache" / "_api_v1"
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
    pr = otio.load(SRC)
    return pr


def dur_signature(pr):
    return [(c.id, c.start, c.dur, c.src_in) for t in pr.tracks for c in sorted(t.clips, key=lambda x: x.start)]


def expect_error(fn, code):
    try:
        fn()
    except ApiError as e:
        return e.code == code, f"{e.code} / {e.message}"
    return False, "没有抛异常"


def find_video_clip(pr):
    for t in pr.tracks:
        if t.kind == "video" and t.clips:
            return sorted(t.clips, key=lambda c: c.start)[0], t
    raise RuntimeError("工程里没有视频片段")


def sample_media():
    """找一段真实存在的样例素材（接口要 ffprobe 真读它）。"""
    for d in (ROOT / "assets" / "samples", ROOT / "assets"):
        if not d.exists():
            continue
        for f in sorted(d.glob("*.mp4")):
            return f
    return None


# ---------------------------------------------------------------- ops 层
def test_ops():
    print("\n[1] ops 层")
    pr = fresh()
    c, t = find_video_clip(pr)
    ok, msg = expect_error(lambda: apply_ops(pr, [], root=ROOT), "bad_request")
    check("空 ops 拒绝", ok, msg)
    ok, msg = expect_error(lambda: apply_ops(pr, [{"op": "nope"}], root=ROOT), "unsupported")
    check("未知 op 拒绝（unsupported）", ok, msg)
    ok, msg = expect_error(lambda: apply_ops(pr, [{"op": "trim", "clip_id": 9999}], root=ROOT),
                           "not_found")
    check("不存在的 clip_id → not_found", ok, msg)
    ok, msg = expect_error(lambda: apply_ops(pr, [{"op": "trim", "clip_id": "12"}], root=ROOT),
                           "bad_request")
    check("clip_id 字符串 → bad_request", ok, msg)
    ok, msg = expect_error(lambda: apply_ops(pr, [{"op": "nope"}] * 201, root=ROOT),
                           "bad_request")
    check("超过 200 条拒绝", ok, msg)

    # trim
    before_dur = c.dur
    r = apply_ops(pr, [{"op": "trim", "clip_id": c.id, "end": c.start + 40}], root=ROOT)
    check("trim end 生效", pr.find_clip(c.id).dur == 40, (before_dur, pr.find_clip(c.id).dur))
    check("trim 返回 applied=1", r["applied"] == 1, r["applied"])
    ok, msg = expect_error(lambda: apply_ops(pr, [{"op": "trim", "clip_id": c.id, "end": c.start}],
                                             root=ROOT), "out_of_range")
    check("trim 到 0 帧 → out_of_range", ok, msg)
    ok, msg = expect_error(lambda: apply_ops(pr, [{"op": "trim", "clip_id": c.id,
                                                   "src_in": 99999}], root=ROOT),
                           "out_of_range")
    check("trim 越素材长度 → out_of_range", ok, msg)
    ok, msg = expect_error(lambda: apply_ops(pr, [{"op": "trim", "clip_id": c.id,
                                                   "start": -5}], root=ROOT), "out_of_range")
    check("trim 负帧号 → out_of_range", ok, msg)

    # set_attr / set_param
    r = apply_ops(pr, [{"op": "set_attr", "clip_id": c.id,
                        "attrs": {"opacity": 0.5, "muted": True, "name": "改名了"}}], root=ROOT)
    cl = pr.find_clip(c.id)
    check("set_attr 多字段生效",
          (cl.opacity, cl.muted, cl.name) == (0.5, True, "改名了"), (cl.opacity, cl.muted, cl.name))
    ok, msg = expect_error(lambda: apply_ops(pr, [{"op": "set_attr", "clip_id": c.id,
                                                   "attrs": {"hsl7": {}}}], root=ROOT),
                           "unsupported")
    check("set_attr 白名单外字段 → unsupported", ok, msg)
    ok, msg = expect_error(lambda: apply_ops(pr, [{"op": "set_attr", "clip_id": c.id,
                                                   "attrs": {"blend": "不存在的混合"}}], root=ROOT),
                           "unsupported")
    check("set_attr 枚举外 → unsupported", ok, msg)
    ok, msg = expect_error(lambda: apply_ops(pr, [{"op": "set_param", "clip_id": c.id,
                                                   "path": "secret", "value": 1}], root=ROOT),
                           "unsupported")
    check("set_param 白名单外 → unsupported", ok, msg)
    ok, msg = expect_error(lambda: apply_ops(pr, [{"op": "set_param", "clip_id": c.id,
                                                   "path": "brightness", "value": 500}], root=ROOT),
                           "out_of_range")
    check("set_param 超上界 → out_of_range", ok, msg)
    apply_ops(pr, [{"op": "set_param", "clip_id": c.id, "path": "brightness", "value": 12}], root=ROOT)
    check("set_param 数值生效", pr.find_clip(c.id).brightness == 12.0, pr.find_clip(c.id).brightness)
    apply_ops(pr, [{"op": "set_param", "clip_id": c.id, "path": "scale",
                    "keys": [{"frame": 0, "value": 1.0}, {"frame": 10, "value": 1.5}],
                    "ease": "inout"}], root=ROOT)
    cl = pr.find_clip(c.id)
    check("set_param keys 打关键帧",
          cl.kf.get("scale") == [[0, 1.0], [10, 1.5]] and cl.kf_ease == "inout",
          (cl.kf, cl.kf_ease))
    ok, msg = expect_error(lambda: apply_ops(pr, [{"op": "set_param", "clip_id": c.id,
                                                   "path": "scale",
                                                   "keys": [{"frame": 9999, "value": 1.0}]}],
                                             root=ROOT), "out_of_range")
    check("关键帧帧号越界 → out_of_range", ok, msg)

    # fx
    apply_ops(pr, [{"op": "fx", "clip_id": c.id, "stack": ["锐化", "vignette"]}], root=ROOT)
    cl = pr.find_clip(c.id)
    check("fx 用中文名也能进栈", cl.fx_stack == ["sharpen", "vignette"], cl.fx_stack)
    apply_ops(pr, [{"op": "fx", "clip_id": c.id, "remove": "暗角"}], root=ROOT)
    check("fx remove 生效", pr.find_clip(c.id).fx_stack == ["sharpen"],
          pr.find_clip(c.id).fx_stack)
    ok, msg = expect_error(lambda: apply_ops(pr, [{"op": "fx", "clip_id": c.id,
                                                   "add": "没有这个特效"}], root=ROOT),
                           "unsupported")
    check("fx 不认识 → unsupported", ok, msg)
    apply_ops(pr, [{"op": "fx", "clip_id": c.id, "stack": []}], root=ROOT)
    check("fx 清空后 fx 字段也空",
          pr.find_clip(c.id).fx == "" and pr.find_clip(c.id).fx_stack == [],
          (pr.find_clip(c.id).fx, pr.find_clip(c.id).fx_stack))

    # split / move / remove
    pr = fresh()
    c, t = find_video_clip(pr)
    n0 = len(pr.all_clips())
    r = apply_ops(pr, [{"op": "split", "clip_id": c.id, "at": c.start + 10}], root=ROOT)
    check("split 新增一段", len(pr.all_clips()) == n0 + 1, len(pr.all_clips()))
    check("split 前段缩短", pr.find_clip(c.id).dur == 10, pr.find_clip(c.id).dur)
    new_id = r["clips_created"][0]["clip_id"]
    check("split 后半段 src_in 顺移",
          pr.find_clip(new_id).src_in == c.src_in + 10, pr.find_clip(new_id).src_in)
    ok, msg = expect_error(lambda: apply_ops(pr, [{"op": "split", "clip_id": c.id,
                                                   "at": c.start}], root=ROOT), "out_of_range")
    check("split 切点在片段边界 → out_of_range", ok, msg)

    pr = fresh()
    c, t = find_video_clip(pr)
    others = [x for x in t.clips if x.id != c.id]
    if others:
        nxt = sorted(others, key=lambda x: x.start)[0]
        ok, msg = expect_error(lambda: apply_ops(pr, [{"op": "move", "clip_id": c.id,
                                                       "start": nxt.start}], root=ROOT),
                               "validation_failed")
        check("move 压到别的片段上 → 拒绝", ok, msg)
    free = pr.duration + 50
    r = apply_ops(pr, [{"op": "move", "clip_id": c.id, "start": free}], root=ROOT)
    check("move 改起点（挪到片尾之后）", pr.find_clip(c.id).start == free, pr.find_clip(c.id).start)

    pr = fresh()
    c, t = find_video_clip(pr)
    n0 = len(pr.all_clips())
    apply_ops(pr, [{"op": "remove_clip", "clip_id": c.id}], root=ROOT)
    check("remove_clip 删掉一段", len(pr.all_clips()) == n0 - 1, len(pr.all_clips()))


def test_insert():
    print("\n[2] insert_media")
    media = sample_media()
    check("样例素材存在（ffprobe 要真读）", media is not None, media)
    if media is None:
        return
    pr = fresh()
    r = apply_ops(pr, [{"op": "insert_media", "path": str(media), "at": 500,
                        "dur": 25}], root=ROOT)
    cid = r["clips_created"][0]["clip_id"]
    c = pr.find_clip(cid)
    check("insert 进 V1 且带源路径", c is not None and c.src.endswith(media.name),
          (c.track if c else None, c.src if c else None))
    check("insert 默认起 500、时长 25 帧", (c.start, c.dur) == (500, 25), (c.start, c.dur))
    ok, msg = expect_error(lambda: apply_ops(pr, [{"op": "insert_media", "path": str(media),
                                                   "at": 500, "dur": 25}], root=ROOT),
                           "validation_failed")
    check("同一位置重复 insert → 拒绝（要传 ripple）", ok, msg)
    r = apply_ops(pr, [{"op": "insert_media", "path": str(media), "at": 500, "dur": 25,
                        "ripple": 1}], root=ROOT)
    check("ripple=1 时顶开原片段", pr.find_clip(cid).start == 525, pr.find_clip(cid).start)
    ok, msg = expect_error(lambda: apply_ops(pr, [{"op": "insert_media",
                                                   "path": str(ROOT / "no_such_file.mp4")}],
                                             root=ROOT), "not_found")
    check("素材不存在 → not_found", ok, msg)
    outside = Path("C:/Windows/notepad.exe")
    ok, msg = expect_error(lambda: apply_ops(pr, [{"op": "insert_media", "path": str(outside)}],
                                             root=ROOT), "unsupported")
    check("白名单外路径 → unsupported", ok, msg)
    ok, msg = expect_error(lambda: apply_ops(pr, [{"op": "insert_media", "path": str(media),
                                                   "track": "T1", "dur": 5}], root=ROOT),
                           "validation_failed")
    check("视频塞进字幕轨 → 拒绝", ok, msg)

    # 音频进 A1
    aud = None
    for d in (ROOT / "assets" / "samples",):
        if d.exists():
            for f in d.glob("*.m4a"):
                aud = f
                break
            for f in d.glob("*.mp3"):
                aud = aud or f
            for f in d.glob("*.wav"):
                aud = aud or f
    if aud is not None:
        r = apply_ops(pr, [{"op": "insert_media", "path": str(aud), "at": 0, "dur": 50,
                            "ripple": 1}], root=ROOT)
        cid = r["clips_created"][0]["clip_id"]
        check("音频进 A1", pr.find_clip(cid).track == "A1", pr.find_clip(cid).track)


def test_transaction():
    print("\n[3] 事务 / dry_run")
    pr = fresh()
    c, t = find_video_clip(pr)
    sig = dur_signature(pr)
    bad = [{"op": "trim", "clip_id": c.id, "end": c.start + 20},
           {"op": "trim", "clip_id": 99999, "end": 10}]
    ok, msg = expect_error(lambda: apply_ops(pr, bad, root=ROOT), "not_found")
    check("第 2 条不过 → 整批拒绝", ok, msg)
    check("第 2 条不过 → 工程零改动", dur_signature(pr) == sig,
          (sig[:2], dur_signature(pr)[:2]))

    sig = dur_signature(pr)
    r = apply_ops(pr, [{"op": "trim", "clip_id": c.id, "end": c.start + 20}], dry_run=True, root=ROOT)
    check("dry_run 报告 applied", r["applied"] == 1 and r["dry_run"] is True and r["committed"] is False, r["dry_run"])
    check("dry_run 不动工程", dur_signature(pr) == sig)
    check("dry_run 也给出 after 时长", "after" in r["duration"] and r["duration"]["after"] <= 215,
          r["duration"])

    # 一条 op 里多个字段只改一半也要么全改：先设合法再设非法
    before = (c.start, c.dur)
    ok, msg = expect_error(lambda: apply_ops(pr, [{"op": "set_attr", "clip_id": c.id,
                                                   "attrs": {"opacity": 0.2, "blend": "乱写"}}],
                                             root=ROOT), "unsupported")
    check("set_attr 中途失败不留半成品", ok and pr.find_clip(c.id).opacity != 0.2,
          pr.find_clip(c.id).opacity)
    check("工程几何仍未动", (pr.find_clip(c.id).start, pr.find_clip(c.id).dur) == before)


# ---------------------------------------------------------------- HTTP 层
def http(method, path, body=None, token="t0k", port=0, raw=False):
    url = f"http://127.0.0.1:{port}{path}"
    data = None
    if body is not None:
        data = body if isinstance(body, bytes) else json.dumps(body).encode("utf-8")
    req = urllib.request.Request(url, data=data, method=method)
    if token:
        req.add_header("X-PigCut-Token", token)
    req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            payload = resp.read()
            code = resp.status
    except urllib.error.HTTPError as e:
        payload = e.read()
        code = e.code
    if raw:
        return code, payload
    try:
        return code, json.loads(payload.decode("utf-8"))
    except Exception:                       # noqa: BLE001
        return code, {"_raw": payload[:200]}


def test_http():
    print("\n[4] HTTP 层")
    from PySide6.QtCore import QCoreApplication
    app = QCoreApplication.instance() or QCoreApplication(sys.argv[:1])

    from app.api.server import serve
    TMP.mkdir(parents=True, exist_ok=True)
    proj = TMP / "api_case.otio"
    shutil.copy2(SRC, proj)
    for old in TMP.glob("api_case.bak.*.otio"):
        old.unlink()
    httpd = serve(ROOT, proj, port=0, token="t0k")
    port = httpd.api_info["port"]
    check("服务起来了（端口写进 api.json）",
          (ROOT / "runtime" / "cache" / "api.json").exists() and port > 0, port)
    try:
        code, r = http("GET", "/v1/version", token="", port=port)
        check("version 免令牌可读", code == 200 and r.get("api") == 1 and r.get("engine", "").startswith("v0."),
              (code, r))
        code, r = http("GET", "/v1/state", token="", port=port)
        check("缺令牌 → 401 bad_token", code == 401 and r["error"]["code"] == "bad_token", (code, r))
        code, r = http("GET", "/v1/state", token="wrong", port=port)
        check("错令牌 → 401", code == 401, (code, r))
        code, r = http("GET", "/v1/state", port=port)
        check("state 返回 5 轨 / 4 段",
              code == 200 and r["counts"]["tracks"] == 5 and r["counts"]["clips"] == 4,
              (code, r.get("counts")))
        code, r = http("GET", "/v1/state?full=1&limit=2", port=port)
        check("limit 分页 + truncated",
              code == 200 and r["truncated"] is True and r["next_cursor"] == 2,
              (code, r.get("truncated"), r.get("next_cursor")))
        cid = r["tracks"][0]["clips"][0]["id"]
        code, r = http("GET", f"/v1/clip/{cid}", port=port)
        check("clip 全字段可读（含 kf / fx_stack）",
              code == 200 and "kf" in r["clip"] and "fx_stack" in r["clip"], code)
        code, r = http("GET", "/v1/clip/99999", port=port)
        check("不存在的片段 → 404 not_found",
              code == 404 and r["error"]["code"] == "not_found", (code, r))
        code, r = http("GET", "/v1/media", port=port)
        check("media 列表可读", code == 200 and "items" in r, (code, list(r)[:3]))

        # 写：先 dry_run 再真写
        ops = [{"op": "set_param", "clip_id": cid, "path": "brightness", "value": 7},
               {"op": "trim", "clip_id": cid, "end": 30}]
        code, r = http("POST", "/v1/ops", {"request_id": "r-1", "dry_run": True, "ops": ops},
                       port=port)
        check("HTTP dry_run 200 且 applied=2", code == 200 and r["applied"] == 2, (code, r.get("error")))
        code, r2 = http("POST", "/v1/ops", {"request_id": "r-1", "dry_run": True, "ops": ops},
                        port=port)
        check("同一 request_id 重发回同一结果（幂等）", code == 200 and r2 == r, code)
        code, r = http("POST", "/v1/ops",
                       {"request_id": "r-2", "ops": ops[:1]},
                       port=port)
        check("真写 200 且已提交", code == 200 and r["committed"] is True, (code, r.get("error")))
        check("写盘后生成 .bak",
              bool(list(TMP.glob("api_case.bak.*.otio"))), list(TMP.glob("*.otio")))
        back = otio.load(proj)
        check("写盘内容真的变了", back.find_clip(cid).brightness == 7.0,
              back.find_clip(cid).brightness)

        code, r = http("POST", "/v1/ops", {"ops": [{"op": "trim", "clip_id": 99999}]}, port=port)
        check("HTTP 片段不存在 → 404 带 op_index（契约 not_found=404）",
              code == 404 and r["error"]["code"] == "not_found"
              and r["error"]["detail"].get("op_index") == 0, (code, r.get("error")))
        code, r = http("POST", "/v1/ops",
                       {"ops": [{"op": "set_param", "clip_id": cid,
                                 "path": "brightness", "value": 999}]}, port=port)
        check("HTTP 越界 → 422 out_of_range",
              code == 422 and r["error"]["code"] == "out_of_range", (code, r.get("error")))
        code, r = http("POST", "/v1/ops", b"{not json", port=port)
        check("坏 JSON → 400 bad_request",
              code == 400 and r["error"]["code"] == "bad_request", (code, r))
        code, r = http("GET", "/v1/nope", port=port)
        check("未知路由 → 404", code == 404, (code, r))

        # 渲染
        code, r = http("POST", "/v1/render", {"job": "no_such_codec"}, port=port)
        check("不认识的编码档 → 422", code == 422 and r["error"]["code"] == "unsupported", (code, r))
        code, r = http("POST", "/v1/render", {"span": [10, 10]}, port=port)
        check("空 span → 422 out_of_range", code == 422 and r["error"]["code"] == "out_of_range",
              (code, r))
        code, r = http("POST", "/v1/render",
                       {"job": "h264", "span": [0, 3], "canvas": [320, 180],
                        "burn_sub": False, "audio_on": False, "name": "_api_v1_probe"},
                       port=port)
        check("render 排队 → 202 + job_id", code == 202 and r.get("job_id"), (code, r))
        jid = r.get("job_id") if isinstance(r, dict) else None
        status = ""
        deadline = time.time() + 120
        job = {}
        while jid and time.time() < deadline:
            code, job = http("GET", f"/v1/job/{jid}", port=port)
            status = job.get("status", "")
            if status in ("done", "failed", "cancelled"):
                break
            time.sleep(0.5)
        check("render 跑到 done", status == "done", (status, job.get("log_tail", "")[-400:]))
        out = Path(job.get("out_path") or "")
        check("成片文件落地且非空", out.exists() and out.stat().st_size > 1000,
              (str(out), out.stat().st_size if out.exists() else 0))
        code, r = http("GET", "/v1/job/nope", port=port)
        check("不存在的 job → 404", code == 404, (code, r))
    finally:
        httpd.shutdown()
        # 这个 api.json 指向的是刚关掉的测试服务，留着会把后面的客户端带沟里
        info = ROOT / "runtime" / "cache" / "api.json"
        try:
            info.unlink()
        except OSError:
            pass

    # 静态约束：接口层不能把主窗拖进无界面进程
    bad = []
    for f in (ROOT / "app" / "api").glob("*.py"):
        txt = f.read_text(encoding="utf-8")
        if "app.ui" in txt or "from ..ui" in txt or "from app.ui" in txt:
            bad.append(f.name)
    check("接口层不 import app.ui.*", not bad, bad)

    # --run-plan 端到端（无界面入口真的能跑）
    plan = TMP / "plan.json"
    plan.write_text(json.dumps({
        "project": str(proj), "dry_run": True,
        "ops": [{"op": "set_param", "clip_id": cid, "path": "contrast", "value": 1.2}],
    }, ensure_ascii=False), encoding="utf-8")
    import subprocess
    env = dict(**__import__("os").environ)
    env["PYTHONPATH"] = str(ROOT)
    cp = subprocess.run([sys.executable, "-m", "app.main", "--run-plan", str(plan)],
                        cwd=str(ROOT), capture_output=True, text=True,
                        encoding="utf-8", errors="replace",
                        timeout=120, env=env)
    ok = cp.returncode == 0 and '"applied": 1' in cp.stdout
    check("--run-plan 干跑返回 0 且回 applied=1", ok,
          (cp.returncode, (cp.stdout or cp.stderr)[-300:]))


def main() -> int:
    if not SRC.exists():
        print(f"缺工程：{SRC}")
        return 2
    test_ops()
    test_insert()
    test_transaction()
    test_http()
    print(f"\n结果：{PASS} 通过 / {FAIL} 失败")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())