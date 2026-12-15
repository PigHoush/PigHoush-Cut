"""U3 素材库栅格：缩略图卡片 + 搜索/分类过滤 + 双击插入时间轴。

卡片是自绘的（缩略图 + 名称 + 时长角标），数据来自 `app/model/media.py`（演示素材）
与 `app/io/probe.py`（真实导入），两者结构一致，栅格本身不区分来源。
"""
from __future__ import annotations

import json
import math
from pathlib import Path

from PySide6.QtCore import (QByteArray, QMimeData, QPoint, QPointF, QRect, QSettings, QSize,
                            Qt, Signal)
from PySide6.QtGui import (QColor, QDrag, QFont, QFontMetrics, QPainter, QPainterPath,
                           QPixmap, QPolygonF)
from PySide6.QtWidgets import (QApplication, QFrame, QGridLayout, QInputDialog, QLabel,
                               QMenu, QPushButton, QScrollArea, QSizePolicy, QVBoxLayout,
                               QWidget)

from ..model.media import MEDIA_MIME, MediaItem, fmt_dur
from .palette import P

CARD_W = 84           # 兜底宽度（老截图/单测按这个尺寸断言）
THUMB_H = 50          # 兜底缩略图高
CARD_H = 76           # 兜底整卡高
COLS = 3              # 兜底列数；实际按面板宽度算（见 _grid_metrics）
GAP = 8               # v0.8.35：6 → 8，卡片之间留出缝
CARD_R = 10           # 卡片圆角
THUMB_R = 8           # 缩略图圆角
# v0.8.35：卡片宽度跟着栏宽走。原来死定 84×66，左栏 288 时三列挤成一条、
# 缩略图只有 47 高，看不清拍的是什么；拖窄到 220 又直接裁边。
# 现在按可用宽度挑 1–4 列，卡片在 96–150 之间取整，缩略图按 16:9 长。
CARD_MIN_W = 96
CARD_MAX_W = 150
NAME_H = 26           # 名称行高度（字 9 + 上下留白）

# 排序档（v0.7.62）：key → 显示名。added = 导入顺序（新导入在前）
SORTS = [("added", "导入顺序"), ("name", "名称"), ("dur", "时长")]
# 分组筛选里「未分组」的哨兵值（真实分组名不可能等于它）
NON_GROUP = "\x00none"
# 多级文件夹的分隔符（v0.7.88）：`院景/内景` = 院景 下的 内景
SEP = "/"
BASKET_SUFFIX = ".pigfav.json"
# v0.8.2 空文件夹（还没装素材的分组）全局落盘：存 QSettings，换工程 / 重启都还在
FOLDERS_KEY = "medialib/extra_folders"


def load_extra_folders() -> set[str]:
    try:
        raw = QSettings("PigHoush", "PigHoushCut").value(FOLDERS_KEY, "") or ""
        data = json.loads(str(raw)) if raw else []
    except Exception:                  # noqa: BLE001 坏数据一律当没有，别让启动挂掉
        return set()
    return {p for p in (clean_path(str(x)) for x in data) if p}


def save_extra_folders(paths) -> None:
    try:
        QSettings("PigHoush", "PigHoushCut").setValue(
            FOLDERS_KEY,
            json.dumps(sorted(p for p in (clean_path(str(x)) for x in paths) if p),
                       ensure_ascii=False))
    except Exception:                  # noqa: BLE001 QSettings 写失败不该拦住建文件夹
        pass


def clean_path(name: str) -> str:
    """把用户输入 / 老工程的单级组名清洗成文件夹路径（v0.7.88）。

    规则：`\\` 统一成 `/`，逐段去空白，丢掉空段与 `.`，`..` 原样保留成段
    （只做显示，不落盘，不会真的越界）；结果不以 `/` 开头或结尾。
    """
    s = str(name or "").replace("\\", SEP)
    parts = [p.strip() for p in s.split(SEP)]
    return SEP.join(p for p in parts if p and p != ".")


