"""v0.7.27 用户外观预设库：把一条片段的调色 / LUT / 特效 / 混合存成可复用预设。

只存“外观”，不存位置、时长、裁剪、蒙版、关键帧——这些和具体镜头绑定；
预设要能跨工程套到别的片段上，套错时间/构图会直接穿帮。

存储位置固定在工程 `runtime/presets/style_presets.json`，不随工程文件走，
一个用户的所有工程共享同一套预设。写入先落 `.tmp` 再 `os.replace`，
进程中断不会留下半截 JSON。
"""
from __future__ import annotations

import copy
import json
import os
import tempfile
from datetime import datetime
from pathlib import Path

from .project import BLEND_CHOICES, FX_NAMES, Clip
from ..roots import ROOT  # noqa: E402  —— 打包后根目录由 exe 位置决定

DEFAULT_PATH = ROOT / "runtime" / "presets" / "style_presets.json"

# 数值字段与钳制范围（防止手改 JSON 把滑杆推到崩溃值）
_NUM_RANGES = {
    "brightness": (-100.0, 100.0),
    "contrast": (0.5, 1.5),
    "saturation": (0.0, 2.0),
    "temp": (-100.0, 100.0),
    "tint": (-100.0, 100.0),
    "sharp": (0.0, 100.0),
    "gamma": (0.5, 2.0),
    # v0.7.41 HSL 三件套
    "hue": (-180.0, 180.0),
    "hsl_sat": (-100.0, 100.0),
    "hsl_light": (-100.0, 100.0),
    "lut_mix": (0.0, 1.0),
    "opacity": (0.0, 1.0),
}
STYLE_FIELDS = tuple(_NUM_RANGES) + ("lut", "fx", "fx_stack", "blend", "hsl7", "wheels",
                                "curves", "huesat")

# v0.7.53 七色分通道 HSL：只认这 7 个通道键，每项 3 个 −100~100 的数
_HSL7_KEYS = ("red", "orange", "yellow", "green", "cyan", "blue", "purple")


def _num(v, default: float, lo: float, hi: float) -> float:
    try:
        return max(lo, min(hi, float(v)))
    except (TypeError, ValueError):
        return default


def clean_hsl7(raw) -> dict | None:
    """预设里的 hsl7 一律过一遍：丢未知通道、钳 ±100、全零清空。"""
    if not isinstance(raw, dict):
        return None
    out = {}
    for k in _HSL7_KEYS:
        v = raw.get(k)
        if not isinstance(v, (list, tuple)) or len(v) < 3:
            continue
        t = [_num(v[0], 0.0, -100.0, 100.0),
             _num(v[1], 0.0, -100.0, 100.0),
             _num(v[2], 0.0, -100.0, 100.0)]
        if max(abs(t[0]), abs(t[1]), abs(t[2])) > 0.5:
            out[k] = t
    return out or None


def clean_wheels(raw) -> dict | None:
    """预设里的色轮：只认三档，x/y 钳回单位圆、level 钳 ±100、全零清空。"""
    if not isinstance(raw, dict):
        return None
    out = {}
    for k in ("shadows", "mids", "highs"):
        v = raw.get(k)
        if not isinstance(v, (list, tuple)) or len(v) < 2:
            continue
        x = _num(v[0], 0.0, -1.0, 1.0)
        y = _num(v[1], 0.0, -1.0, 1.0)
        r = (x * x + y * y) ** 0.5
        if r > 1.0:
            x, y = x / r, y / r
        lv = _num(v[2], 0.0, -100.0, 100.0) if len(v) >= 3 else 0.0
        if max(abs(x), abs(y)) > 0.01 or abs(lv) > 0.5:
            out[k] = [round(x, 4), round(y, 4), round(lv, 2)]
    return out or None


def clean_curves(raw) -> dict | None:
    """预设里的曲线：只收 rgb/r/g/b，点钳 0..1、按 x 升序、直线通道丢弃。"""
    if not isinstance(raw, dict):
        return None
    from ..engine.curves import norm as _norm
    return _norm(raw) or None


