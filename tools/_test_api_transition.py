r"""v0.8.53 两条新 op 验收：`transition`（真叠化）与 `add_track`（加轨）。

为什么要有这两条：
- v0.8.52 之前 agent 只能用 `set_attr` 写 `xfade` 字段。字段写得进去，但没有
  「下一段提前入画」这个动作，成片是**淡到黑再淡起**（实测逐帧量过：99 帧=A，
  103~111 帧两边都不像，中间是暗的）。界面上的转场走 `plan_transition()`，
  它会让两段真重叠 —— 这条 op 就是把界面那条路开给 agent。
- 没有加轨 op 就只能待在 V1/A1，做不了叠轨画中画，也就绕不过上面那条。

判据全部是**可量的**：
1. 干跑 diff 里能看到 `xfade_dur` 0→12、下一段 `start` 25→13、总长 50→38
2. 真渲一版：纯红段 + 纯蓝段 + 12 帧溶解 → 溶解中点那一帧必须**同时有红和蓝**
   （纯暗场的话中间帧是黑的，两边都低）
3. 清转场（dur=0）能把起点和总长原样还原
4. 各种非法输入按契约回 4xx，且工程零改动

只渲 640×360、38 帧，软编，不碰 GPU。
跑：python tools\_test_api_transition.py
"""
import json
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.io import otio  # noqa: E402

PASS = FAIL = 0
PORT = 0                     # serve() 起在随机端口，main 里回填
TMP = ROOT / "runtime" / "cache" / "_api_transition"
OUT = TMP / "out"
FFMPEG = ROOT / "runtime" / "ffmpeg" / "bin" / "ffmpeg.exe"
if not FFMPEG.exists():
    FFMPEG = Path(r"C:\Users\Lemonkalily\Tools\ffmpeg-9.0.2\bin\ffmpeg.exe")


