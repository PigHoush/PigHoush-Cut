"""PigHoush Cut 的 MCP 壳（阶段 3）：把 `/v1/*` 原样包成 MCP tools。

传输：stdio，换行分隔的 JSON-RPC 2.0（MCP 的标准 stdio 帧，不是 Content-Length）。
身份：纯代理 —— 自己不开工程、不建窗口，只连一个已经在跑的 `--api` 服务。

起法：
    python -m app.api.mcp                       # 连 runtime\\cache\\api.json 里那台
    python -m app.api.mcp --spawn --project X   # 没有服务就自己拉一个，退出时收掉
    python -m app.api.mcp --port 8765 --token t # 手填（PIGCUT_API_PORT / PIGCUT_API_TOKEN 也认）

为什么单独一层而不是让模型直接打 HTTP：MCP 客户端只认 tools，且抽帧要回图片内容
（image/png → base64），这层负责把二进制转成 MCP 的 image content block。
"""
from __future__ import annotations

import base64
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
API_INFO = ROOT / "runtime" / "cache" / "api.json"
PROTOCOL = "2024-11-05"
SERVER_INFO = {"name": "pighoush-cut", "version": "1.1"}
MAX_TEXT = 60_000          # 单次回给模型的文本上限（转写全文可能很长）

# MCP `initialize` 里下发给模型的说明书（v0.8.44）。以前这些规矩只写在文档里，
# 模型看不到，只能一头撞 422 才知道"删轨不让""抽帧限流"。现在接上就先读这段。
INSTRUCTIONS = """\
你是 PigHoush Cut（本地视频剪辑器）的操作代理。工程结构是「工程 → 轨道 → 片段」。

【单位】一切时间都是**帧**。ops 里只写整数帧（`start`/`dur`/`frame`），
秒只在 tool 参数（`t`）里出现，服务端按工程 fps 换算；工程 25fps 时 1 秒 = 25 帧。

【轨道】默认 5 条，`track` 字段填 **kind**，不是标签：
video（V1）/ overlay（V2）/ caption（T1）/ voice（A1）/ bgm（A2）。
轨道不够用 `add_track`（kind 取 video/overlay/voice/bgm/caption）加一条；
新轨按界面的规则排号（V3/A3…），画中画轨落在主视频上面。

【转场】要叠化就用 `transition`（`clip_id` + `kind` + `dur`），它会让本段尾部淡出、
下一段提前入画淡入，两段真重叠；`dur=0` 清掉。**别用 `set_attr` 写 `xfade`** ——
那样只有淡出淡入、没有重叠，成片是一段暗场。

【多机位】`state` 里 `mc_live=true` 的片段有几个机位（`mc_angles` 名字列表、
`mc_active` 当前第几个）。切机位用 `switch_angle`（`clip_id` + `angle` 序号 0 起，
或 `name` 机位名）：位置、时长、变换全不动，只换源素材与源入点。
**别用 `set_attr` 写 `src`** —— src 与 multicam.active 会错位，工程就乱了。

【变速】整段匀速用 `set_attr` 的 `speed`；要变速曲线（蒙太奇 / 英雄时刻 / 子弹时间 /
跳接，或自定义）用 `speed_curve`：`pts`（2~12 个速度值 0.1~10）或 `preset` 名字，
可选 `pos`（等长归一化横坐标）。变速**不改时长**，只改这段吃掉多少源素材；
快放过猛会回 warning 告诉你需要多少帧源素材。

【推荐流程】
1. `pigcut_version` 确认连得上，顺便看 `features` 里有没有 `if_rev`。
2. `pigcut_state` 看结构，**记下 `rev`**（工程指纹，10 位十六进制）。
3. 需要看画面就 `pigcut_frame`；需要文案/静音点就 `pigcut_analysis`。
4. `pigcut_ops` 先 `dry_run=true` 跑一遍，检查回包里的 `changes`
   （added / removed / changed 逐片段列出，`changed` 带字段前后值）和
   `duration.before → after`，确认这就是你要的效果。
5. 真写时带 `if_rev=<上一步的 rev>`：工程在你看过之后被别人改过，会回 409 `stale`
   —— 那就重读 `pigcut_state` 重算，不要硬写。
6. `pigcut_render` 出片 → `pigcut_job(wait_s=120)` 一次等到终态，拿 `out_path`。
7. 写歪了用 `pigcut_history` 找批次 → `pigcut_undo(batch_id)` 退回那一批之前
   （注意：从这批起的后续批次会一起丢掉，回包 `dropped` 会列出来）。

【批次】每次真写都会带回 `batch_id`（`b1`/`b2`…），服务端留最近 30 批。
撤第 N 批 = 工程回到第 N 批开始前的状态，所以第 N 批之后的批次全部失效。

【硬规矩（违反会直接报错，别试）】
- 一批 ops 是事务：任何一条不合法 → 整批拒绝，工程一个字节都不动。
- 一批最多 200 条；再多分几批。
- 不能删轨（只能删片段）；要加轨走 `add_track`，调整层轨道得在界面里加。
- 导出只能写 `runtime\\exports` 或白名单目录。
- `pigcut_frame` 限流 1 次/秒，别连发。
- 分析默认走 CPU（`allow_gpu=false`）；用户正在跑片时不要开 GPU。
- 路径只能引用工程目录、素材库、或白名单里的文件。

【一条命令出片】素材还没进工程、只想"给素材直接出成片"，用 `pigcut_pipeline`：
它自己起独立进程跑「导入 → 转写 → 按静音/场景切 → 字幕入轨 → 出片」，
不碰当前工程，回报告带新工程路径和成片路径。
"""


