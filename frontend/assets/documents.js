/**
 * Clanker Document Intelligence — Frontend Controller
 * Handles real document upload, live indexing progress polling, chat attachment chips,
 * drag-and-drop, Document Library search/management, and page-referenced document viewer.
 */
"use strict";

const docState = {
  library: [],
  viewerDocId: null,
  viewerDoc: null,
  viewerShowPdf: false,
  pollingTimers: {},
};

function _formatBytes(bytes) {
  if (!bytes || bytes < 1024) return `${bytes || 0} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

function triggerDocumentUpload() {
  const fi = document.getElementById("minimal-file-input");
  if (fi) {
    fi.value = "";
    fi.click();
  }
}

// Backwards-compatible aliases
function triggerMinimalAttachment() {
  triggerDocumentUpload();
}

function handleMinimalFileAttached(input) {
  handleDocumentFilesSelected(input);
}

async function handleDocumentFilesSelected(input) {
  if (!input || !input.files || !input.files.length) return;
  await uploadDocuments(Array.from(input.files));
  input.value = "";
}

async function uploadDocuments(fileList) {
  if (!fileList || !fileList.length) return;

  // Ensure an active conversation exists so documents remain linked for follow-ups
  if (!state.currentConversationId && typeof newConversation === "function") {
    await newConversation();
  }

  const formData = new FormData();
  fileList.forEach(f => formData.append("files", f));
  if (state.currentConversationId) {
    formData.append("conversation_id", String(state.currentConversationId));
  }

  toast(`Uploading ${fileList.length} document(s)...`, "info");

  try {
    const resp = await fetch("/api/documents/upload", {
      method: "POST",
      body: formData,
    });
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) {
      throw new Error(data.detail || `Upload failed (${resp.status})`);
    }

    const uploaded = data.documents || [];
    const errors = data.errors || [];

    uploaded.forEach(doc => {
      _upsertAttachedDoc(doc);
      if (doc.status === "queued" || doc.status === "processing") {
        _startDocStatusPoll(doc.id);
      } else if (doc.duplicate_reused) {
        toast(`Reused existing index for ${doc.filename}`, "info");
      } else if (doc.status === "indexed") {
        toast(`Indexed ${doc.filename} (${doc.page_count} page(s))`, "success");
      }
    });

    errors.forEach(err => {
      toast(`${err.filename}: ${err.error}`, "error", 5000);
    });

    renderAttachedDocuments();
    refreshDocumentLibraryCount();
  } catch (e) {
    toast(`Document upload error: ${e.message}`, "error", 5000);
  }
}

function _upsertAttachedDoc(doc) {
  if (!state.attachedDocuments) state.attachedDocuments = [];
  const idx = state.attachedDocuments.findIndex(d => d.id === doc.id);
  if (idx >= 0) {
    state.attachedDocuments[idx] = { ...state.attachedDocuments[idx], ...doc };
  } else {
    state.attachedDocuments.push(doc);
  }
}

function _startDocStatusPoll(docId) {
  if (docState.pollingTimers[docId]) return;
  docState.pollingTimers[docId] = setInterval(async () => {
    try {
      const st = await API.get(`/api/documents/${docId}/status`);
      _upsertAttachedDoc(st);
      renderAttachedDocuments();

      if (st.status === "indexed" || st.status === "failed") {
        clearInterval(docState.pollingTimers[docId]);
        delete docState.pollingTimers[docId];
        if (st.status === "indexed") {
          toast(`Ready: ${st.filename} (${st.page_count} page(s)${st.ocr_used ? ", OCR" : ""})`, "success");
        } else {
          toast(`Failed to index ${st.filename}: ${st.error_message || "Error"}`, "error", 5000);
        }
        refreshDocumentLibraryCount();
        if (document.getElementById("modal-doc-library")?.classList.contains("active")) {
          loadDocumentLibrary("modal");
        }
        if (state.currentPage === "documents") {
          loadDocumentLibrary("classic");
        }
      }
    } catch (_) {
      clearInterval(docState.pollingTimers[docId]);
      delete docState.pollingTimers[docId];
    }
  }, 750);
}

function handleDocumentStatusEvent(evData) {
  if (!evData || !evData.document_id) return;
  const target = (state.attachedDocuments || []).find(d => d.id === evData.document_id);
  if (target) {
    Object.assign(target, evData);
    renderAttachedDocuments();
  }
  if (evData.status === "indexed" || evData.status === "failed") {
    refreshDocumentLibraryCount();
  }
}

async function loadConversationDocuments(conversationId) {
  if (!conversationId) {
    state.attachedDocuments = [];
    renderAttachedDocuments();
    return;
  }
  try {
    const docs = await API.get(`/api/documents?conversation_id=${conversationId}`);
    state.attachedDocuments = Array.isArray(docs) ? docs : [];
    renderAttachedDocuments();
    state.attachedDocuments.forEach(d => {
      if (d.status === "queued" || d.status === "processing") {
        _startDocStatusPoll(d.id);
      }
    });
  } catch (_) {
    state.attachedDocuments = [];
    renderAttachedDocuments();
  }
}

async function detachDocumentFromChat(docId) {
  state.attachedDocuments = (state.attachedDocuments || []).filter(d => d.id !== docId);
  renderAttachedDocuments();
  if (state.currentConversationId) {
    try {
      await API.del(`/api/documents/${docId}/link?conversation_id=${state.currentConversationId}`);
    } catch (_) {}
  }
}

async function attachLibraryDocToChat(docId) {
  if (!state.currentConversationId && typeof newConversation === "function") {
    await newConversation();
  }
  try {
    await API.post(`/api/documents/${docId}/link`, { conversation_id: state.currentConversationId });
    const doc = await API.get(`/api/documents/${docId}`);
    _upsertAttachedDoc(doc);
    renderAttachedDocuments();
    closeModal("modal-doc-library");
    toast(`Attached ${doc.filename} to chat`, "success");
  } catch (e) {
    toast(`Failed to attach document: ${e.message}`, "error");
  }
}

function renderAttachedDocuments() {
  const docs = state.attachedDocuments || [];
  const targets = [
    document.getElementById("minimal-attached-docs"),
    document.getElementById("classic-attached-docs"),
  ];

  targets.forEach(container => {
    if (!container) return;
    if (!docs.length) {
      container.style.display = "none";
      container.innerHTML = "";
      return;
    }
    container.style.display = "flex";
    container.innerHTML = docs.map(d => {
      const cls = d.status === "failed" ? "failed" : (d.status === "queued" || d.status === "processing" ? "processing" : "");
      let meta = `${d.page_count || 0}p`;
      if (d.status === "queued" || d.status === "processing") {
        meta = `${d.progress_pct || 0}%`;
      } else if (d.status === "failed") {
        meta = "Error";
      } else if (d.ocr_used) {
        meta += " • OCR";
      }
      return `
        <div class="doc-chip ${cls}" title="${escHtml(d.status_message || d.filename)}">
          <span>📄</span>
          <span class="doc-chip-name" onclick="openDocumentViewer(${d.id}, 1)">${escHtml(d.filename)}</span>
          <span class="doc-chip-meta">${meta}</span>
          <button type="button" class="doc-chip-remove" onclick="detachDocumentFromChat(${d.id})" title="Detach from chat">×</button>
        </div>
      `;
    }).join("");
  });
}

async function refreshDocumentLibraryCount() {
  try {
    const docs = await API.get("/api/documents");
    docState.library = Array.isArray(docs) ? docs : [];
    const pill = document.getElementById("minimal-docs-count");
    if (pill) {
      if (docState.library.length > 0) {
        pill.textContent = String(docState.library.length);
        pill.style.display = "inline-block";
      } else {
        pill.style.display = "none";
      }
    }
  } catch (_) {}
}

async function openDocumentLibraryModal() {
  openModal("modal-doc-library");
  await loadDocumentLibrary("modal");
}

async function loadDocumentLibrary(target = "modal", queryText = "") {
  const containerId = target === "classic" ? "classic-doc-list-container" : "modal-doc-list-container";
  const container = document.getElementById(containerId);
  if (!container) return;

  try {
    const url = queryText ? `/api/documents?q=${encodeURIComponent(queryText)}` : "/api/documents";
    const docs = await API.get(url);
    docState.library = Array.isArray(docs) ? docs : [];
    refreshDocumentLibraryCount();
    _renderDocumentLibraryList(container, docState.library, []);
  } catch (e) {
    container.innerHTML = `<div class="empty-state">Failed to load documents: ${escHtml(e.message)}</div>`;
  }
}

async function searchDocumentLibrary(target = "modal") {
  const inputId = target === "classic" ? "classic-doc-search" : "modal-doc-search";
  const containerId = target === "classic" ? "classic-doc-list-container" : "modal-doc-list-container";
  const q = (document.getElementById(inputId)?.value || "").trim();
  const container = document.getElementById(containerId);
  if (!container) return;

  if (!q) {
    return loadDocumentLibrary(target);
  }

  try {
    const [docs, searchRes] = await Promise.all([
      API.get(`/api/documents?q=${encodeURIComponent(q)}`),
      API.post("/api/documents/search", { query: q, top_k: 8 }).catch(() => ({ results: [] })),
    ]);
    _renderDocumentLibraryList(container, docs || [], searchRes.results || []);
  } catch (e) {
    toast(`Document search failed: ${e.message}`, "error");
  }
}

function _renderDocumentLibraryList(container, docs, chunkMatches) {
  let html = "";

  if (chunkMatches && chunkMatches.length) {
    html += `<div style="margin-bottom:12px"><div style="font-size:12px;color:#38bdf8;font-weight:700;margin-bottom:6px">MATCHING PASSAGES (${chunkMatches.length})</div>`;
    html += chunkMatches.map(m => `
      <div class="doc-lib-card" style="margin-bottom:6px;border-color:rgba(0,240,255,0.28)">
        <div class="doc-lib-info">
          <div class="doc-lib-title-row">
            <strong>${escHtml(m.filename)}</strong>
            <span class="doc-type-badge">${escHtml(m.page_label || `Page ${m.page_number}`)}</span>
            <span style="font-size:11px;color:#64748b">Score: ${m.score}</span>
          </div>
          <div style="font-size:12px;color:#cbd5e1;line-height:1.45">${escHtml((m.content || "").slice(0, 260))}...</div>
        </div>
        <div class="doc-lib-actions">
          <button class="btn btn-primary btn-sm" onclick="openDocumentViewer(${m.document_id}, ${m.page_number})">Open Page ${m.page_number}</button>
        </div>
      </div>
    `).join("");
    html += `</div>`;
  }

  if (!docs || !docs.length) {
    if (!html) {
      container.innerHTML = `<div class="empty-state">NO DOCUMENTS FOUND — UPLOAD PDF, DOCX, TXT, MD, CSV, XLSX, PPTX, OR IMAGES</div>`;
      return;
    }
    container.innerHTML = html;
    return;
  }

  html += docs.map(d => {
    const extLabel = (d.file_ext || "").replace(".", "").toUpperCase() || "FILE";
    const createdStr = d.created_at ? new Date(d.created_at).toLocaleString() : "";
    const statusCls = d.status || "queued";
    const badges = [];
    if (d.page_count) badges.push(`${d.page_count} page(s)`);
    if (d.has_tables) badges.push("Tables");
    if (d.ocr_used) badges.push("OCR");
    if (d.has_images) badges.push("Images");

    return `
      <div class="doc-lib-card">
        <div class="doc-lib-info">
          <div class="doc-lib-title-row">
            <span class="doc-type-badge">${escHtml(extLabel)}</span>
            <strong style="color:#fff;font-size:14px">${escHtml(d.filename)}</strong>
            <span class="doc-status-badge ${statusCls}">${escHtml(statusCls.toUpperCase())}</span>
          </div>
          <div style="font-size:12px;color:#94a3b8">
            ${_formatBytes(d.file_size)} • ${badges.join(" • ") || "Processing"} • Uploaded ${escHtml(createdStr)}
          </div>
          ${d.error_message ? `<div style="font-size:11.5px;color:#fca5a5">${escHtml(d.error_message)}</div>` : ""}
          ${d.visual_limitations ? `<div style="font-size:11.5px;color:#fcd34d">⚠ ${escHtml(d.visual_limitations)}</div>` : ""}
        </div>
        <div class="doc-lib-actions">
          <button class="btn btn-secondary btn-sm" onclick="attachLibraryDocToChat(${d.id})" title="Attach to current chat">💬 Attach</button>
          <button class="btn btn-primary btn-sm" onclick="openDocumentViewer(${d.id}, 1)">👁 View</button>
          <button class="btn btn-secondary btn-sm" onclick="reindexDocumentFromUi(${d.id})">↻ Re-index</button>
          <button class="btn btn-ghost btn-sm" style="color:#f87171" onclick="deleteDocumentFromUi(${d.id}, '${escHtml(d.filename)}')">🗑</button>
        </div>
      </div>
    `;
  }).join("");

  container.innerHTML = html;
}

async function openDocumentViewer(docId, pageNum = 1) {
  docState.viewerDocId = docId;
  openModal("modal-doc-viewer");
  const textPane = document.getElementById("doc-viewer-text-pane");
  const pdfPane = document.getElementById("doc-viewer-pdf-pane");
  const pdfBtn = document.getElementById("doc-viewer-toggle-pdf-btn");
  const warnEl = document.getElementById("doc-viewer-warning");
  const pageIn = document.getElementById("doc-viewer-page-input");

  if (textPane) textPane.innerHTML = `<div class="empty-state">Loading extracted content...</div>`;
  if (pageIn) pageIn.value = String(pageNum || 1);

  try {
    const data = await API.get(`/api/documents/${docId}/pages`);
    const doc = data.document;
    const pages = data.pages || [];
    docState.viewerDoc = doc;

    document.getElementById("doc-viewer-title").textContent = `📄 ${doc.filename}`;
    document.getElementById("doc-viewer-meta").textContent = `${doc.page_count} page(s) • ${doc.chunk_count} indexed chunks`;

    if (doc.visual_limitations && warnEl) {
      warnEl.textContent = `⚠ Visual Note: ${doc.visual_limitations}`;
      warnEl.style.display = "block";
    } else if (warnEl) {
      warnEl.style.display = "none";
    }

    const canPreviewPdf = doc.file_ext === ".pdf" || [".png", ".jpg", ".jpeg", ".webp", ".bmp"].includes(doc.file_ext);
    if (pdfBtn) pdfBtn.style.display = canPreviewPdf ? "inline-flex" : "none";
    if (pdfPane) {
      if (canPreviewPdf) {
        pdfPane.classList.add("active");
        docState.viewerShowPdf = true;
        document.getElementById("doc-viewer-pdf-iframe").src = `/api/documents/${docId}/file#page=${pageNum || 1}`;
      } else {
        pdfPane.classList.remove("active");
        docState.viewerShowPdf = false;
        document.getElementById("doc-viewer-pdf-iframe").src = "about:blank";
      }
    }

    if (!pages.length) {
      textPane.innerHTML = `<div class="empty-state">${escHtml(doc.error_message || "No extracted pages available yet.")}</div>`;
      return;
    }

    textPane.innerHTML = pages.map(p => `
      <div class="doc-page-block ${p.page_number === Number(pageNum) ? "highlighted" : ""}" id="doc-viewer-page-${p.page_number}">
        <div style="display:flex;justify-content:space-between;align-items:center;border-bottom:1px solid rgba(255,255,255,0.08);padding-bottom:6px">
          <strong style="color:#38bdf8">${escHtml(p.page_label || `Page ${p.page_number}`)}</strong>
          <span style="font-size:11px;color:#94a3b8">${p.ocr_applied ? "OCR Extracted • " : ""}${p.image_count ? `${p.image_count} image(s)` : ""}</span>
        </div>
        ${p.visual_notes ? `<div style="font-size:11.5px;color:#fcd34d;margin-top:6px">${escHtml(p.visual_notes)}</div>` : ""}
        <pre>${escHtml(p.text_content || "(Empty page)")}</pre>
      </div>
    `).join("");

    setTimeout(() => jumpDocumentViewerPage(pageNum), 60);
  } catch (e) {
    if (textPane) textPane.innerHTML = `<div class="empty-state">Error loading document: ${escHtml(e.message)}</div>`;
  }
}

