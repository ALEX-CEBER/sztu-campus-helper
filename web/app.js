/* 校园办事万事屋 —— 前端逻辑（离线优先，AI 增强预留）
   数据优先级：内嵌 window.QA_DATA(由 build_index.py 生成) > fetch ../data/qa.json
   —— 这样双击打开、本地服务器、预览面板三种方式都能用。
*/
const state = { qa: [], query: "" };

async function loadQA() {
  // 1) 优先用内嵌数据（data/qa.js），file:// 直接打开也不怕
  if (window.QA_DATA && window.QA_DATA.length) {
    state.qa = window.QA_DATA;
  } else {
    // 2) 退而求其次：尝试 fetch
    for (const url of ["../data/qa.json", "./data/qa.json"]) {
      try {
        const res = await fetch(url);
        if (res.ok) { state.qa = await res.json(); break; }
      } catch (e) { /* 继续尝试下一个路径 */ }
    }
  }
  if (!state.qa.length) {
    document.getElementById("results").innerHTML =
      '<div class="empty">⚠️ 知识库没加载到。<br>请在项目根目录运行 <code>python scripts/build_index.py</code> 生成 data/qa.js 后刷新。</div>';
    return;
  }
  renderChips();
  renderHot();

  // 顶部一行小字：数据规模与检索方式，让人知道答案是本地算出来的
  const statBox = document.getElementById("stats");
  if (statBox) {
    const cats = new Set(state.qa.map(i => i.category).filter(Boolean));
    const pending = state.qa.filter(i => String(i.answer).includes("[待核实]")).length;
    statBox.textContent = `知识库 ${state.qa.length} 条 · ${cats.size} 个分类 · ${pending} 条待核实 · 检索在本机完成，断网也能问`;
  }
}

