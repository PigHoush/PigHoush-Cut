"""模板库数据（U4 文字 / 特效 / 转场）

模板只是"预设参数"，不是新的对象类型：
- 文字 → 改字幕片段的 scale（字号）与 y（上下位置）
- 特效 → 写进 `Clip.fx`，由 compositor 映射成一段 lavfi 滤镜
- 转场 → 走已有的 `plan_transition`（后段提前 + 涟漪）

放 model 层是为了让 UI 和引擎读同一份表，不各写一套常量。
"""
from __future__ import annotations

TEXT_TEMPLATES = [
    {"id": "t_line", "name": "底部台词", "hint": "常规对白 · 底部居中",
     "scale": 1.0, "y": 0, "sample": "我从后院摘的"},
    {"id": "t_big", "name": "大字报", "hint": "情绪重音 · 放大上移",
     "scale": 1.4, "y": 150, "sample": "我从后院摘的"},
    {"id": "t_title", "name": "居中标题", "hint": "章节标题 · 画面正中",
     "scale": 1.9, "y": 390, "sample": "第 1 集"},
]

FX_TEMPLATES = [
    {"id": "none", "name": "原色", "hint": "清除特效", "fx": ""},
    {"id": "bw", "name": "黑白", "hint": "去色 · 回忆 / 年代", "fx": "bw"},
    {"id": "warm", "name": "暖调", "hint": "偏黄 · 田园日光", "fx": "warm"},
    {"id": "cool", "name": "冷调", "hint": "偏青 · 夜色冷感", "fx": "cool"},
    {"id": "vignette", "name": "暗角", "hint": "压边 · 聚焦中心", "fx": "vignette"},
    {"id": "soft", "name": "柔化", "hint": "轻模糊 · 梦幻", "fx": "soft"},
]

TRANS_TEMPLATES = [
    {"id": "dissolve", "name": "交叉溶解", "hint": "默认 · 柔和过渡"},
    {"id": "dip_black", "name": "黑场过渡", "hint": "经黑切换 · 段落分界"},
    {"id": "flash_white", "name": "白闪", "hint": "闪白切换 · 节奏强"},
]

BY_KIND = {"text": TEXT_TEMPLATES, "fx": FX_TEMPLATES, "trans": TRANS_TEMPLATES}

KIND_NAMES = {"text": "文字", "fx": "特效", "trans": "转场"}
