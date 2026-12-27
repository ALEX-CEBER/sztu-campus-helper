# SZTU 校园办事万事屋 · 二次元问答台

AI 氛围编程（Vibe Coding）公选课学期课题 · **校园办事问答（含助手）**

[![GitHub](https://img.shields.io/badge/GitHub-ALEX--CEBER%2Fsztu--campus--helper-181717?logo=github)](https://github.com/ALEX-CEBER/sztu-campus-helper)

把学校散落在各官网/通知里的办事流程（教务、宿舍、图书馆、校园卡、奖助、新生问题）
整理成一个可以**提问 → 秒回答案**的网页问答台，配有二次元看板娘"深小技"。

## ✨ 特性（当前迭代）
- **办事问答**：31 条知识库 + 中文 n-gram 检索（命中率 20/20），离线优先、不依赖大模型
- **校园资讯**：自动同步 [校园通](https://nbw.sztu.edu.cn/) 最新通知与新闻（标题/时间/分类/摘要/原文链接）
- 数据与程序分离：知识库是 `data/knowledge/*.md`，构建脚本生成 `data/qa.json`
- 二次元元素：看板娘立绘 + 分类气泡 + 拟人化文案
  （3D 看板娘模型 `assets/mascot_3d.glb` 约 16 MB，为控制仓库/源码包体积不入库；缺失时页面自动回退静态立绘）
- AI 增强预留：校内模型接口（仅上课当晚开放）作为检索零命中时的兜底

## 📰 校园资讯模块
| 项 | 说明 |
|---|---|
| 数据获取 | 解析校园通列表页 HTML（博达 CMS 服务端直出），由本地服务抓取后经 `/api/news` 返回 |
| 实时刷新 | 页面每次打开、切到资讯页、点刷新、从别的窗口切回来，都会重新请求一次；服务端缓存 60 秒 |
| 接口 | `GET /api/news?max=30&force=0`，约定见 [docs/api.md](docs/api.md) |
| 抓取脚本 | `python scripts/fetch_news.py`（重试/限频/字段校验/缓存兜底） |
| 配置 | `config/news.json`（源地址、条数、超时、重试、间隔、摘要长度） |
| 定时同步 | **主力：本机计划任务 `SZTU-News-Sync` 每 3 小时**（`scripts/sync_local.py`）；兜底：GitHub Actions 每 6 小时（见下方说明） |
| 失败兜底 | 识别挑战页 → 沿用 `data/news-cache.json`（标 stale）→ 页面显示「缓存兜底」，不假装实时 |
| 详见 | [docs/校园资讯模块说明.md](docs/校园资讯模块说明.md) |

> **为什么定时同步搬到本机**：校园通知网自 2026-11 起对境外出口返回 JS 挑战页
> （只有几百字节的 `Loading...`），GitHub 托管 runner 在境外，抓不到列表页，
> 每 6 小时红一次、数据停更。本机走国内出口能正常抓，所以主力改成 Windows 计划任务
> （`scripts/sync_local.py`，每 3 小时，日志在 `logs/sync.log`），Actions 只做兜底：
> 抓不到时打 warning，不再刷红叉。手动补一次：双击 `同步校园资讯.bat`。
> 注册/重装计划任务：
>
> ```powershell
> $a = New-ScheduledTaskAction -Execute "C:\Users\you\AppData\Local\Python\pythoncore-3.14-64\python.exe" `
>       -Argument "scripts\sync_local.py" -WorkingDirectory "<项目绝对路径>"
> $t = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(2) -RepetitionInterval (New-TimeSpan -Hours 3)
> Register-ScheduledTask -TaskName "SZTU-News-Sync" -Action $a -Trigger $t -Force
> ```

## 🚀 怎么打开（任选）

**① 想看到实时资讯：双击 `start.bat`**
会启动本地服务（`server.py`）并自动打开 `http://localhost:8000/`。
页面和接口同源，所以资讯能真的抓官网；关掉黑窗口即停止。

**② 只想看界面/断网演示：双击 `dist/SZTU校园办事万事屋.html`**
单文件版——CSS/JS/知识库/资讯快照/看板娘全内嵌，约 2.1MB，不需要服务器。
此时没有 `/api/news`，页面会显示「离线快照」并提示用 `start.bat` 开实时。

> 改了知识库或前端后：`python scripts/build_index.py`（改了知识库才需要）+ `python scripts/build_standalone.py`

## 🛡 质量门禁与提交钩子

项目把「哪些能改、怎么算改完」写成了可执行的检查，规则在 `AGENTS.md`，检查在 `scripts/`。
所有检查都由一条命令串起来跑：

```bash
python scripts/gate.py          # 规则检查 + 检索自测 + 接口契约自测，任一项失败即非 0 退出
```

提交前钩子（一次装好，之后每次 commit 自动跑）：

```bash
git config core.hooksPath .githooks
```

钩子执行 `scripts/check_gate.py`（只看暂存区），发现违规会非 0 退出并打印具体文件与行号，
提交直接失败。单独查整仓：`python scripts/check_gate.py --all`。

检查项：C1 语法（py_compile / node --check）、C2 密钥扫描、C3 禁止路径（qa.json/dist 等产物）、
C4 前端不得直连模型厂商、C5 数据契约（知识库条数与必填字段）、C6 零第三方依赖、C7 单文件体积与 CHANGELOG。

## 🛠 常用命令
```bash
python server.py                      # 起本地服务（页面 + /api/news）
python server.py --port 8100 --open   # 换端口并自动开浏览器
python scripts/fetch_news.py          # 命令行抓一次资讯，写入 data/news.json
python scripts/validate_news.py data/news.json   # 按字段规则复核数据
python scripts/build_index.py         # 知识库 Markdown → qa.json / qa.js
```

## 📁 目录结构
```
├── server.py             本地服务：静态页 + /api/news 实时资讯接口
├── data/knowledge/       知识库 Markdown（答案在这里改）
├── data/news.json        最近一次抓取的资讯（接口与命令行共用）
├── data/qa.json          构建产物（勿手改）
├── scripts/news_source.py 抓取、解析、字段校验（命令行与接口共用）
├── scripts/              构建与校验脚本
├── web/                  前端页面（index/app/news/style/search-core）
├── tests/fixtures/       校验样例（含故意写错的条目）
├── assets/               看板娘等素材
├── docs/api.md           资讯接口约定
├── docs/                 其他文档（Git 教程、模块说明、报告规划）
├── reports/              每周报告与截图
└── start.bat             一键启动本地服务
```

## ⚠️ 数据声明
知识库条目为通用流程整理稿，标注 `[待核实]` 的内容以学校官方通知为准；
上线前需逐条核实并替换来源。

## 👤 作者
- 作者：董子晔
- GitHub：[ALEX-CEBER](https://github.com/ALEX-CEBER)
- 深圳技术大学 · 工程物理学院 · 光电信息科学与工程（大一）
- 课程：AI 氛围编程（Vibe Coding）公选课 · 2026 秋
- 仓库：https://github.com/ALEX-CEBER/sztu-campus-helper
- 线上预览（GitHub Pages）：https://alex-ceber.github.io/sztu-campus-helper/
> 项目规则见 `AGENTS.md`，版本记录见 `CHANGELOG.md`。
