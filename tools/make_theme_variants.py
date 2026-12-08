"""生成 PigHoush Cut 的两套主题 qss：深色（深蓝底板，对齐其他 PigHoush 工具）+ 浅色。

从 assets/theme.qss（青绿基线）逐色替换，保持选择器与明暗层次，只换色相与色阶。
深色规范（其他工具的 base.css）：底 #16181d / 卡 #1f2229 / 卡软 #262a33 /
线 #2e323c / 线强 #3a3f4a / 字 #e8eaef / 弱字 #9aa1ad / 强调 #4E9BE8
浅色规范（Panorama theme-light.css）：底 #f2f7fc / 卡 #FFFFFF / 卡软 #f7fbfe /
线 #d6e7f4 / 线强 #bbd9f0 / 字 #2f4356 / 弱字 #64788c / 强调 #4E9BE8

跑：runtime\\editor-python\\Scripts\\python.exe tools\\make_theme_variants.py
"""
import re
from pathlib import Path

ASSETS = Path(__file__).resolve().parents[1] / "assets"

# 源色 → 深色值：底 4 档 + 线 2 档 + 字 3 档 + 强调蓝一套
DARK = {
    "#05070A": "#0b0d10", "#080B0F": "#0e1014",
    "#0A0E13": "#121419", "#0A0F14": "#101216",
    "#0B1016": "#121419", "#0C1117": "#121419", "#0C1218": "#14161b",
    "#0D1218": "#14161b", "#11171F": "#1a1d23", "#131A23": "#1a1d23",
    "#141B24": "#1a1d23", "#151C25": "#1c1f26", "#151D26": "#1c1f26",
    "#161E28": "#1f2229", "#171F29": "#1f2229",
    "#1B2530": "#23262e", "#1B2531": "#23262e", "#1D2733": "#23262e",
    "#1E2833": "#262a33", "#202B38": "#2a2e38", "#232C36": "#2a2e38",
    "#26303C": "#2e323c", "#2E6E74": "#3a3f4a",
    "#3A4656": "#5c636f", "#5D7E86": "#8a929e", "#5F6D7E": "#9aa1ad",
    "#9FE3D8": "#cfe5fa",
    # 强调：青绿 → #4E9BE8 及同族深浅
    "#35D0BA": "#4E9BE8", "#4ADCC7": "#6FB0F0", "#7FD8CB": "#8FBFF2",
    "#2A5666": "#3b78b8", "#23404A": "#2b527f", "#2A4C55": "#2b527f",
    "#17303C": "#233a55", "#12242A": "#1d2b3c", "#0F2226": "#1a2532",
    "#101B22": "#1a222c", "#102225": "#1a2532", "#0E1B1F": "#182330",
    "#1E2E36": "#253040", "#1A3A41": "#1f2b38", "#2A5F63": "#35516f",
    "#14313A": "#202b3a", "#04120F": "#04121f",
    "#204A45": "#20374a", "#8FE0D3": "#8fc3ee",
    # 基线里后来手工补的一批蓝灰（未被 powder 覆盖），一并归到规范色
    "#0E1A26": "#16181d", "#0F1723": "#16181d", "#12202E": "#1c1f26",
    "#122232": "#1f2229", "#13202E": "#1f2229", "#15293A": "#23262e",
    "#161F2C": "#23262e", "#16202D": "#23262e", "#16283A": "#23262e",
    "#1A2E45": "#262a33", "#1B3350": "#262a33", "#1D2938": "#262a33",
    "#1E2A3A": "#262a33", "#1E2A3B": "#262a33", "#22303F": "#262a33",
    "#223043": "#2a2e38", "#26364A": "#2e323c", "#2A3B52": "#2e323c",
    "#2B3E54": "#2e323c", "#2C3F58": "#2e323c", "#2E4259": "#2e323c",
    "#2E4260": "#2e323c", "#2F4056": "#2e323c", "#36597F": "#3a3f4a",
    "#33547A": "#3a3f4a", "#3A5476": "#3a3f4a", "#3A5B7D": "#3a3f4a",
    "#3B6690": "#3a3f4a", "#3C506B": "#3a3f4a", "#3E6390": "#3a3f4a",
    "#4C82B0": "#4a5160", "#5A6779": "#7e8696", "#606E82": "#8a919e",
    "#7A8798": "#9aa1ad", "#9DB0C4": "#b7bdc8", "#7EABD6": "#8fb6da",
    "#A9CEFA": "#a8cef3", "#4C8DFF": "#4E9BE8", "#6FB6FF": "#6fb0f0",
    "#EAF2FF": "#e8eaef",
}

