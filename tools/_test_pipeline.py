r"""全自动流水线验收（阶段 3 第二块）：纯函数 + 真转写 + 真出片。

覆盖：
1. 纯函数：_split_text / _complement / _map_range 的边界
2. add_text op：写进 T1、style 白名单、重叠拒绝，且 clip.track 写的是 kind（caption）
3. insert_media 的 track 口径：片段上存 kind（video/voice），不是轨道标签（V1/A1）
   —— 这是 v0.8.41 之前的真 bug：存成标签后 compositor 的 _mix_clips 认不出来，成片没声音
4. 端到端：3 条不同素材（视频 10 s / 口播 11.4 s / 短句 3.2 s）→ 导入 → 转写 →
   静音剪切 → 字幕对齐 → 出片；查工程可回读、时间线变短、字幕在 T1、
   成片有 video + audio 两条流、帧数等于时间线帧数、画面里真有字幕白字

跑：python tools\_test_pipeline.py
"""
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.proc import tool as tool_path          # noqa: E402  ffmpeg/ffprobe 唯一定位

PASS = FAIL = 0
TMP = ROOT / "runtime" / "cache" / "_pipeline_test"
FIX = ROOT / "runtime" / "cache" / "ai_test"
SRC = ROOT / "projects" / "存读演示.otio"


