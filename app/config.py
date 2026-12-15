"""工程配置：`<ROOT>\\config.json`。

规矩（与 PigHoush 其它工具一致）：**能改的东西只写在 config.json**，bat 不硬编码；
环境变量优先级更高，方便脚本/构建临时覆盖。字段少而实，没实现的字段不放进来。

现有字段：
- `ffmpeg`            ffmpeg 安装目录或 exe 路径（留空 = 用工程内 runtime\\ffmpeg\\bin）
- `gui_smoke`         `--gui-smoke` 不带参数时的截图落点（默认 runtime\\cache\\gui-smoke.png）
- `selftest_out`      `--selftest` 的报告落点（默认 runtime\\cache\\selftest.txt）
- `log_dir`           构建/诊断日志目录（默认 runtime\\cache）
- `cache_keep_days`   `--clean-cache` 的天数（0 = 用各类默认：分段/预览/未归类 7 天，其余 30 天）
- `cache_max_mb`      缓存体积上限（0 = 不限；超了从最旧的孤儿文件删）
- `undo_depth`        撤销栈深度（默认 200；夹到 20–5000，太小会一剪就丢历史）
- `preview_height`    预览片输出高度（默认 720；0 = 跟画布原尺寸，不会放大）
- `preview_nvenc`     预览是否用显卡编码（默认 0）：720p 短片实测 nvenc 反而慢 0.1s、文件大 60%（每段都要重建编码器），软编 veryfast 已经够快；成片很长/特效很重时改 1 试试
- `api_port`          `--api` 监听端口（默认 8765；0 = 随机，实际端口写 runtime\\cache\\api.json）
- `api_token`         接口令牌（一般留空：首次启动自动生成 32 位并落 runtime\\cache\\api_token.txt，不写本文件免得被提交；手填则以此为准；env PIGCUT_API_TOKEN 优先级最高）
- `api_extra_roots`   接口允许读写的额外目录（数组，默认空；只开工程目录之外的素材盘时才填）
"""
from __future__ import annotations

import json
import os
from functools import lru_cache
from pathlib import Path

DEFAULTS = {
    "version": 1,
    "ffmpeg": "",
    "gui_smoke": "runtime\\cache\\gui-smoke.png",
    "selftest_out": "runtime\\cache\\selftest.txt",
    "log_dir": "runtime\\cache",
    "cache_keep_days": 0,
    "cache_max_mb": 0,
    "undo_depth": 200,
    "preview_height": 720,
    "preview_nvenc": 0,
    # ---- v0.8.39 AI 接口（阶段 1）----
    "api_port": 8765,
    "api_token": "",
    "api_extra_roots": [],
}

ENV_MAP = {
    "PIGCUT_FFMPEG": "ffmpeg",
    "PIGCUT_GUI_SMOKE_OUT": "gui_smoke",
    "PIGCUT_SELFTEST_OUT": "selftest_out",
    "PIGCUT_LOG_DIR": "log_dir",
    "PIGCUT_CACHE_KEEP_DAYS": "cache_keep_days",
    "PIGCUT_CACHE_MAX_MB": "cache_max_mb",
    "PIGCUT_UNDO_DEPTH": "undo_depth",
    "PIGCUT_PREVIEW_HEIGHT": "preview_height",
    "PIGCUT_PREVIEW_NVENC": "preview_nvenc",
    "PIGCUT_API_PORT": "api_port",
    "PIGCUT_API_TOKEN": "api_token",
}


@lru_cache(maxsize=1)
def _file_values() -> dict:
    """只读一次文件；文件不存在/坏了就退回默认值。"""
    from .roots import ROOT

    p = ROOT / "config.json"
    data = {}
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            data = raw
    except Exception:          # noqa: BLE001 —— 配置坏了不该让程序起不来
        data = {}
    return data


def load() -> dict:
    from .roots import ROOT

    data = dict(DEFAULTS)
    data.update(_file_values())
    for env_key, field in ENV_MAP.items():
        raw = (os.environ.get(env_key) or "").strip()
        if raw:
            data[field] = raw
    data["_root"] = ROOT
    return data


def reload() -> None:
    _file_values.cache_clear()


def resolve(value: str) -> Path:
    """把配置里的相对路径按工程根解析；空值返回空 Path。"""
    from .roots import ROOT

    v = (value or "").strip().strip('"')
    if not v:
        return Path()
    p = Path(v)
    return p if p.is_absolute() else ROOT / p


def num(field: str, default: int = 0, lo: int = 0, hi: int = 10 ** 9) -> int:
    """取整数型字段；空值/坏值退回 default，结果夹在 [lo, hi]。

    config.json 是给人手改的，写错一个字母不该让程序崩在上。
    """
    # v0.8.18 修：`0 or ""` 会把合法的 0 当成"没填"，一律退回 default ——
    # preview_height=0（要原尺寸）这种设置等于按不动。空值/None 才算没填。
    raw_val = load().get(field, default)
    raw = "" if raw_val is None else str(raw_val).strip().strip('"')
    try:
        v = int(float(raw)) if raw else int(default)
    except Exception:              # noqa: BLE001
        v = int(default)
    return max(lo, min(hi, v))


def path(field: str) -> Path:
    return resolve(str(load().get(field) or ""))


def config_path() -> Path:
    from .roots import ROOT

    return ROOT / "config.json"
