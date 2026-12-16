r"""字幕时间口径验收（v0.8.48）：词级对齐 + 均分兜底 + 剪断分裂。

覆盖：
1. _word_rows：块边界落在词边界、词表短了怎么兜
2. _cue_rows：带词表 → 词级；没词表 → 与 v0.8.47 的均分算法逐帧相同；
   词表字符数差太多（别的引擎的老缓存）→ 回退均分；segment 越界钳到片长
3. _caption_ops：全保留不变形、被静音剪切断就分裂成两条、min_frames 兜底、两两不重叠
4. analysis.run("transcript") 的塑形：words=1 才回词级、默认不回、空文本段丢弃

跑：python tools\_test_caption_cues.py
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.api import analysis as analysis_mod                    # noqa: E402
from app.api.pipeline import _caption_ops, _cue_rows, _split_text, _word_rows  # noqa: E402

PASS = FAIL = 0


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


def old_rows(seg, base, fps, src_frames, max_chars):
    """v0.8.47 的算法（按字数均分），只用来对拍。"""
    t0 = max(0.0, float(seg.get("start") or 0.0))
    t1 = min(src_frames / float(fps), float(seg.get("end") or 0.0))
    if t1 <= t0:
        return []
    f0 = base + int(round(t0 * fps))
    f1 = max(f0 + 1, base + int(round(t1 * fps)))
    pieces = _split_text(str(seg.get("text") or ""), max_chars)
    weight = sum(len(x) for x in pieces) or 1
    span = max(1, f1 - f0)
    rows, at = [], f0
    for i, p in enumerate(pieces):
        share = max(1, int(round(span * len(p) / weight)))
        dur = share if i < len(pieces) - 1 else max(1, f1 - at)
        rows.append((at, at + dur, p))
        at += dur
    return rows


# 真实 whisper 输出（runtime\cache\api_analysis\voice-1e68dbf40a87.json 第二段）
REAL_SEG = {"start": 4.61, "end": 7.31, "text": "呃那个我就是进来看看而已",
            "words": [[4.61, 4.71, "呃"], [4.71, 5.07, "那个"], [5.07, 5.37, "我"],
                      [5.37, 5.69, "就是"], [5.69, 5.99, "进"], [5.99, 6.23, "来"],
                      [6.23, 6.59, "看看"], [6.59, 7.31, "而已"]]}


def test_word_rows():
    section("[1] _word_rows：块落词边界 / 词表短了")
    words = [[0.0, 0.5, "这"], [0.5, 0.9, "黄"], [0.9, 1.2, "瓜"]]
    rows = _word_rows(words, ["这黄", "瓜"], 25)
    check("块数 = 文字块数", len(rows) == 2, rows)
    check("第一块起止 = 首词起 → 第二词止", rows[0][0] == 0.0 and rows[0][1] == 0.9, rows[0])
    check("第二块起 = 第三词起", rows[1][0] == 0.9 and rows[1][1] == 1.2, rows[1])

    short = _word_rows([[0.0, 0.4, "一"]], ["一", "二", "三"], 25)
    check("词表不够长：余下块按 0.4 s 顺延，不炸",
          len(short) == 3 and abs(short[1][1] - short[1][0] - 0.4) < 1e-6, short)
    check("顺延块起点接在上一块后面",
          short[1][0] >= short[0][1] - 1e-6 and short[2][0] >= short[1][1] - 1e-6, short)


def test_cue_rows():
    section("[2] _cue_rows：词级 / 兜底 / 回退 / 钳边")
    fps = 25
    rows = _cue_rows(REAL_SEG, 0, fps, 300, 8)
    check("真实样句切成 2 块", len(rows) == 2, rows)
    # 「呃那个我就是进来看看而已」按 8 字切：前 8 字 = 呃那个我就是进来 → 词表前 5 个词（呃..来）
    check("第 2 块起点 = 第 6 个词「看看」的起点 6.23 s → 156 帧",
          rows[1][0] == int(round(6.23 * fps)), rows[1])
    old = old_rows(REAL_SEG, 0, fps, 300, 8)
    check("词级起点与均分不同（均分偏 4 帧）", rows[1][0] != old[1][0],
          (rows[1][0], old[1][0]))
    check("第 1 块起点仍是句首 4.61 s",
          rows[0][0] == int(round(4.61 * fps)), rows[0])

    no_words = dict(REAL_SEG)
    no_words.pop("words")
    check("没词表 → 与 v0.8.47 均分算法逐帧相同",
          _cue_rows(no_words, 0, fps, 300, 8) == old_rows(no_words, 0, fps, 300, 8),
          (_cue_rows(no_words, 0, fps, 300, 8), old_rows(no_words, 0, fps, 300, 8)))

    bad = dict(REAL_SEG)
    bad["words"] = [[4.61, 4.7, "呃"], [4.7, 4.9, "那"]]      # 字符数远少于正文
    check("词表对不上正文（<80% 字符）→ 回退均分",
          _cue_rows(bad, 0, fps, 300, 8) == old_rows(bad, 0, fps, 300, 8),
          _cue_rows(bad, 0, fps, 300, 8))

    clamp = _cue_rows(REAL_SEG, 0, fps, 150, 8)               # 片长 6 s（150 帧）
    check("segment 超出片长 → 钳到片长内",
          bool(clamp) and max(b for _, b, _ in clamp) <= 150, clamp)
    check("空文本 / 零长度段返回空表",
          _cue_rows({"start": 1, "end": 2, "text": "  "}, 0, fps, 100, 8) == [] and
          _cue_rows({"start": 2, "end": 2, "text": "有字"}, 0, fps, 100, 8) == [], "空段")


def test_caption_ops():
    section("[3] _caption_ops：全保留 / 剪断分裂 / min_frames / 不重叠")
    fps = 25
    segs = [({"at": 0, "dur": 300}, [REAL_SEG])]
    rows = _cue_rows(REAL_SEG, 0, fps, 300, 18)
    c_opts = {"enabled": True, "max_chars": 18, "min_frames": 8}
    ops, dropped = _caption_ops(segs, [(0, 300)], fps, c_opts)
    check("全保留：一条字幕一个 op", len(ops) == len(rows) and dropped == 0, (len(ops), len(rows)))
    check("文字原样写进 op", "".join(o["text"] for o in ops) == REAL_SEG["text"], ops)
    check("落 T1、带 style", all(o["track"] == "T1" and o.get("style") for o in ops), ops[:1])

    # 在 5.9 s（147 帧）处剪掉 1 s → 跨越剪切点的字幕要裂成两条
    keep = [(0, 147), (172, 318)]
    ops2, _ = _caption_ops([({"at": 0, "dur": 300}, [REAL_SEG])], keep, fps, c_opts)
    starts = [o["at"] for o in ops2]
    check("跨剪切点的字幕裂成两条（op 数 > 字幕块数）", len(ops2) > len(rows), (len(ops2), len(rows)))
    check("分裂后两条文字相同、时间不重叠",
          any(ops2[i]["text"] == ops2[i + 1]["text"] and
              ops2[i]["at"] + ops2[i]["dur"] <= ops2[i + 1]["at"] for i in range(len(ops2) - 1)),
          [(o["at"], o["dur"], o["text"]) for o in ops2])
    check("字幕不越界：末条不超出新时间线 293 帧",
          max(o["at"] + o["dur"] for o in ops2) <= 293,
          max(o["at"] + o["dur"] for o in ops2))
    check("起点单调递增", starts == sorted(starts), starts)

    tiny = [({"at": 0, "dur": 40}, [{"start": 0.0, "end": 0.12, "text": "嗯"}])]
    ops3, _ = _caption_ops(tiny, [(0, 40)], fps,
                           {"enabled": True, "max_chars": 18, "min_frames": 30})
    check("min_frames=30 把 3 帧的短句撑到 30 帧",
          len(ops3) == 1 and ops3[0]["dur"] == 30, ops3)
    check("关掉字幕就一条不出",
          _caption_ops(segs, [(0, 300)], fps, {"enabled": False}) == ([], 0), "disabled")


def test_analysis_shape():
    section("[4] analysis 塑形：words=1 才回词级")
    calls = {}

    def fake_wav(path, work):
        calls["wav"] = (path, work)
        return Path("runtime/cache/_capwords/x.wav")

    def fake_tr(wav, **kw):
        calls["kw"] = kw
        return {"segments": [{"start": 0, "end": 1.2345, "text": " 这黄瓜 ",
                              "words": [(0.0, 0.4, "这"), (0.4, 0.8, "黄瓜")]},
                             {"start": 1.3, "end": 1.5, "text": "   "}],
                "language": "zh", "duration": 2.0, "model": "medium", "cached": True}

    old_wav, old_tr = analysis_mod.extract_wav, analysis_mod.ai_jobs.transcribe
    analysis_mod.extract_wav, analysis_mod.ai_jobs.transcribe = fake_wav, fake_tr
    try:
        d1 = analysis_mod.run("transcript", src="x.wav", params={"words": 1})
        d0 = analysis_mod.run("transcript", src="x.wav", params={})
    finally:
        analysis_mod.extract_wav, analysis_mod.ai_jobs.transcribe = old_wav, old_tr

    check("words=1：回词级时间", len(d1["segments"]) == 1 and
          d1["segments"][0].get("words") == [[0.0, 0.4, "这"], [0.4, 0.8, "黄瓜"]],
          d1["segments"])
    check("words=1：回包带 words=True 标记", d1.get("words") is True, d1.get("words"))
    check("默认不回词级（省体积）", "words" not in d0["segments"][0] and d0.get("words") is False,
          d0["segments"])
    check("空文本段被丢掉", d0["count"] == 1, d0["count"])
    check("时间保留 3 位小数", d0["segments"][0]["end"] == 1.234, d0["segments"][0])


def main():
    test_word_rows()
    test_cue_rows()
    test_caption_ops()
    test_analysis_shape()
    print(f"\nTOTAL {PASS + FAIL}  PASS {PASS}  FAIL {FAIL}")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())