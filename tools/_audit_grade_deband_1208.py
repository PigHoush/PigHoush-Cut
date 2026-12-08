"""v0.7.105 调色去台阶 审计（2026-12-08）。

三段：
  [1] 链路：中性片段不插 gradfun；有调色时恰好 1 个，位置在调色之后、format=yuva420p 之前
  [2] 真渲：走 render_still_sync（应用真实路径），渐变片渲染成功且台阶数下降
  [3] 实拍：真实成片帧渲一帧成功、画幅正确（确认 gradfun 不炸各种格式）

跑法：python -u tools\\_audit_grade_deband_1208.py
"""
from __future__ import annotations

import itertools
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("PIGCUT_NO_PROXY", "1")
os.environ.setdefault("PIGCUT_THEME", "dark")
os.environ.setdefault("OPENCV_LOG_LEVEL", "ERROR")

import numpy as np                                             # noqa: E402
from PIL import Image                                          # noqa: E402

from app.engine import compositor as C                          # noqa: E402
from app.model.project import Clip, empty_project               # noqa: E402

FF = os.environ.get("PIGCUT_FFMPEG") or "ffmpeg"  # PATH 里没有就把 PIGCUT_FFMPEG 指向 ffmpeg.exe
CACHE = ROOT / "runtime" / "cache"
OUTD = CACHE / "_bandtest"
SRC_REAL = os.environ.get("PIGCUT_SAMPLE", "")  # 可选的实拍样片；没设就只跑前两段

PASS, FAIL = [], []


def ok(cond, name, extra=""):
    (PASS if cond else FAIL).append(name)
    print(("  PASS  " if cond else "  FAIL  ") + name + (f"  {extra}" if extra and not cond else ""))


def mkproj(src: str, **kw):
    p = empty_project()
    c = Clip(id="c1", name="t", start=0, dur=60, src=src, src_in=10)
    c.track = "video"
    for k, v in kw.items():
        setattr(c, k, v)
    p.find_track("V1").clips.append(c)
    return p