# ---------------------------------------------------------------- 传输
class ApiDown(RuntimeError):
    pass


class Client:
    """连本地 `/v1` 的薄客户端；端口/令牌/主机优先 env，其次 runtime\\cache\\api.json。

    v0.8.46：主机也能指 —— `PIGCUT_API_HOST=192.168.1.20` 就打到那台机器
    （Cut 面板里把访问范围切成局域网后，别的机器上的 agent 才连得上）。
    """

    def __init__(self, port: int | None = None, token: str | None = None,
                 host: str | None = None):
        self._port = int(port) if port else None
        self._token = token
        self._host = (host or "").strip() or None
        self._info_mtime = 0.0
        self._info: dict = {}

    @staticmethod
    def _norm(host) -> str:
        h = str(host or "").strip()
        # 0.0.0.0 / :: 是"监听所有网卡"的写法，不能当目标地址去连
        return "127.0.0.1" if h in ("", "0.0.0.0", "::", "::0") else h

    def info(self) -> dict:
        if self._port:
            host = self._norm(self._host or os.environ.get("PIGCUT_API_HOST") or "127.0.0.1")
            return {"port": self._port, "token": self._token or "", "host": host}
        try:
            st = API_INFO.stat()
        except OSError:
            raise ApiDown(f"没找到 {API_INFO}：先用 `python -m app.main --api` 起服务，"
                          f"或给 --spawn") from None
        if st.st_mtime != self._info_mtime or not self._info:
            self._info = json.loads(API_INFO.read_text(encoding="utf-8"))
            self._info_mtime = st.st_mtime
        self._port = int(os.environ.get("PIGCUT_API_PORT") or self._info.get("port") or 0) or None
        self._token = os.environ.get("PIGCUT_API_TOKEN") or self._info.get("token") or ""
        self._host = (self._host or os.environ.get("PIGCUT_API_HOST")
                      or self._info.get("host") or "127.0.0.1")
        self._host = self._norm(self._host)
        if not self._port:
            raise ApiDown("api.json 里没有端口")
        return {"port": self._port, "token": self._token, "host": self._host}

    def request(self, method: str, path: str, body=None, timeout: float = 180.0,
                raw: bool = False):
        info = self.info()
        url = f"http://{info['host']}:{info['port']}" + urllib.parse.quote(path, safe="/?=&:%")
        data = None
        if body is not None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(url, data=data, method=method)
        req.add_header("X-PigCut-Token", info["token"])
        if data is not None:
            req.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                payload = resp.read()
                code = resp.status
                ctype = resp.headers.get("Content-Type", "")
        except urllib.error.HTTPError as e:
            payload, code = e.read(), e.code
            ctype = e.headers.get("Content-Type", "")
        except (urllib.error.URLError, ConnectionError) as e:
            raise ApiDown(f"连不上 {info['host']}:{info['port']}（{e}）") from None
        if raw:
            return code, payload, ctype
        try:
            return code, json.loads(payload.decode("utf-8"))
        except Exception:                       # noqa: BLE001
            return code, {"_raw": payload[:400].decode("utf-8", "replace")}


