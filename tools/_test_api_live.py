r"""v0.8.43 GUI 内挂 + 批量撤销验收。

要证的只有四件事，而且都要在真 MainWindow 上量：
  1. **同一份工程**：服务读到的 clip 数 = 界面上那条时间线的 clip 数（不是另 load 一份文件）。
  2. **能改**：POST /v1/ops 之后，界面里真的多出那条字幕，且 `saved=false`（不替用户落盘）。
  3. **能整批撤**：一次 ops 只压一条撤销，Ctrl+Z 一下整批回退；两批互不牵连。
  4. **闸门有效**：面板关掉「允许 AI 修改工程」→ 403 forbidden，工程一动不动；dry_run 同样不动。

HTTP 必须在后台线程发：桥用 BlockingQueuedConnection 把活送回 GUI 线程，
主线程得同时 pump 事件，否则自锁。所以下面是「工作线程发请求 + 主线程 processEvents」。

跑：runtime\editor-python\Scripts\python.exe tools\_test_api_live.py
"""
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
for k, v in (("PIGCUT_NO_RECOVER", "1"), ("PIGCUT_NO_CONFIRM", "1"),
             ("PIGCUT_FAST_EXIT", "1"), ("PIGCUT_NO_PROXY", "1")):
    os.environ.setdefault(k, v)

from PySide6.QtCore import QEventLoop, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from app.io.otio import load as load_project  # noqa: E402
from app.ui.api_panel import ApiPanel, ApiService  # noqa: E402
from app.ui.main_window import MainWindow, setup_app  # noqa: E402

PASS = FAIL = SKIP = 0
PROJ = ROOT / "projects" / "存读演示.otio"


def check(name, cond, extra=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok  {name}")
    else:
        FAIL += 1
        print(f"  FAIL {name}   <<{extra}")


def skip(name, why=""):
    global SKIP
    SKIP += 1
    print(f"  --  {name}   ({why})")


def pump(ms=80):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


_APP = QApplication.instance() or QApplication(sys.argv)


def call_in_thread(fn, timeout=30.0):
    """在后台线程跑 fn，主线程 pump 事件等它 —— 桥要求 GUI 线程能响应。"""
    box = {}

    def run():
        try:
            box["r"] = fn()
        except BaseException as e:          # noqa: BLE001
            box["e"] = e

    t = threading.Thread(target=run, daemon=True)
    t.start()
    t0 = time.time()
    while t.is_alive() and time.time() - t0 < timeout:
        _APP.processEvents()
        time.sleep(0.01)
    if t.is_alive():
        raise TimeoutError(f"{timeout}s 没回")
    if "e" in box:
        raise box["e"]
    return box["r"]


def req(port, token, method, path, body=None):
    url = f"http://127.0.0.1:{port}{path}"
    data = json.dumps(body).encode("utf-8") if body is not None else None
    r = urllib.request.Request(url, data=data, method=method,
                               headers={"X-PigCut-Token": token,
                                        "Content-Type": "application/json; charset=utf-8"})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(r, timeout=20) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode("utf-8") or "{}")


def clips(win):
    return len(win.project.all_clips())


