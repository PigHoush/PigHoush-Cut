r"""拼装层验收（v0.8.50）：跨素材转场 / 首尾淡变 / 统一微调 / 音频防爆音。

覆盖：
1. 三份不同素材贴齐 → 两处溶解，时长被 0.4s 与 20% 双重夹住
2. 同一素材相邻 → 不插转场（会「画面糊一下」），只数跳过
3. 有缝的接点 → 不插（那种接点要黑场，不替用户猜）
4. 短片段 → 夹到 <2 帧就跳过，宁可硬切
5. 首尾 fade_in / fade_out 落在首个 / 末个片段，且不超过片段 1/3
6. grade 预设写进所有 V1 片段；off 不写；不认识的预设报 422
7. 音频首尾淡变落在 A1 首末片段
8. 端到端：pipeline.run(dry_run) 出 assembly 阶段与报告行

跑：python tools\_test_assembly.py
"""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.api import pipeline                                    # noqa: E402
from app.api.schema import ApiError                             # noqa: E402
from app.proc import tool as tool_path                          # noqa: E402

PASS = FAIL = 0
FIX = ROOT / "runtime" / "cache" / "_assembly"
FPS = 25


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


def make_video(name: str, color: str, sec: float = 2.0) -> Path:
    p = FIX / f"{name}.mp4"
    if not p.exists():
        subprocess.run([tool_path("ffmpeg"), "-v", "error", "-y", "-f", "lavfi",
                        "-i", f"color=c={color}:s=320x240:d={sec}:r={FPS}",
                        "-pix_fmt", "yuv420p", "-c:v", "libx264", "-preset", "ultrafast",
                        str(p)], check=True, creationflags=0x08000000)
    return p


def make_short(name: str, frames: int = 6) -> Path:
    p = FIX / f"{name}.mp4"
    if not p.exists():
        subprocess.run([tool_path("ffmpeg"), "-v", "error", "-y", "-f", "lavfi",
                        "-i", f"color=c=gray:s=320x240:r={FPS}",
                        "-frames:v", str(frames), "-pix_fmt", "yuv420p",
                        "-c:v", "libx264", "-preset", "ultrafast", str(p)],
                       check=True, creationflags=0x08000000)
    return p


def build(media, name="asm"):
    plan = {"name": name, "media": [str(x) for x in media], "fps": FPS,
            "canvas": [320, 240]}
    notes = []
    proj, items, metas, _ = pipeline._build(plan, ROOT, [], FPS, (320, 240), notes)
    return proj


def opts(**kw):
    base = {"enabled": True, "fade": {"in": 0.5, "out": 0.6},
            "xfade": {"kind": "dissolve", "dur": 0.4, "max_ratio": 0.2},
            "grade": "off", "audio_fade": 0.12}
    base.update(kw)
    return base


def v1(proj):
    return sorted(list(proj.track_by_tag("V1").clips), key=lambda c: c.start)


def apply(proj, a_opts):
    notes = []
    ops, info = pipeline._assembly_ops(proj, a_opts, FPS, notes)
    if ops:
        pipeline.apply_ops(proj, ops, root=ROOT, extra_roots=[], max_ops=10 ** 6)
    return info, notes


def test_xfade():
    section("[1] 三份素材贴齐：两处溶解")
    red, blue, green = (make_video("red", "red"), make_video("blue", "blue"),
                        make_video("green", "green"))
    proj = build([red, blue, green])
    info, notes = apply(proj, opts())
    check("插了 2 处转场", info["xfade"] == 2, info)
    cs = v1(proj)
    check("第 2、3 段带 dissolve", cs[1].xfade == "dissolve" and cs[2].xfade == "dissolve",
          [(c.xfade, c.xfade_dur) for c in cs])
    check("时长 = min(10 帧, 20%) = 10 帧",
          all(c.xfade_dur == 10 for c in cs[1:]), [c.xfade_dur for c in cs])
    check("首段不带转场（前面没东西）", cs[0].xfade in ("", None), cs[0].xfade)
    check("报告留了一行", any("交叉溶解" in n for n in notes), notes)


def test_same_source():
    section("[2] 同一素材相邻：不插转场")
    red = make_video("red", "red")
    blue = make_video("blue", "blue")
    proj = build([red, red, blue])
    info, _ = apply(proj, opts())
    check("只插 1 处（红→蓝）", info["xfade"] == 1, info)
    check("跳过 1 处（红→红）", info["xfade_skipped"] == 1, info)
    cs = v1(proj)
    check("第 2 段（同一素材）不带转场", cs[1].xfade in ("", None), cs[1].xfade)


def test_gap_and_short():
    section("[3][4] 有缝接点 / 短片段")
    red = make_video("red", "red")
    blue = make_video("blue", "blue")
    proj = build([red, blue])
    cs = v1(proj)
    cs[1].start += 5                      # 人为留 5 帧空隙
    info, _ = apply(proj, opts())
    check("有缝 → 不插转场", info["xfade"] == 0 and info["xfade_skipped"] == 1, info)

    short = make_short("short")
    proj2 = build([short, blue])
    info2, _ = apply(proj2, opts())
    cs2 = v1(proj2)
    check("6 帧片段：20% 只有 1 帧 → 跳过（硬切）",
          info2["xfade"] == 0 and info2["xfade_skipped"] == 1,
          (info2, [(c.dur, c.xfade_dur) for c in cs2]))


