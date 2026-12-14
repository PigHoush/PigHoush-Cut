"""数字可以直接改：拖拽改值 + 双击敲算式（v0.8.25）。

对齐剪映的两处手感，本工程原来都没有：

1. **拖数字**。剪映里参数数字本身就能拖——左右拖加减、按住 Shift 大步走；
   本工程检查器的数字是纯展示的 QLabel，只能拖滑杆（1001 档，压根到不了 0.002 这种精修）。
2. **敲算式**。剪映的数值框能打进 `+5`、`*2`、`1920/2`、`(1080-100)/2`；本工程只能整段重打。

两件事都在这一层做，调用方不用改：

- `NumField`：给 QLabel 装上「拖 / 双击输入」，值经由回调读写，不关心底层是滑杆还是模型。
- `install(app)`：装一个应用级事件过滤器，凡是 `QAbstractSpinBox`（对话框里那 8 个）自动获得
  同样的拖拽与算式，外加「没焦点时不响应滚轮」（原来鼠标滚轮扫过数字框就会偷偷改值）。

**为什么不重写一整类控件**：本工程有 104 处 `Row(...)`、8 处 `QSpinBox`，逐个替换会动到几十个文件，
而且 `Row` 里滑杆、关键帧、撤销都已经接好了；只在最外层挂行为，改动面最小、撤销路径不用重写。

算式的求值不走 `eval()`，用 `ast` 逐节点白名单（只认 + - * / // % ** 与括号、负数），
敢让用户输入就不能把 `__import__` 留给它。
"""
from __future__ import annotations

import ast
import operator
import re

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtWidgets import QAbstractSpinBox, QApplication, QLabel, QLineEdit

from .palette import P

# 全角符号先归一，中文输入法状态下敲 * 很容易变成 ＊
_FULLWIDTH = str.maketrans({"＋": "+", "－": "-", "＊": "*", "／": "/",
                            "（": "(", "）": ")", "．": ".", "　": " ",
                            "％": "%", "＋": "+"})
_PLAIN = re.compile(r"^[+-]?\d+(?:\.\d+)?$")
_OP_HEAD = re.compile(r"^[*/%]")

_BINOPS = {ast.Add: operator.add, ast.Sub: operator.sub,
           ast.Mult: operator.mul, ast.Div: operator.truediv,
           ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod,
           ast.Pow: operator.pow}
_UNARY = {ast.UAdd: operator.pos, ast.USub: operator.neg}


def _walk(node) -> float:
    if isinstance(node, ast.Expression):
        return _walk(node.body)
    if isinstance(node, ast.Constant):
        if isinstance(node.value, bool) or not isinstance(node.value, (int, float)):
            raise ValueError("只支持数字")
        return float(node.value)
    if isinstance(node, ast.BinOp) and type(node.op) in _BINOPS:
        a, b = _walk(node.left), _walk(node.right)
        if isinstance(node.op, ast.Pow) and abs(b) > 8:      # 别让 `9**9**9` 把 UI 卡死
            raise ValueError("指数太大")
        return float(_BINOPS[type(node.op)](a, b))
    if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY:
        return float(_UNARY[type(node.op)](_walk(node.operand)))
    raise ValueError("不认识的写法")


def eval_expr(text: str, base: float = 0.0) -> float | None:
    """把用户敲的东西算成数字；算不出来返回 None（调用方就当作没改）。

    支持三种写法：
    - 纯数字 `1920`、负数 `-90`（负号当符号，不是「减 90」——旋转、位移、dB 都靠它）
    - 绝对算式 `1920/2`、`(1080-100)/2`、`100*1.5`、`100+5`
    - 相对算式 `+5` / `*2` / `/2`（以当前值为左值：往现值上加 5、乘 2、除 2）

    `+5` 当相对、`-5` 当绝对，是刻意不对称：想直接设成 -5 的人远多于想减 5，
    而「加 5」写 `+5` 不会有人拿来当「正 5」——正 5 直接敲 `5` 就行。
    """
    s = (text or "").translate(_FULLWIDTH).strip().replace(",", "").replace(" ", "")
    s = s.rstrip("%")
    if not s:
        return None
    if s.startswith("+"):                     # 相对加：+5 / +12.5
        try:
            return float(base) + float(s[1:])
        except ValueError:
            return None
    if _PLAIN.match(s):
        return float(s)
    if _OP_HEAD.match(s):                     # 相对乘除：*2 / /2 / %2
        s = f"({float(base):.6f}){s}"
    try:
        return _walk(ast.parse(s, mode="eval"))
    except Exception:            # noqa: BLE001 —— 任何解析/求值异常都当作「没改」
        return None


class _NumEdit(QLineEdit):
    """原地输入框：Enter 提交、Esc 放弃。"""

    def __init__(self, owner: "NumField"):
        super().__init__(owner)
        self._owner = owner
        self._done = False

    def keyPressEvent(self, ev):
        if ev.key() in (Qt.Key_Return, Qt.Key_Enter):
            self._owner._commit_edit(self.text())
            return
        if ev.key() == Qt.Key_Escape:
            self._owner._close_edit()
            return
        super().keyPressEvent(ev)

    def focusOutEvent(self, ev):
        super().focusOutEvent(ev)
        if not self._done:                       # 点到别处也算提交（剪映同一手势）
            self._owner._commit_edit(self.text())


