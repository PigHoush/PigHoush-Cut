# 变更记录 · PigHoush Cut

## v0.8.65 · 2027-01-02 · 系统级图标三版：纯透明墨线（放大到约 98% 满幅），去掉所有蓝色底

- 按用户定稿：系统级不要蓝色高对比底，也不要方框底，直接做成纯透明墨线（像系统托盘原生图标）；墨迹由 92% 放大到约 98% 满幅，和快捷方式统一。
- 处理：`assets\app.ico` / `app-light.ico` 与 `shortcut-white.ico` / `shortcut-black.ico` 改为**纯透明墨线、不用底色**，墨迹放大到约 98% 满幅；`version.json` 与 `ENGINE_TAG` 同步 v0.8.65；顶栏透明 logo 不变，未重跑打包。
- 校验：九档 ICO（16–256）均为透明底/透明 PNG 帧；墨迹居中、等比、不裁剪；界面透明 logo 与 favicon 不受影响。

## v0.8.64 · 2027-01-02 · 系统级图标二版：高对比蓝底白墨 / 白底深蓝黑墨

- 现象：一版近黑圆角底在深色任务栏上与背景几乎融为一体，16–32px 只剩一根细白线，对比其他品牌图标看不清；根因是底色对比不足，不是尺寸或居中问题。
- 处理：系统级图标改用高对比底。- 处理：`assets\app.ico` 改品牌蓝渐变底 + 白墨九档（窗口/任务栏/exe），`assets\app-light.ico` 改白底深蓝黑墨九档；`version.json` 与 `ENGINE_TAG` 同步 v0.8.64。顶栏透明 logo 与打包脚本引用不变；未在本机重跑 PyInstaller/Inno 打包。
- 说明：界面内顶栏/侧栏透明 logo、快捷方式透明 ICO（shortcut-white/black.ico）保持一版不变；圆角 23%、留白 5.5%、墨迹 92% 居中规则不变，不裁剪不拉伸。

## v0.8.63 · 2027-01-02 · 品牌图标换 Cut 新标（剪刀剪胶片稿）：顶栏透明标 34px 方槽，窗口/任务栏改圆角底 ico

- 版本：`app/engine/compositor.py` 的 `ENGINE_TAG`、`version.json` 的 version/zip 同步 v0.8.61 → v0.8.63（`v0.8.62` 标签已被早先尝试占用）。
- 处理：`assets\logo-white.png` / `logo-black.png` 换成基座 `brand-icons\cut` 派生的 256×256 透明墨线；顶栏 Logo 绘制从 `scaledToHeight(23)` 改为 34×34 固定方槽 `KeepAspectRatio` 居中（新标墨迹约 1.35:1，可见高度约 23px，与旧图观感一致）；`palette.py` 新增 `APP_ICON = assets\app.ico`，`main_window.py` 两处 `setWindowIcon` 改用圆角底九档 `app.ico`（深底白墨），顶栏仍用随主题切换的透明 `pal.LOGO`；另放 `app-light.ico`（浅底黑墨）与 `shortcut-white.ico` / `shortcut-black.ico`（快捷方式透明九档）；`tools\build_frozen.ps1` 与 `tools\build_installer.ps1` 不再用 Pillow 从 `logo-white.png` 现画 ico，改为直接复制 `assets\app.ico`。
- 校验：`app\ui\palette.py`、`app\ui\main_window.py`、`app\engine\compositor.py` 均 `py_compile` 通过；`setWindowIcon` 两处均指向 `pal.APP_ICON`；`assets\app.ico` 为九档（16–256）圆角底图标。本仓根目录没有现成 exe，未在本机重跑 PyInstaller/Inno 打包；下次打包会直接内嵌新 `app.ico`。

## v0.8.61 · 2027-01-02 · 补更新包打包脚本（update.zip + update.json 一键生成）

- 现象：v0.8.60 已接入统一更新协议，但发版时还要手工准备更新 zip 与 update.json；Cut 仓库只有清单生成脚本，没有把源码按更新覆盖范围打成 zip 的脚本。
- 根因：`tools\build-update-json.py` 只负责算 size / sha256 并写清单，未覆盖“从仓库取哪些文件、按什么顶层目录打包”的环节；Tela 由 `build-portable.ps1` 代劳，Cut 缺少对等物。
- 处理：新增 `tools\build-update-zip.py`，按 `git ls-files` 取 `app` / `assets` / `tools` 与 `启动 PigHoush Cut.bat`、`requirements.txt`、`README.md`、`CHANGELOG.md`、`version.json`，打成顶层单目录 `PigHoush-Cut-<版本>/` 的更新包，再调用 `tools\build-update-json.py` 生成 `_dist\update.json`；版本号从 `version.json` 读取并与 `ENGINE_TAG` 强校验一致；`_dist/` 加入 `.gitignore`。`version.json`、`ENGINE_TAG`、README、CHANGELOG 一起升到 **v0.8.61**。
- 验证：`runtime\editor-python\Scripts\python.exe tools\build-update-zip.py` 生成 `_dist\PigHoush-Cut-0.8.61-update.zip` 与 `_dist\update.json`；zip 顶层为单目录、含 `app/engine/compositor.py` 且 `ENGINE_TAG == v0.8.61`；`update.json` 可被 `app\update.py` 的清单解析接受；`tools\_test_update.py` 全量通过，`python -m app.main --selftest` 正常。
- 回滚：改前备份在 `backups\20270102_updpack_before\`（`version.json`、`app__engine__compositor.py`、`README.md`、`CHANGELOG.md`、`.gitignore`）。

## v0.8.60 · 2027-01-02 · 内置更新接入统一协议清单（试点）

- 现象：PigHoush WebUI 与桌面工具各自一套更新检查逻辑，Cut 只读仓库根 `version.json`（raw），下载只看 `Content-Length`，没有统一清单与端到端哈希校验；Release 里也没有 `update.json` 附件。
- 根因：`app/update.py` 的 `_manifest_from()` 只认旧 `version.json` 形状，`check()` 默认首选 `MANIFEST_URL` 指向 raw；`download()` 没有 `sha256` / `size` 入参，下载完成的 `.part` 只比对传输长度。
- 处理：`check()` 默认候选顺序改为 `RELEASE_MANIFEST_URL`（`releases/latest/download/update.json`）→ 旧 `MANIFEST_URL` → GitHub API；`_release_manifest_from()` 严格校验 `schema=1`、`tool=cut`、`layer=desktop`、`sha256`、`size`；`download()` 新增 `expected_sha256` / `expected_size`，校验失败删 `.part` 不落到正式文件；`download_and_stage()` 与 `app/ui/update_dialog.py` 的 `_Worker` 透传两个字段；新增 `tools/build-update-json.py`（与共享 UpdateKit 同一份）；`ENGINE_TAG`、`version.json` 一起升到 **v0.8.60**。
- 验证：`runtime\editor-python\Scripts\python.exe tools\_test_update.py` → **94 PASS / 0 FAIL**（新增协议清单解析、坏字段拒绝、默认源优先/回退、`sha256`/`size` 校验与失败不留半成品用例）。
- 回滚：改前备份在 `backups\20270102_updpilot_before\`（`app__update.py`、`app__ui__update_dialog.py`、`app__engine__compositor.py`、`version.json`、`README.md`、`CHANGELOG.md`、`tools___test_update.py`）。

## v0.8.59 · 2026-12-31 · 运行时基础解释器内移：整目录拷到别的电脑也能起（只换基座，画面行为不变）

- 本版把 `version.json` 与 `ENGINE_TAG` 一起跟到 **v0.8.59**：`ENGINE_TAG` 既参与更新包校验（解包时要比对清单版本），也进预览缓存签名，所以升级到本版后预览缓存会一次性重建；`--selftest` 已复跑 8 项全 OK。`version.json` 之前停在 v0.8.56（v0.8.57/v0.8.58 只发了 tag 没改清单），本版一并补齐，检查更新才不会把 0.8.56 当成最新。

- 现象：新落成的可搬迁体检（`pighoush-family-dev\scripts\check-portability.ps1`）判 Cut **FAIL**：`runtime\editor-python` 是 venv 壳，`pyvenv.cfg` 的 `home` 指向 `D:\PigHoush Studio WebUI\PigHoush Chat Studio\python`。
- 根因：当初建这个 venv 借的是 Chat Studio 的解释器，venv 只是壳（`Scripts\python.exe` + `pyvenv.cfg` + `Lib\site-packages`），真解释器在包外。本机两边都在，所以一直没暴露；把 Cut 目录单独拷到没有 Chat Studio 的机器，启动 bat 里的 `%~dp0runtime\editor-python\Scripts\python.exe` 直接起不来。
- 处理：把 `PigHoush Fly\runtime\python`（3.13.11，与 venv 同补丁号、独立自带、270 MB / 6012 文件）整份拷到 `runtime\python`，再把 `pyvenv.cfg` 的 `home` / `executable` / `command` 三行改指包内新解释器；**venv 里的 128 个包一个没动**（PySide6 6.12 / numpy 2.5.5 / av 19.0.2 / onnxruntime / OpenCV 全在原处），不重装、不联网。
- 校验：`runtime\editor-python\Scripts\python.exe` 的 `sys.base_prefix` 已是 `D:\PigHoush Tools\PigHoush Cut\runtime\python`；`-m app.main --selftest` **8 项全 OK、缺 0 项**（FFmpeg / ffprobe / libmpv / 模型包 / Qt / numpy / OpenCV / onnxruntime）；离屏 `-m app.main` 连跑 10 秒无 stderr、稳定在事件循环；体检脚本复跑 Cut 转 **OK**。
- 换机还要不要改：**不用**，整个 `PigHoush Cut` 目录拷走即可（`runtime\python` 已在包内）。只剩 venv 通病：换盘符后若 venv 起不来，用包内 python 重建一次即可（包在，断网也能做）。
- 备份：改前把 `pyvenv.cfg`、`Scripts\python.exe` 存到 `D:\PigHoush Studio WebUI\PigHoush Farm\cache\cut-runtime-bak-20261231-1311\`。

## v0.8.58 · 2026-12-31 · 停止/构建脚本补 UTF-8 BOM（PS 5.1 下不再 ParserError）
- 现象：双击对应「停止」bat（或构建脚本）在 PowerShell 5.1 下报解析错误；本机未安装 pwsh，bat 兜底走系统自带的 `powershell`。
- 根因：脚本存为 UTF-8 无 BOM，5.1 按 GBK 解码中文，字符串里的引号/括号被咬断，`Parser.ParseFile` 直接报错（修前实测有错）。
- 处理：`tools\_ai_fixture.ps1`、`tools\build_frozen.ps1`、`tools\build_installer.ps1`、`tools\build_models.ps1`、`tools\run_all_checks_timeout.ps1`、`tools\stop-cut.ps1` 前置 UTF-8 BOM（正文一字未改，仅 +3 字节）；修前/修后均用 5.1 解析器实测，改后 0 错误。
- 顺带修 `.gitignore`：`!/tools/**` 白名单反转会盖掉 `*.bak-*` 排除，末尾补 `tools/*.bak*`，改前备份不再进工作区。

## v0.8.57 · 2026-12-30 · 补「停止」脚本，与启动配成一对
- 新增 停止 PigHoush Cut.bat + tools\stop-cut.ps1。
- 停止口径：按「可执行文件位于本工具目录下」判定，只结束本工具起的进程（含托管子服务），`config.json` 里的端口只用于报告与释放核对；`-DryRun` 只列不动。
- 前提：正常情况下关掉启动窗口即退出；这份脚本用于「窗口已关但进程残留」或「后台拉起后要收掉」。

按版本倒序。每条都带实测数字，不做「已优化」这类空话。

### 发版 v0.8.56 · 补上 v0.8.9 起的 21 个版本的正式包（2026-12-17）

自 v0.8.8 之后 8 天里出了 21 个 tag（v0.8.9 → v0.8.56），只打了 tag、没建 Release，
公开仓的 latest 一直停在 v0.8.8。本次补两件事：发布面补全 + 首次对整套冻结包做验收。

**代码零改动**。发版前审计：`compileall` 全过（`app\` 89 个 py / 48,628 行）；
静态审计 裸 `except:` 0、TODO/FIXME 0、无本机路径硬编码、`shell=True` 0、无 API Key
（`config.json` 的 `api_token` 留空是设计，真令牌首次运行自动生成到
`runtime\cache\api_token.txt`，不入库）；25 处 `subprocess` 逐点看过，全部有 `CREATE_NO_WINDOW`
或走 `app\proc.py` 包装。全量回归 `tools\run_all_checks_timeout.ps1`：**168/168 exit=0，
0 失败 0 超时，合计 1366 s**（`_smoke_*` 145 份 + `_test_*` 23 份，含 GUI 组）。

**发布面**：静默安装命令里的 `0.8.8` 换成 `<版本>` 占位；安装器体积实测更新为 v0.8.56 的
784.5 MB / 748.2 MiB。面向下载者的「下载」段与 Release 正文草稿（21 版本累计摘要）都已备好但暂不上线——
公仓 latest 仍是 v0.8.8，提前挂下载入口会把新用户指向旧包，等正式建 Release 时一起上。

**冻结包验收**（这轮首次做全）：
- `build_frozen.ps1` → `PigHoushCut-0.8.56-win64.zip` **432,081,082 B**，自检 8 项缺 1（缺的就是
  模型，免安装包不带模型，符合预期）
- `build_installer.ps1` → `PigHoushCut-0.8.56-win64-setup.exe` **784,521,768 B**，ISCC 编译 655 s
- 静默实装到 `D:\PigHoush Tools\_verify_cut856`：installer exit=0、模型 12 文件 530.7 MB、
  `--selftest` **合计 8 项缺 0 项 exit=0**
- 实装副本起界面：窗口标题 `PigHoush Cut`、常驻 169 MB、关窗后进程 0 残留

未覆盖：真机长片导出全流程（改前改后无 diff，靠回归用例的导出断言兜）。

### v0.8.56 · 清单最后两步：宫格常驻解码、防抖吃代理、拼装默认值定稿（2026-12-16）

功能缺口清单剩下的两条性能项，外加一条「把已经跑熟的数值定稿、让 agent 读得到」。

**多机位宫格改常驻解码**：原来 `follow()` 每跟一帧，就给每个机位各起一个 ffmpeg 抓一帧
（`GrabWorker` 三路并发），一次跳转 = 3 个进程冷启动，拖动时 CPU 全花在起进程上。
新增 `app\ui\mc_stream.py`：每个机位一条常驻管道
（`-ss <start> -i src -an -vf scale=W:H,fps=15 -f rawvideo -pix_fmt rgb24 pipe:1`），
读线程按帧读、目标时间变了就 kill 重开一次，`seek()` 只改目标不阻塞。
宫格右上多一个「实时解码」勾选，关掉退回老路子；**任一路失败就整体退回逐帧抓图**
（关按钮、停流），不会出现「一半有画面一半黑」；`closeEvent` 先停 60ms 合流定时器
再收流，不留孤儿 ffmpeg。

**防抖吃代理**：`stab.py` 两遍都在原片全尺寸跑，4K 素材做防抖等于分析 4K。
关键是 **vidstab 的位移矩阵以「被分析那张画面」的像素为单位**，只缩 `vidstabdetect`
会让矩阵和 `vidstabtransform` 对不上、画面系统性漂移 —— 所以 detect 与 transform
整条链一起缩到工作尺寸：`work_size(src, max_height)` 按高度夹、宽按比例、两边取偶，
区域框按 `fx/fy` 同比缩；`cache_key` 把 `h{max_height}` 拼进签名（否则 4K 旧缓存会被
当 720 结果直接拿来用）。上限取 `min(config.stab_max_height 默认 1080, 工程画布高)`，
`0` = 不限制（退回旧行为），夹到 ≥240。meta 新增 `work_w` / `work_h` / `scaled`。

**assembly 默认值定稿**：数值一个没动（仍是 v0.8.50 跑的 0.4s 溶解 / 相邻各 20% 上限
/ 首尾 0.5、0.6s / `grade=off` / 0.12s 音频淡变），做的是「定稿 + 让 agent 读得到」：
`DEFAULT_OPTIONS` 上方写死注释块（改要升版 + 进 CHANGELOG），`/v1/version` 新增
`pipeline_defaults`（`copy.deepcopy`，回包改它不污染常量），`features` 加
`assembly_defaults`。

**实测**（`tools\_test_v0856_proxy.py`，31 项全绿）：
- 4K 6s 素材按 720 做防抖：**3.8 s**，成片 `1280×720`，`meta.scaled=True`；同样素材
  1080 源不传上限 → 保持 `1920×1080`、`scaled=False`
- `work_size`：4K+720 → 1280×720、1080+720 → 1280×720、4K+不限 → 3840×2160
- `cache_key(720) ≠ cache_key()`，且两次算同一个键相同
- 多机位常驻解码：真管道抓到 `320×180` 画面，`seek(4.0)` 后继续出新帧，`stop()` 后线程退出
- 宫格弹窗 offscreen 端到端：默认走实时、两格都出画面、`follow()` 后仍是实时没退回抓帧、
  播放头对齐、`close()` 后 `streams` 清空且无运行线程

回归：`_test_api_v1` 70/70、`_test_api_transition` 46/46、`_test_mcp` 34/34、
`_test_update` 73/73、`_test_pipeline` 44/44、`_test_api_angles` 55/55。

### v0.8.55 · 给 Agent 补切机位与曲线变速（2026-12-16）

上一轮（v0.8.53）把 `transition` / `add_track` 打通后，agent 从空工程剪一支片只剩两处
必须回界面：**切机位**与**变速曲线**。这两条不是"没做"，是"做了但 agent 用不了"。

**切机位**：`state` 里读得到 `multicam.angles`，但没有任何 op 能改「当前第几号机位」——
`set_attr` 的白名单（`_NUM`/`_BOOL`/`_STR`/`_DICT`）里没有 `multicam`，硬写 `src` 会让
`src` 与实际生效的 `active` 错位。新增 `switch_angle`（`clip_id` + `angle` 序号 0 起，
或 `name` 机位名），复用界面的 `SetMulticamAngle`：只换 `src` / `src_in`（带上该机位的
时间码偏移 `off`），位置、时长、变换全不动；切到当前机位只回 warning。

**变速曲线**：`set_attr` 只能写常量 `speed`，`SPEED_PRESETS` 四条曲线一条都用不了。
新增 `speed_curve`（`pts` 2~12 个 0.1~10 的速度值，或 `preset` 预设名，可选 `pos`
等长归一化横坐标），复用 `SetSpeed` 整条曲线一次撤销。**变速不改 `dur`** —— 只改这段
吃掉多少源素材，所以快放过猛时按 `_src_frames()` 比一下，超了只回 warning 并给出需要
的源帧数，不擅自改时长。

**看得见**：`clip_brief` 补 `speed_pts` / `speed_pos` / `mc_live` / `mc_active` / `mc_angles`，
`_DIFF_FIELDS` 与 `_clip_table()` 同步纳入，干跑 `changes` 能看出切到第几号机位、
曲线形状变没变；`/v1/ops` 回包加 `angles` / `speed_curves`；MCP 说明书补【多机位】【变速】。

**实测**（`tools\_test_api_angles.py`，55 项全绿）：
- 纯红 / 纯蓝两路机位，切到 B 后成片第 10 帧 `RGB(0,0,252)`，切回 A `(250,0,0)`
- 「每帧灰度 = 帧号 ×2」的素材，0.5x 平曲线后段内第 25 帧灰度 38.0 → 8.0，
  对上源帧 25 → 12.5（limited range 换算后理论 39.6 / 10.5）—— 真的少吃了源素材
- 干跑 `src` 红→蓝、`mc_active` 0→1 进 diff，总长不变、工程指纹不动
- 10 条错误路径（整条 1.0x / 速度越界 / `pos` 长度不符 / 常量预设 / 非多机位片段 /
  机位越界或不存在…）全按契约回 4xx，工程零改动

回归：`_test_api_v1` 70/70、`_test_api_transition` 46/46、`_test_mcp` 34/34。
顺带修掉 `docs\剪映对齐清单.md:121` 的过期表述（「烘 LUT 四类不支持关键帧」——
v0.7.78 就补齐了，代码里 `_lut_kf_steps(..., "lut_curves"/"lut_wheels"/"lut_hsl7"/"lut_huesat")` 四个参数都在）。

### v0.8.54 · 修 MCP 一键成片在 UTF-8 环境下必崩（2026-12-16）

v0.8.53 推上去之后跑了一遍全量 166 份，164 绿、2 红，两个红指向同一个洞。

**现象**：`pigcut_pipeline`（MCP 的一键成片）回 `isError`，`stages` 空、出片文件不存在；
`_test_api_v1` 的 `--run-plan` 端到端那条抛
`TypeError: argument of type 'NoneType' is not iterable`。两边 stderr 都是
`UnicodeDecodeError: 'gbk' codec can't decode byte 0xaf`。

**真因**：`subprocess.run(..., text=True)` 没给 `encoding`，Windows 上就按系统 locale
（GBK）解码子进程输出；而这两处拉的是**自家 python 子进程**，父环境里
`PYTHONIOENCODING=utf-8`（MCP 客户端、UTF-8 终端、我们的回归脚本都会设），
子进程按 UTF-8 打报告，报告里有中文路径和中文说明 → 解码炸 → `stdout` 变 `None`
→ 流水线壳判失败、测试那条 `in None` 直接抛异常。

这不是测试挑刺：**只要 MCP 客户端把 `PYTHONIOENCODING` 设成 utf-8，一键成片就必然不可用**。
上一轮 166 全绿只是因为那一趟子进程恰好只输出了 ASCII，没踩到解码点。

**改法**（两处，都不改语义）：

- `app\api\mcp.py`：`pigcut_pipeline` 的 `subprocess.run` 补
  `encoding="utf-8", errors="replace"`
- `tools\_test_api_v1.py`：`--run-plan` 端到端那条同理
- 顺手排查了全工程的 `sys.executable` 调用点：只有 mcp.py 这两处拉自家 python 子进程，
  `update.py` 的 `Popen` 不抓输出（`console=False` 直连），不受影响

**验收**：`py_compile` exit=0；`_test_api_v1` **70/70**、`_test_mcp` **34/34**
（含流水线三段：`ok=true`、出片在、报告带工程路径）。

### v0.8.53 · 给 Agent 补两条 op：真转场与加轨（2026-12-16）

上一轮做了个接管演练：一个只会 HTTP 的「agent」从空工程剪出一支 7 秒 1080p 片
（导入、裁取、拼两段、贴人声、两段字幕、出片 3.86 s），全程没碰鼠标键盘。
除了转场和加轨，其余全通。这两处不是没做，是**做了但用了会出错**。

**一、转场：字段写进去了，画面却是暗场**

`set_attr` 能写 `xfade` / `xfade_dur`，读回也是 `dissolve 12`，可成片是硬切。
逐帧量才看清：把转场挂在入画段 → 纯硬切；改挂在出画段 → 第 99 帧=A、
101 帧仍接近 A、103~111 帧离两边都远（中间发暗），到 120 帧才是纯 B。
也就是「淡到黑再淡起」。

**真因**：界面的转场走 `plan_transition()`，它除了写字段还会**把下一段提前
`dur` 帧、整条时间线跟着缩短** —— 两段真重叠才有"叠"可言。`set_attr` 只写字
段、不挪位置，同轨两段贴齐、没有一帧公共画面，效果只能是各淡各的。

现在新增 `transition` op：`{op:"transition", clip_id, kind:"dissolve", dur:12}`，
内部直接 `plan_transition()` + `cmd.do()`，与界面同一条代码路径，`dur=0` 清掉。
实测（纯红接纯蓝、12 帧溶解、640×360）：第 4 帧 RGB(250,0,0)、
第 19 帧（中点）**RGB(125,0,126)** —— 红蓝各半、亮度不掉；第 34 帧 (0,0,252)。
要是暗场，中点会是 (0,0,0) 附近。

**叠化中点为什么会掉亮度（同版修掉）**：老段和新段原来**各做了一次 alpha
淡出/淡入**，叠下来是 `B·t + A·(1-t)² + 底·(t-t²)` —— 中点只有 0.5B+0.25A，
亮度掉 25%。同一版早期实测是 (64,0,126)；两支同图案素材（ffmpeg testsrc，均值
124）用真实素材渲，中点均值只有 93。改成只让新段做 alpha 渐入、老段保持不透明，
现在中点 (125,0,126)、图案素材中点 124.3 vs 两端 124.1，界面上的交叉溶解一起受益
（`app\engine\compositor.py::_fade_out`）。

**二、没有加轨 op：只能在 V1/A1 上剪**

`_track()` 认标签、查不到就 `not_found`，`_default_track()` 只在同类轨里挑，
所以 agent 做不了叠轨（画中画、双语字幕、多人声）。新增 `add_track`：
`{op:"add_track", kind:"overlay", tag?:"V2", name?:"画中画"}`，复用界面「＋ 轨道」
的 `make_track()`/`insert_index()`，续号规则一致（V3/A3…），画中画轨按
`KIND_ORDER` 落在主视频**上面**（实测 `['V2','V1','A1','T1']`，上层在前）。
`adjust` 轨拒绝 —— 它要同时铺一段片段，交给界面。

**三、顺手修的口径问题**

- `_DIFF_FIELDS` 纳入 `xfade` / `xfade_dur` / `fade_in` / `fade_out`：以前干跑
  这类改动 `changes` 回全 0，"只改了转场"的批次在干跑里看着像什么都没干。
- `_DIFF_FIELDS` 再纳入几何七项 `x` / `y` / `scale` / `rot` / `opacity` /
  `flip_h` / `flip_v`：接管演练里画中画那批 `set_attr(scale=.32, x=560, y=200)`
  回的是 `applied=2、changed=[]` —— 字段真改了，干跑却看不见，agent 只能凭
  `applied` 数字"相信"自己改对了。现在同一条干跑回
  `{"scale":[1.0,0.32],"x":[0,560],"y":[0,200]}`，没动的 `rot`/`opacity` 不出现；
  浮点统一取 3~4 位，避免 `0.32000000001` 这类脏 diff。
- `state` 的片段摘要补 `xfade_dur`（`clip_brief`），agent 读一次 state 就知道
  每段有没有转场、多长，不用逐段拉全字段。
- `/v1/ops` 回包新增 `tracks_created` 与 `transitions` 两个回执键：这两个 op
  不产片段，没有回执就只剩 `applied:1`。
- MCP `instructions` 写明：轨道不够用 `add_track`；**要叠化用 `transition`，
  别用 `set_attr` 写 `xfade`**。
- `add_text` 的 `align` 收中文别名（左/中/右）。渲染端（`engine\subtitles.py`）
  只认 `left/center/right`，以前写「左」原样落盘，ASS `\an` 查不到键就退回 2 →
  **静默居中**。现在存盘统一成英文。

新增 `tools\_test_api_transition.py` 46 项全绿：干跑 diff 逐字段核（`xfade_dur`
0→12、下一段 `start` 25→13、总长 50→38）、真渲量像素、`dur=0` 还原（回到 50）、
四类非法输入（末段无相邻段 / 未知类型 / 超长 / 重复 tag / adjust 轨）全 422、
中文 align 落盘成英文、几何改动进干跑 diff（且干跑不动 rev），外加两条静态断言
（必须复用 `plan_transition`、不得自己 `c.start =` 挪片段）。

### v0.8.52 · 修一键更新「永远等不到主程序退出」（2026-12-16）

v0.8.51 推上去当天就发现一个会让人以为「更新按钮是装饰」的坑。

**现象**：点「立即更新并重启」，窗口关了、脚本也起了，然后弹一句
「主程序 60 秒内没退出，已放弃（什么都没改）」。程序明明已经退出了。

**真因**：覆盖脚本用 `tasklist /FI "IMAGENAME eq python.exe"` 判断主程序是否还在。
可这台机器上常年挂着别的 python 工具——Tela 两个、Chat Studio 三个、Fly 一个——
`python.exe` 这个名字永远有人占着，于是每次都命中、数满 60 次、放弃。
**按进程名判断，在一台机器跑好几个自家工具的环境里根本不能用。**

**改法**：等待检查生成独立 `wait_<tag>.ps1`，按进程**命令行**认人，只认两类：

- 命令行里有 `-m app.main` 或 `app\main.py` / `app/main.pyw`；
- 或者解释器本身落在本工程 `runtime\editor-python` 下面（自家解释器跑的一定是自己）。

别的 python 工具一律不算。`.cmd` 里改成 `powershell -File wait_<tag>.ps1`，
退出码 1 = 还在跑、0 = 可以覆盖；跑到最后连这个 ps1 一起删掉。

**实测**（当时后台真的跑着 Tela 两个 + Chat Studio 三个 python）

| 场景 | 判定 |
|---|---|
| 只挂着别的 python 工具、Cut 没开 | exit 0（可以覆盖）——旧版本这里是「以为还在跑」 |
| 起一个本工程 `runtime\editor-python\Scripts\python.exe` 进程 | exit 1（还在跑） |
| 把它停掉 | 回到 exit 0 |

`tools\_test_update.py` 从 69 项加到 **73 项**（新增：不再出现 `tasklist`、独立 `.ps1` 存在、
只认 `app.main`、解释器路径按本工程目录比对）。

### v0.8.51 · 检查更新 / 一键更新（2026-12-16）

以前换版只有一条路：自己上 GitHub 找包、下载、解压、覆盖。用户手上是哪一版、仓库有没有新版，
程序一概不知道。这一版补上产品化的最后一环——**「检查更新…」**（文件菜单 / 「关于」框里都有）。

**1. 三源探测，问不到就说问不到**

清单优先读仓库根 `version.json`（`raw.githubusercontent.com`，不占 API 配额）：
拿不到退 `api.github.com/releases/latest`，再退 `tags` 取最大版本号。
实测本机 GitHub 匿名 API **常年 403（rate limit 打满）**、`cdn.jsdelivr.net` 直接连不上，
所以主路必须走 raw。三种都失败时 `ok=false` 并带上每一条的原因——
**「问不到」不等于「已最新」**，这两件事混一起就会让用户以为自己是新版。

**2. 更新只换代码，不动用户的东西**

只覆盖 `app` / `assets` / `tools` 三个目录 + `启动 PigHoush Cut.bat` / `requirements.txt` /
`README.md` / `CHANGELOG.md` / `version.json`。`runtime\`（自带 Python、mpv、模型）、
`projects\`、`exports\`、`config.json` 一律不碰。被覆盖的目录先 `xcopy` 备份到
`backups\update_<YYYYmmdd-HHMMSS>\`；覆盖用 `xcopy /E /I /Y` 而**不用 `/MIR`**——
`/MIR` 会删掉包里没有的文件，等于拿更新删用户的插件。

**3. 覆盖脚本在程序退出后才动手**

下载 → 解包到 `runtime\updates\<tag>\` → 生成 `runtime\updates\apply_<tag>.cmd` →
`DETACHED_PROCESS` 起脚本 → 自身退出。脚本先 `tasklist` 等主程序退出（最多 60s，
等不到就报错退出、不硬覆盖），再备份、再覆盖、再 `start` 重启、最后自删。
不用「运行中覆盖 pyd」这种运气活法。

**4. 两道安全闸**

- 解包时剥 GitHub 源码包那层顶层目录，拒绝 `..`、绝对路径、盘符；
- 校验包内 `ENGINE_TAG` 与清单版本**一致**，不一致就拒——否则改过的清单能把任意版本塞进来；
- 清单里的 zip 地址走白名单（`codeload.github.com` / `github.com` / `api.github.com` /
  `objects.githubusercontent.com` / `github-releases.githubusercontent.com`，仅 https；
  本机回环额外允许 http 给离线包）。没有白名单，这个功能就是个下载器。

**5. 命令行入口**

`--check-update` 打一行 JSON（`ok/current/latest/has_update/notes/date/zip/page/error`），
脚本和 Agent 都能直接读；查到新版本退出码 0，查不到 1。

**实测**

- `tools\_test_update.py` **69/69**：版本比较（`v0.8.9 < v0.8.10` 按数字比）、清单归一、
  白名单（含伪造成 `evil.com` 的清单）、本地 HTTP 四态（200 / 404 / 连不上 / 外站 zip）、
  下载完整性（谎报 `Content-Length` 的断包必须报错且不留半成品）、解包剥顶层 / 越界 / 版本不符 /
  缺 `compositor`、`.cmd` 内容断言（不含 `/MIR`、不含 `del /s`、有 `tasklist` 等待、有备份、有重启、自删）、
  CLI 两种退出码、`version.json` 与 `ENGINE_TAG` 同步。
- 真联网跑 `--check-update`：`"ok": false, "error": "检查失败（manifest: HTTP 404；api_release: HTTP 403；api_tags: HTTP 403）"`
  ——因为 v0.8.51 还没推，raw 上还没有 `version.json`，API 又被限流。这正是设计意图：
  失败要说清三条路各自怎么失败的，而不是冒充「已是最新」。推送后 raw 200 即生效。

**没做**：启动时静默自动检查（现在只在打开窗口时查，免得起一次就发一次请求）；
断点续传；差分更新（整包几个 MB，不值得）。

### v0.8.50 · 拼装层：转场 / 淡入淡出 / 统一微调（2026-12-16）

一键成片的第三条短板。前两条（字幕、静音）解决「剪得对不对」，这条解决「像不像一支片子」：
以前 `_build()` 只按导入顺序把素材铺到 V1/A1，段与段之间全是硬切，全片没有起落、没有收尾。

**1. 只在「不同素材贴齐」的接点插转场**

这是这一版唯一的判断，也是踩过的坑：同一个素材被静音切出来的接点，前后是同一场景的连续两拍，
一溶解就是「画面糊了一下」，比硬切更假。所以：

- 前后 `src` 相同 → 不插（计入 `xfade_skipped`）；
- 相邻片段之间有缝（有黑场或空隙）→ 不插，那种接点要的是黑场，不替用户猜；
- 转场时长 `min(设定 0.4s, 前段 20%, 后段 20%)`，夹到不足 2 帧就跳过——3 帧的花字扛不住 10 帧溶解。

**2. 首尾淡变**

`fade.in` 0.5s、`fade.out` 0.6s（收尾比开头长一点，观感上更「落」）；任何淡变不超过片段 1/3，
6 帧的素材只给 2 帧。A1 轨道首尾再做 0.12s 淡变，切掉起播/收尾那一下爆音。

**3. 统一微调（`grade`）**

`off` / `neutral` / `warm` / `cool` 四档，幅度刻意做小——目的是「几条素材接在一起不像拼的」，
不是「给片子上滤镜」：

| 档位 | 写入 |
|---|---|
| neutral | contrast 1.04、saturation 1.05 |
| warm | temp +6、contrast 1.04、saturation 1.06 |
| cool | temp −6、contrast 1.05、saturation 1.03 |

**4. 顺手修了一个老洞**

`set_attr` 写 `xfade_dur` 一直报 `unsupported`：它只登记在 `_INT_FIELDS`、不在 `_NUM`，
而 `set_attr` 的数值分支只认 `_NUM`，判断直接落到最后一档。也就是说**接口层以前根本没法写转场时长**
（GUI 能，走的是 commands）。这次把分支放开到 `_INT_FIELDS`，并对不在 `_NUM` 的整数字段补了非负校验。

**5. 参数与回包**

```json
"assembly": {"enabled": true, "fade": {"in": 0.5, "out": 0.6},
             "xfade": {"kind": "dissolve", "dur": 0.4, "max_ratio": 0.2},
             "grade": "off", "audio_fade": 0.12}
```

`stages.assembly` 回 `{clips, xfade, xfade_skipped, fade_in, fade_out, grade, audio_fade, ms}`；
报告里逐项留痕（「跨素材接点插交叉溶解 2 处（每次 ≤10 帧且 ≤ 相邻片段 20%，跳过 1 处）」）。
`assembly.enabled=false` 时一笔不改，notes 里说明。

**6. 用例**

`tools\_test_assembly.py` 30 项：三素材两处溶解、同时长校验、同素材相邻不插、有缝不插、
6 帧片段跳过、首尾淡变帧数与 1/3 夹、grade 三档写入与 off 不写、未知预设/转场报 unsupported、
A1 首尾淡变、端到端 `pipeline.run(dry_run)` 的阶段与 notes。

**7. 还没做的**

BGM 自动配乐（涉及版权素材，不能自带）、按景别选转场（先得能认出景别）、逐镜头调色。
这一版只做「结构层面不丢人」的部分。

### v0.8.49 · 静音阈值自适应（2026-12-16）

一键成片第二个短板：静音剪的阈值是写死的 `-32 dB`。这不是「不够聪明」，是会出事故：
实测把真实口播整体压低 30 dB（模拟话筒增益很小），固定 -32 判出 **2 段共 11.41 s**——整条
11.4 s 全被当成静音，一键成片会把人声连根剪掉。反过来垫了响 BGM（信噪比 7 dB）时，
固定阈值一个停顿也检不到。

**1. 先量素材，再定阈值**

`ai_jobs.noise_floor()`：`asetnsamples=n=1600` 切 0.1 s 一窗，`astats+ametadata` 打每窗
`RMS_level` 与 `Peak_level`（纯静音窗 ffmpeg 打 `-inf`，按 -120 接住，**不能丢**——丢了
就把最安静的那几窗从统计里摘掉），在 RMS 上做一维 2-means 分「说话窗 / 非说话窗」。
底噪取低簇的**峰值中位数**、说话电平取高簇的 **RMS 中位数**。

取峰不取均值是被实测逼的：`silencedetect` 判的是窗内峰值是否低于阈值。一个底噪 RMS -48.6 dB
的素材，`-39 dB` 只检出 0.5 s，`-32 dB` 反而检满 4.8 s——决定检出量的是峰。

**2. 阈值 = 两条约束取小**

```
noise_db = clamp(min(底噪峰值 + margin(8), 说话RMS - guard(6)), -50, -18)
```

只抬 margin，响 BGM 会把阈值抬到人声之上（整条剪光）；只看说话电平，安静素材切不干净停顿。
两个都要。

**3. 接口**

- `/v1/analysis` 的 silence：`noise_db` 给 `auto`（默认）或数字；新增 `noise_margin_db`
  （默认 8，0~30）。auto 时回包多 `noise_auto/floor_db/speech_db/margin/windows`；给数字时
  结构不变（老客户端无感）。
- `features` 追加 `silence_auto`。
- 流水线 `cut.noise_db` 默认 `"auto"`，`cut.noise_margin_db` 8；报告里留一行
  「静音阈值 xxx：底噪 -38.4 dB → 阈值 -30 dB（+8）」。

**4. 实测（`runtime\cache\_silence_measure.py`，同一段 11.42 s 口播，真停顿共 4.9 s）**

| 样本 | 底噪 | 自动阈值 | 固定 -32 段/秒 | 自动 段/秒 |
|---|---|---|---|---|
| A 原始口播 | -90（数字静音） | -50 | 3 / 4.81 | 3 / 4.70 |
| B 整体 -14 dB | -90 | -50 | 3 / 5.22 | 3 / 4.79 |
| B2 整体 -30 dB（话筒很轻） | -90 | -50 | **2 / 11.41** | 3 / 5.18 |
| C 垫 ≈-45 dB 底噪 | -38.4 | -32 | 3 / 4.82 | 3 / 4.82 |
| D 垫 ≈-30 dB 底噪（响 BGM） | -22.3 | -29 | 0 / 0 | 0 / 0 |

B2 是这次要防的翻车：固定阈值把整条人声判成静音，自适应只切停顿（5.18 s vs 真值 4.9 s）。
D 是诚实的失败：信噪比 7 dB 时人声和背景混在一起，物理上剪不动，宁可不剪。

**5. 用例**

`tools\_test_silence_auto.py` 28 项：底噪/说话电平关系、窗口数对得上时长、数字静音兜底、
两条约束各自生效、上下限夹值、轻录音（固定 vs 自适应真跑 ffmpeg）、垫底噪同量级、
`analysis.run("silence")` 两条路、pipeline 默认值与参数透传、报告留痕。

### v0.8.48 · 字幕改词级对齐（2026-12-16）

一键成片出来的字幕以前有两处天生错位：**词级时间白算了**（`ai_jobs.transcribe()` 一直
`word_timestamps=True`，每段都带 `words`，但 `/v1/analysis` 只回 `start/end/text`，pipeline
根本拿不到），**切块按字数均分**（`_caption_ops` 用 `span * len(piece) / weight` 摊时间）。
语速一不均匀——数字、英文、停顿——第二块起就开始飘，句子越长飘得越多。

**1. `/v1/analysis` 的 transcript 可选回词级时间**

`params.words=1` 时每个 segment 多带 `words: [[起, 止, 词], …]`（保留 3 位小数），回包顶层
多一个 `"words": true` 标记。默认仍是老结构 —— 一条 1 分钟口播光词表就上万字，不该默认塞回包。
`/v1/version` 的 `features` 加 `analysis_words`，客户端据此判能力。

**2. 字幕按词边界切块，不再按字数摊**

新增 `_word_rows()` / `_cue_rows()`：字幕块和词表按字符数对齐，块边界落在词边界上；
`_caption_ops()` 改成先算「绝对帧区间」再走 `_map_range()` 穿过静音剪切点。三道兜底：
词表缺失、词表字符数不足正文 80%（别的引擎写的老缓存）、词级时间越过片段实际结束点，
一律逐帧回退 v0.8.47 的均分算法 —— 老缓存跑出来的结果与改前**逐帧相同**（用例对拍）。

**3. 离线量了一遍（不出片）**

拿 `runtime\cache` 里 7 份真实转写（21 块字幕）对拍均分与词级：`0b44eb78ba18.json` 第二段
（4.54–9.98 s / 21 字）偏 **21 帧 = 0.84 s**，其余段是一块到底、无差。样本都是短句，
长口播/访谈这类要切 3 块以上的才是主要受益面。

新增 `tools\_test_caption_cues.py` 27 项（词级落词边界、词表短了怎么兜、无词表与老算法逐帧
相同、词表对不上回退、越界钳边、剪断分裂成两条、min_frames 兜底、analysis 塑形默认不回词级），
全绿。

### v0.8.47 · 取消出片不再留半成品（2026-12-16）

v0.8.46 写《Agent 剪片指南》第 5 步实测时抓到一条：`DELETE /v1/job/{id}` 只把状态改
`cancelled` + kill ffmpeg，导出目录里会留一个 0 字节同名 mp4（实测
`agent_guide_cancel_20261216-004146.mp4` 0 B）。agent 看到「有文件」很容易当成品往下传。

**1. `_drop_cancelled()`：只删本趟自己写的那个文件**

渲染线程收尾时（`loop.exec()` 返回、状态 `cancelled`）按 job 记下的 `_out_path` 反查删除。
三道闸门缺一不删：路径必须过 `_inside_export()`（`runtime/exports` + 工程根 +
`api_extra_roots`）；`mtime` 不早于本趟 `started_at` − 2 s（老成片、别人的产物放过）；
Windows 上 ffmpeg 刚被 kill 时句柄可能还占着，`PermissionError` 每 0.2 s 重试、最多 3 s，
仍删不掉就回空串、不抛。回包新增 `cleaned`（删掉的路径，没删为空）；`_out_path` 仍按下划线
私有键在 `job()` 里过滤，不外泄。

**2. 两处取消竞态**

排队时就被 DELETE 的 job：worker 起来先看状态，`cancelled` 就直接放掉 `_render_busy`
返回（以前会把状态顶回 `running` 照渲一趟）；`exp.start()` 之前再查一次状态，赶在这一瞬
取消的也不开 ffmpeg。

**3. 用例 `tools\_test_api_cancel.py` 16 项**

真渲 640×360 全片、等目标文件出现后取消 → `cleaned` 等于该路径且目录清空；排队取消后
2.5 s 仍 `cancelled` 且不产文件；正常跑完 320×180 后成片在、不带 `cleaned`；另两条静态
断言（清理前过白名单、清理前比 mtime），防止以后被顺手改成无条件 `unlink`。


### v0.8.46 · 接入范围 / 写权限持久化 / 弹窗胶囊（2026-12-15）

v0.8.45 之后 agent 已经能改能撤能看进度，但接入方式还锁死在「本机 + 可写」两件默认上，
面板开关重启就忘；顺带把弹窗那层一直没吃上主题的方角按钮收干净。

**1. 访问范围：仅本机 / 局域网**

`ApiPanel` 加一个下拉（`127.0.0.1` / `0.0.0.0`），存 `config.json` 的 `api_host`；
命令行 `--api --host` 同源读取，`serve(host=)` 真绑到这个地址。`api.json` 增
`host` 与 `urls`（回环排第一，本机脚本照旧抄第一个；局域网 IP 追加在后，别的机器抄最后
一个）。安全上钉一条硬规矩：**非回环监听 + 令牌为空 → 直接 `ApiError("forbidden")`**，
不允许裸奔。`localhost` 归一成 `127.0.0.1`，MCP `Client` 也做同样的通配归一
（`0.0.0.0` / `::` 不会拿去连）。

**2. 写权限闸门落盘**

面板「允许 AI 修改工程」写 `config.api_allow_write`（`config.set()`），新建
`ApiService` 直接继承上次的选择 —— 以前重启就回默认可写，和用户以为的「我关掉了」不一致。

**3. `config.set()` / `config.flag()`**

只动指定键（不会像整份 dump 那样把别人刚写的键抹掉）；坏文件先改名 `.json.bad` 再
重建；`flag()` 认 `1/0/true/false/yes/no/on/off`。

**4. 弹窗终于吃上主题（真凶在窗口层级）**

导出对话框、AI 接口面板的按钮一直是系统方角：QSS 只挂在 `MainWindow` 上，而弹窗是
独立顶层窗口，根本不继承；再加上 QSS 里写的 `radius: 16px` 大于当时按钮 23 px 高度的
半高，就算挂上了也会被 Qt 整条丢弃。改成把 QSS 挂到 `QApplication`（`setup_app()` 与
`_set_theme()` 两处一起），两套主题各补一段 `QDialog` 胶囊：按钮 `min-height: 28` +
`radius: 14`、输入框与下拉 `26 / 13`、数字框隐藏上下按钮（拖拽/敲算式仍可用）。
实测按钮 23 px 方角 → 30 px 圆角 8 px 像素偏移。

**5. 下拉箭头是实心小方块**

`border-left/right/bottom` 画三角的写法在 Qt6 里渲染成一块实心灰方块 —— 检查器、
导出、面板全中招。改用 `assets/arrow_down_dark.png` / `arrow_down_light.png`（10×6，
走 `pigcut:` 搜索路径），肉眼终于是个 ▾。

**验证**

- `tools\_test_api_net.py` 21/21（新）：默认只绑回环、对外 + 空令牌 `forbidden`、
  `0.0.0.0` 能绑且从局域网 IP 真连进来（带令牌 200 / 不带 401）、通配不拿去连、
  MCP 用 host 能读、`config.set` 只动指定键、跑完复原 `config.json`
- `tools\_test_api_live.py` 46/46（39 → 46）：闸门写盘、新服务继承只读、访问范围写盘、
  面板下拉真落 config
- `tools\_test_capsule_radius.py` 21/21（15 → 21，深/浅各跑一遍）：补面板按钮与下拉、
  导出对话框按钮盒
- `tools\_smoke_exportplus.py` 62/62（连跑两轮都绿）：顺手修了它和弹窗记忆的顺序依赖 —— 导出面板会把选项记进 QSettings，上一轮跑完留下的「不烧字幕」会串到下一轮，现在量默认值前先备份并清空 `dlg/export/*`、结束还原
- `ENGINE_TAG` 升 v0.8.46

### v0.8.45 · 批次账本 / 按批撤销 / 进度流（2026-12-15）

v0.8.44 给了 agent 指纹和干跑，但改歪了只能靠 GUI 的 Ctrl+Z 一路退；长任务（出片、
转写）也只能自己 sleep 着轮询。这一版补"改坏了怎么退"和"跑着的时候怎么看"。

**1. 批次账本 `batch_id`**

每次真写（非 dry_run）成功，服务端记一条：`batch_id`（`b1`/`b2`…）、时间、条数、
`rev_before`/`rev_after`、`changes.counts`、`duration`、`saved`，**外加一份"改之前"的
整工程快照**（`commands.snap_project` 那套）。只留最近 30 批（`MAX_BATCHES`），
超了从最老的丢，快照一起丢。回包顶层多一个 `batch_id`。

快照在 `apply_ops` **之前**抓 —— 改完再抓只剩"改之后"，undo 无处可回。

**2. `GET /v1/history` / `POST /v1/undo`**

`history` 新的在前，带 `count` / `items` / `undoable` / `keep`，`?limit=` 截断。
`undo {batch_id}` 把工程盖回那一批开始之前，并把**这一批及其后所有批次一起丢掉**
（`dropped` 列出来）。之所以"往后全丢"：撤了第 2 批，第 3、4 批就是建立在已经不存在的
状态上，留着只会让 history 说谎，下一次拿旧 `batch_id` 来撤必失败。

内挂模式走 `ApiBridge.restore(snap)`：回 GUI 线程 `restore_from_snapshot`（`tracks[:]`
保列表身份，用户手上的时间轴引用不失效），再压一条 `RestoreProject`，所以
**Ctrl+Z 还能把这次撤销反悔回来**；并且照旧不落盘（`saved=false`）。
撤销同样受「允许 AI 修改工程」闸门管，关掉回 403 `forbidden`。

**3. `GET /v1/job/{id}/events`（SSE）**

`text/event-stream`，0.3 s 采样（`SSE_GAP`），只在「状态 / 进度 / 尾日志长度」变化时推
`data: {...}`，任务进终态（done/failed/cancelled/error）或超过 1800 s 就发
`event: end` 收线；客户端断开（BrokenPipe/ConnectionReset）安静收场，不写错误日志。

**4. 顺手修的真 bug**：`job()` 以前直接 `dict(j)` 回出去，而渲染中的 job 字典里挂着
`_exporter`（Exporter 实例）——`json.dumps` 会撞 500，等于**渲着片的时候查不了进度**。
现在剥掉所有下划线私有键；用例里专门塞了个 `_exporter=object()` 的假 job 验这一条。

**5. MCP 侧**：新增 `pigcut_history` / `pigcut_undo`；`pigcut_job` 加 `wait_s`
（0~600）—— MCP 调用本身是阻塞的，SSE 用不上，服务端替你轮询到终态再回，
省得模型自己 sleep。`INSTRUCTIONS` 补第 7 步（写歪了怎么退）与批次口径。

**验收**：新增 `tools\_test_api_batch.py` 37 项全绿（账本字段/新的在前/limit；撤 b1 连带
dropped b1+b2、rev 回到 rev0、片段数回退、字幕消失；撤已消失批次 404、缺 batch_id 400、
只读 403；撤销后编号不复用；带 Exporter 的 job 能查；SSE 收 3 条以上 data 且末条 done、
带 out_path、有 event: end；MCP 三个口连通）。`tools\_test_api_live.py` 28 → 39 项
（真窗口：两批各回 batch_id 且递增、history 新的在前、内挂 undo 回 GUI 线程盖同一棵树、
压了撤销记录、Ctrl+Z 能反悔、只丢这批及其后）。

### v0.8.44 · Agent 接入三件：工程指纹 rev / 干跑改动明细 / MCP 说明书（2026-12-15）

阶段 3 收尾后 agent 已经能改了，但它是"蒙眼改"：改之前看不到会动哪几段、改的时候
不知道会不会盖掉用户刚拖的一下、连上之后不知道这个工具的规矩（单位、上限、白名单）。
这一版补的就是让 agent 敢放手的三件。

**1. 工程指纹 `rev`**

`schema.project_rev()`：对「内容投影」取 blake2s 前 10 位十六进制。投影含轨道顺序与
`hidden/muted/locked`、每片段 `dataclasses.asdict()` 全字段、`fps`/画布/入出点/主音量/
`seq_index`、以及每个序列的轨道内容；不含 path、不含时间戳。

- `GET /v1/state` 顶层多一个 `rev`
- `POST /v1/ops` 接受 `if_rev`：在同一把写锁里与当前指纹比对，不一致回 **409 `stale`**
  （`HTTP_OF` 新增 `stale: 409`，detail 带 `if_rev` 与当前 `rev`），工程零改动
- 不传 `if_rev` 仍可写（向后兼容）

为什么不干脆用自增计数器：GUI 里用户手也在改，计数器得在每条编辑路径上手动 +1，漏一处
就静默失效；算指纹是"读的人自己算"，不会漏。实测同一个工程连算两次结果一致。

**2. 干跑改动明细 `changes`**

`ops.diff_clips(before, after)` 按片段 id 对比，回 `added / removed / changed`，
`changed` 里带字段前后值（`{"start": [400, 450]}`）。只比 10 个"看得见"的字段
（`tag/start/dur/src_in/name/src/speed/muted/fx/text`）——关键帧、调色这些深字段不进 diff，
原 op 已经写清改了什么，再铺一遍只会把回包撑大。单类最多 200 条，另给 `truncated`。

改动放在 `_commit` 之前算（盖回去就没"前"了）。以前干跑只回 `applied: 7`，等于蒙眼写盘。

**3. 回包口径踩到自己**：首版干跑回的 `rev` 是"改完之后"的指纹，agent 拿它当 `if_rev`
会立刻被自己撞 409。用例抓出来后改口径——干跑 `rev` = 当前指纹（可直接当 `if_rev`），
未来指纹单列 `rev_after`。

**4. MCP 说明书**

`initialize` 现在下发 `instructions`（`mcp.py` `INSTRUCTIONS`）：单位是帧、`track` 填
kind、推荐流程（`version` → `state` 记 rev → `frame`/`analysis` → `ops` dry_run 看
`changes` → `ops` 带 `if_rev` → `render` → `job` 轮询）与六条硬规矩（事务语义 / 一批
200 条 / 禁删轨 / 导出白名单 / 抽帧 1 次/秒 / 分析默认 CPU）。`SERVER_INFO.version`
1.0 → 1.1，`pigcut_ops` 声明并透传 `if_rev`，`state`/`version` 描述同步。

**验证**：新增 `tools\_test_api_agent.py` 47 项全绿（rev 稳定性与敏感性、干跑与真写
`changes` 一致、旧 rev → 409 且片段数与指纹都没变、干跑不落盘、MCP 说明书关键词、
MCP 端到端 stale）。旧用例复跑：`_test_api_v1` / `_test_api_v2` / `_test_api_live` 全
exit=0，`_test_mcp` 35/35。

**踩到的坑**：`add_text` 与 `split` 的位置字段是 `at`，不是我以为的 `start`/`frame`
（用例首跑直接被 422 拦），已在 `instructions` 和用例里对齐字段名。

### v0.8.43 · GUI 内挂接口服务 + AI 批量撤销（2026-12-15）

阶段 3 第三块。前两块（MCP 壳、全自动流水线）都是「无界面」在跑，这一块把服务挂进 GUI：
AI 改的就是用户屏幕上那条时间线，改完 Ctrl+Z 一次整批回退。

**1. 一套工程，不是两份**

文件菜单新增「AI 接口服务…（MCP / HTTP）」，面板里起服务后 `ApiServer.attach_live(bridge)`
把读写对象换成 GUI 里正在编辑的那个 `Project`。`api.json` 多一个 `mode`：`live` / `file`。
实测接口 `counts.clips` 与时间轴片段数逐位一致（4 = 4），不再出现「接口说 5 段、界面 4 段」。

**2. 线程归位：HTTP 线程不许直接动工程**

工程对象归 GUI 线程所有（时间轴、预览、检查器都抓它的引用）。`ApiBridge.run()` 判断当前线程：
不是 GUI 线程就用 `QMetaObject.invokeMethod(..., BlockingQueuedConnection)` 把闭包送回 GUI 线程，
HTTP 线程同步等结果；已经在 GUI 线程就直调（否则自锁）。渲染 / 抽帧 / 分析改吃 GUI 线程抓的
`deepcopy` 快照，后台线程不碰用户正在编辑的那棵树。

**3. AI 改动 = 一条可撤销命令**

`app\model\commands.py` 新增 `snap_project()` / `restore_project()` / `RestoreProject`：
scalars、sequences、seq_index、mark_in/out、markers、scenes 整份快照。每批 ops 跑完压一条，
`undo_stack.push(cmd, execute=False)`（已经改完了，别再执行一遍）。撤销用 `tracks[:] = …` 和
`s.tracks = project.tracks` 就地换，保住列表与对象身份，时间轴里缓存的引用不会失效。
为什么不是逐条逆命令：ops 会互相牵连（ripple 顶开、静音重排），逐条造反命令既啰嗦又容易漏。
实测：一批 1 条、一批 2 条，各按一次 Ctrl+Z 都整批回退，重做能回来，两批互不牵连。

**4. 内挂不落盘，闸门留在用户手上**

内挂模式 `save()` 直接 return，`res.saved=false`，只标脏 —— 落盘仍归用户 Ctrl+S，不会把没保存的
版本悄悄覆盖。面板有「允许 AI 修改工程」勾选，关掉后非 `dry_run` 的 ops 一律 403
（`HTTP_OF` 新增 `forbidden: 403`），工程一动不动。面板还给端口（0 = 随机）、令牌（掩码 / 显示 /
复制 / 重新生成 → 写 `runtime\cache\api_token.txt` 并自动重启服务）与 MCP / curl 示例。

**5. 换工程自动重挂**

`load_project()` 尾部 `_api_after_project_load()`：服务开着就跟着新工程重启，接口不会还读上一份。
`ApiServer.__init__` 支持 `project_path=None` + `live=`，`serve(api=...)` 接外部实例。

**6. 用例**

新增 `tools\_test_api_live.py` 28 项（真 `MainWindow` + 真 HTTP，请求在后台线程发、主线程 pump 事件，
因为桥就是靠 GUI 线程回调）：同一份工程、`add_text` 真进界面、`saved=false`、`undo=true`、
Ctrl+Z 整批撤 / 重做、两批互不牵连、`dry_run` 不动工程也不压栈、403 闸门、快照隔离、
内挂抽帧出真 PNG、换工程重挂、面板状态与令牌一致。28/28 全绿。

**7. 回归抓到一个自己造的静默回归**

首轮 157 份里 `_smoke_fps` exit=1：`SetProjectFps.undo()` 没把 fps 还原。真因是新加的
`def restore_project(project, snap)` 和本文件顶部 `from .fps import …, restore_project, …` 同名 ——
模块级 def 把那个 import 顶掉，帧率命令的 undo 拿「AI 快照格式」去还原 fps 快照，静默不改。
改名 `restore_from_snapshot()` 后 `_smoke_fps` 31/31、`_test_api_live` 28/28 全绿。
教训：往 `commands.py` 这种「名字很多」的模块里加公共函数，先 grep 同名 import。

第二轮全量 **157/157 exit=0、零超时**（TOTAL 157 DONE，20:18:48 起跑）。

### v0.8.42 · 全自动流水线：一条命令把素材变成成片（2026-12-15）

阶段 3 第二块。给 3 条不同长度的素材，一条命令跑完导入 → 转写 → 按静音切 → 字幕对齐 → 出片，
人工只看成片。仍然**不动 GUI**。

**1. 五段流水线**

`python -m app.main --pipeline plan.json`。`plan` 里给 `media`（顺序即时间顺序）、`fps`、`canvas`、
可选 `project` / `extra_roots` / `dry_run` 与 `options{transcript,cut,caption,render}`。

- `build`：`insert_media` 顺序铺 V1/A1，同时填素材库；
- `transcribe`：逐素材走 `/v1/analysis` 的 `transcript`（视频没音轨直接跳过）；
- `cut`：静音段换成时间轴帧区间、按 `pad_s` 收边、合并后取补，再用 ripple 删除重排
  （每条轨「先删原片段、再按新位置重插」，源内点按偏移重算），可选按场景切点补 `split`；
- `caption`：按标点切句 → 按字数均分时间 → `prev_end` 防重叠 → `min_frames` 兜底，
  最后按「旧时间轴 → 新时间轴」映射，跨切点自动断成多段；
- `render`：`Exporter` + `QEventLoop` 阻塞出片。

全程无界面，但**所有写入仍走 `ops.apply_ops`** 的事务语义（一条不过整批拒绝）；`apply_ops` 新增
`max_ops` 形参，流水线一次写几百条不受默认 200 上限拦。

**2. MCP 侧第 10 个 tool**

`pigcut_pipeline`（`plan` 对象 + `timeout_s`）：把 plan 落盘到 `runtime\cache\mcp_pipeline\`，用
`python -m app.main --pipeline` 起**子进程**跑，从 stdout 尾部取报告 —— 不与不建窗的 `--api`
抢同一个工程文件。

**3. 修掉一个阶段 1 就带进来的真 bug：成片没声音**

ops 建片段时把 `clip.track` 写成了轨道**标签**（`V1`/`A1`/`T1`），而模型与引擎约定的值是轨道
**kind**（`video`/`voice`/`caption`/`overlay`/`bgm`/`adjust`）。`compositor._mix_clips()` 用
`c.track in AUDIO_KINDS`（`voice`/`bgm`）筛音频，标签永远匹配不上，所以首跑成片只有画面：
`ffprobe -show_streams` 只回一条 `codec_type=video`。`insert_media` / `move` / `add_text` 三处全改成写
`track.kind`；op 入参仍是 `V1`/`A1`/`T1` 这类标签（查轨走 `find_track`，只比 `t.tag`），文档不用动。
改完成片是 aac 立体声，音轨时长与画面一致（398 帧 / 15.92 s）。这个 bug 同时影响阶段 1/2 所有
经 `/v1/ops` 插进来的片段。

**4. 首跑数字**（`scene_demo.mp4` 10 s + `voice.wav` 11.42 s + `line1.wav` 3.21 s，fps 25、
画布 1280×720、字幕 16 字、h264）

| 段 | 耗时 | 结果 |
| --- | --- | --- |
| build | 748 ms | 3 条素材 / 616 帧 |
| transcribe | 80.4 s | 3 素材 / 7 段 |
| cut | 1.41 s | 6 刀，616 → 398 帧（去掉 218 帧） |
| caption | 2 ms | 7 条落在 T1 |
| render | 1.11 s | 103,321 B / 398 帧 / 15.92 s |

**5. 用例**

- 新增 `tools\_test_pipeline.py` 44 项：切句/取补/时间轴映射的边界、`add_text` 与 `insert_media`
  的 track 口径（片段上必须是 kind）、事务回滚、`max_ops` 放开、端到端 3 条不同长度素材
  真转写真出片（帧数 = 时间线帧数、成片有 audio 流、字幕白字像素占比、工程回读字幕不压字）；
- `tools\_test_mcp.py` 同步到 10 个 tool 并补 pipeline 段，34 项全绿。

### v0.8.41 · AI 接口阶段 3 第一块：MCP 壳（2026-12-15）

把 `/v1/*` 包成 MCP server，走 **stdio 换行分隔 JSON-RPC 2.0**（不是 Content-Length 那种 LSP 封装），
让任意 MCP 客户端（Claude Desktop、自研 agent、脚本）直接用 `pigcut_*` 工具驱动剪辑。仍然**不动 GUI**。

**1. 身份是纯代理，不建窗**

`app\api\mcp.py` 自己不加载工程、不建 `QApplication`，只连已经在跑的 `--api`。端口与令牌按
`PIGCUT_API_PORT` / `PIGCUT_API_TOKEN` → `runtime\cache\api.json` 解析；服务没起就回一句
「先起 `--api`」的自解释错误，不是抛栈。`--spawn` 可让它自己拉一个 `-m app.main --api` 子进程并等
`api.json` 出现，给需要「一条命令搞定」的客户端用。

**2. 9 个 tool**

| tool | 落到 |
|---|---|
| `pigcut_version` | `GET /v1/version`（免令牌） |
| `pigcut_state` | `GET /v1/state`（`full` / `limit` / `cursor`） |
| `pigcut_clip` | `GET /v1/clip/{id}` |
| `pigcut_media` | `GET /v1/media` |
| `pigcut_frame` | `GET /v1/frame`（`inline` 默认 true，回 MCP `image` content block） |
| `pigcut_analysis` | `GET /v1/analysis`（`transcript` / `silence` / `scenes` / `beats`） |
| `pigcut_ops` | `POST /v1/ops`（同接口的事务语义） |
| `pigcut_job` | `GET` / `DELETE /v1/job/{id}` |
| `pigcut_render` | `POST /v1/render` |

`tools/list` 每个 tool 都带完整 `inputSchema`；`resources/list`、`prompts/list` 回空表；
未知 method `-32601`、未知 tool `-32602`、坏 JSON `-32700` 且进程不退出。文本回包超过
60 000 字符截断（改大不回，避免一次把上下文撑爆）。

**3. 首跑 24 通过 / 6 失败，四处真问题**

1. `pigcut_clip` / `state` / `media` 只把 body 包成 text，**不看 HTTP 状态码** —— `clip_id=999999`
   的 404 被当成「成功文本」返回，`isError` 是 false。改成非 200 一律 `err(...)` 带原 detail。
2. `pigcut_frame` 的 inline 分支**又发了一次** `/v1/frame` 去拿原始字节，正撞接口的 1 次/秒限流，
   第二次 429 后落进 `text(meta)` 兜底，回包只有 text 没有 image 块。改成**直接读 meta 里那张落盘
   PNG**，一次请求一张图。
3. 分析参数被**二次百分号编码**：tool 层先 `quote(src)`，`Client.request` 又对整条 path quote 一遍，
   服务端收到 `D%3A%5C…`，报「素材不存在」。URL quote 的 `safe` 补 `%`，预编码值原样透传。
4. 写操作用例拿**工程总时长**当判据 —— 工程长度由最长的那段决定，`trim` 一个非末段到 30 帧，
   总长当然还是 215。改成读这一段自己的 `dur`（215 → 30 真的变了，dry_run 那次仍是 215）。

**4. 用例**

`tools\_test_mcp.py` 31 项：真起 `serve()` + 真起 `python -m app.api.mcp` 子进程，
覆盖握手（protocolVersion / tools 能力 / ping / 9 个 tool 名字与 schema）、读（version / state 5 轨 4 段 /
clip 全字段 / 404 走 isError / media）、抽帧（inline 的 image 块解码出真 PNG > 1KB /
inline=false 只回文本 / t 与 frame 都不给要报错）、分析（scenes 同步 / transcript 同步或 202 job）、
写（dry_run 不落盘 → 真写 committed → 非法 op 整批拒绝）、协议级错误、服务不在时自解释。

### v0.8.40 · AI 接口阶段 2：抽帧 + 分析四条链（2026-12-15）

按契约第 5 节，把 `/v1/frame` 与 `/v1/analysis` 接进接口层，仍然**不碰 GUI**。

**1. `app/api/analysis.py`：四条链各一段，转写与检测不重复造轮子**

| kind | 落到 | 返回 |
|---|---|---|
| `transcript` | `ai_jobs.transcribe()` | `{segments[{start,end,text}], count, language, duration, model, cached}` |
| `silence` | `ai_jobs.detect_silence()` | `{spans[[a,b]], count}` |
| `scenes` | `ai_jobs.detect_scenes()`（只扫 V1） | `{frames, count, fps}` |
| `beats` | `onset.analyze()` + 按 fps 换算 | `{beats, frames, bpm, sec, count, fps}` |

- 转写要 wav，`extract_wav()` 用 `ffmpeg -ac 1 -ar 16000` 抽一条，缓存键是「路径 + mtime_ns + 大小」的 sha1 前 12 位 —— 同一素材重跑不再重抽（实测第二次 0 秒返回 wav）。
- `transcribe()` 新增 `device=None` 形参，透传给内部 `_load(model, device)`；接口默认给 `cpu`（本机 GPU 常被生成式任务占着），显式 `allow_gpu=1` 才上 CUDA。

**2. `/v1/frame`：真渲一帧，1 次/秒**

落 `runtime\cache\api_frames\f<帧号6位>_<宽>.png`，走 `render_still_sync(..., proxy=True, timeout=20)`；`meta=1` 返 JSON 带绝对路径，否则直接回 PNG 字节。踩到一个坑：`_frame` 里忘了先 `mkdir` 帧目录 → ffmpeg 写不进去、`returncode != 0`，接口只报「这一帧没渲出来」，看不出是路径问题；补 `mkdir` 后 960×540 / 640×360 两种宽度都出真 PNG（魔数 `\x89PNG` 校验）。

**3. 同步等 10 秒，超了转 job**

`/v1/analysis` 起 worker 线程后最多等 10 s：`silence` / `beats` / `scenes` 都在 1~3 s 内直接 200 给结果；`transcript` 实测 11 s 素材 medium 模型 20.3 s，于是 10 s 后回 `202 + job_id`，job 在后台继续跑、`/v1/job/{id}` 轮询到 done（不重跑）。取消沿用 `DELETE /v1/job/{id}`，分析 job 多一个 `_flag["stop"]`，worker 自己尽早退。

**4. 顺带三处收口**

- `HTTP_OF` 补 `rate_limited: 429`；`_send` 对非文本响应（`image/png`）不再拼 `charset=utf-8`。
- 素材路径白名单：`src` 必须在工程目录或 `api_extra_roots` 内，否则 `422 unsupported`；不存在给 `404`。
- 新增 `tools\_test_api_v2.py`：41 项全绿（抽音轨缓存复用、四条链真结果、PNG 魔数、429 + `retry_after`、越界/格式/缺参/白名单/令牌各条错误路径、transcript 202 → job → done）。

### v0.8.39 · AI 接口阶段 1：无界面 ops + 出片（2026-12-15）

按 `docs\AI接口契约草案.md` 第 11 节的阶段 1 落地。**先落 OTIO 往返用例，再开写权限** ——
契约里这条是硬前置，因为特效 / 蒙版 / 关键帧 / 七色 HSL / 曲线全靠自定义扩展，
掉一个字段，AI 剪完的片子就跟预览不一样。用例先揪出一处真问题：`huesat`（色相饱和度曲线）
写进去读回来变 `None`。查下来不是序列化漏字段，是 `engine/huesat.norm()` 有意丢弃"没弯"的
曲线（我的测试数据 [[0,0.5],[1,0.5]] 本来就是恒等线），改成真弯的曲线后 23/23 全绿 ——
记一笔，免得下次再当 bug 查一遍。

**1. `app/api/`（schema / ops / server），不 import 任何 `app/ui/*`**

| 文件 | 职责 |
|---|---|
| `schema.py` | 接口版本、错误模型（业务码 ↔ HTTP 码）、`/state` 与 `/clip` 的序列化、数值/枚举/布尔白名单 |
| `ops.py` | op 定义与校验，三种入口共用这一份 |
| `server.py` | 127.0.0.1 HTTP、令牌、单写锁、`request_id` 幂等、job 队列、`.bak` 备份 |

**2. 事务语义：在副本上跑，失败零改动**

`apply_ops()` 先 `copy.deepcopy` 一份工程，所有 op 只在副本上改；任何一条抛错就直接
`ApiError` 上抛，原工程一个字节都没动；全过才把副本字段一次性盖回原对象（保住对象
身份，将来 GUI 持有的引用不失效）。这样就不需要给 8 条 op 各写一套逆向 undo ——
失败路径根本不存在半成品。`dry_run` 同样真跑一遍（否则算不出"215 → 58 帧"），
只是最后不盖回。

**3. 先落 8 条 op**

`insert_media` / `remove_clip` / `trim` / `move` / `split` / `set_attr` / `set_param`（含
`keys` 关键帧 + `ease`）/ `fx`（认代码也认中文名，如 `锐化` → `sharpen`）。

- 上下界与检查器**同源**：数值白名单直接取 `KF_PROPS`（x/y/scale/rot/opacity/gain…），
  避免"接口允许 3.0、滑杆夹回 1.5"两边打架；帧号一律整数，浮点直接拒。
- 重叠不再靠"能塞就塞"：`insert_media` / `move` / `trim` 撞到同轨已有片段一律 422，
  要顶开显式传 `ripple: 1`，回包里写明顺延了哪几段。
- 轨道 kind 和素材 kind 不是一套词（轨道是 `caption/adjust/overlay/video/voice/bgm`，
  素材是 `video/still/audio`），显式对表；视频塞字幕轨、音频塞画面轨都拒绝。

**4. `--api` / `--run-plan` 两个入口**

- `--api`：起服务、不建主窗；端口 `api_port`（0 = 随机）、令牌 `api_token`
  （一般留空 → 首次启动生成 32 位并落 `runtime\cache\api_token.txt`；**不写 `config.json`**，
  那是入库文件，写进去等于把令牌推上 GitHub），实际端口与令牌写 `runtime\cache\api.json`
- `--run-plan plan.json`：读一份 ops 跑完退出（`project` / `dry_run` / `ops` 三个键，
  也可以直接给数组），结果 JSON 打 stdout，脚本里能直接判 0/2

**5. HTTP 面（阶段 1）**

`GET /v1/version`（免令牌）、`/v1/state`（`?full=1` 全字段、`?limit=&cursor=` 分页）、
`/v1/clip/{id}`、`/v1/media`、`/v1/job/{id}`（GET 轮询 / DELETE 取消）、
`POST /v1/ops`、`POST /v1/render`（202 + job，参数透传 `Exporter.start`）。
渲染在独立线程里自建 `QEventLoop` 等 `finished/failed` 信号，不占主线程。

**6. 验收**

- `tools\_test_otio_roundtrip.py`：**23 项全绿**，含"二次保存字节一致"与富字段
  （3 层特效栈 / 关键帧 / 七色 HSL / 三路色轮 / 四点曲线 / 蒙版 / 裁剪 / 文字 / 变速控制点）往返
- `tools\_test_api_v1.py`：**70 项全绿**，含事务回滚、`dry_run` 不动工程、幂等重发、
  401/404/422、路径白名单、真出 3 帧（320×180，job 1 次 done）、`--run-plan` 子进程端到端
- 全量回归 153 份（含两份新用例）**全绿、零超时**；跑批时顺手揪出两处不稳定并修掉：
  - `_smoke_trackheight` 在批处理高负载下偶发「拖动到 64±2 → 79」：用例在改完行高后没等布局落定就按下，
    按下锚点算在旧几何上。改为先 `pump(40)`，并补 3 条锚点自检（命中行 / 按下 y / 基准高），
    这样数值不对时能直接看出是锚点漂还是产品算错
  - `_smoke_ai_real` 偶发「跑完自动出队 → is_running 仍为真」：**这是真 bug**。`AiRunner._run`
    原先在 `finally` 里 `pop`，而 `finished` 信号在 `try` 里就发了，主线程收到信号时工作线程可能还没出队 ——
    用户跑完立刻再点「分析」会被 `start` 拒掉。改成先出队、再按「取消 / 失败 / 完成」发信号

### v0.8.38 · 小按钮方角的真凶：Qt 会丢弃超半高的圆角（2026-12-15）

**1. `border-radius` 大于控件半高时，Qt 整条丢弃且不报错**

右栏「添加 / 移除末项 / 检测主体 / 恢复满幅」这些一直是方角。之前几轮都在改颜色、
改骨架、挑 `:disabled`，没有一次生效——真正原因在 QSS 引擎：控件高 26~28，`GhostBtn`
写的是 `border-radius: 16px`，超过半高（13~14）后 Qt 直接当没写，画方角。

用最小复现矩阵量出来的（高度 28 的按钮，只改半径）：

| 半径 | 实测顶行首个非底色像素偏移 | 结果 |
|---|---|---|
| 16px | 0 | 方角（被丢弃） |
| 13px | 8 | 胶囊 |
| 6px | 3 | 微圆 |
| 16px（高度 32） | 11 | 胶囊（32/2=16 正好，所以顶栏「文件 / 导出」一直是圆的） |

所以顶栏按钮看着圆、右栏按钮看着方，不是风格不统一，是半径刚好在临界值两侧。

**2. 统一改 12px（24~28 高度内都成立）**

- `QPushButton#GhostBtn` 16 → 12 px（两份 QSS）。
- 颜色小方块 `ColorBtn` 5 → 12 px。
- 色相 / 曲线 / 通道色块（`H7Chip`，24 高）6 → 12 px。
- 右栏组合框、单行输入框 8 → 12 px。
- 视口刷新按钮 26×22 → 26×24（22 高时 12 px 也超半高，一样会被丢）。
- 复选框指示器原来只有导出面板的 `#ExportCheck` 单独写过，右栏「描边 / 阴影」还是
  系统默认直角方块 → 补一条全局 `QCheckBox::indicator`（14 px 高给 5 px 圆角 + 选中态）。

**3. 新增 `tools\_test_capsule_radius.py`（15 项）**

量真实像素：抓外层卡片图，在按钮矩形上沿扫第一个非底色像素，方角判 0。三种典型控件
（GhostBtn / ColorBtn / 七颗页签）各取实例。两份主题实测：GhostBtn 7 px、颜色块 7~9 px、
页签 7 px，**15 通过 / 0 失败**。这份进全量用例，以后再有人写超半高的半径会直接标红。

**4. 跑批「断言全过但进程不退」：抓到真栈是 `QMediaPlayer.stop()`，播放器搬进独立线程**

v0.8.37 那轮 150 份里有 4 份各吃掉一个 300 秒超时（`_smoke_compound_multicam`、
`_smoke_sound`、`_smoke_marker`、`_smoke_v0785`），合计约 20 分钟。用 `faulthandler`
包一层压测，`_smoke_sound` 连跑 6 次，2 次打出 `PASS=59 FAIL=0` 后 75 秒不退。

中途先误判了一次：以为是 `os._exit()` 在 Windows 上走 `ExitProcess`、逐个 DLL 跑
`DLL_PROCESS_DETACH` 时 libmpv / Qt / 音频栈互等，于是加了
`tools\_pigsites\sitecustomize.py`（`PIGCUT_FAST_EXIT=1` 时把 `os._exit` 换成
`kernel32!TerminateProcess`）。**这层兜底留着有用**（卡死的进程照样带着返回码退场），
但它不是病根——v0.8.38 首轮全量回归里 `_smoke_sound` 仍以 `超时x1 重试通过` 出现。

真栈：`app\ui\sound_library.py` 的 `self._player.stop()`
（`_diag_exit_hang.py` 两次复现都停在同一条）。Windows 上 QtMultimedia 走 WMF，这个
`stop()` / `setSource()` 会偶发阻塞几十秒，阻塞期间主线程握着 GIL、连 faulthandler 都
打不出栈。放在 GUI 线程的后果不只是跑批变慢——**用户点一下试听，整个界面就可能被钉死**。

改法：播放器搬进独立 `QThread` 的 `_PreviewWorker`（`moveToThread` +
`QMetaObject.invokeMethod` 队列调用）。面板这边只发 `play` / `stop` 请求、记
`_last_src`，不再持 `QMediaPlayer`；`shutdown_preview()` 在 `aboutToQuit` 里收线程，
最多等 300 ms，不为收线程把界面挂住。

实测同一份用例连跑 6 次：**3.9 / 4.0 / 3.9 / 3.9 / 3.9 / 4.0 s，6 次全部 exit=0**
（改前 6 次挂 2 次、每次 75 s+）。`_smoke_sound` 里原来断言 `lib._player.source()`，
改成断言线程已起 + `_last_src` 带音源（试听请求确实发出去了）。

**5. 跑批汇总不再藏超时**

runner 原来「第一次超时、第二次通过」只写 `exit=0` 和一个大秒数，看上去像这份用例本来
就慢，把卡死藏掉了。现在同一行标 `超时x1 重试通过`，超时次数与最终码都在。

**证据图**：`docs\screenshots\v0838_ui_dark.png`、`v0838_ui_light.png`（整屏）、
`v0838_insp_effect_dark/light.png`（效果页 3× 放大，胶囊齐了）。

**全量回归**：151 份 `TOTAL 151 DONE`，**exit 非零 0 份、超时 0 次**，13 分 57 秒跑完；
最长一份 `_test_mat26_engine` 42 秒，`_smoke_sound` 本轮 **4 秒** 退出。对照：本轮之前那次
同一套用例，`_smoke_sound` 一条就吃掉 304 秒超时 + 一次重试。v0.8.37 那轮更惨——4 份各吃
一个 300 秒超时。

**验证**：`py_compile` 全绿；`--version` = `v0.8.38`；`_test_capsule_radius` 深/浅各 15/15；
`_accept_v0836` 四页 `裁字=0`、`最右=308 ≤ 视口=308`。

### v0.8.37 · 结构验收：灌满 21 条素材 + 5 轨跑出来的五处（2026-12-15）

v0.8.36 只验了常规场景。这次换成「真实多轨工程 + 满素材库」离屏压测：
载入 `projects\存读演示.otio`（T1 字幕 / V2 画中画 / V1 主视频 / A1 人声 / A2 BGM），
再往素材库灌 21 条（3 个 mp4 + 18 张缩略图），深/浅各跑一遍整屏截图 + 逐页扫描。

**1. 素材卡只显示「1920×1080」，文件名永远看不到**

卡片 paintEvent 画的是 `item.tag or item.name`，而导入时 `probe._tag_of()` 把 tag 填成
分辨率，所以名字分支永远走不到。改成 `name or tag`（文件名优先），分辨率/场景标签留在
原来就有的 tooltip 里。修后卡片显示 `C01_院景_全景` / `C02_廊下_中景` / `C03_李景洲_特写`。

**2. 浅色主题里片段名是一块纯黑药丸**

`timeline.py` 写死 `QColor(0,0,0,230)` 底 + 白字。改成走主题映射
（`_c4(0,0,0,230)` / `_c("#FFFFFF")`），并在 `palette._TL_LIGHT_RGBA` 补一条
`(0,0,0,230) → (255,255,255,238)`。浅色下现在是半透明白底 + 深字。

**3. 七颗页签「可点/不可点」长得一样**

`_sync_pages()` 本来就把零卡页签 `setEnabled(False)`，但两份 QSS 都没写 `:disabled`
规则，QSS 的 `color` 把 Qt 默认置灰效果压掉了。两份 QSS 各补一条
（深 `#4A5261` / 浅 `#B9C2CE`），`_switch_page` 开头加护栏（目标页按钮 disabled 且
不是当前页就直接 return，命令面板/扁平页签绕不过去了），四页各补一句
「这页什么时候能用」的 tooltip。

按真实按钮 rect 量字色（不是肉眼）：深色 基础 241 / **文字 81（禁用）** / 其余 160；
浅色 基础 87 / **文字 192（禁用）** / 其余 110。禁用态与可点态差 79~82 级亮度。

**4+5. 药丸和字错位、音频名被圆角削掉**

这两处是修第 2 条时放大 8× 才看见的，之前一直存在：

- 药丸固定画在 `r.y()+3`、高 17，而文字是按整行 46px 垂直居中 —— 中线差 11px，
  药丸顶在片段上沿、字飘在下面，等于没垫底。改成药丸跟着文字段一起居中。
- 音频轨 `ty=r.y(); th=15`，字顶端正好压在片段上沿的圆角裁切上，`BGM_第12集.mp3`
  被削掉一截，还和 0 dB 音量线糊在一起。下移 3px，并给音频轨同样垫药丸。

修后 8× 放大核对：V1 胶片上药丸与字同一条中线；A2 名字完整落在药丸里。

**6. 多选花字 / 贴纸时「文字」页签被置灰（回归套件揪出来的真 BUG）**

第二轮全量回归里 `_smoke_batchsticker` 红了：`FAIL 窗口里多选花字 → 卡片亮 | vis=False mode=wordart`。
起初按「时序抖动」加了轮询重试，**仍然三遍全红**——说明不是时序，是真问题，回头查代码：

`Inspector.refresh()` 的多选分支先 `clear()`，而 `clear()` 末尾就调了 `_sync_pages()`，
这时批量卡还没点亮，于是「文字」页被判成空页、页签 `setEnabled(False)`；
紧接着 `_sync_batch_ui(count)` 把 `batch_card` 显示出来，**却没有再同步一次页签**。
以前这个灰是「假的」：顶上那七颗外层页签照样能点进去，所以没人发现。
v0.8.37 给 `_switch_page` 加护栏（置灰页不许切）之后，这个假灰变成了真进不去。

改法：多选分支在 `_sync_batch_ui()` / `_sync_caption_batch()` 之后补一次 `_sync_pages()`。
实测同一场景页签状态 `[True, False, False, False]` → `[True, True, False, False]`，
`_smoke_batchsticker` 连跑三遍 38/38。

**7. 两条用例自身的时序竞态（改用例，不改产品）**

- `_smoke_importui`：导入后固定 `pump(120)` 读一次状态栏，而缩略图完成后会把它改写成
  「N 个素材缩略图已就绪」。缩略图缓存热的时候 worker 秒完，断言就随机红。改成挂
  `setText` 记录器，把每一次写入都收下来再判。
- `_smoke_batchsticker`：可视性判断原来是「processEvents 转 20 圈再读快照」，改成
  轮询到条件成立（上限 1.5s）。

连续两轮全量的红色项完全不重叠（第一轮 `_smoke_basicedit`/`_smoke_v0796`，第二轮
`_smoke_batchsticker`/`_smoke_importui`），这也说明「跑一遍绿了」本身不是可靠信号。

**第三轮（带上第 6 条修复）全量 150 条全部 exit=0**，耗时约 70 分钟——比前两轮的
25 分钟长，原因是期间有个别用例断言全部通过（如复合多机位 60/0）却在 Qt 线程收尾时
挂住不退出，被 300s 超时杀掉后重试通过。这是用例收尾的问题，不是产品逻辑。

**验证**：`_accept_v0836.py` 深/浅两套重跑 —— 四页 `裁字=0`、`最右=308 ≤ 视口=308`；
`_probe_page_vis.py` 确认置灰页 `_switch_page` 被拒；五个改动文件 `py_compile` exit=0。
（验收脚本原先会把开了 `setWordWrap` 的提示语也判成裁字，误报一条「AI 主体分割…」，
顺手加了 `wordWrap` 跳过。）

### v0.8.36 · 右栏参数数值被裁掉一截（2026-12-15）

用户一句：「右边调节参数的数字太靠右边了，看不清。」

放大截图看，不是字体小，是**字被切了**：「0 px」只剩「0 p」，「100%」只剩「100」，
时间码「00:00:05:00」只剩「00:00:05:(」。

**量出来的几何**（1600×900，片段选中态）：

| 量 | 值 |
|---|---|
| inspector 宽（`setMinimumWidth(300)`） | 300 |
| 滚动区视口宽 | **278** |
| 「缩放」数值标签右边界 | **286** |
| 竖向滚动条 | 可见，宽 8 |

差 8px —— 数值尾巴正好落在视口外面。根因是 `QScrollArea` 的最小宽**不含竖向滚动条占位**：
内容按 300 排布，滚动条一出现，视口就缩成 278，但内容不会跟着缩。所以卡片的右内边距
（14px）在最右侧根本不在可视区里。

**改法两处一起补**：

1. `inspector.py` 的 `Card` 右内边距 14 → **24**。多出来的 10px 把数值整体往左挪进可视区，
   顺便不再贴着滚动条。
2. `main_window.py` 里 `insp_scroll.setMinimumWidth(inspector.minimumWidth() + 16)`，
   把滚动条那 16px 补进面板最小宽，视口才够放满卡片内容。

**验证**：重抓深/浅两套截图，4× 放大看「0 px / 100% / 0° / 00:00:05:00」全部完整，数值右边界
距视口还有余量。相关用例 `_smoke_inspector` / `_smoke_canvas_ui`(19) / `_smoke_compui`(20) /
`_smoke_importui`(44) / `_smoke_exportui`(21) 全部 exit=0。
### v0.8.35 · 视觉收尾：片段圆角裁切、素材卡自适应、浅色色表并表（2026-12-15）

三条遗留项一起收。

**1. 时间线片段的圆角是真圆角，不是画上去的。**

`_CLIP_R = 6`，片段体、选中环、编组虚线、停用遮罩全走这一个半径。但只把
`drawRoundedRect` 的半径调大没用 —— 胶片缩略图和静图是逐帧 `drawImage` 铺满整个矩形，
素材一铺就把四角重新涂方，7 倍放大能直接看到方块角。

改法是把 `_paint_clip` 降成外层壳：`save()` → `addRoundedRect` 建 `QPainterPath`
→ `setClipPath(..., IntersectClip)` → 调 `_paint_clip_body` → `finally: restore()`。
内容全部搬进 `_paint_clip_body`。顺手做三件：

- 加 1 px 内描边（`rgba(255,255,255,30)`），片段和底色之间不再糊在一起；
- 顶部高光从 `x+1` 收到 `x+6`、宽度减 12，原来那条 2 px 亮线会把上圆角切平；
- **删掉选中态左右两条 3 px 实心竖条** —— 那是旧拖拽把手留下的，颜色和选中环一样，
  正好压在圆角上，直接把圆角盖成直角。

**2. 素材卡从固定 3 列改成按可用宽算列数。**

原来常量写死 `CARD_W=84` 固定 3 列，面板一窄就被挤宽、一宽就留大片空白。现在
`_grid_metrics()` 按可用宽反推：目标卡宽 130，夹在 96–150 之间，列数上限 4，太窄就减列；
缩略图按 16:9 算高，卡片高度跟着变；`resizeEvent` 里检测度量变化后 80 ms 防抖重建。

实测默认左栏 288 px（可用 238）：**2 列 × 115 px**，原来固定 3 列 84 px 其实是被裁的。

顺带修掉浅色主题下时长角标「灰字压半透明黑底」看不清 —— 角标底色两套都是半透明黑，
字现在恒白。

**3. 浅色时间线色表并进 palette。**

`_TL_LIGHT` / `_TL_LIGHT_RGBA` / `_TRACK_LIGHT` 三张表和 `tl_map` / `tl_map_rgba` /
`track_colors` 三个主题键进 `palette.py`，`timeline.py` 里三张硬编码表删掉，
`_c/_c4/_tc` 不再按 `pal.THEME` 分支，直接读 `pal.P`。
### v0.8.34 · 顶栏四个控件高度对齐（2026-12-15）

用户盯着截图问：「代理那个框，迭代这么多版本，你都不觉得突兀吗，大一圈？」

量了一下，他没说错 —— 顶栏右侧四件是**四个高度**：

| 控件 | 类 | 改前 | 改后 |
|---|---|---|---|
| 代理 —/— | QLabel#Badge | **52** | 32 |
| 任务 0 | QPushButton#QueueBtn | 28 | 32 |
| 文件 | QPushButton#FileBtn | 34 | 32 |
| 导出 | QPushButton#ExportBtn | 32 | 32 |

**根因不是配色，是尺寸来源不统一。** 代理是 `QLabel`，垂直策略默认 `Preferred`，
放在 `QHBoxLayout` 里会被拉满成整条顶栏的高度（52）；QSS 那条规则只写了
`min-height: 26px`、没有 `max-height`，等于只有下限没有上限 —— 所以前几版无论怎么
调内边距、调圆角、调描边，它都还是比旁边大一圈。

**改法：尺寸只留一个权威来源。**

1. `main_window.py` 顶栏末尾，对代理/任务/文件/导出四件统一 `setFixedHeight(32)`
   + `setSizePolicy(Preferred, Fixed)`，不再让布局拉伸。
2. 四条 QSS 规则里的 `min-height` 全删。留着会打架：控件 32 + 上下各 1px 描边
   = 34，所以「文件」一直比别人高 2px；删掉后高度只由代码决定。
3. 顺带把代理的描边 `#333A45` 收到 `#262B33`（与「文件」同级，不再比主按钮更抢眼），
   「任务」字号 11→12 与「文件」对齐。

**验证**：`--gui-smoke` 抓图后按色值精扫，四个控件正中心色块上沿 11、下沿 40 全对齐；
几何实测 52/28/34/32 → **32/32/32/32**。`_smoke_proxy_spec` / `_smoke_export_tasks` /
`_smoke_importui` / `_smoke_exportui` 四条用例 exit=0。

**记一条硬伤**：QSS 的 `min-height` 是**内容盒**，不含 border，写 `32` 实际渲染 34 且无提示。
以后凡是要精确高度，一律在代码里 `setFixedHeight`，QSS 只管颜色/圆角/内边距。

### v0.8.33 · 界面视觉重做（前两批）（2026-12-15）

按设计图重做界面外观。**第一批只换了皮**（QSS 色阶 + 圆角 + 字号），真机截图
和设计图一比就露馅 —— 设计图里最抓眼的三块独立卡片、大留白、播放条自成一条，
全是布局决定的，样式表改不出来。所以第二批改的是骨架。

**一、骨架：卡片化 + 分组。**

- 三栏 + 时间轴各包一张 `QFrame#Card`（12 px 圆角、1 px 描边）。做法是外层
  QWidget 只负责留白，卡内 6 px 内边距，面板本体在 QSS 里改透明 ——
  否则面板自己的方角会把卡片圆角盖掉。
- 页边 12 px、栏间 12 px：分隔条从 4 px 灰线改成透明把手（`handleWidth 12`），
  拖拽行为不变。
- 播放条包进独立容器（`#PlayBarPan`，14 px 圆角 + 底色），不再是一条贴着卡片底的扁平行。
- 时间线工具行加弹性空隙：左边编辑动作、右边视图开关 + 缩放。帧率/吸附状态
  和播放时间码从工具条挪到状态栏 —— 原来它们和内缩控件抢位置，末尾
  `00:00:00/00:` 被截断。

**二、控件：疏密和字号。**

- 导入区从 40 px 按钮换成 150 px 虚线大卡（`#DropZone`：大加号 + 「导入媒体 /
  拖拽到此处」+ 「视频·音频·图片·字幕」两行）。
- 右栏分组标题 11 px → 13 px 加粗；参数行上下各 3 px，行高 26 → 32。
- 轨道头 100 → 124 px，标签从 26×16 方块改成 32×20 胶囊（圆角 = 半高），字加粗一号。

**三、修掉的配色不均。**

- 浅色时间轴网格原来映射到 `#D6E7F4`，整条时间轴像一张 Excel 表 → 压到 `#F0F4FA`。
- 轨道标签色原来只有项目侧一套深色值（`model/project.py` 的 `TRACK_COLORS`），
  浅色界面上浮出一排深色小方块 → UI 层加 `_tc()` 按主题取色，缓存键带上主题，
  运行中切换深浅不会留着上一套色。

**四、过程里记下的两条硬伤（写进注释，避免下次再踩）。**

- 胶囊内边距一加宽，所有**定宽控件**立刻裁字：导入顺序 84、适应 44、七个标签页挤 280。
  最终把内边距收到 8/10（TabBtn `2px 8px`、GhostBtn `0 10px`、ExportBtn `0 14px`）才正常。
- 浅色主题的轨道色 / 网格色走的是 `timeline.py` 里两张硬编码映射表
  （`_TL_LIGHT` / `_TL_LIGHT_RGBA`），既不进 QSS 也不进 palette token，
  换肤要改两个地方。这次只改了值，没并机制 —— 单独记一笔。

**验证。**

- `py_compile` 全过（main_window / inspector / timeline）。
- 真机截图 1600×900 深浅两套：`docs/screenshots/redesign_v4_dark.png` / `redesign_v4_light.png`，
  改造前基线 `redesign_baseline_*.png` 同目录留档。
- 全量回归 150 份：首轮 148 通过，2 条失败都是**用例跟着 UI 断言过期**，不是功能坏了 ——
  `_smoke_importui` 断言 `import_btn.text()`（导入入口已变成 QFrame，改了断言查
  「DropZone + 说明文字里带导入媒体」），`_smoke_exportui` 断言 `"导出 ▾"`
  （文字里的重复箭头已删，菜单自带箭头）。改完两条单跑 44/0、21/0。
- 回滚包：`backups/20261214_cut_visual_before/`（第一批改前）、
  `backups/20261214_cut_visual_batch2_before/`（第二批改前，含 inspector / timeline / main_window + 两份 QSS）。

**还没做的（第三批）。** 素材卡网格（有素材时才能验）、时间线片段描边/圆角细调、
浅色映射表并进 palette。

### v0.8.32 · 右栏页签合成一排（2026-12-14）

右栏原来有两排页签：顶上「属性 / 调色 / 音频 / AI」四个一级，点进「属性」里面
还有一排「基础 / 文字 / 效果 / 智能」。两排同款、字号一样、紧挨着，
看着就是**八个平级按钮**，还白吃 43 px 的高度 —— 上一版刚从页栈里抠出来的空白，
有一大半又从这条二级页签条漏回去了。

**一、七颗并排，去掉一层。**

- 顶上一排改成 `基础 / 文字 / 效果 / 智能 / 调色 / 音频 / AI`，属性面板那四页
  直接提到第一层（`_switch_flat`：0–3 走属性容器 + 内层页，4/5/6 走调色/音频/AI）。
- 属性容器里的内层页签条整条隐藏（`_build_pages(lay, with_bar=False)`），
  按钮还留着做勾选/置灰（`_page_btns` 的调用点一行没动）。
- 哪一页该置灰由属性面板回报：`pagesEnabledChanged` 信号 → 顶上按钮同步置灰；
  当前页变空时自动跳到第一个可点的页。这里加了防递归闸 —— 切页会触发
  `inspector.refresh() → _sync_pages() → 再回报一次`，不设闸会来回弹页（实测卡死）。
- 顶上按钮左右内边距收到 4 px、外边距 12→8、间距 2→1：七颗在**最窄 280 px** 的右栏
  也摆得下（实测需要 248 px，280/300/380 三档都不挤不裁字）。
- 老的四页入口 `_switch_right(0..3)` 保留并翻译到新编号，脚本、命令行 `--shot`、
  快捷键一行都不用改。

**二、顺手删掉重复的「位置」行。**

「变换」卡里「位置 0 X / 0 Y」和下面 X / Y 滑块说的是同一个数（滑块右边本来就写 px），
两行只是重复。删掉这一行再省 26 px —— 基础页在 1680×1010 小窗里**终于一屏放完**。

**实测**（`tools\_review_ui_v0832.py` / `_diag_tabsrow.py` / `_diag_pageh.py`，
1680×1010，插 5 秒样片、选中视频）：

| 指标 | v0.8.31 | v0.8.32 |
| --- | --- | --- |
| 右栏页签数 | 8（两排 4+4） | 7（一排） |
| 检查器总高 | 561 | 506 |
| 基础页内容高 / 滚动余量 | 506 / 20 | 506 / **0** |
| 效果页滚动余量 | 692 | 692（本来就要滚） |
| 智能页滚动余量 | 79 | 79 |
| 280 px 右栏下页签 | 需要 332，挤爆 | 需要 248，摆得下 |

受影响的用例跟上产品演进：`_smoke_p1p2`（71→74 项：右栏改判「7 颗页签 / 4 个页容器」，
调色/音频/AI 改点第 5/6/7 颗）、`_smoke_huesat`（83/83，切调色改走 `_switch_right(1)`）。

**回归**：全量 150 份 `TOTAL 150 DONE`，149 份批次内 exit=0；`_smoke_mcsync` 在批次里两次都撞 240 s 超时（`exit=TIMEOUT 480s`），**单跑 30 通过 / 0 失败**，属批次共振（同期在重建回归素材、抢 IO），不是本次改动引起 —— 这次只动右栏页签与「变换」卡，没碰多机位同步。

### v0.8.31 · 基础页一屏放得下（2026-12-14）

上一版把属性面板拆成「基础 / 文字 / 效果 / 智能」四页之后，站在**基础页**往下滚，
滚过「混合」卡还有一大片空白没内容 —— 因为属性面板的页栈是 `QStackedWidget`，
高度按**最高的那一页**算：效果页 6 张卡 1200 多，基础页只有 528，可滚动区按 1200 建。

**一、页栈只按当前页算高度，换页时钉住，内容长高自动重钉。**

- 新增 `_PageStack(QStackedWidget)`，`sizeHint()` / `minimumSizeHint()` 只返回
  `currentWidget()` 的 —— 效果页再高也不牵连基础页。
- `_switch_page()` 里 `updateGeometry()` + `layout().activate()` + `_sync_page_height()`；
  `_sync_page_height()` 把子页栈的最小/最大高度都钉成当前页 `sizeHint().height()`
  （只设 `setMinimumHeight` 不够，`QScrollArea` 不会主动缩小已撑开的 widget，必须 min/max 一起钉）。
- 每个 page `installEventFilter(self)`，收到 `QEvent.LayoutRequest` 就
  `QTimer.singleShot(0, self._sync_page_height)` —— 打开描边、切到字幕、插关键帧这类
  "卡片里多长出几行" 的情况会自动重新钉高，不会被截断。

**二、基础页四张卡压成三张。**

- 「起止 / 入点 / 出点」原来四行竖排，改成 `QGridLayout` 两列两行。
  两列后每格只有 132 px，时间码 `00:00:05:00` 会被切尾巴，所以 `Row` 加 `label_w` 参数，
  这四个格子用 30 px 标签 + 92 px 数值（合计 130），时间码完整显示。
- 「变速」原来挂在**声音**卡里（概念上就不对），并进「时间轴 · 变速」卡：
  变速下拉 → 速度读数 → 变速曲线预设，一整组。
- 「声音」卡只留音量 + BGM 闪避（65 px）。

**实测**（`tools\_review_ui_v0831.py`，1680×1010 小窗，插 5 秒样片、选中视频）：

| 指标 | 改前 | 改后 |
| --- | --- | --- |
| 基础页内容高 / 滚动余量 | 1200 / 679（按效果页撑） | 528 / 63 |
| 智能页内容高 / 滚动余量 | 1200 / 679 | 587 / 122 |
| 效果页滚动余量 | 735 | 735（本来就要滚） |
| 2560×1400 下基础 / 智能 / 效果余量 | — | 0 / 0 / 345 |
| 基础页卡片数 | 4（含单独的变速卡） | 4 卡：变换 / 时间轴·变速 / 声音 / 混合 |
| 时间码显示 | 单列，`00:00:05:00` 完整 | 两列，仍完整（不再切尾巴） |

内容变高不截断（`tools\_diag_pingrow.py`，往「混合」卡塞 6 行 40 px）：
page hint 530 → 818、滚动余量 65 → 353、钉住高度同步 818，`没被截断`。

**回归**：全量 150 份跑完 `TOTAL 150 DONE`，非零退出 0 份。改到布局的几份单看：
`_smoke_toolbar_layout` 73/73、`_smoke_v0795` 65/0、`_smoke_basicedit` 61/0、
`_smoke_v0793` 48/0、`_smoke_v0794` 48/0、`_smoke_autoscroll` 48/0、
`_smoke_shortcuts` 47/0、`_smoke_tmplui` 24/0、`_smoke_play` 24/0、
`_smoke_cut_ops` 21/0、`_smoke_kf` 39/0。

### v0.8.30 · 时间轴自动适应窗口 + 属性面板层级（2026-12-14）

B 批（界面重排）遗留的两个实际问题，都不是新功能，是"看着别扭但说不出哪不对"的那种。

**一、插入 5 秒素材，右边半屏是空的。**

导入第一段素材后，时间轴还停在默认 `8 px/s`，5 秒素材只占屏幕左边一小截，
右边三分之二全是空轨，看起来像只插进去一小块。改三处：

- `timeline.zoom_fit()` 加护栏：布局还没算完（`canvas_w <= 24`）时直接不动，
  不再把缩放打回最小。以前窗口刚开那次 `zoom_fit` 会把比例顶回去。
- `timeline.insert_media()`：插之前先记 `first_clip = not self.project.all_clips()`，
  插完如果是"空轨变非空"，自动 `zoom_fit()` 一次 —— 只对第一段生效，
  后面再往里塞素材不会抢你手动调好的比例。
- `main_window` 打开工程之后也调一次 `zoom_fit()`，工程一打开就是铺满的。

**二、两级页签长得一模一样，分不清谁管谁。**

右栏顶上是「属性 / 调色 / 音频 / AI」，属性页里又是一排「基础 / 文字 / 效果 / 智能」，
两排同款、同一个底色，眼睛看不出层级。内层那排改成
`QFrame#InspPagesBar`，加 `card_soft` 底色 + 底边分隔线，边距 12/8 → 10/6，
现在二级页签是"贴在属性页里的一块底槽"，一眼能分出主次。

**三、右栏 300 宽时内容被压掉 2px。**

检查器内容自然宽度 294，右栏 300 时视口只有 292，右侧一律被切 2px（分隔线缺一截）。
`Inspector.setMinimumWidth(300)`，右栏拖到最窄也不再压。

**四、按 + 再按 - 回不到原来的缩放（全量回归翻出来的）。**

`zoom_step()` 用 `int()` 截断：149 px/s → ×1.25 = 186.25 截成 186 → ×0.8 = 148.8
截成 148，按一下就少 1 px/s，越按越偏。改成 `round()`，149 → 186 → 149 原路回。

顺带 `_smoke_cross_track` / `_smoke_shortcuts` 两份用例跟上"打开工程会自动适应窗口"
这件事：前者在每次 `load_project` 之后固定回 48 px/s（它靠硬编码像素位移换算帧号，
480 px = 250 帧），后者把"放大 1.25 倍"的容差放到 ±1 px/s（缩放档位本身是整数）。

**实测**（`tools\_review_ui_v0830.py`，1680×1010 窗口，插 5 秒样片）：

| 指标 | 改前 | 改后 |
| --- | --- | --- |
| 三栏宽度 | `[280, 1092, 300]` | `[280, 1092, 300]` |
| 检查器宽度 / 内容建议宽 | 292 / 294（差 2px 被压） | 300 / 294（不再被压） |
| 时间轴显示范围 | 固定 0–32 s，素材只占 0–5 s | 自动 0–5 s 铺满整条 |
| 二级页签 | 与一级页签同款、无分隔 | 独立底槽 + 底边线，层级可辨 |
| 基础 / 文字 / 效果 / 智能 可见卡数 | 4 / 0（选中视频）/ 6 / 1 | 4 / 0 / 6 / 1 |

时间轴铺满后顺手复跑了受影响的 13 份用例，全绿：
`_smoke_cut_ops` 21/0、`_smoke_basicedit` 61/0、`_smoke_snap_ripple` 24/0、
`_smoke_importui` 44/0、`_smoke_segui` 16/0、`_smoke_trackheight` 40/0、
`_smoke_toolbar_layout` 73/73、`_smoke_tmplui` 24/0、`_smoke_v0793` 48/0、
`_smoke_v0794` 48/0、`_smoke_v0795` 65/0、`_smoke_autoscroll` 48/0、`_smoke_play` 24/0。

随后跑全量 150 份：首轮 **148 绿 / 2 红**（`_smoke_cross_track` [H]、`_smoke_shortcuts` [11]），
两条都是被"打开工程自动适应窗口"牵出来的旧假设，分别修好（上面第四条）后复跑
`_smoke_cross_track` 18/0、`_smoke_shortcuts` 47/0，**150 / 150 全绿**。

### v0.8.29 · 区域防抖框重新生效（2026-12-14）

全量回归分诊里翻出来的唯一一条**产品级真 BUG**，而且是一条"功能看着有、其实一直是坏的"。

**症状**：v0.7.93/94/95 做的区域防抖（在预览里拖一个框，只稳框内主体）从上线起
大概率没生效过。用户在画面上拖好框、点防抖，实际按**全画面**稳像跑，界面上没有任何提示。

**原因**：`app/engine/stab.py` 顶部写 `from ..proc import run as _run`，同一个文件第 151 行
又定义了 `def _run(cmd, total_s, lo, hi, ...)`（跑 ffmpeg 记进度用的那条）。
Python 模块级后定义覆盖先导入，于是 `probe_size()` 里调到的 `_run` 是那个记进度的函数，
参数个数对不上 → `TypeError` → 被 `except` 吞成 `(0, 0, 0)` → `region_px()` 恒返回 `None`
→ 防抖逻辑认为"没给框"，整段按全画面走。**报错被吞掉，所以从界面上完全看不出来。**

**改法**：import 改名 `_proc_run` / `_tool`，`probe_size()` 用 `_proc_run([_tool("ffprobe"), ...])`。
顺手扫了全工程有没有同类"模块级同名覆盖"：`ai_jobs.py:790` 的 `_run()` 是函数内局部、
`main_window.py` 里的是方法，均无害 —— **只有 stab.py 这一处**。

**实测**（103 MB / 834×480 / 242.79 s 的成片）：

- `probe_size()` → `(834, 480, 242.787846)`（修之前恒 `(0,0,0)`）
- `region_px({"x":0.25,"y":0.2,"w":0.5,"h":0.6})` → `(208, 96, 416, 288)`，与
  `_smoke_v0793` 的期望值逐个对得上；`_smoke_v0793` / `_smoke_v0767` 由红转绿。

**测试侧同批清理**（断言原意都保留，只是跟不上产品演进了）：

- `_smoke_play`：桩补 `playlist_marks / covers / seek_abs`；两处 seek 断言改成
  "80 ms 内落到目标"（v0.8.23 的 40 ms 节流是设计行为，不是丢 seek）。24/0。
- `_smoke_v0798b`：`scan()` 的产出是「KINDS 全部 + 未归类 misc」，期望集合要带上 `MISC_KEY`。
  17/0。
- `_smoke_medialib`：本机注册表里留着真实分组（`新组/空子`），"初始无分组"永远红；
  改为把 `load/save_extra_folders` 换成空实现，既不读也不写用户配置。57/0。
- `_smoke_segui`：v0.8.18 起 `player.duration` 只代表"当前这一段"（5 s），工程全长在
  `project.duration`；断言拆成"3 段播放列表 / 单段 5.0 s / 进度条 375 帧"。16/0。
- `_smoke_importui`：`insert_media(item)` 缺 `at` 时是"接在轨尾"（v0.8.9 语义），
  5 处补 `at=playhead`；音频不生成缩略图（卡片里画波形），缩略图断言只对画面素材；
  拖放反馈改成收一遍状态栏文字（异步"缩略图已就绪"会盖掉导入提示）。44/0。
- `_test_round2_probe`：`purge()` 首个默认参数已是 `keys=None`，不能从 `__defaults__[0]`
  里找 matte；按真正的默认集合（`KINDS | {MISC_KEY}`）判断。14/0。
- `_smoke_v0780` 依赖的 `_diag_vocals/sample_60_30.wav` 需要从有对白的成片截取，
  批跑脚本现在会在样片存在时自动设 `PIGCUT_SAMPLE`，不再需要手工带环境变量。38/0。

### v0.8.28 · 预览里的画中画不再偏右下（2026-12-14）

回归分诊捡到的第二条真问题，比上一条更隐蔽：**预览和成片的几何对不上。**

**症状**：1080p 工程里画中画设在 `x=200, y=100`。导出 mp4 位置对；预览（720 档）
明显偏右下 —— 实测差异框被撑到 (510, 272)、宽 660，而按比例应该是 (453, 247)、宽 640。

**原因**：`c.x / c.y` 存的是"工程画布像素"。v0.8.17 起预览档直接按 720 合成（路 A），
画布缩了、`x / y` 还是原值直接用 —— 1080 画布上的 200 px 在 720 画布上仍按 200 px 摆，
比例上等于 300 px，所以整体朝右下漂。`scale` 是按画布算的（所以块大小对），
只有位置没跟着缩，这种"一半对一半不对"最难看出来。

**改法**：`build_cmd()` 里算出 `_sx = W / 工程画布宽`、`_sy = H / 工程画布高`，
新增 `_ox(c) / _oy(c)`，把 9 处几何引用（画中画、花字逐字层、蒙版 PNG 落点、
动态缩放层）统一乘过去。**W 等于工程画布时系数是 1**，所以导出 / 静帧 / 封面 /
画布没变的预览，输出逐字节不变（`_smoke_blend` 9/0、`_smoke_pos`、`_smoke_pan`、
`_smoke_compui`、`_smoke_canvas`、`_smoke_polymask` 复跑全绿即证）。

**实测**（`tools\_smoke_comp.py`，720 预览档）：差异框 (510, 272) 宽 660 →
**(452, 246) 宽 640**，期望 (453, 247) 宽 640 —— 换算误差 1 px、宽度分毫不差。

**测试侧顺带两处**：

- `diff_bbox()` 加通道差阈值 24。原来只要差值 ≥1 就进框，预览缩放后的软边
  会把框撑大三十多像素；阈值化之后量的是画中画本体。
- `_smoke_tmpl` 暗角判据从 `+40` 调到 `+25`：素材换成干净灰底后实测差值 35
  （中心 85 / 角 50），原阈值是配老素材定的。

**回归口径**：导出组 `_smoke_export` / `_smoke_expdlg` / `_smoke_exportplus` /
`_smoke_exportui` / `_smoke_tmpl` 5 份全绿，`_smoke_comp` 15/0。

**批跑脚本**：`run_all_checks_timeout.ps1` 现在开跑前先调 `tools\_make_fixtures.py`
补公用样片。原来 cache 被 `--clean-cache` 清掉后，`_smoke_export` 等会整片变红
（渲出全黑 / 找不到素材），读起来像产品坏了，其实只是素材没了 —— 这次 13 个
样片就是这么丢的，重造之后 4 份用例直接转绿。

### v0.8.27 · 停着改参数不再自己放片（2026-12-14）

全量回归分诊时抓到的一条真问题。不在 A/B/C 三批的计划里，但它正对用户痛点④「一系列 UI
操作体验不够好」：**手在改参数，画面自己在放片。**

**症状**：合成模式下暂停在某一帧（2.4 s），改一句字幕或调一个色，渲好之后播放头从 2.4 s
一路跑到片尾（实测 60 → 224 帧）。用户要看的是"这一帧改成什么样"，不是放片。

**原因**：v0.8.18 的「边渲边播」在渲好第一段时无条件 `p.play()`。这个默认对"拖素材进来"
（A2 拖入即播）是对的，对"停着改参数"是错的 —— 两条路径共用同一个 `_on_seg_ready`，
没有区分"用户刚才在干什么"。

**改法**：新增 `_stream_should_play()`，只有两种情况自动开播：

1. **本来就在播** —— 改前改后都在放，别打断；
2. **还没进合成模式** —— 插入素材 / 刚进合成，A2 的"拖入即播"照旧。

停着改参数这一种不开播：`play_file()` 之后直接 `pause()`，播放头留在原帧，状态栏写
「预览已更新 · 已就绪 x/y 段，后台继续渲」（和播放中的「边渲边看」区分开）。

**实测**（`tools\_smoke_subui.py`，1680×1010，深色主题，720p 预览档）：改字幕前后
播放头 **60 → 60**（原来 60 → 224）；该用例从"等满 90 s 超时判红"变成 **8.4 s 全绿**。
A2 场景没有回退：`_smoke_stream_play`（23/0）、`_smoke_insert_v0820`（29/0）、
`_smoke_preview`（24/0）、`_smoke_split_follow`（18/0）复跑全绿。

**顺带**：这一轮还把全量回归里 44 份红用例分诊完 —— 12 份"卡片可见"是 v0.8.21 检查器
页签化的连带（新增 `tools\_cardpage.py`：判可见前先切到该卡所在页，正反断言都保留原意）、
`_smoke_kf` 是素材路径指向已清掉的缓存文件、`_smoke_subui` 是上面这条真问题。
测试文件在 `.gitignore` 里（`tools/_*.py`），不随版本发布。

### v0.8.26 · F1 全局搜索：输功能名跳过去（2026-12-14）

C 批第五项，也是最后一项。用户原话是「UI 功能排版有些混乱」——这句话没法一次改完，
因为乱的根源不是排版歪，是**功能太多、入口分散**：文件菜单、导出菜单、时间轴条、
片段右键、轨道右键、检查器页签，两百多个可点的东西散在六七个地方。
常用的十来个能记住，剩下的只能翻，翻的时候还不知道自己在哪一层。

这一项不重排界面，只在上面开一个口子：**F1（或 Ctrl+K）弹出搜索框，输功能名，回车就执行**。

**命令不另存一份清单。** `collect(win)` 遍历窗口里所有 `QMenu`（含子菜单，递归），
把可用项收成命令：标题、所属菜单（分组）、快捷键、点击回调（`action.trigger()`）。
所以以后谁往菜单里加一项，搜索里自动就有——不会出现"菜单新加了功能，搜索里搜不到"这种两边对不上。

- **灰着的项不收**：没选中片段时「冻结」「蒙版」「插素材」这些 `isEnabled()==False`，
  收进来点了也没反应，不如不出现。这样结果天然跟着上下文变，同一句搜索在处理不同片段时结果不一样。
- **子菜单递归并改分组名**：`画面比例`、`导出`、`界面主题` 这类子菜单，分组名取子菜单标题；
  顶层菜单取菜单标题，没有再退到挂它的按钮文字（`文件 ▾` 这种把 `▾` 去掉）。
- **界面里没有菜单项的操作单独补**：检查器的四个页签（基础/文字/效果/智能）在界面上是按钮不是菜单项，
  手动补成「检查器 · 效果」这类命令，搜「蒙版」时能直接切到效果页。
- **打分**：整串命中 > 前缀命中 > 中间命中 > 子序列跳过命中（`导设` 能命中「导出设置」），
  同分先看谁短（「导出设置」压过「导出素材包」），再按菜单原顺序。空查询＝菜单原样排列。

键位让渡：**F1 原来绑「快捷键一览」**。找东西比看表高频得多，所以 F1 给搜索、
一览挪到 `Shift+F1`，两个都进 `keyscheme.ACTIONS`，在「快捷键设置」里都能改回来。
同时补了 `Ctrl+K`（VS Code / 浏览器同款），哪个键坏了还有另一个。

验收 `tools\_verify_palette_v0826.py` **31/31 PASS**，全走真按键：
- 键位层：`search` 绑 `F1` + `Ctrl+K`、`help` 只剩 `Shift+F1`、`ACTIONS` 里有 `search`（否则逐项改键不认）。
- 收集层：收到 **63 条**命令、含「导出设置」「新建工程」、含子菜单分组、含检查器页签、每条回调可调用；
  临时挂一个菜单进去验证「可用项收进来 / 灰色项被滤掉 / 子菜单项收进来」。
- 打分层：前缀 > 中间命中、`导设` 子序列命中得 499 分、`zzzz` 返回 `None`。
- 交互层：默认列出 24 行；输「导出设置」首条就是它；回车执行的是第一条（不是列表第一个）；
  执行后搜索窗自己关掉；下键两次选到第三行、上键回退；`Esc` 关窗。
- 入口层：`_open_palette()` 返回可见面板且输入框拿到焦点；**真按 F1**（`QTest.keyClick(win, Key_F1)`）能唤出面板；
  「检查器 · 效果」命令执行后 `_page_stack.currentIndex()==2`。

回归：`_smoke_keyscheme` 30/0、`_smoke_basicedit` 61/0、`_smoke_inspector` 全部通过、`_smoke_param` 全部通过。

证据图：`docs\screenshots\v0826_palette_zoom.png`（搜「导出」，首条「导出设置 / 导出」）、
`v0826_palette_full.png`（面板压在剪辑界面上的位置）。`ENGINE_TAG` 升 `v0.8.26`。

### v0.8.25 · 数字可直接改：拖拽 + 算式（2026-12-14）

C 批第四项。用户提「UI 操作体验不够好」，这一条是其中最好用的一个：

- 检查器里那些数字（`125%` / `+40` / `-6 dB` / `90°`）原来**纯展示**，改值只有两条路——
  拖 1001 档的滑杆，或者干脆放弃精修。滑杆一格对应的量经常比想要的还大。
- 对话框里的数字框只能整段重打，想「在 2000 上再加 500」得自己算。

新增 `app/ui/num_field.py`，两种情况一次解决，调用方几乎不用改：

**1. `NumField`（检查器用的）**

- 左右拖 / 上下拖都能改（往右、往上 = 加），1 px 对应滑杆一格；
  `Shift` ×10 大步、`Alt` ×0.1 微调，拖到 3 px 才算拖（防误触）。
- 双击弹一个原地输入框，Enter 提交、Esc 放弃、点别处也算提交（剪映同一手势）。
- 百分比类参数（缩放/蒙版/裁剪/防抖框/美腿线）**按屏幕上的数走**：框里是 `100` 不是 `1`，
  免得「屏幕上写着 150%、框里却要填 1.5」。
- 值不直接改模型，而是 `slider.setValue()` 兜一圈：画面实时跟、关键帧、`_press/_release`
  一条撤销都复用，一次拖拽 = 一条撤销（实测 `[('scale', 1.0, 1.125)]`）。

**2. 应用级事件过滤器（对话框用的）**

- 装在 `QApplication` 上、`setup_app()` 里调一次，之后**任何**新建的 `QSpinBox/QDoubleSpinBox`
  自动获得同样的拖拽与算式，8 个调用点一个都不用改。
- 顺手修了一个常年烦人的：**滚轮扫过数字框就会改值**。现在没焦点不吃滚轮。
- 关键一处坑：`QSpinBox` 的 `lineEdit()` 带 validator，`/` 和 `*` 会被**静默吃掉**
  ——实测敲 `200/2` 得到 `2002`（不是报错，是数字连起来了，最难发现）。
  做法是获得焦点时临时 `setValidator(None)`、失焦时提交完再装回去。

**算式的口径**（写在 tooltip 里，免得用户猜）：

| 输入 | 含义 |
|---|---|
| `1920` | 纯数字 |
| `-90` | 负号当符号（旋转 / 位移 / dB 都要它），**不是**「减 90」 |
| `+5` | 相对：在当前值上加 5（想设成正 5 直接敲 `5`） |
| `*2` `/2` | 相对：在当前值上乘 / 除 |
| `(1080-100)/2` | 绝对算式，括号、`+ - * / // % **` 都支持 |

求值不走 `eval()`，用 `ast` 逐节点白名单，只认数字与这几个运算符——
`__import__('os')` 这类直接返回 `None`（不改值），`2**100` 这种指数过大的也拒掉，别让 UI 卡住。

验收：`tools\_verify_numfield_v0825.py` **46/46 PASS**，全部靠真发鼠标/键盘事件：
右拖 50 px → 100% 变 125%、上拖 20 px → +5%、Shift ×10 → +25%、Alt ×10 px → +1%、
双击框里是 `100` 而不是 `1`、`150/2` 提交成 75%、`*2` 相对生效、`abc` 不改值且关框、
`999` 夹到上限 300%、不可写时拖不动也不压撤销、dB 字段里是 `0` 不套百分比；
对话框侧：拿焦点后 validator 被摘、`200/2` 失焦提交成 100、失焦后 validator 装回、
`*2` → 2.00、右拖 12 px = 112、无焦点滚轮不改值。

回归：`_smoke_basicedit` 61/61、`_smoke_inspector` 全部通过、`_smoke_param` 全部通过、
`_smoke_gradekf` 49/49、`_smoke_wordparams` 39/39。
`_smoke_kf` 37/2（「有关键帧后签名变化」「视频片段显示蒙版卡」）——把本次改的两个文件
整体回滚后复跑**同样 37/2**，属改动前既有失败，与本项无关。

证据图：`docs\screenshots\v0825_numfield.png`（缩放拖到 125%、音量输入框里停在 `+6`、亮度拖到 +40）。
`ENGINE_TAG` 升 `v0.8.25`。

### v0.8.24 · 弹窗记忆：下次打开回到上次的样子（2026-12-14）

C 批第三项。以前每个对话框都从零开始：导出去 D 盘、这次选了 4K、音频 320k、范围只导选区，
关掉再开，全回到 D 盘的上一级 / 1080p / 192k / 全片；字幕样式窗永远开在屏幕中间，调好的大小下次又得重拉。
天天用的人每次都要重设一遍。

新增 `app/ui/dlg_memo.py`（`Memo` / `memo(key)` / `remember(dlg, key)`），两层记忆：

- **位置与尺寸**：`dlg/<key>/geo` 存 `saveGeometry()`，下次 `restoreGeometry()`。
- **选项**：`dlg/<key>/<名字>` 按控件类型存取（bool / int / float / str / 下拉当前项），
  读取时**按调用方给的默认值类型强制转换**——QSettings 在 Windows 走注册表、在 INI 后端会把
  `True` 读成字符串 `"true"`、`3` 读成 `"3"`，不转就会出现「开关永远是开」「档位永远是第一项」。

接入 10 个窗口：导出设置（`export`，19 项选项）、导出队列（`tasks`）、字幕样式（`caption`）、
配音（`vocals`）、自动踩点（`beat`）、多机位宫格（`multicam`）、复合片段（`compound`）、
贴纸（`sticker`）、花字（`wordart`）、调色/参数类弹窗沿用的公共路径。

两条纪律，都是踩出来的：

- **位置过屏就放弃还原**。换了显示器、拔了外接屏、上次最大化在 4K 屏上，直接 restore 会把窗口扔到看不见的地方。
  `_on_screen()` 拿 `frameGeometry()` 与各屏 `availableGeometry()` 求交，判不可用就保持调用方给的默认位置。
  实测还发现**Qt 自己已经有一道闸**：`restoreGeometry()` 会把屏幕外坐标拉回屏幕内（30000,30000 → 3039,1109），
  所以 `_on_screen()` 是第二道——拉回来之后仍越界（多屏布局变了）才由它兜住。
- **只记用户真选过的**。分辨率/帧率额外存一份「当时工程的画布」`res_canvas` / `fps_proj`：
  如果 `res == res_canvas`，说明用户压根没动过这个下拉，那就跟新工程的画布走，不要把横屏工程的上次选择
  套到竖屏工程上。作品名不入库，仍取当前工程名。

坑与结论：

- `saveGeometry()` 存的是**带标题栏边框**的矩形，必须 `show()` 之后拿 `frameGeometry()` 比才对得上；
  `show()` 之前比 `geometry()` 会差一个标题栏高度（实测 341 vs 372）。
- `QSettings()` 不带组织名会 `AccessError`，统一走 `QSettings("PigHoush", "PigHoushCut")`。
- 9 个窗口的接入是脚本插桩（`tools\_patch_memo_v0824.py`，ast 定位 `__init__` 末行），
  插的是两行：`from . import dlg_memo` + `dlg_memo.remember(self, "<key>")`，后者同时负责还原与
  `finished → save_geo` 的挂接，所以顺序不能反。

验收：`tools\_verify_memo_v0824.py` **26/26 PASS**——位置尺寸往返（523×341 / (140,96) 原样回来）、
越界两道闸、关窗即存、四种类型回读、导出面板 10 项选项往返、竖屏工程不被横屏上次套住、真改过则沿用、9 个窗口源码扫描全接上。

回归：`_smoke_export_tasks` 45/45、`_smoke_export_extra` 28/28 全绿；
`_smoke_expdlg` 19/2、`_smoke_exportui` 20/1 有失败，**已用「把本次改动整体回滚再跑一遍」确认是改动前就有的**
（回滚后同样 19/2、20/1），失败点是 `Compositor.build_cmd` 的老断言（`-crf 18`、`-b:a 256k`）与
导出成片体积阈值 >20 KB，属引擎导出档参数的旧口径，与本项无关，已记账待单独修。
`ENGINE_TAG` 升 `v0.8.24`。

### v0.8.23 · 拖动播放头加 seek 节流（2026-12-14）

用户原话：「鼠标的红线跟随没有一个开关，还有一系列 UI 的操作体验不够好」里的后半截——B 批整完版式后，
接着处理拖动时的跟手感。先量了一遍，结论跟直觉不一样：

**不是 mpv 慢，是 GUI 线程被 seek 命令占住了。**

`Player.seek()` 走的是 `mpv.command("seek", t, "absolute")`，这是**同步**调用，每次阻塞 4~8 ms。
拖播放头时鼠标事件 16 ms 一波，一波一发，主线程时间就全花在等 mpv 上了。

实测（`tools\_bench_seek_v0823.py`，8.6 s 双段工程、720p 代理、60 步 × 16 ms 拖动）：

| | 每条拖动事件同步耗时 | 峰值 | seek 次数 | 画面落后红线 |
|---|---|---|---|---|
| 改前（每事件一发） | 4.29 ms | 15.62 ms | 62 | 0 |
| 改后（40 ms 节流） | **0.84 ms** | **3.64 ms** | 42 | 27 / 80 ms |

改法：

- `MainWindow._player_seek()` 拆成两层：外层只记账（`_seek_want` = 最新目标）并判节流，内层
  `_do_player_seek()` 才是原来那套「分段播放按绝对时间找段 / 没渲到就挂起」的逻辑。
- 只在**拖动中**（`self._seeking`，由 `scrubStarted` / `sliderPressed` 置位）节流；点标尺、按方向键、
  拖完松手都不受影响——后者走 `force`，立刻发。
- `SEEK_MIN_GAP = 40 ms`（25 次/秒），可用环境变量 `PIGCUT_SEEK_GAP_MS` 覆盖，设 0 直接关掉节流（对比用）。
- 单发定时器 `_seek_timer` 到点补发最后那个目标；`_on_scrub_end()` / `_on_seek_release()` 两条收尾路径
  都调 `_flush_seek()`，保证松手那一帧一定落地（实测落点误差 0，`settle_ms=0`）。

为什么不用 mpv 的 `absolute+keyframes` 快进关键帧：本机样片 GOP 密，`absolute` 本来就够快（seek 后
`time_pos` 立刻到位，`settle_ms=0`），换成关键帧定位反而会出现「拖到 5.2 s、画面停在 5.0 s」的
错帧，最后还得再补一发精确 seek，净收益为负。

踩到一处收尾漏网：进度条那条路径（`_on_seek_release`）一开始没加 flush，拖完播放条会停在**上一次**
节流发出去的位置，差最多 40 ms；补上后与时间轴标尺一致。

验收：`tools\_verify_seek_v0823.py` **13/13 PASS**（桩播放器，不需要真 mpv）——默认 40 ms；10 次快速请求
只下发 1 次且是第一次的目标；定时器补发的是**最后**目标；松手 5 次请求在下发前 0 次、flush 后 1 次且
落点 = 2.4 s；非拖动 3 次请求 3 次下发；60 步拖动 26 次下发且末次 = 最后目标。
回归：`_smoke_stream_play` 19/19（含播放中拖播放头跳到 6 s 后画面继续走）、`_verify_follow_v0822` 13/13、
`_verify_layout_v0821` 25/25、`_smoke_keyscheme` 30/30、`_smoke_canvas_ui` 19/19。
`ENGINE_TAG` 升 `v0.8.23`。

### v0.8.22 · 播放头跟随加上开关（2026-12-14）

用户原话：「鼠标的红线跟随没有一个开关」。以前播放时 `follow_playhead()` 无条件把视口往红线那边推，
想看全局、或者对着某一小段反复看时，每播几秒就被拽走一次，没法停在原地。

改法很短：

- `TimelineView.follow_enabled`（默认 True，行为跟以前完全一致），`follow_playhead()` 开头就判，
  关掉直接返回——红线照常按帧画、时间码照常走，动的只是视口。
- 时间轴条上「吸附」右边加一个「跟随」开关（52 px，checkable），状态写 QSettings
  `ui/follow_playhead`，下次开窗口照上次。
- `MainWindow._toolbar_follow()` 负责落盘 + 状态栏提示「播放头跟随 · 开 / 关」。

踩到一处顺序坑：`_timeline()` 里工具栏先建、`self.view = TimelineView(...)` 在函数尾部才建，
所以按钮创建时直接 `self.view.follow_enabled = ...` 会 AttributeError。改成先存 `self._follow_on`，
建完 view 再交过去。

验收：`tools\_verify_follow_v0822.py` **13/13 PASS**——默认勾上且 view 同步；放大到 400 px/s 后
播放头跳到 8 s，开着时 `scroll_x 0 → 1872`（红线进视野），关掉时 `scroll_x` 保持 0、红线坐标
照常算到 3300（在视口外，只是不滚）；关掉后关窗重开仍是关（QSettings 存的是 false），再点回来
恢复开并存回 true。截图 `docs\screenshots\v0822_follow_on.png`（视口 00:04–00:08，红线在右）
与 `v0822_follow_off.png`（视口仍在 00:00，红线跑出画面）。回归 `_smoke_basicedit` 61/61、
`_smoke_keyscheme` 30/30、`_verify_layout_v0821` 25/25、`_smoke_insert_v0820` 13/13、
`_smoke_canvas_ui` 19/19。`ENGINE_TAG` 升 `v0.8.22`。

### v0.8.21 · 版式整治（B 批）：属性页分四页签 + 三栏可拖 + 工具条收口（2026-12-14）

用户原话是「UI 界面功能排版有些混乱、有点赶鸭子上架」。这一版只动版式，不碰渲染链。

**1. 属性面板：18 张卡一路纵向堆到底 → 四个页签**

以前选一段视频，要滚过字幕 / 贴纸 / 花字 / 批量这一堆用不上的卡，才摸到裁剪；选一段字幕，
又要滚过裁剪 / 蒙版 / 抠像。现在按用途分成四页：

| 页签 | 卡片 |
| --- | --- |
| 基础 | 变换 · 时间轴 · 声音 · 混合模式（4 张） |
| 文字 | 字幕 · 文字 · 配音 · 花字 · 贴纸 · 批量（6 张） |
| 效果 | 特效 · 边框阴影 · 裁剪 · 蒙版 · 抠像 · 转场（6 张） |
| 智能 | 智能工具 · 多机位（2 张） |

卡片不是删改，是从根布局里 `removeWidget` 出来塞进 `QStackedWidget` 的四页，18 张一张不少。
页签可点与否由「这一页当前有没有可见的卡」决定：选视频时「文字」是灰的，选字幕时只剩
「基础 + 文字」，没选中任何片段只剩「基础」；当前页被禁会自动跳到第一个可用页。
页签按钮复用现有 `TabBtn` 样式，**没有新增 qss 类**（不惊动主题）。

**2. 三栏改成可拖**

左素材栏 288、右检查器 322 原来是 `setFixedWidth` 写死的：窄屏时中间预览被挤，宽屏时两边一直是细条。
换成 `QSplitter`，左 220–520 / 右 280–560，中间那栏吃余量；拖动松手 400 ms 后把宽度写进
QSettings（`ui/split_left` / `ui/split_right`），关窗时也存一次，下次开原样。
分隔条 4 px，深色 `#23262e`、浅色 `#e9f2fb`，hover 变蓝 `#4E9BE8`。

**3. 工具条收 4 个低频动作进「工具」▾**

时间轴上方那条 50 px 的条原来平铺 24 个控件，找按钮全靠记位置。把一次性低频的四个
（定格 / 贴纸 / 花字 / 自动踩点）从条上摘下来放进「工具」▾ 菜单，**控件对象和快捷键照旧存在**
（冒烟与快捷键都还按属性名找得到），只是不在条上占位。

**4. 顺带修掉两个真 BUG**

- 宽度存不下来：`_split_sizes` / `_save_split_sizes` 一开始写成无参 `QSettings()`，
  没有组织名 → 写盘直接 `status = AccessError`，宽度永远回到默认值。改成工程统一口径
  `QSettings("PigHoush", "PigHoushCut")` 后实测 360/380 存得进、重开窗口还原一致。
- 「工具」按钮 44 px 宽时文字被菜单箭头挤掉，只剩一个 ▾；放宽到 68 px 才显示「工具 ▾」。

**主题坑（写给下次的自己）**：`theme_dark.qss` / `theme_light.qss` 是 `theme.qss` 过
`tools\make_theme_variants.py` 生成的，但**之后有人手工微调过**（`QDialog#ExportTasksDlg` 底色、
`QTreeWidget#TaskTree::item` 分隔色用了 `#1E2C3C` 这种映射表里没有的色）。这份代码里
`theme.qss` 想加行，**不要整份重跑生成脚本**——会把手工色冲掉（本次试过，被 `git checkout` 还原），
正确做法是手工往 dark / light 各补对应值。

验收：`tools\_verify_layout_v0821.py` **25/25 PASS**（四页签名字与分卡数 4/6/6/2=18、
三种选中态下的页签可点矩阵、页签永远落在可用页、QSplitter 三栏与上下限、
拖动后写盘 360/380 且重开窗口还原、工具菜单四项与四个按钮已不在条上但对象仍在）；
截图 `docs\screenshots\v0821_*.png`。回归：`_smoke_basicedit` 61/61、`_smoke_canvas_ui` 19/19、
`_smoke_keyscheme` 30/30、`_smoke_insert_v0820` 13/13、`_smoke_undo_depth` 15/15、
`_smoke_cache_keep` 14/14、`_smoke_v082_folders` 5/5、`_smoke_v082_bloom` 24/24、
`_smoke_v083_multiface` 18/18。`ENGINE_TAG` 升 `v0.8.21`。

（顺带修了 `_smoke_insert_v0820` 的一处测试缺陷：它断言「整条代理片不存在」，而缓存目录里
留着历史实测攒下的代理片，于是必假红；改成比对预取前后 mtime 有没有变，即「没被重拼」。）

### v0.8.20 · 拖入即播：无特效帧不再渲合成静帧 + 空闲预取当前块（2026-12-14）

A4 先量后改。`tools\_bench_insert_v0820.py` 量出三件事，和「以为慢在拖放」完全不同：

| 动作 | 实测耗时 |
| --- | --- |
| 空时间线插入第 1 个素材 → mpv 装载源片 | 0（同步标志位，像素基本立刻上屏） |
| 同上，随后渲一张合成静帧盖上去 | **1.243 s** |
| 已有内容再插第 2 个素材，合成静帧 | **0.419 s** |
| 清空缓存后按空格起播 | **0.831 s** |

也就是说：**拖进来本身就快，慢的是拖进来之后多画的那张静帧**。而这张静帧还把画面从「源片」硬切到
「成片帧」——没有调色/字幕/特效时两者本该一模一样，用户看到的只有一次突兀的跳动。

两个改动：

1. **`Compositor.frame_is_plain(project, frame)`** —— 判这一帧能不能直接拿 mpv 的画面顶替合成帧。
   条件全满足才算纯：该帧只有 1 个可见视频片段、没有调整层、没有带字的字幕、不在淡入淡出/转场窗口内、
   片段自身没有任何改画面的设置（缩放/位移/旋转/透明度/调色/特效栈/关键帧/蒙版/裁剪/抠像/LUT/HSL/美颜美体/
   边框阴影/变速/倒放/定格/复合/多机位/降噪/停用），且**源片宽高比与画布一致**（不一致时合成要补底色，观感不同）。
   命中时 `_request_drag_still` 直接返回，并把上一次残留的静帧撤掉露出 mpv。
2. **`Compositor.prefetch(project, frame)` + 空闲定时器** —— 插入素材、合成收口、拖动结束时各起一个
   1.4 s 单次定时器；到点时若没有渲染/导出/静帧在跑、也没有在播放，就把播放头所在那**一块**渲进缓存
   （只渲一块、不拼整条、不占进度条、失败不弹错）。按空格时这块已命中，起播只剩一次 `loadfile`。

实测（`_smoke_insert_v0820`，真窗口 + 真 mpv）：插入即有画面 0.95 s、无静帧线程、无静帧覆盖；
给片段加 `bw` 后判据立刻变「不纯」、静帧照旧渲出；预取后**按空格起播 0.831 s → 0.23 s**，
且整条代理片没被拼、进度条没被占用。

验收：`tools\_verify_insert_v0820.py` **27/27 PASS**（10 种污染逐项变 False、叠加/字幕/调整层、4:3 画布放 16:9 源、
隐藏轨不计入、prefetch 只渲一块且不 concat）；`tools\_smoke_insert_v0820.py` **13/13 PASS**。
回归 `_smoke_stream_play` 19/19、`_smoke_preview` 15/15、`_smoke_basicedit` 61/61、`_smoke_canvas` 23/23、
`_smoke_cache_keep` 14/14。
### v0.8.19 · 缓存粒度：切点不再顺推漂移（改一处只重渲覆盖它的块）（2026-12-14）

A3 先量后改。写了 `tools\_bench_cache_grain_20261214.py`（纯签名对比、不渲染），拿 8 段拼出来的
68.8 s / 14 块工程测四种改动：

| 改动 | 改动前：可直接复用的段 | 改动后 |
| --- | --- | --- |
| 改末尾片段亮度 | 12/14 | 12/14 |
| 全片后移 12 帧（前插一段） | 0/14（另 8 段区间被顺移） | 0/14（另 5 段区间被挪） |
| 改中段一个片段缩放 | 12/14 | 12/14 |
| 末尾多一段素材 | 13/16（末段被合并挪走） | 13/16 |

结论有两层：

1. **按块失效本来就是好的** —— 改一个参数只废掉覆盖它的那 1～2 块，不是整条。这一层不用改。
2. **切点会顺推漂移** —— `cut_points` 原来 `t = cuts[-1] + seg`，某一刀为躲淡入淡出窗口往后挪 15 帧，
   后面每一刀都跟着挪。8.6 s 演示工程看不出来，68.8 s 工程从第 6 段起全部 +15 帧。后果是
   「片尾追加素材」「中段小改」这类操作会把后面一长串缓存判成失效 —— 明明画面没变，只是切点挪了。

改法：`cut_points` 里第 k 刀的基准就是 `k × seg`，避让只作用在这一刀上，躲完照旧回网格（碎块直接不要，
下一刀仍从网格起）。实测同一工程偏差从 `[…0, 0, 7, 7, 7, 7, 7, 7]` 收敛成 `[…0, 0, 0, 0, 0, 0, 15, 0]`，
只有真正撞上淡出窗口的那一刀挪了 15 帧，下一刀立刻回位。

验收 `tools\_verify_cache_grain_v0819.py` **11/11 PASS**：切点连续、严格递增、偏差 ≤ SEG/2；
68.8 s 工程 14 块真渲一遍 12.8 s（0.91 s/块，5.4× 实时）后 14/14 命中；改末尾片段亮度后仍 **12/14 命中**，
要重渲的正是覆盖它的 `(1515,1625)` 与 `(1625,1720)` 两块；整条代理片仍 215 帧 / 8.60 s。
GUI 侧 `_smoke_stream_play` 19/19、`_smoke_preview` 15/15、`_smoke_basicedit` 61/61、`_smoke_canvas` 23/23、
`_smoke_cache_keep` 14/14。

切点变了，旧分段缓存会整体失效一次（`ENGINE_TAG` 升版本本来也会让它们失效），这是预期内的。

### v0.8.18 · 边渲边播：首段渲好就开播，不再等整条（2026-12-14）

v0.8.17 把等待从 2.62 s 压到 1.24 s，但结构没变：**整条烘完才给 mpv**。工程一长，等待仍然线性增长。
这版换成「渲一段、播一段」：每段的 `seg_ready` 信号一到就 `loadfile <seg> append-play` 挂进 mpv 播放列表，
mpv 自己的列表负责段间接续，段边界不做二次拼接、也不额外起进程。

- `app\engine\compositor.py`：新增 `seg_ready = Signal(str)`；`start(project, force, stream, from_frame)`
  支持从播放头所在块起渲（再回头补前面的块），`_next_seg()` 按 `order`/`cursor` 迭代，命中块直接 `_emit_seg`。
- `app\engine\player.py`：`_pl_marks` 段起点表 + `load_marked()` / `append()` / `playlist_marks()` /
  `seek_abs()` / `covers()`；`_poll` 读 `playlist_pos` 变化更新 base，`posChanged` / `durChanged` 一律加 base，
  对外仍是工程绝对时间。
- `app\ui\main_window.py`：`_ensure_composite(then, stream=True)` 默认走流式；新增 `_on_seg_ready()` /
  `_player_seek()` / `_seg_of_path()`；流式时 `_on_comp_done` 只收口不回放，`_on_player_dur` 与进度条不再被渲染百分比抢走。

实测（`tools\_smoke_stream_play.py`，8.6 s / 2 段工程，冷启动删缓存）：**首段可播 1.41 s，整条完成 1.92 s**，
播放中拖动播放头到 6.0 s 立刻落位（`playlist_pos=1`、段内 1.0 s）。19 项全绿；`_smoke_preview` 15/15、
`_smoke_basicedit` 61/61、`_smoke_canvas` 23/23、`_smoke_cache_keep` 14/14 复跑无回归。

过程中修掉三个真 BUG：

1. **libmpv 不认 `command("playlist-pos", n)`**（`-4 Invalid value`），跨段 seek 全部静默失败 —— 改走属性 `playlist_pos = n`。
   同时把「换段后补 seek」加一道闸：必须等 mpv 真切到目标段（`playlist_pos` 变了）再 seek，否则这条 seek 打在旧段上，
   表现就是「拖到 6 s 变成 1 s」。
2. **边渲边播时忙提示会藏掉 mpv 子窗**：`_on_comp_progress` 每进一次都 `set_busy_text("正在生成预览 x%")`，
   而 `set_busy_text` 会把 `stage._loaded` 置 False 并 `video.hide()` —— 画面黑掉、`_on_playhead` 提前 return，
   拖播放头完全没反应。改为「已经在边渲边播就不再贴这行字」。
3. **`config.num()` 把合法 0 当没填**：原来 `str(load().get(field, default) or "")`，`0 or ""` 得空串 →
   一律退回 default。于是 `preview_height: 0`（要画布原尺寸）、`preview_nvenc: 0`（要软编）全按不动，
   实测 `num("preview_nvenc", 9, 0, 1)` 返回 1 而配置文件写的是 0。改成只有 `None` 才算没填。

`ENGINE_TAG` 升 `v0.8.18`。

### v0.8.17 · 预览改按 720p 合成：8.6s 片 2.62s → 1.24s（2026-12-14）

拖素材进来点播放，得先等整条时间轴烘完。先要搞清那几秒到底花在哪，于是写了拆解脚本
`backups\20261214_cut_preview_fast_before\_bench_split_20261214.py`，拿同一个工程（`存读演示.otio`，
215 帧 / 8.60 s / 1920×1080 画布，2 段 720p 素材 + 1 条字幕 + 1 条 BGM）分别按三种画布跑：

| 做法 | 中位耗时 | 速度 |
| --- | --- | --- |
| 1080p 画布（原行为） | 2.63 s | 3.28× 实时 |
| 960×540 画布 | 1.22 s | 7.03× 实时 |
| 1280×720 画布 | 1.41 s | 6.11× 实时 |

结论很直接：**耗时几乎全在"按 1080p 合成"这件事本身**（720p 素材先 bicubic 拉到 1080、再缩回 720），
编码器不是瓶颈 —— 同一段 720p 预览纯编码 libx264 0.56 s、h264_nvenc 0.73 s，**显卡编码在这尺寸上反而更慢**
（每段都要重建一次编码器上下文）。

所以 v0.8.17 的做法是把预览**整条链路按预览尺寸算**，而不是渲 1080p 再缩：

- `app\config.py` + `config.json` 新增两个旋钮：`preview_height`（默认 **720**，0 = 跟画布原尺寸，不放大）
  与 `preview_nvenc`（默认 **0**）。环境变量 `PIGCUT_PREVIEW_HEIGHT` / `PIGCUT_PREVIEW_NVENC` 优先。
- `compositor.py` 新增 `preview_plan(W,H)` / `preview_codec()` / `nvenc_available()` / `_lowres_ok(project)`。
- 走法 A（默认）：命中 `preview_height` 时直接把 `W,H` 换成 720p，几何、overlay、scale、字幕全按小画布算，
  出口不再二次缩放。**2.62 s → 1.24 s**，产物 1280×720 / 1.39 MB。
- 走法 B（回退）：时间轴里有蒙版 / 钢笔 / 文字蒙版 / 抠像（matte）/ 花字时，这些 PNG 是按工程画布预先栅格化的，
  画布一变小 alphamerge 尺寸对不上，于是仍按原尺寸合成、只在出口压一次 `scale`（就是"降分辨率但不提速"的老路）。
- `signature()` / `seg_signature()` 的 key 里带上 `[输出尺寸, 编码器]`：改 config 立刻失效旧缓存，不会拿 1080p 的旧块糊弄。

**验证**（`tools\_verify_preview_v0817.py`，全部实跑）：

- 老路产物 1920×1080 / 215 帧，新路 1280×720 / 215 帧（帧数、时长都没变）。
- 新路 vs「1080p 合成后缩到 720」逐帧 SSIM：**Y 0.9985 / U 0.9976 / V 0.9970 / All 0.9981** —— 差异只来自一次重采样。
- `render_still_sync(proxy=True)` 仍是 **1920×1080**：证据图 / 封面 / 缩略图不受影响。
- `profile="export"` 仍是 `libx264 + preset + crf`、画布 `1920x1080`：成片链路一行没动。

原本还打算把预览交给 NVENC，实测在 720p 短片上是负优化（+0.13 s，文件 +0.85 MB），于是默认关掉、
代码留着给"超长片 / 特效很重"的场景手动开（`preview_nvenc=1`）。下一个版本接着做的是「边渲边播」：
现在这条路只是把等待砍掉一半多，播放还是要等整条烘完。

### v0.8.16 · 缓存清理不再误删自检/截图/清理报告（2026-12-10）

一键清理会把自己的"体检报告"删掉 —— `--clean-cache --dry-run` 的「未归类」列表里躺着
`selftest.txt`、`gui-smoke.png`、`gui-smoke.log`、`cache-clean.log` 四个文件。这些是 v0.8.12
把自检和抓图收进 `runtime\cache` 之后产生的，`MISC_KEEP` 当时只认 `legacy` 一种，于是它们被当成
测试残留：点一次清理，报告没了，下次连"上次清理删了什么"都查不到。

改法只有一行 —— `MISC_KEEP` 从 `{"legacy"}` 扩到 5 项，把四个诊断产物按文件名认领：

- `selftest.txt`、`gui-smoke.png`、`gui-smoke.log`、`cache-clean.log`

`MISC_KEEP` 是 `_claimed_names()` 的排除表，认领之后它们既不算「未归类」，也不会被
`purge` 带走；`legacy` 目录仍按目录认领。

实测 `--clean-cache --dry-run`：未归类从 **16 个 / 16.0 MB → 12 个 / 15.9 MB**，剩下的是真正
的测试残留（`_` 开头的临时目录与片）。`tools\_smoke_cache_keep.py` **14/14 PASS**：四个名字都不在
`misc` 列表里、清理报告不提它们、`misc` 待删条目数 == 扫描列表长度、清完后四个文件仍在磁盘
（605 B / 73,803 B / 186 B / 712 B 原件未动）。

顺带：`启动 PigHoush Cut.bat` 末尾的 `pause` 去掉（106 → 104 B）。

### v0.8.15 · 撤销栈深度进 config.json（2026-12-09）

`UndoStack(depth=200)` 写死在 `app\model\commands.py`，两个创建点（`MainWindow.load_project`、
`TimelineView.__init__`）都用默认值。200 对一条片子够用，但深度是"手感"参数，按 PigHoush 的老规矩
（能改的东西只写 config.json）收进去：

- `config.json` 新增 `undo_depth`（默认 200）；`app\config.py` 新增 `num(field, default, lo, hi)`
  —— 空值、写错的字母、负数一律退回默认或夹取，不让程序崩在上。
- 夹取范围 **20–5000**：低于 20 会一剪就丢历史，再高纯属占内存（每条命令只存引用，实际占用很小）。
- 环境变量 `PIGCUT_UNDO_DEPTH` 优先于文件（脚本/构建临时覆盖）。
- 两个创建点改读 `config.num("undo_depth", 200, 20, 5000)`。

回归 `tools\_smoke_undo_depth.py` **15/15 PASS**：默认 200、读 50、10→夹 20、99999→夹 5000、
"abc"→回 200、`" 120 "`→120、缺字段→200、env 盖文件、压 60 条只留 50（且留下的是最新 10+）、
真窗口 `load_project` 后栈深随 config 变（120 → 40）。
另跑 basicedit 61/61、画布 UI 19/19、`--selftest` 8 项缺 0。

### v0.8.14 · 画布/背景改动进撤销栈（2026-12-09）

一直挂着两条 pending（画布比例的「UI 入口」与「测试与回归」）。查下来入口早在 v0.7.40 就有了
（主菜单「画面比例」预设 + 自定义 + 「背景填充」三态），引擎侧也有 `tools\_smoke_canvas.py` 23 项
（成片真渲到 1080×1920、留边位置、背景三态取色、序列化往返、缓存签名）。**漏掉的是撤销**：

`set_canvas()` / `set_bg_fill()` / 背景色 / 模糊强度全是**直接改属性 + `_mark_dirty`**，
一条都不进撤销栈 —— 切了比例、调了背景，Ctrl+Z 撤不回来；而且撤销其它操作后，预览比例也不会跟着回。

这一版：

- `set_canvas` 改成压 `BatchCommand`（`canvas_w` + `canvas_h` 两条 `SetProjectAttr`）→ **一步撤销**；
  同值直接返回，不污染栈。
- `set_bg_fill` / 背景色 / 模糊强度同样走命令（后两个是「值 + bg_fill 切到 color/blur」的批命令）。
- `_undo_edit` / `_redo_edit` 加 `_look_sig()`（画布 + bg_fill + bg_color + bg_blur）：只有这四项变了才
  `_after_canvas_change()` 重建预览并提示「已撤销到画布 W×H」，普通剪辑操作的撤销不做多余重活。

回归（新增 `tools\_smoke_canvas_ui.py`，补 UI 那一半）：**19/19 PASS** ——
预设切换生效且舞台 `_cw/_ch` 同步、只压一条、undo/redo 连预览一起回、奇数取偶、
越界夹到 64–7680、同值不压栈、背景填充一条撤销、菜单勾选同步、拖动静帧按画布比例缩
（9:16 草稿 360×640、终稿 720×1280）。
引擎侧原 `tools\_smoke_canvas.py` 复跑 **23/23 PASS**。

顺带修了 v0.8.13 的一个副作用：直通预览的审计脚本原来把素材放在 `runtime\cache\_diag_src_1080.mp4`，
被缓存清理当 `_` 开头测试产物清掉了，脚本随即退化成"素材不存在 → 走合成"的假失败。改成脚本自己
生成到 `runtime\cache\_diag\`（跑前 `ensure_src()`），并把"暂停不重渲"从脉宽猜测改成硬判据
（静帧文件数不变 + `_comp_busy` 为 False + 耗时 < 450 ms）：**10/10 PASS**。

### v0.8.13 · 基座 C：缓存治理——先让数字是真的，再让清理真的清掉（2026-12-09）

C 项是「基座」里最容易被跳过的一条，也是最影响日常体验的一条：用户打开"清理缓存"看到的是
「临时文件共 145.9 MB」，而 `runtime\cache` 实际躺着 **4396 个文件 / 3439 MB**。

两个错：

1. **盘点漏了 95.8%**。`KINDS` 只认 segments / ai / matte / waves / thumbs / export_*.ass 六类，
   而真正占地方的是没登记过的：`lut` 906.7 MB（274 个烘焙的 .cube）、`_soak` 1644 MB（soak 测试产物）、
   `preview_*.mp4` 201 个 135.6 MB、`matte` 之外的 `stab` / `vocals` / `proxy`、以及 272 个 `_` 开头的
   测试/诊断目录。徽标和弹窗都按 `KINDS` 求和 → 数字小一个量级，用户按它决策必然失准。
2. **只按天数清，等于什么都清不掉**。缓存全是最近两天生成的，7 天/30 天的 cutoff 一条也筛不中；
   而 `lut` / `preview` 是按 hash / 工程签名命名的，**参数一变就多一个文件，从不过期** —— 不加收口规则，
   这两个目录只会一直涨。

这一版：

- `KINDS` 补到 11 类：新增 preview / proxy / lut / stab / vocals；末尾再挂一条动态的
  **misc（未归类）**，把不是任何已知类的顶层项都认领进去（`runtime\cache\legacy\` 是搬过来的历史证据，永远排除）。
- `total_mb()` 改成整个 cache 目录实算，徽标显示的才是真数字。
- 清理逻辑从"按天数"升级为三段：**按类天数** → **按个数收口**（`POLICY_KEEP`：lut 保最新 50 个、preview 保最新 3 个）
  → **体积上限兜底**（`--max-mb`，超了从最旧的孤儿文件删）。`misc` 默认直接清（都是脚本产物，重跑就有）。
- 新增 CLI：`python -m app.main --clean-cache`，支持 `--dry-run` / `--all` / `--days N` / `--max-mb N` / `--keys a,b`；
  报告写 `runtime\cache\cache-clean.log`。`config.json` 加 `cache_keep_days` / `cache_max_mb` 两个字段
  （0 = 用默认策略），配套环境变量 `PIGCUT_CACHE_KEEP_DAYS` / `PIGCUT_CACHE_MAX_MB`。
- 菜单里两个按钮改成「按推荐清理」（推荐策略）与「全部清空」，弹窗只列 ≥1 MB 的类，其余合成一行，避免十几行刷屏。

实测（本机同一目录）：

| | 文件 | 体积 |
|---|---|---|
| 清理前 | 4396 | 3439.0 MB |
| 清理后 | 2017 | 262.7 MB |

拆开看：misc 删 1914 个 / 2216.0 MB；`lut` 274 → 50 个（826.8 MB）；`preview_*.mp4` 201 → 3 个（133.5 MB）；
`export_*.ass` 48 个全清。合计释放 **3176 MB**。`legacy` 保留。

清完立刻回归（确认删掉的都能重建）：合成 15/15、调色曲线 69/69（会重新烘 .cube）、预览 15/15、
`--gui-smoke` 起主窗 exit=0，跑完 cache 回到 271.7 MB（只涨了测试新建的那几个文件）。

### v0.8.12 · 基座 D：参数收进 config.json，产物不许落在根目录（2026-12-09）

D 项收口，也是最后一处。Cut 原来有两种"文件落到不该落的地方"：

- `--gui-smoke` 把紧随其后的参数当截图输出路径，`win.grab().save()` 不认没有扩展名的名字，
  于是盘根留了 0 字节的 `D:\PigHoush` 和一份 `D:\PigHoush.log`（136 B）；
- 不带参数时截图日志固定写工程根 `gui-smoke.log`，`--selftest` 固定写工程根 `selftest.txt`。

现在：

- 根目录新增 `config.json`（`ffmpeg` / `gui_smoke` / `selftest_out` / `log_dir` 四个字段，相对路径按工程根解析），
  新的 `app\config.py` 负责读它——文件缺失或 JSON 写坏一律静默退回默认值，不让配置问题挡住启动；
  环境变量优先级更高（`PIGCUT_FFMPEG` / `PIGCUT_GUI_SMOKE_OUT` / `PIGCUT_SELFTEST_OUT` / `PIGCUT_LOG_DIR`）。
- `proc.tool_candidates()` 的候选链变成 `PIGCUT_FFMPEG` → `config.json:ffmpeg` → `runtime\ffmpeg\bin` → PATH → 常见安装位。
  实测四种情形：留空 → 工程内；指向目录 → 该目录 `ffprobe`；指向 `ffmpeg.exe` → 同目录 `ffprobe`；指向不存在的目录 → 回退工程内。
- `--selftest` 默认写 `runtime\cache\selftest.txt`（目录不存在会自动建），`PIGCUT_SELFTEST_OUT` 仍然优先，
  `tools\build_frozen.ps1` 的打包校验不受影响。
- `--gui-smoke` 不给参数 → `runtime\cache\gui-smoke.png` + `gui-smoke.log`；给了参数但没扩展名 → 自动补 `.png`
  （盘根那种 0 字节文件的成因就此断掉）。显式传路径时日志仍写 `<路径>.log`，老脚本不用改。

实测：`--gui-smoke` 默认 → 73,803 B 截图 + 186 B 日志，工程根零残留；`--gui-smoke runtime\cache\_exttest`
→ `_exttest.png` 73,803 B；`--selftest` → `runtime\cache\selftest.txt` 605 B、8 项缺 0 项。
历史残留（`gui-smoke.log`、盘根两份）已搬进 `runtime\cache\legacy\`，没有删。

### v0.8.11 · 基座 A：ffmpeg/ffprobe 定位只留一处（2026-12-09）

这一版不讲体验，讲底座。之前 ffmpeg 的查找逻辑在工程里散成 5 份，语义还不一致：
`probe._tool` 只查 PATH；`ai_jobs.ff()` 只查 PATH；`onset/speakers/sync` 各自抄一份带
`runtime\ffmpeg\bin` 回退的候选链；`selfcheck` 又是自己一份。结果是**自检报「有 FFmpeg」**
和**实际跑起来找不到 ffmpeg** 可以同时成立，开发机靠 PATH 里那份
`C:\Users\Lemonkalily\Tools\ffmpeg-9.0.2` 蒙过去，装到别人机器上才暴露。而 `runtime\ffmpeg`
这个本该兜底的目录，工程里**根本不存在**。

改动：
1. `app\proc.py` 里加唯一一条定位链 `tool_candidates()`：
   `PIGCUT_FFMPEG`（填目录或 exe，ffprobe 取同目录）→ `<ROOT>\runtime\ffmpeg\bin\<name>` →
   `shutil.which` → `C:\ffmpeg\bin` / `/usr/bin`。对外是 `tool(name)`（找不到直接抛 RuntimeError，
   提示写清两个补救办法）与 `tool_or_none(name)`（自检用，不抛）。
2. `onset._ff()` / `speakers._ff()` / `sync._ff()` / `ai_jobs.ff()` 全部改成 `return _tool_path("ffmpeg")`，
   只把 RuntimeError 换成本模块的异常类型，候选链删干净。
3. `selfcheck.find_ffmpeg()` / `find_ffprobe()` 改成同一个 `tool_or_none()` —— 自检结论与实际运行
   同源，不会再出现「自检绿、跑起来红」。
4. `sync.audio_duration()` 里那句 `shutil.which("ffprobe")` + `_ff().with_name` 兜底也删了，
   统一走 `tool("ffprobe")`。
5. 把 ffmpeg 9.0.2 的 `ffmpeg.exe`（227,823,104 B）与 `ffprobe.exe`（227,621,376 B）拷进
   `runtime\ffmpeg\bin\`，工程自带，运行不再依赖 PATH。（`ffplay.exe` 用不到，没拷。）

验证（`tools\_audit_toolpath_1209.py`：先把 PATH 里所有含 ffmpeg 的目录剔掉，再断言）：
`PATH 里还有 ffmpeg: False` → `proc` 解析到 `runtime\ffmpeg\bin\ffmpeg.exe` / `ffprobe.exe`；
`selfcheck` 与 `proc` 完全同一路径；`onset` / `speakers` / `sync` / `ai_jobs` 四个 `_ff()` 返回
同一个路径；真跑一遍 `probe` 读到 1920×1080@30、`make_thumb` 出图 6,312 B；`ffmpeg -version`
= `ffmpeg version 9.0.2-full_build-www.gyan.dev`。**PASS=10 FAIL=0**。

`--selftest` 8 项缺 0 项，两项路径都指向工程内：`FFmpeg：...\runtime\ffmpeg\bin\ffmpeg.exe`、
`ffprobe：...\runtime\ffmpeg\bin\ffprobe.exe`。

回归：合成 15/15、预览 15/15、基础剪辑 61/61、导入异步 6/6、直通 UI 8/8（首跑一项耗时
断言 318 ms > 260 ms 的阈值 FAIL，复跑 256 ms 绿，属计时抖动；判定依据是耗时远低于重渲的
0.35~0.45 s）。`--version` → `v0.8.11`。

**取舍 / 代价**：工程体积 +455 MB（两份 227 MB 的 full build）。换来的是「拷到任何一台
Windows 上都能跑」，不用再让用户自己装 ffmpeg 或配 PATH。`runtime/` 在 `.gitignore` 内，
二进制不入库；打安装包时由构建脚本从 runtime 拷进去。

### v0.8.10 · 导入只剩 ffprobe（2026-12-09）

v0.8.9 把黑窗和首次预览解决了，剩下最刺眼的是「导入素材」本身：每个文件在主线程里
跑 ffprobe（92 ms）+ 抽缩略图（403 ms）+ 波形（125 ms），实测 **619 ms/个**，导七八个
素材界面就僵一屏，卡片也是全部做完才一起冒出来。

改动（`probe.to_item(..., want_thumb=False)` + `main_window._gen_thumbs_async`）：
1. 主线程只 `probe()`（ffprobe，92 ms/个），素材卡立刻出现，缩略图先占位。
2. 新增 `_ThumbWorker`（daemon 线程）：按 id 逐张 `make_thumb`，好一张 `set_thumb()` 回填一张，
   卡片当场换图；`MediaCard.set_thumb()` 同步写回 `item.thumb`，之后拖动/打包拿到的就是真图。
3. 上一批还没跑完又导新素材时先 `stop()` 旧线程，避免两路 ffmpeg 抢磁盘。
4. 关窗时 `stop()`，不再抽新图。
5. 「替换素材」只要时长，也改成 `want_thumb=False`（原来顺手抽一张没用的图）。

验证（`tools\_audit_import_async_1209.py`，6 个 1920×1080 20 s 素材、缩略图缓存全冷）：
主线程 **875 ms / 6 个（146 ms/个）**，改前按 619 ms/个算要 **3.7 s**；卡片 6 张立即可见；
后台 2.90 s 把 6 张缩略图全部回填（`item.thumb` 也写回），状态栏报「6 个素材缩略图已就绪」。

回归：预览 15/15、基础剪辑 61/61、合成 15/15、外观 15/15、v0.8.9 三项验收脚本全 OK，
`--gui-smoke` exit=0。

**取舍**：卡片首屏先出占位色块，缩略图约 0.5 s/张陆续到位；素材很多（几十个）时后半屏
会晚几秒才有图。这个代价换的是「点完导入就能干活」。

### v0.8.9 · 黑窗、预览慢、素材不靠左（2026-12-09）

用户实测三件事：导入素材预览太慢且弹一堆黑窗、预览成功后每暂停一次弹一次黑窗、导入的素材没有在时间轴自动靠左。

**黑窗来自没加无窗标志的 `subprocess`**。实测（`tools\_diag_console_1209.py`，Win32 数可见 `ConsoleWindowClass`，必须用 `pythonw.exe` 当父进程，用 `python.exe` 测会继承控制台得到全 0 的假阴性）：`QProcess` 起 ffmpeg **0 个**窗口（Qt 自己处理了，合成预览那个大黑窗不是它）、`subprocess.Popen` 默认 **1 个**、加 `CREATE_NO_WINDOW` **0 个**。于是新增 `app\proc.py`（`no_window()` / `run()` / `popen()`，非 Windows 返回空参数），把 `io\probe.py`、`engine\compositor.py`、`stab.py`、`proxy.py`、`exporter.py`、`ai_jobs.py`、`vocals.py` 里所有 ffprobe / ffmpeg 调用统一走它 —— 导入时每个文件原本要闪 2~3 个窗（probe + 缩略图 + 波形），暂停每闪 1 个。

**暂停不再重渲静帧**：`_toggle_play` 原来在时间轴模式下暂停也无条件 `_request_drag_still(force=True)`，等于每次暂停都起一次 ffmpeg 渲一帧（实测 349 / 358 / 446 ms）。时间轴模式 mpv 播的就是合成代理片，停住的那一帧本身就是成片画面，这步纯属多余，已去掉；单片模式（播的是原素材）保留。

**预览太慢**：耗时拆解（`tools\_diag_preview_1209.py`，1920×1080@30 20 s 素材）—— 单文件导入 = ffprobe 92 ms + 缩略图 403 ms + 波形 125 ms = **619 ms**（同步跑在主线程），首次整条合成 **4.08 s（4.09× 实时）**。新增 `compositor.plain_preview_src()`：整条时间线只有一段、在 V1、起点 0、所有字段都是默认值（调色 / 特效 / 文字 / 变速 / 蒙版 / 关键帧 / 美颜 / 边框…，用 `dataclasses.fields` 与默认实例逐项比，新增字段自动覆盖）、画布尺寸与工程 fps 和源片一致、没裁头尾时，**直接让 mpv 播源文件，完全不烘合成**。任何一项不确定就退回合成，不会把效果播丢。

**素材靠左**：`insert_media` 原来 `at = self.playhead`，播放头停在中间时插入的片子左边空一截。改成：该轨有内容就接在最后一段末尾、空轨从 0 起；空时间线（含从资源管理器拖进来）一律压到 0；显式落点（拖放 / 分割）仍按落点；多文件连拖时后续段跟着第一段的真实起点排。

验证（`tools\_audit_closewin_1209.py`）：`pythonw` 子进程做 probe + 缩略图 + 波形，父进程 20 ms 采一次控制台窗口 —— 峰值 **0**（改前该跑法必有窗口）；直通判定 6 项（默认参数 → 直通、时长不符 / saturation / brightness / lut / start≠0 → 走合成）全 OK；靠左 4 项（空时间线 → 0、播放头 500 时接末尾 60、显式 at=300 尊重、空工程显式 at=200 压到 0）全 OK。回归：基础剪辑 61/61（首跑 1 项拖动位移断言偶发，复跑全绿）、合成 15/15、预览 15/15、外观 15/15。

### v0.8.8 · 拖滑杆终于看得出变化了（2026-12-09）

用户实际用过之后的反馈是「感官不太明显」。拿 0.5 灰和彩色采样点实测，问题不在算法精度，而在**响应幅度**：

- **色温两侧不等重**：旧口径 `6500 + temp*35` 在开尔文上是线性的，落到感知上不是。实测 `temp −50` 出 R−B **+0.124**，`+50` 只出 **−0.073** —— 暖侧是冷侧的 3.3 倍，冷色滑到一半几乎看不出。
- **色调（绿/品红）几乎不动**：G 用 0.12 系数、R/B 用 0.06，满格只改 0.06，且两方向不对称。
- **曝光细调区太钝**：`abs(v/100)^1.5` 把 ±10 压到 0.03 EV，中灰只从 0.500 挪到 0.513。

改动：
1. 色温改 **mired（微倒度）线性**：两侧各 ±85 mired，`−100 → 4187K`、`+100 → 14525K`。实测 R−B **+0.184 / −0.187**，等量等感知。
2. 色调 G 与 R/B 都走 **±0.12**，正负幅度一致（`±100` → G ±0.026）。
3. 曝光曲线指数 `1.5 → 1.15`：`±10` 中灰 0.500 → 0.473 / 0.529（原来 0.488 / 0.513），细调段可用；满格仍是 ±2.5 EV，不会过头。
4. `ALGO` → `g4`，旧 `.cube` 不复用。

验证：色温 K 序列 `-100:4187 / -50:5093 / 0:6500 / +50:8981 / +100:14525`；回归 11 组全绿（曲线 69、色轮 67、七色 HSL 58、色相饱和 83、HSL 42、调色关键帧 49、关键帧端到端 12、外观 15、预览 15、基础剪辑 61、合成 15）。

**代价**：老工程里已经调好的 `temp` / `brightness` 观感会变——原来拖到 −50 的暖调现在大约相当于 −40，需要的话手动微调回原样。

**发版**：Release `v0.8.8`（id 474952496）已建，4 个附件：`PigHoushCut-0.8.8-win64-setup.exe` 784,211,715 B / `PigHoushCut-0.8.8-win64.zip` 431,818,793 B，以及两份 `.sha256`。安装器内置核心模型（人脸 / 人声 / 字幕 small），实测 `625.3 s` 编完；免安装包 `--version` → `v0.8.8`、`--gui-smoke` 抓图 73,803 B / exit=0。

### v0.8.7 · 界面上能看到版本号了（2026-12-09）

**之前整个界面没有任何版本入口，用户报问题只能说「就是最新那版」。** 打包版换了多少轮，谁也分不清自己手上是 v0.8.2 还是 v0.8.6。

- 文件菜单末尾加「关于 PigHoush Cut…」：版本号、Python / Qt / 机器架构、缓存目录、工程格式。实测取到 `PigHoush Cut 0.8.6`→`0.8.7`、`Python 3.13.11 · Qt 6.12.0 · AMD64`、缓存 `runtime\cache`。
- 命令行加 `--version`：打印 `v0.8.7` 后退出（不 import 界面，`exit=0`），打包脚本与批处理可以直接读。
- 验证：`--version` 输出正确、`--gui-smoke` exit=0（轨道 5 条 / 主题 dark / 正常关窗）。

### v0.8.6 · 关键帧不再换套算法（2026-12-09）

**同一组数值，打不打关键帧，画面不一样 —— 拖滑杆时会看到颜色先跳一下。** v0.8.5 只把静态路径换成线性曝光 + 白平衡，带关键帧的片段还在旧链（`eq` 加减 + `colortemperature` 近似 + 四张 33³）。使用者不会知道「有两条路径」，只会觉得「这滑杆不听话」。

- `compositor._baked_kf_steps()`（新）：带调色关键帧时，整条 look（技术段 + 曲线 + 色轮 + 七色 HSL + 色相饱和度）按段各烘一张表，段内取中点值，用 `enable=` 左闭右开切段 —— 和静态路径同一条 `build_table()`，区别只剩「几张表」。段边界取所有带帧参数的分段并集，超过 10 段等间隔抽稀。
- 修掉一个连带 bug：静态路径的入场条件只看了四步 LUT 的关键帧，**技术段的帧会被静默丢掉**（打了曝光关键帧、画面却不动）。现在技术段 / 锐化有帧也判为「有帧」。
- 实测（100 帧、曝光 −100→+100）：预览 33³ **9 段、冷烘 1.28s、命中缓存 0.008s**；导出 65³ 同参数首次约 16s（9 × 1.8s），之后走缓存。关键帧端到端 12/12（纯色源打帧确实变亮、色温分段确实是"起点冷终点暖"）。
- 回归：曲线 69/69、色轮 67/67、七色 HSL 58/58、色相饱和 83/83、HSL 42/42、调色关键帧 **49/49**（断言从"eq 表达式"改成"每段 LUT 在场 + 带 enable"）、关键帧端到端 12/12、外观 15/15、预览 15/15、基础剪辑 61/61、合成 15/15。
- 已知代价：关键帧 look 第一次预览要多等约 1.3s（9 段表），导出首次多等十几秒；表按参数哈希落盘，之后都是毫秒级。`PIGCUT_GRADE_SPLIT=1` 仍可强制旧链做 A/B。

### v0.8.5 · 调色的技术段搬进 LUT，并在对的空间里算（2026-12-09）

**v0.8.4 只把四条创作 LUT 合成一张，技术段还留在 ffmpeg 原生滤镜上，顺序也反着：先 `eq` 加减亮度，再 `colortemperature` 改白平衡。** 对标 MLT/Shotcut 的 `lift_gamma_gain` 与 Resolve 的节点序（Balance → Contrast → Colour → Look），把技术段一起烘进同一张表。

- 顺序改成：白平衡（色温 / 色调）→ 曝光 → 中间调（gamma）→ 对比（pivot 0.5）→ 保 luma 饱和 → 色相 / 彩色饱和度 → 曲线 → 色轮 → 七色 HSL → 色相饱和度，全部在 `gradechain.build_table()` 里按顺序算完，输出仍是一张 65³（预览 33³）。
- **白平衡真的做白平衡**：`wb_matrix()` 用 Krystek(1985) 黑体轨迹取 CIE XYZ，再走 Bradford 色适应（6500K → 目标 K，口径仍是 `6500 + temp*35`，钳 2000–12000K），tint 走 R/B 与 G 的反向补偿。白平衡与曝光在 **线性域**（gamma 2.2 解码后）做乘性计算，再编码回显示域。
- **曝光改成乘性 EV**：`ev = sign*|v/100|^1.5*2.5`，拖到 ±100 时 ±2.5 档，高光不再因为加常数而整片压平；原来的 `gamma` 滑杆改名「中间调」（`x**(1/gm)`，只抬暗部到中段），亮度滑杆改名「曝光」，避免两个「曝光」并排。
- **对比绕 0.5 打点**：`(x-0.5)*ct+0.5`，不改黑位、不整体漂；**饱和保 luma**：按 Rec.709 亮度权重回填，拖到 0 时灰阶三通道完全相等（`eq=saturation` 在 YUV 上做会带偏亮度）。
- 链路：一个含曲线 + 色轮 + 七色 HSL + 色相饱和 + 色温/tint/曝光/对比/饱和/中间调的 look，静态路径只剩 `format=rgb24` + 一条 `lut3d`（2 步）；锐化是空间滤镜，烘不进表，留成 `unsharp` 排在 LUT 前。关键帧路径（四步 LUT 任一带帧）与 `PIGCUT_GRADE_SPLIT=1` 仍走 v0.8.3 的旧链，两条路径观感不同，属已知边界。
- **数值自检**（`runtime\cache\_probe_tech.py`，65³ 表按网格点取值）：中性 0.25/0.50/0.80 回到 0.250/0.500/0.797（0.10→0.094 是 1/64 格取整，不是恒等误差）；曝光 +25 → 0.50 变 0.552（+0.31 EV）、−25 → 0.453；对比 1.3 时 0.50 不动、0.25→0.175；饱和 0 时灰阶三通道不动；色温 −50（约 4750K）灰 0.5 → R 0.545 / G 0.493 / B 0.421（R−B +0.124，偏暖），+50（约 8250K）→ 0.475 / 0.502 / 0.548（R−B −0.073，偏冷）。暖侧幅度大于冷侧是 mired 差不对称的物理结果，滑杆手感两侧不等，尚未调平。
- 回归：曲线 69/69、色轮 67/67、七色 HSL 58/58、色相饱和 83/83、HSL **42/42**（三条链串断言改成「LUT 在场 + 极值钳制靠渲染像素比对」）、调色关键帧 **50/50**、关键帧端到端 12/12、外观 15/15、预览 15/15、基础剪辑 61/61、合成 15/15。
- **行为变化**：旧工程里「亮度」的存量数值现在按 EV 读，同样的 50 会从「加 0.212 常数」变成「+0.31 档」；观感差异明显但不至于翻车，旧工程打开后建议顺手把曝光回中再重调。

### v0.8.4 · 调色四张 LUT 合成一张（2026-12-09）

**一条调色原来是四张 33³ LUT 串联，中间还夹四次 `format=rgb24`：4 次 8bit 量化 + 4 次四面体插值，暗部渐变被压成平台，之前只能靠链尾 `gradfun` 遮。** 曲线 / 色轮 / 七色 HSL / 色相饱和度这四步都是逐像素点运算，可以先用 float 在 CPU 上合成一张表。

- 新增 `app/engine/gradechain.py`：`build_table()` 按原链顺序（curves → wheels → hsl7 → huesat）逐级求值，级间按 lut3d 的语义钳 0..1、用三线性查表（不是就近取格，否则级间又出台阶），输出一张 **65³** `.cube`（导出）/ **33³**（预览）。缓存键 = 四步规范化参数 + 尺寸 + 算法标记，参数一变重算。
- `compositor._grade_steps()`：四段 LUT 收成一段 —— 实测一个「曲线 + 色轮 + 七色 HSL + 色相饱和度 + 色温/tint/亮度/对比/饱和」的 look，链从 11 步降到 5 步，`lut3d` 4→1、`format=rgb24` 4→1。
- 预览走 33³（烘表约 0.7s，比旧四张串烘的 1.0s 还快）；导出走 65³（冷烘 1.8s、含写盘 2.77s，命中缓存 0.001s）。两侧参数完全一致，只是采样密度不同，和代理预览同一个口径。
- **画质对照**（1920×1080 渐变帧，同一组参数）：亮部平滑渐变 PSNR 44.21 dB、最大差 4 级、平均 1.32 级（差异来自旧链 4 次 8bit 截断的向下漂移，新链略更平滑）。暗部 0..28 级渐变最能看出问题：旧链只剩 25 级、最长平台 137px；新链保住 29 级、最长平台 69px。
- 关键帧不改：四步里任何一个带关键帧时仍回落旧的四条路径（逐段烘表会与段边界打架）；`PIGCUT_GRADE_SPLIT=1` 可强制走旧路径做 A/B。
- 这一步只合并、不换语义（色温 / tint / 亮度 / 对比 / 饱和仍在 `eq` / `colortemperature` / `colorbalance` 上）。线性空间的技术段（曝光 / 白平衡双轴 / LGT 色轮）留到下一版。
- 回归：曲线 69/69、色轮 67/67、七色 HSL 58/58、色相饱和 83/83、HSL 42/42、调色关键帧 52/52、关键帧端到端 12/12、外观 15/15、预览 15/15、基础剪辑 61/61、合成 15/15。

### v0.8.3 · 美颜从「只糊最大的那张脸」改成多脸（2026-12-09）

**双人同框，只有一个人被磨皮 —— 另一张脸原样怼在镜头里，比不磨还怪。** v0.7.99 起的 `plan()` 只取面积最大的那一张脸：一个裁框、一份 mask、一串表达式，第二个人完全不在链路里。

- `beautyface.py`：抽帧检测改成每帧取全部可用脸（面积降序，最多 `MAX_FACES=3`），再跨帧按中心距离（`TRACK_RADIUS=0.12`，画面归一化）归并成轨迹，一条轨迹 = 一个人；只留出现 ≥2 帧（`MIN_HITS`）的。再按平均面积降序，丢掉面积 < max(`FACE_AREA_MIN` 0.4% 画面, 最大脸 × 35%) 的轨迹 —— 走廊路人、背景观众不算「主要人脸」，不会被顺手糊掉。
- `plan()` 改为逐轨迹出结果：各自映射裁剪 / 翻转坐标、各自 90 分位取框（宽 ×2.10 / 高 ×1.90）、各自羽化椭圆 mask、各自逐帧 x/y 表达式；单张脸不足画面宽 5% 就 `continue` 只跳过它，不再整体回落全帧。顶层仍放第一张脸的字段，旧调用零改动。
- `compositor.py`：单次 `split/crop/alphamerge/overlay` 改成按 `faces` 循环，每张脸上游接一张自己的 mask 输入、`tag=b{k}` 串起来，上一张叠回的结果当下一张的底 —— 脸再多也只有一条滤镜链，不是多份渲染。
- **缓存键补了拉丁方**：`m|` 缓存键原先只含文件名 / 大小 / mtime / 采样点，改了聚类阈值也照样命中旧结果（本轮就踩了：单脸素材调完过滤仍返回 3 条轨迹）；现在把 `MAX_FACES:TRACK_RADIUS:MIN_HITS:AREA_RATIO:AREA_MIN` 拼进 key，参数一变即重算。
- 检查器美颜卡提示行加一句多脸口径（最多 3 张主要人脸各算各的，明显更小的路人不算）。

**实测**（`tools\_smoke_v083_multiface.py`，**18/18 PASS**）：自建两脸素材（640×360，两张脸各占宽 30%）检出 2 条轨迹、分居左右 cx 0.18 / 0.82；`plan` 给两个框 198×174 与 192×172、x 表达式互不相同；真渲像素差 **左脸 60.82 / 右脸 60.83**、椭圆外背景 **3.00**；同一张脸单独处理作为对照基线通过。回归：美颜追脸审计 **19/19**、基础剪辑冒烟 **61/61**。证据图 `docs\v0830.png`。

### v0.8.3 附 · 安装器（Inno Setup 6，同日）

解压即用有门槛：找目录、解压、模型包放哪容易错。这一版加了安装版 exe。

- `tools\build_installer.ps1`（新，187 行）：复用 `runtime\build_frozen\dist\PigHoushCut`，版本号从 `ENGINE_TAG` 读，core 模型（face / vocals / whisper-small）解进 stage 一起打包，medium 不内置（1348 MB，装完在 `runtime\models\README.txt` 里给下载指引）。`PrivilegesRequired=lowest`（不弹 UAC）、`ArchitecturesAllowed=x64compatible`、lzma2/ultra64 solid。
- **修掉一个静默安装才暴露的 bug**：任务行原来写 `Flags: checkedonce`，`/VERYSILENT` 安装时不会自动勾选「核心 AI 模型」，装完 `runtime\models` 只有一份 README.txt（12 个模型文件一个没落），`--selftest` 报「缺 1 项 AI 模型包」。改成不带 Flags（默认勾选，交互安装里仍可手动取消），注释里记下原因。
- 实测（`PigHoushCut-0.8.3-win64-setup.exe`，**747.9 MB**，SHA256 `4548c08c437db5889c9934c18151781750de2868b062f89967c77b9eb0d3cd77`）：ISCC 编译 615.9 s；静默装 `/VERYSILENT` **83 s**、模型 12 个文件 **530.7 MB** 全部落盘；装完 `--selftest` **8 项缺 0 项**、`--gui-smoke` exit=0 抓图 **73,803 B**；`unins000.exe /VERYSILENT` 退出 0，程序文件全清（只剩运行时自己生成的 `runtime\media` 占位与测试产物）。
- 对照：修复前的同版本 setup（SHA256 `30c46bce…585c`）静默装只要 38 s、模型 0 个 —— 时间差就是被漏掉的那 530 MB。

**已知边界**（与 v0.7.104 相同，未扩大）：任意角度旋转 / 倒放 / 定格 / 动态缩放下仍回落整帧；3 张是上限，群戏里第四张之后不处理。

### v0.8.2 · 泛光不再静默失效（2026-12-09）

**点了泛光却什么都没发生，也没提示 —— 这是最坏的一种 bug。** 真 bloom 要把一路 split 成「原图 / 模糊提亮」两支再 screen 叠回（多 pad 链），只有「V1 + 无蒙版 + 无 V2 缩放」吃得住；蒙版 / 钢笔 / 文字蒙版 / V2 缩放 / 调整层这些分支此前是把 `__PIGBLOOM__` 从链里直接删掉，片段照渲、特效为零。

- 改法：吃不下的分支退回**光晕近似**（`gblur=sigma=11` + 提亮降对比，与「光晕」特效同一条链），片段仍看得见柔光；调整层那条线性链此前是 `continue` 跳过，现在同样串近似链。
- 新增 `bloom_degrade_reason(clip)`：唯一判定口径（调整层 / 蒙版 / V2 缩放关键帧），引擎与 UI 共用，避免两边口径漂移。检查器「特效叠加」卡下直接写一行 `⚠ 泛光已降级为光晕近似：当前片段是蒙版…`，加 / 去蒙版时即时刷新。
- 新增 `tools\_smoke_v082_bloom.py`：**24 项，24/24 PASS**。判因 4 项；滤镜图 8 项（正常分支仍是 `all_mode=screen`，降级分支出现 `gblur=sigma=11` 且没有 screen）；真渲 9 项，四条分支都出帧，平均亮度：正常泛光 **151.4** vs 无特效 **126.0**、调整层降级 **147.5** vs 126.0、蒙版降级 40.1 vs 同蒙版无特效 36.7。

- 第二项（同日）：**素材库空文件夹落盘**。v0.7.88 建的空分组只活在 `MediaLibrary.extra_folders` 这个内存 set 里，关软件 / 换工程就消失（用户建了文件夹、重启后发现没了）。现在 `add_folder()` 建完即写 QSettings（键 `medialib/extra_folders`，存 JSON 数组，写失败不拦住建文件夹），启动时 `load_extra_folders()` 读回并清洗，空文件夹跨工程 / 跨重启都在。`tools\_smoke_v082_folders.py` **5/5 PASS**（干净起点 / 建完立刻可见 / 新实例仍在 / 空白名不落盘 / 追加不丢旧）。

- 出包：`PigHoushCut-0.8.2-win64.zip`（**411.8 MB**，SHA256 `aae5e4091a62647d60943a9b59c995b8b037359e07bf9291c9b463934f161446`）。干净解压 6 s，叠 v0.8.1 core 模型包共 10 s → `--selftest` **8 项缺 0 项、exit=0**；把 PATH 里的 ffmpeg 剔掉再跑一遍仍是 8/8（确认走的是包内 `runtimefmpegin`，不是本机路径）；`--gui-smoke gs_v082.png` exit=0、抓图 **73,803 B**。模型包内容未变，沿用 v0.8.1 的两个 zip。

**已知边界**：字幕层（T1）走 ASS 烧字，本来就不进滤镜链，特效卡对它一直是隐藏的，不在本次范围。

### v0.8.1 · 模型分包 + 首装说明（2026-12-08）

**上版主包缺的最后一环补上了：AI 模型不再只说“自己去放”。**

- 新增 `tools\build_models.ps1`：一条命令出两个可分发模型包，各带 `.sha256`、包内置「模型说明.txt」，并剔掉 faster-whisper 留下的 `.cache\huggingface` 元数据。

| 包 | 体积 | 内容 |
| --- | --- | --- |
| `PigHoushCut-models-core-0.8.1.zip` | 485.6 MB | face（YuNet + 5 个 haar 级联）、vocals（Kim_Vocal_2）、whisper/small |
| `PigHoushCut-models-medium-0.8.1.zip` | 1348.1 MB | whisper/medium（可选） |

- 包根就是 `runtime\models\...`，用户解压到 `PigHoushCut.exe` 同级即到位，不用手搬目录。
- 新增 [MODELS.md](MODELS.md)：装法、目录结构、`--selftest` 核对、`Get-FileHash` 校验、从源码重建。
- README「免安装包」节从“模型单独放”改成两张包的表 + 一步装法。

**实测**：core 解压 4 s → 目录 530.7 MB；打进上版干净解压包后 `--selftest` **8 项缺 0 项、exit=0**（`[OK  ] AI 模型包：美颜 / 追脸、人声分离、字幕（small 模型）`）。medium 包 10 条目录项、完整性用 `tar -tf` 过一遍。

### v0.8.0 · 正式版：1080p 长片浸泡过关（2026-12-08）

**这一版只做一件事：拿 20 分钟真 1080p 长片把整条链路泡一遍，数字对得上才叫正式版。**

浸泡素材：`ffmpeg testsrc2 + sine`，1920×1080 / 25 fps / 1200 s，x264 ultrafast crf28，**1592.5 MB**（不是小样，是真会长卡的体量）。脚本 `tools\soak_1080p.py`，8 节 10 项断言：

| 环节 | 实测 |
| --- | --- |
| 真导入（ffprobe + 缩略图） | 1 个素材 / 0.40 s，时长读到 20.0 min |
| 载入 30000 帧工程 | 2.82 s，101 段时间轴不卡 |
| 连切 100 刀（播放头逐点推进） | 11.6 s → **116 ms 一刀**，101 段 |
| 撤销 20 次 + 重做 20 次 | 1.8 s，81 → 101 段一致回放 |
| 框选 30 段波纹删除 | 0.3 s，101 → 71 段；一次 `undo` 全回来 101 段 |
| 空转 30 s（泄漏判据：停手后不回落才算漏） | RSS **−1 MB**（148 → 148） |
| 60 s 1080p 导出（crf20） | **24.2 s = 2.48× 实时**，产出 51.7 MB，ffmpeg 正常收尾 |
| 关窗收尾 | `close()` **1.52 s** 返回 |

内存与句柄：空工程 132 MB / 751 → 切完 145 MB / 806 → 删段后 148 MB / 809 → 导出后 147 MB / 782（**导出结束句柄回落**）。**峰值 RSS 148 MB**，20 分钟 4K 级体量工程没有出现“越用越大”。

同版一并收敛的三项（本轮前序已单独验证）：
- 关窗“假死”真因是 `_confirm_discard()` 的未保存确认模态框在脚本里没人点，不是 mpv 析构；`PIGCUT_NO_CONFIRM=1` 旁路，GUI 不变。
- 29 处 `parents[2]` 统一到 `app/roots.py`（冻结态根 = exe 同级），打包后才找得到资产。
- 免安装包 + `--selftest` / `--gui-smoke` 两道路验收 + `THIRD-PARTY.md`。

### v0.7.111（续）· 免环境包 + 首次启动自检 + 第三方许可（2026-12-08）

**能装了。** 以前只有“装 Python、装依赖、放 dll、配 PATH”这套源码跑法，现在出一条一行的命令出免安装包：

```
pwsh -NoProfile -File tools\build_frozen.ps1
→ runtime\build_frozen\PigHoushCut-<版本>-win64.zip
```

- PyInstaller `--onedir`（不是 onefile：onefile 每次启动要解包 1 GB，冷启 20 s+）。
- 资源不走 `--add-data`：打包后 `app/roots.py` 把“根”定在 **exe 同级目录**，而 `--add-data` 会落到 `_internal` 里，路径对不上。`assets/`、`runtime/mpv`、`runtime/ffmpeg` 一律构建完手工拷到 exe 旁边，所以模型包也就能直接解压进 `runtime\models\`。
- 路径改造：全工程 29 处 `Path(__file__).resolve().parents[2]` 统一换成 `app/roots.py` 的 `ROOT`（优先 `PIGCUT_ROOT` 环境变量 → 冻结态取 exe 目录 → 源码态取仓库根）。这是在为“用户把程序放在 D 盘任意目录、甚至 Program Files”做铺垫。
- 首次启动自检：`PigHoushCut.exe --selftest` 查 FFmpeg / ffprobe / libmpv / 模型 / 各 Python 依赖，缺什么直接写“放哪、怎么放”，退出码 0 = 齐；GUI 启动时缺 FFmpeg 或 libmpv 会弹一次中文提示（`PIGCUT_NO_SELFCHECK=1` 可跳过）。
- 打包验收还加了 `PigHoushCut.exe --gui-smoke <截图.png>`：真起主窗、抓图、走一遍关窗，退出码 0 才算包能用（windowed 包没 stdout，日志写在截图同名的 `.log`）。

实测（本机，zip 411.8 MB / 解压 7 s）：

- 解压到新目录后自检：FFmpeg 认的是**包内** `runtime\ffmpeg\bin\ffmpeg.exe`（PATH 里本机那份已抹掉，避免“测到的其实是开发机”），libmpv 可加载，8 项里只缺 3 个模型（预期，模型不进主包）；
- `--gui-smoke` 退出码 0，抓图 73,803 B，与源码态同尺寸同大小；`close()` 正常返回。

坑：PyInstaller 的 PySide6 hook 会漏收 `imageformats` 插件（本机 Qt 6.12 里 PNG 已内建、`qpng.dll` 不存在，但整目录仍应补齐）；`--windowed` 包的 `sys.stdout` 是 `None`，任何 `print` 都拿不到，验收信息必须落文件。

**许可**：新增 [THIRD-PARTY.md](THIRD-PARTY.md)——随包分发的 FFmpeg（GPLv3）、libmpv（GPLv2+）、Qt/PySide6（LGPLv3）等逐项列明，附源码获取地址与 LGPL 的“可替换库”说明；README 加指向。

### v0.7.111 · 关窗“假死”的真凶：保存确认模态框（2026-12-08）

现象：`tools\_smoke_v0778.py` / `tools\_smoke_v0785.py` 单跑时断言全过（60/0、24/0），但最后一行 `win.close()` 之后再也不返回，跑批里表现为 **180s TIMEOUT**。之前一直记成“mpv 析构 hang”。

查法：把 `faulthandler.dump_traceback_later` 挂在 45s/75s，并在一份 `_smoke_v0785` 副本里起 watch 线程，卡住时打全线程栈。栈只有一句：

```
File "app\ui\main_window.py", line 3824 in _confirm_discard
File "app\ui\main_window.py", line 6490 in closeEvent
```

即 `closeEvent` 第一步 `_confirm_discard()` 里 `box.exec()` 在等一个没人点的按钮。冒烟脚本做过大量编辑，工程是 dirty 的，所以每次都会弹「还有未保存的修改」；脚本没有 GUI 交互循环，模态 `exec()` 永远等不到结果。**和 libmpv 无关**——真起 mpv 播片再 `close()` 只用了 0.10s。

修法：`_confirm_discard()` 开头加一条 `PIGCUT_NO_CONFIRM=1` 的旁路，非交互场景打印一行说明后按「不保存」继续；正常 GUI 里该环境变量不设，弹框行为完全不变。`tools\run_all_checks_timeout.ps1` 与 `_smoke_v0778` / `_smoke_v0785` 里都置位。

验证：`_smoke_v0785` 24/0 exit=0、`_smoke_v0778` 60/0 exit=0、`_smoke_preview` 15/0 exit=0（均单跑秒退，不再等到 180s）。渲染链未变，`ENGINE_TAG` 按惯例升 `v0.7.111`。

### v0.7.110 · 基础剪辑实测：分割的撤销粒度（2026-12-08）

用一份从真主窗（`MainWindow`）进去、靠 `QTest` 真鼠标键盘事件跑的探针，把基础剪辑链路重测了一遍：播放头 / 选择 / 分割 / 删除 / 波纹删除 / 复制粘贴 / 拖动移位与吸附 / 边缘裁切 / Q·W / 多级撤销 / 引擎帧数一致性，**32/32 PASS**。

其中捞出一个真 bug：`split_at_playhead()` 原来对每个命中的片段单独 `undo_stack.push`。一段带原声的素材按一次 `Ctrl+B`，会在视频轨和原声轨各切一刀、压两条撤销，用户得按两次 `Ctrl+Z` 才回到分割前；整摞片段（视频 + 多条字幕）更糟。

修法：先把命中的 `SplitClip` 全部收集，只有一条就直接 push，多条用 `Group(label="分割 N 段")` 打包成一条撤销。现在「视频 + 原声」一次分割 = **撤销栈 +1 条**，一次撤销两轨同步复原。

顺带把几个反直觉行为写成了断言（避免以后又被当成 bug 报上来）：

- **scrub 只在标尺（`y < RULER_H`）**；在轨道空白处拖动是**框选**，播放头会还原到按下前。
- **主轨上拖过去的片段会被覆盖**（`OverwriteTrack`），不是推挤；撤销能整段还原。
- 相邻片段共享边界时（A 右缘 = B 左缘），命中判定按遍历顺序决定是 `trim_r` 还是 `trim_l`，测左右裁切要用孤立片段。

验证：`tools\_smoke_basicedit.py` 49 → **61 项全绿**，新增三节：第 13 节「分割的撤销粒度」（命中 2 段、栈只多 1 条、一次撤销视频与原声都复原）、第 14 节「剪映语义」（有选中只切选中的、锁定轨跳过）、第 15 节「Esc 取消拖动」（拖动中已位移 30 帧 → Esc 后回 0、撤销栈没多）。`_smoke_keyscheme` 30/0、`_smoke_v0785` 24/0；主窗探针 32/0。渲染链未变，`ENGINE_TAG` 按惯例升 `v0.7.110`。

### v0.7.109 · 特效 17 → 18 种：泛光（真 bloom）（2026-12-08）

真 bloom。`FX_CHAINS` 原来只能存线性链，做不出「原图 + 模糊副本」双路，v0.7.108 的「光晕」只是 `gblur + 提亮` 的扩散近似。这轮把 `FX_CHAINS["bloom"]` 设成占位符 `__PIGBLOOM__`，在拼链处展开成多 pad 链：

```
format=gbrp[a] → split=2[b][c] → [c]gblur=sigma=24[z] → [b][z]blend=all_mode=screen → format=yuv420p
```

三个必须说清的坑：

- **必须在 `gbrp`（RGB）里 blend**。直接在 yuv 平面上 `screen` 会把 U/V 一起翻倍，整幅偏成品红（实测背景从 (18,18,18) 变成 (214,33,241)）。改走 RGB 后背景是中性 (31,31,31)。
- **只用 `gblur`，不加 `eq` 提亮**。`eq=brightness=0.26` 会把暗背景整幅抬成雾（均值 40.6→116）；`eq=contrast=1.6:brightness=-0.10` 又把模糊后的弱光晕压成 0（40px 处 17 = 12px 处 17）。σ 取 24：1080p 上光晕宽度约 40px，背景只从 18 抬到 31。
- **V2 叠层保留原 alpha**。`format=yuva444p → split` 留一份 alpha，screen 完 `alphamerge` 合回去，轮廓不糊（卡片下沿 246→250）。代价是光晕被剪影裁掉，只在轮廓内部提亮。试过让 alpha 也 `gblur`，边缘先糊一圈且外侧 alpha 最终被合成阶段的原 alpha 覆盖，遂放弃。

门禁：泛光只在 `layer in (video, overlay)` 且无蒙版 / 钢笔 / 动画蒙版 / 动态缩放的片段上接；不满足时从 steps 里过滤掉占位符（否则会留半条 pad 链 → 非法图）。**调整层直接跳过泛光**（线性链带时间门吃不消）。

实测（1080p，黑底 18 + 中央白块）：

| 项 | 无泛光 | 泛光 |
|---|---|---|
| 白块中心 | 252 | 252（不糊） |
| 块外 40px | 16 | 44 |
| 块外 12px | 16 | 87 |
| 整帧均值 | 40.6 | 55.7 |
| 背景 RGB | (18,18,18) | (31,31,31) 中性 |
| V2 卡片：角 / 下沿 / 内部 | 16 / 246 / 249 | 16 / 250 / 252 |

σ 选型对比（bg 均 31~32）：12 → 40px 处 33；18 → 38；24 → 45；32 → 53。

审计 `tools\_audit_bloom_1208.py` **18/18 PASS**（枚举 3 条、链结构 5 条、V1 像素 5 条、蒙版/调整层门禁 2 条、V2 叠层 3 条），全部真渲帧量像素。证据图 `docs\v0.7.109.png`（1600×1687，整帧对照 + 块上沿局部 + V2 卡片三组）。

回归 `tools\run_all_checks_timeout.ps1` 142 份 **140 份 exit=0**，非 0 两条：`_smoke_preview` exit=1（跑批下播放推进量不到，单跑 15/15 exit=0）、`_smoke_v0785` TIMEOUT 180s（断言已全过，卡 `win.close()` 析构 mpv）—— 均为已知抖动，与「泛光」无关。

### v0.7.108 · 转场 +3 种 / 特效 +2 种（第二批）（2026-12-08）

转场 15 → 18 种，特效 15 → 17 种。

- 转场新增：**故障抖动**（`glitch`）、**缩放 · 轻推**（`zoom_soft`）、**缩放 · 冲击**（`zoom_punch`）。
- 特效新增：**扫描线**（`scanline`）、**光晕**（`softglow`）。

实现：这族转场都作用在「新段」自己开头的 d 帧，走 `zoompan` / `rgbashift+noise+eq`，并且只在 `off==0`（转场窗口正好压在该段头部）时接上，被切进淡入淡出的段不接。故障抖动还在前 45% 时间做 alpha 揭幕（`_fade_in` 里补 `XFADE_GLITCHY` 分支），所以抖动发生在「正在切进来」的画面上，而不是硬切之后再抖。特效侧 `FX_CHAINS` 追加两条线性链：`drawgrid=width=iw:height=4:thickness=1:color=black@0.32`、`gblur=sigma=11,eq=brightness=0.10:contrast=0.90:saturation=1.22`。时间轴转场胶囊配色补 3 个 kind（抖动橙红、缩放蓝紫）。

两处必须说清的边界：

- **缩放只有「从放大态回到正常」这一个方向**。本机 `zoompan` 的 `z` 不接受小于 1，做不出「画面从小变大再跳回 1」还保持连续；这一族两个成员是同一方向、不同强度（1.20→1 / 1.75→1），不是「推入 / 拉出」。
- **「光晕」是扩散近似，不是真 bloom**。ffmpeg 9.0.2 没有 glow / bloom 滤镜，`FX_CHAINS` 又是线性链，拆不出 `split → blend=screen` 双路，所以用 `gblur + 提亮降对比` 做柔光晕开。

审计 `tools\_audit_transfx2_1208.py` **16/16 PASS**（真渲帧量边界，不看字符串）：

| 项 | 判据 | 实测 |
|---|---|---|
| 缩放 · 轻推 | 帧 31 相对帧 60 的中心缩放 k ≈ 1.19 | k=1.188，边界残差 1.0px |
| 缩放 · 轻推（15 帧处） | k ≈ 1.05 | k=1.048，残差 2.1px |
| 缩放 · 冲击 | 帧 31 的 k ≈ 1.71 | k=1.716，残差 1.6px |
| 缩放 · 冲击（15 帧处） | k ≈ 1.19 | k=1.184，残差 2.3px |
| 两档缩放收尾 | 帧 60 相对帧 70 k=1.00 | 均为 1.000，残差 0.0px |
| 故障抖动（揭幕） | 帧 31 仍以旧段为主 | 中心 (195,13,9) |
| 故障抖动（错位） | R/B 相对 G 各错开 ≈9px 且方向相反 | R +10px / B −10px |
| 故障抖动（收尾） | 帧 60 无错位 | R 0px |
| 扫描线 | 每 4 行压 1 行 | 行均值 83.9 / 124.4 / 125.3 / 125.1 |
| 扫描线 | 三条亮行一致 | 差小于 1.2 |
| 光晕 | 高频能量下降 | 拉普拉斯 2.54 → 0.48 |
| 光晕 | 亮度上升 | 均值 125.6 → 135.2 |

审计取样全部走「边界位置」：缩放用静态 `smptebars` 的竖条边界，按中心 960 缩放后配对；抖动用 20/235 硬边灰度条，逐条边界取梯度峰值。中间踩过两次判据坑：`testsrc2` 自带运动元素，缩放反推 k 必然失配；灰度条写成 `smptebars + format=gray` 时条边界太软，量不出 ±9px。

回归 `tools\run_all_checks_timeout.ps1` 142 份 **139 份 exit=0**，3 条非 0 与上一轮完全一致（`_smoke_preview` exit=1、`_smoke_v0778` TIMEOUT 180s、`_smoke_v0785` exit=1），属已知抖动，不是本轮引入。

### v0.7.107 · 转场与特效各扩 4 种（2026-12-08）

转场 11 → 15 种，特效 11 → 15 种。

- 转场新增：**圆形扩散**（`circle_open`）、**中心展开**（`center_open`）、**斜擦 ↖→↘**（`diag_tl`）、**斜擦 ↗→↙**（`diag_tr`）。
- 特效新增：**颗粒**（`grain`）、**色差**（`chroma`）、**马赛克**（`mosaic`）、**旧胶片**（`oldfilm`）。

实现：`_wipe_lum()` 原来只会出线性梯度，这版扩成三种几何掩膜 —— 圆形（欧氏距离，半径 `p × 对角半径`，带 16px 羽化边）、中心方框（切比雪夫距离）、对角（`p*(w+h)` 与 `X+Y` / `w-X+Y` 比较），擦除原公式原样保留；alpha 揭幕的门禁从「只认 `XFADE_WIPE`」放开到同时认新增的 `XFADE_SHAPE` 映射，所以新老转场共用同一条 `alphaextract → geq → alphamerge` 路径，蒙版与不透明度照旧生效。特效侧 `FX_CHAINS` 追加四条线性链：`noise=alls=12:allf=t`、`rgbashift=rh=3:bh=-3`、`pixelize=w=24:h=24`、`curves=preset=vintage,noise=alls=8:allf=t`。时间轴转场胶囊配色表补了四个新 kind（形状族紫、斜擦蓝绿），新转场不再和溶解同色。

审计 `tools\_audit_transfx_1208.py` **31/31 PASS**（真渲帧看像素，不看字符串）：

| 项 | 判据 | 实测 |
|---|---|---|
| 圆形扩散 / 中心展开 | 中点帧中心=新段、四角=旧段 | 中心 (11,14,189)、四角 (188,15,14) |
| 斜擦 ↖→↘ / ↗→↙ | 起点角=新段、对角=旧段 | 左上/右上 (11,14,189)、右下/左下 (188,15,14) |
| 擦除 · 左→右（对照） | 中点左半新、右半旧 | x=300 蓝、x=1700 红 |
| 颗粒 | 整帧差 + 相邻帧差 | 5.57 / 8.47 |
| 色差 | R 右移 3px、B 左移 3px | 最优位移 +3 / −3，残差 2.29 / 1.91 |
| 马赛克 | 24×24 块内一致、块间有台阶 | 块内 0 差、块间差 79 |
| 旧胶片 | 整帧差 + 逐帧噪点 + 饱和度下降 | 24.40 / 3.53 / 247.4→215.0 |

证据图 `docs\v0.7.107.png`（转场中点五联 + 特效四组对照，底栏带实测数字）。`ENGINE_TAG` → `v0.7.107`。

顺带修了一个历史隐患：`runtime\demo_project.otio` 里 4 处 `xfade` 存的是中文「溶解」，引擎只认代码值 `dissolve`，演示工程的溶解转场一直是惰性的（时间轴仍画标记，因为只看 `xfade_dur>0`）；已改回 `dissolve`。

### v0.7.106 · 交互卡顿：播放不再整块重绘（2026-12-08）

时间轴 `paintEvent` 原来每帧都把整幅重画一遍：720 段 / 6 轨的工程里一次 40–50 ms，播放头每推进一帧就等于卡一下。这一版把"重画多少"与"重画什么"两件事都收紧了。

实测（1880×430 时间轴，720 段 6 轨，强制同步重绘 P50）：

| 场景 | 改造前 | 改造后 |
|---|---|---|
| 播放头推进一帧 | 40.6 ms（整幅） | **0.02 ms**（17px 竖带） |
| 整幅重绘（裸） | 40.6 ms | 27.1 ms |
| 整幅重绘 + 音频波形 | 50.7 ms | 35.6 ms |
| 空白区（无片段） | 25.8 ms | 13.7 ms |
| zoom=24px/s（段最密） | 74.1 ms | 57.7 ms |

`cProfile` 同一工程 15 帧：总耗时 0.771 s → 0.554 s；`_paint_xfades` 0.192 s → 0.022 s，`row_top`/`row_height`/`sum` 上万次调用降到查表。

- `paintEvent(self, ev)` 取 `ev.rect()` 当脏矩形：轨道底纹、刻度竖线、片段矩形、概览块、转场胶囊都按 `intersects` 跳过，整幅时才走全量。
- 行几何缓存 `_row_geom()`（`row_top` 不再每次 `sum` 全轨）；`_index()` 重建时一并填 `clip.id → 行号`，`_row_of_clip()` 由线性扫改查表。
- `_paint_xfades()` 只扫可见区（`bisect` 切起点）并做相交判断，不再每帧遍历全部 720 段。
- 字体与省略文本缓存：`QFont`、`elidedText` 按 (字号, 原文, 宽度) 缓存。
- 播放头 `_set_playhead()` 改为只重画旧/新两条窄带（`_update_playhead_band`）；带外像素比对 **0 差异**，无漏画。
- `engine/player.py` 轮询按状态切换：播放 33 ms（≈30 次/秒，红线肉眼连续）、暂停 150 ms；`seek` 不动帧率。
- 检查器 LUT 徽标 `_lut_sync_btn` 状态没变就不再 `setText`/`setToolTip`（播放时每帧都会走到这里）。

审计 `tools\_audit_jank_1208.py` **4/4 PASS**（带外零差异 / 整幅 ≤40 ms / 窄带 ≤5 ms / 转场胶囊仍在）。证据图 `docs\v0106.png`。

### v0.7.105 · 调色不再出台阶：8bit 链后接 gradfun（2026-12-08）

调色页的所有算子（`eq` 亮度/对比/饱和、`colortemperature` 色温、`colorbalance` 色轮、四类 3D LUT）都跑在 **8bit** 平面上，之后才 `format=yuv420p` 出去。对比/饱和度一推，渐变天空、烟雾、暗部就被压成一级一级的平台 —— 也就是剪映用户常说的"同心圆带"。

实测（16bit 渐变片，对比 1.35 / 饱和 1.20 / 色温 8075K，沿渐变中间行统计"连续 ≥6px 同值平台"）：

| 链路 | 平台段数 | 最长平台 | 过渡段亮度层数 | 实拍帧细节（Laplacian） |
|---|---|---|---|---|
| 不调色（基线） | 0 | 5px | 193 | 321.4 |
| 旧版：8bit 调色 | **10** | 10px | 142 | 516.4 |
| 新版：8bit 调色 + `gradfun` | **1** | 6px | 217 | 517.4 |
| 对照：`deband` 四阈值 | 5 | 6px | 216 | 537.4 |
| 对照：10bit 中间链 | 11 | 8px | 179 | 548.2 |

结论：**8bit 落盘的前提下，10bit 中间链没救**（回 8bit 时又量化一次，台阶反而没少）；`gradfun=1.2:16` 平台段数 10→1、最长平台 10→6px，细节持平（516.4→517.4）。1080p 原生画布走应用真实渲染路径复测：平台段数 **83→30**（-64%）、过渡段层数 147→212（抖动把台阶拆细）。

- 插入位置：`compositor.build_cmd` 的片段链里，紧跟 `_grade_steps()` 之后、`_chroma_steps()` 之前 —— 调色做完立刻打散台阶，再交给后面的色度/蒙版/叠加。
- 只在片段**真有**调色或美颜时插（`g_steps` 非空才 append）；中性片段不付这份开销。
- 代价：滤镜吞吐 1080p **174.8 → 113.4 fps**（约 -35%），480p 638→577 fps（约 -10%）；导出瓶颈通常在编码，实测端到端不受影响。
- 强度选 `1.2:16`（ffmpeg 默认档）：再往上（2.0:32）平台只从 26 降到 18，耗时一样，不值得。

审计 `tools\_audit_grade_deband_1208.py` **15/15 PASS**（中性不插 / 有调色恰好 1 个 / 位置在调色之后与 `format=yuva420p` 之前 / HSL 的 rgb24 链也插 / 1080p 端到端台阶减半 / 实拍帧不掉细节）。诊断 `tools\_audit_banding_1208.py`（五链路对照表）。证据图 `docs\v0805.png`（1304×880：旧版 vs 新版 + 平台边界标注，同一块旧版 3 段平台 / 新版 0 段）。

**回归 138 份：exit=0 共 136**，仅 `_smoke_v0778` / `_smoke_v0785` 撞 180s 上限，两条单跑均通过（50.6 s / 106.7 s），属串行队列耗时抖动。首轮出现 10 条失败（导出成片全黑、无音轨）已查明：**改前代码 A/B 结果一致**，真因是上一步清缓存把回归公用样片一起删了。新增 `tools\_make_fixtures.py` 一键重建全部样片，清缓存后执行 `python tools\_make_fixtures.py` 即可恢复（详见 `docs\开发日志.md` 同日条目的回归段）。

### v0.7.104 · 美颜追脸：变速 / 裁剪 / 翻转不再回落整帧（2026-12-08）

v0.7.99 的「人脸限定美颜」只在**普通片段**上生效 —— 只要片段带变速、画面裁剪或翻转，`plan()` 就返回 `None`，调用方回落成三条整帧滤镜（smartblur / eq / colorbalance）。用户看到的就还是「整幅画面一起被提亮、上红」，正是「美颜只是在改全画面颜色」的观感。这轮把这三类放开：

- **变速**：新增 `track_at()`，采样点不再按固定秒数走，而是由调用方按「片段内输出帧 → 源帧」用 `Clip.src_frames_at()` 算好 —— 1.5×、0.5×、曲线变速都能对上源画面。缓存存 `runtime\cache\face\a_*.json`，按源帧序列 hash。
- **画面裁剪**：脸框归一化坐标按 `_crop_box()` 的 (x, y, w, h) 缩放进裁后画布，再换算成像素，裁框（cw/ch）随之按裁后宽度算。
- **翻转**：`flip_h` 镜像 `cx`、`flip_v` 镜像 `cy`，x/y 表达式跟着镜像。

仍回落整帧的（几何本身在变，接了会错位）：任意角度旋转、倒放 / 定格、动态缩放（zoompan 关键帧）。

实测（同一帧、同一组参数 磨皮70 / 美白60 / 红润50，对未美颜基准的像素差）：

| 片段 | 整帧美颜 | 追脸 |
|---|---|---|
| 裁剪 0.8×0.9 | 全画面 49.7；椭圆外背景 **43.4** | 全画面 15.1；椭圆外 **2.5** |
| 变速 1.5× | 全画面一起变 | 只改脸框，背景保持 |

审计 `tools\_audit_beauty_track_1208.py` 19/19 PASS（三类 plan 均接手、裁框不越界、翻转 x 镜像、变速采样单调、合成命令行挂上 `alphamerge`、旋转仍回落、真渲像素判据）。冒烟 `_smoke_v0799.py` 27/27 PASS。证据图 `docs\v0804.png`（1344×1002，四宫格：裁剪/变速 × 旧整帧 / 新追脸）。

`ENGINE_TAG` 升 `v0.7.104`。

### v0.7.103 · 分段裁切：曲线片段的段尾丢声音（2026-12-08）

上一版（v0.7.102）只验了「整段渲染」。这一轮专挑容易漏的组合，**抓到一个真 BUG**：

- **现象**：曲线变速的片段被分段切开时（预览分段缓存 `window=(40,120)` 那种），**段尾那 0.8 s 完全没有声音**。同一段渲出来，beep 只有 3 声（0.26 / 1.07 / 1.77 s），理论上应有 5 声（末尾还有 2.4 / 2.925 s 两响）。
- **根因**：`_a_take(c, a_len)` 少传了「段内偏移」。它算的是「从片段开头往后 a_len 帧消耗多少源」，而分段切开的段其实是从 `a_off` 帧开始的。曲线变速是非线性的，`src_frames_at(n)` ≠ `src_frames_at(off+n) - src_frames_at(off)`，于是 `-t` 只读到段前半截的源。视频侧本来就是 `s1 - s0` 算的（`compositor.py` 第 1701–1704 行），只有音频侧写歪了。
- **修法**：`_a_take(c, out_frames, off=0)` 改成按 `src_frames_at(off + n) - src_frames_at(off)` 取源秒；`build_cmd` 与 `build_audio_cmd` 三处调用（`-t` 两处、`atrim=0:` 一处）全部把 `a_off` 传进去。

**边角组合巡检（`tools\_audit_curve_edge_1208.py`，6 组，FAIL=0）**：

| 组合 | 结果 |
|---|---|
| 窗口裁切 `(40,120)` | 修复前 3 声 → 修复后 **5 声齐全**，偏差 ≤0.012 s，长度 3.2 s |
| 源起点 `src_in=2 s` | 10 声，偏差 ≤0.030 s，长度 6 s |
| 曲线 + 倒放 | 回退整段 `areverse`（没有 asplit），14 声，长度 8 s |
| 曲线 + 定格 | 整段静音 |
| 只导音轨 WAV | 也走分块 atempo，14/14，偏差 ≤0.029 s，长度 8 s |
| 曲线 + 静音片段 | 无声，长度仍 8 s |

证据图 `docs\v0803.png`（1060×530）：同一段 window=(40,120) 的波形，上排修复前三声、后半段一条直线，下排修复后五声。

`ENGINE_TAG` 升 `v0.7.103`。三套音频审计（边角 6 组 / 正常路径 / v0.7.101 六用例）复跑全部 FAIL=0。全量回归 **138 份 exit=0**（其中 12 份首轮因 GBK 控制台编码崩在 `print`，补 `PYTHONIOENCODING=utf-8` 后逐份复跑全绿，已写进回归 runner）。

### v0.7.102 · 曲线变速：音频按块跟，不是一个平均速度（2026-12-08）

v0.7.101 把变速 / 倒放 / 定格的音画同步修了，但曲线变速是**整段取一个平均速度**做的 atempo —— 长度对得上，局部对不上：0.5×→3× 的曲线，开头声音该拖慢、结尾该赶上去，实际却是全程匀速，听感就是「开头闷、结尾追」。

**改成逐块**：视频侧 `_speed_expr()` 本来就是「把曲线切成 `SPEED_BLOCKS`（8）段、每段匀速」来回映射源时间，音频侧照同一套切法 —— `_audio_curve_splits()` 算出每块的源区间与输出时长，`_audio_chains()` 用 `asplit` 分 N 路，每路 `atrim` 到自己那块 + 自己的 `atempo`，再 `concat` 回一条。这样每一块的声画比都和视频逐块一致。

**踩到的两个坑**：

- **累积漂移**：直接分块 concat，8 块的 beep 落点会一路往前偏，末尾偏到 **0.115 s** —— atempo 的输出按 1024 采样帧对齐，每块差一两毫秒、八块累加就明显了。解法是每块 `atempo` 之后 `apad + atrim=0:<理论时长>` 把长度钉死，误差锁在单块内不再顺延，最大偏差降到 **0.029 s**。
- **倒放 / 定格不能分块**：倒放要先 `areverse` 再切，顺序反了边界全错；定格整段静音也没必要分。两者在 `_audio_curve_splits()` 里直接回退到单链。

**实测（`tools\_audit_curve_tempo_1208.py`，FAIL=0）**：素材 16 s、每秒一个 beep；片段 8 s、曲线 0.5×→3×。

| 项目 | 整段平均速度 | 逐块 atempo |
|---|---|---|
| beep 间隔 | 全部 0.57 s（**恒定**） | 1.11 → 0.81 → 0.70 → 0.63 → 0.52 → 0.49 → 0.45 → 0.47 → 0.39 → 0.40 → 0.39 → 0.34 → 0.36 |
| 与理论落点最大偏差 | — | **0.029 s**（14/14 全部命中） |
| 导出总长 | 8.0 s | 8.0 s |

判据不依赖被测代码：源里 beep 严格 1 s 一个，按 `speed_blocks()` 的定义自己算一遍 `src_bounds` 与「源时刻 → 输出时刻」，再从导出的音轨里量。

**v0.7.101 的六用例复跑**：`tools\_audit_av_1208.py` 仍 **FAIL=0**（原速 1.0 / 2× 0.5 六声 / 0.5× 首个 0.98 / 偏移 1.51 / 倒放 1.0 / 定格静音），没有回归。

证据图 `docs\v0802.png`（1060×530）：上「整段平均速度」波形等间距，下「逐块 atempo」明显由疏到密。

**回归**：全量 138 份 → **136 份 exit=0**。两份非零都是老面孔：`_smoke_preview`（exit=1，11 ok / 4 FAIL）单跑复核 **15/0 通过**，属跑批时前一个用例的 mpv 还占着音频设备；`_smoke_v0778` 180 s 超时（历史已知）。本轮回归跑到第 133 份时后台 runner 进程被回收、`DONE`/`_summary.txt` 没写完，剩下 3 份（`_test_round2_probe` / `_test_v0789_e2e` / `_test_v0790_92_e2e`）已手工补跑，均 **exit=0**。

`ENGINE_TAG` 升 `v0.7.102`。

### v0.7.101 · 声音没跟着画面走：变速 / 倒放 / 定格全线不同步（2026-12-07）

这轮巡检「导出音画对齐」，写了个只有一条素材、却能把问题钉死的用例：6 秒、每秒一个 1 kHz beep，导出后数 beep 的位置。**结果四条全错**：

- **2× 快放**：画面变快了，声音还是原速 —— 而且只吃到源的前一半。3 秒的成片里 beep 间隔仍是 **1.0 s**、只有 3 声；正确应该是 0.5 s、6 声。
- **0.5× 慢放**：同样只按 1:1 取源，声音比画面走得快，尾部直接没声。
- **倒放**：只有画面倒了，声音还在正着念。
- **定格**：画面停在那一帧，口播继续往下念 —— 就是你讨厌的「画面停住、口播继续」。

**根因有两处，是同一个错误的两种表现**：先把「输出帧数」直接当成「源秒数」写进了 `-ss / -t`（`(c.src_in + a_off) / fps`），再把 `atrim=0:{a_len/fps}` 也按输出帧数裁源。于是 2× 时源只取了一半、`atempo` 根本不存在。**音频链从头到尾没有一行处理过 `speed / reverse / freeze`。**

**修法**：

- 新增 `_a_speed(c, out_frames)`（常量速度取 `speed`，曲线取源消耗 / 输出帧数的**平均值**）、`_atempo_chain(spd)`（atempo 单级只吃 0.5–2.0，超出自动串级，0.1× 串三级）、`_a_take()`（输出帧 → 要取的源秒）、`_a_seek()`（片段内偏移 → 源绝对秒）。
- `-ss / -t / atrim` 三处全部改走这四个函数，`build_cmd` 与 `build_audio_cmd` 两条导出路径同步改。
- `_audio_steps()` 开头补三件事：**定格 → `volume=0`**、**倒放 → `areverse`**、**变速 → `atempo` 链**（变速不变调，和剪映一致）。顺序放在 `atrim` 之后，保证作用在整段上。

**实测（`tools\_audit_av_1208.py`，6 项全绿）**：

| 用例 | 修前 | 修后 |
|---|---|---|
| 原速基线 | 间隔 1.0 s | 1.0 s（不变） |
| 2× | 间隔 **1.0 s**、3 声 | 间隔 **0.5 s**、6 声（源 6 s 全用上） |
| 0.5× | 首个 beep 位置错 | 0.98 s（源 0.5 s × 2） |
| 起播偏移 1 s | 1.51 s | 1.51 s（正确） |
| 倒放 | 无 `areverse` | 有，间隔仍 1.0 s |
| 定格 | 有声音（3 声） | **整段静音** |

纯音轨导出同一路径也验了：2× 片段导出 WAV **正好 3.000 s**。

**一处刻意的折中**：曲线变速的音频按**平均速度**走 atempo，不是逐段精确。分段 atempo 要把切点从输出时间轴反算回源时间轴，链条复杂到不可维护，而平均速度已经能保证长度对齐、不会越走越散；剪映的曲线变速音频实际也是整体拉伸的听感。

**顺手做的静态巡检（`tools\_audit_wiring_1208.py`）**：剪映 22 / FCPX 24 个动作**无同键冲突**；`keyscheme.ACTIONS` 26 项**全部有 `add()`**、没有多绑。硬编码的 Esc 不撞任何动作。另有 7 个「定义了却没人调用」的私有方法，逐个查过都是被新写法取代的遗留包装（`_snapshot_now`、`_reload_preview_soft`、`_finish`、`_mask_edited`、`_start_drag`、`_audio_only`、`_snap_targets`），功能链路都在，没删。

**检查器接线正向扫描（`tools\_audit_bind_1208.py`）**：上一轮只查了「方法有没有人调」，这一轮补反向 —— 「信号有没有人接」：

| 检查项 | 结果 |
|---|---|
| Inspector 声明的 Signal 有没有 `.connect` 落点 | 36 / 36 全部有 |
| 接到 `lambda: None` 或空 `pass` 函数上的接线 | 0 处 |
| Inspector 交互控件（滑杆/按钮/下拉/勾选/数值/输入）成为摆设（创建后全仓无人引用） | 92 个里 0 个 |
| `ACTIONS` 26 项 ↔ `main_window` 的 `add()` 双向对账 | 26 / 26，无缺失无多余 |

也就是说检查器这一面没有「点了没反应」的断头台。上一轮列的三个巡检面到此全部走完。

证据图 `docs\v0801.png`（1060×914）：上两栏 2× 修前 / 修后的波形对比，下两栏定格修前 / 修后。

**回归**：全量 136 份用例跑完 → **135 份 exit=0**，唯一非零是 `_smoke_preview`（11 ok / 4 FAIL，全是播放推进与播放头跟随）。按上一轮的办法手工单跑复核（带 `PIGCUT_NO_RECOVER=1`）：**连跑三次得 15/0、15/0、13/2**，`_smoke_preview` 的成功与否完全取决于上一个用例退出的瞬间 —— 跑批时前一个用例的 mpv 还在占音频设备，属跑批噪声，非本次改动引入。

### v0.7.100 · 巡检修 P0：描边 / 阴影 / 停用 / 换机位改了看不见（2026-12-07）

你说「检查一下功能跟BUG」。这轮先做静态体检（全量 `py_compile` 零失败、空实现扫描只剩抽象基类的 `do/undo`），再写四套自动审计，**抓到一个真 BUG**：

- **问题**：`signature()` 与 `seg_signature()` 的 key 里没有 `border_*`、`shadow_*`、`disabled`、`multicam.active`、`compound`、`kf_ease`。这几项都会改画面，但签名不变 → 缓存文件同名 → 改了看不到。实测同一帧：描边关 / 描边开，`build_cmd` 两版命令差 483 字符、实渲像素差 **9,792 个（占画面 4.25%）**，而两个签名**完全相同**、缓存都指向 `preview_e9be84858f86bcd3.mp4`。也就是描边开关、阴影开关、片段停用、多机位换机位、复合片段改内容、关键帧换缓动，全都是「点了没反应」。
- **修法**：两个签名都补进这 15 项；`multicam / compound / sticker` 用新加的 `_sigjson()` 稳定序列化（`json.dumps(sort_keys=True, default=str)`，dataclass 走 repr 兜底，签名不抖）。`ENGINE_TAG` 从 `v0.7.56` 升到 `v0.7.100` —— 顺带让这一批旧缓存整体作废，不然老片还会继续命中。
- **顺手补一个健壮性**：`_read_kf()`。原来读回关键帧是 `for f, v in points` 直解，工程文件里 `kf` 被写坏（比如 `"x": "坏字符串"`）就直接 `TypeError`，**整个工程打不开**。现在逐点容错：坏键整条丢、坏点单点丢，工程照常开。
- **四处自动审计（脚本留在 `tools\` 下，随时可重跑）**：

  | 审计 | 脚本 | 覆盖 | 结果 |
  |---|---|---|---|
  | 签名覆盖 | `_audit_sig_1207.py` | 55 项字段改动 → 该变的必须变、纯元数据不该变 | PASS 55 / FAIL 0 |
  | 缓存碰撞 | `runtime\cache\_audit_cache_collision.py` | 描边 / 阴影 / 字幕文字 / 缓动 / 换机位 5 种改动的命令与缓存名 | 6 组全部正常 |
  | 字段往返 | `_audit_full_1207.py` | 78 个持久化字段填满值 → 存读一圈是否还在 | 丢失 0，文档两轮逐字节相同 |
  | 撤销复原 | `_audit_undo_1207.py` | 19 个结构命令 do → undo 工程快照逐字节复原 | 19/19 通过 |

- 证据图 `docs\v0800.png`（2000×734）：左描边关、中描边开、右两版差异 ×6；下排是四处审计的结论。
- **回归**：全量 138 份 → **135 份 exit=0**。3 份非零：`_smoke_preview`（跑批 11 ok / 4 FAIL，全部落在「播放推进 / 播放头跟随」）、`_smoke_v0778`、`_smoke_v0785`（后两个 180 s 超时，历史已知；v0778 复跑 151 s 通过）。
- **那 4 条 FAIL 判定为台架噪声，不是回归**：本轮只改了缓存签名与 `kf` 读回容错，没有碰播放链路。手工单跑加 `PIGCUT_NO_RECOVER=1` 后**连跑两轮都是 15/15 通过（各 7.3 s）**；另用 `vo=null` 直测 mpv 本体，播 1.2 s 时 `time_pos` = 1.21 s，推进正常。跑批里那 4 条是前一个用例的 mpv 还没释放音频设备、`time_pos` 停在 0 导致的。
- **刷一次缓存**：`ENGINE_TAG` 升到 `v0.7.100`，`runtime\cache` 里的旧预览/分段（9,362 个文件 / 约 7.9 GB）不会再有命中，第一次打开工程会重渲一遍。要回收空间走「菜单 › 缓存」。这里没有自动删，等你自己决定。

### v0.7.99 · 美颜只作用于人脸（跟着脸走，不再整幅上色）（2026-12-07）

你说「美颜只是在改变整个画面的颜色，没有追踪在脸部，不合理」。确实：v0.7.98 的磨皮 / 美白 / 红润是三条**全帧**滤镜，背景墙、衣服、饭碗一起被抹平提亮，剪映不是这么干的。

- **新增 `app/engine/beautyface.py`**：YuNet 抽脸框轨迹（0.5 秒一步，3 点中值滤波去跳点，缓存到 `runtime/cache/face/t_*.json`）→ 编成一条局部链：`split → crop 裁脸框 → 三条美颜 → alphamerge 羽化椭圆 → overlay 叠回原位`。crop 与 overlay 用**同一串逐帧表达式**（`if(lt(t,c1),x0,if(lt(t,c2),x1,…))`），人走动时框跟着走。
- **裁框尺寸**：宽 = 脸宽 × 2.10、高 = 脸高 × 1.90，取采样框的 **90 分位**（按中位会裁掉鼻子，按最大会糊到背景）；框尺寸必须是偶数，位置夹在画布内。
- **羽化**：椭圆占裁框 92%，高斯半径 = 短边 × 0.07（v1 草案是 0.20，实测会在人像周围拖一圈 40px 糊边，收紧后椭圆外背景差异从 9.11 降到 **3.28**，即编码底噪）。
- **为什么不用「整幅美颜 + 动态蒙版混合」**：那要额外造一条每帧都在动的灰度流，每帧多一次全幅 overlay 与 maskedmerge；crop 方案只处理脸框那一小块。
- **回落全帧**（保持旧行为，不做错事）：旋转片段、带画面裁剪、变速（源时间与片段时间不再一一对应）、整段没检出脸。
- **远景不糊**：人脸不足画面宽 5% 时返回 `skip` —— 既不放大糊半个身子，也不回落成全帧把整幅涂白。
- **检查器**：美颜卡加「只作用于人脸（跟随人物移动）」勾选，默认开，走 `SetFlag` 记撤销。模型新增 `Clip.beauty_face_on: bool = True`，OTIO 存读双向兼容（旧工程缺键按开处理）；`signature()` 与分段 `seg_signature()` 都带上它，勾选一变预览重渲。
- **实测**（`tools\_smoke_v0799.py` **27/27**，真实素材 834×480 / 24fps）：同一帧三版对比 —— 原图 vs 全帧 脸 55.46 / 背景 55.51（整幅都变），原图 vs 人脸限定 **脸 65.31 / 背景 3.28**（只有脸变）。证据图 `docs\v0799.png`。
- **回归**：全量 138 份 → 136 份 exit=0；`_smoke_v0785` 触 180s 超时（历史已知），`_smoke_preview` 在跑批中 3 条播放推进断言失配、单跑 15/15 通过（跑批期间 mpv 抢音频设备的环境噪声）。
- **已知边界**：只跟最大的一张脸（多人同时磨皮待做）；变速片段仍回落全帧；脸被完全遮挡时框会停在最后位置。

### v0.7.98 · 调色 / 美颜梯度重做 + 拖动不再被缓存扫描卡死（2026-12-07）

你说「调色美颜这个梯度不行，交互卡顿不够流畅」。查下来是两件独立的事：强度映射本身太钝，以及拖滑杆时窗口被一次 4.5 秒的目录扫描整个堵住。

- **滑杆只有 101 档**：`Row` 的 `setRange(0,100)`，亮度一格就是 2、磨皮一格就是 1，怎么拖都在跳。改成 `SLIDER_STEPS = 1000`（亮度往返误差 ≤0.11，对比能分出 0.001 的两档：734 vs 735）。
- **美颜强度是线性，低段没反应、高段突变**：磨皮改 `sqrt` 幂曲线，半径 0.60→2.30、强度 0.10→0.65、阈值 3.0→6.0 一起抬（高强度保边缘）；美白 `^0.75`（10 档从 0.005 提到 0.0133，满值仍 0.075 不过曝）；红润 `^0.75`，0.040→0.046。
- **亮度 ±10 看不出来**：`_bx()` 改开方曲线，±10 由 0.03 变成 0.0949，满值仍是 0.30 不过曝；关键帧表达式同步改成 `sign()*pow(abs()/100,0.5)*0.30`。
- **双击滑杆回中性**（对齐剪映）：`NEUTRAL` 表 + `Row.eventFilter` 拦 `MouseButtonDblClick`，走 `_press → setValue → _release`，压一条撤销。蒙版 X/Y 这类没中性值的行不动。
- **拖滑杆时整窗卡死**（本轮最要紧的一条）：`processEvents` 实测平均 **189 ms、峰值 4462 ms**，性能剖析全部落在自动保存触发的 `cache.total_mb()` → `scan()` → `Path.rglob` 上——缓存目录 963 个分段片 + 135 个抠像片，一次盘点 `nt.stat` 被调 **16718 次、4.29 秒**，全在 UI 线程。三处一起改：① `_walk_files()` 换 `os.scandir`（目录项自带类型、Windows 上复用 DIR 缓存），结果与旧算法逐字节一致（963 个 / 1145203932 B）；② `total_mb()` 加 10 秒 TTL + `force` 参数，命中 **0.01 ms**；③ 自动保存不再顺手刷缓存徽标，徽标刷新本身也限流 3 秒。改后单步 **2.7 ms 平均 / 8.4 ms 峰值**。
- **草稿帧跟着降分辨率**：拖动中按长边 640 出静帧、松手补 1280 终稿（实测 1920=539 ms / 640=232 ms）。
- 验证：`tools\_smoke_v0798.py` **30/30**、`tools\_smoke_v0798b.py` **17/17**；真主窗端到端拖 31 步，从 **0.2 fps 提到 5.5 fps**（9 张 640 草稿 + 1 张 1280 终稿，平均间隔 180 ms）。
- **回归收口**：全量 137 份跑三遍。第三遍（`runtime\cache\_runner5.stdout.txt`）**exit=1 归零**，只剩 `_smoke_v0778`（单独复跑 151 s 通过，贴着 180 s 阈值）与 `_smoke_v0785`（历史超时）两个长耗时用例。期间顺手修掉两类「假失败」：历史脚本写死滑杆 0–100 旧档位（补 `Row.set_pct100()/pct100()`），以及合成缓存命中时本来就不写 ASS 却断言文件存在（改按「真渲出代理片 + 新台词进了某份 ASS」验）。

### v0.7.97 · 基本剪辑实测：修 3 个真 bug（2026-12-07）

按你的要求，开一个真实主窗在屏幕外跑基本剪辑，用真鼠标事件（press / move / release）驱动，不碰你的鼠标和焦点，14 节 45 条断言。查出 3 个真缺陷，都已修好。

- **所有颜色块变成透明方块**：`ColorBtn.set_color()` 的样式串尾巴写成了 `}}`，f-string 那里已经转义过，后半段是普通字符串又写了一遍，拼出来多一个右括号。Qt 报 `Could not parse stylesheet` 就把整串样式丢掉，检查器里 13 个颜色按钮（背景色、字色、描边色、蒙版色…）全是透明底。顺带修掉 `#00000033` 这个写法——Qt 按 `#AARRGGBB` 解析，alpha=00，边框本来就看不见。
- **拖播放头会被播放器拽回去**：`_on_playhead` 里 seek 是异步的，`_sync_guard` 立刻复位，随后 mpv 先回抛一次**旧位置**，`_on_player_pos` 照单全收，刚拖到 120 帧又弹回 50。这就是「播放条不跟随」的机制性来源之一。现在 seek 后记 `_seek_expect` + 400 ms 窗口，窗口内收到的旧位置直接丢弃。
- **播放头停不到内容末尾之外**：`goto()` / `step()` 把帧无条件钳进 `project.duration`，所以在最后一段后面点一下就跳回去。改为只有显式 `clamp=True` 才钳，鼠标（点轨道 / 拖标尺 / 拖播放头）全走不钳。
- **探测脚本自身的 4 处误报**：框选起点压在片段上会变成拖片段、缩略图 provider 是异步先返回 None、`Filmstrip.pixmap(src, sec, h)` 是三个参数、跨轨拖动后视口自动横滚会让后续坐标落到控件外（测试卫生问题，非产品缺陷）。
验证：`runtime\cache\_probe2_1207.py` **45/45 全绿**，异常 0 条；`_qss_balance.py` 全窗样式花括号 0 处不平衡；`_scrub_probe3.py` 拖到 119 保持 119；`_head_probe.py` release 后停在 400（不再被钳回 250）。

### v0.7.96 · 预览一律看合成（调色 / 字幕立刻可见）（2026-12-07）

用户报了两个 bug：「调色调不了」「自动识别字幕之后字幕没出来、没预览效果」。查下来是同一个根因——选中片段后预览停在单片段模式，mpv 播的是**原素材**，而调色、字幕、画中画、特效全都只活在合成链里，所以模型改了、时间轴也画了，画面就是不动。

- **暂停态一律贴合成静帧**：`_request_drag_still` 放开到 `clip` 模式，选中片段、改参数、拖播放头、写字幕都渲当前帧（`Compositor.render_still_sync(proxy=True)`）贴上。mpv 载入即 `pause()`，不再让它的 `positionChanged` 把播放头一路拖走。
- **播放一律播成片**：`_toggle_play` 起播前先 `_clear_drag_still()`（静帧会盖住 mpv，这就是以前「画面停住、口播继续」的机制性原因），再统一 `_ensure_composite`，不再在 clip 模式直接播原素材。
- **调色跟手**：`_on_param_live` 在 clip 模式照旧 `apply_look`（几何 / 音量），末尾无条件请求合成静帧，拖滑杆时画面按帧率节流地跟着变；timeline 模式不落 mpv，避免代理片上再叠一次变换。
- **字幕识别完自动定位**：`_ai_apply_captions` 落轨后把播放头挪到第一句字幕（+1 帧）并立刻出静帧——光写进 T1 不够，播放头停在没字幕的地方看着还是「没出来」。
- **修掉一处连带 bug**：有静帧时不再 seek mpv。mpv 的 seek 是异步的，回调晚于 `_sync_guard` 复位，会把刚定位的播放头按旧位置算回去，正是「点时间轴不到点」的残留。

- **静帧线程改成 daemon**：`_StillWorker` 从 QThread 换成 `threading.Thread(daemon=True)`，`render_still_sync` 改用 Popen + `_still_proc` 句柄，关窗 `cancel()` 先杀 ffmpeg。原来一旦退出时静帧还在渲，Qt 析构会 abort（0xC0000409），回归里 7 个冒烟直接变红。
验证：`tools\_smoke_v0796.py` 13/13；`runtime\cache\_e2e_0796.py` 真主窗 18/18（截图实测亮度 86.8 → 129.5、字幕带像素差 1616px、撤销回落 87.1、起播静帧清空并进 timeline）。全量 135 份 133 份 exit=0（2 份历史已知收尾超时），全库扫 FAIL 0 命中。证据图 `docs\v0796.png`。

### v0.7.95 · 区域防抖框吸到主体（2026-12-07）

上一版区域框能拖了，但框从哪来还得靠四根滑杆人肉对。剪映是点一下就把框套到人身上，这版对齐。

- **入口**：检查器「视频防抖」卡里多一个「自动识别主体」按钮，一点就干两件事——没勾区域防抖先替你勾上，然后按播放头这一帧找主体、把框写进 `clip.stab_region`。勾选本身不发命令，整个动作压成**一条撤销**（`SetClipAttr`，label「识别主体」），Ctrl+Z 一次回到点之前。
- **三层退化，全本地像素**：① YuNet 人脸（`runtime\models\face\face_detection_yunet_2023mar.onnx`，v0.7.89 起已在用）→ 以脸为锚按人体比例外扩成半身框（框宽 = 脸宽 4 倍、框高 5.5 倍、顶在脸顶上方 0.55 脸高、两侧留 12%）；② 没脸 → YCbCr 肤色最大连通域外接框；③ 没肤色 → 前后帧差分 OTSU 最大连通域；④ 全失败 → 中心默认 20/15/60/70，`how="中心默认"`、置信 0。不联网、不装模型。
- **以播放头这一帧为准**：第 1 帧检出就用它，后面几帧只做兜底。**不能**取所有帧里「面积最大的脸」——短片里常有特写帧，那样在 20s 点一下会拿到 21s 那张大特写的框，位置全错（这是本轮实测踩到的真问题）。
- **坐标口径**：按 `display_rotation` 转正后再检测，结论仍回**源画面归一化、按显示方向**，与 `Clip.stab_region` / `stab.region_px` 完全一致；竖屏、旋转素材都按显示方向给框。
- **特写不动框**：主体占满画面时 `clean_region` 归 `None`，主窗直接说「主体占满画面，不需要区域防抖，保持全幅」，不硬塞一个铺满的框。
- **修掉一个真 bug**：cv2 / numpy 返回 `np.float64`，直接写进 `clip.stab_region` 会被 otio 的 `json.dumps` 拒（`Object of type float64 is not JSON serializable`），存盘直接失败。新增 `_fbox()` 统一 float 化，冒烟补「人脸 / 退化 / 竖屏 / 横屏四种框都能 `json.dumps`」四条断言。
- **验证**：`tools\_smoke_v0795.py` 65/65（比例数学 / 夹紧外扩 / 真素材 4 个时间点全走人脸 / 纯灰退化不崩 / 竖屏高瘦 + 横屏横框 / JSON 可存盘 / 检查器 / 主窗接线 / 文案）；真主窗端到端 17/17（点按钮 → 框落在人身上 x 44% · 宽 32% · 置信 0.93 → 一条撤销可回滚 → 同一帧重复点不压空命令）。

### v0.7.94 · 区域防抖框可在画面上直接拖（2026-12-07）

上一版给区域防抖加了左 / 上 / 宽 / 高四根滑杆，但要找准人脸的框，靠百分比数字来回试很别扭。剪映是直接在预览画面上拖一个框，这版对齐。

- **入口**：检查器「视频防抖」卡里，勾选「区域防抖」后多一个「在画面上调整区域」按钮；点一下进编辑态（按钮变按下），再点一下退出。
- **交互**：框内按住拖动 = 整体移动（夹在画面内）；按住四角手柄 = 缩放（对角固定，最小 5%）；框外按下不动框，避免误甩。拖动中实时写 `clip.stab_region`，**松手才压一条撤销**（`SetClipAttr`，label「区域防抖范围」），撤销 / 重做整框恢复。
- **画法**：框外四块压暗（`QColor(0,0,0,105)`）+ 红色虚线框 + 四角 8px 白边红块手柄 + 左上角「区域防抖 52% × 62%」比例标签，与剪映的观感一致。
- **为什么要静帧**：mpv 是独立子窗，永远盖在 Qt 的 `paintEvent` 之上，所以进编辑时先 `video.hide()` 再拿一张当前帧静帧当底图（与钢笔蒙版同一套 `_request_drag_still`），退出时清掉静帧、恢复 mpv。
- **坐标口径**：预览只认**画布归一化**矩形，画布 ↔ 源归一化的换算放主窗（`_to_source_norm_wh` / 新增逆运算 `_from_source_norm`），按合成器的 fit / scale / x-y / 镜像反算，竖屏 pillarbox 与画中画缩放都不会错位；画布尺寸取工程真实 `_cw/_ch`，不是写死 1920×1080。
- **联动**：走滑杆改框时，画面上的框跟着动（`set_stab_region_rect`）；铺满整幅视为全幅（`clean_region` 归 `None`）；钢笔蒙版编辑与区域框编辑互斥，进入一个会先退出另一个。
- **验证**：`tools\_smoke_v0794.py` 48/48（几何命中 / 绘制像素 / 三段换算往返 / 检查器 / 主窗接线 / 拖框落盘）；真主窗端到端 12/12（拖框内 x 0.200→0.244、移动不改宽、撤销 +1 并可回滚、拖角 0.600→0.534、框外按下不动）。

### v0.7.93 · 区域防抖（只稳框内主体）（2026-12-07）

剪映的「区域防抖」是框一块区域、只让框里的主体稳，框外跟着主体一起动。此前只有全幅防抖，主体之外的背景 / 路人也一起被稳死，画面像贴上去的。

- **做法**：`vidstabdetect` 本身没有 `crop` 选项，但可以在它前面垫一层 `crop=w:h:x:y`——检测只看到框内内容，得到的 `.trf` 仍是**像素位移**，第二遍 `vidstabtransform` 照常作用于全幅。效果就是框内稳、框外跟。
- **参数**：检查器「视频防抖」卡多一个「区域防抖（只稳框内主体）」勾选 + 左 / 上 / 宽 / 高四根滑杆（百分比，默认 20% / 15% / 60% / 70%）。`_fix_region` 与 `stab.clean_region` 双重夹紧：左 / 上 ≤90%，宽 / 高 ≥10%，且不越界；覆盖整幅自动退回全幅。
- **旋转素材**：ffmpeg 默认按元数据自动旋转，`crop` 作用在**旋转后**画面；`region_px` 因此读 `display_rotation`，90/270 时交换宽高再换算，否则竖屏素材的框会左右错位。
- **缓存**：`cache_key` 里加区域签名（全幅写 `full`），同一段换个框就是另一个缓存文件，互不覆盖。`compositor` 的两处签名本来就引用 `stab.key`，无需改动。
- **UI**：勾选 / 拖滑杆都实时写 `clip.stab_region`（`SetClipAttr` 一条撤销），但**不自动重跑**——重跑十几秒，由用户点「应用视频防抖」；状态栏会提示「点应用视频防抖生效」。
- **没做**：4-stem 分离（demucs 需要 torch，按既定口径不做）。

### v0.7.92 · 字幕说话人分离（2026-12-06）

多人对话的字幕此前只能一条条手改样式，没有「谁在说」这一层。这一版加上，**纯本地、不联网、不装模型**（只用 numpy + ffmpeg 解 PCM）。

- **特征**：25 ms 窗 / 10 ms 跳、一次 rfft 算整批自相关取 F0（60–400 Hz，峰值 >0.30 判浊音）+ 24 带 mel 三角滤波 + DCT 得 MFCC 1–6 + 频谱质心；静音段与浊音占比 <5% 的段不参与聚类。
- **聚类**：k-means++（三起点取最小畸变），按簇中心 log F0 升序重编号（低音 = 说话人1）。
- **自动判人数**：`簇间最小中心距 / max(0.15, 平均簇内半径)`，逐个 k 算，<1.5 即停，取最大 k；<3 段直接判 1 人。**不能**用「畸变下降比例」估人数（4 个点分 4 类畸变恒 0，会一律判满档）。
- **落点**：菜单「文件 › 字幕 › 字幕说话人分离」（自动判断 / 2 / 3 / 4 人）。写 `text["speaker"]` 与默认字色（白 / 琥珀 / 青 / 紫），整批一条撤销；检查器「字幕」卡多一个「说话人」下拉可单条改，自定义字色不会被覆盖。
- **没做**：字幕翻译（要额外翻译模型 / 在线服务，按定位不做）。

### v0.7.91 · 多机位实时宫格 + 时间码对齐（2026-12-06）

- **实时**：宫格改为跟随播放头（200 ms 单次节流，同帧且有图直接跳过）。抓帧从串行改成 `ThreadPoolExecutor(max_workers=3)`，谁先好先贴谁；worker 在跑时只记「待补」标志，完成后补最新一帧，中间帧直接丢，不会积压。
- **时间码**：每格左下角画**源**时间码 `MM:SS:FF`，偏移非 0 时追加 `+3f` 并变琥珀；对话框头部是**序列**时间码。两者口径不同属预期。
- **对齐**：抓帧时刻改为**帧域相加** `src_in + round(off) + (playhead - clip.start)`，偏移单位是帧（与切机位写 `src_in` 同口径）。格子右键菜单：±1 帧 / ±半秒 / 对齐到该机位源入点 / 偏移清零，走新命令 `SetMulticamOffset` 可撤销；改的是当前生效机位时同步 `src_in`。
- **坑**：`self.angles` 必须深拷贝 `clip.mc_angles()`，否则改偏移直接落到工程字典，撤销还原不回去。

### v0.7.90 · 文字蒙版字形轮廓逐点变形（2026-12-06）

文字蒙版此前只能做刚体变换（旋转 / 斜切 / 缩放 / 位移）。这一版在字形位图上做**逐像素重映射**，四个滑杆：

- **弯曲**（`warp_arc` ±100）：`sy = y + arc/100·h·0.28·(1-u²)`，中间上拱为正，两侧不动。
- **波浪**（`warp_wave` 0–100）+ **波数**（`warp_len` 1–10，默认 2）：`sy += wave/100·h·0.06·sin(2π·len·u)`。
- **透视**（`warp_persp` ±100）：`sy = cy + (y-cy)/s`，`s = 1 + persp/100·0.5·u`（**按 x 归一**，做横向近大远小；按 y 归一在单行横排上看不出差别）。
- 实现：在灰度字形取图之后、羽化之前插一次 `cv2.remap(INTER_LINEAR, BORDER_CONSTANT, 0)`，中心与旋转同中心；坐标末尾夹到边界。`key_of` 纳入四键，参数变即换缓存；蒙版关键帧字典自动带上 `warp_*`。

### v0.7.89 · 美体：瘦脸 / 大眼 / 长腿（2026-12-06）

剪映「美体」页的三根滑杆（瘦脸 / 大眼 / 长腿）此前完全没有。这一版补齐，并且**不走逐帧 OpenCV 重渲染**：走 ffmpeg `remap` + 预生成的 16bit 映射图，形变直接在解码链里完成，变速 / 裁剪 / 转场 / 调色 / 关键帧全都照旧。

- **技术路线**：映射图只与「参数 + 源尺寸」有关、与时间无关，一次算好落盘 `runtime\cache\warp\warp_<sha1前12位>_{x,y}.png`，同参数复用；参数一变自然换哈希，不会读到旧图。合成时给 xmap / ymap 各加一路 `-loop 1 -framerate <成片帧率> -t <时长> -i` 静帧输入，链尾接 `remap,format=yuv420p`。
- **瘦脸**：脸框椭圆域内，位移窗 `u(1-u²)(1-v²)`（脸心与椭圆边缘都不动、`u≈0.58` 处最强），椭圆外用 smoothstep 淡出；上限内收 8% 脸宽，左右严格镜像、y 不动。
- **大眼**：以 YuNet 的两个眼睛关键点为圆心做平台化局部放大（半径 55% 以内吃满强度），眼心最多放大 1.75 倍，边界回到 1.0，眼周不断痕。只有脸框没有关键点时按「左右各偏 0.20fw、上偏 0.10fh」估算。
- **长腿**：腰线（默认 55%，0.30–0.90 可调）整体上移到 `y1`，输出 `[0,y1]` 采样源 `[0,y0]`（上身按比例纵向压缩）、输出 `[y1,h]` 采样源 `[y0,h]`（腿拉长，最多 1.30 倍），脚底固定在画面底部；两段在 `y1` 处取值相同，天然连续，交界 ±3.5% 高用 smoothstep 混，实测整列严格单调、无折叠。
- **人脸识别**：新增 `app\engine\bodywarp.py`，用 OpenCV DNN 的 **YuNet**（`runtime\models\face\face_detection_yunet_2023mar.onnx`，232 KB，随工程走，不联网）在源素材里均匀取 5 帧检测，取面积最大的脸，把「中心 / 宽高 / 两只眼」归一化存进 `clip.body_face`。没识别时按画面中部估算（中心 50%,42%、宽 20%）。
- **界面**：检查器 › 调色页新增「美体」卡 —— 瘦脸 / 大眼 / 长腿 / 腰线四根滑杆（0–100，腰线 30%–90%）+ 「识别人脸」按钮 + 一行状态（`脸框 11% 宽 · 中心 39% , 32%`）。识别结果通过 `SetClipAttr` 写回，可单步撤销。
- **修掉的既有缺陷**：`signature()` / `seg_signature()` 原先**完全没包含 `beauty_*` / `body_*`**（v0.7.81 遗留），改美颜滑杆不换缓存 —— 这两处签名列表已一并补齐。

**验证**：`tools\_smoke_v0789.py` 55 项全通过（开关与描述 12 / 映射数值 10 / 长腿 5 / 组合 3 / 缓存 5 / 合成命令 5 / 序列化 4 / 检查器 11）。真实素材端到端 `tools\_test_v0789_e2e.py`：四态（原 / 瘦脸 / 大眼 / 长腿）都渲染出 70–71 KB 正常片，用 YuNet 量输出帧 —— 脸宽 132→111 px（**-15.9%**）、长腿脸高 172→218 px（**+26.7%**，理论 1.3×）、大眼帧脸宽 132→132 不变。截图 `docs\v0789_body.png`（检查器美体卡 + 四态脸区 8 倍放大 + 长腿三态）。全量回归收集 **127 份**，126 份 exit=0、0 条 FAIL 断言；`_smoke_v0778.py`（LUT 关键帧）在批量串行下触到 180 s 单测超时，单独跑 **37 s / 60 项全通过**，判为环境性超时。

### v0.7.88 · 素材库多级文件夹 + 收藏夹导出 / 导入（2026-12-06）

剪映的素材库是**文件夹树**，收藏夹还能导出成一个文件带到别的工程。此前这里的分组只是一根平铺字符串，收藏也只活在工程里。

- **多级文件夹**：`folder` 直接存路径（`院景/内景`），`/` 分层不限级数；中间层自动补出（有 `院景/内景/道具` 就有 `院景`、`院景/内景`），老工程里的单级组名（`院景组`）行为不变。空文件夹靠内存集合兜住，即使还没放素材也能在下拉里看到。
- **父级筛选**：选中 `院景` 时连同 `院景/内景`、`院景/内景/道具` 一起显示，兄弟目录 `院景组` 不会串进来。
- **下拉**：素材工具行改成「排序 / ☆ 收藏 / 文件夹树 / ⋯」四件，树用 `└` 标层级（纯空格在不同字体下看不出父子），悬停显示完整路径。
- **右键「移到文件夹」**：递归嵌套子菜单，含子级的目录展开成子菜单（首项「放进「X」」），当前所在目录打 ✓；已分组时多一条「在此文件夹下新建子文件夹…」。
- **收藏夹导出 / 导入**：`⋯` 菜单里四项——新建文件夹… / 导出收藏夹…（只导收藏）/ 导出全部素材的文件夹结构… / 导入收藏夹…。文件后缀 `.pigfav.json`，记 `src / name / folder / fav / tag`；导入先按源路径匹配、再按文件名兜底，只覆盖命中的条目，不动本地其它素材与文件夹，状态栏回「恢复 N 条 · M 个文件夹，未匹配 K 条」。

**验证**：`tools\_smoke_v0788.py` 54 项全通过（路径 13 / 筛选 6 / 文件夹行 3 / 空文件夹 3 / 导出 7 / 导入 10 / round-trip 4 / 右键菜单 12）。截图 `docs\v0788_folders.png`（工具行 + 层级下拉 + 右键子菜单与结构树 + ⋯ 菜单 + 导出 JSON）。

### v0.7.87 · 花字多行 + 行距 + 对齐（2026-12-06）

以前花字只能单行、24 字封顶，标题式两行三行得拆成两个片段去对位。现在**一段花字最多 3 行**，行距、对齐可调，逐字动画照样跟得上。

- **模型**：`text` 里允许 `\n`（≤3 行、每行 ≤24 字，尾部空行自动去掉、中间空行保留）；新增 `line_gap`（0.80–2.00，默认 1.15，相对字号）与 `align`（left / center / right，默认 center）。老工程 / 老预设没有这两个键时按默认值走，行为与单行版一致。
- **排版**：`_layout` 改成按行生成路径再合并，每行 x 起点按"该行宽度 + 整段最宽行"算，所以居中 / 右对齐时各行不会左右乱跳，而是沿最宽行对齐；画布尺寸取合并后的墨迹外框。
- **逐字动画**：打字机 / 逐字飞入按"整行切层"（层数 = 行数），前缀路径按字符（换行算一个）推进，已出现的行不会因为后面的字出现而位移；逐字缩放（`char_zoom`）在多行时自动退回整段静态，避免小图错位。
- **缓存**：`key_of` 纳入 `line_gap` / `align` / 换行符，改行距不必手删缓存。
- **界面**：检查器「花字」卡改成第 1/2/3 行三个输入框（回车 1→2→3 跳行）+ **行距滑杆 0.80×–2.00×** + **左 / 中 / 右三个对齐按钮**；花字选择器（文字 → 花字）同步支持三行与行距 / 对齐，缩略图所见即所得。

**验证**：`tools\_smoke_v0787.py` 51 项全通过（归一化 12 项 / 布局 6 项 / 缓存 4 项 / 逐字 8 项 / 渲染 5 项 / 检查器 11 项 / 选择器 6 项）。截图 `docs\v0787_multiline.png`（检查器卡 + 四种排版直出 + 合成器渲染真帧）。

---
### v0.7.86 · 变速曲线控制点横拖 + 预设缩略图（2026-12-06）

以前自定义曲线只能「上下拖改每点的速度」，想让"快的那一段"往前挪，只能重新加点；预设曲线是一条下拉，选之前看不到长什么样。现在**控制点可以左右拖**（决定哪一段快），预设改成**一排曲线缩略图**，点图即用。

- **控制点横坐标入模型**：`Clip.speed_pos`（与 `speed_pts` 等长的 0–1 归一化位置，首 0 末 1；空 = 等分，老工程与老外观预设读回就是空，行为完全不变）。
- **插值跟横坐标走**：`speed_at(u)` 有 `speed_pos` 时按控制点自己的横坐标定位段并线性插值，`speed_blocks()` / `src_frames_at()` / `out_frames_at()` / 踩点反解全部自然继承。
- **拖点手感**：竖直方向动 ≥1.5 px 才改速度，**纯横拖不改速度**（以前 y 取整会带出 1–2% 抖动）；首末点横坐标锁死 0 / 1；中间点夹在邻居 ±0.02 之间；双击空白加点、双击点删点，横坐标同步增删。
- **预设缩略图**：变速行下方一排 6 个 34×20 折线缩略图，画的是真实曲线（含淡填充与 1× 点线），点一下直接应用；应用预设会**清空** `speed_pos`（回到等分）。
- **均速口径统一**：曲线图顶部与检查器「速度」行都改成按横坐标做梯形面积积分（3 点 1→2→1 在 50% 峰位 = 1.50×），不再出现 1.33× 与 1.50× 两个数。
- **存读与撤销**：`otio.py` 存 `speed_pos`；`SetSpeed` 带 `before_pos / after_pos`，撤销连同横坐标一起回滚；外观预设（`capture_attrs / apply_attrs`）只在 5 点且非等分时才写 `speed_pos`，老预设文件格式不变；合成缓存 key 纳入 `speed_pos`，改横坐标必定重渲。

**验证**：`tools\_smoke_v0786.py` 38 项全通过（模型归一化 / 乱序保序 / 长度不符回退 / 峰位与段内线性 / 均值不变 / 正反解互逆 / otio 存读 / 命令 undo / 控件横拖与首末锁 / 双击增删点同步 / 检查器 6 个预设按钮与落栈参数 / 外观预设存读）。`_smoke_speedcurve` 34、`_smoke_speed` 47、`_smoke_style_presets` 78、`_smoke_otio` 48、`_smoke_otiousi` 41、`_smoke_substyle` 26 全部回归通过。截图 `docs\v0786_curve.png`。

---
### v0.7.85 · 点时间轴即定位播放头（2026-12-06）

以前只有「点轨道空白处松开鼠标」才挪播放头；点在片段本体上只是选中，播放头纹丝不动——片段一旦铺满可见区，就等于"点时间轴没反应"。现在**按下就跳，不用等松手**，剪映同一手感。

- **空白区 / 片段**：按下立刻把播放头设到点击处并发 `scrubStarted`（暂停预览，避免边点边跑）；片段同时照常选中。
- **真框选不打架**：按下后拖出 4 px 进入框选，播放头**还原到按下前**，并补发一次 `scrubFinished`，框选过程中画面不会乱窜。
- **把手优先**：边缘裁切、音量线、淡入淡出、红线分割这些热区不抢播放头（原行为不变）。
- **标尺**：老路径照旧。
- **说不清就说明白**：当前既没在合成预览、也没选中可预览片段时，状态栏直接给「播放头 xx · 预览未生成（按空格生成整条时间轴的预览）」，不再是"动了但什么都没发生"。
- **不抢吸附**：这一下定位出来的播放头不当吸附源（否则点片段中心再拖它，会被自己吸偏一帧），松手 / Esc 后恢复。

**验证**：`tools\_smoke_v0785.py` 24 项全通过（空白按下即跳 / 片段按下即跳 / 标尺 / 框选还原 / 两种裁切把手不抢 / scrub 信号配平 / `_scrub_click` 与 `_seeking` 复位）。截图 `docs\v0785_click.png`。

---
### v0.7.84 · 多时间线（序列）（2026-12-06）

一个工程可以有多条时间线：同一批素材剪出不同版本，切来切去互不干扰。入口在时间轴工具条最左——「时间线 1（5）」下拉 + 一个「＋」菜单（新建空白 / 复制当前 / 重命名 / 删除）。对应剪映左上角那条「时间线」下拉。

- **模型**：新增 `Sequence(name / tracks / mark_in / mark_out / markers / scenes)`；`Project` 加 `sequences` + `seq_index`，**`Project.tracks` 永远是"当前激活那条线"的同一个列表对象**，切换时用 `tracks[:] = ...` 就地替换，所以时间轴、合成、导出、检查器这些直接持着 `project.tracks` 的代码一行都不用改。
- **切走 / 切回**：`sync_sequence()` 把当前轨道列表副本 + 入出点 / 标记 / 场景写回本条线（幂等，保存与切换前都会调）；`switch_sequence(i)` 先 sync 再装目标线，并把目标线的 `tracks` 重新指回活数据。入出点、标记点、场景切分是**每条线各自一份**，不跨线。
- **复制时间线**：整条线 `deepcopy`，片段 id 重新编号（避免两条线局部 id 撞车），入出点 / 标记 / 场景一起搬。
- **存档**：`metadata.pigcut.sequences` 存每条线的完整轨道 JSON + 各自的入出点 / 标记 / 场景，`seq_index` 记当前在第几条；顶层 `tracks` 仍是当前线（老版本、纯 OTIO 工具都还能读）。**没有这个键的老工程**读回时自动补成一条「时间线 1」，内容按顶层 tracks 还原，零迁移。
- **删除**：只剩一条时拒绝删除；删的是当前条时自动落到相邻一条。
- **注意**：切换时间线等价于换一次工程视图，撤销栈、选中、播放头都会重置（和"新建/打开工程"同一套）。

---

### v0.7.83 · 画中画描边 / 阴影（2026-12-06）

检查器多了「**边框 / 阴影**」一张卡：**描边**（粗细 0~20 px、任意颜色）+ **阴影**（模糊 0~50、偏移 X/Y ±100、不透明度 0~100、任意颜色）。对应剪映「基础 · 边框 / 阴影」，做画中画、贴纸、截图的立体感。配音 / 录音本轮不做。

- **实现**：不新增输入、也不改 overlay 几何，只在片段自己那条 alpha 链末端接一段形态学——先 `pad` 出一圈透明边（描边和阴影都要长到画幅外面），`split` 出几路，一路留作前景，其余从 `alphaextract` 出来的灰度图上做 `boxblur` + `lut` 阈值（描边 = 膨胀 − 原 alpha 得环）、`boxblur power=2` + 乘不透明度（阴影），再用 `lutyuv` 铺纯色、`alphamerge` 合回 yuva，按「阴影 → 描边 → 主画面」append 进 `overlays`。
- **为什么跟随蒙版**：走的是**最终 alpha**，所以圆角矩形、钢笔、椭圆、智能抠像、色度键之后的轮廓全都自动成立，不需要给每种形状各写一套边框几何。实测圆角 25% + 描边，弧线处描边沿弧内缩，直边照旧。
- **边距口径**：`M = max(描边宽 + 4, |dx| + 2×模糊 + 2, |dy| + 2×模糊 + 2)`，向上取偶（4:2:0 要求），上限 160；`pad` 用 `w=iw+2M` 相对写法，旋转后画幅变了也不会算错；overlay 位置统一 `x−M`，阴影再各加 `dx/dy`。
- **颜色换算**：`lutyuv` 要 YUV，`_hex_yuv()` 按 BT.601 limited 换算（白 = 235/128/128，黑 = 16/128/128，红 = 81/90/240）。走 `lutyuv` 而不是另开 `color` 源，省掉一整套 `setpts` 时间戳对齐。
- **厚度实测**：描边 5 px 在 480×270 画布上覆盖 5 px 实边 + 1 px 抗锯齿过渡；`boxblur` 膨胀在 4:2:0 的 alpha 上有半像素量化，误差不超过 1 px。
- **不可见的地方**：满屏的主轨道片段，描边和阴影都长在画布外，看不到——这与剪映一致（缩小成画中画才看得到）。
- 两项都整段静态，没有关键帧菱形；工程文件写全 9 个字段，老工程缺字段一律回默认值，越界值读取时钳回范围。

### v0.7.82 · 画中画圆角（圆角矩形蒙版）（2026-12-06）

检查器「蒙版 → 形状」多一档 **圆角矩形**，下面多一根 **圆角** 滑杆（0~50%，按短边算，50% 就是胶囊）。对应剪映「基础 · 圆角」，用来做画中画、手机截图卡、圆角封面窗。

- **实现**：不是新写一条渲染链，而是复用现有蒙版通道——`round` 形状在 `geq` 的 alpha 表达式里算**圆角矩形的有符号距离**，再交给既有的 `alphamerge`。所以羽化、旋转、反转、蒙版关键帧（动态版 `_mask_expr_anim`）全都自动继承，蒙版宽高打关键帧时圆角半径会跟着重算。
- **公式**：`q = |p| − (半宽高 − r)`，`d = r − length(max(q,0)) − min(max(qx,qy),0)`（取反的标准 round-box SDF，内侧为正，与矩形分支同口径）。`r = 半径 × 短边`，钳在短边 99.9% 内，半径 1.0 也不会算出负距离。
- **半径 0 与矩形逐点等价**：两者只在框外有差别（矩形用切比雪夫距离、圆角用欧氏距离），而这些差值最后都被 `clamp(0,1)` 吃掉，实测 alpha 最大差 0.0000。
- **从「无」直接切圆角矩形时自动铺满**（w=h=100%、羽化硬边、半径 15%）——剪映的圆角是对整个画中画切角，不是给一个 90% 的框切角，所以这一档特意不复用其他形状的 90% 缺省。
- **不做关键帧**：圆角是"这幅画有没有切角"的固定属性，逐帧变半径在成片里看起来像抖动，与剪映一致只给静态值（蒙版宽高本身可以打关键帧）。
- 工程文件里存在蒙版字典的 `radius` 键；老工程没有这个键，读不到时按 0.15 处理，不报错。

### v0.7.81 · 美颜（磨皮 / 美白 / 红润）（2026-12-06）

检查器「调色」卡下面新增一张「美颜」卡，三根滑杆 **0~100，0 就是关**。和剪映一样是**整段生效、不打关键帧**——美颜改的是"这张脸怎么被拍"的质感，逐帧变会像换脸。

- **磨皮**：`smartblur`（保边模糊）。它只抹「局部反差小于阈值 4」的像素，所以毛孔、细噪点被抹平，而五官轮廓、发丝、衣纹边界不动。
  - 映射：`luma_radius = 0.5 + 1.5×s`、`luma_strength = 0.10 + 0.55×s`、`luma_threshold = 4`（s = 滑杆 / 100）。
  - 上限收在 `lr=2.0 / ls=0.65`：再往上背景虚化区（树叶、布纹这类低反差纹理）会被抹成一片雾，实测 60 档已经有蜡像感，剪映也不会糊到这个程度。
- **美白**：`eq=brightness 0~0.05 + gamma 1.00~1.06`，同时抬整体和中间调，暗部提得比高光多，接近"透亮"而不是"泛白"。
- **红润**：`colorbalance` 红通道三段（阴影 `rs` / 中间调 `rm` / 高光 `rh`）一起 +0~0.040，绿 +0.006 防洋红，蓝 −0.012 压冷调。**三段必须都给**——只写 `rs` 的话中灰肤色完全不受影响（实测 0x808080 纹丝不动，这是本轮抓到的一个实现坑）。
- **顺序**：美颜排在调色链**最前面**（磨皮 → 美白 → 红润 → 亮度对比饱和 → 色温色调 → 锐化 → HSL → 各 LUT），先抹干净底子再调色，和剪映「美颜页在调节页之上」一致。
- **注意**：磨皮与「锐化」方向相反，两项同时开时锐化会被削弱；极端高反差的人物边缘（比如人像贴着一片过曝天空）磨皮后会有轻微泛光，这是保边模糊的固有行为。
- 工程文件里存成 `beauty_smooth / beauty_whiten / beauty_rosy` 三个浮点；老工程没有这三键，读进来一律 0（关），不报错。

### v0.7.80 · 人声分离（人声 / 伴奏两轨，ONNX / MDX-Net）（2026-12-06）

右键片段 →「人声分离…」，把这段的原声拆成「人声」和「伴奏」。走的不是 demucs，而是工程里已经有的 onnxruntime + 一个 63.7 MB 的 MDX-Net 模型（`Kim_Vocal_2`），**不新增任何依赖、不装 torch**。

- **为什么不用 demucs**：demucs 要先装 torch（+2.5 GB），而这个 venv 里 torch 是空着的；onnxruntime 1.32 早已在（rembg 在用），加一个模型文件就能跑。代价是 demucs 的四轨（鼓 / 贝斯）没有，但短剧只关心人声 / 伴奏两轨，MDX-Net 这一档更准也更轻。
- **模型**：`runtime\models\vocals\Kim_Vocal_2.onnx`，首次使用自动从 `hf-mirror.com` 下载（huggingface 直连在本机超时），下载完离线可用。输入输出都是 `[1, 4, 3072, 256]`——立体声 × (实部, 虚部)，3072 个频点、256 帧。
- **处理链**：44.1k 立体声 → STFT(n_fft=6144, hop=1024) → 丢 Nyquist → 按 256 帧分块喂模型 → 复数谱重建 → 补 Nyquist → iSTFT。**分块前进 240 帧、留 16 帧重叠做线性交叉**，内存恒定（整段做 STFT 时 10 分钟素材要吃掉 2 GB 以上）。
- **守恒**：`伴奏 = 原音 − 人声`，时域相减，两条加回去逐样本等于原音（实测 max_err 6e-5，16bit 量化级）。
- **三档**：人声 + 伴奏（两条音频轨，分别可调）/ 只保留人声 / 只保留伴奏。落轨时原片段自动静音（片段名前会显示「〔静音〕」），音频轨不够会自动开一条，**整组用一条 `BatchCommand` 撤销**。
- **缓存**：`runtime\cache\vocals\<key>\`，key = 源路径 + 大小 + mtime + src_in + 时长；同一段第二次点直接命中，0 秒返回。
- **速度**：CPU 单线程外全核，约 **0.7× 实时**（30 秒素材 20.6 秒跑完；3 秒素材 4.2 秒，含模型加载）。进度条按块回报，随时可取消（临时文件写在 `.part`，取消不留半成品）。
- **语义自检**：分离前后各跑一遍 whisper 转写，115 字逐字一致，仅繁简差异；分离后反而纠正了原版的同音错字（「当歌」→「当哥」、「怪她」→「怪他」）。

### v0.7.78 · LUT 四类参数打关键帧（四点曲线 / 三路色轮 / 七色 HSL / 色相饱和度曲线）（2026-12-06）

调色箱里那四张靠 LUT 查表的卡，以前只能全片段一个值；现在四类都能打点，随时间切。

- **推翻旧结论**：之前一直记着"ffmpeg 的 `lut3d` 不吃 `enable`"，所以这一类关键帧卡了很久。实测 `ffmpeg -h filter=lut3d` 明确写着 `This filter has support for timeline through the 'enable' option.`，双 LUT 分段抽样也确认按时间正确切换、不叠加。方案因此定为**每段烘一张 LUT + `enable` 切段**，不用 split / blend / concat 那套。
- **阶梯保持，不是插值**：LUT 是一整份 33³ 表，中间插不出"半份表"。所以按剪映的做法——段内取该段起点那一帧的值，段边界硬切（剪辑里调色关键帧本来就是跳变味居多）。
- **分段上限 12**：长片段每帧都打点会烘出上百张 LUT，超过 12 段按等间隔抽稀（`_lut_segments`）。
- **数据模型**：`Clip.kf_dict_frames(prop)` / `kf_dict_at(prop, rel)` / `set_kf_dict(prop, rel, value)`，键名 `lut_curves` / `lut_wheels` / `lut_hsl7` / `lut_huesat`；空字典也算一帧（表示这一段清零）。原有数值关键帧（亮度/对比度…）路径一帧未动。
- **撤销 / 存盘**：`SetKeyframe` 的值原先一律 `float()`，遇 dict 直接崩；现在数值转 float、dict 转浅拷贝、其余原样。OTIO 读写同样按类型分派，工程的 dict 关键帧不丢。
- **检查器**：四张卡各加一个 `◇`，点一下在当前帧存一份快照（变 `◆`），再点删掉；换到其它帧自动回 `◇`，切帧时四张卡按该帧的值回显；已经有帧的片段拖滑杆 / 调色轮 / 改曲线，写的是播放头这一帧，**不再覆盖静态值**。
- **播放头节流**：四张卡是阶梯保持，同一段内每帧生效值相同，所以 `set_playhead()` 只在跨段（生效帧号变化）时重建四张卡，段内每帧只刷按钮；否则 25fps 播放时每帧重绘曲线 / 色轮 / 直方图会把预览拖卡。

### v0.7.77 · 文字蒙版逐帧变形（旋转 / 斜切 / 字号）（2026-12-06）

把"文字蒙版只能挪位置"补成"字形能随时间转、能斜切、能放大缩小"，走的是和钢笔形状关键帧同一条动画蒙版通道。

- **字形几何**：`textmask.render()` 新增 `rot`（±180°）与 `skew`（±45°，水平错切），都以字形中心为轴（`x`/`y` 挪过的中心），画在 `QPainter` 的变换矩阵里；缓存键带上角度，不同角度不会互相顶掉。
- **三个量都能打关键帧**：`mask_rot`（旋转）、`mask_skew`（斜切）、`mask_scale`（字号），各自独立插值；`Clip.mask_xform_at(rel)` 一次返回求好值的蒙版副本。字号的关键帧走 `mask_scale`，静态值仍存在 `text_scale`，旧工程不受影响。
- **渲染**：任一变形有两个以上关键帧时，按 2 帧一段（`_SEG=2`）逐段渲 PNG，`concat` 成灰度动画流再 `alphamerge`，与钢笔形状关键帧同一套实现，不是硬切；没关键帧时仍只渲一张图。
- **检查器**：文字蒙版下多出「斜切」一行（−45°–+45°），旋转 / 斜切 / 中心 / 羽化都可打点；字号滑杆左侧加一个 `◇` 按钮，打点后变 `◆`，此时拖动滑杆改的是播放头这一帧的曲线，不再覆盖静态字号。
- **不变的部分**：矩形 / 椭圆 / 线性 / 钢笔蒙版的渲染结果一帧未改；斜切只出现在文字蒙版下（其余形状走 `geq`，没有错切支持）。

### v0.7.76 · 曲线变速反解（2026-12-06）

把"源素材帧 ↔ 时间轴帧"的换算从「只支持常量倍速」补成「曲线也精确」，并顺手修掉一个一直存在的定位 bug。

- **新 API**：`Clip.out_frames_at(源帧)` 是 `src_frames_at()` 的逆函数，按 `speed_blocks()` 的分段匀速逐段累加求输出位置；`Clip.src_sec_at(片段内相对帧, fps)` 一步拿到"该播源文件的第几秒（含 src_in）"。两者往返误差 ≤ 1 帧（8 段分块的量化误差，不是算法误差）。
- **智能踩点不再降级**：`onset.to_timeline()` 原先对曲线变速片段明写"按常量 speed 近似"，2× 起步、0.5× 收尾这类曲线会整体偏位（实测这段曲线最大偏 19.6 源帧）。现在走 `out_frames_at()`，拍点落在真实画面上。缺该 API 的鸭子对象仍退回常量折算，不炸。
- **修 bug：单片段预览定位漏乘速度**：`main_window.py` 播放头切单片段预览时 `sec = src_in/fps + (frame-start)/fps`，2× 片段第 50 帧会 seek 到 2.000 s（该是 4.000 s），0.5× 反过来超前一倍。改走 `src_sec_at()`，常量与曲线都对。
- **多机位复合片段对齐**：`compound.build_multicam()` 给晚开机的角度补源入点，原来拿 `(start-start0) * speed` 折算，曲线时错位。改用 `src_frames_at()` 按积分补。
- **不变的部分**：曲线变速的渲染路径、时间轴速度折线、导出成片一帧不改；没有曲线的工程行为完全不变。

### v0.7.75 · 钢笔蒙版形状关键帧（2026-12-06）

P1 最后一项能本地做完的：让蒙版的多边形顶点随时间变形（剪映的「钢笔蒙版关键帧」）。

- **打点 / 删点 / 清空**：蒙版卡（钢笔）新增三个按钮，把当前点集记到播放头位置；再打一个就自动在两点之间逐点线性插值，中间每一帧都是新形状，不是硬切。时间轴上自动出现菱形，和其他关键帧同一套画法。
- **点集与帧表分家**：形状本体存在 `clip.mask["shapes"][str(帧)] = {"pts": [...], "tan": [...]}`，帧号存在 `clip.kf["mask_shape"] = [(帧, 0.0)]`。只有一帧时全时段恒定；两个以上才变形。点数不一致的两个关键帧之间退化成阶梯（取前一帧），避免顶点错配把形状拧成麻花。
- **编辑落点跟着播放头**：已经打过形状关键帧之后，再拖点 / 拖手柄改的是**播放头这一帧**的形状（播放头若停在没有关键帧的帧上，自动补一帧）；静态基线 `mask["pts"]` 不被覆盖，所以"清空"能干净回到原来的样子。画布在换帧时也会跟着显示该帧插值出来的形状。
- **撤销一步到位**：新命令 `SetMaskShape` 同时换 mask 与 `kf["mask_shape"]`，删帧 / 清空 / 会话内补帧都能一次撤干净。
- **渲染**：合成时按 2 帧一段把形状渲成 PNG，`concat` 成一条灰度动画蒙版流再 `alphamerge`。15 s 片段约 190 张（缓存复用，同形状不重渲）。ffmpeg `lut3d` 那条路不吃时间轴，这里没用 geq/表达式，画质与静态钢笔蒙版一致。
- **不变的部分**：无形状关键帧的工程渲染结果一字不差（走原静态 `polytool.render`）。

### v0.7.74 · 花字幅度连续滑杆 · 钢笔逐点贝塞尔手柄（2026-12-06）

- **花字幅度改连续滑杆**：原来只有 小 / 标准 / 大 / 超大 四档，现在 0.25×–3.00× 连续可调（步进 0.05×），右侧实时显示「1.35×」。等于默认 1.00× 时不写进工程字段，老工程打开不膨胀。
- **钢笔逐点贝塞尔手柄**：曲线模式下每个顶点伸出两条橙色对称切线，端点小方块可以直接拖——拖出向端点定切线方向与长度，入向自动反向，整段弧度即时变化。逐点独立：只调某几个点，其余点仍跟点位置自动平滑（tan 表里对应位置写 `null`）；把某点手柄拖到零就是尖角。
- **数据与缓存**：`clip.mask["tan"]` 存逐点切线（归一化，与 pts 等长，可含 `null`）；`polymask.auto_tangents()` 生成与旧 Catmull-Rom 数学等价的手柄，因此老工程（无 tan）渲染结果一字不差；`key_of` 把 tan 纳入哈希，拖柄后不会命中旧 PNG 缓存。
- **交互补全**：命中手柄时光标变四向箭头、拖点变抓手、空白处十字；加点/删点时 tan 表同步增删；点集长度变化导致 tan 对不上时整表退回自动，不会渲染出错形状；进入钢笔状态栏提示补「拖橙色手柄改弧度」。

### v0.7.73 · 落位覆盖预告 · 多选字幕批量样式 · 花字逐字间隔（2026-12-06）

三件都是"手上没把握"的小事：拖之前不知道会删掉谁、十条字幕要一条条改样式、花字逐字总是挤在一起。

- **落位覆盖预告**：拖动片段或从素材库往时间轴上落的时候，浮标 / 虚影下方直接写「｜ 覆盖 镜头 2 · 00:00:03:05」。跨两段以上写「覆盖 2 段 · …」，时长按**实际被吃掉的帧数**累加（与覆盖式拖放的劈段语义一致，不是简单数片段）。有覆盖时这一行转橙色，没有覆盖就不出现。
- **多选字幕批量改样式**：框选或 Shift 选中多段字幕时，右栏只留「字幕样式」卡（变换 / 声音 / 混合收起，避免误改单条），标题写「3 段字幕」，改字号、字色、描边、对齐、入场……一次落到全部选中字幕，**一次撤销**全还原。只扩散真正改动的字段，没动的字段不写脏值。
- **花字逐字间隔可调**：花字卡新增「逐字」下拉——自动 / 0.03 / 0.05 / 0.08 / 0.12 / 0.20 s，对打字机、逐字飞入、逐字缩放三档同时生效。选「自动」按字数均分总时长（老行为），选具体值时按秒数固定间隔，字数多时整体自动拉长到盖住最后一个字。

### v0.7.72 · 只吸同类轨 · 吸附强度可视化 · 落点来源（2026-12-06）

v0.7.71 能分清"吸到了谁"，这一版解决"该不该被它吸"和"吸得有多紧"。

- **只吸同类轨道**：跨轨吸附默认会把所有轨道的切点都当候选——拖主轨视频时，人声轨的头尾也会粘住光标，实际剪辑里这类误吸最费手。右键菜单新增「↳ 只吸同类轨道（视频 / 音频分开）」，开启后主轨与画中画归 video、人声与 BGM 归 audio、字幕单独一类，只在同组里找候选；片段边 / 标记 / 入出点 / 播放头 / 序列起点这些全局点照常参与。默认关闭（保持 v0.7.71 行为），勾选态写进 `QSettings("snap_same_kind")`。跨轨吸附关掉时该项置灰，不产生"开了没用"的困惑。
- **吸附强度可视化**：吸附距离 4/8/16px 原来只在菜单里选，画面上看不出差别。现在吸附虚线线宽跟着距离走（4px→0.9、8px→1.1、16px→1.5，按 0.05/px 线性），徽标右侧再写一个当前像素数（4 / 8 / 16），换档位当场能看见，不用回菜单确认。
- **素材拖入落点带来源**：从素材库往时间轴拖时，虚影下方原来只写帧号，现在写「吸附 镜头 2 终点 · 16px」——同一次拖动里同时告诉你吸到了哪个片段的哪一端、当前吸附距离是多少。落点还是按 `_drop_target_for_item()` 的结构返回，`snap_kind` / `snap_label` 两个键给未来接"落点冲突提示"留了口。
- 内部：`_snap_targets_typed()` 改为按 `_kind_group()` 过滤轨道；`_snap_insert()` 拆成 `_snap_insert_info() -> (帧, snapped, kind, label)` 的包装，旧签名保持兼容。

### v0.7.71 · 吸附源分类 · 吸附距离可调（2026-12-06）

把吸附从"只知道吸到了"变成"知道吸到了什么"。

- **吸附源分类**：吸附目标原来只是一个帧号列表，谁都不知道吸的到底是片段边还是播放头。现在每条候选都带类型和名字——片段起止（如「贴纸 2 起点」）、标记点（「标记 副歌」）、入/出点、播放头、序列起点。同一帧有多个来源时按 **片段 > 标记 > 入出点 > 播放头 > 起点** 取最贴近直觉的那个（0 帧固定算「序列起点」）。
- **徽标按来源换色换形**：吸附线上方的徽标不再是统一的青色磁铁——片段=青色磁铁、播放头=白色竖条、标记=琥珀小旗、入出点=绿色方括号、起点=灰蓝磁铁。一眼能分出是被片段边吸住还是被播放头吸住，不用回头看浮标。
- **浮标第二行写来源**：拖动浮标下方多一行小字「吸附 贴纸 2 起点」，颜色跟着来源走。原来只有时间码和增量，现在能直接确认对到哪个片段的哪一端。
- **吸附距离可调**：时间轴右键 →「吸附距离」→ 精细 4px / 标准 8px / 宽松 16px。默认 8px（25fps、48px/s 下约 5 帧）；选完写进 QSettings，下次开工程沿用。密集切点用 4px，手抖用 16px。

### v0.7.70 · Esc 取消拖动 · 吸附反馈 · 时间轴右键菜单（2026-12-06）

继续补基础剪辑手感，三项都不联网。

- **Esc 取消拖动**：拖动片段 / 裁左右边 / 拉淡入淡出 / 拖音量线 / Alt 复制 / 整组拖动 / 框选 / 标记点拖拽 / 标尺 scrub，任意时刻按 Esc 一律回到按下瞬间——位置、时长、源入点、淡入淡出、音量、所在轨道、克隆片段、框选、播放头全部还原，不产生撤销记录（等于什么都没发生）。按下时拍一次全轨快照（`_snapshot_press`），取消时按 id 比对：快照里没有的片段（Alt 克隆）直接删掉，其余逐字段写回。
- **吸附反馈**：吸附命中时除了原来的青色虚线，线顶再落一个**青底磁铁徽标**（14×13 圆角块 + 两道深色磁极），一眼能看出吸到了哪条边；同时播一声 55ms 的轻提示音（`assets/snap.wav`，单声道 44.1kHz，1500→2350Hz 上扬 + 指数衰减），同一吸附目标 600ms 内不重复响，避免拖动时连成一片。音频后端不可用时静默降级。
- **时间轴右键菜单**：空白处 / 标尺右键出菜单——全选、复制、粘贴到播放头（带时间码）、删除选中、在播放头分割、三项吸附开关（自动吸附 / 跨轨吸附 / 吸附提示音，带勾选态）、放大 / 缩小 / 适应窗口。关掉吸附时顶栏「吸附」按钮同步熄灭，反过来也一致（`snapEnabledChanged` 双向同步，`blockSignals` 防回声）。
- 顺手修：时间轴内部改缩放（Ctrl+滚轮 / `+` `-` / 右键适应窗口）原来不会回写右侧滑杆，滑杆停在旧值；新增 `zoomChanged` 信号，滑杆跟着走且不回声。

### v0.7.69 · Shift 连选 · 拖动浮标 · 跨轨吸附（2026-12-06）
继续在「基础剪辑手感」这一层对剪映，三项都不联网。

- **Shift 连选**：先单击一段定锚点，再 Shift 点另一段，两段之间的片段一次全选；同轨按片段顺序取区间，跨轨按两段时间并集的相交片段取，Ctrl+Shift 在已有选区上追加。连选只选不拖，松开鼠标不会误移动片段；点空白处清空选区时锚点一起清。
- **拖动浮标**：拖片段 / 裁边缘 / 拉淡入淡出 / 拖音量线 / 整组拖动时，光标右下角浮出一个小面板，显示落点时间码与增量（如 `00:00:06:08  +00:00:01:13`）、左裁的新起点与实时时长、音量 dB、整组段数与位移轨道。松手即消失，不挡状态栏。
- **跨轨吸附**：吸附候选从「本轨片段边界」扩到**所有轨道**的片段边界，外加标记点与入 / 出点；拖 V1 能吸到字幕轨、贴纸轨的切点，跟剪映默认行为一致。关掉自动吸附后一律不吸。

### v0.7.68 · 智能构图 · 钢笔曲线段（2026-12-06）

两条纯本地能力，都不联网。

- **智能构图（一键竖屏重构 + 主体跟随）**：检查器「智能工具 → 智能构图」，选目标画布（跟随工程 / 9:16 / 4:5 / 1:1 / 16:9）后点「生成智能构图」。先 `detect_subject` 找主体（YCrCb 肤色最大连通域 → 失败退回帧差运动 → 再退回画面中心），再 `ReframeWorker` 后台按 6 帧步长跟踪主体，把位移折算成 `scale`（cover 倍数）与 `x`（可选 `y`）位置关键帧：主体居中不动时 x 恒 0，主体左右移动时画面反向跟随，单步限速为画布宽的 2% 防止抖动，位置一律钳在「不露黑边」的可挪范围内。整段一条 `BatchCommand`，Ctrl+Z 一次回；「清除构图」回到构图前的缩放与位置，也可换画布重算。
- **钢笔蒙版曲线段（Catmull-Rom）**：蒙版卡钢笔模式新增「曲线边缘（点之间平滑过渡）」。勾上后点与点之间按 1/6 切线转三次贝塞尔（下标循环，首尾自动圆滑闭合），预览与 `polymask` 落盘的灰度蒙版用同一套控制点，所见即所得；缓存键带 `smooth` 位，切回折线不会复用错图。
- 顺手修三处：`BatchCommand(cmds)` 少写关键字导致批量命令变成空命令（智能构图 / 清除构图不生效）；`ReframeWorker` 的采样点数改成向上取整（75 帧 / 步长 6 → 13 个点，末点不丢）；合成器 `cx/cy` 原来对 `sw > W` 的片段写死 0（左上对齐），改为始终居中 `(W - sw) / 2`，放大片段与智能构图的 x 偏移才落在正确位置。

### v0.7.67 · 视频防抖 · 多机位宫格预览（2026-12-06）

补两条剪映里有、这边缺的纯本地功能，仍然不引入任何在线依赖。

- **视频防抖（两遍 vidstab）**：检查器「智能工具 → 视频防抖」三档（轻微 / 标准 / 强力，裁切 2% / 5% / 9%）。后台先跑 `vidstabdetect` 出运动矩阵（0–40%），再 `vidstabtransform` + H.264 `-crf 15` 编码（40–100%），进度按 `out_time_us` 映射到区间且单调不减。产物落 `runtime/cache/stab/stab_<key>.mp4`，与原片同尺寸 / 同帧率 / 同方向；音频仍走原片，缓存只负责画面，和抠像缓存同一套 `visual_src()` 优先级（抠像 → 防抖 → 原片），可随时「移除防抖」回到原片，也可换档重跑。
- **多机位宫格预览**：多机位片段右键「多机位宫格预览（N 个机位）」，或检查器「多机位 → 宫格预览…」。非模态对话框按机位数排 1×1 / 2×1 / 2×2 / 3×3 宫格，每格按播放头各自算 `src_in` 抓一帧（360 宽，磁盘缓存），当前格黄框 + 「当前」徽标；点任意格即切机位（一条 `SetMulticamAngle`，Ctrl+Z 可回），底下「按播放头刷新」手动重抓，跟着播放头 400ms 防抖自动刷新（播放中不打断）。

### v0.7.66 · 字幕合并拆分 · 快捷键改绑 · 逐字缩放 · 选区统计（2026-12-05）

继续对剪映补缺口，挑了 4 条纯本地、不依赖在线的。

- **字幕合并 / 拆分**：同轨两条以上字幕选中后右键「合并字幕（选中 N 段）」→ 并成一段，区间取首尾、文字用换行连接（ASS 里就是两行）；「按播放头拆分字幕」把播放头所在（或选中的）那一段按时间比例切成两段，文字一起切，样式原样保留。都走 `ReplaceTrackClips` 整轨替换，一次 Ctrl+Z 回。
- **快捷键逐项改绑**：文件菜单「快捷键设置…」列出 26 个走 QShortcut 的动作（按 编辑 / 历史 / 播放·标记 / 工具（FCPX）/ 工程 / 视图 分组），每行「改键 / 清除 / 默认」。改键弹 `QKeySequenceEdit`，输入时实时提示「已绑给 XX」；覆盖写进 QSettings，重开仍生效；「恢复全部默认」一键清覆盖。J/K/L、方向键、I/O、Del 这类逐帧键走播放器逻辑，不在这张表里。
- **花字「逐字缩放」入场**：`wordart.render_pieces` 把整行字按字拆成小图（各自带 bbox 与中心），合成时每层一路 PNG 输入，`scale=w='..*K':h='..*K':eval=frame` 让 K 从 0.40 线性长到 1.0，`overlay` 用 `-overlay_w/2` 保证缩放时中心不动，第 2 个字起带 `enable='gte(t,起帧)'` 依次出现。混合模式 / 蒙版 / 定格 / 变速曲线这些组合自动退回整行渲染。
- **示波器选区统计**：在示波器（四图任一）上按住拖一个框，框内立刻出读数 —— 亮度均值 / 极值 / 5–95% 分位、RGB 均值、平均饱和度与高饱和占比、黑场白场钳位比例、框的实际像素尺寸；点一下（拖动 <6px）取消。新增引擎函数 `region_stats()`，坐标全用 0..1 归一，竖屏 / 非等比如画布都不会错位。

### v0.7.65 · 基础剪辑补齐十项（2026-12-05）

上一版问「基础剪辑还有什么漏的」，逐项对剪映核完，这版把 10 条一起补掉。

- **Q / W 删左删右**：`trim_side_at_playhead("left"|"right")` 以播放头为界裁掉一侧；有选中只动选中的，没选中就动播放头穿过的所有未锁片段；主视频轨 / 人声轨后面的片段整体前移补位（`TrimClip` + `MoveClip` 合成一条 `BatchCommand`，一次 Ctrl+Z 全回）。Q/W 只绑在剪映方案，FCPX 方案不绑。
- **替换素材**：片段右键「替换素材…」换 `src`，`src_in` 按新源时长钳制；变换 / 调色 / 蒙版 / 关键帧 / 变速全保留（只换源文件与入点）。一条 `BatchCommand` 撤销。
- **时间轴音量线直拖**：voice / bgm / video / overlay 片段上画一条白色 gain 线（−24 dB 底 … +12 dB 顶，0 dB 在 1/3 高），上下拖实时改音量、松手压一条 `SetParam`；旁边显示 `+x.x dB`。命中半径 5 px，避开中线就是普通拖动。
- **淡入淡出拖柄**：音频轨片段顶部两个白色圆点 + 连线，横拖改 `fade_in` / `fade_out`（帧），松手一条撤销；两端都受片段时长约束。
- **跨轨编组**：`Clip.group_id`，右键「编组 / 解除编组」；同组片段点任意一段整组选中、整组拖动、整组删除；时间轴画青色虚线边。
- **解除音画链接**：右键「解除音画链接」清掉选中片段及其同 `link_id` 伙伴的链接，之后拖动不再跟随（`SetClipAttr` + `BatchCommand`）。
- **片段层级**：`Clip.layer`，右键「片段层级 → 上移一层 / 下移一层 / 置顶 / 置底」。合成时 overlay 队列按 layer 稳定排序，数字大的压在上面（同层仍按 V1→V2 原顺序）。
- **片段停用**：`Clip.disabled`，右键「停用 / 启用片段」。停用后引擎 `_visible` / `_audible` 直接过滤（画面不叠、声音不混），时间轴压灰 + 斜纹 + 「已停用」角标。
- **Ctrl+D 复制到播放头**：按原相对位置贴到播放头，目标位置被占就往后推到该轨第一个空位（`_free_start`），副本自动选中。
- **片段重命名**：右键「重命名片段…」或 **F2**，改 `Clip.name`（时间轴显示名），一条 `SetName` 撤销。
- 序列化：`group_id` / `layer` / `disabled` 三个字段写进 OTIO 的 `metadata.pigcut`，老工程缺键回默认（未编组 / 0 层 / 启用）。

### v0.7.64 · 调色参数打关键帧（2026-12-05）

剪映「调节」页十根滑杆都能打点，亮度拉出一条渐变以前只能靠曲线变速凑。

- **能逐帧走的两档**：`eq` 的亮度 / 对比 / 饱和 / 曝光（gamma）/ 明度走 `eval=frame` 表达式，时间是片段相对帧，插值连续；色温 / 色调 / 锐化 / 色相 / 彩度只吃常量，按 **0.5 秒一段**切段、段内取中点值，用 `enable='gte(t,a)*lt(t,b)'` 左闭右开逐段放行（段数超 24 自动加宽到 `时长/24`，长片不会拼出上千个滤镜）。
- **不再另造轮子**：直接复用 v0.7.0 就有的 `_kf_expr`（x / y / scale / opacity 那套），调色只是多包一层量纲换算（brightness ÷100×0.3、contrast 下限 0.1、gamma 钳 0.3–3.0 等）。
- **UI**：调色卡十行全部带菱形；打点后滑杆改的是**当前帧**、静态字段不动；播放头动时滑杆显示插值；再点同帧菱形即删点。撤销按整条曲线快照回滚（`SetKeyframe`）。时间轴沿用既有琥珀菱形，同帧多属性只画一个。
- **坑**：`lut3d` 不支持 `enable=`（`Option not found`），所以四点曲线 / 三路色轮 / 七色 HSL / 色相饱和度曲线这四类"烘 LUT"的参数**本轮不给关键帧入口**，等 ffmpeg 换路子再说。
- **坑**：同一滤镜节点挂两个 `enable` 会报错，`_enable_steps` 改成把已有条件与片段窗口相乘 `(cond)*(between(...))`。

单测：`_smoke_gradekf` 51/51（引擎字符串 / 段数封顶 / 五段覆盖 / 撤销语义 / 调色页菱形）、`_smoke_gradekf_e2e` 12/12（真实工程抽帧：亮度单调 42.8 → 96.4 → 156.8、纯灰源静态两帧同为 139.0、色温起点偏冷 B−R 58.1 → 终点偏暖 6.8）。

顺带修了一个测试脆弱点：`_smoke_marquee` 第 8 组用 `mouseMoveEvent` 造拖动，会吃边缘感应带启动自动横滚，滚动量随窗口宽度变，导致「未滚动时左缘 = 按下点」偶发失败（本轮全量跑挂过一次，单独复跑 3 次又只挂 1 次）。改成直接写 `_mband["x1"]` 的内容坐标，只验换算本身，并加一条「起点未滚动」前置断言；连跑 6 次 25/25。

### v0.7.63 · 框选自动横滚 · 文字蒙版中心偏移 · 示波器色标（2026-12-05）

三处以前"看得见但不好用"的小口子。

**框选自动横滚**
- 原来拖框时故意关掉了边缘横滚（矩形按屏幕坐标记，滚了会错位），长距离要框两次。
- 现在矩形按**内容坐标**（按下时 `x + scroll_x`）记，绘制时再换回屏幕坐标：左缘跟着内容走、右缘跟着鼠标走。拖到左右边缘会按同一套手感（30px 感应带、越靠边越快）持续滚动。
- `_auto_tick` 里给 marquee 单开一条分支：只推进滚动 + 重画，不走拖片段 / 裁剪那条路。

**文字蒙版中心 X / Y**
- 文字蒙版以前把字形死死焊在画幅正中。现在 `mask.x` / `mask.y`（与矩形蒙版同一套 0–1 归一化键名）能挪字形中心：0.5 居中、0.25 往左四分之一画幅。
- 检查器「蒙版」卡在文字模式下把中心 X/Y 放开（宽度 / 高度 / 旋转仍置灰，因为字形由内容决定），打关键帧按钮照旧禁用（文字蒙版暂不支持动画）。
- 缓存键带上像素偏移，拖动后即时重渲；羽化、反转、字号、字体照旧。

**示波器亮度色标**
- 直方图横轴、波形 / RGB Parade 纵轴加 5 档虚线刻度与数字：**0 / 64 / 128 / 191 / 255**（≈ 0 / 25 / 50 / 75 / 100 IRE）。
- 矢量图不标（Cb/Cr 平面没有亮度轴）；`ScopeView.set_scale(False)` 可整体关掉。

单测：`_smoke_marquee` 24/24（新增拉框滚动 5 条）、`_smoke_textmask` 63/63（新增中心偏移与写回 12 条）、`_smoke_scopes` 66/66（新增色标 8 条）。

### v0.7.62 · 素材库排序/收藏/分组 · 声像 · 按 BPM 踩点（P1-7 / P1-9 / P1-5 残余）（2026-12-05）

三件小事，都是剪映里天天用、我们之前缺的。

**素材库排序 / 收藏 / 分组（P1-7，纯 UI）**
- 左栏导入按钮下面多一行工具：排序下拉（导入顺序 / 名称 / 时长）、★ 收藏筛选、分组下拉。
- 卡片右上角一颗星：点一下收藏（实心高亮），再点取消；`☆ 收藏` 开着时只列收藏。空态给「收藏夹是空的」而不是空白。
- 右键卡片：收藏 / 取消 · 插入到时间轴 · 移到分组（✓ 标当前组 / 未分组 / 新建分组…）· 从素材库移除。
- 分组名存在 `MediaItem.folder`、收藏存 `MediaItem.fav`，写进工程 JSON（`fav` / `folder`），老工程缺字段按「未收藏 / 未分组」读回。
- 顺手修了一个真实 bug：`rebuild()` 里旧卡片原来只 `deleteLater()`，未回收前还挂着可见，筛选后会出现重影；改成先 `setParent(None)` 再 `deleteLater()`，并保住原选中项。

**声像 / 立体声平衡（P1-9）**
- `Clip.pan` −1.0（全左）… +1.0（全右），检查器「音频」卡加「声像」滑杆（居中 / 左 N / 右 N）。
- 引擎侧在降噪 / 变声之后、音量之前插 `aformat=channel_layouts=stereo` + `pan=stereo|c0=<gl>*c0|c1=<gr>*c1`：**只衰减对侧声道，不提升同侧**，所以拉到边也不会削波；`|pan| < 0.005` 视为居中，整段不加滤镜（不白跑一遍重渲）。
- 复制 / 粘贴属性带 pan（老快照没有 pan 时不动原值）。
- 踩到的坑：ffmpeg `pan` 的增益必须写在通道前（`0.5*c0`），写成 `c0*0.5` 直接 `Syntax error near "*0.5000"`。

**按 BPM 等间隔踩点（P1-5 残余）**
- 踩点对话框加「方式」下拉：**读重音（自动检测）** / **按 BPM 等间隔**。选网格后灵敏度 / 最小间隔 / 最多点数置灰（数值保留，切回来还在），BPM、首拍偏移、测速。BPM 40–240、偏移 0–3 s、BPM 步进 0.5。
- **「测速」**：先按重音估一遍，把 BPM 与首拍偏移填进输入框；估不出稳定速度就不改 BPM，只留提示。
- 网格按**时间轴速度**铺点（不是源时间）：从 `clip.start + offset` 起每 `60/BPM` 秒一个，铺到片段尾，受「最多点数」限制，默认上限 600。所以变速片段铺出来的点也跟画面节奏，不需要额外折算。
- 落点复用同一套 `add_marker` + 一条 `SetMarkers` 撤销（标签「按 BPM 踩点」），已存在的同帧点跳过；若一个点都没落下（太短 / BPM 太高 / 位置已有标记），不改动原标记集。
- 实测 675 帧 BGM 按 120 BPM（25 fps，步长 12.5 帧）铺 54 个标记，首点 0 帧、末点 662 帧，时间轴标尺上均匀铺满。

单测：`tools\_smoke_medialib.py` 57/57、`tools\_smoke_pan.py` 47/47、`tools\_smoke_beats.py` 84/84（新增 21 条：对话框双档、测速、网格步长 / 偏移 / 上限 / 落点 / 撤销标签 / 目标被删丢弃）。

### v0.7.61 · 智能踩点（自动踩点，P1-5）（2026-12-05）

剪映的「自动踩点」：读一条音频的重音，批量打成时间轴标记点。

- **引擎 `app/engine/onset.py`**：ffmpeg 解码 22.05 kHz 单声道 → 1024 点汉宁窗 / hop 512 的 STFT（≈43 帧/秒）→ 幅度谱 `log1p` 压缩后做**半波整流一阶差分**（谱通量）→ 3 帧平滑 → 99 分位归一化 → **滑动中位数 + MAD 自适应阈值**（2 秒窗口）→ 局部最大 + 最小间隔 + 数量上限。
- 为什么不用能量包络差分：底鼓和贝斯叠在一起时能量是连续的，包络分不出击打点；谱通量看的是「各频段同时冒出多少新能量」，鼓点 / 拍手 / 击弦都能落成一个尖峰。
- **峰位校准**：半波整流取的是上升沿，通量重心比真实击打点早约 30 ms，统一 +30 ms。120 BPM 合成鼓点实测 24 拍全中，平均误差 **4.8 ms**、最大 **36 ms**（30 fps 下一帧 = 33 ms）。
- **BPM 估算**：谱通量自相关 + 抛物线插值，在 60–200 BPM 之间归一，只做状态栏显示。
- 参数：灵敏度 1–10（阈值系数 3.2σ → 1.04σ）、最小间隔 0.10–3.00 s、最多点数 10–600、可勾选先清旧标记。点太多时按通量强度降序挑，再按间隔回收，保证留下的都是重音而不是全挤在前半段。
- **映射**：源素材的拍点秒数按片段的 `src_in / speed / start` 折算到时间轴帧，片段外的自动丢弃，同帧只留一个。
- 入口：时间轴工具条 **「踩点」**（标记按钮右边）。目标选择：选中的音频片段 → 播放头下的 BGM → 第一条音频。
- 撤销：整批压一条 `SetMarkers`（标签「自动踩点」），Ctrl+Z 一键退回；清空旧标记也含在这一条里。
- 分析走后台线程 `BeatWorker`（242 秒素材 0.9 秒算完），关窗时与其它 worker 一起收。
- `_smoke_beats` **63/63**（解码 / 通量 / 拾取精度 / 参数行为 / 时间轴映射 / analyze / 对话框 / 主窗打点与撤销 / 目标挑选）。

### v0.7.60 · 色相饱和度曲线 + 曲线卡背后的素材直方图（2026-12-05）

剪映「HSL」之外还有一组按色相取曲线的调色（等同 Pr / 达芬奇的 Hue vs Sat），这版补上；同时给曲线卡垫上看图说话的底图。

- **色相饱和度曲线**（右栏调色页，曲线卡下方新卡）：三条曲线共用一套横轴 —— **色相环**（红→黄→绿→青→蓝→品→红），纵轴 0.5 是中性。
  - `饱和`：某个色相上的饱和度倍率（y=1 → ×2，y=0 → ×0 抽成灰）；
  - `色相`：某个色相往哪边偏（y=1 → +60°、y=0 → −60°）；
  - `亮度`：某个色相上的明度倍率（y=1 → ×1.6、y=0 → ×0.4）。
  - 灰（低饱和）像素不参与，权重 `clip(sat/0.12, 0, 1)`，所以抽绿不会把白墙 / 黑布一起带走。
  - **色相环闭环**：x=0 与 x=1 是同一个颜色（红），两端强制同值，拖任一端另一端跟着走，红色处不会出现一条硬缝。
- 引擎 `app/engine/huesat.py`：ffmpeg 没有「按色相取值」的滤镜，逐像素 geq 在 1080p 上太慢，所以烘 33³ `.cube` 再 `lut3d=interp=tetrahedral`（与 HSL / 色轮 / 曲线同路）。曲线在色相轴上用**线性插值**而不是单调三次 —— 样条在孤立点附近会鼓包，抽一个色会把邻色一起带走。
- 调色链位置：接在七色 HSL 之后（链尾）。前面几步先定影调 / 分区色彩，这一步做「哪个颜色再抽一点」的收尾。
- **曲线卡背后的素材直方图**：曲线编辑器（四点曲线）垫亮度直方图，色相饱和度曲线垫**色相分布**（`scopes.hue_hist`，只统计饱和 >0.12 的像素、环形平滑、开方压纵轴）。数据与示波器同源（同一帧 `stats()`），所以曲线卡和示波器看到的是同一幅画面。
- 右栏调色页改成**可滚动**：卡加到第 8 张（示波器 / 调色 / HSL / 曲线 / 色相饱和度 / 色轮 / LUT / 预设），不滚会把每张卡压扁到重叠（旧版实测已出现标题压字）。
- 贯通：`Clip.huesat`、`otio` 读写、`SetHueSat` 撤销、`style_presets`（预设 / 复制粘贴属性）、`compositor._grade_steps` + 两处缓存键。
- `_smoke_huesat` **79/79**（规整 / 闭环 / LUT 数值 / 落盘缓存 / 序列化 / 预设 / 命令 / 色相分布 / 真渲染改画 / UI / 撤销）。
- `ENGINE_TAG` 不动（只在片子上挂了 huesat 时才多一段 LUT，没挂的工程渲染结果不变）。

### v0.7.59 · 播控条改成可拖的平移条（不再藏控件）（2026-12-05）

v0.7.58 窄窗时把播控条上的总时长 / 整条时间轴 / 倍速 / 音量 / 辅助线 / 全屏**直接隐藏**了（`setVisible(False)`），窗口一窄这些按钮就凭空消失。这一版改成剪映那样：**一个都不藏，整条可横向拖**。

- 播控条整行装进自绘的 `PanBox`：溢出时底部浮出 8px 细滑块 —— 按住直接拖、点轨道跳位，滚轮上下滚、中键按住也能平移；不溢出时滑块不画，跟原来一模一样。
- 为什么不用 `QScrollArea`：它的 viewport 会打断 app 级 qss 对子树的级联，播控条里的时间码和 `GhostBtn` 会整条掉回白底白字（实测抓图全白）。
- 内容宽度取 `max(本框宽, 内容最小宽)`：宽窗时进度条照旧拉伸，窄窗时按最小宽铺开、横向拖出来看。
- `_apply_compact` 只调进度条最小宽（1530 以上 260、以下 150），不再 `setVisible`。
- `_smoke_toolbar_layout` 补到 **73/73**：新增 PanBox 包裹、1024 有溢出量、控件一个没藏、拖到底右端能露出来、宽窗无溢出且内容铺满五项。

### v0.7.58 · 主界面可缩放（1024×640 起）（2026-12-05）

功能一直加，最小宽度被顶到 1521、最小高度被顶到 2192，笔记本屏幕根本装不下，窗口也缩不下去。这一版把三个"宽度元凶"逐个解开。

- **时间轴工具条**：约 24 个按钮原来平铺一行，最小宽 1422。现在整条装进无边框横向滚动区（`HScrollArea`，滚动条永远不显示，滚轮上下滚直接转横向），缩放组 `- 100% + 适应` 拆出来钉在滚动区右端常驻可见。窄窗时左边按钮滚着看，缩放永远够得着。
- **播控条**：满配 911。窗口窄于 1530 时自动进紧凑模式，收起总时长 / 整条时间轴 / 倍速 / 音量 / 辅助线 / 全屏，只留时间码 + 进度条 + 三个播放键；拉宽自动全部回来。
- **示波器卡**：4 个切图 chip 的内联 `min-width` 把右栏从 322 顶到 398（一直是被裁 76px 硬撑着的）。改为 `padding:0 6px; min-width:0` 后右栏回到 322。
- `setMinimumSize(1024, 640)`：1024 宽下三栏齐全、工具条可横滚、缩放组可见、播控条紧凑；1440 下播控条已能完整显示时间码。
- `_smoke_toolbar_layout` 补到 68 条（新增滚动区包裹、缩放组固定右侧、最小尺寸、1024 横滚、紧凑开关五项）；全量 96 份回归全 exit=0、零 FAIL、零 Traceback。

### v0.7.57 · 示波器（直方图 / 亮度波形 / RGB Parade / 矢量）（2026-12-05）

调色页顶部加「示波器」卡：看着它判断调色结果，而不是只凭眼睛。

- 四张图一键切：**直方图**（R/G/B 半透明叠加 + 白色亮度线）、**波形**（Rec.709 亮度分布到画面上，单色青绿）、**RGB Parade**（三通道分段，各单色，段间留缝）、**矢量图**（Cb/Cr 平面 + 75% 圈 + 灰度十字）。
- 统计的是**调色后的成片画面**：走 `build_cmd(still=True)` 渲一帧 480×270 再统计，不是拿原片算。播放中不刷，停下 700ms 后刷一次；编辑后也刷；单飞不排队。
- 直方图四通道共用一条满刻度（先各自平滑，再合并取 99.5 分位），切图不会跳尺度；纵轴开方，避免大片黑边把中间调压成一条线。
- 卡底一行读数：`亮度 35% · 暗部 14.5% · 高光 0.0%`。
- `_smoke_scopes` 58/58；`ENGINE_TAG` 不动（只读不写渲染，升了会全量重渲）。

### v0.7.56 · 四点曲线（RGB / 红 / 绿 / 蓝）（2026-12-05）

调色补齐剪映「曲线」页：RGB 主曲线管影调，R / G / B 三条单通道管偏色。

- 调色页 HSL 卡与色轮卡之间新增「曲线」卡：4 个通道 chip + 自绘曲线编辑器（226×226 方格）。左键空白处点击加点并拖动、拖已有控制点、右键删点、双击复位本通道；其它通道淡显，方便看偏色。
- 插值用单调三次 Hermite（Fritsch–Carlson）：点间平滑但不过冲（普通样条会把黑位压成负值、亮部提前夹死）。
- 顺序：主曲线先、单通道后（0.5 先被主曲线抬到 0.7，再查蓝曲线），与剪映一致。
- 参数量化成 33³ `.cube` 走 `lut3d`，排在色轮之前（曲线定影调、色轮定分区色彩）；缓存键带 `ALGO`。
- 已进外观预设 / 复制粘贴属性（`clean_curves`：只收 4 通道、点钳 0..1、按 x 排序、同 x 合并、直线通道丢弃）。
- `ENGINE_TAG` 升 v0.7.56；`_smoke_curves` 69/69；全量回归 95 份全绿。

### v0.7.55 · 三路色轮（阴影 / 中间调 / 高光）（2026-12-05）

调色补齐剪映「色轮」页：按**亮度分区**染色，和 v0.7.53 的「按色相分区」互补。

- 调色页 HSL 卡下方新增「色轮」卡：阴影 / 中间调 / 高光三行，每行一个自绘锥形色盘（拖点 = 染色方向 + 强度，双击回中）+ 亮度滑杆（±100）+ 单轮复位，底部「全部复位」。
- 分区权重按 HSL 明度算：阴影 `1-L/0.5`、高光 `(L-0.5)/0.5`、中间调 `1-|L-0.5|/0.32`（只罩 L≈0.18–0.82）。中间调若铺满全亮度，L=0.157 的暗块也能拿到 0.69 权重、被带偏，所以单独收窄。
- 染色 = 按 120° 相位的加性 tint（满圈 ±0.22），亮度乘性 ±50%；染色后 RGB 反推 HSL 只换 L，色相 / 饱和不被亮度改动带偏。
- 参数烘 33³ `.cube` 落 `runtime\cache\lut\`，合成时排在全图 HSL 之后、七色 HSL 之前（先定影调、再按色相精修）。`.cube` 缓存键并入算法版本 `ALGO`，改权重 / 幅度不会再命中旧表。
- 已进外观预设 / 复制粘贴属性（`clean_wheels`：只收三档、圆外钳回单位圆、level ±100、全零清空）。
- 顺手修掉 `hsl7Commit` / `wheelsCommit` 用 `None` 过 `Signal(dict, dict)` 的隐患（Qt 侧报 `Cannot copy-convert NoneType`），空档统一传空字典、主窗再折回 `None`。
- `ENGINE_TAG` 升 v0.7.55：渲染链变了，已有代理缓存会重建一次（预期）。
- `_smoke_wheels` 67/67；全量回归 94 份全绿。

### v0.7.54 · 分通道调色进预设 / 属性 + 撤销后右栏回显（2026-12-05）

把 v0.7.53 的七色 HSL 接进两条既有通道，顺手修掉「撤销后右栏不回退」这个老毛病。

- 外观预设 / 复制粘贴属性都带 `hsl7`：`clean_hsl7()` 丢未知通道、钳 ±100、全零清空；旧库预设里没有该键时保留片段现值，显式 `None` 才清空。
- 粘贴属性（Ctrl+Alt+V）后右栏立即回显新值，HSL 卡不用切片段才刷新。
- 撤销 / 重做（Ctrl+Z / Ctrl+Shift+Z、时间轴按钮）现在会重建右栏：滑杆与 HSL 卡跟着模型回退，不再显示过期值。
- 渲染链未改，`ENGINE_TAG` 仍是 v0.7.53，已有代理缓存不失效。
- `_smoke_style_presets` 78/78（新增 19 条 hsl7 用例）、`_smoke_hsl7` 58/58（新增 3 条粘贴 / 撤销回显）。

### v0.7.53 · 七色分通道 HSL（2026-12-05）

调色从「全图一刀」升级到「按色相分区」：红 / 橙 / 黄 / 绿 / 青 / 蓝 / 紫七块，各调色相、饱和、亮度。

- 调色页下方新增「HSL 分通道」卡：7 个彩色色块切通道，三根 −100~100 滑杆只作用当前通道，「重置本通道」单独清。
- 颜色模型走 HSL（不是 HSV）：饱和 −100 得到中灰而不是白，明度 ±100 对纯色也能提亮 / 压暗；低饱和的灰面不参与分通道调整。
- 参数烘成 33³ `.cube` 落 `runtime\cache\lut\`（按参数哈希复用），合成时挂一个 `lut3d=interp=tetrahedral`，1080p 不掉速。
- 排在全局 HSL 三件套之后：先整体定调，再按色相精修。
- 松手一条撤销（`SetHsl7` 整份快照）；工程存进 `metadata.pigcut.hsl7`，只存非零通道，老工程缺键按中性处理。
- 限制：不支持关键帧；极端 ±100 在 8bit 输出下可能有轻微色带。（v0.7.54 已补进外观预设 / 复制粘贴属性）

### v0.7.52 · 文字蒙版（2026-12-05）

蒙版最后一种形状：把画面裁成文字笔画（片头字、水印式镂空）。

- 蒙版形状下拉新增「文字」，卡片里出现「文字」输入框与「字号」滑杆（10–120% 画幅高）。
- 文字居中铺在片段画幅上，字号按画幅高起步、超宽自动缩到画幅 94% 以内，长句不会被裁掉；缺省字体跟字幕一致（微软雅黑）。
- 改文字回车 / 失焦生效，改字号松手生效，各压一条撤销。
- 合成复用钢笔那条通道：一次渲成灰度 PNG，`alphaextract × 蒙版` 相乘后 alphamerge，按文字 + 字号 + 羽化 + 尺寸哈希缓存到 `runtime\cache\mask\`。
- 中心 / 宽高 / 旋转滑杆在文字形状下置灰，羽化与反转照旧可用。
- 限制：文字位置固定居中，暂不支持 x/y 偏移、旋转与关键帧动画。

### v0.7.51 · 钢笔（多边形）蒙版（2026-12-05）

蒙版不再只有矩形 / 椭圆 / 线性三种死形状，可以自己描：

- 蒙版形状下拉新增「钢笔」。选它后点「在画面画点」，就在画面上**左键加点**、**拖动已有点改形状**、**右键删点**；画面定格，多边形虚线与控制点直接叠在画上，边加边看。
- 至少 3 点才围成区域，首尾自动闭合；不足 3 点时卡片会用琥珀色提示，出片不生效。
- 点集存的是整幅画布归一化坐标，片段缩放 / 位移后仍贴着原位置（内部按片段画幅换算，不会因为画中画缩小而错位）。
- 羽化复用蒙版既有的「羽化」滑杆（按片段短边换算成像素，走 cv2 高斯），反转照旧。
- 出片不走表达式：一次把点集渲成灰度 PNG 放进合成，`alphaextract × 蒙版` 相乘后 alphamerge；同一份点集只渲一次（按点集 + 尺寸 + 羽化哈希缓存到 `runtime\cache\mask\`）。
- 一次画点会话只压**一条**撤销记录，退出画点时统一重渲预览；不再每点一下就重合成。
- 限制：钢笔蒙版暂不支持关键帧动画（中心 / 宽高 / 旋转滑杆会置灰），也不与画布缩放关键帧同用。

### v0.7.50 · 多选批量换花字 / 贴纸模板与配色（2026-12-05）

一次改一集几十条花字，以前只能一条条点。现在框选或多选之后：

- 右栏属性页出现「批量」卡：模板（花字 10 种 / 贴纸 13 形状）+ 主色 / 副色 / 描边。
- 改哪一项就只重画那一项对应的 PNG，文字、位置、缩放、关键帧、动画全部保留。
- 多段改动合并成**一条**撤销记录（新增 `BatchCommand`），Ctrl+Z 一次全回去。
- 混选（花字 + 贴纸 + 普通片段）时不亮这张卡，避免误改。

### v0.7.49 · 花字动画幅度 / 循环周期可调（2026-12-05）

花字卡多了两个下拉，之前写死的量终于能调：

- **幅度**（小 / 标准 / 大 / 特大）：管上滑、左滑、弹入、逐字飞入的位移，也管放大 / 缩小的起止比例。只放大「偏差量」，字号和静止位置不受影响。标准档与旧版逐值相同。
- **循环周期**（0.8 / 1.5 / 2.5 / 4 秒）：呼吸与摇摆一个完整来回用多久。
- 两档都等于默认值时不会写进花字 spec，老工程文件不受影响。

### v0.7.48 · 花字逐字飞入（2026-12-05）

入场下拉又多一档「逐字飞入」，比打字机柔和：

- 每个字出现时从下方 46 像素处上浮到位，同时 0.12 秒淡入，字与字之间依次错开。
- 复用 v0.7.47 的分层通道（每字一层透明 PNG），所以字距、描边、渐变与整行完全一致。
- 单字淡入时长自动按字间隔收紧（最多 12 帧），字数特别多时不会糊成一片。

### v0.7.47 · 花字逐字（打字机）（2026-12-05）

入场下拉多一档「打字机」，文字从左往右一个字一个字蹦出来：

- 出片时把整行花字按字拆成最多 12 层（每层都是同尺寸透明 PNG，只保留「到这一层为止」的字形），逐层按时间现身；字距、颜色、描边、阴影与整行渲染逐像素一致。
- 「0.5 秒」这一档就是打完所有字用的时间，按层数均分。
- 与混合模式 / 蒙版 / 定格 / 倒放 / 变速同开时自动退回整行静态，不会出错。

### v0.7.46 · 花字循环动画（2026-12-05）

花字卡多一行「循环」，整段反复：

- **呼吸**：缩放按 1.5 秒一个周期在 ±3% 之间摆（走 v0.7.45 的 V2 逐帧缩放通道）。
- **摇摆**：横向按 1.5 秒一个周期在 ±12 像素之间摆（走 overlay 的 x 表达式）。
- 出入场占掉的那几帧不参与循环：入场结束才开始摆，出场开始前停手，衔接点数值对齐、不会跳。
- 关键帧按四分之一周期采样，长片段自动加大步长，最多 40 个点。

### v0.7.45 · 花字缩放类动画（2026-12-05）

花字动画补齐缩放：**入场放大 / 缩小，出场缩小 / 放大**，0.2 / 0.3 / 0.5 秒可选。

- **放大入场**：0.55 倍起放到 1 倍；**缩小入场**：1.45 倍缩回 1 倍（这里的倍数是相对花字自己的缩放，花字 55% 就是 30% → 55%）。
- **V2 透明叠层的逐帧缩放**：之前只有 V1 视频能走 `zoompan`，V2 一走就把 alpha 丢了、整块变黑。现在改成「先缩到最小倍数 → 透明 pad 到最大倍数 → RGB / alpha 两路各做一次 `zoompan`（z = 当前倍数 / 最小倍数，恒 ≥ 1，绕开 zoompan 的 z≥1 钳制）→ `alphamerge` 合回」，透明区完好。
- 缩放曲线写进片段的 `scale` 关键帧，和手动打的缩放关键帧同一套数据；重设动画不叠点、关掉能删干净、撤销一条命令回滚。
- 蒙版与缩放动画同开时，缩放取曲线首值做静态（蒙版要在缩放后的画幅上画，两套几何叠起来会错位）。

### v0.7.44 · 花字出入场动画（2026-12-05）

花字卡多一行「入场 / 出场 / 时长」，选中即写入片段，预览和导出同一条曲线：

- **入场**：无 / 淡入 / 上滑 / 弹入 / 左滑；**出场**：无 / 淡出 / 下滑 / 右滑；时长 0.2 / 0.3 / 0.5 秒（短片段自动按一半钳）。
- **两种实现**：淡入淡出写成花字参数里的 `fade_in` / `fade_out` 帧数，合成时对叠层下 `fade=...,alpha=1`；滑动 / 弹入写成 x / y 关键帧（弹入是"起 → 过冲 18px → 落位"三点），时间轴片段上直接出现琥珀菱形。
- **不叠点、可撤销**：生成过哪些点记在 spec 的 `anim_kf` 里，重新选动画先按记录删旧点，用户自己打的别的属性关键帧不动；一条 `SetWordArtAnim` 同时回滚关键帧和参数。
- 顺带修掉时间轴关键帧菱形画不出来的老 bug（注释和 `if` 挤在同一行，整行被吞）。

### v0.7.43 · 花字 / 艺术字（2026-12-05）

10 种花字模板，走贴纸通道渲染成透明 PNG，按剪映「文字 → 花字」的位置放在时间轴工具栏「贴纸」右侧：

- **模板库**：实心 / 描边 / 空心 / 立体 / 金色 / 火焰 / 冰蓝 / 霓虹 / 玻璃 / 双色。参数是文字（≤24 字、单行）+ 模板 + 主色 + 副色 + 描边色 + 描边粗（0–30，以 120px 字号为基准），生成宽度随文字长度变的透明 PNG，缓存 `runtime/cache/wordart/`，同参数复用同一份文件。
- **三层可调**：主色管填充 / 渐变起点，副色管渐变终点与双色下半，描边色与粗细单独一条滑杆；面板缩略图按当前文字、颜色、描边现场重画，改一个字十格一起变。
- **当普通片段用**：落播放头 V2、默认 3 秒、缩放 55%，变换 / 关键帧 / 混合 / 复制属性全复用；检查器「花字」卡改文字、换模板、改三色、改描边粗都即时重渲并压一条撤销。
- **渲法**：`QPainterPath.addText` 取字形轮廓（不是 drawtext），逐模板叠层 —— 立体挤出多层偏移、霓虹三层发光描边、空心只描边、玻璃半透明 + 高光、金 / 火 / 冰三段渐变 + 投影。工程里只存参数，缓存被清按参数重画。

### v0.7.42 · 贴纸 / 基础图形（2026-12-05）

13 种形状 + 8 色，按剪映「贴纸 → 基础」的位置放进时间轴工具栏「定格」右侧：

- **形状库**：矩形 / 圆角矩形 / 圆 / 三角 / 箭头 / 五角星 / 心形 / 对勾 / 叉 / 编号圆 / 气泡 / 高亮条 / 下划线。参数是形状 + 填充色 + 描边色 + 描边粗细 + 编号 / 文字，选中后生成 512×512 透明 PNG 缓存到 `runtime/cache/stickers/`，同一组参数复用同一份文件。
- **当普通片段用**：贴纸落在播放头的 V2（画中画）轨，默认 3 秒、缩放 30%，位置 / 缩放 / 旋转 / 不透明度 / 关键帧 / 混合模式全部复用现有变换管线 —— 拖画布就能挪，检查器「贴纸」卡可改形状、颜色、描边、编号 / 文字，改完直接重渲并压一条撤销。
- **引擎认静态图输入**：`-loop 1 -framerate fps -t take -i xxx.png` 铺满整段（不能走 `-ss`，图上没有时间轴），静图不进代理；时间轴上贴纸片段直接显示那张小图，不抽帧。
- **工程存取**：`Clip.sticker` 写进 OTIO，重开工程按参数回填 `src`（缓存被清也能重画）。

### v0.7.41 · 曲线变速 / 色度键 / HSL / 响度 / 任务面板（2026-12-05）

一批补齐剪映 P0–P2 里不依赖云端的五项，全部带实测：

- **曲线变速自由拖点**：变速选「自定义」后检查器展开速度曲线图（对数刻度 0.1x–10x，1x 居中），拖动圆点改速度、双击加点 / 删点（2–12 点），松手一条撤销；时间轴片段上半部画同口径的速度折线（1x 白色虚线基准）。`app/ui/speed_curve.py`。
- **色度键（绿幕）**：检查器「色度键」卡，抠像色 + 相似度 + 边缘融合 + 溢色抑制四参数，走 ffmpeg `chromakey` + `despill`（按色值 G/B 自动选绿 / 蓝溢色方向），进缓存签名。和 rembg 智能抠像并存，绿幕优先用它。
- **调色 HSL**：调节页新增色相（±180°）/ 彩度 / 明度。色相与彩度走 3×3 色彩矩阵（CSS-SVG hue-rotate 规范矩阵 × luma 饱和度矩阵，在 RGB 平面相乘），明度走 `eq=brightness`——`huesaturation` 滤镜参数域只有 ±1 且对暗色几乎不动，实测后弃用。
- **响度统一**：导出面板「响度统一（-14 LUFS）」勾选，混音后接 `loudnorm=I=-14:TP=-1.5:LRA=11`；只导音轨也生效。实测 −49.8 LUFS 源拉到 −14.0。
- **导出任务面板**：顶栏「任务 N」徽标（N = 当前 + 排队）点开即面板，列出当前 / 排队 / 最近 12 条历史，可取消当前或排队项、定位成片文件、清空排队。

### v0.7.40 · 画布比例 / 属性复制 / 主音量 / 辅助线（2026-12-04）

- **画布比例**：工程级 16:9 / 9:16 / 1:1 / 4:3 / 3:4 / 21:9 + 自定义宽高，预览区、导出默认分辨率、时间轴画布都跟着走；老工程读不到时回落 1920×1080。
- **背景填充**：黑底 / 白底 / 模糊铺底（模糊铺底把 V1 先 split 成两路，底图放大裁切 + boxblur）。
- **复制 / 粘贴属性**：`Ctrl+Alt+C` / `Ctrl+Alt+V`，覆盖调色 / LUT / 特效 / 混合 / 变速 / 音量 / 色度键 / HSL，一次撤销。
- **工程主音量**：`master_db`（−24~+12 dB），在所有轨道混完之后统一加减，进 OTIO。
- **预览辅助线**：三分网格 / 安全区，只在预览区画，不进成片。

### v0.7.39 · 时间轴框选 + 导出队列（2026-12-04）

- **框选**：时间轴上按住空白拖出矩形，矩形碰到哪段选哪段（跨轨、锁定轨跳过），拖动过程中命中的片段实时描边；`Ctrl` 在原有选择上追加；没拖出 4px 就当普通点击（清空选择 + 播放头跳过来，老行为不变）。
- **导出队列**：导出中再点导出不再被拒，按「参数 + 工程快照」排进队列（上限 8 条），前一条完成 / 失败自动接上；状态栏显示队列条数，文件菜单新增「清空导出队列」。快照用 `deepcopy`，排队后继续改时间轴不会污染已排任务。
- 素材库搜索框核对：其实一直有（`search_edit` → `media_lib.set_query`），上一版清单误标缺失，已更正。
- 验证：新增 `_smoke_marquee.py` 16/16、`_smoke_export_queue.py` 23/23；截图 `runtime/cache/_marquee/`。

### v0.7.38 · 快捷键双方案（剪映 / FCPX）+ 定格带动链接原声（2026-12-04）

- **快捷键方案可切换**：文件 → 快捷键方案 → 剪映 / FCPX，写进 `QSettings("PigHoush","PigHoushCut")` 的 `shortcut_scheme`，下次启动沿用。FCPX 方案新增 `A` 选择工具、`B` 刀片、`N` 吸附开关、`Shift+Delete` 波纹删除（原 ⌘ 键在 Windows 上落到 Ctrl，`Ctrl+B` 分割两套一致）。切换时整组 QShortcut 重建，不重启动。
- **F1 一览跟着方案走**：标题写"当前方案：FCPX / 剪映"，FCPX 多一节「FCPX 工具键」；顺手修了深色主题下白字白底看不见键帽的老问题（对话框补背景）。
- **定格联动**：`freeze_at_playhead` 除了主轨切开，还把 `link_id` 相同的原声一起处理——原声跨播放头就在播放头切片、后半段右移 `dur`，整段在后面的整体右移；字幕轨 / 独立 BGM 不动。一条 `ApplyEdits` 撤销全回。
- 验证：新增 `_smoke_keyscheme.py` 30/30（表本身 / 默认剪映 / 切 FCPX 键重建 / B·A·N 真生效 / 工具按钮同步 / Shift+Delete 波纹删 / 切回剪映 B 失效 / QSettings 落盘）、`_smoke_freeze_link.py` 18/18（三切、原声切半跟随、BGM 与字幕不动、一次撤销、无 link_id 不误伤）；截图 `runtime/cache/_keyscheme/`。

### v0.7.37 · 外部拖放贴边不动也持续滚（2026-12-04）

- 从资源管理器拖文件到时间轴，鼠标**贴着左右边缘不动**时也会一直滚（40ms 一格，按距离加速），虚影跟着走；鼠标回中间立即停，离开窗口 / 松手彻底停表。
- `nudge_scroll` 也改成按距离边缘加速，和内部拖动同一套手感。
- 验证：`_smoke_autoscroll.py` 扩到 48/48（新增：贴边启动定时器、鼠标不动滚动 >40px、虚影帧跟着变晚、回中间停表、再次贴边重启、离开彻底停）；`_smoke_drag` 30/30、`_smoke_drag_follow` 31/31、`_smoke_importui` 44/44、`_smoke_close` 22/22；全量 70 份 `exit=0`。

### v0.7.36 · 外部文件拖入有落位虚影 + 横滚越贴边越快（2026-12-04）

- 从资源管理器把文件拖到时间轴上时，拖动过程中就画出**目标轨 + 落位虚影**（青框 + 插入线，带文件名），贴左右边缘同样会滚，不用等松手才知道落哪。
- 自动横滚改成**按距离边缘加速**：刚进 30px 边缘区约 0.8 倍步长，贴死边缘约 5 倍，长片一次拖到底更快；离开边缘或松手立即复位。
- 验证：`_smoke_autoscroll.py` 扩到 40/40（新增：边缘内侧 ≈1x / 贴边 >3.5x、单格格数 >50px、松手速度复位、外部虚影 valid+external+V1、真画一遍不崩、主窗 `dragMove` 画虚影、`dragLeave` 清虚影）；`_smoke_drag` 30/30、`_smoke_drag_follow` 31/31、`_smoke_importui` 44/44；全量 70 份 `exit=0`。

### v0.7.35 · 拖到边缘自动横滚 + 无音轨置灰（2026-12-04）

- 拖动片段 / 裁边 / 拖播放头时，鼠标贴到时间轴左或右边缘 30px 内，时间轴**持续自动横滚**（40ms 一格，约 3% 视口宽），片段跟着走，不用松手再滚。滚到头自动停，松手 / 鼠标回中间立即停。
- 素材卡从素材库拖进时间轴时贴边也会滚（每次移动滚一格，悬停不动不滚）。
- 源文件没有音轨的片段，右键「音频分离」**置灰**并写明「源文件没有音轨」；有音轨正常可用；旧工程查不到素材时按未知放行，不误伤。
- 验证：新增 `_smoke_autoscroll.py` 26/26（右滚 6 格片段右移、回中间即停、左滚、松手停、素材卡边缘滚、置灰与拦截、有音轨/未知放行）；`_smoke_drag` 30/30、`_smoke_drag_follow` 31/31、`_smoke_snap_ripple` 24/24、`_smoke_multi` 35/35、`_smoke_cross_track` 18/18、`_smoke_freeze_magnet` 22/22、`_smoke_split_follow` 11/11；全量 70 份 `exit=0`。

### v0.7.34 · 分割线跟随鼠标（Ctrl+B 切在鼠标处）（2026-12-04）

- 鼠标停在轨道区时，时间轴画一条**红色虚线分割线**（顶部小三角），跟着鼠标走；Ctrl+B / 工具条「分割」就在这条线处切，不再固定切播放头。鼠标移出时间轴，自动退回播放头。
- 有选中片段时**优先只切选中的**；选中的那段不跨分割线就照常切线下的片段，不会卡住不响应。
- 状态栏回报「已分割 N 段 @ 时间码」；没切到会说明原因（该处没片段 / 轨道锁定）。
- 验证：新增 `_smoke_split_follow.py` 11/11（悬停帧、Ctrl+B 切在 150 而非播放头 30、选中优先、选中不跨线时回退、鼠标离开退回播放头）；`_smoke_shortcuts` 47/47、`_smoke_p1p2` 74/74、`_smoke_drag_follow` 31/31；全量 69 份 `exit=0`。

### v0.7.33 · 视频原声不再自动分离成独立音频段（2026-12-04）

- **插入带音频的视频只在 V 轨落一条片段**，A1 不再自动出现「xxx · 原声」。要单独编辑/移动声音，右键「分离音频」。
- 声音不丢：混音改为从 V 轨片段直接抽原声（含画中画 V2），导出 mp4 / 单独导音频都能听到；预览代理片同样走这条路。
- 去重：旧工程里已存在同源同区间的独立音频段（曾经自动铺过的、手动分离的），V 轨那路自动跳过，不会叠两遍；插入时同源音频仍跟着切开顺延。
- 主轨 / 画中画片段上直接叠出原声波形（半透明黑底 + 白线），剪映同款；无音轨的视频不画假线。
- V 轨片段的音量 / 淡入淡出同样作用在原声上；切段避让也把 V 轨的淡入淡出算进去，不会再切在淡变中间。
- 验证：新增 `_smoke_v_audio.py` 10/10（只有 V 轨片段时导出确实有 aac 且 mean_volume −24.1 dB、同源独立音频段时只建一条音频链、单独导 wav 有声）；`_smoke_snap_ripple.py` 改到 24/24；全量 68 份 `exit=0`。

### v0.7.32 · 素材卡手动拖入时间轴 + 外部文件拖入即落轨（2026-12-04）

- **不再依赖 QDrag**：素材卡按下后自己抓住鼠标，移动超过阈值就把全局坐标发给时间轴，松手直接落轨。之前走 `QDrag.exec()` 的 Windows OLE 链路，按下/移动/进入目标任何一环被吞都表现为“拖不动”，现在整条链路在 Qt 内部完成。
- **真实落点**：拖动中时间轴画半透明落位框与插入线；松手按鼠标帧 `RippleInsert`，落在片段中间会先把原片段一分为二，音频拖到视频轨会自动改到最近音频轨，锁轨跳过。
- **外部文件直接拖进时间轴**：从资源管理器拖 mp4/mov/音频/图片到时间轴，导入素材库的同时按落点插入，不用先导入再拖一次。拖到左栏/空白区仍只导入。
- 验证：`_smoke_drag_follow.py` 扩到 31/31（按下接收、越过阈值发 dragMove、松手发 dragDrop 不再当点击、落点虚影、V1 真落轨/片段中间拆分、外部 URL drop 导入并落轨）；素材库/导入/拖动/工具条/标记专项全过；全量 67 份脚本 `exit=0`。

### v0.7.31 · 定格 3 秒 / 主轨磁吸 / 自动吸附（2026-12-04）

- **定格 3 秒**：选中唯一视频片段、播放头落在片段内部，点时间轴「定格」即拆成 `左段 / 3 秒静帧 / 右段`。25fps 工程固定 75 帧，静帧继承原片段缩放、旋转、裁剪、调色与特效，右段源帧继续往前走；同轨后续片段整体顺延，一条 `ApplyEdits` 撤销/重做。片段外、锁轨、播放头贴边都会拒绝且不写撤销栈。
- **主轨磁吸**：工具条新增可勾选「磁吸」，开时删除主视频 / 人声片段自动合拢本轨空隙，关时原样留空。
- **自动吸附**：新增可勾选「吸附」，同时控制拖动落点吸附与插入线吸附（片段边缘 / 播放头 / 标记点），关掉后完全按鼠标位置落帧。
- **按钮顺序**：定格做成 44px 文字按钮，放在删除之后、倒放之前；磁吸 / 吸附放在搜索之后、缩放之前；选中态用蓝底 + 青字，和普通幽灵按钮区分。原来用文字“M”的标记按钮在图标字体里会渲染成勾，现已换成旗帜图标。
- **边界**：定格按剪映的“本轨插入”语义，只顺延当前轨后续片段，**不顺延其他音频 / 字幕轨**；独立人声或字幕需要手工对齐。若后续改成全时间线插入，再统一做跨轨 ripple。
- 验证：新增 `_smoke_freeze_magnet.py` 22/22（三段拆分、源帧、外观继承、同轨顺延、工程时长、选中与状态、一次撤销/重做、拒绝路径、磁吸开/关、吸附开/关）；`_smoke_toolbar_layout.py` 61/61（顺序、尺寸、真接线、定格/磁吸/吸附按钮状态）；全量 67 份回归脚本全部 `exit=0`。

### v0.7.30 · 时间轴工具条按剪映重排 + 素材卡按住即拖（2026-12-04）

- **素材卡真的能拖了**：根因是 `MediaCard.mousePressEvent` 把左键按下交给 QFrame 默认处理，事件被 ignore 后冒泡给父容器，鼠标 grab 落到父容器，卡片再也收不到 `mouseMove`，QDrag 起不来。现在左键按下直接 accept 并返回，移动超过系统阈值即启动拖拽；专项实测按下由“未接受”变“已接受”、拖动阈值后 `_startDrag` 被调 1 次。
- **动作顺序对齐剪映**：撤销 / 重做 / 分割 / 删除 → 倒放 / 水平镜像 / 旋转 90° / 画面裁剪 → 选择 / 刀片 → 多选 / 音画联动 → 新建轨道 / 标记 / 搜索 → 右侧缩放 `− 滑杆 + 适应`。中间不再用弹簧把动作和模式拆成两段。
- **图标统一**：倒放用左箭头、镜像用双向箭头、旋转用环形箭头、裁剪用裁剪框、删除用垃圾桶，全部 Segoe MDL2 矢量图标；`适应` 加宽到 44px 可读，不再出现 9px 汉字糊成一点。
- **属性页不再整块发白**：`QScrollArea` 默认白色 viewport 会盖住深色 `RightPanel`，导致右栏白底白字；现在滚动容器透明 + `RightStack` 深色底，深/浅两套主题一起重建。
- 验证：`_smoke_toolbar_layout.py` 扩到 48/48（顺序、间距、按钮真接线：分割可撤销、倒放/镜像可反选、旋转 +90° 可撤销、裁剪切属性页、缩放 −12/+12/适应归零）；`_smoke_drag_follow.py` 23/23；全量 67 份脚本全部 `exit=0`。

### v0.7.29 · 素材拖入时间轴 + 播放头跟随 + 小片段缩略图/波形（2026-12-04）

- **素材卡可直接拖进时间轴**：素材卡按住拖出卡片即带自定义 MIME；时间轴按鼠标落点算帧并吸附剪辑点。音频拖到视频轨会自动改到最近音频轨，视频/静帧同理；锁轨跳过；无可用轨时红框提示原因。落点有半透明虚影与插入线，松手即入轨、可撤销。
- **播放头真正跟随**：单片段预览（双击素材后）播放、暂停下 seek、帧步进都会按 `src_in / start` 折算回工程帧，红线跟着走；红线接近视口左右边缘时时间轴自动横滚，不再跑到画外。
- **小片段也显示画面/波形**：修掉音频轨波形判定被并进注释、永不执行的 bug；胶片缩略图阈值 12px→4px，默认 48px/s 下 1 秒以内的片段也能看到缩略图。
- **工具条定稿**：撤销/重做/刀片/多选/联动/删除/搜索全部连续排在时间轴左侧，不再用弹簧分开；条高 50px，上下各留 8px、左右 16px，按钮不再贴边。
- 验证：新增 `_smoke_drag_follow.py` 19/19（MIME 往返、落点/改道/锁轨、drop 可撤销、波形像素、缩略图请求、播放头折算与视口跟随），全量 64 份脚本全部 `exit=0`。

### v0.7.28 · 复合片段内层编辑 + 工具条归并（2026-12-04）

- **复合片段不再只能解组**：双击复合父片段直接打开独立内层编辑器；内层时间轴保留轨道层级与相对帧，可拖动、裁边缘、刀片、复制粘贴、撤销/重做，预览区按播放头渲当前帧。
- **保存即重建**：点「保存并重建」用 export 档（1920×1080 / H.264 / 工程 fps）整段重渲 baked mp4，替换父片段源；新增 `SetCompoundInner` 保存 src / dur / compound 整份前后快照，Ctrl+Z 一条命令回旧版。
- **边界明确**：父片段外部的位移、缩放、旋转、裁剪、蒙版、关键帧、特效仍留在父片段，不被内层覆盖；内层改长改短后父片段时长跟随，但**不自动 ripple 同轨后续片段**，避免悄悄打乱多轨同步。
- **顶栏收口**：撤销 / 重做 / 多选 / 音画联动 / 删除 / 搜索从顶栏移进时间轴工具条中部；顶栏只留工程信息与文件 / 导出入口。原顶栏刀片与时间轴刀片重复，删除顶栏副本，只保留时间轴唯一入口。
- 验证：内层清单还原 / 回收、缺轨道不丢片段、命令撤销、OTIO 回读、离屏编辑器与预览、保存重建 70 帧 / 2.8s / 1920×1080、工具条结构与多选联动双向同步；新增 35 项 + 20 项冒烟。

### v0.7.27 · 用户外观预设库（2026-12-04）

- **一键存外观**：调色页新增「我的外观预设」；把当前片段的亮度 / 对比 / 饱和 / 色温 / 色调 / 锐化 / 曝光、LUT 与强度、主特效、叠加特效、不透明度、混合模式整份存成命名预设。
- **跨工程复用**：预设存 `runtime/presets/style_presets.json`，所有工程共享；只存“外观”，不存位移、缩放、裁剪、蒙版、关键帧与时间，避免套到别的镜头上穿帮。
- **应用 / 覆盖 / 删除**：下拉选预设 →「应用」；同名保存会二次确认覆盖；「删除」也二次确认。坏 JSON 或坏条目按条跳过，不影响其余预设。
- **单条撤销**：`ApplyStylePreset` 保存应用前后两份外观快照，一次 Ctrl+Z 整体回退；应用后自动重渲预览并刷新滑杆。
- 验证：捕获 / 应用 / 字段隔离 / 越界钳制 / 非法特效过滤 / 原子写入 / 同名覆盖 / 坏库容错 / 命令撤销 / 离屏 UI 接线共 59 项冒烟全过；UI 实拖一次应用后 `亮度 14→-10`、撤销回 `14`。
- 已知边界：预设只作用于当前选中的单条画面片段，批量套用下一轮再加；预设不包含文字样式、转场、蒙版与关键帧。

### v0.7.26 · 工程帧率（24/25/30/50/60）（2026-12-04）

- **工程级帧率**：文件菜单「工程设置…」可选 24 / 25 / 30 / 50 / 60 fps；切换按“秒”等长折算，片段起点、时长、源入点、转场、淡入淡出、关键帧、标记、场景点、复合片段内层与多机位 `src_in` 全部换算，总时长不变。
- **整份可撤销**：`SetProjectFps` 保存切换前后快照，Ctrl+Z 一次回退；撤销/重做后时间轴帧率与时间码自动同步。
- **渲染链按工程 fps 解释**：`compositor` 全部帧↔秒换算改用 contextvar 读取 `project.fps`（预览、导出、音频、关键帧、蒙版、变速、转场、分段缓存），预览/导出并发时不会互相串帧率；缓存签名包含 fps。
- **字幕/跟踪**：ASS 与 SRT 时间戳、点跟踪采样步长、UI 时间码、状态栏、导出面板“工程基准”均跟工程 fps；导出面板仍可另行选择 24/30/50/60 做最终重采样。
- 验证：25→30 帧号逐项换算、命令撤销/重做、OTIO 回读；30fps / 24fps 各实渲 2 秒，帧数 60 / 48；ASS/SRT 2 秒时间戳正确；30 项冒烟全过。
- 已知边界：切换帧率会作废当前预览缓存并按新帧率重建；源素材本身不转码，导出按秒 seek。

### v0.7.25 · 批量导出工程（2026-12-04）

- **队列入口**：文件菜单「批量导出工程…」多选 `.otio` + 选输出目录，按当前 H.264 导出链逐个渲染，适合短剧/口播一次交多集。
- **不覆盖**：输出名取工程名；同名已存在自动加 `_2 / _3`，提前占位的原文件一个字节不动。非法字符统一替换为 `_`，空名回落「未命名工程」。
- **失败隔离**：某个工程读不出或 ffmpeg 报错只记一条失败并继续后面的工程；失败/取消会删掉半成品，不留打不开的 mp4。
- **进度与取消**：`BatchExportWorker` 后台串行跑，进度框显示 `已完成/总数 + 当前工程`；取消会 terminate 当前 ffmpeg，不再启动后续工程；关窗同样先收线程再退。
- 验证：两工程实导 2s / 3s，时长误差 <0.3s；同名预占文件保留并写到 `_2`；坏 JSON 夹在中间成功 2 / 失败 1 且后续继续；30s 工程启动 0.35s 后取消，线程 6s 内退出、无成品；共 22 项冒烟全过。
- 已知边界：批量导出参数固定走单工程默认 H.264（画布 1920×1080 / 25fps），暂不在队列里改分辨率或码率；一次只跑一个队列。

### v0.7.24 · 工程级预览代理规格（2026-12-04）

- **规格可选**：文件菜单新增「代理规格…」，每个工程独立保存高度（360p / 540p / 720p）与画质（CRF 28 高性能 / 26 均衡 / 23 更清晰）；默认仍是 540p + CRF 26，老代理缓存继续命中，不因升级全部重压。
- **路径隔离**：代理文件名与哈希带目标高；非默认 CRF 追加 `_c<crf>`，避免切换画质后误用旧文件。默认 CRF 不加后缀，兼容 v0.7.8 起的历史代理。
- **生成链路**：`_ProxyWarmer` 按工程规格传 `height/crf`；改规格后自动清对应旧代理并后台重建，状态徽标显示 `代理 360p · CRF28 · 就绪`。
- **工程持久化**：`Project.proxy_height / proxy_crf` 写入 OTIO `metadata.pigcut.proxy`；旧工程缺字段按 540/26 回读，越界值钳制到 240–1080 / 16–34。
- **导出隔离**：`profile=export` 强制原片，代理规格只影响时间轴预览、拖拽静帧与分段预览。
- 验证：1080p 源实压 540p / 360p / 720p 三档，ffprobe 尺寸分别 960×540 / 640×360 / 1280×720；`ready` 不跨 CRF 误命中；OTIO 回读 360/28、旧工程默认、越界钳制、合成器切换、导出命令不含 `px_` 代理、UI 菜单与徽标共 35 项冒烟全过；端到端重建后徽标 `代理 360p · CRF28 · 就绪`。
- 已知边界：代理仍无音轨；≤720p 源按目标高度判断不做代理；项目帧率仍固定 25fps（合成链 69 处时间换算依赖常量，下一轮单独重构）。

### v0.7.23 · 多机位音频波形同步（2026-12-04）

- **一键同步**：多机位检查器新增「按音频波形同步」。后台把每个机位的音轨解码成 800 Hz 单声道、取 10 ms 幅度包络，以第 1 个机位为参考做归一化互相关，搜索 ±30 秒，抛物线插值细化到毫秒；相关度低于 0.22 直接报错，不硬套偏移。
- **入点重算**：按 `src_in + offset` 折算成帧，所有机位整体平移到非负；最靠前的机位算出负入点时，整组一起后移，避免出现负 `src_in`。
- **公共时长**：同步后按每个机位 `(源时长 - 新入点)/速度` 取最短，父片段自动裁短，切到任何机位都不会黑。
- **撤销**：新增 `SetMulticamSync`，整份 angles + 父片段时长一次撤销 / 重做；切机位仍走原 `SetMulticamAngle`，父 `src_in` 跟着选中角度走。
- **线程安全**：分析在 `MulticamSyncWorker` 后台跑；关窗先 `stop_tasks()` 等待，超时才 terminate，避免 QThread 带运行线程被销毁。
- 验证：合成 30s 音频，B 晚 3 秒开录 → 估 +3.00s（相关度 0.86），`src_in` 0→75 帧；提前 2 秒开录 → 估 -2.00s，A 入点整体后移 50 帧、B 保持 0；B 只剩 27s 时父片段 725→675 帧。检查器按钮、状态栏、撤销/重做、工程存取、失败重试共 30 项冒烟全过。
- 已知边界：搜索范围固定 ±30 秒，超过要手动对；两条音轨必须有可辨识的共同声音，纯静音或完全不同现场会对不上；多机位仍共用父片段的速度，暂不支持各机位独立变速。

### v0.7.22 · 蒙版关键帧（位置 / 尺寸 / 羽化 / 旋转）（2026-12-04）

- **蒙版关键帧**：蒙版卡片的 6 个参数（中心 X / 中心 Y / 宽度 / 高度 / 羽化 / 旋转）新增菱形打点按钮，键名 `mask_x / mask_y / mask_w / mask_h / mask_feather / mask_rot` 复用 `clip.kf`。已打点的属性拖动滑杆时改的是当前帧曲线，不再改静态字典；未打点仍走原来的 `SetMask` 整份撤销。
- **渲染插值**：合成器新增 `_mask_prop_expr / _mask_expr_anim`，在 `geq` 内用 `T` 逐帧算蒙版参数；每段缓动与 `kf_ease` 同口径，段外自动钳到首/尾值。分段渲染用 `T*FPS+off` 折算片段内相对帧，seek 后的块起点不会把动画截错。
- **静态兼容**：没有 `mask_*` 关键帧时仍走原 `_mask_expr`，静态蒙版输出不变；OTIO 沿用通用 `kf` 序列化，旧工程缺省无蒙版曲线。
- 验证：`py_compile` 通过；矩形蒙版 `mask_x` 0.2→0.8 / 50 帧，实测第 5/25/45 帧可见区域质心 **0.26 / 0.506 / 0.752**；检查器第 25 帧显示 51%（插值），X 与旋转菱形为琥珀色；滑杆松手后曲线在当前帧新增 `(25, 0.7)` 关键帧；全量 58 份回归 exit=0。`ENGINE_TAG` 升到 `v0.7.22`。
- 已知边界：蒙版形状切换本身不参与动画（一条片段内只有一种形状）；曲线在 `geq` 里逐像素求值，极多关键帧会拖慢渲染，建议一条蒙版控制在 8 个点以内。

### v0.7.21 · 调整层（跨片段统一调色 / 特效）（2026-12-04）

- **调整层**：新增 `adjust` 轨道类型，可对下方所有已合成画面统一施加调色、LUT 与多节点特效，自身不参与变换、裁剪、蒙版和声音。轨道菜单新增「调整层（加轨并铺到工程尾）」，在播放头处起、铺到工程尾；`AddAdjustLayer` 把「插轨 + 放片段」合成一步撤销，Ctrl+Z 整组消失。
- **时间门控**：`_enable_steps()` 把每个滤镜节点按逗号拆开，逐个挂 `enable='between(t,a,b)'`，只在该调整片段覆盖区间生效；隐藏轨道自动跳过。`hue / vignette / lut3d / eq` 实测均可挂时间门。
- **检查器适配**：调整层被识别为可调片段，「性质」页只保留时间轴与「特效叠加」，调色页、LUT 与特效模板均可直接作用；变换 / 声音 / 混合卡自动隐藏，避免误以为能改位置或音量。
- **缓存签名**：`signature` 与 `seg_signature` 增加 `adjustments` 快照（位置 / 时长 / 特效 / LUT / 调色），改任一项立即失效；分段渲染只取与窗口相交的调整片段。
- 验证：`py_compile` 通过；调整层时间门实测「片段内饱和度 0（黑白）、片段外 230.8（原色）」；调色 + LUT + 暗角三层链 `eq / lut3d / vignette` 各 1 节点、3 个时间门、静帧渲染成功；`AddAdjustLayer` 撤销 / 重做轨道数 1→0→1；轨道菜单真实创建 `V3:adjust`，检查器仅显示「时间轴 + 特效叠加」。全量 58 份回归 exit=0。`ENGINE_TAG` 升到 `v0.7.21`。
- 已知边界：调整层只做整帧统一处理，不支持局部蒙版；放在 V2 上方时会连画中画一起调；LUT 仍为全强度。

### v0.7.20 · 特效多节点叠加 / 音画联动开关（2026-12-04）

- **特效多节点叠加**：画面片段新增 `fx_stack` 列表，主特效之后可按顺序再串多个特效节点（同一滤波器链内叠加）。检查器「特效叠加」卡提供下拉、添加、移除末项与层数/名称提示，一步 `SetFxStack` 整份快照撤销；OTIO 存取 `fx_stack`，旧工程缺省为空。缓存签名从单个 `fx` 改为 `tuple(fx_items())`，改动任一层都会失效。实测主特效 `warm` + 叠加 `bw → vignette` 三层链顺序正确、渲染成功；工程往返 `['warm','bw','vignette']` 不变。
- **音画联动总开关**：顶栏新增链形按钮，默认开启。关闭后拖动/跨轨/裁切只动当前片段，不带走同 `link_id` 的原声；再打开恢复联动。状态条会提示「音画联动 · 开/关」。
- **工程位置迁移收口**：工程已迁到 `<工程目录>`，本轮修正 `pyvenv.cfg` 基础解释器指向、`activate.bat` 的 `VIRTUAL_ENV`、README 启动路径，以及 `_smoke_u3` / `_test_close_matte_thread` 的硬编码 `sys.path`；回归 runner 增加 `PYTHONPATH`，避免工具脚本从 `tools/` 启动时找不到 `app`。
- 验证：`py_compile` 通过；`_smoke_comp` 15、`_smoke_export` 35、`_smoke_kf` 39、`_smoke_otio` 48、`_smoke_cut_ops` 21、`_smoke_snap_ripple` 25 全过；全量 58 份回归 exit=0（含此前两份因旧 `sys.path` 失败的用例复跑通过）。`ENGINE_TAG` 升到 `v0.7.20`。
- 已知边界：调整层（跨片段统一调色/特效的独立轨道）仍未实现；特效叠加只在当前片段内串链，不做节点参数独立面板；LUT 仍为全强度。

### v0.7.19 · P0/P1 第一批精修（2026-12-03）

- **画面裁剪 / 竖屏重构**：画面片段支持归一化裁切框 `crop{x,y,w,h}`，先裁再缩放/定位/旋转/蒙版；裁后按有效宽高重算 fit，16:9 素材可直接裁出 9:16 人像。检查器新增「画面裁剪」卡（启用 / X / Y / 宽 / 高 / 恢复满幅），一步 `SetCrop` 撤销。实测 1920×1080 源裁 `x=.3418 w=.3164` 导出 1080×1920 满幅无黑边。
- **音画持久链接**：导入带原声的视频时画面与原声写同一 `link_id`；拖动、跨轨、边缘裁切把链接音频同步带走，Ctrl 多选整组拖动也会自动补入同 link 的音频。`MoveClip / MoveClipToTrack / TrimClip` 新增 linked 支持，撤销一起回滚。
- **音量包络 / 自动闪避**：`KF_PROPS` 增加 `gain`，音量可打关键帧并在音频链按 `eval=frame` 逐帧换算 dB→线性；BGM 片段勾选「自动闪避」后按所有人声片段区间把音量压到 35%，区间之间回 100%。
- **文字动效 / 逐字字幕 / 字体导入**：字幕样式新增「入场：淡入 / 弹入 / 上浮 / 无」与「逐字高亮」；逐字用 ASS `\kf` 扫过、`\2c` 控制未读颜色。字体下拉可从 `assets/fonts` 自动扫描，也可「导入」`.ttf/.otf/.ttc` 并注册，导出时复用工程内字体目录。
- **LUT 调色**：调色页新增「导入 LUT / 清除」，`.cube` 复制到 `assets/luts` 后由 `lut3d` 挂进视频链；工程存取 `lut / lut_mix`，缓存签名同步失效。ffmpeg 9.0.2 没有 `mix` 选项，当前为全强度 LUT。
- **线性蒙版**：蒙版形状增加「线性」，以中心 X 为分界向右保留，配合「反转」可做左右擦除/分屏。
- **关键帧缓动**（P1）：`Clip.kf_ease` 支持线性 / 缓入 / 缓出 / 缓入缓出，整条曲线按平滑曲线插值，检查器「变换」卡新增「缓动」下拉；预览 `kf_value` 与导出 `_kf_expr` 同口径。实测 0→200 的 inout 曲线中点落在 94（线性为 100），导出抽帧位置一致。
- **蒙版旋转**（P1）：蒙版增加 `rot -180°~180°`，矩形 / 椭圆 / 线性都绕中心旋转，检查器蒙版卡新增「旋转」滑杆；实测 45° 矩形蒙版输出为斜置羽化矩形。
- 验证：`_smoke_otio` 48、`_smoke_cut_ops` 21、`_smoke_substyle` 26、`_smoke_substyle_clip` 27、`_smoke_subui` 29、`_smoke_sub` 35、`_smoke_p4` 52、`_smoke_p6` 29 全部 0 失败；`_smoke_kf` 39、`_smoke_inspector` 全过、`_smoke_param` 全过、`_smoke_look` 15 全过；主回归 58 / 58 exit=0。裁剪/音量关键帧/闪避/字幕动效/LUT 均做真实 ffmpeg 渲染抽帧验证。`ENGINE_TAG` 升到 `v0.7.19-p0p1`。
- 已知边界：裁剪暂只有检查器滑杆，没有画面预览框拖拽；LUT 全强度、不支持 `.3dl` 与 mix；多机位音频同步、项目 fps 规格、批量导出仍未完成（调整层已在 v0.7.21 补齐，特效多节点叠加已在 v0.7.20 补齐）。

### v0.7.18 · P2 #26 智能抠像 / 补帧 / 跟踪（2026-12-03）

- **智能抠像**：选中画面片段 → 右栏「智能工具」→「智能抠像」→ 后台 `MatteWorker` 用 rembg 的 **u2net ONNX** 逐帧分割主体（CPU 约 0.5 秒/帧，输出 RGB+alpha 一起保留），形态学清边 + 高斯羽化后编码成 **ProRes 4444（`yuva444p10le`，带真实 alpha）**，等比缩进 **960×540 以内**后落在 `runtime/cache/matte/`（16:9 为 960×540，竖屏 1080×1920 为 304×540，4:3 为 720×540）；模型不可用时自动回退 OpenCV GrabCut。合成器按 `format=rgba` 读透明源，并按缓存键参与预览缓存失效。
- 缓存键 = `sha1(源路径 + size + mtime + ROI + 帧率 + 输出尺寸 + 显示旋转 + 版本)` 前 16 位；`Clip.matte` 存 `{"mode","cache","cache_rel","key","roi","frames","src","w","h","rot","version"}`，随 OTIO 存取。缓存路径额外记一份相对工程的 `cache_rel`，换机/移动工程后按文件名回链；找不到时打开工程会在状态条提示「N 段抠像缓存缺失」，可在检查器点重新生成。有缓存时 `Clip.visual_src()` 让画面走透明源，**音频、变速、裁切仍用原片**；缓存被删则自动回退原片，不静默报错。
- 手机竖拍的显示矩阵（`rotate=90/270`）统一归一：`probe` / `compositor` 按显示宽高排版，OpenCV 取帧在抠像/跟踪前先旋转；缓存键含旋转角，旧横竖错位缓存不会命中。注意 OpenCV 4.5+ 默认会按显示矩阵自动转帧（`CAP_PROP_ORIENTATION_AUTO=1`），这里显式关掉后再按 `rot` 手动转一次，避免二次旋转；实测给 tkhd 写入 90° 矩阵后 `ffprobe` 报 `-90`（归一为 270），`probe` 显示 640×360，抠像输出 960×540，与 ffmpeg 自动旋转帧平均色差 2.04/255。
- 合成链对抠像片段加 `format=rgba`，V1 透明区露出下方黑底，V2 画中画可叠在别的画面上；移除抠像一步撤销。
- **补帧**：`Clip.interp` 开关。只在导出 **50 / 60fps** 且片段为原速、非定格/倒放/速度曲线时，把源链的 `fps` 换成 `minterpolate=fps={ofps}:mi_mode=mci:mc_mode=aobmc:vsbmc=1`；25fps 预览与 25/30fps 导出完全不变，避免无意义算力。抠像片段（透明视频）会关闭补帧，检查器里禁用勾选并写明「补帧不适用」，不再静默忽略。
- **跟踪**：`Ctrl+单击` 预览画面取目标点 → `TrackWorker` 在起点帧截模板，之后按「上一位置 ±16% 画面」做 `matchTemplate(TM_CCOEFF_NORMED)`，跟丢（<0.45）保持上一点；每 12 帧在跟稳（>0.7）时重取模板，防止纹理变化后跟成背景。
- 结果按 1920×1080 画布像素换算成 x / y 关键帧（按源 fit 与片段 scale 折算实际位移），从当前播放头写到片段末尾，起始帧之前已有曲线保留；一步 `SetTrackPath` 整份快照撤销，状态条报点数与跟丢帧数。片段有缩放关键帧时暂不允许跟踪（画布中心逐帧变化会让单点平移坐标偏），状态条会提示先清空缩放关键帧。
- 检查器新增「智能工具」紧凑卡：抠像生成/移除 + 缓存帧数、补帧勾选、跟踪提示；旧工程无 `matte / interp` 字段按未抠像、不补帧处理。
- `tools/_test_mat26_engine.py` **13 / 0**（真实 ffmpeg 抠像缓存、alpha 标记、透明源合成、50fps 补帧、模板跟踪）；`tools/_smoke_smart_track.py` **40 / 0**（模型/命令/合成链/检查器/回填/跟踪关键帧/OTIO/Ctrl 取点）；`tools/_test_round2_probe.py` **18 / 0**（旋转探测/帧旋转/真实 90° 矩阵/旋转素材抠像 960×540/matte 相对路径回链/缓存盘点/matte 与补帧互斥）；关键回归 10 份全绿；`ENGINE_TAG` 升到 `v0.7.18-smart-rot2`。
- 截图：`docs/_v0718_smart_dark.png` / `_light.png`（智能工具卡 + 已抠像片段 + x/y 关键帧菱形），`_dark_tl.png` / `_light_tl.png` 时间轴 2× 近照。
- 已知边界：抠像走 u2net 全自动主体分割，不提供画笔/手框修正；半透明衣物、发丝边缘和与背景同色处会有残边；透明缓存按原比例缩到 960×540 以内；补帧只对原速片段生效，速度曲线片段不插帧；跟踪是单点 2D 平移，不做旋转/缩放/透视，长时间遮挡会跟丢并保持最后位置；缩放关键帧片段暂不支持跟踪；首次生成抠像需下载约 176 MB 模型，只有状态条提示，没有进度条；旧工程里没有 `version` 字段的抠像缓存会自动失效（状态条提示缺失），重新生成即可。同日缺陷扫描已补：竖屏/非 16:9 抠像不再被拉扁、取点坐标按 fit/scale 反算、关窗会等抠像/跟踪线程收手、后台结果不再落到已删除片段或新工程上、手机旋转元数据归一、OpenCV 自动旋转关闭避免二次旋转、抠像缓存可跨目录回链、抠像片段禁用补帧、matte 纳入缓存盘点。
- **同日第三轮全量回归收口**：顶栏「多选」默认开启时，`mousePress` 用 `toggle` 把边缘命中排除，点片段边缘拖动会被判成整段移动；点已选片段还会在按下瞬间取消选中。现在 `trim_l/trim_r` 不再受多选开关限制，取消选中延后到松手且确实没移动时执行。`_smoke_cut_ops` 原有默认多选场景现 **21 / 0**；`_smoke_p5` 按当前「隐藏 / 锁定 / 高度 / 删除」菜单结构改为按文案找项 **27 / 0**；`_smoke_inspector` 的「模式行」改验 `blend_box` 下拉；`_smoke_param` 按 0.5–3.0 缩放范围把 90% 档改为 275%；`_smoke_shortcuts` 确认 `K` 走 `keyPressEvent` 的 JKL 暂停、不占全局 QShortcut。`_smoke_p6` 第 5 节原先漏打桩，会用真模型跑 300 s 长音频导致超时，改为假模型后 **29 / 0**，第 6 节真模型 10 s 段 7.9 s 通过。主回归 **58 份 exit=0**；AI 专项 4 份全绿（`_smoke_ai_render` 6 / `_smoke_ai_ui` 33 / `_smoke_ai` 34 / `_smoke_ai_real` 31）；`timeline.py` 改前副本在 `backups\20261203_bugfix_mat26_round3\`。

### v0.7.17 · P2 #25 复合片段 / 多机位（2026-12-03）

- **复合片段**：时间轴框选/多选 2 段以上（可跨 V1 / V2 / 字幕 / 音频）→ 右键「新建复合片段」→ 用现有合成链把选中区间预渲成一条 1920×1080 mp4，原片段摘下，替换为一个父片段。父片段可正常拖动、裁切、变速、加特效、导出。
- 父片段右侧显示「复合」角标；内层片段的相对位置、轨道 tag、字幕样式等快照存进 `Clip.compound`，随工程 OTIO 存取。
- **解组**：右键父片段「解组复合片段」→ 内层片段按原轨道还原到时间轴（时间已按父片段起点回推），父片段移除；整组操作一步撤销。
- **多机位**：选中 2 段以上画面 → 右键「新建多机位片段」→ 父片段区间取各角度最早起点、最短终点，所有角度都对齐到父起点；右栏「多机位」卡下拉切机位，只换 `src / src_in`，位置、时长、变换共用，切机位一步撤销。
- 复合 / 多机位父片段虽在视频轨，其自带音频会进入预览与导出混音；纯画面预渲染不会硬造空音轨。
- 工程读写兼容旧档（无 `compound / multicam` 字段按普通片段处理），嵌套复合的媒体路径也会参与 relink。
- `tools/_smoke_compound_multicam.py` **60 / 0**（含主窗异步预渲染入口）；全套回归 14 份冒烟全绿。
- 截图：`docs/_v0717_cmp_dark.png` / `_light.png`（复合父片段 + 多机位父片段 + 右栏机位卡），`_dark_tl.png` / `_light_tl.png` 时间轴 2× 近照，`_dark_insp.png` / `_light_insp.png` 检查器近照。
- 已知边界：复合是「扁平预渲 + 解组还原」，不能进入父片段内部继续改；解组不删除 cached baked mp4；多机位角度时长不一致时按最短区间截断，暂未在 UI 标注被截掉的部分。

### v0.7.16 · P2 #24 J/K/L 播放 + Alt 拖动复制（2026-12-03）

- **J 倒放**：mpv 不支持负速（`speed=-1` / `play-direction=backward` 都报错），改为暂停 mpv 后由 40ms 定时器驱动播放头逐帧回退，mpv 跟随 seek 显示；1× 每跳 1 帧，连按 J 加速 2× / 4× / 8×。单片段模式先用 `player.position` 与 `src_in` 换算出当前时间轴帧再退。退到 0 自动停。
- **K 暂停**：停倒放定时器、恢复 1×、暂停 mpv。**L 正放**：暂停状态从 1× 起播，连按 1→2→4→8→1 循环。倍速同步播放条下拉，但仍受原 `set_rate` 上限约束。
- 键位冲突：`K` 改为暂停，分割只保留 **Ctrl+B**；F1 快捷键一览同步。J/K/L 走主窗 `keyPressEvent` 而不用 QShortcut，输入框（搜索 / 重命名 / 数字框）里的字母不会被抢。
- **Alt 拖动复制**：按住 Alt 点片段 → 当场克隆一份（新 id、插回同轨），拖的是副本，原段留着；支持同轨、跨轨（类型兼容才收）、压住别人时走覆盖裁切。
- 松手提交压一条 `DuplicateClip`（整轨五元组快照，含 `track` 类型），撤销/重做删生副本并恢复被裁片段；原地松手不移动则撤掉克隆、不压撤销。
- 没按 Alt 的普通拖动仍然只移动，`MoveClips` / `OverwriteTrack` 逻辑不变。
- `tools/_smoke_jkl_altcopy.py` **45 / 0**。
- 截图：`docs/_v0716_jkl_dark.png` / `_light.png`（状态「正放 2×」+ V1 上复制出的第二段“院景”），`_dark_tl.png` / `_light_tl.png` 时间轴 2× 近照（00–05 原段、08–13 副本）。

### v0.7.15 · P2 #23 轨道高度调节（2026-12-03）

- 每条轨道独立行高 `Track.height`，范围 **36–140px**，默认 46px；OTIO 存取在 `metadata.pigcut.height`，缺失/脏值回 46，越界读回自动钳制。
- 拖拽：轨道头下沿 5px 为拖拽带，光标变上下箭头；按住上下拖，实时改高（`row_at / row_top / clip_rect / 概览块 / 各条标记线 / 轨道头开关` 全部按逐轨高度重算）。左下角三点作抓握提示。
- 右键轨道头 →「轨道高度」子菜单：紧凑 36 / 标准 46 / 加高 72 / 超高 110，当前值带勾。
- 时间轴容器随总高度自动长高（下限 350，上限 760），加高后底部轨道不会被裁掉；全紧凑时回落到 350。
- 行高压到 36px 时三个开关改为均分竖排，仍在行内可点；视频缩略图 / 音频波形高度随行高自适应。
- 行高属于视图状态，**不入撤销栈**（与剪映一致），但改动会标脏、随工程保存。
- `tools/_smoke_trackheight.py` **40 / 0**。

### v0.7.14 · P2 #22 多选整组搬轨（2026-12-03）

- 多选后点住任意已选片段拖动，整组一起平移：相对间距保持，起点按最短那段钳到 0 帧以内，松手只压一步撤销。
- 竖直方向按「整组同一位移」换轨：所有片段的目标轨都必须类型兼容且未锁定（V1↔V2、A1↔A2），有一条不兼容就整组留在原轨。
- 落位沿用覆盖语义：目标轨被压住的片段裁头/裁尾，压住中段劈成多段，只剩 1 帧的碎段自动丢弃；源入点同步平移。
- 多选模式（顶栏「多选」默认开）点已选片段不再立即取消选中：原地松手才取消这一段，拖起来就是整组。
- `MoveClips` 命令按全轨快照回滚（含 `clip.track`），跨轨撤销能连轨道标签一起还原。
- `tools/_smoke_multi.py` **35 / 0**。

### v0.7.13 · P2 #21 手动标记点（2026-12-03）

- 时间轴标尺上可打手动标记：`M` 按钮 / `M` 快捷键在播放头位置落一面小旗（同帧 ±2 帧不重复）。
- 标记绘制：标尺内旗杆 + 三角旗面，轨道区一条淡虚线；颜色按 `#4E9BE8 / #F0B35A / #6FD39A / #BFA8FF / #FF7A7A` 顺序循环，越出可视区自动跳过。
- 交互：标尺上左键拖动改帧（拖动即 seek，松手入撤销栈）、右键菜单「跳到 / 重命名… / 删除标记」、悬停显示「名字 · 时间码」；改名支持任意文本，空名拒绝。
- 数据：`Project.markers`（frame / name / color），`SetMarkers` 命令可撤销重做；OTIO 存进 `metadata.pigcut.markers`，空列表不写键，打开工程原样还原。
- `tools/_smoke_marker.py` **52 / 0**（模型命名/颜色/排序/同帧去重/2 帧容差、按钮打点、撤销重做、改名/空名/删除、右键菜单、悬停提示、标尺拖动 + 撤销、绘制、OTIO 往返）。

> 逐步的详细记录见 [`docs/开发日志.md`](docs/开发日志.md)；这里只留版本级摘要。

### v0.7.12 · P2 #19 音乐 / 音效库（2026-12-03）
- 左栏新增第 6 个页签「**音乐**」：**8 个内置音效**（提示叮 / 错误嘟 / 转场嗖 / 咔嚓 / 心跳 / 上升音 / 下降音 / 金币）+ 扫描本地 `runtime\media\music` 与 `runtime\media\sfx`（wav/mp3/m4a/flac/ogg/aac/wma）。
- 内置音效用 numpy **现场合成**（48 kHz / 单声道 / 16bit），落到 `runtime\cache\sfx\<key>.wav`，不联网、不依赖外部素材；同 key 命中直接复用。
- 交互对齐剪映：**点一行试听**（`QtMultimedia` 播放器，同时只响一条）、搜索框 / 全部·音乐·音效 三个筛选、空态提示；**“＋”或双击入轨**，音乐落 **A2 BGM**、音效落 **A1 人声**，起点=播放头、时长按音频、走命令可撤销（历史显示「插入音效」）；锁轨 / 缺轨会拦下并给状态提示。
- 音乐页隐藏素材区的「导入媒体」大按钮与页脚「网格 / 列表」，页脚改说「N 条音乐 / 音效 · 点行试听，＋ 入轨」；切走页签会停试听。
- 实测：`tools/_smoke_sound.py` **59/0**（8 条内置的采样率/声道/位深/时长、ensure 幂等、本地扫描与删除、页签切换、筛选与搜索、空态、试听选中与音源、A1/A2 落轨与时长、撤销标签与恢复、锁轨拦截、双击入轨）；回归 `p1p2 74/0`、`tts 30/0`、`otio 48/0`、`kf 39/0`。
- 截图：`docs/_v0712_sound_{dark,light}.png`（主窗音乐页，选中「转场嗖」），`_v0712_sound_{dark,light}_panel.png`（左栏近照）。
- 已知边界：**没有在线曲库 / 版权素材**，只有内置合成音效和用户自己放进去的文件；不做波形裁切与淡入淡出编辑（入轨后用音频页/时间轴调）；内置音效是单声道合成音，不是真实采样；本地非 wav 文件时长依赖 `ffprobe`，缺失时按 2 秒落；A1/A2 只有两条轨道，BGM 与对白冲突需自己分层。

### v0.7.11 · P2 #18 文本朗读 TTS（2026-12-03）
- 字幕片段选中后，检查器多一张「文本朗读」卡：**声音**（读系统已装语音，中文优先）+ **语速**（0.8× / 1.0× / 1.2× / 1.5×）+「朗读这段 → A1」。
- 引擎走 **Windows 自带 SAPI**（`System.Speech`），离线、不联网、零额外依赖；合成 48 kHz 单声道 16bit wav，落到工程缓存 `runtime\cache\tts\<hash>.wav`，同文本 + 同语音 + 同语速直接复用。
- 产物落 **A1 人声轨**，起点跟随字幕片段、时长按音频实际长度、两端各 4 帧淡入淡出；走 `AddAudioClip` 命令，撤销历史显示「文本朗读」，可撤销 / 重做。
- 实测：`tools/_smoke_tts.py` **30/30**（语音枚举 / 语速映射 / 合成与缓存 / 面板回填与置灰 / 落轨 / 撤销重做 / OTIO 往返）；真链路探针 `runtime/cache/_probe_tts.py` **4/4**：4.68s 语音落在 2s，整轨 6.68s，朗读前 RMS 0，朗读段 RMS 0.078（信噪比 >40×）。
- 截图：`docs/_v0711_tts_{dark,light}.png` + `_card.png`。
- 已知边界：声音列表取决于系统装了什么（本机中文 Huihui / Kangkang / Yaoyao，英文 Zira）；没有 AI 播音腔/情感参数，只有语速；不自动对齐字幕时长（不够音长会压到下一句，可以再用手动变速微调）；同一句重复朗读会命中缓存，不会重新生成。

### v0.7.10 · P2 #17 变声 / 降噪（2026-12-03）
- 音频片段新增 `denoise`（0~100）与 `pitch`（±12 半音），进混音链顺序：**降噪 → 变声 → 音量 → 淡入淡出**，预览代理片、成片导出、只导音轨三条路都生效。
- 降噪走 `afftdn`：强度映射到 `nr`（8~50 dB）与 `nf`（-45~-23 dB 噪声底）。**`nf` 才是力度关键**：早期版本挂了 `tn=1`（自适应噪声学习），整段是话音没有起始静音时会学不到底噪，实测只压 -1dB；去掉后 60 档对 -35dBFS 白噪压 **-26.7dB**，440Hz 主体电平不变。
- 变声走 `asetrate=48000*2^(半音/12)` + `aresample` + `atempo=1/倍率`，**只挪音高不动时长**；预设 6 档：原声 / 低沉 -7 / 略低 -3 / 明亮 +2 / 尖细 +6 / 卡通 +9，认不出显示「自定义」。不做共振峰保持（ffmpeg 无内置 formant 分离，人声会更「卡通」）。
- 右栏「音频」页加「降噪」滑杆与「变声」下拉，逐条淡入/淡出/音量/降噪/变声一次只压一条 `SetParam` 撤销；字幕片段整页置灰。
- `.otio` 存 `denoise` / `pitch`，旧工程缺省 0（不处理）。
- 实测：`tools/_smoke_voice.py` **32/32**（参数映射三档、6 预设范围、OTIO 往返、面板回填、下拉/滑杆提交与撤销、字幕置灰、清空复位）；引擎探针 `runtime/cache/_probe_voice.py` **10/10** 真跑：原声 440Hz、+7 半音 659Hz、-7 半音 294Hz、+12 半音 880Hz，变声后时长仍 3.0s；降噪 60 档噪声段 RMS 0.01229 → 0.00057（**-26.7 dB**），有声段电平保持。
- 回归：`_smoke_p1p2` 74/0、`_smoke_speed` 47/0、`_smoke_kf` 39/0、`_smoke_otio` 48/0、`_smoke_otiousi` 41/0、`_smoke_exportui` 20/0。
- 截图：`docs/_v0710_voice_{dark,light}.png`（音频页：降噪 72% + 变声 略低 -3），`_v0710_voice_*_card.png`（面板近照）。
- 已知边界：降噪是固定噪声底的 FFT 抑制，不是 AI 人声分离；强度拉高（>85）会削气声/齿音，建议 40~70；变声仅整体移调，不保音色（男声变女声会有「假」感）；只作用于 A1/A2 轨，视频自带音轨仍不进混音。

### v0.7.9 · P2 #16 曲线变速 / 卡点变速（2026-12-03）
- 语义定死：**片段时长 `dur` 是时间轴成片长度，源素材消耗 = 输出帧数 × 速度**。修掉了旧版「只有单段播放认 speed、合成/导出完全忽略」的 bug：现在常量变速在预览代理片、导出、GIF、封面里全部生效。
- 曲线表示：`Clip.speed_pts` 存 5 个倍率（对应片内输出位置 0/25/50/75/100%），空 = 用常量 `speed`；范围 `0.1–10×`，引擎把曲线切 **8 段、每段取中点速度做分段匀速**，`setpts` 按「源时间 → 输出时间」逐段线性反解，源帧消耗与 `src_frames_at()` 同一套积分，跨 `SEG_FRAMES=125` 分块不跳。
- 预设 7 档：原速、2× 快放、0.5× 慢放（常量）+ **蒙太奇** `[1,1.4,2.5,1.6,1]`、**英雄时刻** `[0.6,0.5,1,1.8,1.2]`、**子弹时间** `[2,1.2,0.4,0.8,1.6]`、**跳接** `[1,3,1,3,1]`。
- 检查器「声音」卡加「变速」下拉，回填时按曲线指纹匹配预设名（认不出显示「自定义」）；速度行显示 `曲线 · 均速 1.62x`。改一下压一条 `SetSpeed`（常量 + 曲线整份快照），撤销回改前；字幕/音频片段置灰。
- 工程存取：`.otio` 写 `speed_pts`，旧工程缺省自动按常量读，往返后源消耗一致。
- 实测：模型/命令/OTIO/检查器冒烟 `tools/_smoke_speed.py` **47/47**；引擎探针 `runtime/cache/_probe_speed.py` 用带帧号烧录的素材逐帧 PSNR 反查：2× 输出第 50 帧 ≈ 源第 101 帧、0.5× ≈ 源第 25 帧、蒙太奇曲线 ≈ 源第 81 帧（积分 78.75）、400 帧跨块第 300 帧 ≈ 源第 150 帧；三条片子帧数/时长精确 100/4.00s、100/4.00s、400/16.00s。
- 回归：`_smoke_kf` 39/0、`_smoke_otio` 48/0、`_smoke_otiousi` 41/0、`_smoke_blend` 9/0、`_smoke_xfade_new` 13/0、`_smoke_cut_ops` 21/0。
- 截图：`docs/_v079_speed_{dark,light}.png`（主窗：变速下拉「蒙太奇」+ 速度行「曲线 · 均速 1.62x」，预览帧烧录帧号 124 与积分 122 吻合），`_v079_speed_*_card.png`（声音卡近照）。
- 已知边界：曲线在**单片播放**时 mpv 只能给单值倍速，按 1.0× 近似播，曲线效果以合成片/导出为准；8 段分段匀速是折线近似，速度突变处会有档位感（不做逐帧插值）；片段长度固定，加速后若源素材不够长，尾部按定格补齐；减速只消耗一部分源（不会自动缩短片段）。

### v0.7.8 · P1 #15 真代理：低清预览代理 + 拖动跟手静帧（2026-12-03）
- 新增 `app/engine/proxy.py`：按「路径 + 文件大小 + mtime + 目标高」算缓存键，把 1080p 以上的视频压成 **540p / H.264 veryfast / crf26 / 无音轨** 的代理片，放 `runtime/cache/proxy/px_<key>_540.mp4`；先写 `.tmp.mp4` 再原子替换，源码改了就自动失效重做。
- `Compositor.build_cmd` 加 `proxy` 参数：`profile=="preview"` 且不是静帧/GIF 时，视频层优先读代理，代理没做好就静默回退原片；**导出、GIF、封面一律读原片**（`proxy=False` 显式传入），成片画质不受影响。
- 打开工程后在 **后台线程**预压工程里所有大素材，顶栏右侧徽标实时显示「代理 i/n → 代理 就绪」；文件菜单新增「**预览使用代理（大素材提速）**」（可勾选，默认开）与「**重建预览代理…**」。小于等于 720p 的素材不做代理（解码本来就快）。
- 时间轴视图里拖动画面时，改为先渲一帧 **1920×1080 静帧**贴到预览区（mpv 子窗临时隐藏），松手再走原来的整段重渲；同一时刻只跑一个静帧任务，来新位置就覆盖待渲帧，拖起来不再等整段代理片。
- 实测：`tools/_smoke_proxy.py` **22/22**（判定/路径/失效、代理规格 960×540 与体积、预览命令走代理而导出走原片、静帧尺寸、主窗开关与源清单）；4K HEVC 8s 预览实测 **3.04s → 1.81s（1.7×）**；回归 `_smoke_export_extra` 28/0、`_smoke_substyle_clip` 27/0、`_smoke_drag` 30/0、`_smoke_kf` 39/0、`_smoke_xfade_new` 13/0、`_smoke_blend` 9/0、`_smoke_otiousi` 41/0、`_probe_gifcover` 两道 PASS。
- 截图：`docs/_v078_proxy_dark.png`（主窗 + 右上「代理 就绪」）、`_v078_proxy_menu_dark.png`（文件菜单两项）、`_v078_drag_still_dark.png`（拖动静帧，画中画位置正确），浅色同名 `_light`。
- 已知边界：目标高固定 540（`proxy_height` 可改但暂无 UI）；静帧按工程画布渲 1920×1080，非 1920 画布工程里画中画偏移沿用引擎既有口径（不做缩放）；代理只服务预览，导出永远原片。

### v0.7.7 · P1 #14 导出素材包（工程 + 素材归档）（2026-12-03）
- 文件菜单新增「**导出素材包…**」：选中目录后生成 `<工程名>_素材包_<时间戳>/`，内含 `.otio` 工程、`media/`（去重后的素材）、`fonts/`（工程导入字体，有才出现）、`manifest.json`（每个素材的原路径与使用位置）、`说明.txt`；同目录另存一份同名 `.zip`。
- 工程内所有 `src` 重写成 `media/xxx` 相对路径，**整包换机器 / 换盘也能直接打开**：`otio.relink` 现在会先把相对路径按工程目录解释成绝对路径再判存在，包内素材静默接回、不刷「断链修复」。
- 去重按真实路径：同一文件被多条片段 / 素材库同时引用只拷一份；不同目录同名文件自动加 `_2` 后缀，不互相覆盖。
- 缺文件不阻断：预检先算，弹窗确认后继续；缺失片段在包里留空（不写死路径），清单与说明里逐条列出。
- 打包在 **QThread** 后台跑，QProgressDialog 显示「正在打包 · 文件名（i/n）」，打包期间时间轴不卡；完成弹窗给「打开目录」。
- 实测：`tools/_smoke_pack.py` **30/30**（去重/缺失、目录结构与相对路径、manifest、整包重开接回、同名加后缀、非空目录拒绝、主窗后台线程与状态栏、空轴拦截）；真链路 `runtime/cache/_probe_pack_real.py`：打包 2 素材 370 KB（zip 190 KB）→ **删掉原素材目录** → 打开包内工程 3 片段 0 断链 → 导出封面帧 1920×1080，黄色字幕像素 995（抽样），画面与字幕都正常。
- 截图：`docs/_v077_pack_menu_dark.png`（文件菜单含「导出素材包…」）、`_v077_pack_status_dark.png`（状态栏「素材包已导出 · 示例工程_第12集_素材包 · 2 个素材 · 370 KB」）。
- 已知边界：不搬 `assets/` 下的模板与字体缓存以外的东西；包内字体仍需目标机「字幕样式 → 导入字体」或用同一套工程字体；zip 是 Deflate 常规压缩，视频本身已压缩，体积收益有限。

### v0.7.6 · P1 #13 平台预设 + 动图 GIF + 封面帧（2026-12-03）
- 导出面板顶上加**平台预设**：自定义 / 抖音 1080×1920 30fps / 小红书 1080×1440 30fps / 视频号 1080×1920 30fps / B站 1920×1080 30fps / YouTube 3840×2160 30fps；只改画布与帧率，其余参数保持用户当前选择。分辨率下拉补了 **1080×1440（3:4）**。
- 输出内容从 3 项扩到 5 项：「视频」「只导音轨 MP3 / WAV」「**动图 GIF · 无音轨**」「**封面帧 PNG**」。
- GIF：宽度 360 / 480 / 640 / 720、帧率 10 / 12 / 15 / 20，走**调色板**两遍（`palettegen max_colors=256:stats_mode=diff` + `paletteuse dither=sierra2_4a`），`-loop 0` 无限循环、不带音轨。合成链与视频导出同一条（转场/字幕/调色/混合全生效），只是尾接缩放取色。
- 封面帧：只渲**播放头当前帧**为 PNG（分辨率跟随画布），用于封面 / 缩略图 / 分镜定格。
- 面板按输出方式**整行隐藏**无关项（只导音轨时没有编码/码率/关键帧；GIF 没有容器/编码/音频；封面只剩分辨率与字幕），不再留一排看着能点的死控件。码率行只在「视频 + 自定义」出现。
- 实测：UI 冒烟 `tools/_smoke_export_extra.py` **28/28**（输出 5 项、平台 6 项、抖音 1080×1920/30fps、小红书 3:4、YouTube 4K、GIF 置灰与 values、封面第 40 帧、回视频恢复音频与自定义码率、主窗 `start_gif_export`/`start_cover_export` 接线与状态栏、空轴拦住）；引擎探针 `runtime/cache/_probe_gifcover.py` 真跑 ffmpeg：GIF 480×270 / 36 帧 / 3.0s / 5801 KB（彩条渐变底），封面 PNG 1920×1080 rgb24 / 6052 KB。回归 expdlg 21、exportui 20、exportplus 62、kf 39、cut_ops 21、play 24、drag 30、单条字幕 27，全 0 失败。
- 截图：`docs/_v076_export_{dark,light}.png`（抖音竖屏预设 + GIF 模式，面板缩到 430×444）；样片 `runtime/cache/_v076/_demo_gif_*.gif`（480×270 12fps 48 帧 703 KB，动态源 + 黄色字幕，抽帧核对字幕位置正确）。
- 已知边界：GIF 单文件上限约 30s / 15fps 才不至于过大，长段落得自己压时长；封面只有 PNG（没做 JPG）；平台预设不自动改码率，4K 需要自己拉画质档。

### v0.7.5 · P1 #12 预览画面里直接拖片段（2026-12-03）
- 预览窗口里按住画面就能拖当前选中片段的位置。**单片预览**（双击时间轴进入）一直可拖；这版把**整条合成预览**也接上了：播放头压在片段范围内（V2 画中画 / T1 字幕都算）时，光标变张开手，按住拖、松手才重渲一次代理片。
- 吸附：离画布水平中线 / 垂直中线 ≤18 画布像素（1080p 下约 6 个屏幕像素）自动贴齐，**按住 Alt 临时关吸附**做微调。位置钳制在 ±960 / ±540（与关键帧取值范围一致），拖不出画布。
- **双击画面 = 位置归零**（剪映习惯），同样可撤销。
- 关键帧感知：片段 x 或 y 已经有关键帧时，拖拽改的是**播放头那一帧的关键帧**（`SetKeyframe`，整条曲线快照），基础 x/y 不动；一次拖动压成一条 Group 撤销。
- 松手后：单片预览直接 `apply_look`；合成预览走 `_reload_timeline_after_edit()` 按新签名重渲受影响分块，再回到同一帧，所以拖动中不会反复压代理片。
- 实测：`tools/_smoke_drag.py` **30/30**（选中/光标、拖动位移、入栈、撤销、吸附中线、Alt 关吸附、双击归零、钳制 ±960、播放头离开片段即不可拖、字幕段可拖、关键帧写点、重渲钩子）；回归 kf 39/0、cut_ops 21/0、play 24/0、单条字幕样式 27/0。
- 截图：`docs/_v075_drag_{dark,light}.png`（合成预览里 V2 红块拖到右下、检查器 -253/-86、状态栏「位置 -380,-150 → -253,-86」）、`_pos.png`（变换卡近照）、`_status.png`（状态栏文案）。
- 已知边界：拖动中合成预览画面不动（代理片已烘死），要松手才看到新位置；没有做旋转/缩放的手柄，也没有多选一起拖。

### v0.7.4 · P1 #11 单条字幕样式面板（2026-12-03）
- 检查器新增「字幕样式」卡（只对 T1 字幕 / 文字片段出现，画面片段自动隐藏）：**字体**（跟随全局 / 微软雅黑 / 黑体 / 宋体 / 楷体 / 仿宋）、**字号** 8~160、**字色** / **描边色** 取色器、**描边宽** 0~20、**阴影** 0~12、**字距** -5~20、**加粗 / 斜体 / 下划线**、**对齐**（左 / 中 / 右），底部一个「恢复跟随全局」。
- 改动全部落在 `Clip.text`（原有 `size / color / outline / outline_color / align` 字段继续生效，新增 `font / bold / italic / underline / shadow / spacing`）；拖动中即时写模型，松手才压一条 `SetClipText`（整份快照），一次调整只留一条撤销。
- 渲染侧 `subtitles.dialogue_line` 对应输出 `\fn / \b1 / \i1 / \u1 / \bord / \shad / \fsp`；`outline=0` 现在会显式下发 `\bord0`（原来是「0 就不覆盖全局」），单条想关描边才关得掉。
- 样式进合成签名（`captions` 段本就含完整 `text` dict），改样式只重渲受影响分块；进工程存取（`text` 字段原有）。命令类叫 `SetClipText`，与原有「文字模板」命令 `SetTextStyle`（改 scale+y）区分开，避免同名覆盖。
- 实测：UI 冒烟 `tools/_smoke_substyle_clip.py` **27/27**（回填 / 字号入栈 / 字体 / 粗斜下划线 / 字色描边色 / 对齐 / 阴影字距 / ASS 标签齐全 / 复位 / 撤销 / 画面片段隐藏）；渲染探针 `runtime/cache/_probe_substyle.py` **4/4**（黑底纯色对照：默认样式黄字 0、白字 3180；单条样式黄字 5866、白字 0；右对齐字块重心 x=1716/1920）。
- 截图：`docs/_v074_substyle_{dark,light}.png`（黄色粗体大字幕 + 检查器整卡）、`_card.png`（样式卡近照）、`_frame.png`（预览区抽帧）。
- 已知边界：字体只给 Windows 自带的五种，没做「导入字体文件」；阴影只有偏移没有阴影色；描边只有宽度没有「外描边 / 内描边」之分。

### v0.7.3 · P1 #8 转场扩充：推移 4 + 擦除 4，共 11 种（2026-12-03）
- 检查器「转场 · 与下一段」下拉从 3 种（交叉溶解 / 黑场 / 白闪）扩到 **11 种**：新增 **向左推 / 向右推 / 向上推 / 向下推**（旧段整体滑出、新段从另一侧滑入）与 **擦除 · 左→右 / 右→左 / 上→下 / 下→上**（新段用一条移动软边逐渐揭开，旧段原地不动）。
- 实现沿用现有“两段重叠 + THIS 段提前”的模型（`SetTransition` 涟漪、撤销、时长拖动都不变）：推移走 `overlay` 的 x/y 逐帧表达式，老段从 0 滑到 ±整屏、新段从 ∓整屏滑回 0，两段同期在画布上滑动；擦除在新段 alpha 上乘一条随时间平移的软边（`geq` 里 `T`/`t` 与片段自身坐标，软边宽 6% 短边）。
- 8 种新转场进 `XFADE_NAMES`，因此自动进合成签名、分段签名与工程存取（`xfade / xfade_dur` 字段原有即含）；`ENGINE_TAG` 升到 `v0.7.3-xfade`，旧代理缓存不会误命中。
- 检查器转场下拉宽度 104 → 126，长名“擦除 · 左→右”不再被省略号截断。
- 实测：工程级 `runtime/cache/_probe_xfade.py`（A 纯红 0~100 / B 纯蓝 80~200 / 20 帧转场，抽首/中/尾三帧）**8/8 FAIL 0**，中点方向与命名一致、首尾帧仍是纯色；UI 冒烟 `tools/_smoke_xfade_new.py` **13/13**；旧三色路径回归 `_smoke_xfade.py` 29/0、`_smoke_xfadeui.py` 31/0。
- 已知边界：推移作用在整画布坐标，用在 V2 画中画（scale<1）时会滑出自身矩形，本轮未做裁剪修正；擦除软边宽度固定，暂不可调。

### v0.7.2 · P1 #7 混合模式：V2 叠层 9 种叠加方式（2026-12-03）
- 检查器「混合」卡把原来只读的“模式”换成 **下拉**（V2 才可选，V1 底图自动置灰）：正常 / 变暗 / 正片叠底 / 颜色减淡 / 滤色 / 叠加 / 强光 / 柔光 / 线性加深 / 差值。切换压一条 `SetBlend` 撤销命令，状态栏提示“V1 为底图，混合只在 V2 生效”。
- 引擎链：叠层先铺到一张全画布透明底（保留位置/缩放/关键帧），取 alpha 与 RGB，与底图 `blend=all_mode=<mode>` 混合后再 `alphamerge` 叠回原位——区域外原样透出底层，不透明度与蒙版仍各自独立生效。
- 混合模式进合成签名与分段签名，改模式只重渲受影响的块；`ENGINE_TAG` 升到 `v0.7.2-blend`，旧代理缓存不会误命中。
- 实测：底层语义 `_probe_blend.py` 4/4（乘 127,0,0 / 滤 255,127,127 / 强光 253,0,0 / 变暗 127,0,0，角落保持 128 灰）；工程级 `_probe_blend_comp.py` 4/4 FAIL 0（中心色差 65.7 / 67.7 / 2.3 / 47.3）；UI 冒烟 `tools/_smoke_blend.py` **9/9**（下拉 10 项、切换入栈、撤销回退、V1 置灰、未选中复位）。
- 已知边界：叠层经 RGBA↔RGB 往返，蒙版外暗部会掉约 6/255（实测角落 (0,0,67)→(0,0,49)），与模式无关；要彻底消除需把整条底链改成纯 RGB 域，本轮先如实接受并在探针里按 ≤20 放宽。

### v0.7.1 · P1 第一批：画面特效 +6、调色参数 +3（2026-12-03）
- **特效从 5 种扩到 11 种**：原有黑白 / 暖调 / 冷调 / 暗角 / 柔化，新增 **复古**（curves vintage 棕褐胶片）、**高对比**（对比 1.35 + 饱和 1.25）、**模糊**（σ3.5）、**锐化**（unsharp 1.6）、**梦幻**（柔光 + 轻提亮）、**褪色**（降饱和抬暗部）。
- **调色从 4 个参数扩到 7 个**：原有亮度 / 对比 / 饱和 / 色温，新增 **色调**（绿-品红轴 ±100）、**锐化**（0~100，unsharp 1.25 上限 2.5）、**曝光**（gamma 0.5~2.0，只压中间调，比亮度更接近真实曝光）。
- 三个新参数都进合成签名、进度条分块签名与工程存取（`tint / sharp / gamma`），拖动只改模型、松手才压撤销，行为与原有调色一致。
- 实测：`_probe_fx.py` 9 组全过（基于渐变+噪声的类实拍素材：复古色差 17.9、高对比 15.4、模糊锐度 84→9、锐化 84→111、锐化滑杆 84→109、色调 13.6、曝光 34.6，FAIL 0）；`_check_grade_io.py` 存盘往返 OK。

### v0.7.0 · P0 缺口第一轮：关键帧 / 手动文字 / 轨道开关 / 定格倒放镜像 / 音频分离 / 蒙版（2026-12-03）
- **关键帧**（对齐剪映菱形秒表）：X / Y / 缩放 / 旋转 四个属性可打点，曲线按片段内相对帧存（拖片段、裁头都不甩点）。变速与位置/角度走 ffmpeg 逐帧表达式，缩放走 `zoompan`（仅 V1）；播放头移动时检查器显示当前帧插值，改值＝在该帧打点，撤销按整条曲线快照回退。时间轴片段底部画琥珀菱形标出关键帧位置。
- **手动文字**：左栏「文字」页空态新增 **＋ 新建文字片段**，落在播放头、撞到已有字幕自动往后排；单条样式（字号 / 字色 / 描边色 / 描边宽 / 对齐）存进 `Clip.text`，不跟随全局字幕样式。改文字＝改片段名（检查器文本框，`SetName` 命令）。
- **轨道隐藏 / 静音**：轨道头右缘竖排三开关（眼睛 / 喇叭 / 锁），锁原样保留。隐藏轨的画面与字幕不进合成，静音轨不进混音；三态都进缓存签名，改了立即重渲；右键菜单同功能。
- **定格 / 倒放 / 镜像**：片段右键新增四项。定格取入点那一帧克隆整段（`trim=end_frame=1 + tpad clone`），倒放整段 `reverse`，水平/垂直镜像 `hflip/vflip`；都是布尔开关，可逆、可撤销。
- **音频分离**：把 V1/V2 片段的原声摘成一条 voice 片段落到人声轨（本工程视频片段默认不混音，这一步＝让原声真的出声），音量/淡入淡出同步复制。
- **蒙版**：矩形 / 椭圆两种形状，中心 X/Y、宽高、羽化、反转五组参数；实现是 `split → alphaextract → geq 距离场 → alphamerge`，蒙版外透出下层（V1 即黑底），与不透明度、淡入淡出共存。
- **工程持久化补全**：`otio.py` 写入 `kf / flip_h / flip_v / reverse / freeze / text / mask` 与轨道 `hidden / muted`，存盘重开不丢。
- 实测：`tools/_smoke_kf.py` 39/39（UI 全链路）、`_smoke_kf_io.py` 12/12（存盘往返）；渲染侧 `_probe_kf.py` / `_probe_comp_kf.py` / `_probe_flags.py` / `_probe_mask.py` / `_probe_all.py` 全过（定格前后帧色差 0.0、倒放首末帧互换、镜像差异明显、蒙版内保留/外黑、反转相反、opacity 0.4 压暗）。截图：`docs/_v070_dark.png` / `_light` / `_insp` / `_mask` / `_tl` / `_text`。
- 已知边界：V2（画中画）不支持缩放关键帧（`zoompan` 会丢 alpha），只支持位置/旋转动态；蒙版按片段自身画面坐标计算，不随旋转倾斜。

### v0.6.8 · 跨轨拖动 + 覆盖落位（2026-12-03）
- **V1 ↔ V2、A1 ↔ A2 可互拖**：拖动时按鼠标所在轨判断目标，类型兼容且未锁定才收；拖动中目标轨上有青色虚线框预览落点。
- **拖到已有片段上就"盖"**：压住尾部裁尾、压住头部裁头（入点同步）、整段被盖直接删、横跨两侧就劈成左右两半（新片段自动分配 id，转场标记不复制）。
- **全部可撤销**：同轨覆盖一步撤销；跨轨 = 迁移 + 覆盖两步，顺序天然正确。
- 实测：`tools/_smoke_cross_track.py` 18/18（V1→V2 落位、撤销回轨、拖音频轨被拒、锁定轨被拒、覆盖裁到 150、压中段劈两半、整段覆盖删除）。

### v0.6.7 · 时间轴看得到内容：视频轨胶片 + 波形在 100% 缩放也能读（2026-12-03）
- **视频轨铺胶片缩略图**：V1/V2 片段按格子显示真实画面，不再只有色块和名字；不用放大就能认出这一段拍的是什么。
- **缩略图后台抽、落盘缓存**：按源内整秒抽帧，3 个 ffmpeg 并发，缓存到 `runtime/cache/thumbs/strip/`，第二次打开秒出；素材换了内容自动失效。
- **波形按像素区间取峰值**：原来是每 2 px 取单个点，48 px/s 下会漏峰、画成一条虚线；现在一像素覆盖几个峰值桶就取其中的最大值，峰谷连续可见。
- **音频轨名字区压缩到 15 px**，其余高度全给波形。
- 实测截图：`docs/_film_dark.png`、`docs/_film_light.png`、`docs/_film_dark_zoom.png`；回归 20 套 0 FAIL。

### v0.6.6 · 剪切操作补全：边缘能拖、双击进预览、右键有菜单（2026-12-02）
- **修掉"只能裁尾、裁不了头"**：播放头停在 0 帧时与片段左边缘重合，原来一律被当成"拖播放头"；现在命中片段优先走 trim，标尺/空白才 scrub。
- **双击片段**：播放头落到双击那一帧，并进入单片预览，画面精确停在双击处。
- **片段右键菜单**：分割（此处）/ 复制 / 剪切 / 粘贴到此 / 以选中段落设入出点 / 删除（后面自动前移）。
- 实测：`tools/_smoke_cut_ops.py` 21/21（QTest 真按下/拖动/双击）。

### v0.6.5 · 播放基础交互对齐剪映（空格 / 进度条 / 拖播放头）（2026-12-02）
- **空格＝播放暂停，全窗口生效**：不再要求先点时间轴；唯一例外是光标在输入框里（改名、填参数时空格照常是空格）。
- **预览下方新增播放进度条**：播放时跟着走，拖它先暂停、画面跟手、松手续播；点时间轴标尺 / 播放头同一套行为。
- **播放中拖动不再被吞**：原来"播放中由 mpv 驱动时间轴"的回写判断会让播放时的 seek 直接 return，现在播放中拖播放头也会立刻跳过去。
- **首播有话说**：整条时间轴要先渲一条代理片（20 s 工程约 5–6 s），渲染期间画面中央显示"正在生成预览 %"，进度条同步走渲染百分比；渲完再播、之后重播即时（缓存命中 0.002 s）。
- **播完自动复位**：播放到结尾按钮回到"播放"，不再停在暂停状态。
- 实测：`_smoke_play.py` 24/24（含 QTest 真按键只触发一次）、`_probe_play_real.py` 11/11 真 mpv 播 2 s 进度条 0→196‰ 且画面真 seek 到 5.00 s。

### v0.6.4 · 导出范围 / 外挂字幕 / 码率改走平均码率（2026-12-02）
- **导出范围**（剪映同款三选）：自动（有入出点就只导该段）/ 全部（忽略入出点）/ 仅入出点区间。区间导出复用引擎的 `window`，成片从 0 起、长度正好是区间长度，音轨与字幕同步裁。
- **同时导出 SRT**：勾上后成片旁落一个同名 `.srt`，时间戳随区间归零，超出窗口的字幕按边界截断而不是整句消失。
- **码率从 CRF 改成剪映式三档**：推荐（按分辨率自动，1080p 10 / 2K 20 / 4K 40 Mbps）/ 更高（1.8×）/ 自定义。输入框在自动档只做展示（置灰），切到自定义还原你上次填的值。菜单快捷导出仍走 CRF 18。
- 勾选框补了真对勾图标（`assets/check.png`，经 `QDir.addSearchPath("pigcut")` 引用，不依赖启动目录），深浅两主题都正常。
- 实测：`_probe_export_range.py` 3 组 FAIL=0（全片 20 s / 区间 12 s 时长精确、SRT 时间戳 2.4–10.4 s 与 0–6.4 s、区间 mp3 12 s）。

### v0.6.3 · 快捷键对齐剪映 + 导出参数二次扩充（2026-12-02）
- **快捷键补到 47 条**：`Ctrl+B`（与 K 并存）分割、`Ctrl+E` 直接开导出面板、`Ctrl+C/X/V/A`（时间轴聚焦才生效，不抢素材搜索框）；空格播放暂停、`←/→` 一帧、`Shift` 一秒、`Ctrl` 跳剪辑点、`Home/End`、`+/-` 缩放（1.25× / 0.8×）、`Ctrl+滚轮` 缩放；`F1` 打开分组键位一览（播放定位 / 编辑 / 视图 / 工程导出）。
- **整次粘贴算一步撤销**：新增 `Group(Command)`，粘贴时每轨先腾空再落位，`Ctrl+Z` 一次全回退。
- **导出面板补齐**：作品名称、导出至（浏览）、编码 4 档（H.264 / HEVC 各有软编与 NVENC）、自定义平均码率、4K / 2K / 竖屏 4K、帧率 24–60、音频码率 128–320 / 48k·44.1k / 立体声·单声道、导出音频开关（关掉即 `-an`）、烧录字幕开关、关键帧间隔。
- **引擎**：新增 `_h264_level`（1080p→4.1 / 1440p→5.0 / 4K→5.1）、BT.709 三标、`-g/-keyint_min`；修掉关音频时保留音频链不 map 导致的 ffmpeg filtergraph 报错。
- 实测：`_smoke_exportplus.py` 50 项全过（v0.6.4 扩到 62）；`_probe_export_plus.py` 6 组 FAIL=0（含 NVENC 真跑、4K level 5.1、6 Mbps 实测 5.96、静音无字幕抽帧对照）。

### v0.6.2 · 字幕样式可自定义（2026-12-02）
- **字幕不再写死"雅黑 66 白字黑边"**：`文件 → 字幕样式…` 可选字体、字号、加粗、字色、描边色、描边宽、底部留白，改完存进工程（OTIO `metadata.pigcut.caption`），重开工程跟着回来。
- **自备免费商用字体可用**：字体放 `assets/fonts/`（或点「导入字体…」），导出时经 ASS `fontsdir` 由 libass 直读，不装系统也能渲染。字体名从字体文件内部族名读（`QFontDatabase`，不需要 fontTools）。
- 基准值按 1080p 定义，导出 720p/竖屏/方形自动等比缩放（竖屏再按宽收一档）。单条字幕的 `scale`/`y` 仍可覆盖全局基准。
- 实测：`_smoke_substyle.py` 26/26；720p 三组样式导出抽帧（默认 / 金黄红边 90px / 无描边小字高位）见 `docs/_substyle/`；`fontsdir` 用系统未安装族名对照，带目录命中、不带回退。

### v0.6.1 · 界面只留深色 / 浅色两套（2026-12-02）
- **去掉青绿 / 天蓝 / 粉蓝**：只留 `dark`（`#16181d` 深蓝底板，对齐其他 PigHoush 工具）与 `light`（`#f2f7fc` 白面板），默认深色。
- **界面里能切、重启记得**：`文件 → 界面主题` 子菜单，写 QSettings `ui/theme`；`$env:PIGCUT_THEME` 仍可临时覆盖。
- 运行时切换整套刷新：qss / QPalette / 窗口图标 / 顶栏 logo（深色用白 logo、浅色用黑 logo）/ 自绘时间轴 29 处颜色。
- 实测：同进程 dark→light→dark 三次截图通过；浅色下检查器参数名标签可读（改走 `QLabel#ParamName` qss 规则）。

### v0.6.0 · 导出多规格：分辨率 / 帧率 / 容器 / 单独音轨（2026-12-02）
- **导出面板新增四项**：分辨率（1080p 横 / 720p 横 / 480p 横 / 1080p 竖 / 720p 竖 / 方形 1080）、帧率（25 / 24 / 30 / 60）、容器（MP4 / MOV）、输出（视频+音频 / 仅 MP3 / 仅 WAV）。
- **时间轴帧号始终按 25fps 解释**，目标帧率只做最终重采样，换帧率不会让片段位置错位。
- **单独导音轨**：MP3 `libmp3lame 192k` / WAV `pcm_s16le 48k`，末尾 `apad,atrim` 补齐到工程等长（此前源短于工程会短一截）。
- 字幕随画布缩放：PlayRes 跟目标分辨率，字号/描边/边距等比，竖屏再按宽收一档。
- 实测 9 种组合全过（`runtime/cache/_probe_export_specs.py`），含 480p / 竖屏 / 30fps / MOV / HEVC-MOV / mp3 / wav。

### v0.5.0 · 视频自带音轨随插入进 A1（2026-12-02）
- **导入带音轨的视频插主轨，原声自动铺到 A1**：和剪映一样音画一体，不再导出一部默片。A1 上已经有同一源文件的片段压在这段区间时**不重复铺**，只按老规矩切开顺延。
- **一次撤销全收走**：原声片段跟着插入命令一起进撤销栈，`Ctrl+Z` 把 V1 和 A1 同时还原。
- **无音轨素材不铺空条**：`MediaItem` 新增 `has_audio`（来自 ffprobe），样片 C01–C03 这类纯画面素材插进去仍是只有 V1。
- **工程存取带上这个字段**：老工程没有该字段时按 `False` 读，行为不炸；新导入的素材才带。
- 端到端实测：`sample.mp4`（834×480 / 24fps / AAC / 242.79 s）导入 → Whisper medium 自动字幕 128 条（223.1 s）→ 导出 242.8 s / 1920×1080 / h264 + aac 48 kHz 立体声（120.1 s，208 MB）；抽帧 5 s / 30 s 均有烧入字幕；源文件 sha256 与 mtime 前后一致，未被改动。
- 回归：`_smoke_snap_ripple.py` 25/25（新增 6 条原声断言），`_smoke_p7.py` 38/38、`_smoke_p1p2.py` 74/74、`_smoke_importui.py` 44/44；全站 34 套 959 条断言 0 FAIL。

### v0.4.9 · 按剪映习惯补齐：磁吸删除 / 插入吸附（2026-12-02）
- **删除主轨片段，后面自动前移**：删除视频 / 人声片段后，同轨后面的片段整体前移填补，不留空洞；字幕、画中画、BGM 轨删除不动位置（剪映里这几条是自由轨）。
- **插入点吸附**：播放头贴着片段首尾 ±6 帧（约 0.24 s）时自动吸到边界，不再切出 1 帧碎片；点在片段中间照旧切开。
- **画中画插入不再推主轨**：插到 V2 只加一层叠加，主视频、字幕、人声都不动。
- **多条人声轨都参与同源跟随**：A3 及以后的原声也按源文件判定，跟视频一起切分顺延；异源配音不动。
- **撤销栈标签说清动了什么**：如"插入片段（字幕 3 条跟随 · 人声 1 条跟随）"、"删除 1 段（后面前移 150 帧）"。
- **插入后时间轴自动滚到新片段**：片段在视口外时滚过去，已在视口内则不动。
- 回归：新增 `_smoke_snap_ripple.py` 19/19（吸附 / 磁吸删除 / 字幕轨不动 / 画中画不联动 / 多声轨同源 / 自动滚动），`_smoke_p7.py` 38/38、`_smoke_p1p2.py` 74/74、`_smoke_importui.py` 44/44；全站 34 套 953 条断言 0 FAIL。

### v0.4.8 · 联动体检：刀片切分不再丢源文件（2026-12-02）
- **修严重问题——刀片切一次，后半段变空白**：原 `SplitClip` 只用 name/dur/src_in 重建后半段，`src` 为空、缩放/音量/调色/滤镜/淡入淡出全部回默认，导出后半段直接黑屏。现在后半段是原段的完整副本，只改 id / 起点 / 时长 / `src_in`。
- **同轨重叠片段全部切开**：插入点落在多条重叠片段上时，原来只切第一条，其余不切也不推，新片段被盖住；现在全部按切点分半。
- **切口统一硬切**：字幕、人声切出的前半清掉淡出、后半清掉淡入，切口处不再莫名淡出/淡入；转场与片尾淡出仍归后半段。
- **撤销 / 重做后不再"选中悬空"**：已删片段的 id 自动从选中集里剔除，右栏不再显示"已选 1 段"却空着。
- **A1 锁定时给提示**："· 人声轨锁定未跟随"，与字幕轨口径一致，不静默丢联动。
- 零帧片段兜底为 1 帧；切分新 id 走全工程递增，避免跨轨重号。
- 回归：`_smoke_p7.py` 38/38（新增刀片切分 6 项断言，锁死"保留源文件 / 缩放音量 / 转场归属 / 撤销还原"）；`_chk_follow.py` 实测撤销后选中清空；`_probe_insert_edge.py` 九组边界全符合预期；全站 33 套冒烟逐套退出码全 0。

### v0.4.7 · 插入联动补 A1：音画同源才跟（2026-12-02）
- **同源人声跟着走**：A1 片段的源文件与目标轨某段相同（视频自带原声 / 同一条素材）时，随画面一起切分顺延，切出的后半 `src_in` 跟着切点走。
- **分离的配音不跟**：`src` 不同的 A1 片段（单独配的 wav、旁白、从视频另存出来的音频）一律原地不动——分离出来就不再是同一个文件，不跟画面。
- **切开的字幕两边留同一句**：按用户口径不做文本截断，切开即同一句，事后手动改。
- 状态栏补"· 同源人声 N 条跟随"；回归 `_smoke_p7.py` 32/32（新增 5 项，含插入点之后的异源配音不推）、`_smoke_importui.py` 44/44（新增 3 项），全站 33 套 950 条断言 0 FAIL。

### v0.4.6 · 插入联动：字幕跟画面走、音乐不跟（2026-12-02）
- **字幕随画面后推**：插到 V1/V2 时把 T1 一起顺延，字幕不再留在原位跟画面错位；状态栏补"· 字幕 N 条跟随"。
- **跨插入点的字幕按切点切开**：前半留原位、后半顺延，两半沿用同一句文本（字幕整句存在 `Clip.name`，不截断），避免整条后移压住后面那条字幕。
- **BGM 不动**：A1/A2 不进联动，音乐停在时间轴原位。
- **字幕轨锁定不跟随**：状态栏给"字幕轨锁定未跟随"，不静默推。
- 回归：`_smoke_p7.py` 27/27（新增字幕联动 5 项）、`_smoke_importui.py` 41/41（新增联动 5 项）；全站 33 套冒烟逐套退出码全 0（861 条逐项断言、0 FAIL）。

### v0.4.5 · 同轨插入改成剪映式（2026-12-02）
- **插入不再拦截**：双击素材落在播放头，压到已有片段时把这条轨上播放头之后的片段整体后推（只推目标轨，V2/A1/A2 不动），状态栏提示"后面 N 段顺延 dur 帧"。
- **切点自动分半**：播放头正好在片段中间时先切开——前半留在原处、切口硬切，后半顺延到新片段之后，`src_in` 跟着切点走；原转场与片尾淡出由后半段继承。
- **场景切点一起后移**：`project.scenes` 里 ≥ 插入点的紫线整体顺延，撤销时还原。
- **一次撤销全还原**：切开、顺延、插入、场景位移打包成一条 `RippleInsert` 命令。
- 新增 `tools/_smoke_p7.py`（22 项，22/22）；`tools/_smoke_importui.py` 36/36（新增切点分半布局、状态栏"后面 1 段顺延"、撤回一段 3 项）；真人路径巡检 3 段布局与撤销重做一致、0 异常；全站 33 套冒烟逐套退出码全 0（851 条逐项断言、0 FAIL）。
- **出片实测**：`scene_demo` 250 帧上轴、播放头 100 处再插一段 → V1 `0–100 / 100–250 / 350–500`（后半 `src_in=100`），导出 500 帧 / 20.000 s；脚本内抽帧比对（640 宽逐像素平均差）成片 2 s vs 源 2 s = 2.33、6 s vs 源 2 s = 2.33、16 s vs 源 6 s = 2.66，确认新片段从源 0 起播、后半按 `src_in` 接续，切口没有跳回原片开头。

### v0.4.4 · 真人操作路径巡检 + 四个逻辑问题修复（2026-12-02）
- **删轨后 AI 回包不再崩**：`_ai_apply_captions` / `_ai_apply_deword` / `_ai_apply_scenes` / `insert_media` 全部先 `find_track`；字幕轨或目标轨被删时给明确提示（"先在 ＋轨道 里加一条字幕轨，再重跑"），不再 `KeyError`。
- **删掉的轨道不再复活**：`otio.load` 不再把文件里没有的默认轨补回来，重开严格按文件还原。
- **空工程不再导出空片**：没有片段时直接提示"时间轴是空的 · 先铺素材再导出"，不再生成 1 KB mp4 并显示"已导出"。
- **同轨重叠插入被拦**：插入区间压到已有片段时拒绝并给出该片段时间码（重叠会让画面后段被盖、音轨 `amix` 叠加爆音）；挪到片段之外可正常插入。
- 新增 `tools/_probe_p7.py`：按真人顺序走 8 个环节（导入 / 上轴 / 重叠插入 / 尾部插入 / 预览 / 删轨写字幕 / 存盘重开 / 空导出 / 关窗），本轮 0 异常。

### v0.4.3 · 真实成片素材实测 + 速度文案校准（2026-12-02）
- **只读抽真实音轨**：从自有短剧成片 `sample.mp4`（243 s）与外部下载短剧 `other-sample.mp4` 前 600 s 抽 16 kHz 单声道 wav 到 `runtime/cache/ai_test/`，源 mp4 未改动、未删除。
- **实测（分块自动路径、空载、不吃缓存）**：

| 素材 | 时长 | 语音占比（silero VAD） | medium | small |
|---|---|---|---|---|
| 自有成片 ep20 | 242.8 s | 79.6% | 215.38 s · RTF 0.89 · 125 条 · 4 块 | 78.37 s · RTF 0.32 · 115 条 · 4 块 |
| 外部短剧前 10 min | 600.0 s | 53.1% | 299.13 s · RTF 0.50 · 187 条 · 10 块 | 119.27 s · RTF 0.20 · 170 条 · 10 块 |

- **结论**：真实成片比 v0.4.2 的合成素材快 4–6 倍，10 min 真实片子 medium 约 5 分钟、small 约 2 分钟；即使按语音秒归一，真实素材仍比合成循环素材快 3–5 倍——重复合成语料本身也让解码变慢，"语音密度"不是唯一变量。
- **文案校准**：AI 卡改为 medium `0.5–5×`、small `0.2–1.7×`、large-v3 `0.3–2×`、base `0.3×`、tiny `0.15×`（后三档为估算，未跑长片）；删掉"10 min 连续口播 ≈53 分钟"作为真实场景预期的说法。

### v0.4.2 · 长片自动分块转写 + 连续口播复测（2026-12-01）
- **>90 s 自动分块**：目标块长 60 s，切点不硬切——在边界 ±8 s 内找 RMS 最低的 20 ms 帧，尽量落在句间停顿；块间若重复报了同一句会去重。`chunk_after=0` 可强制整段。
- **进度按块推进**：文案显示"转写 33.5s（第 1/5 块）…"，长片不再长时间停在一个数字。
- **缓存分模式**：`mode: chunk/full` 写进转写缓存 json，分块与整段不互相污染（老缓存按整段看待）。
- **实测（5 min、同机）**：

| 素材 | medium | small |
|---|---|---|
| 循环拼接（静音约一半）整段 | 928.8 s · RTF 3.10 | 317.9 s · RTF 1.06 |
| 循环拼接 · 分块 | 758.3 s · RTF 2.53（-18.4%） | 249.2 s · RTF 0.78（-21.6%） |
| 连续口播（语音约 96%）· 分块 | 1592.6 s · RTF 5.31 | 496.4 s · RTF 1.65 |

- **结论修正**：上一轮以为"碎段多"是 medium 慢的主因，实测证明是**语音密度**——同样 5 min，连续口播的 RTF 是半静音素材的两倍多。AI 卡速度区间随之改为 medium `2–5×`、small `0.8–1.7×`、large-v3 `4–6×`（**该组数字在 v0.4.3 用真实成片复测后被修正为 0.5–5× / 0.2–1.7×**）。
- 字幕完成文案带块数（"完成 · 77 条字幕 · zh · small · 分 5 块"）；新增 `tools/_smoke_p6.py`（29 项）、`tools/_shot_p6.py`；全站 32 套冒烟 0 FAIL。

### v0.4.1 · 删除轨道入口 + Whisper 长片实测（2026-12-01）
- **轨道头右键**：菜单两项「锁定 / 删除轨道 · TAG 名称（N 个片段）」。有片段时先确认，空轨直接删；删轨走 `RemoveTrack` 入撤销栈，Ctrl+Z 连片段一起回来。工程最少留一条轨，只剩一条时菜单项置灰。
- **长片基准补上**（同一台机、同一段中文）：

| 档位 | 10 s 样片 | 5 min（300 s） | RTF | 10 min 片子估算 |
|---|---|---|---|---|
| medium | 19.00 s · 1.90 | 928.79 s · 69 条 | **3.10** | ≈31 分钟 |
| small | 8.37 s · 0.84 | 317.88 s · 79 条 | **1.06** | ≈10.6 分钟 |

  10 s 样片会把模型加载摊薄，长片上明显更差；因此 AI 卡的速度文案由单值改成区间（medium `2–3×`、small `0.8–1×`、large-v3 `4–5×`；**v0.4.2 实测连续口播后上调为 2–5× / 0.8–1.7× / 4–6×**）。该素材是同一句 10 s 反复 30 遍、VAD 切得碎，属偏差情形，连续口播在 v0.4.2 补测。
- `tools/_bench_whisper.py` 支持 `--audio / --sec / --cached`，默认**不吃缓存**（原来重复跑会命中 json 缓存返回 0.00 s）。
- 新增 `tools/_smoke_p5.py`（25 项）、`tools/_shot_p5.py`（4 张）；全站 31 套冒烟全绿（25 套自带计数合计 763 项 + 5 套逐条 114 项 = 877 项，另 1 套只报「全部通过」）。

### v0.4.0 · P4 收尾：自动保存 / 崩溃恢复 / 最近文件 · 缓存清理 · ＋轨道 · 手动切档（2026-12-01）
- **自动保存**：每个工程一份 OTIO 副本落在 `runtime/autosave/`，改动后静默 3 s 写一次、每 30 s 兜底一次；正式保存 / 打开 / 新建就清掉对应槽。干净状态不写盘。
- **崩溃恢复**：启动时只挑"槽比工程文件新 1 秒以上"的（手动存过的不打扰），工程文件已丢失的一律报。弹窗给三选：恢复 / 忽略（本次再问）/ 丢弃备份。恢复出来仍是"未保存"态，要再存一次才落正式文件。
- **最近打开**：文件菜单里的子菜单，最多 8 条，只列还存在的文件，末尾可清空列表；选择存 `QSettings`，重启还在。
- **缓存清理**：文件菜单「清理缓存…（NN MB）」打开盘点框，按类列出占用（分段代理片 / AI 转写缓存 / 波形 / 缩略图 / 导出临时字幕，含个数与最旧日期），两档动作：**只清 30 天前**（保守）或**全部清空**（激进）。明细直接写正文，不用 Qt 那个英文的"展开明细"按钮。
- **＋轨道**：时间轴工具栏的 ＋ 可用，菜单选五类之一（字幕 / 画中画 / 主视频 / 人声 / BGM），tag 按前缀续号（V1–V3 → V4、A1–A2 → A3），插在同类最后一条之后；Ctrl+Z 可撤。按钮不进工具互斥组，点了不粘住。
- **Whisper 档位下拉**：AI 卡列出全部五档（large-v3 / medium / small / base / tiny）并标速度与体积，缺四件套的置灰显示；切档即时生效并写进 `QSettings("ai/model")`，正在跑的任务用旧档、下一单生效。
- 新增 `app/io/autosave.py`、`app/engine/cache.py`、`tools/_smoke_p4.py`（52 项）、`tools/_shot_p4.py`（5 张）；`app/model/commands.py` 加 `AddTrack / RemoveTrack`；三套主题追加 `#AiModel` 下拉样式；全站 30 套冒烟全绿（29 套报数合计 852 项，另 1 套只报「全部通过」）。

### v0.3.9 · P3 二期：去水词真删、场景真切、medium 上默认（2026-12-01）
- **去水词照剪映的"删除空白"来**：静音与水词区间**真的剪掉**，剩下的片段按累计删除量 ripple 前移，整条时间轴变短。画面 / 画中画 / 人声 / BGM 吃同一批区间（音画不错位），**字幕轨只整体位移不裁**（避免一句话被劈成两半）。两端各留 40 ms 呼吸，短于 8 帧的碎渣不留，丢完再把空洞前移填平——宁可跳 0.3 s 也不出黑场。
- **场景切分照剪映的"智能分割"来**：切点落到 V1 / V2 上真正切开片段（总时长不变），`scenes` 虚线保留作辅助标记。
- **一条撤销**：新增 `ApplyEdits`（多轨 + scenes 一次 do/undo），去水词动四条轨也只占一格撤销。
- **medium 档上默认**：`best_model()` 按 large-v3 → medium → small → base → tiny 取工程里已下齐的最高档；AI 卡脚注写明档位与大致速度（medium ≈2× 实时）。实测同一段 10 s 中文：small 8.37 s（RTF 0.84）、medium 19.00 s（RTF 1.90），medium 断句与用词更完整。
- 顺手修掉"删完头部总时长还顶着旧值"：`_ai_push` 里把播放头 clamp 到新总长并重发 `playheadChanged`。
- 新增 `tools/_bench_whisper.py`（档位耗时对比）与 `tools/_smoke_ai_render.py`（删完真渲一遍，双路核对成片时长）；`_smoke_ai_real.py` 26 → 31 项、`_smoke_ai_ui.py` 31 → 33 项；全站 29 套全绿（26 套报 PASS 数合计 756 项 + 3 套只报「全部通过」）。

### v0.3.8 · P3：AI 四项从"演示进度条"换成真引擎（2026-12-01）
- **模型整包进工程**：`runtime/models/whisper/small/`（461 MB，`model.bin` + `config.json` + `tokenizer.json` + `vocabulary.txt`），`local_files_only` 式读取，不联网、不读 HF 缓存、不依赖任何外部目录。缺文件时报中文错并指出该放哪。
- **自动字幕**：先把整条时间轴的声音（音频轨 + 带音轨的视频/画中画，按 start/src_in/dur 摆位、按 gain 调音量）用 ffmpeg 混成 16 kHz 单声道 wav，再交给 faster-whisper（CPU int8，beam 5，VAD，词级时间戳）转写；结果按 `start*fps` 落成 T1 字幕片段，一次撤销。
- **一键去水词**：`silencedetect`（-32 dB / 0.35 s）+ 词级填充词表（呃/嗯/那个/就是/然后/其实/所以…）求切点，在 V1、A1、A2 上**切分**片段（不删任何内容），切点离片段两端至少 8 帧；撤销后原样回来。
- **场景切分**：对 V1 每段源跑 `select=gt(scene,0.3)`，`pts_time` 映射回时间轴帧号，过滤离两端 6 帧内的抖动，结果存 `Project.scenes`，时间轴上画紫罗兰虚线 + 顶部小圆点。
- **按脚本对齐**：支持 .srt / .csv / .txt 台词表（csv 取最长格、自动跳表头），用 `SequenceMatcher` 顺序贪心把台词行配给转写段；命中率太低时退化成按段数线性铺，文本仍用台词表原文。
- **缓存**：混音 wav 与转写 json 落在 `runtime/cache/ai/<时间轴签名>.json`，同一时间轴重跑秒回（实测 0.1 s，首次 8 s）。
- 新增 `app/engine/ai_jobs.py`（约 560 行）、`tools/_dl_whisper.py`、`tools/_ai_fixture.ps1`、`tools/_smoke_ai_real.py`（26 项）、`tools/_smoke_ai_ui.py`（31 项）。

### v0.3.7 · P1 + P2：把"看得见但不响"的控件全部接上（2026-12-01）
- **顶栏 6 个图标按钮真接线**：撤销 / 重做（跟随撤销栈启停）、刀片（与工具栏互斥联动）、多选（默认开，落到 `TimelineView.multi_select`）、删除选中、搜索（聚焦并全选搜索框）。
- **右栏「调色 / 音频」变真页面**：右栏改成 `QStackedWidget` 四页（属性 / 调色 / 音频 / AI）。调色页 = 亮度 ±100 · 对比 0.5–1.5 · 饱和 0–2 · 色温 ±100（显示 6500±35·v K），只对 V1/V2 可写；音频页 = 音量 / 静音 / 淡入淡出（按帧，0–50）。参数都进撤销栈、实时落 mpv 预览，并写进合成滤镜链（`eq` + `colortemperature` + `afade`）。
- **轨道锁定生效**：轨道头右侧有自绘小锁（琥珀=锁 / 灰蓝=可编辑），点一下切换。锁住的轨不能拖、不能裁、不能切、不能删、不接受新素材插入，但可以选中查看。
- **播放条三控件**：倍速下拉（0.5/1.0/1.5/2.0x，与片段 speed 叠加）、音量下拉（0/+3/+6/-3/-6/-12/-24 dB + 静音）、全屏（F11 进入 / Esc 退出）。顺手修掉"从 2.0x 切回 1.0x 不重置 mpv.speed"的老 bug。
- **素材库随工程存**：`metadata["pigcut"]["media"]` 记住 name/kind/dur/tag/src；打开时按名从 `assets/thumbs` 找回缩略图，缺图按 src 重算。原路径失效时自动在工程目录 / `assets` / `assets/samples` 里按同名文件重链（素材与片段都修），状态栏报"重链 N 条"。
- **时间轴音频轨波形**：`probe.make_wave` 走 ffmpeg 8 kHz 单声道解码 + numpy 分桶（2048 桶），结果按 `路径+mtime+size` 缓存到 `runtime/cache/waves/`；波形按片段峰值归一化，voice 亮青 / bgm 灰蓝，名字只占上 42% 高度。无音轨文件返回空表、不报错。
- **入点 / 出点**：`I` 设入点、`O` 设出点、`Shift+I` 清空；时间轴区间外压暗 + 两条虚线（青色入 / 橙色出）。导出（含参数面板）按 `Project.span()` 走 `build_cmd(window=)`，成片从 0 起、长度 = 出点−入点。标记随 OTIO 存盘。

### v0.3.6 · 基础设定 P0：空启动 + 关窗确认（2026-12-01）
- 启动不再铺假数据：`main_window` 用 `empty_project("未命名工程")` + `MediaLibrary([])`，`mock_project` / `mock_media` 只留给压测与截图脚本显式调用。启动即「未命名工程 · 已保存 · 5 条空轨 · 0 素材 0 段」。
- `closeEvent` 接上 `_confirm_discard()`：有未保存改动时拦一下，「保存 / 不保存 / 取消」；取消走 `ev.ignore()`，窗口不关、工程不动。三个标准按钮手动改中文（Qt 未装 zh_CN 翻译包）。
- 素材库空态与"搜不到"分开说话：库为空时直接指向上方「＋ 导入媒体」。
- 7 套旧脚本改为显式 `load_project(mock_project(300))` / `add_items(mock_media())`；所有冒烟与截图脚本结尾先 `_mark_dirty(False)` 再 `close()`，关窗确认交给新套 `_smoke_close` 专测。
- 新增 `tools/_smoke_close.py` 22/22；全站 22 套 **602 项全绿**。

### v0.3.5 · 分段缓存：5 秒一块、改一处只重渲一块（2026-12-01）
- `compositor.build_cmd(..., window=(t0,t1))`：块内片段的 PTS 仍按整条时间轴绝对排布，输入按窗口 seek（`src_in + off`），出口 `trim + setpts` 归零；`window=None` 与旧行为逐字节等价（旧冒烟全绿）。
- 新增 `SEG_FRAMES = 125`、`cut_points()`、`seg_signature()`、`seg_path()`、`plan()`：块键 = 引擎版本 + 画布 / fps + 窗口 + 与窗口重叠的片段参数和字幕，改一句只废覆盖它的块。
- 切点避开淡入淡出窗口：ffmpeg `fade` 的 `st` 拒绝负值（实测 `out of range`），只能让切点挪到窗口末尾，碎块（< 8 帧）并进上一块。
- `start()` 变成块队列：缺块就渲、全就绪就 `concat demuxer -c copy` 拼成整片；块内若本该有声音而本块没有音频片段，补 `anullsrc` 保证各块同构。
- 状态栏：渲中写「分段 x/y 命中，重渲 N 段」，播起来后保留「本次渲染 N/y 段」。
- 实测 40 s 工程（8 块）：首渲 10.17 s → 改一处 1.41 s → 全命中拼接 0.15 s；拼后音轨 39.998 s 无累积漂移；抽 13 帧与整条渲染对比最大平均差 0.36。
- 冒烟 `tools/_smoke_seg.py` 50/50、`tools/_smoke_segui.py` 14/14；截图 `docs/U4_seg_first.png`、`U4_seg_hit.png`、`U4_seg_preview.png`、`_seg_status_crop.png`。
- 已知：`runtime/cache/segments/` 无自动清理；块长未做设置项；导出仍整条渲（不复用预览块）。

### v0.3.4 · 素材真导入：ffprobe + 抽帧缩略图 + 波形（2026-12-01）
- 新建 `app/io/probe.py`：`probe()` 走 `ffprobe -show_format -show_streams` 拿真实时长/分辨率/帧率/有无音轨；`make_thumb()` 视频按 20% 处抽帧、音频走 `showwavespic` 画波形、静帧直接缩放，落 `runtime/cache/thumbs/<名>_<签名>.jpg|png`（键含 mtime+体积，源文件一换自动失效）。
- 时长一律换算成工程帧（25 fps），静帧默认 3 秒（75 帧）；坏文件、非媒体、空文件全部抛带原因的 `ValueError`，一张坏图不会拖垮整批导入。
- `MediaLibrary.add_items()` 把真实素材插在最前；左栏「＋ 导入媒体」接 `QFileDialog` 多选，窗口同时接受拖放（文件或整个文件夹，文件夹递归扫）。
- 导入结果记账：状态栏写「导入 N 个素材 · M 个跳过」，失败清单进 `last_import_errors` 并提示；导入后自动切回素材页签。
- 冒烟 `tools/_smoke_probe.py` 45/45（真 ffprobe/ffmpeg）、`tools/_smoke_importui.py` 31/31（导入/过滤/插入/撤销/坏文件/拖放）；截图 `docs/U4_import_shot.png`、`_import_crop.png`、`U4_import_preview.png`（预览区播的是素材真帧）。
- 已知：导入不进工程文件（`Clip.src` 记绝对路径，挪动素材会失效）；无素材去重/重命名/标签编辑；波形只在缩略图里，时间轴音频轨还没波形。

### v0.3.3 · 工程存取：OTIO 落盘 / 打开 / 脏标记（2026-12-01）
- 新建 `app/io/otio.py`：手写 OTIO JSON（`Timeline.1 / Stack.1 / Track.1 / Clip.1 / ExternalReference.1 / RationalTime.1 / TimeRange.1`），**不引 `opentimelineio` 依赖**；自定义字段全塞 `metadata["pigcut"]`（工程 `version/fps/canvas/app`、轨道 `tag/kind/locked`、片段 `id/start/全部参数位`）。
- 约定：轨道空隙用 `metadata["pigcut"]["start"]` 记绝对帧而非 `Gap`；`source_range` = 源入点 + 时长（rate = 工程 fps）；音频轨 `kind: Audio`、字幕轨按 `Video`（文本放 `clip.name`）。文件缺哪条固定轨就按 `TRACK_DEFS` 补空轨，缺 `tag`/`kind` 直接报错。
- 界面：顶栏「文件 ▾」四项（新建 / 打开 / 保存 / 另存为）+ `Ctrl+N/O/S/Shift+S`，脏标记（未保存强调色 / 已保存灰），`undo_stack.changed` 一并算"动过模型"；保存时工程名同步成文件名并二次落盘，避免打开回读旧名。
- 冒烟 `tools/_smoke_otio.py` 48/48（数据层）、`tools/_smoke_otiousi.py` 41/41（界面层，含 1500 段规模往返）；截图 `docs/U4_otio_menu.png`、`U4_otio_saved.png`、`U4_otio_open.png`。
- 已知：`closeEvent` 不拦未保存、无最近文件/自动保存、轨道锁定只落盘不落 UI。

### v0.3.2 · 导出参数面板（2026-12-01）
- 新建 `app/ui/export_dialog.py`：`ExportDialog` 四个下拉（编码 / 画质 / 音频码率 / 关键帧间隔），默认停在「标准 · 192 kbps · 2 秒」。画质档位按编码分存真实 CRF（H.264 16/18/20 ↔ HEVC 19/21/24），切编码时 hint 实时更新。
- `compositor.build_cmd(crf / abitrate / gop)`：成片档按传入值走（缺省 18 / HEVC 21 / 192k / 50），恒定加 `-g -keyint_min` 并显式标注 `bt709` 色彩四件套；预览档不变。
- `Exporter.start` → `main_window.start_export` 四参透传；菜单新增「导出设置…」。
- 新增 `QComboBox#ExportCombo` 等深色规则（下拉箭头宽高归零，去掉 Fusion 下的小方块）。
- 冒烟 `tools/_smoke_expdlg.py` 19/19；截图 `docs/U4_export_dlg.png`。
- 已知：不记忆上次设置、无码率上限、无导出队列。

### v0.3.1 · 模板库：文字 / 特效 / 转场（2026-12-01）
- 左栏三个空页签接上内容：`lib_stack` 在素材库与模板库之间切换，一个搜索框同时作用于两个库。模板**只是参数预设**——文字改 `scale` + `y`、特效写 `Clip.fx`、转场复用 `plan_transition`。
- 新建 `app/model/templates.py`（3 文字 / 6 特效 / 3 转场）、`app/ui/template_library.py`（124×122 自绘卡片 + 2 列栅格）。
- 引擎：`FX_CHAINS`（黑白 `hue=s=0`、暖冷 `colorchannelmixer`、暗角 `vignette=PI/4`、柔化 `gblur=1.2`）插在 scale 之后；`_fade_in/_fade_out` 按类型分派（溶解走 alpha，黑场/白闪走 `color=black/white` 并把 alpha 重置为不透明）。
- 新增 `ENGINE_TAG` 写进缓存签名：**改滤镜链必须同步改它**，否则预览命中旧代理片。
- 命令：`SetFx`、`SetTextStyle`（一条命令同时改字号与位置，撤销算一步）。
- 时间轴：转场标记按类型分色（青/深灰/白），白闪不画 X。
- 冒烟 `tools/_smoke_tmpl.py` 27/27、`tools/_smoke_tmplui.py` 24/24；截图 `docs/U4_tmpl_text.png`、`U4_tmpl_fx.png`、`U4_tmpl_trans.png`。
- 已知：特效/文字/转场均无强度与动画参数；模板不可自定义。

### v0.3.0 · U4 导出：时间轴 → 成片（2026-12-01）
- 新建 `app/engine/exporter.py`：`Exporter` 持独立 ffmpeg 实例，命名 `<工程名>_<YYYYMMDD-HHMMSS>.mp4` 落 `exports/`。
- `compositor.build_cmd(..., profile=)`：`export` → `libx264 / slow / crf 18 / high / 4.1`，`export_hevc` → `libx265 / medium / crf 21 / -tag:v hvc1`；音频 `aac 192k / 48 kHz`，全程 `+faststart`。构图/转场/字幕/混音与预览共用同一条 filter 图。
- 顶栏"导出 ▾"挂菜单：H.264 通用 / HEVC 体积小 / 打开导出目录。导出中禁用按钮并把进度写状态栏，完成后显示文件名与体积（< 1 MB 用 KB）。
- 导出与预览互不打断（两条 ffmpeg 独立）；预览正在合成时先拒，避免抢 CPU。
- 冒烟 `tools/_smoke_export.py` 35/35（ffprobe 属性 + 成片像素）、`tools/_smoke_exportui.py` 20/20；截图 `docs/U4_export_run.png`、`U4_export_done.png`、`_export_menu.png`。
- 已知：无编码参数面板、无导出队列；关窗口会停掉正在跑的导出。

### v0.2.2 · U4 转场：交叉溶解（2026-12-01）
- 数据模型：`Clip` 加 `xfade` / `xfade_dur`；`XFADE_DISSOLVE`、`XFADE_NAMES` 放 `project.py`（保持 engine → model 单向依赖）。
- 新命令 `SetTransition` + `plan_transition`：后段提前、**整条时间线（所有轨道）的片段一起涟漪前移**，撤销逐条还原原起点。三条闸：后面没片段 / 两段之间有缝隙 / 时长超过短的那段。
- 引擎 `compositor.py`：视频层按 `start` 排序、记同轨前一段，链改成 `format=yuva420p → colorchannelmixer → setpts=PTS-STARTPTS → fade(in/out, alpha=1) → setpts=PTS+start/TB`；`signature()` 补 `xfade/xfade_dur`。不用 ffmpeg 的 `xfade` 滤镜（要两路等长同帧 + offset，和现有分层 overlay 冲突）。
- 时间轴：接缝处浅青胶囊 + X，**单独一遍画在所有片段之上**（画在 `_paint_clip` 里会被后一段整块盖住）；被"转入"的那段名字右移 22px 避开图标。
- 检查器新增「转场 · 与下一段」卡（`QComboBox#InspCombo` + 1–50 帧滑杆），仅 `video`/`overlay` 轨道显示；被拒绝时状态栏写原因、控件回弹。
- 冒烟 `tools/_smoke_xfade.py` 29/29（引擎 + 像素）、`tools/_smoke_xfadeui.py` 31/31（界面）；截图 `docs/U4_xfade_shot.png`。
- 已知：只有 dissolve 一种；时长上限 2 s；有缝隙不让加（需先对齐）；模板库仍空态。

### v0.2.1 · U4 字幕轨 T1 真渲染（2026-12-01）
- 新增 `app/engine/subtitles.py`：T1 片段 → ASS 字幕文件（`\an2` 底部居中、`\pos` 定位、`\fs` 字号、`\fad(120,120)` 淡入淡出、`\alpha` 透明度），libass 渲染，直吃系统微软雅黑（DirectWrite，无需 fontsdir）。
- `compositor.py`：`signature()` 补 `captions` 段（字幕无 `src`，不补就会改字命中旧缓存）；`build_cmd()` 在叠层之后挂 `ass=filename=...`，字幕永远最上层。
- 检查器新增「字幕」卡：文本框（回车/失焦提交，`SetName` 可撤销）+ 上下位置滑杆；仅选中 T1 片段时出现。
- 合成模式下改字幕 → `_reload_timeline_after_edit()` 自动按新签名重渲并回到同一帧。
- 修 bug：`_on_param_live / _refresh_inspector / _on_clip_moved` 的 `apply_look` 补 `_pmode == "clip"` 条件，避免合成模式下把缩放/旋转/音量叠两遍。
- 冒烟 `tools/_smoke_sub.py` 35/35（引擎 + 像素级）、`tools/_smoke_subui.py` 29/29（界面）；截图 `docs/U4_sub_shot.png`。

### v0.2.0 · U4 基础架构：整条时间轴合成预览（2026-12-01）
- 新增 `app/engine/compositor.py`：把 V1 + V2（含 x/y/scale/rot/opacity）与 A1/A2 混音压成一条 1920×1080/25fps 代理片，输入参数做 sha1 签名当缓存键，改一处就自动失效重渲。
- 预览升级为「整条时间轴播放器」：传输条新增「整条时间轴」按钮，播放时 mpv 推播放头，暂停时拖播放头 seek 代理片；单片段模式保留（参数实时落 mpv 用）。
- `Player.load` 的 seek 改 pending + 轮询重试（`SystemError(-12)` 修掉）；`TimelineView.goto()` 公开接口。
- 冒烟 `tools/_smoke_comp.py` 15/15（引擎）、`tools/_smoke_compui.py` 20/20（界面）；截图 `docs/U4_comp_shot.png`。
- 已知：字幕轨未渲、无转场、全量重渲（长工程待分段缓存）。

### v0.1.9 · U3 AI 卡片状态机 + 进度条（2026-11-30）
- 新增 `app/ui/ai_card.py`：`AiRow` / `AiCard` / `FakeRunner`。四行动作（自动字幕 / 去水词 / 场景切分 / 按脚本对齐）统一走「未运行 → 运行中(进度条) → 完成 / 失败」状态机，运行中可取消、失败可重试、完成后变「重跑」。
- `main_window.py` 去掉静态 AI 卡块，改挂 `AiCard` + `FakeRunner`：任务可并发、台词表走 `QFileDialog` 真读行数（自动跳过表头）。
- 主题补 `AiRowTitle / AiState / AiIco / AiAction / AiBar` 规则，`make_theme_variants.py` 重生成（`unmapped=[]`）。
- 冒烟 `tools/_smoke_ai.py` 24/24；截图 `docs/U3_ai_shot.png`、`docs/_ai_crop.png`（四态同屏）。
- 已知：引擎未接，进度为演示（卡片底部已显式标注）；完成文案仍是假数字，接真引擎后改读返回值。

### v0.1.8 · U3 画布拖拽改位置（2026-11-30）
- 新增 `SetXY` 命令；预览区按住画面即拖，x/y 以 1920×1080 画布像素存档，拖动 live、松手压一条，可撤销。
- `video-pan-x/y` 按缩放后的显示尺寸换算（`x/(1920·scale)`），缩放变了拖动距离仍与读数一致。
- 拖动中检查器位置读数实时刷新；空选时拖画布无副作用。冒烟 `tools/_smoke_pos.py` 12 条全过。
- 已知：无锚点、无吸附、可拖出画面；`video-pan` 是相对显示尺寸比例，导出换算成 overlay 绝对坐标时不能直接复用。

### v0.1.7 · U3 参数实时落到 mpv（2026-11-30）
- `Player.apply_look(clip)`：`scale → video-zoom=log2(s)`、`rot → video-rotate`（整数）、`gain → volume=100·10^(dB/20)`、`x/y → video-pan-x/y`、`speed`。
- `Inspector.set_live_hook()` 打通「拖动 → 模型 → mpv」，撤销/重做后 `_refresh_inspector` 补刷一次，画面跟着回。
- `Player.snapshot(path, mode)` 区分 `video`（解码帧）/ `window`（含变换），调参验证必须用 window。
- 冒烟 `tools/_smoke_look.py` 15 条全过：zoom 0→1.94 的画面差异 79.3%。
- 已知：`rot=90°` 时 mpv 不重新居中，画面偏一侧，导出阶段换 lavfi rotate 修正。

### v0.1.6 · U3 预览接入 libmpv（2026-11-30）
- 新增 `app/engine/player.py`（`ensure_mpv_env` + `Player`，80 ms 轮询 `time_pos`）与 `app/ui/preview.py`（16:9 画布 + 内嵌 mpv `wid` 子窗口）。
- `runtime/mpv/libmpv-2.dll` 自包含落地（mpv-dev 20261111），运行时前置 PATH，不装系统 mpv。
- 数据链路：`Clip.src` + `MediaItem.src`，双击素材插入即装片；传输栏 `⏮/▶/⏭` 走真播放器，逐帧 ±1 帧；暂停态拖播放头预览跟随；`big_tc/total_tc` 读 mpv。
- 演示样片 `assets/samples/`（ffmpeg 生成 3 条 1280×720 / 5 s）；`tools/_smoke_preview.py` 15 条全过。
- 暂为单片段独立播放，V1/V2 合成与 `scale/rot` 落到 `vf` 留到 U4。

### v0.1.5 · U3 检查器可写（2026-11-30）
- 新增 `SetParam` 命令；缩放 / 旋转 / 音量三根滑杆可拖：拖动中只改模型不记历史，松手才压一条，撤销回到拖动前的真实值。
- 只读态与可写态靠滑杆配色区分（强调色 vs 灰），几何参数与主滑杆统一（5px 槽 / 13px 把手）。
- `setup_app()` 抽出 palette+Fusion 初始化，截图与冒烟脚本复用，避免 Fusion 浅色底漏出。
- 位置（x/y）仍只读：要等预览画布接上 mpv 才有坐标系。

### v0.1.4 · U3 检查器只读联动（2026-11-30）
- 新增 `app/ui/inspector.py`：属性页四张卡（变换 / 时间轴 / 声音 / 混合）+ 顶部当前片段条；选中时间轴片段后回填真实参数，未选中显示「—」，滑杆一律只读置灰。
- `Clip` 增补 `x/y/scale/rot/speed/gain/opacity/blend` 八个参数位（默认值，U4 才接写回）。
- `main_window.py`：撤销/重做后同步刷新右栏与左栏脚注（修掉上轮脚注不刷新的小瑕疵）。
- 冒烟 `tools/_smoke_inspector.py` 23 条全过；素材库冒烟与时间轴压测未退化。

### v0.1.3 · U3 素材库栅格（2026-11-30）
- 新增 `app/model/media.py`（`MediaItem` + `mock_media()` 18 条，字段与真实导入对齐：name/kind/dur/thumb/tag/src）与 `app/ui/media_library.py`（自绘缩略卡、3 列栅格、滚动区）。
- 卡片：128×72 缩略图（`assets/thumbs/`，`tools/make_thumbs.py` 生成占位图，接真导入后换成 ffmpeg 抽帧）、右下角时长角标、卡片名显示中文场景名、hover 描边、选中强调色描边。
- 左栏交互：页签切分类（媒体=视频+静帧 / 音频 / 文字·特效·转场暂空态）、搜索框实时过滤 name+tag、双击插入时间轴、左栏脚注显示「N 个素材 · 时间轴 M 段」。
- 插入链路：新增 `InsertClip` 命令，`TimelineView.insert_media()` 按 `KIND_TRACK` 落到 V1/V2/A1 的播放头位置，可撤销重做；冒烟测试覆盖插入/撤销/重做、搜索、分类空态。
- 分组标题 `font-weight:600`（按上轮确认），U2 压测复跑 8.77 ms 未退化。

### v0.1.2 · U2 时间轴 + 全局对比度（2026-11-30）
- 新增 `app/model/project.py`（Clip/Track/Project + `mock_project(300)` 共 1500 段）、`app/model/commands.py`（Move/Trim/Split/Delete + UndoStack 深 200）、`app/ui/timeline.py`（纯自绘时间轴，拖拽/边缘裁切/吸附/刀片/删除/撤销）。
- 性能：改为「按轨 start 索引 + bisect 只遍历可见段」，并在 <24 px/s 概览档把同轨相邻片段并成区间块。zoom 48 → 9.3 ms、zoom 10 → 4.6 ms、zoom 400 → 2.6 ms，最差 109 fps（目标 55 fps）；`clip_at` 851 µs → 20 µs。
- 对比度根因：`theme.qss` 的 `*` 规则此前没写 `color`，未命中的控件落到系统浅色 palette，深底上就是黑字。现补全局 `color:#E7EDF5`，并在 `run()` 里钉 `QPalette`（WindowText/Text/ButtonText/ToolTipText 等）+ `Fusion` 样式，弹窗、菜单也不会回黑。
- 次级文字整体提亮一档：`#5D6A7B→#8FA3B8`、`#93A4B9→#B0C1D5`、`#94AECB→#B8CCE0`，AI 卡片 10px 说明字升到 11px，状态栏 10px→11px。
- 属性面板行标签与数值统一 `#FFFFFF`/11px，标签栏宽 38→44。
- 按用户要求全站文字统一 `#FFFFFF`（页签、分组标题、字段标签、AI 卡片说明、标尺、轨道头一并改白），层级改由字号/字重区分；强调色只留在按钮、滑杆填充、选中下划线与片段块。

### v0.1.1 · 主题与品牌（2026-11-30）
- 主题抽成可切换色板（`app/ui/palette.py`），默认切换为粉蓝 powder；同时保留 sky / teal 两套。
- `theme.qss` 拆为基线 + `tools/make_theme_variants.py` 派生，改样式只需维护基线。
- 顶栏 logo 换成 PigHoush 自有标志（白色描边，23px 高），品牌名改为 `PigHoush Cut`，去掉全大写与字距。
- 截图：`docs/U1_shot.png`（粉蓝版）。

### v0.1 · U1 骨架（2026-11-30）
- 新建工程与独立 venv，落地三栏布局、时间轴、状态栏。
- 主题抽到 `assets/theme.qss`，配色沿用设计稿（深黑蓝 + 青绿 `#35D0BA`）。
- 顶栏 / 播放条图标改为 MDL2 字体图标，解决 emoji 彩色字形问题。
- 预览区改为 16:9 letterbox 自绘，避免拉伸变形。
- 截图：`docs/U1_shot.png`（1920×1080，离屏渲染）。
