"""主题：只保留两套 —— 深色（深蓝底板，对齐其他 PigHoush 工具）与浅色。

切换入口：主界面「文件 ▾ → 界面主题」，选择记在 QSettings 里；
环境变量 PIGCUT_THEME=dark|light 可临时指定（截图与冒烟脚本用）。

注意：P 是模块级可变 dict，set_theme() 原地更新它，所以 `from .palette import P`
的各模块不用重载就能看到新值；QSS / LOGO 是路径，切换时会重赋，取用请走
palette 模块属性（pal.QSS / pal.LOGO），不要 `from ... import QSS` 冻结。
"""
import os
from pathlib import Path
from ..roots import ROOT  # noqa: E402  —— 打包后根目录由 exe 位置决定


THEMES = {
    "dark": dict(
        name="深色", qss="theme_dark.qss", logo="logo-white.png",
        accent="#4E9BE8", accent_soft="#8FBFF2", on_accent="#04121F",
        play_bg="#14161b", play_line="#2e323c",
        ai_ico_bg="#202b3a",
        stage_line="#2b303b", stage_fill="#0b0d10", preview_text="#e8eaef",
        ruler_bg="#121419", ruler_line="#2e323c", ruler_text="#9aa1ad",
        tl_line="#22252c",
        card_bg="#1f2229", card_hover="#262a33", card_sel="#2c313b", card_line="#3a3f4a", card_soft="#1a1d23", text="#e8eaef",
        tags={"T1": ("#3A2E20", "#F0C58A"), "V2": ("#2E2B45", "#C3B4EE"),
              "V1": ("#24384F", "#9EC2EC"), "A1": ("#20374A", "#8FC3EE"),
              "A2": ("#20374A", "#8FC3EE")},
        # qss 漏网的控件 / 弹窗 / 菜单底色，交给 QPalette 兜底
        palette=dict(window="#121419", window_text="#e8eaef", base="#16181d",
                     alternate="#1a1d23", text="#e8eaef", button="#1f2229",
                     button_text="#e8eaef", bright="#FFFFFF", tip_base="#1f2229",
                     tip_text="#e8eaef", placeholder="#9aa1ad", highlight="#4E9BE8",
                     highlighted_text="#04121F", mid="#2e323c", dark="#121419"),
    ),
    "light": dict(
        name="浅色", qss="theme_light.qss", logo="logo-black.png",
        accent="#4E9BE8", accent_soft="#7FB6EA", on_accent="#FFFFFF",
        play_bg="#e8f1fa", play_line="#bbd9f0",
        ai_ico_bg="#e6f1fb",
        stage_line="#d6e7f4", stage_fill="#f2f7fc", preview_text="#2f4356",
        ruler_bg="#eef5fc", ruler_line="#d6e7f4", ruler_text="#64788c",
        tl_line="#dbe9f6",
        card_bg="#FFFFFF", card_hover="#f7fbfe", card_sel="#e9f3fc", card_line="#bbd9f0", card_soft="#f7fbfe", text="#2f4356",
        tags={"T1": ("#FDEBCF", "#8A5A15"), "V2": ("#EDE7FB", "#5A48A8"),
              "V1": ("#DFEBFA", "#245A96"), "A1": ("#DCF0F9", "#1B6A8C"),
              "A2": ("#DCF0F9", "#1B6A8C")},
        palette=dict(window="#f2f7fc", window_text="#2f4356", base="#FFFFFF",
                     alternate="#f7fbfe", text="#2f4356", button="#f7fbfe",
                     button_text="#2f4356", bright="#FFFFFF", tip_base="#FFFFFF",
                     tip_text="#2f4356", placeholder="#64788c", highlight="#4E9BE8",
                     highlighted_text="#FFFFFF", mid="#d6e7f4", dark="#bbd9f0"),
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