function jumpDocumentViewerPage(explicitPage) {
  const pageNum = Number(explicitPage || document.getElementById("doc-viewer-page-input")?.value || 1);
  document.querySelectorAll(".doc-page-block.highlighted").forEach(el => el.classList.remove("highlighted"));
  const target = document.getElementById(`doc-viewer-page-${pageNum}`);
  if (target) {
    target.classList.add("highlighted");
    target.scrollIntoView({ behavior: "smooth", block: "start" });
  }
  if (docState.viewerDoc && docState.viewerDoc.file_ext === ".pdf" && docState.viewerShowPdf) {
    const iframe = document.getElementById("doc-viewer-pdf-iframe");
    if (iframe) iframe.src = `/api/documents/${docState.viewerDoc.id}/file#page=${pageNum}`;
  }
}

function toggleDocumentPdfPane() {
  const pane = document.getElementById("doc-viewer-pdf-pane");
  if (!pane) return;
  docState.viewerShowPdf = !docState.viewerShowPdf;
  pane.classList.toggle("active", docState.viewerShowPdf);
}

function closeDocumentViewer() {
  closeModal("modal-doc-viewer");
  const iframe = document.getElementById("doc-viewer-pdf-iframe");
  if (iframe) iframe.src = "about:blank";
}

async function reindexActiveViewerDoc() {
  if (!docState.viewerDocId) return;
  await reindexDocumentFromUi(docState.viewerDocId);
  await openDocumentViewer(docState.viewerDocId, 1);
}