def path_depth(p: str) -> int:
    return 0 if not p else p.count(SEP) + 1


def path_leaf(p: str) -> str:
    return (p or "").rsplit(SEP, 1)[-1]


def path_parent(p: str) -> str:
    return (p or "").rsplit(SEP, 1)[0] if SEP in (p or "") else ""


def with_parents(paths) -> list[str]:
    """补全中间层：只有 `a/b/c` 时也要有 `a`、`a/b`，否则树会缺枝（v0.7.88）。"""
    out = set()
    for p in paths:
        p = clean_path(p)
        if not p:
            continue
        acc = []
        for seg in p.split(SEP):
            acc.append(seg)
            out.add(SEP.join(acc))
    return list(out)


def tree_order(paths) -> list[tuple[str, int]]:
    """按树的先序排：父在子前、同层按中文序。返回 [(完整路径, 深度)]。"""
    names = with_parents(paths)
    kids: dict[str, list[str]] = {}
    for p in names:
        kids.setdefault(path_parent(p), []).append(p)
    for v in kids.values():
        v.sort(key=lambda x: path_leaf(x))
    out: list[tuple[str, int]] = []

    def walk(parent: str, depth: int):
        for p in kids.get(parent, []):
            out.append((p, depth))
            walk(p, depth + 1)

    walk("", 0)
    return out



def _star_polygon(cx: float, cy: float, r_out: float, r_in: float) -> QPolygonF:
    """五角星（10 点交替换半径），顶点朝上"""
    pts = []
    for i in range(10):
        r = r_out if i % 2 == 0 else r_in
        a = -math.pi / 2 + i * math.pi / 5
        pts.append(QPointF(cx + r * math.cos(a), cy + r * math.sin(a)))
    return QPolygonF(pts)


