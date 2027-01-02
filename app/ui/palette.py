"""主题：只保留两套 —— 深色（深蓝底板，对齐其他 PigHoush 工具）与浅色。

切换入口：主界面「文件 ▾ → 界面主题」，选择记在 QSettings 里；
环境变量 PIGCUT_THEME=dark|light 可临时指定（截图与冒烟脚本用）。

注意：P 是模块级可变 dict，set_theme() 原地更新它，所以 `from .palette import P`
的各模块不用重载就能看到新值；QSS / LOGO 是路径，切换时会重赋，取用请走
palette 模块属性（pal.QSS / pal.LOGO），不要 `from ... import QSS` 冻结。

v0.9 视觉改造（令牌层）：色阶 / 圆角 / 字号与 assets 下两份 QSS 一一对应，
改这里的值必须同步改 QSS 顶部注释里的令牌表，否则自绘控件和 QSS 会脱节。
- 深色：页面 #0E1013 / 面板 #16191E / 卡片 #1E222A / 描边 #262B33
- 浅色：页面 #F1F3F8 / 面板 #FFFFFF / 卡片 #F7F9FC / 描边 #E6EAF2
- 文字三档：text 主 / text_muted 次 / text_dim 弱
"""
import os
from pathlib import Path
from ..roots import ROOT  # noqa: E402  —— 打包后根目录由 exe 位置决定


# ---------------------------------------------------------------------------
# 时间线自绘色（v0.8.35 并表）
# 原来 timeline.py 自带 _TL_LIGHT / _TL_LIGHT_RGBA / _TRACK_LIGHT 三张表，
# 换肤要同时改 timeline.py 和 palette.py 两处，漏一处就出现"浅色界面上浮着深色块"。
# 现在统一收进主题字典：深色两张表留空（恒等映射），浅色填映射值。
#   tl_map      : 自绘 hex → 当前主题 hex
#   tl_map_rgba : (r,g,b,a) → 当前主题 (r,g,b,a)
#   track_colors: 轨道底色/字色；None = 用 model/project.py 的 TRACK_COLORS
# ---------------------------------------------------------------------------
_TL_LIGHT = {
    # 浅色映射原来偏蓝（#D6E7F4 那种），整条时间轴看着像一张 Excel 表，
    # 现在压到中性灰蓝，和卡片描边同一档，网格只做"看得见但不抢"。
    "#0C1117": "#FFFFFF", "#0E141D": "#FBFCFE", "#0B1016": "#FFFFFF",
    "#1B2532": "#F0F4FA", "#16202C": "#F2F6FC", "#0B1019": "#F7F9FC",
    "#2A3B52": "#DDE5F0", "#223043": "#E3EAF4", "#3C4E66": "#5E7A94",
    "#6FDAFF": "#4E9BE8", "#BFA8FF": "#7C63D6", "#35D0BA": "#4E9BE8",
    "#F0A64A": "#D98026", "#FFFFFF": "#2F4356", "#54657C": "#7E95A9",
    "#E9F3FF": "#2F4356", "#CFE8FF": "#2F4356", "#9FB6D0": "#4E6E8C",
    "#CDD6E4": "#2F4356",
}
_TL_LIGHT_RGBA = {
    (111, 218, 255, 72): (78, 155, 232, 72),
    (20, 22, 26, 210): (47, 67, 86, 210),
    (255, 255, 255, 200): (47, 67, 86, 200),
    (0, 0, 0, 190): (120, 140, 160, 160),
    (0, 0, 0, 96): (120, 140, 160, 80),
    (255, 255, 255, 18): (47, 67, 86, 22),
    (255, 255, 255, 30): (47, 67, 86, 38),      # v0.8.35 片段内描边
    (0, 0, 0, 230): (255, 255, 255, 238),       # v0.8.37 片段名药丸底：浅色改半透明白
}
# 浅色轨道底色：项目侧（model/project.py 的 TRACK_COLORS）只有一套深色值
_TRACK_LIGHT = {
    "caption": ("#FBEFD9", "#8A6320"),
    "overlay": ("#EFEAFB", "#5B4CA0"),
    "adjust": ("#FDEDD9", "#8A5A20"),
    "video": ("#EAF2FE", "#1F63B0"),
    "voice": ("#E6F2F8", "#1B6A8C"),
    "bgm": ("#E6F2F8", "#1B6A8C"),
}

