"""重建回归共用的测试素材（runtime/cache/_* 样片）。

背景：2026-12-08 清理 runtime/cache 时把一批公用样片一起删了，
_smoke_export / _smoke_tmpl / _smoke_kf / _smoke_proxy / _smoke_smart_track
等用例因为找不到样片而渲出全黑 / 跟踪失败。本脚本按用例实际读取的规格重新生成。

python tools/_make_fixtures.py
"""
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / "runtime" / "cache"
CACHE.mkdir(parents=True, exist_ok=True)
FF = "ffmpeg"


def enc(out, lavfi, dur, extra=None):
    cmd = [FF, "-y", "-v", "error", "-f", "lavfi", "-i", lavfi]
    if extra:
        cmd += extra
    cmd += ["-t", f"{dur}", "-c:v", "libx264", "-preset", "ultrafast",
            "-pix_fmt", "yuv420p", str(out)]
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8")
    if r.returncode != 0:
        print(f"  失败 {out.name}: {r.stderr[-400:]}")
        return False
    print(f"  ok  {out.name}  {out.stat().st_size / 1024:.0f} KB")
    return True


JOBS = [
    # _smoke_tmpl / _smoke_export / _smoke_xfade 用：720p 红/蓝 1s
    (CACHE / "_xa_red.mp4", "color=c=red:s=1280x720:r=25:d=1.0", 1.0),
    (CACHE / "_xb_blue.mp4", "color=c=blue:s=1280x720:r=25:d=1.0", 1.0),
    # 中性灰渐变：暖调/冷调/暗角判断需要「灰底 + 中心亮」的稳定底
    (CACHE / "_xg_gray.mp4",
     "color=c=gray:s=1280x720:r=25:d=3.0", 3.0),
    # 1080p 红/蓝：多机位、跟踪、复合片段
    (CACHE / "_probe_red_1080.mp4", "color=c=red:s=1920x1080:r=25:d=10", 10),
    (CACHE / "_probe_blue_1080.mp4", "color=c=blue:s=1920x1080:r=25:d=10", 10),
    # 720p 静态背景（代理/导出/变速）
    (CACHE / "_probe_bg_720.mp4",
     "color=c=gray:s=1280x720:r=25:d=10", 10),
    # 720p 动态画面（关键帧签名 / 跟踪：必须有画面变化）
    (CACHE / "_probe_dyn_720.mp4", "testsrc2=s=1280x720:r=25:d=10", 10),
]


def audio_fixtures():
    """导出类用例要的 48k 立体声 AAC 对白音，以及 ai_test 的 voice/scene_demo。"""
    ok = True
    tone = CACHE / "_exp_tone.m4a"
    r = subprocess.run([FF, "-y", "-v", "error", "-f", "lavfi",
                        "-i", "sine=frequency=440:sample_rate=48000:duration=10",
                        "-ac", "2", "-c:a", "aac", "-b:a", "192k", str(tone)],
                       capture_output=True, text=True, encoding="utf-8")
    print(("  ok  " if r.returncode == 0 else "  失败 ")
          + f"{tone.name}  {tone.stat().st_size / 1024:.0f} KB"
          if tone.exists() else "  失败 _exp_tone.m4a")
    ok = ok and r.returncode == 0

    ai = CACHE / "ai_test"
    ai.mkdir(parents=True, exist_ok=True)
    voice = ai / "voice.wav"
    r = subprocess.run([FF, "-y", "-v", "error", "-f", "lavfi",
                        "-i", "sine=frequency=300:sample_rate=16000:duration=10",
                        "-ac", "1", "-c:a", "pcm_s16le", str(voice)],
                       capture_output=True, text=True, encoding="utf-8")
    ok = ok and r.returncode == 0
    demo = ai / "scene_demo.mp4"
    r = subprocess.run(
        [FF, "-y", "-v", "error",
         "-f", "lavfi", "-t", "4", "-i", "color=c=0x2C3E5A:s=1280x720:r=25",
         "-f", "lavfi", "-t", "6", "-i", "color=c=0x8A5A2C:s=1280x720:r=25",
         "-i", str(voice),
         "-filter_complex", "[0:v][1:v]concat=n=2:v=1:a=0[v]",
         "-map", "[v]", "-map", "2:a", "-t", "10",
         "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
         "-c:a", "aac", "-b:a", "96k", str(demo)],
        capture_output=True, text=True, encoding="utf-8")
    print(f"  {'ok' if r.returncode == 0 else '失败'}  ai_test/voice.wav + scene_demo.mp4")
    return ok and r.returncode == 0


