"""把 faster-whisper 模型整包下到工程内 runtime\\models\\whisper\\<name>\\

用法：python tools/_dl_whisper.py small
- 只要工程内这一份，下载完不依赖 HF 缓存、不依赖任何外部路径。
- 想换档位直接传别的名字（tiny / base / small / medium / large-v3）。
"""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPO = {
    "tiny": "Systran/faster-whisper-tiny",
    "base": "Systran/faster-whisper-base",
    "small": "Systran/faster-whisper-small",
    "medium": "Systran/faster-whisper-medium",
    "large-v3": "Systran/faster-whisper-large-v3",
}
# faster-whisper（CTranslate2）真正要的四个文件；preprocessor_config.json 此仓库没有，也不需要
FILES = ["config.json", "model.bin", "tokenizer.json", "vocabulary.txt"]


def main():
    name = (sys.argv[1] if len(sys.argv) > 1 else "small").strip()
    if name not in REPO:
        print("不支持的档位:", name, "可选:", ", ".join(REPO))
        return 2
    os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")
    dest = ROOT / "runtime" / "models" / "whisper" / name
    dest.mkdir(parents=True, exist_ok=True)
    from huggingface_hub import snapshot_download
    print("下载", REPO[name], "→", dest)
    snapshot_download(repo_id=REPO[name], local_dir=str(dest),
                      allow_patterns=FILES, max_workers=4)
    size = sum(p.stat().st_size for p in dest.rglob("*") if p.is_file())
    print(f"完成 · {size/1024/1024:.1f} MB · {len(list(dest.iterdir()))} 个文件")
    for f in FILES:
        print(" ", f, "OK" if (dest / f).exists() else "缺失")
    return 0 if all((dest / f).exists() for f in FILES) else 1


if __name__ == "__main__":
    sys.exit(main())