# 源色 → 浅色值：底色翻到白/浅蓝，文字翻到深灰蓝，强调仍是同一支蓝
LIGHT = {
    "#05070A": "#f2f7fc", "#080B0F": "#eef4fa",
    "#0A0E13": "#ffffff", "#0A0F14": "#fdfefe",
    "#0B1016": "#ffffff", "#0C1117": "#f7fbfe", "#0C1218": "#f7fbfe",
    "#0D1218": "#f7fbfe", "#11171F": "#ffffff", "#131A23": "#f7fbfe",
    "#141B24": "#f7fbfe", "#151C25": "#ffffff", "#151D26": "#eef5fc",
    "#161E28": "#f7fbfe", "#171F29": "#f2f7fc",
    "#1B2530": "#e9f2fb", "#1B2531": "#e9f2fb", "#1D2733": "#e9f2fb",
    "#1E2833": "#e3eef9", "#202B38": "#dbe9f6", "#232C36": "#d6e7f4",
    "#26303C": "#d6e7f4", "#2E6E74": "#bbd9f0",
    "#3A4656": "#8aa0b4", "#5D7E86": "#7e95a9", "#5F6D7E": "#64788c",
    "#9FE3D8": "#245a96",
    "#35D0BA": "#4E9BE8", "#4ADCC7": "#3E8BDC", "#7FD8CB": "#6FAEE8",
    "#2A5666": "#3d78bb", "#23404A": "#2c5f9b", "#2A4C55": "#2c5f9b",
    "#17303C": "#22456c", "#12242A": "#244462", "#0F2226": "#284a68",
    "#101B22": "#3b5165", "#102225": "#284a68", "#0E1B1F": "#f2f7fc",
    "#1E2E36": "#31506e", "#1A3A41": "#1f5273", "#2A5F63": "#2f6b93",
    "#14313A": "#245270", "#04120F": "#ffffff",
    "#204A45": "#1a6e7e", "#8FE0D3": "#1a6f8c",
    # 同上：基线手工色 → 浅色对等值
    "#0E1A26": "#ffffff", "#0F1723": "#ffffff", "#12202E": "#f7fbfe",
    "#122232": "#f7fbfe", "#13202E": "#eef5fc", "#15293A": "#e9f2fb",
    "#161F2C": "#e9f2fb", "#16202D": "#e9f2fb", "#16283A": "#e9f2fb",
    "#1A2E45": "#e3eef9", "#1B3350": "#e3eef9", "#1D2938": "#e9f2fb",
    "#1E2A3A": "#e3eef9", "#1E2A3B": "#e3eef9", "#22303F": "#dbe9f6",
    "#223043": "#d6e7f4", "#26364A": "#e9f2fb", "#2A3B52": "#bbd9f0",
    "#2B3E54": "#d6e7f4", "#2C3F58": "#bbd9f0", "#2E4259": "#d6e7f4",
    "#2E4260": "#d6e7f4", "#2F4056": "#d6e7f4", "#36597F": "#a9cdea",
    "#33547A": "#a9cdea", "#3A5476": "#a9cdea", "#3A5B7D": "#bbd9f0",
    "#3B6690": "#9fc7e6", "#3C506B": "#bbd9f0", "#3E6390": "#9fc7e6",
    "#4C82B0": "#7fb0d6", "#5A6779": "#728599", "#606E82": "#6b7f92",
    "#7A8798": "#64788c", "#9DB0C4": "#5a7a92", "#7EABD6": "#5e8fb8",
    "#A9CEFA": "#7fb6ea", "#4C8DFF": "#4E9BE8", "#6FB6FF": "#3E8BDC",
    "#EAF2FF": "#2f4356",
}

HEX = re.compile(r"#[0-9A-Fa-f]{6}")


def build(src: Path, mapping: dict, dst: Path, text_col: str):
    """单次查表替换（不能循环 replace —— 映射出来的 #ffffff 会被下一个键再改一次）。

    #FFFFFF 在 qss 里既当文字色又当底色，只能按属性名区分：
    只有 "color:" 前面的 #FFFFFF 换成 text_col，background 里的保留白。
    """
    text = src.read_text(encoding="utf-8")
    lut = {k.upper(): v for k, v in mapping.items()}
    text = HEX.sub(lambda m: lut.get(m.group(0).upper(), m.group(0)), text)
    text = re.sub(r"(?<![-\w])color:\s*#FFFFFF", f"color: {text_col}", text, flags=re.I)
    if text_col == "#2f4356":
        # 强调蓝底上的字必须留白，不能跟着翻成深灰
        text = re.sub(r"(background:\s*#4E9BE8;[^\n]*?color:\s*)#[0-9A-Fa-f]{6}",
                      r"\1#FFFFFF", text)
    dst.write_text(text, encoding="utf-8")
    left = sorted({c.upper() for c in HEX.findall(text)} - {v.upper() for v in mapping.values()} - {"#FFFFFF"})
    print(f"{dst.name}: {len(text)} B, 未映射色 {left}")


if __name__ == "__main__":
    src = ASSETS / "theme.qss"
    build(src, DARK, ASSETS / "theme_dark.qss", "#e8eaef")
    build(src, LIGHT, ASSETS / "theme_light.qss", "#2f4356")



