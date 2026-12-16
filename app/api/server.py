"""`--api` 的无界面 HTTP 服务（阶段 1）。

约束（契约第 1/3 节）：
- 只绑 `127.0.0.1`；端口 `config.json` → `api_port`（env `PIGCUT_API_PORT`），
  填 0 = 随机；绑不上就逐个 +1 试到 8775，实际端口写 `runtime\\cache\\api.json`
- 令牌：env `PIGCUT_API_TOKEN` 优先 → `config.json` 的 `api_token`（手填才生效）→
  `runtime\\cache\\api_token.txt`（首次自动生成并留在本地，**不写 config.json**，免得令牌被提交）
- 写操作单锁；同一 `request_id` 重发直接回上次结果（幂等）
- 任何写盘之前先落 `.bak.<时间戳>`，最多留 5 份

这里**不用** Qt 的 HTTP 栈：`http.server` 够用，而且不占 GUI 线程。
"""
from __future__ import annotations

import copy
import json
import os
import secrets
import shutil
import socket
import threading
import time
import traceback
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .. import config
from ..engine.compositor import ENGINE_TAG
from ..io import otio
from .ops import apply_ops
from .schema import API_VERSION, ApiError, clip_full, project_rev, state_summary

MAX_BATCHES = 30          # 批次账本留多少条（每条一份整工程快照，别无限长）
SSE_GAP = 0.3             # SSE 推间隔（秒）：够密到进度条平滑，又不刷空包
SSE_MAX_S = 1800.0        # 单条进度流最长挂多久，超时就发 end 让客户端重连

# 能力清单（`/v1/version` 里回）：客户端据此判"这个版本能不能用 if_rev / 看 changes"，
# 不用靠文档猜。只增不删。
FEATURES = ("rev", "ops_diff", "if_rev", "batch_undo", "sse", "analysis_words",
            "silence_auto", "assembly_defaults")

MAX_BODY = 4 * 1024 * 1024        # 4 MB
BAK_KEEP = 5
JOB_KEEP = 50
FRAME_MIN_GAP = 1.0               # 抽帧限流：1 次/秒（契约第 5 节）
FRAME_W_MIN, FRAME_W_MAX = 64, 3840
ANALYSIS_WAIT = 10.0              # 短分析先等 10s，超了转 job（契约第 5 节）


def _pipeline_defaults() -> dict:
    """v0.8.56 拼装层默认值定稿：让 agent 直接读到，不用翻文档猜。

    取的是 `pipeline.DEFAULT_OPTIONS` 的深拷贝（不共享可变对象 —— 客户端
    只是在回包里看一眼，但服务端不能因为它被改而串味）。导入失败就当没有，
    版本探测比整条 `/v1/version` 挂掉重要。
    """
    try:
        import copy

        from .pipeline import DEFAULT_OPTIONS
        return copy.deepcopy(DEFAULT_OPTIONS)
    except Exception:                # noqa: BLE001
        return {}


# ---------------------------------------------------------------- 令牌
def _token_file() -> Path:
    """自动生成的令牌落 `runtime\\cache\\api_token.txt`（runtime 不入库），
    绝不写进受版本管理的 `config.json` —— 否则一提交就把令牌推上 GitHub。"""
    from ..roots import ROOT

    return ROOT / "runtime" / "cache" / "api_token.txt"


def resolve_token() -> str:
    env = (os.environ.get("PIGCUT_API_TOKEN") or "").strip()
    if env:
        return env
    cur = str(config.load().get("api_token") or "").strip()
    if cur:
        return cur
    tf = _token_file()
    try:
        kept = tf.read_text(encoding="utf-8").strip()
    except OSError:
        kept = ""
    if kept:
        return kept
    tok = secrets.token_hex(16)
    tf.parent.mkdir(parents=True, exist_ok=True)
    tf.write_text(tok + "\n", encoding="utf-8")
    return tok


# ---------------------------------------------------------------- 服务体
def backup_project(p: Path, keep: int = BAK_KEEP) -> Path | None:
    """落一份 `<工程名>.bak.<时间戳>.otio`，只留最近 keep 份。返回备份路径。"""
    p = Path(p)
    if not p.exists():
        return None
    ts = datetime.now().strftime("%Y%m%d-%H%M%S-%f")[:-3]
    bak = p.with_name(f"{p.stem}.bak.{ts}{p.suffix}")
    try:
        shutil.copy2(p, bak)
    except OSError as e:
        raise ApiError("internal", f"备份工程失败，已中止写入：{e}",
                       {"path": str(p)}) from None
    for old in sorted(p.parent.glob(f"{p.stem}.bak.*{p.suffix}"))[:-keep]:
        try:
            old.unlink()
        except OSError:
            pass
    return bak


def save_with_backup(project, media, path) -> Path:
    p = Path(path)
    backup_project(p)
    try:
        return otio.save(project, p, media=media)
    except Exception as e:              # noqa: BLE001
        raise ApiError("internal", f"写工程失败：{e}", {"path": str(p)}) from None


