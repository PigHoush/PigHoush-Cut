r"""静音阈值自适应验收（v0.8.49）：底噪峰值分簇 + 双约束 + 接口/流水线透传。

覆盖：
1. noise_floor：真实口播上底噪 < 说话电平、窗口数对得上时长、全静音兜底
2. auto_noise_db：min(底噪+margin, 说话-guard) 再夹 [lo, hi] 两条约束都生效
3. 真实素材行为：话筒很轻（整体 -30 dB）时固定 -32 把整条人声判成静音，
   自适应只切停顿（这条是真正要防的翻车）
4. analysis.run("silence")：auto 回 noise_db/floor_db/noise_auto，给数字则原样用
5. pipeline：cut.noise_db 默认 auto、参数透传 auto、报告里留一行实际阈值

跑：python tools\_test_silence_auto.py
"""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.api import analysis as analysis_mod                    # noqa: E402
from app.api import pipeline                                    # noqa: E402
from app.engine import ai_jobs                                  # noqa: E402
from app.proc import tool as tool_path                          # noqa: E402

PASS = FAIL = 0
FIX = ROOT / "runtime" / "cache" / "_silence_auto"
VOICE = ROOT / "runtime" / "cache" / "ai_test" / "voice.wav"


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


def quiet_copy(db: float) -> Path:
    """把真实口播整体压低 N dB（模拟话筒增益很小），有就复用。"""
    FIX.mkdir(parents=True, exist_ok=True)
    out = FIX / f"voice_{int(abs(db))}db.wav"
    if not out.exists():
        subprocess.run([tool_path("ffmpeg"), "-v", "error", "-y", "-i", str(VOICE),
                        "-af", f"volume={db}dB", "-ar", "16000", "-ac", "1", str(out)],
                       check=True, creationflags=0x08000000)
    return out


def total(spans):
    return round(sum(b - a for a, b in spans), 2)


def test_floor():
    section("[1] noise_floor：真实口播")
    d = ai_jobs.noise_floor(VOICE)
    check("底噪低于说话电平", d["floor_db"] < d["speech_db"], d)
    check("窗口数 ≈ 时长 × 10（0.1 s 一窗，11.4 s 应 115 上下）",
          105 <= d["windows"] <= 125, d["windows"])
    check("底噪夹在 [-90, 0]（数字静音不报 -120）", -90 <= d["floor_db"] <= 0, d["floor_db"])

    silent = FIX / "silence.wav"
    if not silent.exists():
        subprocess.run([tool_path("ffmpeg"), "-v", "error", "-y", "-f", "lavfi",
                        "-i", "anullsrc=r=16000:cl=mono", "-t", "2", str(silent)],
                       check=True, creationflags=0x08000000)
    sd = ai_jobs.noise_floor(silent)
    check("全静音素材不抛异常、底噪给兜底值", isinstance(sd["floor_db"], float), sd)


def test_formula():
    section("[2] auto_noise_db：两条约束 + 上下夹")
    real = ai_jobs.noise_floor

    def fake(floor, speech):
        return lambda wav: {"floor_db": floor, "speech_db": speech,
                            "windows": 100, "split_db": (floor + speech) / 2}

    ai_jobs.noise_floor = fake(-60.0, -20.0)
    try:
        d = ai_jobs.auto_noise_db(Path("x"))
        check("普通素材：底噪 -60 + 6 = -54 → 夹到下限 -50", d["noise_db"] == -50, d)
        d2 = ai_jobs.auto_noise_db(Path("x"), margin=20.0)
        check("底噪 -60 + 20 = -40：仍在人声 -6 之下，取 -40", d2["noise_db"] == -40, d2)
        ai_jobs.noise_floor = fake(-25.0, -20.0)
        d2b = ai_jobs.auto_noise_db(Path("x"), margin=20.0)
        check("底噪很高时 margin 抬到人声之上被 guard 拦住（-20-6=-26）",
              d2b["noise_db"] == -26, d2b)
        ai_jobs.noise_floor = fake(-30.0, -24.0)
        d3 = ai_jobs.auto_noise_db(Path("x"))
        check("响 BGM（信噪比 6 dB）：阈值压到 -30，不会剪进人声",
              d3["noise_db"] == -30, d3)
        ai_jobs.noise_floor = fake(-10.0, 0.0)
        d4 = ai_jobs.auto_noise_db(Path("x"))
        check("极端值被上限 -18 夹住", d4["noise_db"] == -18, d4)
        ai_jobs.noise_floor = fake(-60.0, -20.0)
        d5 = ai_jobs.auto_noise_db(Path("x"), lo=-45.0, hi=-25.0)
        check("自定义上下限生效", d5["noise_db"] == -45, d5)
        check("回包带 by_floor / by_speech 便于排查",
              "by_floor" in d5 and "by_speech" in d5, d5)
    finally:
        ai_jobs.noise_floor = real


