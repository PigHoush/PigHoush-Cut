"""全局搜索 / 命令面板（v0.8.26）：F1 一按，输入功能名就跳过去。

用户的原话是「UI 功能排版有点混乱」——两百多个菜单项散在文件菜单、导出菜单、
时间轴右键、轨道右键里，常用的那十几个能记住，其余只能翻。这一层不重排界面，
只在上面加一个入口：F1 → 输「导出设置」「冻结」「变速」「画面比例」→ 回车执行。

命令**不另外维护一份清单**，直接遍历界面里已有的 QMenu（含子菜单），
所以以后谁往菜单里加一项，搜索里自动就有，不会两边对不上。

F1 原来是「快捷键一览」。这里做了一次让位：F1 给搜索（找东西比看表高频得多），
快捷键一览挪到 Shift+F1，两处都在 `keyscheme.py` 里，可在「快捷键设置」里改回来。
"""
from __future__ import annotations

from PySide6.QtCore import QEvent, QTimer, Qt
from PySide6.QtWidgets import (QDialog, QLineEdit, QListWidget, QListWidgetItem,
                               QVBoxLayout, QWidget)

from .palette import P


class Command:
    """一条可执行的东西。`run` 是个无参可调用。"""

    __slots__ = ("title", "group", "shortcut", "run")

    def __init__(self, title: str, group: str, shortcut: str, run):
        self.title = title
        self.group = group
        self.shortcut = shortcut or ""
        self.run = run


def _score(q: str, text: str) -> int | None:
    """越小越靠后的粗略打分：整串命中 > 前缀 > 子序列。"""
    t = (text or "").lower()
    if not q:
        return 0
    i = t.find(q)
    if i >= 0:
        return 1000 - i + (300 if i == 0 else 0)
    # 子序列：`dc` 能命中「导出设置」
    k = 0
    gaps = 0
    last = -1
    for pos, ch in enumerate(t):
        if k < len(q) and ch == q[k]:
            if last >= 0:
                gaps += pos - last - 1
            last = pos
            k += 1
    if k == len(q):
        return 500 - gaps
    return None


def _clean(s: str) -> str:
    """去掉 & 和菜单按钮自带的 ▾ / …，留干净文字用于搜索与显示。"""
    return (s or "").replace("&", "").strip().rstrip("▾… ").strip()


def _menu_label(menu) -> str:
    """给菜单起个能看的分组名：优先菜单标题，其次挂它的按钮文字。"""
    from PySide6.QtWidgets import QAbstractButton

    t = _clean(menu.title())
    if t:
        return t
    w = menu.parentWidget()
    if isinstance(w, QAbstractButton):
        t = _clean(w.text())
        if t:
            return t
    tip = (menu.parentWidget().toolTip() if menu.parentWidget() else "") or ""
    return _clean(tip) or "菜单"


def collect(win) -> list[Command]:
    """把窗口里所有菜单项（含子菜单）收集成命令列表。

    只收**当前可用**的项：没选中片段时「冻结」「蒙版」这些是灰的，
    搜出来点了也没反应，不如不出现——这样结果天然跟着上下文变。
    """
    out: list[Command] = []
    seen: set[tuple[str, str]] = set()
    from PySide6.QtWidgets import QMenu

    def walk(menu: QMenu, group: str):
        for act in menu.actions():
            if act.isSeparator():
                continue
            sub = act.menu()
            if sub is not None:
                name = _clean(act.text()) or group
                walk(sub, name)
                continue
            text = _clean(act.text())
            if not text or not act.isEnabled():
                continue
            key = (text, group)
            if key in seen:
                continue
            seen.add(key)
            sc = act.shortcut().toString() if not act.shortcut().isEmpty() else ""
            out.append(Command(text, group, sc, lambda a=act: a.trigger()))

    # 顶层菜单 = 父对象不是 QMenu 的那些（子菜单在 walk 里递归，不重复收）
    for m in win.findChildren(QMenu):
        if isinstance(m.parent(), QMenu):
            continue
        walk(m, _menu_label(m))

    # 界面上没有菜单项、但值得能搜到的操作
    insp = getattr(win, "inspector", None)
    pages = getattr(insp, "_PAGES", ()) if insp is not None else ()
    for i, (name, _attrs) in enumerate(pages):
        out.append(Command(f"检查器 · {name}", "属性面板", "",
                           lambda k=i: insp._switch_page(k)))
    return out