class ApiServer:
    def __init__(self, root: Path, project_path: Path | None = None, port: int = 8765,
                 token: str = "", extra_roots=None, live=None, host: str = "127.0.0.1"):
        self.root = Path(root)
        self.token = token
        self.host = host or "127.0.0.1"
        cfg = config.load()
        raw_extra = cfg.get("api_extra_roots") or []
        if isinstance(raw_extra, str):          # 手写成单条路径也认
            raw_extra = [raw_extra]
        env_extra = [x for x in (os.environ.get("PIGCUT_API_ROOTS") or "").split(os.pathsep)
                     if x.strip()]
        self.extra_roots = [str(x) for x in raw_extra] + env_extra + \
                           [str(x) for x in (extra_roots or [])]
        if project_path is None:                # v0.8.43：GUI 内挂模式，工程由 live 提供
            from ..model.project import empty_project
            self.project, self.media, self.relinked = empty_project("未命名工程"), [], []
            self.project_path = self.root / "runtime" / "cache" / "api_live.otio"
        else:
            self.project_path = Path(project_path)
            self.project, self.media, self.relinked = otio.load_bundle(self.project_path)
        self._write_lock = threading.Lock()
        self._save_lock = threading.Lock()
        self._seen: dict[str, tuple[int, dict]] = {}
        self.jobs: dict[str, dict] = {}
        self._job_seq = 0
        self._job_lock = threading.Lock()
        # v0.8.45：批次账本 —— 每批成功写入记一条，带"改之前"的整工程快照，
        # 供 /v1/undo 按 batch 回退（多轮之后也能退到第 2 步，不必一路 Ctrl+Z）
        self.batches: list[dict] = []
        self._snaps: dict[str, dict] = {}
        self._batch_seq = 0
        self._batch_lock = threading.Lock()
        self._render_busy = threading.Lock()
        # v0.8.43：GUI 内挂（app\ui\api_panel.py 把它挂上来），读写对象换成 GUI 里
        # 正在编辑的那份工程；None = 老行为（自己 load 一份工程文件）
        self.live = None
        self.allow_write = True          # GUI 面板的「允许 AI 修改工程」闸门
        # 抽帧：单锁 + 1 次/秒（ffmpeg 一次一帧，别让它把机器打满）
        self._frame_lock = threading.Lock()
        self._last_frame_at = 0.0
        self.frames_dir = self.root / "runtime" / "cache" / "api_frames"
        self.analysis_dir = self.root / "runtime" / "cache" / "api_analysis"
        if live is not None:                   # v0.8.43：构造时就挂上 GUI 那份工程
            self.attach_live(live)

    # -------------------------------------------------- GUI 内挂
    def attach_live(self, bridge) -> None:
        """v0.8.43：把服务挂到 GUI 里正在编辑的工程上（不再自己 load 一份文件）。

        bridge 由 `app\\ui\\api_panel.py` 实现，至少要有 project() / media() /
        path() / snapshot() / apply()；`apply()` 会把整批 ops 放到 GUI 线程跑，
        跑完顺手压一条可撤销的整工程快照（Ctrl+Z 一次回退）。
        """
        self.live = bridge
        self.project = bridge.project()
        self.media = bridge.media()
        p = bridge.path()
        self.project_path = Path(p) if p else (self.root / "runtime" / "cache" / "api_live.otio")

    def _live_path(self) -> str:
        if self.live is not None:
            return str(self.live.path() or self.project_path)
        return str(self.project_path)

    def _proj_copy(self):
        """渲染/抽帧/分析用的只读副本：内挂模式下先在 GUI 线程抓一份快照，
        免得后台线程和用户手上的编辑动同一棵树。"""
        if self.live is not None:
            return self.live.snapshot()
        with self._write_lock:
            return copy.deepcopy(self.project)

    def _rev(self) -> str:
        """当前工程指纹。内挂模式下必须回 GUI 线程算 —— 用户正在改那棵树。"""
        if self.live is not None:
            return self.live.run(lambda: project_rev(self.project))
        return project_rev(self.project)

    # -------------------------------------------------- 批次账本（v0.8.45）
    def _snap_now(self) -> dict:
        """改之前的整工程快照（`commands.snap_project` 格式，文件/内挂同一套）。"""
        from ..model.commands import snap_project
        if self.live is not None:
            return self.live.run(lambda: snap_project(self.project))
        return snap_project(self.project)

    def _state_now(self) -> dict:
        path = self._live_path()
        if self.live is not None:
            return self.live.run(lambda: state_summary(self.project, path))
        return state_summary(self.project, str(self.project_path))

    def _record_batch(self, rev_before: str, res: dict, n_ops: int, snap: dict) -> str:
        """成功写一批后记账：批次 id + 改前快照，只留最近 MAX_BATCHES 批。"""
        with self._batch_lock:
            self._batch_seq += 1
            bid = f"b{self._batch_seq}"
            self.batches.append({
                "batch_id": bid,
                "at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                "ops": int(n_ops),
                "rev_before": rev_before,
                "rev_after": res.get("rev"),
                "changes": (res.get("changes") or {}).get("counts"),
                "duration": res.get("duration"),
                "saved": bool(res.get("saved", True)),
            })
            self._snaps[bid] = snap
            while len(self.batches) > MAX_BATCHES:
                old = self.batches.pop(0)
                self._snaps.pop(old["batch_id"], None)
            return bid

    def _history(self, query: dict) -> dict:
        try:
            limit = int(query.get("limit") or 0)
        except ValueError:
            limit = 0
        rows = list(reversed(self.batches))          # 新的在前
        if limit > 0:
            rows = rows[:limit]
        return {"ok": True, "count": len(self.batches), "items": rows,
                "undoable": [b["batch_id"] for b in rows],
                "keep": MAX_BATCHES}

    def _undo(self, body: bytes) -> dict:
        """按批次回退：把工程盖回那一批"改之前"的样子。

        语义是"从这一批起往下全丢"：撤销第 2 批，第 3、4 批自然也不存在了，
        所以账本会把被丢的批次一起删掉（`dropped` 里列出来）——
        留着它们会让 `/v1/history` 说谎，agent 下一次拿着旧 batch_id 来撤就不成立了。
        """
        data = self._json(body)
        bid = str(data.get("batch_id") or "").strip()
        if not bid:
            raise ApiError("bad_request", "要给 batch_id（先 GET /v1/history）",
                           {"field": "batch_id"})
        if not getattr(self, "allow_write", True):
            raise ApiError("forbidden",
                           "接口这次是只读的：GUI 面板里「允许 AI 修改工程」没勾上", {})
        if not self._write_lock.acquire(blocking=False):
            raise ApiError("busy", "另一批 ops 正在写工程，稍后重试", {})
        try:
            idx = next((i for i, b in enumerate(self.batches)
                        if b["batch_id"] == bid), None)
            if idx is None:
                raise ApiError("not_found",
                               f"没有这个批次：{bid}（可能已被撤过，或超出最近 "
                               f"{MAX_BATCHES} 批的账本）",
                               {"field": "batch_id", "value": bid})
            snap = self._snaps.get(bid)
            if not snap:
                raise ApiError("not_found", f"批次 {bid} 的快照已经不在了",
                               {"field": "batch_id", "value": bid})
            pushed = False
            if self.live is not None:
                # 内挂：回 GUI 线程盖回去，顺手压一条可撤销记录（Ctrl+Z 可反悔这次撤销）
                back = self.live.restore(snap) or {}
                pushed = bool(back.get("undo"))
            else:
                from ..model.commands import restore_from_snapshot
                restore_from_snapshot(self.project, snap)
                self.save()
            dropped = [b["batch_id"] for b in self.batches[idx:]]
            del self.batches[idx:]
            for d in dropped:
                self._snaps.pop(d, None)
            res = {"ok": True, "batch_id": bid, "dropped": dropped,
                   "undo": pushed,
                   "rev": self._rev(), "saved": self.live is None}
            res["state"] = self._state_now()
            return res
        finally:
            self._write_lock.release()

    # -------------------------------------------------- 工程读写
    def save(self) -> None:
        """先备份再落盘（备份失败就不写，宁可报错也不覆盖唯一的那份工程）。

        内挂模式下不落盘：工程归 GUI，落盘走用户的「保存」（Ctrl+S），
        接口只在内存里改 + 标脏，免得把用户还没保存的版本悄悄覆盖掉。
        """
        if self.live is not None:
            return
        with self._save_lock:
            try:
                save_with_backup(self.project, self.media, self.project_path)
            except ApiError:
                raise
            except Exception as e:          # noqa: BLE001
                raise ApiError("internal", f"写工程失败：{e}",
                               {"path": str(self.project_path)}) from None

    # -------------------------------------------------- job
    def new_job(self, kind: str) -> dict:
        with self._job_lock:
            self._job_seq += 1
            jid = f"j{self._job_seq}"
            job = {"ok": True, "id": jid, "kind": kind, "status": "queued",
                   "progress": 0.0, "out_path": None, "log_tail": "",
                   "started_at": None, "ended_at": None, "elapsed_s": 0.0}
            self.jobs[jid] = job
            if len(self.jobs) > JOB_KEEP:
                for old in sorted(self.jobs)[:len(self.jobs) - JOB_KEEP]:
                    self.jobs.pop(old, None)
            return job

    def job(self, jid: str) -> dict:
        j = self.jobs.get(jid)
        if j is None:
            raise ApiError("not_found", f"没有这个 job：{jid}", {"field": "id", "value": jid})
        # 下划线开头的都是内部件（_exporter 是 Exporter 实例、_flag 是 dict），
        # 直接 dict(j) 回出去会被 json.dumps 撞成 500 —— 渲染进行中就查不了进度了
        out = {k: v for k, v in j.items() if not str(k).startswith("_")}
        if j.get("started_at") and not j.get("ended_at"):
            out["elapsed_s"] = round(time.time() - j["started_at"], 2)
        return out

    # -------------------------------------------------- 路由
    def handle(self, method: str, raw_path: str, body: bytes,
               headers) -> tuple[int, dict | bytes, str]:
        """返回 (HTTP 码, JSON 对象或字节, content-type)。"""
        url = urlparse(raw_path)
        path = url.path.rstrip("/") or "/"
        query = {k: v[-1] for k, v in parse_qs(url.query, keep_blank_values=True).items()}

        # 版本不需要令牌：客户端先探活再决定要不要带
        if path == "/v1/version" and method == "GET":
            return 200, {"ok": True, "engine": ENGINE_TAG, "api": API_VERSION,
                         "fps_default": 25, "features": list(FEATURES),
                         "pipeline_defaults": _pipeline_defaults()}, "application/json"
        if not self._token_ok(headers):
            raise ApiError("bad_token", "令牌缺失或不匹配（请求头 X-PigCut-Token）")
        if path == "/v1/state" and method == "GET":
            def _state():
                return state_summary(self.project, self._live_path(),
                                     full=query.get("full") in ("1", "true"),
                                     limit=int(query.get("limit") or 0),
                                     cursor=int(query.get("cursor") or 0))
            return 200, (self.live.run(_state) if self.live is not None else _state()), \
                "application/json"
        if path.startswith("/v1/clip/") and method == "GET":
            cid = path.rsplit("/", 1)[-1]
            if not cid.isdigit():
                raise ApiError("bad_request", f"clip id 要是整数：{cid}", {"field": "clip_id"})
            find = lambda: self.project.find_clip(int(cid))       # noqa: E731
            c = self.live.run(find) if self.live is not None else find()
            if c is None:
                raise ApiError("not_found", f"没有这个片段：{cid}", {"field": "clip_id", "value": int(cid)})
            return 200, {"ok": True, "clip": clip_full(c)}, "application/json"
        if path == "/v1/media" and method == "GET":
            def _rows():
                out = []
                for m in (self.media or []):
                    src = str(getattr(m, "src", "") or "")
                    out.append({"path": src, "name": m.name, "kind": m.kind,
                                "dur": int(m.dur), "exists": bool(src and Path(src).exists())})
                return out
            rows = self.live.run(_rows) if self.live is not None else _rows()
            return 200, {"ok": True, "items": rows, "count": len(rows)}, "application/json"
        if path == "/v1/frame" and method == "GET":
            return self._frame(query)
        if path == "/v1/analysis" and method == "GET":
            return self._analysis(query)
        if path.startswith("/v1/job/"):
            jid = path.rsplit("/", 1)[-1]
            if method == "GET":
                return 200, self.job(jid), "application/json"
            if method == "DELETE":
                j = self.jobs.get(jid)
                if j is None:
                    raise ApiError("not_found", f"没有这个 job：{jid}", {"field": "id"})
                if j["status"] in ("queued", "running"):
                    j["status"] = "cancelled"
                    j["ended_at"] = time.time()
                    fl = j.get("_flag")
                    if fl is not None:          # 分析任务：让 worker 自己尽早退出
                        fl["stop"] = True
                    exp = j.get("_exporter")
                    if exp is not None:
                        try:
                            exp.stop()
                        except Exception:      # noqa: BLE001
                            pass
                return 200, {"ok": True, "id": jid, "status": j["status"]}, "application/json"
        if path == "/v1/ops" and method == "POST":
            return 200, self._ops(body), "application/json"
        if path == "/v1/history" and method == "GET":
            return 200, self._history(query), "application/json"
        if path == "/v1/undo" and method == "POST":
            return 200, self._undo(body), "application/json"
        if path == "/v1/render" and method == "POST":
            return 202, self._render(body), "application/json"
        raise ApiError("not_found", f"没有这个接口：{method} {path}", {"path": path})

    def _token_ok(self, headers) -> bool:
        got = (headers.get("X-PigCut-Token") or "").strip() if headers else ""
        return bool(self.token) and secrets.compare_digest(got, self.token)

    # -------------------------------------------------- 写接口
    def _json(self, body: bytes) -> dict:
        try:
            data = json.loads(body.decode("utf-8") or "{}")
        except (UnicodeDecodeError, json.JSONDecodeError) as e:
            raise ApiError("bad_request", f"请求体不是合法 JSON：{e}", {"field": "body"}) from None
        if not isinstance(data, dict):
            raise ApiError("bad_request", "请求体要是 JSON 对象", {"field": "body"})
        return data

    def _ops(self, body: bytes) -> dict:
        data = self._json(body)
        rid = str(data.get("request_id") or "").strip()
        if rid and rid in self._seen:
            return self._seen[rid][1]
        dry = bool(data.get("dry_run"))
        if not dry and not getattr(self, "allow_write", True):
            raise ApiError("forbidden",
                           "接口这次是只读的：GUI 面板里「允许 AI 修改工程」没勾上", {})
        want_rev = str(data.get("if_rev") or "").strip()
        if not self._write_lock.acquire(blocking=False):
            raise ApiError("busy", "另一批 ops 正在写工程，稍后重试", {})
        try:
            cur = self._rev()          # 记账要用它当 rev_before，所以无条件算
            if want_rev and cur != want_rev:
                # 乐观锁：客户端基于 rev=X 算的计划，只能落到还是 X 的工程上。
                # 检查和写入在同一把锁里，中间不会插进别人的改动。
                raise ApiError(
                    "stale",
                    f"工程已经被改过（你算计划时是 {want_rev}，现在是 {cur}）："
                    f"重读 /v1/state 再算一遍，别在旧结构上写",
                    {"if_rev": want_rev, "rev": cur})
            # 快照要在动手之前抓：改完再抓就只剩"改之后"了，undo 无处可回
            snap_before = None if dry else self._snap_now()
            if self.live is not None:
                # 内挂：整批放到 GUI 线程跑，跑完压一条可撤销的整工程快照
                res = self.live.apply(data.get("ops"), dry_run=dry,
                                      root=self.root, extra_roots=self.extra_roots,
                                      path=self._live_path())
            else:
                res = apply_ops(self.project, data.get("ops"), dry_run=dry,
                                root=self.root, extra_roots=self.extra_roots,
                                path=str(self.project_path))
            if not dry:
                self.save()
                if self.live is not None:
                    res["saved"] = False        # 落盘归用户（Ctrl+S）
                    # 读态也在 GUI 线程做：别在用户拖动/改参数时翻同一棵树
                    res["state"] = self.live.run(
                        lambda: state_summary(self.project, self._live_path()))
                else:
                    res["state"] = state_summary(self.project, str(self.project_path))
                res["batch_id"] = self._record_batch(
                    cur, res, len(data.get("ops") or []), snap_before)
        finally:
            self._write_lock.release()
        if rid:
            self._seen[rid] = (200, res)
            if len(self._seen) > 500:
                for old in list(self._seen)[:100]:
                    self._seen.pop(old, None)
        return res

    def _render(self, body: bytes) -> dict:
        data = self._json(body)
        span = data.get("span")
        if span is not None:
            if (not isinstance(span, (list, tuple)) or len(span) != 2
                    or not all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in span)):
                raise ApiError("bad_request", "span 要是 [a, b] 两帧", {"field": "span"})
            a, b = int(span[0]), int(span[1])
            if a < 0 or b <= a:
                raise ApiError("out_of_range", f"span 不成立：{span}", {"field": "span", "value": span})
        canvas = data.get("canvas")
        if canvas is not None:
            if (not isinstance(canvas, (list, tuple)) or len(canvas) != 2
                    or not all(isinstance(x, int) and not isinstance(x, bool) for x in canvas)):
                raise ApiError("bad_request", "canvas 要是 [w, h] 两个整数", {"field": "canvas"})
            w, h = int(canvas[0]), int(canvas[1])
            if w < 128 or h < 128 or w > 7680 or h > 7680 or w % 2 or h % 2:
                raise ApiError("out_of_range", f"画布不合法：{w}×{h}（128~7680 且偶数）",
                               {"field": "canvas", "value": canvas})
        job = str(data.get("job") or "h264")
        from ..engine.exporter import PROFILES
        if job not in PROFILES:
            raise ApiError("unsupported", f"不认识的编码档：{job}",
                           {"field": "job", "value": job, "allowed": sorted(PROFILES)})
        out_dir = data.get("out_dir")
        if out_dir:
            p = Path(out_dir)
            p = p if p.is_absolute() else self.root / p
            if not self._inside_export(p):
                raise ApiError("unsupported",
                               f"导出目录不在白名单里：{p}（工程目录或 api_extra_roots）",
                               {"field": "out_dir", "value": str(p)})
            out_dir = str(p)
        j = self.new_job("render")
        threading.Thread(target=self._render_worker, args=(j, data), daemon=True).start()
        return {"ok": True, "job_id": j["id"], "status": "queued"}

    def _inside_export(self, p: Path) -> bool:
        roots = [self.root / "runtime" / "exports", self.root] + [Path(x) for x in self.extra_roots]
        try:
            rp = p.resolve()
        except OSError:
            return False
        for r in roots:
            try:
                rp.relative_to(Path(r).resolve())
                return True
            except (ValueError, OSError):
                continue
        return False

    def _render_worker(self, job: dict, data: dict) -> None:
        """出片放在独立线程 + 自己的 QEventLoop（QProcess 的信号要有人转）。"""
        from PySide6.QtCore import QEventLoop, QTimer
        from ..engine.exporter import Exporter

        if not self._render_busy.acquire(blocking=False):
            job.update(status="failed", log_tail="已有渲染在跑", ended_at=time.time())
            return
        if job.get("status") == "cancelled":
            # 排队时就被 DELETE 掉了：别再起 ffmpeg，否则白占一趟 CPU 还留半成品
            job["ended_at"] = job.get("ended_at") or time.time()
            self._render_busy.release()
            return
        job.update(status="running", started_at=time.time())
        try:
            exp = Exporter(self.root)
            job["_exporter"] = exp
            loop = QEventLoop()
            done = {"ok": False, "msg": ""}

            def on_done(path=""):
                done["ok"] = True
                job["out_path"] = str(path)
                loop.quit()

            def on_fail(msg=""):
                done["msg"] = str(msg)
                loop.quit()

            exp.progress.connect(lambda p: job.__setitem__("progress", max(0.0, min(1.0, p / 100.0))))
            exp.finished.connect(on_done)
            exp.failed.connect(on_fail)
            kwargs = dict(job=str(data.get("job") or "h264"),
                          container=str(data.get("container") or "mp4"),
                          burn_sub=bool(data.get("burn_sub", True)),
                          audio_on=bool(data.get("audio_on", True)),
                          srt_out=bool(data.get("srt_out", False)),
                          loudnorm=bool(data.get("loudnorm", False)))
            for key in ("crf", "abitrate", "gop", "vbitrate", "asr", "ach", "out_fps",
                        "loud_i"):
                if data.get(key) is not None:
                    kwargs[key] = data[key]
            if data.get("audio_fmt"):
                kwargs["audio_fmt"] = str(data["audio_fmt"])
            if data.get("span"):
                kwargs["span"] = (int(data["span"][0]), int(data["span"][1]))
            if data.get("canvas"):
                kwargs["canvas"] = (int(data["canvas"][0]), int(data["canvas"][1]))
            if data.get("name"):
                kwargs["name"] = str(data["name"])
            if data.get("out_dir"):
                p = Path(str(data["out_dir"]))
                kwargs["out_dir"] = p if p.is_absolute() else self.root / p
            if job.get("status") == "cancelled":
                # DELETE 正好赶在起 ffmpeg 之前：别开这一趟
                return
            out = exp.start(self._proj_copy(), **kwargs)
            job["_out_path"] = str(out or "")           # 取消时要按它清半成品
            # 3 秒兜底：ffmpeg 有时连 failed 都不发就退了
            guard = QTimer()
            guard.setSingleShot(True)
            guard.timeout.connect(loop.quit)
            guard.start(1000 * 60 * 60)
            loop.exec()
            if job.get("status") == "cancelled":
                job["cleaned"] = self._drop_cancelled(job)
                return
            if done["ok"]:
                job.update(status="done", progress=1.0)
            elif done["msg"]:
                job.update(status="failed", log_tail=done["msg"][-2048:])
            else:
                job.update(status="failed", log_tail="渲染没有回调（可能被取消）")
        except Exception as e:            # noqa: BLE001
            job.update(status="failed", log_tail=f"{e}\n{traceback.format_exc()[-1800:]}")
        finally:
            job["ended_at"] = time.time()
            job.pop("_exporter", None)
            self._render_busy.release()


    def _drop_cancelled(self, job: dict) -> str:
        """取消后清掉这一趟留下的半成品（实测取消会留 0 字节同名 mp4）。

        只删本 job 自己写的那个文件：路径来自 Exporter.target() 的「工程名_时间戳」
        命名，且在导出白名单内、mtime 不早于本趟开始时间；用户原有的成片碰不到。
        """
        raw = str(job.get("_out_path") or "")
        if not raw:
            return ""
        p = Path(raw)
        try:
            if not p.is_file() or not self._inside_export(p):
                return ""
            t0 = float(job.get("started_at") or 0)
            if t0 and p.stat().st_mtime + 2.0 < t0:
                return ""
            # ffmpeg 刚被 kill，句柄可能还占着：Windows 上会 PermissionError，
            # 给它最多 3 秒退干净再删，删不掉就老实回空串（别在 finally 里抛）
            for i in range(16):
                try:
                    p.unlink()
                    return str(p)
                except PermissionError:
                    if i == 15:
                        return ""
                    time.sleep(0.2)
                except OSError:
                    return ""
        except OSError:
            return ""
        return ""

