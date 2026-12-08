"""v0.7.65 基础剪辑补齐：Q/W 删左删右、替换素材、音量线直拖、淡入淡出拖柄、
跨轨编组、解除音画链接、片段层级、片段停用、Ctrl+D 复制到播放头、片段重命名。

跑：runtime\\editor-python\\Scripts\\python.exe tools\\_smoke_basicedit.py
"""
import os
import sys
from pathlib import Path

os.environ.setdefault("PIGCUT_NO_RECOVER", "1")
os.environ.setdefault("PIGCUT_NO_PROXY", "1")

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from app.io.otio import from_otio, to_otio  # noqa: E402
from app.model.project import Clip, empty_project  # noqa: E402
from app.ui.timeline import TimelineView  # noqa: E402

app = QApplication.instance() or QApplication(sys.argv)
PASS = FAIL = 0


def chk(name, cond, extra=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok  {name} {extra}")
    else:
        FAIL += 1
        print(f"  FAIL {name} {extra}")


class _F:
    def __init__(self, p):
        self._p = p

    def toPoint(self):
        return self._p


class _Ev:
    def __init__(self, pos):
        self._p = pos

    def position(self):
        return _F(self._p)

    def buttons(self):
        return Qt.LeftButton


def build(view):
    p = empty_project("t")
    view.project = p
    v1 = p.track_by_tag("V1")
    v2 = p.track_by_tag("V2")
    a1 = p.track_by_tag("A1")
    v1.clips = [Clip(id=1, name="A", start=0, dur=50, track="video"),
                Clip(id=2, name="B", start=80, dur=50, track="video")]
    v2.clips = [Clip(id=3, name="画中画", start=40, dur=30, track="overlay")]
    a1.clips = [Clip(id=4, name="原声", start=0, dur=50, track="voice")]
    view.fps = 25
    view.px_per_sec = 40.0
    view.scroll_x = 0
    view.playhead = 0
    view.selection = set()
    view.undo_stack = type(view.undo_stack)()
    view._sync_scrollbar()
    view.resize(1200, 380)
    view.show()
    app.processEvents()
    return v1, v2, a1


def row_xy(view, tag, frame, y_off=0.5):
    i = next(i for i, t in enumerate(view.rows()) if t.tag == tag)
    rr = view.row_rect(i)
    return QPoint(int(view.frame_to_x(frame)), int(rr.top() + rr.height() * y_off))


def clip_row(view, clip):
    return next(i for i, t in enumerate(view.rows()) if clip in t.clips)


def drag(view, p0, p1):
    QTest.mousePress(view, Qt.LeftButton, Qt.NoModifier, p0)
    app.processEvents()
    mid = QPoint((p0.x() + p1.x()) // 2, (p0.y() + p1.y()) // 2)
    for p in (mid, p1):
        view.mouseMoveEvent(_Ev(p))
        app.processEvents()
    QTest.mouseRelease(view, Qt.LeftButton, Qt.NoModifier, p1)
    app.processEvents()


def main():
    view = TimelineView(empty_project("t"))

    print("\n=== 1. 模型 + 序列化：group_id / layer / disabled ===")
    v1, v2, a1 = build(view)
    c1 = v1.clips[0]
    c1.group_id = "G1"
    c1.layer = 3
    c1.disabled = True
    doc = to_otio(view.project)
    back = from_otio(doc)
    b1 = back.track_by_tag("V1").clips[0]
    chk("group_id 往返", b1.group_id == "G1", b1.group_id)
    chk("layer 往返", int(b1.layer) == 3, b1.layer)
    chk("disabled 往返", bool(b1.disabled) is True, b1.disabled)
    c1.group_id, c1.layer, c1.disabled = "", 0, False

    print("\n=== 2. Q 删左（播放头左侧） + 主轨前移 ===")
    v1, v2, a1 = build(view)
    view.playhead = 20
    n = view.trim_side_at_playhead("left")
    a, b = v1.clips[0], v1.clips[1]
    ac = a1.clips[0]
    chk("返工段数 2（V1 + A1 原声）", n == 2, n)
    chk("起点挪到播放头", a.start == 20, a.start)
    chk("时长缩短", a.dur == 30, a.dur)
    chk("源入点跟进", a.src_in == 20, a.src_in)
    chk("后续片段前移 20", b.start == 60, b.start)
    chk("音频段同步裁左", (ac.start, ac.dur, ac.src_in) == (20, 30, 20),
        (ac.start, ac.dur, ac.src_in))
    view.undo()
    chk("撤销回原样", (a.start, a.dur, a.src_in, b.start) == (0, 50, 0, 80),
        (a.start, a.dur, a.src_in, b.start))
    chk("撤销回音频", (ac.start, ac.dur) == (0, 50), (ac.start, ac.dur))

    print("\n=== 3. W 删右（播放头右侧） ===")
    v1, v2, a1 = build(view)
    view.playhead = 30
    n = view.trim_side_at_playhead("right")
    a = v1.clips[0]
    chk("返工段数 2（V1 + A1 原声）", n == 2, n)
    chk("终点收到播放头", (a.start, a.dur) == (0, 30), (a.start, a.dur))
    chk("后续片段前移 20", v1.clips[1].start == 60, v1.clips[1].start)
    view.undo()
    chk("撤销回原样", (a.dur, v1.clips[1].start) == (50, 80),
        (a.dur, v1.clips[1].start))

    print("\n=== 4. Ctrl+D 复制到播放头 ===")
    v1, v2, a1 = build(view)
    view.selection = {1}
    view.playhead = 200
    n = view.dup_to_playhead()
    chk("复制段数 1", n == 1, n)
    newc = [c for c in v1.clips if c.id not in (1, 2)]
    chk("多出一段", len(newc) == 1, len(newc))
    chk("落在播放头", newc and newc[0].start == 200, newc and newc[0].start)
    chk("副本被选中", view.selection == {newc[0].id} if newc else False, view.selection)
    view.undo()
    chk("撤销后回到 2 段", len(v1.clips) == 2, len(v1.clips))

    print("\n=== 5. 音量线直拖（gain） ===")
    v1, v2, a1 = build(view)
    ac = a1.clips[0]
    row = clip_row(view, ac)
    r = view.clip_rect(ac, row)
    y0 = int(view._gain_y(r, ac.gain))
    p0 = QPoint(int(view.frame_to_x(ac.start + 10)), y0)
    p1 = QPoint(p0.x(), int(r.top() + 8))
    drag(view, p0, p1)
    chk("拖动后音量变大", float(ac.gain) > 3.0, round(float(ac.gain), 2))
    chk("入了一条撤销", bool(view.undo_stack.can_undo), view.undo_stack.can_undo)
    view.undo()
    chk("撤销回到 0 dB", abs(float(ac.gain)) < 0.01, ac.gain)

    print("\n=== 6. 淡入淡出拖柄 ===")
    v1, v2, a1 = build(view)
    ac = a1.clips[0]
    row = clip_row(view, ac)
    r = view.clip_rect(ac, row)
    fx = view._fade_handle_x(ac, r, "l")
    p0 = QPoint(int(fx), int(r.top() + 5))
    p1 = QPoint(int(fx + 40), int(r.top() + 5))
    drag(view, p0, p1)
    chk("淡入 > 0", int(ac.fade_in) > 4, ac.fade_in)
    view.undo()
    chk("撤销回 0", int(ac.fade_in) == 0, ac.fade_in)

    print("\n=== 7. 跨轨编组：点一段整组选中 ===")
    v1, v2, a1 = build(view)
    view.selection = {1, 2, 3}
    gid = view.group_selection()
    chk("拿到组 id", bool(gid), gid)
    chk("三段同组", {c.group_id for c in (v1.clips[0], v1.clips[1], v2.clips[0])} == {gid},
        [c.group_id for c in (v1.clips[0], v1.clips[1], v2.clips[0])])
    view.selection = set()
    p = row_xy(view, "V1", 20)
    QTest.mousePress(view, Qt.LeftButton, Qt.NoModifier, p)
    app.processEvents()
    chk("点一段选中三段", view.selection == {1, 2, 3}, view.selection)
    QTest.mouseRelease(view, Qt.LeftButton, Qt.NoModifier, p)
    app.processEvents()
    n = view.ungroup_selection()
    chk("解编组 3 段", n == 3, n)
    chk("group_id 清空", not any(c.group_id for c in (v1.clips[0], v1.clips[1], v2.clips[0])))

    print("\n=== 8. 解除音画链接 ===")
    v1, v2, a1 = build(view)
    v1.clips[0].link_id = "L9"
    a1.clips[0].link_id = "L9"
    view.selection = {1}
    n = view.unlink_selection()
    chk("解链 2 段", n == 2, n)
    chk("两段 link_id 为空", not v1.clips[0].link_id and not a1.clips[0].link_id)
    view.undo()
    chk("撤销回 L9", v1.clips[0].link_id == "L9" and a1.clips[0].link_id == "L9")

    print("\n=== 9. 片段层级 ===")
    v1, v2, a1 = build(view)
    c = v2.clips[0]
    ok = view.set_layer(c, mode="top")
    chk("置顶被接受", ok is True, ok)
    chk("层级 > 其它", int(c.layer) > max(int(o.layer) for o in v1.clips), c.layer)
    lay = int(c.layer)
    view.set_layer(c, delta=-1)
    chk("下移一层", int(c.layer) == lay - 1, c.layer)
    view.undo()
    chk("撤销回置顶值", int(c.layer) == lay, c.layer)

    print("\n=== 10. 片段停用（引擎 _visible / _audible） ===")
    from app.engine.compositor import _audible, _visible
    v1, v2, a1 = build(view)
    c = v1.clips[0]
    view.selection = {1}
    view.toggle_disabled(c)
    chk("disabled 为真", bool(c.disabled) is True)
    chk("_visible 过滤", _visible(view.project, c) is False, _visible(view.project, c))
    chk("_audible 过滤", _audible(view.project, c) is False, _audible(view.project, c))
    view.undo()
    chk("撤销后可见", _visible(view.project, c) is True and bool(c.disabled) is False)

    print("\n=== 11. 替换素材 ===")
    v1, v2, a1 = build(view)
    c = v1.clips[0]
    c.src_in = 12
    c.brightness = 30.0
    c.kf = {"opacity": [(0, 1.0)]}
    ok = view.replace_source(c, r"D:\fake\new_source.mp4", dur=8)
    chk("替换成功", ok is True, ok)
    chk("src 换掉", c.src.endswith("new_source.mp4"), c.src)
    chk("src_in 钳到新源", int(c.src_in) == 6, c.src_in)
    chk("调色保留", abs(float(c.brightness) - 30.0) < 0.01, c.brightness)
    chk("关键帧保留", "opacity" in c.kf, list(c.kf))
    view.undo()
    chk("撤销回原 src", "fake" not in (c.src or ""), c.src)

    print("\n=== 12. 片段重命名 ===")
    v1, v2, a1 = build(view)
    c = v1.clips[0]
    ok = view.rename_clip(c, "  新名字  ")
    chk("改名成功", ok is True and c.name == "新名字", (ok, c.name))
    view.undo()
    chk("撤销回 A", c.name == "A", c.name)

    print("\n=== 13. 分割的撤销粒度（视频+原声一次 Ctrl+Z 全回） ===")
    v1, v2, a1 = build(view)
    before = ([(c.id, c.start, c.dur, c.src_in) for c in v1.clips],
              [(c.id, c.start, c.dur, c.src_in) for c in a1.clips])
    view.playhead = 20
    n = view.split_at_playhead()
    chk("分割命中 2 段（V1 + A1 原声）", n == 2, n)
    chk("撤销栈只多了 1 条", len(view.undo_stack._undo) == 1, len(view.undo_stack._undo))
    view.undo()
    after = ([(c.id, c.start, c.dur, c.src_in) for c in v1.clips],
             [(c.id, c.start, c.dur, c.src_in) for c in a1.clips])
    chk("一次撤销视频段回原样", after[0] == before[0], (before[0], after[0]))
    chk("一次撤销原声回原样", after[1] == before[1], (before[1], after[1]))

    print("\n=== 14. 分割的剪映语义：有选中只切选中 / 锁定轨跳过 ===")
    v1, v2, a1 = build(view)
    view.selection = {1}          # 只选中 A
    view.playhead = 20
    n = view.split_at_playhead()
    chk("只切选中的：命中 1 段", n == 1, n)
    chk("原声没被切", len(a1.clips) == 1, len(a1.clips))
    chk("V1 由 2 段切成 3 段", len(v1.clips) == 3, len(v1.clips))
    view.undo()

    v1, v2, a1 = build(view)
    view.selection = set()
    v1.locked = True
    view.playhead = 20
    n = view.split_at_playhead()
    chk("锁定 V1 后只剩原声被切", n == 1, n)
    chk("锁定轨没动", len(v1.clips) == 2, len(v1.clips))
    v1.locked = False
    view.undo()

    print("\n=== 15. Esc 取消拖动 ===")
    v1, v2, a1 = build(view)
    view.selection = {1}
    c = v1.clips[0]
    row = clip_row(view, c)
    rr = view.clip_rect(c, row)
    p0 = QPoint(int(view.frame_to_x(25)), int(rr.top() + rr.height() // 2))
    QTest.mousePress(view, Qt.LeftButton, Qt.NoModifier, p0)
    app.processEvents()
    p1 = QPoint(p0.x() + 48, p0.y())
    view.mouseMoveEvent(_Ev(p1))
    app.processEvents()
    chk("拖动中已位移", int(c.start) != 0, int(c.start))
    QTest.keyClick(view, Qt.Key_Escape)
    app.processEvents()
    QTest.mouseRelease(view, Qt.LeftButton, Qt.NoModifier, p1)
    app.processEvents()
    chk("Esc 后回到原位", int(v1.clips[0].start) == 0, int(v1.clips[0].start))
    chk("撤销栈没多", len(view.undo_stack._undo) == 0, len(view.undo_stack._undo))

    print(f"\nPASS={PASS}  FAIL={FAIL}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
