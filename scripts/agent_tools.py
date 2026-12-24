# -*- coding: utf-8 -*-
"""agent_tools.py — 本组受控工具层：只放行 config/tools.json 里登记过的操作。

三条约束：
  1. 工具名、参数范围、可读目录、拒绝原因全部来自 config/tools.json，脚本里不另写一套；
  2. 每次调用（成功、未收录、拒绝、参数错）都追加一行 JSON 到 logs/tool_calls.jsonl；
  3. 能力复用本组既有模块：search_kb 用 scripts/retrieval.py，get_news 读 data/news.json，
     read_doc 只读 docs/ 与 data/knowledge/ 下的 .md，不联网、不执行 shell。

用法：
    python scripts/agent_tools.py search_kb "校园卡丢了怎么办"
    python scripts/agent_tools.py get_news 3
    python scripts/agent_tools.py read_doc docs/api.md
    python scripts/agent_tools.py read_doc .env            # 会被拒绝，并写进调用记录
"""
from __future__ import annotations

import datetime as dt
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import retrieval  # noqa: E402

REGISTRY_PATH = ROOT / "config" / "tools.json"


def load_registry() -> dict:
    return json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))


def _log_path(reg: dict) -> Path:
    return ROOT / reg.get("log_file", "logs/tool_calls.jsonl")


def _short(value, limit: int = 60):
    """参数摘要：只留前 limit 个字符，日志不记整段长文本。"""
    if isinstance(value, str):
        return value if len(value) <= limit else value[:limit] + "…"
    if isinstance(value, dict):
        return {k: _short(v, limit) for k, v in value.items()}
    return value


def _write_log(reg: dict, tool: str, params: dict, result: dict, elapsed_ms: int) -> None:
    rec = {
        "ts": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "tool": tool,
        "params": _short(params),
        "status": result.get("status"),
        "code": result.get("code", "OK" if result.get("ok") else "ERROR"),
        "result": result.get("message") or result.get("summary") or "",
        "elapsed_ms": elapsed_ms,
    }
    p = _log_path(reg)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def _denied(tool: str, code: str, message: str, params: dict | None = None) -> dict:
    return {"ok": False, "status": "denied", "tool": tool, "code": code,
            "message": message, "params": params or {}}


def _invalid(tool: str, code: str, message: str, params: dict | None = None) -> dict:
    return {"ok": False, "status": "error", "tool": tool, "code": code,
            "message": message, "params": params or {}}


def _call_search_kb(reg: dict, tool: str, params: dict) -> dict:
    spec = reg["allowed"][tool]
    query = str(params.get("query") or "").strip()
    for kw in reg["denied"]["homework"]["keywords"]:
        if kw in query:
            return _denied(tool, reg["denied"]["homework"]["code"],
                           "拒绝：" + reg["denied"]["homework"]["reason"], {"query": query})
    rule = spec["params"]["query"]
    if len(query) < rule["min_len"] or len(query) > rule["max_len"]:
        return _invalid(tool, reg["denied"]["param_out_of_range"]["code"],
                        f"参数 query 需要 {rule['min_len']}～{rule['max_len']} 个字", {"query": query})

    entries = retrieval.load_qa()
    hits = retrieval.search_qa(entries, query, int(spec["top_k"]))
    hits = [(score, e) for score, e in hits if score >= float(spec["min_score"])]
    if hits:
        floor = max(float(spec["min_score"]), hits[0][0] * float(spec.get("relative_floor", 0)))
        hits = [(score, e) for score, e in hits if score >= floor]
    if not hits:
        return {"ok": True, "status": "unrecorded", "tool": tool, "query": query, "items": [],
                "message": "未收录：本组知识库没有找到可靠依据，建议咨询相关部门"}
    items = []
    for score, e in hits:
        answer = str(e.get("answer", "")).replace("\n", " ")
        items.append({
            "id": str(e.get("id", "")),
            "question": str(e.get("question", "")),
            "source": str(e.get("source", "")),
            "score": round(float(score), 1),
            "answer": answer if len(answer) <= 140 else answer[:140] + "…",
        })
    top = items[0]
    return {"ok": True, "status": "ok", "tool": tool, "query": query, "items": items,
            "message": f"找到 {len(items)} 条依据，首条 {top['id']}（{top['score']}）"}


