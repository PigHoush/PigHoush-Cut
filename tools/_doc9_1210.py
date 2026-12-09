"""v0.8.16 文档三处（CHANGELOG / README / 开发日志）。"""
import pathlib

C = pathlib.Path(r"D:\PigHoush Tools\PigHoush Cut")


def rd(p):
    return (C / p).read_text(encoding="utf-8", newline="")


def wr(p, s):
    (C / p).write_text(s, encoding="utf-8", newline="")


def check(p, tag):
    raw = (C / p).read_bytes()
    txt = raw.decode("utf-8")
    crlf = txt.count("\r\n")
    diff = txt.count("\r\r\n")
    lone = txt.count("\n") - crlf
    print(f"  {tag}: {len(raw)} B, CRLF={crlf}, 孤立LF={lone}, 双CR={diff}")


# ---------- CHANGELOG ----------
P = "CHANGELOG.md"
s = rd(P)
entry = """### v0.8.16 · 缓存清理不再误删自检/截图/清理报告（2026-12-10）

一键清理会把自己的"体检报告"删掉 —— `--clean-cache --dry-run` 的「未归类」列表里躺着
`selftest.txt`、`gui-smoke.png`、`gui-smoke.log`、`cache-clean.log` 四个文件。这些是 v0.8.12
把自检和抓图收进 `runtime\\cache` 之后产生的，`MISC_KEEP` 当时只认 `legacy` 一种，于是它们被当成
测试残留：点一次清理，报告没了，下次连"上次清理删了什么"都查不到。

改法只有一行 —— `MISC_KEEP` 从 `{"legacy"}` 扩到 5 项，把四个诊断产物按文件名认领：

- `selftest.txt`、`gui-smoke.png`、`gui-smoke.log`、`cache-clean.log`

`MISC_KEEP` 是 `_claimed_names()` 的排除表，认领之后它们既不算「未归类」，也不会被
`purge` 带走；`legacy` 目录仍按目录认领。

实测 `--clean-cache --dry-run`：未归类从 **16 个 / 16.0 MB → 12 个 / 15.9 MB**，剩下的是真正
的测试残留（`_` 开头的临时目录与片）。`tools\\_smoke_cache_keep.py` **14/14 PASS**：四个名字都不在
`misc` 列表里、清理报告不提它们、`misc` 待删条目数 == 扫描列表长度、清完后四个文件仍在磁盘
（605 B / 73,803 B / 186 B / 712 B 原件未动）。

顺带：`启动 PigHoush Cut.bat` 末尾的 `pause` 去掉（106 → 104 B）。

"""
anchor = "### v0.8.15 · 撤销栈深度进 config.json（2026-12-09）"
assert s.count(anchor) == 1
s = s.replace(anchor, entry + anchor, 1)
wr(P, s)
check(P, "CHANGELOG")

# ---------- README ----------
P = "README.md"
s = rd(P)
old = "**最新：v0.8.15**"
assert s.count(old) == 1
new = ("**最新：v0.8.16** · 缓存清理不再误删自检/截图/清理报告：`MISC_KEEP` 从 1 项扩到 5 项，"
       "`selftest.txt` / `gui-smoke.png` / `gui-smoke.log` / `cache-clean.log` 不再进「未归类」"
       "（dry-run 未归类 16 个 / 16.0 MB → 12 个 / 15.9 MB），`_smoke_cache_keep.py` 14/14；"
       "启动 bat 去掉末尾 `pause`。 前序：**v0.8.15**")
s = s.replace(old, new, 1)
wr(P, s)
check(P, "README")

# ---------- 开发日志 ----------
P = r"docs\开发日志.md"
s = rd(P)
entry = """## 2026-12-10 · v0.8.16 缓存清理不再误删自检/截图/清理报告

**起因**：基座收口做完 C（v0.8.13 缓存治理）之后，`--clean-cache --dry-run` 的「未归类」里还能看到
`selftest.txt`、`gui-smoke.png`、`gui-smoke.log`、`cache-clean.log` —— 都是 v0.8.12 把自检/抓图
收进 `runtime\\cache` 之后落的盘。`MISC_KEEP` 只认 `legacy`，所以它们被当测试残留，一键清理会把
报告连同"上次清理记录"一起删掉。

**改动**：
1. `app\\engine\\cache.py` 的 `MISC_KEEP` 从 `{"legacy"}` 扩为
   `{"legacy","selftest.txt","gui-smoke.png","gui-smoke.log","cache-clean.log"}`，加注释说明来源。
2. `ENGINE_TAG` 改 `v0.8.16`。
3. `启动 PigHoush Cut.bat` 去掉末尾 `pause`。

**实测**：dry-run 未归类 16 个 / 16.0 MB → 12 个 / 15.9 MB；`tools\\_smoke_cache_keep.py`
14 项全过（4 个名字不在 misc、报告不提、misc 待删数 == 列表长、清完 4 个文件仍在）。

"""
s = entry + s
wr(P, s)
check(P, "开发日志")
print("done")