# -------------------------------------------------- 抽帧 / 分析（阶段 2）
    @staticmethod
    def _num(query: dict, key: str, default: float, lo: float, hi: float) -> float:
        raw = query.get(key)
        if raw in (None, ""):
            return float(default)
        try:
            v = float(raw)
        except (TypeError, ValueError):
            raise ApiError("bad_request", f"{key} 要是数字：{raw}", {"field": key}) from None
        if v < lo or v > hi:
            raise ApiError("out_of_range", f"{key} 越界：{v}（{lo}~{hi}）",
                           {"field": key, "value": v}) from None
        return v

    def _inside_roots(self, p: Path) -> bool:
        """读路径白名单：工程目录 + api_extra_roots（和分析素材同一套规矩）。"""
        try:
            rp = Path(p).resolve()
        except OSError:
            return False
        for r in [self.root] + [Path(x) for x in self.extra_roots]:
            try:
                rp.relative_to(Path(r).resolve())
                return True
            except (ValueError, OSError):
                continue
        return False

    def _frame(self, query: dict):
        """GET /v1/frame?t=|frame=&w=&meta=1 —— 抽一帧给 AI 看构图。

        限流 1 次/秒：ffmpeg 抽帧是整条滤镜链跑一遍，连着打会把机器占满。
        """
        from ..engine.compositor import Compositor

        proj = self._proj_copy()            # 内挂：先在 GUI 线程抓一份，后台线程只读副本
        fps = max(1, int(getattr(proj, "fps", 25) or 25))
        raw_f, raw_t = query.get("frame"), query.get("t")
        if raw_f not in (None, ""):
            frame = int(self._num(query, "frame", 0, 0, 10 ** 7))
        elif raw_t not in (None, ""):
            t = self._num(query, "t", 0.0, 0.0, 10 ** 6)
            frame = int(round(t * fps))
        else:
            raise ApiError("bad_request", "要给 t（秒）或 frame（帧号）", {"field": "t"})
        dur = int(getattr(proj, "duration", 0) or 0)
        if dur and frame >= dur:
            raise ApiError("out_of_range", f"帧号超出工程长度：{frame} ≥ {dur}（{dur / fps:.2f}s）",
                           {"field": "frame", "value": frame, "limit": dur})
        fmt = (query.get("format") or "png").lower()
        if fmt not in ("png",):
            raise ApiError("unsupported", f"只出 png：{fmt}", {"field": "format", "allowed": ["png"]})
        w = int(self._num(query, "w", 960, FRAME_W_MIN, FRAME_W_MAX)) // 2 * 2
        cw = int(getattr(proj, "canvas_w", 1920) or 1920)
        ch = int(getattr(proj, "canvas_h", 1080) or 1080)
        h = max(2, int(round(w * ch / max(1, cw))) // 2 * 2)
        out = self.frames_dir / f"f{frame:06d}_{w}.png"
        self.frames_dir.mkdir(parents=True, exist_ok=True)

        with self._frame_lock:
            gap = time.time() - self._last_frame_at
            if gap < FRAME_MIN_GAP:
                raise ApiError("rate_limited",
                               f"抽帧限流 {FRAME_MIN_GAP:.0f} 次/秒，还差 {FRAME_MIN_GAP - gap:.2f}s",
                               {"field": "t", "retry_after": round(FRAME_MIN_GAP - gap, 2)})
            try:
                comp = Compositor(self.root)
                ok = comp.render_still_sync(proj, frame, out,
                                            canvas=(w, h), proxy=True, timeout=20)
            except Exception as e:      # noqa: BLE001
                raise ApiError("internal", f"抽帧失败：{e}",
                               {"field": "frame", "value": frame}) from None
            if ok:
                self._last_frame_at = time.time()
        if not ok or not out.exists() or out.stat().st_size <= 1024:
            raise ApiError("render_failed", f"这一帧没渲出来：{frame}",
                           {"field": "frame", "value": frame})
        if query.get("meta") in ("1", "true"):
            return 200, {"ok": True, "frame": frame, "t": round(frame / fps, 3),
                         "path": str(out), "w": w, "h": h,
                         "bytes": out.stat().st_size, "fps": fps}, "application/json"
        return 200, out.read_bytes(), "image/png"

    def _analysis(self, query: dict):
        """GET /v1/analysis?kind=&src= —— 短任务先等 10s，超了转 job。"""
        from .analysis import KINDS, NEED_SRC, run as run_analysis

        kind = str(query.get("kind") or "").strip()
        if kind not in KINDS:
            raise ApiError("unsupported", f"不认识的分析类型：{kind or '(空)'}",
                           {"field": "kind", "allowed": list(KINDS)})
        fps = int(self._num(query, "fps", getattr(self.project, "fps", 25), 1, 240))
        src = None
        if kind in NEED_SRC:
            src = str(query.get("src") or "").strip()
            if not src:
                raise ApiError("bad_request", f"{kind} 要给 src（素材路径）", {"field": "src"})
            p = Path(src)
            if not p.is_absolute():
                p = self.root / p
            if not p.exists():
                raise ApiError("not_found", f"素材不存在：{p}", {"field": "src", "value": str(p)})
            if not self._inside_roots(p):
                raise ApiError("unsupported",
                               f"素材不在白名单里：{p}（工程目录或 api_extra_roots）",
                               {"field": "src", "value": str(p)})
            src = str(p)
        params = {
            "threshold": self._num(query, "threshold", 0.3, 0.0, 1.0),
            # 静音阈值：不给或给 auto → 按素材底噪自动定（v0.8.49）；给数字才写死
            "noise_db": ("auto" if str(query.get("noise_db") or "auto").strip().lower()
                         in ("auto", "") else self._num(query, "noise_db", -32.0, -90.0, 0.0)),
            "noise_margin_db": self._num(query, "noise_margin_db", 8.0, 0.0, 30.0),
            "min_s": self._num(query, "min_s", 0.35, 0.05, 10.0),
            "sens": int(self._num(query, "sens", 5, 1, 10)),
            "min_gap": self._num(query, "min_gap", 0.4, 0.05, 2.0),
            "model": (query.get("model") or None),
            "language": (query.get("language") or None),
            # 词级时间按需给：默认不回，1 分钟口播的词表就有上千组（v0.8.48）
            "words": str(query.get("words") or "0") in ("1", "true", "yes"),
            # 默认 CPU：本机常同时跑生成式任务，别抢显卡（显式给 allow_gpu=1 才上 CUDA）
            "device": "cuda" if str(query.get("allow_gpu") or "0") in ("1", "true") else "cpu",
        }
        flag = {"stop": False}
        job = self.new_job(f"analysis:{kind}")
        job["result"] = None
        job["params"] = {"kind": kind, "src": src, "fps": fps}
        proj = self._proj_copy()        # 只在开始那一下抓，worker 里不再碰现场工程

        def worker():
            job.update(status="running", started_at=time.time())
            try:
                res = run_analysis(kind, project=proj, fps=fps, src=src,
                                   params=params, report=lambda pct, msg="": job.update(
                                       progress=round(max(0.0, min(1.0, pct / 100.0)), 3),
                                       log_tail=str(msg)[-2000:]),
                                   flag=flag, work=self.analysis_dir)
                if flag.get("stop"):
                    job.update(status="cancelled", ended_at=time.time())
                    return
                job.update(status="done", progress=1.0, result=res)
            except Exception as e:      # noqa: BLE001
                name = type(e).__name__
                if name == "Cancelled":
                    job.update(status="cancelled")
                else:
                    job.update(status="failed",
                               log_tail=f"{name}: {e}\n{traceback.format_exc()[-1200:]}")
            finally:
                job["ended_at"] = time.time()
                job.pop("_flag", None)

        job["_flag"] = flag
        threading.Thread(target=worker, daemon=True).start()
        # 短素材的 silence / beats / scenes 通常 1~3 秒：等一会儿直接给结果，省一轮轮询
        deadline = time.time() + ANALYSIS_WAIT
        while time.time() < deadline and job["status"] in ("queued", "running"):
            time.sleep(0.05)
        if job["status"] == "done":
            out = {"ok": True, "kind": kind, "result": job["result"],
                   "elapsed_s": round((job.get("ended_at") or time.time()) - job["started_at"], 2)}
            return 200, out, "application/json"
        if job["status"] == "failed":
            raise ApiError("internal", f"分析失败：{job.get('log_tail', '')[-400:]}",
                           {"field": "kind", "value": kind})
        return 202, {"ok": True, "job_id": job["id"], "kind": kind,
                     "status": job["status"]}, "application/json"


# ---------------------------------------------------------------- HTTP 外壳
def _make_handler(server: ApiServer):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        server_version = "PigHoushCut/1"

        def log_message(self, fmt, *args):     # 不往 stderr 刷访问日志
            pass

        def _read(self) -> bytes:
            n = int(self.headers.get("Content-Length") or 0)
            if n > MAX_BODY:
                raise ApiError("bad_request", f"请求体超过 {MAX_BODY // 1024 // 1024} MB",
                               {"field": "body", "limit": MAX_BODY})
            return self.rfile.read(n) if n > 0 else b""

        def _send(self, code: int, payload, ctype: str = "application/json", rid: str = ""):
            if isinstance(payload, (dict, list)):
                body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            else:
                body = payload
            self.send_response(code)
            text = (ctype == "application/json" or ctype.startswith("text/"))
            self.send_header("Content-Type", f"{ctype}; charset=utf-8" if text else ctype)
            self.send_header("Content-Length", str(len(body)))
            if rid:
                self.send_header("X-Request-Id", rid)
            self.end_headers()
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def _do(self, method: str):
            rid = (self.headers.get("X-Request-Id") or "").strip()
            try:
                body = self._read()
                if method == "GET" and self.path.split("?")[0].rstrip("/").endswith("/events"):
                    return self._sse(rid)      # 进度流：自己写、自己关
                code, payload, ctype = server.handle(method, self.path, body, self.headers)
                self._send(code, payload, ctype, rid)
            except ApiError as e:
                self._send(e.http, e.as_dict(rid), "application/json", rid)
            except Exception as e:          # noqa: BLE001 —— 接口不该把进程带崩
                err = ApiError("internal", str(e), {"trace": traceback.format_exc()[-1500:]})
                self._send(err.http, err.as_dict(rid), "application/json", rid)

        def _sse(self, rid: str):
            """`GET /v1/job/{id}/events`：SSE 推进度，客户端不用自己算轮询间隔。

            只推"状态/进度/尾日志长度"发生变化的那一次（不变不刷），任务收尾
            或 stream 超时就发一条 `event: end` 收线。渲染几十秒的活儿，agent
            可以一边等一边别的，不用卡在 sleep 里猜。
            """
            try:
                if not server._token_ok(self.headers):
                    raise ApiError("bad_token", "令牌缺失或不匹配（请求头 X-PigCut-Token）")
                parts = urlparse(self.path).path.rstrip("/").split("/")
                jid = parts[-2] if len(parts) >= 2 else ""
                server.job(jid)                        # 不存在就照常回 JSON 404
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                self.send_header("Cache-Control", "no-cache")
                self.send_header("Connection", "close")
                self.end_headers()
                self.close_connection = True
                deadline = time.time() + SSE_MAX_S
                last = None
                while time.time() < deadline:
                    j = server.job(jid)
                    sig = (j.get("status"), round(float(j.get("progress") or 0), 3),
                           len(str(j.get("log_tail") or "")))
                    if sig != last:
                        self.wfile.write(b"data: " + json.dumps(j, ensure_ascii=False)
                                         .encode("utf-8") + b"\n\n")
                        self.wfile.flush()
                        last = sig
                    if j.get("status") in ("done", "failed", "cancelled", "error"):
                        break
                    time.sleep(SSE_GAP)
                self.wfile.write(b"event: end\ndata: {}\n\n")
                self.wfile.flush()
            except ApiError as e:
                self._send(e.http, e.as_dict(rid), "application/json", rid)
            except (BrokenPipeError, ConnectionResetError, OSError):
                pass                            # 客户端走了：不算错，安静收场

        def do_GET(self):
            self._do("GET")

        def do_POST(self):
            self._do("POST")

        def do_DELETE(self):
            self._do("DELETE")

    return Handler


def loopback_only(host: str) -> bool:
    """这个绑定地址是不是"只给本机"（只有这种才不需要额外警惕）。"""
    return str(host or "").strip().lower() in ("127.0.0.1", "localhost", "::1")


def local_ips() -> list[str]:
    """本机局域网 IPv4，给 api.json / 面板显示"手机该连哪个地址"用。

    先连一次 UDP（不发包，只让系统选出口网卡）拿到首选地址，再用主机名兜底；
    拿不到就回空列表，调用方别把空当成失败。
    """
    out: list[str] = []
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
            if ip and not ip.startswith("127."):
                out.append(ip)
        finally:
            s.close()
    except Exception:                      # noqa: BLE001 —— 没网卡/没网就走兜底
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if ip and not ip.startswith("127.") and ip not in out:
                out.append(ip)
    except Exception:                      # noqa: BLE001
        pass
    return out


def serve(root: Path, project: Path | None = None, port: int = 8765, token: str = "",
          extra_roots=None, announce=None, api: ApiServer | None = None,
          host: str | None = None) -> ThreadingHTTPServer:
    """起服务并把实际端口写到 `runtime\\cache\\api.json`。返回已 start 的服务对象。

    `api` 传进来时直接用它（GUI 内挂：先 `ApiServer(...)` + `attach_live(...)`，
    再交给这里只负责监听），否则照旧现场 load 一份工程文件。

    `host`（v0.8.46）：默认 `127.0.0.1` 只给本机；传 `0.0.0.0` 才让同一局域网
    的 agent / 手机连进来 —— 那种情况**必须带非空令牌**，否则同网段谁都能改工程。
    """
    root = Path(root)
    if api is None:
        if project is None:
            raise ApiError("bad_request", "serve() 要么给 project，要么给 api")
        api = ApiServer(root, project, port=port, token=token, extra_roots=extra_roots)
    bind = str(host or getattr(api, "host", "") or "").strip() or "127.0.0.1"
    if bind.lower() == "localhost":
        bind = "127.0.0.1"
    if not loopback_only(bind) and not (api.token or "").strip():
        # 空令牌 + 对外监听 = 谁都能删你的片段。宁可不启动。
        raise ApiError("forbidden",
                       f"绑定 {bind} 必须带令牌：否则同网段任何人都能改这个工程",
                       {"host": bind})
    api.host = bind
    handler = _make_handler(api)
    httpd = None
    last = None
    base = max(0, int(port))
    for p in ([0] if base == 0 else range(base, base + 11)):
        try:
            httpd = ThreadingHTTPServer((bind, p), handler)
            break
        except OSError as e:
            last = e
            httpd = None
    if httpd is None:
        raise ApiError("busy", f"端口都占着，起不来：{last}", {"port": port})
    actual = httpd.server_address[1]
    urls = [f"http://127.0.0.1:{actual}"]
    if not loopback_only(bind):
        urls += [f"http://{ip}:{actual}" for ip in local_ips()]
    info = {"port": actual, "token": api.token, "project": api._live_path(),
            "pid": os.getpid(), "started": datetime.now().isoformat(timespec="seconds"),
            "mode": "live" if api.live is not None else "file",
            "host": bind, "urls": urls}
    out = root / "runtime" / "cache" / "api.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(info, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if announce:
        announce(f"[api] 监听 {', '.join(urls)}  token={api.token}\n"
                 f"[api] 工程 {info['project']}\n[api] 端点信息 {out}")
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    httpd.api = api            # type: ignore[attr-defined]
    httpd.api_info = info      # type: ignore[attr-defined]
    return httpd