def test_real_case():
    section("[3] 真实素材：话筒很轻时固定 -32 会把人声全判成静音")
    light = quiet_copy(-30.0)
    fixed = ai_jobs.detect_silence(light, noise_db=-32, min_s=0.35)
    fl = ai_jobs.auto_noise_db(light)
    auto = ai_jobs.detect_silence(light, noise_db=fl["noise_db"], min_s=0.35)
    check("固定 -32：几乎整条（>10 s）都被当静音",
          total(fixed) > 10.0, (len(fixed), total(fixed)))
    check("自适应：只切停顿（3~6 s）", 3.0 <= total(auto) <= 6.0, (len(auto), total(auto)))
    check("自适应检出的段数不少于固定阈值", len(auto) >= len(fixed), (len(auto), len(fixed)))
    check("段内合法、按时间有序",
          all(0 <= a < b for a, b in auto) and
          all(auto[i][1] <= auto[i + 1][0] for i in range(len(auto) - 1)), auto)

    soft = FIX / "voice_bed.wav"
    if not soft.exists():
        subprocess.run([tool_path("ffmpeg"), "-v", "error", "-y", "-i", str(VOICE),
                        "-f", "lavfi", "-i", "anoisesrc=d=12:c=pink:a=0.02",
                        "-filter_complex",
                        "[1:a]volume=1.0[bg];[0:a][bg]amix=inputs=2:duration=first:normalize=0",
                        "-ar", "16000", "-ac", "1", str(soft)],
                       check=True, creationflags=0x08000000)
    a = ai_jobs.detect_silence(soft, noise_db=-32, min_s=0.35)
    b = ai_jobs.detect_silence(soft, noise_db=ai_jobs.auto_noise_db(soft)["noise_db"],
                               min_s=0.35)
    check("垫底噪素材：自适应检出量与固定阈值同量级（4~6 s）",
          abs(total(a) - total(b)) <= 1.5 and 3.0 <= total(b) <= 6.5, (total(a), total(b)))


def test_analysis():
    section("[4] analysis.run('silence')：auto / 写死两条路")
    wav = quiet_copy(-14.0)
    d1 = analysis_mod.run("silence", src=str(wav), params={"noise_db": "auto"})
    check("auto：回 noise_db 整数", isinstance(d1.get("noise_db"), int), d1)
    check("auto：noise_auto=True 且带 floor_db",
          d1.get("noise_auto") is True and isinstance(d1.get("floor_db"), float), d1)
    check("auto：带 speech_db / margin / windows 便于排查",
          isinstance(d1.get("speech_db"), float) and d1.get("margin") == 8.0
          and d1.get("windows") > 0, d1)
    d2 = analysis_mod.run("silence", src=str(wav), params={"noise_db": -32})
    check("写死数字：原样用、noise_auto=False", d2.get("noise_db") == -32 and
          d2.get("noise_auto") is False, d2)
    check("写死时不回 floor_db（老结构不变）", "floor_db" not in d2, d2)
    check("两种路子的 spans 都是 [[起, 止], …]",
          all(len(x) == 2 and x[0] < x[1] for x in d1["spans"]), d1["spans"][:3])


def test_pipeline():
    section("[5] pipeline：默认 auto + 透传 + 报告留痕")
    cut = pipeline.DEFAULT_OPTIONS["cut"]
    check("cut.noise_db 默认 auto", str(cut.get("noise_db")) == "auto", cut)
    check("cut.noise_margin_db 默认 8", cut.get("noise_margin_db") == 8, cut)

    calls, notes = [], []
    real_run = analysis_mod.run

    def fake_run(kind, **kw):
        calls.append((kind, kw.get("params")))
        return {"kind": kind, "spans": [], "noise_db": -48, "noise_auto": True,
                "floor_db": -54.0, "windows": 100}

    analysis_mod.run = fake_run
    try:
        metas = [{"path": str(VOICE), "name": "voice", "kind": "audio", "dur": 286,
                  "has_audio": True, "track": "A1", "at": 0}]
        pipeline._silence_spans(metas, 25, dict(cut), ROOT / "runtime/cache/_silence_auto/work",
                                notes)
    finally:
        analysis_mod.run = real_run
    check("_silence_spans 给 analysis 传的是 auto",
          calls and str(calls[0][1].get("noise_db")) == "auto", calls)
    check("margin 一起传下去", calls and calls[0][1].get("noise_margin_db") == 8, calls)
    check("报告里留了实际阈值（底噪 → 阈值）",
          any("底噪" in n and "-48" in n for n in notes), notes)

    notes2 = []
    analysis_mod.run = fake_run
    try:
        pipeline._silence_spans([{"path": str(VOICE), "name": "v", "kind": "audio",
                                  "dur": 286, "has_audio": True, "track": "A1", "at": 0}],
                                25, {"noise_db": -30, "min_s": 0.35}, FIX / "work", notes2)
    finally:
        analysis_mod.run = real_run
    check("写死 -30 时传数字、不记底噪行",
          calls[-1][1].get("noise_db") == -30 and not any("底噪" in n for n in notes2),
          (calls[-1], notes2))


def main():
    test_floor()
    test_formula()
    test_real_case()
    test_analysis()
    test_pipeline()
    print(f"\nTOTAL {PASS + FAIL}  PASS {PASS}  FAIL {FAIL}")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())