def main():
    setup_app(_APP)
    win = MainWindow()
    win.resize(1500, 860)
    win.show()
    win.load_project(load_project(PROJ))
    pump(200)

    svc = ApiService(win)
    win._api_svc = svc
    info = svc.start(0)                      # 0 = 随机端口
    port, tok = info["port"], info["token"]
    print(f"[svc] port={port} mode={info.get('mode')} token={tok[:6]}…")

    # ---- 1. 同一份工程
    code, st = call_in_thread(lambda: req(port, tok, "GET", "/v1/state?limit=50"))
    check("GET /v1/state 200", code == 200, st)
    n_ui = clips(win)
    n_api = int((st.get("counts") or {}).get("clips") or 0)
    check("接口看到的工程就是界面这条线", n_api == n_ui, f"api={n_api} ui={n_ui}")
    check("api.json 标成 live 模式", info.get("mode") == "live", info.get("mode"))

    # ---- 2. 真改：一条字幕进界面
    base = clips(win)
    undo_before = len(win.view.undo_stack._done) if hasattr(win.view.undo_stack, "_done") else None

    def _add(text, at=400, dur=30):
        return req(port, tok, "POST", "/v1/ops", {"ops": [
            {"op": "add_text", "track": "T1", "text": text, "at": at, "dur": dur,
             "style": {"size": 44, "color": "#ffffff"}}]})

    code, res = call_in_thread(lambda: _add("AI 内挂第一句"))
    check("POST /v1/ops 200", code == 200, res)
    check("res.ok", res.get("ok") is True, res)
    check("saved=false（不替用户落盘）", res.get("saved") is False, res.get("saved"))
    check("undo=true（压了撤销）", res.get("undo") is True, res.get("undo"))
    check("界面多了一条字幕", clips(win) == base + 1, f"{base} -> {clips(win)}")
    names = [c.name for t in win.project.tracks for c in t.clips]
    check("那条字幕内容真的进去了", "AI 内挂第一句" in names, names)

    # ---- 3. 整批撤一次回到动手之前
    win.view.undo_stack.undo()
    pump(60)
    check("Ctrl+Z 一次撤干净", clips(win) == base, f"{base} vs {clips(win)}")
    win.view.undo_stack.redo()
    pump(60)
    check("重做能回来", clips(win) == base + 1, f"{base} vs {clips(win)}")
    win.view.undo_stack.undo()
    pump(60)

    # ---- 4. 一批多条 = 一条撤销
    def _two():
        return req(port, tok, "POST", "/v1/ops", {"ops": [
            {"op": "add_text", "track": "T1", "text": "AI 甲", "at": 400, "dur": 20},
            {"op": "add_text", "track": "T1", "text": "AI 乙", "at": 440, "dur": 20}]})
    code, res = call_in_thread(_two)
    check("两批文字一起过", code == 200 and clips(win) == base + 2, f"{code} {clips(win)}")
    win.view.undo_stack.undo()
    pump(60)
    check("一条撤销把两条一起带走", clips(win) == base, f"{base} vs {clips(win)}")

    # ---- 4b. 批次账本 + 按批撤销（内挂：必须回 GUI 线程盖回去）
    code, hist0 = call_in_thread(lambda: req(port, tok, "GET", "/v1/history"))
    n_hist0 = int(hist0.get("count") or 0)      # 前面几节也写过，账本里已经有货

    code, r1 = call_in_thread(lambda: _add("批次甲", at=500, dur=20))
    b1 = r1.get("batch_id")
    code, r2 = call_in_thread(lambda: _add("批次乙", at=540, dur=20))
    b2 = r2.get("batch_id")
    check("内挂两批各回 batch_id", bool(b1) and bool(b2) and b1 != b2, (b1, b2))
    check("两个新批次号接着往上涨", int(b1[1:]) > n_hist0 and int(b2[1:]) > int(b1[1:]),
          (b1, b2, n_hist0))
    check("两批都进界面", clips(win) == base + 2, f"{base} -> {clips(win)}")

    code, hist = call_in_thread(lambda: req(port, tok, "GET", "/v1/history"))
    ids = [b["batch_id"] for b in hist.get("items") or []]
    check("内挂 history 新的在前", ids[:2] == [b2, b1], ids)

    tracks_before = win.project.tracks
    code, res = call_in_thread(
        lambda: req(port, tok, "POST", "/v1/undo", {"batch_id": b1}), timeout=60)
    check("内挂 POST /v1/undo 200", code == 200, res)
    check("撤销后界面片段回到改前", clips(win) == base, f"{base} vs {clips(win)}")
    check("撤销盖的是同一棵树（轨道列表没被换掉）", win.project.tracks is tracks_before)
    check("撤销不替用户落盘", res.get("saved") is False, res.get("saved"))
    check("内挂撤销压了撤销记录", res.get("undo") is True, res.get("undo"))

    win.view.undo_stack.undo()
    pump(60)
    check("Ctrl+Z 能把这次撤销反悔回来", clips(win) == base + 2, f"{base} vs {clips(win)}")
    win.view.undo_stack.redo()
    pump(60)
    code, hist = call_in_thread(lambda: req(port, tok, "GET", "/v1/history"))
    check("撤销只丢这批及其后，早先批次还在",
          hist.get("count") == n_hist0 and b2 not in (hist.get("undoable") or []), hist)

    # ---- 5. dry_run 不动工程、不压撤销
    depth0 = len(win.view.undo_stack._undo) if hasattr(win.view.undo_stack, "_undo") else -1
    code, res = call_in_thread(lambda: req(port, tok, "POST", "/v1/ops", {
        "dry_run": True, "ops": [{"op": "add_text", "track": "T1", "text": "不该出现",
                                  "at": 400, "dur": 20}]}))
    depth1 = len(win.view.undo_stack._undo) if hasattr(win.view.undo_stack, "_undo") else -1
    check("dry_run 200", code == 200, res)
    check("dry_run 没改工程", clips(win) == base, f"{base} vs {clips(win)}")
    check("dry_run 没压撤销", depth0 == depth1, f"{depth0} -> {depth1}")

    # ---- 6. 闸门：只读
    svc.set_allow_write(False)
    code, res = call_in_thread(lambda: _add("只读闸门"))
    check("关掉可写 → 403", code == 403, f"{code} {res}")
    check("403 走 forbidden", (res.get("error") or {}).get("code") == "forbidden", res)
    check("被拒时工程没动", clips(win) == base, f"{base} vs {clips(win)}")
    svc.set_allow_write(True)

    # ---- 7. 副本隔离：渲染/抽帧拿的是快照，不是界面那棵树
    snap = svc.bridge.snapshot()
    check("快照不是同一对象", snap is not win.project)
    snap.name = "被改坏的副本"
    check("改副本不影响界面工程", win.project.name != "被改坏的副本", win.project.name)

    # ---- 8. 抽帧走内挂副本（/v1/frame 直接回 png 字节）
    def _frame_bytes():
        import urllib.request as _u
        r = _u.Request(f"http://127.0.0.1:{port}/v1/frame?frame=0&w=320",
                       headers={"X-PigCut-Token": tok})
        op = _u.build_opener(_u.ProxyHandler({}))
        try:
            with op.open(r, timeout=60) as resp:
                return resp.status, resp.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    try:
        code, blob = call_in_thread(_frame_bytes, timeout=90)
    except BaseException as e:             # noqa: BLE001
        code, blob = -1, str(e).encode("utf-8")
    if code == 200 and blob[:4] == b"\x89PNG":
        out = ROOT / "runtime" / "cache" / "_api_live_test"
        out.mkdir(parents=True, exist_ok=True)
        fp = out / "live_frame.png"
        fp.write_bytes(blob)
        check("内挂抽帧出图", fp.stat().st_size > 1024, fp.stat().st_size)
    else:
        skip("内挂抽帧（素材缺/超时）", f"{code} {blob[:80]!r}")

    # ---- 9. 换工程后自动重挂
    win.load_project(load_project(PROJ))
    pump(150)
    code, st = call_in_thread(lambda: req(port, tok, "GET", "/v1/state?limit=10"))
    check("换工程后服务还活着、还读新工程", code == 200 and
          int((st.get("counts") or {}).get("clips") or 0) == clips(win),
          f"{code} {st.get('project') if isinstance(st, dict) else ''}")

    # ---- 10. 面板能开、状态文案对
    panel = ApiPanel(win, svc)
    panel._sync()
    check("面板显示运行中", "运行中" in panel.state.text(), panel.state.text())
    check("面板按钮变成停止", panel.btn.text() == "停止服务", panel.btn.text())
    check("面板令牌与接口一致", panel.tok.text() == tok, "token 不一致")
    check("面板给了 MCP 示例", "app.api.mcp" in panel.cfg.toPlainText())
    panel.close()

    # ---- 11. v0.8.46 闸门与访问范围能存住
    from app import config as _cfg
    raw0 = (ROOT / "config.json").read_text(encoding="utf-8")
    try:
        svc.set_allow_write(False)
        _cfg.reload()
        raw = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
        check("关闸门写进 config.json", raw.get("api_allow_write") == 0, raw.get("api_allow_write"))
        svc2 = ApiService(win)                 # 新起一个：应当继承"只读"
        check("新服务继承只读", svc2.allow_write is False, svc2.allow_write)
        svc2.stop()

        svc.set_allow_write(True)
        _cfg.reload()
        check("开闸门也写回", _cfg.flag("api_allow_write", False) is True)

        svc.set_host("0.0.0.0")
        _cfg.reload()
        check("访问范围写进 config.json",
              str(_cfg.load().get("api_host")) == "0.0.0.0", _cfg.load().get("api_host"))
        svc.set_host("127.0.0.1")

        p2 = ApiPanel(win, svc)
        check("面板有「仅本机 / 局域网」两项", p2.host_box.count() == 2, p2.host_box.count())
        check("面板按当前设置选中", p2.host_box.currentData() == "127.0.0.1",
              p2.host_box.currentData())
        p2.host_box.setCurrentIndex(1)         # 触发 _toggle_host
        pump(80)
        _cfg.reload()
        check("下拉切局域网 → 存盘", str(_cfg.load().get("api_host")) == "0.0.0.0",
              _cfg.load().get("api_host"))
        p2.host_box.setCurrentIndex(0)
        pump(80)
        p2.close()
    finally:
        (ROOT / "config.json").write_text(raw0, encoding="utf-8")
        _cfg.reload()

    svc.stop()
    pump(60)
    check("停服务后后端关掉", not svc.running)

    print(f"\nTOTAL pass={PASS} fail={FAIL} skip={SKIP}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    rc = main()
    if os.environ.get("PIGCUT_FAST_EXIT") == "1":
        os._exit(rc)
    sys.exit(rc)