def matte_fixture():
    """_smoke_smart_track 的「已有抠像缓存供回填」需要 runtime/cache/matte 下有一个 webm。"""
    d = CACHE / "matte"
    d.mkdir(parents=True, exist_ok=True)
    out = d / "_smoke_fixture.webm"
    r = subprocess.run([FF, "-y", "-v", "error", "-f", "lavfi",
                        "-i", "color=c=gray:s=640x480:r=25:d=2",
                        "-vf", "format=yuva420p",
                        "-c:v", "libvpx-vp9", "-pix_fmt", "yuva420p", str(out)],
                       capture_output=True, text=True, encoding="utf-8")
    print(("  ok  " if r.returncode == 0 else "  失败 ")
          + f"matte/{out.name}")
    return r.returncode == 0


def long_audio_fixtures():
    """p6 的 300s 长样片、v0780 的 60s 立体声诊断样本（都必须是有真人声的内容）。"""
    ok = True
    ai = CACHE / "ai_test"
    voice = ai / "voice.wav"

    # voice.wav 必须是那三段中文台词（系统 Huihui 音色），p6 第 6 节真模型要认出「黄瓜/后院」
    ps = ROOT / "tools" / "_ai_fixture.ps1"  # 系统 TTS 生成三段中文台词
    r = subprocess.run(["pwsh", "-NoProfile", "-ExecutionPolicy", "Bypass",
                        "-File", str(ps)], capture_output=True, text=True,
                       encoding="utf-8")
    print(f"  {'ok' if r.returncode == 0 else '失败'}  ai_test/voice.wav（系统 TTS 三段台词）")
    ok = ok and r.returncode == 0

    # 300s：5 段各 60s（把 voice.wav 循环铺满）+ 4 段 1s 静音 → 切点应落在 61/123/185/247
    seg = ai / "_seg60.wav"
    sil = ai / "_sil1.wav"
    subprocess.run([FF, "-y", "-v", "error", "-i", str(voice),
                    "-af", "aloop=loop=-1:size=2000000000,atrim=0:60",
                    "-c:a", "pcm_s16le", str(seg)],
                   capture_output=True, text=True)
    subprocess.run([FF, "-y", "-v", "error", "-f", "lavfi", "-t", "1",
                    "-i", "anullsrc=r=16000:cl=mono", "-c:a", "pcm_s16le",
                    str(sil)], capture_output=True, text=True)
    five = ai / "voice_5min.wav"
    args = [FF, "-y", "-v", "error"]
    for _ in range(5):
        args += ["-i", str(seg)]
    for _ in range(4):
        args += ["-i", str(sil)]
    args += ["-filter_complex",
             "[0:a][5:a][1:a][6:a][2:a][7:a][3:a][8:a][4:a]"
             "concat=n=9:v=0:a=1,atrim=0:300[out]",
             "-map", "[out]", "-c:a", "pcm_s16le", str(five)]
    r = subprocess.run(args, capture_output=True, text=True, encoding="utf-8")
    print(f"  {'ok' if r.returncode == 0 else '失败'}  ai_test/voice_5min.wav 300s")
    ok = ok and r.returncode == 0
    for p in (seg, sil):
        p.unlink(missing_ok=True)

    # 60s 44.1k 立体声：必须取自成片里有对白的片段（人声能量 > 伴奏）
    src = Path(os.environ.get("PIGCUT_SAMPLE", ""))  # 私有成片不进仓库；没设就跳过这一项
    d = CACHE / "_diag_vocals"
    d.mkdir(parents=True, exist_ok=True)
    s60 = d / "sample_60_30.wav"
    if src.is_file():
        r = subprocess.run([FF, "-y", "-v", "error", "-ss", "140", "-i", str(src),
                            "-t", "60", "-ac", "2", "-ar", "44100",
                            "-c:a", "pcm_s16le", str(s60)],
                           capture_output=True, text=True, encoding="utf-8")
        print(f"  {'ok' if r.returncode == 0 else '失败'}  _diag_vocals/sample_60_30.wav")
        ok = ok and r.returncode == 0
    else:
        print("  ! 没设 PIGCUT_SAMPLE，跳过 _diag_vocals/sample_60_30.wav（只有 v0780 需要它）")
    return ok


def main():
    ok = True
    print("重建测试素材：")
    for path, lavfi, dur in JOBS:
        if not enc(path, lavfi, dur, None):
            ok = False
    ok = audio_fixtures() and ok
    ok = long_audio_fixtures() and ok
    ok = matte_fixture() and ok
    print("完成" if ok else "有失败项")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