class NumField(QLabel):
    """能拖、能双击输入的数值标签。

    `get` 取当前值、`put` 写入新值（调用方自己夹紧范围并落盘/进撤销）、
    `begin`/`end` 是「这次拖拽算一条撤销」的两端，`step` 是每像素改多少，`active` 判可不可写。
    """

    DRAG_THRESHOLD = 3          # 小于这个像素当作点击，不算拖

    def __init__(self, text: str = "—", width: int = 54, parent=None,
                 *, get=None, put=None, begin=None, end=None,
                 step=None, active=None, fmt=None, unit: float = 1.0):
        super().__init__(text, parent)
        self.setObjectName("InspVal")
        self.setFixedWidth(width)
        self.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self._get = get
        self._put = put
        self._begin = begin
        self._end = end
        self._step = float(step or 1.0)
        self._unit = float(unit or 1.0)      # 显示单位 / 存储单位的倍数（100% 这类）
        self._active = active
        self._fmt = fmt
        self._edit: _NumEdit | None = None
        self._press_pos = None
        self._press_val = 0.0
        self._dragging = False
        self._started = False
        self._axis = "x"
        if self._put is not None:
            self.setToolTip("左右拖 / 上下拖改数值 · Shift 大步 / Alt 微调 · 双击输入算式（+5、*2、1920/2）")

    # ---- 外部查询 ----
    def numeric(self) -> bool:
        return self._put is not None

    def _enabled(self) -> bool:
        return self._put is not None and (self._active is None or bool(self._active()))

    def _current(self) -> float:
        """当前值，换算成「显示单位」（百分比类参数这里是 0~100 而不是 0~1）。"""
        try:
            return float(self._get()) * self._unit if self._get else 0.0
        except Exception:        # noqa: BLE001
            return 0.0

    # ---- 拖拽 ----
    def enterEvent(self, ev):
        if self._enabled():
            self.setCursor(Qt.SizeHorCursor)
            self.setToolTip("左右拖（或上下拖）改数值 · Shift 大步 / Alt 微调 · 双击输入算式")
        else:
            self.unsetCursor()
            self.setToolTip("")
        super().enterEvent(ev)

    def mousePressEvent(self, ev):
        if ev.button() == Qt.LeftButton and self._enabled() and self._edit is None:
            self._press_pos = ev.position()
            self._press_val = self._current()
            self._dragging = False
            self._started = False
            ev.accept()
            return
        super().mousePressEvent(ev)

    def mouseMoveEvent(self, ev):
        if self._press_pos is None:
            super().mouseMoveEvent(ev)
            return
        d = ev.position() - self._press_pos
        if not self._dragging:
            if max(abs(d.x()), abs(d.y())) < self.DRAG_THRESHOLD:
                return
            self._dragging = True
            self._axis = "x" if abs(d.x()) >= abs(d.y()) else "y"
        units = d.x() if self._axis == "x" else -d.y()     # 往右 / 往上 = 加
        mult = 1.0
        mods = ev.modifiers()
        if mods & Qt.ShiftModifier:
            mult = 10.0
        elif mods & Qt.AltModifier:
            mult = 0.1
        if not self._started and self._begin:
            self._begin()                                  # 拖到超阈值才记撤销起点
            self._started = True
        self._put((self._press_val + units * self._step * mult) / self._unit)
        ev.accept()

    def mouseReleaseEvent(self, ev):
        was = self._dragging
        self._press_pos = None
        self._dragging = False
        if was:
            if self._started and self._end:
                self._end()
            self._started = False
            ev.accept()
            return
        super().mouseReleaseEvent(ev)

    # ---- 双击输入 ----
    def mouseDoubleClickEvent(self, ev):
        if not self._enabled() or self._edit is not None:
            super().mouseDoubleClickEvent(ev)
            return
        self._open_edit()
        ev.accept()

    def _open_edit(self):
        cur = self._current()
        ed = _NumEdit(self)
        ed.setGeometry(self.rect().adjusted(0, 0, 0, 0))
        ed.setText(f"{cur:g}")
        ed.selectAll()
        ed.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        ed.setStyleSheet(
            f"QLineEdit{{background:{P['card_soft']};color:{P['text']};"
            f"border:1px solid {P['accent']};border-radius:3px;padding:0 2px;"
            f"font-size:{self.font().pointSizeF():g}pt;}}")
        ed.show()
        ed.setFocus(Qt.MouseFocusReason)
        self._edit = ed

    def _close_edit(self):
        ed, self._edit = self._edit, None
        if ed is not None:
            ed.hide()
            ed.deleteLater()

    def _commit_edit(self, text: str):
        if self._edit is None:
            return
        self._edit._done = True                     # 避免 focusOut 再来一次
        v = eval_expr(text, self._current())
        self._close_edit()
        if v is None:
            return
        if self._begin:
            self._begin()
        self._put(v / self._unit)
        if self._end:
            self._end()

    def refresh(self, text: str | None = None, dim: bool = False):
        """外部改完值喊一声：刷新文字（没给 text 就按 fmt 重新算）。"""
        if text is None:
            if self._fmt:
                try:
                    text = self._fmt(self._current())
                except Exception:      # noqa: BLE001
                    text = self.text()
            else:
                text = self.text()
        self.setText(text)
        self.setObjectName("InspValDim" if dim else "InspVal")
        self.style().unpolish(self)
        self.style().polish(self)


