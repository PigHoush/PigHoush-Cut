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
    if "--clean-cache" in sys.argv[1:]:
        return _clean_cache()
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


def _opt_value(argv, name: str) -> str:
    """取 `--name value` 里紧跟的值；没给返回空串。"""
    if name not in argv:
        return ""
    i = argv.index(name)
    if len(argv) > i + 1 and not argv[i + 1].startswith("--"):
        return argv[i + 1]
    return ""


def _clean_cache() -> int:
    """命令行清缓存。

    用法：
    `--clean-cache`                 按类默认策略（分段/预览/未归类 7 天，其余 30 天，导出临时全清）
    `--clean-cache --dry-run`       只报告，不删
    `--clean-cache --days 3`        所有类统一按 3 天
    `--clean-cache --all`           全部清空
    `--clean-cache --max-mb 500`    清完仍超 500 MB 就从最旧的孤儿文件继续删
    `--clean-cache --keys segments,preview`   只动指定类

    报告同时写 `runtime\\cache\\cache-clean.log`（windowed 打包的 exe 没有 stdout）。
    """
    from app.config import load as cfg_load, path as cfg_path
    from app.engine import cache as cache_mod

    argv = sys.argv[1:]
    dry = "--dry-run" in argv
    cfg = cfg_load()

    if "--all" in argv:
        days = 0
    else:
        raw_days = _opt_value(argv, "--days")
        if raw_days:
            try:
                days = float(raw_days)
            except ValueError:
                print(f"[clean-cache] --days 不是数字：{raw_days}")
                return 2
        else:
            try:
                keep = float(cfg.get("cache_keep_days") or 0)
            except (TypeError, ValueError):
                keep = 0.0
            days = keep if keep > 0 else None          # 0/空 = 用各类默认

    raw_max = _opt_value(argv, "--max-mb")
    try:
        if raw_max:
            max_mb = float(raw_max)
        else:
            max_mb = float(cfg.get("cache_max_mb") or 0)
    except (TypeError, ValueError):
        max_mb = 0.0

    keys = None
    raw_keys = _opt_value(argv, "--keys")
    if raw_keys:
        keys = [k.strip() for k in raw_keys.split(",") if k.strip()]
        bad = [k for k in keys if k not in cache_mod.KINDS and k != cache_mod.MISC_KEY]
        if bad:
            print(f"[clean-cache] 不认识的类：{', '.join(bad)}；可用："
                  f"{', '.join(list(cache_mod.KINDS) + [cache_mod.MISC_KEY])}")
            return 2

    before_rows = cache_mod.scan()
    res = cache_mod.clean(days=days, max_mb=max_mb, keys=keys, dry_run=dry)

    lines = []
    lines.append(f"[clean-cache] {'试算（不删）' if dry else '执行'}"
                 f" · 策略：{'全部清空' if days == 0 else ('各类默认' if days is None else f'{days:g} 天前')}"
                 f" · 体积上限：{'不限' if not max_mb else f'{max_mb:g} MB'}")
    lines.append(f"[clean-cache] 清理前 {res['before_mb']:.1f} MB")
    for r in before_rows:
        if r["files"]:
            lines.append(f"    {r['label']}: {r['mb']:.1f} MB / {r['files']} 个")
    for key, (n, mb) in res["done"].items():
        if n:
            lines.append(f"  {cache_mod.label_of(key)}: 删 {n} 个 / {mb:.1f} MB")
    if res["budget_files"]:
        lines.append(f"  超限兜底: 删 {res['budget_files']} 个 / {res['budget_mb']:.1f} MB")
    if not res["files"]:
        lines.append("  没有可删的文件（都在保留期内）")
    lines.append(f"[clean-cache] 清理后 {res['after_mb']:.1f} MB（释放 {res['mb']:.1f} MB）")
    report = "\n".join(lines)

    log = cfg_path("log_dir") / "cache-clean.log"
    try:
        log.parent.mkdir(parents=True, exist_ok=True)
        log.write_text(report + "\n", encoding="utf-8")
    except Exception:          # noqa: BLE001
        pass
    if sys.stdout is not None:
        print(report, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