# ---------------------------------------------------------------- tools
def _t(name: str, desc: str, props: dict, required=()) -> dict:
    return {"name": name, "description": desc,
            "inputSchema": {"type": "object", "properties": props,
                            "required": list(required)}}


S_TIME = {"type": "number", "description": "秒（与 frame 二选一）"}
S_FRAME = {"type": "integer", "description": "帧号（与 t 二选一）；工程 25fps 时 t=1 ↔ frame=25"}

TOOLS = [
    _t("pigcut_version", "看接口版本、引擎版本、工程路径与 fps、支持的能力（features）。"
                         "任何操作前先调一次确认连得上。", {}),
    _t("pigcut_state", "读工程结构（轨道 + 片段摘要），顶层 rev 是工程指纹（写 ops 时当 if_rev 用）。"
                       "默认摘要，full=true 给全字段，大工程用 limit/cursor 分页。",
       {"full": {"type": "boolean", "description": "全字段（含 kf / fx_stack / 调色）"},
        "limit": {"type": "integer", "description": "最多返回几个片段"},
        "cursor": {"type": "integer", "description": "从第几个片段起（与 limit 配合翻页）"}}),
    _t("pigcut_clip", "读单个片段的全部字段（按片段 id）。",
       {"clip_id": {"type": "integer", "description": "片段 id（从 pigcut_state 里拿）"}},
       ("clip_id",)),
    _t("pigcut_media", "列素材库（路径 / 时长 / 分辨率 / 是否存在）。", {}),
    _t("pigcut_frame", "抽一帧图给模型看构图（限流 1 次/秒）。默认把 PNG 直接内联回图片。",
       {"t": S_TIME, "frame": S_FRAME,
        "w": {"type": "integer", "description": "宽 64~3840，默认 960"},
        "inline": {"type": "boolean", "description": "是否内联图片（默认 true）；false 只回路径"}}),
    _t("pigcut_analysis", "跑分析：transcript（转写）/ silence（静音段）/ scenes（场景切点）/ beats（卡点）。"
                          "长任务先等 10 秒，超了回 job_id 让你轮询 pigcut_job。",
       {"kind": {"type": "string", "enum": ["transcript", "silence", "scenes", "beats"]},
        "src": {"type": "string", "description": "素材绝对路径（scenes 不用给，读工程 V1）"},
        "fps": {"type": "integer", "description": "换算帧号用，默认工程 fps"},
        "allow_gpu": {"type": "boolean", "description": "默认 false 走 CPU，别抢正在跑片的显卡"},
        "language": {"type": "string", "description": "转写语种，默认 auto"},
        "model": {"type": "string", "description": "whisper 模型名，默认沿用工程配置"}},
       ("kind",)),
    _t("pigcut_ops", "改工程（唯一写入口）。一批 ops 要么全成要么整批拒绝、工程零改动。"
                     "先用 dry_run=true 看「打算怎么改」+ changes（动了哪几个片段），"
                     "确认后带 if_rev 真写。",
       {"ops": {"type": "array", "description": "op 数组，最多 200 条",
                "items": {"type": "object"}},
        "dry_run": {"type": "boolean", "description": "只算不落盘（推荐先来一遍）"},
        "if_rev": {"type": "string", "description":
                   "可选乐观锁：填 pigcut_state 拿到的 rev。工程已被改过则回 stale 409，"
                   "此时重读 state 重算，不要硬写"},
        "request_id": {"type": "string", "description": "幂等键，重发同一 id 不会重复应用"},
        "save": {"type": "boolean", "description": "真写后是否立刻存盘（默认 true，落 .bak）"}},
       ("ops",)),
    _t("pigcut_history", "列最近改过的批次（新的在前）：batch_id / 条数 / rev 前后 / 动了什么。"
                             "想退回某一批之前，就拿这里的 batch_id 调 pigcut_undo。",
       {"limit": {"type": "integer", "description": "最多列几条，默认全部（账本最多 30 条）"}}),
    _t("pigcut_undo", "按批次撤销：把工程盖回那一批「改之前」的样子。"
                      "语义是从这一批起往下全丢，返回 dropped 列出被丢掉的批次。"
                      "内挂模式下同时压一条 Ctrl+Z 记录，用户还能反悔。",
       {"batch_id": {"type": "string", "description": "pigcut_history 里的 batch_id"}},
       ("batch_id",)),
    _t("pigcut_job", "查 / 取消 / 等一个异步 job（分析或出片）。"
                     "wait_s>0 时在服务端等它到终态再回（最多 600 秒），省得自己轮询。",
       {"job_id": {"type": "string"},
        "cancel": {"type": "boolean", "description": "true = 取消"},
        "wait_s": {"type": "integer", "description": "最多等多久（秒，0~600），默认 0 立即返回"}},
       ("job_id",)),
    _t("pigcut_render", "出片（异步）。返回 job_id，用 pigcut_job 轮询到 done 拿 out_path。",
       {"job": {"type": "string", "description": "编码档：h264 / hevc / h264_nvenc / hevc_nvenc"},
        "span": {"type": "array", "items": {"type": "integer"},
                 "description": "[起帧, 止帧]，不给就全片"},
        "canvas": {"type": "array", "items": {"type": "integer"}, "description": "[宽, 高]"},
        "out_dir": {"type": "string", "description": "导出目录，必须在 runtime\\exports 或白名单内"}}),
    _t("pigcut_pipeline", "全自动流水线：给一组素材，一条命令跑完「导入 → 转写 → 按静音/场景切 → "
                          "字幕入轨 → 出片」，回报告（工程路径、剪切前后时长、字幕条数、成片路径）。"
                          "它自己起独立进程跑，不与 --api 抢同一个工程；跑完在报告里给新工程路径。",
       {"plan": {"type": "object", "description":
                 "计划对象：{name, media:[路径...], project?: 落盘路径, fps?, canvas?:[w,h], "
                 "dry_run?, options?:{transcript?, cut?:{silence,pad_s,min_s,scenes}, "
                 "caption?:{enabled,max_chars}, render?:{enabled,profile,out_dir,name}}}"},
        "timeout_s": {"type": "integer", "description": "最长跑多久，默认 3600 秒"}},
       ("plan",)),
]


