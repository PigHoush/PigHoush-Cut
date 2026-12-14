"""快捷键方案：剪映（默认）/ FCPX（Windows 上把 Command 映射为 Ctrl）。

每个动作给一组键序列（可以多个备选）。主窗按这套表建 QShortcut，
切换方案时整组重建，不改逻辑代码。
"""

JIANYING = "剪映"
FCPX = "FCPX"
NAMES = (JIANYING, FCPX)
DEFAULT = JIANYING

# 两套共有：编辑 / 工程 / 播放这一层剪映和 FCPX 本来就差不多
# （FCPX 的 Cmd 在 Windows 上落到 Ctrl，所以这里键面一致）
COMMON = {
    "undo": ["Ctrl+Z"],
    "redo": ["Ctrl+Shift+Z", "Ctrl+Y"],
    "split": ["Ctrl+B"],
    "copy": ["Ctrl+C"],
    "cut": ["Ctrl+X"],
    "paste": ["Ctrl+V"],
    "select_all": ["Ctrl+A"],
    # v0.7.40 复制 / 粘贴属性（剪映同键位）
    "copy_attrs": ["Ctrl+Alt+C"],
    "paste_attrs": ["Ctrl+Alt+V"],
    "new": ["Ctrl+N"],
    "open": ["Ctrl+O"],
    "save": ["Ctrl+S"],
    "save_as": ["Ctrl+Shift+S"],
    "export": ["Ctrl+E"],
    "fullscreen": ["F11"],
    # v0.8.26：F1 给全局搜索（找功能比看表高频），快捷键一览挪到 Shift+F1。
    # 两个都在「快捷键设置」里可改回来。
    "search": ["F1", "Ctrl+K"],
    "help": ["Shift+F1"],
    "play": ["Space"],
    "marker": ["M"],
    # v0.7.65 复制到播放头（剪映 Ctrl+D）
    "dup": ["Ctrl+D"],
    # v0.7.65 重命名片段（剪映 F2 / Pr Ctrl+F2 就近取 F2）
    "rename": ["F2"],
}

# 各方案额外 / 覆盖的键
EXTRA = {
    JIANYING: {
        # 剪映独有：Q 删播放头左边 / W 删右边
        "trim_head": ["Q"],
        "trim_tail": ["W"],
    },
    FCPX: {
        # FCPX 的工具键：A 选择、B 刀片、N 吸附开关、Shift+Delete 波纹删除
        "tool_select": ["A"],
        "tool_blade": ["B"],
        "snap_toggle": ["N"],
        "ripple_delete": ["Shift+Delete"],
        # FCPX 的 Cmd+B 分割；Windows 下 Cmd→Ctrl 已在 COMMON 里
        # Q/W 是剪映专有手势，FCPX 方案不绑（FCPX 里 Q/W 是别的用途）
    },
}

# 一览里给方案加的一行说明
NOTES = {
    JIANYING: "剪映方案：Ctrl+B 在红线处分割；Q / W 删播放头左 / 右侧；"
              "Ctrl+D 复制到播放头；F2 重命名；方向键逐帧，Shift 一秒，Ctrl 跳剪辑点。",
    FCPX: "FCPX 方案：A 选择 / B 刀片 / N 吸附开关 / Ctrl+B 分割 / Shift+Delete 波纹删除"
          "（原 Command 键在 Windows 上对应 Ctrl）。",
}

# ---- v0.7.66 逐项改绑 ----
# 动作 → (分组, 中文名)。只列真实由 QShortcut 注册的动作；J/K/L、方向键、
# 滚轮、I/O、Del 这些走 keyPressEvent，不进这张表（改绑没有意义）。
ACTIONS = {
    "split": ("编辑", "分割（红线处 / 选中片段）"),
    "copy": ("编辑", "复制片段"),
    "cut": ("编辑", "剪切片段"),
    "paste": ("编辑", "粘贴到播放头"),
    "select_all": ("编辑", "全选"),
    "copy_attrs": ("编辑", "复制属性"),
    "paste_attrs": ("编辑", "粘贴属性"),
    "dup": ("编辑", "复制到播放头"),
    "rename": ("编辑", "重命名片段"),
    "trim_head": ("编辑", "删播放头左侧（剪映 Q）"),
    "trim_tail": ("编辑", "删播放头右侧（剪映 W）"),
    "ripple_delete": ("编辑", "波纹删除（FCPX）"),
    "undo": ("历史", "撤销"),
    "redo": ("历史", "重做"),
    "play": ("播放 / 标记", "播放 / 暂停"),
    "marker": ("播放 / 标记", "加标记点"),
    "tool_select": ("工具（FCPX）", "选择工具"),
    "tool_blade": ("工具（FCPX）", "刀片工具"),
    "snap_toggle": ("工具（FCPX）", "吸附开关"),
    "new": ("工程", "新建工程"),
    "open": ("工程", "打开工程"),
    "save": ("工程", "保存"),
    "save_as": ("工程", "另存为"),
    "export": ("工程", "导出参数面板"),
    "fullscreen": ("视图", "全屏"),
    "search": ("视图", "全局搜索（功能名跳转）"),
    "help": ("视图", "快捷键一览"),
}

GROUP_ORDER = ("编辑", "历史", "播放 / 标记", "工具（FCPX）", "工程", "视图")


def table(scheme: str, overrides: dict | None = None) -> dict[str, list[str]]:
    """返回该方案的 动作 → 键序列列表；未知方案回落到默认。

    overrides 是用户逐项改绑的结果（{动作: [键序列, ...]}，空列表 = 该项不绑键），
    只在动作存在时才覆盖 —— 老配置里残留的未知动作会被忽略。
    """
    t = {k: list(v) for k, v in COMMON.items()}
    for k, v in EXTRA.get(scheme, {}).items():
        t[k] = list(v)
    for k, v in (overrides or {}).items():
        if k in ACTIONS and isinstance(v, (list, tuple)):
            t[k] = [str(x) for x in v if str(x).strip()]
    return t


def default_for(action: str, scheme: str) -> list[str]:
    """某个动作在该方案下的出厂键（改绑对话框「恢复默认」用）。"""
    t = table(scheme)
    return list(t.get(action, []))


# ---- 改绑结果的读写（QSettings 里只存一小段 JSON）----
def load_overrides(raw) -> dict[str, list[str]]:
    """从 QSettings 取回的字符串还原；坏数据一律当没有，不让启动挂掉。"""
    import json

    if isinstance(raw, dict):
        data = raw
    else:
        try:
            data = json.loads(str(raw or "") or "{}")
        except Exception:
            return {}
    if not isinstance(data, dict):
        return {}
    out: dict[str, list[str]] = {}
    for k, v in data.items():
        if k not in ACTIONS:
            continue
        if isinstance(v, str):
            v = [v]
        if not isinstance(v, (list, tuple)):
            continue
        seqs = [str(x).strip() for x in v if str(x).strip()]
        if seqs:
            out[k] = seqs
        else:
            out[k] = []          # 空列表 = 明确不绑键
    return out


def dump_overrides(over: dict) -> str:
    import json

    keep = {k: list(v) for k, v in (over or {}).items() if k in ACTIONS}
    return json.dumps(keep, ensure_ascii=False, sort_keys=True)



def normalize(name) -> str:
    n = str(name or "").strip().upper()
    if n in ("FCPX", "FINAL CUT", "FINALCUT", "FINAL CUT PRO"):
        return FCPX
    return JIANYING
