# Agent 剪片指南

> 适用引擎 `v0.8.46`。这份文档写给"要动手剪片的东西"看——不管是模型、脚本，还是你自己。
> 完整字段口径在 `docs\AI接口契约草案.md`；本文只讲怎么把活干成。

## 0. 一句话定位

PigHoush Cut 把工程暴露成三层入口，同一套校验逻辑：

| 入口 | 谁用 | 命令 |
|---|---|---|
| HTTP `/v1` | 脚本 / 任意语言的 agent | `python -m app.main --api` |
| MCP stdio | Claude Desktop / Cursor / 支持 MCP 的客户端 | `python -m app.api.mcp` |
| GUI 内挂 | 人坐在软件前面 | 文件 → AI 接口服务… |

**帧是唯一单位。** 所有时间参数都是帧号，不是秒。25fps 的工程里 `t=2s ↔ frame=50`。

## 1. 三十秒接通

### 1.1 起服务

```powershell
# 常规：操作默认工程，随机/固定端口
runtime\editor-python\Scripts\python.exe -m app.main --api

# 指定工程 + 指定端口
runtime\editor-python\Scripts\python.exe -m app.main --api --project projects\存读演示.otio --port 8765

# 局域网可连（必须同时有令牌，否则服务直接拒绝启动）
runtime\editor-python\Scripts\python.exe -m app.main --api --host 0.0.0.0
```

GUI 里开出来的服务是 `live` 模式（跟界面同一份工程，用户能实时看到你改了什么）；命令行 `--api` 是 `file` 模式（独占一个 `.otio` 文件）。`runtime\cache\api.json` 两种模式都会写：

```json
{"port": 8799, "token": "<TOK>", "project": "runtime\\cache\\doc_demo\\demo.otio",
 "pid": 22624, "started": "2026-12-16T00:12:41", "mode": "file",
 "host": "127.0.0.1", "urls": ["http://127.0.0.1:8799"]}
```

拿 `port` 和 `token` 就够了，别猜端口。

### 1.2 令牌从哪来

按优先级：环境变量 `PIGCUT_API_TOKEN` → `config.json` 的 `api_token`（手填才生效，默认空）→ `runtime\cache\api_token.txt`（首次自动生成，落在 runtime 里，不写进受版本管理的 `config.json`）。

请求头统一是 `X-PigCut-Token`。

### 1.3 三条连通性检查

```bash
curl -s http://127.0.0.1:8799/v1/version            # 免令牌
curl -s -H "X-PigCut-Token: $TOK" http://127.0.0.1:8799/v1/state
curl -s -H "X-PigCut-Token: $TOK" http://127.0.0.1:8799/v1/media
```

实测回包：

```json
{"ok":true,"engine":"v0.8.46","api":1,"fps_default":25,
 "features":["rev","ops_diff","if_rev","batch_undo","sse"]}
```

`features` 是能力协商，不是装饰：老客户端看到没有 `batch_undo` 就别调 `/v1/undo`。

## 2. 六步干完一支片

### 第 1 步 · 读工程

```bash
curl -s -H "X-PigCut-Token: $TOK" "http://127.0.0.1:8799/v1/state?limit=50"
```

```json
{"ok":true,"rev":"11d158ff87",
 "project":{"name":"存读演示","path":"demo.otio","fps":25,"canvas":[1920,1080],"duration":215},
 "tracks":[
   {"tag":"T1","kind":"caption","name":"字幕","clips":[{"id":101,"name":"我从后院摘的，新鲜着呢_改","start":20,"dur":80,"end":100,"has_src":false}]},
   {"tag":"V1","kind":"video","name":"主视频","clips":[
     {"id":1,"name":"S12_C01_院景_全景","start":0,"dur":125,"end":125,"src_in":0,"fx":"warm","has_src":true},
     {"id":2,"name":"S12_C02_廊下_中景","start":115,"dur":100,"end":215,"src_in":0,"xfade":"dissolve","has_src":true}]}],
 "counts":{"tracks":5,"clips":4,"scenes":0,"markers":0},"next_cursor":null,"truncated":false}
```

要点：