def _pipeline_tool(args: dict) -> dict:
    """全自动流水线：把 plan 写成文件、起一个 `--pipeline` 子进程跑完，回它的报告。

    为什么开子进程而不是自己 import 着跑：流水线要写工程文件，而 `--api` 可能正开着
    同一个文件。独立进程 + 独立工程路径才是单写者，壳本身仍然只当代理。
    """
    plan = args.get("plan")
    if not isinstance(plan, dict) or not plan.get("media"):
        return {"content": [{"type": "text",
                             "text": "plan 要是带 media 数组的对象（先看 pigcut_pipeline 的 schema）"}],
                "isError": True}
    work = ROOT / "runtime" / "cache" / "mcp_pipeline"
    work.mkdir(parents=True, exist_ok=True)
    plan_file = work / f"plan-{time.strftime('%Y%m%d-%H%M%S')}-{os.getpid()}.json"
    plan_file.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
    env = dict(os.environ)
    env.setdefault("PIGCUT_NO_PROXY", "1")
    env.setdefault("PYTHONIOENCODING", "utf-8")
    timeout = float(args.get("timeout_s") or 3600)
    try:
        r = subprocess.run([sys.executable, "-m", "app.main", "--pipeline", str(plan_file)],
                           cwd=str(ROOT), env=env, capture_output=True, text=True,
                           encoding="utf-8", errors="replace",
                           timeout=timeout, creationflags=0x08000000)
    except subprocess.TimeoutExpired:
        return {"content": [{"type": "text",
                             "text": f"流水线超时（{int(timeout)}s）：{plan_file}"}],
                "isError": True}
    out = (r.stdout or "").strip()
    if r.returncode != 0:
        tail = (out or r.stderr or "").strip().splitlines()[-12:]
        return {"content": [{"type": "text",
                             "text": f"流水线失败（exit={r.returncode}）：\n" + "\n".join(tail)}],
                "isError": True}
    # stdout 前面是进度行，最后一段是报告 JSON
    start = out.rfind("\n{")
    body = out[start + 1:] if start >= 0 else out
    try:
        report = json.loads(body)
    except json.JSONDecodeError:
        return {"content": [{"type": "text", "text": _clip(out)}], "isError": False}
    return {"content": [{"type": "text", "text": _clip(json.dumps(report, ensure_ascii=False,
                                                                  indent=1))}],
            "isError": False}


