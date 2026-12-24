# -*- coding: utf-8 -*-
"""
sync_local.py — 本机定时同步：抓取 → 重建页面 → 提交推送

为什么需要它：
    源站 nbw.sztu.edu.cn 自 2026-11-17 起对境外出口返回 JS 挑战页，
    GitHub 托管 runner 在境外，每 6 小时的 workflow 抓不到内容、连续失败，
    远端数据因此停更。本机走国内出口能正常抓，所以定时任务搬到本机。

用法：
    python scripts/sync_local.py               # 抓取 + 重建 + 有变化就推送
    python scripts/sync_local.py --dry-run     # 只抓取与重建，不提交
    python scripts/sync_local.py --no-push     # 提交但不推送

退出码：
    0 = 数据是新的，或本来就无需更新（定时任务不应把它当失败）
    1 = 抓取失败且没有缓存可用（这种才值得报警）
"""
from __future__ import annotations

import argparse
import datetime as dt
import io
import json
import glob
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOG_PATH = ROOT / "logs" / "sync.log"
MAX_LOG_LINES = 400

# 子进程统一用 UTF-8 输出：计划任务里的控制台代码页是 GBK，
# 不指定的话父进程按 UTF-8 解码会得到一堆乱码，日志也就没用了。
CHILD_ENV = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}


def find_git() -> str:
    """计划任务的 PATH 里没有 git（本机 git 是 WorkBuddy 自带的便携版）。

    找不到就直接 FileNotFoundError，整个同步静默失败 —— 这个坑踩过一次，所以显式兜底。
    """
    p = shutil.which("git")
    if p:
        return p
    patterns = [
        r"C:\Program Files\Git\cmd\git.exe",
        r"C:\Program Files (x86)\Git\cmd\git.exe",
        str(Path.home() / ".workbuddy" / "binaries" / "PortableGit" / "versions" / "*" / "cmd" / "git.exe"),
        r"D:\workbuddy\versions\*\resources\vendor\PortableGit\mingw64\bin\git.exe",
        r"C:\Users\you\.workbuddy\binaries\PortableGit\versions\*\mingw64\bin\git.exe",
    ]
    for pat in patterns:
        for hit in sorted(glob.glob(pat), reverse=True):
            if Path(hit).exists():
                return hit
    return "git"


GIT = find_git()


def log(msg: str) -> None:
    line = f"[{dt.datetime.now():%Y-%m-%d %H:%M:%S}] {msg}"
    try:
        print(line, flush=True)
    except UnicodeEncodeError:
        print(line.encode("gbk", "replace").decode("gbk"), flush=True)
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    with io.open(LOG_PATH, "a", encoding="utf-8") as f:
        f.write(line + "\n")
    _trim()


def _trim() -> None:
    """日志只留最近若干行，避免几年后变成几 MB。"""
    if not LOG_PATH.exists():
        return
    lines = LOG_PATH.read_text(encoding="utf-8", errors="ignore").splitlines()
    if len(lines) > MAX_LOG_LINES:
        LOG_PATH.write_text("\n".join(lines[-MAX_LOG_LINES:]) + "\n", encoding="utf-8")


def run(cmd: list[str], quiet: bool = False) -> subprocess.CompletedProcess:
    r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", env=CHILD_ENV)
    if not quiet:
        for line in (r.stdout or "").splitlines():
            log("  " + line)
        for line in (r.stderr or "").splitlines():
            log("  ! " + line)
    return r


def data_age_hours() -> float | None:
    p = ROOT / "data" / "news.json"
    if not p.exists():
        return None
    try:
        ts = json.loads(p.read_text(encoding="utf-8")).get("updated_at", "")
        return (dt.datetime.now() - dt.datetime.fromisoformat(ts)).total_seconds() / 3600
    except Exception:  # noqa: BLE001
        return None


DATA_FILES = ("data/news.json", "data/news.js", "docs/index.html")


