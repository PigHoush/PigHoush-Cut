"""v0.8.15 文档 + 版本号：撤销栈深度进 config.json。"""
import pathlib

C = pathlib.Path(r"D:\PigHoush Tools\PigHoush Cut")


def rd(p):
    return (C / p).read_text(encoding="utf-8", newline="")


def wr(p, s, crlf):
    (C / p).write_text(s, encoding="utf-8", newline="\r\n" if crlf else "\n")


def crlf_of(p):
    return b"\r\n" in (C / p).read_bytes()[:300]


# 1. ENGINE_TAG
P = "app/engine/compositor.py"
c = crlf_of(P)
s = rd(P).replace("\r\n", "\n")
s = s.replace(
 'ENGINE_TAG = "v0.8.14"  # v0.8.14 画布/背景改动进撤销栈：',
 'ENGINE_TAG = "v0.8.15"  # v0.8.15 撤销栈深度收进 config.json：`undo_depth`（默认 200，夹 20–5000，env PIGCUT_UNDO_DEPTH 可覆盖），'
 '两个 UndoStack 创建点都读它，坏值/空值不崩；tools\\_smoke_undo_depth.py 15 项；'
 'v0.8.14 画布/背景改动进撤销栈：', 1)
wr(P, s, c)
print("[1] ENGINE_TAG -> v0.8.15")

# 2. CHANGELOG
CH = """### v0.8.15 · 撤销栈深度进 config.json（2026-12-09）

`UndoStack(depth=200)` 写死在 `app\\model\\commands.py`，两个创建点（`MainWindow.load_project`、
`TimelineView.__init__`）都用默认值。200 对一条片子够用，但深度是"手感"参数，按 PigHoush 的老规矩
（能改的东西只写 config.json）收进去：

- `config.json` 新增 `undo_depth`（默认 200）；`app\\config.py` 新增 `num(field, default, lo, hi)`
  —— 空值、写错的字母、负数一律退回默认或夹取，不让程序崩在上。
- 夹取范围 **20–5000**：低于 20 会一剪就丢历史，再高纯属占内存（每条命令只存引用，实际占用很小）。
- 环境变量 `PIGCUT_UNDO_DEPTH` 优先于文件（脚本/构建临时覆盖）。
- 两个创建点改读 `config.num("undo_depth", 200, 20, 5000)`。

回归 `tools\\_smoke_undo_depth.py` **15/15 PASS**：默认 200、读 50、10→夹 20、99999→夹 5000、
"abc"→回 200、`" 120 "`→120、缺字段→200、env 盖文件、压 60 条只留 50（且留下的是最新 10+）、
真窗口 `load_project` 后栈深随 config 变（120 → 40）。
另跑 basicedit 61/61、画布 UI 19/19、`--selftest` 8 项缺 0。

"""
P = "CHANGELOG.md"
c = crlf_of(P)
s = rd(P).replace("\r\n", "\n")
anchor = "### v0.8.14 · 画布/背景改动进撤销栈"
assert anchor in s
s = s.replace(anchor, CH + anchor, 1)
wr(P, s, c)
print("[2] CHANGELOG ok")

# 3. README
P = "README.md"
c = crlf_of(P)
s = rd(P).replace("\r\n", "\n")
old = "**最新：v0.8.14** · 画布与背景改动进撤销栈。"
new = ("**最新：v0.8.15** · 撤销栈深度收进 `config.json` 的 `undo_depth`（默认 200，夹 20–5000，"
       "`PIGCUT_UNDO_DEPTH` 可覆盖）；`config.num()` 对空值/坏值/越界一律兜底，不让手改配置把程序弄崩。"
       " 前序：**v0.8.14** · 画布与背景改动进撤销栈。")
assert old in s
s = s.replace(old, new, 1)
wr(P, s, c)
print("[3] README ok")

# 4. 开发日志
DEV = """## 2026-12-09 · v0.8.15 撤销栈深度进 config.json

**起因**：`UndoStack(depth=200)` 写死，两个创建点（`MainWindow.load_project`、`TimelineView.__init__`）
都吃默认值。用户此前说过"200 够了"，但既然基座在收口，这个"手感参数"就该能改。

**改动**：
1. `app\\config.py` 加 `num(field, default, lo, hi)` + `undo_depth` 字段 + `PIGCUT_UNDO_DEPTH`。
   `num()` 对空值 / 非数字 / 越界统一兜底（`int(float(raw))` 兼容 "120" 与 120.0 写法）。
2. `main_window.py` 3253 改 `UndoStack(depth=self._undo_depth())`，新增 `_undo_depth()`（import 失败也回 200）。
3. `timeline.py` 同款改法。
4. `commands.py` 类注释同步。

**实测**（`tools\\_smoke_undo_depth.py`，15 项）：默认 200 / 读 50 / 10→20 / 99999→5000 / "abc"→200 /
" 120 "→120 / 缺字段→200 / env 覆盖 / 压 60 条留 50 且留最新 / 真窗口按 config 变 120→40。

**回归**：basicedit 61/61、画布 UI 19/19、`--selftest` 8 项缺 0。

"""
P = "docs/开发日志.md"
c = crlf_of(P)
s = rd(P).replace("\r\n", "\n")
s = DEV + s
wr(P, s, c)
print("[4] 开发日志 ok")
