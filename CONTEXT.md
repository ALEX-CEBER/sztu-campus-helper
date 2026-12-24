# CONTEXT.md — 项目上下文（新对话里只读这一份就能接上）

更新日期：2026-12-24（版本 v0.5.4）

本文件只记"现在是什么样、什么不能碰"；细节以 `docs/api.md`、`AGENTS.md`、`CHANGELOG.md` 为准。

## 目标

- 一句话：深圳技术大学校园办事问答网页「SZTU 校园办事万事屋」——把教务、宿舍、图书馆、校园卡、奖助、新生六大类办事流程整理成"提问 → 秒回答案"的页面，配看板娘「深小技」；校园资讯实时同步；可选 AI 智能体用自备 Key 兜底。
- 本期交付：本地可跑的网页应用（`server.py`：静态页 + `GET /api/news` + `POST /api/chat`）、单机版 HTML（`dist/`，2.3 MB）、源码仓库（tag 版本），以及 7 次小报告 + 期末大报告。交付形态是网页，不是小程序。
- 主要使用者：在校学生（大一新生为主），其次是转发校园通知的辅导员/老师。

## 现状（截至 2026-12-24，v0.5.4）

- **v0.1.x 问答**：`data/knowledge/*.md` 六类 31 条知识库 → `scripts/build_index.py` 生成 `data/qa.json` / `qa.js`；前端 `web/search-core.js` 中文 2/3-gram + 同义词 + 三级权重，`node scripts/test_search.js` 命中 20/20；`scripts/build_standalone.py` 生成单文件离线版。
- **v0.3.0–v0.4.0 校园资讯**：抓 `nbw.sztu.edu.cn`，`GET /api/news?max&force`（60 秒缓存；字段校验；无缓存抓不到返回 502 `CRAWL_FAILED`；页面三态徽标 实时/缓存兜底/离线快照）。约定见 `docs/api.md`。
- **v0.5.0 AI 智能体**：搜索栏开关 + 看板娘悬停栏「⚙ 智能体」配置入口；只支持 DeepSeek（2 个模型）与 Kimi（4 个模型）；只填 API Key（存浏览器 `localStorage` 的 `sztu.ai.cfg.v1`）；`POST /api/chat` 由服务端转发，Key 不落盘不写日志；五道门禁（白名单、64KB 请求体、12 条/2000 字、每 IP 每分钟 20 次、45 秒超时）；检索注入前 3 条知识库 + 2 条资讯。
- **v0.5.1 规则与门禁**：`AGENTS.md` 五类条款 + `scripts/check_gate.py`（C1~C7）+ `.githooks/pre-commit` + `scripts/gate.py`（一条命令全跑，当前 3 项全绿）。
- **v0.5.2 抓取修复**：源站对境外出口返回 JS 挑战页 → `news_source.looks_blocked()/BlockedError`；`fetch_news.py` 无新数据但有缓存时沿用旧数据并 `::warning::`、`--strict` 保留原退出码；本机计划任务 `SZTU-News-Sync` 每 3 小时跑 `scripts/sync_local.py`（日志 `logs/sync.log`），GitHub Actions 降级为兜底。
- **v0.5.3–v0.5.4 同步推送对齐**：`sync_local.align_remote()` 推送前 fetch，落后则 `rebase origin/main`，仅数据文件冲突取 `--theirs`，非数据冲突 abort；`scripts/test_sync_align.py` 3/3。v0.5.3 当时只在说明里写了这个修复而漏改文件，v0.5.4 已补上。
- **工具与测试（v0.5.4）**：`config/tools.json` 登记工具边界；`scripts/agent_tools.py` 提供 `search_kb` / `get_news` / `read_doc`，每次调用写 `logs/tool_calls.jsonl`；`scripts/smoke_test.py`（主路径 + 失败路径 9 条）、`scripts/test_contract.py`（按 `docs/api.md` 与 `config/tools.json` 核对 19 条）。
- **仓库与发布**：github.com/ALEX-CEBER/sztu-campus-helper，`main` + tag `v0.5.4`；GitHub Pages 用 `docs/index.html` 单文件快照（静态页没有本地接口，只能显示离线快照）。