// ---------- 渲染 ----------
function esc(s) {
  return String(s).replace(/[&<>]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" }[c]));
}

function cardHTML(item) {
  const mark = item.answer.includes("[待核实]")
    ? ' <span class="warn-tag">⚠ 含待核实内容</span>' : "";
  return `<div class="card">
    <span class="score">相关度 ${item._score}</span>
    <span class="cat">${esc(item.category || "未分类")}</span>${mark}
    <h3>${esc(item.question)}</h3>
    <pre>${esc(item.answer)}</pre>
    <div class="src">📎 来源：${esc(item.source || "—")} · ID:${item.id}</div>
  </div>`;
}

function renderList(items, headerHTML) {
  const box = document.getElementById("results");
  box.innerHTML = (headerHTML || "") +
    (items.length ? items.map(cardHTML).join("") : emptyHTML());
}

function emptyHTML() {
  const hot = state.qa.slice(0, 4).map(i => `<span class="chip" data-q="${esc(i.question)}">${esc(i.question)}</span>`).join(" ");
  return `<div class="empty">
    <p>（；′д｀）ゞ 深小技没查到…换个说法试试？</p>
    <div class="chips" style="justify-content:center;margin-top:10px">${hot}</div>
  </div>`;
}

function renderHot() {
  renderList(state.qa.slice(0, 5).map(i => ({ ...i, _score: "—" })),
    '<div class="card mascot-say"><h3>🌸 深小技悄悄说</h3><pre>下面是同学们最常问的问题～也可以直接在上面搜索框提问，支持整句话哦！</pre></div>');
}

function renderChips() {
  const cats = [...new Set(state.qa.map(i => i.category).filter(Boolean))];
  const box = document.getElementById("chips");
  box.innerHTML = '<span class="chip static">分类：</span>' +
    cats.map(c => `<span class="chip" data-cat="${esc(c)}">${esc(c)}</span>`).join("");
}

// ---------- 事件（事件委托：分类、热门问题都能点） ----------
document.addEventListener("click", e => {
  const el = e.target.closest(".chip");
  if (!el) return;
  if (el.dataset.q) {
    document.getElementById("q").value = el.dataset.q;
    return doSearch();
  }
  const cat = el.dataset.cat;
  if (!cat) return;
  renderList(state.qa.filter(i => i.category === cat).map(i => ({ ...i, _score: "—" })),
    `<div class="card mascot-say"><h3>📂 分类：${esc(cat)}</h3></div>`);
});

document.getElementById("ask").addEventListener("click", doSearch);
document.getElementById("q").addEventListener("keydown", e => {
  if (e.key === "Enter") doSearch();
});

function doSearch() {
  const query = document.getElementById("q").value.trim();
  if (!query) return renderHot();
  if (AI.on) return AI.ask(query);
  const hits = searchAll(state.qa, query);   // 来自 web/search-core.js
  renderList(hits, `<div class="card mascot-say"><h3>🔍 关于「${esc(query)}」找到 ${hits.length} 条</h3>
    <pre>${hits.length ? "" : "提示：知识库目前主要覆盖教务/宿舍/图书馆/校园卡/奖助/新生六类。"}</pre></div>`);
}

// ---------- AI 增强占位（第 5 周报告接入） ----------
// 校内模型接口仅上课当天晚上开放：这里留好"检索失败 → 调用 LLM 总结知识库片段"的钩子。
async function aiFallback(query, contextItems) {
  // TODO: fetch(校内模型接口, { method:"POST", body: JSON.stringify({ prompt: buildPrompt(query, contextItems) }) })
  // Prompt 模板：你是深圳技术大学校园助手"深小技"，仅依据以下资料回答；资料没有的内容请说明去哪里核实：
  // + contextItems.map(i => i.question + "\n" + i.answer).join("\n---\n")
  console.log("AI 兜底预留，检索上下文：", contextItems.length, "条");
  return null;
}

loadQA();

// ============================================================
// AI 智能体：开关 / 配置 / 对话
//   约束：Key 只存本机 localStorage，请求走本地 /api/chat，由服务端白名单校验后再转发。
//   没有 Key 时开关会退回本地检索，不会打扰用户。
// ============================================================
const AI = {
  on: false,
  history: [],           // {role, content}，只保留最近 8 条
  cfg: { provider: "deepseek", model: "deepseek-chat", apiKey: "" },
  catalog: null,
  KEY: "sztu.ai.cfg.v1",
  ON_KEY: "sztu.ai.on.v1",

  // ---------- 配置存取 ----------
  load() {
    try {
      const raw = localStorage.getItem(this.KEY);
      if (raw) this.cfg = Object.assign(this.cfg, JSON.parse(raw));
      this.on = localStorage.getItem(this.ON_KEY) === "1";
    } catch (e) { /* 隐私模式 / 存储被禁，忽略即可 */ }
    this.paintToggle();
  },

  save() {
    try {
      localStorage.setItem(this.KEY, JSON.stringify(this.cfg));
      localStorage.setItem(this.ON_KEY, this.on ? "1" : "0");
    } catch (e) { /* 同上 */ }
  },

  hasKey() {
    return !!(this.cfg.apiKey && this.cfg.apiKey.trim());
  },

  // ---------- 开关 ----------
  paintToggle() {
    const btn = document.getElementById("aiToggle");
    if (!btn) return;
    btn.setAttribute("aria-pressed", this.on ? "true" : "false");
    btn.querySelector(".ai-text").textContent = this.on ? "AI 已开" : "AI 智能体";
    btn.title = this.on
      ? "当前由大模型作答，点一下切回本地检索"
      : "开启后由大模型结合知识库作答（需先在深小技悬停栏配置 Key）";
  },

  toggle() {
    if (!this.on && !this.hasKey()) {
      // 门禁：没配 Key 不让开，直接带用户去配置
      const btn = document.getElementById("aiToggle");
      btn.classList.add("off-warn");
      setTimeout(() => btn.classList.remove("off-warn"), 450);
      this.openModal("先填一个 API Key，才能让智能体接管回答。");
      return;
    }
    this.on = !this.on;
    this.save();
    this.paintToggle();
    if (!this.on) this.history = [];
    renderHot();
  },

  // ---------- 弹窗 ----------
  async openModal(note) {
    const modal = document.getElementById("aiModal");
    modal.hidden = false;
    document.getElementById("aiStatus").textContent = note || "";
    document.getElementById("aiStatus").className = "ai-status";
    document.getElementById("aiKey").value = this.cfg.apiKey || "";
    await this.ensureCatalog();
    this.paintProviders();
    this.paintModels();
  },

  closeModal() {
    document.getElementById("aiModal").hidden = true;
  },

  async ensureCatalog() {
    if (this.catalog) return;
    try {
      const res = await fetch("/api/chat/models");
      const data = await res.json();
      if (data && data.ok && data.providers) this.catalog = data.providers;
    } catch (e) { /* 服务没起：用兜底清单，提交时仍会被服务端白名单拦 */ }
    if (!this.catalog) {
      this.catalog = [
        { id: "deepseek", label: "DeepSeek", models: [
          { id: "deepseek-chat", label: "DeepSeek Chat（通用对话）" },
          { id: "deepseek-reasoner", label: "DeepSeek Reasoner（推理增强）" }] },
        { id: "kimi", label: "Kimi（月之暗面）", models: [
          { id: "kimi-latest", label: "Kimi Latest（自动最新版）" },
          { id: "moonshot-v1-8k", label: "Moonshot v1 8K（短问答，便宜）" },
          { id: "moonshot-v1-32k", label: "Moonshot v1 32K（较长上下文）" },
          { id: "moonshot-v1-128k", label: "Moonshot v1 128K（长文档）" }] },
      ];
    }
  },

  paintProviders() {
    document.querySelectorAll("#aiProviders .ai-seg-btn").forEach(b => {
      b.classList.toggle("active", b.dataset.provider === this.cfg.provider);
    });
  },

  paintModels() {
    const sel = document.getElementById("aiModel");
    const p = (this.catalog || []).find(x => x.id === this.cfg.provider);
    const models = p ? p.models : [];
    sel.innerHTML = models.map(m => `<option value="${esc(m.id)}">${esc(m.label)}</option>`).join("");
    if (models.some(m => m.id === this.cfg.model)) sel.value = this.cfg.model;
    else if (models.length) { this.cfg.model = models[0].id; sel.value = models[0].id; }
  },

  // ---------- 请求 ----------
  async post(messages) {
    const started = Date.now();
    const res = await fetch("/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        provider: this.cfg.provider,
        model: this.cfg.model,
        api_key: this.cfg.apiKey,
        messages,
      }),
    });
    let data = {};
    try { data = await res.json(); } catch (e) { /* 非 JSON：下面按状态码处理 */ }
    if (!res.ok || !data.ok) {
      const err = (data && data.error) || { code: "HTTP_" + res.status, message: "请求失败" };
      err.status = res.status;
      err.elapsed = Date.now() - started;
      throw err;
    }
    data.elapsed_ms = data.elapsed_ms || Date.now() - started;
    return data;
  },

  async ask(query) {
    const box = document.getElementById("results");
    box.innerHTML = `<div class="card ai-card">
      <div class="ai-meta"><span class="ai-badge">AI 智能体</span>
        <span class="ai-model-tag">${esc(this.cfg.provider)} · ${esc(this.cfg.model)}</span></div>
      <div class="ai-body"><span class="ai-thinking"><i></i><i></i><i></i></span> 正在看知识库并组织回答…</div>
    </div>`;

    const messages = this.history.slice(-8).concat([{ role: "user", content: query }]);
    try {
      const data = await this.post(messages);
      this.history = messages.concat([{ role: "assistant", content: data.answer }]).slice(-8);
      this.renderAnswer(query, data);
    } catch (err) {
      this.renderError(query, err);
    }
  },

  renderAnswer(query, data) {
    const srcs = (data.sources || []).map(s => s.type === "news"
      ? `<a href="${esc(s.id)}" target="_blank" rel="noopener">📰 ${esc(s.title)}　${esc(s.source)}</a>`
      : `<span>📎 ${esc(s.title)}　${esc(s.source)}　ID:${esc(s.id)}</span>`).join("");
    document.getElementById("results").innerHTML = `
      <div class="card ai-card">
        <div class="ai-meta">
          <span class="ai-badge">AI 智能体</span>
          <span class="ai-model-tag">${esc(data.provider)} · ${esc(data.model)} · ${data.elapsed_ms} ms</span>
        </div>
        <h3>💬 ${esc(query)}</h3>
        <div class="ai-body">${esc(data.answer)}</div>
        ${srcs ? `<div class="ai-src-title">参考片段（模型只能看这些）</div><div class="ai-src">${srcs}</div>` : ""}
      </div>`;
  },

  renderError(query, err) {
    const tips = {
      MISSING_KEY: "还没填 API Key。点看板娘旁边那个 ⚙ 配一下。",
      INVALID_KEY_FORMAT: "Key 的形状不对，应该以 sk- 开头，且没有空格。",
      INVALID_KEY: "Key 被服务商拒绝了：无效或已过期。",
      NO_BALANCE: "这个 Key 所属账户余额不足。",
      MODEL_NOT_ALLOWED: "这个模型不在白名单里，换一个试试。",
      PROVIDER_NOT_ALLOWED: "只支持 DeepSeek 与 Kimi 两家。",
      RATE_LIMITED: "问得有点快，等一分钟再来。",
      UPSTREAM_RATE_LIMIT: "服务商限流了，缓一下再问。",
      UPSTREAM_TIMEOUT: "服务商 45 秒没回，换个模型或稍后再试。",
      UPSTREAM_UNREACHABLE: "连不上服务商，检查一下网络。",
    };
    const msg = tips[err.code] || err.message || "智能体暂时不可用";
    document.getElementById("results").innerHTML = `
      <div class="card ai-card">
        <div class="ai-meta"><span class="ai-badge">AI 智能体</span>
          <span class="ai-model-tag">${esc(this.cfg.provider)} · ${esc(this.cfg.model)}</span></div>
        <h3>💬 ${esc(query)}</h3>
        <div class="ai-body">⚠️ ${esc(msg)}<br><span style="color:#8ea3cc;font-size:12.5px">错误码 ${esc(err.code || "—")}${err.status ? " · HTTP " + err.status : ""}　本地检索仍然可用，关掉 AI 开关即可。</span></div>
      </div>`;
  },

  // ---------- 测试连接 ----------
  async test() {
    const st = document.getElementById("aiStatus");
    this.readForm();
    if (!this.hasKey()) { st.className = "ai-status err"; st.textContent = "先填 API Key。"; return; }
    st.className = "ai-status"; st.textContent = "正在测试…";
    try {
      const data = await this.post([{ role: "user", content: "你好，用一句话说明你是谁。" }]);
      st.className = "ai-status ok";
      st.textContent = `连接成功：${data.model} 返回 ${String(data.answer).slice(0, 40)}…`;
    } catch (err) {
      st.className = "ai-status err";
      st.textContent = `失败：${err.message}（${err.code}）`;
    }
  },

  readForm() {
    const active = document.querySelector("#aiProviders .ai-seg-btn.active");
    if (active) this.cfg.provider = active.dataset.provider;
    const sel = document.getElementById("aiModel");
    if (sel.value) this.cfg.model = sel.value;
    this.cfg.apiKey = document.getElementById("aiKey").value.trim();
  },

  clear() {
    this.cfg.apiKey = "";
    document.getElementById("aiKey").value = "";
    this.save();
    const st = document.getElementById("aiStatus");
    st.className = "ai-status"; st.textContent = "已清除本机保存的 Key。";
    if (this.on) { this.on = false; this.paintToggle(); this.save(); }
  },
};