- 顶层 `rev` 就是工程指纹，第 4 步当 `if_rev` 用。
- 默认摘要；`full=true` 给关键帧 / 特效栈 / 调色全字段。
- 大工程用 `limit` + `cursor` 翻页，看 `truncated`。
- 单片段细读：`GET /v1/clip/{id}`。
- 轨道类型只有五种：`video` / `overlay` / `voice` / `bgm` / `caption`。**片段该进哪条轨是按 kind 匹配的，不是按轨道名匹配。**

### 第 2 步 · 算 ops

十一条 op，见第 3 节速查表。一批最多 200 条，多了分批发。

### 第 3 步 · 干跑（`dry_run`）

```bash
curl -s -X POST -H "X-PigCut-Token: $TOK" -H "Content-Type: application/json" \
  -d '{"ops":[{"op":"split","clip_id":1,"at":60}],"dry_run":true}' \
  http://127.0.0.1:8799/v1/ops
```

```json
{"ok":true,"applied":1,"dry_run":true,"committed":false,
 "rev":"11d158ff87","rev_after":"d0eb3c8845",
 "changes":{
   "added":[{"id":202,"name":"S12_C01_院景_全景","track":"V1","start":60,"dur":65}],
   "removed":[],
   "changed":[{"id":1,"name":"S12_C01_院景_全景","fields":{"dur":"125 60"}}],
   "counts":{"added":1,"removed":0,"changed":1},"truncated":false},
 "clips_created":[{"op_index":0,"clip_id":202,"track":"V1"}],
 "warnings":[],"duration":{"before":215,"after":215},"fps":25}
```

`changes` 就是"我打算动谁"的账：`fields` 里是 `旧值 新值`。**干跑不改任何东西，也不进批次账本。**

> 干跑回的 `rev` 是**改之前**的指纹（可以原样拿去当 `if_rev`），改完的指纹在 `rev_after`。真写时两个都等于新指纹。

### 第 4 步 · 带 `if_rev` 真写

```bash
curl -s -X POST -H "X-PigCut-Token: $TOK" -H "Content-Type: application/json" \
  -d '{"ops":[{"op":"split","clip_id":1,"at":60}],"if_rev":"11d158ff87","request_id":"ep12-cut-1"}' \
  http://127.0.0.1:8799/v1/ops
```

```json
{"ok":true,"applied":1,"dry_run":false,"committed":true,
 "rev":"d0eb3c8845","rev_after":"d0eb3c8845","batch_id":"b1"}
```

- `if_rev` 不匹配 → `409 stale`，**说明工程被别的入口改过了**：重读 state、重算 ops，别硬写。
- `request_id` 是幂等键：网络抖了重发同一 id，服务回上次结果，不会改两遍。
- 默认 `save=true`，落盘前自动留 `.bak.<时间戳>`，最多 5 份。
- 任一条 op 不过 → 整批拒绝、工程一个字节没动。这就是不需要"逐条逆向 undo"的原因。

### 第 5 步 · 出片

```bash
curl -s -i -X POST -H "X-PigCut-Token: $TOK" -H "Content-Type: application/json" \
  -d '{"job":"h264","span":[0,215],"out_dir":"runtime\\exports","name":"agent_guide_demo"}' \
  http://127.0.0.1:8799/v1/render
# HTTP 202
# {"ok": true, "job_id": "j1", "status": "queued"}
```

`job` 只认四档：`h264` / `hevc` / `h264_nvenc` / `hevc_nvenc`（传别的回 422 并给出 `allowed`）。`span` 不给就是全片，`out_dir` 必须在白名单里。

查进度：

```bash
curl -s -H "X-PigCut-Token: $TOK" "http://127.0.0.1:8799/v1/job/j1"
```

```json
{"ok": true, "id": "j1", "kind": "render", "status": "done", "progress": 1.0,
 "out_path": "D:\\PigHoush Tools\\PigHoush Cut\\runtime\\exports\\agent_guide_demo_20261216-004113.mp4",
 "log_tail": "", "started_at": 1797352873.167, "ended_at": 1797352877.078, "elapsed_s": 0.0}
```

- 终态是 `done / failed / cancelled / error`。
- **`elapsed_s` 只有 `running` 时才算**（`ended_at` 一写上去它就回 0.0），跑完想知道多久就自己用 `ended_at - started_at`，上面这支是 3.91 秒（215 帧 1080p，libx264 软编）。
- 成片 3,084,481 字节，`ffprobe` 1920×1080 h264 / 8.60s。这个工程 A1、A2 没有有效片段，所以只有一条视频流，不是接口丢了音轨。