class MediaCard(QFrame):
    clicked = Signal(object)        # MediaItem
    activated = Signal(object)      # 双击 → 插入时间轴
    dragMove = Signal(object, object)   # (MediaItem, 全局鼠标点)
    dragDrop = Signal(object, object)   # 松手 (MediaItem, 全局鼠标点)
    favToggled = Signal(object)         # 点右上角星标
    menuRequested = Signal(object, object)   # 右键 (MediaItem, 全局点)

    def __init__(self, item: MediaItem, parent=None, width: int = 0):
        super().__init__(parent)
        self.item = item
        self.selected = False
        self.hover = False
        # v0.8.35：宽度由素材库按栏宽算好传进来；0 = 用兜底常量（单测/老脚本）
        self.cw = int(width) if width else CARD_W
        self.th = THUMB_H if not width else max(38, int(round(self.cw * 9 / 16)))
        self.ch = self.th + 3 + NAME_H if width else CARD_H
        self.setFixedSize(self.cw, self.ch)
        self.setCursor(Qt.PointingHandCursor)
        self.setContextMenuPolicy(Qt.DefaultContextMenu)
        self._refresh_tip()
        self._press_pos = None
        self._dragging = False
        self._manual_drag = False
        self._pix = QPixmap(str(item.thumb)) if item.thumb else QPixmap()
        if not self._pix.isNull():
            self._pix = self._pix.scaled(self.cw * 2, self.th * 2, Qt.KeepAspectRatioByExpanding,
                                         Qt.SmoothTransformation)

    # ---- 拖到时间轴 ----
    def set_thumb(self, path) -> bool:
        """v0.8.10：后台线程出好缩略图后回填。缩略图没到位时卡片先占位。"""
        if not path:
            return False
        pix = QPixmap(str(path))
        if pix.isNull():
            return False
        self.item.thumb = Path(str(path))
        self._pix = pix.scaled(self.cw * 2, self.th * 2, Qt.KeepAspectRatioByExpanding,
                               Qt.SmoothTransformation)
        self.update()
        return True

    def _refresh_tip(self):
        it = self.item
        extra = []
        if it.folder:
            extra.append(f"分组：{it.folder}")
        if it.fav:
            extra.append("已收藏")
        tip = f"{it.name}\n{it.tag} · {fmt_dur(it.dur)}"
        if extra:
            tip += "\n" + " · ".join(extra)
        self.setToolTip(tip)

    def star_rect(self) -> QRect:
        """右上角星标热区（比画出来的星略大，好点）"""
        return QRect(self.width() - 20, 3, 17, 17)

    def drag_mime(self) -> QMimeData:
        """素材卡 → 时间轴的拖拽载荷（同进程 JSON，路径/时长/是否有原声都带上）"""
        it = self.item
        payload = {
            "id": int(it.id), "name": it.name, "kind": it.kind, "dur": int(it.dur),
            "tag": it.tag, "src": it.src, "has_audio": bool(it.has_audio),
            "thumb": str(it.thumb) if it.thumb else "",
        }
        mime = QMimeData()
        mime.setData(MEDIA_MIME, QByteArray(json.dumps(payload, ensure_ascii=False).encode("utf-8")))
        return mime

    def _start_drag(self):
        drag = QDrag(self)
        drag.setMimeData(self.drag_mime())
        if not self._pix.isNull():
            drag.setPixmap(self._pix.scaled(self.cw, self.th, Qt.KeepAspectRatioByExpanding,
                                            Qt.SmoothTransformation))
            drag.setHotSpot(self.rect().center())
        self._dragging = True
        try:
            drag.exec(Qt.CopyAction)
        finally:
            self._dragging = False
            self._press_pos = None

    # ---- 事件 ----
    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            if self.star_rect().contains(e.position().toPoint()):
                # 星标只切收藏，不进拖拽流程
                self.favToggled.emit(self.item)
                e.accept()
                return
            self._press_pos = e.position().toPoint()
            self._manual_drag = False
            # 必须自己接收按下事件：QFrame 默认 ignore，事件会冒泡给父容器，
            # 之后鼠标 grab 在父容器上，MediaCard 再也收不到 mouseMove。
            e.accept()
            return
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        # 不用系统 QDrag：按下后卡片自己抓住鼠标，移动/松手都能收到，
        # 再按全局坐标交给时间轴算落点。这样不依赖 Windows OLE 拖放链路。
        if (self._press_pos is not None and e.buttons() & Qt.LeftButton
                and not self._dragging):
            if (not self._manual_drag
                    and (e.position().toPoint() - self._press_pos).manhattanLength()
                    >= QApplication.startDragDistance()):
                self._manual_drag = True
                self.setCursor(Qt.ClosedHandCursor)
            if self._manual_drag:
                self.dragMove.emit(self.item, e.globalPosition().toPoint())
                e.accept()
                return
        e.accept()

    def enterEvent(self, e):
        self.hover = True
        self.update()

    def leaveEvent(self, e):
        self.hover = False
        self.update()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton and self._manual_drag:
            self.dragDrop.emit(self.item, e.globalPosition().toPoint())
            self._manual_drag = False
            self._press_pos = None
            self.setCursor(Qt.PointingHandCursor)
            e.accept()
            return
        self._dragging = False
        self._press_pos = None
        if e.button() == Qt.LeftButton:
            self.clicked.emit(self.item)

    def mouseDoubleClickEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.activated.emit(self.item)

    def contextMenuEvent(self, e):
        self.menuRequested.emit(self.item, e.globalPos())
        e.accept()

    def set_selected(self, on: bool):
        if self.selected != on:
            self.selected = on
            self.update()

    # ---- 绘制 ----
    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        r = self.rect().adjusted(0, 0, -1, -1)

        if self.selected:
            bg = QColor(P["card_sel"])
        elif self.hover:
            bg = QColor(P["card_hover"])
        else:
            bg = QColor(P["card_bg"])
        p.setPen(Qt.NoPen)
        p.setBrush(bg)
        p.drawRoundedRect(r, CARD_R, CARD_R)

        # 缩略图（圆角裁切）
        tr = QRect(r.x() + 3, r.y() + 3, r.width() - 6, self.th)
        path = QPainterPath()
        path.addRoundedRect(tr, THUMB_R, THUMB_R)
        p.setClipPath(path)
        if not self._pix.isNull():
            p.drawPixmap(tr.x(), tr.y(), tr.width(), tr.height(),
                         self._pix.scaled(tr.size(), Qt.KeepAspectRatioByExpanding,
                                          Qt.SmoothTransformation))
        else:
            p.fillRect(tr, QColor(P["card_soft"]))
        # 时长角标
        txt = fmt_dur(self.item.dur)
        f = QFont("Microsoft YaHei UI", 7)
        p.setFont(f)
        fm = QFontMetrics(f)
        wd = fm.horizontalAdvance(txt) + 10
        badge = QRect(tr.right() - wd - 3, tr.bottom() - 15, wd, 13)
        p.setClipping(False)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(0, 0, 0, 195))
        p.drawRoundedRect(badge, 5, 5)
        # 角标底色两套主题都是半透明黑，字必须恒白（浅色主题下曾用 #1E2530，糊成一团）
        p.setPen(QColor("#FFFFFF"))
        p.drawText(badge, Qt.AlignCenter, txt)

        # 名称
        # v0.8.37：原先画的是 `tag or name`，而导入时 tag 被填成「1280×720」，
        # 于是所有视频卡都只显示分辨率、认不出是哪个素材。卡片只有一行副标题的
        # 宽度，先给名字；分辨率与场景标签留在 tooltip 里（见 _refresh_tip）。
        name_r = QRect(r.x() + 5, tr.bottom() + 5, r.width() - 10, self.ch - self.th - 8)
        p.setPen(QColor(P["text"]))
        f2 = QFont("Microsoft YaHei UI", 9)
        p.setFont(f2)
        p.drawText(name_r, Qt.AlignLeft | Qt.AlignVCenter,
                   QFontMetrics(f2).elidedText(self.item.name or self.item.tag,
                                               Qt.ElideRight, name_r.width()))

        # 描边：选中用强调色，hover 用弱一档
        if self.selected or self.hover:
            p.setBrush(Qt.NoBrush)
            p.setPen(QColor(P["accent"] if self.selected else P["card_line"]))
            p.drawRoundedRect(r, CARD_R, CARD_R)

        # 星标（v0.7.62）：收藏亮黄，未收藏只在 hover 时露淡色轮廓
        if self.item.fav or self.hover:
            sr = self.star_rect()
            cx, cy = sr.center().x() + 0.5, sr.center().y() + 0.5
            poly = _star_polygon(cx, cy, 6.0, 2.6)
            p.setPen(Qt.NoPen)
            if self.item.fav:
                p.setBrush(QColor(P["accent"]))
                p.drawPolygon(poly)
            else:
                p.setBrush(Qt.NoBrush)
                p.setPen(QColor(P["card_line"]))
                p.drawPolygon(poly)


