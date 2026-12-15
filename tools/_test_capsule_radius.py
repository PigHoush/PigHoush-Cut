r"""胶囊圆角回归：Qt 遇到 border-radius > 控件半高会整条丢弃，直接画方角，
而且不报错。v0.8.37 之前 GhostBtn 写 16px、实际 28 高，改了几轮都没生效就是这个。

这份用例量真实像素：抓外层卡片图，在按钮矩形上沿顶边扫第一个非底色像素。
方角判 0，圆角判 >0。三种典型控件都要过：
  · GhostBtn（右栏"添加 / 移除末项"这批小按钮）
  · ColorBtn（颜色小方块）
  · TabBtn（右侧七颗页签）

跑：$env:PIGCUT_THEME=dark|light; python tools\_test_capsule_radius.py
"""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("PIGCUT_NO_RECOVER", "1")
os.environ.setdefault("PIGCUT_NO_CONFIRM", "1")

from PySide6.QtCore import QEventLoop, QPoint, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication, QPushButton  # noqa: E402

from app.io.otio import load as load_project  # noqa: E402
from app.ui.inspector import ColorBtn  # noqa: E402
from app.ui.main_window import MainWindow, setup_app  # noqa: E402

PASS = FAIL = 0


def check(name, cond, extra=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok  {name}")
    else:
        FAIL += 1
        print(f"  FAIL {name}   <<{extra}")


def pump(ms=80):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def corner(widget):
    """圆角实际像素偏移：0=方角，>0=圆角（口径见文件头）。"""
    host = widget.parentWidget()
    while host is not None and host.objectName() != "InspectorSection":
        host = host.parentWidget()
    if host is None:
        host = widget.window()
    img = host.grab().toImage()
    o = widget.mapTo(host, QPoint(0, 0))
    x0, y0, w, h = o.x(), o.y(), widget.width(), widget.height()
    if x0 < 2 or y0 < 2 or y0 >= img.height() or x0 + 2 >= img.width():
        return -1
    bg = img.pixelColor(x0 - 3, y0 + 2)
    for dx in range(w // 2):
        if img.pixelColor(x0 + dx, y0) != bg:
            return dx
    return w


def main():
    theme = os.environ.get("PIGCUT_THEME", "dark")
    app = QApplication.instance() or QApplication(sys.argv)
    setup_app(app)
    win = MainWindow()
    win.resize(1600, 900)
    win.show()
    win.load_project(load_project(ROOT / "projects" / "存读演示.otio"))
    pump(200)
    view = win.view
    v1 = view.project.track_by_tag("V1")
    if v1.clips:
        view.selection = {v1.clips[0].id}
        win._refresh_inspector()
    insp = win.inspector

    print(f"== GhostBtn（主题={theme}）==")
    for page in (0, 2, 3):
        insp._switch_page(page)
        pump(60)
        props = [("fx_add", "添加"), ("fx_pop", "移除末项"),
                 ("rf_detect", "检测主体"), ("crop_reset", "恢复满幅")]
        for attr, label in props:
            b = getattr(insp, attr, None)
            if b is None or not b.isVisible():
                continue
            r = corner(b)
            check(f"{label} 是圆角（实测 {r}px / 高 {b.height()}）", r >= 2,
                  f"圆角被 Qt 丢弃，检查 border-radius 是否 > 高度一半")

    print("== 颜色小方块 ==")
    colors = []
    for page in (0, 2, 3):
        insp._switch_page(page)
        pump(60)
        colors += [w for w in insp.findChildren(ColorBtn) if w.isVisible()]
    check("找到颜色按钮", bool(colors), len(colors))
    for c in colors[:3]:
        r = corner(c)
        check(f"颜色块 {c.text()[:12]!r} 是圆角（{r}px）", r >= 2, r)

    print("== 右侧七颗页签 ==")
    tabs = getattr(win, "right_tabs", None)
    if tabs is not None:
        for b in tabs.buttons():
            if b is None or not b.isVisible():
                continue
            r = corner(b)
            check(f"页签 {b.text()} 是圆角（{r}px / 高 {b.height()}）", r >= 2, r)
    else:
        check("找到右侧页签", False)

    # v0.8.46：弹窗是独立顶层窗口，之前没吃主窗 QSS，按钮全是系统方角。
    # 这里补上量：AI 接口面板 + 导出对话框。
    print("== 弹窗（AI 接口面板 / 导出）==")
    try:
        from PySide6.QtWidgets import QDialogButtonBox
        from app.ui.api_panel import open_panel
        from app.ui.export_dialog import ExportDialog

        panel = open_panel(win)
        pump(200)
        for attr, label in (("copy_btn", "复制"), ("btn", "启动/停止")):
            b = getattr(panel, attr, None)
            if b is not None and b.isVisible():
                r = corner(b)
                check(f"面板「{label}」是圆角（{r}px / 高 {b.height()}）", r >= 2, r)
        r = corner(panel.host_box)
        check(f"面板访问范围下拉是圆角（{r}px / 高 {panel.host_box.height()}）", r >= 2, r)
        panel.close()
        pump(80)

        # 导出对话框关窗会把「位置/尺寸/上次选项」记进 QSettings，
        # 用例只是量像素，不能顺手改掉用户导出面板的默认选项 → 前后各存一次。
        from PySide6.QtCore import QSettings
        qs = QSettings("PigHoush", "PigHoushCut")
        _memo_snapshot = {k: qs.value(k) for k in qs.allKeys() if "dlg/export" in k}

        dlg = ExportDialog(win)
        dlg.show()
        pump(250)
        boxes = dlg.findChildren(QDialogButtonBox)
        check("导出对话框有按钮盒", bool(boxes), len(boxes))
        for bb in boxes:
            for b in bb.buttons():
                r = corner(b)
                check(f"导出「{b.text()}」是圆角（{r}px / 高 {b.height()}）", r >= 2, r)
        # 导出对话框关窗会把「位置/尺寸/上次选项」记进 QSettings，
        # 用例只是量像素，不能顺手改掉用户导出面板的默认选项 → 前后各存一次。
        dlg.close()
        pump(80)
        for k, v in _memo_snapshot.items():
            if v is None:
                qs.remove(k)
            else:
                qs.setValue(k, v)
        qs.sync()
    except Exception as e:                     # noqa: BLE001
        check("弹窗圆角可测", False, e)

    print(f"\n结果：{PASS} 通过 / {FAIL} 失败")
    win.hide()
    os._exit(0 if FAIL == 0 else 1)


if __name__ == "__main__":
    main()