def check(name, cond, extra=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok  {name}")
    else:
        FAIL += 1
        print(f"  FAIL {name}   <<{extra}")


def http(method, path, body=None, token="t0k", port=None):
    port = port or PORT          # 服务起在随机端口上，set_port() 之后统一走它
    url = f"http://127.0.0.1:{port}{path}"
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("X-PigCut-Token", token)
    req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            payload, code = resp.read(), resp.status
    except urllib.error.HTTPError as e:
        payload, code = e.read(), e.code
    try:
        return code, json.loads(payload.decode("utf-8"))
    except Exception:                       # noqa: BLE001
        return code, {"_raw": payload[:200].decode("utf-8", "replace")}


def make_solid(path: Path, color: str, secs: float = 2.0):
    """造一段纯色素材：溶解中点该是两色混合，比用测试图好判。"""
    subprocess.run([str(FFMPEG), "-y", "-v", "error",
                    "-f", "lavfi", "-i", f"color=c={color}:s=640x360:r=25:d={secs}",
                    "-pix_fmt", "yuv420p", "-c:v", "libx264", "-preset", "ultrafast",
                    str(path)], check=True)


def frame_rgb(video: Path, n: int, tag: str) -> tuple:
    png = TMP / f"f_{tag}.png"
    subprocess.run([str(FFMPEG), "-y", "-v", "error", "-i", str(video),
                    "-vf", f"select='eq(n\\,{n})'", "-frames:v", "1", str(png)],
                   check=True)
    from PIL import Image
    import numpy as np
    im = Image.open(png).convert("RGB")
    w, h = im.size
    # 取中心 40×40 平均，避开边缘任何压缩脏边
    box = (w // 2 - 20, h // 2 - 20, w // 2 + 20, h // 2 + 20)
    px = np.asarray(im.crop(box), dtype=np.float32).reshape(-1, 3)
    return tuple(float(v) for v in px.mean(axis=0))


def wait_job(port, jid, timeout=180.0):
    end = time.time() + timeout
    job = {}
    while time.time() < end:
        code, job = http("GET", f"/v1/job/{jid}", port=port)
        if job.get("status") in ("done", "failed", "cancelled", "error"):
            return job
        time.sleep(0.2)
    return job


def main() -> int:
    global PORT
    from PySide6.QtCore import QCoreApplication
    app = QCoreApplication.instance() or QCoreApplication(sys.argv[:1])
    _ = app
    from app.api.server import serve
    from app.model.project import Project, Track

    if TMP.exists():
        shutil.rmtree(TMP, ignore_errors=True)
    TMP.mkdir(parents=True, exist_ok=True)
    OUT.mkdir(parents=True, exist_ok=True)
    red, blue = TMP / "red.mp4", TMP / "blue.mp4"
    make_solid(red, "red")
    make_solid(blue, "blue")

    proj = TMP / "transition_case.otio"
    p = Project(name="转场用例", fps=25, canvas_w=640, canvas_h=360)
    p.tracks = [Track(kind="video", name="主视频", tag="V1"),
                Track(kind="voice", name="人声", tag="A1"),
                Track(kind="caption", name="字幕", tag="T1")]
    otio.save(p, proj)

    httpd = serve(ROOT, proj, port=0, token="t0k")
    port = PORT = httpd.api_info["port"]
    try:
        code, st = http("GET", "/v1/state", port=port)
        check("空工程读回 3 条轨道", [t["tag"] for t in st["tracks"]] == ["V1", "A1", "T1"],
              [t["tag"] for t in st["tracks"]])

        # ---- [1] add_track
        print("\n[1] add_track")
        code, r = http("POST", "/v1/ops", {"ops": [
            {"op": "add_track", "kind": "overlay", "name": "画中画"}], "dry_run": True},
            port=port)
        check("加轨干跑 200 + 回执", code == 200 and r["tracks_created"]
              and r["tracks_created"][0]["tag"] == "V2", (code, r.get("tracks_created")))
        check("干跑不落盘", [t["tag"] for t in
                          http("GET", "/v1/state", port=port)[1]["tracks"]] == ["V1", "A1", "T1"])

        code, r = http("POST", "/v1/ops",
                       {"ops": [{"op": "add_track", "kind": "overlay", "name": "画中画"}]},
                       port=port)
        check("加轨真写 200", code == 200 and r.get("committed"), (code, r.get("error")))
        tags = [t["tag"] for t in http("GET", "/v1/state", port=port)[1]["tracks"]]
        check("V2 插到 V1 之前（画中画在主视频上层）",
              tags.index("V2") < tags.index("V1"), tags)

        code, r = http("POST", "/v1/ops", {"ops": [
            {"op": "insert_media", "path": str(red), "at": 0, "dur": 25,
             "track": "V2", "name": "画中画红"}], "dry_run": True}, port=port)
        check("新轨能插片段（kind 匹配 overlay）", code == 200, (code, r.get("error")))

        code, r = http("POST", "/v1/ops", {"ops": [
            {"op": "add_track", "kind": "overlay", "tag": "V2"}]})
        check("重复 tag 被挡", code == 422, (code, r.get("error", {}).get("code")))
        code, r = http("POST", "/v1/ops", {"ops": [
            {"op": "add_track", "kind": "adjust"}]})
        check("adjust 轨被挡（要同时铺片段）", code == 422, (code, r.get("error", {}).get("code")))
        code, r = http("POST", "/v1/ops", {"ops": [
            {"op": "add_track", "kind": "hologram"}]})
        check("未知 kind 被挡", code == 422, (code, r.get("error", {}).get("code")))

        # ---- [2] 铺两段纯色
        print("\n[2] 铺红蓝两段")
        code, r = http("POST", "/v1/ops", {"ops": [
            {"op": "insert_media", "path": str(red), "at": 0, "dur": 25,
             "track": "V1", "name": "红"},
            {"op": "insert_media", "path": str(blue), "at": 25, "dur": 25,
             "track": "V1", "name": "蓝"}]}, port=port)
        check("两段插入 200", code == 200 and r["duration"]["after"] == 50,
              r.get("duration"))
        ids = {c["name"]: c["id"] for t in r["state"]["tracks"] for c in t["clips"]}
        a_id, b_id = ids.get("红"), ids.get("蓝")
        check("拿到两段 id", a_id and b_id, ids)

        # ---- [3] transition 干跑
        print("\n[3] transition 干跑")
        code, r = http("POST", "/v1/ops", {"ops": [
            {"op": "transition", "clip_id": a_id, "kind": "dissolve", "dur": 12}],
            "dry_run": True}, port=port)
        check("干跑 200", code == 200, (code, r.get("error")))
        ch = {c["id"]: c["fields"] for c in r["changes"]["changed"]}
        check("红段 xfade_dur 0→12", ch.get(a_id, {}).get("xfade_dur") == [0, 12], ch.get(a_id))
        check("蓝段 start 25→13", ch.get(b_id, {}).get("start") == [25, 13], ch.get(b_id))
        check("总长 50→38（真的重叠了 12 帧）", r["duration"] == {"before": 50, "after": 38},
              r["duration"])
        check("回执带 transitions", r["transitions"] and r["transitions"][0]["shift"] == 12,
              r.get("transitions"))
        check("warnings 说明有段落前移", any("前移" in w["message"] for w in r["warnings"]),
              r["warnings"])
        check("干跑没写盘（总长还是 50）",
              http("GET", "/v1/state", port=port)[1]["project"]["duration"] == 50)

        # ---- [4] transition 真写
        print("\n[4] transition 真写")
        code, r = http("POST", "/v1/ops", {"ops": [
            {"op": "transition", "clip_id": a_id, "kind": "dissolve", "dur": 12}]}, port=port)
        check("真写 200", code == 200 and r.get("committed"), (code, r.get("error")))
        st = http("GET", "/v1/state", port=port)[1]
        clips = {c["id"]: c for t in st["tracks"] for c in t["clips"]}
        check("红段 xfade=dissolve / 12", (clips[a_id]["xfade"], clips[a_id]["xfade_dur"])
              == ("dissolve", 12), clips[a_id])
        check("蓝段已前移到 13", clips[b_id]["start"] == 13, clips[b_id]["start"])
        check("工程总长 38", st["project"]["duration"] == 38, st["project"]["duration"])

        # 错误路径
        code, r = http("POST", "/v1/ops", {"ops": [
            {"op": "transition", "clip_id": b_id, "kind": "dissolve", "dur": 8}]})
        check("末段加转场被挡（后面没有相邻片段）",
              code == 422 and "没有相邻" in json.dumps(r, ensure_ascii=False),
              (code, r.get("error")))
        code, r = http("POST", "/v1/ops", {"ops": [
            {"op": "transition", "clip_id": a_id, "kind": "magic"}]})
        check("未知转场类型被挡",
              code == 422 and "未知转场" in json.dumps(r, ensure_ascii=False),
              (code, r.get("error")))
        code, r = http("POST", "/v1/ops", {"ops": [
            {"op": "transition", "clip_id": a_id, "kind": "dissolve", "dur": 999}]})
        check("转场长于片段被挡", code == 422, (code, r.get("error", {}).get("code")))

        # ---- [5] 真渲一版，量像素
        print("\n[5] 真渲 + 量像素")
        code, r = http("POST", "/v1/render",
                       {"job": "h264", "span": [0, 38], "canvas": [640, 360],
                        "burn_sub": False, "audio_on": False,
                        "name": "_api_transition", "out_dir": str(OUT)}, port=port)
        jid = r.get("job_id")
        job = wait_job(port, jid)
        check("渲染 done", job.get("status") == "done",
              (job.get("status"), str(job.get("log_tail"))[-300:]))
        out = Path(str(job.get("out_path") or ""))
        check("成片非空", out.is_file() and out.stat().st_size > 1000,
              (str(out), out.stat().st_size if out.is_file() else 0))
        if out.is_file():
            r0, g0, b0 = frame_rgb(out, 4, "a")
            r1, g1, b1 = frame_rgb(out, 19, "mid")
            r2, g2, b2 = frame_rgb(out, 34, "b")
            print(f"      第 4 帧 {r0:.0f},{g0:.0f},{b0:.0f} | "
                  f"第 19 帧 {r1:.0f},{g1:.0f},{b1:.0f} | 第 34 帧 {r2:.0f},{g2:.0f},{b2:.0f}")
            check("第 4 帧是纯红", r0 > 150 and b0 < 80, (r0, b0))
            check("第 34 帧是纯蓝", b2 > 150 and r2 < 80, (r2, b2))
            check("溶解中点同时有红和蓝（不是暗场）",
                  r1 > 60 and b1 > 60, (r1, r2, b1))
            # v0.8.53：叠化是"一层盖一层"，不是两边各淡一次 —— 中点应等于两端
            # 的算术平均（红蓝各 125 左右），掉到 60~70 就说明又变成双重 alpha
            check("中点亮度不塌（真 50/50 混合）",
                  abs(r1 - (r0 + r2) / 2) < 18 and abs(b1 - (b0 + b2) / 2) < 18,
                  (r0, r1, r2, b0, b1, b2))

        # ---- [6] 清转场
        print("\n[6] 清转场")
        code, r = http("POST", "/v1/ops", {"ops": [
            {"op": "transition", "clip_id": a_id, "dur": 0}]}, port=port)
        check("清转场 200", code == 200, (code, r.get("error")))
        st = http("GET", "/v1/state", port=port)[1]
        clips = {c["id"]: c for t in st["tracks"] for c in t["clips"]}
        check("xfade 清空", clips[a_id]["xfade"] == "" and clips[a_id]["xfade_dur"] == 0,
              clips[a_id])
        check("蓝段回到 25", clips[b_id]["start"] == 25, clips[b_id]["start"])
        check("总长回到 50", st["project"]["duration"] == 50, st["project"]["duration"])

        # ---- [7] 静态约束：别自己拼一套转场逻辑
        src = (ROOT / "app" / "api" / "ops.py").read_text(encoding="utf-8")
        seg = src[src.index("def _op_transition"):src.index("_ADD_TRACK_KINDS")]
        check("复用 plan_transition（与界面同一条路）", "plan_transition(" in seg, seg[:160])
        check("不自己挪片段（交给 SetTransition）", ".start =" not in seg, seg[:160])
        seg2 = src[src.index("def _op_add_track"):src.index("OPS = {")]
        check("加轨复用 make_track/insert_index", "make_track(" in seg2 and "insert_index" in src,
              seg2[:160])

        # ---- [8] 同版顺带：add_text 的 align 中文别名要落成英文
        #      渲染端只认 left/center/right，写「左」原样落盘会被 \an 当未知键退回居中
        print("\n[8] 文字对齐别名")
        code, r = http("POST", "/v1/ops", {"ops": [
            {"op": "add_text", "text": "左", "at": 0, "dur": 10,
             "style": {"align": "左"}}]}, port=port)
        check("align「左」写进去 200", code == 200, (code, r.get("error")))
        st = http("GET", "/v1/state?full=1", port=port)[1]
        caps = {c["id"]: c for t in st["tracks"] if t["kind"] == "caption"
                for c in t["clips"]}
        gets = [c for c in caps.values() if (c.get("text") or {}).get("align") == "left"]
        check("落盘是 left 而不是「左」", bool(gets),
              [c.get("text") for c in caps.values()])
        check("没有中文 align 残留",
              not [c for c in caps.values()
                   if (c.get("text") or {}).get("align") in ("左", "中", "右")],
              [c.get("text") for c in caps.values()])
    # ---- [9] 几何改动要出现在 dry_run 的 changes 里
        #      v0.8.53 收尾补的：画中画那批 set_attr 改 scale/x/y 时干跑回 changed=[]，
        #      agent 只能凭 applied 数"相信"自己改对了
        print("\n[9] 干跑能看见缩放 / 位置")
        code, r = http("POST", "/v1/ops", {"dry_run": True, "ops": [
            {"op": "set_attr", "clip_id": a_id,
             "attrs": {"scale": 0.32, "x": 560, "y": 200}}]}, port=port)
        check("几何干跑 200", code == 200, (code, r.get("error")))
        fields = {c["id"]: c["fields"] for c in r["changes"]["changed"]}.get(a_id, {})
        check("scale 进 diff", fields.get("scale") == [1.0, 0.32], fields.get("scale"))
        check("x / y 进 diff",
              fields.get("x") == [0, 560] and fields.get("y") == [0, 200],
              (fields.get("x"), fields.get("y")))
        check("没动的几何字段不进 diff",
              "rot" not in fields and "opacity" not in fields, sorted(fields))
        check("干跑不落盘（rev 不变）",
              r["rev"] == http("GET", "/v1/state", port=port)[1]["rev"], r.get("rev"))
    finally:
        httpd.shutdown()
        info = ROOT / "runtime" / "cache" / "api.json"
        try:
            info.unlink()
        except OSError:
            pass

    print(f"\n结果：{PASS} 通过 / {FAIL} 失败")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())