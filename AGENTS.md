# AGENTS.md — 项目规则（人和 AI 助手都读这一份）

## 项目一句话
「SZTU 校园办事万事屋」：校园办事流程问答网页（离线检索优先 + 自备密钥的 AI 智能体兜底），二次元看板娘风格。

> 这份文件是 harness 的**规则部分**。每条"必须/禁止"后面标了由哪项检查把关；
> 没有检查的会写"靠自觉"。规则要改，改这一份，同时改 `scripts/check_gate.py` 里对应的检查项。

## 一、允许改动的范围
**允许**：`web/`（页面、样式、脚本）、`scripts/`（构建与检查脚本）、`data/knowledge/*.md`（知识库源文件）、
`config/`（抓取参数）、`docs/`、`reports/`、`tests/fixtures/`。
**一次提交只做一件事**：改功能就别混着重排格式，混在一起时复盘说不清哪行引起的偏差。
→ 把关：`C3` 检查提交里是否出现禁止路径。

## 二、禁止改动的地方
1. `data/qa.json`、`data/qa.js` 是构建产物，**只能**由 `python scripts/build_index.py` 生成，禁止手改。
   → 把关：`C3`，若提交里改了 qa.json 却没有任何 `data/knowledge/*.md` 变化，直接拦。
2. `dist/` 下的单机版是打包产物，禁止手改，改完源码重新跑 `scripts/build_standalone.py`。
   → 把关：`C3`。
3. `scripts/check_gate.py`、`scripts/gate.py`、`.githooks/` 不得为了让某次提交通过而放宽或删检查项；
   确实是门禁本身写错的，单独一个提交，提交信息里写清理由。→ 把关：靠自觉 + 复盘时回看 diff。

## 三、密钥与依赖禁令
1. 任何文件（含文档、截图说明、测试夹具）不得出现真实 API Key；示例一律写成 `sk-***`。
   → 把关：`C2` 正则扫描，命中即拦。
2. API Key 只能在请求体里过一遍：不写日志、不落盘、不进错误信息。
   → 把关：`C2`（扫 `api_key=` 字面量赋值）+ 代码评审。
3. 前端**不得**直连模型厂商域名（`api.deepseek.com` / `api.moonshot.cn`），必须经本地 `/api/chat` 转发。
   → 把关：`C4` 扫 `web/` 目录。
4. 不新增第三方依赖：后端只用 Python 标准库，前端不引 npm 包（Three.js 走 CDN importmap 例外，且必须可回退）。
   → 把关：`C6`，出现 `requirements.txt` / `package.json` 即拦。

## 四、一次改动怎样算完成
1. `python scripts/gate.py` 全绿（语法 + 密钥 + 数据契约 + 检索自测）。
2. `CHANGELOG.md` 顶部追加一条（变更 / 验收方式 / commit）。
3. `git tag -a vX.Y.Z`，`git push`。
→ 把关：`C7` 检查 CHANGELOG 顶部有 `## v` 条目；钩子本身跑 `gate.py`。

## 五、钩子怎么装
```bash
git config core.hooksPath .githooks   # 一次即可，之后每次 commit 自动跑
```
钩子脚本：`.githooks/pre-commit`，内部调用 `scripts/check_gate.py`（只看暂存区），
不合规时非 0 退出并打印原因，提交直接失败。完整门禁手动跑：`python scripts/gate.py`。

## 六、常用命令
- 本地预览：`python server.py --port 8000` → http://localhost:8000/
- 重建索引：`python scripts/build_index.py`
- 质量门禁：`python scripts/gate.py`
- 单机版：`python scripts/build_standalone.py`

## 七、里程碑
W1-2 仓库+首次运行 → W3 数据扩充 → W4 前端美化 → W5 检索优化 → W6 测试部署 → W7 交付
详见 `docs/报告规划.md`。