def align_remote() -> tuple[bool, str]:
    """推送前先对齐远端：fetch → 落后则 rebase origin/main。

    2026-12-14 起 Actions 偶发也提交一次 docs/index.html，本机没 fetch 就 push，
    被 non-fast-forward 顶回（fetch first），下次又从头抓、再被拒。
    这里只允许数据文件冲突并取 --theirs（变基中 theirs 是本机最新抓取结果）；
    遇到代码/文档冲突立即 abort，交人工处理，不硬覆盖。
    """
    r = run([GIT, "fetch", "origin", "main"], quiet=True)
    if r.returncode != 0:
        return False, "fetch 失败：" + (r.stderr or "").strip()[:200]
    r = run([GIT, "rev-list", "--count", "HEAD..origin/main"], quiet=True)
    try:
        behind = int((r.stdout or "0").strip() or 0)
    except ValueError:
        behind = 0
    if behind == 0:
        return True, "远端没有新提交"
    r = run([GIT, "rebase", "origin/main"], quiet=True)
    if r.returncode != 0:
        c = run([GIT, "diff", "--name-only", "--diff-filter=U"], quiet=True)
        conflicted = [l.strip() for l in (c.stdout or "").splitlines() if l.strip()]
        if conflicted and all(f.replace("\\", "/") in DATA_FILES for f in conflicted):
            run([GIT, "checkout", "--theirs", "--", *conflicted], quiet=True)
            run([GIT, "add", "--", *conflicted], quiet=True)
            env = {**CHILD_ENV, "GIT_EDITOR": "true"}
            r2 = subprocess.run([GIT, "rebase", "--continue"], cwd=ROOT,
                                capture_output=True, text=True, encoding="utf-8",
                                errors="replace", env=env)
            if r2.returncode == 0:
                return True, f"已 rebase 远端 {behind} 个提交，数据冲突取本机"
            run([GIT, "rebase", "--abort"], quiet=True)
            return False, "rebase --continue 失败，已 abort：" + (r2.stderr or "").strip()[:160]
        run([GIT, "rebase", "--abort"], quiet=True)
        return False, f"非数据文件冲突，已 abort：{', '.join(conflicted[:5]) or '未知文件'}"
    return True, f"已 rebase 远端 {behind} 个提交"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="不提交、不推送")
    ap.add_argument("--no-push", action="store_true", help="提交但不推送")
    ap.add_argument("--min-age", type=float, default=1.0,
                    help="数据比这个小时数新就跳过抓取（默认 1 小时）")
    ap.add_argument("--force", action="store_true", help="无视新鲜度，强制抓一次")
    args = ap.parse_args()

    log("=" * 52)
    age = data_age_hours()
    log(f"开始同步，当前缓存：{'无' if age is None else f'{age:.1f} 小时前'}")
    if age is not None and age < args.min_age and not args.force:
        log("数据仍新鲜，跳过（要强制抓取加 --force）")
        return 0

    py = sys.executable
    r = run([py, "scripts/fetch_news.py"])
    if r.returncode != 0:
        log("抓取失败且无缓存可用，终止（不提交，避免把空数据推上去）")
        return 1

    # 抓取失败但有缓存时，fetch_news 会返回 0 并打 ::warning::；这种不必重建
    if "::warning::" in (r.stdout or ""):
        log("本次抓取未拿到新数据，沿用缓存；跳过重建与提交")
        return 0

    run([py, "scripts/build_standalone.py"], quiet=True)
    run([py, "scripts/build_standalone.py", "--pages"], quiet=True)
    log("已重建 单机版 与 Pages 版")

    changes = subprocess.run([GIT, "status", "--porcelain", "--",
                              "data/news.json", "data/news.js", "docs/index.html"],
                             cwd=ROOT, capture_output=True, text=True).stdout.strip()
    if not changes:
        log("资讯内容无变化，不需要提交")
        return 0

    if args.dry_run:
        log("dry-run：跳过提交。改动如下：")
        for line in changes.splitlines():
            log("  " + line)
        return 0

    run([GIT, "add", "data/news.json", "data/news.js", "docs/index.html"])
    stamp = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    r = run([GIT, "commit", "-m", f"同步：校园资讯更新 {stamp}"])
    if r.returncode != 0:
        log("提交失败（钩子拦下或无可提交内容）")
        return 1

    if args.no_push:
        log("已提交，按要求未推送")
        return 0

    ok, msg = align_remote()
    log("对齐远端：" + msg)
    if not ok:
        return 1

    r = run([GIT, "push", "origin", "main"], quiet=True)
    if r.returncode != 0:
        log("推送失败：" + (r.stderr or "").strip()[:300])
        return 1
    log("已提交并推送到 origin/main")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:  # noqa: BLE001
        # 计划任务里没有窗口，异常不写进日志就等于没发生
        import traceback
        log("未捕获异常，同步中止：")
        for line in traceback.format_exc().splitlines()[-12:]:
            log("  ! " + line)
        sys.exit(1)
