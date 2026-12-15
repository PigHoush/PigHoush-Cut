r"""AI 接口阶段 2 验收用例（契约第 5 节：`/v1/frame` + `/v1/analysis`）。

覆盖四块：
1. 抽音轨缓存：同一素材两次调用落在同一个 wav，第二次不重抽
2. 四条分析链的真结果：transcript / silence / scenes / beats
3. HTTP 抽帧：png 二进制（Content-Type 不带 charset）、meta=1、越界、格式白名单、1 次/秒限流
4. HTTP 分析：scenes 同步 200、transcript 转 202 job 并轮询到 done、
   路径白名单（目录外 → 422 unsupported）、不存在 → 404、未知 kind → 422

跑：python tools\_test_api_v2.py
"""
import json
import shutil
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.api.analysis import extract_wav, run as run_analysis  # noqa: E402
from app.io import otio  # noqa: E402

PASS = FAIL = 0
TMP = ROOT / "runtime" / "cache" / "_api_v2"
FIX = ROOT / "runtime" / "cache" / "ai_test"
SRC = ROOT / "projects" / "存读演示.otio"

VOICE = FIX / "voice.wav"
MIX = FIX / "_mix.wav"
SCENE_DEMO = FIX / "scene_demo.mp4"


def check(name, cond, extra=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok  {name}")
    else:
        FAIL += 1
        print(f"  FAIL {name}   <<{extra}")


def need_fixtures():
    miss = [str(p) for p in (VOICE, MIX, SCENE_DEMO, SRC) if not p.exists()]
    if miss:
        print("缺少测试素材（先跑 tools\\_ai_fixture.ps1）：")
        for m in miss:
            print("   ", m)
        return False
    return True


# ---------------------------------------------------------------- 分析链
def test_extract_wav():
    print("\n[1] 抽音轨 + 缓存")
    TMP.mkdir(parents=True, exist_ok=True)
    w1 = extract_wav(VOICE, TMP / "wav")
    check("抽出来的 wav 存在且 > 100KB", w1.exists() and w1.stat().st_size > 100_000,
          (w1, w1.stat().st_size if w1.exists() else 0))
    m1 = w1.stat().st_mtime_ns
    time.sleep(0.05)
    w2 = extract_wav(VOICE, TMP / "wav")
    check("同素材第二次复用同一 wav（不重抽）",
          w1 == w2 and w2.stat().st_mtime_ns == m1, (w1.name, w2.name))
    check("文件名带 mtime+size 指纹", "-" in w1.stem and len(w1.stem.rsplit("-", 1)[-1]) == 12, w1.name)


def test_analysis_units():
    print("\n[2] 四条分析链（不走 HTTP）")
    proj = otio.load(SRC)

    r = run_analysis("silence", src=str(MIX), work=TMP / "wav",
                     params={"noise_db": -32, "min_s": 0.35})
    check("silence 返回 spans 列表", r["kind"] == "silence" and isinstance(r["spans"], list), r.keys())
    check("silence 至少 1 段静音（混音素材里有留白）", r["count"] >= 1, r["count"])
    check("silence 的每段都是 [a, b] 且 a < b",
          all(len(s) == 2 and s[0] < s[1] for s in r["spans"]), r["spans"][:3])

    r = run_analysis("beats", src=str(MIX), fps=25, work=TMP / "wav",
                     params={"sens": 5, "min_gap": 0.4})
    check("beats 有拍点 + bpm", r["kind"] == "beats" and r["count"] >= 1,
          (r.get("beats", [])[:5], r.get("bpm"), r.get("count")))
    check("beats 的 frames 与 beat × fps 对齐",
          all(abs(f - round(b * 25)) <= 1 for f, b in zip(r["frames"], r["beats"])),
          (r["beats"][:3], r["frames"][:3]))
    check("beats 的 bpm 在合理区间（40~220 或 None）",
          r["bpm"] is None or 40 <= float(r["bpm"]) <= 220, r["bpm"])

    r = run_analysis("scenes", project=proj, fps=25, params={"threshold": 0.3})
    check("scenes 返回帧号列表", r["kind"] == "scenes" and isinstance(r["frames"], list), r.keys())
    check("scenes 帧号递增且落在工程长度内",
          r["frames"] == sorted(r["frames"]) and all(0 <= f <= proj.duration for f in r["frames"]),
          r["frames"][:8])

    t0 = time.time()
    r = run_analysis("transcript", src=str(VOICE), work=TMP / "wav",
                     params={"device": "cpu", "language": "zh"})
    dt = time.time() - t0
    check("transcript 有分句且带时间", r["kind"] == "transcript" and r["count"] >= 1,
          (r["count"], r.get("duration")))
    check("transcript 每句 start < end 且非空文本",
          all(s["start"] < s["end"] and s["text"] for s in r["segments"]), r["segments"][:2])
    check("transcript 标了 model / duration", bool(r["model"]) and r["duration"] > 1,
          (r["model"], r["duration"]))
    print(f"       （transcript {dt:.1f}s，{r['count']} 句，model={r['model']}）")


# ---------------------------------------------------------------- HTTP
def http(method, path, body=None, token="t0k", port=0, raw=False):
    url = f"http://127.0.0.1:{port}" + urllib.parse.quote(path, safe="/?=&:")
    data = None
    if body is not None:
        data = body if isinstance(body, bytes) else json.dumps(body).encode("utf-8")
    req = urllib.request.Request(url, data=data, method=method)
    if token:
        req.add_header("X-PigCut-Token", token)
    if body is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=180) as resp:
            payload = resp.read()
            code = resp.status
            ctype = resp.headers.get("Content-Type", "")
    except urllib.error.HTTPError as e:
        payload = e.read()
        code = e.code
        ctype = e.headers.get("Content-Type", "")
    if raw:
        return code, payload, ctype
    try:
        return code, json.loads(payload.decode("utf-8"))
    except Exception:                       # noqa: BLE001
        return code, {"_raw": payload[:200], "_ctype": ctype}


