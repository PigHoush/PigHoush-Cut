"""弹窗记忆（v0.8.24）：位置、尺寸、上次勾的选项。

以前每个弹窗（导出设置 / 导出任务 / 字幕样式 / 配音 / 踩点 / 多机位 / 复合片段 …）
都是「每次打开回到默认大小和默认位置」，导出设置连上次选的目录、平台预设、
码率档、关键帧间隔都要重填一遍。这里收在一处：

    m = memo("export")
    m.remember(dlg)             # 打开即还原上次的位置尺寸，关一次记一次
    m.restore_combo(dlg.cb_res, "res")
    m.restore_check(dlg.ck_audio, "audio")
    ...                         # 存：m.save_all({"res": dlg.cb_res, ...})

两条纪律：

- **位置过屏检查**。上次那个坐标可能落在已经拔掉的外接屏上，restore 完要看还在不在
  某块可用屏幕里；不在就丢掉，别让弹窗开到看不见的地方。
- **只记用户真选过的**。当前值来自工程（分辨率跟画布、字幕有无 T1 轨道）的项，
  没存过就用工程推导出来的默认值，不用"上次"去盖掉工程上下文。
"""
from __future__ import annotations

from PySide6.QtCore import QByteArray, QSettings
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDoubleSpinBox,
                               QLineEdit, QSpinBox)

_ORG = "PigHoush"
_APP = "PigHoushCut"

_GEO = "dlg/%s/geo"          # QByteArray（saveGeometry）
_OPT = "dlg/%s/%s"           # 选项值


def qs() -> QSettings:
    # 无参 QSettings() 在本工程会写盘失败（status=AccessError），统一显式给组织与应用名
    return QSettings(_ORG, _APP)


def _on_screen(dlg: QDialog) -> bool:
    """还原出来的矩形还落在某块屏幕里吗（换屏 / 拔外接屏之后为 False）"""
    r = dlg.frameGeometry()
    for sc in QGuiApplication.screens():
        if sc.availableGeometry().intersects(r):
            return True
    return False


def _as_bytes(raw) -> QByteArray:
    """QSettings 回读的类型可能是 QByteArray，也可能是 bytes（平台/后端差异）。"""
    if isinstance(raw, QByteArray):
        return raw
    if isinstance(raw, (bytes, bytearray)):
        return QByteArray(bytes(raw))
    return QByteArray()


def _coerce(raw, default):
    """QSettings 的 INI 后端会把 bool 读成 "true"、int 读成 "3"，按 default 的类型转回来。"""
    if raw is None:
        return default
    try:
        if isinstance(default, bool):
            return str(raw).strip().lower() in ("true", "1", "yes")
        if isinstance(default, int):
            return int(float(raw))
        if isinstance(default, float):
            return float(raw)
        if isinstance(default, str):
            return str(raw)
    except (TypeError, ValueError):
        return default
    return raw


class Memo:
    """一个弹窗的记忆对象。key 是稳定的字符串（"export" / "caption" …）。"""

    def __init__(self, key: str):
        self.key = str(key)
        self.qs = qs()

    # ---------- 位置 / 尺寸 ----------
    def restore_geo(self, dlg: QDialog) -> bool:
        raw = self.qs.value(_GEO % self.key, None)
        if raw is None:
            return False
        ba = _as_bytes(raw)
        if ba.isEmpty():
            return False
        dlg.restoreGeometry(ba)
        if not _on_screen(dlg):
            # 上次的位置已经不在任何屏幕上：不搬回来，让调用方的默认尺寸生效
            return False
        return True

    def save_geo(self, dlg: QDialog) -> None:
        self.qs.setValue(_GEO % self.key, dlg.saveGeometry())

    def remember(self, dlg: QDialog) -> None:
        """打开就还原；关闭（确定 / 取消 / 右上角 ×）都记一次。"""
        self.restore_geo(dlg)
        dlg.finished.connect(lambda _r=0: self.save_geo(dlg))

    # ---------- 选项 ----------
    def restore_combo(self, cb: QComboBox, name: str, default=None) -> bool:
        """按 itemData 找，找不到（预设改过 / 项被删）就退回 default。"""
        want = self.qs.value(_OPT % (self.key, name), None)
        if want is None:
            return False
        idx = cb.findData(want)
        if idx < 0 and isinstance(want, str):
            # INI 读回来是字符串，itemData 是 int / float 时要转一次
            for cast in (int, float):
                try:
                    idx = cb.findData(cast(want))
                except (TypeError, ValueError):
                    idx = -1
                if idx >= 0:
                    break
        if idx < 0:
            return False
        cb.setCurrentIndex(idx)
        return True

    def restore_check(self, ck: QCheckBox, name: str, default: bool | None = None) -> bool:
        raw = self.qs.value(_OPT % (self.key, name), None)
        if raw is None:
            if default is not None:
                ck.setChecked(bool(default))
            return False
        ck.setChecked(str(raw).lower() in ("true", "1", "yes"))
        return True

    def restore_spin(self, sp: QSpinBox | QDoubleSpinBox, name: str,
                     default=None) -> bool:
        raw = self.qs.value(_OPT % (self.key, name), None)
        if raw is None:
            if default is not None:
                sp.setValue(default)
            return False
        try:
            sp.setValue(float(raw) if isinstance(sp, QDoubleSpinBox) else int(float(raw)))
        except (TypeError, ValueError):
            return False
        return True

    def restore_line(self, le: QLineEdit, name: str, default: str = "") -> bool:
        raw = self.qs.value(_OPT % (self.key, name), None)
        if raw is None or str(raw) == "":
            le.setText(default)
            return False
        le.setText(str(raw))
        return True

    def get(self, name: str, default=None):
        return _coerce(self.qs.value(_OPT % (self.key, name), None), default)

    def set(self, name: str, value) -> None:
        self.qs.setValue(_OPT % (self.key, name), value)

    def save_all(self, mapping: dict) -> None:
        """一把存：{name: 控件}，按控件类型决定怎么取值。"""
        for name, w in mapping.items():
            if isinstance(w, QComboBox):
                data = w.currentData()
                if data is not None:
                    self.set(name, data)
            elif isinstance(w, QCheckBox):
                self.set(name, bool(w.isChecked()))
            elif isinstance(w, (QSpinBox, QDoubleSpinBox)):
                self.set(name, w.value() if isinstance(w, QDoubleSpinBox) else int(w.value()))
            elif isinstance(w, QLineEdit):
                self.set(name, w.text())

    def clear(self) -> None:
        """只清这个弹窗的键（测试 / 恢复默认用）。"""
        self.qs.remove("dlg/%s" % self.key)
        self.qs.sync()


_MEMOS: dict[str, Memo] = {}


def memo(key: str) -> Memo:
    m = _MEMOS.get(key)
    if m is None:
        m = Memo(key)
        _MEMOS[key] = m
    return m


def remember(dlg: QDialog, key: str) -> Memo:
    """一行接上：打开还原位置尺寸，关一次（确定/取消/×）记一次。"""
    m = memo(key)
    m.restore_geo(dlg)
    dlg.finished.connect(lambda _r=0: m.save_geo(dlg))
    return m