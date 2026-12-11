# -*- coding: utf-8 -*-
"""retrieval.py — 服务端检索：给 AI 兜底准备上下文片段。

为什么不在服务端复用 web/search-core.js：
    那份是浏览器脚本，服务端只能靠 node 跑；为了 /api/chat 单独起 node 不值得。
    这里用同样的 2/3-gram 切片与 3.0/2.0/1.0 权重重写一遍，只保留打分够用的部分，
    结果与前端排序基本一致（前端做展示，服务端只取前 k 条当上下文）。

对外只有两个函数：
    load_qa()                     读 data/qa.json
    search_qa(entries, query, k)  返回 [(score, entry), ...]
    search_news(query, k)         返回资讯条目（标题/摘要命中）
"""
from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
QA_PATH = ROOT / "data" / "qa.json"
NEWS_PATH = ROOT / "data" / "news.json"

# 疑问词：参与匹配会制造假命中，检索时先剔掉（"几点""怎么办"这类）
STOPWORDS = {
    "怎么办", "怎么", "如何", "几点", "多少", "什么", "哪里", "在哪", "哪个",
    "可以", "能否", "能不能", "需要", "要带", "请问", "一下", "吗", "呢", "的",
}
SYNONYMS = {
    "一卡通": "校园卡",
    "饭卡": "校园卡",
    "补卡": "补办",
    "挂失": "补办",
    "校车": "班车",
    "宿舍": "寝室",
}

_CJK = re.compile(r"[\u4e00-\u9fff]+")
_ALNUM = re.compile(r"[a-zA-Z0-9]+")


def _tokens(text: str) -> set[str]:
    """2/3-gram 切片 + 同义扩展 + 英文数字词。"""
    text = (text or "").lower()
    for a, b in SYNONYMS.items():
        text = text.replace(a, b)
    out: set[str] = set()
    for seg in _CJK.findall(text):
        n = len(seg)
        for size in (2, 3):
            for i in range(max(0, n - size + 1)):
                gram = seg[i:i + size]
                if gram not in STOPWORDS:
                    out.add(gram)
    for w in _ALNUM.findall(text):
        if len(w) >= 2:
            out.add(w)
    return out


def _cover(tokens: set[str], text: str) -> float:
    if not tokens:
        return 0.0
    low = (text or "").lower()
    hit = sum(1 for t in tokens if t in low)
    return hit / len(tokens)


def load_qa() -> list[dict]:
    if not QA_PATH.exists():
        return []
    data = json.loads(QA_PATH.read_text(encoding="utf-8"))
    if isinstance(data, dict):
        data = data.get("items") or data.get("qa") or []
    return data if isinstance(data, list) else []


def search_qa(entries: list[dict], query: str, k: int = 3) -> list[tuple[float, dict]]:
    """按 3.0(问题)/2.0(关键词)/1.0(答案) 加权，归一化到百分制。"""
    tokens = _tokens(query)
    if not tokens or not entries:
        return []
    scored: list[tuple[float, dict]] = []
    for e in entries:
        s = (3.0 * _cover(tokens, e.get("question", ""))
             + 2.0 * _cover(tokens, " ".join(e.get("keywords") or []))
             + 1.0 * _cover(tokens, e.get("answer", "")))
        if s <= 0:
            continue
        score = round(s / (3.0 * len(tokens)) * 100, 1)
        scored.append((score, e))
    scored.sort(key=lambda x: -x[0])
    return scored[:k]


def _load_news() -> list[dict]:
    if not NEWS_PATH.exists():
        return []
    try:
        data = json.loads(NEWS_PATH.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return []
    return data.get("items") or []


def search_news(query: str, k: int = 2) -> list[dict]:
    """资讯没有关键词字段，直接用切片命中率在标题+摘要上打分。"""
    tokens = _tokens(query)
    if not tokens:
        return []
    out: list[tuple[float, dict]] = []
    for item in _load_news():
        text = (item.get("title", "") + " " + item.get("summary", ""))
        c = _cover(tokens, text)
        if c >= 0.6:
            out.append((c, item))
    out.sort(key=lambda x: (-x[0], x[1].get("date", "")))
    return [i for _, i in out[:k]]


def build_context(query: str, k_qa: int = 3, k_news: int = 2) -> tuple[str, list[dict]]:
    """拼成给模型看的片段文本，并返回来源清单（用于前端展示）。"""
    qa = search_qa(load_qa(), query, k_qa)
    news = search_news(query, k_news)
    blocks: list[str] = []
    sources: list[dict] = []

    for score, e in qa:
        blocks.append(
            f"[{e.get('id')}] 问题：{e.get('question')}\n"
            f"分类：{e.get('category', '未分类')}　来源：{e.get('source', '—')}\n"
            f"答案：{e.get('answer', '')}"
        )
        sources.append({
            "type": "qa",
            "id": e.get("id"),
            "title": e.get("question"),
            "source": e.get("source", ""),
            "score": score,
        })

    for item in news:
        blocks.append(
            f"[通知] {item.get('title')}\n日期：{item.get('date')}　分类：{item.get('category', '')}\n"
            f"摘要：{item.get('summary', '')}\n链接：{item.get('url', '')}"
        )
        sources.append({
            "type": "news",
            "id": item.get("url"),
            "title": item.get("title"),
            "source": "校园通知 · " + str(item.get("date", "")),
            "score": None,
        })

    return "\n---\n".join(blocks), sources
