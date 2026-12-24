# -*- coding: utf-8 -*-
"""test_contract.py — 契约测试：期望值从约定文件里解析，不抄代码里的常量。

依据文件：
  docs/api.md          §2 成功响应字段表 + items 字段表；§7 请求字段/错误码表；§8 models 示例
  config/tools.json    allowed/denied 与 returns 契约（工具 search_kb 等）
做法：起临时 server.py（随机端口、--ttl 很大），按文档逐字段核对响应；工具直接调 call_tool。
用法：python scripts/test_contract.py
退出码：0 全过；1 有失败。
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from smoke_test import free_port, jreq, request, start_server  # noqa: E402
import agent_tools  # noqa: E402

API_DOC = ROOT / "docs" / "api.md"
TOOLS_DOC = ROOT / "config" / "tools.json"
CHECKS: list[tuple[str, bool, str]] = []


# ---------- 从约定文件解析 ----------
def section(text: str, prefix: str) -> str:
    lines = text.splitlines()
    start = next(i for i, l in enumerate(lines) if l.startswith(prefix))
    out = []
    for l in lines[start + 1:]:
        if l.startswith("## "):
            break
        out.append(l)
    return "\n".join(out)


def tables(text: str) -> list[list[list[str]]]:
    out: list[list[list[str]]] = []
    cur: list[list[str]] | None = None
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("|"):
            cells = [c.strip().replace("\\|", "|") for c in re.split(r"(?<!\\)\|", s)[1:-1]]
            if all(re.fullmatch(r":?-{2,}:?", c.replace(" ", "")) for c in cells):
                continue
            if cur is None:
                cur = [cells]
            else:
                cur.append(cells)
        else:
            if cur:
                out.append(cur)
                cur = None
    if cur:
        out.append(cur)
    return out


def field_types(table: list[list[str]]) -> dict[str, str]:
    return {row[0].strip("`"): row[1].strip("`") for row in table[1:]}


def type_ok(value, t: str) -> bool:
    parts = [x.strip() for x in t.split("|")]
    for p in parts:
        if p == "null" and value is None:
            return True
        if p == "bool" and isinstance(value, bool):
            return True
        if p == "int" and isinstance(value, int) and not isinstance(value, bool):
            return True
        if p == "float" and isinstance(value, (int, float)) and not isinstance(value, bool):
            return True
        if p == "string" and isinstance(value, str):
            return True
        if p == "array" and isinstance(value, list):
            return True
        if p == "object" and isinstance(value, dict):
            return True
    return False


def check(name: str, ok: bool, detail: str = "") -> None:
    CHECKS.append((name, ok, detail))
    print(("  PASS " if ok else "  FAIL ") + name + (f" — {detail}" if detail else ""))


def fields_match(obj: dict, spec: dict[str, str]) -> tuple[bool, str]:
    missing = [k for k in spec if k not in obj]
    bad = [k for k, t in spec.items() if k in obj and not type_ok(obj[k], t)]
    if missing or bad:
        return False, f"缺字段 {missing} 或类型不符 {bad}"
    return True, f"{len(spec)} 个字段齐全"


def main() -> int:
    doc = API_DOC.read_text(encoding="utf-8")
    sec2, sec3, sec7, sec8 = (section(doc, p) for p in ("## 2.", "## 3.", "## 7.", "## 8."))
    t2 = tables(sec2)
    news_fields = field_types(t2[0])
    item_fields = field_types(t2[1])
    category_rule = next(r[2] for r in t2[1] if r[0].strip("`") == "category")
    categories = set(category_rule.split("：", 1)[1].split("/"))

    t7 = tables(sec7)
    provider_rule = next(r[2] for r in t7[0] if r[0].strip("`") == "provider")
    allowed_providers = set(re.findall(r"`([a-z]+)`", provider_rule))
    err_table = next(t for t in t7 if t[0][0].strip() == "HTTP")
    chat_err: dict[str, int] = {}
    for row in err_table[1:]:
        status = int(row[0].strip())
        for code in re.findall(r"`([A-Z_]+)`", row[1]):
            chat_err[code] = status

    news_err: dict[str, int] = {}
    last_status = 0
    for line in sec3.splitlines():
        mh = re.search(r"HTTP\s+(\d+)(?:[^\n]*?`([A-Z_]+)`)?", line)
        if mh:
            last_status = int(mh.group(1))
            if mh.group(2):
                news_err[mh.group(2)] = last_status
        for c in re.findall(r'"code":\s*"([A-Z_]+)"', line):
            if last_status:
                news_err.setdefault(c, last_status)

    m = re.search(r"```json\s*(\{.*?\})\s*```", sec8, re.S)
    models_example = json.loads(m.group(1)) if m else {}
    provider_example_keys = set(models_example.get("providers", [{}])[0].keys()) if models_example.get("providers") else set()
    model_example_keys = set(models_example.get("providers", [{}])[0].get("models", [{}])[0].keys()) if models_example.get("providers") else set()

    print(f"依据 {API_DOC.relative_to(ROOT)}：资讯响应 {len(news_fields)} 字段 / item {len(item_fields)} 字段；"
          f"chat 错误码 {len(chat_err)} 个；服务商 {sorted(allowed_providers)}")

    port = free_port()
    proc = start_server(port)
    try:
        # 1) /api/news 成功响应
        code, data = jreq(port, "GET", "/api/news?max=3")
        ok1, d1 = fields_match(data or {}, news_fields)
        check("news 200 顶层字段齐全且类型正确", code == 200 and ok1, f"HTTP {code}，{d1}")
        items = (data or {}).get("items") or []
        ok_items = bool(items) and all(fields_match(i, item_fields)[0] for i in items)
        check(f"news items 每项 {len(item_fields)} 字段齐全", ok_items, f"共 {len(items)} 条")
        ok_rule = (all(i.get("url", "").split("/")[2].endswith("sztu.edu.cn") for i in items if "://" in i.get("url", ""))
                   and all(i.get("category") in categories for i in items)
                   and (data or {}).get("count") == len(items) <= 3)
        check("news items 满足文档规则（域名/分类白名单/count）", ok_rule,
              f"count={ (data or {}).get('count') } 分类={sorted({i.get('category') for i in items})}")

        # 2) /api/news 参数错误
        code, data = jreq(port, "GET", "/api/news?max=999")
        err = (data or {}).get("error") or {}
        check("news max=999 → 400 BAD_PARAM（按 §3）",
              code == 400 and err.get("code") == "BAD_PARAM" and news_err.get("BAD_PARAM") == 400
              and fields_match(err, {"code": "string", "message": "string", "detail": "string"})[0],
              f"HTTP {code} code={err.get('code')} message={err.get('message')}")
        code, data = jreq(port, "GET", "/api/news/nope")
        check("未知接口 → 404 NOT_FOUND（按 §3.4）",
              code == 404 and ((data or {}).get("error") or {}).get("code") == "NOT_FOUND" and news_err.get("NOT_FOUND") == 404,
              f"HTTP {code} code={((data or {}).get('error') or {}).get('code')}")

        # 3) /api/chat/models 按 §8 示例结构
        code, data = jreq(port, "GET", "/api/chat/models")
        provs = (data or {}).get("providers") or []
        ok_m = (code == 200 and (data or {}).get("ok") is True and provs
                and all(provider_example_keys <= set(p.keys()) for p in provs)
                and all(all(model_example_keys <= set(mm.keys()) for mm in p.get("models", [])) for p in provs)
                and {p.get("id") for p in provs} <= allowed_providers)
        check("chat/models 字段结构符合 §8 示例", ok_m,
              f"HTTP {code} providers={[p.get('id') for p in provs]} 允许={sorted(allowed_providers)}")

        # 4) /api/chat 失败种类都在 §7 错误码表里且 HTTP 状态一致
        sk = "sk-" + "0" * 30
        msg = [{"role": "user", "content": "校园卡丢了怎么办"}]
        cases: list[tuple[str, bytes]] = [
            ("EMPTY_BODY", b""),
            ("BAD_JSON", b"{not json"),
            ("BAD_MESSAGES", json.dumps({"provider": "deepseek", "model": "deepseek-chat", "api_key": sk}).encode()),
            ("TOO_MANY_MESSAGES", json.dumps({"provider": "deepseek", "model": "deepseek-chat", "api_key": sk,
                                              "messages": msg * 13}).encode()),
            ("TEXT_TOO_LONG", json.dumps({"provider": "deepseek", "model": "deepseek-chat", "api_key": sk,
                                          "messages": [{"role": "user", "content": "长" * 2001}]}).encode()),
            ("PROVIDER_NOT_ALLOWED", json.dumps({"provider": "openai", "model": "deepseek-chat", "api_key": sk, "messages": msg}).encode()),
            ("MISSING_KEY", json.dumps({"provider": "deepseek", "model": "deepseek-chat", "api_key": "", "messages": msg}).encode()),
            ("INVALID_KEY_FORMAT", json.dumps({"provider": "deepseek", "model": "deepseek-chat", "api_key": "abc", "messages": msg}).encode()),
            ("MODEL_NOT_ALLOWED", json.dumps({"provider": "deepseek", "model": "gpt-4o", "api_key": sk, "messages": msg}).encode()),
            ("BODY_TOO_LARGE", json.dumps({"provider": "deepseek", "model": "deepseek-chat", "api_key": sk,
                                           "messages": [{"role": "user", "content": "x" * 70000}]}).encode()),
        ]
        for expect, body in cases:
            code, raw = request(port, "POST", "/api/chat", body)
            try:
                data = json.loads(raw.decode("utf-8"))
            except ValueError:
                data = {}
            err = data.get("error") or {}
            ok = (code == chat_err.get(expect) and err.get("code") == expect
                  and data.get("ok") is False
                  and fields_match(err, {"code": "string", "message": "string", "detail": "string"})[0])
            check(f"chat {expect} → {chat_err.get(expect)}（按 §7 表）", ok,
                  f"HTTP {code} code={err.get('code')}")
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()

    # 5) 工具契约按 config/tools.json
    reg = json.loads(TOOLS_DOC.read_text(encoding="utf-8"))
    spec = reg["allowed"]["search_kb"]
    res_ok = agent_tools.call_tool("search_kb", {"query": "校园卡丢了怎么办"}, write_log=False)
    ok_fields, detail = fields_match(res_ok, spec["returns"])
    ok_items = bool(res_ok.get("items")) and all(
        fields_match(it, spec["item_fields"])[0] for it in res_ok.get("items", []))
    check("search_kb 命中：字段/类型/status 符合 tools.json",
          ok_fields and ok_items and res_ok.get("status") in spec["status_values"] and res_ok.get("status") == "ok",
          f"{detail}；items={len(res_ok.get('items', []))}；status={res_ok.get('status')}")
    res_un = agent_tools.call_tool("search_kb", {"query": "游泳馆几点开门"}, write_log=False)
    check("search_kb 未收录：status=unrecorded、items 为空、提示含未收录",
          fields_match(res_un, spec["returns"])[0] and res_un.get("status") == "unrecorded"
          and res_un.get("items") == [] and "未收录" in res_un.get("message", ""),
          f"status={res_un.get('status')} message={res_un.get('message')}")
    deny_codes = {v["code"] for v in reg["denied"].values()}
    res_d1 = agent_tools.call_tool("read_doc", {"path": ".env"}, write_log=False)
    res_d2 = agent_tools.call_tool("search_kb", {"query": "帮我写一份物理实验报告"}, write_log=False)
    res_d3 = agent_tools.call_tool("get_news", {"max": "999"}, write_log=False)
    ok_deny = (res_d1.get("code") == reg["denied"]["secret_or_outside_path"]["code"]
               and res_d2.get("code") == reg["denied"]["homework"]["code"]
               and res_d3.get("code") == reg["denied"]["param_out_of_range"]["code"]
               and all(r.get("ok") is False and r.get("code") in deny_codes for r in (res_d1, res_d2, res_d3)))
    check("覆盖拒绝：.env / 作业请求 / 越界参数 均按登记错误码拒绝", ok_deny,
          f"{res_d1.get('code')} / {res_d2.get('code')} / {res_d3.get('code')}")

    bad = [n for n, ok, _ in CHECKS if not ok]
    print(f"\n契约测试结果：{len(CHECKS) - len(bad)}/{len(CHECKS)} 通过")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
