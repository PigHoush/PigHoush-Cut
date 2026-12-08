"""调色 banding 实验（v0.7.105 前置诊断，2026-12-08）。

输入：16-bit 灰阶渐变（横向 0→65535），以及真实成片帧（测去台阶是否磨细节）。

比较 5 条链（参数取「能明显看出台阶」的中等调色）：
  A 8bit-base    format=yuv420p                                  基线量化
  B 8bit-grade   8bit + eq/colortemperature/colorbalance        现行做法
  C 8bit+gradfun B + gradfun=1.2:16                              快速去台阶
  D 8bit+deband  B + deband 四阈值 0.02 / range 16               ffmpeg 标准 deband
  E 10bit        yuv444p10le 上调色, zscale d=2(误差扩散) 回 8bit

指标只统计「未被截断」的中间段（输出值 16..240），避免黑端/白端平台污染：
  levels    该段不同亮度值个数
  plateaus  该段连续 >=6px 同值平台段数（台阶主体）
  maxrun    该段最长平台
  detail    真实帧 Laplacian 方差（相对 B 掉 >15% 判磨细节）

用法：python -u tools\\_audit_banding_1208.py
"""
import itertools
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

import numpy as np
import cv2
from PIL import Image

FF = os.environ.get("PIGCUT_FFMPEG") or "ffmpeg"  # PATH 里没有就把 PIGCUT_FFMPEG 指向 ffmpeg.exe
OUT = os.path.join(HERE, "runtime", "cache", "_bandtest")
SRC_MP4 = os.environ.get("PIGCUT_SAMPLE", "")  # 可选的实拍样片，留空则跳过「细节是否被磨」一行

GRADE = ("eq=brightness=0.0000:contrast=1.350:saturation=1.200,"
         "colortemperature=temperature=7100,"
         "colorbalance=gm=-0.0800:bm=0.0200")

CHAINS = {
    "A_8bit_base":    "format=yuv420p",
    "B_8bit_grade":   "format=yuv420p," + GRADE,
    "C_8bit_gradfun": "format=yuv420p," + GRADE + ",gradfun=1.2:16",
    "D_8bit_deband":  ("format=yuv420p," + GRADE +
                       ",deband=1thr=0.02:2thr=0.02:3thr=0.02:4thr=0.02:range=16"),
    "E_10bit_grade":  ("format=rgb24,zscale=matrixin=709:rangein=full:matrix=709:range=limited:d=2,"
                       + GRADE + ",format=yuv444p10le,zscale=d=2,format=yuv420p"),
    "F_rgb24_gradfun": ("format=rgb24," + GRADE +
                        ",colorchannelmixer=rr=1.0,gradfun=1.2:16"),
}


def mk_gradient(path: str, w: int = 1024, h: int = 720) -> None:
    row = np.clip(np.round(np.arange(w) / (w - 1) * 65535.0), 0, 65535).astype(np.uint16)
    Image.fromarray(np.repeat(row[None, :], h, axis=0)).save(path)


def run(chain: str, src: str, dst: str, extra: list[str] | None = None) -> bool:
    cmd = [FF, "-y", "-hide_banner", "-loglevel", "error",
           "-i", src, "-vf", chain, "-frames:v", "1", "-pix_fmt", "rgb24"]
    if extra:
        cmd += extra
    cmd.append(dst)
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        print("  ffmpeg 失败:", r.stderr.strip().splitlines()[0][:200])
        return False
    return True


def seg_metrics(png: str) -> tuple[int, int, int, int]:
    """返回 (levels, plateaus, maxrun, 段长)；只取中间段 16..240。"""
    g = np.asarray(Image.open(png).convert("L"))
    row = g[g.shape[0] // 2, :]
    lo = int(np.argmax(row >= 16))
    hi = len(row) - 1 - int(np.argmax(row[::-1] <= 240))
    seg = row[lo:hi + 1]
    if seg.size < 8:
        return 0, 0, 0, 0
    runs = [len(list(v)) for _, v in itertools.groupby(seg.tolist())]
    plateaus = sum(1 for r in runs if r >= 6)
    return len(np.unique(seg)), plateaus, max(runs), seg.size


def detail_energy(chain: str, dst: str, t: float = 5.0) -> float | None:
    if not os.path.exists(SRC_MP4):
        return None
    cmd = [FF, "-y", "-hide_banner", "-loglevel", "error", "-ss", f"{t:.3f}",
           "-i", SRC_MP4, "-vf", chain, "-frames:v", "1", "-pix_fmt", "rgb24", dst]
    if subprocess.run(cmd, capture_output=True, text=True).returncode != 0:
        return None
    g = cv2.imread(dst, cv2.IMREAD_GRAYSCALE)
    return None if g is None else float(cv2.Laplacian(g, cv2.CV_32F).var())


def main() -> int:
    os.makedirs(OUT, exist_ok=True)
    grad16 = os.path.join(OUT, "grad16.png")
    mk_gradient(grad16)
    print("源图 16bit 渐变:", grad16)

    print("\n%-16s %7s %8s %7s %8s %10s" % ("链路", "levels", "plateaus", "maxrun", "段长", "detail"))
    print("-" * 66)
    fails, base_det = 0, None
    for name, chain in CHAINS.items():
        dst = os.path.join(OUT, f"{name}.png")
        if not run(chain, grad16, dst):
            fails += 1
            continue
        lv, pl, mr, n = seg_metrics(dst)
        det = detail_energy(chain, os.path.join(OUT, f"{name}_real.png"))
        if name.startswith("B_") and det:
            base_det = det
        dets = "-" if det is None else f"{det:.1f}"
        print("%-16s %7d %8d %7d %8d %10s" % (name, lv, pl, mr, n, dets))

    print("\n判读：plateaus/maxrun 越小越干净；detail 低于 B 的 85% 视为磨细节")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