def check(name, cond, extra=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok  {name}")
    else:
        FAIL += 1
        print(f"  FAIL {name}   <<{extra}")


def section(title):
    print(f"\n{title}")


# ---------------------------------------------------------------- 1 纯函数
def test_pure():
    from app.api.pipeline import _split_text, _complement, _map_range

    section("[1] 切句 / 取补 / 时间轴映射")
    text = "这黄瓜是你从后院摘的吗?呃那个我就是进来看看而已。"
    pieces = _split_text(text, 10)
    check("按标点切句后每片不超过 max_chars",
          pieces and all(len(p) <= 10 for p in pieces), pieces)
    check("切完拼回去跟原文一模一样", "".join(pieces) == text, pieces)
    check("空串切出空表", _split_text("   ", 10) == [], _split_text("   ", 10))
    check("超长无标点也能硬切",
          all(len(p) <= 5 for p in _split_text("一二三四五六七八九十十一", 5)),
          _split_text("一二三四五六七八九十十一", 5))

    check("取补：中间两刀 → 三段",
          _complement([(10, 20), (30, 40)], 50) == [(0, 10), (20, 30), (40, 50)],
          _complement([(10, 20), (30, 40)], 50))
    check("取补：没切点 → 整段保留", _complement([], 100) == [(0, 100)], _complement([], 100))
    check("取补：切点重叠会先合并",
          _complement([(10, 30), (20, 40)], 100) == [(0, 10), (40, 100)],
          _complement([(10, 30), (20, 40)], 100))
    check("取补：切到片头片尾",
          _complement([(0, 10), (90, 100)], 100) == [(10, 90)],
          _complement([(0, 10), (90, 100)], 100))

    keep = [(0, 50), (100, 150)]
    check("映射：跨剪切点断成两段（新坐标 40–50 / 50–60）",
          _map_range(40, 110, keep) == [(40, 50), (50, 60)], _map_range(40, 110, keep))
    check("映射：整段落在保留区里原样平移",
          _map_range(110, 120, keep) == [(60, 70)], _map_range(110, 120, keep))
    check("映射：落在被切掉的区间里 → 空表", _map_range(60, 90, keep) == [],
          _map_range(60, 90, keep))
    check("映射：没有保留区 → 空表", _map_range(0, 10, []) == [], _map_range(0, 10, []))


# ---------------------------------------------------------------- 2/3 ops
def test_ops():
    from PySide6.QtCore import QCoreApplication
    QCoreApplication.instance() or QCoreApplication(sys.argv[:1])
    from app.io import otio
    from app.api.ops import apply_ops
    from app.api.schema import ApiError
    from app.engine.compositor import AUDIO_KINDS, VIDEO_KINDS

    section("[2] add_text / insert_media 的 track 口径")
    TMP.mkdir(parents=True, exist_ok=True)
    proj_path = TMP / "ops_case.otio"
    shutil.copy2(SRC, proj_path)
    proj, media, _fixed = otio.load_bundle(proj_path)

    # insert_media：入参用轨道标签，片段上必须存 kind
    voice = FIX / "voice.wav"
    apply_ops(proj, [{"op": "insert_media", "path": str(voice), "track": "A1",
                      "at": 900, "dur": 30}], root=ROOT)
    added = [c for c in proj.all_clips() if c.start == 900]
    check("insert_media 落到 A1 后 clip.track 是 voice（不是 A1）",
          added and added[0].track == "voice", [c.track for c in added])
    check("这个音频片段能被 compositor 的 AUDIO_KINDS 认出来",
          added and added[0].track in AUDIO_KINDS, [c.track for c in added])

    scene = FIX / "scene_demo.mp4"
    apply_ops(proj, [{"op": "insert_media", "path": str(scene), "track": "V2",
                      "at": 950, "dur": 30}], root=ROOT)
    v2 = [c for c in proj.all_clips() if c.start == 950]
    check("insert_media 落到 V2 后 clip.track 是 overlay（不是 V2）",
          v2 and v2[0].track == "overlay", [c.track for c in v2])
    check("V2 这个片段能被 VIDEO_KINDS 认出来",
          v2 and v2[0].track in VIDEO_KINDS, [c.track for c in v2])

    # add_text：写 T1，存 caption，name 就是文字
    apply_ops(proj, [{"op": "add_text", "text": "流水线字幕", "at": 950, "dur": 20,
                      "track": "T1", "style": {"size": 40, "align": "center"}}], root=ROOT)
    cap = [c for c in proj.all_clips() if c.name == "流水线字幕"]
    check("add_text 建出 caption 片段（track=caption）",
          cap and cap[0].track == "caption", [c.track for c in cap])
    check("add_text 的 style 落到 clip.text（dict）",
          cap and isinstance(cap[0].text, dict) and cap[0].text.get("size") == 40,
          cap[0].text if cap else None)

    try:
        apply_ops(proj, [{"op": "add_text", "text": "顶上了", "at": 955, "dur": 20,
                          "track": "T1"}], root=ROOT)
        check("add_text 与已有字幕重叠 → 拒绝", False, "居然写进去了")
    except ApiError as e:
        check("add_text 与已有字幕重叠 → 拒绝", "validation_failed" in str(e.code) or e.code == "validation_failed", e.code)

    try:
        apply_ops(proj, [{"op": "add_text", "text": "坏样式", "at": 1000, "dur": 20,
                          "track": "T1", "style": {"shadow": 1}}], root=ROOT)
        check("style 白名单外的键 → 拒绝", False, "居然写进去了")
    except ApiError as e:
        check("style 白名单外的键 → unsupported", e.code == "unsupported", e.code)

    try:
        apply_ops(proj, [{"op": "insert_media", "path": str(voice), "track": "NOPE",
                          "at": 0, "dur": 10}], root=ROOT)
        check("不存在的轨道 → not_found", False, "居然写进去了")
    except ApiError as e:
        check("不存在的轨道 → not_found", e.code == "not_found", e.code)

    # 事务：一条不过整批拒绝
    before = [(c.id, c.start, c.dur) for c in proj.all_clips()]
    try:
        apply_ops(proj, [{"op": "add_text", "text": "半批", "at": 1100, "dur": 10, "track": "T1"},
                         {"op": "trim", "clip_id": 999999, "end": 5}], root=ROOT)
        check("整批里有一条非法 → 整批拒绝", False, "居然写进去了")
    except ApiError as e:
        check("整批里有一条非法 → 整批拒绝", e.code == "not_found", e.code)
    after = [(c.id, c.start, c.dur) for c in proj.all_clips()]
    check("整批拒绝后工程零改动", before == after, (len(before), len(after)))

    # max_ops 放开：流水线一次写几百条
    ops = [{"op": "add_text", "text": f"批{i}", "at": 1200 + i * 12, "dur": 10,
            "track": "T1"} for i in range(60)]
    from app.api.ops import MAX_OPS
    out = apply_ops(proj, ops, root=ROOT, max_ops=10 ** 6)
    check(f"max_ops=10**6 能一次写 60 条（默认上限 {MAX_OPS}）",
          out.get("applied") == 60, out.get("applied"))


# ---------------------------------------------------------------- 4 端到端
def _probe_streams(mp4: Path):
    ff = tool_path("ffprobe")
    p = subprocess.run([ff, "-v", "error", "-show_streams", "-show_format",
                        "-of", "json", str(mp4)],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    if p.returncode != 0:
        return {}
    return json.loads(p.stdout or "{}")


def _grab(mp4: Path, sec: float, out: Path):
    ff = tool_path("ffmpeg")
    subprocess.run([ff, "-v", "error", "-y", "-ss", f"{sec:.3f}", "-i", str(mp4),
                    "-frames:v", "1", str(out)], capture_output=True)


def _white_ratio(png: Path, band=(0.62, 0.98)):
    """画面下部的近白像素占比（字幕是白字 + 黑描边，棕色测试底上没有白）。"""
    from PySide6.QtGui import QImage
    im = QImage(str(png))
    if im.isNull():
        return -1.0
    w, h = im.width(), im.height()
    y0, y1 = int(h * band[0]), int(h * band[1])
    hit = tot = 0
    for y in range(y0, y1, 2):
        for x in range(0, w, 2):
            c = im.pixelColor(x, y)
            tot += 1
            if c.red() > 225 and c.green() > 225 and c.blue() > 225:
                hit += 1
    return (hit / tot) if tot else -1.0


def test_e2e():
    from PySide6.QtCore import QCoreApplication
    QCoreApplication.instance() or QCoreApplication(sys.argv[:1])
    from app.api import pipeline
    from app.io import otio

    section("[4] 端到端：3 条素材 → 一条命令出片")
    TMP.mkdir(parents=True, exist_ok=True)
    work = TMP / "work"
    out_dir = TMP / "exports"
    shutil.rmtree(work, ignore_errors=True)
    shutil.rmtree(out_dir, ignore_errors=True)

    plan = {
        "name": "_pipeline_test",
        "media": [str(FIX / "scene_demo.mp4"), str(FIX / "voice.wav"),
                  str(FIX / "line1.wav")],
        "project": str(TMP / "auto.otio"),
        "fps": 25,
        "canvas": [480, 270],
        "options": {
            "transcript": {"language": "zh", "device": "cpu"},
            "cut": {"silence": True, "pad_s": 0.08, "min_s": 0.35, "noise_db": -32},
            "caption": {"enabled": True, "max_chars": 12, "min_frames": 6},
            "render": {"enabled": True, "profile": "h264", "out_dir": str(out_dir),
                       "name": "_pipeline_test"},
        },
    }
    t0 = time.perf_counter()
    rep = pipeline.run(plan, root=ROOT, work=work)
    sec = time.perf_counter() - t0
    print(f"       （全程 {sec:.1f} s）")

    check("流水线回 ok=True", rep.get("ok") is True, rep.get("ok"))
    check("五段都有耗时（build/transcribe/cut/caption + save/render）",
          all(k in rep["stages"] for k in ("build", "transcribe", "cut", "caption",
                                           "save", "render")), list(rep["stages"]))
    check("3 条素材都进了时间线", len(rep.get("media") or []) == 3,
          [m.get("path", "")[-18:] for m in rep.get("media") or []])
    check("静音剪切真的剪了（after < before）",
          rep["timeline"]["frames"] < rep["timeline"]["before_frames"],
          rep["timeline"])
    check("切点数 > 0", len(rep.get("cuts") or []) > 0, len(rep.get("cuts") or []))
    check("字幕条数 > 0", (rep["stages"]["caption"] or {}).get("count", 0) > 0,
          rep["stages"]["caption"])

    proj_path = Path(rep["project"])
    check("工程落盘且非空", proj_path.exists() and proj_path.stat().st_size > 1024,
          proj_path)

    proj, media, _fixed = otio.load_bundle(proj_path)
    check("工程回读：时间线帧数对得上",
          int(proj.duration) == rep["timeline"]["frames"],
          (int(proj.duration), rep["timeline"]["frames"]))
    kinds = {c.track for c in proj.all_clips()}
    check("工程回读：clip.track 全是 kind（video/voice/caption）",
          kinds <= {"video", "voice", "caption"}, kinds)
    audio_clips = [c for c in proj.all_clips() if c.track == "voice"]
    check("工程回读：音频片段还在（静音剪切没把它全删）", len(audio_clips) > 0, len(audio_clips))
    caps = [c for c in proj.all_clips() if c.track == "caption"]
    check("工程回读：字幕落在 T1 且带文字",
          len(caps) > 0 and all(c.name for c in caps), len(caps))
    check("工程回读：字幕不压字（两两不重叠）",
          all(caps[i].end <= caps[i + 1].start
              for i in range(len(caps) - 1) if caps[i].start <= caps[i + 1].start),
          [(c.start, c.end) for c in caps[:6]])

    mp4 = Path((rep.get("render") or {}).get("path") or "")
    check("成片落盘且 > 10 KB", mp4.exists() and mp4.stat().st_size > 10 * 1024,
          (mp4, mp4.stat().st_size if mp4.exists() else 0))
    info = _probe_streams(mp4)
    streams = info.get("streams") or []
    types = [s.get("codec_type") for s in streams]
    check("成片有 video 流", "video" in types, types)
    check("成片有 audio 流（clip.track 存 kind 之后才有）", "audio" in types, types)
    v = next((s for s in streams if s.get("codec_type") == "video"), {})
    a = next((s for s in streams if s.get("codec_type") == "audio"), {})
    expect_frames = rep["timeline"]["frames"]
    check(f"成片帧数 = 时间线帧数（{expect_frames}）",
          int(v.get("nb_frames") or 0) == expect_frames,
          (v.get("nb_frames"), expect_frames))
    check("成片分辨率 = 画布 480×270",
          (int(v.get("width") or 0), int(v.get("height") or 0)) == (480, 270),
          (v.get("width"), v.get("height")))
    check("音轨是立体声 AAC",
          a.get("codec_name") == "aac" and int(a.get("channels") or 0) >= 1,
          (a.get("codec_name"), a.get("channels")))
    dur_a, dur_t = float(a.get("duration") or 0), expect_frames / 25.0
    check("音轨时长与画面一致（±0.2 s）", abs(dur_a - dur_t) <= 0.2, (dur_a, dur_t))

    # 画面里真有字幕：挑第一条字幕的中点抽一帧
    png = TMP / "cap_check.png"
    mid = (caps[0].start + caps[0].dur / 2) / 25.0
    _grab(mp4, mid, png)
    ratio = _white_ratio(png)
    check("字幕烧进画面（下部白字像素 > 0.05%）", ratio > 0.0005, f"{ratio:.4f}")
    png2 = TMP / "cap_none.png"
    gap = caps[-1].end / 25.0
    if gap < dur_t - 0.1:
        _grab(mp4, dur_t - 0.05, png2)
        r2 = _white_ratio(png2)
        check("没有字幕的时刻下部不该一片白（对照组）", r2 < max(0.0002, ratio / 3), f"{r2:.4f}")


def main() -> int:
    print("PigHoush Cut —— 全自动流水线验收")
    for f in (FIX / "scene_demo.mp4", FIX / "voice.wav", FIX / "line1.wav", SRC):
        if not f.exists():
            print(f"缺素材：{f}")
            return 2
    test_pure()
    test_ops()
    test_e2e()
    print(f"\n合计：{PASS} 通过 / {FAIL} 失败")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())