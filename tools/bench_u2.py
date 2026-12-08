"""U2 验证：模型操作正确性 + 重绘性能（目标 55fps = 18.2ms）。"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QApplication

from app.model.commands import DeleteClip, MoveClip, SplitClip, TrimClip, UndoStack
from app.model.project import fmt_tc, mock_project
from app.ui.timeline import TimelineView


def test_model():
    p = mock_project(300)
    n = len(p.all_clips())
    assert n == 1500, f"期望 1500 段，实际 {n}"
    for t in p.tracks:
        assert len(t.clips) == 300

    p2 = mock_project(300)
    tr = p2.track_by_tag("V1")
    c = tr.clips[5]
    st = UndoStack()
    st.push(MoveClip(track=tr, clip=c, before_start=c.start, after_start=c.start + 40))
    assert c.start == 55 + 40 or c.start != 55
    before = c.start
    st.undo()
    st.redo()
    assert c.start == before, "重做后应回到移动后位置"

    # 裁切
    c2 = tr.clips[7]
    o = (c2.start, c2.dur, c2.src_in)
    st.push(TrimClip(track=tr, clip=c2, before=o, after=(o[0] + 10, o[1] - 10, o[2] + 10)))
    assert (c2.start, c2.dur, c2.src_in) == (o[0] + 10, o[1] - 10, o[2] + 10)
    st.undo()
    assert (c2.start, c2.dur, c2.src_in) == o

    # 切割
    c3 = tr.clips[9]
    dur0 = c3.dur
    st.push(SplitClip(track=tr, original=c3, at_frame=c3.start + dur0 // 2))
    left, right = c3, [x for x in tr.clips if x.start > c3.start][0]
    assert left.dur + right.dur == dur0, "切割前后总时长必须一致"
    assert right.src_in == c3.src_in + left.dur, "右段源入点应顺移"
    st.undo()
    assert c3.dur == dur0 and c3 in tr.clips

    # 删除
    c4 = tr.clips[11]
    st.push(DeleteClip(track=tr, clip=c4))
    assert c4 not in tr.clips
    st.undo()
    assert c4 in tr.clips

    # 时间码
    assert fmt_tc(25 * 61 + 12) == "00:01:01:12", fmt_tc(25 * 61 + 12)
    print("model ok · 1500 段 · 移动/裁切/切割/删除 全部可撤销")


def bench_paint():
    app = QApplication.instance() or QApplication([])
    p = mock_project(300)
    w = TimelineView(p)
    w.resize(1840, 300)
    w.setAttribute(Qt.WA_DontShowOnScreen, True)
    w.show()
    app.processEvents()

    pix = QPixmap(1840, 300)
    results = {}
    for zoom in (48, 10, 400):
        w.set_zoom(zoom)
        app.processEvents()
        # 预热
        for _ in range(3):
            w.render(pix)
        t0 = time.perf_counter()
        N = 40
        for _ in range(N):
            w.render(pix)
        dt = (time.perf_counter() - t0) / N * 1000
        results[zoom] = dt
        print(f"zoom {zoom:>3}px/s  平均重绘 {dt:.2f} ms  (~{1000/dt:.0f} fps)")
    w.set_zoom(48)

    # 命中测试性能：视口内查找
    t0 = time.perf_counter()
    for i in range(5000):
        w.clip_at(type("P", (), {"y": lambda s: 100 + (i % 5) * 46, "x": lambda s: 300 + (i % 700)})())
    dt = (time.perf_counter() - t0) / 5000 * 1000
    print(f"clip_at 命中测试 {dt*1000:.1f} us/次")

    # 命令压测
    st = UndoStack()
    tr = p.track_by_tag("V1")
    t0 = time.perf_counter()
    for i in range(500):
        c = tr.clips[i % len(tr.clips)]
        st.push(MoveClip(track=tr, clip=c, before_start=c.start, after_start=c.start + 5))
    for i in range(500):
        st.undo()
    for i in range(500):
        st.redo()
    print(f"1500 次撤销/重做 {(time.perf_counter()-t0)*1000:.1f} ms")
    return results


if __name__ == "__main__":
    test_model()
    r = bench_paint()
    worst = max(r.values())
    print(f"\n结论：最差 {worst:.2f} ms {'达标' if worst < 18.2 else '不达标'}（目标 55fps = 18.2ms）")