## 已知未完成 / 风险（不要当成已经做完）

- **交付硬指标未过**：源码包（`git archive HEAD`）约 18 MB，超过课程 10 MB 上限，其中 `assets/mascot_3d.glb` 占 16 MB；压缩前不能算"只剩验证与收尾"。
- **未收录边界仍偏松**：`web/search-core.js` 的 `MIN_SCORE=1.5` 会放行弱相关；`node scripts/probe_unknown.js` 14 题只有 10 题符合（游泳馆、快递驿站、考研自习室误答）。`agent_tools.py` 里的 `search_kb` 用独立阈值 2.5 判定未收录，**不代表整站检索已修好**。
- **AI 成功对话路径没验过**：手头没有真实 API Key，只验证了模型列表与拦截/错误码；上游成功返回的 `answer/sources/usage` 是照 `docs/api.md` 契约写的，未实测。
- **3D 模型 16 MB**：`assets/mascot_3d.glb` 超过源码包 10 MB 上限，尚未减面或压缩；单机版不内嵌它（失败回退立绘）。
- **报告与演示**：第 5、第 1 次报告为补交；720p 演示视频未录。
- **知识库准确性**：31 条中多处标 `[待核实]`，需人工对照学校官网核实。

## 约定（改代码 / 提交前必须守）

- 规则在 `AGENTS.md`；提交前跑 `python scripts/gate.py`；钩子 `git config core.hooksPath .githooks`；一次提交只做一件事。
- 允许改：`web/`、`scripts/`、`data/knowledge/*.md`、`config/`、`docs/`、`reports/`、`tests/fixtures/`。`data/qa.json`、`data/qa.js` 只能由 `build_index.py` 生成；`dist/` 只能由 `build_standalone.py` 生成。
- 零第三方依赖：后端只用 Python 标准库，前端不引 npm 包（Three.js 走 CDN importmap，失败回退立绘）；不新增 `requirements.txt` / `package.json`。
- 密钥：仓库任何文件不得出现真实 API Key（示例统一 `sk-***`）；前端不得直连 `api.deepseek.com` / `api.moonshot.cn`；Key 只在请求体里过、不落盘、不进日志与错误信息。
- 接口字段与错误码以 `docs/api.md` 为准（改字段时 `server.py`、`web/news.js`、`docs/api.md` 三处一起改）。
- 工具边界以 `config/tools.json` 为准：只放行 `search_kb` / `get_news` / `read_doc`；拒绝读 `.env`/密钥/项目外路径、代写作业或索要考试答案、参数越界、未登记工具；每次调用写 `logs/tool_calls.jsonl`。
- 每次版本改动：`CHANGELOG.md` 顶部加 `## vX.Y.Z` 条目 → `gate.py` 全绿 → `git tag -a vX.Y.Z` → `git push`。
- 运行：双击 `start.bat` 或 `python server.py --port 8000` → http://localhost:8000/ ；停止：关黑窗口或 Ctrl+C。
- 验证命令：`python scripts/gate.py`、`python scripts/smoke_test.py`、`python scripts/test_contract.py`、`python scripts/test_sync_align.py`、`node scripts/test_search.js`、`node scripts/probe_unknown.js`。

## 不做

- 不做账号/登录/后台/数据库；不做在线办理、提交工单或真实缴费；不做微信小程序（课内只交网页 + 源码 zip）。
- 不接入来源不明的远程服务；不接白名单外的模型；不提供作业答案、代写或考试题预测。
- 不假装实时：源站被拦或抓取失败时只展示缓存并标 `stale` / 「缓存兜底」，页面明说原因。
- 不做需要额外算力或付费资源的强制依赖：本地检索与单机版必须无网可用。
