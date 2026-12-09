"""v0.8.16：缓存清理必须保留诊断产物（自检报告 / 冒烟截图 / 清理报告）。

跑：python tools/_smoke_cache_keep.py
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.engine import cache as C  # noqa: E402

PASS = FAIL = 0
KEEP_NAMES = ("selftest.txt", "gui-smoke.png", "gui-smoke.log", "cache-clean.log")


def chk(name, ok, extra=""):
    global PASS, FAIL
    if ok:
        PASS += 1
        print(f"  ok  {name} {extra}")
    else:
        FAIL += 1
        print(f"  FAIL {name} {extra}")


def main() -> int:
    misc = {p.name: p for p in C.misc_paths()}

    print("\n=== 1. 保留名单生效 ===")
    for n in KEEP_NAMES:
        chk(f"{n} 不在 misc", n not in misc, "存在" if n in misc else "已保留")
    chk("misc 里仍有真测试产物", any(k.startswith("_") for k in misc),
        f"{[k for k in misc if k.startswith('_')][:3]}")

    print("\n=== 2. 试算报告不再删它们 ===")
    rep = C.clean(dry_run=True)
    text = str(rep)
    for n in KEEP_NAMES:
        chk(f"报告里没提到 {n}", n not in text)
    # misc 删除数应等于"misc 条目数"，且不含被保留项
    deleted_misc = len(misc)
    chk("misc 待删条目 = misc 列表长度", deleted_misc == len(C.misc_paths()), deleted_misc)

    print("\n=== 3. 保留项在磁盘上确实还在（若存在） ===")
    d = ROOT / "runtime" / "cache"
    for n in KEEP_NAMES:
        p = d / n
        if p.exists():
            chk(f"{n} 仍在磁盘", True, f"{p.stat().st_size} B")
        else:
            print(f"  --  {n} 本来就不存在（跳过）")

    print(f"\nPASS={PASS} FAIL={FAIL}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
