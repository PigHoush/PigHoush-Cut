# PigHoush Cut

本地原生视频剪辑器（Windows 桌面端）。
技术栈：**PySide6 (Qt6) + libmpv + FFmpeg(NVENC) + 本地 Python AI**。

[![release](https://img.shields.io/github/v/release/PigHoush/PigHoush-Cut?label=release)](https://github.com/PigHoush/PigHoush-Cut/releases/latest)
[![license](https://img.shields.io/github/license/PigHoush/PigHoush-Cut)](LICENSE)
[![last commit](https://img.shields.io/github/last-commit/PigHoush/PigHoush-Cut)](https://github.com/PigHoush/PigHoush-Cut/commits/main)
![platform](https://img.shields.io/badge/platform-Windows%2010%2F11%20x64-0078D6)
![runtime](https://img.shields.io/badge/runtime-bundled%20Python%203.13%20%2B%20FFmpeg%209.0.2-2ea44f)

---

## 下载

成品在 [Releases](https://github.com/PigHoush/PigHoush-Cut/releases/latest) 页，两种装法任选其一：

| 文件 | 体积（约） | 适合 |
| --- | --- | --- |
| `PigHoushCut-<版本>-win64-setup.exe` | 748 MiB | 想要开始菜单入口和卸载项，双击下一步到底。不弹 UAC，默认勾选核心 AI 模型 |
| `PigHoushCut-<版本>-win64.zip` | 412 MiB | 免安装，解压双击 `PigHoushCut.exe`。模型要自己另放 |

两个包都自带 FFmpeg、libmpv 与内置 Python，**不需要装 Python 和任何运行库**。同目录的 `.sha256` 用来校验：

```powershell
Get-FileHash .\PigHoushCut-<版本>-win64-setup.exe -Algorithm SHA256
```

**AI 模型是独立的，不跟版本走**：核心包（人脸检测 / 人声分离 / 字幕 small，485.6 MiB）与 medium 包（1348.1 MiB）在 [v0.8.1 的 Release](https://github.com/PigHoush/PigHoush-Cut/releases/tag/v0.8.1) 里，解压到程序根目录即可（包根就是 `runtime\models\`）。安装版已内置核心模型，免安装包需要自己下一次。

装完自检：

```powershell
.\PigHoushCut.exe --selftest
```

安装版应显示 `合计 8 项，缺 0 项`；免安装包如果没放模型，显示 `缺 1 项` 是正常的——缺的只有 AI 模型，剪辑与导出不受影响。

---

## 目录结构

```
PigHoush Cut/
├─ app/
│  ├─ main.py              入口（-m app.main）
│  ├─ ui/
│  │  └─ main_window.py    U1 主窗口：顶栏 / 三栏 / 时间轴 / 状态栏
│  ├─ engine/              compositor 合成 + 分段缓存 / exporter 导出 / subtitles 字幕 / player+preview / ai_jobs AI 任务 / cache 缓存盘点与清理 / matte 智能抠像 / track 点跟踪
│  ├─ api/                 AI 接口（阶段 1 · 无界面）：schema 白名单 / ops 事务 / server（127.0.0.1 + 令牌 + job）
│  ├─ ai/                  （待建）降噪 / TTS 客户端（字幕已由 engine/ai_jobs.py 承担）
│  └─ io/                  otio.py 工程存取（OTIO JSON）· pack.py 素材包归档 · autosave.py 自动保存槽 / 崩溃恢复 · probe.py ffprobe 探测 / 缩略图 / 波形
├─ projects/               工程文件（*.otio，JSON）
├─ backups/                每次动手前的时间戳快照（<日期>_<主题>/）
├─ assets/
│  ├─ theme.qss            主题基线（生成 dark/light 的源，运行时不再直接加载）
│  ├─ theme_dark.qss       深色（默认）· theme_light.qss 浅色（均由 tools/make_theme_variants.py 生成）
│  └─ fonts/               字幕自备字体（*.ttf / *.otf），导出走 ASS fontsdir
├─ docs/
│  ├─ 开发日志.md          每完成一步追加一条（倒序，最新在最上面）
│  ├─ U1_shot.png / U2_shot.png / U3_shot.png   各里程碑截图
│  └─ 设计实现在《PigHoush Cut 设计说明 v0.1》（对话中已交付）
├─ runtime/
│  ├─ editor-python/       独立 venv（Python 3.13.11 + PySide6 6.12.0 + faster-whisper 1.2.1）
│  ├─ models/whisper/      工程内 Whisper 模型（medium 1459.7 MB 默认 / small 463 MB 回退，四件套齐全，不依赖别处）
│  ├─ autosave/            自动保存槽（每个工程一份 OTIO 副本，正常保存后自动清掉）
│  └─ cache/               缩略图 / 波形 / 分段代理片 / LUT / 预览片（可删，自动重建；
│                          文件菜单可盘点与清理，CLI 见「启动」里的 --clean-cache）
├─ config.json            可改参数（ffmpeg / gui-smoke / selftest 输出 / 日志目录 / api 端口·令牌），环境变量优先
├─ 启动 PigHoush Cut.bat
└─ README.md
```
以上是完整工程布局；本仓库只含 `app/`、`assets/`、`tools/`、`docs/` 与根目录文档，
`projects/`、`backups/`、`runtime/` 由使用者在本地自行建立（见下方「环境说明」）。

## 启动

双击 `启动 PigHoush Cut.bat`，或命令行：

```powershell
cd "<你的工程目录>"
.\runtime\editor-python\Scripts\python.exe -m app.main
```

渲染界面截图（不弹窗，离屏布局）：

```powershell
.\runtime\editor-python\Scripts\python.exe -m app.main --shot shot.png
```

截图参数可叠加：`--shot-project <工程.otio>` 先打开工程再抓图，`--shot-frame <静帧.png>`
把静帧贴进预览区，`--shot-select <片段 id>` 预选一段让右栏有内容，
`--shot-ui grade|audio|ai|export` 切到右栏对应页或直接抓导出对话框；
主题由环境变量 `PIGCUT_THEME=dark|light` 切换。

### AI 接口（阶段 3 · 无界面）

```powershell
# 起服务（默认工程 projects\存读演示.otio，端口 / 令牌读 config.json）
.\runtime\editor-python\Scripts\python.exe -m app.main --api
# 指定工程 / 随机端口
.\runtime\editor-python\Scripts\python.exe -m app.main --api --project projects\xxx.otio --port 0
# 跑一份 ops，跑完退出（流水线用）
.\runtime\editor-python\Scripts\python.exe -m app.main --run-plan plan.json
```

实际端口与令牌写在 `runtime\cache\api.json`；`GET /v1/version` 免令牌，其余请求带
`X-PigCut-Token`。可用 op、错误码与字段定义见 `docs\AI接口契约草案.md`。
端口 / 额外可访问目录写 `config.json`（`api_port` / `api_extra_roots`）；令牌默认由服务自动生成并
落 `runtime\cache\api_token.txt`（`runtime` 不入库，免得令牌被提交），想固定就手填 `config.json`
的 `api_token`。环境变量 `PIGCUT_API_PORT` / `PIGCUT_API_TOKEN` / `PIGCUT_API_ROOTS` 都优先。

**MCP（给 AI 客户端用）**：`--api` 起服务后，用 `--mcp` 起一个 stdio MCP server 代理它，
12 个 tool（`pigcut_version / state / clip / media / frame / analysis / ops / history / undo / job / render / pipeline`），
`initialize` 会下发 `instructions` 把规矩先讲清（单位是帧、一批 200 条、禁删轨、导出白名单…）。

**给 agent 的安全改法**：读 `/v1/state` 记下 `rev` → `ops` 带 `dry_run: true` 看 `changes`
（动了哪几段、字段从多少变到多少）→ 确认后同一批 ops 带 `if_rev: <rev>` 真写。
中途工程被别人改过会回 **409 `stale`**，重读状态重算即可，不会覆盖用户手上的改动。
改错了不用逐条逆向：每批写操作都进账本，`/v1/history` 看批次、`/v1/undo` 回到某一批之前
（这一批及其后一起丢）。
完整流程、十一条 op 速查、MCP 配置样例和错误码表见 `docs\Agent剪片指南.md`。

```powershell
# 先起服务，再起 MCP 壳（客户端以子进程方式拉起时用这条）
.\runtime\editor-python\Scripts\python.exe -m app.main --api
.\runtime\editor-python\Scripts\python.exe -m app.main --mcp
# 想让它自己把服务拉起来（client 配置里只写一条命令时用）
.\runtime\editor-python\Scripts\python.exe -m app.main --mcp --spawn --project projects\xxx.otio
```

客户端 JSON 里就是 `command` + `args` 两行，不需要装任何额外的 MCP SDK。


## 免安装包

`tools\build_frozen.ps1` 打一个**不依赖任何 Python 环境**的 onedir 包（PyInstaller），出 `runtime\build_frozen\PigHoushCut-<版本>-win64.zip`：

```powershell
pwsh -NoProfile -File tools\build_frozen.ps1            # 带 FFmpeg，约 1 GB
pwsh -NoProfile -File tools\build_frozen.ps1 -NoFFmpeg  # 不带 FFmpeg，首启会提示缺
```

解压后双击 `PigHoushCut.exe` 即可。包装完会自动做两道验收，都写进 `runtime\build_frozen`：

- `PigHoushCut.exe --selftest`：查 FFmpeg / ffprobe / libmpv / 模型 / 各依赖，缺什么写一句“放哪、怎么放”，退出码 0 = 齐；
- `PigHoushCut.exe --gui-smoke <截图.png>`：真起主窗、抓一张图、走一遍关窗流程，退出码 0 = 界面能起来。

模型不进主包（会有 1.9 GB），按需另装，细节见 [MODELS.md](MODELS.md)：

| 包 | 体积 | 内容 |
| --- | --- | --- |
| `PigHoushCut-models-core-<版本>.zip` | 485.6 MB | 人脸检测、人声分离、字幕 small（AI 页要用就装它） |
| `PigHoushCut-models-medium-<版本>.zip` | 1348.1 MB | 字幕 medium（长片可选，慢 2–3 倍） |

解压到 `PigHoushCut.exe` 同级即可（包根就是 `runtime\models\`），再跑 `PigHoushCut.exe --selftest` 应显示 `合计 8 项，缺 0 项`。缺模型只影响右栏 AI 页，剪辑与导出照常。

包内第三方组件（FFmpeg、libmpv、Qt 等）的许可与源码获取见 [THIRD-PARTY.md](THIRD-PARTY.md)。

## 安装版（安装器）

不想解压、想要开始菜单和「卸载」入口的，用安装器（Inno Setup 6）：

```powershell
pwsh -NoProfile -File tools\build_installer.ps1             # 复用已有冻结目录，重压约 10 分钟
pwsh -NoProfile -File tools\build_installer.ps1 -NoModels   # 不带核心模型，setup 体积小一半
```

产物 `runtime\build_installer\out\PigHoushCut-<版本>-win64-setup.exe`（v0.8.56 实测 784.5 MB / 748.2 MiB）。默认勾选「核心 AI 模型」（约 486 MB），装完 `--selftest` 就是 `合计 8 项，缺 0 项`；medium 模型仍按 [MODELS.md](MODELS.md) 单独放进 `runtime\models\whisper\medium`。

静默装 / 静默卸（也用来做发布前验收）：

```powershell
.\PigHoushCut-<版本>-win64-setup.exe /VERYSILENT /DIR="D:\Apps\PigHoush Cut"
& "D:\Apps\PigHoush Cut\unins000.exe" /VERYSILENT
```

安装器 `PrivilegesRequired=lowest`（不弹 UAC）、`ArchitecturesAllowed=x64compatible`（只允许 64 位）；卸载只删程序文件与 `runtime\cache`，`runtime\models`、导出目录与用户素材不动。

## 界面

深色主题（打开一个五轨演示工程的状态）：

![主界面 · 深色](docs/screenshots/ui-dark.png)

浅色主题：

![主界面 · 浅色](docs/screenshots/ui-light.png)

界面分六块：

| 区域 | 位置 | 内容 |
|---|---|---|
| 顶栏 | 顶部 | 工程名与保存状态；右侧代理档位（如 `代理 540p · CRF26`）、任务队列计数、`文件` 菜单、`导出` |
| 素材库 | 左栏 | `媒体 / 音频 / 文字 / 特效 / 转场 / 音乐` 六个页签、搜索框、导入媒体（支持拖放）、导入顺序与文件夹筛选；缩略图栅格，右下角标时长；底部显示素材数与 网格/列表 切换 |
| 预览 | 中栏 | 合成画面（V1 + V2 画中画 + T1 字幕一起合成，走代理缓存）；下方播放条有时间码/总时长、上一帧、播放、下一帧、整条时间轴、速度、音量、网格、全屏 |
| 检查器 | 右栏 | `属性 / 调色 / 音频 / AI` 四页。属性页含变换（X/Y 位置、缩放、旋转、缓动）、边框与阴影、时间轴起点/时长/入出点、声音（速度、变速曲线、音量）、混合模式与不透明度；底部是智能工具入口 |
| 时间轴 | 下栏 | 工具条（撤销重做、剪切、定格、贴纸、花字、转场、倒放、变速、关键帧、吸附、跳点、搜索、适应）；标尺与播放头；轨道头可调高度、锁定、右键删除；多轨并行（T1 字幕、V2 画中画、V1 主视频、A1 人声、A2 BGM），片段上直接显示转场与标记 |
| 状态栏 | 最底 | 操作提示、PySide6 版本；右侧工程规格（分辨率 / 帧率 / 声道与采样率）与时间轴缩放滑杆 |

### 调色页

![调色页 · 示波器与基本校正](docs/screenshots/ui-grade.png)

切到右栏 `调色` 页后是同一套检查器布局的调色工作区：顶部示波器可在 `直方图 / 波形 / RGB / 矢量`
四种之间切换，并实时给出这一帧的亮度、暗部、高光占比；下面依次是基本校正（亮度、对比、饱和、
色温、色调、锐化、曝光、色相、色度、明度）、HSL 七色、曲线、色相饱和度、色轮、LUT 与外观预设。
拖动时预览跟着走，松手才落一条撤销记录。

### AI 助手页

![AI 助手页 · 本地引擎任务](docs/screenshots/ui-ai.png)

右栏 `AI` 页是本机推理任务的入口：`自动字幕（Whisper）`、`一键去水词 / 静音`、
`场景切分 & 打标`、`按脚本对齐`，每项后面是执行按钮与运行状态；底部显示当前模型档位
（如 `medium`，约 0.5–5× 实时、占用 1460 MB）。任务走子进程，界面不卡。

### 导出设置

![导出设置对话框](docs/screenshots/ui-export.png)

`导出` 打开参数面板：作品名称、平台预设、输出目录、导出内容（视频 + 音频 / 动画 / 封面）、
导出范围（自动 · 有入出点就只导该段 / 全部 / 仅入出点区间）、分辨率、帧率、容器、编码、
画质（CRF 推荐或自定义码率）、关键帧间隔、音频开关与码率采样率声道、
响度统一（-14 LUFS）、烧录字幕与外挂 SRT。底部实时给出估测码率与总时长。

## 当前进度

| 阶段 | 内容 | 状态 |
|---|---|---|
| U1 | 主窗口骨架：顶栏、三栏 288/自适应/322、时间轴 350、状态栏 26、QSS 主题、图标字体 | ✅ 完成 |
| U2 | 时间轴自绘 + 拖拽/裁切/吸附/撤销（假数据 1500 段，最差 9.3 ms/109fps） | ✅ 完成 |
| U3 | 素材库栅格 ✅ · 检查器只读 ✅ · 检查器可写 ✅ · 预览 mpv ✅ · 参数实时生效 ✅ · 画布拖动位置 ✅ · AI 卡片状态机 ✅ | 完成 |
| U4 | 合成预览 ✅（V1+V2+T1字幕+音频混音·代理片缓存）· 播放头跟随 ✅ · 字幕轨渲染 ✅ · 转场（18 种）✅ · 特效（18 种）✅ · 文字模板（三档）✅ · 导出（H.264/HEVC + 参数面板）✅ · 工程存取（OTIO 存/开/脏标记）✅ · 素材真导入（ffprobe / 抽帧缩略图 / 波形 / 拖放）✅ · 分段缓存（5 秒一块 / 只重渲改动块 / 无损拼接）✅ · 空启动 + 关窗确认 ✅ · 顶栏 6 图标接线 ✅ · 右栏调色/音频真页面 ✅ · 轨道锁定 ✅ · 播放条变速/音量/全屏 ✅ · 素材库随工程存 ✅ · 时间轴音频波形 ✅ · 入点/出点 + 按区间导出 ✅ · AI 真引擎（Whisper 字幕 / 去水词**真删整轴收缩** / 场景切分**真切片段** / 按脚本对齐 ✅ · medium 档默认 ✅）· 自动保存 + 崩溃恢复 ✅ · 最近打开 ✅ · 缓存盘点与一键清理 ✅ · ＋轨道（可撤销）✅ · 模型档位下拉 ✅ · 轨道头右键删除（可撤销）✅ · 手动标记点（M 打点 / 标尺拖 / 右键改名删除）✅ · 多选整组平移/跨轨（一步撤销）✅ · 轨道高度调节（36–140px / 每轨独立 / 右键预设 / 随工程存）✅ · J/K/L 播放（倒放逐帧 / 连按加速）✅ · Alt 拖动复制（同轨 / 跨轨 / 一步撤销）✅ · 复合片段（跨轨预渲 / 解组还原 / 一步撤销）✅ · 多机位（最短区间对齐 / 右栏切机位 / 随工程存）✅ · 智能抠像（u2net 透明 ProRes / 原声保留）✅ · 补帧（50/60fps 导出 minterpolate）✅ · 点跟踪（Ctrl+单击取点 / 模板匹配 / 写 x-y 关键帧）✅ | 完成 |
| 余 | 场景切分紫线是否长期保留 · 自动保存/缓存/最近文件的默认值待拍板 · "整体插入"（跨轨同步顺延）是否要做待定 | 待定 |

### 设计稿六步对照

| 步骤 | 内容 | 落点 |
|---|---|---|
| 第 0 步 | 地基：独立 venv、依赖、带 NVENC 的 ffmpeg、**OTIO 工程格式** | ✅ v0.1 起点；工程存取到 **v0.3.3** 才补齐 |
| 第 1 步 | 主窗口骨架 / 三栏 / 主题 | ✅ v0.1 – v0.1.2 |
| 第 2 步 | 时间轴（拖拽 / 裁切 / 吸附 / 撤销 / 性能） | ✅ v0.1.2 |
| 第 3 步 | 素材库 + 检查器（只读 → 可写 → 参数落 mpv） | ✅ v0.1.3 – v0.1.7（素材为 mock 18 条，真导入未做） |
| 第 4 步 | libmpv 预览与传输条联动 | ✅ v0.1.6 / v0.1.8 |
| 第 5 步 | 合成、字幕、转场、特效、模板、导出 | ✅ v0.2.0 – v0.3.2 |

六步的功能面已全部落地，余项都属"把 mock / 假引擎换成真实现"，不属这六步本身。

## U1 已知取舍

- 窗口内所有面板尺寸按 1920×1080 设计，缩放窗口时只有中间预览区变化。
- 图标统一用 `Segoe MDL2 Assets`（Windows 自带），避免 emoji 彩色字形；代码里 `icon_btn(0xE7A7)` 传码点即可。
- 预览区是 `app/ui/preview.py` 的 `PreviewStage`：16:9 画布 + 内嵌 mpv 的 `wid` 子窗口，没片子时自己画边框与提示。
- 时间轴当前是静态绘制（标尺 + 5 条空轨），交互在 U2 落地。

## 主题

两套色板在 `app/ui/palette.py`，默认 **深色（深蓝底板，对齐其他 PigHoush 工具）**，界面里可切：

| 键 | 名称 | 底色 / 卡片 / 字 / 强调 | 说明 |
|---|---|---|---|
| `dark`（默认） | 深色 | `#16181d` / `#1f2229` / `#e8eaef` / `#4E9BE8` | 取各 WebUI 的 `base.css` 规范值 |
| `light` | 浅色 | `#f2f7fc` / `#FFFFFF` / `#2f4356` / `#4E9BE8` | 取 Panorama 的 `theme-light.css` |

切换：`文件 → 界面主题 → 深色 / 浅色`，记在 QSettings `ui/theme`，下次启动沿用。
临时覆盖（不改设置）：

```powershell
$env:PIGCUT_THEME="light"; .\runtime\editor-python\Scripts\python.exe -m app.main
```

qss 是生成物：`assets/theme_dark.qss` / `theme_light.qss` 由 `tools/make_theme_variants.py` 从基线 `assets/theme.qss` 按色表一次性生成（不循环替换、不手改产物）。改色值改脚本里的 `DARK`/`LIGHT` 映射再重跑。

## 字幕样式

`文件 → 字幕样式…`：字体 / 字号 / 加粗 / 字色 / 描边色 / 描边宽 / 底部留白，改完写进工程（`Project.caption`，随 OTIO 存取），上方有 16:9 示例预览。

- **自备字体**：把 `*.ttf / *.otf` 放进 `assets/fonts/`，或点「导入字体…」拷进去。导出时该目录经 ASS 的 `fontsdir=` 交给 libass，**不装系统也能渲染**（已用系统未安装的族名实测）。
- 基准值按 1080p 定义（默认雅黑 66px / 白字 / 3px 黑边 / 底距 80），导出 720p、竖屏、方形时自动等比缩放，竖屏额外按宽收一档。

## 品牌

- 顶栏 logo 用基座里的 `icon-white.png`（白色描边版），已复制到 `assets/logo-white.png`；黑色版 `logo-black.png` 留给浅色主题/文档用。
- 品牌名统一写 **PigHoush Cut**（词首大写，不做全大写）。

## 环境说明

仓库只含源码。运行时、FFmpeg、libmpv、模型都不随仓库分发，需要自己准备：

- Python 3.13 + `requirements.txt`（PySide6 6.12.0 / numpy 2.5.5 / python-mpv 1.0.8 / faster-whisper 1.2.1 / rembg 2.0.88 等）；
- FFmpeg **9.0 以上 full build**（用到 `gradfun` / `deband` / `zscale` / `remap`），放 PATH 或设 `PIGCUT_FFMPEG`；程序也会自动找工程内 `runtime\ffmpeg\bin\`；
- `libmpv-2.dll` 放 `runtime\mpv\`（播放与预览用）；
- Whisper / 人脸检测 / 人声分离模型放 `runtime\models\`，Whisper 用 `tools\_dl_whisper.py` 下载。

完整步骤见 [docs/环境重建.md](docs/环境重建.md)。测试素材（合成样片）可用 `tools\_make_fixtures.py` 一条命令重建。

## 变更记录

完整的版本记录见 [CHANGELOG.md](CHANGELOG.md)。

**最新：v0.8.56** 清单最后两步性能项 + 拼装默认值定稿 —— **多机位宫格改常驻解码**：以前每跟随一帧、每个机位各起一个 ffmpeg 抓一帧（三路并发，一次跳转 3 个进程冷启动），现在每个机位一条常驻管道（`scale` 到 320 宽、15fps、`rawvideo` 走 pipe），按帧读、跳转只重开一次；宫格上多了「实时解码」勾选可关回老路，任一路失败自动整体退回逐帧抓图不留半黑，关窗先停定时器再收流。**防抖吃代理**：`vidstab` 的位移矩阵按「被分析那张画面」的像素算，只缩 detect 会让矩阵对不上、画面系统性漂移，所以 detect 与 transform 一起缩到工作尺寸（`config.stab_max_height`，默认 1080，0=不限，夹到 ≥240），区域框同比缩，缓存键把工作高度拼进签名免得旧 4K 缓存被当 720 结果用 —— 实测 4K 6 秒素材按 720 做防抖 **3.8 秒**出 `1280×720`。**assembly 默认值定稿**：数值一个没动（0.4s 溶解 / 相邻各 20% 上限 / 首尾 0.5、0.6s / `grade=off` / 0.12s 音频淡变），改成写死注释 + 从 `/v1/version` 的 `pipeline_defaults` 给 agent 读（`features` 加 `assembly_defaults`，深拷贝不污染常量）。新增 `tools\_test_v0856_proxy.py` 31 项，含 offscreen 起真宫格弹窗验两格出画、`follow()` 仍走实时、`close()` 后管道清零。

  **v0.8.55** 给 Agent 补两条剪片缺口 —— 上一轮把「转场」和「加轨」打通之后，agent 从空工程剪一支片只剩两处必须回界面：**切机位**和**变速曲线**。前者以前只能看着 `multicam.angles` 干瞪眼（`set_attr` 没有 multicam 白名单，硬写 `src` 会让 `src` 与 `active` 错位），后者 `set_attr` 只能写常量 `speed`，`SPEED_PRESETS` 里蒙太奇 / 英雄时刻 / 子弹时间 / 跳接一条都用不了。现在新增 `switch_angle`（`angle` 序号 0 起或 `name` 机位名，复用界面的 `SetMulticamAngle`：只换 `src` / `src_in`，位置、时长、变换全不动）与 `speed_curve`（`pts` 2~12 个速度值或 `preset` 预设名、可选 `pos` 归一化横坐标，复用 `SetSpeed`）。变速**不改 `dur`** —— 只改这段吃掉多少源素材，所以快放过猛时回 `warning` 并给出需要的源帧数，不擅自改时长。`/v1/state` 摘要与干跑 `changes` 同步带上 `mc_active` / `speed_pts` / `speed_pos`，agent 看得到切到第几号机位、曲线形状有没有变。验收用纯红 / 纯蓝两路机位真渲（切到 B 第 10 帧 RGB(0,0,252)，切回 A (250,0,0)），另造一条「每帧灰度 = 帧号×2」的素材反推源帧号：0.5x 曲线后同一时间点灰度 38.0 → 8.0，正好对上源帧 25 → 12.5。新增 `tools\_test_api_angles.py` 55 项全绿；`_test_api_v1` 70/70、`_test_api_transition` 46/46、`_test_mcp` 34/34 复测无回归。顺带修掉 `docs\剪映对齐清单.md` 里「烘 LUT 四类不支持关键帧」这句过期表述（v0.7.78 就补齐了，代码里 `_lut_kf_steps` 四个参数都在）。

  **v0.8.54** 修 MCP 一键成片的解码坑 —— v0.8.53 推完跑全量 166 份，164 绿 2 红，两个红是同一个洞：`subprocess.run(text=True)` 没给 `encoding`，Windows 按 GBK 解码子进程输出，而这两处拉的是自家 python 子进程、父环境 `PYTHONIOENCODING=utf-8`、报告里带中文路径，于是 `UnicodeDecodeError` 把 `stdout` 变成 `None` —— `pigcut_pipeline` 一律判失败，`--run-plan` 端到端那条直接抛 `TypeError`。这不是测试挑刺：**MCP 客户端只要设了 `PYTHONIOENCODING=utf-8`（大多数都会），一键成片就无法用**；上一次全绿只是因为那趟子进程恰好只输出 ASCII。两处补 `encoding="utf-8", errors="replace"` 后 `_test_mcp` 34/34、`_test_api_v1` 70/70 复绿。

**v0.8.53** 给 Agent 补两条真缺的 op —— 上一轮让 agent 纯走 `/v1` 剪一支 7 秒片，除了转场与加轨，其余全通；这两处不是"没做"，是**做了但用了会出错**：转场只能 `set_attr` 写 `xfade` 字段，字段写进去了却没有「下一段提前入画」这个动作，成片是淡到黑再淡起（纯色素材逐帧量：第 99 帧=A、103~111 帧两边都不像、整体发暗）。现在新增 `transition` op，直接复用界面的 `plan_transition()` —— 本段尾部淡出 + 下一段提前入画淡入，两段真重叠 `dur` 帧，`dur=0` 清掉；纯红接纯蓝、12 帧溶解，中点实测 RGB(125,0,126)（两色各半、亮度不掉）。顺带查出**叠化一直掉 25% 亮度**的真因：老段和新段各做了一次 alpha 淡出/淡入，叠下来是 `B·t + A·(1-t)² + 底·(t-t²)`，中点只有 0.5B+0.25A（同版早期实测 64,0,126；两支同图案素材中点均值 93 vs 两端 124）；改成只让新段 alpha 渐入、老段保持不透明后，图案素材中点 124.3 vs 124.1 —— 界面上的交叉溶解一起受益。另一条 `add_track` 复用 `make_track()`/`insert_index()`，能加 video/overlay/voice/bgm/caption 轨、按界面规则续号，画中画轨落在主视频上面，叠轨不再必须靠界面。顺带把 `xfade`/`xfade_dur`/`fade_in`/`fade_out` 与几何七项（`x`/`y`/`scale`/`rot`/`opacity`/`flip_h`/`flip_v`）纳入干跑 diff（以前这类改动 `changes` 回全 0，画中画那批 `set_attr` 就是 `applied=2、changed=[]`，agent 等于看不见自己改了什么），`state` 片段摘要补 `xfade_dur`，MCP 说明书写明「要叠化用 `transition`，别用 `set_attr` 写 `xfade`」。新增 `tools\\_test_api_transition.py` 46 项（含真渲量像素、几何改动进干跑 diff）；另修 `add_text` 的 `align` 中文别名（写「左」以前静默居中，因为渲染端只认 left/center/right）。

**v0.8.52** 修一键更新等不到主程序退出 —— v0.8.51 的覆盖脚本用 `tasklist` 找 `python.exe`，可这台机器上常年挂着别的 python 工具（Tela / Chat Studio / Fly 各带解释器），`python.exe` 永远有人占着，于是每次都判「主程序没退」、等满 60 秒放弃——一键更新看着有、其实走不通。现在生成独立 `wait_<tag>.ps1`，按命令行认人：只认 `-m app.main` / `app\main.py`，或解释器落在本工程 `runtime\editor-python` 下，别的 python 工具一律不算。实测：只挂别的 python 时 exit 0（可覆盖）、起本工程解释器进程时 exit 1、停掉回 0。

**v0.8.51** 检查更新 —— 以前换版只能自己上 GitHub 找包覆盖，程序根本不知道手上有哪一版、仓库有没有新版。文件菜单和「关于」里加「检查更新…」：读仓库根 `version.json`（拿不到退 API），查到新版显示版本号 / 日期 / 更新说明，点「立即更新并重启」就走完下载 → 解包 → 生成覆盖脚本 → 关程序 → 重启。只换 `app`/`assets`/`tools` 与几个说明文件，`runtime`（自带 Python、mpv、模型）、`projects`、`exports`、`config.json` 不碰；被覆盖的目录先备份到 `backups\update_<时间戳>\`，覆盖用 `xcopy` **不用 `/MIR`**（绝不删用户文件）。三道闸：解包校验 `ENGINE_TAG` 与清单一致、拒绝越界路径、zip 地址只认 GitHub 那几个域名（防「被改过的清单变成下载器」）。探测**三源链**（raw → releases/latest → tags），三条都失败时如实报「问不到」而不是冒充「已是最新」——实测本机匿名 API 常年 403 限流、jsdelivr 连不上，所以主路必须走 raw。`--check-update` 打一行 JSON 给脚本/Agent。

**v0.8.50** 拼装层 —— 前两版修的是「剪得对不对」，这版修「像不像一支片子」：一键成片以前按导入顺序铺素材、段间全硬切，没有起落。现在跨素材接点插交叉溶解（时长 ≤0.4s 且 ≤ 相邻片段 20%），首尾 0.5s / 0.6s 淡入淡出，A1 首尾 0.12s 淡变防爆音，另给 neutral/warm/cool 三档「统一微调」（±6 色温、1.03~1.06 饱和度，只求不像拼的）。关键是**不该插的地方不插**：同一素材被静音切出来的接点一溶解就是画面糊一下，有缝的接点要黑场不是溶解，这两种都跳过。顺手补了 `set_attr` 写 `xfade_dur` 报 unsupported 的老洞。

**v0.8.49** 静音阈值自适应 —— 一键成片剪静音的阈值以前写死 `-32 dB`，这不是不聪明，是会出事故：把真实口播整体压到 -30 dB（话筒增益很小那种），固定阈值判出 **整条 11.41 s 全是静音**，一键成片会把人声连根剪掉。现在先量素材——0.1 s 一窗打 RMS 与峰值，2-means 分说话/非说话窗，拿低簇的峰值中位数当底噪（`silencedetect` 判的是峰不是均值：同一个 -48.6 dB 底噪，-39 dB 只检 0.5 s、-32 dB 检满 4.8 s），阈值取 `min(底噪+8, 说话-6)` 夹在 -50~-18。同一段素材实测：轻录音 11.41 s → 5.18 s（真值 4.9），原始口播 4.81 → 4.70，垫底噪素材与固定阈值同量级，信噪比只有 7 dB 的响 BGM 老实不剪。`/v1/analysis` 的 `noise_db` 认 `auto`，回包多 `floor_db/speech_db/margin/windows`；流水线 `cut.noise_db` 默认 auto。

**v0.8.48** 字幕改词级对齐 —— 一键成片的字幕以前两处天生错位：词级时间白算了（`ai_jobs.transcribe()` 一直 `word_timestamps=True`，但 `/v1/analysis` 只回 `start/end/text`）、切块按字数均分（`span * len(piece) / weight`），语速一不均第二块起就飘。现在 `params.words=1` 才回词级时间（默认不回，省体积；`/v1/version` 的 `features` 加 `analysis_words`），pipeline 走新增的 `_word_rows()`/`_cue_rows()` 按词边界切块、先算绝对帧再穿剪切点；词表缺失、字符数不足正文 80%、词级越过片段结束点三种情况逐帧回退老算法（老缓存结果与改前完全相同）。离线拿 7 份真实转写（21 块）对拍：最长偏 21 帧（0.84 s），其余单块段无差。新增 `tools\_test_caption_cues.py` 27 项全绿。上一条：**v0.8.47** 取消出片不再留半成品 —— `DELETE /v1/job/{id}` 以前只改状态 + kill ffmpeg，导出目录会留一个 0 字节同名 mp4（实测 `agent_guide_cancel_20261216-004146.mp4` 0 B），agent 容易当成品往下传。新增 `server._drop_cancelled()`：渲染线程收尾时按 job 记的 `_out_path` 反查清理，三道闸门缺一不删（必须过 `_inside_export` 导出白名单、`mtime` 不早于本趟 `started_at`、`PermissionError` 每 0.2 s 重试最多 3 s 后放弃且不抛）；回包新增 `cleaned`（删掉的路径，没删为空，`_out_path` 仍按私有键过滤不外泄）。另补两处取消竞态：排队时就被 DELETE 的 job 不再起 ffmpeg（以前会把状态顶回 `running` 照渲一趟），`exp.start()` 前再查一次状态。新增 `tools\_test_api_cancel.py` 16 项（跑到一半取消 → 文件消失 + `cleaned` 回该路径 + 回包无下划线键；排队取消 2.5 s 后仍 `cancelled` 且不产文件；正常跑完不误删；静态断言清理前过白名单与 mtime）。上一条：**v0.8.46** 接入范围 + 写权限持久化 + 弹窗胶囊 —— 面板加「访问范围」（仅本机 `127.0.0.1` / 局域网 `0.0.0.0`），`--api --host`、`config.json` 的 `api_host`、面板三处同源，`api.json` 增 `host`/`urls`（回环在前、局域网 IP 追加），**非回环监听且令牌为空直接 `forbidden`**（不裸奔）；「允许 AI 修改工程」闸门落盘 `api_allow_write`，重启后仍记得、新建 `ApiService` 即继承；`config` 增 `set()`/`flag()`（只动指定键、坏文件先改名 `.bad`）。另一件是弹窗：导出与 AI 接口面板的按钮一直是系统方角，真因是 QSS 只挂在 `MainWindow`、顶层弹窗不继承（且 `radius 16` 大于当时 23 px 高度半高被 Qt 丢弃）——改成挂到 `QApplication`，两套主题各补 `QDialog` 胶囊段（按钮 28 高 / 圆角 14，输入框与下拉 26 / 13），下拉箭头从「Qt6 画成实心方块」的 border 三角改成 `assets/arrow_down_*.png`。新增 `tools\_test_api_net.py` 21 项，`_test_api_live.py` 39 → 46，`_test_capsule_radius.py` 15 → 21（深/浅各一遍）。上一条：**v0.8.45** 批次账本 + 按批撤销 + 进度流 —— 每次真写回 `batch_id`（`b1`/`b2`…），服务端留最近 30 批、每批带一份「改之前」的整工程快照；`GET /v1/history` 列账本（新的在前，`undoable` 给可撤 id），`POST /v1/undo {batch_id}` 把工程盖回那批之前（这一批及其后 `dropped`），内挂模式回 GUI 线程 `restore_from_snapshot` 且压一条 Ctrl+Z 记录，所以撤销本身也能反悔、照旧不替用户落盘；`GET /v1/job/{id}/events` 是 SSE 进度流（0.3 s 采样、只推变化、终态发 `event: end`）；顺手修掉「渲着片查不了进度」的真 bug（`job()` 里 `_exporter` 是实例，不剥私有键 `json.dumps` 直接 500）；MCP 增 `pigcut_history`/`pigcut_undo`，`pigcut_job` 支持 `wait_s` 一次等到终态。新增 `tools\_test_api_batch.py` 37 项全绿，`_test_api_live.py` 28 → 39 项全绿，`_test_mcp.py` 同步 12 个 tool。上一条：**v0.8.44**Agent 接入三件 —— ①工程指纹 `rev`：`/v1/state` 顶层回 10 位指纹（内容投影的 blake2s，不含 path/时间戳，改一个字段就变），`/v1/ops` 收 `if_rev`，对不上回 409 `stale` 且工程零改动，干跑回的 `rev` 可直接当 `if_rev`、下一版在 `rev_after`；②干跑改动明细 `changes`：按片段 id 回 `added/removed/changed`，`changed` 带字段前后值（单类上限 200 + `truncated`），以前干跑只有 `applied: N`；③MCP `initialize` 下发 `instructions`（帧为单位、track 填 kind、推荐流程、六条硬规矩），`pigcut_ops` 透传 `if_rev`。`/v1/version` 增 `features` 便于客户端判能力。新增 `tools\_test_api_agent.py` 47 项全绿，旧 v1/v2/live/mcp 用例全 exit=0。上一条：**v0.8.43** GUI 内挂接口服务 —— 文件菜单「AI 接口服务…（MCP / HTTP）」在界面里起服务，`attach_live()` 后接口读写的就是屏幕上这份工程（`api.json` 标 `mode=live`，实测 `counts.clips` 与时间轴一致），不再另 load 一份文件。工程归 GUI 线程，所以 `ApiBridge` 用 `BlockingQueuedConnection` 把每个 HTTP 调用送回 GUI 线程再取结果，渲染/抽帧/分析改吃 `deepcopy` 快照；每批 ops 跑完压一条 `RestoreProject`（整工程前后快照，`tracks[:]=…` 保对象身份），Ctrl+Z 一次整批回退 —— 选快照而非逐条逆命令，是因为 ripple/静音重排会互相牵连。内挂不落盘（`res.saved=false`，只标脏，存盘归 Ctrl+S）；面板有「允许 AI 修改工程」闸门，关掉后非 dry 的 ops 一律 403 `forbidden`；换工程自动重挂。新增 `tools\\_test_api_live.py` 28 项全绿（真窗口 + 真 HTTP，含整批撤销/重做、两批互不牵连、403、快照隔离、内挂抽帧）。全量 157 份回归 `TOTAL 157 DONE`：exit 非零 0 份、超时 0 次。上一条：**v0.8.42** 全自动流水线 —— `--pipeline plan.json` 一条命令跑完「导入 → 转写 → 按静音切 → 字幕对齐 → 出片」，MCP 侧配第 10 个 tool `pigcut_pipeline`（落盘 plan + 子进程跑，不和 `--api` 抢工程）。剪的每一刀、每条字幕都仍然走 `ops.apply_ops` 的事务语义；`apply_ops` 新增 `max_ops` 形参，流水线一次写几百条不被默认 200 上限拦。同时修掉一个阶段 1 就带进来的真 bug：ops 建片段把 `clip.track` 写成轨道标签（`V1`/`A1`/`T1`），而引擎按轨道 kind（`video`/`voice`/`caption`/`overlay`）筛，`_mix_clips()` 认不出音频 → 首跑成片只有画面没音轨（`ffprobe` 只回一条 video 流）；`insert_media`/`move`/`add_text` 三处全改成写 `track.kind`，改完成片 aac 立体声、398 帧 / 15.92 s 对齐。新增 `tools\_test_pipeline.py` 44 项（纯函数 / track 口径 / 事务 / 3 条不同长度素材端到端真出片查音轨与字幕像素），`tools\_test_mcp.py` 同步 10 个 tool 34 项全绿。上一条：**v0.8.41** AI 接口阶段 3 第一块 —— MCP 壳：把 `/v1/*` 包成 stdio JSON-RPC 的 9 个 `pigcut_*` tool，任何 MCP 客户端都能直接驱动剪辑，仍然不碰 GUI。壳是纯代理（连已在跑的 `--api`，不建窗不加载工程），端口与令牌按 `PIGCUT_API_PORT/TOKEN` → `runtime\cache\api.json` 解析，连不上回自解释错误；`--spawn` 可自己拉服务。首跑 24/6，四处都是真问题：读接口不看 HTTP 码把 404 当成功文本、`pigcut_frame` inline 分支重发第二次请求撞 1 次/秒限流（改读落盘 PNG）、分析参数被二次百分号编码（`D%3A%5C…`）、写操作用例拿工程总时长当判据（`trim` 非末段不变总数，改看该段 `dur`）。`tools\_test_mcp.py` 31 项全绿。上一条：**v0.8.40** AI 接口阶段 2（无界面）—— `/v1/frame` 抽帧（`t`/`frame` 二选一、`w` 夹 64–3840、只出 png、1 次/秒限流 → `429 rate_limited` 带 `retry_after`）与 `/v1/analysis` 四条链（`transcript` 落 `transcribe` + 16k wav 指纹缓存、`silence` / `scenes` / `beats` 落现成检测），长任务先等 10 s、超时回 `202 + job_id` 让 job 在后台跑完（不重来）；`allow_gpu` 默认 0 —— 转写走 CPU int8，显式 `allow_gpu=1` 才 CUDA，本机 GPU 常被生成式任务占着；`src` 必须在工程目录或 `api_extra_roots` 内（否则 422），不存在给 404。新增 `tools\_test_api_v2.py` 41 项全绿（抽音轨复用 / 四条链真结果 / PNG 魔数 / 429 / 越界与格式白名单 / 202→job→done）。上一条：**v0.8.39** AI 接口阶段 1（无界面）—— 新增 `app/api/`（schema / ops / server）与 `--api` / `--run-plan` 两个入口：`GET /v1/version` `/state` `/clip/{id}` `/media` `/job/{id}`，`POST /v1/ops`（8 条 op：insert_media / remove_clip / trim / move / split / set_attr / set_param 含关键帧 / fx）与 `/render`（透传 `Exporter.start`，202 + job 轮询）。事务语义是硬的：ops 先 deepcopy 副本上逐条校验，任一条不过整批拒绝、工程零改动，全过才一次性盖回（不用给每条 op 写逆向 undo）；`dry_run` 同样真跑一遍只是不盖回。上下界与检查器同源（`KF_PROPS`），帧号只收整数，撞轨要显式 `ripple:1`；路径只开工程目录 + `api_extra_roots`，令牌首次自动生成写回 `config.json`，写盘前必落 `.bak.<ts>` 留 5 份。契约前置的 OTIO 往返用例先落：`tools\_test_otio_roundtrip.py` 23 项全绿（含二次保存字节一致、富字段往返），接口用例 `tools\_test_api_v1.py` 70 项全绿（事务回滚 / 幂等 / 401·404·422 / 真出 3 帧 / `--run-plan` 端到端）。上一条：**v0.8.38** 小按钮终于圆了 + 点试听不再钉死界面 —— 右栏「添加 / 移除末项 / 检测主体」这批一直是方角，真因是 Qt 的一条静默规则：**`border-radius` 超过控件半高就整条丢弃、画方角、不报错**。这些小按钮高 26~28（半高 13~14）却写着 16 px，所以改几轮 QSS 都没动静；顶栏「文件 / 导出」高 32、16 px 正好等于半高，于是一直是圆的。统一下调到 12 px（胶囊按钮 / 颜色块 / 色相·曲线·通道块 / 组合框 / 输入框），视口刷新按钮 26×22 → 26×24，复选框指示器补全局圆角样式；新增 `tools\_test_capsule_radius.py`（15 项）量真实像素防复发，深/浅各 15/0。另一件：`_smoke_sound` 偶发「断言全过但进程不退」，压测抓到真栈在 `QMediaPlayer.stop()`（Windows WMF，偶发阻塞几十秒、期间 faulthandler 都打不出栈），试听播放器搬进独立 `QThread` 的 `_PreviewWorker`，面板只发请求 —— 连跑 6 次 3.9~4.0 s 全 exit=0（改前 6 次挂 2 次、75 s+），点试听时界面也不会再被钉住。全量 151 份回归 `TOTAL 151 DONE`：exit 非零 0 份、超时 0 次，13 分 57 秒。上一条：**v0.8.37** 结构验收三修 —— 素材卡名字取 `item.tag`（导入时被 probe 填成「宽×高」导致文件名永远轮不到 → 改 name 优先）、浅色主题片段名药丸写死半透明黑（黑底白字糊在浅色胶片上 → 走 palette 映射）、七颗页签没有 `:disabled` 规则（可点/不可点长一样 → 两份 QSS 各补一条 + `_switch_page` 加护栏 + 四页补 tooltip）；顺带修药丸与字中线差 11 px、音频轨片段名被圆角裁切、多选花字时「文字」页签被误置灰三处。第三轮全量 150/150 exit=0。上一条：**v0.8.36** 右栏数值被切 —— `QScrollArea` 的最小宽不含竖向滚动条占位，内容按 300 排、视口只剩 278，「0 px」只剩「0 p」、「00:00:05:00」只剩「00:00:05:(」；Card 右内边距 14 → 24 把数值挪进可视区、`insp_scroll` 最小宽补 16 px。上一条：**v0.8.35** 时间线片段圆角 6 px + `QPainterPath` 裁切（胶片缩略图原来不认圆角，一铺素材四角就被涂方）+ 1 px 内描边，删掉选中态左右 3 px 实心竖条（旧拖拽把手把圆角盖成直角）；素材卡改自适应栅格（按可用宽算列数，卡宽夹 96–150，默认 288 宽面板出 2 列 115 px）；浅色时间线三张色表并进 palette。上一条：**v0.8.34** 顶栏右侧四件统一 32 px 高 —— 「代理」原来是 `QLabel`、垂直策略可拉伸，被布局拉满成 52 px（顶栏多高它多高）、比旁边三个大一圈；QSS 只写了 `min-height` 没封顶治不住，改成代码里 `setFixedHeight(32)` + 垂直策略 `Fixed`，四条 QSS 的 `min-height` 全删（尺寸只留一个权威来源），实测几何 52/28/34/32 → 32/32/32/32。上一条：**v0.8.33** 界面视觉重做（前两批）—— 三栏与时间轴各包一张 12 px 圆角卡片、播放条独立成条、时间线工具行左右分组、帧率/吸附/时间码挪进状态栏、导入区换 150 px 虚线大卡（大加号 + 两行说明）、右栏分组标题 11 → 13 px 加粗、参数行高 26 → 32 px、轨道头 100 → 124 且标签改胶囊、轨道配色按主题取色。上一条：**v0.8.32** 右栏页签合成一排 —— 原来「属性/调色/音频/AI」下面是「基础/文字/效果/智能」，两排八颗像平级按钮；现在七颗并排（基础/文字/效果/智能/调色/音频/AI），最窄 280 px 也摆得下。顺手删掉「变换」卡里和 X/Y 滑块重复的「位置」行，基础页在 1680×1010 小窗里滚动余量 20 → 0。全量 150 份回归：149 份批次内通过，_smoke_mcsync 批次撞超时、单跑 30/0 通过。上一条：**v0.8.31** 属性面板「基础」页一屏放得下 —— 页栈原来按最高那页（效果页 1200 多）撑高，站在基础页也能往下滚一大片空白；改成只按当前页算高度、换页时把高度钉成当前页实际高度、内容长高自动重钉（不截断）。基础页「起止/入点/出点」排成两列网格，「变速」并进「时间轴 · 变速」卡（原来挂在「声音」卡里），声音卡只留音量 + 闪避；1680×1010 小窗下基础页滚动余量 679 → 63，2560×1400 下 0。全量 150 份回归绿。上一条：**v0.8.30** 时间轴自动适应窗口 + 属性面板层级 —— 插第一段素材（或打开工程）后时间轴自动铺满窗口，不再固定 `8 px/s` 让 5 秒素材挤在左边、右边半屏空轨；`zoom_fit` 在布局没算完时不再把比例打回最小。属性页的内层页签（基础/文字/效果/智能）改成带底槽的 `QFrame#InspPagesBar`，和一级页签（属性/调色/音频/AI）分出层级；`Inspector` 最小宽 300，右栏拖到 300 时内容不再被压 2px；顺带修 `zoom_step` 用 `int()` 截断导致「按 + 再按 -」回不到原缩放（149 → 186 → 148，改用 `round()` 后 149 → 186 → 149）。全量 150 份回归 150 绿。上一条：**v0.8.29** 区域防抖框重新生效 —— `stab.py` 里 `from ..proc import run as _run` 被同文件后定义的进度回调 `def _run(...)` 覆盖，`probe_size()` 每次 TypeError 被 except 吞成 `(0,0,0)`，用户在预览里拖的防抖框一直被静默丢弃、按全画面稳像跑。import 改名 `_proc_run`/`_tool` 后 `probe_size` → (834,480,242.79)、`region_px` → (208,96,416,288)，与 `_smoke_v0793` 期望一致。上一条：**v0.8.28** 预览几何所见即所得 —— 预览按 720 合成后，片段的 x/y 现在按画幅同比缩放（原来画中画在预览里偏右下、和导出对不上）。720 预览实测差异框 (510,272)宽 660 → (452,246) 宽 640，期望 (453,247) 宽 640；导出/静帧系数为 1、输出不变。上一条：**v0.8.27** 停着改参数不再自己放片 —— 合成模式暂停在某帧改字幕/调色，渲好停在原帧（原来会一路播到片尾）；「本来在播」和「拖入即播」两种照旧自动开播。实测播放头 60 → 60（原 60 → 224），`_smoke_subui` 从 90 s 超时变 8.4 s 全绿。上一条：**v0.8.26** 全局搜索 —— 按 `F1`（或 `Ctrl+K`）弹搜索框，输「导出设置」「冻结」「变速」这种功能名就直达并执行；命令从现有菜单里现收，菜单加了新项搜索自动就有，灰着的项不出现；检查器页签也能搜。快捷键一览让位到 `Shift+F1`。验收 31/31。

**v0.8.25** 数字可直接改 —— 检查器的参数值（缩放 / 旋转 / 亮度 / 蒙版 / 裁剪 / dB）现在能左右或上下拖：1 px 一格，Shift 大步、Alt 微调；双击还能敲算式，`+5` 在现值上加 5、`*2` `/2` 按现值乘除、`(1080-100)/2` 这类照算。对话框里的数字框同样接上，并顺手关掉了「滚轮扫过就改值」。验收 46/46，回归 61/49/39 与检查器、参数两套冒烟全绿。

**v0.8.24** 弹窗记忆 —— 导出设置 / 字幕样式 / 配音 / 踩点 / 多机位 / 复合片段 / 贴纸 / 花字 / 导出队列这些窗口，下次打开回到上次的位置、尺寸和选项（导出 19 项）。两条纪律粘在里面：位置过屏就放弃还原（Qt 自己也会先把越界坐标拉回屏幕），分辨率这类只在用户真改过时才沿用、竖屏工程不会被横屏的“上次”套住。验收 26/26，导出任务与扩展回归 45/45、28/28 全绿。

**v0.8.23** 拖动 seek 节流 —— 拖播放头时不再把每一条鼠标事件都翻译成一次 mpv seek：拖动中默认 40 ms 一次、只保证最新目标，松手立刻落最后一帧。每条拖动事件的同步阻塞从 4.29 ms 降到 0.84 ms（峰值 15.62 → 3.64 ms），画面最多落后红线 80 ms（不到两帧）。环境变量 `PIGCUT_SEEK_GAP_MS` 可调，设 0 关闭节流。验收 13/13，回归 19/13/25/30/19 全绿。

**v0.8.22** 播放头跟随开关 —— 时间轴条「吸附」右边多了个「跟随」：默认开（跟以前一样），关掉后播放时视口不再被红线拽着走，红线自己走、时间码照走，适合拉远看全局或对着一小段反复看。状态存 QSettings `ui/follow_playhead`，下次开窗口照上次。验收 13/13，回归 61/30/25/13/19 全绿，截图 `docs/screenshots/v0822_follow_on|off.png`。

**v0.8.21** 版式整治（B 批）—— 属性面板 18 张卡一路纵向堆底改成「基础 / 文字 / 效果 / 智能」四个页签：选视频时「文字」自动置灰、选字幕时只剩「基础 + 文字」，不用再滚过一堆用不上的卡；三栏改 `QSplitter` 可拖（左 220–520 / 右 280–560，中间吃余量，宽度存 QSettings 下次原样）；时间轴条上 4 个一次性低频动作（定格 / 贴纸 / 花字 / 自动踩点）收进「工具」▾ 菜单，控件与快捷键保留。顺带修掉两个真 BUG：无组织名 `QSettings()` 写盘 AccessError 导致宽度存不下来、「工具」按钮 44 px 时文字被箭头挤没。验收 25/25，回归 61/19/30/13/15/14/5/24/18 全绿，截图 `docs/screenshots/v0821_*.png`。

**v0.8.20** 拖入即播 —— 插入素材后不再多渲一张合成静帧（实测 1.243 s / 0.419 s → 0），画面也不再从源片硬跳成成片；插入 / 合成收口 / 拖动结束后空闲 1.4 s 自动把播放头那一块渲进缓存，按空格起播 **0.831 s → 0.23 s**。判据 27 项 + 冒烟 13 项全过，回归五份 19/15/61/23/14。
**v0.8.19** 缓存粒度 —— 分段切点改成贴「125 帧理想网格」走，淡入淡出避让只挪当刀、不再顺推，
68.8 s 工程切点偏差从「从第 6 段起全部 +15 帧」收敛成「只有撞窗那 1 刀 +15 帧」；改末尾片段只重渲覆盖它的 2 块
（12/14 命中，实测 14 块真渲 12.8 s）。
前序：**v0.8.18** 边渲边播 —— 首段渲好就开播，剩下的段渲完自动往播放列表里续挂（8.6 s 样片首段 1.41 s 可播，
整条 1.92 s 收口），播放中拖动播放头即时落位；顺带修掉 libmpv `playlist-pos` 命令写法、流式渲染时画面被忙提示遮黑、
`config.num()` 把合法 0 当没填三处真 BUG。
**v0.8.17** · 预览改按 720p 合成。把「渲染 1080p 再缩回」改成「整条链路按预览尺寸算」：8.60 s 样片 **2.62 s → 1.24 s**（3.28× → 6.96× 实时），产物 1280×720 / 1.39 MB；`config.json` 新增 `preview_height`（默认 720，0 = 画布原尺寸）与 `preview_nvenc`（默认 0，720p 短片实测 NVENC 反而慢 0.13 s、文件大 0.85 MB）；蒙版 / 抠像 / 花字按画布预栅格化的 PNG 一改小就对不上，这类时间轴自动回退「原尺寸合成 + 出口缩放」；签名带上输出尺寸与编码器，改配置即失效旧缓存。验证：新路 vs 老路缩 720 逐帧 SSIM **All 0.9981**，still 仍 1920×1080，export 参数与画布未变（`tools\_verify_preview_v0817.py`）。 前序：**v0.8.16** · 缓存清理不再误删自检/截图/清理报告：`MISC_KEEP` 从 1 项扩到 5 项，`selftest.txt` / `gui-smoke.png` / `gui-smoke.log` / `cache-clean.log` 不再进「未归类」（dry-run 未归类 16 个 / 16.0 MB → 12 个 / 15.9 MB），`_smoke_cache_keep.py` 14/14；启动 bat 去掉末尾 `pause`。 前序：**v0.8.15** · 撤销栈深度收进 `config.json` 的 `undo_depth`（默认 200，夹 20–5000，`PIGCUT_UNDO_DEPTH` 可覆盖）；`config.num()` 对空值/坏值/越界一律兜底，不让手改配置把程序弄崩。 前序：**v0.8.14** · 画布与背景改动进撤销栈。`set_canvas` 改压 `BatchCommand`（canvas_w + canvas_h），背景填充 / 颜色 / 模糊同样一条撤销（以前直接改属性，Ctrl+Z 撤不回）；撤销/重做只在画布或背景真变了时才重建预览。新增 `tools\_smoke_canvas_ui.py` 覆盖 UI 层 19 项（引擎侧 `_smoke_canvas.py` 23 项复跑），全绿。 前序：**v0.8.13** · 基座 C：缓存治理。缓存盘点从 6 类补到 11 类 + 动态「未归类」，徽标/弹窗体积改整目录实算（原来显示 145.9 MB、实际 3439 MB）；清理在按天数之外加了「按个数收口」（lut 保最新 50 个、preview 保最新 3 个）与体积上限兜底，`misc`（`_` 开头的测试残留）直接清；新增 `--clean-cache` CLI（`--dry-run` / `--all` / `--days` / `--max-mb` / `--keys`）。实测 4396 文件 3439 MB → 2017 文件 262.7 MB（释放 3176 MB），清后合成 15/15、曲线 69/69、预览 15/15 全绿。 前序：**v0.8.12** · 基座 D：根目录 `config.json` 收口可改参数（`ffmpeg` / `gui_smoke` / `selftest_out` / `log_dir`，环境变量优先），`proc.tool_candidates()` 的候选链加进它；`--gui-smoke` 不给参数改落 `runtime\cache\gui-smoke.png`、给了没扩展名自动补 `.png`（盘根 0 字节文件的成因），`--selftest` 默认改落 `runtime\cache\selftest.txt`；历史残留搬进 `runtime\cache\legacy\`。验证：默认抓图 73,803 B、工程根零残留，`--selftest` 8 项缺 0 项。 前序：**v0.8.11** · 基座 A：ffmpeg/ffprobe 定位收敛成一处。`app\proc.py` 的 `tool()/tool_or_none()` 是唯一入口（`PIGCUT_FFMPEG` → `runtime\ffmpeg\bin` → PATH），`probe` / `onset` / `speakers` / `sync` / `ai_jobs` / `selfcheck` 六处全部改走它，删掉各自抄的候选链；`runtime\ffmpeg\bin` 里落地 ffmpeg·ffprobe 9.0.2（各 227 MB），运行不再依赖 PATH。验证 `tools\_audit_toolpath_1209.py`（先剔 PATH 再断言）10/10，`--selftest` 8 项缺 0 项且两项都指向工程内。 前序：**v0.8.10** · 导入只做 ffprobe。`want_thumb=False` 让素材卡先出、缩略图由 `_ThumbWorker` 后台逐张回填（6 个 1080p 素材主线程 875 ms，改前按 619 ms/个约 3.7 s）；替换素材不再顺手抽图。验证 `tools\_audit_import_async_1209.py` 6/6。 前序：**v0.8.9** · 黑窗与预览提速。外部进程（ffprobe / ffmpeg）统一走 `app\proc.py` 的 `CREATE_NO_WINDOW`，导入与暂停不再闪黑窗；时间轴模式暂停不再重渲静帧（原每次 0.35~0.45 s）；单段无效果的时间线 `plain_preview_src()` 直接播源片、跳过首次合成（20 s 片原要 4.08 s）；素材插入改为追加到该轨末尾 / 空轨从 0 起，不再落播放头留空隙。验证脚本 `tools\_audit_closewin_1209.py`（窗口峰值 0 / 直通 6 项 / 靠左 4 项），回归 61·15·15·15 全绿。 前序：**v0.8.8** · 调色链路重做 + 滑杆手感重标定。四张 33³ LUT 合并成一张 65³（一条 look 从 11 步降到 2 步、8bit 量化 4 次降到 1 次）；白平衡按 CIE 黑体 + Bradford 色适应、曝光改乘性 EV，在线性域算，顺序对齐 Resolve 的 Balance → Contrast → Colour → Look；关键帧按段各烘一张表，与静态同一套语义。手感上色温改 mired 线性（±85 mired，暖冷等量，旧口径冷侧只有暖侧 1/3）、色调两向等重、曝光细调指数 1.5→1.15。11 组回归全绿，安装器 / 免安装包均为 0.8.8。 前序：v0.8.7 · 文件菜单加「关于」（版本 / Python·Qt / 缓存目录）+ `--version`；v0.8.3 · 美颜多脸（`tools\_smoke_v083_multiface.py` 18/18 PASS，真渲左脸 60.82 / 右脸 60.83，证据图 [docs/v0830.png](docs/v0830.png)）；v0.8.2 · 泛光不再静默失效（退回 `gblur σ=11` + 提亮降对比，并写明降级原因，24/24 PASS）与素材库空文件夹落盘。

**前序：v0.8.1** · 模型分包落地。`tools\build_models.ps1` 出 `PigHoushCut-models-core-<版本>.zip`（485.6 MB：人脸检测 + 人声分离 + 字幕 small）与 `-medium-<版本>.zip`（1348.1 MB），各带 SHA256；包根即 `runtime\models\`，解压到 exe 同级即可。实测：core 解压 4 s，自检 **8 项缺 0 项、exit=0**（含主包自带的 FFmpeg/libmpv）。装法、校验、重建见 [MODELS.md](MODELS.md)。

**前序：v0.8.0** · 正式版。**20 分钟 1080p 长片浸泡 10/10 PASS**：导入 0.4 s、载入 2.82 s、连切 100 刀 11.6 s（116 ms 一刀）、撤销+重做各 20 次 1.8 s、框选删 30 段 0.3 s 且一次撤销全回来；空转 30 s 内存回落（−1 MB），峰值 RSS **148 MB**、句柄 751→809 并回落；60 秒 1080p 导出 **24.2 s（2.48× 实时）**，`close()` 1.52 s 返回。脚本 `tools\soak_1080p.py`（自带素材生成命令，可反复跑）。同版收敛此前三项：关窗“假死”（`PIGCUT_NO_CONFIRM=1` 旁路未保存确认模态框）、路径统一到 `app/roots.py`、免安装包 `PigHoushCut-0.8.0-win64.zip` + 首次启动自检 + [THIRD-PARTY.md](THIRD-PARTY.md)。

**前序：v0.7.111** · 关窗不再“假死” + 出免安装包。新增 `tools\build_frozen.ps1`：一条命令出 `PigHoushCut-<版本>-win64.zip`（PyInstaller onedir，自带 FFmpeg/libmpv，模型单独放），包内 `PigHoushCut.exe --selftest` 查依赖、`--gui-smoke` 起界面自验；路径改由 `app/roots.py` 统一（打包后根 = exe 同级）。第三方组件许可见 [THIRD-PARTY.md](THIRD-PARTY.md)。`closeEvent` 里那句“还有未保存的修改”模态框在脚本/跑批里没人点，`box.exec()` 会一直挂着，以前被当成 mpv 析构卡死（两份冒烟在批里 180s TIMEOUT）。新增 `PIGCUT_NO_CONFIRM=1`：非交互场景按“不保存”直接放行，GUI 行为不变。原 180s TIMEOUT 的 `_smoke_v0778` / `_smoke_v0785` 现在自然 exit=0。

**前序：v0.7.110** · 基础剪辑实测修复：**一次分割只压一条撤销**。`split_at_playhead()` 原来逐段 `push`，带原声的素材按一次 `Ctrl+B` 要按两次 `Ctrl+Z` 才回得去；现在多段 `SplitClip` 打包成 `Group("分割 N 段")`。真主窗探针 32/32 PASS，冒烟 61/61。渲染链未变。

**前序：v0.7.109** · 特效 17 → 18 种：**泛光（真 bloom）**。`split → gblur(σ=24) → blend=screen` 在 RGB（`gbrp`）里合，`FX_CHAINS` 从只支持线性链扩成支持多 pad 链；V2 叠层保留原 alpha，轮廓不糊。审计 18/18 PASS，证据图 [docs/v0.7.109.png](docs/v0.7.109.png)。

**前序：v0.7.108** · 转场 15 → 18 种（故障抖动 / 缩放 · 轻推 / 缩放 · 冲击），特效 15 → 17 种（扫描线 / 光晕）；审计 16/16 PASS，证据图 [docs/v0.7.108.png](docs/v0.7.108.png)。