def plateaus(png: Path, lo_v: int = 16, hi_v: int = 240) -> tuple[int, int, int]:
    """取中间一行，掐掉左右 5% 的画布边与截断端，只量中间过渡段。"""
    g = np.asarray(Image.open(png).convert("L"))
    row = g[g.shape[0] // 2, :].astype(int)
    m = max(4, len(row) // 20)
    row = row[m:len(row) - m]
    a = max(0, int(np.argmax(row >= lo_v)) - 2)
    b = min(len(row), len(row) - int(np.argmax(row[::-1] <= hi_v)) + 2)
    seg = row[a:b]
    runs = [len(list(v)) for _, v in itertools.groupby(seg.tolist())]
    return sum(1 for r in runs if r >= 6), max(runs), len(np.unique(seg))


def chain_of(project) -> list[str]:
    """从 build_cmd 里取出滤镜串（兼容 -vf 与 -filter_complex 两种形态）。"""
    comp = C.Compositor(ROOT, CACHE, None)
    cmd = comp.build_cmd(project, CACHE / "_audit_deband.mp4", profile="preview")
    flat = " ".join(cmd)
    if "-filter_complex" in cmd:
        flat = cmd[cmd.index("-filter_complex") + 1]
    elif "-vf" in cmd:
        flat = cmd[cmd.index("-vf") + 1]
    return flat.replace(";", ",").split(",")


def seg() -> None:
    print("[1] 链路拼装")
    neutral = chain_of(mkproj(SRC_REAL))
    ok(not any(s.startswith("gradfun") for s in neutral), "中性片段不插 gradfun",
       [s for s in neutral if s.startswith("gradfun")][:2])

    graded = chain_of(mkproj(SRC_REAL, contrast=1.35, saturation=1.2, temp=45))
    gf = [i for i, s in enumerate(graded) if s.startswith("gradfun")]
    ok(len(gf) == 1, "有调色恰好 1 个 gradfun", gf)
    if gf:
        eq_i = next((i for i, s in enumerate(graded) if s.startswith("eq=")), -1)
        ctm = next((i for i, s in enumerate(graded) if s.startswith("colortemperature")), -1)
        fmt_i = next((i for i, s in enumerate(graded) if s == "format=yuva420p"), 1 << 30)
        ok(gf[0] > eq_i and gf[0] > ctm, "gradfun 在调色之后", f"gf={gf[0]} eq={eq_i} ct={ctm}")
        ok(gf[0] < fmt_i, "gradfun 在 format=yuva420p 之前", f"gf={gf[0]} fmt={fmt_i}")
        ok(graded[gf[0]] == "gradfun=1.2:16", "gradfun 参数为 1.2:16", graded[gf[0]])

    lut = chain_of(mkproj(SRC_REAL, hue=30, hsl_sat=20))
    ok(any(s.startswith("gradfun") for s in lut), "走 rgb24 的 HSL 链也插 gradfun")


def seg2() -> None:
    print("[2] 渐变片端到端（应用真实渲染路径，1920×1080 原生，避开画布缩放）")
    grad16 = OUTD / "grad16_1080.png"
    if not grad16.exists():
        row = np.clip(np.round(np.arange(1920) / 1919 * 65535.0), 0, 65535).astype(np.uint16)
        Image.fromarray(np.repeat(row[None, :], 1080, axis=0)).save(grad16)
    gmp4 = OUTD / "grad1080.mp4"
    if not gmp4.exists():
        subprocess.run([FF, "-y", "-hide_banner", "-loglevel", "error", "-loop", "1",
                        "-i", str(grad16), "-t", "4", "-r", "25",
                        "-vf", "format=yuv420p", "-c:v", "libx264", "-qp", "0",
                        "-pix_fmt", "yuv420p", str(gmp4)], check=True)

    comp = C.Compositor(ROOT, CACHE, None)
    cv = (1920, 1080)
    plain = CACHE / "_audit_deband_plain.png"
    ok(comp.render_still_sync(mkproj(str(gmp4)), 30, plain, canvas=cv,
                              proxy=False, timeout=150) and plain.exists(), "无调色渲帧成功")

    graded = CACHE / "_audit_deband_graded.png"
    pr = mkproj(str(gmp4), contrast=1.35, saturation=1.2, temp=45)
    ok(comp.render_still_sync(pr, 30, graded, canvas=cv,
                              proxy=False, timeout=150) and graded.exists(), "调色渲帧成功")

    # 旧版对照：同一条命令去掉 gradfun，直接跑 ffmpeg（其余节点一模一样）
    old = CACHE / "_audit_deband_old.png"
    cmd = comp.build_cmd(pr, CACHE / "_audit_deband_tmp.mp4", profile="preview")
    vf_i = cmd.index("-filter_complex")
    cmd[vf_i + 1] = cmd[vf_i + 1].replace(",gradfun=1.2:16", "")
    cmd = [a for a in cmd]
    # 换成单帧 PNG 输出
    keep_end = []
    skip = False
    for a in cmd:
        if a in ("-c:v", "-preset", "-crf", "-movflags", "-pix_fmt", "-r", "-g", "-b:v"):
            skip = True
            keep_end.append(None)
            continue
        if skip and not a.startswith("-"):
            skip = False
            continue
        keep_end.append(a)
    cmd_old = [a for a in keep_end if a is not None]
    out_i = len(cmd_old) - 1
    cmd_old[out_i] = str(old)
    cmd_old = cmd_old[:out_i] + ["-frames:v", "1", "-pix_fmt", "rgb24", str(old)]
    subprocess.run(cmd_old, capture_output=True, text=True)
    ok(old.exists(), "旧版对照帧生成")

    p_plain = plateaus(plain)
    p_new = plateaus(graded)
    p_old = plateaus(old) if old.exists() else (0, 0, 0)
    print(f"      平台段数：无调色 {p_plain[0]} ｜ 旧版(去 gradfun) {p_old[0]} ｜ 新版 {p_new[0]}")
    print(f"      最长平台：无调色 {p_plain[1]} ｜ 旧版 {p_old[1]} ｜ 新版 {p_new[1]}")
    print(f"      过渡段层数：旧版 {p_old[2]} ｜ 新版 {p_new[2]}")
    ok(p_new[0] <= max(2, p_old[0] // 2), "新版台阶段数减半", p_new)
    ok(p_new[1] <= p_old[1], "最长平台不增", f"{p_new[1]} vs {p_old[1]}")
    ok(p_new[2] > p_old[2], "过渡段层数变多（抖动生效）", f"{p_new[2]} vs {p_old[2]}")


def seg3() -> None:
    print("[3] 实拍成片")
    if not (SRC_REAL and os.path.exists(SRC_REAL)):
        print("      跳过：没设 PIGCUT_SAMPLE（实拍样片是私有的，不进仓库）")
        return
    comp = C.Compositor(ROOT, CACHE, None)
    out = CACHE / "_audit_deband_real.png"
    # src_in=1200 / 第 20 帧：必须落在片段时长内（dur=60 帧 = 2.4 s），否则内存里就是黑帧
    pr = mkproj(SRC_REAL, src_in=1200, contrast=1.2, saturation=1.15)
    ok(comp.render_still_sync(pr, 20, out, canvas=(640, 360), proxy=False, timeout=150)
       and out.exists(), "实拍调色渲帧成功")
    if out.exists():
        im = Image.open(out)
        ok(im.size == (640, 360), "画幅 640x360", im.size)
        g = np.asarray(im.convert("L"))
        ok(float(g.std()) > 8, "画面不是纯色", f"std={g.std():.1f}")


if __name__ == "__main__":
    OUTD.mkdir(parents=True, exist_ok=True)
    seg()
    seg2()
    seg3()
    print(f"\n合计 {len(PASS)}/{len(PASS) + len(FAIL)} PASS")
    if FAIL:
        print("FAIL:", FAIL)
    sys.exit(0 if not FAIL else 1)
