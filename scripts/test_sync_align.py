# -*- coding: utf-8 -*-
"""test_sync_align.py — 验证 sync_local.align_remote() 的三种情况。

只在本机临时目录里建几个 git 仓库，不碰真实仓库和网络：
  1. 远端领先且不冲突 → rebase 后本地提交在远端之上，可以正常 push；
  2. 数据文件冲突（data/news.json 等）→ 取本机（--theirs）并继续；
  3. 代码/文档冲突（README.md）→ 立即 abort，不硬覆盖，返回失败。

用法：python scripts/test_sync_align.py
退出码：0 全过；1 有失败。
"""
from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import sync_local  # noqa: E402

GIT = sync_local.GIT
results: list[tuple[str, bool, str]] = []


def git(cwd: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run([GIT, *args], cwd=cwd, capture_output=True, text=True,
                          encoding="utf-8", errors="replace")


def must(cwd: Path, *args: str) -> str:
    r = git(cwd, *args)
    if r.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} 失败：{r.stderr.strip()[:200]}")
    return (r.stdout or "").strip()


def make_world(base: Path) -> tuple[Path, Path, Path]:
    """建一个 bare 远端 + local + other 两个克隆，初始三个文件。"""
    seed = base / "seed"
    seed.mkdir()
    git(seed, "init", "-b", "main")
    git(seed, "config", "user.email", "t@example.com")
    git(seed, "config", "user.name", "tester")
    (seed / "data").mkdir()
    (seed / "docs").mkdir()
    (seed / "data" / "news.json").write_text('{"v": 1}\n', encoding="utf-8")
    (seed / "docs" / "index.html").write_text("v1\n", encoding="utf-8")
    (seed / "README.md").write_text("v1\n", encoding="utf-8")
    must(seed, "add", "-A")
    must(seed, "commit", "-m", "init")
    remote = base / "remote.git"
    must(base, "clone", "--bare", str(seed), str(remote))
    local = base / "local"
    other = base / "other"
    must(base, "clone", str(remote), str(local))
    must(base, "clone", str(remote), str(other))
    for repo in (local, other):
        git(repo, "config", "user.email", "t@example.com")
        git(repo, "config", "user.name", "tester")
    return remote, local, other


def other_push(other: Path, rel: str, content: str, msg: str) -> None:
    (other / rel).write_text(content, encoding="utf-8")
    must(other, "add", rel)
    must(other, "commit", "-m", msg)
    must(other, "push", "origin", "main")


def local_commit(local: Path, rel: str, content: str, msg: str) -> None:
    (local / rel).write_text(content, encoding="utf-8")
    must(local, "add", rel)
    must(local, "commit", "-m", msg)


def record(name: str, ok: bool, detail: str = "") -> None:
    results.append((name, ok, detail))
    print(("  PASS " if ok else "  FAIL ") + name + (f" — {detail}" if detail else ""))


def run_align(local: Path) -> tuple[bool, str]:
    old = sync_local.ROOT
    sync_local.ROOT = local
    try:
        return sync_local.align_remote()
    finally:
        sync_local.ROOT = old


def scenario_clean(base: Path) -> None:
    remote, local, other = make_world(base)
    other_push(other, "docs/index.html", "<html>remote sync</html>\n", "远端同步提交")
    local_commit(local, "data/news.json", '{"v": 2}\n', "本地同步提交")
    ok, msg = run_align(local)
    push = git(local, "push", "origin", "main")
    anc = git(local, "merge-base", "--is-ancestor", "origin/main", "HEAD")
    content = (local / "data" / "news.json").read_text(encoding="utf-8").strip()
    record("1 远端领先不冲突：rebase 后能 push", ok and push.returncode == 0 and content == '{"v": 2}',
           f"{msg}；push={push.returncode}")


def scenario_data_conflict(base: Path) -> None:
    remote, local, other = make_world(base)
    other_push(other, "data/news.json", '{"v": "remote"}\n', "远端数据")
    local_commit(local, "data/news.json", '{"v": "local"}\n', "本机同步数据")
    ok, msg = run_align(local)
    content = (local / "data" / "news.json").read_text(encoding="utf-8").strip()
    rebasing = (local / ".git" / "rebase-merge").exists() or (local / ".git" / "rebase-apply").exists()
    push = git(local, "push", "origin", "main")
    record("2 数据文件冲突：取本机并继续", ok and content == '{"v": "local"}' and not rebasing and push.returncode == 0,
           f"{msg}；内容={content}；push={push.returncode}")


def scenario_code_conflict(base: Path) -> None:
    remote, local, other = make_world(base)
    other_push(other, "README.md", "remote readme\n", "远端改文档")
    local_commit(local, "README.md", "local readme\n", "本机改文档")
    head_before = must(local, "rev-parse", "HEAD")
    ok, msg = run_align(local)
    head_after = must(local, "rev-parse", "HEAD")
    rebasing = (local / ".git" / "rebase-merge").exists() or (local / ".git" / "rebase-apply").exists()
    content = (local / "README.md").read_text(encoding="utf-8").strip()
    record("3 非数据冲突：立即 abort", (not ok) and head_before == head_after and not rebasing and content == "local readme",
           f"{msg}；HEAD未变={head_before == head_after}")


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="sync-align-"))
    try:
        for name, fn in (("1", scenario_clean), ("2", scenario_data_conflict), ("3", scenario_code_conflict)):
            sub = tmp / name
            sub.mkdir()
            try:
                fn(sub)
            except Exception as e:  # noqa: BLE001
                record(f"场景 {name} 运行异常", False, f"{type(e).__name__}: {e}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    bad = [n for n, ok, _ in results if not ok]
    print(f"\n结果：{len(results) - len(bad)}/{len(results)} 通过")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