class Palette(QDialog):
    """搜索窗：一个输入框 + 一个结果表。回车执行、Esc 关掉。"""

    MAX_ROWS = 12

    def __init__(self, parent: QWidget, commands: list[Command]):
        super().__init__(parent, Qt.Popup | Qt.FramelessWindowHint)
        self.setObjectName("CmdPalette")
        self.setAttribute(Qt.WA_DeleteOnClose, False)
        self._all = list(commands)
        self._shown: list[Command] = []

        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 10, 10, 8)
        lay.setSpacing(6)
        self.edit = QLineEdit(self)
        self.edit.setObjectName("CmdPaletteEdit")
        self.edit.setPlaceholderText("搜索功能：输「导出设置」「冻结」「变速」「画面比例」…")
        self.edit.installEventFilter(self)
        self.edit.textChanged.connect(self._refresh)    # 打字即时过滤
        lay.addWidget(self.edit)
        self.list = QListWidget(self)
        self.list.setObjectName("CmdPaletteList")
        self.list.setUniformItemSizes(True)
        self.list.itemActivated.connect(lambda _i: self._run_current())
        self.list.itemClicked.connect(lambda _i: self._run_current())
        lay.addWidget(self.list)

        self.setStyleSheet(
            f"QDialog#CmdPalette{{background:{P['card_bg']};"
            f"border:1px solid {P['accent']};border-radius:8px;}}"
            f"QLineEdit#CmdPaletteEdit{{background:{P['card_soft']};color:{P['text']};"
            f"border:1px solid {P['card_line']};border-radius:5px;padding:6px 8px;"
            f"font-size:13px;}}"
            f"QListWidget#CmdPaletteList{{background:transparent;color:{P['text']};"
            f"border:none;font-size:13px;}}"
            f"QListWidget#CmdPaletteList::item{{padding:6px 6px;border-radius:4px;}}"
            f"QListWidget#CmdPaletteList::item:selected{{background:{P['accent']};"
            f"color:{P['on_accent']};}}")

        self._refresh("")
        self.resize(560, 380)

    # ---- 过滤 ----
    def _refresh(self, text: str):
        q = text.strip().lower()
        scored: list[tuple[int, int, Command]] = []
        for order, c in enumerate(self._all):
            s = _score(q, c.title)
            g = _score(q, c.group)
            best = s if s is not None else (None if g is None else g - 150)
            if best is not None:
                scored.append((best, order, c))
        # 同分先看谁短（「导出设置」压过「导出素材包」），再按原始菜单顺序
        scored.sort(key=lambda p: (-p[0], len(p[2].title), p[1]))
        self._shown = [p[2] for p in scored][: self.MAX_ROWS * 2]
        self.list.clear()
        for c in self._shown:
            tail = f"    {c.group}" + (f"  ·  {c.shortcut}" if c.shortcut else "")
            it = QListWidgetItem(c.title + tail)
            it.setToolTip(f"{c.group} › {c.title}" + (f"（{c.shortcut}）" if c.shortcut else ""))
            self.list.addItem(it)
        if self._shown:
            self.list.setCurrentRow(0)
        self._fit_height()

    def _fit_height(self):
        rows = max(1, min(len(self._shown), self.MAX_ROWS))
        self.list.setFixedHeight(rows * 30 + 4)

    # ---- 键盘 ----
    def eventFilter(self, obj, ev):
        if obj is self.edit and ev.type() == QEvent.KeyPress:
            k = ev.key()
            if k in (Qt.Key_Down, Qt.Key_Up):
                row = self.list.currentRow()
                row = row + (1 if k == Qt.Key_Down else -1)
                if 0 <= row < self.list.count():
                    self.list.setCurrentRow(row)
                return True
            if k in (Qt.Key_Return, Qt.Key_Enter):
                self._run_current()
                return True
            if k == Qt.Key_Escape:
                self.close()
                return True
        return False

    def keyPressEvent(self, ev):
        if ev.key() == Qt.Key_Escape:
            self.close()
            return
        super().keyPressEvent(ev)

    # ---- 执行 ----
    def _run_current(self):
        if not self._shown:
            return
        row = max(0, self.list.currentRow())
        cmd = self._shown[row] if row < len(self._shown) else self._shown[0]
        self.close()
        # 关掉搜索窗再执行：菜单里的动作常会弹自己的对话框，抢 grab 会互相打架
        QTimer.singleShot(0, cmd.run)

    def show_for(self, host: QWidget):
        """贴着宿主窗口上方居中弹出（剪映 / VS Code 都是这个位置）。"""
        g = host.frameGeometry() if host is not None else self.geometry()
        w = min(560, max(420, g.width() - 120))
        self.resize(w, self.height())
        x = g.x() + (g.width() - w) // 2
        y = g.y() + max(60, int(g.height() * 0.18))
        self.move(x, y)
        self.show()
        self.raise_()
        self.edit.setFocus(Qt.PopupFocusReason)
        self.edit.selectAll()