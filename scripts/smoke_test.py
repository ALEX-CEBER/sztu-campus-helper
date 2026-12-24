# -*- coding: utf-8 -*-
"""smoke_test.py — 主路径与失败路径的最小冒烟测试（只看"能不能用"，不查细节契约）。

用法：python scripts/smoke_test.py
做法：自己起一个临时 server.py（随机空闲端口、--ttl 很大避免后台联网），跑完关掉。
  S1 主路径：健康检查 → 首页能打开 → 能取到 3 条校园资讯 → 能取到模型白名单
  S2 失败路径：max=999 → 400；openai → 400；空 Key → 400；未知接口 → 404；越界路径 → 403
退出码：0 全过；1 有失败。
"""
from __future__ import annotations

import http.client
import json
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CHECKS: list[tuple[str, bool, str]] = []


def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def request(port: int, method: str, path: str, body: bytes | None = None):
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=body, method=method,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            raw = resp.read()
            return resp.status, raw
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def jreq(port: int, method: str, path: str, payload: dict | None = None):
    body = json.dumps(payload).encode("utf-8") if payload is not None else None
    code, raw = request(port, method, path, body)
    try:
        data = json.loads(raw.decode("utf-8"))
    except ValueError:
        data = None
    return code, data


def check(name: str, ok: bool, detail: str = "") -> None:
    CHECKS.append((name, ok, detail))
    print(("  PASS " if ok else "  FAIL ") + name + (f" — {detail}" if detail else ""))


def start_server(port: int) -> subprocess.Popen:
    proc = subprocess.Popen([sys.executable, "server.py", "--port", str(port), "--ttl", "999999"],
                            cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
    for _ in range(50):
        try:
            code, data = jreq(port, "GET", "/api/health")
            if code == 200:
                return proc
        except Exception:  # noqa: BLE001
            time.sleep(0.1)
    proc.kill()
    raise RuntimeError("server 启动超时")


def main() -> int:
    port = free_port()
    proc = start_server(port)
    try:
        print(f"冒烟测试：{ROOT.name}（端口 {port}）")
        print("S1 主路径")
        code, data = jreq(port, "GET", "/api/health")
        check("健康检查 200 且 ok=true", code == 200 and bool(data and data.get("ok")),
              f"HTTP {code} version={data.get('version') if data else None}")
        code, raw = request(port, "GET", "/")
        html = raw.decode("utf-8", "replace")
        check("首页 200 且能认出页面", code == 200 and "深小技" in html and "校园办事" in html,
              f"HTTP {code}，{len(html)} 字节")
        code, data = jreq(port, "GET", "/api/news?max=3")
        ok = (code == 200 and bool(data and data.get("ok") and data.get("count") == 3
              and len(data.get("items") or []) == 3
              and all(i.get("title") and i.get("url") and i.get("date") for i in data["items"])))
        check("资讯接口返回 3 条且字段在", ok,
              f"HTTP {code} count={data.get('count') if data else None} updated_at={data.get('updated_at') if data else None}")
        code, data = jreq(port, "GET", "/api/chat/models")
        ids = sorted(p.get("id") for p in (data or {}).get("providers", []))
        check("模型白名单是 deepseek/kimi", code == 200 and ids == ["deepseek", "kimi"], f"HTTP {code} {ids}")

        print("S2 失败路径")
        code, data = jreq(port, "GET", "/api/news?max=999")
        check("max=999 → 400 BAD_PARAM", code == 400 and (data or {}).get("error", {}).get("code") == "BAD_PARAM",
              f"HTTP {code} code={(data or {}).get('error', {}).get('code')}")
        code, data = jreq(port, "POST", "/api/chat", {"provider": "openai", "model": "gpt-4o",
                                                      "api_key": "sk-" + "0" * 30,
                                                      "messages": [{"role": "user", "content": "你好"}]})
        check("provider=openai → 400 PROVIDER_NOT_ALLOWED",
              code == 400 and (data or {}).get("error", {}).get("code") == "PROVIDER_NOT_ALLOWED",
              f"HTTP {code} code={(data or {}).get('error', {}).get('code')}")
        code, data = jreq(port, "POST", "/api/chat", {"provider": "deepseek", "model": "deepseek-chat",
                                                      "api_key": "", "messages": [{"role": "user", "content": "你好"}]})
        check("空 Key → 400 MISSING_KEY", code == 400 and (data or {}).get("error", {}).get("code") == "MISSING_KEY",
              f"HTTP {code} code={(data or {}).get('error', {}).get('code')}")
        code, data = jreq(port, "GET", "/api/not-exist")
        check("未知接口 → 404 NOT_FOUND", code == 404 and (data or {}).get("error", {}).get("code") == "NOT_FOUND",
              f"HTTP {code} code={(data or {}).get('error', {}).get('code')}")
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        conn.request("GET", "/..%2fserver.py")
        resp = conn.getresponse()
        raw = resp.read()
        conn.close()
        try:
            code2 = json.loads(raw.decode("utf-8")).get("error", {}).get("code")
        except ValueError:
            code2 = None
        check("路径越界 /..%2fserver.py → 403 FORBIDDEN", resp.status == 403 and code2 == "FORBIDDEN",
              f"HTTP {resp.status} code={code2}")
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()

    bad = [n for n, ok, _ in CHECKS if not ok]
    print(f"\n冒烟结果：{len(CHECKS) - len(bad)}/{len(CHECKS)} 通过")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
