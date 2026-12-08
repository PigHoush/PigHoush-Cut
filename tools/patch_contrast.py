"""可见性修正：只提亮控件/文字/分割线，不动底色与强调色色相。
对 theme.qss 做定点替换，再重跑变体脚本。
"""
from pathlib import Path

QSS = Path(__file__).resolve().parents[1] / "assets" / "theme.qss"

PAIRS = [
    # 次级文字：从"快看不见"提到可读
    ("QLabel#SaveState { font-size: 11px; color: #8593A6; }",
     "QLabel#SaveState { font-size: 11px; color: #A9B8CA; }"),
    # 工具按钮：描边与文字提亮
    ("background: #151C25; border: 1px solid #202B38; border-radius: 7px;\n    color: #B9C5D4;",
     "background: #161F2C; border: 1px solid #2C3F58; border-radius: 7px;\n    color: #D3DFEE;"),
    ("QToolButton:hover { background: #1B2530; }",
     "QToolButton:hover { background: #1E2A3A; border-color: #3A5476; }"),
    ("QToolButton:checked { background: #17303C; border-color: #2A5666; color: #35D0BA; }",
     "QToolButton:checked { background: #1A2E45; border-color: #3E6390; color: #35D0BA; }"),
    # 徽标
    ("background: #12242A; border: 1px solid #23404A; border-radius: 6px;\n    color: #7FD8CB;",
     "background: #15293A; border: 1px solid #33547A; border-radius: 6px;\n    color: #9FD8F2;"),
    ("background: #141B24; border: 1px solid #26303C; border-radius: 6px;\n    color: #8593A6;",
     "background: #16202D; border: 1px solid #2F4056; border-radius: 6px;\n    color: #AEBED0;"),
    # 面板分割线
    ("QWidget#LeftPanel { background: #11171F; border-right: 1px solid #1E2833; }",
     "QWidget#LeftPanel { background: #11171F; border-right: 1px solid #2A3B52; }"),
    ("QWidget#RightPanel { background: #11171F; border-left: 1px solid #1E2833; }",
     "QWidget#RightPanel { background: #11171F; border-left: 1px solid #2A3B52; }"),
    # 页签
    ("color: #8593A6; font-size: 11px; padding: 7px 10px; border-radius: 0;",
     "color: #A9B8CA; font-size: 12px; padding: 7px 10px; border-radius: 0;"),
    ("QPushButton#TabBtn:hover { color: #C7D3E1; }",
     "QPushButton#TabBtn:hover { color: #DCE7F4; }"),
    # 搜索框
    ("background: #0C1218; border: 1px solid #1D2733; border-radius: 6px;\n    color: #E7EDF5; padding: 6px 9px; font-size: 11px;",
     "background: #0F1723; border: 1px solid #2E4260; border-radius: 6px;\n    color: #E7EDF5; padding: 6px 9px; font-size: 12px;"),
    ("QLineEdit#Search::placeholder { color: #5D6A7B; }",
     "QLineEdit#Search::placeholder { color: #8FA1B8; }"),
    # 导入区
    ("border: 1px dashed #2A4C55; border-radius: 8px;\n    color: #7FD8CB; font-size: 11px;",
     "border: 1px dashed #3B6690; border-radius: 8px;\n    color: #A8D8F2; font-size: 12px;"),
    ("QPushButton#ImportBtn:hover { background: #102225; }",
     "QPushButton#ImportBtn:hover { background: #12202E; border-color: #4C82B0; }"),
    # 空态 / 脚注
    ("QLabel#EmptyHint { color: #4D5A6B; font-size: 11px; }",
     "QLabel#EmptyHint { color: #8B9CB2; font-size: 12px; }"),
    ("QLabel#FootNote { color: #5D6A7B; font-size: 10px; }",
     "QLabel#FootNote { color: #93A4B9; font-size: 11px; }"),
    ("QWidget#LeftFoot { border-top: 1px solid #1E2833; }",
     "QWidget#LeftFoot { border-top: 1px solid #2A3B52; }"),
    # 预览区
    ("background: #080B0F; border: 1px solid #232C36; border-radius: 6px;",
     "background: #080B0F; border: 1px solid #2E4259; border-radius: 6px;"),
    ("QLabel#PreviewHint { color: #44505F; font-size: 12px; letter-spacing: 3px; }",
     "QLabel#PreviewHint { color: #8091A6; font-size: 12px; letter-spacing: 3px; }"),
    ("QLabel#TimeTotal { font-size: 11px; color: #5D6A7B; }",
     "QLabel#TimeTotal { font-size: 12px; color: #93A4B9; }"),
    # 检查器
    ("QWidget#SectionTitle { color: #9FB0C2; font-size: 11px; }",
     "QWidget#SectionTitle { color: #C6D4E4; font-size: 12px; }"),
    ("QWidget#InspectorSection { border-bottom: 1px solid #171F29; }",
     "QWidget#InspectorSection { border-bottom: 1px solid #223043; }"),
    ("background: #0C1218; border: 1px solid #1D2733; border-radius: 5px;\n    color: #B9C5D4; font-size: 11px; padding: 4px 8px;",
     "background: #0F1723; border: 1px solid #2E4260; border-radius: 5px;\n    color: #DCE7F4; font-size: 12px; padding: 4px 8px;"),
    ("QLabel#SubNote { color: #5D6A7B; font-size: 10px; }",
     "QLabel#SubNote { color: #93A4B9; font-size: 11px; }"),
    # AI 卡
    ("QFrame#AiCard { background: #0F2226; border: 1px solid #23404A; border-radius: 9px; }",
     "QFrame#AiCard { background: #122232; border: 1px solid #36597F; border-radius: 9px; }"),
    ("QLabel#AiTitle { color: #9FE3D8; font-size: 11px; }",
     "QLabel#AiTitle { color: #B6E2FA; font-size: 12px; }"),
    ("QLabel#AiNote { color: #5D7E86; font-size: 9px; }",
     "QLabel#AiNote { color: #94AECB; font-size: 10px; }"),
    ("QFrame#AiRow { background: #101B22; border: 1px solid #1E2E36; border-radius: 6px; }",
     "QFrame#AiRow { background: #13202E; border: 1px solid #2B3E54; border-radius: 6px; }"),
    ("QLabel#AiRowName { color: #BBC8D6; font-size: 10px; }",
     "QLabel#AiRowName { color: #D8E4F2; font-size: 11px; }"),
    ("QLabel#AiRowSub { color: #5D7E86; font-size: 9px; }",
     "QLabel#AiRowSub { color: #94AECB; font-size: 10px; }"),
    ("QLabel#AiAction { color: #7FD8CB; font-size: 9px; }",
     "QLabel#AiAction { color: #A8D8F2; font-size: 10px; }"),
    # 时间轴
    ("QWidget#Timeline { background: #0C1117; border-top: 1px solid #1E2833; }",
     "QWidget#Timeline { background: #0C1117; border-top: 1px solid #2A3B52; }"),
    ("QWidget#TlBar { border-bottom: 1px solid #151D26; }",
     "QWidget#TlBar { border-bottom: 1px solid #223043; }"),
    ("QWidget#TlHead { background: #0B1016; border-right: 1px solid #1E2833; }",
     "QWidget#TlHead { background: #0B1016; border-right: 1px solid #2A3B52; }"),
    ("QLabel#TrackHead { color: #8B9AAC; font-size: 10px; border-bottom: 1px solid #131A23; }",
     "QLabel#TrackHead { color: #BAC9DB; font-size: 12px; border-bottom: 1px solid #1E2A3B; }"),
    ("QLabel#TlNote { color: #5D6A7B; font-size: 10px; }",
     "QLabel#TlNote { color: #98A9BE; font-size: 11px; }"),
    ("QLabel#RulerTick { color: #5F6D7E; font-size: 9px; }",
     "QLabel#RulerTick { color: #A3B4C8; font-size: 10px; }"),
    # 状态栏
    ("QWidget#StatusBar { background: #0A0F14; border-top: 1px solid #151D26; }",
     "QWidget#StatusBar { background: #0A0F14; border-top: 1px solid #223043; }"),
    ("QLabel#StatusText { color: #5D6A7B; font-size: 9px; }",
     "QLabel#StatusText { color: #93A4B9; font-size: 10px; }"),
    ("QLabel#StatusOk { color: #7FD8CB; font-size: 9px; }",
     "QLabel#StatusOk { color: #A8D8F2; font-size: 10px; }"),
    # 滑杆：轨道可见 + 已选段用强调色 + 手柄带描边
    ("QSlider::groove:horizontal { height: 4px; background: #1B2531; border-radius: 2px; }",
     "QSlider::groove:horizontal { height: 5px; background: #2A3B52; border-radius: 3px; }"),
    ("QSlider::sub-page:horizontal { background: #2E6E74; border-radius: 2px; }",
     "QSlider::sub-page:horizontal { background: #35D0BA; border-radius: 3px; }"),
    ("    width: 12px; height: 12px; margin: -4px 0;\n    border-radius: 6px; background: #E7EDF5;",
     "    width: 13px; height: 13px; margin: -4px 0;\n    border-radius: 6px; background: #EAF2FF; border: 1px solid #7EABD6;"),
    ("QSlider::handle:horizontal:hover { background: #35D0BA; }",
     "QSlider::handle:horizontal:hover { background: #35D0BA; border-color: #35D0BA; }"),
]

def main():
    text = QSS.read_text(encoding="utf-8")
    miss = []
    for old, new in PAIRS:
        if old in text:
            text = text.replace(old, new)
        else:
            miss.append(old[:60])
    QSS.write_text(text, encoding="utf-8")
    print(f"patched {len(PAIRS) - len(miss)}/{len(PAIRS)}")
    for m in miss:
        print("  MISS:", m)


if __name__ == "__main__":
    main()