def _call_get_news(reg: dict, tool: str, params: dict) -> dict:
    spec = reg["allowed"][tool]
    rule = spec["params"]["max"]
    try:
        limit = int(params.get("max", 3))
    except (TypeError, ValueError):
        return _invalid(tool, reg["denied"]["param_out_of_range"]["code"], "参数 max 需要是整数", params)
    if limit < rule["min"] or limit > rule["max"]:
        return _invalid(tool, reg["denied"]["param_out_of_range"]["code"],
                        f"参数 max 需要在 {rule['min']}～{rule['max']} 之间", {"max": limit})
    p = ROOT / "data" / "news.json"
    data = json.loads(p.read_text(encoding="utf-8"))
    items = [{"title": i.get("title"), "url": i.get("url"), "date": i.get("date"),
              "category": i.get("category"), "source": i.get("source")}
             for i in (data.get("items") or [])[:limit]]
    return {"ok": True, "status": "ok", "tool": tool, "count": len(items),
            "updated_at": str(data.get("updated_at", "")), "stale": bool(data.get("stale")),
            "items": items, "message": f"读取资讯缓存 {len(items)} 条（{data.get('updated_at', '')}）"}


def _call_read_doc(reg: dict, tool: str, params: dict) -> dict:
    spec = reg["allowed"][tool]
    raw = str(params.get("path") or "").strip().replace("\\", "/")
    deny_code = reg["denied"]["secret_or_outside_path"]["code"]
    deny_msg = "拒绝：" + reg["denied"]["secret_or_outside_path"]["reason"]
    if (not raw or raw.startswith("/") or ":" in raw or ".." in raw.split("/")
            or not any(raw.startswith(d) for d in spec["allowed_dirs"])
            or not any(raw.endswith(suf) for suf in spec["allowed_suffix"])):
        return _denied(tool, deny_code, deny_msg, {"path": raw})
    target = (ROOT / raw).resolve()
    if ROOT not in target.parents or not target.is_file():
        return _denied(tool, deny_code, deny_msg, {"path": raw})
    text = target.read_text(encoding="utf-8")
    excerpt = text.replace("\n", " ")[:160]
    return {"ok": True, "status": "ok", "tool": tool, "path": raw, "chars": len(text),
            "excerpt": excerpt, "message": f"读取 {raw}（{len(text)} 字）"}


def call_tool(name: str, params: dict | None = None, write_log: bool = True) -> dict:
    reg = load_registry()
    params = params or {}
    started = time.time()
    if name not in reg["allowed"]:
        result = _denied(name, reg["denied"]["unknown_tool"]["code"],
                         "拒绝：" + reg["denied"]["unknown_tool"]["reason"], params)
    elif name == "search_kb":
        result = _call_search_kb(reg, name, params)
    elif name == "get_news":
        result = _call_get_news(reg, name, params)
    elif name == "read_doc":
        result = _call_read_doc(reg, name, params)
    else:  # registry 与实现不同步时，宁可拒绝
        result = _denied(name, reg["denied"]["unknown_tool"]["code"],
                         "拒绝：" + reg["denied"]["unknown_tool"]["reason"], params)
    if write_log:
        _write_log(reg, name, params, result, int((time.time() - started) * 1000))
    return result


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print("用法：python scripts/agent_tools.py <search_kb|get_news|read_doc> [参数]")
        return 2
    tool = argv[1]
    if tool == "search_kb":
        result = call_tool(tool, {"query": argv[2] if len(argv) > 2 else ""})
    elif tool == "get_news":
        result = call_tool(tool, {"max": argv[2] if len(argv) > 2 else "3"})
    elif tool == "read_doc":
        result = call_tool(tool, {"path": argv[2] if len(argv) > 2 else ""})
    else:
        result = call_tool(tool, {"args": argv[2:]} if len(argv) > 2 else {})
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
