# -*- coding: utf-8 -*-
"""check_gate.py — 把 AGENTS.md 的规则变成可执行的检查。

两种用法：
    python scripts/check_gate.py          只查暂存区（pre-commit 钩子用这个）
    python scripts/check_gate.py --all    查全仓库（scripts/gate.py 与手动排查用）

退出码：0 全过；1 有违规（打印每一项的原因）。
规则编号 C1~C7 与 AGENTS.md 里的标注对应。
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# ---------- 常量 ----------
FORBIDDEN_PATHS = ("dist/", "data/qa.json", "data/qa.js")
BUILD_OUTPUTS = ("data/qa.json", "data/qa.js")
KNOWLEDGE_DIR = "data/knowledge/"
MIN_QA_ITEMS = 30
MAX_FILE_MB = 20

SECRET_PATTERNS = [
    (re.compile(r"\bsk-[A-Za-z0-9]{16,}\b"), "疑似真实 API Key（sk- 开头长串）"),
    (re.compile(r"(?i)api[_-]?key\s*=\s*['\"][^'\"]{12,}['\"]"), "把 API Key 硬编码进赋值"),
    (re.compile(r"(?i)authorization\s*:\s*['\"]?bearer\s+[A-Za-z0-9]{16,}"), "硬编码 Bearer Token"),
]
# 示例占位是允许的
SECRET_ALLOW = re.compile(r"(sk-\*{3,}|sk-0{10,}|sk-xxx+|你的|YOUR_|EXAMPLE)", re.I)

UPSTREAM_DOMAINS = ("api.deepseek.com", "api.moonshot.cn")
SCAN_SUFFIX = {".py", ".js", ".html", ".css", ".md", ".json", ".sh", ".bat", ".txt"}
SKIP_DIRS = {".git", "node_modules", "__pycache__", ".workbuddy", "dist"}

problems: list[str] = []
notes: list[str] = []


def fail(rule: str, msg: str) -> None:
    problems.append(f"[{rule}] {msg}")


def git(*args: str) -> str:
    try:
        out = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True)
        return out.stdout.strip()
    except FileNotFoundError:
        return ""


def staged_files() -> list[str]:
    out = git("diff", "--cached", "--name-only", "--diff-filter=ACMR")
    return [l.strip() for l in out.splitlines() if l.strip()]


def all_files() -> list[str]:
    out = git("ls-files")
    if out:
        return [l.strip() for l in out.splitlines() if l.strip()]
    return [
        str(p.relative_to(ROOT)).replace("\\", "/")
        for p in ROOT.rglob("*")
        if p.is_file() and not any(part in SKIP_DIRS for part in p.parts)
    ]


def _first_error(stderr: str) -> str:
    """从编译器输出里挑一行最像原因的行，别把整段栈糊到报告里。"""
    lines = [l.strip() for l in (stderr or "").splitlines() if l.strip()]
    for kw in ("SyntaxError", "Error:", "error", "line"):
        for l in lines:
            if kw in l:
                return l[:160]
    return (lines[-1][:160] if lines else "无输出")


# ---------- C1 语法 ----------
def check_syntax() -> None:
    pys = [p for p in ROOT.rglob("*.py")
           if not any(part in SKIP_DIRS for part in p.relative_to(ROOT).parts)]
    bad = 0
    for p in pys:
        r = subprocess.run([sys.executable, "-m", "py_compile", str(p)],
                           capture_output=True, text=True)
        if r.returncode != 0:
            bad += 1
            fail("C1", f"Python 语法错误：{p.relative_to(ROOT)} → {_first_error(r.stderr)}")
    if not bad:
        notes.append(f"C1 Python 语法：{len(pys)} 个文件通过")

    js = list((ROOT / "web").glob("*.js"))
    if js and _has_node():
        for p in js:
            r = subprocess.run(["node", "--check", str(p)], capture_output=True, text=True)
            if r.returncode != 0:
                fail("C1", f"JS 语法错误：web/{p.name} → {_first_error(r.stderr)}")
        notes.append(f"C1 JS 语法：{len(js)} 个文件检查完成")
    elif js:
        notes.append("C1 JS 语法：本机没有 node，跳过（靠自觉）")


def _has_node() -> bool:
    try:
        return subprocess.run(["node", "--version"], capture_output=True).returncode == 0
    except FileNotFoundError:
        return False


# ---------- C2 密钥 ----------
def check_secrets(files: list[str]) -> None:
    scanned = 0
    for rel in files:
        p = ROOT / rel
        if not p.is_file() or p.suffix not in SCAN_SUFFIX:
            continue
        try:
            text = p.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        scanned += 1
        for pattern, label in SECRET_PATTERNS:
            for m in pattern.finditer(text):
                snippet = m.group(0)
                if SECRET_ALLOW.search(snippet):
                    continue
                line = text[:m.start()].count("\n") + 1
                fail("C2", f"{label}：{rel}:{line} → {snippet[:12]}…")
    notes.append(f"C2 密钥扫描：{scanned} 个文本文件")


# ---------- C3 禁止路径 ----------
def check_paths(files: list[str]) -> None:
    changed = set(files)
    for rel in files:
        for bad in FORBIDDEN_PATHS:
            if rel == bad or rel.startswith(bad):
                if rel in BUILD_OUTPUTS:
                    if not any(f.startswith(KNOWLEDGE_DIR) for f in changed):
                        fail("C3", f"手改了构建产物 {rel}，但知识库源文件没变；请改 data/knowledge/*.md 后跑 build_index.py")
                else:
                    fail("C3", f"禁止直接改 {rel}（打包产物，请改源码后重新生成）")
    notes.append("C3 路径检查完成")


# ---------- C4 前端直连厂商 ----------
def check_upstream_in_frontend(files: list[str]) -> None:
    for rel in files:
        if not rel.startswith("web/"):
            continue
        p = ROOT / rel
        if not p.is_file() or p.suffix not in {".js", ".html"}:
            continue
        text = p.read_text(encoding="utf-8", errors="ignore")
        for domain in UPSTREAM_DOMAINS:
            if domain in text:
                fail("C4", f"前端直连厂商域名 {domain}：{rel}（必须经本地 /api/chat）")
    notes.append("C4 前端域名检查完成")


# ---------- C5 数据契约 ----------
def check_data() -> None:
    qa = ROOT / "data" / "qa.json"
    if qa.exists():
        try:
            data = json.loads(qa.read_text(encoding="utf-8"))
            items = data if isinstance(data, list) else data.get("items", [])
        except ValueError as e:
            fail("C5", f"data/qa.json 不是合法 JSON：{e}")
            items = []
        if isinstance(items, list):
            if len(items) < MIN_QA_ITEMS:
                fail("C5", f"知识库只有 {len(items)} 条，少于 {MIN_QA_ITEMS} 条")
            missing = [i.get("id") for i in items if not all(
                i.get(k) for k in ("id", "question", "answer", "source"))]
            if missing:
                fail("C5", f"条目缺必填字段：{missing[:3]}")
            notes.append(f"C5 知识库：{len(items)} 条，字段完整")

    news = ROOT / "data" / "news.json"
    if news.exists():
        try:
            nd = json.loads(news.read_text(encoding="utf-8"))
            if not nd.get("items"):
                fail("C5", "data/news.json 没有 items")
            elif not nd.get("updated_at"):
                fail("C5", "data/news.json 缺 updated_at")
            else:
                notes.append(f"C5 资讯缓存：{len(nd['items'])} 条，有时间戳")
        except ValueError as e:
            fail("C5", f"data/news.json 不是合法 JSON：{e}")


# ---------- C6 依赖 ----------
def check_deps(files: list[str]) -> None:
    for rel in files:
        if rel.endswith("requirements.txt") or rel.endswith("package.json"):
            fail("C6", f"项目约定零第三方依赖，不允许新增 {rel}（须单独提交并说明理由）")
    notes.append("C6 依赖检查完成")


# ---------- C7 体积与 CHANGELOG ----------
def check_size_and_changelog(files: list[str]) -> None:
    for rel in files:
        p = ROOT / rel
        if p.is_file() and p.stat().st_size > MAX_FILE_MB * 1024 * 1024:
            fail("C7", f"{rel} 有 {p.stat().st_size / 1024 / 1024:.1f} MB，超过 {MAX_FILE_MB} MB 上限")
    log = ROOT / "CHANGELOG.md"
    if log.exists():
        head = "\n".join(log.read_text(encoding="utf-8").splitlines()[:40])
        if "## v" not in head:
            fail("C7", "CHANGELOG.md 顶部 40 行内没有版本条目（## vX.Y.Z）")
    notes.append("C7 体积与版本记录检查完成")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--all", action="store_true", help="查全仓库而不是只查暂存区")
    args = ap.parse_args()

    files = all_files() if args.all else staged_files()
    if not args.all and not files:
        print("没有暂存的文件，跳过。")
        return 0

    check_syntax()
    check_secrets(files)
    check_paths(files)
    check_upstream_in_frontend(files)
    check_data()
    check_deps(files)
    check_size_and_changelog(files)

    for n in notes:
        print("  ✅", n)
    if problems:
        print("\n❌ 检查未通过：")
        for p in problems:
            print("   -", p)
        print(f"\n共 {len(problems)} 项问题，提交被拦下。规则见 AGENTS.md。")
        return 1
    print("\n✅ 全部检查通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
