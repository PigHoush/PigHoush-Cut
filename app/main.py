"""入口。

- 正常：起 Qt 主窗
- `--selftest`：只查依赖（FFmpeg / libmpv / 模型），不 import Qt 界面，打包后可直接验证。
  --windowed 打包的 exe 没有 stdout，所以同时写一份 `selftest.txt`（可用 PIGCUT_SELFTEST_OUT
  指定路径），构建脚本据此判 0/3。
"""
import os
import sys
from pathlib import Path


def main() -> int:
    if "--version" in sys.argv[1:]:
        from app.engine.compositor import ENGINE_TAG
        print(ENGINE_TAG)
        return 0
    if "--selftest" in sys.argv[1:]:
        from app.selfcheck import format_report, run_checks
        items = run_checks()
        report = format_report(items)
        out = os.environ.get("PIGCUT_SELFTEST_OUT")
        if out:
            target = Path(out)
        else:
            from app.config import path as _cfg_path   # 默认落 runtime\cache，不往工程根丢文件
            target = _cfg_path("selftest_out")
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(report + "\n", encoding="utf-8")
        except Exception:      # noqa: BLE001 —— 写盘失败不该让自检本身崩掉
            pass
        if sys.stdout is not None:
            print(report)
        return 0 if all(i.ok for i in items) else 3
    if "--gui-smoke" in sys.argv[1:]:
        # 打包后验“UI 真能起来”：建主窗 → 跑事件循环 → 抓一张图 → 正常关窗退出。
        # 与 --shot 的区别是不靠 QTimer 里的 win.grab 慢慢等，失败会直接非 0 退出。
        return _gui_smoke()
    from app.ui.main_window import run
    return run()


def _gui_smoke() -> int:
    """免安装包验收用：起主窗、抓图、走 closeEvent 收尾。"""
    argv = sys.argv[1:]
    given = ""
    if "--gui-smoke" in argv:
        i = argv.index("--gui-smoke")
        if len(argv) > i + 1 and not argv[i + 1].startswith("--"):
            given = argv[i + 1]
    if given and not Path(given).suffix:
        given += ".png"        # 传了没扩展名的路径（曾发生过 → 盘根留 0 字节 D:\PigHoush）
    if given:
        out = given
        log = Path(out + ".log")
    else:
        from app.config import path as _cfg_path   # 不给参数就落运行时目录，别污染工程根
        out = str(_cfg_path("gui_smoke"))
        log = _cfg_path("log_dir") / "gui-smoke.log"
    os.environ.setdefault("PIGCUT_NO_CONFIRM", "1")     # 脚本里没人点保存确认
    os.environ.setdefault("PIGCUT_NO_SELFCHECK", "1")
    from PySide6.QtWidgets import QApplication
    from app.ui import palette as pal
    from app.ui.main_window import MainWindow, setup_app
    from app.roots import ROOT

    app = QApplication.instance() or QApplication(sys.argv)
    setup_app(app)
    win = MainWindow()
    win.resize(1600, 900)
    win.show()
    for _ in range(12):
        app.processEvents()
        QApplication.processEvents()
    lines: list[str] = []
    code = 0
    if out:
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        ok = win.grab().save(out)
        size = Path(out).stat().st_size if Path(out).exists() else 0
        lines.append(f"[gui-smoke] 抓图 {out} -> save={ok} size={size}")
        if not (ok and size > 0):
            code = 4
    lines.append(f"[gui-smoke] 轨道 {len(win.project.tracks)} 条，片段 {len(win.project.all_clips())} 条，"
                 f"主题 {pal.THEME}")
    win.close()
    lines.append("[gui-smoke] close() 返回")
    report = "\n".join(lines)
    # windowed 打包的 exe 没有 stdout：日志与截图（.log）写在一起，构建脚本读那边
    try:
        log.parent.mkdir(parents=True, exist_ok=True)
        log.write_text(report + "\n", encoding="utf-8")
    except Exception:      # noqa: BLE001
        pass
    if sys.stdout is not None:
        print(report, flush=True)
    return code


if __name__ == "__main__":
    sys.exit(main())
