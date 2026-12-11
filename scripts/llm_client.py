# -*- coding: utf-8 -*-
"""llm_client.py — 只认两家国内模型，模型名走白名单，Key 只在内存里过一遍。

设计上的三条硬约束（对应报告里的"门禁"）：
  1. 上游域名写死，不接受前端传 base_url —— 否则这个接口就变成任意地址的代理（SSRF）。
  2. 模型名必须在白名单里，前端传什么都不能绕过去。
  3. API Key 不写日志、不落盘、不进错误信息；报错只回状态码层面的原因。

两家都用 OpenAI 兼容的 /v1/chat/completions，差异只在域名与模型名。
"""
from __future__ import annotations

import json
import socket
import time
import urllib.error
import urllib.request

TIMEOUT = 45  # 秒：上游太慢就不等了，前端会收到 504

PROVIDERS: dict[str, dict] = {
    "deepseek": {
        "label": "DeepSeek",
        "base": "https://api.deepseek.com/v1/chat/completions",
        "key_prefix": "sk-",
        "models": [
            {"id": "deepseek-chat", "label": "DeepSeek Chat（通用对话）"},
            {"id": "deepseek-reasoner", "label": "DeepSeek Reasoner（推理增强）"},
        ],
    },
    "kimi": {
        "label": "Kimi（月之暗面）",
        "base": "https://api.moonshot.cn/v1/chat/completions",
        "key_prefix": "sk-",
        "models": [
            {"id": "kimi-latest", "label": "Kimi Latest（自动最新版）"},
            {"id": "moonshot-v1-8k", "label": "Moonshot v1 8K（短问答，便宜）"},
            {"id": "moonshot-v1-32k", "label": "Moonshot v1 32K（较长上下文）"},
            {"id": "moonshot-v1-128k", "label": "Moonshot v1 128K（长文档）"},
        ],
    },
}

MODEL_TO_PROVIDER = {
    m["id"]: pid for pid, p in PROVIDERS.items() for m in p["models"]
}


class LLMError(Exception):
    """带可判断错误码的异常，交给 server.py 映射成 HTTP 状态。"""

    def __init__(self, code: str, message: str, status: int = 502, detail: str = ""):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status
        self.detail = detail


def catalog() -> dict:
    return {
        "providers": [
            {
                "id": pid,
                "label": p["label"],
                "models": p["models"],
            }
            for pid, p in PROVIDERS.items()
        ]
    }


def check_key(provider: str, api_key: str) -> None:
    """只做形状校验：真正的有效性由上游判定，这里不联网。"""
    p = PROVIDERS.get(provider)
    if not p:
        raise LLMError("PROVIDER_NOT_ALLOWED", "只支持 DeepSeek 与 Kimi 两家", 400)
    key = (api_key or "").strip()
    if not key:
        raise LLMError("MISSING_KEY", "还没填 API Key", 400)
    if not key.startswith(p["key_prefix"]) or len(key) < 20 or len(key) > 200:
        raise LLMError("INVALID_KEY_FORMAT", "API Key 形状不对（应以 sk- 开头）", 400)
    if any(ch.isspace() for ch in key):
        raise LLMError("INVALID_KEY_FORMAT", "API Key 里不能有空格或换行", 400)


def _redact(text: str, api_key: str) -> str:
    """万一上游把 Key 回显在错误里，返回前抹掉。"""
    if api_key and api_key in text:
        text = text.replace(api_key, "sk-***")
    return text[:400]


def chat(provider: str, model: str, api_key: str, messages: list[dict]) -> dict:
    """发一次非流式请求，返回 {answer, usage, elapsed_ms}。"""
    p = PROVIDERS.get(provider)
    if not p:
        raise LLMError("PROVIDER_NOT_ALLOWED", "只支持 DeepSeek 与 Kimi 两家", 400)
    if model not in {m["id"] for m in p["models"]}:
        raise LLMError("MODEL_NOT_ALLOWED", f"{p['label']} 不接受模型 {model}", 400)

    payload = {
        "model": model,
        "messages": messages,
        "temperature": 0.3,
        "max_tokens": 800,
        "stream": False,
    }
    req = urllib.request.Request(
        p["base"],
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": "Bearer " + api_key,
            "Accept": "application/json",
        },
        method="POST",
    )

    started = time.time()
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            raw = resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        body = ""
        try:
            body = e.read().decode("utf-8", "replace")
        except Exception:  # noqa: BLE001
            pass
        if e.code in (401, 403):
            raise LLMError("INVALID_KEY", "API Key 无效或已过期", 401,
                           _redact(body, api_key)) from e
        if e.code == 429:
            raise LLMError("UPSTREAM_RATE_LIMIT", "上游限流了，等一会儿再试", 429,
                           _redact(body, api_key)) from e
        if e.code == 402:
            raise LLMError("NO_BALANCE", "账户余额不足", 402, _redact(body, api_key)) from e
        raise LLMError("UPSTREAM_ERROR", f"上游返回 {e.code}", 502,
                       _redact(body, api_key)) from e
    except (socket.timeout, TimeoutError) as e:
        raise LLMError("UPSTREAM_TIMEOUT", f"上游 {TIMEOUT} 秒没响应", 504) from e
    except urllib.error.URLError as e:
        raise LLMError("UPSTREAM_UNREACHABLE", "连不上上游服务", 502, str(e.reason)) from e

    try:
        data = json.loads(raw)
        answer = data["choices"][0]["message"]["content"]
    except (ValueError, KeyError, IndexError) as e:
        raise LLMError("UPSTREAM_BAD_JSON", "上游返回的不是预期的 JSON", 502) from e

    usage = data.get("usage") or {}
    return {
        "answer": answer.strip(),
        "usage": {
            "prompt_tokens": usage.get("prompt_tokens"),
            "completion_tokens": usage.get("completion_tokens"),
        },
        "elapsed_ms": int((time.time() - started) * 1000),
    }
