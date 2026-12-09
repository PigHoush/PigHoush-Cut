"""v0.8.15：撤销栈深度做成 config.json 字段（undo_depth）。"""
import json
import pathlib
import shutil

C = pathlib.Path(r"D:\PigHoush Tools\PigHoush Cut")
BK = C / "backups" / "20261209_undo_before"
BK.mkdir(parents=True, exist_ok=True)
for rel in ["app/config.py", "app/ui/main_window.py", "app/ui/timeline.py", "config.json", "app/model/commands.py"]:
    dst = BK / rel.replace("/", "_")
    if (C / rel).exists():
        shutil.copy2(C / rel, dst)
print("备份:", sorted(x.name for x in BK.iterdir()))


def rd(p):
    return (C / p).read_text(encoding="utf-8", newline="")


def wr(p, s, crlf):
    (C / p).write_text(s, encoding="utf-8", newline="\r\n" if crlf else "\n")


def crlf_of(p):
    return b"\r\n" in (C / p).read_bytes()[:300]


# ---------- 1. config.py ----------
P = "app/config.py"
c = crlf_of(P)
s = rd(P).replace("\r\n", "\n")
s = s.replace(
"""- `cache_max_mb`      缓存体积上限（0 = 不限；超了从最旧的孤儿文件删）
""",
"""- `cache_max_mb`      缓存体积上限（0 = 不限；超了从最旧的孤儿文件删）
- `undo_depth`        撤销栈深度（默认 200；夹到 20–5000，太小会一剪就丢历史）
""", 1)
s = s.replace(
"""    "cache_max_mb": 0,
}""",
"""    "cache_max_mb": 0,
    "undo_depth": 200,
}""", 1)
s = s.replace(
"""    "PIGCUT_CACHE_MAX_MB": "cache_max_mb",
}""",
"""    "PIGCUT_CACHE_MAX_MB": "cache_max_mb",
    "PIGCUT_UNDO_DEPTH": "undo_depth",
}""", 1)
s = s.replace(
"""def path(field: str) -> Path:""",
"""def num(field: str, default: int = 0, lo: int = 0, hi: int = 10 ** 9) -> int:
    \"\"\"取整数型字段；空值/坏值退回 default，结果夹在 [lo, hi]。

    config.json 是给人手改的，写错一个字母不该让程序崩在上。
    \"\"\"
    raw = str(load().get(field, default) or "").strip().strip('"')
    try:
        v = int(float(raw)) if raw else int(default)
    except Exception:              # noqa: BLE001
        v = int(default)
    return max(lo, min(hi, v))


def path(field: str) -> Path:""", 1)
wr(P, s, c)
print("[1] config.py ok")

# ---------- 2. main_window.py ----------
P = "app/ui/main_window.py"
c = crlf_of(P)
s = rd(P).replace("\r\n", "\n")
old = "        self.view.undo_stack = UndoStack()\n"
new = "        self.view.undo_stack = UndoStack(depth=self._undo_depth())\n"
assert s.count(old) == 1, s.count(old)
s = s.replace(old, new, 1)
# 新增 _undo_depth() helper：插到 _on_undo_changed 附近（view 上），这里放 MainWindow 类里
anchor = "    def _undo_edit(self):\n"
helper = '''    def _undo_depth(self) -> int:
        """v0.8.15：撤销栈深度读 config.json 的 `undo_depth`（默认 200，夹到 20–5000）。"""
        try:
            from .. import config as _cfg
            return _cfg.num("undo_depth", 200, 20, 5000)
        except Exception:                     # noqa: BLE001
            return 200

'''
assert s.count(anchor) == 1
s = s.replace(anchor, helper + anchor, 1)
wr(P, s, c)
print("[2] main_window.py ok")

# ---------- 3. timeline.py ----------
P = "app/ui/timeline.py"
c = crlf_of(P)
s = rd(P).replace("\r\n", "\n")
old = "        self.undo_stack = UndoStack()\n"
new = ("        try:\n"
       "            from .. import config as _cfg\n"
       "            _depth = _cfg.num(\"undo_depth\", 200, 20, 5000)\n"
       "        except Exception:                 # noqa: BLE001\n"
       "            _depth = 200\n"
       "        self.undo_stack = UndoStack(depth=_depth)\n")
assert s.count(old) == 1
s = s.replace(old, new, 1)
wr(P, s, c)
print("[3] timeline.py ok")

# ---------- 4. commands.py 注释 ----------
P = "app/model/commands.py"
c = crlf_of(P)
s = rd(P).replace("\r\n", "\n")
s = s.replace('"""线性撤销栈；不做分支。深度 200，够剪一条片。"""',
              '"""线性撤销栈；不做分支。深度来自 config.json `undo_depth`（默认 200），夹到 20–5000。"""', 1)
wr(P, s, c)
print("[4] commands.py ok")

# ---------- 5. config.json ----------
P = "config.json"
raw = json.loads((C / P).read_text(encoding="utf-8"))
raw["undo_depth"] = 200
(C / P).write_text(json.dumps(raw, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
print("[5] config.json ok ->", sorted(raw))
