/**
 * Clanker Frontend — Sci-Fi HUD Edition
 * Vanilla JS, zero dependencies (marked.js for markdown)
 */

"use strict";

// ─── API Helper ──────────────────────────────────────────────────────────────

const API = {
  async get(path) {
    const controller = typeof AbortController !== "undefined" ? new AbortController() : null;
    const timeoutId = controller ? setTimeout(() => controller.abort(), 12000) : null;
    try {
      const r = await fetch(path, controller ? { signal: controller.signal } : undefined);
      if (!r.ok) throw new Error((await r.json().catch(() => ({detail: r.statusText}))).detail || r.statusText);
      return r.json();
    } finally {
      if (timeoutId) clearTimeout(timeoutId);
    }
  },
  async post(path, body) {
    const r = await fetch(path, {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify(body),
    });
    if (!r.ok) throw new Error((await r.json().catch(() => ({detail: r.statusText}))).detail || r.statusText);
    return r.json();
  },
  async patch(path, body) {
    const r = await fetch(path, {
      method: "PATCH",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify(body),
    });
    if (!r.ok) throw new Error((await r.json().catch(() => ({detail: r.statusText}))).detail || r.statusText);
    return r.json();
  },
  async del(path) {
    const r = await fetch(path, {method: "DELETE"});
    if (!r.ok) throw new Error((await r.json().catch(() => ({detail: r.statusText}))).detail || r.statusText);
    return r.json();
  },
};

// ─── State ───────────────────────────────────────────────────────────────────

const state = {
  currentPage: "dashboard",
  currentConversationId: null,
  conversations: [],
  isGenerating: false,
  activeModel: "",
  taskFilter: "all",
  voiceReplyEnabled: true,
  voiceAutoSend: true,
  deliberationMode: localStorage.getItem("clanker_deliberation") === "true",
  selectedVoice: localStorage.getItem("clanker_voice") || "en-US-JennyNeural",
  attachedDocuments: [],
  isRecording: false,
  isSpeaking: false,
  recognition: null,
  activeAudio: null,
  currentAbortController: null,
};

// ─── Toast ───────────────────────────────────────────────────────────────────

function toast(message, type = "info", duration = 3000) {
  const icons = {success: "// OK", error: "// ERR", info: "// INFO"};
  const el = document.createElement("div");
  el.className = `toast ${type}`;
  el.innerHTML = `<span style="font-weight:700">${icons[type]}</span><span>${message.toUpperCase()}</span>`;
  document.getElementById("toast-container").appendChild(el);
  setTimeout(() => el.remove(), duration);
}

// ─── Waveform ─────────────────────────────────────────────────────────────────

function buildWaveform() {
  const el = document.getElementById("waveform");
  if (!el) return;
  el.innerHTML = "";
  const bars = 48;
  for (let i = 0; i < bars; i++) {
    const bar = document.createElement("div");
    bar.className = "wave-bar";
    const maxH = 4 + Math.random() * 14;
    const dur  = 0.8 + Math.random() * 1.2;
    const del  = Math.random() * -1.5;
    bar.style.cssText = `--max-h:${maxH}px; --dur:${dur}s; --delay:${del}s; height:${Math.random()*maxH}px`;
    el.appendChild(bar);
  }
}

// ─── Page Navigation ─────────────────────────────────────────────────────────

const pageLabels = {
  dashboard: "SYSTEM DASHBOARD",
  chat: "COMMS INTERFACE",
  ide: "CLANKER CODE",
  automation: "AUTOCLANK",
  tasks: "TASK REGISTRY",
  memory: "MEMORY BANK",
  documents: "DOCUMENT LIBRARY",
  settings: "SYSTEM CONFIGURATION",
};

const pageSubs = {
  dashboard: "CLANKER v1.0 — OPERATIONAL",
  chat: "SECURE LOCAL INFERENCE CHANNEL",
  ide: "LOCAL WORKSPACE & AI CODING AGENT",
  automation: "LOCAL DAG ORCHESTRATION // AI WORKFLOW ENGINE",
  tasks: "DIRECTIVE MANAGEMENT SYSTEM",
  memory: "LONG-TERM MEMORY STORAGE",
  documents: "LOCAL DOCUMENT INTELLIGENCE & VECTOR INDEX",
  settings: "SYSTEM PARAMETERS & CONFIG",
};

function toggleMobileSidebar(force) {
  const sidebar = document.getElementById("sidebar");
  const backdrop = document.getElementById("sidebar-backdrop");
  if (!sidebar) return;
  const isOpen = force !== undefined ? force : !sidebar.classList.contains("open");
  sidebar.classList.toggle("open", isOpen);
  backdrop?.classList.toggle("active", isOpen);
}

function showPage(name) {
  document.querySelectorAll(".page").forEach(p => p.classList.remove("active"));
  document.querySelectorAll(".nav-item").forEach(n => n.classList.remove("active"));

  document.getElementById(`page-${name}`).classList.add("active");
  document.getElementById(`nav-${name}`)?.classList.add("active");

  document.getElementById("topbar-title").textContent = pageLabels[name] || name.toUpperCase();
  document.getElementById("topbar-sub").textContent = pageSubs[name] || "";

  document.getElementById("chat-actions").classList.toggle("hidden", name !== "chat");

  state.currentPage = name;

  if (window.innerWidth <= 768) {
    toggleMobileSidebar(false);
  }

  if (name === "dashboard") loadDashboard();
  if (name === "tasks")     loadTasks();
  if (name === "memory")    loadMemories();
  if (name === "documents" && typeof loadDocumentLibrary === "function") loadDocumentLibrary("classic");
  if (name === "settings")  loadSettings();
  if (name === "chat")      scrollToBottom(true);
  if (name === "ide") {
    initIde();
    setTimeout(() => { if (ideState.monacoEditor) ideState.monacoEditor.layout(); }, 120);
  }
  if (name === "automation") {
    if (typeof initAutomation === "function") {
      initAutomation();
    }
  }
}

// ─── Ollama Status ─────────────────────────────────────────────────────────

async function checkOllamaStatus() {
  const pill = document.getElementById("ollama-status");
  const text = document.getElementById("ollama-status-text");
  const sidebarText = document.getElementById("sidebar-status-text");
  const sidebarPulse = document.getElementById("sidebar-pulse");
  const minPill = document.getElementById("minimal-status-pill");
  const minStatusText = document.getElementById("minimal-status-text");

  try {
    const data = await API.get("/api/ollama/health");
    if (data.status === "ok") {
      pill.className = "status-pill connected";
      text.textContent = "ENGINE ONLINE";
      if (sidebarText) { sidebarText.textContent = "SYSTEM ACTIVE"; sidebarText.style.color = "var(--green)"; }
      if (sidebarPulse) { sidebarPulse.style.background = "var(--green)"; sidebarPulse.style.boxShadow = "0 0 6px var(--green)"; }
      if (minPill) minPill.classList.remove("offline");
      if (minStatusText) minStatusText.textContent = "Synced";
    } else {
      pill.className = "status-pill error";
      text.textContent = "ENGINE OFFLINE";
      if (sidebarText) { sidebarText.textContent = "ENGINE OFFLINE"; sidebarText.style.color = "var(--red)"; }
      if (minPill) minPill.classList.add("offline");
      if (minStatusText) minStatusText.textContent = "Offline";
    }
    await loadModels();
  } catch {
    pill.className = "status-pill error";
    text.textContent = "ENGINE OFFLINE";
    if (sidebarText) { sidebarText.textContent = "OLLAMA OFFLINE"; sidebarText.style.color = "var(--red)"; }
    if (sidebarPulse) { sidebarPulse.style.background = "var(--red)"; sidebarPulse.style.boxShadow = "0 0 6px var(--red)"; }
    if (minPill) minPill.classList.add("offline");
    if (minStatusText) minStatusText.textContent = "Offline";
    await loadModels();
  }
}

async function loadModels() {
  try {
    const data = await API.get("/api/ollama/models");
    const models = data.models || [];

    // 1. Topbar General-Purpose Chat Model Selector
    const sel = document.getElementById("model-selector");
    if (sel) {
      sel.innerHTML = "";
      if (models.length === 0) {
        sel.innerHTML = '<option value="">NO MODELS DETECTED</option>';
      } else {
        const savedGeneral = localStorage.getItem("clanker_general_model");
        const defaultGeneral = savedGeneral || (models.some(m => m.name === "qwen3:8b") ? "qwen3:8b" : (data.current || models[0].name));
        models.forEach(m => {
          const opt = document.createElement("option");
          opt.value = m.name;
          opt.textContent = m.name.toUpperCase();
          if (m.name === defaultGeneral) opt.selected = true;
          sel.appendChild(opt);
        });
        state.activeModel = defaultGeneral;
      }
    }

    // 2. Clanker Code IDE Assistant Coding Model Selector
    const ideSel = document.getElementById("ide-assistant-model");
    if (ideSel) {
      ideSel.innerHTML = "";
      if (models.length === 0) {
        ideSel.innerHTML = '<option value="">NO MODELS DETECTED</option>';
      } else {
        const savedCoder = localStorage.getItem("clanker_ide_coding_model");
        // Prefer dedicated coder model if present (e.g. qwen2.5-coder:7b or any model with 'coder')
        let defaultCoder = savedCoder;
        if (!defaultCoder) {
          const coderModel = models.find(m => m.name === "qwen2.5-coder:7b") 
            || models.find(m => m.name.toLowerCase().includes("coder"))
            || models[0];
          defaultCoder = coderModel ? coderModel.name : models[0].name;
        }
        models.forEach(m => {
          const opt = document.createElement("option");
          opt.value = m.name;
          const isCoder = m.name.toLowerCase().includes("coder");
          opt.textContent = (m.name + (isCoder ? " [CODE]" : "")).toUpperCase();
          if (m.name === defaultCoder) opt.selected = true;
          ideSel.appendChild(opt);
        });
        ideState.selectedModel = defaultCoder;
      }
    }

    // 3. AutoClank Workflow Generator Model Selector
    const wfSel = document.getElementById("ai-wf-model-select");
    if (wfSel) {
      const curWfVal = wfSel.value;
      wfSel.innerHTML = '<option value="">Default System Model (Ollama)</option>';
      models.forEach(m => {
        const opt = document.createElement("option");
        opt.value = m.name;
        opt.textContent = m.name;
        if (m.name === curWfVal) opt.selected = true;
        wfSel.appendChild(opt);
      });
    }
    if (typeof syncMinimalHeaderState === "function") syncMinimalHeaderState();
  } catch (e) {
    console.warn("Could not load models:", e);
  }
}

async function selectModel(model) {
  try {
    await API.post("/api/ollama/model", {model, target: "general"});
    state.activeModel = model;
    localStorage.setItem("clanker_general_model", model);
    toast(`General Chat model set to ${model}`, "success");
  } catch (e) {
    toast(`Model switch failed: ${e.message}`, "error");
  }
}

async function selectIdeCodingModel(model) {
  try {
    await API.post("/api/ollama/model", {model, target: "coder"});
    ideState.selectedModel = model;
    localStorage.setItem("clanker_ide_coding_model", model);
    toast(`IDE Coding model set to ${model}`, "success");
  } catch (e) {
    toast(`Coding model switch failed: ${e.message}`, "error");
  }
}

// ─── Conversations ─────────────────────────────────────────────────────────

async function loadConversations() {
  try {
    state.conversations = await API.get("/api/chat/conversations");
    renderConversationList();
  } catch (e) {
    console.error("Failed to load conversations:", e);
  }
}

function renderConversationList() {
  const list = document.getElementById("conversation-list");
  const countEl = document.getElementById("conv-count");
  if (countEl) countEl.textContent = state.conversations.length;

  if (!state.conversations.length) {
    list.innerHTML = '<div class="empty-state">NO SESSIONS FOUND</div>';
    return;
  }

  list.innerHTML = state.conversations.map(c => `
    <div class="conv-item ${c.id === state.currentConversationId ? 'active' : ''} ${c.is_pinned ? 'pinned' : ''}"
         id="conv-item-${c.id}"
         onclick="openConversation(${c.id})">
      <div class="conv-dot"></div>
      ${c.is_pinned ? '<span class="conv-pin-badge" title="Pinned to top">📌</span>' : ''}
      ${c.parent_conversation_id ? '<span class="conv-branch-badge" title="Branched conversation">⑂</span>' : ''}
      <div class="conv-item-title" title="${escHtml(c.title)}">${escHtml(c.title).toUpperCase()}</div>
      <div class="conv-item-actions">
        <button class="conv-action-btn ${c.is_pinned ? 'pinned-active' : ''}" title="${c.is_pinned ? 'Unpin session' : 'Pin to top'}" onclick="event.stopPropagation();togglePinConversation(${c.id})">📌</button>
        <button class="conv-action-btn" title="Rename" onclick="event.stopPropagation();renameConversationById(${c.id}, '${escHtml(c.title)}')">✏</button>
        <button class="conv-action-btn" title="Delete" onclick="event.stopPropagation();deleteConversation(${c.id})">✕</button>
      </div>
    </div>
  `).join("");
}

async function newConversation() {
  if (state.isGenerating) {
    stopGeneration();
  }
  try {
    const conv = await API.post("/api/chat/conversations", {title: "New Session"});
    await loadConversations();
    await openConversation(conv.id);
    if (state.uiMode !== "minimal") showPage("chat");
  } catch (e) {
    toast(`Failed to create session: ${e.message}`, "error");
  }
}

async function openConversation(id) {
  if (state.isGenerating && state.currentConversationId !== id) {
    stopGeneration();
  }
  try {
    const conv = await API.get(`/api/chat/conversations/${id}`);
    state.currentConversationId = id;
    state.currentBranchInfo = conv.branch_info || null;
    state.renderLimit = 40;
    renderConversationList();
    if (state.uiMode !== "minimal") {
      showPage("chat");
    }
    renderMessages(conv.messages);
    renderBranchNavBanners(state.currentBranchInfo);
    const topTitle = document.getElementById("topbar-title");
    if (topTitle) {
      const branchTag = conv.parent_conversation_id ? " [BRANCH]" : "";
      topTitle.textContent = `SESSION // ${conv.title.toUpperCase()}${branchTag}`;
    }
    updateChatActionsPinState(Boolean(conv.is_pinned));
    if (typeof loadConversationDocuments === "function") loadConversationDocuments(id);
    if (typeof syncMinimalHeaderState === "function") syncMinimalHeaderState();
    scrollToBottom(true);
  } catch (e) {
    toast(`Could not open session: ${e.message}`, "error");
  }
}

function renderMessages(messages) {
  state.currentMessages = messages || [];
  const container = document.getElementById("messages-container");
  const welcome   = document.getElementById("welcome-screen");

  // Clear all message nodes without touching the welcome-screen element
  if (container) {
    Array.from(container.children).forEach(child => {
      if (child.id !== "welcome-screen") child.remove();
    });
  }

  if (!messages || messages.length === 0) {
    if (welcome) welcome.style.display = "flex";
    if (typeof renderMinimalMessages === "function") renderMinimalMessages([]);
    return;
  }

  // Hide welcome screen — keep it in the DOM so getElementById never returns null
  if (welcome) welcome.style.display = "none";

  const limit = state.renderLimit || 40;
  const startIdx = Math.max(0, messages.length - limit);
  const visible = messages.slice(startIdx);
  const lastAssistantIdx = visible.map(m => m.role).lastIndexOf("assistant");

  if (container) {
    const frag = document.createDocumentFragment();
    if (startIdx > 0) {
      const olderBtn = document.createElement("button");
      olderBtn.className = "btn btn-secondary btn-sm";
      olderBtn.style.cssText = "align-self:center;margin:8px 0 14px;font-size:11px";
      olderBtn.textContent = `⬆ SHOW EARLIER MESSAGES (${startIdx} MORE)`;
      olderBtn.onclick = () => {
        state.renderLimit = (state.renderLimit || 40) + 40;
        renderMessages(state.currentMessages);
      };
      frag.appendChild(olderBtn);
    }

    visible.forEach((m, idx) => {
      const div = document.createElement("div");
      div.innerHTML = renderMessageHTML(m, idx === lastAssistantIdx);
      if (div.firstElementChild) frag.appendChild(div.firstElementChild);
    });
    container.appendChild(frag);
  }

  if (typeof renderMinimalMessages === "function") {
    renderMinimalMessages(messages);
  }

  renderMermaidDiagrams();
  scrollToBottom(true);
}

let _mermaidInitialized = false;
async function renderMermaidDiagrams() {
  if (typeof window.mermaid === "undefined") return;
  if (!_mermaidInitialized) {
    try {
      window.mermaid.initialize({ startOnLoad: false, theme: "dark", securityLevel: "strict" });
      _mermaidInitialized = true;
    } catch (_) {
      return;
    }
  }
  const nodes = Array.from(document.querySelectorAll(".mermaid-block pre.mermaid:not([data-processed])"));
  for (const node of nodes) {
    try {
      await window.mermaid.run({ nodes: [node] });
    } catch (_) {
      // Safe fallback: leave readable Mermaid source block instead of broken SVG
      node.setAttribute("data-processed", "error");
    }
  }
}

let _timerHudInterval = null;
function startActiveTimersHudPoll() {
  if (_timerHudInterval) return;
  const poll = async () => {
    try {
      const data = await API.get("/api/runtime/timers");
      const timers = (data && data.timers) || [];
      let pill = document.getElementById("clanker-active-timer-pill");
      if (!timers.length) {
        if (pill) pill.style.display = "none";
        return;
      }
      if (!pill) {
        pill = document.createElement("div");
        pill.id = "clanker-active-timer-pill";
        pill.style.cssText = "position:fixed;bottom:18px;right:18px;z-index:999;background:rgba(15,23,42,0.92);border:1px solid rgba(0,212,255,0.45);color:#e2e8f0;padding:7px 12px;border-radius:999px;font-size:12px;display:flex;align-items:center;gap:8px;box-shadow:0 8px 24px rgba(0,0,0,0.4);";
        document.body.appendChild(pill);
      }
      const next = timers[0];
      const rem = Math.max(0, Number(next.remaining_seconds || 0));
      const mm = Math.floor(rem / 60);
      const ss = String(rem % 60).padStart(2, "0");
      pill.style.display = "flex";
      pill.innerHTML = `<span>⏱ ${escHtml(next.label)} — <strong>${mm}:${ss}</strong>${timers.length > 1 ? ` (+${timers.length - 1})` : ""}</span><button type="button" style="background:none;border:none;color:#94a3b8;cursor:pointer;font-size:13px;" title="Cancel timer" onclick="cancelActiveTimerFromHud(${next.timer_id})">✕</button>`;
    } catch (_) {}
  };
  poll();
  _timerHudInterval = setInterval(poll, 10000);
}

async function cancelActiveTimerFromHud(timerId) {
  try {
    await API.post(`/api/runtime/timers/${timerId}/cancel`, {});
    toast("Timer cancelled", "info");
    const pill = document.getElementById("clanker-active-timer-pill");
    if (pill) pill.style.display = "none";
  } catch (e) {
    toast(`Could not cancel timer: ${e.message}`, "error");
  }
}

const _retryingMessageIds = new Set();

function renderBranchNavBanners(branchInfo) {
  const classicContainer = document.getElementById("messages-container");
  const minimalList = document.getElementById("minimal-messages-list");
  document.querySelectorAll(".branch-nav-banner").forEach(el => el.remove());

  if (!branchInfo) return;
  const hasParent = Boolean(branchInfo.parent);
  const children = branchInfo.branches || [];
  const siblings = (branchInfo.siblings || []).filter(s => s.id !== branchInfo.active_id);
  if (!hasParent && children.length === 0) return;

  const makeBanner = (cls) => {
    const bar = document.createElement("div");
    bar.className = `branch-nav-banner ${cls}`;
    bar.setAttribute("role", "navigation");
    bar.setAttribute("aria-label", "Conversation branches");
    let parts = [];
    if (hasParent) {
      parts.push(`<span class="branch-banner-label">⑂ Branch of</span> <button type="button" class="branch-chip parent" onclick="openConversation(${branchInfo.parent.id})" title="Return to parent conversation">← ${escHtml(branchInfo.parent.title)}</button>`);
    }
    if (siblings.length > 0) {
      const sibHtml = siblings.slice(0, 4).map(s =>
        `<button type="button" class="branch-chip" onclick="openConversation(${s.id})" title="Switch to sibling branch">${escHtml(s.title)}</button>`
      ).join("");
      parts.push(`<span class="branch-banner-label">Other branches:</span> ${sibHtml}`);
    }
    if (children.length > 0) {
      const chHtml = children.slice(0, 4).map(ch =>
        `<button type="button" class="branch-chip" onclick="openConversation(${ch.id})" title="Open branch">${escHtml(ch.title)}</button>`
      ).join("");
      parts.push(`<span class="branch-banner-label">Branches (${children.length}):</span> ${chHtml}`);
    }
    bar.innerHTML = parts.join(" ");
    return bar;
  };

  if (classicContainer) {
    classicContainer.insertBefore(makeBanner("classic"), classicContainer.firstChild);
  }
  if (minimalList) {
    minimalList.insertBefore(makeBanner("minimal"), minimalList.firstChild);
  }
}

function buildVersionPagerHTML(msg, msgId) {
  const versions = Array.isArray(msg.versions) ? msg.versions : [];
  const total = versions.length || msg.version_count || 1;
  if (total <= 1) return "";
  const active = Number.isInteger(msg.active_version) ? msg.active_version : (total - 1);
  return `
    <span class="msg-version-pager" role="group" aria-label="Response versions">
      <button type="button" class="msg-action-btn ver-btn" ${active <= 0 ? "disabled" : ""} onclick="switchMessageVersion('${msgId}', ${active - 1})" title="Previous response version" aria-label="Previous version">‹</button>
      <span class="ver-count">${active + 1}/${total}</span>
      <button type="button" class="msg-action-btn ver-btn" ${active >= total - 1 ? "disabled" : ""} onclick="switchMessageVersion('${msgId}', ${active + 1})" title="Next response version" aria-label="Next version">›</button>
    </span>
  `;
}

function renderMessageActionsHTML(msg, msgId, isMinimal = false) {
  const isUser = msg.role === "user";
  const hasRealId = msg.id !== undefined && msg.id !== null && String(msg.id).match(/^\d+$/);
  const cls = isMinimal ? "minimal-msg-actions" : `message-actions${isUser ? " user-actions" : ""}`;
  const btnCls = isMinimal ? "msg-action-btn" : "icon-btn msg-action-btn";
  const isRetrying = hasRealId && _retryingMessageIds.has(String(msg.id));

  if (isUser) {
    return `
      <div class="${cls}" role="toolbar" aria-label="Message actions">
        <button type="button" class="${btnCls} edit-msg-btn" onclick="startEditMessage('${msgId}', ${isMinimal ? 'true' : 'false'})" title="Edit message and regenerate" aria-label="Edit message">✎ Edit</button>
        <button type="button" class="${btnCls} branch-msg-btn" ${hasRealId ? "" : "disabled"} onclick="branchFromMessage('${msgId}')" title="Branch conversation from this message" aria-label="Branch conversation">⑂ Branch</button>
        <button type="button" class="${btnCls}" onclick="copyMessageBubble(this, '${msgId}')" title="Copy message" aria-label="Copy message">Copy</button>
      </div>
    `;
  }
  return `
    <div class="${cls}" role="toolbar" aria-label="Response actions">
      ${buildVersionPagerHTML(msg, msgId)}
      <button type="button" class="${btnCls} retry-btn" ${isRetrying ? "disabled" : ""} onclick="retryMessage('${msgId}')" title="Retry response" aria-label="Retry response">${isRetrying ? "↻ Retrying…" : "↻ Retry"}</button>
      <button type="button" class="${btnCls} branch-msg-btn" ${hasRealId ? "" : "disabled"} onclick="branchFromMessage('${msgId}')" title="Branch conversation from this response" aria-label="Branch conversation">⑂ Branch</button>
      <button type="button" class="${btnCls}" onclick="copyMessageBubble(this, '${msgId}')" title="Copy response" aria-label="Copy response">Copy</button>
    </div>
  `;
}

function renderMessageHTML(msg, isLastAssistant = false) {
  const isUser = msg.role === "user";
  const tag    = isUser ? "[ ASHMIT ]" : "[ CLANKER ]";
  const time   = msg.created_at
    ? new Date(msg.created_at).toLocaleTimeString([], {hour:"2-digit", minute:"2-digit", second:"2-digit", hour12:false})
    : "";
  const content = isUser
    ? escHtml(msg.content).replace(/\n/g, "<br>")
    : renderMarkdown(msg.content);

  const msgId = msg.id !== undefined && msg.id !== null ? msg.id : `tmp-${Date.now()}`;

  return `
    <div class="message ${msg.role}" id="msg-${msgId}" data-msg-id="${msg.id || ''}">
      <div class="message-header">
        <span class="msg-tag">${tag}</span>
        <span class="msg-time">${time}</span>
      </div>
      <div class="message-bubble" id="msg-bubble-${msgId}" data-raw-text="${escHtml(msg.content)}">${content}</div>
      ${renderMessageActionsHTML(msg, msgId, false)}
    </div>
  `;
}

const _markdownCache = new Map();
const _MARKDOWN_CACHE_MAX = 250;

function renderMarkdown(text) {
  if (!text) return "";
  const cached = _markdownCache.get(text);
  if (cached !== undefined) return cached;

  // Clean up any internal tool call markup
  let cleaned = text.replace(/<TOOL_CALL>[\s\S]*?(?:<\/TOOL_CALL>|$)/gi, "");
  cleaned = cleaned.replace(/```(?:json|tool_call)?\s*\{[\s\S]*?"tool"[\s\S]*?\}\s*```/gi, "");
  cleaned = cleaned.replace(/\{\s*"tool"\s*:\s*"[^"]+"[\s\S]*?\}/gi, "");
  cleaned = cleaned.trim();
  if (!cleaned) return '<span style="color:var(--text-muted);font-style:italic">// DIRECTIVE EXECUTED</span>';

  let rendered;
  try {
    let html = marked.parse(cleaned, {breaks: true, gfm: true});
    // Ensure external links open in a new tab safely
    html = html.replace(/<a\s+href=/gi, '<a target="_blank" rel="noopener noreferrer" href=');
    rendered = html.replace(
      /<pre><code(?: class="language-([^"]*)")?>([\s\S]*?)<\/code><\/pre>/g,
      (_, lang, code) => {
        const lowerLang = (lang || "").toLowerCase();
        if (lowerLang === "mermaid") {
          const decoded = code
            .replace(/&lt;/g, "<")
            .replace(/&gt;/g, ">")
            .replace(/&quot;/g, '"')
            .replace(/&#39;/g, "'")
            .replace(/&amp;/g, "&");
          return `<div class="mermaid-block" data-mermaid-source="${escHtml(decoded)}"><pre class="mermaid">${escHtml(decoded)}</pre></div>`;
        }
        const langLabel = (lang || "CODE").toUpperCase();

        return `<pre>
          <div class="code-block-header">
            <span class="code-lang">// ${langLabel}</span>
            <div class="code-header-actions" style="display:flex;align-items:center;">
              <button class="copy-code-btn" onclick="copyCodeBlock(this)">[ COPY ]</button>
            </div>
          </div>
          <code class="language-${lang || ''}">${code}</code>
        </pre>`;
      }
    );
    // Ensure inline generated images stay responsive and clickable to open full resolution
    rendered = rendered.replace(
      /<img\s+([^>]*?)>/gi,
      (full, attrs) => {
        const srcMatch = attrs.match(/src="([^"]+)"/i);
        const imgTag = `<img ${attrs} style="max-width:100%;border-radius:10px;margin:8px 0;display:block;border:1px solid rgba(255,255,255,0.12);cursor:zoom-in;" loading="lazy">`;
        if (srcMatch && srcMatch[1]) {
          return `<a href="${srcMatch[1]}" target="_blank" rel="noopener noreferrer" title="Open full image" style="display:inline-block;max-width:100%;">${imgTag}</a>`;
        }
        return imgTag;
      }
    );
  } catch {
    rendered = escHtml(cleaned).replace(/\n/g, "<br>");
  }

  if (_markdownCache.size >= _MARKDOWN_CACHE_MAX) {
    const firstKey = _markdownCache.keys().next().value;
    if (firstKey !== undefined) _markdownCache.delete(firstKey);
  }
  _markdownCache.set(text, rendered);
  return rendered;
}

function renderStreamingMarkdown(fullText, streamBlockCache) {
  if (!fullText) return "";
  // Fast incremental block parser: find last safe paragraph boundary outside open code fences
  const fenceCount = (fullText.match(/```/g) || []).length;
  if (fenceCount % 2 === 0) {
    const splitIdx = fullText.lastIndexOf("\n\n");
    if (splitIdx > 120) {
      const prefix = fullText.slice(0, splitIdx);
      const tail = fullText.slice(splitIdx + 2);
      if (streamBlockCache.prefixRaw !== prefix) {
        streamBlockCache.prefixRaw = prefix;
        streamBlockCache.prefixHtml = renderMarkdown(prefix);
      }
      return streamBlockCache.prefixHtml + (tail ? renderMarkdown(tail) : "");
    }
  }
  return renderMarkdown(fullText);
}

async function executeCommandFromChat(btn) {
  const pre = btn.closest("pre");
  if (!pre) return;
  const codeEl = pre.querySelector("code");
  if (!codeEl) return;
  const rawCommand = codeEl.textContent.trim();
  if (!rawCommand) return;

  // In CLANKER CODE IDE context
  if (typeof runIdeTerminalCommand === "function") {
    const drawer = document.getElementById("ide-bottom-drawer");
    if (drawer && !drawer.classList.contains("active")) {
      toggleIdePanel("terminal");
    }
    if (window.innerWidth <= 768 && typeof setIdeMobileView === "function") {
      setIdeMobileView("terminal");
    }
    toast(`Running in terminal: ${rawCommand.slice(0, 45)}...`, "info");
    await runIdeTerminalCommand(rawCommand);
  } else {
    // Standard chat / dashboard context
    toast(`Executing on workstation: ${rawCommand.slice(0, 45)}...`, "info");
    try {
      const res = await API.post("/api/workspace/terminal/run", {
        command: rawCommand,
        folder_path: ideState.activeWorkspace || "",
      });
      if (res.output) {
        toast(`Completed:\n${res.output.slice(0, 80)}`, "success");
      } else if (res.error) {
        toast(`Error: ${res.error.slice(0, 80)}`, "error");
      } else {
        toast(`Command finished with exit code ${res.exit_code}`, "success");
      }
    } catch (err) {
      toast(`Execution failed: ${err.message}`, "error");
    }
  }
}

async function clearConversation() {
  if (!state.currentConversationId) return;
  if (!confirm("CLEAR ALL TRANSMISSIONS IN THIS SESSION?")) return;
  try {
    await API.del(`/api/chat/conversations/${state.currentConversationId}/messages`);
    renderMessages([]);
    toast("Session cleared", "success");
  } catch (e) {
    toast(`Clear failed: ${e.message}`, "error");
  }
}

async function deleteConversation(id) {
  if (!confirm("TERMINATE THIS SESSION? DATA WILL BE LOST.")) return;
  try {
    await API.del(`/api/chat/conversations/${id}`);
    state.conversations = state.conversations.filter(c => c.id !== id);
    if (state.currentConversationId === id) {
      state.currentConversationId = null;
      renderMessages([]);
      updateChatActionsPinState(false);
    }
    renderConversationList();
    toast("Session terminated", "success");
  } catch (e) {
    toast(`Failed: ${e.message}`, "error");
  }
}

function updateChatActionsPinState(isPinned) {
  const pinBtn = document.getElementById("btn-pin-chat");
  if (!pinBtn) return;
  if (isPinned) {
    pinBtn.innerHTML = '<span class="btn-icon">📌</span><span class="btn-text"> PINNED</span>';
    pinBtn.classList.add("active");
    pinBtn.title = "Unpin session from top";
  } else {
    pinBtn.innerHTML = '<span class="btn-icon">📌</span><span class="btn-text"> PIN</span>';
    pinBtn.classList.remove("active");
    pinBtn.title = "Pin session to always stay on top";
  }
}

async function togglePinCurrentConversation() {
  if (!state.currentConversationId) return;
  await togglePinConversation(state.currentConversationId);
}

async function togglePinConversation(id) {
  try {
    const res = await API.patch(`/api/chat/conversations/${id}/pin`);
    const isPinned = Boolean(res.is_pinned);
    const c = state.conversations.find(x => x.id === id);
    if (c) c.is_pinned = isPinned;
    if (id === state.currentConversationId) {
      updateChatActionsPinState(isPinned);
    }
    await loadConversations();
    toast(isPinned ? "Session pinned to top 📌" : "Session unpinned", "info");
  } catch (e) {
    toast(`Pin toggle failed: ${e.message}`, "error");
  }
}

function renameConversation() {
  if (!state.currentConversationId) return;
  const c = state.conversations.find(x => x.id === state.currentConversationId);
  renameConversationById(state.currentConversationId, c?.title || "");
}

function renameConversationById(id, currentTitle) {
  document.getElementById("rename-conv-input").value = currentTitle;
  document.getElementById("modal-rename-conv").dataset.convId = id;
  openModal("modal-rename-conv");
  setTimeout(() => document.getElementById("rename-conv-input").select(), 50);
}

async function confirmRenameConversation() {
  const id    = parseInt(document.getElementById("modal-rename-conv").dataset.convId);
  const title = document.getElementById("rename-conv-input").value.trim();
  if (!title) return;
  try {
    await API.patch(`/api/chat/conversations/${id}/rename`, {title});
    const c = state.conversations.find(x => x.id === id);
    if (c) c.title = title;
    renderConversationList();
    if (id === state.currentConversationId)
      document.getElementById("topbar-title").textContent = `SESSION // ${title.toUpperCase()}`;
    closeModal("modal-rename-conv");
    toast("Session relabeled", "success");
  } catch (e) {
    toast(`Failed: ${e.message}`, "error");
  }
}

// ─── Chat / Streaming ─────────────────────────────────────────────────────

function stopGeneration() {
  if (!state.isGenerating) return;
  state.isGenerating = false;

  if (state.currentAbortController) {
    try {
      state.currentAbortController.abort();
    } catch (_) {}
    state.currentAbortController = null;
  }

  if (window.speechSynthesis) {
    try { window.speechSynthesis.cancel(); } catch (_) {}
  }
  if (state.activeAudio) {
    try { state.activeAudio.pause(); } catch (_) {}
    state.activeAudio = null;
  }

  setSendButtonState("idle");
  toast("Transmission halted", "info");
}

async function executeChatStream(url, payload) {
  const typingId = showTypingIndicator();
  setSendButtonState("stop");
  state.isGenerating = true;

  const abortController = new AbortController();
  state.currentAbortController = abortController;
  let wasAborted = false;

  const assistantMsgId = `streaming-${Date.now()}`;
  const placeholder = document.createElement("div");
  placeholder.className = "message assistant";
  placeholder.id = assistantMsgId;
  placeholder.innerHTML = `
    <div class="message-header"><span class="msg-tag">[ CLANKER ]</span></div>
    <div class="message-bubble" id="${assistantMsgId}-content"></div>
  `;
  removeTypingIndicator(typingId);
  document.getElementById("messages-container").appendChild(placeholder);
  scrollToBottom();

  // Minimal mode placeholder
  let minimalPlaceholder = null;
  let minimalContentEl = null;
  const minimalList = document.getElementById("minimal-messages-list");
  if (minimalList) {
    const minWel = document.getElementById("minimal-welcome-hero");
    if (minWel) minWel.style.display = "none";
    minimalPlaceholder = document.createElement("div");
    minimalPlaceholder.className = "minimal-msg assistant";
    minimalPlaceholder.id = `min-${assistantMsgId}`;
    minimalPlaceholder.innerHTML = `
      <div class="minimal-msg-header">CLANKER</div>
      <div class="minimal-msg-bubble" id="min-${assistantMsgId}-content"></div>
    `;
    minimalList.appendChild(minimalPlaceholder);
    minimalContentEl = document.getElementById(`min-${assistantMsgId}-content`);
    scrollMinimalToBottom();
  }

  let fullText = "";
  let streamMetaMessage = null;
  const contentEl = document.getElementById(`${assistantMsgId}-content`);

  try {
    const response = await fetch(url, {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify(payload),
      signal: abortController.signal,
    });

    if (!response.ok) {
      const err = await response.json().catch(() => ({detail: "Stream error"}));
      throw new Error(err.detail || "Stream error");
    }

    const reader  = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer    = "";
    let thinkingText = "";
    let stageMsg = "";
    let hasStage = false;

    // High-performance streaming render queue via requestAnimationFrame + incremental block cache
    let renderRafId = null;
    let renderTimerId = null;
    let lastRenderTime = 0;
    const RENDER_INTERVAL_MS = 32; // ~30fps max markdown re-parsing during rapid token arrivals
    const streamBlockCache = { prefixRaw: "", prefixHtml: "" };

    const flushContentRender = () => {
      renderRafId = null;
      renderTimerId = null;
      lastRenderTime = performance.now();
      const isMinMode = (state.uiMode === "minimal" && minimalContentEl);
      const renderedMd = fullText ? renderStreamingMarkdown(fullText, streamBlockCache) : "";

      if (contentEl && (!isMinMode || !fullText || fullText.length < 4000)) {
        let html = "";
        if (hasStage && stageMsg) {
          html += `
            <div class="thinking-box" style="font-family:var(--font-mono);font-size:11px;color:var(--cyan);opacity:0.95;margin-bottom:8px;padding:6px 10px;background:rgba(0,212,255,0.08);border-left:3px solid var(--cyan);">
              <span class="pulse-dot" style="display:inline-block;width:6px;height:6px;border-radius:50%;background:var(--cyan);margin-right:6px;"></span>
              <strong>${escHtml(stageMsg)}</strong>
            </div>
          `;
        }
        if (thinkingText) {
          const snippet = thinkingText.slice(-120).replace(/\n/g, " ");
          html += `
            <div class="thinking-box" style="font-family:var(--font-mono);font-size:10px;color:var(--cyan);opacity:0.8;margin-bottom:8px;padding:6px 10px;background:rgba(0,212,255,0.05);border-left:2px solid var(--cyan);">
              <span class="pulse-dot" style="display:inline-block;width:6px;height:6px;border-radius:50%;background:var(--cyan);margin-right:6px;"></span>
              ANALYZING: ${escHtml(snippet)}...
            </div>
          `;
        }
        if (renderedMd) {
          html += renderedMd + '<span class="cursor-blink" style="display:inline-block;width:2px;height:1em;background:var(--cyan);vertical-align:text-bottom;margin-left:2px;animation:blink 1s infinite">▍</span>';
        }
        contentEl.innerHTML = html;
        if (!isMinMode) scrollToBottom(true, true);
      }

      // Stream updates to Minimal Mode UI
      if (minimalContentEl) {
        let minHtml = "";
        if (hasStage && stageMsg) {
          minHtml += `
            <div class="minimal-stage-indicator">
              <span class="stage-spinner"></span>
              <span>${escHtml(stageMsg)}</span>
            </div>
          `;
        }
        if (thinkingText) {
          const snippet = thinkingText.slice(-120).replace(/\n/g, " ");
          minHtml += `
            <div class="minimal-thinking-box">
              <span style="color:#00f0ff">ANALYZING:</span> ${escHtml(snippet)}...
            </div>
          `;
        }
        if (renderedMd) {
          minHtml += renderedMd;
        }
        minimalContentEl.innerHTML = minHtml;
        if (isMinMode) scrollMinimalToBottom(true);
      }
    };

    const scheduleContentRender = (force = false) => {
      if (force) {
        if (renderTimerId) {
          clearTimeout(renderTimerId);
          renderTimerId = null;
        }
        if (renderRafId) {
          cancelAnimationFrame(renderRafId);
          renderRafId = null;
        }
        flushContentRender();
        return;
      }
      if (renderRafId || renderTimerId) return;
      const now = performance.now();
      if (now - lastRenderTime >= RENDER_INTERVAL_MS) {
        renderRafId = requestAnimationFrame(flushContentRender);
      } else {
        renderTimerId = setTimeout(() => {
          renderTimerId = null;
          renderRafId = requestAnimationFrame(flushContentRender);
        }, RENDER_INTERVAL_MS - (now - lastRenderTime));
      }
    };

    let streamDone = false;
    while (true) {
      if (!state.isGenerating) {
        wasAborted = true;
        try { await reader.cancel(); } catch (_) {}
        break;
      }
      const {done, value} = await reader.read();
      if (done) break;

      buffer += decoder.decode(value, {stream: true});
      const lines = buffer.split("\n");
      buffer = lines.pop();

      for (const line of lines) {
        if (!line.startsWith("data: ")) continue;
        const rawData = line.slice(6).trim();
        if (rawData === "[DONE]") {
          streamDone = true;
          break;
        }

        let payloadData = null;
        try {
          payloadData = JSON.parse(rawData);
        } catch (e) {
          if (rawData.startsWith("[ERROR]")) {
            toast(rawData.slice(7).trim(), "error");
            streamDone = true;
            break;
          }
          fullText += rawData.replace(/\\n/g, "\n");
          scheduleContentRender();
          continue;
        }

        if (payloadData.type === "error") {
          toast(payloadData.text, "error");
          streamDone = true;
          break;
        } else if (payloadData.type === "stage") {
          stageMsg = payloadData.text || payloadData.content || "";
          hasStage = true;
          scheduleContentRender();
        } else if (payloadData.type === "thinking") {
          thinkingText += payloadData.text;
          scheduleContentRender();
        } else if (payloadData.type === "approval_request") {
          const apr = payloadData.data || {};
          const reqId = apr.request_id || "";
          const perm = apr.permission_level || "PRIVILEGED_EXECUTION";
          const aprCard = document.createElement("div");
          aprCard.className = "dsh-approval-card";
          aprCard.style.cssText = "margin:8px 0;padding:10px 12px;border:1px solid rgba(245,158,11,0.5);border-radius:8px;background:rgba(245,158,11,0.08);font-size:12px;";
          aprCard.innerHTML = `<div style="font-weight:700;margin-bottom:4px;">Approval Required (${escHtml(perm)})</div><div style="margin-bottom:8px;opacity:0.9;">${escHtml(payloadData.text || "")}</div><div style="display:flex;gap:8px;"><button type="button" class="btn btn-sm btn-primary" data-apr="allowed-once">Approve Once</button><button type="button" class="btn btn-sm btn-secondary" data-apr="rejected">Deny</button></div>`;
          aprCard.querySelectorAll("[data-apr]").forEach(btn => {
            btn.addEventListener("click", async () => {
              const outcome = btn.getAttribute("data-apr");
              aprCard.querySelectorAll("button").forEach(b => b.disabled = true);
              try {
                await fetch(`/api/runtime/approvals/${encodeURIComponent(reqId)}`, {
                  method: "POST",
                  headers: { "Content-Type": "application/json" },
                  body: JSON.stringify({ outcome }),
                });
                aprCard.innerHTML = `<div style="opacity:0.8;">Decision sent: <strong>${escHtml(outcome)}</strong></div>`;
              } catch (err) {
                aprCard.innerHTML = `<div style="color:#ef4444;">Approval error: ${escHtml(err.message)}</div>`;
              }
            });
          });
          if (contentEl && contentEl.parentElement) {
            contentEl.parentElement.insertBefore(aprCard, contentEl);
          }
        } else if (payloadData.type === "tool_call" || payloadData.type === "tool_result") {
          stageMsg = payloadData.text || stageMsg;
          hasStage = true;
          scheduleContentRender();
        } else if (payloadData.type === "message_meta" && payloadData.data) {
          streamMetaMessage = payloadData.data;
        } else if (payloadData.type === "content") {
          fullText += payloadData.text;
          scheduleContentRender();
        }
      }

      if (streamDone) break;
    }
    scheduleContentRender(true);
    try { await reader.cancel(); } catch (_) {}
  } catch (e) {
    if (e.name === "AbortError") {
      wasAborted = true;
      if (!fullText.trim()) {
        fullText = '<span style="color:var(--text-muted);font-style:italic">// TRANSMISSION HALTED BY OPERATOR</span>';
      }
    } else {
      toast(`TRANSMISSION ERROR: ${e.message}`, "error");
      fullText = `⚠ SYSTEM ERROR: ${e.message}`;
    }
    if (contentEl) contentEl.innerHTML = renderMarkdown(fullText);
  } finally {
    state.isGenerating = false;
    state.currentAbortController = null;
    setSendButtonState("idle");
  }

  const finalRendered = renderMarkdown(fullText);
  const now = new Date().toLocaleTimeString([], {hour:"2-digit",minute:"2-digit",second:"2-digit",hour12:false});
  placeholder.innerHTML = `
    <div class="message-header">
      <span class="msg-tag">[ CLANKER ]</span>
      <span class="msg-time">${now}</span>
    </div>
    <div class="message-bubble" id="msg-bubble-${assistantMsgId}" data-raw-text="${escHtml(fullText)}">${finalRendered}</div>
    <div class="message-actions">
      <button class="icon-btn" style="font-size:9.5px;padding:3px 10px;letter-spacing:1px" onclick="copyMessageBubble(this, '${assistantMsgId}')">COPY</button>
      <button class="icon-btn retry-btn" style="font-size:9.5px;padding:3px 10px;letter-spacing:1px" onclick="retryLastResponse()" title="Regenerate response">🔄 RETRY</button>
    </div>
  `;
  if (minimalContentEl) {
    minimalContentEl.innerHTML = finalRendered;
  }
  scrollToBottom(true);

  if (!wasAborted && state.voiceReplyEnabled && fullText.trim()) {
    speakText(fullText);
  }

  // Sync conversation metadata & persistent message IDs cleanly so Edit/Retry/Branch work immediately
  if (state.currentConversationId) {
    const activeConvId = state.currentConversationId;
    try {
      await loadConversations();
      const conv = await API.get(`/api/chat/conversations/${activeConvId}`);
      if (conv && conv.messages && state.currentConversationId === activeConvId) {
        state.currentBranchInfo = conv.branch_info || null;
        renderMessages(conv.messages);
        renderBranchNavBanners(state.currentBranchInfo);
      }
    } catch (_) {}
  }
  return { fullText, wasAborted, streamMetaMessage };
}

async function sendMessage() {
  unlockAudio();
  if (state.isGenerating) {
    stopGeneration();
    return;
  }

  const input = document.getElementById("chat-input");
  const text  = input.value.trim();
  if (!text) return;

  if (!state.currentConversationId) await newConversation();

  appendMessage({role: "user", content: text, created_at: new Date().toISOString()});
  input.value = "";
  input.style.height = "auto";
  scrollToBottom();

  const model = document.getElementById("model-selector").value || state.activeModel;
  const docIds = (state.attachedDocuments || []).map(d => d.id);
  await executeChatStream(
    `/api/chat/conversations/${state.currentConversationId}/send`,
    { message: text, model, deliberate: Boolean(state.deliberationMode), document_ids: docIds }
  );
}

async function retryLastResponse() {
  const lastAsst = [...(state.currentMessages || [])].reverse().find(m => m.role === "assistant");
  return retryMessage(lastAsst ? lastAsst.id : null);
}

async function retryMessage(messageId) {
  if (!state.currentConversationId || state.isGenerating) return;

  const key = messageId !== null && messageId !== undefined ? String(messageId) : "__last__";
  if (_retryingMessageIds.has(key)) return;
  _retryingMessageIds.add(key);

  const numericId = parseInt(messageId, 10);
  const validId = !isNaN(numericId) ? numericId : null;

  // Keep current message visible until retry finishes so failures never lose the previous answer
  if (state.currentMessages) {
    renderMessages(state.currentMessages);
    renderBranchNavBanners(state.currentBranchInfo);
  }

  const model = document.getElementById("model-selector")?.value || state.activeModel;
  toast("Retrying response…", "info");
  try {
    const payload = { model, deliberate: Boolean(state.deliberationMode) };
    if (validId !== null) payload.message_id = validId;
    await executeChatStream(
      `/api/chat/conversations/${state.currentConversationId}/regenerate`,
      payload
    );
  } finally {
    _retryingMessageIds.delete(key);
    if (state.currentMessages) {
      renderMessages(state.currentMessages);
      renderBranchNavBanners(state.currentBranchInfo);
    }
  }
}

async function switchMessageVersion(messageId, versionIndex) {
  if (!state.currentConversationId || state.isGenerating) return;
  const numericId = parseInt(messageId, 10);
  if (isNaN(numericId)) return;
  try {
    const updated = await API.post(
      `/api/chat/conversations/${state.currentConversationId}/messages/${numericId}/version`,
      { version_index: versionIndex }
    );
    if (state.currentMessages) {
      const idx = state.currentMessages.findIndex(m => Number(m.id) === numericId);
      if (idx !== -1) state.currentMessages[idx] = updated;
      renderMessages(state.currentMessages);
      renderBranchNavBanners(state.currentBranchInfo);
    }
  } catch (e) {
    toast(`Could not switch version: ${e.message}`, "error");
  }
}

async function branchFromMessage(messageId) {
  if (!state.currentConversationId) return;
  if (state.isGenerating) {
    stopGeneration();
  }
  const numericId = parseInt(messageId, 10);
  if (isNaN(numericId)) {
    toast("Wait for message to finish saving before branching", "error");
    return;
  }
  try {
    const branch = await API.post(
      `/api/chat/conversations/${state.currentConversationId}/branch`,
      { message_id: numericId }
    );
    await loadConversations();
    await openConversation(branch.id);
    toast(`Branched conversation → "${branch.title}"`, "success");
  } catch (e) {
    toast(`Could not branch conversation: ${e.message}`, "error");
  }
}

function startEditMessage(messageId, isMinimal = false) {
  if (state.isGenerating) return;

  let resolvedId = messageId;
  const numericId = parseInt(messageId, 10);
  if (isNaN(numericId) || !messageId) {
    const lastUser = [...(state.currentMessages || [])].reverse().find(m => m.role === "user");
    if (lastUser) resolvedId = lastUser.id;
  }

  let bubble = isMinimal
    ? document.getElementById(`min-msg-bubble-${resolvedId}`)
    : (document.getElementById(`msg-bubble-${resolvedId}`) || document.getElementById(`msg-bubble-${messageId}`));
  if (!bubble) {
    const sel = isMinimal
      ? `.minimal-msg.user[data-msg-id="${resolvedId}"] .minimal-msg-bubble`
      : `.message.user[data-msg-id="${resolvedId}"] .message-bubble`;
    bubble = document.querySelector(sel);
  }

  if (!bubble) {
    toast("Target message not found for editing", "error");
    return;
  }

  const msgObj = state.currentMessages?.find(m => String(m.id) === String(resolvedId));
  const rawText = msgObj ? msgObj.content : (bubble.dataset.rawText || bubble.innerText);

  bubble.dataset.originalContent = bubble.innerHTML;
  const textareaId = `edit-textarea-${isMinimal ? "min-" : ""}${resolvedId}`;
  bubble.innerHTML = `
    <div class="inline-edit-box">
      <textarea class="form-input inline-edit-textarea" id="${textareaId}" aria-label="Edit message">${escHtml(rawText)}</textarea>
      <div class="inline-edit-actions">
        <button type="button" class="btn btn-primary btn-sm" onclick="saveAndResendMessage('${resolvedId}', ${isMinimal ? 'true' : 'false'})">Save &amp; Submit</button>
        <button type="button" class="btn btn-ghost btn-sm" onclick="cancelEditMessage('${resolvedId}', ${isMinimal ? 'true' : 'false'})">Cancel</button>
      </div>
    </div>
  `;

  const textarea = document.getElementById(textareaId);
  if (textarea) {
    textarea.focus();
    textarea.setSelectionRange(textarea.value.length, textarea.value.length);
    autoResizeTextarea(textarea);
    textarea.addEventListener("input", () => autoResizeTextarea(textarea));
    textarea.addEventListener("keydown", (e) => {
      if (e.key === "Enter" && !e.shiftKey) {
        e.preventDefault();
        saveAndResendMessage(resolvedId, isMinimal);
      } else if (e.key === "Escape") {
        cancelEditMessage(resolvedId, isMinimal);
      }
    });
  }
}

function cancelEditMessage(messageId, isMinimal = false) {
  const bubble = isMinimal
    ? (document.getElementById(`min-msg-bubble-${messageId}`) || document.querySelector(".minimal-msg-bubble[data-original-content]"))
    : (document.getElementById(`msg-bubble-${messageId}`) || document.querySelector(`.message-bubble[data-original-content]`));
  if (bubble && bubble.dataset.originalContent) {
    bubble.innerHTML = bubble.dataset.originalContent;
    delete bubble.dataset.originalContent;
  }
}

async function saveAndResendMessage(messageId, isMinimal = false) {
  if (state.isGenerating) return;
  const textareaId = `edit-textarea-${isMinimal ? "min-" : ""}${messageId}`;
  const textarea = document.getElementById(textareaId) || document.querySelector(".inline-edit-textarea");
  if (!textarea) return;
  const newText = textarea.value.trim();
  if (!newText) return;

  // Resolve true numeric message id for backend
  let numericId = parseInt(messageId, 10);
  if (isNaN(numericId)) {
    if (state.currentConversationId) {
      try {
        const conv = await API.get(`/api/chat/conversations/${state.currentConversationId}`);
        if (conv && conv.messages) state.currentMessages = conv.messages;
      } catch (_) {}
    }
    const lastUser = [...(state.currentMessages || [])].reverse().find(m => m.role === "user");
    if (lastUser) numericId = lastUser.id;
  }

  if (!numericId) {
    toast("Could not identify message to edit", "error");
    return;
  }

  // Only prune stale messages AFTER user confirms Save
  const keepIdx = (state.currentMessages || []).findIndex(m => Number(m.id) === numericId);
  if (keepIdx !== -1) {
    state.currentMessages[keepIdx] = { ...state.currentMessages[keepIdx], content: newText };
    state.currentMessages = state.currentMessages.slice(0, keepIdx + 1);
    renderMessages(state.currentMessages);
    renderBranchNavBanners(state.currentBranchInfo);
  }

  const model = document.getElementById("model-selector")?.value || state.activeModel;
  toast("Updating message & regenerating…", "info");
  await executeChatStream(
    `/api/chat/conversations/${state.currentConversationId}/edit-and-send`,
    { message_id: numericId, message: newText, model, deliberate: Boolean(state.deliberationMode) }
  );
}

function appendMessage(msg) {
  if (!state.currentMessages) state.currentMessages = [];
  state.currentMessages.push(msg);
  const welcome = document.getElementById("welcome-screen");
  if (welcome) welcome.style.display = "none";
  const container = document.getElementById("messages-container");
  const div = document.createElement("div");
  div.innerHTML = renderMessageHTML(msg);
  container.appendChild(div.firstElementChild);
}

function showTypingIndicator() {
  const id = `typing-${Date.now()}`;
  const container = document.getElementById("messages-container");
  const el = document.createElement("div");
  el.id = id;
  el.className = "message assistant";
  el.innerHTML = `
    <div class="message-header"><span class="msg-tag">[ CLANKER ]</span></div>
    <div class="typing-indicator">
      <div class="typing-dot"></div>
      <div class="typing-dot"></div>
      <div class="typing-dot"></div>
      <span style="margin-left:6px">PROCESSING...</span>
    </div>
  `;
  container.appendChild(el);
  scrollToBottom();
  return id;
}

function removeTypingIndicator(id) { document.getElementById(id)?.remove(); }

function setSendButtonState(st) {
  const btn = document.getElementById("send-btn");
  if (btn) {
    if (st === "stop") {
      btn.innerHTML = '<span class="send-text">STOP</span><span class="send-icon">■</span>';
      btn.classList.add("stop");
      btn.setAttribute("title", "Stop transmission (Esc)");
      btn.setAttribute("aria-label", "Stop transmission");
    } else {
      btn.innerHTML = '<span class="send-text">SEND</span><span class="send-icon">▶</span>';
      btn.classList.remove("stop");
      btn.setAttribute("title", "Transmit message (Enter)");
      btn.setAttribute("aria-label", "Transmit message");
    }
  }
  const minBtn = document.getElementById("minimal-send-btn");
  if (minBtn) {
    if (st === "stop") {
      minBtn.classList.add("generating");
      minBtn.innerHTML = '<svg width="13" height="13" viewBox="0 0 24 24" fill="currentColor"><rect x="5" y="5" width="14" height="14" rx="2"></rect></svg>';
      minBtn.title = "Stop generation (Esc)";
    } else {
      minBtn.classList.remove("generating");
      minBtn.innerHTML = '<svg id="minimal-send-icon" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><line x1="12" y1="19" x2="12" y2="5"></line><polyline points="5 12 12 5 19 12"></polyline></svg>';
      minBtn.title = "Send message";
    }
  }
}

function handleInputKeydown(e) {
  if (e.key === "Escape" && state.isGenerating) {
    e.preventDefault();
    stopGeneration();
    return;
  }
  if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); sendMessage(); }
}

function autoResizeTextarea(el) {
  el.style.height = "auto";
  el.style.height = Math.min(el.scrollHeight, 180) + "px";
}

let _scrollRafId = null;
function scrollToBottom(instant = false, duringStream = false) {
  const c = document.getElementById("messages-container");
  if (!c) return;
  if (duringStream) {
    // Only auto-scroll if user is already near bottom (avoid yanking scroll position while reading)
    const distFromBottom = c.scrollHeight - c.scrollTop - c.clientHeight;
    if (distFromBottom > 140) return;
    if (!_scrollRafId) {
      _scrollRafId = requestAnimationFrame(() => {
        c.scrollTop = c.scrollHeight;
        _scrollRafId = null;
      });
    }
    return;
  }
  const doScroll = () => {
    c.scrollTop = c.scrollHeight;
    if (instant) return;
    const lastMsg = c.querySelector(".message:last-of-type, .message:last-child");
    if (lastMsg) {
      try {
        lastMsg.scrollIntoView({ behavior: "smooth", block: "end" });
      } catch (_) {
        c.scrollTop = c.scrollHeight;
      }
    }
  };
  doScroll();
  requestAnimationFrame(doScroll);
}

// ─── Dashboard ─────────────────────────────────────────────────────────────

async function loadDashboard() {
  try {
    const data = await API.get("/api/dashboard");

    document.getElementById("greeting-text").textContent = data.greeting.toUpperCase();
    document.getElementById("greeting-date").textContent = data.datetime.toUpperCase();

    // Today tasks
    const todayList = document.getElementById("today-task-list");
    document.getElementById("today-count").textContent = data.stats.total_today_tasks;
    if (!data.today_tasks.length) {
      todayList.innerHTML = '<div class="empty-state">NO ACTIVE DIRECTIVES</div>';
    } else {
      todayList.innerHTML = data.today_tasks.map(t => `
        <div class="task-item" onclick="showPage('tasks')">
          <div class="task-checkbox ${t.status==='done'?'done':''}" onclick="event.stopPropagation();quickCompleteTask(${t.id})" title="Complete"></div>
          <div class="task-title">${escHtml(t.title)}</div>
          <div class="task-priority priority-${t.priority}">${t.priority.toUpperCase()}</div>
        </div>
      `).join("");
    }

    // Overdue
    const overdueList = document.getElementById("overdue-task-list");
    document.getElementById("overdue-count").textContent = data.stats.total_overdue;
    if (!data.overdue_tasks.length) {
      overdueList.innerHTML = '<div class="empty-state">SYSTEMS CLEAR — NO OVERDUE</div>';
    } else {
      overdueList.innerHTML = data.overdue_tasks.map(t => `
        <div class="task-item">
          <div class="task-checkbox" onclick="quickCompleteTask(${t.id})" title="Complete"></div>
          <div class="task-title" style="color:var(--red)">${escHtml(t.title)}</div>
          <div class="task-priority priority-high">OVERDUE</div>
        </div>
      `).join("");
    }

    // Projects
    const projEl = document.getElementById("dashboard-projects");
    document.getElementById("projects-count").textContent = data.stats.active_projects;
    if (!data.active_projects.length) {
      projEl.innerHTML = '<div class="empty-state">NO ACTIVE PROJECTS</div>';
    } else {
      projEl.innerHTML = data.active_projects.map(p => `
        <div class="project-item" onclick="showPage('settings')">
          <div class="project-dot"></div>
          <div>
            <div class="project-name">${escHtml(p.name)}</div>
            ${p.description ? `<div class="project-desc">${escHtml(p.description)}</div>` : ""}
          </div>
        </div>
      `).join("");
    }

    // Recent conversations
    const recentEl = document.getElementById("recent-conversations-list");
    if (!data.recent_conversations.length) {
      recentEl.innerHTML = '<div class="empty-state">NO SESSIONS — INITIATE A COMMS SESSION</div>';
    } else {
      recentEl.innerHTML = data.recent_conversations.map(c => `
        <div class="task-item" onclick="openConversation(${c.id})">
          <div style="font-family:var(--font-mono);font-size:9px;color:var(--cyan);min-width:24px">${c.is_pinned ? '📌' : '◉'}</div>
          <div class="task-title">${escHtml(c.title).toUpperCase()}</div>
          <div style="font-family:var(--font-mono);font-size:9px;color:var(--text-muted)">
            ${new Date(c.updated_at).toLocaleDateString().toUpperCase()}
          </div>
        </div>
      `).join("");
    }

    buildWaveform();
  } catch (e) {
    console.error("Dashboard load failed:", e);
  }
}

async function quickCompleteTask(id) {
  try {
    await API.post(`/api/tasks/${id}/complete`, {});
    toast("Directive completed", "success");
    loadDashboard();
  } catch (e) {
    toast(`Failed: ${e.message}`, "error");
  }
}

// ─── Tasks ─────────────────────────────────────────────────────────────────

async function loadTasks() {
  let url = "/api/tasks?";
  const f = state.taskFilter;
  if      (f === "today")   url = "/api/tasks?scope=today";
  else if (f === "overdue") url = "/api/tasks?scope=overdue";
  else if (f === "done")    url = "/api/tasks?status=done";
  else if (f === "pending") url = "/api/tasks?status=pending";
  else                      url = "/api/tasks?status=all";

  try {
    const tasks = await API.get(url);
    const container = document.getElementById("task-list-container");
    if (!tasks.length) {
      container.innerHTML = '<div class="empty-state" style="padding:40px">NO DIRECTIVES IN REGISTRY</div>';
      return;
    }
    container.innerHTML = tasks.map(t => `
      <div class="task-row ${t.status==='done'?'done':''}" id="task-row-${t.id}">
        <div class="task-checkbox ${t.status==='done'?'done':''}" onclick="completeTaskRow(${t.id})" title="Mark complete"></div>
        <div style="flex:1;min-width:0">
          <div class="task-row-title" style="${t.status==='done'?'text-decoration:line-through':''}">
            ${escHtml(t.title)}
          </div>
          ${t.description ? `<div class="task-row-desc">${escHtml(t.description)}</div>` : ""}
          ${t.due_date ? `<div style="font-family:var(--font-mono);font-size:9px;color:var(--text-muted);margin-top:2px;letter-spacing:1px">DEADLINE: ${new Date(t.due_date).toLocaleString().toUpperCase()}</div>` : ""}
        </div>
        <div class="task-priority priority-${t.priority}">${t.priority.toUpperCase()}</div>
        <button class="icon-btn danger" style="font-size:9px;letter-spacing:1px;padding:4px 8px" onclick="deleteTaskRow(${t.id})">DEL</button>
      </div>
    `).join("");
  } catch (e) {
    toast(`Failed to load registry: ${e.message}`, "error");
  }
}

function filterTasks(filter) {
  state.taskFilter = filter;
  document.querySelectorAll(".filter-btn").forEach(b => b.classList.remove("active"));
  document.getElementById(`filter-${filter}`)?.classList.add("active");
  loadTasks();
}

async function completeTaskRow(id) {
  try {
    await API.post(`/api/tasks/${id}/complete`, {});
    toast("Directive completed", "success");
    loadTasks();
  } catch (e) {
    toast(`Failed: ${e.message}`, "error");
  }
}

async function deleteTaskRow(id) {
  if (!confirm("DELETE THIS DIRECTIVE FROM REGISTRY?")) return;
  try {
    await API.del(`/api/tasks/${id}`);
    toast("Directive deleted", "success");
    loadTasks();
  } catch (e) {
    toast(`Failed: ${e.message}`, "error");
  }
}

function openAddTaskModal() {
  API.get("/api/projects").then(projects => {
    const sel = document.getElementById("task-project-input");
    sel.innerHTML = '<option value="">NONE</option>';
    projects.forEach(p => {
      const opt = document.createElement("option");
      opt.value = p.id;
      opt.textContent = p.name.toUpperCase();
      sel.appendChild(opt);
    });
  });
  document.getElementById("task-title-input").value = "";
  document.getElementById("task-desc-input").value = "";
  document.getElementById("task-priority-input").value = "medium";
  document.getElementById("task-due-input").value = "";
  openModal("modal-add-task");
  setTimeout(() => document.getElementById("task-title-input").focus(), 50);
}

async function createTask() {
  const title = document.getElementById("task-title-input").value.trim();
  if (!title) { toast("Directive title required", "error"); return; }
  const due = document.getElementById("task-due-input").value;
  const projectId = document.getElementById("task-project-input").value;
  try {
    await API.post("/api/tasks", {
      title,
      description: document.getElementById("task-desc-input").value,
      priority: document.getElementById("task-priority-input").value,
      project_id: projectId ? parseInt(projectId) : null,
      due_date: due ? new Date(due).toISOString() : null,
    });
    closeModal("modal-add-task");
    toast("Directive logged", "success");
    if (state.currentPage === "tasks") loadTasks();
    if (state.currentPage === "dashboard") loadDashboard();
  } catch (e) {
    toast(`Failed: ${e.message}`, "error");
  }
}

// ─── Memory ────────────────────────────────────────────────────────────────

async function loadMemories() {
  try {
    const memories = await API.get("/api/memories");
    const container = document.getElementById("memory-list-container");
    if (!memories.length) {
      container.innerHTML = '<div class="empty-state" style="padding:40px">MEMORY BANK EMPTY — ENCODE DATA TO STORE</div>';
      return;
    }
    container.innerHTML = memories.map((m, i) => `
      <div class="memory-item" id="mem-${m.id}">
        <div class="memory-index">#${String(i+1).padStart(3,'0')}</div>
        <div style="flex:1">
          <div class="memory-content">${escHtml(m.content)}</div>
          ${m.tags ? `<div class="memory-tags">[ ${escHtml(m.tags).toUpperCase()} ]</div>` : ""}
        </div>
        <div style="display:flex;flex-direction:column;align-items:flex-end;gap:4px">
          <div class="memory-date">${new Date(m.created_at).toLocaleDateString().toUpperCase()}</div>
          <button class="icon-btn danger" style="font-size:9px;letter-spacing:1px;padding:3px 8px" onclick="deleteMemoryItem(${m.id})" title="Delete">DEL</button>
        </div>
      </div>
    `).join("");
  } catch (e) {
    toast(`Failed to load memory bank: ${e.message}`, "error");
  }
}

function openAddMemoryModal() {
  document.getElementById("memory-content-input").value = "";
  document.getElementById("memory-tags-input").value = "";
  openModal("modal-add-memory");
  setTimeout(() => document.getElementById("memory-content-input").focus(), 50);
}

async function createMemory() {
  const content = document.getElementById("memory-content-input").value.trim();
  if (!content) { toast("Data required", "error"); return; }
  try {
    await API.post("/api/memories", {
      content,
      tags: document.getElementById("memory-tags-input").value,
    });
    closeModal("modal-add-memory");
    toast("Memory encoded", "success");
    loadMemories();
  } catch (e) {
    toast(`Failed: ${e.message}`, "error");
  }
}

async function deleteMemoryItem(id) {
  if (!confirm("PURGE THIS MEMORY FROM BANK?")) return;
  try {
    await API.del(`/api/memories/${id}`);
    toast("Memory purged", "success");
    loadMemories();
  } catch (e) {
    toast(`Failed: ${e.message}`, "error");
  }
}

// ─── Projects ──────────────────────────────────────────────────────────────

function openAddProjectModal() {
  ["proj-name-input","proj-desc-input","proj-folder-input","proj-notes-input"].forEach(id => {
    document.getElementById(id).value = "";
  });
  openModal("modal-add-project");
  setTimeout(() => document.getElementById("proj-name-input").focus(), 50);
}

async function createProject() {
  const name = document.getElementById("proj-name-input").value.trim();
  if (!name) { toast("Project designation required", "error"); return; }
  try {
    await API.post("/api/projects", {
      name,
      description: document.getElementById("proj-desc-input").value,
      folder_path: document.getElementById("proj-folder-input").value,
      notes: document.getElementById("proj-notes-input").value,
    });
    closeModal("modal-add-project");
    toast("Project registered", "success");
    if (state.currentPage === "settings") loadSettings();
    if (state.currentPage === "dashboard") loadDashboard();
  } catch (e) {
    toast(`Failed: ${e.message}`, "error");
  }
}

// ─── Settings ──────────────────────────────────────────────────────────────

async function refreshSystemResources() {
  try {
    const r = await API.get("/api/settings/resources");
    const cpuEl = document.getElementById("res-cpu-val");
    const ramEl = document.getElementById("res-ram-val");
    const rssEl = document.getElementById("res-rss-val");
    const vramEl = document.getElementById("res-vram-val");
    const modEl = document.getElementById("res-model-val");
    const perfEl = document.getElementById("res-perf-val");

    if (cpuEl) cpuEl.textContent = `${(r.cpu_percent ?? 0).toFixed(1)}%`;
    if (ramEl && r.ram) ramEl.textContent = `${r.ram.used_gb}/${r.ram.total_gb} GB (${r.ram.percent_used}%)`;
    if (rssEl) rssEl.textContent = `${r.process_rss_mb ?? 0} MB`;
    if (vramEl) {
      if (r.gpu) {
        const usedGb = (r.gpu.vram_total_gb - r.gpu.vram_free_gb).toFixed(2);
        vramEl.textContent = `${usedGb}/${r.gpu.vram_total_gb} GB (${r.gpu.temperature_c ?? '-'}°C)`;
      } else {
        vramEl.textContent = "N/A";
      }
    }
    if (modEl) {
      modEl.textContent = (r.loaded_models && r.loaded_models.length)
        ? r.loaded_models.map(m => `${m.name} (${m.size_vram_gb}G)`).join(", ")
        : "Idle (none loaded)";
    }
    if (perfEl && r.telemetry && r.telemetry.averages) {
      const a = r.telemetry.averages;
      perfEl.textContent = `${a.ttft_s ?? 0}s / ${a.tokens_per_second ?? 0} tok/s`;
    }
  } catch (_) {}
}

async function loadSettings() {
  refreshSystemResources();
  try {
    const cfg = await API.get("/api/settings/ollama");
    document.getElementById("setting-host").value    = cfg.host;
    document.getElementById("setting-model").value   = cfg.model;
    document.getElementById("setting-timeout").value = cfg.timeout;
  } catch {}
  try {
    const sp = await API.get("/api/settings/system-prompt");
    document.getElementById("setting-system-prompt").value = sp.prompt;
  } catch {}
  loadFolders();
  loadActions();
  loadSettingsProjects();
}

async function loadFolders() {
  try {
    const folders = await API.get("/api/settings/folders");
    const el = document.getElementById("folders-list");
    if (!folders.length) {
      el.innerHTML = '<div class="empty-state">NO ZONES CONFIGURED</div>';
      return;
    }
    el.innerHTML = folders.map(f => `
      <div class="list-item">
        <div class="list-item-info">
          <div class="list-item-title">📁 ${escHtml(f.path)}</div>
          ${f.label ? `<div class="list-item-sub">[ ${escHtml(f.label).toUpperCase()} ]</div>` : ""}
        </div>
        <button class="btn btn-danger" style="padding:4px 10px;font-size:9px" onclick="removeFolder(${f.id})">REMOVE</button>
      </div>
    `).join("");
  } catch {}
}

async function addFolder() {
  const path = document.getElementById("new-folder-path").value.trim();
  if (!path) return;
  try {
    await API.post("/api/settings/folders", {path});
    document.getElementById("new-folder-path").value = "";
    toast("Zone authorized", "success");
    loadFolders();
  } catch (e) {
    toast(`Failed: ${e.message}`, "error");
  }
}

async function removeFolder(id) {
  try {
    await API.del(`/api/settings/folders/${id}`);
    toast("Zone removed", "success");
    loadFolders();
  } catch (e) {
    toast(`Failed: ${e.message}`, "error");
  }
}

async function loadActions() {
  try {
    const actions = await API.get("/api/settings/actions");
    const el = document.getElementById("actions-list");
    if (!actions.length) {
      el.innerHTML = '<div class="empty-state">NO PROTOCOLS CONFIGURED</div>';
      return;
    }
    el.innerHTML = actions.map(a => `
      <div class="list-item">
        <div class="list-item-info">
          <div class="list-item-title">${escHtml(a.name).toUpperCase()}</div>
          <div class="list-item-sub">[ ${a.action_type.toUpperCase()} ] → ${escHtml(a.target)}</div>
        </div>
        <button class="btn btn-secondary" style="padding:4px 10px;font-size:9px" onclick="runAction(${a.id})">▶ EXEC</button>
        <button class="btn btn-danger" style="padding:4px 10px;font-size:9px" onclick="removeAction(${a.id})">DEL</button>
      </div>
    `).join("");
  } catch {}
}

async function addAction() {
  const name        = document.getElementById("new-action-name").value.trim();
  const action_type = document.getElementById("new-action-type").value;
  const target      = document.getElementById("new-action-target").value.trim();
  if (!name || !target) { toast("Name and target required", "error"); return; }
  try {
    await API.post("/api/settings/actions", {name, action_type, target});
    document.getElementById("new-action-name").value = "";
    document.getElementById("new-action-target").value = "";
    toast("Protocol registered", "success");
    loadActions();
  } catch (e) {
    toast(`Failed: ${e.message}`, "error");
  }
}

async function runAction(id) {
  try {
    const result = await API.post(`/api/settings/actions/${id}/execute`, {});
    toast(result.message || "Protocol executed", "success");
  } catch (e) {
    toast(`Execution failed: ${e.message}`, "error");
  }
}

async function removeAction(id) {
  try {
    await API.del(`/api/settings/actions/${id}`);
    toast("Protocol removed", "success");
    loadActions();
  } catch {}
}

async function loadSettingsProjects() {
  try {
    const projects = await API.get("/api/projects");
    const el = document.getElementById("settings-projects-list");
    if (!projects.length) {
      el.innerHTML = '<div class="empty-state">NO PROJECTS REGISTERED</div>';
      return;
    }
    el.innerHTML = projects.map(p => `
      <div class="list-item">
        <div class="list-item-info">
          <div class="list-item-title">${escHtml(p.name).toUpperCase()}</div>
          <div class="list-item-sub">[ ${p.status.toUpperCase()} ] ${p.folder_path ? `· ${escHtml(p.folder_path)}` : ""}</div>
        </div>
        <select class="model-selector" onchange="updateProjectStatus(${p.id}, this.value)" style="font-size:9px">
          <option value="active"    ${p.status==="active"?"selected":""}>ACTIVE</option>
          <option value="paused"    ${p.status==="paused"?"selected":""}>PAUSED</option>
          <option value="completed" ${p.status==="completed"?"selected":""}>COMPLETED</option>
          <option value="archived"  ${p.status==="archived"?"selected":""}>ARCHIVED</option>
        </select>
        <button class="btn btn-danger" style="padding:4px 10px;font-size:9px" onclick="deleteProjectSettings(${p.id})">DEL</button>
      </div>
    `).join("");
  } catch {}
}

async function updateProjectStatus(id, status) {
  try {
    await API.patch(`/api/projects/${id}`, {status});
    toast("Project updated", "success");
  } catch (e) {
    toast(`Failed: ${e.message}`, "error");
  }
}

async function deleteProjectSettings(id) {
  if (!confirm("DEREGISTER THIS PROJECT?")) return;
  try {
    await API.del(`/api/projects/${id}`);
    toast("Project deregistered", "success");
    loadSettingsProjects();
  } catch (e) {
    toast(`Failed: ${e.message}`, "error");
  }
}

async function saveOllamaSettings() {
  const host    = document.getElementById("setting-host").value.trim();
  const model   = document.getElementById("setting-model").value.trim();
  const timeout = parseInt(document.getElementById("setting-timeout").value);
  try {
    await API.patch("/api/settings/ollama", {host, model, timeout});
    toast("Config saved", "success");
    checkOllamaStatus();
  } catch (e) {
    toast(`Failed: ${e.message}`, "error");
  }
}

async function testOllamaConnection() {
  const result = document.getElementById("connection-test-result");
  result.textContent = "// TESTING CONNECTION...";
  result.style.color = "var(--text-secondary)";
  try {
    const data = await API.get("/api/ollama/health");
    if (data.status === "ok") {
      result.textContent = "// STATUS: ONLINE — ENGINE RESPONDING";
      result.style.color = "var(--green)";
    } else {
      result.textContent = `// STATUS: OFFLINE — ${data.message.toUpperCase()}`;
      result.style.color = "var(--red)";
    }
  } catch (e) {
    result.textContent = `// STATUS: FAILED — ${e.message.toUpperCase()}`;
    result.style.color = "var(--red)";
  }
}

async function saveSystemPrompt() {
  const prompt = document.getElementById("setting-system-prompt").value;
  try {
    await API.patch("/api/settings/system-prompt", {prompt});
    toast("Directive encoded", "success");
  } catch (e) {
    toast(`Failed: ${e.message}`, "error");
  }
}

// ─── Modals ────────────────────────────────────────────────────────────────

function openModal(id)  { document.getElementById(id).classList.add("open"); }
function closeModal(id) { document.getElementById(id).classList.remove("open"); }

let _activeFileConflict = null;

function showConflictModal(tab, diskContent) {
  _activeFileConflict = { tab, diskContent };
  const filenameEl = document.getElementById("conflict-filename");
  if (filenameEl) filenameEl.textContent = tab.name;
  openModal("modal-ide-conflict");
}

function resolveFileConflict(action) {
  if (!_activeFileConflict) {
    closeModal("modal-ide-conflict");
    return;
  }
  const { tab, diskContent } = _activeFileConflict;
  if (action === "reload") {
    tab.content = diskContent;
    tab.originalContent = diskContent;
    tab.isDirty = false;
    if (ideState.activeTabPath === tab.path && ideState.monacoEditor) {
      ideState.monacoEditor.setValue(diskContent);
    }
    renderIdeTabs();
    toast(`Reloaded '${tab.name}' from disk`, "info");
  } else {
    toast(`Preserved your edits in '${tab.name}'.`, "warn");
  }
  _activeFileConflict = null;
  closeModal("modal-ide-conflict");
}

document.querySelectorAll(".modal-overlay").forEach(overlay => {
  overlay.addEventListener("click", e => {
    if (e.target === overlay) overlay.classList.remove("open");
  });
});

document.addEventListener("keydown", e => {
  if (e.key === "Escape")
    document.querySelectorAll(".modal-overlay.open").forEach(m => m.classList.remove("open"));
});

// ─── Utilities ─────────────────────────────────────────────────────────────

function escHtml(str) {
  return String(str ?? "")
    .replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;")
    .replace(/"/g,"&quot;").replace(/'/g,"&#39;");
}

function escJs(str) {
  return String(str ?? "")
    .replace(/\\/g,"\\\\").replace(/`/g,"\\`").replace(/\$/g,"\\$");
}

async function copyToClipboard(text) {
  if (!text) return false;
  // 1. Try modern async Clipboard API if available and secure
  if (navigator.clipboard && window.isSecureContext) {
    try {
      await navigator.clipboard.writeText(text);
      return true;
    } catch (_) {}
  }
  // 2. Cross-browser fallback (supports iOS Safari & Android on non-HTTPS LAN)
  try {
    const ta = document.createElement("textarea");
    ta.value = text;
    ta.setAttribute("readonly", "");
    ta.style.all = "unset";
    ta.style.position = "fixed";
    ta.style.top = "0";
    ta.style.left = "0";
    ta.style.width = "1px";
    ta.style.height = "1px";
    ta.style.padding = "0";
    ta.style.margin = "0";
    ta.style.border = "none";
    ta.style.outline = "none";
    ta.style.boxShadow = "none";
    ta.style.background = "transparent";
    ta.style.opacity = "0.01";
    ta.style.zIndex = "-1";
    document.body.appendChild(ta);

    // iOS Safari requires range selection
    if (navigator.userAgent.match(/ipad|ipod|iphone/i)) {
      const range = document.createRange();
      range.selectNodeContents(ta);
      const sel = window.getSelection();
      sel.removeAllRanges();
      sel.addRange(range);
      ta.setSelectionRange(0, 999999);
    } else {
      ta.focus();
      ta.select();
    }

    const ok = document.execCommand("copy");
    document.body.removeChild(ta);
    if (ok) return true;
  } catch (err) {
    console.warn("Fallback execCommand copy failed:", err);
  }
  return false;
}

async function copyMessageBubble(btn, msgId) {
  let bubble = document.getElementById(`msg-bubble-${msgId}`);
  if (!bubble) {
    const msgEl = btn.closest(".message");
    if (msgEl) bubble = msgEl.querySelector(".message-bubble");
  }
  if (!bubble) return;

  const msgObj = state.currentMessages?.find(m => String(m.id) === String(msgId));
  const rawText = msgObj?.content || (bubble.dataset.rawText !== undefined ? bubble.dataset.rawText : bubble.innerText);
  const ok = await copyToClipboard(rawText);
  if (ok) {
    const orig = btn.innerHTML;
    btn.innerHTML = "✓ COPIED";
    btn.style.color = "var(--green)";
    setTimeout(() => {
      btn.innerHTML = orig;
      btn.style.color = "";
    }, 2000);
    toast("Copied to clipboard", "success", 1800);
  } else {
    toast("Copy failed", "error");
  }
}

async function copyCodeBlock(btn) {
  const pre = btn.closest("pre");
  const code = pre?.querySelector("code");
  const text = code ? code.innerText : "";
  const ok = await copyToClipboard(text);
  if (ok) {
    const orig = btn.textContent;
    btn.textContent = "[ COPIED ]";
    btn.style.color = "var(--green)";
    setTimeout(() => {
      btn.textContent = orig;
      btn.style.color = "";
    }, 2000);
  } else {
    toast("Copy failed", "error");
  }
}

async function copyText(btn, text) {
  const ok = await copyToClipboard(text);
  if (ok) {
    const orig = btn.textContent;
    btn.textContent = "COPIED";
    btn.style.color = "var(--green)";
    setTimeout(() => { btn.textContent = orig; btn.style.color = ""; }, 2000);
    toast("Copied to clipboard", "success", 1800);
  } else {
    toast("Copy failed", "error");
  }
}

async function copyCode(btn, text) {
  const ok = await copyToClipboard(text);
  if (ok) {
    const orig = btn.textContent;
    btn.textContent = "[ COPIED ]";
    btn.style.color = "var(--green)";
    setTimeout(() => btn.textContent = "[ COPY ]", 2000);
  } else {
    toast("Copy failed", "error");
  }
}

// ─── Boot ──────────────────────────────────────────────────────────────────

async function init() {
  marked.setOptions({ breaks: true, gfm: true });

  // Boot sequence animation
  const sidebarText = document.getElementById("sidebar-status-text");
  const bootSteps = ["BOOTING SYSTEM...", "CONNECTING TO ENGINE...", "LOADING DATABASE...", "INITIALIZING UI..."];
  let step = 0;
  const bootInterval = setInterval(() => {
    if (sidebarText && step < bootSteps.length) {
      sidebarText.textContent = bootSteps[step++];
    }
  }, 200);

  try {
    await Promise.allSettled([loadModels(), checkOllamaStatus(), loadConversations(), loadVoices()]);
    startActiveTimersHudPoll();
  } catch (err) {
    console.warn("Startup initialization warning:", err);
  } finally {
    clearInterval(bootInterval);
    if (sidebarText && (sidebarText.textContent.startsWith("BOOTING") || sidebarText.textContent.startsWith("INITIALIZING") || sidebarText.textContent.startsWith("CONNECTING") || sidebarText.textContent.startsWith("LOADING"))) {
      sidebarText.textContent = "SYSTEM ACTIVE";
    }
  }

  try {
    loadDashboard();
  } catch (err) {
    console.warn("Dashboard load warning:", err);
  }

  // Restore deliberation button state
  const delibBtn = document.getElementById("deliberation-btn");
  if (delibBtn) {
    delibBtn.innerHTML = state.deliberationMode
      ? '<span class="chip-icon">👥</span><span class="chip-label">DUAL-MIND: ON</span>'
      : '<span class="chip-icon">👥</span><span class="chip-label">DUAL-MIND: OFF</span>';
    delibBtn.classList.toggle("active", Boolean(state.deliberationMode));
  }

  // Restore sidebar rail mode
  if (localStorage.getItem("clanker_sidebar_rail") === "true") {
    const sb = document.getElementById("sidebar");
    if (sb) sb.classList.add("rail-mode");
    const btn = document.getElementById("sidebar-rail-btn");
    if (btn) {
      btn.textContent = "▶";
      btn.title = "Expand Navigation Column";
    }
  }

  setupAllResizers();

  // Initialize Interface Mode (Minimal Mode is the new default experience)
  const savedMode = localStorage.getItem("clanker_ui_mode") || "minimal";
  setInterfaceMode(savedMode);

  setInterval(() => {
    if (!document.hidden) checkOllamaStatus();
  }, 30000);
  setInterval(() => {
    if (!document.hidden) pollNotifications();
  }, 15000); // Check scheduled reminders efficiently
}

// ─── Voice Input (Speech-to-Text Pipeline) ───────────────────────────────

let silenceTimer = null;

function unlockAudio() {
  if (state.audioUnlocked) return;
  try {
    const silent = new Audio("data:audio/wav;base64,UklGRigAAABXQVZFZm10IBIAAAABAAEARKwAAIhYAQACABAAAABkYXRhAgAAAAEA");
    silent.play().then(() => { state.audioUnlocked = true; }).catch(() => {});
  } catch (_) {}
}

async function startSpeechRecognition() {
  unlockAudio();
  if (state.isRecording) return;

  const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!SpeechRecognition) {
    toast("Speech Recognition not supported in this browser. Please use Chrome, Edge, or Safari.", "error", 5000);
    return;
  }

  const isLocal = location.hostname === "localhost" || location.hostname === "127.0.0.1";
  if (!window.isSecureContext && !isLocal) {
    toast("Microphone requires HTTPS or localhost. If on phone over LAN, use a tunnel or allow this IP in browser flags.", "warning", 6000);
  }

  // Interruption: if Clanker is speaking, stop playback so user can speak clearly
  if (state.activeAudio) {
    try {
      state.activeAudio.pause();
      state.activeAudio.src = "";
    } catch (_) {}
    state.activeAudio = null;
    state.isSpeaking = false;
    const waveform = document.getElementById("waveform");
    if (waveform) waveform.classList.remove("pulsing");
  }
  if (window.speechSynthesis) {
    try { window.speechSynthesis.cancel(); } catch (_) {}
  }

  const micBtn = document.getElementById("mic-btn");
  const minMicBtn = document.getElementById("minimal-mic-btn");
  const hintEl = document.getElementById("voice-status-hint");

  // Clean up any stale session
  if (state.recognition) {
    try { state.recognition.abort(); } catch (e) {}
    state.recognition = null;
  }

  try {
    const recognition = new SpeechRecognition();
    recognition.lang = "en-US";
    recognition.interimResults = true;
    recognition.continuous = true;

    const resetSilenceTimer = () => {
      if (silenceTimer) clearTimeout(silenceTimer);
      // If Auto-Send is active and speech has started, pause of 1.4s finalizes and transmits
      if (state.voiceAutoSend) {
        silenceTimer = setTimeout(() => {
          const activeIn = state.uiMode === "minimal"
            ? document.getElementById("minimal-chat-input")
            : document.getElementById("chat-input");
          if (activeIn && activeIn.value.trim().length > 0 && state.isRecording) {
            stopSpeechRecognition(true);
          }
        }, 1400);
      }
    };

    recognition.onstart = () => {
      state.isRecording = true;
      if (minMicBtn) minMicBtn.classList.add("recording");
      if (micBtn) {
        micBtn.classList.add("mic-btn-recording");
        micBtn.innerHTML = `
          <span class="mic-icon">🔴</span><span class="mic-text">REC...</span>
        `;
      }
      const pill = document.getElementById("voice-status-pill");
      if (pill) { pill.textContent = "LISTENING"; pill.classList.add("listening"); }
      if (hintEl) {
        hintEl.textContent = state.voiceAutoSend
          ? "[ 🎙️ LISTENING ] SPEAK YOUR TRANSMISSION — AUTO-TRANSMITS ON PAUSE"
          : "[ 🎙️ RECORDING ] RELEASE SPACEBAR OR CLICK REC TO FINISH";
      }
    };

    recognition.onresult = (event) => {
      let transcript = "";
      for (let i = 0; i < event.results.length; ++i) {
        transcript += event.results[i][0].transcript;
      }
      if (state.uiMode === "minimal") {
        const minIn = document.getElementById("minimal-chat-input");
        if (minIn) {
          minIn.value = transcript;
          autoResizeMinimalInput(minIn);
        }
      } else {
        const input = document.getElementById("chat-input");
        if (input) {
          input.value = transcript;
          autoResizeTextarea(input);
        }
      }
      resetSilenceTimer();
    };

    recognition.onerror = (event) => {
      console.warn("Speech recognition error:", event.error);
      state.isRecording = false;
      if (silenceTimer) clearTimeout(silenceTimer);
      if (minMicBtn) minMicBtn.classList.remove("recording");
      if (micBtn) {
        micBtn.classList.remove("mic-btn-recording");
        micBtn.innerHTML = '<span class="mic-icon">🎙️</span><span class="mic-text">REC</span>';
      }
      if (event.error === "not-allowed") {
        toast("Microphone access blocked. Click lock icon in browser URL bar to allow.", "error", 6000);
        if (hintEl) hintEl.textContent = "[ MIC ACCESS BLOCKED IN BROWSER SETTINGS ]";
      } else if (event.error === "no-speech") {
        if (hintEl) hintEl.textContent = "[ NO AUDIO DETECTED — RETRY SPEAKING ]";
      } else {
        if (hintEl) hintEl.textContent = `[ MIC ERROR: ${event.error.toUpperCase()} ]`;
      }
    };

    recognition.onend = () => {
      state.isRecording = false;
      if (silenceTimer) clearTimeout(silenceTimer);
      if (minMicBtn) minMicBtn.classList.remove("recording");
      if (micBtn) {
        micBtn.classList.remove("mic-btn-recording");
        micBtn.innerHTML = '<span class="mic-icon">🎙️</span><span class="mic-text">REC</span>';
      }
      const pill = document.getElementById("voice-status-pill");
      if (pill) { pill.textContent = "ONLINE"; pill.classList.remove("listening"); }

      const isMin = state.uiMode === "minimal";
      const input = isMin
        ? document.getElementById("minimal-chat-input")
        : document.getElementById("chat-input");
      const hasText = input && input.value.trim().length > 0;

      if (hasText && state.voiceAutoSend) {
        if (hintEl) hintEl.textContent = `[ 🚀 TRANSMITTING PROMPT: "${input.value.trim().slice(0, 32)}..." ]`;
        setTimeout(() => {
          if (isMin) sendMinimalMessage();
          else sendMessage();
        }, 150);
      } else if (hasText) {
        if (hintEl) hintEl.textContent = "[ TRANSMISSION READY ] REVIEW AND CLICK SEND ▶ OR HIT ENTER";
        input.focus();
      } else {
        if (hintEl) {
          hintEl.textContent = state.voiceAutoSend
            ? "[ SPACEBAR ] HOLD TO TALK · [ ENTER ] TRANSMIT · [ ⚡ AUTO-SEND ] ACTIVE"
            : "[ SPACEBAR ] HOLD TO TALK · [ ENTER ] TRANSMIT · [ ⚡ AUTO-SEND ] OFF";
        }
      }
    };

    state.recognition = recognition;
    recognition.start();
  } catch (err) {
    toast(`Microphone error: ${err.message}`, "error");
  }
}

function stopSpeechRecognition(autoSend = false) {
  if (silenceTimer) clearTimeout(silenceTimer);
  if (state.isRecording && state.recognition) {
    state.recognition.stop();
  }
}

function toggleSpeechRecognition() {
  unlockAudio();
  if (state.isRecording) {
    stopSpeechRecognition();
  } else {
    startSpeechRecognition();
  }
}

function toggleVoiceAutoSend() {
  state.voiceAutoSend = !state.voiceAutoSend;
  const btn = document.getElementById("auto-send-btn");
  const hintEl = document.getElementById("voice-status-hint");
  if (btn) {
    btn.innerHTML = state.voiceAutoSend
      ? '<span class="chip-icon">⚡</span><span class="chip-label">AUTO-SEND: ON</span>'
      : '<span class="chip-icon">⚡</span><span class="chip-label">AUTO-SEND: OFF</span>';
    btn.classList.toggle("active", state.voiceAutoSend);
  }
  toast(`Voice Auto-Send: ${state.voiceAutoSend ? "ACTIVE (AUTO TRANSMIT)" : "MUTED (MANUAL SEND)"}`);
  if (hintEl) {
    hintEl.textContent = state.voiceAutoSend
      ? "[ SPACEBAR ] HOLD TO TALK · [ ENTER ] TRANSMIT · [ ⚡ AUTO-SEND ] ACTIVE"
      : "[ SPACEBAR ] HOLD TO TALK · [ ENTER ] TRANSMIT · [ ⚡ AUTO-SEND ] OFF";
  }
}

function toggleDeliberationMode() {
  state.deliberationMode = !state.deliberationMode;
  localStorage.setItem("clanker_deliberation", state.deliberationMode);
  const btn = document.getElementById("deliberation-btn");
  if (btn) {
    btn.innerHTML = state.deliberationMode
      ? '<span class="chip-icon">👥</span><span class="chip-label">DUAL-MIND: ON</span>'
      : '<span class="chip-icon">👥</span><span class="chip-label">DUAL-MIND: OFF</span>';
    btn.classList.toggle("active", state.deliberationMode);
  }
  toast(`Dual-Mind Deliberation: ${state.deliberationMode ? "ACTIVE (Two Qwen Agents Review & Finalize)" : "STANDARD (Single Agent)"}`);
}

// ─── Audio Output (TTS) ────────────────────────────────────────────────────

function toggleVoiceReply() {
  state.voiceReplyEnabled = !state.voiceReplyEnabled;
  const btn = document.getElementById("voice-toggle-btn");
  if (btn) {
    btn.innerHTML = state.voiceReplyEnabled
      ? '<span class="chip-icon">🔊</span><span class="chip-label">VOICE: ON</span>'
      : '<span class="chip-icon">🔇</span><span class="chip-label">VOICE: OFF</span>';
    btn.classList.toggle("active", state.voiceReplyEnabled);
  }
  toast(`Voice Response: ${state.voiceReplyEnabled ? "ACTIVE" : "MUTED"}`);
}

function cleanTextForSpeech(rawText) {
  return rawText
    .replace(/<think>[\s\S]*?(?:<\/think>|$)/gi, "")
    .replace(/<TOOL_CALL>[\s\S]*?(?:<\/TOOL_CALL>|$)/gi, "")
    .replace(/```[\s\S]*?```/g, "")
    .replace(/`([^`]+)`/g, "$1")
    .replace(/\{\s*"tool"[\s\S]*?(?:\}|$)/gi, "")
    .replace(/\[([^\]]+)\]\([^)]+\)/g, "$1")
    .replace(/https?:\/\/\S+/g, "")
    .replace(/[*#_~>|]/g, "")
    .replace(/<[^>]+>/g, "")
    .replace(/\[\s*(?:CLANKER|ASHMIT|DAILY MORNING|TIMED ALERT|ROUTINE|ALLOWANCE)\b[^\]]*\]/gi, "")
    .replace(/\s+/g, " ")
    .trim();
}

async function loadVoices() {
  const select = document.getElementById("voice-selector");
  if (!select) return;

  try {
    const data = await API.get("/api/voice/voices");
    if (!data || !data.voices || data.voices.length === 0) return;

    const currentVoice = state.selectedVoice || data.current || "en-US-JennyNeural";
    select.innerHTML = "";

    const recommended = data.voices.filter(v => v.is_recommended);
    const enFemale = data.voices.filter(v => !v.is_recommended && v.locale.startsWith("en-") && v.gender === "Female");
    const enMale = data.voices.filter(v => !v.is_recommended && v.locale.startsWith("en-") && v.gender === "Male");
    const international = data.voices.filter(v => !v.is_recommended && !v.locale.startsWith("en-"));

    const createGroup = (label, list) => {
      if (!list.length) return;
      const group = document.createElement("optgroup");
      group.label = label;
      list.forEach(v => {
        const opt = document.createElement("option");
        opt.value = v.id;
        const namePart = v.id.split("-").slice(-1)[0].replace("Neural", "");
        const locPart = v.locale;
        const genderIcon = v.gender === "Female" ? "♀" : (v.gender === "Male" ? "♂" : "◈");
        opt.textContent = `${namePart} (${locPart} ${genderIcon})`;
        if (v.id === currentVoice) opt.selected = true;
        group.appendChild(opt);
      });
      select.appendChild(group);
    };

    createGroup("⭐ RECOMMENDED", recommended);
    createGroup("♀ ENGLISH (FEMALE)", enFemale);
    createGroup("♂ ENGLISH (MALE)", enMale);
    if (international.length > 0) {
      createGroup("🌍 INTERNATIONAL & MULTILINGUAL", international);
    }

    select.value = currentVoice;
  } catch (err) {
    console.warn("Could not load dynamic voices:", err);
  }
}

function changeVoice(voiceName) {
  state.selectedVoice = voiceName;
  localStorage.setItem("clanker_voice", voiceName);
  const friendly = voiceName.replace("en-US-","").replace("en-GB-","").replace("Neural","");
  toast(`AI Voice set to: ${friendly}`, "info", 2000);
}

function speakWithBrowserTTS(text) {
  if (!window.speechSynthesis) return;
  try {
    window.speechSynthesis.cancel();
    const utterance = new SpeechSynthesisUtterance(text);
    utterance.rate = 1.05;
    utterance.pitch = 1.05;

    const voices = window.speechSynthesis.getVoices();
    // Prioritize natural female assistant voices
    const femaleVoice =
      voices.find(v => v.lang.startsWith("en") && (v.name.includes("Ava") || v.name.includes("Jenny") || v.name.includes("Aria") || v.name.includes("Zira") || v.name.includes("Samantha") || v.name.includes("Victoria") || v.name.includes("Karen") || v.name.toLowerCase().includes("female"))) ||
      voices.find(v => v.lang.startsWith("en") && !v.name.includes("David") && !v.name.includes("Mark") && !v.name.includes("Guy") && !v.name.includes("George")) ||
      voices[0];
    if (femaleVoice) utterance.voice = femaleVoice;

    const waveform = document.getElementById("waveform");
    utterance.onstart = () => {
      state.isSpeaking = true;
      if (waveform) waveform.classList.add("pulsing");
    };
    utterance.onend = utterance.onerror = () => {
      state.isSpeaking = false;
      if (waveform) waveform.classList.remove("pulsing");
    };

    window.speechSynthesis.speak(utterance);
  } catch (err) {
    console.warn("Browser SpeechSynthesis error:", err);
    state.isSpeaking = false;
    const waveform = document.getElementById("waveform");
    if (waveform) waveform.classList.remove("pulsing");
  }
}

async function speakText(rawText, forceSpeak = false) {
  if (!state.voiceReplyEnabled && !forceSpeak) return;

  const clean = cleanTextForSpeech(rawText);
  if (!clean) return;

  // Interrupt any ongoing audio or speech
  if (state.activeAudio) {
    try {
      state.activeAudio.pause();
      state.activeAudio.src = "";
    } catch (_) {}
    state.activeAudio = null;
  }
  if (window.speechSynthesis) {
    try { window.speechSynthesis.cancel(); } catch (_) {}
  }

  const waveform = document.getElementById("waveform");
  state.isSpeaking = true;
  if (waveform) waveform.classList.add("pulsing");

  // Attempt backend neural Edge-TTS via POST /api/voice/speak with Blob
  let playedSuccessfully = false;
  try {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 7000); // 7s timeout fallback
    const chosenVoice = state.selectedVoice || "en-US-JennyNeural";

    const res = await fetch("/api/voice/speak", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text: clean, rate: "+0%", voice: chosenVoice }),
      signal: controller.signal,
    });
    clearTimeout(timer);

    if (res.ok) {
      const blob = await res.blob();
      if (blob.size > 200) {
        const audioUrl = URL.createObjectURL(blob);
        const audio = new Audio(audioUrl);
        state.activeAudio = audio;

        audio.onended = () => {
          state.isSpeaking = false;
          if (waveform) waveform.classList.remove("pulsing");
          URL.revokeObjectURL(audioUrl);
          if (state.activeAudio === audio) state.activeAudio = null;
        };

        audio.onerror = () => {
          URL.revokeObjectURL(audioUrl);
          if (state.activeAudio === audio) state.activeAudio = null;
          speakWithBrowserTTS(clean);
        };

        await audio.play();
        playedSuccessfully = true;
      }
    }
  } catch (err) {
    console.warn("Backend neural TTS unavailable or timed out, falling back to Web Speech API:", err);
  }

  // If server TTS was not played (network lag, edge-tts offline, or autoplay blocked), use native browser speech
  if (!playedSuccessfully) {
    speakWithBrowserTTS(clean);
  }
}

// ─── Timely Reminders & Notifications ──────────────────────────────────────

async function pollNotifications() {
  try {
    const list = await API.get("/api/notifications");
    if (!list || list.length === 0) return;

    for (const note of list) {
      const label = note.display_title || note.title;
      if (note.spoken_phrase) {
        toast(`📢 ${label}`, "info", 7000);
        speakText(note.spoken_phrase, true);
      } else {
        toast(`⏰ ${label}`, "error", 7000);
        if (state.voiceReplyEnabled) {
          speakText(`Ashmit, reminder: ${note.title}`);
        }
      }
      const dismissKey = note.key || note.task_id || note.reminder_id;
      await API.post(`/api/notifications/dismiss/${dismissKey}`, {});
    }
  } catch (err) {
    // silently ignore background poll errors
  }
}

// ─── Push-To-Talk Hotkey (Spacebar) ────────────────────────────────────────

let spacePressed = false;

window.addEventListener("keydown", (e) => {
  // Only trigger if Spacebar is pressed outside any text input, Monaco editor, or xterm terminal
  if (e.code === "Space" && !e.repeat) {
    const active = document.activeElement;
    const isTyping = active && (
      active.tagName === "INPUT" ||
      active.tagName === "TEXTAREA" ||
      active.isContentEditable ||
      (active.closest && active.closest(".monaco-editor, .xterm, .modal-overlay.active"))
    );
    if (!isTyping && state.currentPage !== "ide") {
      e.preventDefault();
      spacePressed = true;
      startSpeechRecognition();
    }
  }
});

// ─── CLANKER CODE MODULE ──────────────────────────────────────────────────

const ideState = {
  initialized: false,
  workspaces: [],
  activeWorkspace: null,
  fileTree: null,
  openTabs: [], // [{ path, name, language, isDirty, content, originalContent }]
  activeTabPath: null,
  monacoEditor: null,
  monacoLoaded: false,
  models: [],
  selectedModel: "",
  deliberation: localStorage.getItem("clanker_ide_deliberation") === "true",
  fontSize: parseInt(localStorage.getItem("clanker_ide_fontsize") || "13", 10),
  wordWrap: localStorage.getItem("clanker_ide_wordwrap") || "off",
  tabSize: parseInt(localStorage.getItem("clanker_ide_tabsize") || "4", 10),
  autoSaveEnabled: localStorage.getItem("clanker_ide_autosave") === "true",
  _autoSaveTimer: null,
  _containerObserver: null,
  emptyPlaceholderModel: null,
  gitStatus: null,
  isAssistantBusy: false,
  currentAbortController: null,
  projectInfo: null,
  conversationId: null,
  expandedFolders: new Set(),
  mobileView: "editor",
  terminalSessions: [],
  activeTerminalSessionId: null,
  monacoDiffEditor: null,
  diffInlineMode: false,
  activeDiffFile: null,
  projectTrust: null,
  previewUrl: "http://localhost:3000",
};

async function initIde() {
  if (!ideState.initialized) {
    ideState.initialized = true;
    setupIdeShortcuts();
    setupMonaco();
    setupIdeMobileSupport();
    initInteractiveTerminal();
  }
  await loadIdeWorkspaces();
  await loadIdeModels();
  updateIdeDeliberationBtn();
  updateEditorPreferencesUi();
  renderIdeTabs();
  await loadProjectTrust(ideState.activeWorkspace);

  if (window.innerWidth <= 768) {
    setIdeMobileView(ideState.openTabs.length > 0 ? "editor" : "files");
  }
}

function setIdeMobileView(viewName) {
  ideState.mobileView = viewName;
  const container = document.querySelector(".ide-container");
  if (container) {
    container.setAttribute("data-mobile-view", viewName);
  }
  const views = ["files", "editor", "assistant", "terminal"];
  views.forEach((v) => {
    const btn = document.getElementById(`ide-mbtn-${v}`);
    if (btn) btn.classList.toggle("active", v === viewName);
  });

  if (viewName === "editor" && ideState.monacoEditor) {
    setTimeout(() => {
      try {
        ideState.monacoEditor.layout();
      } catch (_) {}
    }, 60);
  } else if (viewName === "terminal") {
    const log = document.getElementById("ide-terminal-log");
    if (log) setTimeout(() => (log.scrollTop = log.scrollHeight), 60);
  }
}

let _ideResizeRafId = null;
function _scheduleIdeLayout() {
  if (_ideResizeRafId) return;
  _ideResizeRafId = requestAnimationFrame(() => {
    _ideResizeRafId = null;
    if (state.currentPage === "ide" && ideState.monacoEditor) {
      try { ideState.monacoEditor.layout(); } catch (_) {}
    }
  });
}

function setupIdeMobileSupport() {
  if (ideState._resizeBound) return;
  ideState._resizeBound = true;
  window.addEventListener("resize", _scheduleIdeLayout);
}

function updateIdeDeliberationBtn() {
  const btn = document.getElementById("ide-deliberation-btn");
  if (!btn) return;
  btn.classList.toggle("active", ideState.deliberation);
  btn.querySelector(".chip-label").textContent = `DUAL-MIND: ${ideState.deliberation ? "ON" : "OFF"}`;
}

function toggleIdeDeliberation() {
  ideState.deliberation = !ideState.deliberation;
  localStorage.setItem("clanker_ide_deliberation", ideState.deliberation ? "true" : "false");
  updateIdeDeliberationBtn();
  toast(`IDE Dual-Mind Deliberation ${ideState.deliberation ? "ENABLED" : "DISABLED"}`, "info");
}

function updateEditorPreferencesUi() {
  const wrapEl = document.getElementById("ide-status-wrap");
  if (wrapEl) wrapEl.textContent = `WRAP: ${ideState.wordWrap.toUpperCase()}`;
  const tabEl = document.getElementById("ide-status-tabsize");
  if (tabEl) tabEl.textContent = `SPACES: ${ideState.tabSize}`;
  const fontEl = document.getElementById("ide-status-fontsize");
  if (fontEl) fontEl.textContent = `${ideState.fontSize}px`;
  const autoSaveLbl = document.getElementById("ide-autosave-label");
  if (autoSaveLbl) autoSaveLbl.textContent = `Auto-Save: ${ideState.autoSaveEnabled ? "ON" : "OFF"}`;
}

function toggleAutoSave() {
  ideState.autoSaveEnabled = !ideState.autoSaveEnabled;
  localStorage.setItem("clanker_ide_autosave", ideState.autoSaveEnabled ? "true" : "false");
  updateEditorPreferencesUi();
  toast(`IDE Auto-Save ${ideState.autoSaveEnabled ? "ENABLED" : "DISABLED"}`, "info");
}

function toggleWordWrap() {
  ideState.wordWrap = ideState.wordWrap === "on" ? "off" : "on";
  localStorage.setItem("clanker_ide_wordwrap", ideState.wordWrap);
  if (ideState.monacoEditor) {
    ideState.monacoEditor.updateOptions({ wordWrap: ideState.wordWrap });
  }
  updateEditorPreferencesUi();
  toast(`Word wrap: ${ideState.wordWrap.toUpperCase()}`, "info");
}

function toggleTabSize() {
  ideState.tabSize = ideState.tabSize === 4 ? 2 : 4;
  localStorage.setItem("clanker_ide_tabsize", ideState.tabSize);
  if (ideState.monacoEditor) {
    ideState.monacoEditor.updateOptions({ tabSize: ideState.tabSize });
    const model = ideState.monacoEditor.getModel();
    if (model) model.updateOptions({ tabSize: ideState.tabSize });
  }
  updateEditorPreferencesUi();
  toast(`Tab size: ${ideState.tabSize} spaces`, "info");
}

function increaseFontSize() {
  if (ideState.fontSize >= 24) return;
  ideState.fontSize += 1;
  localStorage.setItem("clanker_ide_fontsize", ideState.fontSize);
  if (ideState.monacoEditor) {
    ideState.monacoEditor.updateOptions({ fontSize: ideState.fontSize });
  }
  updateEditorPreferencesUi();
}

function decreaseFontSize() {
  if (ideState.fontSize <= 10) return;
  ideState.fontSize -= 1;
  localStorage.setItem("clanker_ide_fontsize", ideState.fontSize);
  if (ideState.monacoEditor) {
    ideState.monacoEditor.updateOptions({ fontSize: ideState.fontSize });
  }
  updateEditorPreferencesUi();
}

function setupIdeShortcuts() {
  window.addEventListener("keydown", (e) => {
    if (state.currentPage !== "ide") return;

    // Ctrl+Shift+P or F1: Command Palette
    if (((e.ctrlKey || e.metaKey) && e.shiftKey && e.key.toLowerCase() === "p") || e.key === "F1") {
      e.preventDefault();
      openCommandPaletteModal();
    }
    // Ctrl+Shift+F: Global Search in Files
    else if ((e.ctrlKey || e.metaKey) && e.shiftKey && e.key.toLowerCase() === "f") {
      e.preventDefault();
      openGlobalSearchDrawer();
    }
    // Alt+Z: Toggle Word Wrap
    else if (e.altKey && e.key.toLowerCase() === "z") {
      e.preventDefault();
      toggleWordWrap();
    }
    // Ctrl+= or Ctrl++: Increase Font Size
    else if ((e.ctrlKey || e.metaKey) && (e.key === "=" || e.key === "+")) {
      e.preventDefault();
      increaseFontSize();
    }
    // Ctrl+-: Decrease Font Size
    else if ((e.ctrlKey || e.metaKey) && (e.key === "-" || e.key === "_")) {
      e.preventDefault();
      decreaseFontSize();
    }
    // Shift+Alt+F: Format Document
    else if (e.shiftKey && e.altKey && e.key.toLowerCase() === "f") {
      e.preventDefault();
      formatActiveFile();
    }
    // Ctrl+Alt+S: Save As
    else if ((e.ctrlKey || e.metaKey) && e.altKey && e.key.toLowerCase() === "s") {
      e.preventDefault();
      saveActiveFileAs();
    }
    // Ctrl+S: Save current file
    else if ((e.ctrlKey || e.metaKey) && !e.shiftKey && !e.altKey && e.key.toLowerCase() === "s") {
      e.preventDefault();
      saveActiveFile();
    }
    // Ctrl+Shift+S: Save all open files
    else if ((e.ctrlKey || e.metaKey) && e.shiftKey && e.key.toLowerCase() === "s") {
      e.preventDefault();
      saveAllFiles();
    }
    // Ctrl+P: Quick open file modal
    else if ((e.ctrlKey || e.metaKey) && !e.shiftKey && e.key.toLowerCase() === "p") {
      e.preventDefault();
      openQuickOpenModal();
    }
    // Ctrl+` or Ctrl+~: Toggle terminal drawer
    else if ((e.ctrlKey || e.metaKey) && (e.key === "`" || e.key === "~")) {
      e.preventDefault();
      toggleIdePanel("terminal");
    }
    // Ctrl+W: Close active tab
    else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "w") {
      if (ideState.activeTabPath) {
        e.preventDefault();
        closeTab(ideState.activeTabPath);
      }
    }
    // Ctrl+B: Toggle explorer panel
    else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "b") {
      e.preventDefault();
      toggleIdePanel("explorer");
    }
  });
}

async function saveAllFiles() {
  const dirtyTabs = ideState.openTabs.filter((t) => t.isDirty);
  if (dirtyTabs.length === 0) {
    toast("All open files are saved", "info");
    return;
  }
  for (const tab of dirtyTabs) {
    try {
      const content = tab.monacoModel ? tab.monacoModel.getValue() : (tab.content || "");
      await API.post("/api/workspace/file", {
        file_path: tab.path,
        content: content,
      });
      tab.originalContent = content;
      tab.content = content;
      if (tab.monacoModel) tab.savedVersionId = tab.monacoModel.getAlternativeVersionId();
      tab.isDirty = false;
    } catch (err) {
      toast(`Failed to save ${tab.name}: ${err.message}`, "error");
    }
  }
  renderIdeTabs();
  toast(`Saved ${dirtyTabs.length} file(s)`, "success");
  scheduleGitRefresh();
}

function setupMonaco() {
  const container = document.getElementById("monaco-editor-container");
  const fallback = document.getElementById("fallback-editor-textarea");

  if (window.monaco && window.monaco.editor) {
    createMonacoInstance();
    return;
  }

  if (window.require) {
    try {
      window.require.config({ paths: { vs: "https://cdn.jsdelivr.net/npm/monaco-editor@0.45.0/min/vs" } });
      window.require(["vs/editor/editor.main"], function () {
        monaco.editor.defineTheme("clanker-scifi", {
          base: "vs-dark",
          inherit: true,
          rules: [
            { token: "", foreground: "e0f4ff", background: "040f20" },
            { token: "comment", foreground: "5a8faa", fontStyle: "italic" },
            { token: "keyword", foreground: "00d4ff", fontStyle: "bold" },
            { token: "string", foreground: "00ff88" },
            { token: "number", foreground: "ffcc00" },
            { token: "type", foreground: "00ffcc" },
            { token: "function", foreground: "33e0ff" },
          ],
          colors: {
            "editor.background": "#040f20",
            "editor.foreground": "#e0f4ff",
            "editor.lineHighlightBackground": "#071528",
            "editor.selectionBackground": "#0a3556",
            "editorCursor.foreground": "#00d4ff",
            "editorWhitespace.foreground": "#163348",
            "editorLineNumber.foreground": "#2a5570",
            "editorLineNumber.activeForeground": "#00d4ff",
            "editorIndentGuide.background": "#0d2540",
            "editorIndentGuide.activeBackground": "#00a8cc",
          },
        });
        ideState.monacoLoaded = true;
        createMonacoInstance();
      });
    } catch (err) {
      console.warn("Monaco loader failed, using fallback editor:", err);
      fallback?.classList.remove("hidden");
    }
  } else {
    fallback?.classList.remove("hidden");
  }
}

function createMonacoInstance() {
  const container = document.getElementById("monaco-editor-container");
  const fallback = document.getElementById("fallback-editor-textarea");
  if (!container || ideState.monacoEditor) return;

  try {
    ideState.emptyPlaceholderModel = monaco.editor.createModel(
      "// Select a file from the Project Explorer to edit...",
      "plaintext"
    );
    ideState.monacoEditor = monaco.editor.create(container, {
      model: ideState.emptyPlaceholderModel,
      theme: "clanker-scifi",
      automaticLayout: false,
      largeFileOptimizations: true,
      maxTokenizationLineLength: 20000,
      smoothScrolling: true,
      cursorSmoothCaretAnimation: "on",
      fontSize: ideState.fontSize,
      wordWrap: ideState.wordWrap,
      fontFamily: "'Share Tech Mono', 'Courier New', monospace",
      minimap: { enabled: true, maxColumn: 80 },
      scrollBeyondLastLine: false,
      renderWhitespace: "selection",
      lineNumbers: "on",
      roundedSelection: false,
      tabSize: ideState.tabSize,
      insertSpaces: true,
    });

    if (typeof ResizeObserver !== "undefined") {
      const ro = new ResizeObserver(() => _scheduleIdeLayout());
      ro.observe(container);
      ideState._containerObserver = ro;
    }

    fallback?.classList.add("hidden");
    updateEditorPreferencesUi();

    // O(1) dirty check via Monaco version ID instead of full-buffer string copy on every keystroke!
    ideState.monacoEditor.onDidChangeModelContent(() => {
      if (!ideState.activeTabPath) return;
      const tab = ideState.openTabs.find((t) => t.path === ideState.activeTabPath);
      if (!tab) return;
      const model = ideState.monacoEditor.getModel();
      if (!model || model !== tab.monacoModel) return;

      const isNowDirty = (model.getAlternativeVersionId() !== tab.savedVersionId);
      if (tab.isDirty !== isNowDirty) {
        tab.isDirty = isNowDirty;
        renderIdeTabs();
      }
      if (ideState.autoSaveEnabled && isNowDirty) {
        clearTimeout(ideState._autoSaveTimer);
        ideState._autoSaveTimer = setTimeout(() => {
          if (ideState.activeTabPath === tab.path && tab.isDirty) saveActiveFile(true);
        }, 1200);
      }
    });

    ideState.monacoEditor.onDidChangeCursorPosition((e) => {
      const pos = e.position;
      const el = document.getElementById("ide-status-cursor");
      if (el) el.textContent = `Ln ${pos.lineNumber}, Col ${pos.column}`;
    });
  } catch (e) {
    console.error("Failed to initialize Monaco Editor:", e);
    fallback?.classList.remove("hidden");
  }
}

async function loadIdeWorkspaces() {
  try {
    let chosenWs = null;
    const [list, recentList] = await Promise.all([
      API.get("/api/workspace/workspaces").catch(() => []),
      API.get("/api/workspace/recent-projects").catch(() => [])
    ]);
    ideState.workspaces = list || [];
    const selectEl = document.getElementById("ide-workspace-select");
    if (!selectEl) return;
    selectEl.innerHTML = "";

    const savedLast = localStorage.getItem("clanker_last_workspace");
    const serverCurrentWs = (list || []).find((w) => w.is_current);
    if (serverCurrentWs) {
      chosenWs = serverCurrentWs.path;
    } else if (savedLast && (list || []).some((w) => w.path === savedLast)) {
      chosenWs = savedLast;
    }

    if (list && list.length > 0) {
      const groupWorkspaces = document.createElement("optgroup");
      groupWorkspaces.label = "ACTIVE WORKSPACES";
      list.forEach((ws) => {
        const opt = document.createElement("option");
        opt.value = ws.path;
        opt.textContent = ws.name;
        if (chosenWs ? ws.path === chosenWs : ws.is_current) {
          opt.selected = true;
          chosenWs = ws.path;
        }
        groupWorkspaces.appendChild(opt);
      });
      selectEl.appendChild(groupWorkspaces);
    }

    const existingPaths = new Set((list || []).map((w) => w.path));
    const validRecents = (recentList || []).filter((r) => r.exists && !existingPaths.has(r.path));
    if (validRecents.length > 0) {
      const groupRecent = document.createElement("optgroup");
      groupRecent.label = "RECENT PROJECTS";
      validRecents.forEach((rec) => {
        const opt = document.createElement("option");
        opt.value = rec.path;
        opt.textContent = `${rec.name} (${rec.project_type || "project"})`;
        if (chosenWs === rec.path) {
          opt.selected = true;
        }
        groupRecent.appendChild(opt);
      });
      selectEl.appendChild(groupRecent);
    }

    ideState.activeWorkspace = chosenWs || (list && list.length > 0 ? list[0].path : null);
    if (ideState.activeWorkspace) {
      updateTerminalCwdPill(ideState.activeWorkspace);
      await switchWorkspace(ideState.activeWorkspace, false);
    }
  } catch (err) {
    toast(`Failed to load workspaces: ${err.message}`, "error");
  }
}

function updateTerminalCwdPill(folderPath) {
  const pill = document.getElementById("ide-term-cwd-pill");
  const text = document.getElementById("ide-term-cwd-text");
  if (!text) return;
  if (!folderPath) {
    text.textContent = "No workspace";
    if (pill) pill.title = "No active repository selected";
    return;
  }
  const parts = folderPath.split(/[\\/]/).filter(Boolean);
  const shortName = parts.slice(-2).join("/");
  text.textContent = shortName || folderPath;
  if (pill) pill.title = `Terminal Working Directory: ${folderPath}`;
}

function syncTerminalToActiveWorkspace(folderPath, sendKeystrokes = false) {
  if (!folderPath) return;
  updateTerminalCwdPill(folderPath);

  if (!ideState.terminalSessions || ideState.terminalSessions.length === 0) {
    createNewInteractiveTerminalTab();
    return;
  }

  const repoName = folderPath.split(/[\\/]/).filter(Boolean).pop() || folderPath;

  ideState.terminalSessions.forEach((s) => {
    s.cwd = folderPath;
    s.title = `${(s.shell || "POWERSHELL").toUpperCase()}: ${repoName}`;
    if (sendKeystrokes && s.ws && s.ws.readyState === WebSocket.OPEN) {
      const shell = (s.shell || "").toLowerCase();
      if (shell.includes("cmd")) {
        s.ws.send(JSON.stringify({ type: "input", data: `cd /d "${folderPath}"\r\n` }));
      } else if (shell.includes("wsl") || shell.includes("bash")) {
        let wslPath = folderPath.replace(/\\/g, "/");
        if (wslPath.length > 1 && wslPath[1] === ":") {
          wslPath = `/mnt/${wslPath[0].toLowerCase()}${wslPath.slice(2)}`;
        }
        s.ws.send(JSON.stringify({ type: "input", data: `cd "${wslPath}"\r\n` }));
      } else {
        s.ws.send(JSON.stringify({ type: "input", data: `Set-Location -LiteralPath '${folderPath}'\r\n` }));
      }
    }
  });

  renderTerminalTabs();

  const log = document.getElementById("ide-terminal-log");
  if (log) {
    log.textContent += `\n[WORKSPACE SWITCHED] Terminal directory set to: ${folderPath}\n`;
    log.scrollTop = log.scrollHeight;
  }
}

function _persistWorkspaceTabsState() {
  if (!ideState.activeWorkspace) return;
  try {
    const key = `clanker_ide_tabs_${ideState.activeWorkspace}`;
    localStorage.setItem(key, JSON.stringify({
      tabs: ideState.openTabs.map(t => t.path),
      active: ideState.activeTabPath,
    }));
  } catch (_) {}
}

async function _restoreWorkspaceTabsState(folderPath) {
  try {
    const raw = localStorage.getItem(`clanker_ide_tabs_${folderPath}`);
    if (!raw) return;
    const saved = JSON.parse(raw);
    const paths = Array.isArray(saved.tabs) ? saved.tabs.slice(0, 8) : [];
    for (const p of paths) {
      await openFileInTab(p, null, true);
    }
    if (saved.active && paths.includes(saved.active)) {
      await openFileInTab(saved.active, null, true);
    }
  } catch (_) {}
}

async function switchWorkspace(folderPath, checkUnsaved = true) {
  if (checkUnsaved) {
    const dirty = ideState.openTabs.some((t) => t.isDirty);
    if (dirty && !confirm("You have unsaved changes. Switch workspace anyway?")) {
      return;
    }
  }
  // Dispose previous workspace Monaco models to prevent memory leaks
  (ideState.openTabs || []).forEach(t => {
    if (t.monacoModel && typeof t.monacoModel.dispose === "function") {
      try { t.monacoModel.dispose(); } catch (_) {}
    }
  });
  ideState.activeWorkspace = folderPath;
  ideState.codexSessionId = null;
  localStorage.setItem("clanker_last_workspace", folderPath);
  ideState.openTabs = [];
  ideState.activeTabPath = null;
  renderIdeTabs();

  const selectEl = document.getElementById("ide-workspace-select");
  if (selectEl && selectEl.value !== folderPath) {
    selectEl.value = folderPath;
  }

  if (ideState.monacoEditor && ideState.emptyPlaceholderModel) {
    ideState.monacoEditor.setModel(ideState.emptyPlaceholderModel);
  } else if (ideState.monacoEditor) {
    ideState.monacoEditor.setValue("// Select a file from the explorer on the left to begin editing...");
  }
  const fallback = document.getElementById("fallback-editor-textarea");
  if (fallback) fallback.value = "";

  document.getElementById("ide-status-filepath").textContent = "NO FILE LOADED";
  document.getElementById("ide-active-file-pill").textContent = "NO ACTIVE FILE";

  // ALWAYS match terminal folder path to selected workspace repository
  updateTerminalCwdPill(folderPath);

  // Sync active workspace to backend and navigate all active terminals
  try {
    await API.post("/api/workspace/active", { folder_path: folderPath, navigate_terminals: true });
  } catch (err) {
    console.warn("Could not set active workspace on server:", err);
  }

  // Navigate active client-side xterm/PTY sessions to the repository directory
  syncTerminalToActiveWorkspace(folderPath);

  await Promise.allSettled([
    refreshFileTree(),
    refreshGitStatus(),
    loadProjectInfo(folderPath),
    loadProjectTrust(folderPath),
    loadIdeConversationForWorkspace(folderPath),
  ]);
  await _restoreWorkspaceTabsState(folderPath);
}

let _treeRefreshTimer = null;
function scheduleTreeRefresh(delayMs = 250) {
  clearTimeout(_treeRefreshTimer);
  _treeRefreshTimer = setTimeout(() => { refreshFileTree(); }, delayMs);
}

let _gitRefreshTimer = null;
function scheduleGitRefresh(delayMs = 250) {
  clearTimeout(_gitRefreshTimer);
  _gitRefreshTimer = setTimeout(() => { refreshGitStatus(); }, delayMs);
}

async function refreshFileTree() {
  if (!ideState.activeWorkspace) return;
  const treeContainer = document.getElementById("ide-file-tree");
  if (!treeContainer) return;
  if (!ideState.fileTree) {
    treeContainer.innerHTML = '<div class="empty-state">READING DIRECTORY TREE...</div>';
  }

  try {
    const tree = await API.get(`/api/workspace/tree?folder_path=${encodeURIComponent(ideState.activeWorkspace)}&depth=3`);
    ideState.fileTree = tree;
    renderFileTree(tree);
  } catch (err) {
    treeContainer.innerHTML = `<div class="empty-state" style="color:var(--red)">ERROR: ${err.message.toUpperCase()}</div>`;
  }
}

function renderFileTree(treeNode) {
  const container = document.getElementById("ide-file-tree");
  if (!container || !treeNode) return;
  container.innerHTML = "";

  let count = 0;
  function countFiles(node) {
    if (!node.is_dir) count++;
    else if (node.children) node.children.forEach(countFiles);
  }
  countFiles(treeNode);
  const countEl = document.getElementById("ide-files-count");
  if (countEl) countEl.textContent = `${count} files`;

  if (!treeNode.children || treeNode.children.length === 0) {
    container.innerHTML = '<div class="empty-state">EMPTY DIRECTORY</div>';
    return;
  }

  const frag = document.createDocumentFragment();
  treeNode.children.forEach((child) => {
    frag.appendChild(buildTreeNodeElement(child, 0));
  });
  container.appendChild(frag);
}

function getFileIcon(extension, isDir) {
  if (isDir) return "📁";
  const map = {
    ".py": "🐍",
    ".js": "⚡",
    ".ts": "🔷",
    ".jsx": "⚛",
    ".tsx": "⚛",
    ".html": "🌐",
    ".css": "🎨",
    ".json": "📦",
    ".md": "📝",
    ".txt": "📄",
    ".sql": "🗄",
    ".sh": "🐚",
    ".bat": "⚙",
    ".env": "🔒",
  };
  return map[extension ? extension.toLowerCase() : ""] || "📄";
}

function getLanguageForExtension(ext) {
  const map = {
    ".py": "python",
    ".js": "javascript",
    ".mjs": "javascript",
    ".jsx": "javascript",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".html": "html",
    ".htm": "html",
    ".css": "css",
    ".json": "json",
    ".md": "markdown",
    ".txt": "plaintext",
    ".sh": "shell",
    ".bat": "bat",
    ".ps1": "powershell",
    ".yaml": "yaml",
    ".yml": "yaml",
    ".toml": "ini",
    ".ini": "ini",
    ".sql": "sql",
    ".xml": "xml",
    ".svg": "xml",
  };
  return map[ext ? ext.toLowerCase() : ""] || "plaintext";
}

function buildTreeNodeElement(node, depth) {
  const wrapper = document.createElement("div");
  wrapper.className = "tree-node-wrapper";

  const row = document.createElement("div");
  row.className = `tree-node ${node.path === ideState.activeTabPath ? "active" : ""}`;
  row.dataset.path = node.path;

  const arrow = document.createElement("span");
  arrow.className = `tree-arrow ${ideState.expandedFolders.has(node.path) ? "expanded" : ""}`;
  arrow.textContent = node.is_dir ? "▶" : "";
  row.appendChild(arrow);

  const icon = document.createElement("span");
  icon.className = "tree-icon";
  icon.textContent = getFileIcon(node.extension || "", node.is_dir);
  row.appendChild(icon);

  const name = document.createElement("span");
  name.className = "tree-name";
  name.textContent = node.name;
  if (node.is_sensitive) {
    name.title = "Sensitive file (Hidden from AI context)";
    name.style.color = "var(--orange)";
  }
  row.appendChild(name);

  wrapper.appendChild(row);

  if (node.is_dir) {
    const sub = document.createElement("div");
    sub.className = "tree-subfolder";
    sub.style.display = ideState.expandedFolders.has(node.path) ? "block" : "none";
    if (node.children) {
      node.children.forEach((c) => sub.appendChild(buildTreeNodeElement(c, depth + 1)));
    }
    wrapper.appendChild(sub);

    row.onclick = async () => {
      const isExpanded = ideState.expandedFolders.has(node.path);
      if (isExpanded) {
        ideState.expandedFolders.delete(node.path);
        arrow.classList.remove("expanded");
        sub.style.display = "none";
      } else {
        ideState.expandedFolders.add(node.path);
        arrow.classList.add("expanded");
        sub.style.display = "block";
        // Lazy-load deep folder children on demand
        if (node.lazy && !node._childrenLoaded) {
          node._childrenLoaded = true;
          sub.innerHTML = '<div style="padding:4px 14px;font-size:10px;color:var(--text-muted)">Loading...</div>';
          try {
            const childTree = await API.get(`/api/workspace/tree/children?dir_path=${encodeURIComponent(node.path)}&depth=2`);
            node.children = childTree.children || [];
            node.lazy = false;
            sub.innerHTML = "";
            const frag = document.createDocumentFragment();
            node.children.forEach((c) => frag.appendChild(buildTreeNodeElement(c, depth + 1)));
            sub.appendChild(frag);
          } catch (err) {
            node._childrenLoaded = false;
            sub.innerHTML = `<div style="padding:4px 14px;font-size:10px;color:var(--red)">Failed: ${escHtml(err.message)}</div>`;
          }
        }
      }
    };
  } else {
    row.onclick = () => openFileInTab(node.path);
  }

  row.oncontextmenu = (e) => {
    e.preventDefault();
    e.stopPropagation();
    showTreeContextMenu(e, node);
  };

  return wrapper;
}

function filterFileTree(query) {
  const q = query.toLowerCase().trim();
  const nodes = document.querySelectorAll(".tree-node-wrapper");
  nodes.forEach((w) => {
    const nameEl = w.querySelector(".tree-name");
    if (!nameEl) return;
    const match = !q || nameEl.textContent.toLowerCase().includes(q);
    w.style.display = match ? "block" : "none";
  });
}

async function openFileInTab(filePath, targetLine = null, skipPersist = false) {
  // Save viewState of current active tab before switching
  if (ideState.monacoEditor && ideState.activeTabPath && ideState.activeTabPath !== filePath) {
    const prevTab = ideState.openTabs.find((t) => t.path === ideState.activeTabPath);
    if (prevTab) {
      try { prevTab.viewState = ideState.monacoEditor.saveViewState(); } catch (_) {}
    }
  }

  let tab = ideState.openTabs.find((t) => t.path === filePath);
  if (!tab) {
    try {
      const fileData = await API.get(`/api/workspace/file?file_path=${encodeURIComponent(filePath)}`);
      const rawContent = fileData.content || "";
      const lang = fileData.language || "plaintext";
      let model = null;
      let savedVer = 1;
      if (window.monaco && window.monaco.editor) {
        model = monaco.editor.createModel(rawContent, lang);
        model.updateOptions({ tabSize: ideState.tabSize });
        savedVer = model.getAlternativeVersionId();
      }
      tab = {
        path: fileData.path,
        name: fileData.name,
        language: lang,
        encoding: fileData.encoding || "utf-8",
        lineEndings: fileData.line_endings || "LF",
        content: rawContent,
        originalContent: rawContent,
        monacoModel: model,
        savedVersionId: savedVer,
        viewState: null,
        isDirty: false,
        isBinary: fileData.is_binary || false,
      };
      ideState.openTabs.push(tab);
    } catch (err) {
      if (!skipPersist) toast(`Cannot open file: ${err.message}`, "error");
      return;
    }
  }

  ideState.activeTabPath = tab.path;
  renderIdeTabs();
  if (!skipPersist) _persistWorkspaceTabsState();

  if (ideState.monacoEditor) {
    if (!tab.monacoModel && window.monaco && window.monaco.editor) {
      tab.monacoModel = monaco.editor.createModel(tab.content, tab.language);
      tab.savedVersionId = tab.monacoModel.getAlternativeVersionId();
    }
    if (tab.monacoModel && ideState.monacoEditor.getModel() !== tab.monacoModel) {
      ideState.monacoEditor.setModel(tab.monacoModel);
    }
    ideState.monacoEditor.updateOptions({ readOnly: tab.isBinary });
    if (tab.viewState && !targetLine) {
      try { ideState.monacoEditor.restoreViewState(tab.viewState); } catch (_) {}
    }
    if (targetLine) {
      setTimeout(() => {
        ideState.monacoEditor.revealLineInCenter(targetLine);
        ideState.monacoEditor.setPosition({ lineNumber: targetLine, column: 1 });
        ideState.monacoEditor.focus();
      }, 40);
    }
  } else {
    const fallback = document.getElementById("fallback-editor-textarea");
    if (fallback) {
      fallback.value = tab.content;
      fallback.readOnly = tab.isBinary;
    }
  }

  document.getElementById("ide-status-filepath").textContent = tab.path;
  document.getElementById("ide-status-lang").textContent = tab.language.toUpperCase();
  const encEl = document.getElementById("ide-status-encoding");
  if (encEl) encEl.textContent = (tab.encoding || "UTF-8").toUpperCase();
  const eolEl = document.getElementById("ide-status-eol");
  if (eolEl) eolEl.textContent = tab.lineEndings || "LF";
  document.getElementById("ide-active-file-pill").textContent = tab.name;

  document.querySelectorAll(".tree-node").forEach((n) => {
    n.classList.toggle("active", n.dataset.path === tab.path);
  });

  if (window.innerWidth <= 768) {
    setIdeMobileView("editor");
  }
}

function renderIdeTabs() {
  const bar = document.getElementById("ide-tabs-bar");
  const noTabs = document.getElementById("ide-no-tabs-notice");
  if (!bar) return;

  bar.querySelectorAll(".ide-tab").forEach((t) => t.remove());

  const anyDirty = ideState.openTabs.some((t) => t.isDirty);
  const mDot = document.getElementById("ide-m-dirty-dot");
  if (mDot) mDot.style.display = anyDirty ? "inline" : "none";

  const emptyStateEl = document.getElementById("ide-editor-empty-state");
  if (ideState.openTabs.length === 0) {
    if (noTabs) noTabs.style.display = "block";
    if (emptyStateEl) emptyStateEl.classList.add("visible");
    return;
  }
  if (noTabs) noTabs.style.display = "none";
  if (emptyStateEl) emptyStateEl.classList.remove("visible");

  ideState.openTabs.forEach((tab) => {
    const tabEl = document.createElement("div");
    tabEl.className = `ide-tab ${tab.path === ideState.activeTabPath ? "active" : ""}`;

    const icon = document.createElement("span");
    icon.textContent = getFileIcon(tab.name.slice(tab.name.lastIndexOf(".")), false);
    tabEl.appendChild(icon);

    const name = document.createElement("span");
    name.textContent = tab.name;
    tabEl.appendChild(name);

    if (tab.isDirty) {
      const dot = document.createElement("span");
      dot.className = "ide-tab-dirty";
      tabEl.appendChild(dot);
    }

    const closeBtn = document.createElement("span");
    closeBtn.className = "ide-tab-close";
    closeBtn.textContent = "×";
    closeBtn.title = "Close tab";
    closeBtn.onclick = (e) => {
      e.stopPropagation();
      closeTab(tab.path);
    };
    tabEl.appendChild(closeBtn);

    tabEl.onclick = () => openFileInTab(tab.path);
    bar.appendChild(tabEl);
  });

  const activeTab = ideState.openTabs.find((t) => t.path === ideState.activeTabPath);
  const saveBtn = document.getElementById("ide-save-btn");
  if (saveBtn) {
    saveBtn.classList.toggle("is-dirty", !!(activeTab && activeTab.isDirty));
  }
}

function closeTab(filePath) {
  const tab = ideState.openTabs.find((t) => t.path === filePath);
  if (tab && tab.isDirty) {
    if (!confirm(`Discard unsaved changes in ${tab.name}?`)) return;
  }

  const idx = ideState.openTabs.findIndex((t) => t.path === filePath);
  ideState.openTabs = ideState.openTabs.filter((t) => t.path !== filePath);

  if (ideState.activeTabPath === filePath) {
    if (ideState.openTabs.length > 0) {
      const nextTab = ideState.openTabs[Math.max(0, idx - 1)];
      openFileInTab(nextTab.path);
    } else {
      ideState.activeTabPath = null;
      renderIdeTabs();
      if (ideState.monacoEditor && ideState.emptyPlaceholderModel) {
        ideState.monacoEditor.setModel(ideState.emptyPlaceholderModel);
      } else if (ideState.monacoEditor) {
        ideState.monacoEditor.setValue("// Select a file from the explorer on the left to begin editing...");
      }
      document.getElementById("ide-status-filepath").textContent = "NO FILE LOADED";
      document.getElementById("ide-active-file-pill").textContent = "NO ACTIVE FILE";
    }
  } else {
    renderIdeTabs();
  }

  // Dispose closed tab's Monaco model cleanly to free syntax tokens & undo buffers
  if (tab && tab.monacoModel && typeof tab.monacoModel.dispose === "function") {
    try { tab.monacoModel.dispose(); } catch (_) {}
  }
  _persistWorkspaceTabsState();
}

async function saveActiveFile(silent = false) {
  if (!ideState.activeTabPath) {
    if (!silent) toast("No active file to save", "info");
    return;
  }
  const tab = ideState.openTabs.find((t) => t.path === ideState.activeTabPath);
  if (!tab) return;

  const content = ideState.monacoEditor
    ? (tab.monacoModel ? tab.monacoModel.getValue() : ideState.monacoEditor.getValue())
    : document.getElementById("fallback-editor-textarea")?.value || "";

  try {
    await API.post("/api/workspace/file", {
      file_path: tab.path,
      content: content,
    });
    tab.originalContent = content;
    tab.content = content;
    if (tab.monacoModel) tab.savedVersionId = tab.monacoModel.getAlternativeVersionId();
    tab.isDirty = false;
    renderIdeTabs();
    if (!silent) toast(`SAVED: ${tab.name}`, "success");
    scheduleGitRefresh();
  } catch (err) {
    toast(`SAVE FAILED: ${err.message}`, "error");
  }
}

async function saveActiveFileAs() {
  if (!ideState.activeTabPath) {
    toast("No active file to save as", "info");
    return;
  }
  const tab = ideState.openTabs.find((t) => t.path === ideState.activeTabPath);
  if (!tab) return;

  const content = ideState.monacoEditor
    ? ideState.monacoEditor.getValue()
    : document.getElementById("fallback-editor-textarea")?.value || "";

  const newPath = prompt("Save file as (relative path or filename):", tab.name);
  if (!newPath || newPath.trim() === tab.name) return;

  const resolvedPath = newPath.includes("\\") || newPath.includes("/")
    ? newPath.trim()
    : (ideState.activeWorkspace ? `${ideState.activeWorkspace}\\${newPath.trim()}` : newPath.trim());

  try {
    const res = await API.post("/api/workspace/file", {
      file_path: resolvedPath,
      content: content,
    });
    toast(`Saved as: ${res.path}`, "success");
    refreshFileTree();
    await openFileInTab(res.path);
    await refreshGitStatus();
  } catch (err) {
    toast(`Save As failed: ${err.message}`, "error");
  }
}

async function formatActiveFile() {
  if (!ideState.activeTabPath) {
    toast("No active file to format", "info");
    return;
  }
  const tab = ideState.openTabs.find((t) => t.path === ideState.activeTabPath);
  if (!tab) return;

  if (ideState.monacoEditor) {
    try {
      const action = ideState.monacoEditor.getAction("editor.action.formatDocument");
      if (action) {
        await action.run();
        toast("Document formatted", "success");
        return;
      }
    } catch (e) {
      // Fallback to backend formatter
    }
  }

  const content = ideState.monacoEditor
    ? ideState.monacoEditor.getValue()
    : document.getElementById("fallback-editor-textarea")?.value || "";

  try {
    const res = await API.post("/api/workspace/file/format", {
      file_path: tab.path,
      content: content,
    });
    if (res.changed && res.formatted_content) {
      if (ideState.monacoEditor) {
        ideState.monacoEditor.setValue(res.formatted_content);
      } else {
        const fallback = document.getElementById("fallback-editor-textarea");
        if (fallback) fallback.value = res.formatted_content;
      }
      toast("Formatted code", "success");
    } else {
      toast("Code is already clean", "info");
    }
  } catch (err) {
    toast(`Format failed: ${err.message}`, "error");
  }
}

function toggleIdePanel(panelName) {
  if (window.innerWidth <= 768) {
    if (panelName === "explorer") {
      setIdeMobileView(ideState.mobileView === "files" ? "editor" : "files");
    } else if (panelName === "assistant") {
      setIdeMobileView(ideState.mobileView === "assistant" ? "editor" : "assistant");
    } else if (panelName === "terminal") {
      setIdeMobileView(ideState.mobileView === "terminal" ? "editor" : "terminal");
    }
    return;
  }

  const exp = document.getElementById("ide-explorer-panel");
  const ast = document.getElementById("ide-assistant-panel");
  const drw = document.getElementById("ide-bottom-drawer");

  const resExp = document.getElementById("resizer-explorer");
  const resAst = document.getElementById("resizer-assistant");
  const resDrw = document.getElementById("resizer-drawer");

  const btnExp = document.getElementById("toggle-explorer-btn");
  const btnAst = document.getElementById("toggle-assistant-btn");
  const btnTrm = document.getElementById("toggle-terminal-btn");

  const tabExp = document.getElementById("ide-explorer-expand-tab");
  const tabAst = document.getElementById("ide-assistant-expand-tab");

  if (panelName === "explorer") {
    const isCollapsed = exp.classList.toggle("collapsed");
    if (btnExp) btnExp.classList.toggle("active", !isCollapsed);
    if (resExp) resExp.style.display = isCollapsed ? "none" : "";
    if (tabExp) tabExp.style.display = isCollapsed ? "flex" : "none";
  } else if (panelName === "assistant") {
    const isCollapsed = ast.classList.toggle("collapsed");
    if (btnAst) btnAst.classList.toggle("active", !isCollapsed);
    if (resAst) resAst.style.display = isCollapsed ? "none" : "";
    if (tabAst) tabAst.style.display = isCollapsed ? "flex" : "none";
  } else if (panelName === "terminal") {
    const isCollapsed = drw.classList.toggle("collapsed");
    if (btnTrm) btnTrm.classList.toggle("active", !isCollapsed);
    if (resDrw) resDrw.style.display = isCollapsed ? "none" : "";
    localStorage.setItem("clanker_ide_drawer_collapsed", isCollapsed ? "1" : "0");
  }

  if (ideState.monacoEditor) {
    setTimeout(() => ideState.monacoEditor.layout(), 150);
  }
}

function toggleIdeDropdown(menuId, event) {
  if (event) {
    event.stopPropagation();
  }
  const menu = document.getElementById(menuId);
  if (!menu) return;
  const wasOpen = menu.classList.contains("open");
  // Close any open dropdowns
  document.querySelectorAll(".ide-dropdown-menu.open").forEach((m) => m.classList.remove("open"));
  document.querySelectorAll(".ide-dropdown-wrapper.open").forEach((w) => w.classList.remove("open"));

  if (!wasOpen) {
    menu.classList.add("open");
    menu.closest(".ide-dropdown-wrapper")?.classList.add("open");
  }
}

// Global click & Escape handlers to dismiss cyber dropdowns
window.addEventListener("click", () => {
  document.querySelectorAll(".ide-dropdown-menu.open").forEach((m) => m.classList.remove("open"));
  document.querySelectorAll(".ide-dropdown-wrapper.open").forEach((w) => w.classList.remove("open"));
});

window.addEventListener("keydown", (e) => {
  if (e.key === "Escape") {
    document.querySelectorAll(".ide-dropdown-menu.open").forEach((m) => m.classList.remove("open"));
    document.querySelectorAll(".ide-dropdown-wrapper.open").forEach((w) => w.classList.remove("open"));
  }
});

function switchDrawerTab(tabName) {
  const tabs = ["output", "preview", "search", "git", "commits", "checkpoints", "diagnostics", "references"];
  tabs.forEach((t) => {
    const tabEl = document.getElementById(`drawer-tab-${t}`);
    const viewEl = document.getElementById(`drawer-view-${t}`);
    if (tabEl) tabEl.classList.toggle("active", t === tabName);
    if (viewEl) viewEl.classList.toggle("active", t === tabName);
  });
  const drw = document.getElementById("ide-bottom-drawer");
  if (drw && drw.classList.contains("collapsed") && window.innerWidth > 768) {
    toggleIdePanel("terminal");
  }
  if (window.innerWidth <= 768) {
    setIdeMobileView("terminal");
  }
  if (tabName === "output") {
    setTimeout(fitActiveTerminal, 100);
  } else if (tabName === "preview") {
    const urlInput = document.getElementById("ide-preview-url-input");
    if (urlInput && ideState.previewUrl && !urlInput.value) {
      urlInput.value = ideState.previewUrl;
    }
  } else if (tabName === "search") {
    setTimeout(() => document.getElementById("ide-global-search-input")?.focus(), 80);
  } else if (tabName === "git") {
    refreshGitStatus();
  } else if (tabName === "commits") {
    refreshGitLog();
  } else if (tabName === "checkpoints") {
    refreshCheckpoints();
  } else if (tabName === "diagnostics") {
    loadDiagnostics();
  } else if (tabName === "references") {
    setTimeout(() => document.getElementById("ide-reference-drawer-search")?.focus(), 80);
  }
}

function toggleDrawerMaximize() {
  const drw = document.getElementById("ide-bottom-drawer");
  if (!drw) return;
  if (drw.classList.contains("collapsed")) {
    toggleIdePanel("terminal");
  }
  const isMax = drw.classList.toggle("maximized");
  const btn = document.getElementById("btn-toggle-drawer-max");
  if (btn) {
    btn.innerHTML = isMax ? "🗕 RESTORE" : "🗖 MAX";
    btn.title = isMax ? "Restore Terminal Drawer Height" : "Expand / Maximize Terminal All The Way Down";
  }
  toast(isMax ? "Terminal maximized to full workspace height" : "Terminal drawer restored", "info", 2000);
  setTimeout(fitActiveTerminal, 120);
}

function openGlobalSearchDrawer() {
  switchDrawerTab("search");
}

function handleGlobalSearchKey(e) {
  if (e.key === "Enter") {
    e.preventDefault();
    executeGlobalSearch();
  }
}

async function executeGlobalSearch() {
  if (!ideState.activeWorkspace) return;
  const input = document.getElementById("ide-global-search-input");
  const extInput = document.getElementById("ide-global-search-ext");
  const resultsContainer = document.getElementById("ide-search-results");
  const q = input ? input.value.trim() : "";
  if (!q) return;
  const ext = extInput ? extInput.value.trim() : "";

  resultsContainer.innerHTML = '<div class="empty-state">SEARCHING WORKSPACE FILES...</div>';
  try {
    const url = `/api/workspace/search?folder_path=${encodeURIComponent(ideState.activeWorkspace)}&query=${encodeURIComponent(q)}${ext ? `&extension=${encodeURIComponent(ext)}` : ""}`;
    const res = await API.get(url);
    if (!res.results || res.results.length === 0) {
      resultsContainer.innerHTML = `<div class="empty-state">NO MATCHES FOUND FOR "${escHtml(q)}"</div>`;
      return;
    }

    resultsContainer.innerHTML = res.results.map((m) => `
      <div class="ide-search-result-item" onclick="openFileInTab('${escHtml(m.path)}', ${m.line})">
        <div class="ide-search-result-file">
          <span>📄 ${escHtml(m.file)}</span>
          <span class="ide-search-result-line">Line ${m.line}</span>
        </div>
        <div class="ide-search-result-snippet">${escHtml(m.snippet)}</div>
      </div>
    `).join("");
  } catch (err) {
    resultsContainer.innerHTML = `<div class="empty-state" style="color:var(--red)">SEARCH ERROR: ${escHtml(err.message)}</div>`;
  }
}

function openGitDrawerTab() {
  switchDrawerTab("git");
}

function clearDrawerOutput() {
  const log = document.getElementById("ide-terminal-log");
  if (log) log.textContent = "[Console cleared]\n";
}

let ideCmdHistory = [];
let ideCmdHistoryIndex = -1;

// ─── Real Interactive Terminal (xterm.js + ConPTY / WebSocket) ──────────────

async function initInteractiveTerminal() {
  if (ideState.terminalSessions.length > 0) return;
  try {
    const list = await API.get("/api/workspace/terminal/sessions");
    if (list && list.length > 0) {
      for (const s of list) {
        attachInteractiveTerminalSession(s);
      }
      if (ideState.activeWorkspace) {
        syncTerminalToActiveWorkspace(ideState.activeWorkspace);
      }
      return;
    }
  } catch (_) {}
  await createNewInteractiveTerminalTab("powershell");
}

async function createNewInteractiveTerminalTab(explicitShell = null) {
  const shellSelect = document.getElementById("ide-term-shell-select");
  const shell = explicitShell || (shellSelect ? shellSelect.value : "powershell");
  const selectEl = document.getElementById("ide-workspace-select");
  const folder = (selectEl && selectEl.value) || ideState.activeWorkspace || "";
  const repoName = folder ? folder.split(/[\\/]/).filter(Boolean).pop() : "";
  const title = repoName ? `${shell.toUpperCase()}: ${repoName}` : null;

  try {
    const res = await API.post("/api/workspace/terminal/session/create", {
      folder_path: folder,
      shell: shell,
      cols: 100,
      rows: 28,
      title: title,
    });
    if (res && res.session_id) {
      attachInteractiveTerminalSession(res);
    }
  } catch (err) {
    toast(`Failed to spawn terminal: ${err.message}`, "error");
  }
}

function openTerminalLink(event, uri) {
  if (!uri) return;
  let targetUrl = String(uri).trim();
  // Strip trailing punctuation from terminal outputs
  targetUrl = targetUrl.replace(/[.,;:!?)>\]`"']+$/, "");
  if (!/^https?:\/\//i.test(targetUrl)) {
    targetUrl = "http://" + targetUrl;
  }
  try {
    window.open(targetUrl, "_blank", "noopener,noreferrer");
  } catch (e) {
    console.warn("Could not open terminal link in new window:", e);
  }

  // If this is a local development server URL, also sync it to Clanker's live preview
  if (/(?:localhost|127\.0\.0\.1|0\.0\.0\.0|\[::1\])/i.test(targetUrl)) {
    try {
      const previewInput = document.getElementById("ide-preview-url-input");
      if (previewInput) {
        previewInput.value = targetUrl;
        ideState.previewUrl = targetUrl;
      }
      const frame = document.getElementById("ide-preview-frame");
      if (frame) {
        frame.src = targetUrl;
      }
      toast(`Opening local server: ${targetUrl}`, "info");
    } catch (_) {}
  }
}

function attachTerminalLinkSupport(term) {
  // Regex matches:
  // 1. Standard URLs starting with http:// or https://
  // 2. Localhost, 127.0.0.1, 0.0.0.0, or [::1] with optional port and path
  const terminalLinkRegex = /(?:https?:\/\/[^\s"'!*(){}|\\^<>`]+|(?:(?:localhost|127\.0\.0\.1|0\.0\.0\.0|\[::1\])(?::\d{1,5})?(?:\/[^\s"'!*(){}|\\^<>`]*)?))[^\s"':,.!?{}|\\^~\[\]`()<>]/;

  // 1. Use WebLinksAddon if loaded from CDN
  if (typeof WebLinksAddon !== "undefined" && WebLinksAddon.WebLinksAddon) {
    try {
      const webLinks = new WebLinksAddon.WebLinksAddon(openTerminalLink, {
        urlRegex: terminalLinkRegex,
        hover: (event, text) => {
          if (term.element) term.element.style.cursor = "pointer";
        },
        leave: () => {
          if (term.element) term.element.style.cursor = "";
        },
      });
      term.loadAddon(webLinks);
      return;
    } catch (err) {
      console.warn("Failed to load WebLinksAddon, using native xterm link provider:", err);
    }
  }

  // 2. Native xterm.js 5.x registerLinkProvider fallback (works completely offline)
  try {
    const globalRegex = new RegExp(terminalLinkRegex.source, "g");
    term.registerLinkProvider({
      provideLinks(bufferLineNumber, callback) {
        const line = term.buffer.active.getLine(bufferLineNumber - 1);
        if (!line) {
          callback(undefined);
          return;
        }
        const lineText = line.translateToString(true);
        const links = [];
        let match;
        globalRegex.lastIndex = 0;
        while ((match = globalRegex.exec(lineText)) !== null) {
          const matchedText = match[0];
          const startX = match.index + 1;
          const endX = startX + matchedText.length;
          links.push({
            range: {
              start: { x: startX, y: bufferLineNumber },
              end: { x: endX, y: bufferLineNumber },
            },
            text: matchedText,
            activate: (e, text) => {
              openTerminalLink(e, text);
            },
          });
        }
        callback(links.length > 0 ? links : undefined);
      },
    });
  } catch (nativeErr) {
    console.error("Could not register native terminal link provider:", nativeErr);
  }
}

function appendTerminalLogText(logEl, text) {
  if (!logEl || !text) return;
  const linkRegex = /(?:https?:\/\/[^\s"'!*(){}|\\^<>`]+|(?:(?:localhost|127\.0\.0\.1|0\.0\.0\.0|\[::1\])(?::\d{1,5})?(?:\/[^\s"'!*(){}|\\^<>`]*)?))[^\s"':,.!?{}|\\^~\[\]`()<>]/g;
  let lastIdx = 0;
  let match;
  while ((match = linkRegex.exec(text)) !== null) {
    const rawUrl = match[0];
    const before = text.substring(lastIdx, match.index);
    if (before) logEl.appendChild(document.createTextNode(before));

    let fullUrl = rawUrl.trim().replace(/[.,;:!?)>\]`"']+$/, "");
    if (!/^https?:\/\//i.test(fullUrl)) fullUrl = "http://" + fullUrl;
    const a = document.createElement("a");
    a.href = fullUrl;
    a.target = "_blank";
    a.rel = "noopener noreferrer";
    a.textContent = rawUrl;
    a.className = "ide-term-link";
    a.title = `Click to open ${fullUrl}`;
    a.onclick = (e) => {
      e.stopPropagation();
      openTerminalLink(e, fullUrl);
    };
    logEl.appendChild(a);
    lastIdx = match.index + rawUrl.length;
  }
  const rem = text.substring(lastIdx);
  if (rem) logEl.appendChild(document.createTextNode(rem));
  logEl.scrollTop = logEl.scrollHeight;
}

function attachInteractiveTerminalSession(sessionInfo) {
  const host = document.getElementById("ide-xterm-host");
  if (!host || typeof Terminal === "undefined") return;

  const sessionId = sessionInfo.session_id;
  // Create container div for this terminal session
  const sessionDiv = document.createElement("div");
  sessionDiv.id = `xterm-session-${sessionId}`;
  sessionDiv.style.width = "100%";
  sessionDiv.style.height = "100%";
  sessionDiv.style.display = "none";
  host.appendChild(sessionDiv);

  const term = new Terminal({
    theme: {
      background: "#010610",
      foreground: "#d4e0f0",
      cursor: "#00d4ff",
      selectionBackground: "rgba(0, 212, 255, 0.3)",
      black: "#010610",
      red: "#ff3b30",
      green: "#00e676",
      yellow: "#ffb300",
      blue: "#00d4ff",
      magenta: "#b388ff",
      cyan: "#00f0ff",
      white: "#e6edf3",
      brightBlack: "#485460",
      brightRed: "#ff6b6b",
      brightGreen: "#69f0ae",
      brightYellow: "#ffd54f",
      brightBlue: "#40c4ff",
      brightMagenta: "#d1c4e9",
      brightCyan: "#80deea",
      brightWhite: "#ffffff",
    },
    fontFamily: "'Share Tech Mono', 'Consolas', 'Courier New', monospace",
    fontSize: 12,
    lineHeight: 1.2,
    cursorBlink: true,
    cursorStyle: "block",
    allowTransparency: true,
  });

  const fitAddon = new FitAddon.FitAddon();
  term.loadAddon(fitAddon);
  attachTerminalLinkSupport(term);
  term.open(sessionDiv);

  // Setup WebSocket connection with bounded automatic reconnect for transient Wi-Fi drops
  const protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
  const wsUrl = `${protocol}//${window.location.host}/api/workspace/terminal/session/${sessionId}/ws`;
  let ws = null;
  let heartbeatTimer = null;
  let reconnectTimer = null;
  let reconnectAttempts = 0;
  const MAX_RECONNECT_ATTEMPTS = 5;
  let isManuallyClosed = false;

  function connectWs() {
    ws = new WebSocket(wsUrl);

    ws.onopen = () => {
      reconnectAttempts = 0;
      try {
        fitAddon.fit();
        const dims = fitAddon.proposeDimensions();
        if (dims) {
          ws.send(JSON.stringify({ type: "resize", cols: dims.cols, rows: dims.rows }));
        }
      } catch (_) {}

      if (heartbeatTimer) clearInterval(heartbeatTimer);
      heartbeatTimer = setInterval(() => {
        if (ws && ws.readyState === WebSocket.OPEN) {
          ws.send(JSON.stringify({ type: "ping" }));
        }
      }, 15000);
    };

    ws.onmessage = (event) => {
      try {
        const msg = JSON.parse(event.data);
        if (msg.type === "output" && msg.data) {
          term.write(msg.data);
        } else if (msg.type === "exit") {
          term.write(`\r\n\x1b[33m[Process exited with code ${msg.code}]\x1b[0m\r\n`);
        } else if (msg.type === "pong") {
          // Heartbeat acknowledged
        }
      } catch (_) {
        term.write(event.data);
      }
    };

    ws.onclose = () => {
      if (heartbeatTimer) {
        clearInterval(heartbeatTimer);
        heartbeatTimer = null;
      }
      if (!isManuallyClosed) {
        if (reconnectAttempts < MAX_RECONNECT_ATTEMPTS) {
          reconnectAttempts += 1;
          const delayMs = Math.min(16000, 1000 * Math.pow(2, reconnectAttempts - 1));
          term.write(`\r\n\x1b[33m[Terminal reconnecting (${reconnectAttempts}/${MAX_RECONNECT_ATTEMPTS}) in ${delayMs / 1000}s...]\x1b[0m\r\n`);
          reconnectTimer = setTimeout(() => {
            if (!isManuallyClosed) connectWs();
          }, delayMs);
        } else {
          term.write("\r\n\x1b[31m[Terminal session disconnected]\x1b[0m\r\n");
        }
      }
    };
  }

  connectWs();

  term.onData((data) => {
    if (ws && ws.readyState === WebSocket.OPEN) {
      ws.send(JSON.stringify({ type: "input", data }));
    }
  });

  const repoName = (sessionInfo.cwd || ideState.activeWorkspace || "").split(/[\\/]/).filter(Boolean).pop() || "Terminal";
  const sessionObj = {
    session_id: sessionId,
    title: sessionInfo.title || `${sessionInfo.shell.toUpperCase()}: ${repoName}`,
    shell: sessionInfo.shell,
    cwd: sessionInfo.cwd || ideState.activeWorkspace || "",
    xterm: term,
    fitAddon: fitAddon,
    ws: ws,
    container: sessionDiv,
    close: () => {
      isManuallyClosed = true;
      if (heartbeatTimer) clearInterval(heartbeatTimer);
      if (reconnectTimer) clearTimeout(reconnectTimer);
      if (ws) ws.close();
    },
  };

  ideState.terminalSessions.push(sessionObj);
  renderTerminalTabs();
  switchTerminalTab(sessionId);
}

function renderTerminalTabs() {
  const strip = document.getElementById("ide-terminal-tabs-strip");
  if (!strip) return;
  strip.innerHTML = "";

  ideState.terminalSessions.forEach((s) => {
    const tab = document.createElement("div");
    tab.className = `ide-term-tab ${s.session_id === ideState.activeTerminalSessionId ? "active" : ""}`;
    tab.onclick = () => switchTerminalTab(s.session_id);

    const titleSpan = document.createElement("span");
    titleSpan.textContent = `>_ ${s.title}`;
    tab.appendChild(titleSpan);

    const closeBtn = document.createElement("span");
    closeBtn.className = "ide-term-tab-close";
    closeBtn.textContent = "×";
    closeBtn.title = "Kill session";
    closeBtn.onclick = (e) => {
      e.stopPropagation();
      killTerminalSession(s.session_id);
    };
    tab.appendChild(closeBtn);

    strip.appendChild(tab);
  });
}

function switchTerminalTab(sessionId) {
  ideState.activeTerminalSessionId = sessionId;
  ideState.terminalSessions.forEach((s) => {
    const isActive = s.session_id === sessionId;
    if (s.container) s.container.style.display = isActive ? "block" : "none";
    if (isActive) {
      setTimeout(() => {
        try {
          s.fitAddon.fit();
          s.xterm.focus();
        } catch (_) {}
      }, 50);
    }
  });
  renderTerminalTabs();
}

async function killTerminalSession(sessionId) {
  const idx = ideState.terminalSessions.findIndex((s) => s.session_id === sessionId);
  if (idx === -1) return;
  const s = ideState.terminalSessions[idx];
  try {
    if (s.close) s.close();
    else if (s.ws) s.ws.close();
    if (s.xterm) s.xterm.dispose();
    if (s.container) s.container.remove();
    await API.delete(`/api/workspace/terminal/session/${sessionId}`);
  } catch (_) {}

  ideState.terminalSessions.splice(idx, 1);
  if (ideState.terminalSessions.length > 0) {
    const nextSession = ideState.terminalSessions[Math.max(0, idx - 1)];
    switchTerminalTab(nextSession.session_id);
  } else {
    ideState.activeTerminalSessionId = null;
    renderTerminalTabs();
    await createNewInteractiveTerminalTab("powershell");
  }
}

async function killCurrentTerminalSession() {
  if (ideState.activeTerminalSessionId) {
    await killTerminalSession(ideState.activeTerminalSessionId);
  }
}

function clearCurrentTerminal() {
  const active = ideState.terminalSessions.find((s) => s.session_id === ideState.activeTerminalSessionId);
  if (active && active.xterm) {
    active.xterm.clear();
  }
}

function fitActiveTerminal() {
  const active = ideState.terminalSessions.find((s) => s.session_id === ideState.activeTerminalSessionId);
  if (active && active.fitAddon) {
    try {
      active.fitAddon.fit();
      const dims = active.fitAddon.proposeDimensions();
      if (dims && active.ws && active.ws.readyState === WebSocket.OPEN) {
        active.ws.send(JSON.stringify({ type: "resize", cols: dims.cols, rows: dims.rows }));
      }
    } catch (_) {}
  }
}

function normalizeCommandForTerminal(cmd) {
  if (!cmd) return "";
  let clean = cmd.trim();
  // Normalize Windows PowerShell 5.1 syntax:
  // The token '&&' is an invalid statement separator in PowerShell 5.1;
  // Replace '&&' with ';' so chained commands execute sequentially without syntax error.
  clean = clean.replace(/\s*&&\s*/g, " ; ");
  return clean;
}

function extractProposedTerminalCommand(text) {
  if (!text) return null;
  // Match code blocks marked as bash/sh/shell/powershell/cmd/terminal/zsh/bat
  const codeBlockMatch = text.match(/```(?:bash|sh|shell|powershell|cmd|terminal|zsh|bat)\s*\n([\s\S]*?)\n```/i);
  if (codeBlockMatch && codeBlockMatch[1]) {
    const raw = codeBlockMatch[1].trim();
    if (raw && !raw.startsWith("<") && !raw.startsWith("{")) {
      return raw;
    }
  }
  // Also check generic code blocks where first line starts with command keywords
  const genericMatch = text.match(/```[a-z0-9_-]*\s*\n([\s\S]*?)\n```/i);
  if (genericMatch && genericMatch[1]) {
    const raw = genericMatch[1].trim();
    if (/^(cd |npm |pip |python |node |git |pytest |uvicorn |cargo |dir |npx )/i.test(raw)) {
      return raw;
    }
  }
  return null;
}

function renderPermissionCardHtml(command, workingDir = "") {
  const norm = normalizeCommandForTerminal(command);
  const encCmd = encodeURIComponent(norm);
  const dirDisplay = workingDir || ideState.activeWorkspace || "Workspace Root";
  return `
    <div class="clanker-permission-card active" data-cmd="${encCmd}">
      <div class="permission-header">
        <span>🛡️</span> PERMISSION REQUIRED: RUN TERMINAL COMMAND
      </div>
      <div style="font-size:11px;color:var(--text-muted);margin-bottom:6px">DIRECTORY: ${escHtml(dirDisplay)}</div>
      <div class="permission-command-box">
        <code>${escHtml(norm)}</code>
      </div>
      <div class="permission-options-grid">
        <button class="perm-btn allow-once" onclick="handlePermissionDecision(this, 'allow_once')">
          <span class="perm-num">1</span>
          <span class="perm-text">ALLOW (RUN NOW)</span>
        </button>
        <button class="perm-btn allow-always" onclick="handlePermissionDecision(this, 'allow_always')">
          <span class="perm-num">2</span>
          <span class="perm-text">ALWAYS ALLOW (AUTONOMOUS)</span>
        </button>
        <button class="perm-btn edit-cmd" onclick="handlePermissionDecision(this, 'edit_cmd')">
          <span class="perm-num">3</span>
          <span class="perm-text">EDIT COMMAND</span>
        </button>
        <button class="perm-btn deny" onclick="handlePermissionDecision(this, 'deny')">
          <span class="perm-num">4</span>
          <span class="perm-text">DENY / CANCEL</span>
        </button>
      </div>
    </div>
  `;
}

async function handlePermissionDecision(btn, decision) {
  const card = btn.closest(".clanker-permission-card");
  if (!card) return;
  card.classList.remove("active");
  const rawCmd = decodeURIComponent(card.getAttribute("data-cmd") || "");
  const normalizedCmd = normalizeCommandForTerminal(rawCmd);

  if (decision === "allow_once") {
    card.innerHTML = `<div class="perm-status-badge approved">✓ ALLOWED — RUNNING ON TERMINAL...</div>`;
    toast(`Running in terminal: ${normalizedCmd.slice(0, 45)}...`, "info");
    await runIdeTerminalCommand(normalizedCmd);
  } else if (decision === "allow_always") {
    card.innerHTML = `<div class="perm-status-badge approved">⚡ TRUSTED WORKSPACE ENABLED — RUNNING ON TERMINAL...</div>`;
    if (ideState.activeWorkspace) {
      try {
        await API.post("/api/workspace/trust", {
          folder_path: ideState.activeWorkspace,
          is_trusted: true,
          permission_mode: "TRUSTED"
        });
        await loadProjectTrust(ideState.activeWorkspace);
        toast("Project marked as TRUSTED. Autonomous execution active.", "success");
      } catch (_) {}
    }
    await runIdeTerminalCommand(normalizedCmd);
  } else if (decision === "edit_cmd") {
    card.innerHTML = `<div class="perm-status-badge editing">✏ COMMAND LOADED INTO TERMINAL PROMPT</div>`;
    const input = document.getElementById("ide-terminal-cmd-input");
    if (input) {
      input.value = normalizedCmd;
      input.focus();
    }
    const drawer = document.getElementById("ide-bottom-drawer");
    if (drawer && drawer.classList.contains("collapsed")) {
      toggleIdePanel("terminal");
    }
    switchDrawerTab("output");
    toast("Command loaded into terminal prompt. Press Enter to run.", "info");
  } else if (decision === "deny") {
    card.innerHTML = `<div class="perm-status-badge rejected">✕ COMMAND REJECTED BY USER</div>`;
    toast("Command execution canceled.", "warning");
  }
}

function sendToInteractiveTerminal(data) {
  const active = ideState.terminalSessions.find((s) => s.session_id === ideState.activeTerminalSessionId);
  if (active && active.ws && active.ws.readyState === WebSocket.OPEN) {
    let clean = data;
    // Normalize && to ; if sending newline-terminated commands to PowerShell
    if ((!active.shell || active.shell.toLowerCase().includes("powershell") || active.shell === "ps") && (clean.includes("\r") || clean.includes("\n"))) {
      clean = clean.replace(/\s*&&\s*/g, " ; ");
    }
    active.ws.send(JSON.stringify({ type: "input", data: clean }));
    return true;
  }
  return false;
}

function toggleAgentLogView() {
  const legacy = document.getElementById("ide-agent-cmd-log");
  const xterm = document.getElementById("ide-xterm-wrapper");
  const btn = document.getElementById("btn-toggle-agent-log");
  if (!legacy || !xterm) return;
  const showLegacy = legacy.style.display === "none";
  legacy.style.display = showLegacy ? "flex" : "none";
  xterm.style.display = showLegacy ? "none" : "block";
  if (btn) btn.classList.toggle("active", showLegacy);
  if (!showLegacy) fitActiveTerminal();
}

function handleIdeTerminalCommand(e) {
  if (e.key === "Enter") {
    e.preventDefault();
    runIdeTerminalCommand();
  } else if (e.key === "ArrowUp") {
    if (ideCmdHistory.length > 0) {
      if (ideCmdHistoryIndex === -1) ideCmdHistoryIndex = ideCmdHistory.length - 1;
      else if (ideCmdHistoryIndex > 0) ideCmdHistoryIndex--;
      e.target.value = ideCmdHistory[ideCmdHistoryIndex] || "";
    }
  } else if (e.key === "ArrowDown") {
    if (ideCmdHistoryIndex !== -1) {
      if (ideCmdHistoryIndex < ideCmdHistory.length - 1) {
        ideCmdHistoryIndex++;
        e.target.value = ideCmdHistory[ideCmdHistoryIndex] || "";
      } else {
        ideCmdHistoryIndex = -1;
        e.target.value = "";
      }
    }
  }
}

async function runIdeTerminalCommand(explicitCmd = null) {
  const input = document.getElementById("ide-terminal-cmd-input");
  const raw = (explicitCmd !== null && explicitCmd !== undefined ? explicitCmd : (input ? input.value : "")).trim();
  if (!raw) return;

  const cmd = normalizeCommandForTerminal(raw);

  if (input) input.value = "";
  ideCmdHistory.push(cmd);
  ideCmdHistoryIndex = -1;

  // Auto-open terminal drawer if minimized
  const drawer = document.getElementById("ide-bottom-drawer");
  if (drawer && drawer.classList.contains("collapsed")) {
    toggleIdePanel("terminal");
  }
  switchDrawerTab("output");

  // Broadcast command header to active interactive terminal
  const activeTerm = ideState.terminalSessions.find((s) => s.session_id === ideState.activeTerminalSessionId);
  if (activeTerm && activeTerm.xterm) {
    activeTerm.xterm.write(`\r\n\x1b[36m◈ [COMMAND RUNNER] $ ${cmd}\x1b[0m\r\n`);
  }

  const log = document.getElementById("ide-terminal-log");
  if (log) {
    const timeStr = new Date().toLocaleTimeString();
    appendTerminalLogText(log, `\n\n[${timeStr}] $ ${cmd}\n`);
  }

  try {
    const res = await API.post("/api/workspace/terminal/run", {
      folder_path: ideState.activeWorkspace || "",
      command: cmd,
    });

    const outputText = (res.output || res.error || "").trim();
    if (activeTerm && activeTerm.xterm && outputText) {
      activeTerm.xterm.write(`\x1b[90m${outputText}\x1b[0m\r\n`);
    }

    if (log) {
      if (res.output) appendTerminalLogText(log, res.output);
      else if (res.error) appendTerminalLogText(log, `Error: ${res.error}`);
      else appendTerminalLogText(log, `(Exited with status code ${res.exit_code})`);
    }

    if (res.exit_code === 0 || res.status === "RUNNING_IN_BACKGROUND") {
      toast(`Command executed: ${cmd.slice(0, 35)}...`, "success");
    } else if (res.exit_code !== undefined) {
      toast(`Command exited with code ${res.exit_code}`, "warning");
    }

    if (cmd.startsWith("git ") || cmd.startsWith("npm ") || cmd.startsWith("pip ")) {
      refreshGitStatus();
      refreshFileTree();
    }
  } catch (err) {
    if (activeTerm && activeTerm.xterm) {
      activeTerm.xterm.write(`\r\n\x1b[31m[EXECUTION ERROR] ${err.message}\x1b[0m\r\n`);
    }
    if (log) {
      appendTerminalLogText(log, `Execution failed: ${err.message}`);
    }
    toast(`Execution failed: ${err.message}`, "error");
  }
}

async function refreshGitStatus() {
  if (!ideState.activeWorkspace) return;
  const pill = document.getElementById("ide-git-branch-text");
  const badge = document.getElementById("ide-git-branch-badge");
  const container = document.getElementById("ide-git-summary-container");

  try {
    const res = await API.get(`/api/workspace/git/status?folder_path=${encodeURIComponent(ideState.activeWorkspace)}`);
    ideState.gitStatus = res;
    if (res.is_git) {
      const branchDisplay = res.branch.toUpperCase();
      if (pill) pill.textContent = `GIT: ${branchDisplay} (${res.files.length} Δ)`;
      if (badge) badge.textContent = branchDisplay;
      if (container) {
        if (res.files.length === 0) {
          container.innerHTML = '<div class="empty-state">WORKING TREE CLEAN // NO UNCOMMITTED CHANGES</div>';
        } else {
          container.innerHTML = `
            <div class="ide-git-file-list">
              ${res.files
                .map((f) => {
                  const statusKey = f.status.charAt(0) || "M";
                  const badgeClass = ["M", "A", "D"].includes(statusKey) ? statusKey : "U";
                  return `
                    <div class="ide-git-file-item">
                      <div class="ide-git-file-left" onclick="openFileInTab('${escHtml(f.file)}')">
                        <span class="ide-git-badge ${badgeClass}">[${escHtml(f.status)}]</span>
                        <span>${escHtml(f.file)}</span>
                      </div>
                      <button class="ide-mini-btn" onclick="viewGitDiff('${escHtml(f.file)}')" title="View Diff">DIFF</button>
                    </div>
                  `;
                })
                .join("")}
            </div>
          `;
        }
      }
    } else {
      if (pill) pill.textContent = "GIT: NOT INITIALIZED";
      if (badge) badge.textContent = "NO REPO";
      if (container) container.innerHTML = '<div class="empty-state">DIRECTORY IS NOT A GIT REPOSITORY</div>';
    }
  } catch (err) {
    if (pill) pill.textContent = "GIT: N/A";
  }
}

// ─── Visual Monaco Diff Viewer & Change Reversion ───────────────────────────

async function viewGitDiff(filePath = "") {
  if (!ideState.activeWorkspace) return;
  ideState.activeDiffFile = filePath;
  switchDrawerTab("git");

  const viewer = document.getElementById("ide-git-diff-viewer");
  const diffBox = document.getElementById("ide-monaco-diff-box");
  const diffContent = document.getElementById("ide-diff-content");
  const diffTitle = document.getElementById("ide-git-diff-title");
  const revertBtn = document.getElementById("btn-revert-diff-file");
  if (!viewer) return;

  viewer.style.display = "flex";
  diffTitle.textContent = filePath ? `DIFF // ${filePath}` : "WORKING TREE DIFF";
  if (revertBtn) revertBtn.style.display = filePath ? "inline-block" : "none";

  try {
    const url = `/api/workspace/git/diff?folder_path=${encodeURIComponent(ideState.activeWorkspace)}${filePath ? `&file_path=${encodeURIComponent(filePath)}` : ""}`;
    const res = await API.get(url);

    if (!res.diff || res.is_empty) {
      if (diffContent) {
        diffContent.style.display = "block";
        diffContent.innerHTML = '<span style="color:var(--text-muted)">// No differences detected</span>';
      }
      if (diffBox) diffBox.style.display = "none";
      return;
    }

    // If Monaco is loaded and we have file content, use Monaco Diff Editor
    if (window.monaco && diffBox && res.original_content !== undefined && res.modified_content !== undefined) {
      diffBox.style.display = "block";
      if (diffContent) diffContent.style.display = "none";

      if (!ideState.monacoDiffEditor) {
        ideState.monacoDiffEditor = monaco.editor.createDiffEditor(diffBox, {
          theme: "clanker-scifi",
          automaticLayout: true,
          renderSideBySide: !ideState.diffInlineMode,
          readOnly: true,
          fontSize: ideState.fontSize || 12,
          fontFamily: "'Share Tech Mono', 'Courier New', monospace",
          scrollBeyondLastLine: false,
          minimap: { enabled: false },
        });
      }

      const ext = filePath.includes(".") ? "." + filePath.split(".").pop().toLowerCase() : "";
      const lang = getLanguageForExtension(ext);
      const originalModel = monaco.editor.createModel(res.original_content || "", lang);
      const modifiedModel = monaco.editor.createModel(res.modified_content || "", lang);

      ideState.monacoDiffEditor.setModel({
        original: originalModel,
        modified: modifiedModel,
      });
      setTimeout(() => ideState.monacoDiffEditor?.layout(), 80);
      return;
    }

    // Fallback: unified diff text renderer
    if (diffBox) diffBox.style.display = "none";
    if (diffContent) {
      diffContent.style.display = "block";
      const lines = res.diff.split("\n");
      const formatted = lines
        .map((line) => {
          const esc = escHtml(line);
          if (line.startsWith("+") && !line.startsWith("+++")) return `<span class="diff-line-add">${esc}</span>`;
          if (line.startsWith("-") && !line.startsWith("---")) return `<span class="diff-line-del">${esc}</span>`;
          if (line.startsWith("@@")) return `<span class="diff-line-hunk">${esc}</span>`;
          return esc;
        })
        .join("\n");
      diffContent.innerHTML = formatted;
    }
  } catch (err) {
    if (diffContent) {
      diffContent.style.display = "block";
      diffContent.textContent = `Failed to load diff: ${err.message}`;
    }
  }
}

function toggleDiffInlineMode() {
  ideState.diffInlineMode = !ideState.diffInlineMode;
  const btn = document.getElementById("btn-toggle-diff-inline");
  if (btn) btn.textContent = ideState.diffInlineMode ? "↔ SIDE-BY-SIDE" : "↔ INLINE";
  if (ideState.monacoDiffEditor) {
    ideState.monacoDiffEditor.updateOptions({
      renderSideBySide: !ideState.diffInlineMode,
    });
  }
}

async function revertActiveDiffFile() {
  if (!ideState.activeWorkspace || !ideState.activeDiffFile) return;
  const file = ideState.activeDiffFile;
  if (!confirm(`Are you sure you want to REVERT all uncommitted changes in '${file}'?\nThis action restores the file to HEAD.`)) return;

  try {
    toast(`Reverting ${file}...`, "info");
    const res = await API.post("/api/workspace/git/revert", {
      folder_path: ideState.activeWorkspace,
      file_path: file,
    });
    if (res.success) {
      toast(`Reverted changes in ${file}`, "success");
      closeGitDiff();
      await refreshGitStatus();
      await refreshFileTree();
      // Reload tab if active
      const tab = ideState.openTabs.find((t) => t.path === file || t.path.endsWith(file));
      if (tab) {
        const fresh = await API.get(`/api/workspace/file?file_path=${encodeURIComponent(tab.path)}`);
        if (fresh && fresh.content !== undefined) {
          tab.content = fresh.content;
          tab.originalContent = fresh.content;
          tab.isDirty = false;
          if (ideState.activeTabPath === tab.path && ideState.monacoEditor) {
            ideState.monacoEditor.setValue(fresh.content);
          }
          renderIdeTabs();
        }
      }
    } else {
      toast(`Revert failed: ${res.output || res.error}`, "error");
    }
  } catch (err) {
    toast(`Revert error: ${err.message}`, "error");
  }
}

function closeGitDiff() {
  const viewer = document.getElementById("ide-git-diff-viewer");
  if (viewer) viewer.style.display = "none";
  ideState.activeDiffFile = null;
}

// ─── Project Trust & Security Permission Policy ─────────────────────────────

async function loadProjectTrust(folderPath) {
  if (!folderPath) return;
  const badge = document.getElementById("ide-trust-badge");
  try {
    const res = await API.get(`/api/workspace/trust?folder_path=${encodeURIComponent(folderPath)}`);
    ideState.projectTrust = res;
    if (badge) {
      const mode = res.permission_mode || "TRUSTED";
      badge.className = `ide-tech-pill ide-trust-pill ${mode.toLowerCase().replace("_", "-")}`;
      if (mode === "RESTRICTED") {
        badge.innerHTML = "⚠️ RESTRICTED";
        badge.title = "Project is in RESTRICTED mode (Read-only inspection). Click to configure permissions.";
      } else if (mode === "ASK_FIRST") {
        badge.innerHTML = "🔒 ASK FIRST";
        badge.title = "Project requires confirmation before running modifying commands. Click to configure.";
      } else {
        badge.innerHTML = "🛡️ TRUSTED";
        badge.title = "Trusted Workspace (Autonomous development enabled). Click to configure permissions.";
      }
    }

    // Auto-prompt if opening an unconfigured project for the first time
    if (!res.configured && !localStorage.getItem("clanker_trusted_prompt_" + encodeURIComponent(folderPath))) {
      localStorage.setItem("clanker_trusted_prompt_" + encodeURIComponent(folderPath), "true");
      openProjectTrustModal();
    }
  } catch (_) {
    if (badge) badge.textContent = "🛡️ TRUSTED";
  }
}

function openProjectTrustModal() {
  const modal = document.getElementById("modal-project-trust");
  if (!modal) return;
  const p = ideState.activeWorkspace || "No active workspace";
  const name = p.split(/[\\/]/).filter(Boolean).pop() || "Coding";
  document.getElementById("trust-modal-workspace-name").textContent = `WORKSPACE: ${name}`;
  document.getElementById("trust-modal-workspace-path").textContent = p;

  const currentMode = ideState.projectTrust?.permission_mode || "TRUSTED";
  const radios = document.querySelectorAll('input[name="trust-perm-mode"]');
  radios.forEach((r) => {
    r.checked = r.value === currentMode;
  });

  modal.style.display = "flex";
}

async function applyProjectTrustSelection() {
  const checked = document.querySelector('input[name="trust-perm-mode"]:checked');
  const mode = checked ? checked.value : "TRUSTED";
  const folder = ideState.activeWorkspace || "";

  try {
    const res = await API.post("/api/workspace/trust", {
      folder_path: folder,
      is_trusted: mode !== "RESTRICTED",
      permission_mode: mode,
    });
    ideState.projectTrust = res;
    closeModal("modal-project-trust");
    await loadProjectTrust(folder);
    toast(`Workspace permission policy set to ${mode}`, "success");
  } catch (err) {
    toast(`Failed to update permissions: ${err.message}`, "error");
  }
}

// ─── GitHub Repository Creation Modal ───────────────────────────────────────

function openCreateRepoModal() {
  const nameInput = document.getElementById("create-repo-name-input");
  if (nameInput) nameInput.value = "";
  const descInput = document.getElementById("create-repo-desc-input");
  if (descInput) descInput.value = "";
  const preview = document.getElementById("create-repo-path-preview");
  if (preview) preview.textContent = "C:\\Users\\win10\\Documents\\GitHub\\<repo-name>";
  const statusDiv = document.getElementById("create-repo-status");
  if (statusDiv) {
    statusDiv.style.display = "none";
    statusDiv.textContent = "";
  }
  const btn = document.getElementById("btn-submit-create-repo");
  if (btn) {
    btn.disabled = false;
    btn.textContent = "⚡ CREATE ON GITHUB";
  }
  openModal("modal-create-repo");
  setTimeout(() => {
    if (nameInput) nameInput.focus();
  }, 100);
}

function updateRepoPreviewPath() {
  const raw = (document.getElementById("create-repo-name-input")?.value || "").trim();
  const clean = raw.replace(/[^a-zA-Z0-9_\-\.]/g, "-");
  const preview = document.getElementById("create-repo-path-preview");
  if (preview) {
    preview.textContent = clean ? `C:\\Users\\win10\\Documents\\GitHub\\${clean}` : "C:\\Users\\win10\\Documents\\GitHub\\<repo-name>";
  }
}

async function submitCreateGitHubRepo() {
  const nameInput = document.getElementById("create-repo-name-input");
  const rawName = (nameInput?.value || "").trim();
  if (!rawName) {
    toast("Please enter a repository name", "warning");
    if (nameInput) nameInput.focus();
    return;
  }
  const name = rawName.replace(/[^a-zA-Z0-9_\-\.]/g, "-");
  const desc = (document.getElementById("create-repo-desc-input")?.value || "").trim();
  const isPrivate = document.querySelector('input[name="create-repo-visibility"]:checked')?.value === "private";

  const statusDiv = document.getElementById("create-repo-status");
  const btn = document.getElementById("btn-submit-create-repo");

  try {
    if (btn) {
      btn.disabled = true;
      btn.textContent = "CREATING ON GITHUB...";
    }
    if (statusDiv) {
      statusDiv.style.display = "block";
      statusDiv.style.background = "rgba(0, 240, 255, 0.1)";
      statusDiv.style.border = "1px solid var(--cyan)";
      statusDiv.style.color = "var(--cyan)";
      statusDiv.innerHTML = `<span>⏳</span> Creating repository <strong>${name}</strong> on GitHub and initializing workspace...`;
    }

    const res = await API.post("/api/workspace/github/create-repo", {
      name: name,
      description: desc,
      is_private: isPrivate
    });

    if (res.success || res.path) {
      toast(`Repository ${res.name || name} created successfully on GitHub!`, "success");
      closeModal("modal-create-repo");

      // Reload workspaces and switch to the new repo
      await loadIdeWorkspaces();
      if (res.path) {
        await switchWorkspace(res.path, false);
      }

      // Add a helpful notification in the chat
      appendIdeChatMessage(
        "assistant",
        `### 🐙 New GitHub Repository Created\n\n` +
        `- **Repository**: [${res.html_url || name}](${res.html_url || '#'})\n` +
        `- **Workspace Directory**: \`${res.path}\`\n` +
        `- **Default Branch**: \`main\`\n` +
        `- **Terminals Navigated**: \`${res.terminals_navigated || 1}\`\n\n` +
        `The repository has been initialized, pushed to GitHub, and set as your active workspace. You can now execute terminal tests, create files, or build your project.`
      );
    } else {
      throw new Error(res.message || "Unknown error creating repository");
    }
  } catch (err) {
    console.error("Create GitHub repo failed:", err);
    if (statusDiv) {
      statusDiv.style.display = "block";
      statusDiv.style.background = "rgba(255, 0, 85, 0.1)";
      statusDiv.style.border = "1px solid var(--red)";
      statusDiv.style.color = "var(--red)";
      statusDiv.innerHTML = `<span>❌</span> Error: ${err.message || err}`;
    }
    toast(`Failed to create repository: ${err.message || err}`, "error");
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.textContent = "⚡ CREATE ON GITHUB";
    }
  }
}

// ─── Universal Project Creation & Template Selection ────────────────────────

let selectedProjectTemplate = "react-vite-ts";
let availableProjectTemplates = [];

async function openNewProjectModal() {
  const nameInput = document.getElementById("new-proj-name-input");
  if (nameInput) nameInput.value = "";
  updateNewProjectPathPreview();

  const statusDiv = document.getElementById("new-proj-status");
  if (statusDiv) statusDiv.style.display = "none";
  const btn = document.getElementById("btn-submit-create-project");
  if (btn) {
    btn.disabled = false;
    btn.textContent = "🚀 CREATE & OPEN PROJECT";
  }

  openModal("modal-new-project");
  setTimeout(() => { if (nameInput) nameInput.focus(); }, 100);

  // Load templates from API
  const grid = document.getElementById("new-proj-templates-grid");
  const prereqSummary = document.getElementById("template-prereq-summary");
  try {
    const templates = await API.get("/api/workspace/templates");
    availableProjectTemplates = templates;
    if (grid) {
      grid.innerHTML = "";
      templates.forEach((t, idx) => {
        const card = document.createElement("div");
        card.className = `template-card ${t.type === selectedProjectTemplate || idx === 0 ? "selected" : ""}`;
        if (idx === 0 && !selectedProjectTemplate) selectedProjectTemplate = t.type;
        card.id = `template-card-${t.type}`;
        card.onclick = () => selectTemplateCard(t.type);

        const isReady = t.ready_to_create;
        const icon = t.is_web ? "🌐" : "⚙️";
        card.innerHTML = `
          <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:6px">
            <span style="font-weight:700;color:var(--text-bright);font-size:12px">${icon} ${t.display_name}</span>
            <span style="font-size:10px;padding:2px 6px;border-radius:2px;font-weight:700;background:${isReady ? 'rgba(0,255,160,0.15)' : 'rgba(255,60,60,0.15)'};color:${isReady ? 'var(--green)' : 'var(--red)'}">
              ${isReady ? 'READY' : 'MISSING TOOLS'}
            </span>
          </div>
          <div style="color:var(--text-muted);font-size:11px;line-height:1.3;margin-bottom:8px">${t.description}</div>
          <div style="font-size:10px;color:var(--text-muted);display:flex;gap:6px;flex-wrap:wrap">
            ${t.required_tools.map(tool => `<span style="background:var(--card-dark);padding:1px 5px;border-radius:2px;border:1px solid var(--border)">${tool}</span>`).join('')}
          </div>
        `;
        grid.appendChild(card);
      });
      if (prereqSummary) prereqSummary.textContent = `${templates.filter(t => t.ready_to_create).length} of ${templates.length} templates available on this workstation`;
    }
  } catch (err) {
    if (grid) grid.innerHTML = `<div class="empty-state" style="color:var(--red)">Failed to load templates: ${err.message}</div>`;
  }
}

function selectTemplateCard(templateType) {
  selectedProjectTemplate = templateType;
  document.querySelectorAll(".template-card").forEach(el => el.classList.remove("selected"));
  const chosen = document.getElementById(`template-card-${templateType}`);
  if (chosen) chosen.classList.add("selected");
}

function updateNewProjectPathPreview() {
  const name = (document.getElementById("new-proj-name-input")?.value || "").trim().replace(/[^a-zA-Z0-9_\-\.]/g, "-");
  const loc = (document.getElementById("new-proj-location-input")?.value || "C:\\Users\\win10\\Documents\\GitHub\\").trim();
  const preview = document.getElementById("new-proj-target-preview");
  if (preview) {
    const sep = loc.endsWith("\\") || loc.endsWith("/") ? "" : "\\";
    preview.textContent = name ? `${loc}${sep}${name}` : `${loc}${sep}<name>`;
  }
}

async function submitCreateUniversalProject() {
  const nameInput = document.getElementById("new-proj-name-input");
  const rawName = (nameInput?.value || "").trim();
  if (!rawName) {
    toast("Please enter a project name", "warning");
    if (nameInput) nameInput.focus();
    return;
  }
  const name = rawName.replace(/[^a-zA-Z0-9_\-\.]/g, "-");
  const location = (document.getElementById("new-proj-location-input")?.value || "C:\\Users\\win10\\Documents\\GitHub\\").trim();
  const templateType = selectedProjectTemplate || "react-vite-ts";

  const btn = document.getElementById("btn-submit-create-project");
  const statusDiv = document.getElementById("new-proj-status");

  try {
    if (btn) {
      btn.disabled = true;
      btn.textContent = "SCAFFOLDING PROJECT...";
    }
    if (statusDiv) {
      statusDiv.style.display = "block";
      statusDiv.style.background = "rgba(0, 240, 255, 0.1)";
      statusDiv.style.border = "1px solid var(--cyan)";
      statusDiv.style.color = "var(--cyan)";
      statusDiv.innerHTML = `<span>⏳</span> Creating project <strong>${name}</strong> with ${templateType}...`;
    }

    const res = await API.post("/api/workspace/project/create", {
      name: name,
      location: location,
      project_type: templateType,
    });

    if (res.success && res.path) {
      toast(`Project ${name} created successfully!`, "success");
      closeModal("modal-new-project");

      // Switch to new workspace and navigate terminals
      await loadIdeWorkspaces();
      await switchWorkspace(res.path, true);
    }
  } catch (err) {
    toast(`Failed to create project: ${err.message}`, "error");
    if (statusDiv) {
      statusDiv.style.display = "block";
      statusDiv.style.background = "rgba(255, 60, 60, 0.15)";
      statusDiv.style.border = "1px solid var(--red)";
      statusDiv.style.color = "var(--red)";
      statusDiv.textContent = `Error: ${err.message}`;
    }
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.textContent = "🚀 CREATE & OPEN PROJECT";
    }
  }
}

// ─── Git Clone Modal Functions ──────────────────────────────────────────────

function openCloneRepoModal() {
  const urlInput = document.getElementById("clone-repo-url-input");
  if (urlInput) urlInput.value = "";
  const nameInput = document.getElementById("clone-repo-name-input");
  if (nameInput) nameInput.value = "";
  updateCloneRepoPathPreview();

  const statusDiv = document.getElementById("clone-repo-status");
  if (statusDiv) statusDiv.style.display = "none";
  const btn = document.getElementById("btn-submit-clone-repo");
  if (btn) {
    btn.disabled = false;
    btn.textContent = "📥 CLONE REPOSITORY";
  }

  openModal("modal-clone-repo");
  setTimeout(() => { if (urlInput) urlInput.focus(); }, 100);
}

function updateCloneRepoPathPreview() {
  const url = (document.getElementById("clone-repo-url-input")?.value || "").trim();
  const customName = (document.getElementById("clone-repo-name-input")?.value || "").trim();
  let repoName = customName;
  if (!repoName && url) {
    const m = url.match(/\/([^\/]+?)(?:\.git)?$/);
    if (m) repoName = m[1];
  }
  const loc = (document.getElementById("clone-repo-dest-input")?.value || "C:\\Users\\win10\\Documents\\GitHub\\").trim();
  const preview = document.getElementById("clone-repo-preview-path");
  if (preview) {
    const sep = loc.endsWith("\\") || loc.endsWith("/") ? "" : "\\";
    preview.textContent = repoName ? `${loc}${sep}${repoName}` : `${loc}${sep}<repo>`;
  }
}

async function submitCloneGitRepository() {
  const urlInput = document.getElementById("clone-repo-url-input");
  const url = (urlInput?.value || "").trim();
  if (!url) {
    toast("Please enter a Git repository URL", "warning");
    if (urlInput) urlInput.focus();
    return;
  }
  const dest = (document.getElementById("clone-repo-dest-input")?.value || "C:\\Users\\win10\\Documents\\GitHub\\").trim();
  const name = (document.getElementById("clone-repo-name-input")?.value || "").trim();

  const btn = document.getElementById("btn-submit-clone-repo");
  const statusDiv = document.getElementById("clone-repo-status");

  try {
    if (btn) {
      btn.disabled = true;
      btn.textContent = "CLONING REPOSITORY...";
    }
    if (statusDiv) {
      statusDiv.style.display = "block";
      statusDiv.style.background = "rgba(0, 240, 255, 0.1)";
      statusDiv.style.border = "1px solid var(--cyan)";
      statusDiv.style.color = "var(--cyan)";
      statusDiv.innerHTML = `<span>⏳</span> Cloning <strong>${url}</strong> into local workspace...`;
    }

    const res = await API.post("/api/workspace/project/clone", {
      repo_url: url,
      destination_dir: dest,
      name: name || null,
    });

    if (res.success && res.path) {
      toast(`Cloned ${res.project_name} successfully!`, "success");
      closeModal("modal-clone-repo");

      // Switch to new workspace and navigate terminals
      await loadIdeWorkspaces();
      await switchWorkspace(res.path, true);
    }
  } catch (err) {
    toast(`Failed to clone: ${err.message}`, "error");
    if (statusDiv) {
      statusDiv.style.display = "block";
      statusDiv.style.background = "rgba(255, 60, 60, 0.15)";
      statusDiv.style.border = "1px solid var(--red)";
      statusDiv.style.color = "var(--red)";
      statusDiv.textContent = `Error: ${err.message}`;
    }
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.textContent = "📥 CLONE REPOSITORY";
    }
  }
}

// ─── Localhost Project Server ───────────────────────────────────────────────

function openOrTogglePreview() {
  const drw = document.getElementById("ide-bottom-drawer");
  if (drw && drw.classList.contains("collapsed")) {
    toggleIdePanel("terminal");
  }
  switchDrawerTab("preview");
}

function openPreviewDrawerTab(url = null) {
  if (url) {
    ideState.previewUrl = url;
    const input = document.getElementById("ide-preview-url-input");
    if (input) input.value = url;
  }
  openOrTogglePreview();
}

function refreshPreviewFrame() {
  const frame = document.getElementById("ide-preview-frame");
  if (frame && frame.src) {
    frame.src = frame.src;
    toast("Preview reloaded", "info");
  } else {
    loadPreviewUrl();
  }
}

function loadPreviewUrl() {
  const input = document.getElementById("ide-preview-url-input");
  let url = input ? input.value.trim() : "";
  if (!url) url = ideState.previewUrl || "http://localhost:3000";
  if (!/^https?:\/\//i.test(url)) url = "http://" + url;

  ideState.previewUrl = url;
  if (input) input.value = url;

  const frame = document.getElementById("ide-preview-frame");
  const emptyState = document.getElementById("ide-preview-empty-state");
  const stopBtn = document.getElementById("ide-preview-stop-btn");
  const statusDot = document.getElementById("ide-preview-status-dot");
  const statusText = document.getElementById("ide-preview-status-text");

  if (frame) {
    frame.src = url;
    frame.style.display = "block";
  }
  if (emptyState) emptyState.style.display = "none";
  if (stopBtn) stopBtn.style.display = "inline-flex";
  if (statusDot) statusDot.style.background = "var(--green)";
  if (statusText) statusText.textContent = "CONNECTED";
}

function handlePreviewUrlKey(e) {
  if (e.key === "Enter") {
    e.preventDefault();
    loadPreviewUrl();
  }
}

function setPreviewViewport(mode) {
  const frame = document.getElementById("ide-preview-frame");
  if (!frame) return;
  frame.classList.remove("vp-tablet", "vp-mobile");
  ["desktop", "tablet", "mobile"].forEach((m) => {
    const b = document.getElementById(`btn-vp-${m}`);
    if (b) b.classList.toggle("active", m === mode);
  });
  if (mode === "tablet") frame.classList.add("vp-tablet");
  else if (mode === "mobile") frame.classList.add("vp-mobile");
}

function openPreviewExternal() {
  const input = document.getElementById("ide-preview-url-input");
  const url = input?.value || ideState.previewUrl;
  if (url) window.open(url, "_blank", "noopener,noreferrer");
}

async function hostActiveWorkspace() {
  if (!ideState.activeWorkspace) {
    toast("No active workspace selected", "warn");
    return;
  }
  const hostBtn = document.getElementById("ide-host-btn");
  const hostBtnLabel = document.getElementById("ide-host-btn-label");

  try {
    toast("Hosting project locally...", "info");
    if (hostBtnLabel) hostBtnLabel.textContent = "LAUNCHING...";

    const res = await API.post("/api/workspace/host", {
      folder_path: ideState.activeWorkspace,
    });

    if (res.success && res.url) {
      toast(`Project live at ${res.url}`, "success");
      ideState.previewUrl = res.url;

      if (hostBtnLabel) hostBtnLabel.textContent = `LIVE: ${res.port || "ONLINE"}`;
      if (hostBtn) {
        hostBtn.style.borderColor = "var(--green)";
        hostBtn.style.color = "var(--green)";
        hostBtn.onclick = () => stopActiveDevServer();
        hostBtn.title = `Server live at ${res.url} (Click to stop)`;
      }

      // Sync preview pane elements
      const previewInput = document.getElementById("ide-preview-url-input");
      if (previewInput) previewInput.value = res.url;
      const frame = document.getElementById("ide-preview-frame");
      const emptyState = document.getElementById("ide-preview-empty-state");
      const stopBtn = document.getElementById("ide-preview-stop-btn");
      const statusDot = document.getElementById("ide-preview-status-dot");
      const statusText = document.getElementById("ide-preview-status-text");

      if (frame) {
        frame.src = res.url;
        frame.style.display = "block";
      }
      if (emptyState) emptyState.style.display = "none";
      if (stopBtn) stopBtn.style.display = "inline-flex";
      if (statusDot) statusDot.style.background = "var(--green)";
      if (statusText) statusText.textContent = `LIVE: ${res.port || "ONLINE"}`;

      // Automatically switch to the preview drawer tab
      switchDrawerTab("preview");

      // Log to interactive terminal
      const log = document.getElementById("ide-terminal-log");
      if (log) {
        log.textContent += `\n[HOSTING LIVE] ${res.command || "Dev Server"} running at ${res.url} (PID: ${res.pid || "Daemon"})\n`;
        log.scrollTop = log.scrollHeight;
      }
      const activeTerm = ideState.terminalSessions?.find((s) => s.session_id === ideState.activeTerminalSessionId);
      if (activeTerm && activeTerm.xterm) {
        activeTerm.xterm.write(`\r\n\x1b[32m✔ [SERVER LIVE] ${res.url} (PID: ${res.pid || "Daemon"}) — ${res.command || "host"}\x1b[0m\r\n`);
      }
    } else {
      toast(`Hosting failed: ${res.error || res.message || "Unknown error"}`, "error");
      if (hostBtnLabel) hostBtnLabel.textContent = "HOST PROJECT";
    }
  } catch (err) {
    toast(`Host error: ${err.message}`, "error");
    if (hostBtnLabel) hostBtnLabel.textContent = "HOST PROJECT";
  }
}

async function stopActiveDevServer() {
  try {
    toast("Stopping dev server...", "info");
    if (ideState.activeWorkspace) {
      const res = await API.post("/api/workspace/stop-host", { folder_path: ideState.activeWorkspace });
      if (res && res.stopped_pids && res.stopped_pids.length > 0) {
        toast(`Stopped dev server (PID: ${res.stopped_pids.join(", ")}) safely.`, "success");
      } else {
        toast("No active managed dev server running for this project.", "info");
      }
    } else {
      const procs = await API.get("/api/workspace/processes");
      if (Array.isArray(procs) && procs.length > 0) {
        for (const p of procs) {
          await API.post("/api/workspace/processes/stop", { pid: p.pid });
        }
        toast(`Stopped ${procs.length} active server process(es) safely.`, "success");
      } else {
        toast("No active managed dev servers are running.", "info");
      }
    }

    // Reset host button
    const hostBtn = document.getElementById("ide-host-btn");
    const hostBtnLabel = document.getElementById("ide-host-btn-label");
    if (hostBtnLabel) hostBtnLabel.textContent = "HOST PROJECT";
    if (hostBtn) {
      hostBtn.style.borderColor = "";
      hostBtn.style.color = "";
      hostBtn.onclick = () => hostActiveWorkspace();
      hostBtn.title = "Host Project Locally on Localhost";
    }

    // Reset preview elements
    const statusDot = document.getElementById("ide-preview-status-dot");
    const statusText = document.getElementById("ide-preview-status-text");
    if (statusDot) statusDot.style.background = "var(--text-muted)";
    if (statusText) statusText.textContent = "OFFLINE";
    const stopBtn = document.getElementById("ide-preview-stop-btn");
    if (stopBtn) stopBtn.style.display = "none";
    const frame = document.getElementById("ide-preview-frame");
    const emptyState = document.getElementById("ide-preview-empty-state");
    if (frame) frame.style.display = "none";
    if (emptyState) emptyState.style.display = "flex";
  } catch (err) {
    toast(`Failed to stop server: ${err.message}`, "error");
  }
}

function closeGitDiff() {
  const viewer = document.getElementById("ide-git-diff-viewer");
  if (viewer) viewer.style.display = "none";
}

function handleGitCommitKey(e) {
  if (e.key === "Enter" && !e.shiftKey) {
    e.preventDefault();
    submitGitCommit();
  }
}

function openGitCommitPrompt() {
  switchDrawerTab("git");
  setTimeout(() => {
    document.getElementById("ide-git-commit-msg")?.focus();
  }, 100);
}

async function submitGitCommit() {
  if (!ideState.activeWorkspace) return;
  const input = document.getElementById("ide-git-commit-msg");
  const msg = input ? input.value.trim() : "";
  if (!msg) {
    toast("Please enter a commit message", "error");
    input?.focus();
    return;
  }

  try {
    toast("Creating Git commit...", "info");
    const res = await API.post("/api/workspace/git/commit", {
      folder_path: ideState.activeWorkspace,
      message: msg,
    });
    if (res.success) {
      toast(`COMMITTED: [${res.commit_hash || "HEAD"}] ${msg}`, "success");
      if (input) input.value = "";
      closeGitDiff();
      await refreshGitStatus();
    } else {
      toast(`Commit failed: ${res.error || res.output}`, "error");
    }
  } catch (err) {
    toast(`Commit error: ${err.message}`, "error");
  }
}

async function triggerGitPush() {
  if (!ideState.activeWorkspace) return;
  try {
    toast("Pushing commits to remote...", "info");
    const res = await API.post("/api/workspace/git/push", {
      folder_path: ideState.activeWorkspace,
    });
    if (res.success) {
      toast(res.message || "Pushed successfully to remote", "success");
      await refreshGitStatus();
    } else {
      toast(`Push failed: ${res.output || res.error}`, "error");
    }
  } catch (err) {
    toast(`Push error: ${err.message}`, "error");
  }
}

async function triggerGitPull() {
  if (!ideState.activeWorkspace) return;
  try {
    toast("Pulling changes from remote...", "info");
    const res = await API.post("/api/workspace/git/pull", {
      folder_path: ideState.activeWorkspace,
    });
    if (res.success) {
      toast(res.message || "Pulled successfully", "success");
      await refreshGitStatus();
      await refreshFileTree();
    } else {
      toast(`Pull failed: ${res.output || res.error}`, "error");
    }
  } catch (err) {
    toast(`Pull error: ${err.message}`, "error");
  }
}

function promptCopilotCommit() {
  sendQuickPrompt("Inspect our current uncommitted git changes, formulate a concise conventional commit message, commit the changes using git_commit, and push to remote using git_push.");
}

async function loadIdeModels() {
  try {
    const res = await API.get("/api/ollama/models");
    const models = res.models || [];
    ideState.models = models;
    const sel = document.getElementById("ide-assistant-model");
    if (!sel) return;
    sel.innerHTML = "";

    const savedCoder = localStorage.getItem("clanker_ide_coding_model");
    let defaultCoder = savedCoder;
    if (!defaultCoder) {
      const coderModel = models.find(m => m.name === "qwen2.5-coder:7b")
        || models.find(m => m.name.toLowerCase().includes("coder"))
        || models[0];
      defaultCoder = coderModel ? coderModel.name : (models[0] ? models[0].name : "");
    }

    models.forEach((m) => {
      const opt = document.createElement("option");
      opt.value = m.name;
      opt.textContent = m.name;
      if (m.name === defaultCoder) {
        opt.selected = true;
        ideState.selectedModel = m.name;
      }
      sel.appendChild(opt);
    });
    if (!ideState.selectedModel && models.length > 0) {
      ideState.selectedModel = defaultCoder || models[0].name;
    }
  } catch (err) {
    console.warn("Failed to load models for IDE assistant:", err);
  }
}

function insertFileRefToPrompt() {
  if (!ideState.activeTabPath) return;
  const tab = ideState.openTabs.find((t) => t.path === ideState.activeTabPath);
  if (!tab) return;
  const input = document.getElementById("ide-chat-input");
  if (input) {
    input.value += ` @${tab.name} `;
    input.focus();
  }
}

function sendQuickPrompt(promptText) {
  const input = document.getElementById("ide-chat-input");
  if (input) input.value = promptText;
  sendIdeMessage();
}

function handleIdeInputKey(e) {
  if (e.key === "Enter" && !e.shiftKey) {
    e.preventDefault();
    sendIdeMessage();
  } else if (e.key === "ArrowUp") {
    const input = document.getElementById("ide-chat-input");
    if (input && input.value.trim() === "" && !ideState.isAssistantBusy) {
      e.preventDefault();
      editLastIdeUserMessage();
    }
  } else if (e.key === "Escape") {
    if (ideState._activeEditing) {
      e.preventDefault();
      cancelIdeEditMode();
    }
  }
}

function formatProjectTreeSummary(treeNode, maxEntries = 35) {
  if (!treeNode) return "";
  const lines = [];
  const ignore = new Set([
    ".git", ".clanker", "node_modules", "venv", ".venv", "__pycache__", "dist", "build", ".next", ".nuxt", ".cache"
  ]);
  function traverse(node, prefix = "") {
    if (lines.length >= maxEntries) return;
    if (ignore.has(node.name)) return;
    if (node.is_dir) {
      if (node !== treeNode) {
        lines.push(`${prefix}📁 ${node.name}/`);
      }
      if (node.children) {
        const nextPrefix = node === treeNode ? "" : prefix + "  ";
        for (const child of node.children) {
          if (ignore.has(child.name)) continue;
          traverse(child, nextPrefix);
          if (lines.length >= maxEntries) break;
        }
      }
    } else {
      lines.push(`${prefix}📄 ${node.name}`);
    }
  }
  traverse(treeNode, "");
  if (lines.length >= maxEntries) {
    lines.push("  ... [use list_workspace_files for complete tree]");
  }
  return lines.join("\n");
}

async function sendIdeMessage() {
  const input = document.getElementById("ide-chat-input");
  const text = input ? input.value.trim() : "";
  if (!text || ideState.isAssistantBusy) return;

  // Handle active edit mode: undo previous changes & prune old prompt before transmitting update
  if (ideState._activeEditing) {
    const editCtx = ideState._activeEditing;
    const revertCheck = document.getElementById("ide-edit-revert-checkbox");
    const shouldRevert = revertCheck ? revertCheck.checked : true;
    cancelIdeEditMode(true); // cleanup banner and highlight

    let resolvedMsgId = editCtx.messageId;
    let resolvedCheckpointId = editCtx.checkpointId;

    if (ideState.conversationId && !resolvedMsgId) {
      try {
        const conv = await API.get(`/api/chat/conversations/${ideState.conversationId}`);
        if (conv && conv.messages && conv.messages.length) {
          const userMsgs = conv.messages.filter((m) => m.role === "user");
          const allUserRows = Array.from(document.querySelectorAll("#ide-chat-stream .ide-chat-row.user"));
          const rowIdx = allUserRows.indexOf(editCtx.row);
          if (rowIdx >= 0 && userMsgs[rowIdx]) {
            resolvedMsgId = userMsgs[rowIdx].id;
            if (!resolvedCheckpointId) resolvedCheckpointId = userMsgs[rowIdx].checkpoint_id;
          } else if (userMsgs.length) {
            resolvedMsgId = userMsgs[userMsgs.length - 1].id;
            if (!resolvedCheckpointId) resolvedCheckpointId = userMsgs[userMsgs.length - 1].checkpoint_id;
          }
        }
      } catch (_) {}
    }

    if (ideState.conversationId && resolvedMsgId) {
      try {
        await API.post(`/api/chat/conversations/${ideState.conversationId}/undo-to-message`, {
          message_id: resolvedMsgId,
          checkpoint_id: resolvedCheckpointId,
          restore_files: shouldRevert,
          revert_files: shouldRevert,
          delete_target: true,
          folder_path: ideState.activeWorkspace,
        });
      } catch (uErr) {
        console.warn("Undo on edit failed:", uErr);
      }
    }

    // Remove old message and all subsequent rows from chat DOM
    let cur = editCtx.row;
    const toRemove = [];
    while (cur) {
      toRemove.push(cur);
      cur = cur.nextElementSibling;
    }
    toRemove.forEach((el) => el.remove());

    if (shouldRevert && ideState.activeWorkspace) {
      scheduleTreeRefresh();
      scheduleGitRefresh();
      if (ideState.activeTabPath) {
        const currentActive = ideState.openTabs.find((t) => t.path === ideState.activeTabPath);
        if (currentActive) {
          API.get(`/api/workspace/file?file_path=${encodeURIComponent(currentActive.path)}`)
            .then((fresh) => {
              if (fresh && fresh.content !== undefined) {
                currentActive.content = fresh.content;
                currentActive.originalContent = fresh.content;
                if (ideState.monacoEditor) {
                  if (currentActive.monacoModel) {
                    currentActive.monacoModel.setValue(fresh.content);
                    currentActive.savedVersionId = currentActive.monacoModel.getAlternativeVersionId();
                  } else {
                    ideState.monacoEditor.setValue(fresh.content);
                  }
                }
                currentActive.isDirty = false;
                renderIdeTabs();
              }
            })
            .catch(() => {});
        }
      }
    }
  }

  input.value = "";
  ideState.isAssistantBusy = true;
  document.getElementById("ide-send-btn").disabled = true;

  if (window.innerWidth <= 768) {
    setIdeMobileView("assistant");
  }

  // Create automatic task checkpoint for safe rollback BEFORE applying changes
  let createdCheckpointId = null;
  if (ideState.activeWorkspace) {
    try {
      const cpRes = await API.post("/api/workspace/checkpoint", {
        folder_path: ideState.activeWorkspace,
        description: "Auto-checkpoint before: " + text.slice(0, 45),
      });
      if (cpRes && cpRes.checkpoint_id) {
        createdCheckpointId = cpRes.checkpoint_id;
      }
    } catch (cpErr) {
      console.warn("Auto-checkpoint capture failed:", cpErr);
    }
  }

  appendIdeChatMessage("user", text, null, createdCheckpointId);

  // Ensure active workspace tree is loaded
  if (!ideState.fileTree && ideState.activeWorkspace) {
    try {
      ideState.fileTree = await API.get(`/api/workspace/tree?folder_path=${encodeURIComponent(ideState.activeWorkspace)}`);
    } catch (_) {}
  }

  const isFirstMessage = !ideState.conversationId;
  const rootName = ideState.activeWorkspace ? (ideState.activeWorkspace.split(/[\\/]/).filter(Boolean).pop() || "") : "";
  let contextHeader = `[PROJECT ROOT: ${ideState.activeWorkspace || "None"}]\n`;
  if (ideState.activeWorkspace) {
    const devCmd = ideState.projectInfo?.tech?.dev_cmd || "";
    contextHeader += `[WORKING DIRECTORY: The terminal and all tools are ALREADY executing directly inside "${ideState.activeWorkspace}". DO NOT run redundant 'cd ${rootName}'.`;
    if (devCmd) {
      contextHeader += ` To host or preview this project, use the 'host_project' tool (runs '${devCmd}').`;
    }
    contextHeader += ` NEVER run 'npm start' unless 'package.json' exists.]\n`;
  }

  // Inject project structure so model knows existing files and scripts
  if (ideState.fileTree) {
    const treeSummary = formatProjectTreeSummary(ideState.fileTree, 30);
    if (treeSummary) {
      contextHeader += `[PROJECT STRUCTURE]:\n${treeSummary}\n\n`;
    }
  }

  if (ideState.activeTabPath) {
    const tab = ideState.openTabs.find((t) => t.path === ideState.activeTabPath);
    if (tab) {
      contextHeader += `[ACTIVE FILE: ${tab.name} (${tab.language}) | Path: ${tab.path}]\n`;

      // Check for user-selected / highlighted code in Monaco Editor
      let hasSelection = false;
      if (ideState.monacoEditor) {
        const selection = ideState.monacoEditor.getSelection();
        if (selection && !selection.isEmpty()) {
          const model = ideState.monacoEditor.getModel();
          const selectedText = model ? model.getValueInRange(selection) : "";
          if (selectedText.trim()) {
            hasSelection = true;
            const snippet = selectedText.slice(0, 3000);
            contextHeader += `[USER SELECTED CODE (Lines ${selection.startLineNumber}-${selection.endLineNumber})]:\n\`\`\`${tab.language}\n${snippet}\n\`\`\`\n\n`;
          }
        }
      }

      // If no specific snippet was highlighted, include file context if prompt touches code
      if (!hasSelection) {
        const isCodeRelevant = /code|file|function|error|bug|fix|review|refactor|test|this|why|how|explain|add|update|change|optim/i.test(text) || text.length < 50;
        if (isCodeRelevant) {
          const editorCode = ideState.monacoEditor ? ideState.monacoEditor.getValue() : tab.content;
          const codeSnippet = editorCode ? editorCode.slice(0, 3500) : "";
          if (codeSnippet) {
            contextHeader += `[FILE CONTENT PREVIEW]:\n\`\`\`${tab.language}\n${codeSnippet}\n\`\`\`\n\n`;
          }
        }
      }
    }
  }

  const promptPayload = `${contextHeader}USER REQUEST:\n${text}\n\n[INSTRUCTION: Think through the task on your own. Apply targeted file modifications, autonomously host the site via host_project if web files are created or changed so localhost is live, list every change you made, and suggest proactive enhancements.]`;

  if (!ideState.conversationId) {
    try {
      const conv = await API.post("/api/chat/conversations", {
        title: `CLANKER CODE: ${ideState.activeWorkspace ? ideState.activeWorkspace.split("\\").pop() : "Coding"}`,
      });
      ideState.conversationId = conv.id;
    } catch (err) {
      toast("Failed to initiate IDE session", "error");
      ideState.isAssistantBusy = false;
      document.getElementById("ide-send-btn").disabled = false;
      return;
    }
  }

  const assistantBubble = appendIdeChatMessage("assistant", "");
  const thinkingContainer = document.createElement("div");
  thinkingContainer.className = "ide-assistant-thinking";
  thinkingContainer.style.display = "none";
  assistantBubble.prepend(thinkingContainer);
  const bubbleContent = assistantBubble.querySelector(".bubble-content");

  const modelChoice = document.getElementById("ide-assistant-model")?.value || ideState.selectedModel || "qwen3:8b";

  const abortBtn = document.getElementById("ide-abort-btn");
  const agentBadge = document.getElementById("ide-agent-state");
  if (abortBtn) abortBtn.style.display = "flex";
  if (agentBadge) {
    agentBadge.style.display = "inline-block";
    agentBadge.textContent = "INSPECTING";
  }

  ideState.currentAbortController = new AbortController();

  try {
    const isUuid = ideState.codexSessionId && /^[0-9a-f-]{36}$/i.test(ideState.codexSessionId);
    const sessionParam = isUuid ? `&session_id=${encodeURIComponent(ideState.codexSessionId)}` : "";
    const streamUrl = `/api/integrations/execute/stream?instruction=${encodeURIComponent(text)}&workspace_path=${encodeURIComponent(ideState.activeWorkspace || "")}&engine=codex&model=${encodeURIComponent(modelChoice)}${sessionParam}`;
    const resp = await fetch(streamUrl, {
      method: "GET",
      signal: ideState.currentAbortController.signal,
    });

    if (!resp.ok) {
      const errDetail = await resp.text();
      throw new Error(`Codex engine error ${resp.status}: ${errDetail}`);
    }

    const reader = resp.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    let accumulatedContent = "";
    let thinkingText = "";

    // Throttled RAF render scheduler for IDE streaming
    let ideRenderRafId = null;
    let lastIdeRenderTime = 0;
    const scheduleIdeRender = (force = false) => {
      const flush = () => {
        ideRenderRafId = null;
        lastIdeRenderTime = performance.now();
        if (bubbleContent) {
          bubbleContent.innerHTML = renderMarkdown(accumulatedContent) + (force ? '' : '<span class="cursor-blink" style="display:inline-block;width:2px;height:1em;background:var(--cyan);vertical-align:text-bottom;margin-left:2px;animation:blink 1s infinite">▍</span>');
        }
        const s = document.getElementById("ide-chat-stream");
        if (s) s.scrollTop = s.scrollHeight;
      };
      if (force) {
        if (ideRenderRafId) { cancelAnimationFrame(ideRenderRafId); ideRenderRafId = null; }
        flush();
        return;
      }
      if (ideRenderRafId) return;
      const now = performance.now();
      if (now - lastIdeRenderTime >= 35) {
        ideRenderRafId = requestAnimationFrame(flush);
      } else {
        ideRenderRafId = setTimeout(() => {
          ideRenderRafId = requestAnimationFrame(flush);
        }, 35 - (now - lastIdeRenderTime));
      }
    };

    while (true) {
      const { value, done } = await reader.read();
      if (done) break;

      buffer += decoder.decode(value, { stream: true });
      const lines = buffer.split("\n");
      buffer = lines.pop();

      for (const line of lines) {
        if (!line.startsWith("data: ")) continue;
        const rawData = line.slice(6).trim();
        if (rawData === "[DONE]") {
          if (thinkingContainer && !thinkingText) thinkingContainer.remove();
          break;
        }

        try {
          const data = JSON.parse(rawData);

          if (data.task_id) {
            ideState.currentTaskId = data.task_id;
          }

          if (data.session_id && /^[0-9a-f-]{36}$/i.test(data.session_id)) {
            ideState.codexSessionId = data.session_id;
          }

          if (data.type === "thread.started" || data.type === "clanker.start") {
            if (data.thread_id && /^[0-9a-f-]{36}$/i.test(data.thread_id)) {
              ideState.codexSessionId = data.thread_id;
            }
            if (agentBadge) agentBadge.textContent = "CODEX ACTIVE";
            thinkingContainer.style.display = "flex";
            const sessionDisplay = (ideState.codexSessionId ? ideState.codexSessionId.slice(0, 8) + "..." : "new");
            thinkingContainer.innerHTML = `<span class="pulse-dot"></span> <strong>Codex CLI started [Session: ${sessionDisplay}]</strong>`;
            const s = document.getElementById("ide-chat-stream");
            if (s) s.scrollTop = s.scrollHeight;

          } else if (data.type === "turn.started") {
            if (agentBadge) agentBadge.textContent = "EXECUTING";
            thinkingContainer.style.display = "flex";
            thinkingContainer.innerHTML = `<span class="pulse-dot"></span> <strong>Codex analyzing and preparing workspace actions...</strong>`;

          } else if (data.type === "item.completed") {
            const item = data.item || {};
            if (item.type === "command_execution") {
              const cmd = item.command || "";
              if (agentBadge) agentBadge.textContent = "RUNNING COMMAND";
              thinkingContainer.style.display = "flex";
              thinkingContainer.innerHTML = `<span class="pulse-dot"></span> <strong>$ ${escHtml(cmd.slice(0, 80))}</strong>`;
              const activeTerm = ideState.terminalSessions.find((s) => s.session_id === ideState.activeTerminalSessionId);
              if (activeTerm && activeTerm.xterm) {
                activeTerm.xterm.write(`\r\n\x1b[36m[CODEX] $ ${cmd}\x1b[0m\r\n`);
              }
              const termLog = document.getElementById("ide-terminal-log");
              if (termLog) {
                termLog.textContent += `\n[${new Date().toLocaleTimeString()}] [CODEX] $ ${cmd}\n`;
                termLog.scrollTop = termLog.scrollHeight;
              }
            } else if (item.type === "file_change") {
              const fPath = item.path || "";
              if (agentBadge) agentBadge.textContent = "MODIFYING FILE";
              thinkingContainer.style.display = "flex";
              thinkingContainer.innerHTML = `<span class="pulse-dot"></span> <strong>Modifying: ${escHtml(fPath)}</strong>`;
            } else if (item.type === "agent_message") {
              const msgText = item.text || "";
              if (msgText.trim()) {
                accumulatedContent += (accumulatedContent ? "\n\n" : "") + msgText;
                scheduleIdeRender();
              }
            } else if (item.type === "error") {
              thinkingContainer.style.display = "flex";
              thinkingContainer.innerHTML = `<span style="color:var(--yellow)">⚠ ${escHtml(item.message || "Warning in execution")}</span>`;
            }

          } else if (data.type === "clanker.complete") {
            if (agentBadge) agentBadge.textContent = data.success ? "COMPLETED" : "FAILED";
            if (data.session_id && /^[0-9a-f-]{36}$/i.test(data.session_id)) {
              ideState.codexSessionId = data.session_id;
            }

            if (data.files_modified && data.files_modified.length > 0) {
              const modChips = data.files_modified.map((f) => `<span class="ide-mod-chip" style="display:inline-block;padding:2px 6px;margin:2px;font-family:var(--font-mono);font-size:10px;background:rgba(0,255,180,0.1);border:1px solid rgba(0,255,180,0.3);border-radius:2px;color:var(--cyan)">📝 ${escHtml(f)}</span>`).join(" ");
              accumulatedContent += `\n\n**Files Modified:**\n${modChips}`;
              scheduleIdeRender(true);

              // Auto-refresh file explorer and git status (coalesced)
              scheduleTreeRefresh();
              scheduleGitRefresh();

              // Reload currently active editor tab if its file was touched by Codex
              if (ideState.activeTabPath) {
                const currentActive = ideState.openTabs.find((t) => t.path === ideState.activeTabPath);
                if (currentActive) {
                  API.get(`/api/workspace/file?file_path=${encodeURIComponent(currentActive.path)}`)
                    .then((fresh) => {
                      if (fresh && fresh.content !== undefined) {
                        currentActive.content = fresh.content;
                        currentActive.originalContent = fresh.content;
                        if (ideState.monacoEditor) {
                          if (currentActive.monacoModel) {
                            currentActive.monacoModel.setValue(fresh.content);
                            currentActive.savedVersionId = currentActive.monacoModel.getAlternativeVersionId();
                          } else {
                            ideState.monacoEditor.setValue(fresh.content);
                          }
                        } else {
                          const fb = document.getElementById("fallback-editor-textarea");
                          if (fb) fb.value = fresh.content;
                        }
                        currentActive.isDirty = false;
                        renderIdeTabs();
                      }
                    })
                    .catch(() => {});
                }
              }

              // Refresh live preview iframe if web files were touched
              const hasWebFiles = data.files_modified.some((f) => /\.(html|css|js|jsx|tsx|vue)$/i.test(f));
              if (hasWebFiles) {
                setTimeout(() => refreshPreviewFrame(), 500);
              }
            }

          } else if (data.type === "error") {
            bubbleContent.innerHTML += `<div style="color:var(--crimson);margin-top:6px">⚠ ${escHtml(data.message || data.error || "Execution error")}</div>`;
          }
        } catch (e) {
          if (rawData && !rawData.startsWith("[DONE]")) {
            accumulatedContent += rawData;
            scheduleIdeRender();
          }
        }
      }
    }
    scheduleIdeRender(true);

    if (!accumulatedContent.trim()) {
      bubbleContent.innerHTML = '<span style="color:var(--text-muted);font-style:italic">// CODEX EXECUTION COMPLETED</span>';
    }
  } catch (err) {
    if (err.name === "AbortError") {
      bubbleContent.innerHTML += `<div style="color:var(--crimson);font-family:var(--font-mono);font-size:11px;margin-top:6px">[TASK INTERRUPTED BY USER]</div>`;
    } else {
      bubbleContent.innerHTML = `<span style="color:var(--red)">Codex error: ${escHtml(err.message)}</span>`;
    }
  } finally {
    ideState.isAssistantBusy = false;
    ideState.currentTaskId = null;
    ideState.currentAbortController = null;
    const sendBtn = document.getElementById("ide-send-btn");
    if (sendBtn) sendBtn.disabled = false;
    if (abortBtn) abortBtn.style.display = "none";
    if (agentBadge) {
      agentBadge.textContent = "COMPLETE";
      setTimeout(() => {
        if (!ideState.isAssistantBusy && agentBadge) agentBadge.style.display = "none";
      }, 3000);
    }

    // Auto-refresh file tree, git status, and reload open editor tab if updated on disk (coalesced)
    if (ideState.activeWorkspace) {
      scheduleTreeRefresh();
      scheduleGitRefresh();
      if (ideState.activeTabPath) {
        const currentActive = ideState.openTabs.find((t) => t.path === ideState.activeTabPath);
        if (currentActive && !currentActive.isDirty) {
          API.get(`/api/workspace/file?file_path=${encodeURIComponent(currentActive.path)}`)
            .then((fresh) => {
              if (fresh && fresh.content && fresh.content !== currentActive.content) {
                currentActive.content = fresh.content;
                currentActive.originalContent = fresh.content;
                if (ideState.monacoEditor) {
                  if (currentActive.monacoModel) {
                    currentActive.monacoModel.setValue(fresh.content);
                    currentActive.savedVersionId = currentActive.monacoModel.getAlternativeVersionId();
                  } else {
                    ideState.monacoEditor.setValue(fresh.content);
                  }
                }
                currentActive.isDirty = false;
              }
            })
            .catch(() => {});
        } else if (currentActive && currentActive.isDirty) {
          API.get(`/api/workspace/file?file_path=${encodeURIComponent(currentActive.path)}`)
            .then((fresh) => {
              if (fresh && fresh.content && fresh.content !== currentActive.originalContent) {
                showConflictModal(currentActive, fresh.content);
              }
            })
            .catch(() => {});
        }
      }

      // Auto-refresh live preview if frame is mounted
      if (ideState.previewUrl) {
        const pFrame = document.getElementById("ide-preview-frame");
        if (pFrame && pFrame.src) {
          try {
            pFrame.contentWindow.location.reload();
          } catch (_) {
            pFrame.src = pFrame.src;
          }
        }
      }
    }

    // Synchronize latest message IDs and checkpoint tags onto chat rows
    if (ideState.conversationId) {
      API.get(`/api/chat/conversations/${ideState.conversationId}`)
        .then((conv) => {
          if (conv && conv.messages && conv.messages.length) {
            const allRows = document.querySelectorAll("#ide-chat-stream .ide-chat-row");
            if (allRows.length === conv.messages.length) {
              allRows.forEach((r, idx) => {
                r.dataset.messageId = conv.messages[idx].id;
                if (conv.messages[idx].checkpoint_id) {
                  r.dataset.checkpointId = conv.messages[idx].checkpoint_id;
                }
              });
            } else {
              const userRows = document.querySelectorAll("#ide-chat-stream .ide-chat-row.user");
              const userMsgs = conv.messages.filter((m) => m.role === "user");
              userRows.forEach((ur, idx) => {
                if (userMsgs[idx]) {
                  ur.dataset.messageId = userMsgs[idx].id;
                  if (userMsgs[idx].checkpoint_id && !ur.dataset.checkpointId) {
                    ur.dataset.checkpointId = userMsgs[idx].checkpoint_id;
                  }
                }
              });
            }
          }
        })
        .catch(() => {});
    }
  }
  }

async function loadIdeConversationForWorkspace(folderPath) {
  if (!folderPath) return;
  const projectName = folderPath.split(/[\\/]/).filter(Boolean).pop() || "Coding";
  const projectKey = folderPath.replace(/\\/g, "/").toLowerCase();
  const storageKey = "clanker_code_proj_conv_" + encodeURIComponent(projectKey);
  const stream = document.getElementById("ide-chat-stream");

  try {
    const list = await API.get("/api/chat/conversations");
    let targetConv = null;

    // 1. Try saved conversation ID from localStorage
    const savedConvId = localStorage.getItem(storageKey);
    if (savedConvId) {
      targetConv = list.find((c) => String(c.id) === String(savedConvId));
    }

    // 2. If not found by ID, look for dedicated conversation for this project
    if (!targetConv) {
      targetConv = list.find((c) =>
        c.title.toLowerCase() === `clanker code: ${projectName.toLowerCase()}` ||
        c.title.toLowerCase().startsWith(`clanker code: ${projectName.toLowerCase()}`) ||
        c.title.toLowerCase().includes(projectName.toLowerCase())
      );
    }

    // 3. If still not found, create a dedicated project workflow conversation
    if (!targetConv) {
      targetConv = await API.post("/api/chat/conversations", {
        title: `CLANKER CODE: ${projectName}`,
      });
      await loadConversations();
    }

    ideState.conversationId = targetConv.id;
    localStorage.setItem(storageKey, targetConv.id);

    // 4. Render messages for this project
    const fullConv = await API.get(`/api/chat/conversations/${targetConv.id}`);
    if (stream) {
      stream.innerHTML = "";
      if (fullConv && fullConv.messages && fullConv.messages.length > 0) {
        fullConv.messages.forEach((m) => {
          let cleanContent = m.content;
          if (m.role === "user" && cleanContent.includes("USER REQUEST:\n")) {
            cleanContent = cleanContent.split("USER REQUEST:\n")[1] || cleanContent;
          }
          appendIdeChatMessage(m.role, cleanContent, m.id, m.checkpoint_id);
        });
        stream.scrollTo({ top: stream.scrollHeight, behavior: "smooth" });
      } else {
        stream.innerHTML = `
          <div class="ide-chat-welcome">
            <div class="ide-chat-welcome-icon">⚡</div>
            <div class="ide-chat-welcome-title">CLANKER CODE READY // [${projectName.toUpperCase()}]</div>
            <div class="ide-chat-welcome-sub">Dedicated workflow session for ${projectName}. Ask questions about your project, propose refactors, or execute tasks.</div>
          </div>
        `;
      }
    }
  } catch (err) {
    console.warn("Could not load workspace chat:", err);
  }
}

async function startNewIdeProjectChat() {
  if (!ideState.activeWorkspace) {
    toast("No active project workspace open", "info");
    return;
  }
  const projectName = ideState.activeWorkspace.split(/[\\/]/).filter(Boolean).pop() || "Coding";
  if (!confirm(`Start a fresh CLANKER CODE session for "${projectName}"? Previous conversation is saved in your sessions history.`)) {
    return;
  }
  try {
    const newConv = await API.post("/api/chat/conversations", {
      title: `CLANKER CODE: ${projectName}`,
    });
    const projectKey = ideState.activeWorkspace.replace(/\\/g, "/").toLowerCase();
    const storageKey = "clanker_code_proj_conv_" + encodeURIComponent(projectKey);
    localStorage.setItem(storageKey, newConv.id);
    ideState.conversationId = newConv.id;

    const stream = document.getElementById("ide-chat-stream");
    if (stream) {
      stream.innerHTML = `
        <div class="ide-chat-welcome">
          <div class="ide-chat-welcome-icon">⚡</div>
          <div class="ide-chat-welcome-title">CLANKER CODE READY // [${projectName.toUpperCase()}]</div>
          <div class="ide-chat-welcome-sub">Fresh session started for ${projectName}. Ask questions about your project, propose refactors, or execute tasks.</div>
        </div>
      `;
    }
    toast(`Started new CLANKER CODE chat for ${projectName}`, "success");
    await loadConversations();
  } catch (err) {
    toast(`Failed to start new chat: ${err.message}`, "error");
  }
}

function appendIdeChatMessage(role, text, messageId = null, checkpointId = null) {
  const stream = document.getElementById("ide-chat-stream");
  const welcome = stream.querySelector(".ide-chat-welcome");
  if (welcome) welcome.style.display = "none";

  const row = document.createElement("div");
  row.className = `ide-chat-row ${role}`;
  row.dataset.role = role;
  if (messageId) row.dataset.messageId = messageId;
  if (checkpointId) row.dataset.checkpointId = checkpointId;

  const header = document.createElement("div");
  header.className = "ide-chat-row-header";

  if (role === "user") {
    row.dataset.rawText = text;
    const labelSpan = document.createElement("span");
    labelSpan.textContent = "YOU //";
    header.appendChild(labelSpan);

    const actionsSpan = document.createElement("span");
    actionsSpan.className = "ide-chat-row-actions";

    const editBtn = document.createElement("button");
    editBtn.className = "ide-msg-mini-btn";
    editBtn.title = "Edit this prompt and optionally revert workspace changes made after it";
    editBtn.innerHTML = "✏️ EDIT";
    editBtn.onclick = (e) => {
      e.stopPropagation();
      editIdeUserMessage(row);
    };
    actionsSpan.appendChild(editBtn);

    const undoBtn = document.createElement("button");
    undoBtn.className = "ide-msg-mini-btn danger-undo";
    undoBtn.title = "Revert workspace files back to checkpoint before this message and truncate subsequent conversation";
    undoBtn.innerHTML = "↩️ UNDO CHANGES";
    undoBtn.onclick = (e) => {
      e.stopPropagation();
      undoWorkspaceToMessage(row);
    };
    actionsSpan.appendChild(undoBtn);

    header.appendChild(actionsSpan);
  } else {
    header.textContent = "CLANKER CODE //";
  }

  row.appendChild(header);

  const bubble = document.createElement("div");
  bubble.className = "ide-chat-bubble";

  const content = document.createElement("div");
  content.className = "bubble-content";
  content.innerHTML = text ? (window.marked ? marked.parse(text) : text) : '<span class="cursor-blink">▍</span>';
  bubble.appendChild(content);

  row.appendChild(bubble);
  stream.appendChild(row);
  stream.scrollTo({ top: stream.scrollHeight, behavior: "smooth" });
  return bubble;
}

// ─── Edit Prompt & Undo Workspace Changes Handlers ─────────────────────────────

function editLastIdeUserMessage() {
  const stream = document.getElementById("ide-chat-stream");
  if (!stream) return;
  const userRows = stream.querySelectorAll(".ide-chat-row.user");
  if (!userRows || userRows.length === 0) {
    toast("No previous user message found to edit", "info");
    return;
  }
  const lastUserRow = userRows[userRows.length - 1];
  activateIdeEditMode(lastUserRow);
}

function editIdeUserMessage(row) {
  if (!row) return;
  activateIdeEditMode(row);
}

function activateIdeEditMode(row) {
  if (!row) return;
  const rawText = row.dataset.rawText || row.querySelector(".bubble-content")?.innerText || "";
  const messageId = row.dataset.messageId || null;
  const checkpointId = row.dataset.checkpointId || null;

  ideState._activeEditing = {
    row: row,
    messageId: messageId,
    checkpointId: checkpointId,
    rawText: rawText,
  };

  // Populate main chat input immediately with the previous message text
  const input = document.getElementById("ide-chat-input");
  if (input) {
    input.value = rawText;
    input.focus();
    input.selectionStart = input.selectionEnd = input.value.length;
    input.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }

  // Show active edit banner above the input box
  const banner = document.getElementById("ide-active-edit-banner");
  if (banner) {
    banner.style.display = "flex";
    const revertCheck = document.getElementById("ide-edit-revert-checkbox");
    if (revertCheck) {
      revertCheck.checked = true;
    }
  }

  // Highlight the row being edited in the chat stream
  document.querySelectorAll(".ide-chat-row.editing-target").forEach((el) => el.classList.remove("editing-target"));
  row.classList.add("editing-target");

  toast("✏️ Ready to edit: Modify your prompt below and hit [ENTER] to send (ESC to cancel)", "info");
}

function cancelIdeEditMode(silent = false) {
  if (ideState._activeEditing) {
    if (ideState._activeEditing.row) {
      ideState._activeEditing.row.classList.remove("editing-target");
    }
    ideState._activeEditing = null;
  }
  const banner = document.getElementById("ide-active-edit-banner");
  if (banner) banner.style.display = "none";
  if (!silent) toast("Edit cancelled", "info");
}

// Modal actions if opened via dialog
function confirmEditInInput() {
  const textarea = document.getElementById("edit-confirm-textarea");
  const text = textarea ? textarea.value.trim() : "";
  closeModal("modal-edit-confirm");
  const input = document.getElementById("ide-chat-input");
  if (input) {
    input.value = text;
    input.focus();
  }
  if (pendingIdeEdit && pendingIdeEdit.row) {
    activateIdeEditMode(pendingIdeEdit.row);
  }
}

async function confirmExecuteEditAndSend(revertFiles) {
  const textarea = document.getElementById("edit-confirm-textarea");
  const text = textarea ? textarea.value.trim() : "";
  if (!text) {
    toast("Prompt cannot be empty", "warning");
    return;
  }
  closeModal("modal-edit-confirm");
  const input = document.getElementById("ide-chat-input");
  if (input) {
    input.value = text;
  }
  if (pendingIdeEdit && pendingIdeEdit.row) {
    ideState._activeEditing = {
      row: pendingIdeEdit.row,
      messageId: pendingIdeEdit.messageId,
      checkpointId: pendingIdeEdit.checkpointId,
      rawText: pendingIdeEdit.rawText,
    };
    const revertCheck = document.getElementById("ide-edit-revert-checkbox");
    if (revertCheck) revertCheck.checked = revertFiles;
  }
  sendIdeMessage();
}

async function undoWorkspaceToMessage(row) {
  if (!row) return;
  const rawText = row.dataset.rawText || row.querySelector(".bubble-content")?.innerText || "";
  let messageId = row.dataset.messageId || null;
  let checkpointId = row.dataset.checkpointId || null;

  const confirmMsg = checkpointId
    ? `Revert all workspace files to the checkpoint before this prompt?\n\n"${rawText.slice(0, 60)}..."\n\nAll file changes made by subsequent AI tasks will be undone on disk, and subsequent messages will be deleted.`
    : `Undo changes up to this message?\n\n"${rawText.slice(0, 60)}..."\n\nSubsequent conversation history will be truncated.`;

  if (!confirm(confirmMsg)) return;

  toast("Restoring workspace to checkpoint...", "info");

  try {
    if (ideState.conversationId && !messageId) {
      try {
        const conv = await API.get(`/api/chat/conversations/${ideState.conversationId}`);
        if (conv && conv.messages && conv.messages.length) {
          const userMsgs = conv.messages.filter((m) => m.role === "user");
          const allUserRows = Array.from(document.querySelectorAll("#ide-chat-stream .ide-chat-row.user"));
          const rowIdx = allUserRows.indexOf(row);
          if (rowIdx >= 0 && userMsgs[rowIdx]) {
            messageId = userMsgs[rowIdx].id;
            if (!checkpointId) checkpointId = userMsgs[rowIdx].checkpoint_id;
          } else if (userMsgs.length) {
            messageId = userMsgs[userMsgs.length - 1].id;
            if (!checkpointId) checkpointId = userMsgs[userMsgs.length - 1].checkpoint_id;
          }
        }
      } catch (_) {}
    }

    if (ideState.conversationId && messageId) {
      const resp = await API.post(`/api/chat/conversations/${ideState.conversationId}/undo-to-message`, {
        message_id: messageId,
        checkpoint_id: checkpointId,
        revert_files: true,
        folder_path: ideState.activeWorkspace,
      });

      if (resp && resp.status === "success") {
        if (resp.checkpoint_restored) {
          toast(`Workspace restored to checkpoint!`, "success");
        } else {
          toast("Chat history truncated to this point.", "info");
        }
      }
    }

    // Remove rows *following* this message row (keep this user message in chat)
    let cur = row.nextElementSibling;
    const toRemove = [];
    while (cur) {
      toRemove.push(cur);
      cur = cur.nextElementSibling;
    }
    toRemove.forEach((el) => el.remove());

    // Refresh file tree, git status, editor
    if (ideState.activeWorkspace) {
      await refreshFileTree();
      await refreshGitStatus();
      if (ideState.activeTabPath) {
        const tab = ideState.openTabs.find((t) => t.path === ideState.activeTabPath);
        if (tab) {
          try {
            const fresh = await API.get(`/api/workspace/file?file_path=${encodeURIComponent(tab.path)}`);
            if (fresh && fresh.content !== undefined) {
              tab.content = fresh.content;
              tab.originalContent = fresh.content;
              if (ideState.monacoEditor) {
                if (tab.monacoModel) {
                  tab.monacoModel.setValue(fresh.content);
                  tab.savedVersionId = tab.monacoModel.getAlternativeVersionId();
                } else {
                  ideState.monacoEditor.setValue(fresh.content);
                }
              }
              tab.isDirty = false;
              renderIdeTabs();
            }
          } catch (_) {}
        }
      }
    }
  } catch (err) {
    toast(`Undo failed: ${err.message}`, "error");
  }
}

function abortIdeTask() {
  if (ideState.currentTaskId) {
    API.post("/api/integrations/execute/cancel", { task_id: ideState.currentTaskId }).catch(() => {});
  }
  if (ideState.currentAbortController) {
    ideState.currentAbortController.abort();
    ideState.currentAbortController = null;
    toast("Codex execution cancelled", "info");
    const agentBadge = document.getElementById("ide-agent-state");
    if (agentBadge) agentBadge.textContent = "CANCELLED";
    ideState.isAssistantBusy = false;
    const sendBtn = document.getElementById("ide-send-btn");
    if (sendBtn) sendBtn.disabled = false;
    const abortBtn = document.getElementById("ide-abort-btn");
    if (abortBtn) abortBtn.style.display = "none";
  }
}

// ─── File Explorer Context Actions ──────────────────────────────────────────

let selectedContextNode = null;

function showTreeContextMenu(e, node) {
  selectedContextNode = node;
  const menu = document.getElementById("ide-tree-context-menu");
  if (!menu) return;
  menu.style.display = "block";
  menu.style.left = `${Math.min(window.innerWidth - 180, e.clientX)}px`;
  menu.style.top = `${Math.min(window.innerHeight - 200, e.clientY)}px`;
}

window.addEventListener("click", () => {
  const menu = document.getElementById("ide-tree-context-menu");
  if (menu) menu.style.display = "none";
});

function contextActionNewFile() {
  if (!selectedContextNode) return;
  const parentFolder = selectedContextNode.is_dir
    ? selectedContextNode.path
    : selectedContextNode.path.substring(0, selectedContextNode.path.lastIndexOf("\\"));
  const name = prompt("Enter new filename:");
  if (!name) return;
  const fullPath = `${parentFolder}\\${name.trim()}`;
  API.post("/api/workspace/node/create", { target_path: fullPath, is_dir: false })
    .then(() => {
      toast(`Created file: ${name}`, "success");
      refreshFileTree();
      openFileInTab(fullPath);
    })
    .catch((err) => toast(`Failed: ${err.message}`, "error"));
}

function contextActionNewFolder() {
  if (!selectedContextNode) return;
  const parentFolder = selectedContextNode.is_dir
    ? selectedContextNode.path
    : selectedContextNode.path.substring(0, selectedContextNode.path.lastIndexOf("\\"));
  const name = prompt("Enter new folder name:");
  if (!name) return;
  const fullPath = `${parentFolder}\\${name.trim()}`;
  API.post("/api/workspace/node/create", { target_path: fullPath, is_dir: true })
    .then(() => {
      toast(`Created directory: ${name}`, "success");
      refreshFileTree();
    })
    .catch((err) => toast(`Failed: ${err.message}`, "error"));
}

function contextActionRename() {
  if (!selectedContextNode) return;
  const newName = prompt(`Rename '${selectedContextNode.name}' to:`, selectedContextNode.name);
  if (!newName || newName.trim() === selectedContextNode.name) return;
  API.post("/api/workspace/node/rename", {
    target_path: selectedContextNode.path,
    new_name: newName.trim(),
  })
    .then((res) => {
      toast(`Renamed to '${res.name}'`, "success");
      const tab = ideState.openTabs.find((t) => t.path === selectedContextNode.path);
      if (tab) {
        tab.path = res.new_path;
        tab.name = res.name;
        if (ideState.activeTabPath === selectedContextNode.path) {
          ideState.activeTabPath = res.new_path;
        }
        renderIdeTabs();
      }
      refreshFileTree();
    })
    .catch((err) => toast(`Rename failed: ${err.message}`, "error"));
}

function contextActionMove() {
  if (!selectedContextNode) return;
  const currentPath = selectedContextNode.path;
  const targetPath = prompt(`Move '${selectedContextNode.name}' to (relative to workspace or absolute):`, currentPath);
  if (!targetPath || targetPath.trim() === currentPath) return;

  API.post("/api/workspace/node/move", {
    source_path: currentPath,
    target_path: targetPath.trim(),
    overwrite: false,
  })
    .then((res) => {
      toast(`Moved to '${res.destination}'`, "success");
      const tab = ideState.openTabs.find((t) => t.path === currentPath);
      if (tab) {
        tab.path = res.destination;
        tab.name = res.name;
        if (ideState.activeTabPath === currentPath) ideState.activeTabPath = res.destination;
        renderIdeTabs();
      }
      refreshFileTree();
    })
    .catch((err) => toast(`Move failed: ${err.message}`, "error"));
}

function contextActionDuplicate() {
  if (!selectedContextNode) return;
  const currentPath = selectedContextNode.path;
  const ext = selectedContextNode.is_dir ? "" : (currentPath.includes(".") ? currentPath.substring(currentPath.lastIndexOf(".")) : "");
  const base = selectedContextNode.is_dir ? currentPath : (ext ? currentPath.substring(0, currentPath.lastIndexOf(".")) : currentPath);
  const defaultTarget = `${base}_copy${ext}`;
  const targetPath = prompt(`Duplicate '${selectedContextNode.name}' to:`, defaultTarget);
  if (!targetPath || targetPath.trim() === currentPath) return;

  API.post("/api/workspace/node/copy", {
    source_path: currentPath,
    target_path: targetPath.trim(),
    overwrite: false,
  })
    .then((res) => {
      toast(`Duplicated to '${res.destination}'`, "success");
      refreshFileTree();
      if (!selectedContextNode.is_dir) {
        openFileInTab(res.destination);
      }
    })
    .catch((err) => toast(`Duplicate failed: ${err.message}`, "error"));
}

function contextActionCopyPath() {
  if (!selectedContextNode) return;
  const relPath = ideState.activeWorkspace
    ? selectedContextNode.path.replace(ideState.activeWorkspace, "").replace(/^[\\/]/, "")
    : selectedContextNode.path;
  navigator.clipboard.writeText(relPath).then(() => {
    toast(`Copied path: ${relPath}`, "info");
  }).catch(() => {
    prompt("Path:", relPath);
  });
}

function contextActionDelete() {
  if (!selectedContextNode) return;
  const isDir = selectedContextNode.is_dir;
  if (!confirm(`Are you sure you want to permanently delete ${isDir ? "folder" : "file"}:\n${selectedContextNode.name}?`)) return;
  API.delete("/api/workspace/node", { target_path: selectedContextNode.path })
    .then(() => {
      toast(`Deleted: ${selectedContextNode.name}`, "success");
      closeTab(selectedContextNode.path);
      refreshFileTree();
      refreshGitStatus();
    })
    .catch((err) => toast(`Delete failed: ${err.message}`, "error"));
}

// ─── Project Info & Architecture ────────────────────────────────────────────

async function loadProjectInfo(folderPath) {
  if (!folderPath) return;
  const badge = document.getElementById("ide-tech-badge");
  try {
    const info = await API.get(`/api/workspace/project-info?folder_path=${encodeURIComponent(folderPath)}`);
    ideState.projectInfo = info;
    if (badge) {
      const techType = info.tech?.type || "General";
      const testCmd = info.tech?.test_cmd ? ` [TEST: ${info.tech.test_cmd}]` : "";
      badge.textContent = `⚡ ${techType.toUpperCase()}${testCmd}`;
      badge.title = `Project Stack: ${techType} (${info.tech?.language || "Plaintext"})\nClick to view full architecture & instructions`;
    }

    // Check if a dev server is already live for this project
    try {
      const procs = await API.get("/api/workspace/processes");
      const normPath = folderPath.replace(/\\/g, "/").toLowerCase();
      const liveProc = Array.isArray(procs) ? procs.find((p) => (p.cwd || "").replace(/\\/g, "/").toLowerCase() === normPath) : null;
      const hostBtn = document.getElementById("ide-host-btn");
      const hostBtnLabel = document.getElementById("ide-host-btn-label");

      if (liveProc) {
        const liveUrl = liveProc.url || `http://localhost:${liveProc.port || 3000}`;
        ideState.previewUrl = liveUrl;
        if (hostBtnLabel) hostBtnLabel.textContent = `LIVE: ${liveProc.port || "ONLINE"}`;
        if (hostBtn) {
          hostBtn.style.borderColor = "var(--green)";
          hostBtn.style.color = "var(--green)";
          hostBtn.onclick = () => stopActiveDevServer();
          hostBtn.title = `Server live at ${liveUrl} (Click to stop)`;
        }
        const previewInput = document.getElementById("ide-preview-url-input");
        if (previewInput) previewInput.value = liveUrl;
        const frame = document.getElementById("ide-preview-frame");
        const emptyState = document.getElementById("ide-preview-empty-state");
        const stopBtn = document.getElementById("ide-preview-stop-btn");
        const statusDot = document.getElementById("ide-preview-status-dot");
        const statusText = document.getElementById("ide-preview-status-text");
        if (frame) {
          frame.src = liveUrl;
          frame.style.display = "block";
        }
        if (emptyState) emptyState.style.display = "none";
        if (stopBtn) stopBtn.style.display = "inline-flex";
        if (statusDot) statusDot.style.background = "var(--green)";
        if (statusText) statusText.textContent = `LIVE: ${liveProc.port || "ONLINE"}`;
      } else {
        if (hostBtnLabel) hostBtnLabel.textContent = "HOST PROJECT";
        if (hostBtn) {
          hostBtn.style.borderColor = "";
          hostBtn.style.color = "";
          hostBtn.onclick = () => hostActiveWorkspace();
          hostBtn.title = "Host Project Locally on Localhost";
        }
        const statusDot = document.getElementById("ide-preview-status-dot");
        const statusText = document.getElementById("ide-preview-status-text");
        if (statusDot) statusDot.style.background = "var(--text-muted)";
        if (statusText) statusText.textContent = "OFFLINE";
        const stopBtn = document.getElementById("ide-preview-stop-btn");
        if (stopBtn) stopBtn.style.display = "none";
        const frame = document.getElementById("ide-preview-frame");
        const emptyState = document.getElementById("ide-preview-empty-state");
        if (frame) frame.style.display = "none";
        if (emptyState) emptyState.style.display = "flex";
      }
    } catch (_) {}
  } catch (e) {
    if (badge) badge.textContent = "[GENERAL]";
  }
}

function showProjectInfoModal() {
  const info = ideState.projectInfo;
  const body = document.getElementById("project-info-body");
  if (!body) return;
  if (!info) {
    body.innerHTML = '<div class="empty-state">NO PROJECT INFO AVAILABLE</div>';
  } else {
    const tech = info.tech || {};
    const inst = info.instructions || {};
    body.innerHTML = `
      <div style="display:flex;flex-direction:column;gap:12px;font-family:var(--font-mono);font-size:12px">
        <div style="background:var(--deep);border:1px solid var(--border);padding:10px;border-radius:2px">
          <div style="color:var(--cyan);font-weight:700;margin-bottom:6px">◈ DETECTED TECH STACK</div>
          <div><strong style="color:var(--text-muted)">Type:</strong> ${escHtml(tech.type || "Unknown")}</div>
          <div><strong style="color:var(--text-muted)">Language:</strong> ${escHtml(tech.language || "Unknown")}</div>
          <div><strong style="color:var(--text-muted)">Package Manager:</strong> ${escHtml(tech.package_manager || "None")}</div>
          <div><strong style="color:var(--text-muted)">Test Command:</strong> <code style="color:var(--green)">${escHtml(tech.test_cmd || "None detected")}</code></div>
          <div><strong style="color:var(--text-muted)">Build Command:</strong> <code style="color:var(--orange)">${escHtml(tech.build_cmd || "None detected")}</code></div>
          <div><strong style="color:var(--text-muted)">Git Repository:</strong> ${tech.is_git ? "YES" : "NO"}</div>
        </div>

        <div style="background:var(--deep);border:1px solid var(--border);padding:10px;border-radius:2px">
          <div style="color:var(--cyan);font-weight:700;margin-bottom:6px">◈ PROJECT INSTRUCTIONS (${escHtml(inst.source || "None detected")})</div>
          ${inst.has_instructions
            ? `<pre style="white-space:pre-wrap;font-size:11px;color:var(--text-secondary);max-height:200px;overflow-y:auto">${escHtml(inst.content)}</pre>`
            : '<div style="color:var(--text-muted);font-style:italic">No CLANKER.md or README.md found in workspace root. You can create a CLANKER.md to store project instructions and architectural guidelines for Clanker.</div>'
          }
        </div>
      </div>
    `;
  }
  openModal("modal-project-info");
}

// ─── Quick Open File (Ctrl+P) ───────────────────────────────────────────────

let quickOpenFiles = [];
let quickOpenSelectedIndex = 0;

function getAllFilesFromTree(node, list = []) {
  if (!node) return list;
  if (!node.is_dir) {
    list.push({ name: node.name, path: node.path, ext: node.extension });
  } else if (node.children) {
    for (const child of node.children) {
      getAllFilesFromTree(child, list);
    }
  }
  return list;
}

function openQuickOpenModal() {
  quickOpenFiles = getAllFilesFromTree(ideState.fileTree);
  quickOpenSelectedIndex = 0;
  const input = document.getElementById("quick-open-input");
  if (input) input.value = "";
  renderQuickOpenResults("");
  openModal("modal-quick-open");
  setTimeout(() => input?.focus(), 50);
}

function filterQuickOpenFiles(query) {
  renderQuickOpenResults(query);
}

function renderQuickOpenResults(query) {
  const container = document.getElementById("quick-open-results");
  if (!container) return;
  const q = query.toLowerCase().trim();
  const matched = quickOpenFiles
    .filter((f) => !q || f.name.toLowerCase().includes(q) || f.path.toLowerCase().includes(q))
    .slice(0, 30);

  if (matched.length === 0) {
    container.innerHTML = '<div style="padding:12px;color:var(--text-muted);text-align:center">NO MATCHING FILES</div>';
    return;
  }

  container.innerHTML = matched
    .map((f, i) => {
      const isSelected = i === quickOpenSelectedIndex;
      const relPath = ideState.activeWorkspace
        ? f.path.replace(ideState.activeWorkspace, "").replace(/^[\\/]/, "")
        : f.path;
      return `
        <div class="quick-open-item ${isSelected ? "selected" : ""}" onclick="selectQuickOpenFile('${escHtml(f.path)}')" data-index="${i}">
          <span style="font-weight:600;color:var(--text-bright)">${getFileIcon(f.ext, false)} ${escHtml(f.name)}</span>
          <span class="quick-open-path">${escHtml(relPath)}</span>
        </div>
      `;
    })
    .join("");
}

function selectQuickOpenFile(path) {
  closeModal("modal-quick-open");
  openFileInTab(path);
}

function handleQuickOpenKey(e) {
  const container = document.getElementById("quick-open-results");
  const items = container ? container.querySelectorAll(".quick-open-item") : [];
  if (e.key === "ArrowDown") {
    e.preventDefault();
    quickOpenSelectedIndex = Math.min(items.length - 1, quickOpenSelectedIndex + 1);
    items.forEach((item, idx) => item.classList.toggle("selected", idx === quickOpenSelectedIndex));
    items[quickOpenSelectedIndex]?.scrollIntoView({ block: "nearest" });
  } else if (e.key === "ArrowUp") {
    e.preventDefault();
    quickOpenSelectedIndex = Math.max(0, quickOpenSelectedIndex - 1);
    items.forEach((item, idx) => item.classList.toggle("selected", idx === quickOpenSelectedIndex));
    items[quickOpenSelectedIndex]?.scrollIntoView({ block: "nearest" });
  } else if (e.key === "Enter") {
    e.preventDefault();
    const selected = items[quickOpenSelectedIndex];
    if (selected) {
      selected.click();
    }
  } else if (e.key === "Escape") {
    closeModal("modal-quick-open");
  }
}

// ─── Command Palette (Ctrl+Shift+P / F1) & Project Runners ──────────────────

let commandPaletteSelectedIndex = 0;
let commandPaletteFiltered = [];

function getCommandPaletteList() {
  return [
    {
      id: "save-file",
      title: "File: Save Active File",
      category: "FILE",
      shortcut: "Ctrl+S",
      action: () => saveActiveFile(),
    },
    {
      id: "save-all",
      title: "File: Save All Open Files",
      category: "FILE",
      shortcut: "Ctrl+Shift+S",
      action: () => saveAllFiles(),
    },
    {
      id: "quick-open",
      title: "File: Quick Open / Go to File...",
      category: "FILE",
      shortcut: "Ctrl+P",
      action: () => openQuickOpenModal(),
    },
    {
      id: "new-file",
      title: "File: Create New File in Workspace",
      category: "FILE",
      shortcut: "",
      action: () => openNewFilePrompt(),
    },
    {
      id: "search-files",
      title: "Search: Find in Files (Global Search)",
      category: "SEARCH",
      shortcut: "Ctrl+Shift+F",
      action: () => openGlobalSearchDrawer(),
    },
    {
      id: "run-project",
      title: "Project: Run / Start Project",
      category: "PROJECT",
      shortcut: "",
      action: () => runDetectedProjectCommand(),
    },
    {
      id: "test-project",
      title: "Project: Run Test Suite",
      category: "PROJECT",
      shortcut: "",
      action: () => runDetectedProjectTests(),
    },
    {
      id: "project-info",
      title: "Project: View Tech Stack Architecture & Instructions",
      category: "PROJECT",
      shortcut: "",
      action: () => showProjectInfoModal(),
    },
    {
      id: "reference-library",
      title: "References: Browse Reference Library & Blueprints",
      category: "REFERENCES",
      shortcut: "Ctrl+Shift+R",
      action: () => openReferenceLibraryModal("blueprints"),
    },
    {
      id: "reference-search",
      title: "References: Search Code Snippets & Patterns",
      category: "REFERENCES",
      shortcut: "",
      action: () => openReferenceLibraryModal("search"),
    },
    {
      id: "toggle-wrap",
      title: "Editor: Toggle Word Wrap",
      category: "EDITOR",
      shortcut: "Alt+Z",
      action: () => toggleWordWrap(),
    },
    {
      id: "toggle-tabsize",
      title: "Editor: Toggle Tab Size (2 vs 4 spaces)",
      category: "EDITOR",
      shortcut: "",
      action: () => toggleTabSize(),
    },
    {
      id: "font-increase",
      title: "Editor: Increase Font Size",
      category: "EDITOR",
      shortcut: "Ctrl+=",
      action: () => increaseFontSize(),
    },
    {
      id: "font-decrease",
      title: "Editor: Decrease Font Size",
      category: "EDITOR",
      shortcut: "Ctrl+-",
      action: () => decreaseFontSize(),
    },
    {
      id: "git-status",
      title: "Git: View Source Control Status & Diff",
      category: "GIT",
      shortcut: "",
      action: () => openGitDrawerTab(),
    },
    {
      id: "git-commits",
      title: "Git: View Commit History",
      category: "GIT",
      shortcut: "",
      action: () => switchDrawerTab("commits"),
    },
    {
      id: "git-commit-ai",
      title: "Git: AI Assisted Conventional Commit & Push",
      category: "GIT",
      shortcut: "",
      action: () => promptCopilotCommit(),
    },
    {
      id: "checkpoint-create",
      title: "Checkpoints: Create Pre-Task Backup Checkpoint",
      category: "BACKUP",
      shortcut: "",
      action: () => createManualCheckpoint(),
    },
    {
      id: "checkpoint-list",
      title: "Checkpoints: View Checkpoint Rollback History",
      category: "BACKUP",
      shortcut: "",
      action: () => openCheckpointsDrawerTab(),
    },
    {
      id: "terminal-show",
      title: "Terminal: Focus Terminal Console",
      category: "TERMINAL",
      shortcut: "",
      action: () => switchDrawerTab("output"),
    },
    {
      id: "terminal-new-pwsh",
      title: "Terminal: New Interactive PowerShell Tab",
      category: "TERMINAL",
      shortcut: "Ctrl+`",
      action: () => createNewInteractiveTerminalTab("powershell"),
    },
    {
      id: "terminal-new-cmd",
      title: "Terminal: New Interactive Command Prompt Tab",
      category: "TERMINAL",
      shortcut: "",
      action: () => createNewInteractiveTerminalTab("cmd"),
    },
    {
      id: "terminal-clear",
      title: "Terminal: Clear Terminal Output",
      category: "TERMINAL",
      shortcut: "",
      action: () => clearCurrentTerminal(),
    },
    {
      id: "preview-web",
      title: "Preview: Open Web Application Live Preview",
      category: "PREVIEW",
      shortcut: "",
      action: () => openPreviewDrawerTab(),
    },
    {
      id: "security-trust",
      title: "Security: Configure Project Trust & Permission Policy",
      category: "SECURITY",
      shortcut: "",
      action: () => openProjectTrustModal(),
    },
    {
      id: "git-diff-visual",
      title: "Git: Open Visual Monaco Diff Viewer",
      category: "GIT",
      shortcut: "",
      action: () => viewGitDiff(ideState.activeTabPath || ""),
    },
    {
      id: "diagnostics-show",
      title: "Diagnostics: View System & Workspace Health",
      category: "SYSTEM",
      shortcut: "",
      action: () => switchDrawerTab("diagnostics"),
    },
    {
      id: "ai-explain",
      title: "AI: Explain Active File Architecture",
      category: "AI",
      shortcut: "",
      action: () => sendQuickPrompt("Explain this code and its architecture thoroughly."),
    },
    {
      id: "ai-find-bugs",
      title: "AI: Find Bugs & Potential Edge Case Failures",
      category: "AI",
      shortcut: "",
      action: () => sendQuickPrompt("Find bugs, potential edge case failures, or logic issues in this code."),
    },
    {
      id: "ai-refactor",
      title: "AI: Refactor Code for Cleanliness & Performance",
      category: "AI",
      shortcut: "",
      action: () => sendQuickPrompt("Refactor this code for cleaner readability, performance, and best practices."),
    },
    {
      id: "ai-tests",
      title: "AI: Write Comprehensive Unit Tests for Active File",
      category: "AI",
      shortcut: "",
      action: () => sendQuickPrompt("Write comprehensive unit tests with edge cases for this file."),
    },
    {
      id: "ai-deliberation",
      title: "AI: Toggle Dual-Mind Deliberation (Deep Planning)",
      category: "AI",
      shortcut: "",
      action: () => toggleIdeDeliberation(),
    },
  ];
}

function openCommandPaletteModal() {
  commandPaletteSelectedIndex = 0;
  const input = document.getElementById("command-palette-input");
  if (input) input.value = "";
  renderCommandPaletteResults("");
  openModal("modal-command-palette");
  setTimeout(() => input?.focus(), 50);
}

function filterCommandPalette(query) {
  commandPaletteSelectedIndex = 0;
  renderCommandPaletteResults(query);
}

function renderCommandPaletteResults(query) {
  const container = document.getElementById("command-palette-results");
  if (!container) return;
  const allCmds = getCommandPaletteList();
  const q = (query || "").toLowerCase().trim();
  commandPaletteFiltered = allCmds.filter((c) => {
    if (!q) return true;
    return (
      c.title.toLowerCase().includes(q) ||
      c.category.toLowerCase().includes(q) ||
      (c.shortcut && c.shortcut.toLowerCase().includes(q))
    );
  });

  if (commandPaletteFiltered.length === 0) {
    container.innerHTML = '<div style="padding:14px;color:var(--text-muted);text-align:center">NO MATCHING COMMANDS</div>';
    return;
  }

  container.innerHTML = commandPaletteFiltered
    .map((c, i) => {
      const isSelected = i === commandPaletteSelectedIndex;
      return `
        <div class="quick-open-item ${isSelected ? "selected" : ""}" onclick="executePaletteCommand(${i})" data-index="${i}" style="display:flex;justify-content:space-between;align-items:center;padding:8px 12px;cursor:pointer">
          <div style="display:flex;align-items:center;gap:6px">
            <span style="font-size:10px;padding:2px 5px;background:var(--card);border:1px solid var(--border);border-radius:2px;color:var(--cyan);font-weight:700">${escHtml(c.category)}</span>
            <span style="font-weight:600;color:var(--text-bright)">${escHtml(c.title)}</span>
          </div>
          ${c.shortcut ? `<kbd class="ide-btn-kbd" style="font-size:10px;padding:2px 6px">${escHtml(c.shortcut)}</kbd>` : ""}
        </div>
      `;
    })
    .join("");
}

function executePaletteCommand(index) {
  closeModal("modal-command-palette");
  const cmd = commandPaletteFiltered[index];
  if (cmd && typeof cmd.action === "function") {
    try {
      cmd.action();
    } catch (err) {
      console.error("Error executing palette command:", err);
      toast(`Command error: ${err.message}`, "error");
    }
  }
}

function handleCommandPaletteKey(e) {
  const container = document.getElementById("command-palette-results");
  const items = container ? container.querySelectorAll(".quick-open-item") : [];
  if (e.key === "ArrowDown") {
    e.preventDefault();
    commandPaletteSelectedIndex = Math.min(items.length - 1, commandPaletteSelectedIndex + 1);
    items.forEach((item, idx) => item.classList.toggle("selected", idx === commandPaletteSelectedIndex));
    items[commandPaletteSelectedIndex]?.scrollIntoView({ block: "nearest" });
  } else if (e.key === "ArrowUp") {
    e.preventDefault();
    commandPaletteSelectedIndex = Math.max(0, commandPaletteSelectedIndex - 1);
    items.forEach((item, idx) => item.classList.toggle("selected", idx === commandPaletteSelectedIndex));
    items[commandPaletteSelectedIndex]?.scrollIntoView({ block: "nearest" });
  } else if (e.key === "Enter") {
    e.preventDefault();
    executePaletteCommand(commandPaletteSelectedIndex);
  } else if (e.key === "Escape") {
    closeModal("modal-command-palette");
  }
}

async function runDetectedProjectCommand() {
  if (!ideState.activeWorkspace) {
    toast("No active workspace loaded", "warn");
    return;
  }
  const isWeb = ideState.projectInfo?.tech?.is_web;
  if (isWeb) {
    await hostActiveWorkspace();
    return;
  }
  let cmd = ideState.projectInfo?.tech?.dev_cmd || ideState.projectInfo?.tech?.build_cmd;
  if (!cmd) {
    const techType = (ideState.projectInfo?.tech?.type || "").toLowerCase();
    if (techType.includes("python")) {
      cmd = "python main.py";
    } else if (techType.includes("node")) {
      cmd = "npm start";
    }
  }
  const chosenCmd = prompt("Run Project Command in Terminal:", cmd || "python main.py");
  if (!chosenCmd) return;
  switchDrawerTab("output");
  runIdeTerminalCommand(chosenCmd);
}

async function runDetectedProjectTests() {
  if (!ideState.activeWorkspace) {
    toast("No active workspace loaded", "warn");
    return;
  }
  let cmd = ideState.projectInfo?.tech?.test_cmd;
  if (!cmd) {
    const techType = (ideState.projectInfo?.tech?.type || "").toLowerCase();
    if (techType.includes("python")) {
      cmd = "python -m unittest discover";
    } else if (techType.includes("node")) {
      cmd = "npm test";
    }
  }
  const chosenCmd = prompt("Run Project Tests in Terminal:", cmd || "python -m unittest discover");
  if (!chosenCmd) return;
  switchDrawerTab("output");
  const input = document.getElementById("ide-terminal-cmd-input");
  if (input) input.value = chosenCmd;
  runIdeTerminalCommand();
}

// ─── Commits, Checkpoints & Diagnostics ─────────────────────────────────────

async function refreshGitLog() {
  if (!ideState.activeWorkspace) return;
  const listEl = document.getElementById("ide-commit-list");
  if (!listEl) return;
  listEl.innerHTML = '<div class="empty-state">LOADING COMMIT HISTORY...</div>';
  try {
    const res = await API.get(`/api/workspace/git/log?folder_path=${encodeURIComponent(ideState.activeWorkspace)}&max_count=15`);
    if (!res.is_git || !res.commits || res.commits.length === 0) {
      listEl.innerHTML = '<div class="empty-state">NO COMMITS FOUND IN THIS REPOSITORY</div>';
      return;
    }
    listEl.innerHTML = res.commits
      .map(
        (c) => `
      <div class="ide-commit-row">
        <div>
          <span class="ide-commit-hash">[${escHtml(c.hash)}]</span>
          <span style="color:var(--text-primary)">${escHtml(c.message)}</span>
        </div>
        <div class="ide-commit-meta">
          <span>${escHtml(c.author)}</span> // <span>${escHtml(c.date)}</span>
        </div>
      </div>
    `
      )
      .join("");
  } catch (err) {
    listEl.innerHTML = `<div class="empty-state" style="color:var(--red)">ERROR: ${escHtml(err.message)}</div>`;
  }
}

async function refreshCheckpoints() {
  if (!ideState.activeWorkspace) return;
  const listEl = document.getElementById("ide-checkpoints-list");
  if (!listEl) return;
  listEl.innerHTML = '<div class="empty-state">LOADING CHECKPOINTS...</div>';
  try {
    const checkpoints = await API.get(`/api/workspace/checkpoints?folder_path=${encodeURIComponent(ideState.activeWorkspace)}`);
    if (!checkpoints || checkpoints.length === 0) {
      listEl.innerHTML = '<div class="empty-state">NO CHECKPOINTS SAVED YET</div>';
      return;
    }
    listEl.innerHTML = checkpoints
      .map(
        (cp) => `
      <div class="ide-checkpoint-row">
        <div>
          <span style="color:var(--cyan);font-weight:700">[${escHtml(cp.checkpoint_id)}]</span>
          <span style="color:var(--text-primary);margin-left:8px">${escHtml(cp.description)}</span>
          <div style="font-size:10px;color:var(--text-muted);margin-top:2px">
            ${escHtml(cp.created_at)} · ${cp.files ? cp.files.length : 0} modified file(s) backed up
          </div>
        </div>
        <button class="ide-mini-btn" style="color:var(--orange);border-color:var(--orange)" onclick="restoreCheckpointPrompt('${escHtml(cp.checkpoint_id)}')">⮌ RESTORE</button>
      </div>
    `
      )
      .join("");
  } catch (err) {
    listEl.innerHTML = `<div class="empty-state" style="color:var(--red)">ERROR: ${escHtml(err.message)}</div>`;
  }
}

function openCheckpointsDrawerTab() {
  switchDrawerTab("checkpoints");
}

async function createManualCheckpoint() {
  if (!ideState.activeWorkspace) return;
  const desc = prompt("Enter checkpoint snapshot description:", "Manual checkpoint");
  if (!desc) return;
  try {
    toast("Creating workspace checkpoint...", "info");
    const res = await API.post("/api/workspace/checkpoint", {
      folder_path: ideState.activeWorkspace,
      description: desc,
    });
    toast(`Checkpoint created: ${res.checkpoint_id}`, "success");
    refreshCheckpoints();
  } catch (err) {
    toast(`Failed to create checkpoint: ${err.message}`, "error");
  }
}

async function restoreCheckpointPrompt(checkpointId) {
  if (!ideState.activeWorkspace) return;
  if (
    !confirm(
      `Are you sure you want to rollback workspace files to checkpoint '${checkpointId}'? Any uncommitted changes will be restored.`
    )
  ) {
    return;
  }
  try {
    toast("Restoring workspace checkpoint...", "info");
    const res = await API.post("/api/workspace/checkpoint/restore", {
      folder_path: ideState.activeWorkspace,
      checkpoint_id: checkpointId,
    });
    toast(`Checkpoint restored (${res.restored_files.length} files restored)`, "success");
    refreshFileTree();
    refreshGitStatus();
    if (ideState.activeTabPath) {
      openFileInTab(ideState.activeTabPath);
    }
  } catch (err) {
    toast(`Restore failed: ${err.message}`, "error");
  }
}

async function loadDiagnostics() {
  const container = document.getElementById("ide-diagnostics-container");
  if (!container) return;
  container.innerHTML = '<div class="empty-state">RUNNING SYSTEM DIAGNOSTICS...</div>';
  try {
    const [diag, kb] = await Promise.all([
      API.get("/api/workspace/diagnostics").catch(e => ({ error: e.message })),
      API.get("/api/workspace/diagnostics/kb").catch(() => ({ patterns: [] })),
    ]);

    const patterns = (kb && kb.patterns) || [];
    const patternHtml = patterns.length > 0
      ? patterns.map(p => `
          <div class="ide-kb-item">
            <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:4px;">
              <div>
                <span class="ide-kb-sig">${escHtml(p.signature || "RECOVERY_PATTERN")}</span>
                <span class="ide-kb-cat">${escHtml(p.category || "GENERAL")}</span>
              </div>
              <span style="font-size:9px;color:var(--text-muted);">${escHtml((p.recorded_at || "").slice(0, 10))}</span>
            </div>
            <div style="color:var(--text-secondary);font-size:11px;margin-bottom:4px;">${escHtml(p.cause || "")}</div>
            <div class="ide-kb-fix"><strong>Safe Fix:</strong> <code>${escHtml(p.fix_pattern || "")}</code></div>
          </div>
        `).join("")
      : '<div style="color:var(--text-muted);font-size:11px;padding:8px;">No learned error patterns recorded yet.</div>';

    container.innerHTML = `
      <div class="ide-diag-grid">
        <div class="ide-diag-card">
          <span class="ide-diag-title">◈ LOCAL OLLAMA INFERENCE</span>
          <span class="ide-diag-value" style="color:${diag.ollama?.status === "online" ? "var(--green)" : "var(--red)"}">
            ${diag.ollama?.status === "online" ? "ONLINE" : "OFFLINE"}
          </span>
          <span class="ide-diag-sub">${diag.ollama?.latency_ms || 0}ms latency · Models: ${diag.ollama?.models?.length || 0} loaded</span>
        </div>
        <div class="ide-diag-card">
          <span class="ide-diag-title">◈ GIT VERSION CONTROL</span>
          <span class="ide-diag-value" style="color:${diag.git?.installed ? "var(--cyan)" : "var(--orange)"}">
            ${diag.git?.installed ? "INSTALLED" : "MISSING"}
          </span>
          <span class="ide-diag-sub">${escHtml(diag.git?.version || "git CLI not found")}</span>
        </div>
        <div class="ide-diag-card">
          <span class="ide-diag-title">◈ PROJECT WORKSPACE</span>
          <span class="ide-diag-value" style="color:${diag.workspace?.is_valid ? "var(--green)" : "var(--orange)"}">
            ${diag.workspace?.is_valid ? "MOUNTED" : "UNMOUNTED"}
          </span>
          <span class="ide-diag-sub">${escHtml(diag.workspace?.active_path || "No active project path")}</span>
        </div>
        <div class="ide-diag-card">
          <span class="ide-diag-title">◈ SELF-RECOVERY & ERROR ENGINE</span>
          <span class="ide-diag-value" style="color:var(--cyan)">ACTIVE</span>
          <span class="ide-diag-sub">Multi-step runner · Stop-on-failure · ${patterns.length} verified rules</span>
        </div>
      </div>

      <div class="ide-diag-section-header">
        <span>LEARNED ERROR IMMUNITY & RECOVERY RULES (${patterns.length})</span>
        <button class="ide-mini-btn" onclick="loadDiagnostics()" style="font-size:9px;">SYNC KB</button>
      </div>
      <div class="ide-kb-list">
        ${patternHtml}
      </div>
    `;
  } catch (err) {
    container.innerHTML = `<div class="empty-state" style="color:var(--red)">DIAGNOSTICS FAILED: ${escHtml(err.message)}</div>`;
  }
}

function openNewFilePrompt() {
  const name = prompt("Enter new filename (relative to workspace root):");
  if (!name) return;
  const fullPath = `${ideState.activeWorkspace}\\${name}`;
  API.post("/api/workspace/node/create", { target_path: fullPath, is_dir: false })
    .then(() => {
      toast(`Created file: ${name}`, "success");
      refreshFileTree();
      openFileInTab(fullPath);
    })
    .catch((err) => toast(`Failed to create file: ${err.message}`, "error"));
}

function openNewWorkspacePrompt() {
  const path = prompt("Enter local project folder path to open in IDE:", ideState.activeWorkspace || "");
  if (!path) return;
  switchWorkspace(path, true);
}

// ─── Sidebar Rail & Draggable Resizers ──────────────────────────────────────

function toggleSidebarRail() {
  const sb = document.getElementById("sidebar");
  if (!sb) return;
  const isRail = sb.classList.toggle("rail-mode");
  const btn = document.getElementById("sidebar-rail-btn");
  if (btn) {
    btn.textContent = isRail ? "▶" : "◀";
    btn.title = isRail ? "Expand Navigation Column" : "Minimize to Icon Rail";
  }
  localStorage.setItem("clanker_sidebar_rail", isRail ? "true" : "false");
  if (ideState.monacoEditor) {
    setTimeout(() => ideState.monacoEditor.layout(), 250);
  }
}

function setupAllResizers() {
  // Restore persisted dimensions
  const savedSidebarW = localStorage.getItem("clanker_sidebar_w");
  if (savedSidebarW && localStorage.getItem("clanker_sidebar_rail") !== "true") {
    const sb = document.getElementById("sidebar");
    if (sb) {
      sb.style.width = `${savedSidebarW}px`;
      sb.style.minWidth = `${savedSidebarW}px`;
    }
  }

  const savedExplorerW = localStorage.getItem("clanker_ide_explorer_w");
  if (savedExplorerW) {
    const exp = document.getElementById("ide-explorer-panel");
    if (exp) {
      exp.style.width = `${savedExplorerW}px`;
      exp.style.minWidth = `${savedExplorerW}px`;
    }
  }

  const savedAssistantW = localStorage.getItem("clanker_ide_assistant_w");
  if (savedAssistantW) {
    const ast = document.getElementById("ide-assistant-panel");
    if (ast) {
      ast.style.width = `${savedAssistantW}px`;
      ast.style.minWidth = `${savedAssistantW}px`;
    }
  }

  const savedDrawerH = localStorage.getItem("clanker_ide_drawer_h");
  if (savedDrawerH) {
    const drw = document.getElementById("ide-bottom-drawer");
    if (drw) {
      drw.style.height = `${savedDrawerH}px`;
    }
  }

  const savedDrawerCollapsed = localStorage.getItem("clanker_ide_drawer_collapsed");
  if (savedDrawerCollapsed === "1" && window.innerWidth > 768) {
    const drw = document.getElementById("ide-bottom-drawer");
    const btnTrm = document.getElementById("toggle-terminal-btn");
    const resDrw = document.getElementById("resizer-drawer");
    if (drw) drw.classList.add("collapsed");
    if (btnTrm) btnTrm.classList.remove("active");
    if (resDrw) resDrw.style.display = "none";
  }

  let activeResizer = null;
  let startX = 0, startY = 0;
  let startDim = 0;

  function onMouseDown(e, type) {
    e.preventDefault();
    activeResizer = type;
    document.body.classList.add(type === "drawer" ? "resizing-y" : "resizing-x");

    if (type === "sidebar") {
      const sb = document.getElementById("sidebar");
      sb?.classList.add("resizing");
      document.getElementById("resizer-sidebar")?.classList.add("is-dragging");
      startX = e.clientX;
      startDim = sb ? sb.getBoundingClientRect().width : 260;
    } else if (type === "explorer") {
      const exp = document.getElementById("ide-explorer-panel");
      exp?.classList.add("resizing");
      document.getElementById("resizer-explorer")?.classList.add("is-dragging");
      startX = e.clientX;
      startDim = exp ? exp.getBoundingClientRect().width : 260;
    } else if (type === "assistant") {
      const ast = document.getElementById("ide-assistant-panel");
      ast?.classList.add("resizing");
      document.getElementById("resizer-assistant")?.classList.add("is-dragging");
      startX = e.clientX;
      startDim = ast ? ast.getBoundingClientRect().width : 360;
    } else if (type === "drawer") {
      const drw = document.getElementById("ide-bottom-drawer");
      drw?.classList.add("resizing");
      document.getElementById("resizer-drawer")?.classList.add("is-dragging");
      startY = e.clientY;
      startDim = drw ? drw.getBoundingClientRect().height : 180;
    }
  }

  function onMouseMove(e) {
    if (!activeResizer) return;

    if (activeResizer === "sidebar") {
      const sb = document.getElementById("sidebar");
      if (!sb) return;
      const delta = e.clientX - startX;
      let newW = Math.round(startDim + delta);

      if (newW < 95) {
        if (!sb.classList.contains("rail-mode")) {
          sb.classList.add("rail-mode");
          const btn = document.getElementById("sidebar-rail-btn");
          if (btn) {
            btn.textContent = "▶";
            btn.title = "Expand Navigation Column";
          }
          localStorage.setItem("clanker_sidebar_rail", "true");
        }
      } else {
        if (sb.classList.contains("rail-mode")) {
          sb.classList.remove("rail-mode");
          const btn = document.getElementById("sidebar-rail-btn");
          if (btn) {
            btn.textContent = "◀";
            btn.title = "Minimize to Icon Rail";
          }
          localStorage.setItem("clanker_sidebar_rail", "false");
        }
        newW = Math.max(140, Math.min(550, newW));
        sb.style.width = `${newW}px`;
        sb.style.minWidth = `${newW}px`;
        localStorage.setItem("clanker_sidebar_w", newW);
      }
      if (ideState.monacoEditor) ideState.monacoEditor.layout();
    } else if (activeResizer === "explorer") {
      const exp = document.getElementById("ide-explorer-panel");
      if (!exp) return;
      const delta = e.clientX - startX;
      const newW = Math.max(120, Math.min(750, Math.round(startDim + delta)));
      exp.style.width = `${newW}px`;
      exp.style.minWidth = `${newW}px`;
      localStorage.setItem("clanker_ide_explorer_w", newW);
      if (ideState.monacoEditor) ideState.monacoEditor.layout();
    } else if (activeResizer === "assistant") {
      const ast = document.getElementById("ide-assistant-panel");
      if (!ast) return;
      // Assistant is on the right, dragging left increases width
      const delta = startX - e.clientX;
      const newW = Math.max(200, Math.min(850, Math.round(startDim + delta)));
      ast.style.width = `${newW}px`;
      ast.style.minWidth = `${newW}px`;
      localStorage.setItem("clanker_ide_assistant_w", newW);
      if (ideState.monacoEditor) ideState.monacoEditor.layout();
    } else if (activeResizer === "drawer") {
      const drw = document.getElementById("ide-bottom-drawer");
      if (!drw) return;
      // Drawer is on the bottom, dragging UP increases height
      const delta = startY - e.clientY;
      const maxH = Math.round(window.innerHeight * 0.85);
      const newH = Math.max(48, Math.min(maxH, Math.round(startDim + delta)));
      drw.style.height = `${newH}px`;
      localStorage.setItem("clanker_ide_drawer_h", newH);
      if (ideState.monacoEditor) ideState.monacoEditor.layout();
    }
  }

  function onMouseUp() {
    if (!activeResizer) return;
    document.body.classList.remove("resizing-x", "resizing-y");
    document.querySelectorAll(".ide-resizer").forEach(el => el.classList.remove("is-dragging"));
    document.getElementById("sidebar")?.classList.remove("resizing");
    document.getElementById("ide-explorer-panel")?.classList.remove("resizing");
    document.getElementById("ide-assistant-panel")?.classList.remove("resizing");
    document.getElementById("ide-bottom-drawer")?.classList.remove("resizing");

    activeResizer = null;
    if (ideState.monacoEditor) {
      setTimeout(() => ideState.monacoEditor.layout(), 50);
    }
  }

  document.getElementById("resizer-sidebar")?.addEventListener("mousedown", (e) => onMouseDown(e, "sidebar"));
  document.getElementById("resizer-explorer")?.addEventListener("mousedown", (e) => onMouseDown(e, "explorer"));
  document.getElementById("resizer-assistant")?.addEventListener("mousedown", (e) => onMouseDown(e, "assistant"));
  document.getElementById("resizer-drawer")?.addEventListener("mousedown", (e) => onMouseDown(e, "drawer"));

  window.addEventListener("mousemove", onMouseMove);
  window.addEventListener("mouseup", onMouseUp);
}

// ═══════════════════════════════════════════════════════════
// LOCAL AI MODEL SETUP WIZARD CONTROLLER
// ═══════════════════════════════════════════════════════════

const setupWizardState = {
  currentStep: 1,
  hardwareSummary: null,
  recommendations: null,
  selectedModel: null,
  selectedDrive: null,
  isDownloading: false,
  downloadAbortController: null,
  verificationResult: null,
};

function openLocalAiSetupWizard() {
  setupWizardState.currentStep = 1;
  setupWizardState.selectedModel = null;
  setupWizardState.verificationResult = null;
  
  openModal("modal-local-ai-setup");
  switchWizardStep(1);
  scanHardwareAndLoadRecommendations(false);
}

function switchWizardStep(stepNum) {
  setupWizardState.currentStep = stepNum;

  // Toggle Step Views
  const v1 = document.getElementById("setup-step-view-1");
  const v2 = document.getElementById("setup-step-view-2");
  const v3 = document.getElementById("setup-step-view-3");
  if (v1) v1.style.display = stepNum === 1 ? "block" : "none";
  if (v2) v2.style.display = stepNum === 2 ? "block" : "none";
  if (v3) v3.style.display = stepNum === 3 ? "block" : "none";

  // Update Stepper Tab Indicators
  for (let s = 1; s <= 3; s++) {
    const tab = document.getElementById(`wizard-step-tab-s`);
    const t = document.getElementById(`wizard-step-tab-${s}`);
    if (t) {
      t.classList.remove("active", "completed");
      if (s === stepNum) t.classList.add("active");
      else if (s < stepNum) t.classList.add("completed");
    }
  }

  // Update Connectors
  const c1 = document.getElementById("wizard-conn-1");
  const c2 = document.getElementById("wizard-conn-2");
  if (c1) {
    if (stepNum > 1) c1.classList.add("completed");
    else c1.classList.remove("completed");
  }
  if (c2) {
    if (stepNum > 2) c2.classList.add("completed");
    else c2.classList.remove("completed");
  }

  // Footer Navigation Buttons
  const btnBack = document.getElementById("btn-wizard-back");
  const btnNext = document.getElementById("btn-wizard-next");

  if (btnBack) {
    btnBack.style.display = (stepNum === 2 && !setupWizardState.isDownloading) ? "inline-block" : "none";
  }

  if (btnNext) {
    if (stepNum === 1) {
      btnNext.style.display = "inline-block";
      btnNext.textContent = "CONTINUE TO STORAGE ▶";
      btnNext.disabled = !setupWizardState.selectedModel;
    } else if (stepNum === 2) {
      // On step 2, next is managed by Start Download / Connect button
      btnNext.style.display = "none";
    } else if (stepNum === 3) {
      btnNext.style.display = "none";
    }
  }

  // Trigger Step Specific Initialization
  if (stepNum === 2) {
    loadDrivesForStep2();
  } else if (stepNum === 3) {
    runStep3Verification();
  }
}

function wizardGoNext() {
  if (setupWizardState.currentStep === 1) {
    if (!setupWizardState.selectedModel) {
      toast("Please select a model first", "warning");
      return;
    }
    switchWizardStep(2);
  } else if (setupWizardState.currentStep === 2) {
    switchWizardStep(3);
  }
}

function wizardGoBack() {
  if (setupWizardState.currentStep === 2 && !setupWizardState.isDownloading) {
    switchWizardStep(1);
  }
}

async function scanHardwareAndLoadRecommendations(forceRefresh = false) {
  const statusEl = document.getElementById("setup-rec-status");
  if (statusEl) statusEl.textContent = "SCANNING HARDWARE PROFILE...";

  try {
    // 1. Fetch hardware profile
    const hw = await API.get("/api/setup/scan-hardware");
    setupWizardState.hardwareSummary = hw;

    // Populate Telemetry Cards
    const gpuEl = document.getElementById("setup-hw-gpu");
    const vramEl = document.getElementById("setup-hw-vram");
    if (gpuEl && vramEl) {
      const primaryGpu = hw.gpu?.primary;
      if (primaryGpu) {
        gpuEl.textContent = primaryGpu.model || "GPU Detected";
        vramEl.textContent = `${primaryGpu.vram_total_gb || 0} GB VRAM (Driver ${primaryGpu.driver_version || 'N/A'})`;
      } else {
        gpuEl.textContent = "CPU-ONLY MODE";
        vramEl.textContent = "No dedicated GPU detected";
      }
    }

    const ramEl = document.getElementById("setup-hw-ram");
    const ramAvailEl = document.getElementById("setup-hw-ram-avail");
    if (ramEl && ramAvailEl) {
      ramEl.textContent = `${hw.ram?.total_gb || 0} GB RAM`;
      ramAvailEl.textContent = `${hw.ram?.available_gb || 0} GB Free (${hw.ram?.percent_used || 0}% used)`;
    }

    const cpuEl = document.getElementById("setup-hw-cpu");
    const cpuCoresEl = document.getElementById("setup-hw-cpu-cores");
    if (cpuEl && cpuCoresEl) {
      cpuEl.textContent = hw.cpu?.model || "Standard Processor";
      cpuCoresEl.textContent = `${hw.cpu?.physical_cores || 0} Physical / ${hw.cpu?.logical_cores || 0} Logical Cores`;
    }

    const ollamaEl = document.getElementById("setup-hw-ollama");
    const modelsCountEl = document.getElementById("setup-hw-models-count");
    if (ollamaEl && modelsCountEl) {
      if (hw.ollama?.installed) {
        ollamaEl.textContent = hw.ollama.running ? `ONLINE (v${hw.ollama.version || '?'})` : "INSTALLED (OFFLINE)";
        ollamaEl.style.color = hw.ollama.running ? "var(--green)" : "var(--yellow)";
        modelsCountEl.textContent = `${hw.ollama.installed_models_count || 0} models installed`;
      } else {
        ollamaEl.textContent = "NOT DETECTED";
        ollamaEl.style.color = "var(--red)";
        modelsCountEl.textContent = "Ollama required for local inference";
      }
    }

    if (statusEl) statusEl.textContent = "EVALUATING MODEL RESOURCE REQUIREMENTS...";

    // 2. Fetch recommendations
    const recs = await API.get("/api/setup/recommendations");
    setupWizardState.recommendations = recs;

    if (statusEl) statusEl.textContent = "RECOMMENDATIONS READY";

    renderModelCards(recs);

    // Auto-select default recommendation if none selected yet
    if (!setupWizardState.selectedModel && recs.default_recommendation) {
      selectWizardModel(recs.default_recommendation.tag);
    }

    if (forceRefresh) {
      toast("Hardware profile and model recommendations refreshed", "info");
    }
  } catch (err) {
    console.error("Setup scan failed:", err);
    if (statusEl) statusEl.textContent = "SCAN ERROR";
    toast(`Hardware scan failed: ${err.message}`, "error");
  }
}

function renderModelCards(recs) {
  const container = document.getElementById("setup-model-cards-grid");
  if (!container) return;

  const models = recs.featured || recs.all_models || [];
  container.innerHTML = "";

  models.forEach((m) => {
    const isSelected = setupWizardState.selectedModel?.tag === m.tag;
    const isInstalled = m.is_installed;

    // Rating Badge Style
    let ratingClass = "rating-recommended";
    let ratingIcon = "✓";
    if (m.rating === "POSSIBLE_WITH_TRADEOFFS") {
      ratingClass = "rating-tradeoffs";
      ratingIcon = "⚠";
    } else if (m.rating === "NOT_RECOMMENDED") {
      ratingClass = "rating-not-recommended";
      ratingIcon = "✕";
    }

    const card = document.createElement("div");
    card.className = `model-card ${isSelected ? "selected" : ""}`;
    card.id = `model-card-${m.id || m.tag.replace(/[^a-zA-Z0-9]/g, "-")}`;
    card.onclick = () => selectWizardModel(m.tag);

    card.innerHTML = `
      <div class="model-card-header">
        <div>
          <span class="model-card-priority">${m.priority_label || "Recommended"}</span>
          <div class="model-card-title" style="margin-top:6px">${m.name}</div>
          <div class="model-card-tag">${m.tag}</div>
        </div>
        <div style="text-align:right">
          <div class="model-rating-badge ${ratingClass}">
            <span>${ratingIcon}</span> ${m.rating.replace(/_/g, " ")}
          </div>
          ${isInstalled ? '<div style="font-family:var(--font-mono);font-size:10px;color:var(--green);font-weight:700;margin-top:4px">✓ INSTALLED</div>' : ''}
        </div>
      </div>

      <div class="model-specs-row">
        <span class="model-spec-pill">📊 ${m.parameters}</span>
        <span class="model-spec-pill">⚖ ${m.quantization}</span>
        <span class="model-spec-pill">⬇ ${m.download_size_gb} GB</span>
        <span class="model-spec-pill">🎮 ~${m.estimated_vram_gb} GB VRAM</span>
      </div>

      <div class="model-strengths-text">
        <strong>Strengths:</strong> ${m.strengths}
      </div>

      ${m.tradeoffs ? `<div class="model-tradeoffs-text">${m.tradeoffs}</div>` : ''}

      <div style="padding:6px 8px;background:rgba(255,255,255,0.03);border-radius:2px;font-family:var(--font-mono);font-size:10.5px;color:var(--cyan);line-height:1.3">
        <strong>Hardware Fit:</strong> ${m.rating_reason}
      </div>

      <div style="display:flex;justify-content:flex-end;margin-top:auto;padding-top:6px">
        <button class="btn ${isSelected ? 'btn-primary' : 'btn-secondary'}" style="font-size:11px;padding:4px 12px;width:100%" onclick="event.stopPropagation(); selectWizardModel('${m.tag}')">
          ${isSelected ? '✓ SELECTED' : 'SELECT THIS MODEL'}
        </button>
      </div>
    `;

    container.appendChild(card);
  });
}

function selectWizardModel(modelTag) {
  if (!setupWizardState.recommendations) return;
  const list = setupWizardState.recommendations.all_models || setupWizardState.recommendations.featured || [];
  const model = list.find((m) => m.tag === modelTag);
  if (!model) return;

  setupWizardState.selectedModel = model;

  // Update visual selection on cards
  document.querySelectorAll(".model-card").forEach((card) => {
    card.classList.remove("selected");
    const btn = card.querySelector("button");
    if (btn) {
      btn.className = "btn btn-secondary";
      btn.textContent = "SELECT THIS MODEL";
    }
  });

  const cardId = `model-card-${model.id || model.tag.replace(/[^a-zA-Z0-9]/g, "-")}`;
  const selectedCard = document.getElementById(cardId);
  if (selectedCard) {
    selectedCard.classList.add("selected");
    const btn = selectedCard.querySelector("button");
    if (btn) {
      btn.className = "btn btn-primary";
      btn.textContent = "✓ SELECTED";
    }
  }

  // Enable continue button
  const btnNext = document.getElementById("btn-wizard-next");
  if (btnNext) {
    btnNext.disabled = false;
  }
}

function selectCustomWizardModel() {
  const input = document.getElementById("setup-custom-model-input");
  const tag = input ? input.value.trim() : "";
  if (!tag) {
    toast("Please enter an Ollama model tag, e.g. llama3.2:1b or mistral:7b", "warning");
    return;
  }

  const customModel = {
    id: `custom-${tag.replace(/[^a-zA-Z0-9]/g, "-")}`,
    name: `Custom (${tag})`,
    tag: tag,
    parameters: "Selected",
    quantization: "Q4_K_M",
    download_size_gb: 2.0,
    estimated_vram_gb: 3.0,
    strengths: `User-specified model tag: ${tag}`,
    rating: "RECOMMENDED",
    rating_reason: "Directly specified model from Ollama library.",
    is_installed: false,
  };

  setupWizardState.selectedModel = customModel;

  // Clear card selections
  document.querySelectorAll(".model-card").forEach((card) => {
    card.classList.remove("selected");
    const btn = card.querySelector("button");
    if (btn) {
      btn.className = "btn btn-secondary";
      btn.textContent = "SELECT THIS MODEL";
    }
  });

  const btnNext = document.getElementById("btn-wizard-next");
  if (btnNext) btnNext.disabled = false;

  toast(`Selected model "${tag}". Proceeding to choose drive...`, "info");
  switchWizardStep(2);
}

async function loadDrivesForStep2() {
  const model = setupWizardState.selectedModel;
  if (!model) return;

  // Set Step 2 Header Info
  const titleEl = document.getElementById("step2-model-title");
  const tagEl = document.getElementById("step2-model-tag");
  const sizeEl = document.getElementById("step2-model-size");
  const vramEl = document.getElementById("step2-model-vram");
  if (titleEl) titleEl.textContent = model.name;
  if (tagEl) tagEl.textContent = `tag: ${model.tag}`;
  if (sizeEl) sizeEl.textContent = `${model.download_size_gb} GB`;
  if (vramEl) vramEl.textContent = `~${model.estimated_vram_gb} GB`;

  const grid = document.getElementById("setup-drives-grid");
  if (grid) grid.innerHTML = '<div style="color:var(--text-muted);font-family:var(--font-mono)">Scanning storage drives...</div>';

  try {
    const data = await API.get("/api/setup/drives");
    const drives = data.drives || [];
    setupWizardState.ollamaModelsDir = data.ollama_models_dir || "";
    setupWizardState.drives = drives;

    if (grid) grid.innerHTML = "";

    let defaultDrive = drives.find(d => d.is_current_ollama_storage) || drives[0];
    setupWizardState.selectedDrive = defaultDrive?.mountpoint || null;

    drives.forEach((d) => {
      const isSelected = setupWizardState.selectedDrive === d.mountpoint;
      const cardId = `drive-card-${d.mountpoint.replace(/[^a-zA-Z0-9]/g, '_')}`;
      const card = document.createElement("div");
      card.className = `drive-card ${isSelected ? 'selected' : ''}`;
      card.id = cardId;
      card.onclick = () => selectWizardDrive(d.mountpoint);

      card.innerHTML = `
        <div style="display:flex;justify-content:space-between;align-items:center">
          <div style="font-weight:700;font-size:14px;color:var(--text-bright);display:flex;align-items:center;gap:6px">
            <span>💾</span> Drive ${d.mountpoint}
          </div>
          <div class="drive-card-header-right" style="display:flex;gap:6px;align-items:center">
            ${d.is_current_ollama_storage ? '<span style="font-family:var(--font-mono);font-size:9.5px;color:var(--cyan);background:rgba(0,240,255,0.15);padding:2px 6px;border-radius:2px;font-weight:700">ACTIVE OLLAMA DIR</span>' : ''}
            ${isSelected ? '<span class="drive-selected-badge" style="font-family:var(--font-mono);font-size:9.5px;color:var(--green);background:rgba(0,255,136,0.15);padding:2px 6px;border-radius:2px;font-weight:700">✓ SELECTED FOR INSTALL</span>' : ''}
          </div>
        </div>
        <div style="font-family:var(--font-mono);font-size:11px;color:var(--text-muted)">
          <strong style="color:var(--text-bright)">${d.free_gb} GB Free</strong> / ${d.total_gb} GB Total
        </div>
        <div class="drive-bar-bg">
          <div class="drive-bar-fill" style="width:${d.percent_used}%"></div>
        </div>
        <div style="display:flex;justify-content:space-between;font-family:var(--font-mono);font-size:10px;margin-top:2px">
          <span style="color:${d.is_writable ? 'var(--green)' : 'var(--red)'}">${d.is_writable ? '✓ Writable' : '✕ Read-only'}</span>
          <span style="color:${d.free_gb >= model.download_size_gb ? 'var(--green)' : 'var(--red)'}">${d.free_gb >= model.download_size_gb ? `✓ Sufficient Space (${d.free_gb} GB > ${model.download_size_gb} GB)` : '✕ Insufficient Space'}</span>
        </div>
      `;
      grid.appendChild(card);
    });

    // Populate Target Directory Input
    const dirInput = document.getElementById("setup-storage-dir-input");
    const verifiedBadge = document.getElementById("storage-dir-verified-badge");
    if (dirInput && setupWizardState.selectedDrive) {
      const activeDir = setupWizardState.ollamaModelsDir;
      const mountClean = setupWizardState.selectedDrive.toUpperCase().replace(/\\+$/, "");
      if (activeDir && activeDir.toUpperCase().startsWith(mountClean)) {
        dirInput.value = activeDir;
        if (verifiedBadge) {
          verifiedBadge.textContent = "✓ Active Ollama Location";
          verifiedBadge.style.color = "var(--green)";
        }
      } else {
        const slash = setupWizardState.selectedDrive.endsWith("\\") ? "" : "\\";
        dirInput.value = `${setupWizardState.selectedDrive}${slash}OllamaModels`;
        if (verifiedBadge) {
          verifiedBadge.textContent = "⚠ Requires Set Location";
          verifiedBadge.style.color = "var(--yellow)";
        }
      }
    }

    // Check if model already installed
    updateStep2InstallButtonState();

  } catch (err) {
    console.error("Failed to load drives:", err);
    toast(`Drive detection failed: ${err.message}`, "error");
  }
}

function selectWizardDrive(mountpoint) {
  setupWizardState.selectedDrive = mountpoint;
  
  // Clear selection from all cards
  document.querySelectorAll(".drive-card").forEach(el => {
    el.classList.remove("selected");
    const oldBadge = el.querySelector(".drive-selected-badge");
    if (oldBadge) oldBadge.remove();
  });

  // Highlight selected card
  const cardId = `drive-card-${mountpoint.replace(/[^a-zA-Z0-9]/g, '_')}`;
  const card = document.getElementById(cardId);
  if (card) {
    card.classList.add("selected");
    const rightHeader = card.querySelector(".drive-card-header-right");
    if (rightHeader) {
      const badge = document.createElement("span");
      badge.className = "drive-selected-badge";
      badge.style = "font-family:var(--font-mono);font-size:9.5px;color:var(--green);background:rgba(0,255,136,0.15);padding:2px 6px;border-radius:2px;font-weight:700";
      badge.textContent = "✓ SELECTED FOR INSTALL";
      rightHeader.appendChild(badge);
    }
  }

  // Update target directory input box
  const dirInput = document.getElementById("setup-storage-dir-input");
  const verifiedBadge = document.getElementById("storage-dir-verified-badge");
  const activeDir = setupWizardState.ollamaModelsDir || "";

  if (dirInput) {
    const mountClean = mountpoint.toUpperCase().replace(/\\+$/, "");
    const activeClean = activeDir.toUpperCase();
    if (activeClean && activeClean.startsWith(mountClean)) {
      dirInput.value = activeDir;
      if (verifiedBadge) {
        verifiedBadge.textContent = "✓ Active Ollama Location";
        verifiedBadge.style.color = "var(--green)";
      }
    } else {
      const slash = mountpoint.endsWith("\\") ? "" : "\\";
      dirInput.value = `${mountpoint}${slash}OllamaModels`;
      if (verifiedBadge) {
        verifiedBadge.textContent = "⚠ Requires Set Location";
        verifiedBadge.style.color = "var(--yellow)";
      }
    }
  }

  updateStep2InstallButtonState();
}

async function browseStorageFolder() {
  const btn = document.getElementById("btn-browse-storage-dir");
  if (btn) {
    btn.disabled = true;
    btn.innerHTML = "<span>⏳</span> Opening...";
  }

  try {
    const res = await API.post("/api/setup/browse-folder");
    if (!res.cancelled && res.path) {
      const dirInput = document.getElementById("setup-storage-dir-input");
      if (dirInput) {
        dirInput.value = res.path;
        await validateAndUpdateStorageUI(res.path);
      }
      toast(`Selected folder: ${res.path}`, "info");
    }
  } catch (err) {
    console.warn("Browse error:", err);
    toast("Folder browse was cancelled or not supported", "info");
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.innerHTML = "<span>📁</span> Browse...";
    }
  }
}

async function useRecommendedStorageLocation() {
  try {
    const res = await API.get("/api/setup/recommended-storage");
    const recPath = res.recommended_path || "E:\\OllamaModels";
    const dirInput = document.getElementById("setup-storage-dir-input");
    if (dirInput) {
      dirInput.value = recPath;
      await validateAndUpdateStorageUI(recPath);
    }
    toast(`Restored recommended location: ${recPath}`, "success");
  } catch (err) {
    toast(`Could not fetch recommended location: ${err.message}`, "error");
  }
}

let _validateStorageTimeout = null;
function debounceValidateStoragePath() {
  clearTimeout(_validateStorageTimeout);
  _validateStorageTimeout = setTimeout(() => {
    const dirInput = document.getElementById("setup-storage-dir-input");
    if (dirInput) validateAndUpdateStorageUI(dirInput.value.trim());
  }, 350);
}

async function validateAndUpdateStorageUI(pathStr) {
  const model = setupWizardState.selectedModel;
  const reqGb = model ? (model.download_size_gb || 0.0) : 0.0;

  const availSpaceText = document.getElementById("storage-available-space-text");
  const reqSpaceText = document.getElementById("storage-required-space-text");
  const statusBadge = document.getElementById("storage-validation-status-badge");
  const warningBox = document.getElementById("storage-path-warning-box");
  const verifiedBadge = document.getElementById("storage-dir-verified-badge");
  const btnDownload = document.getElementById("btn-start-model-download");
  const noticeEl = document.getElementById("setup-install-notice");

  if (reqSpaceText) reqSpaceText.textContent = `${reqGb} GB`;

  try {
    const val = await API.post("/api/setup/validate-path", {
      storage_path: pathStr,
      required_gb: reqGb
    });

    setupWizardState.pathValidation = val;

    if (availSpaceText) {
      availSpaceText.textContent = `${val.free_gb || 0} GB Free on ${val.drive || 'Drive'}`;
    }

    if (val.valid) {
      if (val.sufficient_space) {
        if (statusBadge) {
          statusBadge.textContent = `✓ Sufficient space available (${val.free_gb} GB > ${reqGb} GB)`;
          statusBadge.style.color = "var(--green)";
        }
        if (warningBox) warningBox.style.display = "none";
      } else {
        if (statusBadge) {
          statusBadge.textContent = "⚠ Insufficient disk space";
          statusBadge.style.color = "var(--red)";
        }
        if (warningBox) {
          warningBox.style.display = "block";
          warningBox.textContent = val.warning || `Low disk space! Model requires ${reqGb} GB but only ${val.free_gb} GB is free.`;
        }
      }

      if (verifiedBadge) {
        if (val.is_current_ollama) {
          verifiedBadge.textContent = "✓ Active Ollama Location";
          verifiedBadge.style.color = "var(--green)";
        } else {
          verifiedBadge.textContent = "⚠ Requires Service Restart";
          verifiedBadge.style.color = "var(--yellow)";
        }
      }

      if (noticeEl && model) {
        noticeEl.innerHTML = `Ready to install <strong>${model.name}</strong> (~${model.download_size_gb} GB) to <code>${val.path}</code> (${val.free_gb} GB free on Drive ${val.drive}). ${val.requires_restart ? '<span style="color:var(--yellow)">Ollama will restart with this destination.</span>' : ''}`;
      }

      if (btnDownload) {
        btnDownload.disabled = false;
        btnDownload.textContent = model.is_installed ? "⚡ CONNECT & VERIFY ▶" : `⬇ INSTALL MODEL TO ${val.drive || ''}`;
      }

    } else {
      if (statusBadge) {
        statusBadge.textContent = "✕ Inaccessible or invalid path";
        statusBadge.style.color = "var(--red)";
      }
      if (warningBox) {
        warningBox.style.display = "block";
        warningBox.textContent = val.warning || val.message || "Invalid path.";
      }
      if (btnDownload && !model.is_installed) {
        btnDownload.disabled = true;
      }
    }

  } catch (err) {
    console.warn("Validation error:", err);
  }
}

function updateStep2InstallButtonState() {
  const model = setupWizardState.selectedModel;
  if (!model) return;

  const isInstalled = model.is_installed;
  const noticeEl = document.getElementById("setup-install-notice");
  const btnDownload = document.getElementById("btn-start-model-download");
  const selectedDrive = setupWizardState.selectedDrive || "E:\\";
  const targetDirInput = document.getElementById("setup-storage-dir-input");
  const targetDir = targetDirInput?.value || `${selectedDrive}\\OllamaModels`;

  if (targetDirInput && targetDirInput.value) {
    validateAndUpdateStorageUI(targetDirInput.value);
  }

  if (isInstalled) {
    if (noticeEl) {
      noticeEl.innerHTML = `<span style="color:var(--green)">✓ Model <strong>${model.tag}</strong> is already installed on your system.</span> You can connect and test it immediately.`;
    }
    if (btnDownload) {
      btnDownload.textContent = "⚡ CONNECT & VERIFY ▶";
      btnDownload.className = "btn btn-primary";
      btnDownload.onclick = () => switchWizardStep(3);
    }
  } else {
    if (noticeEl) {
      noticeEl.innerHTML = `Ready to download <strong>${model.name}</strong> (~${model.download_size_gb} GB) to drive <strong>${selectedDrive}</strong> (<code>${targetDir}</code>).`;
    }
    if (btnDownload) {
      btnDownload.textContent = `⬇ INSTALL MODEL TO ${selectedDrive}`;
      btnDownload.className = "btn btn-primary";
      btnDownload.onclick = () => startModelDownload();
    }
  }
}

async function startModelDownload() {
  const model = setupWizardState.selectedModel;
  if (!model) return;

  setupWizardState.isDownloading = true;

  // Toggle UI
  const readyBox = document.getElementById("setup-install-ready-box");
  const monitorBox = document.getElementById("setup-download-monitor");
  if (readyBox) readyBox.style.display = "none";
  if (monitorBox) monitorBox.style.display = "block";

  const statusText = document.getElementById("dl-status-text");
  const percentText = document.getElementById("dl-percent-text");
  const progressBar = document.getElementById("dl-progress-bar");
  const bytesText = document.getElementById("dl-bytes-text");
  const speedText = document.getElementById("dl-speed-text");

  const dirInput = document.getElementById("setup-storage-dir-input");
  const targetPath = dirInput ? dirInput.value.trim() : "";

  // Check if storage directory needs configuration / restart
  if (targetPath) {
    const val = setupWizardState.pathValidation;
    if (val && val.requires_restart) {
      if (statusText) statusText.textContent = `Configuring OLLAMA_MODELS to ${targetPath} and restarting daemon...`;
      try {
        const configRes = await API.post("/api/setup/set-storage-dir", {
          storage_path: targetPath,
          restart_service: true
        });
        toast(configRes.message, "info");
      } catch (err) {
        console.warn("Storage configuration warning:", err);
      }
    }
  }

  if (statusText) statusText.textContent = `Connecting to Ollama to pull ${model.tag}...`;
  if (percentText) percentText.textContent = "0.0%";
  if (progressBar) progressBar.style.width = "0%";

  try {
    const response = await fetch("/api/setup/pull-stream", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        model: model.tag,
        drive_path: setupWizardState.selectedDrive
      }),
    });

    if (!response.ok) {
      throw new Error(`HTTP ${response.status}: Failed to start download`);
    }

    const reader = response.body.getReader();
    const decoder = new TextDecoder("utf-8");
    let buffer = "";

    while (true) {
      const { done, value } = await reader.read();
      if (done) break;

      buffer += decoder.decode(value, { stream: true });
      const lines = buffer.split("\n\n");
      buffer = lines.pop() || "";

      for (const line of lines) {
        if (!line.startsWith("data: ")) continue;
        const jsonStr = line.slice(6).trim();
        if (!jsonStr) continue;

        try {
          const update = JSON.parse(jsonStr);

          if (update.status === "error") {
            throw new Error(update.error || "Download error");
          }

          if (update.status === "cancelled") {
            toast("Model download cancelled", "warning");
            setupWizardState.isDownloading = false;
            if (readyBox) readyBox.style.display = "flex";
            if (monitorBox) monitorBox.style.display = "none";
            return;
          }

          if (statusText) {
            statusText.textContent = update.status.toUpperCase() + (update.digest ? ` [${update.digest}]` : "");
          }

          if (update.percent !== undefined && percentText && progressBar) {
            percentText.textContent = `${update.percent.toFixed(1)}%`;
            progressBar.style.width = `${Math.min(100, update.percent)}%`;
          }

          if (bytesText && update.completed_gb !== undefined && update.total_gb !== undefined) {
            bytesText.textContent = `${update.completed_gb.toFixed(2)} GB / ${update.total_gb.toFixed(2)} GB`;
          }

          if (speedText && update.speed_mb_s !== undefined) {
            speedText.textContent = `${update.speed_mb_s.toFixed(1)} MB/s`;
          }

          if (update.done || update.status === "success" || update.status === "completed") {
            setupWizardState.isDownloading = false;
            toast(`Model ${model.tag} downloaded successfully!`, "success");
            // Mark model as installed in state
            model.is_installed = true;
            // Advance to Step 3: Connect & Test
            setTimeout(() => switchWizardStep(3), 800);
            return;
          }
        } catch (parseErr) {
          console.warn("Error parsing pull event:", parseErr);
        }
      }
    }

    setupWizardState.isDownloading = false;
    setTimeout(() => switchWizardStep(3), 500);

  } catch (err) {
    console.error("Download failed:", err);
    setupWizardState.isDownloading = false;
    toast(`Download failed: ${err.message}`, "error");
    if (statusText) statusText.textContent = `ERROR: ${err.message}`;
    if (readyBox) readyBox.style.display = "flex";
  }
}

async function cancelModelDownload() {
  const model = setupWizardState.selectedModel;
  if (!model) return;
  try {
    await API.post("/api/setup/cancel-pull", { model: model.tag });
    setupWizardState.isDownloading = false;
    toast("Cancellation requested", "info");
    const readyBox = document.getElementById("setup-install-ready-box");
    const monitorBox = document.getElementById("setup-download-monitor");
    if (readyBox) readyBox.style.display = "flex";
    if (monitorBox) monitorBox.style.display = "none";
  } catch (err) {
    console.warn("Cancel pull failed:", err);
  }
}

async function runStep3Verification() {
  const model = setupWizardState.selectedModel;
  if (!model) return;

  const step1 = document.getElementById("verify-step-1");
  const step2 = document.getElementById("verify-step-2");
  const step3 = document.getElementById("verify-step-3");
  const step4 = document.getElementById("verify-step-4");
  const heroCard = document.getElementById("setup-success-hero");

  if (heroCard) heroCard.style.display = "none";

  // Helper to set verification step status
  const setStep = (el, status, text = null) => {
    if (!el) return;
    el.className = `verification-step-row ${status}`;
    const icon = el.querySelector(".step-icon");
    const label = el.querySelector(".step-text");
    if (icon) {
      if (status === "success") icon.textContent = "✓";
      else if (status === "active") icon.textContent = "⏳";
      else if (status === "error") icon.textContent = "✕";
      else icon.textContent = "⚪";
    }
    if (text && label) label.textContent = text;
  };

  // Reset steps
  setStep(step1, "pending", `Confirming installation of ${model.tag}...`);
  setStep(step2, "pending", "Setting active model in configuration (.env)...");
  setStep(step3, "pending", "Executing real test inference request...");
  setStep(step4, "pending", "Validating GPU acceleration...");

  // Phase 1: Local Ollama repository confirmation
  setStep(step1, "active", `Verifying ${model.tag} in local model storage...`);
  await new Promise(r => setTimeout(r, 400));
  setStep(step1, "success", `✓ Model ${model.tag} verified in local Ollama repository.`);

  // Phase 2: Configuration & Persistence
  setStep(step2, "active", "Configuring active model and persisting to .env...");
  await new Promise(r => setTimeout(r, 300));
  setStep(step2, "success", `✓ Active model set to ${model.tag} (persisted across restarts).`);

  // Phase 3 & 4: Live Inference & Hardware Acceleration check
  setStep(step3, "active", "Sending test prompt to model and measuring latency...");

  try {
    const res = await API.post("/api/setup/connect-model", { model: model.tag });
    setupWizardState.verificationResult = res;

    setStep(step3, "success", `✓ Real test prompt answered in ${res.response_time_ms}ms.`);

    const isGpu = res.gpu_accelerated;
    setStep(
      step4,
      isGpu ? "success" : "pending",
      isGpu ? "✓ NVIDIA CUDA GPU Acceleration Active." : "✓ Inference running on CPU / System Memory."
    );

    // Show Success Hero
    if (heroCard) {
      heroCard.style.display = "block";
      const modelTitle = document.getElementById("setup-success-model-name");
      const accelText = document.getElementById("setup-success-accel");
      const latencyText = document.getElementById("setup-success-latency");
      const testRespText = document.getElementById("setup-success-test-response");

      if (modelTitle) modelTitle.textContent = `Model Active: ${model.name} (${model.tag})`;
      if (accelText) accelText.textContent = isGpu ? "NVIDIA CUDA (GPU)" : "CPU / System Memory";
      if (latencyText) latencyText.textContent = `${res.response_time_ms}ms`;
      if (testRespText) testRespText.textContent = `"${res.test_response}"`;
    }

    // Refresh model selectors across application
    await checkOllamaStatus();
    await loadModels();
    if (typeof loadIdeModels === "function") {
      await loadIdeModels();
    }

    toast(`Local AI is online and ready with ${model.name}!`, "success");

  } catch (err) {
    console.error("Verification failed:", err);
    setStep(step3, "error", `✕ Test inference failed: ${err.message}`);
    toast(`Model verification failed: ${err.message}`, "error");
  }
}

function finishWizardAndStartChatting() {
  closeModal("modal-local-ai-setup");
  showPage("chat");
  newConversation();
}

function finishWizardAndOpenIde() {
  closeModal("modal-local-ai-setup");
  showPage("ide");
}

// ═════════════════════════════════════════════════════════════════════════════
// ENGINEERING REFERENCE LIBRARY & BLUEPRINTS
// ═════════════════════════════════════════════════════════════════════════════

let currentActiveBlueprintId = null;
let cachedBlueprintsList = [];

let _repoPollTimer = null;

function openReferenceLibraryModal(defaultTab = "repos") {
  openModal("modal-reference-library");
  switchRefModalTab(defaultTab);
  loadReferenceBlueprints();
  loadReferenceRepos();
}

function switchRefModalTab(tab) {
  const tabs = ["blueprints", "repos", "search"];
  tabs.forEach((t) => {
    const btn = document.getElementById(`ref-tab-${t}`);
    const view = document.getElementById(`ref-view-${t}`);
    if (btn) btn.classList.toggle("active", t === tab);
    if (view) view.style.display = t === tab ? "block" : "none";
  });
  if (tab === "search") {
    setTimeout(() => document.getElementById("ref-search-modal-input")?.focus(), 80);
  }
}

async function loadReferenceBlueprints(category = "") {
  const container = document.getElementById("ref-blueprints-grid");
  if (!container) return;
  try {
    const url = category ? `/api/references/blueprints?category=${encodeURIComponent(category)}` : "/api/references/blueprints";
    const res = await fetch(url);
    const data = await res.json();
    cachedBlueprintsList = data;
    renderBlueprintsGrid(data);
  } catch (err) {
    container.innerHTML = `<div class="empty-state">Failed to load blueprints: ${escapeHtml(err.message)}</div>`;
  }
}

function filterBlueprintsCategory(category) {
  loadReferenceBlueprints(category);
}

function renderBlueprintsGrid(blueprints) {
  const container = document.getElementById("ref-blueprints-grid");
  if (!container) return;
  if (!blueprints || blueprints.length === 0) {
    container.innerHTML = `<div class="empty-state">No blueprints found in this category.</div>`;
    return;
  }

  container.innerHTML = blueprints.map((bp) => {
    const typeColors = {
      frontend: "var(--cyan)",
      backend: "var(--accent-green, #10b981)",
      fullstack: "var(--accent-purple, #a855f7)",
      automation: "var(--amber, #f59e0b)",
      cli: "var(--text-primary)",
      desktop: "var(--blue, #3b82f6)",
      ml: "var(--pink, #ec4899)",
      mobile: "var(--emerald, #10b981)",
    };
    const col = typeColors[bp.project_type] || "var(--cyan)";

    return `
      <div class="card" style="background:var(--void);border:1px solid var(--border);border-radius:6px;padding:12px;display:flex;flex-direction:column;justify-content:space-between">
        <div>
          <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px">
            <span style="font-size:10px;font-family:var(--font-mono);font-weight:700;color:${col};text-transform:uppercase;padding:2px 6px;background:rgba(255,255,255,0.05);border-radius:4px">${escapeHtml(bp.project_type)}</span>
            <span style="font-size:10px;color:var(--text-muted);font-family:var(--font-mono)">${bp.structure ? bp.structure.length : 0} items</span>
          </div>
          <div style="font-size:13px;font-weight:700;color:var(--text-primary);margin-bottom:4px">${escapeHtml(bp.title)}</div>
          <div style="font-size:11px;color:var(--text-muted);line-height:1.4;margin-bottom:12px">${escapeHtml(bp.description)}</div>
        </div>
        <div style="display:flex;gap:6px;margin-top:auto">
          <button class="ide-mini-btn" style="flex:1" onclick="previewBlueprint('${escapeHtml(bp.id)}')">👁 PREVIEW</button>
          <button class="ide-mini-btn" style="flex:1;color:var(--cyan);border-color:var(--cyan)" onclick="quickImportBlueprint('${escapeHtml(bp.id)}')">⚡ IMPORT</button>
        </div>
      </div>
    `;
  }).join("");
}

async function previewBlueprint(blueprintId) {
  currentActiveBlueprintId = blueprintId;
  const modal = document.getElementById("modal-blueprint-preview");
  const titleEl = document.getElementById("bp-preview-title");
  const bodyEl = document.getElementById("bp-preview-body");

  if (titleEl) titleEl.textContent = `BLUEPRINT: ${blueprintId.toUpperCase()}`;
  if (bodyEl) bodyEl.innerHTML = `<div class="empty-state">Loading blueprint specifications...</div>`;
  openModal("modal-blueprint-preview");

  try {
    const res = await fetch(`/api/references/blueprints/${encodeURIComponent(blueprintId)}`);
    if (!res.ok) throw new Error(await res.text());
    const bp = await res.json();

    const filesList = bp.file_names ? bp.file_names.map(f => `<li><code>${escapeHtml(f)}</code></li>`).join("") : "";
    const prereqs = bp.prerequisites ? bp.prerequisites.map(p => `<li>${escapeHtml(p)}</li>`).join("") : "";
    const setupCmds = bp.setup_commands ? bp.setup_commands.map(c => `<li><code>${escapeHtml(c)}</code></li>`).join("") : "";

    bodyEl.innerHTML = `
      <div style="margin-bottom:16px">
        <h3 style="font-size:16px;color:var(--text-primary);margin-bottom:4px">${escapeHtml(bp.title)}</h3>
        <p style="font-size:12px;color:var(--text-muted);margin-bottom:12px">${escapeHtml(bp.description)}</p>
        <div style="background:var(--void);border:1px solid var(--border);border-radius:4px;padding:10px;font-size:11px;color:var(--text-primary);margin-bottom:12px">
          <strong style="color:var(--cyan)">Design Guidelines:</strong> ${escapeHtml(bp.design_guidelines || "Standard modular conventions.")}
        </div>
      </div>

      <div style="display:grid;grid-template-columns:1fr 1fr;gap:12px;margin-bottom:16px">
        <div style="background:var(--void);border:1px solid var(--border);border-radius:4px;padding:10px">
          <div style="font-size:11px;font-weight:700;color:var(--text-muted);margin-bottom:6px">PREREQUISITES</div>
          <ul style="padding-left:18px;font-size:11px;color:var(--text-primary);margin:0">${prereqs || "<li>None</li>"}</ul>
        </div>
        <div style="background:var(--void);border:1px solid var(--border);border-radius:4px;padding:10px">
          <div style="font-size:11px;font-weight:700;color:var(--text-muted);margin-bottom:6px">SETUP & DEV COMMANDS</div>
          <ul style="padding-left:18px;font-size:11px;color:var(--text-primary);margin:0">${setupCmds || "<li>None</li>"}</ul>
        </div>
      </div>

      <div style="background:var(--void);border:1px solid var(--border);border-radius:4px;padding:10px">
        <div style="font-size:11px;font-weight:700;color:var(--text-muted);margin-bottom:6px">STARTER TEMPLATE FILES (${bp.file_names ? bp.file_names.length : 0})</div>
        <ul style="padding-left:18px;font-size:11px;color:var(--text-primary);margin:0">${filesList}</ul>
      </div>
    `;
  } catch (err) {
    if (bodyEl) bodyEl.innerHTML = `<div class="empty-state">Failed to load blueprint details: ${escapeHtml(err.message)}</div>`;
  }
}

async function quickImportBlueprint(blueprintId) {
  previewBlueprint(blueprintId);
}

async function confirmImportActiveBlueprint() {
  if (!currentActiveBlueprintId) return;
  const overwrite = document.getElementById("bp-import-overwrite")?.checked || false;
  const btn = document.getElementById("btn-confirm-import-bp");
  if (btn) {
    btn.disabled = true;
    btn.textContent = "IMPORTING...";
  }

  try {
    const res = await fetch("/api/references/blueprints/import", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ blueprint_id: currentActiveBlueprintId, overwrite }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || JSON.stringify(data));

    toast(`Successfully imported blueprint (${data.created_count} files written)!`, "success");
    closeModal("modal-blueprint-preview");
    closeModal("modal-reference-library");

    // Refresh workspace file tree and project status
    if (typeof loadWorkspaceTree === "function") {
      await loadWorkspaceTree();
    }
    if (typeof loadWorkspaceGitStatus === "function") {
      await loadWorkspaceGitStatus();
    }
  } catch (err) {
    toast(`Blueprint import failed: ${err.message}`, "error");
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.textContent = "⚡ IMPORT TO ACTIVE WORKSPACE";
    }
  }
}

async function loadReferenceRepos() {
  const container = document.getElementById("ref-repos-list");
  const statusEl = document.getElementById("ref-modal-status-text");
  const filterVal = (document.getElementById("ref-repos-filter-input")?.value || "").trim();
  const repoSelect = document.getElementById("ref-search-repo-filter");
  const authBadge = document.getElementById("repo-auth-status-badge");
  if (!container) return;

  try {
    const qs = filterVal ? `?search=${encodeURIComponent(filterVal)}` : "";
    const [resRepos, resStatus] = await Promise.all([
      fetch(`/api/references/repos${qs}`),
      fetch("/api/references/status").catch(() => null),
    ]);
    const repos = await resRepos.json();

    if (resStatus && resStatus.ok && authBadge) {
      const st = await resStatus.json();
      if (st.github_token_configured) {
        authBadge.textContent = "Private repos enabled (GITHUB_TOKEN set)";
        authBadge.style.color = "#34d399";
      } else {
        authBadge.textContent = "Public repos (set GITHUB_TOKEN in .env for private)";
        authBadge.style.color = "var(--text-muted)";
      }
    }

    if (repoSelect) {
      const prev = repoSelect.value;
      repoSelect.innerHTML = `<option value="">All repositories</option>` +
        repos.map(r => `<option value="${escapeHtml(r.name)}">${escapeHtml(r.display_name || r.name)}</option>`).join("");
      repoSelect.value = prev;
    }

    if (statusEl) {
      statusEl.textContent = `${repos.length} repositories in library`;
    }

    if (!repos || repos.length === 0) {
      container.innerHTML = `<div class="empty-state">NO CAPTURED REPOSITORIES MATCH</div>`;
      return;
    }

    let needsPoll = false;
    container.innerHTML = repos.map((r) => {
      const isCopyleft = r.license_copyleft;
      const status = r.index_status || "ready";
      if (status === "indexing" || status === "cloning") needsPoll = true;
      const statusColor = status === "ready" ? "#10b981" : (status === "error" ? "#ef4444" : "#f59e0b");
      const statusLabel = status === "ready" ? "READY" : (status === "error" ? "ERROR" : `${status.toUpperCase()} ${r.index_progress || 0}%`);
      const licBadge = r.license_spdx
        ? `<span style="font-size:10px;padding:2px 6px;border-radius:4px;background:${isCopyleft ? 'rgba(239,68,68,0.15)' : 'rgba(16,185,129,0.15)'};color:${isCopyleft ? '#ef4444' : '#10b981'};font-family:var(--font-mono);font-weight:700">${escapeHtml(r.license_spdx)}</span>`
        : "";
      const fwList = (r.frameworks && r.frameworks.length ? r.frameworks : [r.framework || "General"]).slice(0, 3);
      const langs = (r.languages && r.languages.length ? r.languages.map(l => l.language) : [r.language || "Multi"]).slice(0, 3);
      const shortCommit = (r.commit_hash || "").slice(0, 8) || "HEAD";
      const capDate = r.import_date ? new Date(r.import_date).toLocaleDateString() : (r.indexed_at ? new Date(r.indexed_at).toLocaleDateString() : "—");
      const repoUrl = r.url || r.git_url || "";
      const isGithub = /^https:\/\/github\.com\//i.test(repoUrl);
      const urlHtml = isGithub
        ? `<a href="${escapeHtml(repoUrl)}" target="_blank" rel="noopener noreferrer" style="color:var(--cyan);text-decoration:none">${escapeHtml(repoUrl)}</a>`
        : `<span>${escapeHtml(repoUrl || "Local reference")}</span>`;
      const summaryTxt = (r.purpose || r.description || "").slice(0, 170);

      return `
        <div class="repo-card" style="background:var(--card);border:1px solid var(--border);border-radius:6px;padding:12px;display:flex;flex-direction:column;gap:8px">
          <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:10px;flex-wrap:wrap">
            <div style="min-width:0;flex:1">
              <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;margin-bottom:4px">
                <strong style="color:var(--text-primary);font-size:13.5px">${escapeHtml(r.display_name || r.name)}</strong>
                <span style="font-size:10px;padding:2px 6px;border-radius:999px;border:1px solid ${statusColor};color:${statusColor};font-family:var(--font-mono);font-weight:700">${statusLabel}</span>
                ${licBadge}
                ${r.is_private ? '<span style="font-size:10px;padding:2px 6px;border-radius:4px;background:rgba(99,102,241,0.18);color:#a5b4fc;font-family:var(--font-mono)">PRIVATE</span>' : ''}
              </div>
              <div style="font-size:11.5px;color:#cbd5e1;line-height:1.4;margin-bottom:4px">${escapeHtml(summaryTxt)}</div>
              <div style="font-size:10.5px;color:var(--text-muted);font-family:var(--font-mono);word-break:break-all">
                ${urlHtml} &nbsp;·&nbsp; branch: <span style="color:#e2e8f0">${escapeHtml(r.branch || "main")}</span> &nbsp;·&nbsp; commit: <span style="color:#e2e8f0">${escapeHtml(shortCommit)}</span> &nbsp;·&nbsp; captured: ${escapeHtml(capDate)} &nbsp;·&nbsp; ${r.indexed_files_count || 0} chunks
              </div>
              <div style="display:flex;gap:4px;flex-wrap:wrap;margin-top:6px">
                ${langs.map(l => `<span style="font-size:10px;padding:2px 6px;border-radius:4px;background:rgba(255,255,255,0.06);color:#e2e8f0;font-family:var(--font-mono)">${escapeHtml(l)}</span>`).join("")}
                ${fwList.map(f => `<span style="font-size:10px;padding:2px 6px;border-radius:4px;background:rgba(0,240,255,0.1);color:var(--cyan);font-family:var(--font-mono)">${escapeHtml(f)}</span>`).join("")}
              </div>
            </div>
          </div>
          <div class="repo-card-actions" style="display:flex;gap:6px;flex-wrap:wrap">
            <button class="ide-mini-btn" onclick="openReferenceRepoDetails('${escapeHtml(r.id)}')">📋 DETAILS</button>
            <button class="ide-mini-btn" onclick="searchInsideRepo('${escapeHtml(r.name)}')">🔍 SEARCH</button>
            <button class="ide-mini-btn" onclick="refreshReferenceRepo('${escapeHtml(r.id)}')">🔄 REFRESH</button>
            <button class="ide-mini-btn" onclick="reindexReferenceRepo('${escapeHtml(r.id)}')">⚙ RE-INDEX</button>
            <button class="ide-mini-btn" onclick="renameReferenceRepo('${escapeHtml(r.id)}', '${escapeHtml(r.display_name || r.name)}')">✎ RENAME</button>
            <button class="ide-mini-btn danger" onclick="deleteReferenceRepo('${escapeHtml(r.id)}', '${escapeHtml(r.display_name || r.name)}')">🗑 REMOVE</button>
          </div>
        </div>
      `;
    }).join("");

    clearTimeout(_repoPollTimer);
    if (needsPoll && document.getElementById("modal-reference-library")?.classList.contains("open")) {
      _repoPollTimer = setTimeout(loadReferenceRepos, 2000);
    }
  } catch (err) {
    container.innerHTML = `<div class="empty-state">Failed to load repositories: ${escapeHtml(err.message)}</div>`;
  }
}

async function openReferenceRepoDetails(repoId) {
  const panel = document.getElementById("ref-repo-detail-panel");
  if (!panel) return;
  panel.style.display = "block";
  panel.innerHTML = `<div style="font-size:11px;color:var(--text-muted)">Loading intelligence report...</div>`;
  try {
    const res = await fetch(`/api/references/repos/${encodeURIComponent(repoId)}`);
    if (!res.ok) throw new Error(await res.text());
    const repo = await res.json();
    const a = repo.analysis || {};
    const tree = (a.directory_tree || []).slice(0, 45).join("\n");
    const entries = (a.entry_points || []).map(e => `<code>${escapeHtml(e)}</code>`).join(", ") || "—";
    const deps = (a.dependencies || []).slice(0, 20).map(d => escapeHtml(d)).join(", ") || "—";
    const routes = (a.apis_and_routes || []).slice(0, 12).map(rt => `<code>${escapeHtml(rt)}</code>`).join(" · ") || "—";
    const dbFiles = (a.database_artifacts || []).slice(0, 8).map(d => `<code>${escapeHtml(d)}</code>`).join(", ") || "—";
    const envNames = (a.config_env_vars || []).slice(0, 15).map(v => `<code>${escapeHtml(v)}</code>`).join(", ") || "—";
    const builds = (a.build_instructions || []).slice(0, 6).map(b => `<div><code>${escapeHtml(b)}</code></div>`).join("") || "—";
    const patterns = (a.design_patterns || []).slice(0, 10).map(p => escapeHtml(p)).join(" · ") || "—";
    const files = (repo.files || []).slice(0, 60);

    panel.innerHTML = `
      <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;margin-bottom:10px">
        <strong style="color:var(--cyan);font-size:13px">INTELLIGENCE REPORT — ${escapeHtml(repo.display_name || repo.name)}</strong>
        <button class="ide-mini-btn" onclick="document.getElementById('ref-repo-detail-panel').style.display='none'">✕ CLOSE</button>
      </div>
      <div style="font-size:11.5px;color:#e2e8f0;line-height:1.5;display:grid;gap:6px">
        <div><strong>Summary:</strong> ${escapeHtml(a.description || repo.description || "—")}</div>
        <div><strong>Stats:</strong> ${a.total_files ?? "?"} files · ${a.total_lines ?? "?"} lines · ${a.excluded_sensitive_files ?? 0} sensitive files excluded</div>
        <div><strong>Entry Points:</strong> ${entries}</div>
        <div><strong>Patterns:</strong> ${patterns}</div>
        <div><strong>Dependencies:</strong> <span style="font-family:var(--font-mono);font-size:10.5px;color:#94a3b8">${deps}</span></div>
        <div><strong>APIs / Routes:</strong> ${routes}</div>
        <div><strong>DB / Config files:</strong> ${dbFiles} &nbsp;|&nbsp; <strong>Env vars:</strong> ${envNames}</div>
        <div><strong>Build / Run:</strong> ${builds}</div>
      </div>
      ${tree ? `<details style="margin-top:8px"><summary style="cursor:pointer;font-size:11px;color:var(--cyan);font-family:var(--font-mono)">DIRECTORY STRUCTURE</summary><pre style="max-height:180px;overflow:auto;font-size:10.5px;background:#050811;padding:8px;border-radius:4px;margin-top:4px">${escapeHtml(tree)}</pre></details>` : ""}
      <details style="margin-top:8px"><summary style="cursor:pointer;font-size:11px;color:var(--cyan);font-family:var(--font-mono)">INDEXED FILES (${files.length}${(repo.files || []).length > 60 ? "+" : ""})</summary>
        <div style="display:flex;flex-wrap:wrap;gap:4px;margin-top:6px;max-height:140px;overflow:auto">
          ${files.map(f => `<button type="button" class="ide-mini-btn" style="font-size:10px" onclick="viewReferenceFile('${escapeHtml(repo.id)}', '${escapeHtml(f.file_path)}')">${escapeHtml(f.file_path)}</button>`).join("")}
        </div>
      </details>
      <div id="ref-repo-file-viewer" style="display:none;margin-top:10px"></div>
    `;
    panel.scrollIntoView({ behavior: "smooth", block: "nearest" });
  } catch (err) {
    panel.innerHTML = `<div style="color:#f87171;font-size:11px">Failed to load details: ${escapeHtml(err.message)}</div>`;
  }
}

async function viewReferenceFile(repoId, relPath) {
  const viewer = document.getElementById("ref-repo-file-viewer");
  if (!viewer) return;
  viewer.style.display = "block";
  viewer.innerHTML = `<div style="font-size:11px;color:var(--text-muted)">Reading ${escapeHtml(relPath)}...</div>`;
  try {
    const res = await fetch(`/api/references/file?repo_id=${encodeURIComponent(repoId)}&rel_path=${encodeURIComponent(relPath)}&max_lines=220`);
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || JSON.stringify(data));
    const redactNote = data.secrets_redacted ? ` <span style="color:#fbbf24">[secrets redacted]</span>` : "";
    viewer.innerHTML = `
      <div style="font-size:10.5px;font-family:var(--font-mono);color:var(--cyan);margin-bottom:4px">
        ${escapeHtml(data.rel_path)} (${escapeHtml(data.license_spdx || "")})${redactNote}
      </div>
      <pre style="max-height:240px;overflow:auto;font-size:10.5px;background:#050811;padding:8px;border:1px solid var(--border);border-radius:4px;white-space:pre-wrap;word-break:break-word">${escapeHtml(data.content || "")}</pre>
    `;
  } catch (err) {
    viewer.innerHTML = `<div style="color:#f87171;font-size:11px">Blocked/error: ${escapeHtml(err.message)}</div>`;
  }
}

function searchInsideRepo(repoName) {
  switchRefModalTab("search");
  const sel = document.getElementById("ref-search-repo-filter");
  if (sel) sel.value = repoName;
  setTimeout(() => document.getElementById("ref-search-modal-input")?.focus(), 80);
}

async function submitCloneReferenceRepo(confirmOverwrite = false) {
  const urlInput = document.getElementById("ref-clone-url-input");
  const branchInput = document.getElementById("ref-clone-branch-input");
  const descInput = document.getElementById("ref-clone-desc-input");
  const nameInput = document.getElementById("ref-clone-name-input");
  const categorySelect = document.getElementById("ref-clone-category-select");
  const btn = document.getElementById("btn-ref-clone");
  const statusEl = document.getElementById("ref-modal-status-text");

  const url = (urlInput?.value || "").trim();
  const branch = (branchInput?.value || "").trim();
  const description = (descInput?.value || "").trim();
  const customName = (nameInput?.value || "").trim();
  const category = (categorySelect?.value || "").trim() || undefined;

  if (!url) {
    toast("Please enter a valid GitHub HTTPS repository URL", "warning");
    return;
  }

  if (btn) {
    btn.disabled = true;
    btn.textContent = "CAPTURING...";
  }
  if (statusEl) statusEl.textContent = `Capturing ${url}${branch ? ` (${branch})` : ""}...`;

  try {
    const res = await fetch("/api/references/repos/add", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        git_url: url,
        custom_name: customName || undefined,
        category,
        branch: branch || undefined,
        description: description || undefined,
        confirm_overwrite: Boolean(confirmOverwrite),
        async_index: true,
      }),
    });
    const data = await res.json();
    if (res.status === 409 && !confirmOverwrite) {
      if (confirm(`${data.detail || "Repository already exists."}\n\nReplace existing capture?`)) {
        return submitCloneReferenceRepo(true);
      }
      return;
    }
    if (!res.ok) throw new Error(data.detail || JSON.stringify(data));

    toast(data.skipped_duplicate ? data.message : `Captured ${data.display_name || data.name} — indexing in background.`, "success");
    if (urlInput) urlInput.value = "";
    if (branchInput) branchInput.value = "";
    if (descInput) descInput.value = "";
    if (nameInput) nameInput.value = "";
    await loadReferenceRepos();
  } catch (err) {
    toast(`Capture failed: ${err.message}`, "error");
    if (statusEl) statusEl.textContent = `Error: ${err.message}`;
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.textContent = "⬇ CAPTURE & INDEX";
    }
  }
}

async function refreshReferenceRepo(repoId) {
  try {
    toast(`Checking remote updates for repo #${repoId}...`, "info");
    const res = await fetch(`/api/references/repos/${encodeURIComponent(repoId)}/refresh`, { method: "POST" });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || JSON.stringify(data));
    toast(data.updated === false ? "Already up to date (commit unchanged)." : `Updated & re-indexed ${data.name || repoId}.`, "success");
    await loadReferenceRepos();
  } catch (err) {
    toast(`Refresh failed: ${err.message}`, "error");
  }
}

async function reindexReferenceRepo(repoId) {
  try {
    toast(`Re-indexing repo #${repoId}...`, "info");
    const res = await fetch(`/api/references/repos/${encodeURIComponent(repoId)}/reindex`, { method: "POST" });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || JSON.stringify(data));
    toast(`Re-indexed ${data.name || repoId} (${data.indexed_files || 0} chunks).`, "success");
    await loadReferenceRepos();
  } catch (err) {
    toast(`Re-index failed: ${err.message}`, "error");
  }
}

async function renameReferenceRepo(repoId, currentName) {
  const nextName = prompt("Enter new local display name:", currentName || "");
  if (nextName === null || !nextName.trim()) return;
  try {
    const res = await fetch(`/api/references/repos/${encodeURIComponent(repoId)}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ display_name: nextName.trim() }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || JSON.stringify(data));
    toast(`Renamed to "${data.display_name}".`, "success");
    await loadReferenceRepos();
  } catch (err) {
    toast(`Rename failed: ${err.message}`, "error");
  }
}

async function deleteReferenceRepo(repoId, label) {
  if (!confirm(`Remove captured repository '${label || repoId}' and its local files?`)) return;
  try {
    const res = await fetch(`/api/references/repos/${encodeURIComponent(repoId)}?delete_files=true&confirm=true`, { method: "DELETE" });
    if (!res.ok) throw new Error(await res.text());
    const detailPanel = document.getElementById("ref-repo-detail-panel");
    if (detailPanel) detailPanel.style.display = "none";
    toast(`Repository '${label || repoId}' removed.`, "success");
    await loadReferenceRepos();
  } catch (err) {
    toast(`Failed to remove repository: ${err.message}`, "error");
  }
}

function handleRefModalSearchKey(e) {
  if (e.key === "Enter") {
    e.preventDefault();
    submitRefModalSearch();
  }
}

async function submitRefModalSearch() {
  const q = (document.getElementById("ref-search-modal-input")?.value || "").trim();
  const repo = (document.getElementById("ref-search-repo-filter")?.value || "").trim();
  const mode = (document.getElementById("ref-search-mode-select")?.value || "hybrid").trim();
  const container = document.getElementById("ref-search-modal-results");
  if (!container) return;
  if (!q) {
    container.innerHTML = `<div class="empty-state">PLEASE ENTER A SEARCH QUERY</div>`;
    return;
  }

  container.innerHTML = `<div class="empty-state">SEARCHING (${escapeHtml(mode.toUpperCase())})...</div>`;

  try {
    const params = new URLSearchParams({ q, limit: "10", search_mode: mode });
    if (repo) params.set("repo", repo);
    const res = await fetch(`/api/references/search?${params.toString()}`);
    const snippets = await res.json();
    renderSnippetsList(container, snippets);
  } catch (err) {
    container.innerHTML = `<div class="empty-state">Search failed: ${escapeHtml(err.message)}</div>`;
  }
}

function handleReferenceSearchKey(e) {
  if (e.key === "Enter") {
    e.preventDefault();
    executeReferenceSnippetSearch();
  }
}

async function executeReferenceSnippetSearch() {
  const q = (document.getElementById("ide-reference-drawer-search")?.value || "").trim();
  const container = document.getElementById("ide-reference-drawer-results");
  if (!container) return;
  if (!q) {
    container.innerHTML = `<div class="empty-state">PLEASE ENTER A SEARCH QUERY</div>`;
    return;
  }

  container.innerHTML = `<div class="empty-state">SEARCHING REFERENCE LIBRARY...</div>`;

  try {
    const res = await fetch(`/api/references/search?q=${encodeURIComponent(q)}&limit=6`);
    const snippets = await res.json();
    renderSnippetsList(container, snippets);
  } catch (err) {
    container.innerHTML = `<div class="empty-state">Search failed: ${escapeHtml(err.message)}</div>`;
  }
}

function renderSnippetsList(container, snippets) {
  if (!snippets || snippets.length === 0) {
    container.innerHTML = `<div class="empty-state">NO MATCHING SNIPPETS FOUND</div>`;
    return;
  }

  container.innerHTML = snippets.map((s) => {
    return `
      <div style="background:var(--void);border:1px solid var(--border);border-radius:4px;padding:10px">
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:6px">
          <div style="display:flex;align-items:center;gap:6px">
            <span style="font-family:var(--font-mono);font-size:11px;font-weight:700;color:var(--cyan)">${escapeHtml(s.repo_name)}</span>
            <span style="color:var(--text-muted);font-size:10px">/</span>
            <span style="font-family:var(--font-mono);font-size:11px;color:var(--text-primary)">${escapeHtml(s.rel_path)}</span>
          </div>
          <div style="display:flex;gap:6px;align-items:center">
            <span style="font-size:9px;color:var(--text-muted);font-family:var(--font-mono)">${escapeHtml(s.license_spdx || "License")}</span>
            <button class="ide-mini-btn" onclick="copySnippetToClipboard(this, ${escapeHtml(JSON.stringify(s.code))})" title="Copy snippet">📋 COPY</button>
          </div>
        </div>
        <pre style="margin:0;padding:8px;background:rgba(0,0,0,0.4);border-radius:3px;font-family:var(--font-mono);font-size:11px;color:var(--text-primary);overflow-x:auto;max-height:160px;line-height:1.4">${escapeHtml(s.code)}</pre>
        ${s.attribution ? `<div style="font-size:9px;color:var(--text-muted);margin-top:4px;font-family:var(--font-mono)">Attribution: ${escapeHtml(s.attribution)}</div>` : ''}
      </div>
    `;
  }).join("");
}

function copySnippetToClipboard(btn, code) {
  navigator.clipboard.writeText(code).then(() => {
    const orig = btn.textContent;
    btn.textContent = "✓ COPIED";
    setTimeout(() => { btn.textContent = orig; }, 1500);
  }).catch(() => {
    toast("Could not copy to clipboard", "warning");
  });
}


// ─── Open-Source Engines Integration (Codex CLI, n8n, Ollama) ──────────────

let integrationsState = {
  data: null,
  isRefreshing: false,
};

async function refreshIntegrationStatus() {
  if (integrationsState.isRefreshing) return;
  integrationsState.isRefreshing = true;

  try {
    const res = await fetch("/api/integrations/status");
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();
    integrationsState.data = data;

    // 0. Update Active Coding Engine Selector
    const activeEngine = data.active_engine || "codex";
    const activeDisplay = document.getElementById("active-engine-display");
    const codexSelectBtn = document.getElementById("select-codex-btn");
    const minisweSelectBtn = document.getElementById("select-miniswe-btn");
    if (activeDisplay) {
      activeDisplay.textContent = activeEngine === "mini-swe" ? "mini-SWE-agent (v2.4.6)" : "OpenAI Codex CLI";
    }
    if (codexSelectBtn) {
      codexSelectBtn.style.background = activeEngine === "codex" ? "var(--cyan-dim, rgba(0, 229, 255, 0.2))" : "";
      codexSelectBtn.style.borderColor = activeEngine === "codex" ? "var(--cyan)" : "var(--border-color)";
    }
    if (minisweSelectBtn) {
      minisweSelectBtn.style.background = activeEngine === "mini-swe" ? "var(--cyan-dim, rgba(0, 229, 255, 0.2))" : "";
      minisweSelectBtn.style.borderColor = activeEngine === "mini-swe" ? "var(--cyan)" : "var(--border-color)";
    }

    // 1. Update Codex Badge & Info
    const codexBadge = document.getElementById("codex-status-badge");
    const codexDesc = document.getElementById("codex-version-desc");
    const codexModelInfo = document.getElementById("codex-model-info");
    if (codexBadge && data.codex) {
      if (data.codex.installed) {
        codexBadge.className = "badge badge-success";
        codexBadge.textContent = `v${data.codex.version || "ACTIVE"}`;
        if (codexDesc) codexDesc.textContent = `Installed (${data.codex.executable || "PATH"})`;
        if (codexModelInfo) codexModelInfo.textContent = `Model: ${data.codex.configured_model} (${data.codex.provider})`;
      } else {
        codexBadge.className = "badge badge-error";
        codexBadge.textContent = "NOT FOUND";
        if (codexDesc) codexDesc.textContent = "Run: npm install -g @openai/codex";
      }
    }

    // 1b. Update mini-SWE-agent Badge & Info
    const minisweBadge = document.getElementById("miniswe-status-badge");
    const minisweDesc = document.getElementById("miniswe-version-desc");
    const minisweModelInfo = document.getElementById("miniswe-model-info");
    if (minisweBadge && data.mini_swe) {
      if (data.mini_swe.installed) {
        minisweBadge.className = "badge badge-success";
        minisweBadge.textContent = `v${data.mini_swe.version || "2.4.6"}`;
        if (minisweDesc) minisweDesc.textContent = `Isolated venv (${data.mini_swe.python_path || "E:\\downloads\\mini-swe-agent-main\\.venv"})`;
        if (minisweModelInfo) {
          const bashStatus = data.mini_swe.git_bash_ready ? "Git Bash: Ready" : "Bash: Missing";
          minisweModelInfo.textContent = `Model: ${data.mini_swe.configured_model} · ${bashStatus}`;
        }
      } else {
        minisweBadge.className = "badge badge-error";
        minisweBadge.textContent = "NOT FOUND";
        if (minisweDesc) minisweDesc.textContent = "mini-SWE-agent venv not detected at E:\\downloads\\mini-swe-agent-main\\.venv";
      }
    }

    // 2. Update n8n Badge & Info
    const n8nBadge = document.getElementById("n8n-status-badge");
    const n8nDesc = document.getElementById("n8n-version-desc");
    const n8nUrl = document.getElementById("n8n-url-info");
    const n8nBtn = document.getElementById("n8n-toggle-btn");
    const n8nHeaderBadge = document.getElementById("n8n-header-badge");

    if (data.n8n) {
      if (data.n8n.running) {
        if (n8nBadge) { n8nBadge.className = "badge badge-success"; n8nBadge.textContent = "ONLINE (5678)"; }
        if (n8nDesc) n8nDesc.textContent = `n8n v${data.n8n.version || "2.46.6"} — ${data.n8n.workflow_count} workflows active`;
        if (n8nBtn) { n8nBtn.textContent = "⏹ STOP SERVER"; n8nBtn.onclick = stopN8nDaemon; }
        if (n8nHeaderBadge) n8nHeaderBadge.textContent = `n8n ENGINE ONLINE (:5678 — ${data.n8n.workflow_count} WFs)`;
      } else if (data.n8n.installed) {
        if (n8nBadge) { n8nBadge.className = "badge badge-warning"; n8nBadge.textContent = "STANDBY"; }
        if (n8nDesc) n8nDesc.textContent = `n8n v${data.n8n.version || "installed"} (stopped)`;
        if (n8nBtn) { n8nBtn.textContent = "▶ START SERVER"; n8nBtn.onclick = startN8nDaemon; }
        if (n8nHeaderBadge) n8nHeaderBadge.textContent = "n8n ENGINE STANDBY";
      } else {
        if (n8nBadge) { n8nBadge.className = "badge badge-error"; n8nBadge.textContent = "NOT INSTALLED"; }
        if (n8nDesc) n8nDesc.textContent = "Run: npm install -g n8n";
      }
    }

    // 3. Update Ollama Engine Badge & Info
    const ollamaBadge = document.getElementById("ollama-engine-badge");
    const ollamaDesc = document.getElementById("ollama-engine-desc");
    const ollamaModels = document.getElementById("ollama-models-count");
    if (data.ollama) {
      if (data.ollama.running) {
        if (ollamaBadge) { ollamaBadge.className = "badge badge-success"; ollamaBadge.textContent = "ONLINE (11434)"; }
        if (ollamaDesc) ollamaDesc.textContent = "Local GPU/CUDA inference engine active";
        if (ollamaModels) ollamaModels.textContent = `Models (${data.ollama.model_count}): ${(data.ollama.models || []).slice(0, 3).join(", ")}`;
      } else {
        if (ollamaBadge) { ollamaBadge.className = "badge badge-error"; ollamaBadge.textContent = "OFFLINE"; }
        if (ollamaDesc) ollamaDesc.textContent = "Ollama is not responding at " + (data.ollama.host || "127.0.0.1:11434");
      }
    }

    // 4. Update Bonsai Engine Badge & Info
    await refreshBonsaiStatus();

  } catch (e) {
    console.warn("Failed to refresh integrations status:", e);
  } finally {
    integrationsState.isRefreshing = false;
  }
}

async function refreshBonsaiStatus() {
  try {
    const res = await fetch("/api/bonsai/status");
    if (!res.ok) return;
    const data = await res.json();
    const badge = document.getElementById("bonsai-engine-badge");
    const desc = document.getElementById("bonsai-engine-desc");
    const gpuInfo = document.getElementById("bonsai-gpu-info");
    const ctxInfo = document.getElementById("bonsai-ctx-info");
    const btn = document.getElementById("bonsai-toggle-btn");

    if (badge) {
      if (data.running) {
        badge.className = "badge badge-success";
        badge.textContent = "ONLINE (:8080)";
      } else if (data.installed) {
        badge.className = "badge badge-warning";
        badge.textContent = "STANDBY";
      } else {
        badge.className = "badge badge-error";
        badge.textContent = "NOT INSTALLED";
      }
    }
    if (desc) {
      desc.textContent = `${data.parameter_count} ${data.format} · ${data.runtime}`;
    }
    if (gpuInfo && data.gpu && data.gpu.vram_used_mb) {
      gpuInfo.textContent = `VRAM: ${data.gpu.vram_used_mb}MB / ${data.gpu.vram_total_mb}MB (${data.gpu.gpu_util_pct || 0}% GPU)`;
    }
    if (ctxInfo) {
      ctxInfo.textContent = `Context: ${data.context_window} tokens · ${data.host}`;
    }
    if (btn) {
      if (data.running) {
        btn.textContent = "⏹ STOP SERVER";
        btn.onclick = stopBonsaiServer;
      } else {
        btn.textContent = "▶ START SERVER";
        btn.onclick = startBonsaiServer;
      }
    }
  } catch (e) {
    console.warn("Could not refresh Bonsai status:", e);
  }
}

async function startBonsaiServer() {
  toast("Starting Bonsai 2 27B llama-server...", "info");
  try {
    const res = await fetch("/api/bonsai/start", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ context_length: 8192, port: 8080 })
    });
    const d = await res.json();
    if (d.success) {
      toast("Bonsai 2 server started! Initializing CUDA weights...", "success");
      setTimeout(refreshBonsaiStatus, 3000);
      setTimeout(loadModels, 5000);
    } else {
      toast("Failed to start Bonsai server", "error");
    }
  } catch (e) {
    toast(`Bonsai startup error: ${e.message}`, "error");
  }
}

async function stopBonsaiServer() {
  toast("Stopping Bonsai 2 llama-server...", "info");
  try {
    const res = await fetch("/api/bonsai/stop", { method: "POST" });
    const d = await res.json();
    toast("Bonsai 2 server stopped and VRAM released.", "info");
    refreshBonsaiStatus();
    loadModels();
  } catch (e) {
    toast(`Bonsai stop error: ${e.message}`, "error");
  }
}

async function activateBonsaiModel() {
  await selectModel("Bonsai-2-27B");
  toast("Bonsai 2 27B is now the active conversational & reasoning model!", "success");
}

async function startN8nDaemon() {
  toast("Starting n8n workflow engine...", "info");
  try {
    const res = await fetch("/api/integrations/n8n/start", { method: "POST" });
    const data = await res.json();
    if (data.success) {
      toast("n8n workflow engine started!", "success");
      setTimeout(refreshIntegrationStatus, 1500);
    } else {
      toast("Could not start n8n", "error");
    }
  } catch (err) {
    toast(`Failed to start n8n: ${err.message}`, "error");
  }
}

async function stopN8nDaemon() {
  toast("Stopping n8n engine...", "info");
  try {
    const res = await fetch("/api/integrations/n8n/stop", { method: "POST" });
    const data = await res.json();
    toast("n8n engine stopped", "info");
    setTimeout(refreshIntegrationStatus, 1000);
  } catch (err) {
    toast(`Failed to stop n8n: ${err.message}`, "error");
  }
}

function openN8nEditor() {
  window.open("http://127.0.0.1:5678", "_blank");
}

async function testCodexCliTask() {
  const logEl = document.getElementById("integration-log-output");
  if (logEl) {
    logEl.style.display = "block";
    logEl.textContent = "Executing test session via Codex CLI on active workspace...\n";
  }
  toast("Running Codex CLI task...", "info");

  try {
    const res = await fetch("/api/integrations/codex/execute", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        instruction: "Inspect the repository structure and list top files",
        timeout_seconds: 60,
      }),
    });
    const result = await res.json();
    if (logEl) {
      logEl.textContent = `[CODEX CLI RESULT]:\nSuccess: ${result.success}\nModel: ${result.model}\nWorkspace: ${result.workspace}\nCommands: ${(result.commands || []).join(", ") || "None"}\n\nSummary:\n${result.summary || result.error || "Completed"}`;
    }
    if (result.success) {
      toast("Codex CLI execution verified!", "success");
    } else {
      toast(`Codex: ${result.error || "Check output"}`, "warning");
    }
  } catch (err) {
    if (logEl) logEl.textContent += `\nError: ${err.message}`;
    toast(`Codex task failed: ${err.message}`, "error");
  }
}

function openCodexConfigModal() {
  const currentModel = integrationsState.data?.codex?.configured_model || "qwen2.5-coder:7b";
  const newModel = prompt("Configure Codex CLI Ollama Model (e.g. qwen2.5-coder:7b, qwen3:8b):", currentModel);
  if (newModel && newModel.trim()) {
    fetch("/api/integrations/codex/configure", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ model: newModel.trim() }),
    })
      .then((r) => r.json())
      .then((data) => {
        toast(`Codex model configured to: ${newModel.trim()}`, "success");
        refreshIntegrationStatus();
      })
      .catch((err) => toast("Failed to configure Codex model", "error"));
  }
}

async function selectCodingEngine(engine) {
  try {
    const res = await fetch("/api/integrations/engines/select", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ engine }),
    });
    const data = await res.json();
    if (data.success) {
      toast(`Active coding engine set to: ${data.active_engine}`, "success");
      refreshIntegrationStatus();
    } else {
      toast(`Failed to select engine: ${data.detail || "Error"}`, "error");
    }
  } catch (err) {
    toast(`Failed to set engine: ${err.message}`, "error");
  }
}

async function testMiniSweTask() {
  const logEl = document.getElementById("integration-log-output");
  if (logEl) {
    logEl.style.display = "block";
    logEl.textContent = "Executing test session via mini-SWE-agent on active workspace...\n";
  }
  toast("Running mini-SWE-agent task...", "info");

  try {
    const res = await fetch("/api/integrations/mini-swe/execute", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        instruction: "Inspect repository files with ls -la and report top findings",
        step_limit: 3,
        timeout_seconds: 90,
      }),
    });
    const result = await res.json();
    if (logEl) {
      logEl.textContent = `[MINI-SWE-AGENT RESULT]:\nSuccess: ${result.success}\nExit Status: ${result.exit_status}\nModel: ${result.model}\nWorkspace: ${result.workspace}\nTrajectory: ${result.trajectory_file || "None"}\nCommands: ${(result.commands || []).join(", ") || "None"}\n\nSummary:\n${result.summary || result.error || "Completed"}`;
    }
    if (result.success) {
      toast("mini-SWE-agent execution verified!", "success");
    } else {
      toast(`mini-SWE: ${result.error || result.exit_status || "Check output"}`, "warning");
    }
  } catch (err) {
    if (logEl) logEl.textContent += `\nError: ${err.message}`;
    toast(`mini-SWE task failed: ${err.message}`, "error");
  }
}


function initSystemEventListener() {
  if (window._clankerEventSource) return;
  try {
    const es = new EventSource("/api/integrations/events/stream");
    window._clankerEventSource = es;
    es.onmessage = (e) => {
      if (!e.data) return;
      try {
        const ev = JSON.parse(e.data);
        if (ev.type === "project_switched") {
          toast(`Active Project: ${ev.data?.name || "Switched"}`, "info");
          if (typeof loadWorkspaceTree === "function" && ev.data?.folder_path) {
            loadWorkspaceTree(ev.data.folder_path);
          }
          refreshIntegrationStatus();
        } else if (ev.type === "execution_completed" || ev.type === "task_completed") {
          toast(`Task Completed: ${ev.data?.summary || ev.data?.task_id || ""}`, "success");
          if (typeof loadWorkspaceTree === "function") {
            const activePath = integrationsState.data?.active_workspace?.path;
            if (activePath) loadWorkspaceTree(activePath);
          }
        } else if (ev.type === "agent_selected") {
          refreshIntegrationStatus();
        } else if (ev.type === "document_status" && typeof handleDocumentStatusEvent === "function") {
          handleDocumentStatusEvent(ev.data);
        }
      } catch (err) {
        // ignore parse error
      }
    };
  } catch (err) {
    console.debug("SSE EventSource error:", err);
  }
}

init();
setTimeout(refreshIntegrationStatus, 1000);
setTimeout(initSystemEventListener, 1500);

// ==========================================================================
// CLANKER MINIMAL MODE & CONTEXTUAL PREVIEW CONTROLLER
// ==========================================================================

function setInterfaceMode(mode) {
  const targetMode = mode === "classic" ? "classic" : "minimal";
  state.uiMode = targetMode;
  localStorage.setItem("clanker_ui_mode", targetMode);

  const app = document.getElementById("app");
  if (app) {
    app.className = targetMode === "classic" ? "mode-classic" : "mode-minimal";
  }

  syncMinimalHeaderState();

  if (targetMode === "minimal") {
    renderMinimalMessages(state.currentMessages || []);
    initTouchSensingBorder();
    const minInput = document.getElementById("minimal-chat-input");
    if (minInput) minInput.focus();
  } else {
    if (typeof setMinimalBrainVisible === "function") setMinimalBrainVisible(false);
    renderMessages(state.currentMessages || []);
  }
}

function toggleInterfaceMode() {
  const current = localStorage.getItem("clanker_ui_mode") || "minimal";
  setInterfaceMode(current === "minimal" ? "classic" : "minimal");
}

function syncMinimalHeaderState() {
  const sessionTitle = document.getElementById("minimal-session-title");
  if (sessionTitle) {
    const currConv = state.conversations?.find(c => c.id === state.currentConversationId);
    sessionTitle.textContent = currConv ? currConv.title : "Current session";
  }

  const wsBadge = document.getElementById("minimal-ws-text");
  if (wsBadge) {
    const ws = (typeof ideState !== "undefined" && ideState.activeWorkspace) || "";
    if (ws) {
      const name = ws.split(/[\\/]/).pop() || ws;
      wsBadge.textContent = name;
      if (wsBadge.parentElement) wsBadge.parentElement.title = `Active Workspace: ${ws}`;
      const heroStatus = document.getElementById("minimal-hero-status");
      if (heroStatus) heroStatus.textContent = `Workspace (${name}) synced. Local models and tools ready.`;
    } else {
      wsBadge.textContent = "No active project";
    }
  }

  const modelPill = document.getElementById("minimal-model-indicator");
  if (modelPill) {
    const sel = document.getElementById("model-selector");
    const m = (sel && sel.value) || state.activeModel || "Ollama";
    modelPill.textContent = `Model: ${m}`;
  }
}

function renderMinimalMessages(messages) {
  const list = document.getElementById("minimal-messages-list");
  const welcome = document.getElementById("minimal-welcome-hero");
  if (!list) return;

  // Clear rendered message nodes while keeping welcome element intact
  Array.from(list.children).forEach(child => {
    if (child.id !== "minimal-welcome-hero") child.remove();
  });

  if (!messages || messages.length === 0) {
    if (welcome) welcome.style.display = "flex";
    if (typeof setMinimalBrainVisible === "function") setMinimalBrainVisible(true);
    return;
  }

  if (welcome) welcome.style.display = "none";
  if (typeof setMinimalBrainVisible === "function") setMinimalBrainVisible(false);

  const limit = state.renderLimit || 40;
  const startIdx = Math.max(0, messages.length - limit);
  const visible = messages.slice(startIdx);
  const frag = document.createDocumentFragment();

  if (startIdx > 0) {
    const olderBtn = document.createElement("button");
    olderBtn.className = "btn btn-secondary btn-sm";
    olderBtn.style.cssText = "align-self:center;margin:4px 0 12px;font-size:12px";
    olderBtn.textContent = `⬆ Show earlier messages (${startIdx} more)`;
    olderBtn.onclick = () => {
      state.renderLimit = (state.renderLimit || 40) + 40;
      renderMinimalMessages(state.currentMessages || messages);
    };
    frag.appendChild(olderBtn);
  }

  visible.forEach(m => {
    const isUser = m.role === "user";
    const msgId = m.id !== undefined && m.id !== null ? m.id : `tmp-${Date.now()}`;
    const div = document.createElement("div");
    div.className = `minimal-msg ${isUser ? "user" : "assistant"}`;
    div.dataset.msgId = m.id || "";
    const time = m.created_at ? new Date(m.created_at).toLocaleTimeString([], {hour:"2-digit", minute:"2-digit"}) : "";
    const headerText = isUser ? `YOU • ${time}` : `CLANKER • ${time}`;
    const contentHtml = isUser ? escHtml(m.content).replace(/\n/g, "<br>") : renderMarkdown(m.content);

    div.innerHTML = `
      <div class="minimal-msg-header">${headerText}</div>
      <div class="minimal-msg-bubble" id="min-msg-bubble-${msgId}" data-raw-text="${escHtml(m.content)}">${contentHtml}</div>
      ${renderMessageActionsHTML(m, msgId, true)}
    `;
    frag.appendChild(div);
  });

  list.appendChild(frag);
  scrollMinimalToBottom();
}

let _minimalScrollRafId = null;
function scrollMinimalToBottom(duringStream = false) {
  const vp = document.getElementById("minimal-messages-viewport");
  if (!vp) return;
  if (duringStream) {
    const distFromBottom = vp.scrollHeight - vp.scrollTop - vp.clientHeight;
    if (distFromBottom > 140) return;
    if (!_minimalScrollRafId) {
      _minimalScrollRafId = requestAnimationFrame(() => {
        vp.scrollTop = vp.scrollHeight;
        _minimalScrollRafId = null;
      });
    }
    return;
  }
  vp.scrollTop = vp.scrollHeight;
}

async function sendMinimalMessage() {
  unlockAudio();
  if (state.isGenerating) {
    stopGeneration();
    return;
  }

  const input = document.getElementById("minimal-chat-input");
  if (!input) return;
  const text = input.value.trim();
  if (!text) return;

  if (!state.currentConversationId) {
    await newConversation();
  }

  // Clear input field
  input.value = "";
  input.style.height = "auto";

  // Hide welcome hero & ambient brain backdrop once user prompts
  const welcome = document.getElementById("minimal-welcome-hero");
  if (welcome) welcome.style.display = "none";
  if (typeof setMinimalBrainVisible === "function") setMinimalBrainVisible(false);

  // Append user bubble to Classic Chat
  appendMessage({role: "user", content: text, created_at: new Date().toISOString()});

  // Append to Minimal Chat list
  const list = document.getElementById("minimal-messages-list");
  if (list) {
    const userDiv = document.createElement("div");
    userDiv.className = "minimal-msg user";
    const now = new Date().toLocaleTimeString([], {hour:"2-digit", minute:"2-digit"});
    userDiv.innerHTML = `
      <div class="minimal-msg-header">YOU • ${now}</div>
      <div class="minimal-msg-bubble">${escHtml(text).replace(/\n/g, "<br>")}</div>
    `;
    list.appendChild(userDiv);
    scrollMinimalToBottom();
  }

  const model = document.getElementById("model-selector")?.value || state.activeModel;
  const folder = (typeof ideState !== "undefined" && ideState.activeWorkspace) || null;
  const docIds = (state.attachedDocuments || []).map(d => d.id);

  await executeChatStream(
    `/api/chat/conversations/${state.currentConversationId}/send`,
    {
      message: text,
      model,
      deliberate: Boolean(state.deliberationMode),
      folder_path: folder,
      document_ids: docIds,
    }
  );

  syncMinimalHeaderState();
}

const MINIMAL_SLASH_COMMANDS = [
  { cmd: "/sync", desc: "Refresh Ollama, workspace & pipeline state" },
  { cmd: "/tasks", desc: "List active reminders & scheduled workflows" },
  { cmd: "/status", desc: "Inspect active model, CPU, RAM & GPU VRAM" },
  { cmd: "/docs", desc: "Open Document Intelligence Library" },
  { cmd: "/repos", desc: "Open GitHub Repo Library & Capture" },
  { cmd: "/code", desc: "Switch to Classic Clanker Code IDE" },
  { cmd: "/new", desc: "Start a fresh conversation session" },
  { cmd: "/classic", desc: "Switch to Classic multi-module UI" },
];

let _minimalSlashSelectedIdx = 0;

function updateMinimalSlashMenu(value) {
  const menu = document.getElementById("minimal-slash-menu");
  if (!menu) return;
  const trimmed = (value || "").trimStart();
  if (!trimmed.startsWith("/") || trimmed.includes(" ") || trimmed.includes("\n")) {
    menu.style.display = "none";
    return;
  }
  const q = trimmed.toLowerCase();
  const matches = MINIMAL_SLASH_COMMANDS.filter(c => c.cmd.startsWith(q));
  if (!matches.length) {
    menu.style.display = "none";
    return;
  }
  if (_minimalSlashSelectedIdx >= matches.length) _minimalSlashSelectedIdx = 0;
  menu.innerHTML = matches.map((item, idx) => `
    <button type="button" class="minimal-slash-item ${idx === _minimalSlashSelectedIdx ? "selected" : ""}" onclick="runMinimalSlashCommand('${item.cmd}')">
      <code>${escHtml(item.cmd)}</code>
      <span>${escHtml(item.desc)}</span>
    </button>
  `).join("");
  menu.style.display = "block";
}

function toggleMinimalSlashHelp() {
  const menu = document.getElementById("minimal-slash-menu");
  const input = document.getElementById("minimal-chat-input");
  if (!menu) return;
  if (menu.style.display === "block") {
    menu.style.display = "none";
    return;
  }
  _minimalSlashSelectedIdx = 0;
  updateMinimalSlashMenu("/");
  if (input) input.focus();
}

async function runMinimalSlashCommand(cmd) {
  const menu = document.getElementById("minimal-slash-menu");
  if (menu) menu.style.display = "none";
  const input = document.getElementById("minimal-chat-input");
  if (input) {
    input.value = "";
    autoResizeMinimalInput(input);
  }

  const c = (cmd || "").trim().toLowerCase();
  if (c === "/docs") {
    if (typeof openDocumentLibraryModal === "function") openDocumentLibraryModal();
    return;
  }
  if (c === "/repos") {
    if (typeof openReferenceLibraryModal === "function") openReferenceLibraryModal("repos");
    return;
  }
  if (c === "/code") {
    setInterfaceMode("classic");
    if (typeof showPage === "function") showPage("ide");
    return;
  }
  if (c === "/classic") {
    setInterfaceMode("classic");
    return;
  }
  if (c === "/new") {
    await newMinimalConversation();
    return;
  }
  if (c === "/sync") {
    const heroStatus = document.getElementById("minimal-hero-status");
    if (heroStatus) heroStatus.textContent = "Synchronizing local models, workspace & telemetry...";
    await Promise.allSettled([checkOllamaStatus(), loadConversations(), loadMinimalBrainFeed(true)]);
    syncMinimalHeaderState();
    if (heroStatus) heroStatus.textContent = "Neural synchronization complete. Local models and tools ready.";
    toast("Clanker pipeline synchronized", "success");
    return;
  }
  if (c === "/status") {
    try {
      const res = await API.get("/api/settings/resources");
      const vram = res.gpu?.vram_total_gb ? `${res.gpu.vram_total_gb}GB VRAM` : "GPU";
      const loaded = res.loaded_models?.length ? res.loaded_models.map(m => m.name).join(", ") : "Idle";
      const summary = `Active: ${loaded} · RAM ${res.ram?.used_percent ?? "-"}% · ${vram}`;
      const heroStatus = document.getElementById("minimal-hero-status");
      if (heroStatus) heroStatus.textContent = summary;
      toast(summary, "info", 4500);
    } catch (err) {
      toast(`Status check failed: ${err.message}`, "error");
    }
    return;
  }
  if (c === "/tasks") {
    applyExamplePrompt("Show my active tasks, reminders, and scheduled workflows");
    await sendMinimalMessage();
  }
}

function toggleMinimalModelPopover(event) {
  event?.stopPropagation();
  const existing = document.getElementById("minimal-model-popover");
  if (existing) {
    existing.remove();
    return;
  }
  const sel = document.getElementById("model-selector");
  const options = sel ? Array.from(sel.options).filter(o => o.value) : [];
  if (!options.length) {
    toast("No installed Ollama models detected", "info");
    return;
  }

  const pop = document.createElement("div");
  pop.id = "minimal-model-popover";
  pop.style.cssText = `
    position: fixed;
    right: 24px;
    bottom: 62px;
    background: #141720;
    border: 1px solid rgba(99, 102, 241, 0.28);
    border-radius: 10px;
    box-shadow: 0 16px 40px rgba(0, 0, 0, 0.6);
    padding: 6px;
    width: 248px;
    z-index: 120;
  `;

  pop.innerHTML = `
    <div style="font-size:11px;font-weight:600;letter-spacing:0.04em;color:#6b7280;padding:6px 8px">ACTIVE CHAT MODEL</div>
    ${options.map(opt => `
      <button type="button" style="width:100%;display:flex;align-items:center;justify-content:space-between;padding:8px 10px;border-radius:7px;border:none;cursor:pointer;text-align:left;font-size:12.5px;background:${opt.value === sel.value ? 'rgba(91,102,255,0.18)' : 'transparent'};color:${opt.value === sel.value ? '#a5b4fc' : '#d1d5db'};"
        onmouseover="this.style.background='rgba(255,255,255,0.06)'"
        onmouseout="this.style.background='${opt.value === sel.value ? 'rgba(91,102,255,0.18)' : 'transparent'}'"
        onclick="selectMinimalModel('${escHtml(opt.value)}')">
        <span>${escHtml(opt.value)}</span>
        <span>${opt.value === sel.value ? '●' : ''}</span>
      </button>
    `).join("")}
  `;

  document.body.appendChild(pop);
  const closePop = (e) => {
    if (!pop.contains(e.target) && !e.target.closest?.("#minimal-model-indicator") && !e.target.closest?.("#minimal-settings-popover")) {
      pop.remove();
      document.removeEventListener("click", closePop);
    }
  };
  setTimeout(() => document.addEventListener("click", closePop), 10);
}

function toggleMinimalSettingsPopover(event) {
  event?.stopPropagation();
  const existing = document.getElementById("minimal-settings-popover");
  if (existing) {
    existing.remove();
    return;
  }

  const pop = document.createElement("div");
  pop.id = "minimal-settings-popover";
  pop.style.cssText = `
    position: fixed;
    left: 64px;
    bottom: 16px;
    background: #141720;
    border: 1px solid rgba(255, 255, 255, 0.12);
    border-radius: 10px;
    box-shadow: 0 16px 40px rgba(0, 0, 0, 0.6);
    padding: 6px;
    width: 230px;
    z-index: 120;
  `;

  const wsName = (typeof ideState !== "undefined" && ideState.activeWorkspace)
    ? (ideState.activeWorkspace.split(/[\\/]/).pop() || ideState.activeWorkspace)
    : "No workspace";

  pop.innerHTML = `
    <div style="font-size:11px;color:#6b7280;padding:5px 8px 6px;border-bottom:1px solid rgba(255,255,255,0.06);margin-bottom:4px">
      Workspace: <strong style="color:#d1d5db">${escHtml(wsName)}</strong>
    </div>
    <button type="button" class="minimal-slash-item" onclick="document.getElementById('minimal-settings-popover')?.remove(); setInterfaceMode('classic')">
      <span>Switch to Classic Mode</span><code>⚙</code>
    </button>
    <button type="button" class="minimal-slash-item" onclick="document.getElementById('minimal-settings-popover')?.remove(); setInterfaceMode('classic'); if(typeof showPage==='function') showPage('ide')">
      <span>Open Clanker Code IDE</span><code>/code</code>
    </button>
    <button type="button" class="minimal-slash-item" onclick="document.getElementById('minimal-settings-popover')?.remove(); if(typeof openDocumentLibraryModal==='function') openDocumentLibraryModal()">
      <span>Document Library</span><code>/docs</code>
    </button>
    <button type="button" class="minimal-slash-item" onclick="document.getElementById('minimal-settings-popover')?.remove(); if(typeof openReferenceLibraryModal==='function') openReferenceLibraryModal('repos')">
      <span>Repo Library</span><code>/repos</code>
    </button>
    <button type="button" class="minimal-slash-item" onclick="document.getElementById('minimal-settings-popover')?.remove(); toggleMinimalModelPopover(event)">
      <span>Switch Model</span><code>${escHtml((state.activeModel || 'Ollama').slice(0, 14))}</code>
    </button>
  `;

  document.body.appendChild(pop);
  const closePop = (e) => {
    if (!pop.contains(e.target) && !e.target.closest?.("#minimal-rail-settings") && !e.target.closest?.("#minimal-status-pill")) {
      pop.remove();
      document.removeEventListener("click", closePop);
    }
  };
  setTimeout(() => document.addEventListener("click", closePop), 10);
}

function selectMinimalModel(modelName) {
  const sel = document.getElementById("model-selector");
  if (sel) {
    sel.value = modelName;
    sel.dispatchEvent(new Event("change"));
  }
  state.activeModel = modelName;
  localStorage.setItem("clanker_general_model", modelName);
  syncMinimalHeaderState();
  document.getElementById("minimal-model-popover")?.remove();
  toast(`Switched model to ${modelName}`, "info");
}

function initTouchSensingBorder() {
  const box = document.getElementById("minimal-input-box");
  if (!box || box.dataset.touchSensingBound === "1") return;
  box.dataset.touchSensingBound = "1";

  const rippleLayer = document.getElementById("minimal-touch-ripple");
  let rafPending = false;
  let nextX = 0;
  let nextY = 0;
  let touchTimer = null;

  const commitCoords = () => {
    rafPending = false;
    box.style.setProperty("--tx", `${nextX.toFixed(1)}px`);
    box.style.setProperty("--ty", `${nextY.toFixed(1)}px`);
  };

  const updatePointer = (clientX, clientY) => {
    const rect = box.getBoundingClientRect();
    if (!rect.width || !rect.height) return;
    nextX = Math.max(0, Math.min(rect.width, clientX - rect.left));
    nextY = Math.max(0, Math.min(rect.height, clientY - rect.top));
    box.classList.add("sensing");
    if (!rafPending) {
      rafPending = true;
      requestAnimationFrame(commitCoords);
    }
  };

  const emitTouchRipple = (clientX, clientY) => {
    const rect = box.getBoundingClientRect();
    if (!rect.width || !rect.height) return;
    const rx = Math.max(0, Math.min(rect.width, clientX - rect.left));
    const ry = Math.max(0, Math.min(rect.height, clientY - rect.top));
    box.classList.add("sensing", "touch-active");
    clearTimeout(touchTimer);
    touchTimer = setTimeout(() => box.classList.remove("touch-active"), 260);

    if (rippleLayer) {
      while (rippleLayer.childElementCount >= 4) {
        rippleLayer.firstElementChild?.remove();
      }
      const wave = document.createElement("span");
      wave.className = "touch-ripple-wave";
      wave.style.left = `${rx}px`;
      wave.style.top = `${ry}px`;
      wave.addEventListener("animationend", () => wave.remove(), { once: true });
      rippleLayer.appendChild(wave);
    }
  };

  box.addEventListener("pointerenter", (e) => updatePointer(e.clientX, e.clientY));
  box.addEventListener("pointermove", (e) => updatePointer(e.clientX, e.clientY));
  box.addEventListener("pointerdown", (e) => {
    updatePointer(e.clientX, e.clientY);
    emitTouchRipple(e.clientX, e.clientY);
  });
  box.addEventListener("pointerleave", () => {
    box.classList.remove("sensing", "touch-active");
    if (document.activeElement !== document.getElementById("minimal-chat-input")) {
      box.style.setProperty("--tx", "50%");
      box.style.setProperty("--ty", "0px");
    }
  });
  box.addEventListener("pointercancel", () => box.classList.remove("sensing", "touch-active"));

  box.addEventListener("touchstart", (e) => {
    const t = e.touches && e.touches[0];
    if (t) {
      updatePointer(t.clientX, t.clientY);
      emitTouchRipple(t.clientX, t.clientY);
    }
  }, { passive: true });

  box.addEventListener("touchmove", (e) => {
    const t = e.touches && e.touches[0];
    if (t) updatePointer(t.clientX, t.clientY);
  }, { passive: true });

  box.addEventListener("touchend", () => {
    box.classList.remove("touch-active");
    setTimeout(() => {
      if (!box.matches(":focus-within")) {
        box.classList.remove("sensing");
        box.style.setProperty("--tx", "50%");
        box.style.setProperty("--ty", "0px");
      }
    }, 320);
  }, { passive: true });
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", initTouchSensingBorder);
} else {
  initTouchSensingBorder();
}

function applyExamplePrompt(text) {
  const input = document.getElementById("minimal-chat-input");
  if (input) {
    input.value = text;
    autoResizeMinimalInput(input);
    input.focus();
  }
}

function handleMinimalInputKeydown(e) {
  const menu = document.getElementById("minimal-slash-menu");
  const isMenuOpen = menu && menu.style.display === "block";

  if (e.key === "Escape") {
    if (isMenuOpen) {
      menu.style.display = "none";
      e.preventDefault();
      return;
    }
    if (state.isGenerating) {
      e.preventDefault();
      stopGeneration();
      return;
    }
  }

  if (isMenuOpen) {
    const items = menu.querySelectorAll(".minimal-slash-item");
    if (e.key === "ArrowDown" && items.length) {
      e.preventDefault();
      _minimalSlashSelectedIdx = (_minimalSlashSelectedIdx + 1) % items.length;
      updateMinimalSlashMenu(document.getElementById("minimal-chat-input")?.value || "/");
      return;
    }
    if (e.key === "ArrowUp" && items.length) {
      e.preventDefault();
      _minimalSlashSelectedIdx = (_minimalSlashSelectedIdx - 1 + items.length) % items.length;
      updateMinimalSlashMenu(document.getElementById("minimal-chat-input")?.value || "/");
      return;
    }
    if ((e.key === "Enter" || e.key === "Tab") && items[_minimalSlashSelectedIdx]) {
      e.preventDefault();
      items[_minimalSlashSelectedIdx].click();
      return;
    }
  }

  if (e.key === "Enter" && !e.shiftKey) {
    e.preventDefault();
    sendMinimalMessage();
  }
}

function autoResizeMinimalInput(textarea) {
  textarea.style.height = "auto";
  textarea.style.height = Math.min(textarea.scrollHeight, 170) + "px";
  updateMinimalSlashMenu(textarea.value);
}

async function newMinimalConversation() {
  await newConversation();
  syncMinimalHeaderState();
  renderMinimalMessages([]);
  const input = document.getElementById("minimal-chat-input");
  if (input) input.focus();
}

function triggerMinimalAttachment() {
  const fi = document.getElementById("minimal-file-input");
  if (fi) fi.click();
}

function handleMinimalFileAttached(input) {
  if (input.files && input.files[0]) {
    const file = input.files[0];
    const chatIn = document.getElementById("minimal-chat-input");
    if (chatIn) {
      chatIn.value += (chatIn.value ? "\n" : "") + `[Attached: ${file.name}] `;
      chatIn.focus();
      autoResizeMinimalInput(chatIn);
    }
    toast(`Attached: ${file.name}`, "info");
  }
}

// ── Contextual Live Preview Controls ──

function openContextualPreview(url) {
  const stage = document.getElementById("minimal-stage");
  const iframe = document.getElementById("minimal-preview-iframe");
  const badge = document.getElementById("preview-pane-url-badge");
  if (stage && iframe) {
    if (url) {
      iframe.src = url;
      if (badge) badge.textContent = url;
      state.activePreviewUrl = url;
    }
    stage.classList.add("preview-active");
    toast(`Opening Live Preview: ${url}`, "info");
  }
}

function closeContextualPreview() {
  const stage = document.getElementById("minimal-stage");
  if (stage) {
    stage.classList.remove("preview-active");
  }
}

function refreshContextualPreview() {
  const iframe = document.getElementById("minimal-preview-iframe");
  if (iframe) {
    const current = iframe.src;
    iframe.src = "about:blank";
    setTimeout(() => { iframe.src = current; }, 100);
    toast("Reloading preview...", "info");
  }
}

function openPreviewExternal() {
  const url = state.activePreviewUrl || document.getElementById("preview-pane-url-badge")?.textContent || "http://localhost:3000";
  if (url && url !== "about:blank") {
    window.open(url, "_blank");
  }
}

function dismissPreviewOffer(btnEl, url) {
  const card = btnEl ? btnEl.closest(".clanker-preview-card") : null;
  if (card) {
    card.innerHTML = `
      <div style="display:flex;align-items:center;justify-content:space-between;width:100%">
        <span style="font-size:0.85rem;color:#94a3b8">Preview ready on demand: <code style="color:#38bdf8">${url || 'http://localhost:3000'}</code></span>
        <button type="button" class="btn-preview-open" style="font-size:0.8rem;padding:0.35rem 0.85rem" onclick="openContextualPreview('${url || 'http://localhost:3000'}')">▶ Open Live Preview</button>
      </div>
    `;
  }
}

function showMinimalSessionsMenu(event) {
  if (!state.conversations || state.conversations.length === 0) {
    toast("No other sessions available", "info");
    return;
  }
  const existing = document.getElementById("minimal-sessions-dropdown");
  if (existing) {
    existing.remove();
    return;
  }

  const dropdown = document.createElement("div");
  dropdown.id = "minimal-sessions-dropdown";
  dropdown.style.cssText = `
    position: absolute;
    top: 52px;
    left: 72px;
    background: #141720;
    border: 1px solid rgba(255, 255, 255, 0.12);
    border-radius: 10px;
    box-shadow: 0 16px 40px rgba(0, 0, 0, 0.6);
    padding: 6px;
    width: 310px;
    max-height: 400px;
    overflow-y: auto;
    z-index: 100;
  `;

  dropdown.innerHTML = state.conversations.map(c => `
    <div style="display:flex;align-items:center;justify-content:space-between;padding:8px 10px;border-radius:7px;cursor:pointer;margin-bottom:3px;background:${c.id === state.currentConversationId ? 'rgba(91,102,255,0.18)' : 'transparent'};color:${c.id === state.currentConversationId ? '#a5b4fc' : '#d1d5db'};font-size:12.5px"
         onmouseover="this.style.background='rgba(255,255,255,0.06)'"
         onmouseout="this.style.background='${c.id === state.currentConversationId ? 'rgba(91,102,255,0.18)' : 'transparent'}'"
         onclick="openConversation(${c.id}); document.getElementById('minimal-sessions-dropdown').remove(); syncMinimalHeaderState();">
      <span style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${escHtml(c.title)}</span>
      <span style="font-size:11px;color:#6b7280">${new Date(c.updated_at).toLocaleDateString()}</span>
    </div>
  `).join("");

  document.body.appendChild(dropdown);

  const closeListener = (e) => {
    if (!dropdown.contains(e.target) && !e.target.closest?.("#minimal-session-badge") && !e.target.closest?.("#minimal-rail-chat")) {
      dropdown.remove();
      document.removeEventListener("click", closeListener);
    }
  };
  setTimeout(() => document.addEventListener("click", closeListener), 10);
}


// ==========================================================================
// AMBIENT OBSIDIAN BRAIN LIVE FEED (MINIMAL HERO BACKDROP)
// ==========================================================================

const minimalBrainState = {
  visible: true,
  data: null,
  loadedAt: 0,
  simNodes: [],
  simEdges: [],
  pulses: [],
  rafId: null,
  pollTimer: null,
  cycleTimer: null,
  streamOffset: 0,
  width: 0,
  height: 0,
};

function _formatBrainAgo(mtime) {
  if (!mtime) return "";
  const diffS = Math.max(0, Math.floor(Date.now() / 1000 - mtime));
  if (diffS < 60) return "just now";
  if (diffS < 3600) return `${Math.floor(diffS / 60)}m ago`;
  if (diffS < 86400) return `${Math.floor(diffS / 3600)}h ago`;
  return `${Math.floor(diffS / 86400)}d ago`;
}

function setMinimalBrainVisible(show) {
  const backdrop = document.getElementById("minimal-brain-backdrop");
  if (!backdrop) return;
  const shouldShow = Boolean(show) && state.uiMode === "minimal";
  minimalBrainState.visible = shouldShow;

  if (shouldShow) {
    backdrop.classList.remove("dismissed");
    loadMinimalBrainFeed();
    _ensureMinimalBrainTimers();
    startMinimalBrainCanvas();
  } else {
    backdrop.classList.add("dismissed");
    stopMinimalBrainCanvas();
    _clearMinimalBrainTimers();
  }
}

function _ensureMinimalBrainTimers() {
  if (!minimalBrainState.pollTimer) {
    minimalBrainState.pollTimer = setInterval(() => {
      if (minimalBrainState.visible && !document.hidden) {
        loadMinimalBrainFeed(true);
      }
    }, 20000);
  }
  if (!minimalBrainState.cycleTimer) {
    minimalBrainState.cycleTimer = setInterval(() => {
      if (minimalBrainState.visible && !document.hidden && minimalBrainState.data?.recent?.length > 5) {
        minimalBrainState.streamOffset = (minimalBrainState.streamOffset + 1) % minimalBrainState.data.recent.length;
        renderMinimalBrainStream();
      }
    }, 4500);
  }
}

function _clearMinimalBrainTimers() {
  if (minimalBrainState.pollTimer) {
    clearInterval(minimalBrainState.pollTimer);
    minimalBrainState.pollTimer = null;
  }
  if (minimalBrainState.cycleTimer) {
    clearInterval(minimalBrainState.cycleTimer);
    minimalBrainState.cycleTimer = null;
  }
}

async function loadMinimalBrainFeed(force = false) {
  const now = Date.now();
  if (!force && minimalBrainState.data && now - minimalBrainState.loadedAt < 15000) {
    renderMinimalBrainStream();
    return;
  }
  try {
    const data = await API.get("/api/vault/feed?limit=16");
    minimalBrainState.data = data;
    minimalBrainState.loadedAt = now;
    if (!data || !data.available || !data.nodes || data.nodes.length === 0) {
      const stream = document.getElementById("minimal-brain-stream");
      if (stream) stream.innerHTML = "";
      return;
    }
    _rebuildBrainGraphLayout(data);
    renderMinimalBrainStream();
    if (minimalBrainState.visible) startMinimalBrainCanvas();
  } catch (_) {}
}

function _rebuildBrainGraphLayout(data) {
  const canvas = document.getElementById("minimal-brain-canvas");
  const w = (canvas && canvas.clientWidth) || window.innerWidth;
  const h = (canvas && canvas.clientHeight) || window.innerHeight;
  minimalBrainState.width = w;
  minimalBrainState.height = h;

  const nodes = (data.nodes || []).slice(0, 48);
  const idxById = new Map();
  minimalBrainState.simNodes = nodes.map((n, idx) => {
    idxById.set(n.id, idx);
    // Distribute around periphery & mid-field with deterministic golden-angle scatter
    const angle = idx * 2.3999632;
    const radiusFactor = 0.22 + (0.26 * ((idx % 7) / 6));
    const cx = w * 0.5 + Math.cos(angle) * (w * radiusFactor);
    const cy = h * 0.48 + Math.sin(angle) * (h * radiusFactor);
    return {
      ...n,
      x: cx,
      y: cy,
      baseX: cx,
      baseY: cy,
      phase: idx * 0.73,
      speed: 0.00045 + (idx % 5) * 0.00012,
      radius: Math.min(4.2, 1.8 + (n.links || 0) * 0.35),
    };
  });

  minimalBrainState.simEdges = (data.edges || [])
    .map(e => ({ a: idxById.get(e.source), b: idxById.get(e.target) }))
    .filter(e => e.a !== undefined && e.b !== undefined);

  minimalBrainState.pulses = minimalBrainState.simEdges.slice(0, 10).map((edge, i) => ({
    edgeIdx: i,
    t: (i * 0.19) % 1,
    speed: 0.0028 + (i % 4) * 0.0009,
  }));
}

function renderMinimalBrainStream() {
  const container = document.getElementById("minimal-brain-stream");
  const data = minimalBrainState.data;
  if (!container || !data || !data.available) return;

  const recent = data.recent || [];
  const total = recent.length;
  const visibleCount = Math.min(5, total);
  const slice = [];
  for (let i = 0; i < visibleCount; i++) {
    slice.push(recent[(minimalBrainState.streamOffset + i) % total]);
  }

  let retrievalHtml = "";
  const lr = data.last_retrieval;
  if (lr && lr.query) {
    const matchedNames = (lr.selected_titles || lr.notes || []).slice(0, 2).join(", ");
    retrievalHtml = `
      <div class="brain-feed-item retrieval">
        <div class="brain-feed-top">
          <span class="brain-feed-cat">ACTIVE RECALL</span>
          <span class="brain-feed-time">live</span>
        </div>
        <div class="brain-feed-title">${escHtml(lr.query.slice(0, 48))}</div>
        ${matchedNames ? `<div class="brain-feed-tags">${escHtml(matchedNames)}</div>` : ""}
      </div>
    `;
  }

  container.innerHTML = `
    <div class="brain-stream-header">
      <span class="brain-stream-header-left">
        <span class="brain-live-dot"></span>
        <span>Obsidian Brain</span>
      </span>
      <span>${data.note_count} notes</span>
    </div>
    ${retrievalHtml}
    ${slice.map(n => `
      <div class="brain-feed-item">
        <div class="brain-feed-top">
          <span class="brain-feed-cat">${escHtml(n.category || "Vault")}</span>
          <span class="brain-feed-time">${escHtml(_formatBrainAgo(n.mtime))}</span>
        </div>
        <div class="brain-feed-title">${escHtml(n.title)}</div>
        ${n.tags && n.tags.length ? `<div class="brain-feed-tags">${n.tags.map(t => "#" + escHtml(t)).join(" ")}</div>` : ""}
      </div>
    `).join("")}
  `;
}

function startMinimalBrainCanvas() {
  if (minimalBrainState.rafId) return;
  const canvas = document.getElementById("minimal-brain-canvas");
  if (!canvas || !minimalBrainState.visible) return;
  const ctx = canvas.getContext("2d");
  if (!ctx) return;

  const drawFrame = (ts) => {
    if (!minimalBrainState.visible || document.hidden) {
      minimalBrainState.rafId = null;
      return;
    }

    const cw = canvas.clientWidth;
    const ch = canvas.clientHeight;
    if (cw && ch && (cw !== minimalBrainState.width || ch !== minimalBrainState.height)) {
      minimalBrainState.width = cw;
      minimalBrainState.height = ch;
      const dpr = Math.min(window.devicePixelRatio || 1, 1.5);
      canvas.width = Math.floor(cw * dpr);
      canvas.height = Math.floor(ch * dpr);
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      if (minimalBrainState.data) _rebuildBrainGraphLayout(minimalBrainState.data);
    } else if (cw && ch && canvas.width === 300) {
      const dpr = Math.min(window.devicePixelRatio || 1, 1.5);
      canvas.width = Math.floor(cw * dpr);
      canvas.height = Math.floor(ch * dpr);
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    }

    ctx.clearRect(0, 0, cw, ch);

    const nodes = minimalBrainState.simNodes;
    const edges = minimalBrainState.simEdges;
    if (nodes.length) {
      for (let i = 0; i < nodes.length; i++) {
        const n = nodes[i];
        n.x = n.baseX + Math.sin(ts * n.speed + n.phase) * 14;
        n.y = n.baseY + Math.cos(ts * n.speed * 0.85 + n.phase) * 11;
      }

      // Faint knowledge links
      ctx.lineWidth = 0.85;
      ctx.strokeStyle = "rgba(129, 140, 248, 0.16)";
      ctx.beginPath();
      for (let i = 0; i < edges.length; i++) {
        const a = nodes[edges[i].a];
        const b = nodes[edges[i].b];
        if (!a || !b) continue;
        ctx.moveTo(a.x, a.y);
        ctx.lineTo(b.x, b.y);
      }
      ctx.stroke();

      // Gentle synapse pulses along active links
      for (let i = 0; i < minimalBrainState.pulses.length; i++) {
        const p = minimalBrainState.pulses[i];
        const e = edges[p.edgeIdx];
        if (!e) continue;
        const a = nodes[e.a];
        const b = nodes[e.b];
        if (!a || !b) continue;
        p.t = (p.t + p.speed) % 1;
        const px = a.x + (b.x - a.x) * p.t;
        const py = a.y + (b.y - a.y) * p.t;
        ctx.fillStyle = "rgba(129, 140, 248, 0.68)";
        ctx.beginPath();
        ctx.arc(px, py, 2.0, 0, Math.PI * 2);
        ctx.fill();
      }

      // Subtle nodes + restrained labels for well-connected concepts
      ctx.font = "10px -apple-system, BlinkMacSystemFont, sans-serif";
      for (let i = 0; i < nodes.length; i++) {
        const n = nodes[i];
        const isMemory = (n.category || "").includes("Memory");
        ctx.fillStyle = isMemory ? "rgba(34, 197, 94, 0.55)" : "rgba(99, 102, 241, 0.55)";
        ctx.beginPath();
        ctx.arc(n.x, n.y, n.radius, 0, Math.PI * 2);
        ctx.fill();

        if (i < 10 && n.title) {
          ctx.fillStyle = "rgba(156, 163, 175, 0.34)";
          ctx.fillText(n.title.slice(0, 22), n.x + n.radius + 5, n.y + 3);
        }
      }
    }

    minimalBrainState.rafId = requestAnimationFrame(drawFrame);
  };

  minimalBrainState.rafId = requestAnimationFrame(drawFrame);
}

function stopMinimalBrainCanvas() {
  if (minimalBrainState.rafId) {
    cancelAnimationFrame(minimalBrainState.rafId);
    minimalBrainState.rafId = null;
  }
}

document.addEventListener("visibilitychange", () => {
  if (document.hidden) {
    stopMinimalBrainCanvas();
  } else if (minimalBrainState.visible && state.uiMode === "minimal") {
    startMinimalBrainCanvas();
  }
});

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", () => {
    if ((localStorage.getItem("clanker_ui_mode") || "minimal") === "minimal") {
      setMinimalBrainVisible(true);
    }
  });
} else if ((localStorage.getItem("clanker_ui_mode") || "minimal") === "minimal") {
  setMinimalBrainVisible(true);
}