async function reindexDocumentFromUi(docId) {
  toast("Re-indexing document...", "info");
  try {
    const updated = await API.post(`/api/documents/${docId}/reindex?sync=true`, {});
    _upsertAttachedDoc(updated);
    renderAttachedDocuments();
    toast(`Re-indexed ${updated.filename}`, "success");
    if (document.getElementById("modal-doc-library")?.classList.contains("active")) {
      loadDocumentLibrary("modal");
    }
    if (state.currentPage === "documents") {
      loadDocumentLibrary("classic");
    }
  } catch (e) {
    toast(`Re-index failed: ${e.message}`, "error");
  }
}

async function deleteDocumentFromUi(docId, filename) {
  if (!confirm(`Delete "${filename}" and remove all its extracted text & vector indexes?`)) return;
  try {
    await API.del(`/api/documents/${docId}`);
    state.attachedDocuments = (state.attachedDocuments || []).filter(d => d.id !== docId);
    renderAttachedDocuments();
    refreshDocumentLibraryCount();
    toast(`Deleted ${filename}`, "success");
    if (document.getElementById("modal-doc-library")?.classList.contains("active")) {
      loadDocumentLibrary("modal");
    }
    if (state.currentPage === "documents") {
      loadDocumentLibrary("classic");
    }
  } catch (e) {
    toast(`Delete failed: ${e.message}`, "error");
  }
}

function _initDocumentDragAndDrop() {
  const box = document.getElementById("minimal-input-box");
  if (box && !box.dataset.docDropBound) {
    box.dataset.docDropBound = "1";
    box.addEventListener("dragover", (e) => {
      e.preventDefault();
      box.classList.add("drag-over");
    });
    box.addEventListener("dragleave", () => box.classList.remove("drag-over"));
    box.addEventListener("drop", (e) => {
      e.preventDefault();
      box.classList.remove("drag-over");
      if (e.dataTransfer?.files?.length) {
        uploadDocuments(Array.from(e.dataTransfer.files));
      }
    });
  }
  refreshDocumentLibraryCount();
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", _initDocumentDragAndDrop);
} else {
  _initDocumentDragAndDrop();
}