# ---------------- 对话框里的数字框（应用级） ----------------

_SPIN_KEYS = ("_pighoush_num_wired",)


class _SpinWatch(QObject):
    """给所有 QAbstractSpinBox 挂上：没焦点不吃滚轮、能拖、能敲算式。"""

    DRAG_THRESHOLD = 3

    def __init__(self):
        super().__init__()
        self._state: dict[QAbstractSpinBox, dict] = {}      # 按控件本身做键，别用 id()

    # 只关心这几个控件类型
    @staticmethod
    def _spin_of(obj):
        if isinstance(obj, QAbstractSpinBox):
            return obj
        par = obj.parent() if obj is not None else None
        if isinstance(par, QAbstractSpinBox):
            return par
        return None

    def eventFilter(self, obj, ev):
        t = ev.type()
        spin = self._spin_of(obj)
        if spin is None:
            return False
        if t == QEvent.Wheel and not spin.hasFocus():
            return True                                   # 滚轮扫过不再误改数字
        le = spin.lineEdit()
        if obj is not spin and obj is not le:
            return False
        if t == QEvent.FocusIn:
            self._on_focus_in(spin)
        elif t == QEvent.FocusOut:
            self._on_focus_out(spin)
        elif t == QEvent.MouseButtonPress and obj is le:
            self._on_press(spin, ev)
        elif t == QEvent.MouseMove and obj is le:
            return self._on_move(spin, ev)
        elif t == QEvent.MouseButtonRelease and obj is le:
            self._on_release(spin)
        return False

    # -- 焦点进出：临时摘掉 validator，否则 `/` `*` 根本敲不进去 --
    def _on_focus_in(self, spin):
        le = spin.lineEdit()
        if le is None:
            return
        st = self._state.setdefault(spin, {})
        if "validator" not in st:
            st["validator"] = le.validator()
            le.setValidator(None)

    def _still_inside(self, spin) -> bool:
        """焦点只是从输入框挪到上下箭头/同一控件内 —— 别当成离开。"""
        fw = QApplication.focusWidget()
        return fw is spin or (spin.lineEdit() is not None and fw is spin.lineEdit())

    def _on_focus_out(self, spin):
        le = spin.lineEdit()
        st = self._state.get(spin) or {}
        if self._still_inside(spin):
            return
        if le is not None:
            text = le.text()
            v = eval_expr1(spin, text)
            if v is not None:
                spin.setValue(v)
                le.setText(spin.text())
            if st.get("validator") is not None:
                le.setValidator(st["validator"])
        st.pop("validator", None)
        self._state[spin] = st

    # -- 拖拽 --
    def _on_press(self, spin, ev):
        if ev.button() != Qt.LeftButton or not spin.isEnabled():
            return
        self._state.setdefault(spin, {})["drag"] = {
            "pos": ev.position(), "val": spin.value(), "on": False}

    def _on_move(self, spin, ev) -> bool:
        st = self._state.get(spin) or {}
        d = st.get("drag")
        if not d or not (ev.buttons() & Qt.LeftButton):
            return False
        dv = ev.position() - d["pos"]
        if not d["on"]:
            if max(abs(dv.x()), abs(dv.y())) < self.DRAG_THRESHOLD:
                return False
            d["on"] = True
        units = dv.x() if abs(dv.x()) >= abs(dv.y()) else -dv.y()
        mult = 10.0 if ev.modifiers() & Qt.ShiftModifier else (
            0.1 if ev.modifiers() & Qt.AltModifier else 1.0)
        step = spin.singleStep() or 1
        v = d["val"] + units * step * mult
        if isinstance(spin.value(), int):
            v = int(round(v))
        spin.setValue(v)
        return True                       # 吞掉，别让文字被选中

    def _on_release(self, spin):
        st = self._state.get(spin) or {}
        st.pop("drag", None)


def eval_expr1(spin, text: str) -> float | None:
    """数字框提交时用：纯数字不动（交给 Qt 自己解释），带运算符才接管。"""
    s = (text or "").strip().replace(",", "")
    if not s or _PLAIN.match(s):
        return None
    return eval_expr(s, spin.value())


_WATCH: _SpinWatch | None = None


def install(app: QApplication | None = None) -> _SpinWatch:
    """装一次就够（setup_app 里调）。已存在则复用，幂等。"""
    global _WATCH
    app = app or QApplication.instance()
    if _WATCH is None:
        _WATCH = _SpinWatch()
        app.installEventFilter(_WATCH)
    return _WATCH