def _clip(text: str) -> str:
    if len(text) <= MAX_TEXT:
        return text
    return text[:MAX_TEXT] + f"\n…（已截断，原文 {len(text)} 字符；用分页/limit 取剩下的）"


def call_tool(client: Client, name: str, args: dict) -> dict:
    """返回 MCP 的 CallToolResult。"""
    def text(payload) -> dict:
        body = json.dumps(payload, ensure_ascii=False, indent=1) if not isinstance(payload, str) else payload
        return {"content": [{"type": "text", "text": _clip(body)}], "isError": False}

    def err(msg: str) -> dict:
        return {"content": [{"type": "text", "text": _clip(str(msg))}], "isError": True}

    try:
        if name == "pigcut_version":
            return text(client.request("GET", "/v1/version", timeout=10)[1])

        if name == "pigcut_state":
            q = []
            if args.get("full"):
                q.append("full=1")
            if args.get("limit"):
                q.append(f"limit={int(args['limit'])}")
            if args.get("cursor"):
                q.append(f"cursor={int(args['cursor'])}")
            code, r = client.request("GET", "/v1/state" + ("?" + "&".join(q) if q else ""))
            return text(r) if code == 200 else err(f"读工程失败 {code}：{r}")

        if name == "pigcut_clip":
            code, r = client.request("GET", f"/v1/clip/{int(args['clip_id'])}")
            return text(r) if code == 200 else err(f"读片段失败 {code}：{r}")

        if name == "pigcut_media":
            code, r = client.request("GET", "/v1/media")
            return text(r) if code == 200 else err(f"读素材库失败 {code}：{r}")

        if name == "pigcut_frame":
            q = []
            if args.get("frame") is not None:
                q.append(f"frame={int(args['frame'])}")
            elif args.get("t") is not None:
                q.append(f"t={float(args['t'])}")
            else:
                return err("要给 t（秒）或 frame（帧号）")
            if args.get("w"):
                q.append(f"w={int(args['w'])}")
            q.append("meta=1")
            code, meta = client.request("GET", "/v1/frame?" + "&".join(q))
            if code != 200:
                return err(f"抽帧失败 {code}：{meta}")
            if args.get("inline", True) is False:
                return text(meta)
            # 直接读落盘的那张，不再打一次接口 —— 抽帧限流 1 次/秒，
            # 第二次请求会被 429 挡掉（一开始就是这么错的）
            try:
                png = Path(meta["path"]).read_bytes()
            except (KeyError, OSError) as e:
                return text({"meta": meta, "note": f"图片没读到：{e}"})
            return {"content": [{"type": "text", "text": json.dumps(meta, ensure_ascii=False)},
                                {"type": "image", "data": base64.b64encode(png).decode("ascii"),
                                 "mimeType": "image/png"}],
                    "isError": False}

        if name == "pigcut_analysis":
            kind = str(args.get("kind") or "")
            q = [f"kind={urllib.parse.quote(kind)}"]
            if args.get("src"):
                q.append("src=" + urllib.parse.quote(str(args["src"])))
            if args.get("fps"):
                q.append(f"fps={int(args['fps'])}")
            if args.get("language"):
                q.append("language=" + urllib.parse.quote(str(args["language"])))
            if args.get("model"):
                q.append("model=" + urllib.parse.quote(str(args["model"])))
            q.append("allow_gpu=1" if args.get("allow_gpu") else "allow_gpu=0")
            code, r = client.request("GET", "/v1/analysis?" + "&".join(q), timeout=240)
            if code == 202:
                r = dict(r or {})
                r["_hint"] = "长任务已排队，用 pigcut_job(job_id) 轮询到 done 再取 result"
            return text(r) if code in (200, 202) else err(f"分析失败 {code}：{r}")

        if name == "pigcut_ops":
            body = {"ops": args.get("ops") or [],
                    "dry_run": bool(args.get("dry_run")),
                    "request_id": args.get("request_id") or f"mcp-{int(time.time() * 1000)}"}
            if "save" in args:
                body["save"] = bool(args["save"])
            if args.get("if_rev"):
                body["if_rev"] = str(args["if_rev"])
            code, r = client.request("POST", "/v1/ops", body)
            return text(r) if code == 200 else err(f"改工程失败 {code}：{r}")

        if name == "pigcut_history":
            q = ""
            if args.get("limit"):
                q = "?limit=%d" % int(args["limit"])
            code, r = client.request("GET", "/v1/history" + q)
            return text(r) if code == 200 else err(f"查历史失败 {code}：{r}")

        if name == "pigcut_undo":
            body = {"batch_id": str(args["batch_id"])}
            code, r = client.request("POST", "/v1/undo", body, timeout=60)
            return text(r) if code == 200 else err(f"撤销失败 {code}：{r}")

        if name == "pigcut_job":
            jid = urllib.parse.quote(str(args["job_id"]))
            if args.get("cancel"):
                code, r = client.request("DELETE", f"/v1/job/{jid}", timeout=30)
                return text(r) if code in (200, 202) else err(f"取消失败 {code}：{r}")
            wait = max(0, min(600, int(args.get("wait_s") or 0)))
            deadline = time.time() + wait
            while True:
                code, r = client.request("GET", f"/v1/job/{jid}", timeout=30)
                if code not in (200, 202):
                    return err(f"job 查询失败 {code}：{r}")
                st = str((r or {}).get("status") or "")
                if not wait or st in ("done", "failed", "cancelled", "error"):
                    return text(r)
                if time.time() >= deadline:
                    r = dict(r or {})
                    r["_hint"] = f"等了 {wait}s 还没完（当前 {st}），可以再调一次 wait_s"
                    return text(r)
                time.sleep(1.0)

        if name == "pigcut_render":
            body = {}
            for k in ("job", "span", "canvas", "out_dir"):
                if args.get(k) not in (None, "", []):
                    body[k] = args[k]
            code, r = client.request("POST", "/v1/render", body, timeout=60)
            if code == 202:
                r = dict(r or {})
                r["_hint"] = "出片在跑，用 pigcut_job(job_id) 轮询到 done 拿 out_path"
            return text(r) if code in (200, 202) else err(f"出片请求失败 {code}：{r}")

        if name == "pigcut_pipeline":
            return _pipeline_tool(args)

        return err(f"没有这个 tool：{name}")
    except ApiDown as e:
        return err(f"{e}")
    except Exception as e:                      # noqa: BLE001 —— 别把模型调用打崩
        return err(f"{type(e).__name__}: {e}")


