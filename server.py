# -*- coding: utf-8 -*-
"""
server.py — 本地服务：静态页面 + 校园资讯实时接口

为什么需要它：浏览器直接抓 nbw.sztu.edu.cn 会被跨域拦住，静态页面只能读死数据。
这里用 Python 起一个本地小服务，页面请求 /api/news，服务端去抓官网再返回 JSON，
所以"刷新页面就能拿到最新的校园消息"这件事才成立。

接口约定见 docs/api.md（改字段时两边一起改）。

用法：
    python server.py                 # 默认 http://localhost:8000/
    python server.py --port 8100     # 换端口
    python server.py --open          # 启动后自动开浏览器
"""
from __future__ import annotations

import argparse
import json
import mimetypes
import sys
import threading
import time
import traceback
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "scripts"))
import news_source as ns  # noqa: E402
import retrieval  # noqa: E402
import llm_client  # noqa: E402

VERSION = "v0.5.0"
DEFAULT_TTL = 60          # 秒：缓存多久后触发后台刷新
MAX_ITEMS_LIMIT = 50      # 接口单次最多返回多少条

# ---------- /api/chat 的门禁参数 ----------
CHAT_BODY_LIMIT = 64 * 1024     # 请求体最多 64KB，挡住大 payload
CHAT_MSG_LIMIT = 12             # 一次最多带 12 条历史
CHAT_TEXT_LIMIT = 2000          # 单条消息最多 2000 字
CHAT_RATE_LIMIT = 20            # 每个 IP 每分钟最多 20 次
SYS_PROMPT = """你是深圳技术大学的校园办事助手「深小技」。说话短，先给结论，再给步骤。

规则：
1. 只能使用【检索片段】里的内容回答；片段里没有的地点、时间、材料一律不说。
2. 回答末尾必须标出来源条目的编号（如 ID:04-校园卡与网络-01）；没有编号就回答"未收录"。
3. 不确定时回答"未收录，建议咨询相关部门"，不要猜测，道歉不超过一句。
4. 一次回答不超过 150 字，步骤用 1. 2. 3. 编号。"""


class RateLimiter:
    """每 IP 每分钟的次数限制，够挡住误触与刷接口，不追求精确。"""

    def __init__(self, limit: int, window: int = 60):
        self.limit = limit
        self.window = window
        self._lock = threading.Lock()
        self._hits: dict[str, list[float]] = {}

    def allow(self, key: str) -> bool:
        now = time.time()
        with self._lock:
            stamps = [t for t in self._hits.get(key, []) if now - t < self.window]
            if len(stamps) >= self.limit:
                self._hits[key] = stamps
                return False
            stamps.append(now)
            self._hits[key] = stamps
            return True


CHAT_LIMITER = RateLimiter(CHAT_RATE_LIMIT)