不想轮询就用 SSE（**要在 POST 之后立刻连**，连晚了只剩收尾那一条）：

```bash
curl -N -H "X-PigCut-Token: $TOK" http://127.0.0.1:8799/v1/job/j1/events
```

实测一条完整流（hevc 那支，29 行、13 条 `data:`）：

```
data: {"ok": true, "id": "j2", "kind": "render", "status": "running", "progress": 0.0, "out_path": null, "log_tail": "", "started_at": 1797352889.78, "ended_at": null, "elapsed_s": 0.07}
data: {"ok": true, "id": "j2", ... "progress": 0.07, ... "elapsed_s": 1.57}
data: {"ok": true, "id": "j2", ... "progress": 0.21, ...}
...
data: {"ok": true, "id": "j2", ... "status": "done", "progress": 1.0, "out_path": "...\\agent_guide_demo2_20261216-004140.mp4", ...}

event: end
data: {}
```

进度序列：`running 0.0 → 0.07 → 0.21 → 0.39 → 0.52 → 0.57 → 0.62 → 0.68 → 0.75 → 0.83 → 0.91 → 0.99 → done 1.0`。只推变化、不重复刷，收尾一定有一条 `event: end`。

取消：

```bash
curl -s -X DELETE -H "X-PigCut-Token: $TOK" http://127.0.0.1:8799/v1/job/j3
# {"ok": true, "id": "j3", "status": "cancelled"}
```

取消 = 让 ffmpeg 早退 + 服务端收拾残局（v0.8.47 起）：回包多一个 `cleaned`，是本趟那个半成品被删掉的路径（没生成过文件则是空串）。**`DELETE` 只同步改状态，清理在渲染线程收尾时做** —— 刚发完就查 `/v1/job` 可能看不到 `cleaned`，要等这个键出现、或导出目录里同名文件消失，才算收完。删不掉时（比如文件被别的进程占着）`cleaned` 为空，文件会留 0 字节，仍按老规矩当残留处理。

**HTTP 这一层没有 `wait_s`**，等不了就自己 sleep 再查；想服务端一次等到终态，直接用 MCP 的 `pigcut_job(job_id, wait_s=300)`。

> 渲染吃 CPU/GPU。`h264`/`hevc` 是软件编码，纯 CPU；带 `_nvenc` 的才占显卡。机器上有别的活儿（比如 Tela 出片）时优先用软编，`/v1/analysis` 也把 `allow_gpu` 留在 `0`。

**字幕要准，转写时带 `words=1`**。默认的 `transcript` 只回 `{start, end, text}`；带 `words=1`
每个 segment 多一组 `words: [[起, 止, 词], …]`（3 位小数），回包顶层 `"words": true`
（`/v1/version` 的 `features` 里有 `analysis_words`）。自己排字幕时用词边界切块，
别拿整句时长按字数摊 —— 一键成片的流水线以前就是摊的，语速一不均第二块起就飘
（v0.8.48 已改成走词级，实测同一段偏 21 帧 = 0.84 s）。

### 第 6 步 · 出问题就按批回退

见第 5 节。

## 3. 十一条 op 速查

| op | 必填 | 可选 | 坑 |
|---|---|---|---|
| `insert_media` | `path` | `at` `dur` `src_in` `track` `speed` `ripple` `name` | 素材必须在白名单根目录里；`dur` 超素材长度直接 422；不加 `ripple` 撞了已有片段就报错 |
| `remove_clip` | `clip_id` | `ripple` | 锁定轨拒绝 |
| `trim` | `clip_id` | `start` `end` `dur` `src_in` `ripple` | 改 `start` 会连带改 `src_in`（左边裁掉多少，源入点就进多少）；裁到 0 帧报 422 |
| `move` | `clip_id` | `start` `track` `ripple` | 跨轨会按素材真实类型重新校验；目标位置被占要显式 `ripple` |
| `split` | `clip_id` `at` | — | `at` 必须**严格落在片段内部**，切在两端点报 422 |
| `set_attr` | `clip_id` `attrs` | `lock` | 只能写白名单字段；写错字段名不是静默忽略，是 422 + 给出 `allowed` |
| `set_param` | `clip_id` `path` | `value` 或 `keys`+`ease` | `keys` 是 `[{frame,value}]` 打关键帧；`path` 不在白名单直接拒 |
| `fx` | `clip_id` | `stack` / `add` / `remove` | 认中文名也认代码；认不出报 422，**不会静默当原色** |
| `add_text` | `text` `dur` | `at` `track` `style` | 只能进 `caption` 轨；`style` 只认 `size/color/outline/outline_color/align/bg`（`align` 收 left/center/right，也收 左/中/右）；一条最多 500 字 |
| `transition` | `clip_id` | `kind`（默认 `dissolve`）`dur`（默认 12） | **真叠化**：本段尾部淡出 + 下一段提前入画淡入，两段重叠 `dur` 帧，整条时间线因此缩短。要求本段与同轨下一段**贴齐**；`dur=0` 清转场 |
| `add_track` | `kind` | `tag` `name` | kind 取 `video`/`overlay`/`voice`/`bgm`/`caption`（`adjust` 得在界面加）；不写 `tag` 就按界面规则续号（V3/A3…），画中画轨落在主视频上面 |