def clean_huesat(raw) -> dict | None:
    """v0.7.60 预设里的色相饱和度曲线：只收 sat/hue/lum，钳 0..1、首尾闭环、中性丢弃。"""
    if not isinstance(raw, dict):
        return None
    from ..engine.huesat import norm as _norm
    return _norm(raw) or None


def capture_style(clip: Clip) -> dict:
    """抓当前片段的外观参数，返回可直接 JSON 序列化的新字典。"""
    out = {}
    for k in _NUM_RANGES:
        out[k] = float(getattr(clip, k, 0.0) or 0.0)
    out["lut"] = str(getattr(clip, "lut", "") or "")
    fx = str(getattr(clip, "fx", "") or "")
    out["fx"] = fx if fx in FX_NAMES else ""
    stack = []
    for code in (getattr(clip, "fx_stack", None) or []):
        code = str(code)
        if code in FX_NAMES and code and code not in stack:
            stack.append(code)
    out["fx_stack"] = stack
    blend = str(getattr(clip, "blend", "正常") or "正常")
    out["blend"] = blend if blend in BLEND_CHOICES else "正常"
    out["hsl7"] = clean_hsl7(getattr(clip, "hsl7", None))
    out["wheels"] = clean_wheels(getattr(clip, "wheels", None))
    out["curves"] = clean_curves(getattr(clip, "curves", None))
    out["huesat"] = clean_huesat(getattr(clip, "huesat", None))
    return out


def apply_style(clip: Clip, data: dict) -> dict:
    """把预设写到片段；只认白名单字段，返回实际写入后的外观快照。"""
    data = data or {}
    for k, (lo, hi) in _NUM_RANGES.items():
        default = float(getattr(clip, k, 0.0) or 0.0)
        setattr(clip, k, _num(data.get(k, default), default, lo, hi))
    clip.lut = str(data.get("lut", getattr(clip, "lut", "")) or "")
    fx = str(data.get("fx", getattr(clip, "fx", "")) or "")
    clip.fx = fx if fx in FX_NAMES else ""
    stack = []
    for code in (data.get("fx_stack", getattr(clip, "fx_stack", None)) or []):
        code = str(code)
        if code in FX_NAMES and code and code not in stack:
            stack.append(code)
    clip.fx_stack = stack
    blend = str(data.get("blend", getattr(clip, "blend", "正常")) or "正常")
    clip.blend = blend if blend in BLEND_CHOICES else "正常"
    clip.hsl7 = clean_hsl7(data.get("hsl7", getattr(clip, "hsl7", None)))
    clip.wheels = clean_wheels(data.get("wheels", getattr(clip, "wheels", None)))
    clip.curves = clean_curves(data.get("curves", getattr(clip, "curves", None)))
    clip.huesat = clean_huesat(data.get("huesat", getattr(clip, "huesat", None)))
    return capture_style(clip)


def _clean_name(name: str) -> str:
    return str(name or "").strip()[:24]


# ---------------- v0.7.40 复制 / 粘贴属性（剪映 Ctrl+Alt+C / Ctrl+Alt+V）----------------
# 只扩“跟着片段走”的参数：外观 + 变速 + 音量。位置 / 时长 / 裁剪 / 蒙版不复制，
# 换镜头后套上去必然穿帮，剪映默认也是分项勾选。
_ATTR_RANGES = {
    "speed": (0.1, 10.0),
    "gain": (-60.0, 12.0),
    # v0.7.62 声像跟音量一起复制（同一段音频换到别的轨上，摆位通常要一致）
    "pan": (-1.0, 1.0),
}


