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

import json
import os
import secrets
import shutil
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
from .schema import API_VERSION, ApiError, clip_full, state_summary

MAX_BODY = 4 * 1024 * 1024        # 4 MB
BAK_KEEP = 5
JOB_KEEP = 50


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
    def __init__(self, root: Path, project_path: Path, port: int = 8765,
                 token: str = "", extra_roots=None):
        self.root = Path(root)
        self.project_path = Path(project_path)
        self.token = token
        cfg = config.load()
        raw_extra = cfg.get("api_extra_roots") or []
        if isinstance(raw_extra, str):          # 手写成单条路径也认
            raw_extra = [raw_extra]
        env_extra = [x for x in (os.environ.get("PIGCUT_API_ROOTS") or "").split(os.pathsep)
                     if x.strip()]
        self.extra_roots = [str(x) for x in raw_extra] + env_extra + \
                           [str(x) for x in (extra_roots or [])]
        self.project, self.media, self.relinked = otio.load_bundle(self.project_path)
        self._write_lock = threading.Lock()
        self._save_lock = threading.Lock()
        self._seen: dict[str, tuple[int, dict]] = {}
        self.jobs: dict[str, dict] = {}
        self._job_seq = 0
        self._job_lock = threading.Lock()
        self._render_busy = threading.Lock()

    # -------------------------------------------------- 工程读写
    def save(self) -> None:
        """先备份再落盘（备份失败就不写，宁可报错也不覆盖唯一的那份工程）。"""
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
        out = dict(j)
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
                         "fps_default": 25}, "application/json"
        if not self._token_ok(headers):
            raise ApiError("bad_token", "令牌缺失或不匹配（请求头 X-PigCut-Token）")
        if path == "/v1/state" and method == "GET":
            return 200, state_summary(self.project, str(self.project_path),
                                      full=query.get("full") in ("1", "true"),
                                      limit=int(query.get("limit") or 0),
                                      cursor=int(query.get("cursor") or 0)), "application/json"
        if path.startswith("/v1/clip/") and method == "GET":
            cid = path.rsplit("/", 1)[-1]
            if not cid.isdigit():
                raise ApiError("bad_request", f"clip id 要是整数：{cid}", {"field": "clip_id"})
            c = self.project.find_clip(int(cid))
            if c is None:
                raise ApiError("not_found", f"没有这个片段：{cid}", {"field": "clip_id", "value": int(cid)})
            return 200, {"ok": True, "clip": clip_full(c)}, "application/json"
        if path == "/v1/media" and method == "GET":
            rows = []
            for m in (self.media or []):
                src = str(getattr(m, "src", "") or "")
                rows.append({"path": src, "name": m.name, "kind": m.kind,
                             "dur": int(m.dur), "exists": bool(src and Path(src).exists())})
            return 200, {"ok": True, "items": rows, "count": len(rows)}, "application/json"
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
                    exp = j.get("_exporter")
                    if exp is not None:
                        try:
                            exp.stop()
                        except Exception:      # noqa: BLE001
                            pass
                return 200, {"ok": True, "id": jid, "status": j["status"]}, "application/json"
        if path == "/v1/ops" and method == "POST":
            return 200, self._ops(body), "application/json"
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
        if not self._write_lock.acquire(blocking=False):
            raise ApiError("busy", "另一批 ops 正在写工程，稍后重试", {})
        try:
            res = apply_ops(self.project, data.get("ops"), dry_run=dry,
                            root=self.root, extra_roots=self.extra_roots,
                            path=str(self.project_path))
            if not dry:
                self.save()
                res["state"] = state_summary(self.project, str(self.project_path))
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
            exp.start(self.project, **kwargs)
            # 3 秒兜底：ffmpeg 有时连 failed 都不发就退了
            guard = QTimer()
            guard.setSingleShot(True)
            guard.timeout.connect(loop.quit)
            guard.start(1000 * 60 * 60)
            loop.exec()
            if job.get("status") == "cancelled":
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
            self.send_header("Content-Type", f"{ctype}; charset=utf-8")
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
                code, payload, ctype = server.handle(method, self.path, body, self.headers)
                self._send(code, payload, ctype, rid)
            except ApiError as e:
                self._send(e.http, e.as_dict(rid), "application/json", rid)
            except Exception as e:          # noqa: BLE001 —— 接口不该把进程带崩
                err = ApiError("internal", str(e), {"trace": traceback.format_exc()[-1500:]})
                self._send(err.http, err.as_dict(rid), "application/json", rid)

        def do_GET(self):
            self._do("GET")

        def do_POST(self):
            self._do("POST")

        def do_DELETE(self):
            self._do("DELETE")

    return Handler


def serve(root: Path, project: Path, port: int = 8765, token: str = "",
          extra_roots=None, announce=None) -> ThreadingHTTPServer:
    """起服务并把实际端口写到 `runtime\\cache\\api.json`。返回已 start 的服务对象。"""
    root = Path(root)
    api = ApiServer(root, project, port=port, token=token, extra_roots=extra_roots)
    handler = _make_handler(api)
    httpd = None
    last = None
    base = max(0, int(port))
    for p in ([base] if base == 0 else range(base, base + 11)):
        try:
            httpd = ThreadingHTTPServer(("127.0.0.1", p), handler)
            break
        except OSError as e:
            last = e
            httpd = None
    if httpd is None:
        raise ApiError("busy", f"端口都占着，起不来：{last}", {"port": port})
    actual = httpd.server_address[1]
    info = {"port": actual, "token": api.token, "project": str(Path(project).resolve()),
            "pid": os.getpid(), "started": datetime.now().isoformat(timespec="seconds")}
    out = root / "runtime" / "cache" / "api.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(info, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if announce:
        announce(f"[api] 监听 http://127.0.0.1:{actual}  token={api.token}\n"
                 f"[api] 工程 {project}\n[api] 端点信息 {out}")
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    httpd.api = api            # type: ignore[attr-defined]
    httpd.api_info = info      # type: ignore[attr-defined]
    return httpd