THEMES = {
    "dark": dict(
        name="深色", qss="theme_dark.qss", logo="logo-white.png",
        accent="#4E9BE8", accent_soft="#7CB8F0", on_accent="#04121F",
        play_bg="#14161B", play_line="#262B33",
        ai_ico_bg="#22303F",
        stage_line="#262B33", stage_fill="#0B0D10", preview_text="#E7EAF0",
        ruler_bg="#101318", ruler_line="#262B33", ruler_text="#6E7686",
        tl_line="#22262E",
        card_bg="#1E222A", card_hover="#262B33", card_sel="#22303F",
        card_line="#333A45", card_soft="#1A1E25",
        text="#E7EAF0", text_muted="#98A2B3", text_dim="#6E7686",
        tl_map={}, tl_map_rgba={}, track_colors=None,
        tags={"T1": ("#3A3022", "#E0BE8C"), "V2": ("#2F2A44", "#BFAEE8"),
              "V1": ("#24384F", "#9EC2EC"), "A1": ("#1F3543", "#88BCD8"),
              "A2": ("#1F3543", "#88BCD8")},
        # qss 漏网的控件 / 弹窗 / 菜单底色，交给 QPalette 兜底
        palette=dict(window="#0E1013", window_text="#E7EAF0", base="#14171C",
                     alternate="#1A1E25", text="#E7EAF0", button="#1E222A",
                     button_text="#E7EAF0", bright="#FFFFFF", tip_base="#1E222A",
                     tip_text="#E7EAF0", placeholder="#6E7686", highlight="#4E9BE8",
                     highlighted_text="#04121F", mid="#262B33", dark="#0E1013"),
    ),
    "light": dict(
        name="浅色", qss="theme_light.qss", logo="logo-black.png",
        accent="#4E9BE8", accent_soft="#8FBFEE", on_accent="#FFFFFF",
        play_bg="#F7F9FC", play_line="#E1E6EF",
        ai_ico_bg="#EAF2FE",
        stage_line="#DDE3EC", stage_fill="#EFF2F7", preview_text="#1E2530",
        ruler_bg="#FAFBFE", ruler_line="#E6EAF2", ruler_text="#8C95A3",
        tl_line="#E6EAF2",
        card_bg="#FFFFFF", card_hover="#F4F7FC", card_sel="#EAF2FE",
        card_line="#D8DFEA", card_soft="#F7F9FC",
        text="#1E2530", text_muted="#66707F", text_dim="#9AA3B0",
        tl_map=_TL_LIGHT, tl_map_rgba=_TL_LIGHT_RGBA, track_colors=_TRACK_LIGHT,
        tags={"T1": ("#FBEFD9", "#8A6320"), "V2": ("#EFEAFB", "#5B4CA0"),
              "V1": ("#EAF2FE", "#1F63B0"), "A1": ("#E6F2F8", "#1B6A8C"),
              "A2": ("#E6F2F8", "#1B6A8C")},
        palette=dict(window="#F1F3F8", window_text="#1E2530", base="#FFFFFF",
                     alternate="#F7F9FC", text="#1E2530", button="#F7F9FC",
                     button_text="#1E2530", bright="#FFFFFF", tip_base="#FFFFFF",
                     tip_text="#1E2530", placeholder="#9AA3B0", highlight="#4E9BE8",
                     highlighted_text="#FFFFFF", mid="#E6EAF2", dark="#D8DFEA"),
    ),
}

DEFAULT = "dark"


def _pick() -> str:
    key = (os.environ.get("PIGCUT_THEME") or "").strip().lower()
    return key if key in THEMES else DEFAULT


THEME = _pick()
P = dict(THEMES[THEME])
QSS = ROOT / "assets" / P["qss"]
LOGO = ROOT / "assets" / P["logo"]
APP_ICON = ROOT / "assets" / "app.ico"   # 窗口/任务栏/exe 用圆角底图标；LOGO 仍为界面透明标


def set_theme(key: str) -> bool:
    """运行时切主题：原地更新 P，重指 QSS / LOGO。返回是否真的换了。"""
    global THEME, QSS, LOGO
    key = (key or "").strip().lower()
    if key not in THEMES:
        return False
    THEME = key
    P.clear()
    P.update(THEMES[key])
    QSS = ROOT / "assets" / P["qss"]
    LOGO = ROOT / "assets" / P["logo"]
    return True


def theme_names() -> list[tuple[str, str]]:
    return [(k, t["name"]) for k, t in THEMES.items()]