**转场别再用 `set_attr` 写 `xfade`**：字段能写进去，但没有"下一段提前入画"这个动作，成片是
淡到黑再淡起（v0.8.53 实测第 99~111 帧，中间几帧两边都不像、整体发暗）。要叠化就走 `transition`。

**参数名不统一，这是最容易写错的地方**：`add_text` 和 `split` 用 `at`；`move` / `trim` 用 `start` / `dur`；`insert_media` 用 `at` + `dur` + `src_in`。

`set_attr` / `set_param` 可写字段（局部）：

- 数值：`speed`(0.1–10)、`brightness`、`contrast`、`saturation`、`temp`、`tint`、`sharp`、`gamma`、`hue`、`hsl_sat`、`hsl_light`、`beauty_smooth`、`beauty_whiten`、`beauty_rosy` 等
- 整数：`x` `y` `fade_in` `fade_out` `xfade_dur`
- 布尔：`muted` `flip_h` `flip_v` `reverse` `freeze` `border_on` `shadow_on` `beauty_face_on`
- 字符串：`name` `note` `lut`；枚举：`blend`、`xfade`；对象：`text` `mask` `crop`

干跑（`dry_run:true`）的 `changes.changed[].fields` 会把这些字段的前后值一并回给你，
包括几何：`scale` / `x` / `y` / `rot` / `opacity` / `flip_h` / `flip_v`
（例：`{"scale":[1.0,0.32],"x":[0,560],"y":[0,200]}`）。
所以「干跑回 `changed: []`」现在能当真 —— 确实一个字段都没变；没动过的字段不会出现在里面。

`text` 样式示例（实测通过）：

```json
{"op":"add_text","text":"新字幕","at":120,"dur":40,
 "style":{"size":48,"color":"#FFFFFF","align":"中"}}
```

## 4. `/v1/ops` 回包怎么读

| 字段 | 意思 |
|---|---|
| `ok` / `applied` | 成功与否 / 应用了几条 |
| `dry_run` / `committed` | 干跑标记 / 是否真落盘 |
| `rev` / `rev_after` | 干跑时 `rev`=改前；真写时都=改后 |
| `changes` | 增删改明细，`fields` 是 `旧值 新值`；超 200 条时 `truncated=true` |
| `clips_created` | 新片段 `[{op_index,clip_id,track}]` |
| `tracks_created` | 新轨道 `[{op_index,tag,kind,name,index}]`（v0.8.53，`add_track` 的回执） |
| `transitions` | 转场回执 `[{op_index,clip_id,track,kind,dur,shift}]`（v0.8.53） |
| `warnings` | 不致命但要知道的（比如 ripple 顺延了几段） |
| `duration` | 改前/改后总时长（帧） |
| `batch_id` | 这一批的账本号，撤销要用 |
| `undo` | 仅 live 模式：是否同时压了 Ctrl+Z 记录 |

## 5. 批次账本与按批撤销

```bash
curl -s -H "X-PigCut-Token: $TOK" http://127.0.0.1:8799/v1/history
# {"ok":true,"count":1,"items":[{...}],"undoable":["b1"],"keep":30}

curl -s -X POST -H "X-PigCut-Token: $TOK" -H "Content-Type: application/json" \
  -d '{"batch_id":"b1"}' http://127.0.0.1:8799/v1/undo
# {"ok":true,"rev":"11d158ff87","batch_id":"b1","dropped":["b1"],"undo":false}
```