// ---------- 绑定 ----------
(function bindAI() {
  const toggle = document.getElementById("aiToggle");
  if (!toggle) return;
  AI.load();

  toggle.addEventListener("click", () => AI.toggle());

  const settingsBtn = document.getElementById("aiSettingsBtn");
  if (settingsBtn) settingsBtn.addEventListener("click", () => AI.openModal());
  document.getElementById("aiClose").addEventListener("click", () => AI.closeModal());
  document.getElementById("aiModal").addEventListener("click", e => {
    if (e.target.dataset.close) AI.closeModal();
  });
  document.addEventListener("keydown", e => {
    if (e.key === "Escape" && !document.getElementById("aiModal").hidden) AI.closeModal();
  });

  document.querySelectorAll("#aiProviders .ai-seg-btn").forEach(btn => {
    btn.addEventListener("click", () => {
      AI.cfg.provider = btn.dataset.provider;
      AI.paintProviders();
      AI.paintModels();
    });
  });

  document.getElementById("aiEye").addEventListener("click", () => {
    const inp = document.getElementById("aiKey");
    inp.type = inp.type === "password" ? "text" : "password";
  });

  document.getElementById("aiSave").addEventListener("click", async () => {
    AI.readForm();
    AI.save();
    const st = document.getElementById("aiStatus");
    st.className = "ai-status ok";
    st.textContent = "已保存到这台电脑的浏览器。";
    setTimeout(() => AI.closeModal(), 600);
  });

  document.getElementById("aiTest").addEventListener("click", () => AI.test());
  document.getElementById("aiClear").addEventListener("click", () => AI.clear());
})();