def test_fade():
    section("[5] 首尾淡变")
    red, blue = make_video("red", "red"), make_video("blue", "blue")
    proj = build([red, blue])
    info, _ = apply(proj, opts())
    cs = v1(proj)
    check("首段 fade_in = round(0.5×25) = 12", cs[0].fade_in == 12, cs[0].fade_in)
    check("末段 fade_out = round(0.6×25) = 15", cs[-1].fade_out == 15, cs[-1].fade_out)
    check("info 对得上", (info["fade_in"], info["fade_out"]) == (12, 15), info)

    proj2 = build([make_short("short")])
    info2, _ = apply(proj2, opts())
    c = v1(proj2)[0]
    check("6 帧素材：淡变被夹到 1/3 = 2 帧", c.fade_in <= 2 and c.fade_out <= 2,
          (c.dur, c.fade_in, c.fade_out))

    proj3 = build([red, blue])
    info3, _ = apply(proj3, opts(fade={"in": 0, "out": 0}))
    c3 = v1(proj3)
    check("fade=0 时一笔不写", c3[0].fade_in == 0 and c3[-1].fade_out == 0 and
          info3["fade_in"] == 0, info3)


def test_grade():
    section("[6] 调色预设")
    red, blue = make_video("red", "red"), make_video("blue", "blue")
    proj = build([red, blue])
    info, notes = apply(proj, opts(grade="warm"))
    cs = v1(proj)
    check("warm：所有 V1 片段都写 temp=6", all(abs(c.temp - 6.0) < 1e-6 for c in cs),
          [c.temp for c in cs])
    check("warm：对比度 1.04", all(abs(c.contrast - 1.04) < 1e-6 for c in cs),
          [c.contrast for c in cs])
    check("info.grade = warm 且报告留痕", info["grade"] == "warm" and
          any("统一微调" in n for n in notes), notes)

    proj2 = build([red, blue])
    apply(proj2, opts(grade="off"))
    cs2 = v1(proj2)
    check("off：对比度保持 1.0", all(abs(c.contrast - 1.0) < 1e-6 for c in cs2),
          [c.contrast for c in cs2])

    proj3 = build([red])
    try:
        pipeline._assembly_ops(proj3, opts(grade="cyberpunk"), FPS, [])
        check("不认识的预设要报错", False, "没抛")
    except ApiError as e:
        check("不认识的预设 → unsupported",
              e.code == "unsupported", e.code)

    proj4 = build([red, blue])
    try:
        pipeline._assembly_ops(proj4, opts(xfade={"kind": "sparkle", "dur": 0.4}),
                               FPS, [])
        check("不认识的转场要报错", False, "没抛")
    except ApiError as e:
        check("不认识的转场 → unsupported", e.code == "unsupported", e.code)


def test_audio():
    section("[7] 音频首尾淡变")
    wav = ROOT / "runtime/cache/ai_test/voice.wav"
    video = make_video("red", "red")
    proj = build([video, wav])
    info, notes = apply(proj, opts())
    ac = sorted(list(proj.track_by_tag("A1").clips), key=lambda c: c.start)
    check("A1 只有一条，首尾都淡", len(ac) == 1 and ac[0].fade_in > 0 and ac[0].fade_out > 0,
          [(c.fade_in, c.fade_out) for c in ac])
    check("淡变帧数 ≤ 片段 1/3", ac[0].fade_in <= ac[0].dur // 3 + 1,
          (ac[0].dur, ac[0].fade_in))
    check("报告提到防爆音", any("防爆音" in n for n in notes), notes)


def test_e2e():
    section("[8] 端到端：pipeline.run(dry_run)")
    red, blue = make_video("red", "red"), make_video("blue", "blue")
    plan = {"name": "asm_e2e", "media": [str(red), str(blue)], "fps": FPS,
            "canvas": [320, 240], "dry_run": True,
            "options": {"transcript": {"enabled": False},
                        "cut": {"silence": False},
                        "caption": {"enabled": False},
                        "render": {"enabled": False},
                        "assembly": {"grade": "cool"}}}
    notes = []
    out = pipeline.run(plan, root=ROOT, work=ROOT / "runtime/cache/_assembly/work",
                       dry_run=True, report=notes)
    st = out.get("stages", {}).get("assembly") or {}
    check("回包带 assembly 阶段", bool(st), list(out.get("stages", {})))
    check("端到端插了 1 处转场（两片素材）", st.get("xfade") == 1, st)
    check("首尾淡变都有", st.get("fade_in", 0) > 0 and st.get("fade_out", 0) > 0, st)
    check("grade 记为 cool", st.get("grade") == "cool", st)
    check("notes 里说明没出片", any("dry_run" in n for n in out["notes"]), out["notes"])

    plan2 = dict(plan)
    plan2["options"] = dict(plan["options"], assembly={"enabled": False})
    out2 = pipeline.run(plan2, root=ROOT, work=ROOT / "runtime/cache/_assembly/work",
                        dry_run=True, report=[])
    check("enabled=false：不插转场、notes 说明",
          out2["stages"]["assembly"].get("xfade", None) in (0, None) and
          any("assembly.enabled=false" in n for n in out2["notes"]), out2["notes"])


def main():
    FIX.mkdir(parents=True, exist_ok=True)
    test_xfade()
    test_same_source()
    test_gap_and_short()
    test_fade()
    test_grade()
    test_audio()
    test_e2e()
    print(f"\nTOTAL {PASS + FAIL}  PASS {PASS}  FAIL {FAIL}")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())