# ---------------------------------------------------------------- JSON-RPC
def handle(client: Client, msg: dict) -> dict | None:
    mid = msg.get("id")
    method = msg.get("method") or ""
    params = msg.get("params") or {}

    def ok(result):
        return {"jsonrpc": "2.0", "id": mid, "result": result}

    def fail(code: int, message: str):
        return {"jsonrpc": "2.0", "id": mid, "error": {"code": code, "message": message}}

    if mid is None and method.startswith("notifications/"):
        return None                              # 通知不回应
    if method == "initialize":
        return ok({"protocolVersion": PROTOCOL,
                   "capabilities": {"tools": {"listChanged": False}},
                   "serverInfo": SERVER_INFO,
                   "instructions": INSTRUCTIONS})
    if method == "ping":
        return ok({})
    if method == "tools/list":
        return ok({"tools": TOOLS})
    if method == "tools/call":
        name = str(params.get("name") or "")
        args = params.get("arguments") or {}
        if name not in {t["name"] for t in TOOLS}:
            return fail(-32602, f"未知 tool：{name}")
        return ok(call_tool(client, name, args))
    if method in ("resources/list", "prompts/list"):
        return ok({"resources": []} if method.startswith("resources") else {"prompts": []})
    return fail(-32601, f"MCP 壳不支持 {method}")


