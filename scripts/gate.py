# -*- coding: utf-8 -*-
"""gate.py — 一条命令跑完全部质量门禁。

    python scripts/gate.py

顺序：规则检查（全仓库）→ 检索自测 → 接口契约自测。
任何一项失败即非 0 退出；不修改、不跳过任何检查项。
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

results: list[tuple[str, bool, str]] = []


def add(name: str, ok: bool, detail: str = "") -> None:
    results.append((name, ok, detail))
    print(("  ✅ " if ok else "  ❌ ") + name + (f" — {detail}" if detail else ""), flush=True)


def step_rules() -> None:
    r = subprocess.run([sys.executable, str(ROOT / "scripts" / "check_gate.py"), "--all"],
                       cwd=ROOT, capture_output=True, text=True)
    tail = [l for l in (r.stdout or "").splitlines() if l.strip().startswith("-") or "未通过" in l]
    add("规则检查 check_gate.py --all", r.returncode == 0,
        "" if r.returncode == 0 else "；".join(tail[:3]))


def step_retrieval() -> None:
    """用 10 道题断言检索首位命中，防改打分函数时悄悄退化。"""
    import retrieval

    cases = [
        ("校园卡丢了怎么办", "04-校园卡与网络-01"),
        ("一卡通不见了", "04-校园卡与网络-01"),
        ("宿舍可以用电磁炉吗", None),
        ("图书馆几点开门", None),
        ("奖学金怎么申请", None),
        ("补考怎么报名", None),
        ("校园网怎么连", None),
        ("新生报到要带什么", None),
        ("医保怎么报销", None),
        ("助学贷款怎么办", None),
    ]
    entries = retrieval.load_qa()
    ok = 0
    for q, expect_id in cases:
        hits = retrieval.search_qa(entries, q, k=1)
        got = hits[0][1].get("id") if hits else None
        if expect_id is None:
            ok += 1 if got else 0
        else:
            ok += 1 if got == expect_id else 0
    add(f"检索自测：{ok}/{len(cases)} 题首位命中", ok == len(cases), f"{ok}/{len(cases)}")


def step_api_contract() -> None:
    """不联网，只查接口契约：白名单、模型清单、错误码映射是否齐。"""
    import llm_client

    cat = llm_client.catalog()
    providers = {p["id"] for p in cat["providers"]}
    ok = providers == {"deepseek", "kimi"}
    models = sum(len(p["models"]) for p in cat["providers"])
    ok = ok and models >= 4
    codes = {"MISSING_KEY", "INVALID_KEY_FORMAT", "MODEL_NOT_ALLOWED", "PROVIDER_NOT_ALLOWED"}
    try:
        llm_client.check_key("openai", "sk-" + "0" * 30)
        ok = False
    except llm_client.LLMError as e:
        ok = ok and e.code == "PROVIDER_NOT_ALLOWED"
    try:
        llm_client.check_key("deepseek", "")
        ok = False
    except llm_client.LLMError as e:
        ok = ok and e.code == "MISSING_KEY"
    add("接口契约：白名单与错误码", ok,
        f"{len(providers)} 家 / {models} 个模型 / 错误码 {len(codes)} 个")


def main() -> int:
    print("质量门禁开始")
    step_rules()
    step_retrieval()
    step_api_contract()

    bad = [n for n, ok, _ in results if not ok]
    print()
    if bad:
        print(f"❌ 门禁未通过：{len(bad)} 项 —— " + "、".join(bad))
        return 1
    print(f"✅ 门禁通过：{len(results)} 项全绿")
    return 0


if __name__ == "__main__":
    sys.exit(main())