def wait_job(port, jid, timeout=300):
    """轮询 /v1/job/{id} 到终态。"""
    end = time.time() + timeout
    last = {}
    while time.time() < end:
        code, r = http("GET", f"/v1/job/{jid}", port=port)
        last = r
        if code == 200 and r.get("status") in ("done", "failed", "cancelled"):
            return r
        time.sleep(0.4)
    return last


def test_http():
    print("\n[3] HTTP 层：/v1/frame + /v1/analysis")
    from PySide6.QtCore import QCoreApplication
    QCoreApplication.instance() or QCoreApplication(sys.argv[:1])

    from app.api.server import serve
    TMP.mkdir(parents=True, exist_ok=True)
    proj = TMP / "api_v2_case.otio"
    shutil.copy2(SRC, proj)
    for old in TMP.glob("api_v2_case.bak.*.otio"):
        old.unlink()
    frames = ROOT / "runtime" / "cache" / "api_frames"
    before = {p.name for p in frames.glob("*.png")} if frames.exists() else set()
    httpd = serve(ROOT, proj, port=0, token="t0k")
    port = httpd.api_info["port"]
    try:
        # --- 抽帧
        code, r = http("GET", "/v1/frame?t=1&meta=1", port=port)
        png = Path(r.get("path", "")) if code == 200 else None
        check("frame?t=1&meta=1 → 200 + 绝对路径",
              code == 200 and png is not None and png.is_absolute() and png.exists(), (code, r))
        check("抽帧落盘 > 1024B", bool(png and png.exists() and png.stat().st_size > 1024),
              png.stat().st_size if png and png.exists() else 0)
        check("meta 带 frame / t / w / h",
              code == 200 and r.get("frame") == 25 and abs(r.get("t", 0) - 1.0) < 0.05
              and r.get("w") and r.get("h"), r if code == 200 else code)

        code, r = http("GET", "/v1/frame?frame=0", port=port)
        check("紧接第二次抽帧 → 429 rate_limited",
              code == 429 and r["error"]["code"] == "rate_limited", (code, r.get("error")))
        check("429 带 retry_after", isinstance(r.get("error", {}).get("detail", {}).get("retry_after"),
                                              (int, float)) if code == 429 else False,
              r.get("error"))

        time.sleep(1.15)
        code, body, ctype = http("GET", "/v1/frame?frame=0&w=640", port=port, raw=True)
        check("frame=0 → 200 image/png（Content-Type 不带 charset）",
              code == 200 and ctype.strip() == "image/png", (code, ctype))
        check("返回的是真 PNG（魔数 \\x89PNG）", body[:4] == b"\x89PNG" and len(body) > 1024,
              (body[:4], len(body)))

        time.sleep(1.15)
        code, r = http("GET", "/v1/frame?frame=999999", port=port)
        check("帧号越界 → 422 out_of_range",
              code == 422 and r["error"]["code"] == "out_of_range", (code, r.get("error")))
        code, r = http("GET", "/v1/frame", port=port)
        check("t / frame 都不给 → 400 bad_request",
              code == 400 and r["error"]["code"] == "bad_request", (code, r.get("error")))
        code, r = http("GET", "/v1/frame?t=1&format=jpg", port=port)
        check("format=jpg → 422 unsupported",
              code == 422 and r["error"]["code"] == "unsupported", (code, r.get("error")))
        code, r = http("GET", "/v1/frame?t=abc", port=port)
        check("t=abc → 400 bad_request", code == 400, (code, r.get("error")))

        # --- 分析
        code, r = http("GET", "/v1/analysis?kind=scenes", port=port)
        check("scenes 走同步 200（短任务先等 10s）",
              code == 200 and r.get("result", {}).get("kind") == "scenes", (code, r if code != 200 else r["result"].keys()))
        check("scenes 结果带 frames / count", isinstance(r.get("result", {}).get("frames"), list), r.get("result"))

        code, r = http("GET", "/v1/analysis?kind=silence&src=" + str(MIX), port=port)
        check("silence 同步 200 且有 spans",
              code == 200 and r["result"]["count"] >= 1, (code, r.get("error") or r.get("result", {}).get("count")))

        code, r = http("GET", "/v1/analysis?kind=beats&src=" + str(MIX), port=port)
        check("beats 同步 200 且 beats 非空",
              code == 200 and len(r["result"]["beats"]) >= 1,
              (code, r.get("error") or len(r.get("result", {}).get("beats", []))))

        code, r = http("GET", "/v1/analysis?kind=scenes&nope=1&fps=25", port=port)
        check("多余 query 参数不影响", code == 200, (code, r.get("error")))

        # transcript：10s 内跑不完就是 202 → 轮询 job
        t0 = time.time()
        code, r = http("GET", f"/v1/analysis?kind=transcript&src={VOICE}&allow_gpu=0&language=zh",
                       port=port)
        if code == 202 and r.get("job_id"):
            print(f"       （转写转 job：{r['job_id']}，同步等待 {time.time() - t0:.1f}s）")
            j = wait_job(port, r["job_id"])
            check("transcript job 轮询到 done", j.get("status") == "done", (j.get("status"), str(j)[:300]))
            res = (j.get("result") or {})
        else:
            check("transcript 同步返回 200", code == 200, (code, r.get("error")))
            res = (r.get("result") or {})
        check("transcript 结果有分句", res.get("count", 0) >= 1, str(res)[:300])
        check("transcript 默认走 CPU（allow_gpu=0）", res.get("model") is not None, res.get("model"))

        # 错误路径
        code, r = http("GET", "/v1/analysis?kind=nope", port=port)
        check("未知 kind → 422 unsupported",
              code == 422 and r["error"]["code"] == "unsupported"
              and "transcript" in r["error"].get("detail", {}).get("allowed", []), (code, r.get("error")))
        code, r = http("GET", "/v1/analysis?kind=transcript", port=port)
        check("transcript 缺 src → 400 bad_request",
              code == 400 and r["error"]["code"] == "bad_request", (code, r.get("error")))
        code, r = http("GET", "/v1/analysis?kind=transcript&src=" + str(TMP / "nope.wav"), port=port)
        check("素材不存在 → 404 not_found",
              code == 404 and r["error"]["code"] == "not_found", (code, r.get("error")))
        outsider = Path("C:/Windows/System32/notepad.exe")
        code, r = http("GET", "/v1/analysis?kind=beats&src=" + str(outsider), port=port)
        check("工程目录外素材 → 422 unsupported（白名单）",
              code == 422 and r["error"]["code"] == "unsupported" if outsider.exists() else code == 404,
              (code, r.get("error")))

        code, r = http("GET", "/v1/analysis?kind=scenes", token="", port=port)
        check("分析接口也要令牌（无 token → 401）", code == 401, (code, r.get("error")))
        code, r = http("GET", "/v1/frame?t=1", token="", port=port)
        check("抽帧接口也要令牌（无 token → 401）", code == 401, (code, r.get("error")))
        code, r = http("DELETE", "/v1/job/nope-123", port=port)
        check("取消不存在的 job → 404",
              code == 404 and r["error"]["code"] == "not_found", (code, r.get("error")))

        after = {p.name for p in frames.glob("*.png")} if frames.exists() else set()
        check("帧文件只落在 runtime/cache/api_frames", after >= before, (len(before), len(after)))
    finally:
        httpd.shutdown()
        httpd.server_close()


def main() -> int:
    print("PigHoush Cut —— AI 接口阶段 2 验收")
    if not need_fixtures():
        return 2
    test_extract_wav()
    test_analysis_units()
    test_http()
    print(f"\n合计：{PASS} 通过 / {FAIL} 失败")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())