def serve_stdio(client: Client, stdin=None, stdout=None) -> int:
    """读一行一个 JSON，回一行一个 JSON；EOF 退出。"""
    fin = stdin or sys.stdin.buffer
    fout = stdout or sys.stdout.buffer
    for line in fin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line.decode("utf-8"))
        except UnicodeDecodeError:
            msg = json.loads(line)
        except json.JSONDecodeError as e:
            out = {"jsonrpc": "2.0", "id": None,
                   "error": {"code": -32700, "message": f"JSON 解析失败：{e}"}}
            fout.write((json.dumps(out, ensure_ascii=False) + "\n").encode("utf-8"))
            fout.flush()
            continue
        if isinstance(msg, list):                # 批量（MCP 允许，虽然少见）
            outs = [r for r in (handle(client, m) for m in msg) if r is not None]
            if outs:
                fout.write((json.dumps(outs, ensure_ascii=False) + "\n").encode("utf-8"))
                fout.flush()
            continue
        out = handle(client, msg)
        if out is None:
            continue
        fout.write((json.dumps(out, ensure_ascii=False) + "\n").encode("utf-8"))
        fout.flush()
    return 0


def spawn_api(project: str | None, port: int = 0) -> subprocess.Popen:
    """自己拉一个 --api 子进程，等它把 api.json 写出来。"""
    cmd = [sys.executable, "-m", "app.main", "--api", "--port", str(port or 0)]
    if project:
        cmd += ["--project", project]
    env = dict(os.environ)
    env["PIGCUT_NO_PROXY"] = "1"
    proc = subprocess.Popen(cmd, cwd=str(ROOT), env=env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    deadline = time.time() + 45
    while time.time() < deadline:
        try:
            info = json.loads(API_INFO.read_text(encoding="utf-8"))
            if int(info.get("pid") or 0) == proc.pid or info.get("port"):
                time.sleep(0.6)                  # 等 serve() 真正 listen
                return proc
        except (OSError, ValueError):
            pass
        if proc.poll() is not None:
            raise ApiDown(f"--api 子进程退出（code={proc.returncode}）")
        time.sleep(0.3)
    raise ApiDown("等 --api 起服务的 api.json 超时（45 s）")


def main(argv=None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)

    def opt(name, default=None):
        if name in args:
            i = args.index(name)
            if i + 1 < len(args):
                return args[i + 1]
        return default

    if "--help" in args or "-h" in args:
        print(__doc__)
        return 0
    port = opt("--port")
    port = int(port) if port else None
    token = opt("--token")
    child = None
    if "--spawn" in args:
        try:
            child = spawn_api(opt("--project"), port or 0)
            port = None                          # spawn 后走 api.json
            token = None                         # 令牌也在 api.json 里
        except ApiDown as e:
            print(f"[mcp] {e}", file=sys.stderr)
            return 2
    client = Client(port=port, token=token)
    try:
        return serve_stdio(client)
    finally:
        if child is not None and child.poll() is None:
            child.terminate()
            try:
                child.wait(timeout=8)
            except subprocess.TimeoutExpired:
                child.kill()


if __name__ == "__main__":
    sys.exit(main())