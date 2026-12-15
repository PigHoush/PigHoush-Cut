r"""OTIO 往返用例：读 → 写 → 读，逐字段比对。

契约（`docs\AI接口契约草案.md` 第 10 节坑 3）要求：接口开写权限之前，
必须先证明"工程存下去再读回来，字段一个都不少"。特效 / 蒙版 / 关键帧 /
七色 HSL / 曲线这些全靠自定义扩展，掉一个字段，AI 剪完的片子就不一样了。

跑：python tools\_test_otio_roundtrip.py
"""
import copy
import dataclasses
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.io import otio  # noqa: E402
from app.model.project import Clip, Project  # noqa: E402

PASS = FAIL = 0
TMP = ROOT / "runtime" / "cache" / "_otio_roundtrip"


def check(name, cond, extra=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok  {name}")
    else:
        FAIL += 1
        print(f"  FAIL {name}   <<{extra}")


def diff_clip(a: Clip, b: Clip) -> list:
    """按"存到磁盘上的样子"比：关键帧存回来是元组还是列表不影响结果，
    JSON 里都是数组；真正丢字段（值变 None / 少一层）才会被这条抓住。"""
    da, db = dataclasses.asdict(a), dataclasses.asdict(b)
    ja = json.dumps(da, ensure_ascii=False, sort_keys=True)
    jb = json.dumps(db, ensure_ascii=False, sort_keys=True)
    if ja == jb:
        return []
    return [(k, da[k], db.get(k)) for k in da
            if json.dumps(da[k], ensure_ascii=False, sort_keys=True)
            != json.dumps(db.get(k), ensure_ascii=False, sort_keys=True)]


def diff_project(a: Project, b: Project) -> list:
    out = []
    for f in dataclasses.fields(Project):
        if f.name in ("tracks", "sequences", "selection"):
            continue
        va, vb = getattr(a, f.name), getattr(b, f.name)
        if va != vb:
            out.append((f.name, va, vb))
    return out


def rich_project() -> tuple[Project, list]:
    """在真实工程上再压一批"接口会写"的字段，覆盖存读演示里没有的分支。"""
    pr, media, _fixed = otio.load_bundle(ROOT / "projects" / "存读演示.otio")
    pr = copy.deepcopy(pr)
    clips = pr.all_clips()
    c = clips[0]
    c.name = "改过的名字·带中文"
    c.note = "AI 写入的备注"
    c.opacity = 0.63
    c.blend = c.blend or "正常"
    c.fx = "sharpen"
    c.fx_stack = ["sharpen", "vignette", "bloom"]
    c.kf = {"opacity": [[0, 0.0], [12, 1.0]], "scale": [[0, 1.0], [20, 1.4]]}
    c.kf_ease = "inout"
    c.hsl7 = {"red": [10.0, -20.0, 5.0], "blue": [-5.0, 12.0, 0.0]}
    c.wheels = {"shadows": [0.1, -0.2, 15.0], "mids": [0.0, 0.0, -8.0],
                "highs": [-0.05, 0.1, 4.0]}
    c.curves = {"rgb": [[0.0, 0.0], [0.5, 0.6], [1.0, 1.0]], "r": [[0.0, 0.0], [1.0, 0.95]]}
    c.huesat = {"sat": [[0.0, 0.5], [0.5, 0.78], [1.0, 0.5]]}
    c.mask = {"shape": "ellipse", "x": 0.5, "y": 0.4, "w": 0.3, "h": 0.2,
              "feather": 0.1, "invert": False}
    c.crop = {"x": 0.05, "y": 0.05, "w": 0.9, "h": 0.9}
    c.text = {"size": 48.0, "color": "#FFE08A", "stroke": "#000000",
              "bg": 0.3, "align": "中"}
    c.speed_pts = [1.0, 1.2, 1.5, 1.2, 1.0]
    c.speed_pos = [0.0, 0.25, 0.5, 0.75, 1.0]
    c.border_on = True
    c.border_w = 6.0
    c.shadow_on = True
    c.denoise = 35.0
    if len(clips) > 1:
        clips[1].xfade = "dissolve"
        clips[1].xfade_dur = 8
    pr.markers = [{"frame": 5, "name": "开场", "color": "#FF0000"}]
    pr.scenes = [0, 60, 150]
    pr.caption = {"font": "思源黑体", "size": 42.0, "color": "#FFFFFF"}
    pr.master_db = -2.5
    pr.bg_fill = "blur"
    return pr, media


def main() -> int:
    TMP.mkdir(parents=True, exist_ok=True)
    src = ROOT / "projects" / "存读演示.otio"
    check("真实工程存在", src.exists(), src)

    pr, media, fixed = otio.load_bundle(src)
    check("打开工程不报断链", isinstance(fixed, list), fixed)
    check("轨道数与磁盘一致", len(pr.tracks) == 5, len(pr.tracks))

    # ---- 第一轮：原样往返
    p1 = TMP / "roundtrip_plain.otio"
    otio.save(pr, p1, media=media)
    check("写出的文件非空", p1.exists() and p1.stat().st_size > 1000, p1.stat().st_size if p1.exists() else 0)
    pr2 = otio.load(p1)
    check("轨道数往返一致", len(pr2.tracks) == len(pr.tracks),
          [t.tag for t in pr2.tracks])
    check("片段总数一致", len(pr2.all_clips()) == len(pr.all_clips()),
          (len(pr.all_clips()), len(pr2.all_clips())))
    check("工程级字段一致", not diff_project(pr, pr2), diff_project(pr, pr2))
    bad = []
    for t in pr.tracks:
        t2 = pr2.find_track(t.tag)
        if t2 is None or len(t2.clips) != len(t.clips):
            bad.append((t.tag, "轨道丢失"))
            continue
        for a, b in zip(sorted(t.clips, key=lambda c: c.start),
                        sorted(t2.clips, key=lambda c: c.start)):
            d = diff_clip(a, b)
            if d:
                bad.append((t.tag, a.id, d))
    check("每个片段逐字段一致（全 dataclass 字段）", not bad, bad[:3])
    check("序列名保留", [s.name for s in pr2.sequences] == [s.name for s in pr.sequences],
          [s.name for s in pr2.sequences])
    check("素材库条目随工程存下来", len(otio.load_bundle(p1)[1]) == len(media),
          (len(otio.load_bundle(p1)[1]), len(media)))

    # 二次保存要字节稳定：同样的工程不能越存越"胖"或字段顺序乱跳
    p2 = TMP / "roundtrip_plain2.otio"
    otio.save(pr2, p2, media=media)
    check("二次保存字节一致", p1.read_bytes() == p2.read_bytes(),
          (p1.stat().st_size, p2.stat().st_size))

    # ---- 第二轮：塞满接口会写的字段
    rich, rmedia = rich_project()
    p3 = TMP / "roundtrip_rich.otio"
    otio.save(rich, p3, media=rmedia)
    back = otio.load(p3)
    check("富字段工程工程级一致", not diff_project(rich, back), diff_project(rich, back))
    bad = []
    for t in rich.tracks:
        t2 = back.find_track(t.tag)
        for a, b in zip(sorted(t.clips, key=lambda c: c.start),
                        sorted((t2.clips if t2 else []), key=lambda c: c.start)):
            d = diff_clip(a, b)
            if d:
                bad.append((a.id, d))
    check("富字段片段逐字段一致", not bad, bad[:3])
    c0 = back.all_clips()[0]
    check("特效栈 3 层都回来了", c0.fx_stack == ["sharpen", "vignette", "bloom"], c0.fx_stack)
    check("关键帧回来了",
          json.dumps(c0.kf.get("opacity"), sort_keys=True) ==
          json.dumps([[0, 0.0], [12, 1.0]], sort_keys=True), c0.kf)
    check("七色 HSL 回来了", c0.hsl7 == rich.all_clips()[0].hsl7, c0.hsl7)
    check("三路色轮回来了", c0.wheels == rich.all_clips()[0].wheels, c0.wheels)
    check("四点曲线回来了", c0.curves == rich.all_clips()[0].curves, c0.curves)
    check("蒙版 / 裁剪回来了", (c0.mask, c0.crop) == (rich.all_clips()[0].mask,
                                                  rich.all_clips()[0].crop),
          (c0.mask, c0.crop))
    check("文字样式回来了", c0.text == rich.all_clips()[0].text, c0.text)
    check("变速曲线控制点回来了",
          (c0.speed_pts, c0.speed_pos) == (rich.all_clips()[0].speed_pts,
                                           rich.all_clips()[0].speed_pos),
          (c0.speed_pts, c0.speed_pos))
    check("标记 / 场景 / 字幕样式回来了",
          (back.markers, back.scenes, back.caption) ==
          (rich.markers, rich.scenes, rich.caption),
          (back.markers, back.scenes, back.caption))

    # ---- 第三条：坏文件要给出人话错误，而不是 traceback
    try:
        otio.load(TMP / "not_here.otio")
        check("缺文件抛 ValueError", False, "没抛异常")
    except ValueError as e:
        check("缺文件抛 ValueError", "不存在" in str(e), str(e))

    print(f"\n结果：{PASS} 通过 / {FAIL} 失败")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())