"""v0.8.16：Cut 缓存清理保留诊断产物（selftest / gui-smoke / cache-clean.log）。"""
import pathlib
import shutil

C = pathlib.Path(r"D:\PigHoush Tools\PigHoush Cut")
BK = C / "backups" / "20261210_cache_keep_before"
BK.mkdir(parents=True, exist_ok=True)
shutil.copy2(C / "app/engine/cache.py", BK / "cache.py")
print("备份:", [x.name for x in BK.iterdir()])

P = C / "app/engine/cache.py"
crlf = b"\r\n" in P.read_bytes()[:300]
s = P.read_text(encoding="utf-8", newline="").replace("\r\n", "\n")

old = '''# 这些顶层项永远不碰：legacy 是搬过来的历史残留证据
MISC_KEEP = {"legacy"}'''
new = '''# 这些顶层项永远不碰：legacy 是搬过来的历史残留证据。
# v0.8.16 还加了三个"诊断产物"：它们是 --selftest / --gui-smoke / --clean-cache 自己写的报告，
# 固定文件名、每次覆盖，不会累积；但 misc 的天数策略是 0，一键清理会把刚生成的报告顺手删掉，
# 用户回头想看时已经没了（实测 16 个 misc 条目里就有这 4 个）。
MISC_KEEP = {
    "legacy",
    "selftest.txt",      # --selftest 报告
    "gui-smoke.png",     # --gui-smoke 截图
    "gui-smoke.log",     # --gui-smoke 日志
    "cache-clean.log",   # --clean-cache 报告
}'''
assert old in s
s = s.replace(old, new, 1)
P.write_text(s, encoding="utf-8", newline="\r\n" if crlf else "\n")
print("cache.py 改完")

# ENGINE_TAG
P = C / "app/engine/compositor.py"
crlf = b"\r\n" in P.read_bytes()[:300]
s = P.read_text(encoding="utf-8", newline="").replace("\r\n", "\n")
old = 'ENGINE_TAG = "v0.8.15"  # v0.8.15 撤销栈深度收进 config.json'
new = ('ENGINE_TAG = "v0.8.16"  # v0.8.16 缓存清理不再删自己的报告：MISC_KEEP 加 selftest.txt / gui-smoke.png / '
       'gui-smoke.log / cache-clean.log（固定名、覆盖不累积，但 misc 天数为 0 会被顺手清掉）；'
       'v0.8.15 撤销栈深度收进 config.json')
assert old in s
s = s.replace(old, new, 1)
P.write_text(s, encoding="utf-8", newline="\r\n" if crlf else "\n")
print("ENGINE_TAG -> v0.8.16")
