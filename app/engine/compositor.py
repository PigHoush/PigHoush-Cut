"""时间轴合成预览引擎（U4）

把整条时间轴（V1 主视频 + V2 画中画 + T1 字幕，可选 A1/A2 混音）压成一条
1920×1080 / 25fps 的代理片 `runtime/cache/preview_<sig>.mp4`，交给 mpv 播放。
参数一旦变化 sig 就变，缓存自动失效、下次播前重渲。

过滤器图要点（已在 tools/_probe_comp.py 实证）：
- `-f lavfi color=black` 作底，逐片 `rawvideo → scale → rotate → alpha` 后
  `setpts=PTS-STARTPTS+start/TB` 抬到自己的入点；
- 叠层用 `overlay=...:eof_action=pass:repeatlast=0`，片子结束了就露出下层，不会留残帧；
- 字幕（T1）在叠完之后用 `ass=filename=...` 烧上去（libass，见 subtitles.py）。
"""
from __future__ import annotations

import contextvars
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
from pathlib import Path

from PySide6.QtCore import QObject, QProcess, Signal

from ..proc import popen as _popen, run as _run   # 无控制台黑窗

from . import hsl7 as hsl7tool
from . import wheels as wheelstool
from . import curves as curvestool
from . import huesat as huesattool
from . import gradechain as gradetool
from . import polymask as polytool
from . import textmask as texttool
from . import proxy as proxy_mod
from . import subtitles
from . import wordanim as _wan
from . import bodywarp as _bw
from . import beautyface as _bf
from ..model.project import (BLEND_MODES, SPEED_BLOCKS, SPEED_MIN, PITCH_MIN,
                             PITCH_MAX, denoise_params, XFADE_BLACK,
                             XFADE_DISSOLVE, XFADE_FLASH, XFADE_PUSH, XFADE_WIPE,
                             XFADE_SHAPE, XFADE_ZOOM, XFADE_GLITCHY,
                             bg_fill_of, canvas_of, chroma_of)
from ..roots import ROOT  # noqa: E402  —— 打包后根目录由 exe 位置决定

CANVAS_W, CANVAS_H, FPS = 1920, 1080, 25
# v0.7.42 单帧图（贴纸 / 图形 / PNG 静图）：输入走 -loop 1，且不做代理转码
STILL_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}
# v0.7.26：工程帧率按 project.fps 解释；contextvar 保证预览/导出并发时各算各的
_RENDER_FPS = contextvars.ContextVar("pigcut_render_fps", default=FPS)


def _fps() -> int:
    return int(_RENDER_FPS.get() or FPS)


def _set_project_fps(project) -> int:
    v = int(getattr(project, "fps", FPS) or FPS)
    _RENDER_FPS.set(v)
    return v

# 缓存键必须含引擎版本：滤镜链改了但模型字段没变时，若签名不含版本，
# 会直接命中旧代理片 —— 实测加黑场转场后预览仍是旧的双段叠化画面。
ENGINE_TAG = "v0.8.60"  # v0.8.60 内置更新接入统一协议清单（update.json 优先 + SHA256/大小校验） 只换运行时基座（解释器内移），画面行为不变；本版把 ENGINE_TAG 跟上 tag，更新包校验才对得上。  # v0.8.56 性能两步：①多机位宫格改常驻解码——原来每跟随一帧、每格起一个 ffmpeg 抓一帧（3 路并发，一次跳转 3 个进程冷启动），现在每机位一条常驻管道（-vf scale=320:H,fps=15 -f rawvideo pipe:1）按帧读，跳转只 kill 重开一次；任一路失败自动整体退回逐帧抓图，不留半黑；关窗先停定时器再收流，防孤儿 ffmpeg。②防抖吃代理——vidstab 的位移矩阵以被分析那张画面的像素为单位，只缩 detect 会让矩阵对不上、画面系统性漂移，所以 detect 与 transform 一起按 `stab_max_height`（默认 1440，夹到 ≥240，0=不限）缩到工作尺寸，区域框同比缩；缓存键把 `h{max_height}` 拼进签名，免得 4K 旧缓存被当 720 结果用。实测 4K 6s 按 720 做防抖 3.8s、成片 1280×720。③assembly 默认值定稿（数值沿用 v0.8.50 口径，不动）并在 `/v1/version` 的 `pipeline_defaults` 里给 agent 读，features 增 `assembly_defaults`；回包深拷贝，改它不污染常量。新增 tools/_test_v0856_proxy.py 31 项。  # v0.8.55 给 agent 补两条剪片缺口：`switch_angle`（多机位切机位，复用 SetMulticamAngle，只换 src/src_in、位置时长不动）与 `speed_curve`（曲线变速，pts/pos 或预设名，复用 SetSpeed；变速不改 dur，超素材长度只回 warning）；`/v1/state` 与干跑 diff 同步带上 mc_active / speed_pts / speed_pos。v0.8.54 修 MCP `pigcut_pipeline` 在 UTF-8 环境下的必崩：子进程 `text=True` 没给 encoding，Windows 按 GBK 解码，而自家 python 子进程那边 PYTHONIOENCODING 已是 utf-8、报告 JSON 里带中文，于是 UnicodeDecodeError 把 stdout 变成 None，流水线一律判失败（父环境只要设了 PYTHONIOENCODING=utf-8 就必现，MCP 客户端基本都设）。现在两个调用点都显式 encoding="utf-8", errors="replace"。v0.8.53 补 agent 剪片的两条真缺口：①`transition` op —— 以前 agent 只能 `set_attr` 写 `xfade` 字段，没有「下一段提前入画」这一步，成片是淡到黑再淡起（纯色素材实测第 99~111 帧中间发暗、两边都不像），现在复用界面的 `plan_transition()`，两段真重叠 dur 帧，`dur=0` 清转场；③顺带发现并修掉溶解转场一直存在的「发闷」：老段也在做 alpha 淡出，叠下来是 B*t + A*(1-t)^2 + 底*(t-t^2)，中点亮度掉 25%（纯红接纯蓝原为 RGB(64,0,126)，现在是 (125,0,126)；两支同图案素材中点均值 93 vs 两端 124）—— 改成只让新段 alpha 渐入、老段保持不透明，界面上的交叉溶解一起受益；②`add_track` op —— 复用 `make_track()`/`insert_index()`，能加 video/overlay/voice/bgm/caption 轨（画中画轨落在主视频上面），叠轨不再必须靠界面。顺带三处口径：`_DIFF_FIELDS` 纳入 `xfade`/`xfade_dur`/`fade_in`/`fade_out`（以前这类改动干跑回 changes 全 0，agent 等于看不见）、state 的片段摘要补 `xfade_dur`、MCP 说明书写明「要叠化用 transition，别用 set_attr 写 xfade」；④`add_text` 的 `align` 新增中文别名归一（左/中/右 → left/center/right，渲染端只认英文，以前写「左」静默居中）。  # v0.8.52 修一键更新等不到主程序退出：覆盖脚本原来用 `tasklist` 找 `python.exe`，可这台机器上常年挂着别的 python 工具（Tela / Fly 各带自己的解释器），于是每次都命中、等满 60 秒、然后报「主程序没退出，已放弃」——一键更新看着有、其实永远走不通。改成独立 .ps1 按进程命令行认人：只认 `-m app.main` / `app\\main.py`，或者解释器落在本工程 `runtime\\editor-python` 下，别的 python 工具一律不算。教训是「按进程名判断」在这种一台机器跑好几个自家工具的环境里根本不能用，得看命令行。 v0.8.51 检查更新：以前换版只能去 GitHub 自己找包、手动覆盖，用户根本不知道手上是哪一版、有没有新版。文件菜单和「关于」里加「检查更新…」：读仓库根 version.json（拿不到再退 API），查到新版就显示版本号/日期/更新说明，点「立即更新并重启」走完下载 → 解包 → 生成覆盖脚本 → 关程序 → 重启。只替换 app/assets/tools 与几个说明文件，`runtime\`（模型、自带 Python、mpv）、`projects\`、`exports\`、`config.json` 一律不碰，被替换的目录先备份到 `backups\update_<时间戳>\`；覆盖用 xcopy 不用 /MIR（绝不删用户文件）；解包校验 `ENGINE_TAG` 与清单一致，zip 只接受 GitHub 那几个域名（本机回环额外允许 http，给离线包用）。命令行 `--check-update` 打一行 JSON 给脚本/Agent。踩到的三处：GitHub 匿名 API 配额常年被打满（所以清单走 raw、API 只做兜底）；tag 源码包多一层顶层目录（解包要剥）；清单里的 zip 地址必须白名单，否则一份被改过的清单就能把它变成下载器。 v0.8.50 拼装层：一键成片以前是「按导入顺序铺 V1/A1 + 硬切」，剪得对不对是前面几段的事，像不像一支片子是这一段的事。新增 pipeline `assembly` 阶段：不同素材贴齐的接点插 dissolve（同一素材被静音切出来的接点不插——同场景两拍溶解等于画面糊一下；有缝的接点也不插，那种要黑场），时长三重夹（设定 0.4s、相邻片段各 20%、不足 2 帧就跳过）；首尾 fade_in/fade_out（0.5s/0.6s，不超过片段 1/3）；`grade` 四档预设（neutral/warm/cool 只动 ±6 色温与 1.03~1.06 饱和度，目标是「不像拼的」不是「上滤镜」）；A1 首尾淡变防爆音。顺手补了 `set_attr` 写 `xfade_dur` 报 unsupported 的老洞（它只在 `_INT_FIELDS`、不在 `_NUM`，老判断直接落到 unsupported）。 v0.8.49 静音阈值自适应：`silencedetect` 的 -32 dB 以前是写死的，小音量录音（实测整体 -30 dB）会被判定「整条 11.41 s 全是静音」、一刀把人声剪光，响 BGM 又检不到停顿。现在先量素材：0.1 s 一窗取 RMS+Peak，2-means 分说话/非说话窗，低簇的**峰值中位数**当底噪（`silencedetect` 判的是窗内峰不是均值——实测底噪 RMS -48.6 dB 的素材用 -39 dB 只检到 0.5 s、-32 dB 却检满 4.8 s），阈值 = min(底噪+margin 8, 说话RMS-guard 6)，夹 [-50, -18]；`/v1/analysis` 的 `noise_db` 认 `auto`，回 `floor_db/speech_db/margin/windows`；流水线 `cut.noise_db` 默认 auto。同一素材实测：轻录音 11.41 s → 5.18 s（真值 4.9），原始口播 4.81 → 4.70，垫底噪素材与固定阈值同量级，SNR 7 dB 的响 BGM 老实不剪。 v0.8.48 字幕改词级对齐：whisper 的 word_timestamps 以前白算 —— `/v1/analysis` 的 transcript 只回 start/end/text，pipeline 拿不到词表，只能把整句按字数均分时间，语速一不均第二块起就错位（真实缓存里最长偏 21 帧 = 0.84 s）。现在 `words=1` 才回词级时间（默认不回，省体积），pipeline 字幕段按词边界切块，没词表 / 词表对不上正文时逐帧回退老算法。 上一条：v0.8.47 v0.8.47 取消出片不再留半成品：`DELETE /v1/job/{id}` 原来只改状态 + kill ffmpeg，实测会在导出目录留一个 0 字节同名 mp4（agent 容易当成品往下传）；新增 server._drop_cancelled()，渲染线程收尾时按 job 记下的 `_out_path` 反向清理——只删本趟自己写的那个文件（路径来自 Exporter.target() 的「工程名_时间戳」命名、必须在导出白名单 _inside_export 内、mtime 不早于本趟 started_at 2 秒才算本趟产物），Windows 上 ffmpeg 刚被 kill 时句柄可能还占着，PermissionError 每 0.2 秒重试最多 3 秒，删不掉就回空串不抛；job 回包新增 `cleaned`（删掉的路径，没删则空），`_out_path` 仍按下划线私有键过滤不外泄；另补两处取消竞态：排队时就被 DELETE 的 job 不再起 ffmpeg（原来会把状态顶回 running 照渲一趟），起 ffmpeg 前再查一次状态，赶在这一瞬取消的也不开进程。新增 tools\_test_api_cancel.py 16 项（真渲 640×360 跑到一半取消 → 文件消失 + cleaned 回该路径 + 回包无下划线键；排队取消 2.5 秒后仍 cancelled 且不产文件；正常跑完不误删且不带 cleaned；静态断言清理前过白名单与 mtime）。  # v0.8.46 v0.8.46 接入范围 + 写权限持久化 + 弹窗胶囊：①面板加「访问范围」下拉（仅本机 127.0.0.1 / 局域网 0.0.0.0），`--api --host`、config.json 的 api_host、面板三处同源；api.json 增 host 与 urls（回环排第一，局域网 IP 追加在后），非回环监听且令牌为空直接 forbidden —— 不允许裸奔；②「允许 AI 修改工程」闸门落盘 config.api_allow_write，重启后仍记得，新建 ApiService 即继承；③config 增 set()/flag()（只动指定键，坏文件先改名 .json.bad 再重建，写完 reload）；④真凶：弹窗是独立顶层窗口、不吃 MainWindow 上那份 QSS，导出与 AI 接口面板的按钮一直是系统方角（QSS 里写的 radius 16 又大于当时 23px 高度的半高，被 Qt 整条丢弃）；改成把 QSS 挂到 QApplication，两套主题各补一段 QDialog 胶囊（按钮 28 高 / 圆角 14，输入框与下拉 26 / 13，数字框隐藏上下按钮），切主题时主窗与 QApplication 两处一起换；⑤下拉箭头在 Qt6 里用 border 三角画出来是实心小方块（检查器、导出、面板全中招），改用 assets\arrow_down_dark.png / arrow_down_light.png（10×6）走 pigcut: 路径；⑥用例：新增 tools\_test_api_net.py 21 项（真起指定 host、从局域网 IP 真连进来、对外+空令牌拒绝、通配不拿去连、config.set 只动指定键、跑完复原 config.json），tools\_test_api_live.py 39→46（闸门与访问范围真写盘、新服务继承只读、面板下拉切换真落 config），tools\_test_capsule_radius.py 补弹窗段（面板按钮/下拉、导出按钮盒，深/浅各跑一遍）。  # v0.8.45 批次账本 + 按批撤销 + 进度流：每次真写记一条 batch（id/at/ops/rev 前后/changes/duration），留最近 30 批、每批带一份「改之前」的整工程快照，`/v1/undo {batch_id}` 把工程盖回那批之前并把后面批次一起 dropped（内挂模式回 GUI 线程 restore_from_snapshot，同时压一条 Ctrl+Z 记录可反悔）；`/v1/history` 列账本（新的在前，undoable 给可撤 id）；`GET /v1/job/{id}/events` 是 SSE 进度流（0.3s 采样，只推变化，终态发 event: end，最长 1800s）；`job()` 剥掉下划线私有键（渲染中 _exporter 是实例，不剥 json.dumps 会 500）；MCP 增 pigcut_history / pigcut_undo，pigcut_job 支持 wait_s 直接等到终态。；v0.8.44 Agent 接入三件：①工程指纹 schema.project_rev()（blake2s 对内容投影取 10 位十六进制：轨道顺序与 hidden/muted/locked、每片段 asdict 全字段、fps/画布/入出点/主音量/seq_index/每个序列内容；不含 path 与时间戳，同内容连算两次稳定），/v1/state 顶层回 rev；POST /v1/ops 新增 if_rev，在写锁内与当前指纹比对，不一致回 409 stale（HTTP_OF 新增 stale:409，detail 带 if_rev 与当前 rev）且工程零改动；干跑回包的 rev 是"现在这份"的指纹（可直接当 if_rev），下一版指纹单列 rev_after —— 首版干跑也回 rev_after，agent 拿它当 if_rev 会立刻撞自己的 409，用例抓出来后改口径；/v1/version 增 features=[rev,ops_diff,if_rev]，客户端不必靠文档猜能力。②干跑改动明细 ops.diff_clips(before, after)：按片段 id 回 added/removed/changed（changed 带字段前后值），只比 10 个可见字段（tag/start/dur/src_in/name/src/speed/muted/fx/text），关键帧与调色不进 diff（原 op 已写清），单类上限 200 并给 truncated —— 以前干跑只回 applied:N，AI 等于蒙眼写盘。③MCP initialize 下发 instructions（mcp.py INSTRUCTIONS）：单位是帧、track 填 kind、推荐流程（version→state 记 rev→frame/analysis→ops dry_run 看 changes→ops 带 if_rev→render→job 轮询）与六条硬规矩（事务/200 条/禁删轨/导出白名单/抽帧 1 次每秒/分析默认 CPU），SERVER_INFO 1.0→1.1，pigcut_ops 声明并透传 if_rev。用例 tools\_test_api_agent.py 47 项全绿（rev 稳定性与敏感性、干跑与真写 changes 一致、旧 rev 409 且片段数不变、干跑不落盘、MCP 说明书关键词与端到端 stale），旧 _test_api_v1/v2/live/mcp 全 exit=0（mcp 35/35）。踩到 add_text 与 split 的位置字段是 at 不是 start/frame（用例首跑被 422 拦），已对齐。  # v0.8.43 GUI 内挂接口服务 + AI 批量撤销：新增 app\ui\api_panel.py（文件菜单「AI 接口服务…（MCP / HTTP）」），在 GUI 里起服务并 attach_live()，接口读写的就是屏幕上这份 Project —— 不是另外 load 一份文件，state 里的片段数、帧号跟时间轴逐位一致（api.json 增 mode=live/file）。工程归 GUI 线程所有，所以 ApiBridge 用 BlockingQueuedConnection 把每个 HTTP 调用送回 GUI 线程执行再取结果（HTTP 线程同步等，语义等同普通函数；已在 GUI 线程时直调，避免自锁）；渲染/抽帧/分析改用 GUI 线程抓的 deepcopy 快照，后台线程不碰用户正在编辑的那棵树。每批 ops 跑完压一条 RestoreProject（app\model\commands.py 新增 snap_project/restore_project：scalars/sequences/seq_index/mark_in/out/markers/scenes 整份快照，restore 用 tracks[:]=… 与 s.tracks=project.tracks 保住列表与对象身份），Ctrl+Z 一次整批回退；选「整工程快照」而不是逐条逆命令，因为 ops 会互相牵连（ripple 顶开、静音重排），逐条造反命令既啰嗦又易漏。内挂模式不落盘（save() 直接 return，res.saved=false），只标脏，落盘仍归用户 Ctrl+S，避免把用户没保存的版本悄悄覆盖。面板含端口（0=随机）、令牌（掩码/显示/复制/重新生成，写 runtime\cache\api_token.txt 并自动重启服务）、「允许 AI 修改工程」闸门与 MCP / curl 示例；闸门关掉后非 dry 的 ops 一律 403 forbidden（HTTP_OF 新增 forbidden:403）。ApiServer.__init__ 支持 project_path=None + live=，serve(api=) 接外部实例；换工程后 _api_after_project_load() 自动重挂，接口不会还读上一份。新增 tools\_test_api_live.py 28 项（真 MainWindow + 真 HTTP：接口与界面同一份工程、add_text 真进界面、saved=false、Ctrl+Z 整批撤/重做、两批互不牵连、dry_run 不动不压栈、403 闸门、快照隔离、内挂抽帧出图、换工程重挂、面板状态与令牌）  # v0.8.42 全自动流水线（无界面）：新增 app\api\pipeline.py + `--pipeline plan.json` + 第 10 个 MCP tool `pigcut_pipeline`，一条命令把素材变成成片（build → transcribe → cut → caption → render）。五段：顺序铺 V1/A1 并生成素材库；逐素材调 /v1/analysis 的 transcript；按静音段取补做 ripple 删除（每条轨先删原片段、再按新位置重插，源内向按偏移重算）；字幕按标点切句、按字数均分时间、prev_end 防重叠、min_frames 兜底，再按「旧时间轴→新时间轴」映射，跨切点自动断成多段；Exporter + QEventLoop 阻塞出片。全程无界面，但所有写入仍走 ops.apply_ops 的事务语义（apply_ops 新增 max_ops 形参，流水线一次写几百条不受默认 200 上限拦）。踩到一个阶段 1 就带进来的真 bug：ops 建片段把 clip.track 写成轨道标签（V1/A1/T1），而模型与引擎约定的值是轨道 kind（video/voice/caption/overlay）；compositor._mix_clips 用 `c.track in AUDIO_KINDS` 筛音频，标签永远匹配不上，所以首跑成片只有画面没有音轨（ffprobe 只有一条 video 流）——insert_media / move / add_text 三处全改成写 track.kind，op 入参仍收 V1/A1/T1 这类标签，改完成片 aac 立体声、时长与画面一致。新增 tools\_test_pipeline.py 44 项（纯函数 / track 口径 / 事务 / 端到端 3 条不同长度素材真转写真出片，查帧数、音轨、字幕白字像素），tools\_test_mcp.py 补 pipeline 段并同步到 10 个 tool（34 项）。  # v0.8.41 MCP 壳（无界面）：新增 app\api\mcp.py，把 /v1/* 包成 9 个 MCP tool（pigcut_version / state / clip / media / frame / analysis / ops / job / render）走 stdio 换行分隔 JSON-RPC，身份是纯代理——连已在跑的 --api，不建窗、不抢 GUI；--mcp 入口在 main.py 里与 --api 同级。端口与令牌按 env PIGCUT_API_PORT/TOKEN → runtime\cache\api.json 解析，连不上就回一句「先起 --api」的自解释错误而不是崩。踩到四处：①读接口不看 HTTP 码，404 被当成功文本吞掉（改成非 200 一律 isError）；②pigcut_frame 的 inline 分支重发了第二次 /v1/frame，正撞 1 次/秒限流被 429 挡掉（改成直接读落盘那张）；③分析参数被二次百分号编码成 D%3A%5C…（URL quote 的 safe 补 %）；④写操作用例原来拿工程总时长当判据，而总长由最长段决定、trim 非末段不变（改看这一段自己的 dur）。tools\_test_mcp.py 31 项全绿（真起 serve + 真起 python -m app.api.mcp 子进程，含 image content、202 job、-32601/-32602/-32700、服务不在）。  # v0.8.40 AI 接口阶段 2（无界面）：新增 app\api\analysis.py + `/v1/frame` / `/v1/analysis` 两条只读接口。抽帧走 render_still_sync(proxy=True)，只出 png，t/frame 二选一（按工程 fps 换算），w 夹 64–3840 按画布比例取偶，1 次/秒限流（第二次 429 rate_limited 带 detail.retry_after，失败的那次不计时）；踩到忘了先 mkdir 帧目录 → ffmpeg 写不进去、render_still_sync 只回 False，接口只能报「这一帧没渲出来」，补 mkdir 后出真 PNG。分析四条链：transcript 落 transcribe（新增 device 形参透传 _load，接口默认 cpu，allow_gpu=1 才 CUDA，本机 GPU 归生成式任务）+ extract_wav 按「路径+mtime_ns+大小」sha1 前 12 位缓存 16k 单声道；silence 落 detect_silence；scenes 落 detect_scenes（只扫 V1）；beats 落 onset.analyze 并按 fps 换算帧；服务端起 worker 后最多等 10s，跑完 200 直接给结果，超时 202 + job_id 继续跑（不重来），DELETE /v1/job 走 _flag[stop] 让 worker 早退；src 只开工程目录 + api_extra_roots（否则 422）；_send 对 image/png 不再拼 charset；HTTP_OF 补 rate_limited:429；新增 tools\_test_api_v2.py 41 项  # v0.8.39 AI 接口阶段 1（无界面）：新增 app\api（schema/ops/server）+ `--api` / `--run-plan`，接口层不 import 任何 app\ui；同版顺手修 AiRunner 的「finished 已发、任务还没出队」竞态（先 pop 再发信号，is_running 与信号严格同序）；帧是唯一单位，ops 先在 deepcopy 副本上逐条校验、任一条不过整批拒绝且工程零改动（失败路径不存在半成品，也就不需要逆向 undo），dry_run 同样真跑一遍只是不盖回原工程；先落 8 条 op（insert_media / remove_clip / trim / move / split / set_attr / set_param 含关键帧 / fx），上下界与检查器同源（KF_PROPS），特效名认代码也认中文；路径只开工程目录 + api_extra_roots，端口 / token / 额外目录只写 config.json（PIGCUT_API_PORT/TOKEN/ROOTS 覆盖），token 首次自动生成写回；写盘前必落 .bak.<ts> 留 5 份；出片透传 Exporter.start，job 轮询 + DELETE 取消，渲染在独立线程自带 QEventLoop；新增 tools\_test_otio_roundtrip.py（23 项，含二次保存字节稳定）与 tools\_test_api_v1.py（70 项，含事务回滚 / 幂等 / 401 / 404 / 422 / 真出 3 帧）  # v0.8.38 胶囊圆角真凶 + 跑批退出兜底：①右栏「添加 / 移除末项」这批小按钮一直是方角，不是配色问题也不是骨架问题——Qt 遇到 border-radius 大于控件半高会整条丢弃且不报错，GhostBtn 写 16px、实际高 26~28（半高 13~14），所以改了几轮 QSS 都没生效；改成 12px（24~28 高度内都成立），颜色小方块 5→12、色相/曲线/通道色块 6→12、右栏组合框与输入框 8→12，跟页签同一套胶囊口径；②视口刷新按钮原来是 26×22，22 高时 12px 也超半高会被丢，统一到 26×24 跟其它小按钮同高；③新增 tools\_test_capsule_radius.py 量真实像素（抓外层卡片图，在按钮矩形上沿扫第一个非底色像素，方角=0），三种典型控件各取实例，进全量用例防复发；④_smoke_sound 偶发 75s 不退，压测 6 次抓到真栈在 app\ui\sound_library.py 的 QMediaPlayer.stop()（不是 os._exit，先前按 ExitProcess 卸载猜的结论被推翻；那层 TerminateProcess 兜底保留，实测确能让卡死进程照样带着返回码退场）——Windows 上 QtMultimedia 走 WMF，stop()/setSource() 偶尔阻塞几十秒且期间 faulthandler 打不出栈，放在 GUI 线程就是整界面钉死；改成播放器搬进独立 QThread 的 _PreviewWorker（moveToThread + QMetaObject.invokeMethod 队列调用），面板只发请求、记 _last_src，不再持 QMediaPlayer，实测连跑 6 次 3.9~4.1s 全部 exit=0；⑤跑批汇总不再藏超时：第一次超时、第二次通过原来只写 exit=0 加一个大秒数，看着像「本来就慢」，现在同行标「超时x1 重试通过」。  # v0.8.37 结构验收三修 + 两处自己揪出来的：①素材卡名称行取 item.tag（导入时被 probe 填成「宽×高」），文件名永远轮不到 → 改成 name 优先、分辨率留在 tooltip；②浅色主题片段名药丸是写死的半透明黑，黑底白字糊在浅色胶片上 → 走 palette 映射（浅色变半透明白 + 深字）；③七颗页签没有 :disabled 规则，QSS 的 color 压掉 Qt 默认置灰，可点/不可点长一样 → 两份 QSS 各补一条（深 #4A5261 / 浅 #B9C2CE），并给 _switch_page 加护栏、四页补「这页什么时候能用」的 tooltip；④药丸画在 r.y()+3、字按整行 46px 垂直居中，中线差 11px，药丸顶在上沿等于没垫底 → 药丸跟着文字段一起居中；⑤音频轨片段名 ty=r.y()、th=15，字顶端压在圆角裁切上被削掉一截、还和 0dB 音量线糊在一起 → 下移 3px 并同样垫药丸；⑥多选花字/贴纸时「文字」页签被置灰：refresh() 多选分支先 clear()（clear 末尾就 _sync_pages），那时批量卡还没点亮，页被判空页置灰；随后 _sync_batch_ui 点亮卡片却没再同步页签——以前外层页签照样能点所以没暴露，v0.8.37 给 _switch_page 加护栏后变成真进不去，补一次 _sync_pages。  # v0.8.36 右栏数值被切：QScrollArea 的最小宽不含竖向滚动条占位，内容按 300 排、视口只剩 278，「0 px」只剩「0 p」、「00:00:05:00」只剩「00:00:05:(」；两处一起补——Card 右内边距 14→24 把数值挪进可视区，insp_scroll 最小宽补 16px 让视口够放。v0.8.35 收尾三件：时间线片段圆角 6 px + 外层 QPainterPath 裁切（胶片缩略图原来不认圆角，一铺素材四角就被涂方）+ 1 px 内描边，删掉选中态左右 3 px 实心竖条（旧拖拽把手遗留，把圆角盖成直角）；素材卡改自适应栅格（按可用宽算列数，卡宽夹 96–150，实测默认 288 宽面板出 2 列 115 px，原来固定 3 列 84 px 是被挤/裁）；浅色时间线三张色表并进 palette（原 _c/_c4 按 pal.THEME 分支、track 色表只有深色一套）。v0.8.34 顶栏右侧四件统一 32 px 高：原「代理」是 QLabel、垂直策略可拉伸，被 QHBoxLayout 拉满成 52 px（顶栏多高它多高），比旁边三个按钮大一圈——QSS 只写了 min-height 没封顶，光改样式治不住；现在代码里对代理/任务/文件/导出四个控件 setFixedHeight(32)+垂直策略改 Fixed，QSS 里四条规则的 min-height 全删（控件 32 + border 1px 会额外撑成 34，尺寸只留一个权威来源）；顺带把代理的描边从 #333A45 收到 #262B33、「任务」字号 11→12 与「文件」对齐，四个胶囊同高同圆角同描边；实测几何 52/28/34/32 → 32/32/32/32，正中心色块上沿 11、下沿 40 全对齐；  # v0.8.33 界面视觉重做（前两批）：三栏和时间轴各包一张 12px 圆角卡片（页边 12、栏间 12 透明空隙，把手照旧可拖），播放条独立成条，时间线工具行左右分组、帧率/吸附状态与时间码挪进状态栏，导入区换成 150px 虚线大卡（大加号 + 两行说明），右栏分组标题 11→13px 加粗、参数行高 26→32px，轨道头 100→124 且标签改胶囊，轨道配色改为按主题取色（浅色下不再浮出一排深色方块），浅色时间轴网格 #D6E7F4→#F0F4FA；记两条硬伤：胶囊内边距一加宽就把定宽控件（导入顺序 84 / 适应 44 / 七个标签页 280）挤到裁字，内边距收到 8/10 才正常；浅色主题的轨道色和网格色走的是 timeline.py 里两张硬编码映射表，不进 QSS 也不进 palette token，换肤要改两处，这次只改值没并机制；  # v0.8.32 右栏页签从两排八颗变一排七颗：原来「属性/调色/音频/AI」四个一级页签，点进「属性」里还有「基础/文字/效果/智能」一排二级页签，两排同款紧挨着像八个平级按钮，还白吃 43 px 高度；现在属性面板那四页直接提到第一层，七颗并排（基础/文字/效果/智能/调色/音频/AI），窄到 280 px 也摆得下（按钮左右内边距收到 4 px）；顺带删掉「变换」卡里和 X/Y 滑块重复的「位置 0 X / 0 Y」行 —— 基础页 1680×1010 下滚动余量 63 → 0，一屏放完；引擎「属性」容器内层页签条整条隐藏，置灰状态改由 pagesEnabledChanged 回报给顶上按钮；  # v0.8.31 属性面板「基础」页一屏放得下：页栈原来按最高那页撑高（效果页 6 张卡 1200 多），站在基础页也能往下滚一大片空白；改成只按当前页算高度、换页时把高度钉成当前页实际高度、内容变高自动重钉（不截断）；基础页四张卡改三张——起止/入出点排成两列网格，变速并进「时间轴 · 变速」卡（原来变速挂在「声音」卡里，概念上就不对），声音卡只留音量 + BGM 闪避；1680×1010 小窗下基础页滚动余量 679 → 63，2560×1400 下 0；  # v0.8.30 打开工程 / 空轨插入第一段后时间轴自动适应窗口：原来固定 8px/s，5 秒素材只占左边一小截、右边半屏空白，看着像没插进去；zoom_fit 在布局没算完（canvas_w<=24）时改为不动，不再把缩放打回最小；属性面板内层页签（基础/文字/效果/智能）加二级底槽，和顶上「属性/调色/音频/AI」那排一级页签分开层级；Inspector 最小宽 300，右栏拖到 300 时不再被压掉 2px；  # v0.8.29 区域防抖框重新生效：stab.probe_size 调的子进程入口和同文件里记进度的 `_run(cmd,total_s,lo,hi)` 重名，模块级定义把 proc.run 顶掉了，每次都 TypeError 被 except 吞成 (0,0,0) → region_px 恒 None，用户在预览里拖的防抖框被静默丢掉、整段按全画面稳像；子进程入口改名 _proc_run 并用 tool() 定位 ffprobe；v0.8.28 预览低分辨率时片段 x/y 同比缩放（画中画不再偏右下，所见即所得）；v0.8.27 停着改参数不再自己放片：合成模式下暂停在某帧改字幕/调色，边渲边播渲好第一段原来无条件 play()，播放头会一路跑到片尾；现在只有「本来就在播」或「还没进合成模式（插入素材）」才自动开播，其余渲好停在原帧、状态写「预览已更新」；v0.8.26 F1 / Ctrl+K 全局搜索：输功能名直接跳过去执行，命令从现有菜单现收（不另维护清单），灰色项不出现；快捷键一览让位到 Shift+F1；v0.8.25 数字可直接改：检查器的参数值（缩放/旋转/亮度/蒙版/裁剪/dB…）左右或上下拖就能改，Shift 大步 Alt 微调，双击能敲 +5 / *2 / 1920/2 这类算式；对话框里的 QSpinBox 同样接上（并顺手关掉「没焦点也被滚轮改值」）；v0.8.24 弹窗记忆：调整/字幕/配音/踩点/多机位/复合/贴纸/花字/导出队列/导出设置十个窗口的下次打开都回到上次的位置尺寸与选项（位置过屏自动放弃、分辨率这类只在用户真改过时才沿用，竖屏工程不会被横屏的“上次”套住）；v0.8.23 拖动播放头 seek 节流：mpv 的 seek 是在 GUI 线程同步发的，一次 4~8ms，拖起来把主线程占满、红线掉队；改成一帧只保证最新目标（默认 40ms 一次，PIGCUT_SEEK_GAP_MS 可调/设 0 关掉），松手 force 落最后一帧；v0.8.22 播放头跟随开关：时间轴「跟随」可关，关掉后播放时视口不动、红线照走（拉远看全局 / 对某段反复看时不被拽走），状态存 QSettings ui/follow_playhead；v0.8.21 版式整治（B 批）：属性面板从 18 张卡一路纵向堆底改成「基础/文字/效果/智能」四个页签，按当前选中片段有哪些卡可用来置灰页签（选字幕再也不用滚过裁剪裁蒙版那一堆），三栏改 QSplitter 可拖（左 220–520 / 右 280–560，宽度存 QSettings 下次原样，中间栏吃余量），时间轴条上 4 个一次性低频动作（定格/贴纸/花字/自动踩点）收进「工具」▾ 菜单，控件与快捷键保留；顺带修 QSettings 无组织名写入 AccessError 导致宽度存不下来；v0.8.19 切点贴网格：cut_points 改成第 k 刀从 k×seg 起算，淡入淡出避让只挪这一刀、挪完回网格不再顺推累积（以前一次避让会把后面所有切点带歪 15 帧，片尾追加/中段小改都连带把后面分段缓存全判失效）；v0.8.18 边渲边播：首段渲好就开播，剩下的段渲完往 mpv 播放列表里续挂（loadfile append-play），播放头按"段起点表"换算回工程绝对时间，拖到没渲到的位置先记着、渲好自动跳过去；顺带修三处真 BUG：libmpv 不认 command("playlist-pos")（-4）改走属性、边渲边播时忙提示会藏掉 mpv 子窗把画面弄黑、config.num() 把合法 0 当没填（preview_height=0 等一律失效）；v0.8.17 预览档提速：出口按 config.json `preview_height`（默认 720，0=画布原尺寸）压一次 scale，编码改走 `preview_nvenc`（默认开，探测不到 h264_nvenc 自动退回 libx264 veryfast crf20）；still（证据图/封面/缩略图）与导出一律不受影响，导出仍 libx264 slow / hevc；签名与分段签名都带上输出尺寸与编码器，改配置即失效旧缓存；v0.8.16 缓存清理不再删自己的报告：MISC_KEEP 加 selftest.txt / gui-smoke.png / gui-smoke.log / cache-clean.log（固定名、覆盖不累积，但 misc 天数为 0 会被顺手清掉）；v0.8.15 撤销栈深度收进 config.json：`undo_depth`（默认 200，夹 20–5000，env PIGCUT_UNDO_DEPTH 可覆盖），两个 UndoStack 创建点都读它，坏值/空值不崩；tools\_smoke_undo_depth.py 15 项；v0.8.14 画布/背景改动进撤销栈：set_canvas 用 BatchCommand 包 canvas_w/canvas_h（原来直接改属性、Ctrl+Z 撤不回），背景填充/颜色/模糊同样一条撤销；undo/redo 按 _look_sig 判断要不要重建预览并提示；新增 tools\_smoke_canvas_ui.py（19 项 UI 层覆盖），引擎侧 _smoke_canvas.py 23 项复跑；v0.8.13 基座·C 缓存治理：KINDS 从 6 类补到 11 类 + 未归类 misc，盘点/徽标改整目录实算（原来只认 145.9 MB 而实际 3439 MB），清完再对 lut/preview 按个数收口（保最新 50/3 个），新增 python -m app.main --clean-cache（--dry-run/--all/--days/--max-mb/--keys），实测 4396 文件 3439 MB → 262.7 MB；v0.8.12 基座·D：参数收进根目录 config.json（ffmpeg / gui-smoke / selftest 输出 / 日志目录，环境变量优先），--selftest 与 --gui-smoke 默认不再往工程根和盘根写文件，无扩展名的抓图路径自动补 .png；v0.8.11 基座·A：ffmpeg/ffprobe 定位收敛到 app.proc.tool 一处（工程内 runtime\ffmpeg\bin 自带 9.0.2，PATH 里没有也能跑），onset/speakers/sync/ai_jobs/selfcheck 全部改走它；v0.8.10 导入只做 ffprobe、缩略图后台补（6 个文件主线程 3.7 s → 0.88 s）；v0.8.9 导入/暂停弹黑窗与预览慢：外部进程统一无窗、时间轴暂停不再重渲静帧、单段无效果直接播源片；v0.8.8 色温改 mired 等感知、曝光细调更灵敏；v0.8.7 关于/--version；v0.8.6 调色关键帧合并 LUT：一帧最多 3 张脸各裁各叠（双人同框两个人都能磨皮）；v0.8.2 泛光在蒙版/缩放/调整层链上不再静默丢弃，退回光晕近似并由 UI 提示；v0.7.111 关窗不再被“未保存修改”模态框挂死（脚本/跑批走 PIGCUT_NO_CONFIRM，画面不变，仍按惯例升版）；v0.7.110 时间轴分割改成一条撤销（画面不变，仍按惯例升版）；v0.7.109 特效加泛光（真 bloom，split→screen）；v0.7.108 转场加故障抖动 / 缩放·轻推 / 缩放·冲击，特效加扫描线 / 光晕；v0.7.107 转场加圆形扩散 / 中心展开 / 斜擦×2，特效加颗粒 / 色差 / 马赛克 / 旧胶片；v0.7.106 播放器轮询播放 33ms/暂停 150ms（画面不变，仍按惯例升版）；v0.7.105 调色后接 gradfun 去 8bit 台阶；v0.7.104 美颜追脸扩到变速/裁剪/翻转