def capture_attrs(clip: Clip) -> dict:
    """抓可复制的全部属性（外观 + 变速 + 音量 / 声像）。"""
    out = capture_style(clip)
    for k, (lo, hi) in _ATTR_RANGES.items():
        default = {"gain": 0.0, "speed": 1.0}.get(k, 0.0)
        out[k] = _num(getattr(clip, k, 0.0), default, lo, hi)
    pts = []
    for v in (getattr(clip, "speed_pts", None) or []):
        pts.append(_num(v, 1.0, 0.1, 10.0))
    out["speed_pts"] = pts if len(pts) == 5 else []
    # v0.7.86 控制点横坐标：等分就不存（保持老预设文件不变）
    ps = [_num(v, 0.0, 0.0, 1.0) for v in (getattr(clip, "speed_pos", None) or [])]
    out["speed_pos"] = ps if (len(pts) == 5 and len(ps) == 5
                              and any(abs(ps[i] - i / 4) > 0.004 for i in range(5))) else []
    return out


def apply_attrs(clip: Clip, data: dict) -> dict:
    """把属性写到片段；白名单外的一律忽略，返回写入后的快照。"""
    data = data or {}
    apply_style(clip, data)
    for k, (lo, hi) in _ATTR_RANGES.items():
        cur = float(getattr(clip, k, 0.0) or 0.0)
        setattr(clip, k, _num(data.get(k, cur), cur, lo, hi))
    pts = data.get("speed_pts")
    if isinstance(pts, list) and len(pts) == 5:
        clip.speed_pts = [_num(v, 1.0, 0.1, 10.0) for v in pts]
        ps = data.get("speed_pos")
        clip.speed_pos = ([_num(v, 0.0, 0.0, 1.0) for v in ps]
                          if isinstance(ps, list) and len(ps) == 5 else [])
    return capture_attrs(clip)


class StylePresetStore:
    """`runtime/presets/style_presets.json` 的读写；坏行跳过，不拖垮整库。"""

    def __init__(self, path: Path | str | None = None):
        self.path = Path(path or DEFAULT_PATH)

    def _read(self) -> list[dict]:
        if not self.path.exists():
            return []
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            return []
        items = raw.get("presets") if isinstance(raw, dict) else raw
        out = []
        for it in items if isinstance(items, list) else []:
            if not isinstance(it, dict):
                continue
            name = _clean_name(it.get("name", ""))
            data = it.get("data")
            if not name or not isinstance(data, dict):
                continue
            clean = {k: copy.deepcopy(data[k]) for k in STYLE_FIELDS if k in data}
            out.append({"name": name,
                        "created": str(it.get("created") or ""),
                        "data": clean})
        return out

    def _write(self, items: list[dict]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        obj = {"version": 1, "presets": items}
        fd, tmp = tempfile.mkstemp(prefix=".style_presets_", suffix=".tmp",
                                   dir=str(self.path.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(obj, f, ensure_ascii=False, indent=2)
            os.replace(tmp, self.path)
        finally:
            try:
                if os.path.exists(tmp):
                    os.remove(tmp)
            except OSError:
                pass

    def list(self) -> list[dict]:
        return sorted(self._read(), key=lambda x: x["name"].lower())

    def names(self) -> list[str]:
        return [x["name"] for x in self.list()]

    def get(self, name: str) -> dict | None:
        name = _clean_name(name)
        for it in self._read():
            if it["name"] == name:
                return copy.deepcopy(it["data"])
        return None

    def has(self, name: str) -> bool:
        return self.get(name) is not None

    def save(self, name: str, data: dict) -> str:
        """同名覆盖；返回最终存下的名字。空名抛 ValueError。"""
        name = _clean_name(name)
        if not name:
            raise ValueError("预设名不能为空")
        clean = {k: copy.deepcopy(data[k]) for k in STYLE_FIELDS if k in data}
        items = self._read()
        now = datetime.now().strftime("%Y-%m-%d %H:%M")
        for i, it in enumerate(items):
            if it["name"] == name:
                items[i] = {"name": name, "created": now, "data": clean}
                break
        else:
            items.append({"name": name, "created": now, "data": clean})
        self._write(items)
        return name

    def delete(self, name: str) -> bool:
        name = _clean_name(name)
        items = self._read()
        kept = [x for x in items if x["name"] != name]
        if len(kept) == len(items):
            return False
        self._write(kept)
        return True