class NewsService:
    """把"抓取 + 缓存 + 后台刷新"收在一处，供接口调用。"""

    def __init__(self, config_path: str | None = None, ttl: int = DEFAULT_TTL,
                 use_cache: bool = True):
        self.config_path = config_path
        self.ttl = ttl
        self._lock = threading.Lock()
        self.payload: dict | None = ns.read_payload() if use_cache else None
        self.refreshing = False
        self.last_error: str | None = None
        self.started_at = time.time()

    # ---------- 缓存状态 ----------
    def age(self) -> int:
        if not self.payload:
            return 10 ** 9
        try:
            ts = datetime.fromisoformat(self.payload.get("updated_at", ""))
            return max(0, int((datetime.now(ns.CST) - ts).total_seconds()))
        except (ValueError, TypeError):
            return 10 ** 9

    def is_fresh(self) -> bool:
        return self.age() <= self.ttl

    # ---------- 抓取 ----------
    def _refresh_once(self, with_details: bool) -> None:
        """真正干活的部分；调用方负责加锁与 refreshing 标记。"""
        cfg = ns.load_config(self.config_path)
        previous = (self.payload or {}).get("items") or []
        result = ns.fetch_all(
            cfg,
            max_items=int(cfg.get("max_items", 30)),
            with_details=with_details,
            previous_items=previous,
            log=lambda m: print(m, flush=True),
        )
        if result["items"]:
            payload = ns.build_payload(result, cfg, int(cfg.get("max_items", 30)))
            ns.write_payload(payload)          # 落盘：重启后还在
            self.payload = payload
            self.last_error = None
        else:
            self.last_error = "；".join(result["errors"]) or "未解析到任何条目"
            if self.payload:
                self.payload = {**self.payload, "stale": True,
                                "errors": result["errors"],
                                "rejected": result["rejected"]}
            print(f"! 本次刷新失败：{self.last_error}", flush=True)

    def refresh(self, with_details: bool = True) -> None:
        """同步抓一次（点刷新、或首次没有缓存时用）。"""
        with self._lock:
            self.refreshing = True
            try:
                self._refresh_once(with_details)
            except Exception as e:  # noqa: BLE001
                self.last_error = f"{type(e).__name__}: {e}"
                traceback.print_exc()
            finally:
                self.refreshing = False

    def refresh_in_background(self) -> None:
        """缓存过期时用：立刻返回旧数据，后台悄悄抓新的。"""
        if self.refreshing:
            return
        self.refreshing = True

        def run() -> None:
            try:
                with self._lock:
                    self._refresh_once(with_details=False)
            except Exception as e:  # noqa: BLE001
                self.last_error = f"{type(e).__name__}: {e}"
                traceback.print_exc()
            finally:
                self.refreshing = False

        threading.Thread(target=run, daemon=True).start()

    # ---------- 对外快照 ----------
    def snapshot(self) -> dict:
        base = dict(self.payload or {})
        age = self.age()
        data = {
            "ok": True,
            "version": VERSION,
            "updated_at": base.get("updated_at"),
            "count": base.get("count", 0),
            "items": base.get("items", []),
            "sources": base.get("sources", []),
            "rejected": base.get("rejected", []),
            "stale": bool(base.get("stale")),
            "cache_age_seconds": age if age < 10 ** 8 else None,
            "refreshing": self.refreshing,
            "warning": None,
        }
        if data["stale"] and self.last_error:
            minutes = max(1, age // 60)
            data["warning"] = {
                "code": "CRAWL_FAILED",
                "message": f"校园通暂时连不上，当前显示约 {minutes} 分钟前的缓存",
            }
        return data


SERVICE: NewsService | None = None


class Handler(BaseHTTPRequestHandler):
    server_version = "SZTUHelper/" + VERSION

    # ---------- 工具 ----------
    def send_json(self, code: int, obj: dict) -> None:
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def error_json(self, code: int, err_code: str, message: str, detail: str = "") -> None:
        self.send_json(code, {
            "ok": False,
            "error": {"code": err_code, "message": message, "detail": detail},
        })

    def log_message(self, fmt: str, *args) -> None:  # 精简访问日志
        print(f"[{time.strftime('%H:%M:%S')}] {fmt % args}", flush=True)

    def do_OPTIONS(self) -> None:  # noqa: N802
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Max-Age", "600")
        self.end_headers()

    # ---------- 路由 ----------
    def do_POST(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = unquote(parsed.path)
        if path == "/api/chat":
            return self.handle_chat()
        return self.error_json(404, "NOT_FOUND", "这个接口不存在", path)

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = unquote(parsed.path)

        if path == "/api/news":
            return self.handle_news(parse_qs(parsed.query))
        if path == "/api/chat/models":
            return self.send_json(200, {"ok": True, **llm_client.catalog()})
        if path == "/api/health":
            assert SERVICE is not None
            return self.send_json(200, {
                "ok": True, "version": VERSION,
                "uptime_seconds": int(time.time() - SERVICE.started_at),
                "cache_age_seconds": SERVICE.age() if SERVICE.age() < 10 ** 8 else None,
                "refreshing": SERVICE.refreshing,
            })
        if path.startswith("/api/"):
            return self.error_json(404, "NOT_FOUND", "这个接口不存在", path)

        return self.serve_static(path)

    def handle_news(self, qs: dict) -> None:
        assert SERVICE is not None
        try:
            limit = int((qs.get("max") or ["24"])[0])
        except ValueError:
            return self.error_json(400, "BAD_PARAM", "参数 max 需要是整数", f"收到的 max={qs.get('max')}")
        if limit < 1 or limit > MAX_ITEMS_LIMIT:
            return self.error_json(400, "BAD_PARAM", f"参数 max 需要在 1～{MAX_ITEMS_LIMIT} 之间", f"收到的 max={limit}")
        force = (qs.get("force") or ["0"])[0] in ("1", "true", "yes")

        # 没有缓存时只能等一次真实抓取
        if SERVICE.payload is None:
            SERVICE.refresh(with_details=True)
            if SERVICE.payload is None:
                return self.error_json(
                    502, "CRAWL_FAILED",
                    "校园通暂时连不上，也没找到本地缓存，请稍后再试",
                    SERVICE.last_error or "",
                )

        # 主动刷新（按钮）→ 同步抓，带摘要；自然过期 → 后台抓，先返回旧数据
        if force:
            SERVICE.refresh(with_details=True)
            if SERVICE.last_error:
                data = SERVICE.snapshot()
                data["warning"] = data["warning"] or {
                    "code": "CRAWL_FAILED",
                    "message": "刷新失败，页面保留上一次的数据",
                }
                return self.send_json(200, self.slice_items(data, limit))
        elif not SERVICE.is_fresh():
            SERVICE.refresh_in_background()

        data = SERVICE.snapshot()
        self.send_json(200, self.slice_items(data, limit))

    @staticmethod
    def slice_items(data: dict, limit: int) -> dict:
        data = dict(data)
        data["items"] = data.get("items", [])[:limit]
        data["count"] = len(data["items"])
        return data

    # ---------- /api/chat ----------
    def _read_body(self) -> bytes:
        """按 Content-Length 读，超限直接拒，避免被大请求拖死。"""
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length <= 0:
            raise ValueError("EMPTY_BODY")
        if length > CHAT_BODY_LIMIT:
            raise ValueError("BODY_TOO_LARGE")
        return self.rfile.read(length)

    def handle_chat(self) -> None:
        ip = self.client_address[0] if self.client_address else "unknown"
        if not CHAT_LIMITER.allow(ip):
            return self.error_json(429, "RATE_LIMITED",
                                   f"一分钟最多 {CHAT_RATE_LIMIT} 次，先歇一下", "")

        try:
            raw = self._read_body()
        except ValueError as e:
            code = str(e)
            if code == "BODY_TOO_LARGE":
                return self.error_json(413, "BODY_TOO_LARGE",
                                       f"请求体超过 {CHAT_BODY_LIMIT // 1024} KB", "")
            return self.error_json(400, "EMPTY_BODY", "请求体是空的", "")

        try:
            body = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return self.error_json(400, "BAD_JSON", "请求体不是合法的 JSON", "")

        provider = str(body.get("provider") or "").strip().lower()
        model = str(body.get("model") or "").strip()
        api_key = str(body.get("api_key") or "").strip()
        messages = body.get("messages")

        if not isinstance(messages, list) or not messages:
            return self.error_json(400, "BAD_MESSAGES", "messages 需要是非空数组", "")
        if len(messages) > CHAT_MSG_LIMIT:
            return self.error_json(400, "TOO_MANY_MESSAGES",
                                   f"一次最多带 {CHAT_MSG_LIMIT} 条消息", f"收到 {len(messages)} 条")

        clean: list[dict] = []
        for m in messages:
            if not isinstance(m, dict):
                return self.error_json(400, "BAD_MESSAGES", "messages 的元素需要是对象", "")
            role = m.get("role")
            content = m.get("content")
            if role not in ("user", "assistant"):
                return self.error_json(400, "BAD_MESSAGES", "role 只能是 user 或 assistant", str(role))
            if not isinstance(content, str) or not content.strip():
                return self.error_json(400, "BAD_MESSAGES", "content 不能为空", "")
            if len(content) > CHAT_TEXT_LIMIT:
                return self.error_json(400, "TEXT_TOO_LONG",
                                       f"单条消息最多 {CHAT_TEXT_LIMIT} 字", f"收到 {len(content)} 字")
            clean.append({"role": role, "content": content.strip()})

        try:
            llm_client.check_key(provider, api_key)
        except llm_client.LLMError as e:
            return self.error_json(e.status, e.code, e.message, e.detail)

        # 用最后一条用户消息去检索，拼成片段塞进 system，模型只负责组织语言
        last_user = next((m["content"] for m in reversed(clean) if m["role"] == "user"), "")
        context, sources = retrieval.build_context(last_user)
        system = SYS_PROMPT
        if context:
            system += "\n\n【检索片段】\n" + context
        else:
            system += "\n\n【检索片段】（空：本地知识库没有相关条目，应回答未收录）"

        started = time.time()
        try:
            result = llm_client.chat(provider, model, api_key, [{"role": "system", "content": system}] + clean)
        except llm_client.LLMError as e:
            print(f"[chat] {e.code} provider={provider} model={model}", flush=True)
            return self.error_json(e.status, e.code, e.message, e.detail)
        except Exception as e:  # noqa: BLE001 —— 兜底，绝不把 Key 或原始栈回给前端
            traceback.print_exc()
            return self.error_json(500, "INTERNAL", "服务内部错误", type(e).__name__)

        self.send_json(200, {
            "ok": True,
            "answer": result["answer"],
            "provider": provider,
            "model": model,
            "sources": sources,
            "usage": result["usage"],
            "elapsed_ms": int((time.time() - started) * 1000),
        })

    def serve_static(self, path: str) -> None:
        rel = "web/index.html" if path in ("/", "") else path.lstrip("/")
        target = (ROOT / rel).resolve()
        if ROOT not in target.parents and target != ROOT:
            return self.error_json(403, "FORBIDDEN", "只能访问项目内的文件", path)
        if target.is_dir():
            target = target / "index.html"
        if not target.exists():
            # web/index.html 里用相对路径引用 style.css/app.js/news.js/search-core.js，
            # 浏览器从 "/" 加载时会解析成 /xxx（根路径），实际文件在 web/ 下，回退查找。
            fallback = (ROOT / "web" / rel).resolve()
            if ROOT in fallback.parents and fallback.is_file():
                target = fallback
        if not target.exists():
            return self.error_json(404, "NOT_FOUND", "文件不存在", rel)

        ctype = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        if target.suffix in (".html", ".js", ".css", ".json"):
            ctype += "; charset=utf-8"
        body = target.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--config", default="", help="指定资讯配置（默认 config/news.json）")
    ap.add_argument("--ttl", type=int, default=DEFAULT_TTL, help="缓存多少秒后后台刷新")
    ap.add_argument("--open", action="store_true", help="启动后打开浏览器")
    ap.add_argument("--no-cache", action="store_true",
                    help="忽略本地缓存启动（用于演示'没有缓存又抓不到'的失败返回）")
    args = ap.parse_args()

    global SERVICE
    SERVICE = NewsService(config_path=args.config or None, ttl=args.ttl,
                          use_cache=not args.no_cache)

    url = f"http://localhost:{args.port}/"
    print(f"SZTU 校园办事万事屋 {VERSION}")
    print(f"  页面：{url}")
    print(f"  接口：{url}api/news")
    if SERVICE.payload:
        print(f"  已有缓存：{SERVICE.payload.get('count', 0)} 条，{SERVICE.payload.get('updated_at')}")
    else:
        print("  暂无缓存，首次请求会现抓一次（约 10 秒）")

    if args.open:
        threading.Timer(1.2, lambda: webbrowser.open(url)).start()

    httpd = ThreadingHTTPServer((args.host, args.port), Handler)
    httpd.daemon_threads = True
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止")
    return 0


if __name__ == "__main__":
    sys.exit(main())