def _sigjson(obj) -> str:
    """把任意结构稳定序列化进缓存键。

    v0.7.100：multicam / compound / sticker 里混着 dict / list / dataclass，
    直接 json.dumps 会抛 TypeError，而 `default=str` 兜底成 repr 足够稳定
    （dataclass repr 不含内存地址），签名不会抖动导致缓存永不命中。
    """
    if not obj:
        return ""
    try:
        return json.dumps(obj, sort_keys=True, ensure_ascii=False, default=str)
    except (TypeError, ValueError):
        return repr(obj)
# v0.7.48 逐字飞入：每个字出现时在下方这么多像素，再缓出到原位
# v0.7.49 起按 spec["anim_amt"] 缩放（amt=1.0 仍是 46px）
CHAR_RISE_TW = 46
# v0.7.66 逐字缩放：每个字从这么多比例弹到 100%（按 anim_amt 放大起始偏差）
ZOOM_CHAR_FROM = 0.40
VIDEO_KINDS = ("video", "overlay")
AUDIO_KINDS = ("voice", "bgm")
CAPTION_KIND = "caption"
ADJUST_KIND = "adjust"


def _char_gap_frames(spec: dict, n: int, total: int, fps: int) -> tuple[int, int]:
    """v0.7.73 逐字排布：返回 (每字间隔帧, 铺完 n 个字实际需要的总帧数)。

    `char_gap` 有值就按它铺（逐字档的间隔从此可调），没有就沿用旧逻辑——
    按 anim_dur 折出来的总时长 ÷ 字数。
    """
    n = max(1, int(n))
    total = max(n, int(total))
    cg = _wan.char_gap(spec)
    gap = max(1, int(round(cg * max(1, fps)))) if cg else max(1, total // n)
    return gap, max(total, gap * (n - 1) + 1)



def _stream_rotation(s: dict) -> int:
    """ffprobe 的显示旋转角；老式 tags.rotate 和 Display Matrix 都读。"""
    r = 0
    for sd in (s.get("side_data_list") or []):
        if isinstance(sd, dict) and sd.get("rotation") is not None:
            r = sd.get("rotation")
            break
    if not r:
        r = (s.get("tags") or {}).get("rotate") or 0
    try:
        r = int(round(float(r))) % 360
    except (TypeError, ValueError):
        return 0
    return r if r in (0, 90, 180, 270) else 0

# 分段缓存：整条渲一次的成本随片长线性涨，改一句字幕也要全量重来。
# 把时间轴按 5 秒切块，每块单独签名单独落盘，只有被改到的那块失效。
SEG_FRAMES = 125

# ---- v0.8.17 预览档编码策略 ----
# 预览片是给 mpv 播的中间产物，不是成片：降高度 + 用显卡编，画面细节留给导出。
# 高度 0 = 跟画布原尺寸（老行为）；不放大，超过画布高度时按画布走。
_NVENC_OK: bool | None = None


def _cfg_int(name: str, default: int, lo: int = 0, hi: int = 10 ** 6) -> int:
    """读 config.json 的整数字段；读不到/坏了就退回 default（不让预览挂）。"""
    try:
        from ..config import num as _num
        return int(_num(name, default, lo, hi))
    except Exception:          # noqa: BLE001 —— 配置坏了也不该让预览渲不出来
        return int(default)


def nvenc_available() -> bool:
    """进程内探一次 h264_nvenc 在不在；没有显卡/驱动就一路走软编。"""
    global _NVENC_OK
    if _NVENC_OK is None:
        try:
            from ..proc import run as _run, tool as _tool
            r = _run([_tool("ffmpeg"), "-hide_banner", "-encoders"],
                     capture_output=True, timeout=20)
            _NVENC_OK = b"h264_nvenc" in (r.stdout or b"")
        except Exception:      # noqa: BLE001
            _NVENC_OK = False
    return bool(_NVENC_OK)


def preview_plan(canvas_w: int, canvas_h: int) -> tuple[int, int] | None:
    """预览片输出尺寸；None = 保持画布原尺寸（配置 preview_height=0 或画布本身够小）。"""
    want = _cfg_int("preview_height", 720, 0, 2160)
    if want <= 0:
        return None
    th = min(int(canvas_h), int(want))
    if th >= canvas_h or th < 180:
        return None
    tw = int(round(canvas_w * th / float(max(1, canvas_h)) / 2.0)) * 2
    return max(2, tw), max(2, th)


def preview_codec() -> str:
    """预览用编码器：config.json `preview_nvenc`（默认 1）+ 实机探测。"""
    if _cfg_int("preview_nvenc", 1, 0, 1) and nvenc_available():
        return "h264_nvenc"
    return "libx264"


def _clip_plain(c) -> bool:
    """这个片段有没有任何会改画面的设置。默认值 = 纯源片，mpv 直接播就是成片。"""
    try:
        if abs(c.scale - 1) > 1e-6 or abs(c.rot) > 1e-6 or abs(c.opacity - 1) > 1e-6:
            return False
        if c.x or c.y:
            return False
        if (abs(float(c.brightness)) > 1e-6 or abs(float(c.contrast) - 1) > 1e-6
                or abs(float(c.saturation) - 1) > 1e-6 or abs(float(c.temp)) > 1e-6
                or abs(float(getattr(c, "gamma", 1.0)) - 1) > 1e-6
                or abs(float(getattr(c, "tint", 0.0))) > 1e-6
                or abs(float(getattr(c, "sharp", 0.0))) > 1e-6):
            return False
        if (c.fx_items() or c.kf or c.mask or c.crop or c.matte or c.chroma
                or str(getattr(c, "lut", "") or "")
                or getattr(c, "hsl7", None) or getattr(c, "wheels", None)
                or getattr(c, "curves", None) or getattr(c, "huesat", None)):
            return False
        if (abs(float(getattr(c, "hue", 0.0))) > 1e-6
                or abs(float(getattr(c, "hsl_sat", 0.0))) > 1e-6
                or abs(float(getattr(c, "hsl_light", 0.0))) > 1e-6):
            return False
        for a in ("beauty_smooth", "beauty_whiten", "beauty_rosy",
                  "body_slim", "body_eye", "body_leg"):
            if abs(float(getattr(c, a, 0.0) or 0.0)) > 1e-6:
                return False
        if getattr(c, "border_on", False) or getattr(c, "shadow_on", False):
            return False
        if abs(float(c.speed) - 1) > 1e-6 or c.speed_pts:
            return False
        if c.reverse or c.freeze:
            return False
        if int(c.fade_in or 0) or int(c.fade_out or 0):
            return False
        if (getattr(c, "compound", None) or getattr(c, "multicam", None)
                or getattr(c, "sticker", None)):
            return False
        if abs(float(getattr(c, "denoise", 0.0) or 0.0)) > 1e-6:
            return False
        if getattr(c, "disabled", False):
            return False
        return True
    except Exception:               # noqa: BLE001 —— 缺字段就当不纯，宁可多渲一张
        return False


def _lowres_ok(project) -> bool:
    """预览能不能直接按低分辨率合成（v0.8.17）。

    蒙版 / 钢笔 / 文字蒙版、抠像（matte）、花字（逐字或整行）都是按工程画布
    预先栅格化好的 PNG：画布一变小，alphamerge 尺寸对不上、逐字层位置也要重算。
    这些一律不走低分辨率合成，退回"原尺寸合成 + 出口缩小"，宁可慢一点不能花。
    字幕（ass）不受影响：libass 按 PlayRes 等比映射到实际帧。
    """
    try:
        clips = project.all_clips()
    except Exception:          # noqa: BLE001
        return False
    for c in clips:
        try:
            if getattr(c, "mask", None) or getattr(c, "is_matte", False):
                return False
            wa = getattr(c, "sticker", None) or {}
            if str(wa.get("kind") or "") == "wordart":
                return False
        except Exception:      # noqa: BLE001
            return False
    return True

# 特效 → 一段 lavfi。都放在缩放之后、旋转之前，避免暗角跟着裁边跑。
FX_CHAINS = {
    "bw": "hue=s=0",
    # 调色用 colorchannelmixer 而不是 colorbalance：后者只动中间调，
    # 对已经饱和的高光（纯红纯蓝样片）几乎无效果，实测 R 只掉 1。
    "warm": "colorchannelmixer=rr=1.10:gg=1.03:bb=0.86",
    "cool": "colorchannelmixer=rr=0.86:gg=1.02:bb=1.16",
    "vignette": "vignette=PI/4",
    "soft": "gblur=sigma=1.2",
    # ---- v0.7.1：+6 种。都保持单节点或固定两节点，不吃输入尺寸 ----
    # 复古：棕褐胶片（curves 的 vintage 预设自带微褪色，比手搓混色更像）
    "sepia": "curves=preset=vintage",
    # 高对比：加对比 + 提饱和，适合空镜与商品特写
    "punch": "eq=contrast=1.35:saturation=1.25",
    # 模糊（虚化背景用）：sigma 3.5 够明显但不会糊成一团
    "blur": "gblur=sigma=3.5",
    # 锐化：unsharp 的 amount 1.6 是「看得出但不出白边」的档
    "sharpen": "unsharp=5:5:1.6:5:5:0.0",
    # 梦幻：柔光 + 轻微提亮，人像特写常用
    "dream": "gblur=sigma=2.0,eq=brightness=0.04",
    # 褪色：降饱和 + 抬暗部（胶片感）
    "fade": "eq=saturation=0.55:contrast=0.9:brightness=0.06",
    # ---- v0.7.107：+4 种，都是单节点或线性两节点，不吃输入尺寸 ----
    # 颗粒：逐帧变化的时域噪声（allf=t），12 是「看得出但不脏」的档
    "grain": "noise=alls=12:allf=t",
    # 色差：红/蓝水平反向错位，模拟镜头色散（3px 在 1080p 明显、边缘不糊）
    "chroma": "rgbashift=rh=3:bh=-3",
    # 马赛克：整帧按 24×24 取均值块（pixelize 自带 avg 模式，不用改分辨率）
    "mosaic": "pixelize=w=24:h=24",
    # 旧胶片：复古曲线 + 轻颗粒，比 sepia 更「脏」一档
    "oldfilm": "curves=preset=vintage,noise=alls=8:allf=t",
    # ---- v0.7.108：+2 种 ----
    # 扫描线：每 4px 压一条 1px 半黑线（drawgrid 是画，不是逐像素 geq，1080p 也快）
    "scanline": "drawgrid=width=iw:height=4:thickness=1:color=black@0.32",
    # 光晕：扩散（gblur）+ 提亮降对比，得到「柔光晕开」；本机 ffmpeg 无 bloom 滤镜，
    # 线性链也拆不出 split→screen，所以这是扩散近似，不是真 bloom（要真 bloom 选「泛光」）
    "softglow": "gblur=sigma=11,eq=brightness=0.10:contrast=0.90:saturation=1.22",
    # ---- v0.7.109：+1 种 ----
    # 泛光（真 bloom）：占位符，拼链时展开成 split → 模糊提亮一路 → screen 叠回。
    # 这是 FX_CHAINS 里唯一一个「多 pad」项，只有 V1 无蒙版分支能吃，其余分支会被丢弃。
    "bloom": "__PIGBLOOM__",
}

# 非溶解转场的「过渡色」：淡出到该色 / 从该色淡入
XFADE_COLORS = {XFADE_BLACK: "black", XFADE_FLASH: "white"}


def _fade_in(kind: str, d: float) -> str:
    """本段开头：溶解走 alpha（让下层的后段透出来），黑场/白闪走颜色"""
    if kind == XFADE_DISSOLVE:
        return f"fade=t=in:st=0:d={d:.3f}:alpha=1"
    if kind in XFADE_GLITCHY:
        # v0.7.108 故障抖转动场：前 45% 的时间做 alpha 揭幕，让错位抖动
        # 出现在「正在切进来」的画面里，而不是硬切之后再抖
        return f"fade=t=in:st=0:d={d * 0.45:.3f}:alpha=1"
    col = XFADE_COLORS.get(kind)
    return f"fade=t=in:st=0:d={d:.3f}:color={col}" if col else ""


def _fade_out(kind: str, st: float, d: float) -> str:
    if kind == XFADE_DISSOLVE:
        # v0.8.53：交叉溶解**只让上层（新段）做 alpha 渐入**，老段保持不透明。
        # 以前两边各做一次 alpha fade，叠下来是 B*t + A*(1-t)^2 + 底*(t-t^2)：
        # 中点只有 0.5B+0.25A，亮度掉 25%（纯红接纯蓝实测 RGB(64,0,126)，
        # 本该是 (125,0,125)；两支同图案素材中点均值 93 vs 两端 124 —— 就是
        # 「叠化看着发闷」的真因，界面上的溶解转场也一起吃这个亏）。
        return ""
    col = XFADE_COLORS.get(kind)
    return f"fade=t=out:st={st:.3f}:d={d:.3f}:color={col}" if col else ""


def _push_off(kind: str, st: float, d: float, w: int, h: int,
              incoming: bool) -> str:
    """推移转场的位置偏移表达式（px）。

    老段：从 0 推到 ±整屏（p: 0→1）；新段：从 ∓整屏 推回 0（p: 1→0）。
    t 是时间轴秒（各片段 PTS 已抬到绝对时间），所以 st / d 都按秒给。
    """
    axis, out_dir, in_dir = XFADE_PUSH[kind]
    span = w if axis == "x" else h
    p = f"min(1,max(0,(t-{st:.4f})/{d:.4f}))"
    if incoming:
        return f"{in_dir:+.1f}*{span}*(1-({p}))"
    return f"{out_dir:+.1f}*{span}*({p})"


def _wipe_lum(kind: str, st: float, d: float, w: int, h: int,
              feather: int = 16) -> str:
    """擦除 / 形状揭幕的 alpha 表达式（0~255）。

    擦除族：一条随时间平移的软边，边界前全不透明、边界后全透明，
    中间 feather 像素做线性过渡，避免锯齿。
    形状族（v0.7.107）：圆形 / 方形从中心铺开，对角线擦除从角上铺开，
    同样是「已揭开处 alpha=255、未揭开处 0、边界 feather 像素过渡」。
    """
    p = f"min(1,max(0,(T-{st:.4f})/{d:.4f}))"
    mode = XFADE_SHAPE.get(kind)
    if mode == "circle":
        cx, cy = w / 2.0, h / 2.0
        rmax = math.hypot(cx, cy)
        r = f"(({p})*{rmax:.2f})"
        dist = f"sqrt(pow(X-{cx:.2f}\\,2)+pow(Y-{cy:.2f}\\,2))"
        return f"min(255,max(0,255*(({r})-{dist})/{feather}))"
    if mode == "center":
        # 切比雪夫距离 = 方框从中心向外扩，到 p=1 时刚好包住四角
        cx, cy = w / 2.0, h / 2.0
        half = max(cx, cy)
        r = f"(({p})*{half:.2f})"
        dist = f"max(abs(X-{cx:.2f}),abs(Y-{cy:.2f}))"
        return f"min(255,max(0,255*(({r})-{dist})/{feather}))"
    if mode in ("diag_tl", "diag_tr"):
        q = f"(({p})*{w + h})"
        coord = "(X+Y)" if mode == "diag_tl" else f"({w}-X+Y)"
        return f"min(255,max(0,255*(({q})-{coord})/{feather}))"
    axis, dr = XFADE_WIPE[kind]
    size = w if axis == "x" else h
    coord = "X" if axis == "x" else "Y"
    q = f"({p}*{size})"
    if dr > 0:
        return f"min(255,max(0,255*(({q})-{coord})/{feather}))"
    return f"min(255,max(0,255*({coord}-({size}-({q})))/{feather}))"


def _r2(v: float) -> int:
    """取偶（libx264 要求 4:2:0 的宽高为偶数）"""
    n = int(round(v))
    return n - (n % 2)


def _crop_box(c) -> tuple[float, float, float, float] | None:
    """归一化裁剪框；无裁剪 / 满幅返回 None。"""
    raw = getattr(c, "crop", None) or {}
    try:
        x = max(0.0, min(1.0, float(raw.get("x", 0.0))))
        y = max(0.0, min(1.0, float(raw.get("y", 0.0))))
        w = max(0.01, min(1.0 - x, float(raw.get("w", 1.0))))
        h = max(0.01, min(1.0 - y, float(raw.get("h", 1.0))))
    except (TypeError, ValueError):
        return None
    if abs(w - 1.0) < 1e-4 and abs(h - 1.0) < 1e-4 and x < 1e-4 and y < 1e-4:
        return None
    return x, y, w, h


def _crop_steps(c) -> list[str]:
    box = _crop_box(c)
    if box is None:
        return []
    x, y, w, h = box
    # 先裁源画面（保留源像素），后面的 scale 再按裁后尺寸等比进画布
    return [f"crop=iw*{w:.6f}:ih*{h:.6f}:iw*{x:.6f}:ih*{y:.6f}"]


def _h264_level(h: int) -> str:
    """按输出高度给 H.264 level：1080 及以下 4.1，2K 5.0，4K 5.1。
    写死 4.1 时导 4K 会被解码器判为超规格，部分播放器直接不出画。"""
    h = int(h or 1080)
    if h > 1440:
        return "5.1"
    if h > 1080:
        return "5.0"
    return "4.1"


def _esc(expr: str) -> str:
    """filtergraph 参数里的逗号必须转义，否则会被当成下一段滤镜 delimiter。"""
    return expr.replace(",", r"\,")


def _even(v) -> float:
    """zoompan / pad 的尺寸必须偶数（libx264 4:2:0 只吃偶数），向上取偶并不小于 2。"""
    try:
        n = int(-(-float(v) // 2)) * 2
    except (TypeError, ValueError):
        n = 2
    return float(max(2, n))


def _kf_range(clip, prop: str, default: float) -> tuple[float, float]:
    """曲线在全片上的最小 / 最大值。

    _kf_expr 的插值在首点之前、末点之后都取端点值（不外推），
    所以关键帧值的极值就是整段的极值。
    """
    vals = [float(v) for _f, v in (((getattr(clip, "kf", None) or {}).get(prop)) or [])
            if v is not None]
    if not vals:
        d = max(0.02, float(default or 1.0))
        return d, d
    return max(0.02, min(vals)), max(0.02, max(vals))


def bloom_degrade_reason(clip) -> str:
    """泛光（真 bloom）只能吃「单 pad 线性链」，这些情况会降级为光晕近似。

    真 bloom 要把同一路 split 成「原图 / 模糊提亮」两支再 screen 叠回（多 pad），
    蒙版 / 钢笔 / 文字蒙版分支本身已经在 split / alphamerge，V2 缩放分支也在 split
    zoompan，再塞一条多 pad 链会把 filtergraph 拆成非法图；调整层作用在整条已合成流
    上，更是纯线性链。v0.8.2 起这些情况不再静默丢掉泛光，改为退回 softglow 光晕近似，
    并由这里返回原因给 UI 显示提示；空串表示可以走真 bloom，不必降级。
    """
    if str(getattr(clip, "track", "")) == ADJUST_KIND:
        return "调整层"
    if getattr(clip, "mask", None):
        return "蒙版"
    if str(getattr(clip, "track", "")) != "V1":
        lo, hi = _kf_range(clip, "scale", getattr(clip, "scale", 1.0))
        if (hi - lo) > 1e-4:
            return "缩放关键帧"
    return ""


# 泛光降级用的近似链：与「光晕」特效同一条，扩散 + 提亮降对比
BLOOM_FALLBACK = FX_CHAINS["softglow"]


def _kf_expr(clip, prop: str, var: str) -> str:
    """关键帧曲线 → lavfi 线性插值表达式；没有关键帧返回 ""（走静态路径）。

    var 是"片段内相对帧"的表达式：overlay / rotate 用 t*FPS（前一步已把 PTS 归零），
    zoompan 用 time*FPS。
    """
    raw = ((getattr(clip, "kf", None) or {}).get(prop) or [])
    pts = sorted((int(f), float(v)) for f, v in raw if v is not None)
    if not pts:
        return ""
    if len(pts) == 1:
        return f"{pts[0][1]:.4f}"
    e = f"{pts[-1][1]:.4f}"
    mode = str(getattr(clip, "kf_ease", "linear") or "linear").lower()
    for i in range(len(pts) - 1, 0, -1):
        a, va = pts[i - 1]
        b, vb = pts[i]
        if b == a:
            continue
        u = f"(({var})-({a}))/{b - a}"
        if mode == "in":
            t = f"({u})*({u})"
        elif mode == "out":
            t = f"(1-(1-({u}))*(1-({u})))"
        elif mode == "inout":
            t = f"({u})*({u})*(3-2*({u}))"
        else:
            t = u
        body = f"({va:.4f}+({vb - va:.4f})*({t}))"
        e = f"if(lt({var},{b}),{body},{e})"
    return f"if(lt({var},({pts[0][0]})),{pts[0][1]:.4f},{e})"


def _track_of(project, clip):
    """片段在哪条轨上（判断这条轨是否被隐藏 / 静音）"""
    for t in project.tracks:
        if clip in t.clips:
            return t
    return None


def _visible(project, clip) -> bool:
    # v0.7.65 片段级停用：不叠画面（轨道 hidden 是粗粒度，disabled 是单段）
    if bool(getattr(clip, "disabled", False)):
        return False
    tr = _track_of(project, clip)
    return not bool(getattr(tr, "hidden", False)) if tr is not None else True


def _audible(project, clip) -> bool:
    # v0.7.65 停用片段也不出声
    if bool(getattr(clip, "disabled", False)):
        return False
    tr = _track_of(project, clip)
    return not bool(getattr(tr, "muted", False)) if tr is not None else True


def _layer_of(clip) -> int:
    """v0.7.65 片段层级：数字大的压在上面（0 = 跟随轨道默认顺序）。"""
    try:
        return int(getattr(clip, "layer", 0) or 0)
    except (TypeError, ValueError):
        return 0


def _norm_src(p) -> str:
    """源文件归一化：用来判断"这一段是不是已经分离成独立音频段了"。"""
    s = str(p or "").strip()
    if not s:
        return ""
    try:
        return os.path.normcase(str(Path(s).resolve()))
    except OSError:
        return os.path.normcase(s)


def _lut_steps(c) -> list[str]:
    """LUT 调色：.cube 文件按 mix 叠加在基础调色之后。"""
    src = str(getattr(c, "lut", "") or "").strip()
    if not src:
        return []
    p = Path(src)
    if not p.is_absolute():
        p = ROOT / src
    if not p.exists():
        return []
    # ffmpeg 9 的 lut3d 没有 mix 选项；路径里 Windows 盘符冒号必须转义
    path = str(p).replace("\\", "/").replace(":", "\\:")
    return [f"lut3d=file='{path}'"]


def _adjust_key(c) -> list:
    """调整层进缓存签名的快照：位置 / 时长 / 调色 / LUT / 特效层。"""
    return [
        round(c.start), round(c.dur), tuple(c.fx_items()),
        str(getattr(c, "lut", "") or ""),
        round(float(c.brightness), 2), round(float(c.contrast), 3),
        round(float(c.saturation), 3), round(float(c.temp), 2),
        round(float(getattr(c, "gamma", 1.0)), 3),
        round(float(getattr(c, "tint", 0.0)), 2),
        round(float(getattr(c, "sharp", 0.0)), 2),
    ]


def _enable_steps(steps: list[str], t0: int, t1: int) -> list[str]:
    """给调整层的每个滤镜节点挂 enable 时间门；多节点链按逗号拆开逐个挂。

    v0.7.64：调色关键帧的分段滤镜自己带 enable（按片段相对帧算），这里不能直接
    覆盖掉，改成把两个条件相乘 —— 时间窗内 AND 该段自己的区间。
    """
    en = f"between(t,{t0 / _fps():.4f},{t1 / _fps():.4f})"
    out = []
    for step in steps:
        for part in step.split(","):
            part = part.strip()
            if not part:
                continue
            if ":enable=" in part:
                head, _, cond = part.partition(":enable=")
                cond = cond.strip().strip("'")
                out.append(f"{head}:enable='({cond})*({en})'")
            else:
                out.append(f"{part}:enable='{en}'")
    return out


def _chroma_steps(c) -> list[str]:
    """色度键（绿幕）→ lavfi。None / 参数非法时返回空表。

    chromakey 把接近 color 的像素打成全透明；blend 是边缘过渡宽度（剪映的
    「边缘融合」）；despill 抑制抠掉颜色后在人物边缘留下的溢色。
    """
    try:
        ch = chroma_of(c)
    except Exception:                    # noqa: BLE001 —— 老工程 / 脏数据一律当关
        ch = None
    if not ch:
        return []
    col = str(ch["color"]).lstrip("#")
    out = [f"chromakey=color=0x{col}:similarity={ch['similarity']:.3f}:"
           f"blend={ch['blend']:.3f}"]
    if ch["spill"] > 0.01:
        # 挑绿/蓝哪一轴：绿幕 despill 只看 G，蓝幕看 B
        g = int(col[2:4], 16)
        b = int(col[4:6], 16)
        kind = "blue" if b > g else "green"
        out.append(f"despill=type={kind}:mix={min(1.0, ch['spill']):.3f}:expand=0")
    return out


# v0.7.64 调色关键帧：eq 的四个参数能逐帧求值，其余滤镜只吃常量，
# 只能按时间切片 + enable 时间窗切换（0.5 秒一片，关键帧点必作边界）。
# 每个属性最多切这么多片，片段太长就自动加宽到 dur / _KF_SEG_MAX。
_KF_SEG_MAX = 24
_KF_SEG_SEC = 0.5


def _hex_yuv(color: str) -> tuple[int, int, int]:
    """#RRGGBB → BT.601 limited 的 (Y, U, V)，给 lutyuv 铺纯色用。

    走 lutyuv 而不是另开一条 color 输入，是为了省掉一整套时间戳对齐
    （独立 color 源要自己 setpts，跨段渲染时很容易错半帧）。
    """
    s = str(color or "").strip().lstrip("#")
    if len(s) == 3:
        s = "".join(ch * 2 for ch in s)
    if len(s) != 6:
        return 235, 128, 128
    try:
        r, g, b = (int(s[i:i + 2], 16) for i in (0, 2, 4))
    except ValueError:
        return 235, 128, 128
    y = 16 + (65.481 * r + 128.553 * g + 24.966 * b) / 255.0
    u = 128 + (-37.797 * r - 74.203 * g + 112.0 * b) / 255.0
    v = 128 + (112.0 * r - 93.786 * g - 18.214 * b) / 255.0
    cl = lambda x: int(round(max(0.0, min(255.0, x))))      # noqa: E731
    return cl(y), cl(u), cl(v)


def _edge_steps(c, tag: str) -> tuple[list[str], str, str, str, int]:
    """v0.7.83 画中画描边 / 阴影：从片段自身的 alpha 做形态学。

    返回 (chains, 前景 tag, 描边 tag, 阴影 tag, 外扩边距 M)。

    做法：先给片段四周 pad 出 M 像素透明边（描边/阴影要长在画幅外面），
    再 split 出几路——一路当前景，其余从 alpha 上做膨胀（描边）与模糊（阴影），
    用 lutyuv 铺色后 alphamerge 成新的 yuva 层，交给原 overlay 依次叠上去。

    **跟随实际 alpha**：圆角矩形、钢笔、椭圆、智能抠像、色度键后的形状都自动成立，
    不需要每个形状各写一套几何。
    """
    bw = int(round(float(getattr(c, "border_w", 0) or 0)))
    bw = max(0, min(20, bw))
    bl = int(round(float(getattr(c, "shadow_blur", 8) or 8)))
    bl = max(1, min(50, bl))
    dx = int(round(float(getattr(c, "shadow_dx", 0) or 0)))
    dy = int(round(float(getattr(c, "shadow_dy", 0) or 0)))
    dx = max(-200, min(200, dx))
    dy = max(-200, min(200, dy))
    op = float(getattr(c, "shadow_opacity", 60) or 0)
    op = max(0.0, min(1.0, op / 100.0))

    use_b = bool(getattr(c, "border_on", False)) and bw > 0
    use_s = bool(getattr(c, "shadow_on", False)) and op > 0.004
    if not (use_b or use_s):
        return [], tag, "", "", 0

    M = 0
    if use_b:
        M = max(M, bw + 4)
    if use_s:
        M = max(M, abs(dx) + bl * 2 + 2, abs(dy) + bl * 2 + 2)
    M = min(160, int(math.ceil(M / 2.0)) * 2)          # 偶数，4:2:0 才认
    if M <= 0:
        return [], tag, "", "", 0

    n = 1 + (3 if use_b else 0) + (2 if use_s else 0)
    outs = "".join(f"[{tag}e{k}]" for k in range(n))
    out = [f"[{tag}]pad=w=iw+{2 * M}:h=ih+{2 * M}:x={M}:y={M}:color=black@0,"
           f"format=yuva420p,split={n}{outs}"]
    btag = stag = ""
    k = 1
    if use_b:
        # 描边：alpha 先 boxblur（近似圆形外扩），阈值切成硬边，再减回原 alpha
        # 得到"环"，环上填颜色。阈值取 2（8bit 下 1 太抖、6 会把边缘吃掉半个像素）。
        by, bu, bv = _hex_yuv(getattr(c, "border_color", "#FFFFFF"))
        out.append(f"[{tag}e{k}]alphaextract,format=gray,"
                   f"boxblur=luma_radius={bw}:luma_power=1,"
                   f"lut=y='if(gt(val,2),255,0)'[{tag}bd]")
        out.append(f"[{tag}e{k + 1}]alphaextract,format=gray[{tag}ba]")
        out.append(f"[{tag}bd][{tag}ba]blend=all_mode=subtract,format=gray[{tag}br]")
        out.append(f"[{tag}e{k + 2}]lutyuv=y={by}:u={bu}:v={bv},"
                   f"format=yuv420p[{tag}bc]")
        out.append(f"[{tag}bc][{tag}br]alphamerge,format=yuva420p[{tag}bt]")
        btag = f"{tag}bt"
        k += 3
    if use_s:
        sy, su, sv = _hex_yuv(getattr(c, "shadow_color", "#000000"))
        out.append(f"[{tag}e{k}]alphaextract,format=gray,"
                   f"boxblur=luma_radius={bl}:luma_power=2,"
                   f"lut=y='val*{op:.3f}'[{tag}sd]")
        out.append(f"[{tag}e{k + 1}]lutyuv=y={sy}:u={su}:v={sv},"
                   f"format=yuv420p[{tag}sc]")
        out.append(f"[{tag}sc][{tag}sd]alphamerge,format=yuva420p[{tag}st]")
        stag = f"{tag}st"
    return out, f"{tag}e0", btag, stag, M
# 能逐帧插值（eval=frame）的属性
GRADE_KF_EQ = ("brightness", "contrast", "saturation", "gamma", "hsl_light")
# 只能按段切换的属性
GRADE_KF_SEG = ("temp", "tint", "sharp", "hue", "hsl_sat")


def _seg_enable(var: str, a: int, b: int) -> str:
    """分段启用条件：[a, b) 帧区间，左闭右开，相邻段不会同时启用（否则参数会叠加）"""
    return f"enable='gte({var},{int(a)})*lt({var},{int(b)})'"


def _grade_segments(c, prop: str) -> list[tuple[int, int, float]]:
    """把一个调色参数的关键帧曲线切成 (起始帧, 结束帧, 段内取值) 的短段。

    只吃常量的滤镜（colortemperature / colorbalance / unsharp / colorchannelmixer）
    靠这些小段近似逐帧变化：段内取中点值，段边界一定落在关键帧上。
    """
    dur = max(1, int(c.dur))
    pts = sorted((int(f), float(v)) for f, v in ((c.kf or {}).get(prop) or [])
                 if v is not None)
    if not pts:
        return []
    step = max(1, int(round(_fps() * _KF_SEG_SEC)))
    if step * _KF_SEG_MAX < dur:
        step = int(math.ceil(dur / float(_KF_SEG_MAX)))
    cuts = {0, dur}
    for f, _v in pts:
        cuts.add(max(0, min(dur, f)))
    f = 0
    while f < dur:
        cuts.add(f)
        f += step
    edges = sorted(cuts)
    out = []
    for a, b in zip(edges, edges[1:]):
        if b <= a:
            continue
        out.append((a, b, float(c.kf_value(prop, (a + b) // 2))))
    return out


def _lut_segments(c, prop: str, max_seg: int = 12) -> list[tuple[int, int]]:
    """LUT 类参数字典关键帧 → [(起, 止)] 段（片段内相对帧，左闭右开）。

    v0.7.78：曲线 / 色轮 / HSL / 色相饱和度的参数是整份字典，中间插不出新字典，
    所以按段保持（剪映同款）。帧太密时等间隔抽稀到 max_seg 段 —— 每段要多烘
    一张 33³ LUT，不抽稀的话一个长片能烘出上百张。
    """
    dur = max(1, int(c.dur))
    frames = sorted({max(0, min(dur, int(f)))
                     for f, _v in ((c.kf or {}).get(prop) or [])})
    edges = sorted({0, dur, *frames})
    if len(edges) - 1 <= max_seg:
        return list(zip(edges, edges[1:]))
    keep = [edges[0]]
    step = (len(edges) - 1) / float(max_seg)
    for i in range(1, max_seg):
        keep.append(edges[int(round(i * step))])
    keep.append(edges[-1])
    keep = sorted(set(keep))
    return list(zip(keep, keep[1:]))


def _lut_kf_steps(c, prop: str, render, var: str) -> list[str]:
    """字典值关键帧 → 每段一张 LUT + enable 的条件串；没有关键帧返回 []。

    render(m) 返回 .cube 路径或 None（参数为空 = 该段不动作）。
    空段直接跳过，"前一段有、这一段清空"的效果就靠 enable 不覆盖这段实现。
    """
    if not ((c.kf or {}).get(prop) or []):
        return []
    body = []
    for a, b in _lut_segments(c, prop):
        m = c.kf_dict_at(prop, (a + b) // 2)
        if not m:
            continue
        path = render(m)
        if not path:
            continue
        body.append(f"lut3d={path}:interp=tetrahedral:{_seg_enable(var, a, b)}")
    if not body:
        return []
    return ["format=rgb24"] + body


def _baked_kf_steps(c, root, var: str, grade_size: int,
                    beauty_full: bool, sh: float) -> list[str]:
    """带关键帧的调色：整条 look 按段烘一张 LUT，段内取中点值，用 enable 切段。

    v0.8.5.1：以前带帧走的是 eq / colortemperature / colorbalance / 四张 33³ 的旧链，
    和静态路径（v0.8.5 的线性曝光 + 白平衡）是两套语义 —— 同一组数值，打不打关键帧
    画面不一样，使用者只会觉得「一拖滑杆颜色就变了」。这里把技术段与四步创作调色
    按段各烘一张表（同一条 build_table 路径），静态与关键帧就只剩「段数」的差别。
    段数封顶 10 段：每段一张 33³ 表约 0.7s，再密就拖慢预览了。
    """
    kf = c.kf or {}
    tprops = [p for p in ("brightness", "contrast", "saturation", "gamma",
                          "temp", "tint", "hue", "hsl_sat", "hsl_light") if kf.get(p)]
    lprops = [p for p in ("lut_curves", "lut_wheels", "lut_hsl7", "lut_huesat")
              if kf.get(p)]
    if not tprops and not lprops:
        return []
    dur = max(1, int(c.dur))
    edges = {0, dur}
    for p in tprops:
        for a, b, _v in _grade_segments(c, p):
            edges.add(a)
            edges.add(b)
    for p in lprops:
        for a, b in _lut_segments(c, p, max_seg=10):
            edges.add(a)
            edges.add(b)
    edges = sorted(x for x in edges if 0 <= x <= dur)
    if len(edges) - 1 > 10:
        keep = [edges[0]]
        step = (len(edges) - 1) / 10.0
        for i in range(1, 10):
            keep.append(edges[int(round(i * step))])
        keep.append(edges[-1])
        edges = sorted(set(keep))

    import copy as _copy
    body = []
    for a, b in zip(edges, edges[1:]):
        if b <= a:
            continue
        mid = (a + b) // 2
        shim = _copy.copy(c)
        for p in tprops:
            setattr(shim, p, float(c.kf_value(p, mid)))
        for p in lprops:
            setattr(shim, p[4:], c.kf_dict_at(p, mid))
        path = gradetool.render(shim, root, size=grade_size)
        if not path:
            continue
        body.append(f"lut3d={gradetool.filter_arg(path)}:interp=tetrahedral:"
                    f"{_seg_enable(var, a, b)}")
    if not body:
        return []
    out = []
    if beauty_full:
        out += _bf.filters(c)
    if kf.get("sharp"):
        for a, b, v in _grade_segments(c, "sharp"):
            if v > 0.01:
                out.append(f"unsharp=5:5:{min(100.0, v) / 100.0 * 2.5:.3f}:5:5:0.0:"
                           f"{_seg_enable(var, a, b)}")
    elif sh > 0.01:
        out.append(f"unsharp=5:5:{sh / 100.0 * 2.5:.3f}:5:5:0.0")
    out.append("format=rgb24")
    out += body
    return out


def _grade_steps(c, root=None, off: int = 0, beauty_full: bool = True,
                 grade_size: int = 65) -> list[str]:
    """调色页的参数 → lavfi。全中性时返回空表，不往链里塞无用节点。
    亮度上限压到 ±0.30：eq 的 brightness 是全画面加常数，1.0 会直接全白。

    v0.7.64：带关键帧的调色参数走动态路径 —— eq 四项逐帧插值（eval=frame），
    其余按段切换；没有关键帧时生成的字符串与旧版完全一致。
    """
    b = float(getattr(c, "brightness", 0.0) or 0.0)
    ct = float(getattr(c, "contrast", 1.0) or 1.0)
    sa = float(getattr(c, "saturation", 1.0) or 1.0)
    tp = float(getattr(c, "temp", 0.0) or 0.0)
    gm = float(getattr(c, "gamma", 1.0) or 1.0)
    ti = float(getattr(c, "tint", 0.0) or 0.0)
    sh = float(getattr(c, "sharp", 0.0) or 0.0)
    kf = c.kf or {}
    # 片段内相对帧表达式：t 是该链的秒数（进调色之前已把 PTS 归零）
    var = f"(t*{_fps():.4f}+{int(off)})"
    out = []

    # ---- v0.8.5 静态调色整条烘一张 LUT ----
    # 技术段（白平衡 / 曝光 / 伽马 / 对比 / 饱和 / 色相饱和）+ 四步创作调色
    # （曲线 / 色轮 / 七色 HSL / 色相饱和度）在 gradechain 里按 Resolve 的顺序算完，
    # 白平衡与曝光在线性空间、创作段在显示 gamma，最后一张 65³ 一次查表。
    # 原来这里是 eq + colortemperature + colorbalance + 四条 lut3d，共 4 次 8bit 往返。
    # 条件：四步 LUT 都没有关键帧（有帧要逐段切，交给下面的旧路径）。
    # PIGCUT_GRADE_SPLIT=1 强制旧路径，方便 A/B。
    lut_kf = any(kf.get(k) for k in
                 ("lut_curves", "lut_wheels", "lut_hsl7", "lut_huesat"))
    # v0.8.5.1：技术段/锐化的关键帧也算「有帧」，否则静态路径会拿一个固定值烘表，
    # 关键帧被整段丢掉（即"打了帧却不动"）。
    any_kf = lut_kf or any(kf.get(k) for k in
                           ("brightness", "contrast", "saturation", "gamma", "temp",
                            "tint", "hue", "hsl_sat", "hsl_light", "sharp"))
    if not any_kf and os.environ.get("PIGCUT_GRADE_SPLIT", "") != "1":
        gpath = gradetool.render(c, root, size=grade_size)
        if gpath:
            out = []
            if beauty_full:
                out += _bf.filters(c)
            if sh > 0.01:
                # 锐化是空间滤镜，烘不进 LUT，留成独立节点（在调色之前，跟在干净底子上锐一样）
                out.append(f"unsharp=5:5:{sh / 100.0 * 2.5:.3f}:5:5:0.0")
            out.append("format=rgb24")
            out.append(f"lut3d={gradetool.filter_arg(gpath)}:interp=tetrahedral")
            return out
        # 烘表失败（磁盘/依赖）：落到下面的旧路径，不静默丢调色

    # ---- v0.8.5.1 带关键帧也走同一套语义（整条 look 按段烘表 + enable 切段）----
    # 只在真有调色关键帧时接管；烘表失败同样落回旧路径。
    if os.environ.get("PIGCUT_GRADE_SPLIT", "") != "1":
        baked = _baked_kf_steps(c, root, var, grade_size, beauty_full, sh)
        if baked:
            return baked

    # ---- v0.7.81 美颜：剪映的「美颜」页在调色之前，这里同样排在链首，
    # 先抹掉皮肤细微纹理 / 提亮 / 上红润，后面的亮度对比曲线 LUT 再在干净底子上调。
    # 三项都是整段静态值（0 = 关），不参与关键帧。
    # v0.7.99：美颜搬去 beautyface.py，限定时改在片段链尾做局部链
    # （裁脸框 + 羽化椭圆），这里只在「不限定 / 不支持限定」时插整帧三条。
    if beauty_full:
        out += _bf.filters(c)
    # v0.7.78：四类 LUT 参数（曲线 / 色轮 / 七色 HSL / 色相饱和度）都可以打关键帧。
    # 有帧时每段烘一张 LUT，各自带 enable 切段；没有帧时走原来的单张路径。
    def _lut_arg(tool, m):
        p = tool.render(m, root)
        return tool.filter_arg(p) if p else ""
    # v0.7.98：亮度改成开方曲线 —— 原来 b/100*0.3 是线性，±10 只有 0.03，
    # 肉眼几乎看不出，要拖到 40 以上才「突然亮起来」。现在 ±10 就有 0.095，
    # 满值仍是 0.30（上限不动，不会过曝）。
    def _bx(v: float) -> float:
        v = max(-100.0, min(100.0, v))
        return (1.0 if v >= 0 else -1.0) * (abs(v) / 100.0) ** 0.5 * 0.30

    e_b = _kf_expr(c, "brightness", var) if kf.get("brightness") else ""
    e_c = _kf_expr(c, "contrast", var) if kf.get("contrast") else ""
    e_s = _kf_expr(c, "saturation", var) if kf.get("saturation") else ""
    if e_b or e_c or e_s:
        bx = (f"(sgn(({e_b}))*pow(abs(({e_b}))/100.0,0.5)*0.30)" if e_b
              else f"{_bx(b):.4f}")
        cx = f"max(0.1,({e_c}))" if e_c else f"{max(0.1, ct):.3f}"
        sx = f"max(0.0,({e_s}))" if e_s else f"{max(0.0, sa):.3f}"
        out.append(f"eq=brightness='{bx}':contrast='{cx}':saturation='{sx}':eval=frame")
    elif abs(b) > 0.01 or abs(ct - 1.0) > 0.01 or abs(sa - 1.0) > 0.01:
        out.append(f"eq=brightness={_bx(b):.4f}:"
                   f"contrast={max(0.1, ct):.3f}:saturation={max(0.0, sa):.3f}")
    e_g = _kf_expr(c, "gamma", var) if kf.get("gamma") else ""
    if e_g:
        # gamma 只压/抬中间调，高光与黑位基本不动（比亮度更接近「曝光」）
        out.append(f"eq=gamma='clip(({e_g}),0.3,3.0)':eval=frame")
    elif abs(gm - 1.0) > 0.01:
        out.append(f"eq=gamma={min(3.0, max(0.3, gm)):.3f}")
    if kf.get("temp"):
        # 色温没有表达式求值，按段切换：-100 → 3000K / +100 → 10000K
        for _a, _b2, _v in _grade_segments(c, "temp"):
            out.append(f"colortemperature=temperature={int(6500 + _v * 35)}:"
                       f"{_seg_enable(var, _a, _b2)}")
    elif abs(tp) > 0.01:
        # -100 → 3000K（偏暖）/ +100 → 10000K（偏冷），中性 6500K
        out.append(f"colortemperature=temperature={int(6500 + tp * 35)}")
    if kf.get("tint"):
        for _a, _b2, _v in _grade_segments(c, "tint"):
            out.append(f"colorbalance=gm={_v / 100.0 * 0.3:.4f}:"
                       f"bm={-_v / 100.0 * 0.08:.4f}:{_seg_enable(var, _a, _b2)}")
    elif abs(ti) > 0.01:
        # 绿-品红轴：正向偏绿、负向偏品红，幅度收在 0.3 内避免肤色发绿
        out.append(f"colorbalance=gm={ti / 100.0 * 0.3:.4f}:"
                   f"bm={-ti / 100.0 * 0.08:.4f}")
    if kf.get("sharp"):
        for _a, _b2, _v in _grade_segments(c, "sharp"):
            if _v > 0.01:
                out.append(f"unsharp=5:5:{min(100.0, _v) / 100.0 * 2.5:.3f}:5:5:0.0:"
                           f"{_seg_enable(var, _a, _b2)}")
    elif sh > 0.01:
        out.append(f"unsharp=5:5:{sh / 100.0 * 2.5:.3f}:5:5:0.0")
    # v0.7.41 HSL 三件套：色相旋转 / 饱和度用 CSS-SVG 规范的 3×3 矩阵精确算，
    # 明度走 eq 亮度（与原有「亮度」同轴，但独立滑杆）。
    hu = float(getattr(c, "hue", 0.0) or 0.0)
    hs = float(getattr(c, "hsl_sat", 0.0) or 0.0)
    hl = float(getattr(c, "hsl_light", 0.0) or 0.0)
    e_l = _kf_expr(c, "hsl_light", var) if kf.get("hsl_light") else ""
    if e_l:
        out.append(f"eq=brightness='clip(({e_l})/100.0*0.3,-0.4,0.4)':eval=frame")
    elif abs(hl) > 0.5:
        out.append(f"eq=brightness={max(-0.4, min(0.4, max(-100.0, min(100.0, hl)) / 100.0 * 0.3)):.4f}")
    if kf.get("hue") or kf.get("hsl_sat"):
        # 每段的矩阵不同，逐段串一个 colorchannelmixer；format=rgb24 只切一次
        out.append("format=rgb24")
        for _a, _b2, _v in _grade_segments(c, "hue"):
            _hh = float(c.kf_value("hue", (_a + _b2) // 2))
            _ss = float(c.kf_value("hsl_sat", (_a + _b2) // 2)) if kf.get("hsl_sat") else hs
            m = _hue_sat_matrix(max(-180.0, min(180.0, _hh)),
                                max(-100.0, min(100.0, _ss)))
            out.append(f"colorchannelmixer="
                       f"rr={m[0]:.4f}:rg={m[1]:.4f}:rb={m[2]:.4f}:"
                       f"gr={m[3]:.4f}:gg={m[4]:.4f}:gb={m[5]:.4f}:"
                       f"br={m[6]:.4f}:bg={m[7]:.4f}:bb={m[8]:.4f}:"
                       f"{_seg_enable(var, _a, _b2)}")
    elif abs(hu) > 0.01 or abs(hs) > 0.5:
        # 矩阵必须在 RGB 平面上乘，否则混合的是 Y/U/V 通道，颜色直接跑偏
        m = _hue_sat_matrix(max(-180.0, min(180.0, hu)),
                            max(-100.0, min(100.0, hs)))
        out.append("format=rgb24")
        out.append(f"colorchannelmixer="
                   f"rr={m[0]:.4f}:rg={m[1]:.4f}:rb={m[2]:.4f}:"
                   f"gr={m[3]:.4f}:gg={m[4]:.4f}:gb={m[5]:.4f}:"
                   f"br={m[6]:.4f}:bg={m[7]:.4f}:bb={m[8]:.4f}")
    # v0.7.56 四点曲线：RGB 主曲线 + 单通道，各烘一张 LUT。排在色轮之前
    # （曲线定影调、色轮定分区色彩，剪映里也是「先调曲线再拧色轮」的直觉）
    cv = getattr(c, "curves", None)
    cv_kf = _lut_kf_steps(c, "lut_curves", lambda m: _lut_arg(curvestool, m), var)
    if cv_kf:
        out += cv_kf
    elif cv and curvestool.need(cv):
        cpath = curvestool.render(cv, root)
        if cpath:
            out.append("format=rgb24")
            out.append(f"lut3d={curvestool.filter_arg(cpath)}:interp=tetrahedral")
    # v0.7.55 三路色轮：按亮度分区染色，同样烘成 LUT。排在 HSL 之前
    # （先定影调、再按色相精修），两张 lut3d 各自缓存互不干扰。
    wh = getattr(c, "wheels", None)
    wh_kf = _lut_kf_steps(c, "lut_wheels", lambda m: _lut_arg(wheelstool, m), var)
    if wh_kf:
        out += wh_kf
    elif wh and wheelstool.need(wh):
        wpath = wheelstool.render(wh, root)
        if wpath:
            out.append("format=rgb24")
            out.append(f"lut3d={wheelstool.filter_arg(wpath)}:interp=tetrahedral")
    # v0.7.53 七色分通道 HSL：参数烘成 3D LUT，一次 lut3d 查表（顺序放在全局 HSL 之后，
    # 相当于「先整体定调、再按色相精修」）
    h7 = getattr(c, "hsl7", None)
    h7_kf = _lut_kf_steps(c, "lut_hsl7", lambda m: _lut_arg(hsl7tool, m), var)
    if h7_kf:
        out += h7_kf
    elif h7 and hsl7tool.need(h7):
        path = hsl7tool.render(h7, root)
        if path:
            out.append("format=rgb24")
            out.append(f"lut3d={hsl7tool.filter_arg(path)}:interp=tetrahedral")
    # v0.7.60 色相饱和度曲线：按色相连续取曲线（HSL 分通道的连续版），排在链尾
    # ——前几步先把整体影调 / 分区色彩定好，这一步做「哪个颜色再抽一点」的收尾。
    hs = getattr(c, "huesat", None)
    hs_kf = _lut_kf_steps(c, "lut_huesat", lambda m: _lut_arg(huesattool, m), var)
    if hs_kf:
        out += hs_kf
    elif hs and huesattool.need(hs):
        hpath = huesattool.render(hs, root)
        if hpath:
            out.append("format=rgb24")
            out.append(f"lut3d={huesattool.filter_arg(hpath)}:interp=tetrahedral")
    return out


def _hue_sat_matrix(hue: float, sat: float) -> list[float]:
    """色相旋转 × 饱和度 的 3×3 矩阵（行优先 9 个数）。

    色相矩阵来自 CSS filter hue-rotate 的 SVG 规范；饱和度矩阵是标准
    luma 混色（sat=-100 → 灰，sat=+100 → 饱和度翻倍）。两者按 M = S·H 合成，
    系数钳在 [-2, 2]（colorchannelmixer 的合法区间）。
    """
    import math

    a = math.cos(math.radians(hue))
    b = math.sin(math.radians(hue))
    H = ((0.213 + 0.787 * a - 0.213 * b, 0.715 - 0.715 * a - 0.715 * b,
          0.072 - 0.072 * a + 0.928 * b),
         (0.213 - 0.213 * a + 0.143 * b, 0.715 + 0.285 * a + 0.140 * b,
          0.072 - 0.072 * a - 0.283 * b),
         (0.213 - 0.213 * a - 0.787 * b, 0.715 - 0.715 * a + 0.715 * b,
          0.072 + 0.928 * a + 0.072 * b))
    f = max(0.0, min(2.0, 1.0 + sat / 100.0))
    S = ((0.213 + 0.787 * f, 0.715 - 0.715 * f, 0.072 - 0.072 * f),
         (0.213 - 0.213 * f, 0.715 + 0.285 * f, 0.072 - 0.072 * f),
         (0.213 - 0.213 * f, 0.715 - 0.715 * f, 0.072 + 0.928 * f))
    M = [[sum(S[i][k] * H[k][j] for k in range(3)) for j in range(3)]
         for i in range(3)]
    return [max(-2.0, min(2.0, v)) for row in M for v in row]


def _mask_expr(m: dict, w: int, h: int) -> str:
    """蒙版参数 → geq 的 alpha 表达式（作用在 alphaextract 出来的 gray 平面上）。

    坐标 X/Y 是该 gray 平面的像素坐标；矩形用"到四边的最小距离"，
    椭圆用归一化距离近似成像素距离，羽化就是把这个距离除以羽化像素数。
    """
    shape = str(m.get("shape") or "rect")
    cx = float(m.get("x", 0.5) or 0.5)
    cy = float(m.get("y", 0.5) or 0.5)
    mw = max(0.02, min(1.0, float(m.get("w", 0.9) or 0.9)))
    mh = max(0.02, min(1.0, float(m.get("h", 0.9) or 0.9)))
    feather = max(0.0, min(0.5, float(m.get("feather", 0.05) or 0.0)))
    px, py = cx * w, cy * h
    rw, rh = mw * w / 2.0, mh * h / 2.0
    f = max(1.0, feather * min(rw, rh) * 2.0)
    # v0.7.19：蒙版绕中心旋转。把像素坐标转进蒙版局部系 (u, v)，
    # 后面的矩形/椭圆/线性判断都在这套局部坐标里做。
    ang = math.radians(float(m.get("rot", 0.0) or 0.0))
    co, si = math.cos(ang), math.sin(ang)
    du = f"(X-{px:.2f})"
    dv = f"(Y-{py:.2f})"
    u = f"(({du})*{co:.6f}+({dv})*{si:.6f})"
    v = f"(-({du})*{si:.6f}+({dv})*{co:.6f})"
    if shape == "ellipse":
        d = f"(1-({u})*({u})/{rw:.2f}/{rw:.2f}" \
            f"-({v})*({v})/{rh:.2f}/{rh:.2f})*{min(rw, rh):.2f}"
    elif shape == "linear":
        # 线性蒙版：局部 +u 方向保留；旋转后就是斜向分屏，反向勾选翻过来
        f = max(1.0, mw * w * 0.25)
        d = u
    elif shape == "round":
        # v0.7.82 圆角矩形（剪映「基础 · 圆角」）：标准 round-box SDF 取反，
        # 得到"到边界的内距"，与矩形分支语义一致（内侧为正）。
        # r 是像素半径，按短边归一化（radius 0~0.5），再钳在半个短边内。
        rad = max(0.0, min(0.5, float(m.get("radius", 0.15) or 0.0))) * min(rw, rh) * 2
        rad = min(rad, min(rw, rh) * 0.999)
        qu = f"(abs({u})-({rw:.2f}-{rad:.2f}))"
        qv = f"(abs({v})-({rh:.2f}-{rad:.2f}))"
        d = f"({rad:.2f}-sqrt(max({qu},0)*max({qu},0)+max({qv},0)*max({qv},0))" \
            f"-min(max({qu},{qv}),0))"
    else:
        d = f"min(min({u}+{rw:.2f},{rw:.2f}-({u}))," \
            f"min({v}+{rh:.2f},{rh:.2f}-({v})))"
    # 255 * clamp(d / f, 0, 1)：d/f 就是"距离边界几个羽化单位"
    return f"255*max(0,min(1,({d})/{f:.2f}))"


def _mask_prop_expr(c, key: str, ft: str, default: float,
                    lo: float, hi: float) -> str:
    """把 mask_* 关键帧折成 geq 内可算的分段表达式。

    ft 是「片段内相对帧」表达式；每段用 kf_ease 同口径的缓动，
    段外自动钳到首/尾值，避免关键帧区间外飞掉。
    """
    pts = list((c.kf or {}).get(f"mask_{key}") or [])
    if not pts:
        return f"{max(lo, min(hi, default)):.6f}"
    vals = [(int(f), max(lo, min(hi, float(v)))) for f, v in pts]
    expr = f"{vals[-1][1]:.6f}"
    for (a, va), (b, vb) in reversed(list(zip(vals, vals[1:]))):
        if b <= a:
            continue
        u = f"max(0,min(1,(({ft})-{a})/{b - a}))"
        mode = str(getattr(c, "kf_ease", "linear") or "linear")
        if mode == "in":
            t = f"(({u})*({u}))"
        elif mode == "out":
            t = f"(1-(1-({u}))*(1-({u})))"
        elif mode == "inout":
            t = f"(({u})*({u})*(3-2*({u})))"
        else:
            t = u
        expr = f"if(lt({ft},{b}),{va:.6f}+({vb - va:.6f})*({t}),{expr})"
    return f"if(lt({ft},{vals[0][0]}),{vals[0][1]:.6f},{expr})"


def _mask_expr_anim(c, m: dict, w: int, h: int, off: int) -> str:
    """v0.7.22 动态蒙版：在 geq 里按 T 逐帧插值 mask_x/y/w/h/feather/rot。"""
    ft = f"(T*{_fps()}+{off})"
    cx = _mask_prop_expr(c, "x", ft, float(m.get("x", 0.5) or 0.5), 0.0, 1.0)
    cy = _mask_prop_expr(c, "y", ft, float(m.get("y", 0.5) or 0.5), 0.0, 1.0)
    mw = _mask_prop_expr(c, "w", ft, float(m.get("w", 0.9) or 0.9), 0.02, 1.0)
    mh = _mask_prop_expr(c, "h", ft, float(m.get("h", 0.9) or 0.9), 0.02, 1.0)
    fv = _mask_prop_expr(c, "feather", ft,
                         float(m.get("feather", 0.05) or 0.0), 0.0, 0.5)
    rt = _mask_prop_expr(c, "rot", ft, float(m.get("rot", 0.0) or 0.0), -180.0, 180.0)
    px, py = f"({cx})*{w}", f"({cy})*{h}"
    rw, rh = f"({mw})*{w}/2.0", f"({mh})*{h}/2.0"
    feather = f"max(0,min(0.5,{fv}))"
    f = f"max(1,({feather})*min({rw},{rh})*2)"
    co = f"cos(({rt})*PI/180)"
    si = f"sin(({rt})*PI/180)"
    du = f"(X-({px}))"
    dv = f"(Y-({py}))"
    u = f"(({du})*({co})+({dv})*({si}))"
    v = f"(-({du})*({si})+({dv})*({co}))"
    shape = str(m.get("shape") or "rect")
    if shape == "ellipse":
        d = f"(1-({u})*({u})/({rw})/({rw})" \
            f"-({v})*({v})/({rh})/({rh}))*min({rw},{rh})"
    elif shape == "linear":
        f = f"max(1,({mw})*{w}*0.25)"
        d = u
    elif shape == "round":
        # v0.7.82 圆角矩形（动态版）：半径仍是静态值，宽高跟着关键帧走，
        # 半径按 min(半宽,半高) 归一化后每次用表达式重算，避免变形时圆角变尖。
        _rd = max(0.0, min(0.5, float(m.get("radius", 0.15) or 0.0))) * 2
        rr = f"min(({_rd:.4f})*min({rw},{rh}),min({rw},{rh})*0.999)"
        qu = f"(abs({u})-(({rw})-({rr})))"
        qv = f"(abs({v})-(({rh})-({rr})))"
        d = f"(({rr})-sqrt(max({qu},0)*max({qu},0)+max({qv},0)*max({qv},0))" \
            f"-min(max({qu},{qv}),0))"
    else:
        d = f"min(min({u}+({rw}),({rw})-({u}))," \
            f"min({v}+({rh}),({rh})-({v})))"
    return f"255*max(0,min(1,({d})/({f})))"


def _speed_expr(c, off: int, ofps: int) -> str:
    """变速 setpts 表达式：把「源时间」映射回「片段输出时间」（单位：tick）

    - 常量速度：PTS / speed
    - 曲线：按 SPEED_BLOCKS 段分段匀速，每段线性反解，源帧消耗与 src_frames_at 同口径
    """
    if not getattr(c, "uses_curve", False):
        v = max(SPEED_MIN, float(c.speed))
        return "" if abs(v - 1.0) < 1e-6 else f"(PTS/{v:.4f})"
    dur = max(1, int(c.dur))
    n = SPEED_BLOCKS
    blocks = c.speed_blocks()
    step = dur / n
    src_bounds = [0.0]
    for v in blocks:
        src_bounds.append(src_bounds[-1] + step * v)
    src0 = c.src_frames_at(off) / _fps()          # 本段起点已消耗的源秒数
    out0 = off / _fps()
    tp = f"(PTS/{ofps})"                        # 输入时间（秒）
    expr = None
    for k in range(n - 1, -1, -1):
        v = max(SPEED_MIN, blocks[k])
        body = (f"({k * step / _fps() - out0:.6f}"
                f"+({tp}+{src0:.6f}-{src_bounds[k] / _fps():.6f})/{v:.4f})")
        if k == n - 1:
            expr = body
        else:
            bound = src_bounds[k + 1] / _fps()
            expr = f"if(lt({tp}+{src0:.6f},{bound:.6f}),{body},{expr})"
    return f"({expr})*{ofps}".replace(",", "\\,")


def _voice_ranges(project) -> list[tuple[int, int]]:
    """所有可见人声片段的绝对帧区间，供 BGM 自动闪避使用。"""
    out = []
    for c in project.all_clips():
        if c.track != "voice" or getattr(c, "muted", False) or c.dur <= 0:
            continue
        if not _audible(project, c):
            continue
        out.append((int(c.start), int(c.start + c.dur)))
    out.sort()
    return out


def _a_speed(c, out_frames: int) -> float:
    """片段音频该按多少倍速走 —— 和视频侧 `_speed_expr` 的时间映射同口径。

    常量速度直接用 `c.speed`；曲线变速没有「一个速度」，取这段的平均值
    （源消耗 / 输出帧数）。分段精确会让链条复杂到不可维护，而音频听感上
    平均速度已经能把长度和音画同步锁住，不会越走越散。
    """
    n = max(1, int(out_frames))
    if getattr(c, "uses_curve", False):
        try:
            return max(SPEED_MIN, min(10.0, float(c.src_frames_at(n)) / n))
        except Exception:              # noqa: BLE001
            return 1.0
    try:
        return max(SPEED_MIN, min(10.0, float(getattr(c, "speed", 1.0) or 1.0)))
    except (TypeError, ValueError):
        return 1.0


def _atempo_chain(spd: float) -> list[str]:
    """atempo 单级只吃 0.5–2.0，超出就串联几级（0.1× 要三级）。

    变速不变调 —— 剪映变速也是这样，声音不会跟着变尖。
    """
    v = max(SPEED_MIN, min(10.0, float(spd)))
    steps: list[str] = []
    while v > 2.0001:
        steps.append("atempo=2.000000")
        v /= 2.0
    while v < 0.4999:
        steps.append("atempo=0.500000")
        v /= 0.5
    steps.append(f"atempo={v:.6f}")
    return steps


def _a_take(c, out_frames: int, off: int = 0) -> float:
    """从输出帧 off 起占 out_frames 帧，要从源里取多少秒。

    曲线变速是**非线性**的，所以「从这里往后 n 帧消耗多少源」不能用
    `src_frames_at(n)` —— 那算的是从片段开头往后 n 帧。分段预览会把片段
    从中间切开（off=40、长 80 帧），用错函数就会少取后半段的源，段尾没声音。
    """
    n = max(0, int(out_frames))
    if getattr(c, "uses_curve", False):
        try:
            return float(c.src_frames_at(max(0, int(off)) + n)
                         - c.src_frames_at(max(0, int(off)))) / _fps()
        except Exception:              # noqa: BLE001
            return n / _fps()
    return n * _a_speed(c, n) / _fps()


def _a_seek(c, off_frames: int) -> float:
    """片段内偏移 off_frames（输出帧）对应源里的绝对秒数（含 src_in）。"""
    off = max(0, int(off_frames))
    if getattr(c, "uses_curve", False):
        try:
            base = float(getattr(c, "src_in", 0) or 0)
            return (base + float(c.src_frames_at(off))) / _fps()
        except Exception:              # noqa: BLE001
            return (float(getattr(c, "src_in", 0) or 0) + off) / _fps()
    base = float(getattr(c, "src_in", 0) or 0)
    return (base + off * _a_speed(c, off or 1)) / _fps()


def _audio_steps(c, a_len: int, off: int = 0, start_abs: int | None = None,
                 duck_ranges: list[tuple[int, int]] | None = None,
                 skip_tempo: bool = False) -> list[str]:
    """片段级音频处理：降噪 → 变声 → 音量（含包络）→ 闪避 → 淡入淡出。

    off 是片段在源里的已消耗帧，用于把关键帧曲线换算到当前块。
    start_abs 是本段在整条时间轴上的绝对起点，闪避区间按它折算到本段 t。
    """
    out: list[str] = []
    # 定格：画面停在入点那一帧，声音也不该继续往下念（剪映同）。这就是
    # v0.7.101 修的「画面停住、口播继续」—— 原来 freeze 只停画面，音频照取。
    if getattr(c, "freeze", False):
        return ["volume=0.0000"]
    # 倒放：音画同向。这里在 atrim 之后，段已经裁好，整段反向才是对的。
    if getattr(c, "reverse", False):
        out.append("areverse")
    # 变速：视频侧靠 setpts 拉，音频侧必须靠 atempo 拉（不变调）。原来这里
    # 完全没处理 —— 2× 的画面配 1× 的声音，越想越不同步，还丢掉源的后半段。
    # skip_tempo：曲线变速走 `_audio_chains()` 的分块 atempo，这里不再整体拉一遍。
    if not skip_tempo:
        spd = _a_speed(c, a_len)
        if abs(spd - 1.0) > 1e-4:
            out += _atempo_chain(spd)
    dn = denoise_params(float(getattr(c, "denoise", 0.0) or 0.0))
    if dn:
        nr, nf = dn
        out.append(f"afftdn=nr={nr}:nf={nf}")
    semis = max(PITCH_MIN, min(PITCH_MAX, float(getattr(c, "pitch", 0.0) or 0.0)))
    if abs(semis) >= 0.01:
        ratio = float(2.0 ** (semis / 12.0))
        out += [f"asetrate={48000 * ratio:.2f}", "aresample=48000",
                f"atempo={1.0 / ratio:.6f}"]
    # 声像（v0.7.62）：只衰减对侧声道，同侧不动 → 不会因为 pan 提升而削波。
    # aformat 先把单声道 / 多声道统一成 stereo，pan 里的 c0 / c1 才是左右声道。
    # 注意 pan 的增益必须写在通道前（`0.5*c0`）；写成 `c0*0.5` 会 Syntax error。
    pan = max(-1.0, min(1.0, float(getattr(c, "pan", 0.0) or 0.0)))
    if abs(pan) >= 0.005:
        gl, gr = (1.0, 1.0 + pan) if pan < 0 else (1.0 - pan, 1.0)
        out += ["aformat=channel_layouts=stereo",
                f"pan=stereo|c0={gl:.4f}*c0|c1={gr:.4f}*c1"]
    if getattr(c, "muted", False):
        return out + ["volume=0.0000"]
    kf_gain = _kf_expr(c, "gain", f"(t*{_fps()}+{off})")
    if kf_gain:
        # 关键帧存 dB；ffmpeg volume 的 eval=frame 才能逐帧读 t
        out.append(f"volume={_esc(f'pow(10,({kf_gain})/20)')}:eval=frame")
    else:
        lin = 10 ** (float(c.gain) / 20.0)
        out.append(f"volume={lin:.4f}")
    # BGM 自动闪避：人声区间压到 35%，区间之间回 100%
    if (bool(getattr(c, "duck", False)) and c.track == "bgm"
            and duck_ranges and start_abs is not None):
        expr = "1.0"
        for s, e in duck_ranges:
            ss = max(0.0, (s - start_abs) / _fps())
            ee = max(0.0, (e - start_abs) / _fps())
            if ee <= 0 or ss >= a_len / _fps():
                continue
            expr = f"if(between(t,{ss:.3f},{ee:.3f}),0.35,{expr})"
        if expr != "1.0":
            out.append(f"volume={_esc(expr)}:eval=frame")
    fi = max(0, min(int(getattr(c, "fade_in", 0) or 0), a_len))
    fo = max(0, min(int(getattr(c, "fade_out", 0) or 0), a_len))
    if fi > 0:
        out.append(f"afade=t=in:st=0:d={fi / _fps():.3f}")
    if fo > 0:
        st = max(0.0, (a_len - fo) / _fps())
        out.append(f"afade=t=out:st={st:.3f}:d={fo / _fps():.3f}")
    return out


def _audio_curve_splits(c, a_len: int, a_off: int
                        ) -> list[tuple[float, float, float, float]]:
    """曲线变速按块切开本段音频：[(源起点秒, 源终点秒, 块速度, 输出秒)]。

    视频侧 `_speed_expr()` 是把曲线切成 `SPEED_BLOCKS` 段、每段匀速来回映射源时间，
    这里必须用同一套切法 —— 每块单独 atempo，才谈得上「音画逐块对齐」。
    只在整段取平均速度的话，前快后慢的曲线会出现「开头声音拖、结尾声音赶」，
    长度对得上、听感对不上。源秒是相对输入流起点的（`-ss` 已裁到 a_off）。
    """
    if not getattr(c, "uses_curve", False):
        return []
    # 倒放 / 定格不走分块：倒放要先 areverse 再切（顺序反了边界就错），
    # 定格整段静音（`_audio_steps` 直接返回 volume=0），都没有分块的意义。
    if getattr(c, "reverse", False) or getattr(c, "freeze", False):
        return []
    try:
        blocks = [max(SPEED_MIN, min(10.0, float(v))) for v in c.speed_blocks()]
    except Exception:              # noqa: BLE001
        return []
    n = len(blocks)
    if n < 2:
        return []
    dur = max(1, int(c.dur))
    step = dur / float(n)
    fps = float(_fps())
    try:
        base = float(c.src_frames_at(a_off))
    except Exception:              # noqa: BLE001
        return []
    out: list[tuple[float, float, float, float]] = []
    for j, v in enumerate(blocks):
        b0 = j * step
        b1 = (j + 1) * step if j < n - 1 else float(dur)
        lo = max(b0, float(a_off))
        hi = min(b1, float(a_off + a_len))
        if hi - lo < 0.5:          # 半帧以下的碎块直接并到邻居，省一条支路
            continue
        try:
            s0 = float(c.src_frames_at(lo)) - base
            s1 = float(c.src_frames_at(hi)) - base
        except Exception:          # noqa: BLE001
            return []              # 换算不了就退回整体 atempo，别硬切出错位
        if s1 - s0 < 1e-4:
            continue
        out.append((s0 / fps, s1 / fps, v, (hi - lo) / fps))
    return out


def _audio_chains(c, idx: int, a_len: int, a_off: int, start_abs: int,
                  duck_ranges, tail: str) -> list[str]:
    """片段音频的完整滤镜链（可多条）。`tail` 接在最后一条的末尾。

    常量速度：一条链 —— 取源 → 变速 → 处理。
    曲线变速：`asplit` 到 N 路，每路 atrim 到自己那块源区间 + 自己的 atempo，
    再 `concat` 回一条；这样每一块的声画比都跟视频侧逐块一致。
    """
    splits = _audio_curve_splits(c, a_len, a_off)
    steps = _audio_steps(c, a_len, a_off, start_abs, duck_ranges,
                         skip_tempo=bool(splits))
    if not splits:
        return [f"[{idx}:a]atrim=0:{_a_take(c, a_len, a_off):.3f},asetpts=PTS-STARTPTS,"
                + ",".join(steps) + tail]
    n = len(splits)
    chains = [f"[{idx}:a]asplit={n}" + "".join(f"[cs{k}]" for k in range(n))]
    outs = []
    for k, (s0, s1, spd, o) in enumerate(splits):
        # 每块 atempo 之后 `apad + atrim` 钉死到理论输出时长：atempo 输出按
        # 1024 样本帧对齐，8 块累积下来能差到 0.1 s（实测 beep 越往后越早），
        # 钉一下误差就锁在单块内、不再顺延。
        seg = (f"atrim={s0:.4f}:{s1:.4f},asetpts=PTS-STARTPTS,"
               + ",".join(_atempo_chain(spd))
               + f",apad,atrim=0:{o:.4f},asetpts=PTS-STARTPTS")
        chains.append(f"[cs{k}]{seg}[co{k}]")
        outs.append(f"co{k}")
    chains.append("".join(f"[{t}]" for t in outs)
                  + f"concat=n={n}:v=0:a=1," + ",".join(steps) + tail)
    return chains


def plain_preview_src(project):
    """v0.8.9：整条时间线只有一段、且这段没有任何效果时，直接播源文件。

    为什么要这条快路：合成要把整条片重编码一遍（1080p/30fps 实测约 4 倍实时，
    20 秒片要渲 4 秒），而「刚导入一段素材、按空格」是最常见的第一次预览，
    用户体感就是"导入之后预览特别慢"。这种情况下画面 = 源片，没有任何一步
    需要 ffmpeg，直接交给播放器即可。

    判据全部保守，任何一项不确定就走合成，绝不为了快把效果漏掉：
    - 时间线只有一条 clip，在 V1、起点 0；
    - 这条 clip 所有字段都等于默认值（调色 / 特效 / 文字 / 变速 / 蒙版 / 关键帧 /
      美颜 / 边框…用 dataclass 默认实例逐项比，新增字段自动被覆盖到）；
    - 工程画布尺寸 == 源片显示尺寸；工程 fps == 源片帧率；
    - 片段时长 == 源片整段（没裁头尾）。
    返回可直接播放的 Path，否则 None。
    """
    import dataclasses

    from ..io import probe as io_probe
    from ..model.project import Clip

    try:
        clips = project.all_clips()
    except Exception:                              # noqa: BLE001
        return None
    if len(clips) != 1:
        return None
    c = clips[0]
    if c.track != "video" or not getattr(c, "src", ""):
        return None
    if int(c.start) != 0:
        return None
    ref = Clip(id=c.id, name=c.name, start=c.start, dur=c.dur, src=c.src, track=c.track)
    for f in dataclasses.fields(Clip):
        if getattr(c, f.name, None) != getattr(ref, f.name):
            return None
    pfps = int(getattr(project, "fps", 0) or 25)
    try:
        info = io_probe.probe(str(c.src), fps=pfps)
    except Exception:                              # noqa: BLE001
        return None
    W, H = canvas_of(project)
    if (int(info.w), int(info.h)) != (int(W), int(H)):
        return None
    if abs(float(info.fps or 0) - float(pfps)) > 0.01:
        return None
    if int(c.dur) != int(info.dur):
        return None
    path = Path(str(c.src))
    return path if path.exists() else None


class Compositor(QObject):
    progress = Signal(int)          # 0–100
    finished = Signal(str)          # 输出文件路径
    failed = Signal(str)            # 错误文本
    seg_ready = Signal(str)         # v0.8.18 边渲边播：某一块已落盘，可以直接装进 mpv

    def __init__(self, root: Path, cache_dir: Path | None = None, parent=None):
        super().__init__(parent)
        self.root = Path(root)
        self.cache_dir = Path(cache_dir or (self.root / "runtime" / "cache"))
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.seg_dir = self.cache_dir / "segments"
        self.seg_dir.mkdir(parents=True, exist_ok=True)
        self._proc: QProcess | None = None
        self._total_us = 0
        self._last_out: Path | None = None
        self._probe_cache: dict[str, dict] = {}
        self._job: dict | None = None    # 分段渲染任务（块列表 / 进度 / 阶段）
        # v0.7.8：预览读代理（960×540），导出永远原片
        self.proxy_enabled = True
        self.proxy_height = proxy_mod.PROXY_HEIGHT
        self.proxy_crf = proxy_mod.PROXY_CRF

    def set_proxy_spec(self, height: int | None = None, crf: int | None = None):
        """v0.7.24：切换预览代理规格（工程级），下一次取源即生效"""
        if height is not None:
            self.proxy_height = max(240, min(1080, int(height)))
        if crf is not None:
            self.proxy_crf = max(16, min(34, int(crf)))

    def preview_src(self, p: Path) -> Path:
        """预览用源：有代理且开着就用代理，否则原片"""
        if not self.proxy_enabled:
            return p
        hit = proxy_mod.ready(p, self.cache_dir, self.proxy_height, self.proxy_crf)
        return hit or p

    # ---------- 探测 ----------
    @staticmethod
    def _is_still(path) -> bool:
        """单帧图（贴纸 / 图形 / PNG 素材）：输入要 -loop 1，也不做代理。"""
        try:
            return Path(str(path)).suffix.lower() in STILL_EXTS
        except (TypeError, ValueError):
            return False

    def _tw_paths(self, c) -> list:
        """v0.7.47 逐字（打字机 / 逐字飞入）：这段花字要不要拆成多层。

        只在「整段可见、无蒙版 / 无混合 / 非定格倒放变速」时生效 —— 这些组合
        每层都要重算一遍，不值当，退回整行静态（配合 anim_in 走逐字档时
        不做任何 kf，等于直接显示）。
        """
        wa = getattr(c, "sticker", None) or {}
        if str(wa.get("kind") or "") != "wordart":
            return []
        if str(wa.get("anim_in") or "") not in ("typewriter", "char_rise"):
            return []
        if getattr(c, "mask", None) or c.is_matte:
            return []
        if str(getattr(c, "blend", "") or "") not in ("", "normal", "正常"):
            return []
        if c.freeze or c.reverse or c.speed_pts or abs(float(c.speed) - 1.0) > 1e-6:
            return []
        try:
            from app.engine import wordart
            return [p for p in wordart.render_chars(wa, self.root) if p and Path(p).exists()]
        except Exception:
            return []

    def _pz_pieces(self, c) -> list:
        """v0.7.66 逐字缩放：每层一张贴合字形的小图（各自围绕自身中心放大）。

        这里不做 kf，缩放交给 ffmpeg 的 scale eval=frame 按 t 逐帧算。
        """
        wa = getattr(c, "sticker", None) or {}
        if str(wa.get("kind") or "") != "wordart":
            return []
        if str(wa.get("anim_in") or "") != "char_zoom":
            return []
        if getattr(c, "mask", None) or c.is_matte:
            return []
        if str(getattr(c, "blend", "") or "") not in ("", "normal", "正常"):
            return []
        if c.freeze or c.reverse or c.speed_pts or abs(float(c.speed) - 1.0) > 1e-6:
            return []
        try:
            from app.engine import wordart
            return [p for p in wordart.render_pieces(wa, self.root)
                    if p and Path(p[0]).exists()]
        except Exception:
            return []

    def probe(self, path: str | Path) -> dict:
        p = str(Path(path).resolve())
        if p in self._probe_cache:
            return self._probe_cache[p]
        info = {"w": 0, "h": 0, "dur": 0.0, "audio": False}
        try:
            r = _run(
                ["ffprobe", "-v", "error", "-show_entries",
                 "stream=codec_type,width,height,duration:"
                 "stream_side_data=rotation:stream_tags=rotate", "-of", "json", p],
                capture_output=True, text=True, timeout=20)
            data = json.loads(r.stdout or "{}")
            for s in data.get("streams", []):
                if s.get("codec_type") == "video":
                    w, h = int(s.get("width") or 0), int(s.get("height") or 0)
                    if _stream_rotation(s) in (90, 270):
                        w, h = h, w       # ffmpeg 会自动旋转，按显示尺寸排版
                    info["w"], info["h"] = w, h
                    info["dur"] = float(s.get("duration") or 0)
                elif s.get("codec_type") == "audio":
                    info["audio"] = True
        except Exception:
            pass
        self._probe_cache[p] = info
        return info

    # ---------- 缓存 ----------
    def _resolve(self, src: str) -> Path | None:
        if not src:
            return None
        p = Path(src)
        if not p.is_absolute():
            p = self.root / src
        return p if p.exists() else None

    def signature(self, project) -> str:
        key = {
            "engine": ENGINE_TAG,
            # v0.7.98 调色 / 美颜的强度曲线换了（前段更灵敏），同一组参数渲出来的画面
            # 和旧缓存不是一回事，必须换 key 才不会命中旧片
            "grade_curve": 2,
            # v0.8.17 预览档换了输出尺寸/编码器：旧缓存是 1080p 软编的，不能命中
            "preview": [list(preview_plan(*canvas_of(project)) or []), preview_codec()],
            "canvas": list(canvas_of(project)),
            "bg": [bg_fill_of(project),
                   str(getattr(project, "bg_color", "#ffffff") or "#ffffff"),
                   round(float(getattr(project, "bg_blur", 28.0) or 28.0), 1)],
            "fps": int(project.fps or FPS),
            "master": round(float(getattr(project, "master_db", 0.0) or 0.0), 2),
            "tracks": [[t.tag, bool(getattr(t, "hidden", False)),
                        bool(getattr(t, "muted", False))] for t in project.tracks],
            "clips": [
                [c.track, round(c.start), round(c.dur), round(c.src_in),
                 self._rel(c.visual_src()), c.x, c.y, round(c.scale, 4), round(c.rot, 3),
                 str((c.matte or {}).get("key") or ""), bool(getattr(c, "interp", False)),
                 str((getattr(c, "stab", None) or {}).get("key") or ""),   # v0.7.67 防抖
                 round(c.opacity, 3), round(c.speed, 3), round(c.gain, 2),
                 tuple(round(float(v), 3) for v in (c.speed_pts or [])),
                 tuple(round(float(v), 4) for v in (getattr(c, "speed_pos", None) or [])),
                 c.xfade, c.xfade_dur, tuple(c.fx_items()), c.blend,
                 round(float(c.brightness), 2), round(float(c.contrast), 3),
                 round(float(c.saturation), 3), round(float(c.temp), 2),
                 round(float(getattr(c, "gamma", 1.0)), 3),
                 round(float(getattr(c, "tint", 0.0)), 2),
                 round(float(getattr(c, "sharp", 0.0)), 2),
                 bool(c.muted), int(c.fade_in), int(c.fade_out),
                 round(float(getattr(c, "denoise", 0.0)), 1),
                 round(float(getattr(c, "pitch", 0.0)), 2),
                 round(float(getattr(c, "pan", 0.0) or 0.0), 3),
                 bool(c.flip_h), bool(c.flip_v), bool(c.reverse), bool(c.freeze),
                 c.kf or {}, c.mask or {}, c.crop or {}, bool(getattr(c, "duck", False)),
                 str(getattr(c, "lut", "") or ""), round(float(getattr(c, "lut_mix", 1.0) or 0), 3),
                 (c.chroma or {}),
                 round(float(getattr(c, "hue", 0.0)), 2),
                 round(float(getattr(c, "hsl_sat", 0.0)), 2),
                 round(float(getattr(c, "hsl_light", 0.0)), 2),
                 (getattr(c, "hsl7", None) or {}),
                 (getattr(c, "wheels", None) or {}),
                 (getattr(c, "curves", None) or {}),
                 (getattr(c, "huesat", None) or {}),      # v0.7.60 色相饱和度曲线
                 # v0.7.81 美颜 / v0.7.89 美体：整段静态强度，改了必须换缓存
                 round(float(getattr(c, "beauty_smooth", 0.0) or 0.0), 1),
                 round(float(getattr(c, "beauty_whiten", 0.0) or 0.0), 1),
                 round(float(getattr(c, "beauty_rosy", 0.0) or 0.0), 1),
                 bool(getattr(c, "beauty_face_on", True)),
                 round(float(getattr(c, "body_slim", 0.0) or 0.0), 1),
                 round(float(getattr(c, "body_eye", 0.0) or 0.0), 1),
                 round(float(getattr(c, "body_leg", 0.0) or 0.0), 1),
                 round(float(getattr(c, "body_leg_y", 0.55) or 0.55), 3),
                 str(getattr(c, "body_face", "") or ""),
                 # v0.7.100 签名补漏：这几项都会改画面，不进 key 就会命中旧缓存
                 bool(getattr(c, "disabled", False)),
                 bool(getattr(c, "border_on", False)),
                 round(float(getattr(c, "border_w", 0.0) or 0.0), 1),
                 str(getattr(c, "border_color", "") or ""),
                 bool(getattr(c, "shadow_on", False)),
                 round(float(getattr(c, "shadow_blur", 0.0) or 0.0), 1),
                 round(float(getattr(c, "shadow_dx", 0.0) or 0.0), 1),
                 round(float(getattr(c, "shadow_dy", 0.0) or 0.0), 1),
                 round(float(getattr(c, "shadow_opacity", 0.0) or 0.0), 1),
                 str(getattr(c, "shadow_color", "") or ""),
                 str(getattr(c, "kf_ease", "linear")),
                 _sigjson(getattr(c, "multicam", None)),
                 _sigjson(getattr(c, "compound", None)),
                 _sigjson(getattr(c, "sticker", None)),
                 int((c.sticker or {}).get("fade_in") or 0),
                 int((c.sticker or {}).get("fade_out") or 0)]   # v0.7.44 花字淡入淡出进签名
                for c in project.all_clips()
                if c.track in VIDEO_KINDS + AUDIO_KINDS and self._resolve(c.src)
            ],
            # 调整层不绑 src，必须像字幕一样单独进 key
            "adjustments": [_adjust_key(c) for c in project.all_clips()
                            if c.track == ADJUST_KIND],
            # 字幕没有 src，必须单独进 key —— 否则改一句台词 sig 不变，会命中旧缓存
            "captions": [
                [round(c.start), round(c.dur), c.name, c.x, c.y,
                 round(c.scale, 4), round(c.opacity, 3), c.text or {}]
                for c in project.all_clips()
                if c.track == CAPTION_KIND and (c.name or "").strip()
            ],
        }
        return hashlib.sha1(
            json.dumps(key, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]

    def _rel(self, src: str) -> str:
        p = self._resolve(src)
        if p is None:
            return ""
        try:
            return str(p.relative_to(self.root)).replace("\\", "/")
        except ValueError:
            return str(p)

    def cache_path(self, project) -> Path:
        return self.cache_dir / f"preview_{self.signature(project)}.mp4"

    def ass_path(self, project) -> Path:
        return self.cache_dir / f"preview_{self.signature(project)}.ass"

    def cached(self, project) -> Path | None:
        p = self.cache_path(project)
        return p if p.exists() and p.stat().st_size > 1024 else None

    # ---------- 分段缓存 ----------
    def _mix_clips(self, project) -> list:
        """进混音的片段：音频轨 + 复合/多机位，再加视频轨自带原声。

        视频片段的原声跟着画面走，剪映里不单独成段，所以这里直接从 V 轨
        片段抽声；但若同源同区间的音频轨片段已经存在（用户点过「分离音频」
        或旧工程自动铺过原声），跳过，避免同一段声音叠两遍。
        """
        out, spans = [], []
        for c in project.all_clips():
            embedded = bool(getattr(c, "compound", None) or getattr(c, "multicam", None))
            if c.track in AUDIO_KINDS or embedded:
                out.append(c)
                if c.src:
                    spans.append((_norm_src(c.src), int(c.start),
                                  int(c.start + c.dur)))
        for c in project.all_clips():
            if c.track not in VIDEO_KINDS:
                continue
            if getattr(c, "compound", None) or getattr(c, "multicam", None):
                continue
            if not c.src:
                continue
            p = self._resolve(c.src)
            if p is None or not self.probe(p)["audio"]:
                continue
            a, b, key = int(c.start), int(c.start + c.dur), _norm_src(c.src)
            if any(k == key and s < b and e > a for k, s, e in spans):
                continue
            out.append(c)
        return out

    def _has_audio(self, project) -> bool:
        for c in self._mix_clips(project):
            if not _audible(project, c):
                continue
            p = self._resolve(c.src)
            if p is not None and self.probe(p)["audio"]:
                return True
        return False

    def _fade_spans(self, project) -> list[tuple[int, int]]:
        """不能切的帧区间：每条视频轨上片段的淡入 / 淡出窗口。

        切在淡入淡出中间会让后一块的片段从"淡入已完成"处开始，
        而 ffmpeg 的 fade 不接受负 st（实测报 out of range），
        所以切点必须避开这些窗口，而不是靠滤镜补。
        """
        spans: list[tuple[int, int]] = []
        for layer in VIDEO_KINDS:
            prev = None
            for c in sorted([x for x in project.all_clips() if x.track == layer],
                            key=lambda x: x.start):
                if prev is not None and prev.xfade_dur > 0:
                    d = min(prev.xfade_dur, c.dur)
                    if d > 0:
                        spans.append((c.start, c.start + d))
                if c.xfade_dur > 0:
                    d = min(c.xfade_dur, c.dur)
                    if d > 0:
                        spans.append((c.start + c.dur - d, c.start + c.dur))
                prev = c
        # 音频片段自带的淡入 / 淡出同样不能被切点劈开：每块都是从 atrim 后的 0 秒
        # 重新起 fade，切在窗口中间会让音量突然跳回去。视频片段的原声也跟着
        # 片段走同一条 fade，所以 V 轨也要算进来。
        for c in project.all_clips():
            if (c.track not in AUDIO_KINDS and c.track not in VIDEO_KINDS
                    and not (getattr(c, "compound", None)
                             or getattr(c, "multicam", None))):
                continue
            fi = int(getattr(c, "fade_in", 0) or 0)
            fo = int(getattr(c, "fade_out", 0) or 0)
            if fi > 0:
                spans.append((c.start, min(c.end, c.start + fi)))
            if fo > 0:
                spans.append((max(c.start, c.end - fo), c.end))
        return spans

    def cut_points(self, project, seg: int = SEG_FRAMES) -> list[int]:
        """每 seg 帧一个切点，逐点避让淡入淡出窗口。返回 [0, ..., total]。

        v0.8.19：切点改成**贴着理想网格走**（第 k 刀 = k×seg），避让只挪这一刀、
        挪完不累积。以前是 `t = cuts[-1] + seg` 顺推，某一刀为躲 fade 窗口往后
        挪 15 帧，后面每一刀都跟着挪 —— 实测 68.8 s 工程从第 6 段起全部 +15 帧，
        于是「片尾追加一段素材」「只改中段一个参数」这类改动会连带把后面所有
        分段缓存判成失效（区间变了 → 段签名变了），白重渲。
        """
        total = max(1, int(project.duration))
        spans = self._fade_spans(project)
        cuts = [0]
        k = 1
        while True:
            t = k * seg               # 理想网格：每刀都从网格起算，不跟着上一刀漂
            if t >= total:
                break
            for _ in range(8):        # 最多躲八次，防某些片段淡出窗口首尾相接时死循环
                hit = [b for (a, b) in spans if a <= t < b]
                if not hit:
                    break
                t = max(hit)
            if t >= total:
                break
            if t - cuts[-1] < 8:      # 躲出来只剩个碎块：这一刀不要，下一刀仍回网格
                k += 1
                continue
            cuts.append(t)
            k += 1
        if len(cuts) > 1 and total - cuts[-1] < 8:
            cuts.pop()                # 末尾小尾巴并进最后一块
        cuts.append(total)
        return cuts

    def seg_signature(self, project, t0: int, t1: int) -> str:
        def ov(c):
            return c.start < t1 and c.start + c.dur > t0

        key = {
            "engine": ENGINE_TAG,
            "preview": [list(preview_plan(*canvas_of(project)) or []), preview_codec()],
            "canvas": list(canvas_of(project)),
            "bg": [bg_fill_of(project),
                   str(getattr(project, "bg_color", "#ffffff") or "#ffffff"),
                   round(float(getattr(project, "bg_blur", 28.0) or 28.0), 1)],
            "fps": int(project.fps or FPS),
            "master": round(float(getattr(project, "master_db", 0.0) or 0.0), 2),
            "win": [int(t0), int(t1)],
            "tracks": [[t.tag, bool(getattr(t, "hidden", False)),
                        bool(getattr(t, "muted", False))] for t in project.tracks],
            "clips": [
                [c.track, round(c.start), round(c.dur), round(c.src_in),
                 self._rel(c.visual_src()), c.x, c.y, round(c.scale, 4), round(c.rot, 3),
                 str((c.matte or {}).get("key") or ""), bool(getattr(c, "interp", False)),
                 str((getattr(c, "stab", None) or {}).get("key") or ""),   # v0.7.67 防抖
                 round(c.opacity, 3), round(c.speed, 3), round(c.gain, 2),
                 tuple(round(float(v), 3) for v in (c.speed_pts or [])),
                 tuple(round(float(v), 4) for v in (getattr(c, "speed_pos", None) or [])),
                 c.xfade, c.xfade_dur, tuple(c.fx_items()), c.blend,
                 round(float(c.brightness), 2), round(float(c.contrast), 3),
                 round(float(c.saturation), 3), round(float(c.temp), 2),
                 round(float(getattr(c, "gamma", 1.0)), 3),
                 round(float(getattr(c, "tint", 0.0)), 2),
                 round(float(getattr(c, "sharp", 0.0)), 2),
                 bool(c.muted), int(c.fade_in), int(c.fade_out),
                 round(float(getattr(c, "denoise", 0.0)), 1),
                 round(float(getattr(c, "pitch", 0.0)), 2),
                 round(float(getattr(c, "pan", 0.0) or 0.0), 3),
                 bool(c.flip_h), bool(c.flip_v), bool(c.reverse), bool(c.freeze),
                 c.kf or {}, c.mask or {}, c.crop or {}, bool(getattr(c, "duck", False)),
                 str(getattr(c, "lut", "") or ""), round(float(getattr(c, "lut_mix", 1.0) or 0), 3),
                 (c.chroma or {}),
                 round(float(getattr(c, "hue", 0.0)), 2),
                 round(float(getattr(c, "hsl_sat", 0.0)), 2),
                 round(float(getattr(c, "hsl_light", 0.0)), 2),
                 (getattr(c, "hsl7", None) or {}),
                 (getattr(c, "wheels", None) or {}),
                 (getattr(c, "curves", None) or {}),
                 (getattr(c, "huesat", None) or {}),      # v0.7.60 色相饱和度曲线
                 # v0.7.81 美颜 / v0.7.89 美体：整段静态强度，改了必须换缓存
                 round(float(getattr(c, "beauty_smooth", 0.0) or 0.0), 1),
                 round(float(getattr(c, "beauty_whiten", 0.0) or 0.0), 1),
                 round(float(getattr(c, "beauty_rosy", 0.0) or 0.0), 1),
                 bool(getattr(c, "beauty_face_on", True)),
                 round(float(getattr(c, "body_slim", 0.0) or 0.0), 1),
                 round(float(getattr(c, "body_eye", 0.0) or 0.0), 1),
                 round(float(getattr(c, "body_leg", 0.0) or 0.0), 1),
                 round(float(getattr(c, "body_leg_y", 0.55) or 0.55), 3),
                 str(getattr(c, "body_face", "") or ""),
                 # v0.7.100 签名补漏：这几项都会改画面，不进 key 就会命中旧缓存
                 bool(getattr(c, "disabled", False)),
                 bool(getattr(c, "border_on", False)),
                 round(float(getattr(c, "border_w", 0.0) or 0.0), 1),
                 str(getattr(c, "border_color", "") or ""),
                 bool(getattr(c, "shadow_on", False)),
                 round(float(getattr(c, "shadow_blur", 0.0) or 0.0), 1),
                 round(float(getattr(c, "shadow_dx", 0.0) or 0.0), 1),
                 round(float(getattr(c, "shadow_dy", 0.0) or 0.0), 1),
                 round(float(getattr(c, "shadow_opacity", 0.0) or 0.0), 1),
                 str(getattr(c, "shadow_color", "") or ""),
                 str(getattr(c, "kf_ease", "linear")),
                 _sigjson(getattr(c, "multicam", None)),
                 _sigjson(getattr(c, "compound", None)),
                 _sigjson(getattr(c, "sticker", None)),
                 int((c.sticker or {}).get("fade_in") or 0),
                 int((c.sticker or {}).get("fade_out") or 0)]   # v0.7.44 花字淡入淡出进签名
                for c in project.all_clips()
                if c.track in VIDEO_KINDS + AUDIO_KINDS and self._resolve(c.src) and ov(c)
            ],
            "adjustments": [_adjust_key(c) for c in project.all_clips()
                            if c.track == ADJUST_KIND and ov(c)],
            "captions": [
                [round(c.start), round(c.dur), c.name, c.x, c.y,
                 round(c.scale, 4), round(c.opacity, 3), c.text or {}]
                for c in project.all_clips()
                if c.track == CAPTION_KIND and (c.name or "").strip() and ov(c)
            ],
        }
        return hashlib.sha1(
            json.dumps(key, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]

    def seg_path(self, project, t0: int, t1: int) -> Path:
        return self.seg_dir / f"seg_{self.seg_signature(project, t0, t1)}.mp4"

    def plan(self, project, force: bool = False) -> list[dict]:
        """切点 + 每块落盘路径 + 是否命中。改一段只影响覆盖它的那一块。"""
        cuts = self.cut_points(project)
        out = []
        for a, b in zip(cuts, cuts[1:]):
            p = self.seg_path(project, a, b)
            ok = (not force) and p.exists() and p.stat().st_size > 1024
            out.append({"t0": a, "t1": b, "path": p, "hit": ok})
        return out

    # ---------- 过滤器图 ----------
    def build_cmd(self, project, out: Path | None = None, profile: str = "preview",
                  ass_out: Path | None = None, crf: int | None = None,
                  abitrate: int | None = None, gop: int | None = None,
                  window: tuple[int, int] | None = None,
                  canvas: tuple[int, int] | None = None,
                  out_fps: int | None = None,
                  codec: str | None = None, vbitrate: float | None = None,
                  asr: int = 48000, ach: int = 2,
                  burn_sub: bool = True, audio_on: bool = True,
                  still: bool = False, gif: tuple[int, int] | None = None,
                  proxy: bool | None = None, loudnorm: bool = False,
                  loud_i: float = -14.0) -> list[str]:
        """profile: preview（代理片/快）/ export（H.264 成片）/ export_hevc

        crf / abitrate / gop 只在成片档生效：None 时用该档的默认值，
        所以「菜单快捷导出」和「参数面板导出」走的是同一条链路，只是显式覆盖。

        window=(t0, t1) 只渲这一段的帧（分段缓存用）：每个输入按窗口 seek，
        时间戳仍是整条时间轴绝对值，出口再 trim + 归零。window=None 输出整条。

        canvas=(w,h) / out_fps：只影响成片画布与输出帧率。时间轴帧号按
        `project.fps` 解释，帧→秒的换算一律走 `_fps()`，out_fps 只做最终重采样，
        否则 30fps 导出会把工程时间轴拉长。

        v0.6.3 新增（对齐剪映导出面板）：
        codec = h264 / hevc / h264_nvenc / hevc_nvenc（None 时按 profile 推）；
        vbitrate 给了就是自定义平均码率（Mbps），否则走 CRF/CQ 恒定质量；
        asr / ach = 输出采样率与声道数；burn_sub=False 不烧字幕；
        audio_on=False 只出画面（-an）。
        v0.7.6 新增：
        still=True 只出 1 帧图（封面 / 缩略图，PNG 直接落盘，不写编码参数）；
        gif=(宽, 帧率) 走 palettegen/paletteuse 出 GIF，无音轨、无限循环。
        proxy：v0.7.8 预览代理开关；None = 按实例设置（默认开），且仅 profile=preview
        且不是 still/gif 时生效。导出/封面/GIF 必须显式 False。
        """
        use_proxy = (self.proxy_enabled if proxy is None else bool(proxy))
        use_proxy = use_proxy and profile == "preview" and not still and not gif
        _set_project_fps(project)
        # v0.7.40：画布默认跟工程走（竖屏 / 方形 / 宽银幕），显式 canvas 只用于
        # 封面、GIF、复合片段这类"另行指定尺寸"的场景。
        W, H = (int(canvas[0]), int(canvas[1])) if canvas else canvas_of(project)
        # v0.8.17 预览提速两条路，按时间轴内容自动选：
        #   路 A（首选）合成就按预览尺寸做 —— 几何、overlay、字幕全按小画布算，
        #        不白干一遍 1080p 再缩回去；实测 8.6s 片 2.63s → 1.4s。
        #   路 B（回退）蒙版 / 抠像 / 花字这类按画布预先栅格化的 PNG 一改小就对不上，
        #        这时仍按原尺寸合成，只在出口压一次 scale。
        # still（证据图/封面/缩略图）、gif、显式 canvas（复合片段等）一律不参与。
        _pv = preview_plan(W, H) if (profile == "preview" and not still and not gif
                                     and canvas is None) else None
        pv = None
        if _pv and _lowres_ok(project):
            W, H = _pv          # 路 A：整条链路直接按预览尺寸算，出口不再缩
        else:
            pv = _pv            # 路 B：原尺寸合成，出口 scale 一次
        # v0.8.28：片段的 x,y 存的是"工程画布像素"。v0.8.17 起预览档按 720 直接合成，
        # 画布一缩，x,y 还是原值 —— 预览里画中画/花字会比成片偏右下（1080 画布上 x=200，
        # 720 预览里仍是 200，按比例应是 133），所见非所得。这里统一换算一次：
        # 缩放系数 1 的场合（导出 / 静帧 / 封面 / 画布没变）行为完全不变。
        _cw, _ch = canvas_of(project)
        _sx = (W / float(_cw)) if _cw else 1.0
        _sy = (H / float(_ch)) if _ch else 1.0

        def _ox(c):
            return float(c.x) * _sx

        def _oy(c):
            return float(c.y) * _sy

        bg_kind = bg_fill_of(project)
        bg_col = "black"
        if bg_kind == "color":
            hexv = str(getattr(project, "bg_color", "#ffffff") or "#ffffff").lstrip("#")
            if len(hexv) == 6:
                try:
                    int(hexv, 16)
                    bg_col = f"0x{hexv.upper()}"
                except ValueError:
                    bg_col = "black"
        blur_sigma = max(2.0, min(80.0, float(getattr(project, "bg_blur", 28.0) or 28.0)))
        ofps = int(out_fps or _fps())
        full = max(1, int(project.duration))
        if window:
            t0, t1 = max(0, int(window[0])), int(window[1])
            t0 = min(t0, full)
            t1 = max(t0 + 1, min(t1, full))
        else:
            t0, t1 = 0, full
        span = t1 - t0
        out = Path(out or self.cache_path(project))
        args = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                "-progress", "pipe:1", "-nostats",
                "-f", "lavfi",
                "-i", f"color=c={bg_col}:s={W}x{H}:r={ofps}:d={span / _fps():.3f}"]

        chains, inputs, aidx = [], [], 1
        base_tag = "b0"
        # 底图从 0 起 PTS，抬到窗口起点，和其他片段的绝对时间戳对齐
        if t0:
            chains.append(f"[0:v]format=rgba,setpts=PTS+{t0 / _fps():.4f}/TB[{base_tag}]")
        else:
            chains.append(f"[0:v]format=rgba[{base_tag}]")
        overlays = []           # (src_index_or_tag, x, y, mode, enable, layer)

        # 视频层：V1 在下、V2 在上
        for layer in ("video", "overlay"):
            prev_c = None       # 同轨上一段成功入链的片段（决定本段要不要淡入）
            layer_list = sorted([x for x in project.all_clips() if x.track == layer],
                                key=lambda x: x.start)
            for n_idx, c in enumerate(layer_list):
                p = self._resolve(c.visual_src())
                if p is None:
                    prev_c = c
                    continue
                if use_proxy:
                    # v0.7.42：贴纸 / 图形是单帧 PNG，不做代理（转成视频反而更慢）
                    p = p if self._is_still(p) else self.preview_src(p)
                info = self.probe(p)
                if not info["w"]:
                    prev_c = c
                    continue
                # 轨道头「眼睛」关掉：这条轨的画面不进成片（时间轴照旧可编辑）
                if not _visible(project, c):
                    prev_c = None
                    continue
                # 本块内可见的区间：整条模式（window=None）就是片段自己整段
                seg_a = max(c.start, t0)
                seg_b = min(c.start + c.dur, t1)
                if seg_b <= seg_a:
                    prev_c = c
                    continue
                off = seg_a - c.start          # 片段自身已被块起点吃掉多少帧
                # 变速后，时间轴帧数 ≠ 源帧数：按曲线积分换算出本段要读的源区间
                s0 = c.src_frames_at(off)
                s1 = c.src_frames_at(off + (seg_b - seg_a))
                ss = max(0.0, (c.src_in + s0) / _fps())
                take = max(0.01, (s1 - s0) / _fps())
                # ---- v0.7.47 逐字（打字机）：一段花字拆成 N 层，各一条 input ----
                # 每层都是整行画布的同尺寸图（只保留"到本层为止"的字形），
                # 位置 / 缩放沿用整行的几何，靠 overlay 的 enable 按时间依次现身。
                # v0.7.48「逐字飞入」在同一通道上加：每层出现时自己从下方淡入上浮，
                # 淡入用 fade=alpha，上浮用 overlay 的 y 表达式（y 支持 t）。
                tw = self._tw_paths(c) if layer == "overlay" else []
                # v0.7.66 逐字缩放：每层是贴合字形的小图，围绕自身中心从 40% 弹到 100%
                pz = self._pz_pieces(c) if layer == "overlay" else []
                if pz:
                    wa_spec = getattr(c, "sticker", None) or {}
                    fit_t = min(W / info["w"], H / info["h"])
                    sc_t = max(0.02, float(c.scale))
                    cx_t = (W - info["w"] * fit_t * sc_t) / 2.0
                    cy_t = (H - info["h"] * fit_t * sc_t) / 2.0
                    n_z = len(pz)
                    try:
                        total_z = int(round(float(wa_spec.get("anim_dur", 0.3)) * _fps()))
                    except (TypeError, ValueError):
                        total_z = int(round(0.3 * _fps()))
                    total_z = max(n_z, min(total_z, max(1, c.dur - 1)))
                    # v0.7.73 逐字间隔可调：给了 char_gap 就按它铺，否则按总时长均分
                    gap_z, total_z = _char_gap_frames(wa_spec, n_z, total_z, _fps())
                    fd_z = max(3, min(gap_z, 12))
                    _fo_z = max(0, int(wa_spec.get("fade_out") or 0))
                    z0 = max(0.05, 1.0 - (1.0 - ZOOM_CHAR_FROM) * _wan.amt(wa_spec))
                    for k, (cp, pcx, pcy, pw, ph) in enumerate(pz):
                        args += ["-loop", "1", "-framerate", f"{_fps()}",
                                 "-t", f"{take:.3f}", "-i", str(cp)]
                        ii = aidx
                        aidx += 1
                        inputs.append(str(cp))
                        tk = f"z{ii}t{k}"
                        st_f = c.start + gap_z * k
                        st_rel = (st_f - seg_a) / _fps()
                        t0z = max(0.0, st_rel)
                        kk = (f"({z0:g}+{(1.0 - z0):g}*"
                              f"min(1,max(0,(t-{t0z:.4f})/{fd_z / _fps():.4f})))")
                        tailk = [f"colorchannelmixer=aa="
                                 f"{max(0.0, min(1.0, c.opacity)):.3f}"]
                        if st_rel >= 0:
                            tailk.append(f"fade=t=in:st={st_rel:.3f}:"
                                         f"d={fd_z / _fps():.3f}:alpha=1")
                        if _fo_z:
                            d_o = min(_fo_z, c.dur) / _fps()
                            st_out = c.dur / _fps() - d_o - off / _fps()
                            if 0 <= st_out < take - 1e-6:
                                tailk.append(f"fade=t=out:st={st_out:.3f}:"
                                             f"d={d_o:.3f}:alpha=1")
                        tailk.append(f"setpts=PTS+{seg_a / _fps():.4f}/TB")
                        sw_z = max(2.0, pw * fit_t * sc_t)
                        sh_z = max(2.0, ph * fit_t * sc_t)
                        chains.append(
                            f"[{ii}:v]fps={ofps},setsar=1,setpts=PTS-STARTPTS,"
                            f"scale=w='{sw_z:.3f}*{kk}':h='{sh_z:.3f}*{kk}':eval=frame,"
                            f"format=yuva420p,"
                            + ",".join(tailk) + f"[{tk}]")
                        en = "" if k == 0 else f"gte(t,{st_f / _fps():.4f})"
                        ccx = cx_t + _ox(c) + pcx * fit_t * sc_t
                        ccy = cy_t + _oy(c) + pcy * fit_t * sc_t
                        overlays.append((tk, f"{ccx:.2f}-overlay_w/2",
                                         f"{ccy:.2f}-overlay_h/2", "", en, _layer_of(c)))
                    prev_c = c
                    continue
                if tw:
                    wa_spec = getattr(c, "sticker", None) or {}
                    fly = str(wa_spec.get("anim_in") or "") == "char_rise"
                    fit_t = min(W / info["w"], H / info["h"])
                    sc_t = max(0.02, float(c.scale))
                    sw_t = _r2(max(2.0, info["w"] * fit_t * sc_t))
                    sh_t = _r2(max(2.0, info["h"] * fit_t * sc_t))
                    cx_t = (W - sw_t) / 2.0 if (sw_t < W or sc_t < 1) else 0.0
                    cy_t = (H - sh_t) / 2.0 if (sh_t < H or sc_t < 1) else 0.0
                    n_t = len(tw)
                    try:
                        total_t = int(round(float(wa_spec.get("anim_dur", 0.3)) * _fps()))
                    except (TypeError, ValueError):
                        total_t = int(round(0.3 * _fps()))
                    total_t = max(n_t, min(total_t, max(1, c.dur - 1)))
                    # v0.7.73 逐字间隔可调（打字机 / 逐字飞入同样吃这个值）
                    gap, total_t = _char_gap_frames(wa_spec, n_t, total_t, _fps())
                    # 每字自己的淡入 / 上浮时长：占间隔的八成，别和下一个字撞在一起
                    fd_f = max(3, min(int(gap * 0.8) or 3, 12)) if fly else 0
                    _fo = max(0, int(wa_spec.get("fade_out") or 0))
                    for k, cp in enumerate(tw):
                        args += ["-loop", "1", "-framerate", f"{_fps()}",
                                 "-t", f"{take:.3f}", "-i", str(cp)]
                        ii = aidx
                        aidx += 1
                        inputs.append(str(cp))
                        tk = f"v{ii}t{k}"
                        tailk = [f"colorchannelmixer=aa="
                                 f"{max(0.0, min(1.0, c.opacity)):.3f}"]
                        st_f = c.start + gap * k
                        st_rel = (st_f - seg_a) / _fps()      # 相对本段链起点
                        if fd_f and st_rel >= 0:
                            tailk.append(f"fade=t=in:st={st_rel:.3f}:"
                                         f"d={fd_f / _fps():.3f}:alpha=1")
                        if _fo:
                            d = min(_fo, c.dur) / _fps()
                            st_out = c.dur / _fps() - d - off / _fps()
                            if 0 <= st_out < take - 1e-6:
                                tailk.append(f"fade=t=out:st={st_out:.3f}:"
                                             f"d={d:.3f}:alpha=1")
                        tailk.append(f"setpts=PTS+{seg_a / _fps():.4f}/TB")
                        chains.append(
                            f"[{ii}:v]fps={ofps},setsar=1,setpts=PTS-STARTPTS,"
                            f"scale={sw_t}:{sh_t}:flags=bicubic,format=yuva420p,"
                            + ",".join(tailk) + f"[{tk}]")
                        en = "" if k == 0 else f"gte(t,{st_f / _fps():.4f})"
                        xb_t = f"{int(cx_t + _ox(c))}"
                        yb_t = f"{int(cy_t + _oy(c))}"
                        if fd_f:
                            # 上浮：出现时刻下方 tw_px 像素，fd 帧内缓出到原位
                            # v0.7.49：tw_px 吃「动画幅度」，默认仍是 46
                            tw_px = max(2.0, round(CHAR_RISE_TW * _wan.amt(wa_spec), 2))
                            t0_t = st_f / _fps()
                            t1_t = (st_f + fd_f) / _fps()
                            yb_t = (f"{int(cy_t + _oy(c))}+if(lt(t,{t0_t:.4f}),{tw_px:g},"
                                    f"if(lt(t,{t1_t:.4f}),"
                                    f"{tw_px:g}*(1-(t-{t0_t:.4f})/{fd_f / _fps():.4f}),0))")
                        overlays.append((tk, xb_t, yb_t, "", en, _layer_of(c)))
                    prev_c = c
                    continue
                if self._is_still(p):
                    # v0.7.42 贴纸 / 图形：单帧 PNG 用 -loop 1 铺满整段，
                    # 不能走 -ss（图上没有时间轴，-ss 会报 seek 到 0 之后只剩 1 帧）
                    args += ["-loop", "1", "-framerate", f"{_fps()}",
                             "-t", f"{take:.3f}", "-i", str(p)]
                else:
                    args += ["-ss", f"{ss:.3f}", "-t", f"{take:.3f}", "-i", str(p)]
                i = aidx
                aidx += 1
                inputs.append(str(p))
                fit = min(W / info["w"], H / info["h"])
                box = _crop_box(c)
                if box:
                    cw, ch = info["w"] * box[2], info["h"] * box[3]
                    fit = min(W / cw, H / ch)
                kf_scale = _kf_expr(c, "scale", f"(time*{_fps()}+{off})")
                full_w = (info["w"] * box[2] if box else info["w"]) * fit
                full_h = (info["h"] * box[3] if box else info["h"]) * fit
                # 缩放关键帧：V1 直接走 zoompan；V2 是带 alpha 的画中画，zoompan 输出
                # 丢 alpha，会把整块叠层压成不透明矩形，所以 V2 改走
                # 「缩到最小倍数 → pad 到最大倍数（透明边）→ RGB / alpha 各做一次
                #   zoompan（z = k(t)/k_min，恒 ≥ 1，不会触发 zoompan 的 z≥1 钳制）
                #   → alphamerge 合回」。
                kmin = kmax = 0.0
                dyn_scale = bool(kf_scale) and not getattr(c, "mask", None)
                if dyn_scale:
                    kmin, kmax = _kf_range(c, "scale", c.scale)
                    dyn_scale = (kmax - kmin) > 1e-4        # 单点曲线等于静态，不必逐帧
                v2_zoom = bool(dyn_scale) and layer != "video"
                if getattr(c, "mask", None) and kf_scale:
                    # 蒙版要在缩放后的画幅上画，两套几何叠起来容易错位：有蒙版时
                    # 缩放取曲线首值做静态（花字 / 贴纸 + 蒙版是罕见组合）。
                    base_scale = float(((c.kf or {}).get("scale") or [[0, c.scale]])[0][1])
                    base_scale = max(0.02, base_scale)
                elif dyn_scale:
                    base_scale = kmax if v2_zoom else 1.0
                else:
                    base_scale = max(0.05, c.scale)
                sw = _r2(max(2.0, full_w * base_scale))
                sh = _r2(max(2.0, full_h * base_scale))
                in_w = in_h = 0.0
                if v2_zoom:
                    sw, sh = _even(sw), _even(sh)
                    in_w, in_h = _even(max(2.0, full_w * kmin)), _even(max(2.0, full_h * kmin))
                # 补帧：只对原速、非定格/倒放片段，在成片 >=50fps 时把 25fps 源插到目标帧率
                interp_on = (bool(getattr(c, "interp", False)) and ofps > _fps()
                             and not c.freeze and not c.reverse and not c.is_matte
                             and not c.speed_pts and abs(float(c.speed) - 1.0) < 1e-6)
                steps = ([f"minterpolate=fps={ofps}:mi_mode=mci:mc_mode=aobmc:vsbmc=1"]
                         if interp_on else [f"fps={ofps}"])
                if c.is_matte:
                    steps.append("format=rgba")
                if c.freeze:
                    # 定格：只取入点那一帧，再克隆到整段
                    steps += ["trim=end_frame=1",
                              f"tpad=stop_mode=clone:stop_duration={take:.3f}"]
                if c.reverse and not c.freeze:
                    steps.append("reverse")
                steps += ["setsar=1", "setpts=PTS-STARTPTS"]
                sexp = _speed_expr(c, off, ofps)
                if sexp:
                    out_len = seg_b - seg_a
                    steps += [f"setpts={sexp}", f"fps={ofps}",
                              f"tpad=stop_mode=clone:stop_duration={out_len / _fps() + 0.2:.3f}",
                              f"trim=duration={out_len / _fps():.4f}",
                              "setpts=PTS-STARTPTS"]
                steps += _crop_steps(c)
                if v2_zoom:
                    # 先缩到最小倍数，再透明 pad 到最大倍数（居中）；zoompan 从
                    # 这块「小图 + 透明边」里裁中心放大，视觉尺寸正好等于 k(t)
                    steps.append(f"scale={int(in_w)}:{int(in_h)}:flags=bicubic")
                    steps.append(f"pad={int(sw)}:{int(sh)}:(ow-iw)/2:(oh-ih)/2:color=black@0")
                else:
                    steps.append(f"scale={sw}:{sh}:flags=bicubic")
                if c.flip_h:
                    steps.append("hflip")
                if c.flip_v:
                    steps.append("vflip")
                # ---- v0.7.108：缩放族 / 故障抖转动场，只作用在「新段」自己开头的 d 帧 ----
                # 转场窗口开在该段头部（off==0）时才连得上；被切进淡入淡出的段就不算。
                _xf_win = (prev_c is not None and prev_c.xfade_dur > 0
                           and off == 0)
                if _xf_win and prev_c.xfade in XFADE_ZOOM and not (v2_zoom or dyn_scale):
                    d = min(prev_c.xfade_dur, c.dur) / _fps()
                    n = max(1, int(round(d * _fps())))
                    z0, z1 = XFADE_ZOOM[prev_c.xfade]
                    steps.append(
                        f"zoompan=z='if(lte(on,{n}),{z0:.3f}+{z1 - z0:+.3f}*on/{n},1)':"
                        f"x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
                        f"d=1:s={sw}x{sh}:fps={ofps}")
                elif _xf_win and prev_c.xfade in XFADE_GLITCHY:
                    d = min(prev_c.xfade_dur, c.dur) / _fps()
                    win = f"lt(t,{d:.3f})"
                    steps.append(f"rgbashift=rh=9:bh=-9:enable='{win}'")
                    steps.append(f"noise=alls=24:allf=t:enable='{win}'")
                    steps.append(f"eq=contrast=1.16:saturation=1.45:enable='{win}'")
                if v2_zoom:
                    steps.append("__PIGV2ZOOM__")       # 占位，拼链时替换成三路分叉
                elif dyn_scale:
                    steps.append(
                        f"zoompan=z='max(0.05,{kf_scale})':"
                        f"x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
                        f"d=1:s={sw}x{sh}:fps={ofps}")
                # 主特效与叠加特效按列表顺序串进同一条链
                for fx_code in c.fx_items():
                    if fx_code in FX_CHAINS:
                        steps.append(FX_CHAINS[fx_code])
                kf_rot = _kf_expr(c, "rot", f"(t*{_fps()}+{off})")
                if kf_rot:
                    # 动态角度不能再用 rotw() 逐帧算画布，否则每帧尺寸都变；
                    # 用曲线里最大的角度一次算定，整段用同一个 ow/oh。
                    amax = max(abs(v) for _f, v in ((c.kf or {}).get("rot") or [])) or 1
                    a = f"({kf_rot})*PI/180"
                    steps.append(f"rotate='{a}':c=none:"
                                 f"ow=rotw({amax:.2f}*PI/180):oh=roth({amax:.2f}*PI/180)")
                elif abs(c.rot) % 360 > 0.01:
                    a = f"{c.rot:.4f}*PI/180"
                    steps.append(f"rotate={a}:c=none:ow=rotw({a}):oh=roth({a})")
                # 任意角度的旋转画布可能是奇数宽高，libx264 的 4:2:0 不接受，
                # 这里统一取偶（不影响 visual，只是裁剪 1px）
                if kf_rot or abs(c.rot) % 360 > 0.01:
                    steps.append("scale=trunc(iw/2)*2:trunc(ih/2)*2")
                # v0.7.99：能算人脸轨迹时，美颜改在链尾做局部（裁脸框 + 羽化椭圆），
                # 这里就不插整帧三条；算不出来（旋转 / 倒放 / 动态缩放 / 没脸）回落全帧。
                # v0.7.104：变速 / 裁剪 / 翻转也能跟脸 —— 采样点按「片段内输出帧」给，
                # 由 beautyface 用 src_frames_at 换回源帧；脸框按 crop / flip 换算坐标。
                bf_plan = _bf.plan(c, self.root, sw, sh,
                                   off, off + (seg_b - seg_a),
                                   (seg_a - c.start) / _fps(), _fps(), p,
                                   crop=_crop_box(c),
                                   flip_h=bool(c.flip_h), flip_v=bool(c.flip_v),
                                   geom_ok=not (v2_zoom or dyn_scale))
                # 预览用 33³（烘表约 0.7s，比旧四张串烘的 1.0s 还快）；导出才用 65³
                # ——两侧参数一致，只是采样密度不同，和代理预览同一个口径。
                g_steps = _grade_steps(c, self.root, off, beauty_full=bf_plan is None,
                                       grade_size=33)
                steps += g_steps
                # v0.7.105 调色去台阶：eq / 色温 / 色轮 / LUT 都在 8bit 平面上做，
                # 对比/饱和一推，渐变天空和暗部就被压成一级一级的平台（实测
                # 16bit 渐变段在 1.35 对比下平台从 0 段涨到 10 段、最长 10px）。
                # gradfun 在量化台阶处按梯度插值补回中间值，实测平台 10→1 段、
                # 最长 10→6px，Laplacian 细节 516.4→517.4（不掉细节）；代价是
                # 480p 吞吐 638→577 fps（约 -10%）。中性片段不插，不白付这份钱。
                if g_steps:
                    steps.append("gradfun=1.2:16")
                steps += _chroma_steps(c)
                steps += _lut_steps(c)
                steps.append("format=yuva420p")
                # 蒙版之后还要乘 opacity，所以 alpha 归一化放到 tail 里
                tail: list[str] = [f"colorchannelmixer=aa={max(0.0, min(1.0, c.opacity)):.3f}"]
                # v0.7.44 花字 / 贴纸的出入场淡入淡出：spec 里存帧数，这里转成 alpha fade
                _wa = getattr(c, "sticker", None) or {}
                _wfi = max(0, int(_wa.get("fade_in") or 0))
                _wfo = max(0, int(_wa.get("fade_out") or 0))
                if _wfi and off == 0:
                    d = min(_wfi, c.dur) / _fps()
                    tail.append(f"fade=t=in:st=0:d={d:.3f}:alpha=1")
                if _wfo:
                    d = min(_wfo, c.dur) / _fps()
                    st_out = c.dur / _fps() - d - off / _fps()
                    if 0 <= st_out < take - 1e-6:
                        tail.append(f"fade=t=out:st={st_out:.3f}:d={d:.3f}:alpha=1")
                # fade 的 st 是「片段自身入点」的秒数，所以先归零再 fade。
                # 分段时淡入只在块起点正好是片段起点（off==0）才施加：
                # 切点由 _cut_points 避开所有淡入淡出窗口，所以 off>0 时淡入必已完成。
                if prev_c is not None and prev_c.xfade_dur > 0 and off == 0:
                    d = min(prev_c.xfade_dur, c.dur) / _fps()
                    f = _fade_in(prev_c.xfade, d)
                    if f:
                        tail.append(f)
                if c.xfade_dur > 0:
                    d = min(c.xfade_dur, c.dur) / _fps()
                    st_out = c.dur / _fps() - d - off / _fps()
                    if 0 <= st_out < take - 1e-6:
                        f = _fade_out(c.xfade, st_out, d)
                        if f:
                            tail.append(f)
                # 黑场 / 白闪的淡入淡出会连 alpha 通道一起淡，导致下层片段透出来，
                # 视觉变成"两段画面叠在一起"（实测中点红蓝同在）—— 这里用
                # rgb24 丢掉 alpha 再回到 yuva（alpha 被填满 255），重新按 opacity 定 alpha，
                # 保证成片是"经黑/白切换"而不是半透明叠化。
                if ((prev_c is not None and prev_c.xfade in XFADE_COLORS and prev_c.xfade_dur > 0)
                        or (c.xfade in XFADE_COLORS and c.xfade_dur > 0)):
                    tail += ["format=rgb24", "format=yuva420p",
                             f"colorchannelmixer=aa={max(0.0, min(1.0, c.opacity)):.3f}"]
                tail.append(f"setpts=PTS+{seg_a / _fps():.4f}/TB")
                tag = f"v{i}"
                # ---- v0.7.89 美体：解码后立刻做一次 remap 形变 ----
                # 映射图是两条「-loop 1 的 16bit 灰度 PNG」输入，按帧与主画面同步；
                # 位置必须在 split / scale / crop / 蒙版之前 —— 形变定义在「源画幅」
                # 坐标系上，后面的叠加、调色、转场照旧。
                bw_src = f"[{i}:v]"
                if (layer == "video" and not self._is_still(p) and _bw.enabled(c)):
                    try:
                        _maps = _bw.maps_for(c, info["w"], info["h"],
                                             self.cache_dir / "warp")
                    except Exception:                     # 映射图坏了也不能拖垮预览
                        _maps = None
                    if _maps:
                        _xp, _yp = _maps
                        for _mp in (_xp, _yp):
                            args += ["-loop", "1", "-framerate", f"{ofps}",
                                     "-t", f"{take:.3f}", "-i", str(_mp)]
                            inputs.append(str(_mp))
                        _xi, _yi = aidx, aidx + 1
                        aidx += 2
                        chains.append(
                            f"[{i}:v]setpts=PTS-STARTPTS,setsar=1,"
                            f"scale={int(info['w'])}:{int(info['h'])}[{tag}wa]")
                        chains.append(
                            f"[{_xi}:v]fps={ofps},format=gray16le,"
                            f"setpts=PTS-STARTPTS[{tag}wx]")
                        chains.append(
                            f"[{_yi}:v]fps={ofps},format=gray16le,"
                            f"setpts=PTS-STARTPTS[{tag}wy]")
                        # remap 输出是 4:4:4，先落回 4:2:0（源本来就是 420，不额外损失）
                        # 单帧窗口（封面 / 示波器）要补一帧：只有 1 帧的流进 fps 后会
                        # 被整帧丢掉（实测 0 帧输出），tpad 克隆一帧即可。
                        _tp = (",tpad=stop_mode=clone:stop_duration="
                               f"{2.0 / max(1, ofps):.4f}") if take * ofps < 3 else ""
                        chains.append(
                            f"[{tag}wa][{tag}wx][{tag}wy]remap,"
                            f"format=yuv420p{_tp}[{tag}wb]")
                        bw_src = f"[{tag}wb]"
                # ---- v0.7.40 模糊铺底：V1 片段先 split 成两路 ----
                # 一路走原有 contain 前景链；另一路放大到 cover、模糊压暗，
                # 当作本段的整屏背景先叠在底图上（竖屏换画布时两侧不再是大黑边）。
                src_in = bw_src
                bg_tag = ""
                if layer == "video" and bg_kind == "blur":
                    src_in = f"[{i}fa]"
                    bg_tag = f"{tag}bg"
                    chains.append(f"{bw_src}split=2[{i}fa][{i}fb]")
                    chains.append(
                        f"[{i}fb]fps={ofps},setsar=1,setpts=PTS-STARTPTS,"
                        f"scale={W}:{H}:force_original_aspect_ratio=increase,"
                        f"crop={W}:{H},gblur=sigma={blur_sigma:.1f}:steps=2,"
                        f"eq=brightness=-0.10,format=rgba,"
                        f"setpts=PTS+{seg_a / _fps():.4f}/TB[{bg_tag}]")
                mask = getattr(c, "mask", None)
                poly_png = None
                poly_seq = None
                _mshape = str(mask.get("shape") or "") if mask else ""
                if mask and _mshape == "text":
                    # v0.7.52 文字蒙版：把字形渲成 sw×sh 灰度图，走和钢笔同一条 alphamerge
                    # 通道。文字居中于片段画幅，不需要画布坐标换算（缩放片段时字形跟着缩）
                    # v0.7.77 rot / skew / 字号有关键帧时，按 2 帧一段逐段求值渲图 → concat
                    try:
                        _xf = (c.mask_xform_frames()
                               if hasattr(c, "mask_xform_frames") else [])
                        if len(_xf) >= 2:
                            _SEG = 2
                            _n = max(1, int(round(take * ofps / _SEG)))
                            poly_seq = []
                            for _k in range(_n):
                                _seg_sec = min(_SEG / ofps, take - _k * _SEG / ofps)
                                if _seg_sec <= 0.0005:
                                    break
                                _m = (c.mask_xform_at(off + _k * _SEG)
                                      if hasattr(c, "mask_xform_at") else dict(mask))
                                _png = texttool.render(_m, int(sw), int(sh), self.root)
                                if not _png:
                                    break
                                poly_seq.append((_png, _seg_sec))
                            poly_png = poly_seq[0][0] if len(poly_seq) == 1 else None
                        else:
                            _m0 = (c.mask_xform_at(off)
                                   if hasattr(c, "mask_xform_at") else dict(mask))
                            poly_png = texttool.render(_m0, int(sw), int(sh), self.root)
                    except Exception:
                        poly_png = None
                        poly_seq = None
                elif mask and _mshape == "poly":
                    # v0.7.51 钢笔蒙版：点集先渲成 sw×sh 的灰度图，合成时只做 alphamerge，
                    # 不走 geq（任意多边形的距离场表达式会长到几千字符，每帧重算很慢）
                    # v0.7.75 形状关键帧：≥2 帧时按 2 帧一段渲多张 PNG，concat 成动画蒙版
                    try:
                        # 点存的是「整幅画布归一化坐标」（与用户点画面的位置一一对应），
                        # 蒙版作用在 sw×sh 的片段画幅上，这里换算到片段画幅再渲染
                        _left = ((W - sw) / 2.0 if (sw < W or base_scale < 1) else 0.0) + _ox(c)
                        _top = ((H - sh) / 2.0 if (sh < H or base_scale < 1) else 0.0) + _oy(c)

                        def _poly_frame_pts(_raw):
                            out = []
                            for _p in (_raw or []):
                                if isinstance(_p, (list, tuple)) and len(_p) >= 2:
                                    out.append(((float(_p[0]) * W - _left) / sw,
                                                (float(_p[1]) * H - _top) / sh))
                            return out

                        _kf_shape = c.mask_shape_frames()
                        if len(_kf_shape) >= 2:
                            _SEG = 2                       # 段长（帧）：形状每 2 帧更新一次
                            _n = max(1, int(round(take * ofps / _SEG)))
                            poly_seq = []
                            for _k in range(_n):
                                _seg_sec = min(_SEG / ofps, take - _k * _SEG / ofps)
                                if _seg_sec <= 0.0005:
                                    break
                                _sp, _st = c.mask_shape_at(off + _k * _SEG)
                                _png = polytool.render(
                                    dict(mask, pts=_poly_frame_pts(_sp), tan=_st),
                                    int(sw), int(sh), self.root)
                                if not _png:
                                    break
                                poly_seq.append((_png, _seg_sec))
                            poly_png = poly_seq[0][0] if len(poly_seq) == 1 else None
                        else:
                            poly_png = polytool.render(
                                dict(mask, pts=_poly_frame_pts(mask.get("pts"))),
                                int(sw), int(sh), self.root)
                            poly_seq = None
                    except Exception:
                        poly_png = None
                        poly_seq = None
                # v0.7.109 泛光：占位符只有「V1 + 无蒙版 + 不做 V2 缩放」能展开成多 pad 链，
                # 其余分支（蒙版 / 钢笔 / 文字蒙版 / V2 缩放）直接丢掉，免得半条 pad 链把
                # filtergraph 打断成非法图。
                _bloom_ok = (layer in ("video", "overlay") and not mask
                             and not poly_png and not poly_seq and not v2_zoom)
                if "__PIGBLOOM__" in steps and not _bloom_ok:
                    # v0.8.2：不再静默丢弃（用户以为加了泛光，其实什么都没发生），
                    # 退回 softglow 光晕近似，原因由 bloom_degrade_reason() 给 UI 提示。
                    steps = [BLOOM_FALLBACK if s == "__PIGBLOOM__" else s
                             for s in steps]
                if poly_seq and len(poly_seq) > 1:
                    # 动画蒙版：每段一个静态输入，concat 成一条灰度流再 alphamerge
                    _mks = []
                    for _png, _sec in poly_seq:
                        args += ["-loop", "1", "-framerate", f"{ofps}",
                                 "-t", f"{_sec:.4f}", "-i", str(_png)]
                        _mks.append(aidx)
                        aidx += 1
                    _inv = ",negate" if mask.get("invert") else ""
                    chains.append(src_in + ",".join(steps) + f"[{tag}u]")
                    chains.append(f"[{tag}u]split=2[{tag}x][{tag}y]")
                    chains.append(f"[{tag}y]alphaextract,format=gray[{tag}g]")
                    for _j, _mi in enumerate(_mks):
                        chains.append(f"[{_mi}:v]format=gray,setsar=1[{tag}ms{_j}]")
                    _ins = "".join(f"[{tag}ms{_j}]" for _j in range(len(_mks)))
                    chains.append(f"{_ins}concat=n={len(_mks)}:v=1:a=0,"
                                  f"scale={int(sw)}:{int(sh)}{_inv}[{tag}mk]")
                    chains.append(f"[{tag}g][{tag}mk]blend=all_mode=multiply[{tag}k]")
                    chains.append(f"[{tag}x][{tag}k]alphamerge,format=yuva420p,"
                                  + ",".join(tail) + f"[{tag}]")
                elif poly_png:
                    mi = aidx
                    aidx += 1
                    args += ["-loop", "1", "-framerate", f"{ofps}",
                             "-t", f"{take:.3f}", "-i", str(poly_png)]
                    inv = ",negate" if mask.get("invert") else ""
                    chains.append(src_in + ",".join(steps) + f"[{tag}u]")
                    chains.append(f"[{tag}u]split=2[{tag}x][{tag}y]")
                    chains.append(f"[{tag}y]alphaextract,format=gray[{tag}g]")
                    chains.append(f"[{mi}:v]format=gray,scale={int(sw)}:{int(sh)}"
                                  f"{inv}[{tag}mk]")
                    # 两份 alpha 相乘：贴纸自带透明边缘，钢笔/文字蒙版只做二次裁切
                    chains.append(f"[{tag}g][{tag}mk]blend=all_mode=multiply[{tag}k]")
                    chains.append(f"[{tag}x][{tag}k]alphamerge,format=yuva420p,"
                                  + ",".join(tail) + f"[{tag}]")
                elif mask:
                    # 蒙版：split 出 alpha 源 → 用 geq 画形状（羽化/反转）→ 合回 alpha
                    has_kf = any(v for k, v in (c.kf or {}).items()
                                 if str(k).startswith("mask_"))
                    expr = (_mask_expr_anim(c, mask, sw, sh, off) if has_kf
                            else _mask_expr(mask, sw, sh))
                    inv = ",negate" if mask.get("invert") else ""
                    chains.append(src_in + ",".join(steps) + f"[{tag}u]")
                    chains.append(f"[{tag}u]split=2[{tag}x][{tag}y]")
                    chains.append(f"[{tag}y]alphaextract,geq=lum='{expr}'{inv}[{tag}k]")
                    # alphamerge 输出的是 gbrap（alpha 在 RGB 平面之后），
                    # 后面要接 colorchannelmixer/fade，先统一回 yuva420p
                    chains.append(f"[{tag}x][{tag}k]alphamerge,format=yuva420p,"
                                  + ",".join(tail) + f"[{tag}]")
                elif v2_zoom:
                    # V2 缩放动画：RGB / alpha 分两路各做一次 zoompan 再合回，
                    # 这样叠层的透明区不会变成黑块（zoompan 本身只出 yuv）。
                    k = steps.index("__PIGV2ZOOM__")
                    zexpr = (f"(max(1,({kf_scale})/{kmin:.6f}))")
                    zp = (f"zoompan=z='{zexpr}':x='iw/2-(iw/zoom/2)':"
                          f"y='ih/2-(ih/zoom/2)':d=1:s={int(sw)}x{int(sh)}:fps={ofps}")
                    chains.append(src_in + ",".join(steps[:k]) + f",format=yuva444p[{tag}p]")
                    chains.append(f"[{tag}p]split=2[{tag}pr][{tag}pa]")
                    chains.append(f"[{tag}pa]alphaextract,format=gray[{tag}pag]")
                    chains.append(f"[{tag}pag]{zp},format=gray[{tag}paz]")
                    chains.append(f"[{tag}pr]format=yuva420p,{zp},format=yuv420p[{tag}prz]")
                    chains.append(f"[{tag}prz][{tag}paz]alphamerge[{tag}pz]")
                    chains.append(f"[{tag}pz]" + ",".join(steps[k + 1:] + tail) + f"[{tag}]")
                elif "__PIGBLOOM__" in steps:
                    # v0.7.109 真 bloom：同一路 split 成「原图 / 模糊提亮」两支，
                    # 用 screen 叠回（screen = 1-(1-a)(1-b)，亮部溢出成光晕）。
                    # 必须先在 RGB（gbrp）里做 blend：直接对 yuv 平面 screen 会把
                    # U/V 也翻倍，整幅偏成品红（实测过）。
                    # 提亮只靠「模糊副本自己屏回」：试过 eq 提亮，暗背景会被整幅抬成雾
                    # （对比 1.6 / 亮度 -0.1 那一档又把光晕压没了），所以不加 eq。
                    # sigma 24 在 1080p 上光晕宽度约 40px，背景只从 18 抬到 32。
                    # 只走这条「无蒙版 V1」分支，所以不用处理 alpha。
                    k = steps.index("__PIGBLOOM__")
                    head = src_in + ",".join(steps[:k])
                    if layer == "overlay":
                        # V2 叠层（贴纸 / 画中画）：blend 在 gbrp 里做会把 alpha 丢掉，
                        # 所以先 split 留一份 alpha，screen 完再用 alphamerge 合回去。
                        chains.append(head + f",format=yuva444p[{tag}bq]")
                        chains.append(f"[{tag}bq]split=2[{tag}bp][{tag}bw]")
                        chains.append(f"[{tag}bp]format=gbrp[{tag}br]")
                        chains.append(f"[{tag}br]split=2[{tag}br1][{tag}br2]")
                        chains.append(f"[{tag}br2]gblur=sigma=24[{tag}bz]")
                        chains.append(f"[{tag}br1][{tag}bz]"
                                      f"blend=all_mode=screen[{tag}bs]")
                        # alpha 用原图的：这样轮廓不糊。代价是光晕被剪影裁掉，
                        # 只在轮廓内部提亮（试过让 alpha 也外溢，边缘会先糊一圈，
                        # 且实测外层 alpha 最终还是被合成阶段的原 alpha 覆盖，
                        # 白费力还变丑，遂放弃）
                        chains.append(f"[{tag}bw]alphaextract,format=gray[{tag}ba]")
                        chains.append(f"[{tag}bs][{tag}ba]alphamerge,format=yuva420p,"
                                      + ",".join(steps[k + 1:] + tail)
                                      + f"[{tag}]")
                    else:
                        chains.append(head + f",format=gbrp[{tag}bq]")
                        chains.append(f"[{tag}bq]split=2[{tag}bp][{tag}bb]")
                        chains.append(f"[{tag}bb]gblur=sigma=24[{tag}bz]")
                        chains.append(f"[{tag}bp][{tag}bz]"
                                      f"blend=all_mode=screen[{tag}bs]")
                        chains.append(f"[{tag}bs]format=yuv420p,"
                                      + ",".join(steps[k + 1:] + tail)
                                      + f"[{tag}]")
                else:
                    chains.append(src_in + ",".join(steps + tail) + f"[{tag}]")

                # ---- v0.7.99 人脸限定美颜：裁脸框 → 只糊这一块 → 羽化椭圆 → 叠回原位 ----
                # 之前三条美颜滤镜是全帧的，磨皮 / 美白 / 红润把背景和衣服一起改了，
                # 剪映不是这么干的。这里按 YuNet 抽出的脸框轨迹裁一小块处理，
                # crop 与 overlay 用同一串逐帧表达式，人走动时框跟着走；
                # 椭圆 alpha 保证边缘不留方块接缝。
                if bf_plan and not bf_plan.get("skip"):
                    # v0.8.3：一帧几张脸就叠几次。每张脸各自裁框、各自羽化，
                    # 上一张叠回的结果作为下一张的底，双人同框时两个人都能处理。
                    _tv = f"(t-{c.start / _fps():.4f})"
                    _faces = bf_plan.get("faces") or [bf_plan]
                    for _k, _fp in enumerate(_faces):
                        args += ["-loop", "1", "-framerate", f"{_fps()}",
                                 "-t", f"{take:.3f}", "-i", str(_fp["mask"])]
                        _mi = aidx
                        aidx += 1
                        inputs.append(str(_fp["mask"]))
                        _xe = _fp["x"].replace("T", _tv)
                        _ye = _fp["y"].replace("T", _tv)
                        _cw, _ch = int(_fp["cw"]), int(_fp["ch"])
                        _flo = ",".join(_fp["filters"])
                        _bt = f"{tag}b{_k}"
                        chains.append(f"[{tag}]split=2[{_bt}0][{_bt}1]")
                        chains.append(f"[{_bt}1]crop={_cw}:{_ch}:'{_xe}':'{_ye}'"
                                      + (f",{_flo}" if _flo else "")
                                      + f",format=rgba[{_bt}2]")
                        chains.append(f"[{_bt}2][{_mi}:v]alphamerge[{_bt}3]")
                        chains.append(f"[{_bt}0][{_bt}3]overlay=x='{_xe}':y='{_ye}'"
                                      f":format=auto[{_bt}4]")
                        tag = f"{_bt}4"
                # 位置关键帧：overlay 的 x/y 支持逐帧表达式（t = 时间轴秒）。
                # 没有关键帧时仍走整数，表达式只在需要时才拼进来。
                kfx = _kf_expr(c, "x", f"(t*{_fps()}-({c.start}))")
                kfy = _kf_expr(c, "y", f"(t*{_fps()}-({c.start}))")
                # 画面几何：一律按居中放置。放大到超出画布时 (W - sw) / 2 是负数，
                # 也就是左右各裁掉 (sw - W) / 2 —— v0.7.68 之前这里对大画面写死 0，
                # 结果 scale > 1 的片段是「左上对齐」而不是居中，智能构图的 x 偏移
                # 也跟着错位（主体被推到画面外）。
                cx = (W - sw) / 2.0
                cy = (H - sh) / 2.0
                xb = f"({cx:.1f}+{kfx})" if kfx else f"{int(cx + _ox(c))}"
                yb = f"({cy:.1f}+{kfy})" if kfy else f"{int(cy + _oy(c))}"

                # ---- v0.7.3 推移转场：本段作为「新段」入画 + 作为「老段」出画 ----
                push_x = push_y = ""
                nb = layer_list[n_idx + 1] if n_idx + 1 < len(layer_list) else None
                if c.xfade in XFADE_PUSH and c.xfade_dur > 0 and nb is not None:
                    d = min(c.xfade_dur, nb.dur) / _fps()
                    st = (c.start + c.dur) / _fps() - d      # 老段开始滑出的时刻
                    off = _push_off(c.xfade, st, d, W, H, incoming=False)
                    if XFADE_PUSH[c.xfade][0] == "x":
                        push_x = off
                    else:
                        push_y = off
                if (prev_c is not None and prev_c.xfade in XFADE_PUSH
                        and prev_c.xfade_dur > 0):
                    d = min(prev_c.xfade_dur, c.dur) / _fps()
                    st = c.start / _fps()                     # 新段开始入画的时刻
                    off = _push_off(prev_c.xfade, st, d, W, H, incoming=True)
                    if XFADE_PUSH[prev_c.xfade][0] == "x":
                        push_x = off
                    else:
                        push_y = off
                if push_x:
                    xb = f"({xb}+{push_x})"
                if push_y:
                    yb = f"({yb}+{push_y})"
                x, y = xb, yb

                # ---- v0.7.3 擦除转场 / v0.7.107 形状揭幕：本段作为「新段」时用 alpha 揭开 ----
                if (prev_c is not None and prev_c.xfade_dur > 0
                        and (prev_c.xfade in XFADE_WIPE
                             or prev_c.xfade in XFADE_SHAPE)):
                    d = min(prev_c.xfade_dur, c.dur) / _fps()
                    # 擦除作用在「片段自身画幅」上（V1 满画布即整屏；画中画则在其矩形内）
                    expr = _wipe_lum(prev_c.xfade, c.start / _fps(), d, sw, sh)
                    q = f"{tag}q"
                    chains.append(f"[{tag}]format=yuva420p,split=2[{tag}w0][{tag}w1]")
                    # 直接长在 alpha 平面上：擦除系数 × 原 alpha（蒙版/不透明度一并保住），
                    # 比再 blend 两路 gray 少一次 framesync，也不会打乱时间戳。
                    wl = _wipe_lum(prev_c.xfade, c.start / _fps(), d, sw, sh)
                    chains.append(
                        f"[{tag}w1]alphaextract,geq=lum='({wl})*p(X,Y)/255'[{tag}a]")
                    chains.append(f"[{tag}w0][{tag}a]alphamerge,format=yuva420p[{q}]")
                    tag = q
                # 混合模式只在 V2 叠层生效：V1 是底图，没有「和谁混」
                mode = BLEND_MODES.get(c.blend, "") if layer == "overlay" else ""
                # 模糊背景先于本段前景叠上（全屏不透明，先把黑色底铺成画面）
                if bg_tag:
                    overlays.append((bg_tag, "0", "0", "", "", _layer_of(c)))
                # v0.7.83 描边 / 阴影：拿"最终 alpha"（已含蒙版 / 擦除转场 / opacity）
                # 做形态学，所以圆角、钢笔、椭圆、抠像的轮廓全都自动跟随。
                # 同层内叠放顺序 = 阴影 → 描边 → 主画面（overlays.sort 是稳定排序）。
                ex_chain, fg_tag, btag, stag, _M = _edge_steps(c, tag)
                if ex_chain:
                    chains += ex_chain
                    _dx = int(round(float(getattr(c, "shadow_dx", 0) or 0)))
                    _dy = int(round(float(getattr(c, "shadow_dy", 0) or 0)))
                    if stag:
                        overlays.append((stag, f"({x}-{_M}+{_dx})",
                                         f"({y}-{_M}+{_dy})", "", "", _layer_of(c)))
                    if btag:
                        overlays.append((btag, f"({x}-{_M})", f"({y}-{_M})",
                                         "", "", _layer_of(c)))
                    overlays.append((fg_tag, f"({x}-{_M})", f"({y}-{_M})",
                                     mode, "", _layer_of(c)))
                else:
                    overlays.append((tag, x, y, mode, "", _layer_of(c)))
                prev_c = c

        # v0.7.65 片段层级：按 layer 稳定排序后再叠（同层保持原来的轨道顺序）
        overlays.sort(key=lambda o: o[5])
        prev = base_tag
        for n, (tag, x, y, mode, en, _lay) in enumerate(overlays):
            nxt = f"c{n}"
            en_s = f":enable='{en}'" if en else ""
            if not mode:
                chains.append(
                    f"[{prev}][{tag}]overlay=x='{x}':y='{y}':"
                    f"eof_action=pass:repeatlast=0:shortest=0{en_s}[{nxt}]")
                prev = nxt
                continue

            # 混合模式：blend 要求两路同尺寸同时间轴，所以先把叠层放成
            # 「整画布 + 透明底」的一张图（位置仍走 overlay 表达式，关键帧不丢），
            # 再用 alpha 当遮罩 maskedmerge —— 只让叠层覆盖的区域参与混合，
            # 否则 multiply 会把整块背景也乘成黑色。
            cv, psn = f"mk{n}", f"ms{n}"
            chains.append(
                f"color=c=black:s={W}x{H}:d={span / _fps():.3f}:r={ofps},"
                f"format=yuva420p,colorchannelmixer=aa=0"
                + (f",setpts=PTS+{t0 / _fps():.4f}/TB" if t0 else "") + f"[{cv}]")
            chains.append(
                f"[{cv}][{tag}]overlay=x='{x}':y='{y}':"
                f"eof_action=pass:repeatlast=0:shortest=0,format=yuva420p[{psn}]")
            chains.append(f"[{psn}]split=2[{psn}a][{psn}b]")
            chains.append(f"[{psn}b]alphaextract[{psn}m]")
            chains.append(f"[{psn}a]format=rgb24[{psn}r]")
            # 全程走 rgba/rgb24（full range），避免 yuva420p→gbrp 的 TV/full
            # 换算把底色压暗（实测角落蓝色 67→49）。
            chains.append(f"[{prev}]format=rgb24[{nxt}a]")
            chains.append(f"[{nxt}a]split=2[{nxt}a1][{nxt}a2]")
            chains.append(f"[{nxt}a1][{psn}r]blend=all_mode={mode}:all_opacity=1[{nxt}bl]")
            # 把 alpha 贴回混合结果，再用普通 overlay 盖回原件：
            # 区域外 alpha=0，overlay 原样保留底层，不会把背景乘黑。
            chains.append(f"[{nxt}bl][{psn}m]alphamerge,format=rgba[{nxt}mk]")
            chains.append(f"[{nxt}a2]format=rgba[{nxt}o]")
            chains.append(f"[{nxt}o][{nxt}mk]overlay=0:0:"
                          f"eof_action=pass:repeatlast=0:shortest=0[{nxt}]")
            prev = nxt

        # 调整层：不参与叠加，只对「已合成完的下方画面」按时间门统一调色
        for n, c in enumerate(sorted([x for x in project.all_clips()
                                      if x.track == ADJUST_KIND], key=lambda x: x.start)):
            if not _visible(project, c):
                continue
            a, b = max(c.start, t0), min(c.start + c.dur, t1)
            if b <= a:
                continue
            # 调整层作用在整条合成流上，t 是时间线绝对时间，所以片段内相对帧要加 c.start
            steps = _grade_steps(c, self.root, c.start) + _lut_steps(c)
            for code in c.fx_items():
                if code in FX_CHAINS:
                    # v0.7.109 泛光要 split→screen，调整层这条线性链吃不消；
                    # v0.8.2 起不再跳过（等于没加），改串光晕近似，UI 侧显示降级提示。
                    if FX_CHAINS[code] == "__PIGBLOOM__":
                        steps.append(BLOOM_FALLBACK)
                        continue
                    steps.append(FX_CHAINS[code])
            if not steps:
                continue
            tag = f"adj{n}"
            chains.append(f"[{prev}]"
                          + ",".join(_enable_steps(steps, a, b))
                          + f"[{tag}]")
            prev = tag

        anchors = []
        for c in self._mix_clips(project):
            # audio_on=False：音频链整段不建。留着不 map 会被 ffmpeg 判成
            # "Filter has output unconnected" 直接报错，不是能忽略的警告。
            if not audio_on:
                break
            if not _audible(project, c):
                continue        # 轨道头「喇叭」关掉：整条轨不进混音
            p = self._resolve(c.src)
            if p is None:
                continue
            info = self.probe(p)
            if not info["audio"]:
                continue
            a_a = max(c.start, t0)
            a_b = min(c.start + c.dur, t1)
            if a_b <= a_a:
                continue
            a_off = a_a - c.start
            # 取源长度按「片段实际消耗的源」算：变速后要取更长 / 更短。
            # 原来写的是输出帧数，2× 时只吃到源的一半 —— 这正是音画跑偏的根。
            args += ["-ss", f"{_a_seek(c, a_off):.3f}",
                     "-t", f"{_a_take(c, a_b - a_a, a_off):.3f}", "-i", str(p)]
            i = aidx
            aidx += 1
            a_len = a_b - a_a
            tag = f"a{i}"
            # 分段时延迟按块起点折算；时间轴末尾再统一 atrim 到块长
            delay_ms = int(max(0, a_a - t0) * 1000 / _fps())
            chains += _audio_chains(
                c, i, a_len, a_off, a_a, _voice_ranges(project),
                f",adelay={delay_ms}|{delay_ms},aresample=48000[{tag}]")
            anchors.append(tag)

        # 字幕最上层：叠完画面、转 yuv 之前烧上去（libass 自己会做色彩转换）
        # burn_sub=False 时字幕文件根本不生成，输出就是干净画面（给外挂字幕/后期留口）
        sub_file = None
        if burn_sub:
            sub_file = subtitles.write_ass(
                project, Path(ass_out) if ass_out else self.ass_path(project),
                canvas=(W, H), fps=_fps())
        if sub_file is not None:
            esc = subtitles.ff_path_filter(sub_file)
            # 自备字体随工程走：字体目录挂给 libass，不用装进系统也能渲染
            fdir = self.root / "assets" / "fonts"
            farg = f":fontsdir='{subtitles.ff_path_filter(fdir)}'" if fdir.is_dir() else ""
            chains.append(f"[{prev}]ass=filename='{esc}'{farg}[vsub]")
            prev = "vsub"

        # v0.8.17 预览档降尺寸：合成仍在画布空间做（几何/蒙版/字幕都按 W×H 算），
        # 只在出口压一次 scale，编码量和文件体积跟着降；still（证据图/封面）不受影响。
        pv = preview_plan(W, H) if (profile == "preview" and not still and not gif) else None
        pv_tail = f"scale={pv[0]}:{pv[1]}:flags=bilinear," if pv else ""
        if window:
            # 出口裁到本块并归零：块内片段 PTS 都是整条时间轴的绝对值，
            # 不裁的话每块文件都从 t0 秒处开始，拼接时时间戳会一直往后漂。
            chains.append(f"[{prev}]trim=start={t0 / _fps():.4f}:end={t1 / _fps():.4f},"
                          f"setpts=PTS-STARTPTS,{pv_tail}format=yuv420p[vout]")
        else:
            chains.append(f"[{prev}]{pv_tail}format=yuv420p[vout]")

        # GIF：先降帧降尺寸，再一分为二做调色板，最后 paletteuse 出 gif
        vmap = "vout"
        if gif:
            gw, gfps = int(gif[0]), int(gif[1] or 12)
            chains.append(f"[vout]fps={max(1, gfps)},"
                          f"scale={max(2, gw)}:-2:flags=lanczos,split[g0][g1]")
            chains.append("[g0]palettegen=max_colors=256:stats_mode=diff[gp]")
            chains.append("[g1][gp]paletteuse=dither=sierra2_4a[gifv]")
            vmap = "gifv"

        if len(anchors) == 1:
            audio_map = anchors[0]
            if window:
                chains.append(f"[{audio_map}]atrim=0:{span / _fps():.4f},"
                              f"asetpts=PTS-STARTPTS[aout1]")
                audio_map = "aout1"
        elif anchors:
            mix = ("".join(f"[{a}]" for a in anchors) +
                   f"amix=inputs={len(anchors)}:duration=longest:normalize=0")
            if window:
                mix += f",atrim=0:{span / _fps():.4f},asetpts=PTS-STARTPTS"
            chains.append(mix + "[aout]")
            audio_map = "aout"
        else:
            # 分段时所有块必须有同构的音轨，否则 concat -c copy 拼不起来
            # （有的块 aac、有的块 -an）。工程里本来就该有声音的块补一条静音。
            audio_map = ""
            if window and self._has_audio(project) and audio_on:
                args += ["-f", "lavfi", "-i",
                         "anullsrc=channel_layout=stereo:sample_rate=48000"]
                i = aidx
                aidx += 1
                chains.append(f"[{i}:a]atrim=0:{span / _fps():.4f},"
                              f"asetpts=PTS-STARTPTS,aresample=48000[aout1]")
                audio_map = "aout1"

        # v0.7.40 工程主音量：混完之后统一加减（不改变各片段自身的音量包络）
        mdb = float(getattr(project, "master_db", 0.0) or 0.0)
        if audio_map and abs(mdb) > 0.01:
            chains.append(f"[{audio_map}]volume={10 ** (mdb / 20.0):.4f}[amst]")
            audio_map = "amst"

        # v0.7.40 响度统一：混音（含主音量）之后拉齐到目标 LUFS，单遍 loudnorm
        if audio_map and loudnorm:
            try:
                tgt = max(-40.0, min(-5.0, float(loud_i)))
            except (TypeError, ValueError):
                tgt = -14.0
            chains.append(f"[{audio_map}]loudnorm=I={tgt:g}:TP=-1.5:LRA=11[aln]")
            audio_map = "aln"

        args += ["-filter_complex", ";".join(chains), "-map", f"[{vmap}]"]
        if audio_map and not audio_on:
            audio_map = ""                  # 只出画面：音频链留着但不 map，静音输出
        if audio_map and not gif and not still:
            args += ["-map", f"[{audio_map}]"]

        # 封面 / 缩略图：只要一帧，编码交给 muxer 按扩展名选（PNG/JPG）
        if still:
            args += ["-frames:v", "1", "-an", str(out)]
            self._last_out = out
            self._total_us = int(1 / _fps() * 1_000_000)
            return args
        # GIF：无音轨、无限循环，编码器由 muxer 选 gif
        if gif:
            args += ["-an", "-loop", "0", str(out)]
            self._last_out = out
            self._total_us = int(span / _fps() * 1_000_000)
            return args

        # 编码器：codec 显式指定优先，否则按 profile 推（导出档默认 h264/hevc）
        cd = (codec or "").lower()
        if not cd:
            cd = "hevc" if profile == "export_hevc" else "h264"
        if profile == "preview":
            # v0.8.17：预览优先走显卡（4080S 上 nvenc 比 veryfast 快数倍），
            # 探测不到就退回软编，参数与老版本完全一致，行为不变。
            if preview_codec() == "h264_nvenc":
                args += ["-c:v", "h264_nvenc", "-preset", "p4", "-tune", "ll",
                         "-rc", "vbr", "-cq", "23", "-b:v", "0", "-spatial-aq", "1"]
            else:
                args += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20"]
        else:
            # 关键帧间隔：越大体积越小、拖动越粗；同时钉住关键帧最少间隔。
            # 默认 50 帧 = 2 秒，和参数面板的默认项一致，菜单快捷导出也吃这个值。
            g = int(gop or 50)
            args += ["-g", str(g), "-keyint_min", str(max(1, g // 2))]
            # 8bit yuv420p 成片显式标 BT.709：不标的话部分播放器会按 BT.601 解，
            # 肤色和高饱和色会整体偏（这是"看着颜色不对"的常见来源）
            args += ["-colorspace", "bt709", "-color_primaries", "bt709",
                     "-color_trc", "bt709", "-color_range", "tv"]
            if cd == "hevc":
                # hvc1 标记不是可选装饰：不加的话 QuickTime / macOS 预览会认不出音视频流
                args += ["-c:v", "libx265", "-preset", "medium", "-tag:v", "hvc1"]
            elif cd == "hevc_nvenc":
                args += ["-c:v", "hevc_nvenc", "-preset", "p6", "-tune", "hq",
                         "-tag:v", "hvc1", "-rc", "vbr"]
            elif cd == "h264_nvenc":
                args += ["-c:v", "h264_nvenc", "-preset", "p6", "-tune", "hq",
                         "-profile:v", "high", "-level", _h264_level(H), "-rc", "vbr"]
            else:
                args += ["-c:v", "libx264", "-preset", "slow",
                         "-profile:v", "high", "-level", _h264_level(H)]
            # 码率控制：自定义平均码率优先；否则恒定质量（nvenc 用 cq + b:v 0）
            vb = float(vbitrate) if vbitrate else 0.0
            if vb > 0:
                k = int(vb * 1000)
                args += ["-b:v", f"{k}k", "-maxrate", f"{int(k * 1.4)}k",
                         "-bufsize", f"{int(k * 2)}k"]
            elif cd.endswith("nvenc"):
                args += ["-cq", str(int(crf or (21 if cd.startswith("hevc") else 18))),
                         "-b:v", "0"]
            else:
                args += ["-crf", str(crf or (21 if cd.startswith("hevc") else 18))]

        args += ["-pix_fmt", "yuv420p", "-r", str(ofps), "-movflags", "+faststart"]
        if audio_map and audio_on:
            ab = f"{abitrate or 192}k" if profile != "preview" else "128k"
            args += ["-c:a", "aac", "-b:a", ab,
                     "-ar", str(int(asr)), "-ac", str(int(ach))]
        else:
            args += ["-an"]
        args += [str(out)]
        self._last_out = out
        self._total_us = int(span / _fps() * 1_000_000)
        return args

    def render_still_sync(self, project, frame: int, out: Path,
                          canvas: tuple[int, int] = (1920, 1080), proxy: bool = True,
                          timeout: int = 20) -> bool:
        """同步渲一帧（拖动画面跟手用）：默认按工程画布 1920×1080，读代理，失败返回 False

        v0.7.96：由 `subprocess.run` 改成 Popen，句柄记在 `_still_proc` 上。
        关窗时静帧线程可能还在等 ffmpeg，子进程杀不掉就只能 terminate 线程，
        而线程死在管道上会把进程退出拖成 0xC0000409；`kill_still()` 直接杀 ffmpeg 最干净。
        """
        f = max(0, int(frame))
        args = self.build_cmd(project, Path(out), profile="preview",
                              window=(f, f + 1), canvas=canvas,
                              still=True, audio_on=False, proxy=proxy)
        proc = None
        try:
            proc = _popen(args, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, text=True)
            self._still_proc = proc
            try:
                proc.communicate(timeout=timeout)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.communicate()
                return False
            p = Path(out)
            return proc.returncode == 0 and p.exists() and p.stat().st_size > 1024
        except Exception:               # noqa: BLE001
            if proc is not None:
                try:
                    proc.kill()
                except Exception:       # noqa: BLE001
                    pass
            return False
        finally:
            self._still_proc = None

    def kill_still(self):
        """打断正在跑的静帧 ffmpeg（关窗 / 取消用）"""
        proc = getattr(self, "_still_proc", None)
        if proc is not None:
            try:
                proc.kill()
            except Exception:           # noqa: BLE001
                pass

    def build_audio_cmd(self, project, out: Path, fmt: str = "mp3",
                        abitrate: int | None = None,
                        window: tuple[int, int] | None = None,
                        asr: int = 48000, ach: int = 2,
                        loudnorm: bool = False, loud_i: float = -14.0) -> list[str]:
        """只导出音轨：复用 A1/A2 的取源与音量/淡入淡出，不建视频链，快得多。
        fmt: mp3 / wav（WAV 走 pcm_s16le）。asr / ach：采样率与声道数，
        混音内部统一 48 kHz 立体声，最后一步再落到目标规格。"""
        _set_project_fps(project)
        full = max(1, int(project.duration))
        if window:
            t0, t1 = max(0, int(window[0])), min(int(window[1]), full)
            t1 = max(t0 + 1, t1)
        else:
            t0, t1 = 0, full
        span = t1 - t0
        args = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                "-progress", "pipe:1", "-nostats"]
        chains, anchors, idx = [], [], 0
        for c in self._mix_clips(project):
            if not _audible(project, c):
                continue        # 静音轨导出的单独音频同样跳过
            p = self._resolve(c.src)
            if p is None:
                continue
            info = self.probe(p)
            if not info["audio"]:
                continue
            a_a = max(c.start, t0)
            a_b = min(c.start + c.dur, t1)
            if a_b <= a_a:
                continue
            a_off = a_a - c.start
            # 同 build_cmd：只导音轨时也要按变速后的源消耗取长
            args += ["-ss", f"{_a_seek(c, a_off):.3f}",
                     "-t", f"{_a_take(c, a_b - a_a, a_off):.3f}", "-i", str(p)]
            i = idx
            idx += 1
            a_len = a_b - a_a
            delay_ms = int(max(0, a_a - t0) * 1000 / _fps())
            tag = f"a{i}"
            # atrim 卡的是「源」时长：变速片段要先把源取足，再交给 atempo 压缩 /
            # 拉伸回输出时长。写成 a_len 的话 2× 只剩一半声音（历史 bug）。
            chains += _audio_chains(
                c, i, a_len, a_off, a_a, _voice_ranges(project),
                f",adelay={delay_ms}|{delay_ms},aresample=48000[{tag}]")
            anchors.append(tag)

        if len(anchors) == 1:
            mix = anchors[0]
        elif anchors:
            chains.append("".join(f"[{a}]" for a in anchors)
                          + f"amix=inputs={len(anchors)}:duration=longest:normalize=0[amix]")
            mix = "amix"
        else:
            # 工程里一个音频片段都没有：给一段等长静音，不至于导不出文件
            args += ["-f", "lavfi", "-i",
                     "anullsrc=channel_layout=stereo:sample_rate=48000"]
            chains.append(f"[0:a]atrim=0:{span / _fps():.3f},asetpts=PTS-STARTPTS[amix]")
            mix = "amix"
        # apad 先补静音：最后一个音频片段比工程短时，音轨也要和成片等长（不然
        # 拿去对字幕会整体错位）；atrim 再精确收到 span
        chains.append(f"[{mix}]apad,atrim=0:{span / _fps():.4f},asetpts=PTS-STARTPTS[aout]")
        # v0.7.40 响度统一：只导音轨时同样生效
        out_tag = "aout"
        if loudnorm:
            try:
                tgt = max(-40.0, min(-5.0, float(loud_i)))
            except (TypeError, ValueError):
                tgt = -14.0
            chains.append(f"[aout]loudnorm=I={tgt:g}:TP=-1.5:LRA=11[aln]")
            out_tag = "aln"

        args += ["-filter_complex", ";".join(chains), "-map", f"[{out_tag}]", "-vn"]
        if fmt == "wav":
            args += ["-c:a", "pcm_s16le"]
        else:
            args += ["-c:a", "libmp3lame", "-b:a", f"{int(abitrate or 192)}k"]
        args += ["-ar", str(int(asr)), "-ac", str(int(ach))]
        args += [str(out)]
        self._last_out = out
        self._total_us = int(span / _fps() * 1_000_000)
        return args

    # ---------- 执行 ----------
    def _spawn(self, args: list[str]) -> None:
        self._proc = QProcess(self)
        self._proc.setProcessChannelMode(QProcess.SeparateChannels)
        self._proc.readyReadStandardOutput.connect(self._on_out)
        self._proc.finished.connect(self._on_finish)
        self._proc.errorOccurred.connect(
            lambda e: self._fail(f"ffmpeg 启动失败：{e}"))
        self._proc.start(args[0], args[1:])

    def run(self, args: list[str], out: Path | None = None) -> bool:
        """给导出用：直接用外部构造好的参数跑，不碰缓存判断"""
        if self._proc is not None:
            return False
        self._last_out = Path(out) if out else self._last_out
        self._spawn(args)
        return True

    def frame_is_plain(self, project, frame: int) -> bool:
        """这一帧能不能直接拿源画面当预览（不跑 ffmpeg 出合成帧）。

        v0.8.20：插入素材后 mpv 已经在放源片，再叠一张 0.4～1.2 s 才渲好的合成帧，
        用户看到的是「源片 → 咔一下跳成成片」。无滤镜/无叠加/无调色时两者一致，
        这次渲染纯属白花，跳过即可。
        """
        try:
            f = int(frame)
            if f < 0:
                return False
            clips = project.all_clips()
            vis = []
            for t in project.tracks:            # 眼晴关掉的轨不进合成，也就不算「不纯」
                if getattr(t, "hidden", False):
                    continue
                for c in t.clips:
                    if (c.track in VIDEO_KINDS and not getattr(c, "disabled", False)
                            and c.start <= f < int(c.start + c.dur)):
                        vis.append(c)
            if len(vis) != 1:
                return False
            c = vis[0]
            if any(a.start <= f < int(a.start + a.dur)
                   for a in clips if a.track == ADJUST_KIND):
                return False
            if any(cap.track == CAPTION_KIND and (cap.name or "").strip()
                   and cap.start <= f < int(cap.start + cap.dur) for cap in clips):
                return False
            if c.xfade_dur and c.xfade_dur > 0:
                d = int(min(c.xfade_dur, c.dur))
                if c.start + c.dur - d <= f < c.start + c.dur:
                    return False
            if not _clip_plain(c):
                return False
            # 画布和源片比例不一致时，合成会补底色/留边，mpv 直放的观感不一定相同
            info = self.probe(self._resolve(c.src))
            if not info.get("w") or not info.get("h"):
                return False
            W, H = canvas_of(project)
            if abs((info["w"] / info["h"]) - (W / H)) > 0.005:
                return False
            return True
        except Exception:               # noqa: BLE001
            return False

    def prefetch(self, project, frame: int) -> bool:
        """空闲时只渲播放头所在的那一块进缓存（不拼整条、不发 finished）。

        用户按空格时这块已在缓存里，起播从 ~0.83 s 降到一次 loadfile。
        已经命中 / 有别的渲染在跑 / 工程没有块，都直接放弃。
        """
        if self._proc is not None or self._job is not None:
            return False
        try:
            segs = self.plan(project)
            if not segs:
                return False
            f = max(0, int(frame))
            pick = -1
            for i, s in enumerate(segs):
                if s["t0"] <= f < s["t1"]:
                    pick = i
                    break
            if pick < 0 or segs[pick]["hit"]:
                return False
            self._job = {"project": project, "out": self.cache_path(project),
                         "segs": segs, "idx": pick, "order": [pick], "cursor": 0,
                         "stream": False, "prefetch": True,
                         "done": sum(1 for s in segs if s["hit"]), "phase": "seg"}
            self._next_seg()
            return True
        except Exception:               # noqa: BLE001
            self._job = None
            return False

    def start(self, project, force: bool = False, stream: bool = False,
              from_frame: int | None = None) -> None:
        """异步渲染。整条缓存命中直接发 finished；否则按块补齐、再拼成整条。

        v0.8.18 stream=True：每渲完一块就发 seg_ready，UI 收到就先播，不必等整条。
        块的顺序从 from_frame 所在的那块开始往后，再回头补前面的 —— 用户按播放时
        最想先看到的是播放头那一段，而不是从头渲。
        """
        if self._proc is not None:
            return
        _set_project_fps(project)
        hit = None if force else self.cached(project)
        if hit:
            self.progress.emit(100)
            self.finished.emit(str(hit))
            return

        segs = self.plan(project, force=force)
        order = list(range(len(segs)))
        if from_frame is not None and segs:
            f = max(0, int(from_frame))
            first = 0
            for i, s in enumerate(segs):
                if s["t0"] <= f < s["t1"]:
                    first = i
                    break
            else:
                first = len(segs) - 1 if f >= segs[-1]["t1"] else 0
            order = list(range(first, len(segs))) + list(range(first - 1, -1, -1))
        self._job = {"project": project, "out": self.cache_path(project),
                     "segs": segs, "idx": -1, "order": order, "cursor": 0,
                     "stream": bool(stream),
                     "done": sum(1 for s in segs if s["hit"]), "phase": "seg"}
        self._next_seg()

    def _emit_seg(self, n: int) -> None:
        job = self._job
        if job is None or not job.get("stream"):
            return
        try:
            s = job["segs"][n]
            self.seg_ready.emit(str(s["path"]))
        except Exception:           # noqa: BLE001 —— 窗口已析构时别把渲染带崩
            pass

    def _next_seg(self) -> None:
        job = self._job
        if job is None:
            return
        order = job.get("order") or list(range(len(job["segs"])))
        while job["cursor"] < len(order):
            n = order[job["cursor"]]
            job["cursor"] += 1
            s = job["segs"][n]
            if s["hit"]:
                self._emit_seg(n)
                continue
            job["idx"] = n
            self._total_us = int((s["t1"] - s["t0"]) / _fps() * 1_000_000)
            self._spawn(self.build_cmd(job["project"], out=s["path"],
                                       window=(s["t0"], s["t1"])))
            return
        if job.get("prefetch"):        # 预取只负责把这一块塞进缓存，不拼整条
            self._job = None
            return
        self._concat()

    def _concat(self) -> None:
        """把已命中的块按顺序无损拼成整条代理片（-c copy，不重编码）。"""
        job = self._job
        if job is None:
            return
        segs, out = job["segs"], Path(job["out"])
        if len(segs) == 1:
            try:
                shutil.copyfile(segs[0]["path"], out)
            except Exception as e:
                self._job = None
                self._fail(f"分段拼接失败：{e}")
                return
            self._job = None
            self.progress.emit(100)
            self.finished.emit(str(out))
            return
        lst = self.cache_dir / f"concat_{self.signature(job['project'])}.txt"
        lst.write_text("".join(f"file '{s['path'].as_posix()}'\n" for s in segs),
                       encoding="utf-8")
        job["phase"] = "concat"
        self._total_us = 1          # 拼接按块数给个占位进度，由 _on_finish 收尾
        self._spawn(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                     "-progress", "pipe:1", "-nostats",
                     "-f", "concat", "-safe", "0", "-i", str(lst),
                     "-c", "copy", "-movflags", "+faststart", str(out)])

    def _on_out(self):
        if not self._proc:
            return
        data = bytes(self._proc.readAllStandardOutput()).decode("utf-8", "ignore")
        for m in re.finditer(r"out_time_us=(\d+)", data):
            us = int(m.group(1))
            if self._total_us <= 0:
                continue
            job = self._job
            if job is not None and job.get("prefetch"):
                continue          # 预取不占进度条
            if job is not None and job.get("phase") == "seg":
                n = max(1, len(job["segs"]))
                frac = min(1.0, us / self._total_us)
                self.progress.emit(min(99, int((job["done"] + frac) * 100 / n)))
            else:
                self.progress.emit(min(99, int(us * 100 / self._total_us)))

    def _on_finish(self, code: int, status):
        err = b""
        if self._proc:
            err = bytes(self._proc.readAllStandardError())
        self._proc = None
        job = self._job
        if code != 0:
            if job is not None and job.get("prefetch"):
                self._job = None      # 预取失败就当没做过，别弹错
                return
            self._job = None
            self._fail(err.decode("utf-8", "ignore")[-800:] or f"ffmpeg 退出码 {code}")
            return
        if job is not None and job.get("phase") == "seg":
            n = job["idx"]
            if 0 <= n < len(job["segs"]):
                job["segs"][n]["hit"] = True
                job["done"] += 1
                self._emit_seg(n)
            self._next_seg()
            return
        out = Path(job["out"]) if job is not None else self._last_out
        self._job = None
        self.progress.emit(100)
        try:
            self.finished.emit(str(out))
        except RuntimeError:
            pass

    def _fail(self, msg: str):
        self._proc = None
        self._job = None
        try:
            self.failed.emit(msg)
        except RuntimeError:          # 窗口/对象已析构时的迟到回调
            pass

    def stop(self):
        if self._proc is not None:
            self._proc.kill()
            self._proc = None
        self._job = None