- 账本最多留 30 批（`keep`）。
- 撤销语义是「回到这一批之前」，**这一批及其后所有批次一起丢**，被丢的在 `dropped` 里列出来。
- 撤销后 `count` 归零，再拿旧 `batch_id` 来撤会失败——这是故意的，账本不能说谎。
- live 模式下撤销会同时压一条 GUI 的 Ctrl+Z，用户可以自己反悔。

## 6. MCP 接入

客户端配置（Claude Desktop / Cursor 等）：

```json
{
  "mcpServers": {
    "pighoush-cut": {
      "command": "D:\\PigHoush Tools\\PigHoush Cut\\runtime\\editor-python\\Scripts\\python.exe",
      "args": ["-m", "app.api.mcp"],
      "cwd": "D:\\PigHoush Tools\\PigHoush Cut"
    }
  }
}
```

MCP 壳是纯代理，自己不建窗、不抢工程：它读 `runtime\cache\api.json` 找端口和令牌去连已经开着的 `/v1`；`--port` 可以显式指定。`0.0.0.0` / `::` 会被归一成 `127.0.0.1` 再连（通配地址不是可连地址）。

12 个 tool：

| tool | 干什么 |
|---|---|
| `pigcut_version` | 连通性 + 能力协商 |
| `pigcut_state` | 读工程结构（`full` / `limit` / `cursor`） |
| `pigcut_clip` | 读单片段全字段 |
| `pigcut_media` | 列素材库 |
| `pigcut_frame` | 抽一帧给模型看构图（1 次/秒限流，默认内联 PNG） |
| `pigcut_analysis` | transcript / silence / scenes / beats（先等 10s，超时给 job_id） |
| `pigcut_ops` | 唯一写入口（支持 `dry_run` / `if_rev` / `request_id`） |
| `pigcut_history` | 列批次 |
| `pigcut_undo` | 按批撤销 |
| `pigcut_job` | 查/取消/等（`wait_s` 0–600） |
| `pigcut_render` | 出片（异步） |
| `pigcut_pipeline` | 全自动流水线 |

抽帧顺手：`pigcut_frame(t=3.2)` 或 `pigcut_frame(frame=80, inline=false)` 只要路径。

## 7. 全自动流水线

一条命令跑完五段：`build → transcribe → cut → caption → render`。

```json
{
  "name": "第12集粗剪",
  "media": ["D:\\素材\\A.mp4", "D:\\素材\\B.mp4"],
  "project": "projects\\第12集粗剪.otio",
  "fps": 25,
  "canvas": [1920, 1080],
  "dry_run": false,
  "options": {
    "transcript": {"enabled": true, "language": "zh"},
    "cut": {"silence": true, "pad_s": 0.12, "min_s": 0.35, "noise_db": "auto",
            "noise_margin_db": 8, "scenes": false},
    "assembly": {"xfade": {"kind": "dissolve", "dur": 0.4}, "grade": "warm"},
    "caption": {"enabled": true, "max_chars": 16},
    "render": {"enabled": true, "profile": "h264", "out_dir": "runtime\\exports", "name": "第12集粗剪"}
  }
}
```

```powershell
# 命令行直接跑
python -m app.main --pipeline runtime\cache\plan.json
# 或走 MCP：pigcut_pipeline(plan=..., timeout_s=3600)
```

`cut.noise_db` 不写就是 `auto`：按素材底噪自动定静音阈值（`min(底噪+noise_margin_db, 说话电平-6)` 夹在 -50~-18）。这一步不是锦上添花——把口播整体压到 -30 dB 的素材，写死 `-32` 会把整条 11.4 s 判成静音、人声全剪掉；auto 只切停顿（实测 5.18 s，真值 4.9 s）。想复现老行为显式传 `"noise_db": -32`。剪不动的例外：人声与背景信噪比低于约 8 dB（响 BGM）时检不到停顿，宁可整段留。

`assembly` 是 v0.8.50 的拼装层：不同素材**贴齐**的接点自动插交叉溶解（≤0.4s 且 ≤ 相邻片段 20%），首尾自动淡入淡出，`grade` 可选 `neutral/warm/cool` 统一微调。同一素材被静音切出来的接点不插转场——那是同场景连续两拍，溶解反而假；有缝的接点也不插。回包 `stages.assembly` 里有 `xfade` / `xfade_skipped` 可核对。

