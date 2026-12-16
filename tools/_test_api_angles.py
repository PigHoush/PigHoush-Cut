r"""v0.8.55 两条新 op 验收：`switch_angle`（多机位切机位）与 `speed_curve`（曲线变速）。

为什么要有这两条：
- v0.8.54 之前 agent 只能看到 `multicam.angles`，切不了机位 —— `set_attr` 没有
  multicam 白名单，硬写 `src` 会把 angles 的账算乱（src 与 active 不对应）。
- 曲线变速同样只在界面上：`set_attr` 只能写常量 `speed`，`SPEED_PRESETS` 里那几条
  曲线（蒙太奇 / 英雄时刻 / 子弹时间 / 跳接）agent 一条也用不了。

判据全部可量：
1. 切机位：纯红 / 纯蓝两路机位，切到 B 后成片第 10 帧必须是蓝，切回 A 又是红
2. 干跑 diff 里能看到 `src` 与 `mc_active` 0→1，工程零改动
3. 曲线变速：造一条"每帧灰度 = 帧号 ×2"的素材，0.5x 曲线后同一时间点取样
   灰度应减半（源消耗量真的变了，不只是字段写进去）
4. 溢出：曲线吃掉超素材长度时回 warning 并给出需要的帧数，不擅自改 dur
5. 非法输入按契约回 4xx，且工程零改动

只渲 640×360 软编，不碰 GPU。
跑：python tools\_test_api_angles.py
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
PORT = 0
TMP = ROOT / "runtime" / "cache" / "_api_angles"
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
    port = port or PORT
    url = f"http://127.0.0.1:{port}{path}"
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("X-PigCut-Token", token)
    req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=180) as resp:
            payload, code = resp.read(), resp.status
    except urllib.error.HTTPError as e:
        payload, code = e.read(), e.code
    try:
        return code, json.loads(payload.decode("utf-8"))
    except Exception:                       # noqa: BLE001
        return code, {"_raw": payload[:200].decode("utf-8", "replace")}


def make_solid(path: Path, color: str, secs: float = 2.0):
    subprocess.run([str(FFMPEG), "-y", "-v", "error",
                    "-f", "lavfi", "-i", f"color=c={color}:s=640x360:r=25:d={secs}",
                    "-pix_fmt", "yuv420p", "-c:v", "libx264", "-preset", "ultrafast",
                    str(path)], check=True)


def make_ramp(path: Path, secs: float = 4.0):
    """每帧灰度 = 帧号 × 2：取样灰度就能反推引擎到底取了源素材第几帧。"""
    subprocess.run([str(FFMPEG), "-y", "-v", "error",
                    "-f", "lavfi", "-i", f"color=c=black:s=640x360:r=25:d={secs}",
                    "-vf", "geq=lum='min(255\\,2*N)':cb=128:cr=128",
                    "-pix_fmt", "yuv420p", "-c:v", "libx264", "-preset", "ultrafast",
                    str(path)], check=True)


def ramp_gray(src_frame: float) -> float:
    """灰阶素材第 n 帧在成片里的中心灰度（理论值）。

    素材里写的是 Y=2n，但 x264 默认 limited range（16~235），转 RGB 要拉伸，
    所以直接拿 2n 比对会差 20% —— 这个函数就是那步换算，别再用"理论 50"骗自己。
    """
    y = max(0.0, min(235.0, 2.0 * float(src_frame)))
    return (y - 16.0) * 255.0 / 219.0


def frame_rgb(video: Path, n: int, tag: str) -> tuple:
    png = TMP / f"f_{tag}.png"
    subprocess.run([str(FFMPEG), "-y", "-v", "error", "-i", str(video),
                    "-vf", f"select='eq(n\\,{n})'", "-frames:v", "1", str(png)],
                   check=True)
    from PIL import Image
    import numpy as np
    im = Image.open(png).convert("RGB")
    w, h = im.size
    box = (w // 2 - 20, h // 2 - 20, w // 2 + 20, h // 2 + 20)
    px = np.asarray(im.crop(box), dtype=np.float32).reshape(-1, 3)
    return tuple(float(v) for v in px.mean(axis=0))


def wait_job(port, jid, timeout=240.0):
    end = time.time() + timeout
    job = {}
    while time.time() < end:
        code, job = http("GET", f"/v1/job/{jid}", port=port)
        if job.get("status") in ("done", "failed", "cancelled", "error"):
            return job
        time.sleep(0.2)
    return job


def render(port, a: int, b: int, name: str) -> Path:
    code, r = http("POST", "/v1/render",
                   {"job": "h264", "span": [a, b], "canvas": [640, 360],
                    "burn_sub": False, "audio_on": False,
                    "name": name, "out_dir": str(OUT)}, port=port)
    job = wait_job(port, r.get("job_id"))
    check(f"渲染 {a}~{b} done", job.get("status") == "done",
          (job.get("status"), str(job.get("log_tail"))[-300:]))
    out = Path(str(job.get("out_path") or ""))
    check(f"成片 {name} 非空", out.is_file() and out.stat().st_size > 1000,
          (str(out), out.stat().st_size if out.is_file() else 0))
    return out


def main() -> int:
    from PySide6.QtCore import QCoreApplication
    app = QCoreApplication.instance() or QCoreApplication(sys.argv[:1])
    _ = app
    from app.api.server import serve
    from app.model.project import Clip, Project, Track

    if TMP.exists():
        shutil.rmtree(TMP, ignore_errors=True)
    TMP.mkdir(parents=True, exist_ok=True)
    OUT.mkdir(parents=True, exist_ok=True)
    red, blue, ramp = TMP / "red.mp4", TMP / "blue.mp4", TMP / "ramp.mp4"
    make_solid(red, "red")
    make_solid(blue, "blue")
    make_ramp(ramp)

    proj = TMP / "angles_case.otio"
    p = Project(name="机位与曲线用例", fps=25, canvas_w=640, canvas_h=360)
    p.tracks = [Track(kind="video", name="主视频", tag="V1"),
                Track(kind="voice", name="人声", tag="A1")]
    p.tracks[0].clips = [
        Clip(id=1, name="双机位", start=0, dur=50, src=str(red), track="video",
             multicam={"angles": [{"name": "主机位", "src": str(red), "src_in": 0},
                                  {"name": "机位B", "src": str(blue), "src_in": 0}],
                       "active": 0}),
        Clip(id=2, name="灰阶", start=50, dur=50, src=str(ramp), track="video"),
    ]
    otio.save(p, proj)

    httpd = serve(ROOT, proj, port=0, token="t0k")
    port = PORT = httpd.api_info["port"]
    try:
        # ---- [0] 摘要就该看得见机位与曲线
        print("\n[0] state 摘要")
        code, st = http("GET", "/v1/state", port=port)
        clips = {c["id"]: c for t in st["tracks"] for c in t["clips"]}
        mc = clips[1]
        check("多机位片段 mc_live=true", mc.get("mc_live") is True, mc)
        check("机位名读得到", mc.get("mc_angles") == ["主机位", "机位B"], mc.get("mc_angles"))
        check("当前机位 0", mc.get("mc_active") == 0, mc.get("mc_active"))
        check("非多机位片段 mc_active=-1", clips[2].get("mc_active") == -1, clips[2])

        # ---- [1] switch_angle 干跑
        print("\n[1] switch_angle 干跑")
        code, r = http("POST", "/v1/ops", {"dry_run": True, "ops": [
            {"op": "switch_angle", "clip_id": 1, "angle": 1}]}, port=port)
        check("干跑 200", code == 200, (code, r.get("error")))
        f = {c["id"]: c["fields"] for c in r["changes"]["changed"]}.get(1, {})
        check("src 红→蓝进 diff", f.get("src") == [str(red), str(blue)], f.get("src"))
        check("mc_active 0→1 进 diff", f.get("mc_active") == [0, 1], f.get("mc_active"))
        check("回执带 angles", r["angles"] and r["angles"][0]["to"] == 1, r.get("angles"))
        check("总长不变（切机位不动位置时长）",
              r["duration"] == {"before": 100, "after": 100}, r["duration"])
        mc_now = {c["id"]: c for t in http("GET", "/v1/state", port=port)[1]["tracks"]
                  for c in t["clips"]}[1]
        check("干跑没写盘（还是主机位）", mc_now["mc_active"] == 0, mc_now["mc_active"])

        # ---- [2] 真切 + 渲一版量像素
        print("\n[2] 切到机位B + 真渲")
        code, r = http("POST", "/v1/ops", {"ops": [
            {"op": "switch_angle", "clip_id": 1, "name": "机位B"}]}, port=port)
        check("按名字切 200", code == 200 and r.get("committed"), (code, r.get("error")))
        mc_now = {c["id"]: c for t in http("GET", "/v1/state", port=port)[1]["tracks"]
                  for c in t["clips"]}[1]
        code, full = http("GET", "/v1/clip/1", port=port)
        full = (full or {}).get("clip") or {}
        check("落盘 src 是蓝", full.get("src") == str(blue), full.get("src"))
        check("落盘 mc_active=1", mc_now["mc_active"] == 1, mc_now["mc_active"])
        check("回执 from→to", r["angles"][0]["from"] == 0 and r["angles"][0]["to"] == 1,
              r.get("angles"))

        vid = render(port, 0, 50, "_api_angles_b")
        if vid.is_file():
            r0, g0, b0 = frame_rgb(vid, 10, "b")
            print(f"      切到 B 后第 10 帧 {r0:.0f},{g0:.0f},{b0:.0f}")
            check("成片是蓝（切机位真生效）", b0 > 150 and r0 < 90, (r0, b0))

        # ---- [3] 切回主机位，像素要回来
        print("\n[3] 切回主机位")
        code, r = http("POST", "/v1/ops", {"ops": [
            {"op": "switch_angle", "clip_id": 1, "angle": 0}]}, port=port)
        check("切回 200", code == 200, (code, r.get("error")))
        vid = render(port, 0, 50, "_api_angles_a")
        if vid.is_file():
            r1, g1, b1 = frame_rgb(vid, 10, "a")
            print(f"      切回 A 后第 10 帧 {r1:.0f},{g1:.0f},{b1:.0f}")
            check("成片是红（切回来也真生效）", r1 > 150 and b1 < 90, (r1, b1))

        # ---- [4] 切到当前机位：警告但不报错
        print("\n[4] 重复切同一机位")
        code, r = http("POST", "/v1/ops", {"ops": [
            {"op": "switch_angle", "clip_id": 1, "angle": 0}]}, port=port)
        check("同机位 200", code == 200, (code, r.get("error")))
        check("回 warning 且 changed=False",
              any("已经是机位" in w["message"] for w in r["warnings"])
              and r["angles"][0]["changed"] is False, (r["warnings"], r.get("angles")))

        # ---- [5] 曲线变速基线：先渲一段没曲线的
        print("\n[5] 曲线前基线（灰阶素材）")
        base = render(port, 50, 100, "_api_curve_off")
        g_base = None
        if base.is_file():
            r0, g0, b0 = frame_rgb(base, 25, "coff")       # 时间轴第 75 帧 = 段内第 25 帧
            g_base = (r0 + g0 + b0) / 3
            print(f"      原速 段内第 25 帧灰度 {g_base:.1f}（源帧 25 理论 {ramp_gray(25):.1f}）")
            check("原速灰度对上源帧 25",
                  abs(g_base - ramp_gray(25)) < 7, (g_base, ramp_gray(25)))

        # ---- [6] speed_curve 干跑 + 真写
        print("\n[6] speed_curve 0.5x 平曲线")
        code, r = http("POST", "/v1/ops", {"dry_run": True, "ops": [
            {"op": "speed_curve", "clip_id": 2, "pts": [0.5, 0.5]}]}, port=port)
        check("干跑 200", code == 200, (code, r.get("error")))
        f = {c["id"]: c["fields"] for c in r["changes"]["changed"]}.get(2, {})
        check("speed_pts 进 diff", f.get("speed_pts") == [[], [0.5, 0.5]], f.get("speed_pts"))
        check("回执带均速", r["speed_curves"] and abs(r["speed_curves"][0]["avg"] - 0.5) < 1e-6,
              r.get("speed_curves"))
        code, r = http("POST", "/v1/ops", {"ops": [
            {"op": "speed_curve", "clip_id": 2, "pts": [0.5, 0.5]}]}, port=port)
        check("真写 200", code == 200 and r.get("committed"), (code, r.get("error")))
        check("没触发溢出警告", not r["warnings"], r["warnings"])
        need = r["speed_curves"][0]["src_frames_needed"]
        check("需要的源帧数是半数（50→25）", need == 25, need)

        cur = render(port, 50, 100, "_api_curve_on")
        if cur.is_file() and g_base is not None:
            r1, g1, b1 = frame_rgb(cur, 25, "con")
            g_on = (r1 + g1 + b1) / 3
            print(f"      0.5x 段内第 25 帧灰度 {g_on:.1f}（源帧 12.5 理论 "
                  f"{ramp_gray(12.5):.1f}，原速 {g_base:.1f}）")
            check("灰度按 0.5x 落到源帧 12.5（真的少吃了源素材）",
                  abs(g_on - ramp_gray(12.5)) < 7 and g_on < g_base * 0.5,
                  (g_base, g_on, ramp_gray(12.5)))

        # ---- [7] 预设 / pos / 溢出警告
        print("\n[7] 预设 · 横坐标 · 溢出")
        code, r = http("POST", "/v1/ops", {"dry_run": True, "ops": [
            {"op": "speed_curve", "clip_id": 2, "preset": "蒙太奇"}]}, port=port)
        check("按预设名写 200", code == 200, (code, r.get("error")))
        check("预设曲线长度对得上",
              len(r["speed_curves"][0]["pts"]) == 5, r.get("speed_curves"))
        code, r = http("POST", "/v1/ops", {"dry_run": True, "ops": [
            {"op": "speed_curve", "clip_id": 2, "pts": [1.0, 2.0, 1.0],
             "pos": [0.0, 0.2, 1.0]}]}, port=port)
        check("带 pos 能写（控制点左移）", code == 200
              and r["speed_curves"][0]["pos"] == [0.0, 0.2, 1.0],
              (code, r.get("error"), r.get("speed_curves")))
        code, r = http("POST", "/v1/ops", {"dry_run": True, "ops": [
            {"op": "speed_curve", "clip_id": 2, "pts": [8.0, 8.0]}]}, port=port)
        check("超素材长度回 warning 不报错", code == 200
              and any("超出" in w["message"] for w in r["warnings"]),
              (code, r.get("warnings")))
        check("warning 给得出需要的帧数",
              r["speed_curves"][0]["src_frames_needed"] > 100,
              r.get("speed_curves"))

        # ---- [8] 错误路径：工程零改动
        print("\n[8] 错误路径")
        rev0 = http("GET", "/v1/state", port=port)[1]["rev"]
        cases = [
            ("整条 1.0x 被挡", {"op": "speed_curve", "clip_id": 2, "pts": [1.0, 1.0]}, 422),
            ("速度超范围被挡", {"op": "speed_curve", "clip_id": 2, "pts": [0.05, 1.0]}, 422),
            ("只给 1 个点被挡", {"op": "speed_curve", "clip_id": 2, "pts": [2.0]}, 400),
            ("pos 长度不符被挡", {"op": "speed_curve", "clip_id": 2, "pts": [1.0, 2.0],
                                "pos": [0.0, 0.5, 1.0]}, 400),
            ("常量预设被挡（该用 set_attr speed）",
             {"op": "speed_curve", "clip_id": 2, "preset": "2× 快放"}, 422),
            ("未知预设被挡", {"op": "speed_curve", "clip_id": 2, "preset": "太空步"}, 404),
            ("对非多机位片段切机位被挡",
             {"op": "switch_angle", "clip_id": 2, "angle": 0}, 422),
            ("机位序号越界被挡", {"op": "switch_angle", "clip_id": 1, "angle": 5}, 422),
            ("机位名不存在被挡", {"op": "switch_angle", "clip_id": 1, "name": "机位Z"}, 404),
            ("两个参数都不给被挡", {"op": "switch_angle", "clip_id": 1}, 400),
        ]
        for label, op, want in cases:
            code, r = http("POST", "/v1/ops", {"ops": [op]}, port=port)
            check(label, code == want, (code, want, r.get("error", {}).get("code")))
        check("一串错误之后工程指纹没变",
              http("GET", "/v1/state", port=port)[1]["rev"] == rev0)

        # ---- [9] 静态约束：复用模型侧命令，不自己拼一套
        src = (ROOT / "app" / "api" / "ops.py").read_text(encoding="utf-8")
        seg = src[src.index("def _op_switch_angle"):src.index("def _op_speed_curve")]
        check("切机位复用 SetMulticamAngle", "SetMulticamAngle(" in seg, seg[:200])
        check("不自己写 src_in（交给命令类）", ".src_in =" not in seg, seg[:200])
        seg2 = src[src.index("def _op_speed_curve"):src.index("_ADD_TRACK_KINDS")]
        check("曲线复用 SetSpeed", "SetSpeed(" in seg2, seg2[:200])
        check("pts / pos 一起进同一条命令",
              "after_pts=pts" in seg2 and "after_pos=pos" in seg2, seg2[:400])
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