class MediaLibrary(QWidget):
    insertRequested = Signal(object)
    selectChanged = Signal(object)
    countChanged = Signal(int)
    textNewRequested = Signal()          # 文字页「新建文字片段」
    mediaDragMove = Signal(object, object)   # 卡片手动拖到时间轴：移动
    mediaDragDrop = Signal(object, object)   # 卡片手动拖到时间轴：松手
    favChanged = Signal(object)          # 收藏 / 分组改了（工程标脏用）
    removeRequested = Signal(object)     # 右键「从素材库移除」

    def __init__(self, items: list[MediaItem], parent=None):
        super().__init__(parent)
        self.items = items
        self.filter_kind = "media"      # media | audio | text | fx | trans
        self.query = ""
        self.sort_key = "added"         # added | name | dur（v0.7.62）
        self.fav_only = False
        self.group = ""                 # "" 全部 / NON_GROUP 未分组 / 组名
        self._cards: list[MediaCard] = []
        self._current: MediaCard | None = None
        self.extra_folders: set[str] = load_extra_folders()   # v0.7.88 建的空文件夹；v0.8.2 落盘

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        self.scroll = QScrollArea()
        self.scroll.setObjectName("MediaScroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setFrameShape(QFrame.NoFrame)
        lay.addWidget(self.scroll, 1)

        self.holder = QWidget()
        self.holder.setObjectName("MediaHolder")
        self.grid = QGridLayout(self.holder)
        self.grid.setContentsMargins(10, 4, 10, 10)
        self.grid.setHorizontalSpacing(GAP)
        self.grid.setVerticalSpacing(GAP)
        self.grid.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        self.scroll.setWidget(self.holder)

        self.empty = QLabel("", self)
        self.empty.setObjectName("EmptyHint")
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.setWordWrap(True)
        self.empty.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

        # 文字页空态：一个「＋ 新建文字片段」按钮（剪映的「默认文本」入口）
        self.new_text_btn = QPushButton("＋ 新建文字片段", self)
        self.new_text_btn.setObjectName("GhostBtn")
        self.new_text_btn.clicked.connect(self.textNewRequested.emit)
        self.new_text_btn.setVisible(False)

        self.empty_box = QWidget(self)
        ev = QVBoxLayout(self.empty_box)
        ev.setContentsMargins(12, 12, 12, 12)
        ev.setSpacing(10)
        ev.addStretch(1)
        ev.addWidget(self.empty)
        ev.addWidget(self.new_text_btn, 0, Qt.AlignCenter)
        ev.addStretch(1)
        lay.addWidget(self.empty_box)

        self.rebuild()

    # ---- 增删 ----
    def add_items(self, items: list[MediaItem]) -> int:
        """真实导入的素材插在最前：导完就在第一屏，不用滚到底找"""
        if not items:
            return 0
        self.items[0:0] = list(items)
        self.rebuild()
        return len(items)

    def clear_items(self):
        self.items = []
        self.rebuild()

    # ---- 过滤 ----
    def set_filter(self, kind: str):
        self.filter_kind = kind
        self.rebuild()

    def set_query(self, text: str):
        self.query = (text or "").strip().lower()
        self.rebuild()

    def _match(self, it: MediaItem) -> bool:
        if self.filter_kind == "media":
            ok = it.kind in ("video", "still")
        elif self.filter_kind == "audio":
            ok = it.kind == "audio"
        else:
            ok = False                     # 文字/特效/转场：U3 之后接模板库
        if not ok:
            return False
        if self.fav_only and not self.item_fav(it):
            return False
        folder = clean_path(getattr(it, "folder", ""))
        if self.group == NON_GROUP:
            if folder:
                return False
        elif self.group:
            # v0.7.88：选中父文件夹时连同所有子级一起显示
            g = clean_path(self.group)
            if not (folder == g or folder.startswith(g + SEP)):
                return False
        if not self.query:
            return True
        return self.query in it.name.lower() or self.query in it.tag.lower()

    # ---- 排序 / 收藏 / 分组（v0.7.62） ----
    @staticmethod
    def item_fav(it: MediaItem) -> bool:
        return bool(getattr(it, "fav", False))

    def set_sort(self, key: str):
        self.sort_key = key if key in dict(SORTS) else "added"
        self.rebuild()

    def set_fav_only(self, on: bool):
        self.fav_only = bool(on)
        self.rebuild()

    def set_group(self, name: str):
        self.group = name or ""
        self.rebuild()

    def groups(self) -> list[str]:
        """当前素材里出现过的文件夹路径（含中间层 + 空文件夹），按树先序排（v0.7.88）"""
        raw = {clean_path(getattr(it, "folder", "")) for it in self.items}
        raw |= {clean_path(p) for p in self.extra_folders}
        raw.discard("")
        return [p for p, _d in tree_order(raw)]

    def folder_rows(self) -> list[tuple[str, int, str]]:
        """给下拉用：[(完整路径, 深度, 末级名)]，父在子前（v0.7.88）"""
        raw = {clean_path(getattr(it, "folder", "")) for it in self.items}
        raw |= {clean_path(p) for p in self.extra_folders}
        raw.discard("")
        return [(p, d, path_leaf(p)) for p, d in tree_order(raw)]

    def add_folder(self, path: str) -> str:
        """建一个空文件夹（有素材后才是实体）；返回清洗后的路径（v0.7.88）

        v0.8.2：建完立刻写 QSettings，重启后空文件夹还在（不再随会话消失）。
        """
        p = clean_path(path)
        if p:
            self.extra_folders.add(p)
            save_extra_folders(self.extra_folders)
        return p

    def toggle_fav(self, it: MediaItem) -> bool:
        it.fav = not bool(getattr(it, "fav", False))
        self.rebuild()
        self.favChanged.emit(it)
        return it.fav

    def set_group_of(self, it: MediaItem, folder: str):
        it.folder = clean_path(folder)
        self.rebuild()
        self.favChanged.emit(it)

    # ---- 收藏夹导出 / 导入（v0.7.88）----
    @staticmethod
    def _src_key(it: MediaItem) -> str:
        return str(getattr(it, "src", "") or "").replace("\\", "/").lower()

    def export_basket(self, path, fav_only: bool = True) -> int:
        """把收藏 / 分组写成 JSON；返回写入条数。

        `fav_only=True` 只导收藏的条目，`False` 导全部（用来把整套分组结构
        搬到另一台机器 / 另一个工程）。不含媒体文件本体，只记路径与标签。
        """
        rows = []
        for it in self.items:
            if fav_only and not self.item_fav(it):
                continue
            folder = clean_path(getattr(it, "folder", ""))
            rows.append({"src": str(getattr(it, "src", "") or ""),
                         "name": str(getattr(it, "name", "") or ""),
                         "folder": folder,
                         "fav": bool(getattr(it, "fav", False)),
                         "tag": str(getattr(it, "tag", "") or "")})
        data = {"app": "PigHoush Cut", "kind": "fav-basket", "version": 1,
                "fav_only": bool(fav_only), "items": rows}
        tmp = str(path) + ".tmp"
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        import os
        os.replace(tmp, path)
        return len(rows)

    def import_basket(self, path) -> tuple[int, list[str], list[str]]:
        """读 JSON 回来，按 src（绝对路径）匹配，其次按名字匹配。

        返回 (恢复条数, 未找到的 src 列表, 新增的文件夹路径列表)。
        **不删**本地已有的收藏与分组，只做覆盖式合并（导入文件更大权限）。
        """
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        rows = data.get("items") if isinstance(data, dict) else data
        if not isinstance(rows, list):
            raise ValueError("不是一个收藏夹文件")
        by_src = {self._src_key(it): it for it in self.items if self._src_key(it)}
        by_name: dict[str, MediaItem] = {}
        for it in self.items:
            by_name.setdefault(str(getattr(it, "name", "") or "").lower(), it)
        hit = 0
        missing: list[str] = []
        new_folders: list[str] = []
        for r in rows:
            if not isinstance(r, dict):
                continue
            src = str(r.get("src") or "")
            it = by_src.get(src.replace("\\", "/").lower())
            if it is None:
                nm = str(r.get("name") or "").lower()
                it = by_name.get(nm) if nm else None
            if it is None:
                if src or r.get("name"):
                    missing.append(src or str(r.get("name")))
                continue
            folder = clean_path(str(r.get("folder") or ""))
            if folder and folder not in new_folders:
                new_folders.append(folder)
            it.folder = folder
            it.fav = bool(r.get("fav"))
            tag = str(r.get("tag") or "")
            if tag:
                it.tag = tag
            hit += 1
        self.rebuild()
        return hit, missing, new_folders

    def _sorted(self, items: list[MediaItem]) -> list[MediaItem]:
        if self.sort_key == "name":
            return sorted(items, key=lambda x: ((x.tag or x.name).lower(), x.name.lower()))
        if self.sort_key == "dur":
            # 长的排前面：找长段素材时不用翻到最后
            return sorted(items, key=lambda x: -int(x.dur or 0))
        return list(items)          # added：items 本身已是导入顺序（新的插最前）

    def _on_card_menu(self, it: MediaItem, gpos):
        self.build_card_menu(it).exec(gpos)

    def build_card_menu(self, it: MediaItem) -> QMenu:
        """建卡片右键菜单（返回不弹；截图 / 单测都靠它查结构）"""
        m = QMenu(self)
        m.addAction("取消收藏" if self.item_fav(it) else "收藏",
                    lambda: self.toggle_fav(it))
        m.addAction("插入到时间轴", lambda: self._on_activate(it))
        m.addSeparator()
        sub = m.addMenu("移到文件夹")
        cur = clean_path(getattr(it, "folder", ""))
        rows = self.folder_rows()
        has_children = {path_parent(p) for p, _d, _l in rows}

        def fill(menu: QMenu, parent: str):
            for p, _d, leaf in rows:
                if path_parent(p) != parent:
                    continue
                mm = "✓ " if cur == p else ""
                if p in has_children:
                    node = menu.addMenu(f"{mm}{leaf}")
                    act = node.addAction(f"放进「{leaf}」")
                    act.triggered.connect(lambda _=False, p=p: self.set_group_of(it, p))
                    fill(node, p)
                else:
                    act = menu.addAction(f"{mm}{leaf}")
                    act.triggered.connect(lambda _=False, p=p: self.set_group_of(it, p))

        fill(sub, "")
        if rows:
            sub.addSeparator()
        sub.addAction("未分组", lambda: self.set_group_of(it, ""))
        sub.addAction("新建文件夹…", lambda: self._new_group_for(it))
        if cur:
            sub.addAction("在此文件夹下新建子文件夹…",
                          lambda: self._new_group_for(it, parent=cur))
        m.addSeparator()
        m.addAction("从素材库移除", lambda: self.removeRequested.emit(it))
        return m

    def _new_group_for(self, it: MediaItem, parent: str = ""):
        title = "新建子文件夹" if parent else "新建文件夹"
        tip = f"在「{parent}」下新建，用 / 可再分一级："
        name, ok = QInputDialog.getText(self, title, tip if parent else "文件夹名（用 / 分层）：")
        if not ok:
            return
        raw = (name or "").strip()
        if not raw:
            return
        full = clean_path(f"{parent}{SEP}{raw}" if parent else raw)
        if full and full != parent:
            self.set_group_of(it, full)

    def rebuild(self):
        cur_item = self.current_item()
        while self.grid.count():
            w = self.grid.takeAt(0)
            if w.widget():
                # deleteLater 要等事件循环回收，这中间旧卡还看得见（筛选后重影）。
                # 先摘父级立刻隐藏，再排队删除。
                w.widget().setParent(None)
                w.widget().deleteLater()
        self._cards = []
        self._current = None

        shown = self._sorted([it for it in self.items if self._match(it)])
        cols, card_w = self._grid_metrics()
        for i, it in enumerate(shown):
            c = MediaCard(it, width=card_w)
            c.clicked.connect(self._on_click)
            c.activated.connect(self._on_activate)
            c.dragMove.connect(self.mediaDragMove)
            c.dragDrop.connect(self.mediaDragDrop)
            c.favToggled.connect(self.toggle_fav)
            c.menuRequested.connect(self._on_card_menu)
            self.grid.addWidget(c, i // cols, i % cols)
            self._cards.append(c)

        # 排序 / 收藏 / 分组刷新后保住原选中项
        if cur_item is not None:
            card = next((c for c in self._cards if c.item is cur_item), None)
            if card is not None:
                self._current = card
                card.set_selected(True)

        if shown:
            self.scroll.setVisible(True)
            self.empty_box.setVisible(False)
            self.new_text_btn.setVisible(False)
        else:
            self.scroll.setVisible(False)
            self.empty_box.setVisible(True)
            self.new_text_btn.setVisible(self.filter_kind == "text")
            if not self.items:
                hint = ("素材库为空 · 点上方「＋ 导入媒体」，或把文件拖进来"
                        if self.filter_kind != "audio"
                        else "音频库为空 · 点上方「＋ 导入媒体」，或拖音频进来")
            elif self.fav_only and not any(self.item_fav(it) for it in self.items):
                hint = "收藏夹是空的 · 点卡片右上角 ☆ 或右键「收藏」"
            elif self.group and not any(
                    (self.group == NON_GROUP and not getattr(it, "folder", ""))
                    or getattr(it, "folder", "") == self.group for it in self.items):
                hint = "这个分组里还没有素材 · 右键卡片「移到分组」"
            else:
                hint = {
                    "media": "没有匹配的素材 · 换个关键词",
                    "audio": "没有匹配的音频 · 换个关键词",
                    "text": "还没有文字 · 点下面「＋ 新建文字片段」开始打字",
                    "fx": "特效库尚未接入（U3 后半段）",
                    "trans": "转场库尚未接入（U3 后半段）",
                }[self.filter_kind]
            self.empty.setText(hint)
        self.countChanged.emit(len(shown))

    # ---- 交互 ----
    def _on_click(self, item: MediaItem):
        card = next((c for c in self._cards if c.item is item), None)
        if self._current and self._current is not card:
            self._current.set_selected(False)
        self._current = card
        if card:
            card.set_selected(True)
        self.selectChanged.emit(item)

    def _on_activate(self, item: MediaItem):
        self._on_click(item)
        self.insertRequested.emit(item)

    def current_item(self) -> MediaItem | None:
        return self._current.item if self._current else None

    # ---- 栅格尺寸自适应（v0.8.35） ----
    def _avail_w(self) -> int:
        vw = 0
        try:
            vw = self.scroll.viewport().width()
        except Exception:               # noqa: BLE001 构造期还没 widget 时兜底
            vw = 0
        if vw <= 0:
            vw = self.width()
        return max(0, vw - 20)           # 左右各 10 的格边距

    def _cols(self) -> int:
        return self._grid_metrics()[0]

    def _grid_metrics(self) -> tuple[int, int]:
        """按可用宽度挑列数与卡片宽度。

        左栏默认 288（扣掉滚动条 ≈ 268 可用），最窄能拖到 220。
        目标卡片宽度 130 左右（缩略图 16:9 才看得清拍的是什么），
        夹在 96–150 之间，列数上限 4。
        """
        avail = self._avail_w()
        cols = max(1, min(4, int(round(avail / 130.0))))
        w = (avail - GAP * (cols - 1)) // max(1, cols)
        if w < CARD_MIN_W:
            # 太窄就少一列，别硬塞
            if cols > 1:
                cols -= 1
                w = (avail - GAP * (cols - 1)) // max(1, cols)
            w = max(CARD_MIN_W, w)
        w = min(CARD_MAX_W, w)
        return cols, int(w)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        key = self._grid_metrics()
        if key == getattr(self, "_grid_now", None):
            return
        self._grid_now = key
        # 拖动分栏时 resize 是连续的，攒一下再重排，避免每像素重建一遍卡片
        t = getattr(self, "_relayout_timer", None)
        if t is None:
            from PySide6.QtCore import QTimer
            t = QTimer(self)
            t.setSingleShot(True)
            t.setInterval(80)
            t.timeout.connect(self.rebuild)
            self._relayout_timer = t
        t.start()

    def sizeHint(self) -> QSize:
        return QSize(264, 400)