它起独立子进程，与 `--api` 不抢同一个工程，跑完在报告里给新工程路径、剪前后时长、字幕条数、成片路径。`options.render.enabled=false` 就只出工程不出片。

## 8. 安全边界（别越线）

- **令牌**：除 `/v1/version` 全部要令牌。非回环监听 + 令牌为空 → 服务直接 `forbidden`，不给裸奔的机会。
- **写闸门**：GUI 面板上的「允许 AI 修改工程」落盘在 `config.json.api_allow_write`，关掉后所有写操作 403。用完记得关。
- **路径**：素材必须落在工程根或 `api_extra_roots` 内；导出目录只认 `runtime\exports`、工程根、`api_extra_roots` 三处。
- **删轨**：接口不提供删轨，只能删片段。
- **GPU**：`allow_gpu` 默认 0，别跟正在跑片的进程抢显卡。
- **写盘**：每次落盘前 `.bak.<时间戳>`，最多 5 份，出事能回。

## 9. 错误码与排错

| code | HTTP | 典型原因 | 怎么办 |
|---|---|---|---|
| `bad_token` | 401 | 令牌缺失/不匹配 | 从 `api.json` 或 `api_token.txt` 重新取 |
| `forbidden` | 403 | 写闸门关着 / 非回环无令牌 | 开「允许 AI 修改工程」/ 配令牌 |
| `bad_request` | 400 | 字段类型错、缺必填 | 看 `detail.field` |
| `not_found` | 404 | 片段 id / 轨道 tag / 素材不存在 | 重读 state |
| `busy` | 409 | 已有渲染在跑（单实例） | 等它结束 |
| `stale` | 409 | `if_rev` 过期 | 重读 state、重算、再写 |
| `validation_failed` | 422 | 轨道类型不符、区间重叠、轨已锁 | 看 `detail.conflict_ids` |
| `out_of_range` | 422 | 帧号越界、数值超范围 | 看 `detail.min/max` |
| `unsupported` | 422 | 字段/特效/参数不在白名单 | 看 `detail.allowed` |
| `rate_limited` | 429 | 抽帧超过 1 次/秒 | 看 `retry_after` |
| `render_failed` | 500 | 编码器/素材坏了 | 看 `detail.log_tail` |
| `timeout` | 504 | 分析或渲染超时 | 改用 job 轮询 |

校验失败的真实回包长这样（字段名对得上，可以直接程序化处理）：

```json
{"ok": false, "error": {"code": "validation_failed",
 "message": "T1 在 30~130 已有文字，会压在一起",
 "detail": {"field": "at", "value": 30, "conflict_ids": [101],
            "op_index": 0, "op": "add_text"}}}
```

## 10. 已知限制

- 接口没有删轨、没有改工程级 fps / 画布（那是有副作用的操作，留给 GUI）。
- `pigcut_frame` 限流 1 次/秒，批量看画面要自己排队。
- 拼装层只做结构（转场 / 淡变 / 统一微调）：没有 BGM 配乐、不按景别挑转场、不逐镜头调色。
- 流水线的剪切策略只有静音切和场景切两种，不做语义理解；静音阈值默认自适应，但人声与背景信噪比低于约 8 dB 时剪不动（会整段保留）。
- 转写只能用本地 whisper（`runtime\models\whisper\medium`），不联网。
- 批次账本只记内存，服务重启后历史清零（工程文件本身不受影响）。

---

**改动记录**：v0.8.46 新增本文；2026-12-16 v0.8.48 补 `words=1` 与字幕切块口径（§2 第 5 步后）；2026-12-16 v0.8.47 取消会清半成品（§5 取消段）；2026-12-16 v0.8.50 加拼装层（§7 参数、§10 限制）；2026-12-16 v0.8.49 静音阈值改自适应（§7 参数、§10 限制）；2026-12-16 补第 5 步的实测样例（`POST /v1/render` 真出片、job 轮询、SSE 完整进度序列、DELETE 取消）。文中所有回包都是在 `runtime\cache\doc_demo\demo.otio`（`projects\存读演示.otio` 的副本）上起 `--api --port 8799` 实跑抓的。