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
    if "--check-update" in sys.argv[1:]:
        # 打一行 JSON 给脚本/Agent：ok / latest / has_update / error
        from app.update import cli_check
        return cli_check()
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
    if "--api" in sys.argv[1:]:
        return _api()
    if "--mcp" in sys.argv[1:]:
        # MCP 壳：stdio 上跑 JSON-RPC，把 /v1/* 包成 tools 给外部模型用
        from app.api.mcp import main as mcp_main
        rest = sys.argv[1:]
        i = rest.index("--mcp")
        return mcp_main(rest[:i] + rest[i + 1:])
    if "--run-plan" in sys.argv[1:]:
        return _run_plan()
    if "--pipeline" in sys.argv[1:]:
        return _run_pipeline()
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


def _default_project() -> Path:
    """没给 --project 时的默认工程：唯一那份真实工程（存读演示.otio）。"""
    from app.roots import ROOT
    cand = ROOT / "projects" / "存读演示.otio"
    if cand.exists():
        return cand
    found = sorted((ROOT / "projects").glob("*.otio")) if (ROOT / "projects").exists() else []
    if found:
        return found[0]
    return cand


def _api() -> int:
    """`--api`：起本机接口服务，不建主窗（阶段 1 只操作文件工程）。

    用法：
    `--api`                          默认工程
    `--api --project <path.otio>`    指定工程
    `--api --port 0`                 随机端口（实际端口写 runtime\\cache\\api.json）
    `--api --host 0.0.0.0`           局域网可连（默认 127.0.0.1 只给本机；对外必须带令牌）
    `--api --token <tok>`            临时令牌（默认读 PIGCUT_API_TOKEN → config.json → runtime\\cache\\api_token.txt）
    """
    from app.roots import ROOT
    from app.api.server import resolve_token, serve

    argv = sys.argv[1:]
    raw = _opt_value(argv, "--project")
    project = Path(raw) if raw else _default_project()
    if not project.exists():
        print(f"[api] 工程不存在：{project}（用 --project 指定）", flush=True)
        return 2
    raw_port = _opt_value(argv, "--port")
    if raw_port:
        try:
            port = int(raw_port)
        except ValueError:
            print(f"[api] --port 不是整数：{raw_port}", flush=True)
            return 2
    else:
        from app.config import num as cfg_num
        port = cfg_num("api_port", 8765, 0, 65535)
    token = _opt_value(argv, "--token") or resolve_token()

    # v0.8.46：监听地址。默认只给本机，要手机/别的机器连才显式开 0.0.0.0
    host = (_opt_value(argv, "--host") or "").strip()
    if not host:
        from app.config import load as cfg_load
        host = str(cfg_load().get("api_host") or "127.0.0.1").strip() or "127.0.0.1"

    from PySide6.QtCore import QCoreApplication
    from app.api.schema import ApiError

    app = QCoreApplication.instance() or QCoreApplication(sys.argv[:1])
    try:
        httpd = serve(ROOT, project, port=port, token=token, host=host,
                      announce=lambda s: print(s, flush=True))
    except ApiError as e:
        print(f"[api] {e.code}: {e.message}", flush=True)
        return 2
    print("[api] Ctrl+C 或关掉进程即停", flush=True)
    try:
        return app.exec()
    finally:
        httpd.shutdown()


def _run_plan() -> int:
    """`--run-plan <json>`：读一份 ops，跑完退出（流水线用）。

    JSON 形状：`{"project": "...", "dry_run": false, "ops": [...]}`；
    也可以直接是一个 ops 数组。结果原样打一份 JSON 到 stdout。
    """
    import json

    from app.roots import ROOT
    from app.api.ops import apply_ops
    from app.api.schema import ApiError
    from app.api.server import save_with_backup
    from app.io import otio

    raw = _opt_value(sys.argv[1:], "--run-plan")
    if not raw:
        print("[run-plan] 缺 JSON 路径：--run-plan plan.json", flush=True)
        return 2
    src = Path(raw)
    if not src.exists():
        print(f"[run-plan] 文件不存在：{src}", flush=True)
        return 2
    try:
        doc = json.loads(src.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        print(f"[run-plan] 读不了这份 JSON：{e}", flush=True)
        return 2
    if isinstance(doc, list):
        doc = {"ops": doc}
    if not isinstance(doc, dict):
        print("[run-plan] JSON 要是对象或数组", flush=True)
        return 2
    raw_p = str(doc.get("project") or "")
    project_path = Path(raw_p) if raw_p else _default_project()
    if not project_path.is_absolute():
        project_path = ROOT / project_path
    if not project_path.exists():
        print(f"[run-plan] 工程不存在：{project_path}", flush=True)
        return 2
    project, media, _fixed = otio.load_bundle(project_path)
    dry = bool(doc.get("dry_run"))
    try:
        res = apply_ops(project, doc.get("ops"), dry_run=dry, root=ROOT,
                        path=str(project_path))
        if not dry:
            save_with_backup(project, media, project_path)
            res["saved"] = str(project_path)
    except ApiError as e:
        print(json.dumps(e.as_dict(), ensure_ascii=False, indent=2), flush=True)
        return 2
    print(json.dumps(res, ensure_ascii=False, indent=2), flush=True)
    return 0


def _run_pipeline() -> int:
    """`--pipeline <json>`：全自动流水线（导入 → 转写 → 剪切 → 字幕 → 出片）。

    一条命令跑完，报告原样打 JSON 到 stdout；退出码 0 表示工程与成片都落地。
    出片要 QCoreApplication（Exporter 的 QProcess 信号要有人转），这里建一个空的。
    """
    import json

    from app.roots import ROOT
    from app.api.schema import ApiError
    from app.api.pipeline import run as run_pipeline

    raw = _opt_value(sys.argv[1:], "--pipeline")
    if not raw:
        print("[pipeline] 缺 JSON 路径：--pipeline plan.json", flush=True)
        return 2
    src = Path(raw)
    if not src.exists():
        print(f"[pipeline] 计划文件不存在：{src}", flush=True)
        return 2
    try:
        doc = json.loads(src.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        print(f"[pipeline] 读不了这份 JSON：{e}", flush=True)
        return 2

    from PySide6.QtCore import QCoreApplication
    app = QCoreApplication.instance() or QCoreApplication(sys.argv[:1])   # noqa: F841

    def report(pct, msg):
        print(f"[pipeline] {int(pct):3d}% {msg}", flush=True)

    try:
        res = run_pipeline(doc, root=ROOT, report=report)
    except ApiError as e:
        print(json.dumps(e.as_dict(), ensure_ascii=False, indent=2), flush=True)
        return 2
    print(json.dumps(res, ensure_ascii=False, indent=2), flush=True)
    return 0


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
