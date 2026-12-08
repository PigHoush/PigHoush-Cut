"""生成 3 条演示素材（H.264 1280x720 25fps 5s），给预览/素材库用。
真实剪辑片源接上后可以删掉，media.py 只在文件存在时才挂 src。"""
import subprocess, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "assets" / "samples"
OUT.mkdir(exist_ok=True)

SPECS = [
    ("C01_院景_全景.mp4", "smptebars"),
    ("C02_廊下_中景.mp4", "testsrc2"),
    ("C03_李景洲_特写.mp4", "rgbtestsrc"),
]

for name, src in SPECS:
    dst = OUT / name
    if dst.exists():
        print("skip", dst.name)
        continue
    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
           "-f", "lavfi", "-i", f"{src}=size=1280x720:rate=25:duration=5",
           "-pix_fmt", "yuv420p", "-c:v", "libx264", "-preset", "veryfast",
           "-crf", "20", str(dst)]
    subprocess.run(cmd, check=True)
    print("made", dst.name, f"{dst.stat().st_size/1e6:.1f} MB")
print("done ->", OUT)
