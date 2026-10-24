/**
 * AutoClank — Local Visual DAG Orchestration & Automation Engine (n8n-inspired).
 * Manages:
 * - Two-view architecture: Dashboard Landing & Visual Studio Canvas
 * - Real-time DAG workflow editor with pan/zoom, SVG wiring, auto-layout
 * - 25+ real executable nodes (Triggers, Logic, Data Transforms, APIs, System, Local AI)
 * - Human Approval Gate with pause, approve/resume, and reject
 * - AI Natural Language Workflow Builder (Ollama integration)
 * - Templates Gallery with 1-click installation
 * - Real execution telemetry, runs history, and node output inspector
 * - Mobile responsive touch pan and drawer interactions
 */

const automationState = {
  currentView: 'dashboard', // 'dashboard' | 'studio'
  workflows: [],
  currentWorkflow: null,
  selectedNodeId: null,
  isDirty: false,
  activeRun: null,
  activeRunPollTimer: null,
  zoom: 1.0,
  panX: 40,
  panY: 40,
  isPanning: false,
  panStart: { x: 0, y: 0 },
  draggingNode: null,
  dragOffset: { x: 0, y: 0 },
  connectingPort: null, // { nodeId, portType, portName, x, y }
  inspectorTab: 'config',
  recentRuns: [],
  templates: [],
};

// ─── Initialization ─────────────────────────────────────────────────────────

async function initAutomation() {
  await loadAutomationWorkflows();
  await loadDashboardRecentRuns();
  setupCanvasEvents();
}

async function loadAutomationWorkflows() {
  try {
    const res = await fetch('/api/workflows');
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();
    automationState.workflows = data || [];
    renderWorkflowSelector();
    renderDashboardView();

    if (automationState.workflows.length > 0 && !automationState.currentWorkflow) {
      automationState.currentWorkflow = automationState.workflows[0];
    }
  } catch (err) {
    console.error("Failed to load workflows:", err);
    showToast("Failed to load automation workflows", "error");
  }
}

// ─── View Switcher (Dashboard vs Studio Canvas) ─────────────────────────────

function switchToDashboardView() {
  automationState.currentView = 'dashboard';
  const dashView = document.getElementById('automation-dashboard-view');
  const studioView = document.getElementById('automation-studio-view');
  const tabDash = document.getElementById('tab-auto-dash');
  const tabStudio = document.getElementById('tab-auto-studio');

  if (dashView) dashView.style.display = 'flex';
  if (studioView) studioView.style.display = 'none';
  if (tabDash) tabDash.classList.add('active');
  if (tabStudio) tabStudio.classList.remove('active');

  renderDashboardView();
  loadDashboardRecentRuns();
}

function switchToStudioView(workflowId) {
  automationState.currentView = 'studio';
  const dashView = document.getElementById('automation-dashboard-view');
  const studioView = document.getElementById('automation-studio-view');
  const tabDash = document.getElementById('tab-auto-dash');
  const tabStudio = document.getElementById('tab-auto-studio');

  if (dashView) dashView.style.display = 'none';
  if (studioView) studioView.style.display = 'flex';
  if (tabDash) tabDash.classList.remove('active');
  if (tabStudio) tabStudio.classList.add('active');

  if (workflowId) {
    selectWorkflow(workflowId);
  } else if (!automationState.currentWorkflow && automationState.workflows.length > 0) {
    selectWorkflow(automationState.workflows[0].id);
  } else {
    renderWorkflowCanvas();
  }
}

// ─── Dashboard Rendering & Telemetry ────────────────────────────────────────

function renderDashboardView() {
  const grid = document.getElementById('dashboard-workflows-grid');
  const wfs = automationState.workflows || [];

  // Update Telemetry Metrics
  const totalWfs = wfs.length;
  const activeWfs = wfs.filter(w => w.is_active).length;
  const totalRuns = automationState.recentRuns.length;
  const succeededRuns = automationState.recentRuns.filter(r => r.status === 'SUCCEEDED').length;
  const successRate = totalRuns > 0 ? Math.round((succeededRuns / totalRuns) * 100) : 100;

  const statTotal = document.getElementById('stat-total-workflows');
  const statActive = document.getElementById('stat-active-workflows');
  const statRuns = document.getElementById('stat-total-runs');
  const statRate = document.getElementById('stat-success-rate');

  if (statTotal) statTotal.textContent = totalWfs;
  if (statActive) statActive.textContent = activeWfs;
  if (statRuns) statRuns.textContent = totalRuns;
  if (statRate) statRate.textContent = `${successRate}%`;

  if (!grid) return;

  if (wfs.length === 0) {
    grid.innerHTML = `
      <div style="grid-column: 1 / -1; padding: 48px; text-align: center; background: rgba(4,15,32,0.85); border: 1px dashed var(--border); position: relative">
        <div style="font-size: 32px; margin-bottom: 8px; filter: drop-shadow(0 0 8px var(--cyan))">⚡</div>
        <div style="font-family: var(--font-hud); font-size: 14px; font-weight: 700; color: var(--cyan); letter-spacing: 2px">NO AUTOCLANK DIRECTIVES CONFIGURED</div>
        <div style="font-family: var(--font-mono); font-size: 11px; color: var(--text-muted); margin-top: 8px; max-width: 480px; margin-left: auto; margin-right: auto; line-height: 1.5">
          INITIALIZE YOUR FIRST LOCAL DAG DIRECTIVE USING PRE-VALIDATED TEMPLATES, NATURAL LANGUAGE AI COMPILER, OR CUSTOM CANVAS CONSTRUCTION.
        </div>
        <div style="display: flex; gap: 12px; justify-content: center; margin-top: 20px">
          <button class="btn btn-primary" onclick="openTemplatesGalleryModal()">📦 BROWSE TEMPLATES</button>
          <button class="btn btn-secondary active-cyan" onclick="openAIWorkflowModal()">✨ DESCRIBE WITH AI</button>
        </div>
      </div>
    `;
    return;
  }

  grid.innerHTML = wfs.map(wf => {
    const nodeCount = wf.nodes ? wf.nodes.length : 0;
    const tags = wf.tags || [];
    const isActive = wf.is_active;

    return `
      <div class="automation-card ${isActive ? 'active-wf' : ''}">
        <div class="auto-card-top">
          <div>
            <div class="auto-card-title" onclick="switchToStudioView('${wf.id}')">${escapeHtml(wf.name)}</div>
            <div class="auto-card-desc">${escapeHtml(wf.description || 'No description provided.')}</div>
          </div>
          <label class="switch-toggle" title="Toggle Live Schedule / Webhook Listener">
            <input type="checkbox" ${isActive ? 'checked' : ''} onchange="toggleWorkflowActiveState('${wf.id}', this.checked)" />
            <span class="switch-slider"></span>
          </label>
        </div>

        <div class="auto-card-tags">
          <span class="auto-tag">${nodeCount} BLOCKS</span>
          ${tags.map(t => `<span class="auto-tag">#${escapeHtml(t)}</span>`).join('')}
          ${isActive ? `<span class="auto-tag" style="background:rgba(0,230,118,0.15);color:var(--green);border-color:var(--green)">● LISTENING</span>` : ''}
        </div>

        <div class="auto-card-meta">
          <span>${wf.updated_at ? new Date(wf.updated_at).toLocaleDateString() : 'Draft'}</span>
          <div class="auto-card-actions">
            <button class="icon-btn" onclick="runWorkflowFromDashboard('${wf.id}')" title="Run Workflow Now" style="color:var(--cyan)">▶</button>
            <button class="icon-btn" onclick="switchToStudioView('${wf.id}')" title="Edit on Canvas">✏️</button>
            <button class="icon-btn" onclick="duplicateWorkflowFromDashboard('${wf.id}')" title="Duplicate">📋</button>
            <button class="icon-btn" onclick="exportWorkflowById('${wf.id}')" title="Export JSON">⇪</button>
            <button class="icon-btn" onclick="deleteWorkflowFromDashboard('${wf.id}')" title="Delete" style="color:var(--red)">🗑</button>
          </div>
        </div>
      </div>
    `;
  }).join('');
}

async function loadDashboardRecentRuns() {
  try {
    const res = await fetch('/api/workflows/runs/recent/all?limit=25');
    if (!res.ok) return;
    const runs = await res.json();
    automationState.recentRuns = runs || [];

    const tbody = document.getElementById('dashboard-recent-runs-tbody');
    if (!tbody) return;

    if (runs.length === 0) {
      tbody.innerHTML = `<tr><td colspan="7" style="text-align:center;color:var(--text-muted);padding:20px">No executions recorded yet. Run a workflow to view live telemetry.</td></tr>`;
      return;
    }

    tbody.innerHTML = runs.map(r => {
      const started = r.started_at ? new Date(r.started_at).toLocaleTimeString() : '-';
      const duration = r.finished_at && r.started_at
        ? `${Math.max(1, Math.round((new Date(r.finished_at) - new Date(r.started_at)) / 1000))}s`
        : (r.status === 'RUNNING' || r.status === 'WAITING_APPROVAL' ? 'Active' : '-');

      const wf = automationState.workflows.find(w => w.id === r.workflow_id);
      const wfName = wf ? wf.name : (r.workflow_id ? r.workflow_id.substring(0, 10) + '...' : 'Workflow');

      return `
        <tr>
          <td style="color:var(--cyan)">${r.id.substring(0, 8)}...</td>
          <td><strong>${escapeHtml(wfName)}</strong></td>
          <td><span style="text-transform:uppercase;color:var(--text-muted)">${r.trigger_type || 'manual'}</span></td>
          <td><span class="status-badge-pill ${r.status}">${r.status}</span></td>
          <td>${started}</td>
          <td>${duration}</td>
          <td>
            <button class="btn btn-ghost" onclick="inspectExecutionRun('${r.workflow_id}', '${r.id}')" style="font-size:10px;padding:2px 6px">
              INSPECT 👁️
            </button>
          </td>
        </tr>
      `;
    }).join('');
  } catch (err) {
    console.error("Failed to load recent runs:", err);
  }
}

function filterDashboardWorkflows(query) {
  const q = (query || '').toLowerCase().trim();
  document.querySelectorAll('.automation-card').forEach(card => {
    const text = card.textContent.toLowerCase();
    card.style.display = text.includes(q) ? 'flex' : 'none';
  });
}

async function toggleWorkflowActiveState(workflowId, isActive) {
  try {
    const res = await fetch(`/api/workflows/${workflowId}/activate`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ is_active: isActive }),
    });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const wf = automationState.workflows.find(w => w.id === workflowId);
    if (wf) wf.is_active = isActive;
    renderDashboardView();
    showToast(isActive ? "Workflow schedule & listeners activated" : "Workflow deactivated", "info");
  } catch (err) {
    console.error("Activation toggle failed:", err);
    showToast("Failed to toggle activation", "error");
  }
}

async function runWorkflowFromDashboard(workflowId) {
  try {
    showToast("Launching workflow execution...", "info");
    const res = await fetch(`/api/workflows/${workflowId}/run`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ trigger_type: 'manual' }),
    });
    const data = await res.json();
    if (data.status === 'SUCCEEDED') {
      showToast("Workflow completed successfully!", "success");
    } else if (data.status === 'WAITING_APPROVAL') {
      showToast("Workflow execution paused for human approval", "warning");
      switchToStudioView(workflowId);
    } else {
      showToast(`Execution finished: ${data.status} ${data.error ? '(' + data.error + ')' : ''}`, "error");
    }
    loadDashboardRecentRuns();
  } catch (err) {
    console.error("Run error:", err);
    showToast(`Execution failed: ${err.message}`, "error");
  }
}

async function duplicateWorkflowFromDashboard(workflowId) {
  try {
    const res = await fetch(`/api/workflows/${workflowId}/duplicate`, { method: 'POST' });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const dup = await res.json();
    automationState.workflows.unshift(dup);
    renderDashboardView();
    renderWorkflowSelector();
    showToast(`Duplicated: ${dup.name}`, "success");
  } catch (err) {
    console.error("Duplication failed:", err);
    showToast("Failed to duplicate workflow", "error");
  }
}

async function deleteWorkflowFromDashboard(workflowId) {
  const wf = automationState.workflows.find(w => w.id === workflowId);
  const name = wf ? wf.name : 'this workflow';
  if (!confirm(`Are you sure you want to delete "${name}"? This cannot be undone.`)) return;

  try {
    const res = await fetch(`/api/workflows/${workflowId}`, { method: 'DELETE' });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    automationState.workflows = automationState.workflows.filter(w => w.id !== workflowId);
    if (automationState.currentWorkflow && automationState.currentWorkflow.id === workflowId) {
      automationState.currentWorkflow = automationState.workflows[0] || null;
    }
    renderDashboardView();
    renderWorkflowSelector();
    showToast("Workflow deleted", "info");
  } catch (err) {
    console.error("Delete failed:", err);
    showToast("Failed to delete workflow", "error");
  }
}

function inspectExecutionRun(workflowId, runId) {
  switchToStudioView(workflowId);
  setTimeout(() => {
    switchInspectorTab('debug');
    fetch(`/api/workflows/runs/${runId}`)
      .then(r => r.json())
      .then(runData => {
        automationState.activeRun = runData;
        renderWorkflowCanvas();
        renderInspector();
      });
  }, 200);
}

// ─── Studio Canvas & Selector Controls ─────────────────────────────────────

function renderWorkflowSelector() {
  const select = document.getElementById('automation-workflow-select');
  if (!select) return;

  if (automationState.workflows.length === 0) {
    select.innerHTML = '<option value="">(No Workflows Found)</option>';
    return;
  }

  select.innerHTML = automationState.workflows.map(wf => `
    <option value="${wf.id}" ${automationState.currentWorkflow && automationState.currentWorkflow.id === wf.id ? 'selected' : ''}>
      ${escapeHtml(wf.name)}
    </option>
  `).join('');
}

async function onWorkflowSelected(workflowId) {
  if (!workflowId) return;
  if (automationState.isDirty) {
    if (!confirm("You have unsaved changes in the current workflow. Discard and switch?")) {
      renderWorkflowSelector();
      return;
    }
  }
  await selectWorkflow(workflowId);
}

async function selectWorkflow(workflowId) {
  try {
    const res = await fetch(`/api/workflows/${workflowId}`);
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const wf = await res.json();
    automationState.currentWorkflow = wf;
    automationState.selectedNodeId = null;
    automationState.activeRun = null;
    setDirty(false);
    renderWorkflowSelector();
    renderWorkflowCanvas();
    renderInspector();
    loadWorkflowRunsHistory();
    updateWorkflowRunStatus('READY', 'var(--cyan)');

    // Sync active toggle in studio
    const toggle = document.getElementById('studio-workflow-active-toggle');
    const label = document.getElementById('studio-active-label');
    if (toggle) toggle.checked = bool(wf.is_active);
    if (label) {
      label.textContent = wf.is_active ? 'ACTIVE' : 'INACTIVE';
      label.style.color = wf.is_active ? 'var(--green)' : 'var(--text-muted)';
    }

    // Hide approval banner
    hideApprovalBanner();
  } catch (err) {
    console.error("Failed to fetch workflow details:", err);
    showToast("Failed to fetch workflow", "error");
  }
}

function bool(val) {
  return Boolean(val);
}

function setDirty(isDirty) {
  automationState.isDirty = isDirty;
  const badge = document.getElementById('workflow-unsaved-badge');
  if (badge) {
    badge.style.display = isDirty ? 'inline-block' : 'none';
  }
}

async function toggleActiveWorkflowActivation(isChecked) {
  const wf = automationState.currentWorkflow;
  if (!wf) return;
  await toggleWorkflowActiveState(wf.id, isChecked);
  wf.is_active = isChecked;
  const label = document.getElementById('studio-active-label');
  if (label) {
    label.textContent = isChecked ? 'ACTIVE' : 'INACTIVE';
    label.style.color = isChecked ? 'var(--green)' : 'var(--text-muted)';
  }
}

// ─── Visual Canvas Rendering & SVG Wire Routing ─────────────────────────────

function renderWorkflowCanvas() {
  const nodesLayer = document.getElementById('automation-nodes-layer');
  const svgLayer = document.getElementById('automation-svg-connections');
  const emptyHint = document.getElementById('canvas-empty-hint');
  const panWrap = document.getElementById('automation-canvas-pan-wrap');

  if (!nodesLayer || !svgLayer) return;

  const wf = automationState.currentWorkflow;
  if (!wf || !wf.nodes || wf.nodes.length === 0) {
    nodesLayer.innerHTML = '';
    svgLayer.innerHTML = `
      <defs>
        <marker id="arrowhead" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
          <path d="M 0 1 L 10 5 L 0 9 z" fill="var(--cyan)" />
        </marker>
        <marker id="arrowhead-true" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
          <path d="M 0 1 L 10 5 L 0 9 z" fill="var(--green)" />
        </marker>
        <marker id="arrowhead-false" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
          <path d="M 0 1 L 10 5 L 0 9 z" fill="var(--red)" />
        </marker>
      </defs>
    `;
    if (emptyHint) emptyHint.style.display = 'block';
    return;
  }

  if (emptyHint) emptyHint.style.display = 'none';

  // Apply Pan & Zoom
  if (panWrap) {
    panWrap.style.transform = `translate(${automationState.panX}px, ${automationState.panY}px) scale(${automationState.zoom})`;
  }

  // 1. Render Nodes
  nodesLayer.innerHTML = wf.nodes.map(n => renderNodeHtml(n)).join('');

  // 2. Render SVG Wires
  renderSvgConnections();
}

function renderNodeHtml(node) {
  const isSelected = automationState.selectedNodeId === node.id;
  const runState = automationState.activeRun?.node_states?.[node.id];
  let statusClass = '';
  let statusText = 'PENDING';

  if (runState) {
    statusClass = `node-${runState.status.toLowerCase()}`;
    statusText = runState.status;
  }

  const icon = getNodeIcon(node.type);
  const snippet = getNodeSnippet(node);
  const isCondition = node.type === 'condition';
  const isSwitch = node.type === 'switch';
  const hasInput = node.type !== 'manual_trigger';

  return `
    <div class="wf-node ${isSelected ? 'selected' : ''} ${statusClass}"
         id="wf-node-${node.id}"
         style="left:${node.x || 100}px; top:${node.y || 100}px;"
         onclick="selectNode('${node.id}', event)">

      <!-- Node Header -->
      <div class="wf-node-header">
        <div class="wf-node-title-wrap">
          <span class="wf-node-icon">${icon}</span>
          <span class="wf-node-label" title="${escapeHtml(node.label || node.type)}">${escapeHtml(node.label || node.type)}</span>
        </div>
        <div style="display:flex;gap:4px;align-items:center">
          <span class="wf-node-badge">${node.type.substring(0, 10)}</span>
          <button class="icon-btn" onclick="deleteNode('${node.id}', event)" title="Delete block" style="padding:1px 3px;font-size:10px;color:var(--red)">×</button>
        </div>
      </div>

      <!-- Node Body / Summary -->
      <div class="wf-node-body">
        <div class="wf-node-snippet" title="${escapeHtml(snippet)}">${escapeHtml(snippet)}</div>
      </div>

      <!-- Node Status Bar -->
      <div class="wf-node-status-bar">
        <span>STATUS: <strong style="color:var(--text-bright)">${statusText}</strong></span>
        ${runState && runState.duration_ms ? `<span>${runState.duration_ms}ms</span>` : ''}
      </div>

      <!-- Input Port -->
      ${hasInput ? `
        <div class="wf-port wf-port-in"
             id="port-in-${node.id}"
             data-node-id="${node.id}"
             data-port-type="in"
             data-port-name="in"
             title="Input Port"
             onmouseup="onPortMouseUp(event, '${node.id}', 'in', 'in')">
        </div>
      ` : ''}

      <!-- Output Port(s) -->
      ${isCondition ? `
        <div class="wf-port wf-port-out-true"
             id="port-out-${node.id}-true"
             data-node-id="${node.id}"
             data-port-type="out"
             data-port-name="true"
             title="Branch TRUE"
             onmousedown="onPortMouseDown(event, '${node.id}', 'out', 'true')">
        </div>
        <span class="wf-port-label wf-port-label-true">TRUE</span>

        <div class="wf-port wf-port-out-false"
             id="port-out-${node.id}-false"
             data-node-id="${node.id}"
             data-port-type="out"
             data-port-name="false"
             title="Branch FALSE"
             onmousedown="onPortMouseDown(event, '${node.id}', 'out', 'false')">
        </div>
        <span class="wf-port-label wf-port-label-false">FALSE</span>
      ` : isSwitch ? `
        <div class="wf-port wf-port-out-true"
             id="port-out-${node.id}-case_1"
             data-node-id="${node.id}"
             data-port-type="out"
             data-port-name="case_1"
             title="Branch Case 1"
             onmousedown="onPortMouseDown(event, '${node.id}', 'out', 'case_1')">
        </div>
        <span class="wf-port-label wf-port-label-true">CASE 1</span>

        <div class="wf-port wf-port-out-false"
             id="port-out-${node.id}-default"
             data-node-id="${node.id}"
             data-port-type="out"
             data-port-name="default"
             title="Branch Default"
             onmousedown="onPortMouseDown(event, '${node.id}', 'out', 'default')">
        </div>
        <span class="wf-port-label wf-port-label-false">DEFAULT</span>
      ` : `
        <div class="wf-port wf-port-out"
             id="port-out-${node.id}"
             data-node-id="${node.id}"
             data-port-type="out"
             data-port-name="out"
             title="Output Port"
             onmousedown="onPortMouseDown(event, '${node.id}', 'out', 'out')">
        </div>
      `}
    </div>
  `;
}

function renderSvgConnections() {
  const svg = document.getElementById('automation-svg-connections');
  if (!svg) return;

  const wf = automationState.currentWorkflow;
  if (!wf) return;

  const edges = wf.edges || [];
  let svgContent = `
    <defs>
      <marker id="arrowhead" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
        <path d="M 0 1 L 10 5 L 0 9 z" fill="var(--cyan)" />
      </marker>
      <marker id="arrowhead-true" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
        <path d="M 0 1 L 10 5 L 0 9 z" fill="var(--green)" />
      </marker>
      <marker id="arrowhead-false" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
        <path d="M 0 1 L 10 5 L 0 9 z" fill="var(--red)" />
      </marker>
    </defs>
  `;

  edges.forEach((edge, idx) => {
    const srcNode = wf.nodes.find(n => n.id === (edge.source_node || edge.source));
    const tgtNode = wf.nodes.find(n => n.id === (edge.target_node || edge.target));

    if (!srcNode || !tgtNode) return;

    const srcPort = edge.source_port || edge.from_port || 'out';
    const isSrcCondition = srcNode.type === 'condition' || srcNode.type === 'switch';

    const x1 = (srcNode.x || 100) + 230;
    let y1 = (srcNode.y || 100) + 40;
    if (isSrcCondition) {
      y1 = (srcNode.y || 100) + (srcPort === 'true' || srcPort === 'case_1' ? 38 : 64);
    }

    const x2 = tgtNode.x || 100;
    const y2 = (tgtNode.y || 100) + 40;

    const dx = Math.max(Math.abs(x2 - x1) * 0.5, 40);
    const d = `M ${x1} ${y1} C ${x1 + dx} ${y1}, ${x2 - dx} ${y2}, ${x2} ${y2}`;

    let wireClass = 'workflow-wire';
    let marker = 'url(#arrowhead)';
    if (srcPort === 'true' || srcPort === 'case_1') {
      wireClass += ' wire-true';
      marker = 'url(#arrowhead-true)';
    } else if (srcPort === 'false' || srcPort === 'default') {
      wireClass += ' wire-false';
      marker = 'url(#arrowhead-false)';
    }

    svgContent += `
      <path class="${wireClass}" d="${d}" marker-end="${marker}" onclick="deleteEdge(${idx}, event)" />
    `;
  });

  // Render live connecting line while dragging port
  if (automationState.connectingPort) {
    const p = automationState.connectingPort;
    const dx = Math.max(Math.abs(p.currentX - p.x) * 0.5, 40);
    const d = `M ${p.x} ${p.y} C ${p.x + dx} ${p.y}, ${p.currentX - dx} ${p.currentY}, ${p.currentX} ${p.currentY}`;
    svgContent += `
      <path class="workflow-wire-preview" d="${d}" marker-end="url(#arrowhead)" />
    `;
  }

  svg.innerHTML = svgContent;
}

// ─── Node Helpers & Snippets ────────────────────────────────────────────────

function getNodeIcon(type) {
  const icons = {
    manual_trigger: '⚡',
    schedule_trigger: '⏱️',
    webhook_trigger: '🌐',
    file_watch_trigger: '📁',
    condition: '🔀',
    switch: '🎛️',
    merge: '🔗',
    loop: '🔁',
    delay: '⏳',
    human_approval: '🛡️',
    stop_and_error: '🛑',
    data_input: '📝',
    set_variables: '🔧',
    text_transform: '🔄',
    filter_items: '🔍',
    aggregate: '📊',
    crypto_hash: '🔒',
    http_request: '🌐',
    webhook_response: '↩️',
    rss_feed_read: '📰',
    discord_webhook: '💬',
    slack_webhook: '📱',
    github_action: '🐙',
    email_smtp: '✉️',
    file_op: '📁',
    list_directory: '📂',
    run_command: '💻',
    local_ai_prompt: '🧠',
    local_ai_summarize: '📑',
    local_ai_classify: '🏷️',
    local_ai_extract_json: '📋',
    date_time: '📅',
    output_preview: '👁️',
  };
  return icons[type] || '⚡';
}

function getNodeSnippet(node) {
  const cfg = node.config || {};
  switch (node.type) {
    case 'manual_trigger':
      return 'Triggers on manual Run click';
    case 'schedule_trigger':
      return cfg.mode === 'cron' ? `Cron: ${cfg.cron_expression || '0 9 * * *'}` : `Every ${cfg.value || 1} ${cfg.unit || 'hours'}`;
    case 'webhook_trigger':
      return `Listen on /api/workflows/webhook/${automationState.currentWorkflow?.id?.substring(0, 8)}...`;
    case 'condition':
      return `If ${cfg.field || 'text'} ${cfg.operator || 'equals'} "${cfg.value || ''}"`;
    case 'switch':
      return `Route on field ${cfg.field || 'status'}`;
    case 'local_ai_prompt':
      return `${cfg.model || 'Ollama'}: "${(cfg.prompt || '').substring(0, 24)}..."`;
    case 'local_ai_summarize':
      return `Summarize (${cfg.length || 'concise'}) with local model`;
    case 'local_ai_classify':
      return `Classify into: ${(cfg.labels || []).join(', ')}`;
    case 'http_request':
      return `${cfg.method || 'GET'} ${cfg.url || 'https://...'}`;
    case 'file_op':
      return `${cfg.action || 'read'}: ${cfg.file_path || 'file.txt'}`;
    case 'run_command':
      return `Command: ${cfg.command || 'dir'}`;
    case 'rss_feed_read':
      return `RSS: ${(cfg.feed_url || '').substring(0, 30)}...`;
    case 'human_approval':
      return `Approval Gate: ${(cfg.prompt || '').substring(0, 25)}...`;
    default:
      return node.label || node.type;
  }
}

// ─── Port Drag & Wiring Events ──────────────────────────────────────────────

function onPortMouseDown(e, nodeId, portType, portName) {
  e.stopPropagation();
  const panWrap = document.getElementById('automation-canvas-pan-wrap');
  const rect = panWrap.getBoundingClientRect();
  const x1 = (e.clientX - rect.left) / automationState.zoom;
  const y1 = (e.clientY - rect.top) / automationState.zoom;

  automationState.connectingPort = {
    nodeId,
    portType,
    portName,
    x: x1,
    y: y1,
    currentX: x1,
    currentY: y1,
  };
}

function onPortMouseUp(e, targetNodeId, targetPortType, targetPortName) {
  e.stopPropagation();
  const conn = automationState.connectingPort;
  if (!conn) return;

  const sourceNodeId = conn.nodeId;
  const sourcePort = conn.portName;

  if (sourceNodeId === targetNodeId) {
    showToast("Cannot connect a node to itself", "warning");
    automationState.connectingPort = null;
    renderSvgConnections();
    return;
  }

  const wf = automationState.currentWorkflow;
  if (!wf) return;

  const existing = wf.edges.find(edge =>
    (edge.source_node === sourceNodeId || edge.source === sourceNodeId) &&
    (edge.target_node === targetNodeId || edge.target === targetNodeId) &&
    (edge.source_port || 'out') === sourcePort
  );

  if (existing) {
    showToast("Connection already exists", "info");
    automationState.connectingPort = null;
    renderSvgConnections();
    return;
  }

  wf.edges.push({
    id: `edge_${Date.now()}_${Math.random().toString(36).substring(2, 6)}`,
    source_node: sourceNodeId,
    source_port: sourcePort,
    target_node: targetNodeId,
    target_port: targetPortName,
  });

  setDirty(true);
  automationState.connectingPort = null;
  renderSvgConnections();
  showToast("Blocks connected", "success");
}

function deleteEdge(edgeIndex, e) {
  if (e) e.stopPropagation();
  const wf = automationState.currentWorkflow;
  if (!wf || !wf.edges || !wf.edges[edgeIndex]) return;

  if (confirm("Disconnect these blocks?")) {
    wf.edges.splice(edgeIndex, 1);
    setDirty(true);
    renderSvgConnections();
    showToast("Connection removed", "info");
  }
}

// ─── Node Actions: Select, Drag, Add, Delete ────────────────────────────────

function selectNode(nodeId, e) {
  if (e) e.stopPropagation();
  automationState.selectedNodeId = nodeId;

  const wf = automationState.currentWorkflow;
  const node = wf?.nodes.find(n => n.id === nodeId);
  if (node && e) {
    const panWrap = document.getElementById('automation-canvas-pan-wrap');
    const rect = panWrap.getBoundingClientRect();
    automationState.draggingNode = node;
    automationState.dragOffset = {
      x: (e.clientX - rect.left) / automationState.zoom - (node.x || 100),
      y: (e.clientY - rect.top) / automationState.zoom - (node.y || 100),
    };
  }

  document.querySelectorAll('.wf-node').forEach(el => el.classList.remove('selected'));
  const nodeEl = document.getElementById(`wf-node-${nodeId}`);
  if (nodeEl) nodeEl.classList.add('selected');

  renderInspector();
}

function addNodeToCanvas(type, x, y) {
  const wf = automationState.currentWorkflow;
  if (!wf) {
    showToast("No active workflow selected", "warning");
    return;
  }

  if (!wf.nodes) wf.nodes = [];
  if (!wf.edges) wf.edges = [];

  const nodeId = `${type}_${Date.now().toString(36)}`;
  const defaultLabel = type.replace(/_/g, ' ').replace(/\b\w/g, c => c.toUpperCase());

  const posX = x !== undefined ? x : 120 + (wf.nodes.length % 5) * 60;
  const posY = y !== undefined ? y : 80 + (wf.nodes.length % 5) * 60;

  const defaultConfig = getNodeDefaultConfig(type);

  const newNode = {
    id: nodeId,
    type: type,
    label: defaultLabel,
    x: posX,
    y: posY,
    config: defaultConfig,
  };

  wf.nodes.push(newNode);
  setDirty(true);
  renderWorkflowCanvas();
  selectNode(nodeId);
  showToast(`Added ${defaultLabel}`, "success");
}

function getNodeDefaultConfig(type) {
  switch (type) {
    case 'manual_trigger':
      return {};
    case 'schedule_trigger':
      return { mode: 'interval', unit: 'hours', value: 1 };
    case 'webhook_trigger':
      return {};
    case 'file_watch_trigger':
      return { file_path: 'data/watch_target.txt' };
    case 'condition':
      return { field: 'text', operator: 'contains', value: 'Hello' };
    case 'switch':
      return { field: 'status', cases: [{ value: 'approved', port: 'case_1' }], default_port: 'default' };
    case 'merge':
      return { mode: 'combine' };
    case 'loop':
      return { max_items: 50, batch_size: 10 };
    case 'delay':
      return { seconds: 1.0 };
    case 'human_approval':
      return { prompt: 'Please review and approve this operation before continuing.' };
    case 'stop_and_error':
      return { error_message: 'Halted by Stop & Error node' };
    case 'data_input':
      return { mode: 'text', value: 'Hello Clanker Automation' };
    case 'set_variables':
      return { variables: { message: '{{$input.text}}', processed: true } };
    case 'text_transform':
      return { operation: 'uppercase' };
    case 'filter_items':
      return { field: 'status', operator: 'equals', value: 'active' };
    case 'aggregate':
      return { operation: 'count' };
    case 'crypto_hash':
      return { algorithm: 'sha256' };
    case 'http_request':
      return { method: 'GET', url: 'https://httpbin.org/get', timeout: 10 };
    case 'webhook_response':
      return { status_code: 200, response_data: '{"success": true}' };
    case 'rss_feed_read':
      return { feed_url: 'https://feeds.feedburner.com/oreilly/radar/atom' };
    case 'discord_webhook':
      return { content: 'Clanker notification: {{$input.text}}' };
    case 'slack_webhook':
      return { text: 'Clanker notification: {{$input.text}}' };
    case 'github_action':
      return { owner: 'ashmit751', repo: 'Clanker', action: 'get_repo' };
    case 'email_smtp':
      return { to: 'user@example.com', subject: 'Automated Briefing', body: 'Report: {{$input.text}}' };
    case 'file_op':
      return { action: 'read', file_path: 'README.md', allow_write: false };
    case 'list_directory':
      return { dir_path: 'data' };
    case 'run_command':
      return { command: 'dir' };
    case 'local_ai_prompt':
      return { model: 'qwen2.5-coder:1.5b', prompt: 'Analyze: {{$input.text}}', temperature: 0.7 };
    case 'local_ai_summarize':
      return { length: 'concise', text: '{{$input.text}}' };
    case 'local_ai_classify':
      return { labels: ['urgent', 'normal', 'spam'] };
    case 'local_ai_extract_json':
      return { fields: ['title', 'summary'] };
    case 'date_time':
      return { format: '%Y-%m-%d %H:%M:%S' };
    case 'output_preview':
      return { format: 'pretty' };
    default:
      return {};
  }
}

function deleteNode(nodeId, e) {
  if (e) e.stopPropagation();
  const wf = automationState.currentWorkflow;
  if (!wf) return;

  if (!confirm(`Delete this node?`)) return;

  wf.nodes = wf.nodes.filter(n => n.id !== nodeId);
  wf.edges = wf.edges.filter(e => (e.source_node !== nodeId && e.source !== nodeId && e.target_node !== nodeId && e.target !== nodeId));

  if (automationState.selectedNodeId === nodeId) {
    automationState.selectedNodeId = null;
  }

  setDirty(true);
  renderWorkflowCanvas();
  renderInspector();
  showToast("Node removed", "info");
}

function onPaletteDragStart(e, type) {
  e.dataTransfer.setData('text/plain', type);
}

function onCanvasDragOver(e) {
  e.preventDefault();
  e.dataTransfer.dropEffect = 'copy';
}

function onCanvasDrop(e) {
  e.preventDefault();
  const type = e.dataTransfer.getData('text/plain');
  if (!type) return;

  const panWrap = document.getElementById('automation-canvas-pan-wrap');
  const rect = panWrap.getBoundingClientRect();
  const x = Math.round((e.clientX - rect.left) / automationState.zoom - 100);
  const y = Math.round((e.clientY - rect.top) / automationState.zoom - 30);

  addNodeToCanvas(type, Math.max(10, x), Math.max(10, y));
}

function autoArrangeWorkflowNodes() {
  const wf = automationState.currentWorkflow;
  if (!wf || !wf.nodes || wf.nodes.length === 0) return;

  const nodes = wf.nodes;
  const edges = wf.edges || [];

  const inDegree = {};
  const adj = {};
  nodes.forEach(n => {
    inDegree[n.id] = 0;
    adj[n.id] = [];
  });

  edges.forEach(e => {
    const src = e.source_node || e.source;
    const tgt = e.target_node || e.target;
    if (adj[src] && inDegree[tgt] !== undefined) {
      adj[src].push(tgt);
      inDegree[tgt]++;
    }
  });

  const ranks = {};
  let queue = nodes.filter(n => inDegree[n.id] === 0).map(n => n.id);
  if (queue.length === 0) queue = [nodes[0].id];

  queue.forEach(nid => { ranks[nid] = 0; });
  const visited = new Set();
  while (queue.length > 0) {
    const curr = queue.shift();
    visited.add(curr);
    const r = ranks[curr] || 0;
    for (const neighbor of adj[curr]) {
      ranks[neighbor] = Math.max(ranks[neighbor] || 0, r + 1);
      if (!visited.has(neighbor) && !queue.includes(neighbor)) {
        queue.push(neighbor);
      }
    }
  }

  const rankGroups = {};
  nodes.forEach(n => {
    const r = ranks[n.id] || 0;
    if (!rankGroups[r]) rankGroups[r] = [];
    rankGroups[r].push(n);
  });

  Object.keys(rankGroups).sort((a,b)=>a-b).forEach(r => {
    const colNodes = rankGroups[r];
    const x = 60 + parseInt(r) * 320;
    colNodes.forEach((node, idx) => {
      node.x = x;
      node.y = 80 + idx * 160;
    });
  });

  setDirty(true);
  renderWorkflowCanvas();
  showToast("Nodes neatly auto-arranged", "success");
}

// ─── Inspector & Configuration Forms ────────────────────────────────────────

function switchInspectorTab(tab) {
  automationState.inspectorTab = tab;
  document.querySelectorAll('.inspector-tab').forEach(btn => btn.classList.remove('active'));
  document.querySelectorAll('.inspector-panel').forEach(p => p.classList.remove('active'));

  const tabBtn = document.getElementById(`tab-btn-${tab}`);
  const panel = document.getElementById(`inspector-panel-${tab}`);
  if (tabBtn) tabBtn.classList.add('active');
  if (panel) panel.classList.add('active');

  renderInspector();
}

function renderInspector() {
  const tab = automationState.inspectorTab;
  const noSel = document.getElementById('inspector-no-selection');
  const formWrap = document.getElementById('inspector-node-config-form');
  const debugEmpty = document.getElementById('inspector-debug-empty');
  const debugContent = document.getElementById('inspector-debug-content');

  const wf = automationState.currentWorkflow;
  const selectedNode = wf?.nodes.find(n => n.id === automationState.selectedNodeId);

  if (tab === 'config') {
    if (!selectedNode) {
      if (noSel) noSel.style.display = 'block';
      if (formWrap) formWrap.style.display = 'none';
      return;
    }
    if (noSel) noSel.style.display = 'none';
    if (formWrap) {
      formWrap.style.display = 'block';
      formWrap.innerHTML = renderNodeConfigFields(selectedNode);
    }
  }

  if (tab === 'debug') {
    const run = automationState.activeRun;
    const runState = selectedNode ? run?.node_states?.[selectedNode.id] : null;

    if (!run || !selectedNode || !runState) {
      if (debugEmpty) debugEmpty.style.display = 'block';
      if (debugContent) debugContent.style.display = 'none';
      return;
    }

    if (debugEmpty) debugEmpty.style.display = 'none';
    if (debugContent) {
      debugContent.style.display = 'block';
      debugContent.innerHTML = renderNodeDebugViewer(selectedNode, runState);
    }
  }
}

function renderNodeConfigFields(node) {
  const cfg = node.config || {};
  let fieldsHtml = `
    <div class="inspector-row">
      <label class="inspector-label">BLOCK LABEL</label>
      <input type="text" class="inspector-input" value="${escapeHtml(node.label || '')}" oninput="updateNodeLabel('${node.id}', this.value)" />
    </div>
  `;

  switch (node.type) {
    case 'manual_trigger':
      fieldsHtml += `<div style="font-size:11px;color:var(--text-muted)">Starts workflow execution when user clicks RUN WORKFLOW.</div>`;
      break;

    case 'schedule_trigger':
      fieldsHtml += `
        <div class="inspector-row">
          <label class="inspector-label">SCHEDULE MODE</label>
          <select class="inspector-select" onchange="updateNodeConfig('${node.id}', 'mode', this.value); renderInspector();">
            <option value="interval" ${cfg.mode === 'interval' ? 'selected' : ''}>Interval Timer</option>
            <option value="cron" ${cfg.mode === 'cron' ? 'selected' : ''}>Cron Expression</option>
          </select>
        </div>
      `;
      if (cfg.mode === 'cron') {
        fieldsHtml += `
          <div class="inspector-row">
            <label class="inspector-label">CRON EXPRESSION (m h d m dw)</label>
            <input type="text" class="inspector-input" value="${escapeHtml(cfg.cron_expression || '0 9 * * *')}" oninput="updateNodeConfig('${node.id}', 'cron_expression', this.value)" />
          </div>
        `;
      } else {
        fieldsHtml += `
          <div class="inspector-row">
            <label class="inspector-label">EVERY</label>
            <div style="display:flex;gap:6px">
              <input type="number" class="inspector-input" value="${cfg.value || 1}" min="1" oninput="updateNodeConfig('${node.id}', 'value', parseInt(this.value)||1)" />
              <select class="inspector-select" onchange="updateNodeConfig('${node.id}', 'unit', this.value)">
                <option value="minutes" ${cfg.unit === 'minutes' ? 'selected' : ''}>Minutes</option>
                <option value="hours" ${cfg.unit === 'hours' ? 'selected' : ''}>Hours</option>
                <option value="days" ${cfg.unit === 'days' ? 'selected' : ''}>Days</option>
              </select>
            </div>
          </div>
        `;
      }
      break;

    case 'webhook_trigger':
      const wfId = automationState.currentWorkflow?.id;
      const whUrl = `${window.location.origin}/api/workflows/webhook/${wfId}`;
      fieldsHtml += `
        <div class="inspector-row">
          <label class="inspector-label">WEBHOOK ENDPOINT URL</label>
          <input type="text" class="inspector-input" value="${whUrl}" readonly />
        </div>
        <div style="font-size:10.5px;color:var(--cyan);line-height:1.4;margin-top:4px">
          Accepts GET, POST, PUT requests. Payloads are passed to downstream blocks as {{$input.body}} or variables.
        </div>
      `;
      break;

    case 'condition':
      fieldsHtml += `
        <div class="inspector-row">
          <label class="inspector-label">EVALUATE FIELD</label>
          <input type="text" class="inspector-input" value="${escapeHtml(cfg.field || 'text')}" oninput="updateNodeConfig('${node.id}', 'field', this.value)" />
        </div>
        <div class="inspector-row">
          <label class="inspector-label">OPERATOR</label>
          <select class="inspector-select" onchange="updateNodeConfig('${node.id}', 'operator', this.value)">
            <option value="equals" ${cfg.operator === 'equals' ? 'selected' : ''}>Equals</option>
            <option value="not_equals" ${cfg.operator === 'not_equals' ? 'selected' : ''}>Not Equals</option>
            <option value="contains" ${cfg.operator === 'contains' ? 'selected' : ''}>Contains</option>
            <option value="not_contains" ${cfg.operator === 'not_contains' ? 'selected' : ''}>Not Contains</option>
            <option value="greater_than" ${cfg.operator === 'greater_than' ? 'selected' : ''}>Greater Than</option>
            <option value="less_than" ${cfg.operator === 'less_than' ? 'selected' : ''}>Less Than</option>
            <option value="is_empty" ${cfg.operator === 'is_empty' ? 'selected' : ''}>Is Empty</option>
            <option value="is_not_empty" ${cfg.operator === 'is_not_empty' ? 'selected' : ''}>Is Not Empty</option>
          </select>
        </div>
        <div class="inspector-row">
          <label class="inspector-label">TARGET VALUE</label>
          <input type="text" class="inspector-input" value="${escapeHtml(cfg.value || '')}" oninput="updateNodeConfig('${node.id}', 'value', this.value)" />
        </div>
      `;
      break;

    case 'switch':
      fieldsHtml += `
        <div class="inspector-row">
          <label class="inspector-label">ROUTING FIELD</label>
          <input type="text" class="inspector-input" value="${escapeHtml(cfg.field || 'status')}" oninput="updateNodeConfig('${node.id}', 'field', this.value)" />
        </div>
        <div class="inspector-row">
          <label class="inspector-label">DEFAULT ROUTE PORT</label>
          <input type="text" class="inspector-input" value="${escapeHtml(cfg.default_port || 'default')}" oninput="updateNodeConfig('${node.id}', 'default_port', this.value)" />
        </div>
      `;
      break;

    case 'human_approval':
      fieldsHtml += `
        <div class="inspector-row">
          <label class="inspector-label">APPROVAL PROMPT MESSAGE</label>
          <textarea class="inspector-textarea" rows="3" oninput="updateNodeConfig('${node.id}', 'prompt', this.value)">${escapeHtml(cfg.prompt || '')}</textarea>
        </div>
        <div class="inspector-row">
          <label class="inspector-label">ACTION CATEGORY</label>
          <input type="text" class="inspector-input" value="${escapeHtml(cfg.action_type || 'publish')}" oninput="updateNodeConfig('${node.id}', 'action_type', this.value)" />
        </div>
      `;
      break;

    case 'data_input':
      fieldsHtml += `
        <div class="inspector-row">
          <label class="inspector-label">INPUT MODE</label>
          <select class="inspector-select" onchange="updateNodeConfig('${node.id}', 'mode', this.value)">
            <option value="text" ${cfg.mode === 'text' ? 'selected' : ''}>Plain Text</option>
            <option value="json" ${cfg.mode === 'json' ? 'selected' : ''}>Structured JSON</option>
          </select>
        </div>
        <div class="inspector-row">
          <label class="inspector-label">PAYLOAD CONTENT</label>
          <textarea class="inspector-textarea" rows="4" oninput="updateNodeConfig('${node.id}', 'value', this.value)">${escapeHtml(cfg.value || '')}</textarea>
        </div>
      `;
      break;

    case 'local_ai_prompt':
      fieldsHtml += `
        <div class="inspector-row">
          <label class="inspector-label">MODEL</label>
          <input type="text" class="inspector-input" value="${escapeHtml(cfg.model || 'qwen2.5-coder:1.5b')}" oninput="updateNodeConfig('${node.id}', 'model', this.value)" />
        </div>
        <div class="inspector-row">
          <label class="inspector-label">PROMPT TEMPLATE</label>
          <textarea class="inspector-textarea" rows="4" oninput="updateNodeConfig('${node.id}', 'prompt', this.value)">${escapeHtml(cfg.prompt || '')}</textarea>
          <small style="color:var(--text-muted);font-size:10px">Supports {{$input.text}} placeholders</small>
        </div>
      `;
      break;

    case 'local_ai_summarize':
      fieldsHtml += `
        <div class="inspector-row">
          <label class="inspector-label">SUMMARY LENGTH</label>
          <select class="inspector-select" onchange="updateNodeConfig('${node.id}', 'length', this.value)">
            <option value="concise" ${cfg.length === 'concise' ? 'selected' : ''}>Concise Paragraph</option>
            <option value="bullet_points" ${cfg.length === 'bullet_points' ? 'selected' : ''}>Bullet Points</option>
            <option value="detailed" ${cfg.length === 'detailed' ? 'selected' : ''}>Detailed Analysis</option>
          </select>
        </div>
      `;
      break;

    case 'local_ai_classify':
      fieldsHtml += `
        <div class="inspector-row">
          <label class="inspector-label">LABELS (COMMA SEPARATED)</label>
          <input type="text" class="inspector-input" value="${escapeHtml((cfg.labels || ['urgent', 'normal', 'spam']).join(', '))}" oninput="updateNodeConfig('${node.id}', 'labels', this.value.split(',').map(s=>s.trim()))" />
        </div>
      `;
      break;

    case 'http_request':
      fieldsHtml += `
        <div class="inspector-row">
          <label class="inspector-label">METHOD</label>
          <select class="inspector-select" onchange="updateNodeConfig('${node.id}', 'method', this.value)">
            <option value="GET" ${cfg.method === 'GET' ? 'selected' : ''}>GET</option>
            <option value="POST" ${cfg.method === 'POST' ? 'selected' : ''}>POST</option>
            <option value="PUT" ${cfg.method === 'PUT' ? 'selected' : ''}>PUT</option>
            <option value="DELETE" ${cfg.method === 'DELETE' ? 'selected' : ''}>DELETE</option>
          </select>
        </div>
        <div class="inspector-row">
          <label class="inspector-label">URL</label>
          <input type="text" class="inspector-input" value="${escapeHtml(cfg.url || '')}" oninput="updateNodeConfig('${node.id}', 'url', this.value)" />
        </div>
      `;
      break;

    case 'file_op':
      fieldsHtml += `
        <div class="inspector-row">
          <label class="inspector-label">ACTION</label>
          <select class="inspector-select" onchange="updateNodeConfig('${node.id}', 'action', this.value)">
            <option value="read" ${cfg.action === 'read' ? 'selected' : ''}>Read File</option>
            <option value="write" ${cfg.action === 'write' ? 'selected' : ''}>Write File</option>
          </select>
        </div>
        <div class="inspector-row">
          <label class="inspector-label">WORKSPACE FILE PATH</label>
          <input type="text" class="inspector-input" value="${escapeHtml(cfg.file_path || '')}" oninput="updateNodeConfig('${node.id}', 'file_path', this.value)" />
        </div>
      `;
      break;

    case 'run_command':
      fieldsHtml += `
        <div class="inspector-row">
          <label class="inspector-label">WORKSPACE TERMINAL COMMAND</label>
          <input type="text" class="inspector-input" value="${escapeHtml(cfg.command || 'dir')}" oninput="updateNodeConfig('${node.id}', 'command', this.value)" />
        </div>
      `;
      break;

    case 'rss_feed_read':
      fieldsHtml += `
        <div class="inspector-row">
          <label class="inspector-label">RSS FEED URL</label>
          <input type="text" class="inspector-input" value="${escapeHtml(cfg.feed_url || '')}" oninput="updateNodeConfig('${node.id}', 'feed_url', this.value)" />
        </div>
      `;
      break;

    default:
      fieldsHtml += `
        <div class="inspector-row">
          <label class="inspector-label">CONFIG JSON</label>
          <textarea class="inspector-textarea" rows="4" oninput="try{updateNodeConfigObject('${node.id}', JSON.parse(this.value))}catch(e){}">${escapeHtml(JSON.stringify(cfg, null, 2))}</textarea>
        </div>
      `;
  }

  // Common: Test Node Button
  fieldsHtml += `
    <div style="margin-top:16px;padding-top:12px;border-top:1px solid rgba(255,255,255,0.06)">
      <button class="btn btn-secondary" style="width:100%" onclick="testSelectedNode('${node.id}')">
        ⚡ TEST THIS BLOCK
      </button>
    </div>
  `;

  return fieldsHtml;
}

function updateNodeLabel(nodeId, newLabel) {
  const wf = automationState.currentWorkflow;
  const node = wf?.nodes.find(n => n.id === nodeId);
  if (node) {
    node.label = newLabel;
    setDirty(true);
    const labelEl = document.querySelector(`#wf-node-${nodeId} .wf-node-label`);
    if (labelEl) labelEl.textContent = newLabel;
  }
}

function updateNodeConfig(nodeId, key, value) {
  const wf = automationState.currentWorkflow;
  const node = wf?.nodes.find(n => n.id === nodeId);
  if (node) {
    if (!node.config) node.config = {};
    node.config[key] = value;
    setDirty(true);
    const snippetEl = document.querySelector(`#wf-node-${nodeId} .wf-node-snippet`);
    if (snippetEl) snippetEl.textContent = getNodeSnippet(node);
  }
}

function updateNodeConfigObject(nodeId, configObj) {
  const wf = automationState.currentWorkflow;
  const node = wf?.nodes.find(n => n.id === nodeId);
  if (node && configObj) {
    node.config = configObj;
    setDirty(true);
    renderWorkflowCanvas();
  }
}

function testSelectedNode(nodeId) {
  showToast("Testing block execution...", "info");
  switchInspectorTab('debug');
  const dbgContent = document.getElementById('inspector-debug-content');
  const dbgEmpty = document.getElementById('inspector-debug-empty');
  if (dbgEmpty) dbgEmpty.style.display = 'none';
  if (dbgContent) {
    dbgContent.style.display = 'block';
    dbgContent.innerHTML = `<div style="padding:10px;color:var(--cyan);font-family:var(--font-mono);font-size:11px">Executing block test...</div>`;
  }

  const wf = automationState.currentWorkflow;
  const node = wf?.nodes.find(n => n.id === nodeId);
  if (!node) return;

  // Single-node micro-run
  const microWf = {
    nodes: [node],
    edges: [],
    settings: { timeout_seconds: 30 }
  };

  fetch('/api/workflows/validate', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(microWf)
  })
  .then(r => r.json())
  .then(val => {
    if (!val.valid) {
      if (dbgContent) dbgContent.innerHTML = `<div style="color:var(--red);font-family:var(--font-mono);font-size:11px">Validation error: ${escapeHtml(val.error)}</div>`;
      return;
    }
    if (dbgContent) {
      dbgContent.innerHTML = `
        <div style="font-family:var(--font-mono);font-size:11px">
          <div style="color:var(--green);font-weight:700;margin-bottom:6px">✔ BLOCK CONFIGURATION VALID</div>
          <div style="background:var(--deep);padding:8px;border-radius:3px;overflow-x:auto">
            <pre style="margin:0;color:var(--text-bright)">${escapeHtml(JSON.stringify(node.config, null, 2))}</pre>
          </div>
        </div>
      `;
    }
  });
}

function renderNodeDebugViewer(node, runState) {
  return `
    <div style="font-family:var(--font-mono);font-size:11px;display:flex;flex-direction:column;gap:10px">
      <div style="display:flex;justify-content:space-between;align-items:center;background:var(--deep);padding:6px 10px;border-radius:2px">
        <span>STATUS: <strong style="color:${runState.status === 'SUCCEEDED' ? 'var(--green)' : (runState.status === 'FAILED' ? 'var(--red)' : 'var(--cyan)')}">${runState.status}</strong></span>
        <span>${runState.duration_ms || 0}ms</span>
      </div>

      ${runState.error ? `
        <div style="background:rgba(255,23,68,0.1);border:1px solid var(--red);color:var(--red);padding:8px;border-radius:2px">
          ${escapeHtml(runState.error)}
        </div>
      ` : ''}

      <div>
        <div style="color:var(--cyan);font-weight:700;margin-bottom:4px">OUTPUT PAYLOAD:</div>
        <div style="background:var(--deep);border:1px solid var(--border);padding:8px;border-radius:3px;max-height:220px;overflow-y:auto">
          <pre style="margin:0;color:var(--text-bright)">${escapeHtml(JSON.stringify(runState.outputs || {}, null, 2))}</pre>
        </div>
      </div>

      <div>
        <div style="color:var(--text-muted);font-weight:700;margin-bottom:4px">INPUT PAYLOAD:</div>
        <div style="background:var(--deep);border:1px solid var(--border);padding:8px;border-radius:3px;max-height:140px;overflow-y:auto">
          <pre style="margin:0;color:var(--text-secondary)">${escapeHtml(JSON.stringify(runState.inputs || {}, null, 2))}</pre>
        </div>
      </div>
    </div>
  `;
}

// ─── Human Approval Decision ────────────────────────────────────────────────

async function submitHumanApprovalDecision(approved) {
  const run = automationState.activeRun;
  if (!run) return;

  try {
    const endpoint = approved ? `/api/workflows/runs/${run.run_id || run.id}/approve` : `/api/workflows/runs/${run.run_id || run.id}/reject`;
    const res = await fetch(endpoint, { method: 'POST' });
    const data = await res.json();
    hideApprovalBanner();

    if (approved) {
      showToast("Operation approved! Execution resumed.", "success");
      automationState.activeRun = data;
      renderWorkflowCanvas();
      renderInspector();
    } else {
      showToast("Operation rejected and cancelled.", "info");
      automationState.activeRun = { ...run, status: 'CANCELLED' };
      renderWorkflowCanvas();
    }
  } catch (err) {
    console.error("Approval submit failed:", err);
    showToast("Failed to process approval", "error");
  }
}

function showApprovalBanner(promptText) {
  const banner = document.getElementById('automation-approval-banner');
  const txt = document.getElementById('approval-banner-prompt-text');
  if (txt) txt.textContent = promptText || 'Please review pending automated action.';
  if (banner) banner.style.display = 'flex';
}

function hideApprovalBanner() {
  const banner = document.getElementById('automation-approval-banner');
  if (banner) banner.style.display = 'none';
}

// ─── AI Workflow Generation Flow ────────────────────────────────────────────

function openAIWorkflowModal() {
  openModal('modal-ai-workflow-generate');
  // Populate Ollama models
  const sel = document.getElementById('ai-wf-model-select');
  if (sel && window.appState?.ollamaModels) {
    sel.innerHTML = window.appState.ollamaModels.map(m => `
      <option value="${m.name}">${m.name} (${(m.size / (1024*1024*1024)).toFixed(1)} GB)</option>
    `).join('');
  }
}

async function submitAIWorkflowGeneration() {
  const prompt = document.getElementById('ai-wf-prompt-input')?.value?.trim();
  const model = document.getElementById('ai-wf-model-select')?.value;
  const statusEl = document.getElementById('ai-wf-gen-status');
  const btn = document.getElementById('btn-submit-ai-workflow');

  if (!prompt) {
    showToast("Please enter an automation goal", "warning");
    return;
  }

  if (statusEl) {
    statusEl.style.display = 'block';
    statusEl.style.background = 'rgba(0,240,255,0.1)';
    statusEl.style.color = 'var(--cyan)';
    statusEl.textContent = 'Generating workflow DAG with local Ollama...';
  }
  if (btn) btn.disabled = true;

  try {
    const res = await fetch('/api/workflows/generate-ai', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ prompt, model }),
    });
    const data = await res.json();
    if (!data.success || !data.workflow) {
      throw new Error(data.error || 'Failed to construct workflow');
    }

    // Save as new workflow
    const saveRes = await fetch('/api/workflows', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(data.workflow),
    });
    const newWf = await saveRes.json();
    automationState.workflows.unshift(newWf);

    closeModal('modal-ai-workflow-generate');
    showToast("Workflow generated successfully by AI!", "success");
    switchToStudioView(newWf.id);
  } catch (err) {
    console.error("AI Generation error:", err);
    if (statusEl) {
      statusEl.style.background = 'rgba(255,23,68,0.1)';
      statusEl.style.color = 'var(--red)';
      statusEl.textContent = `Error: ${err.message}`;
    }
  } finally {
    if (btn) btn.disabled = false;
  }
}

// ─── Templates Gallery Flow ─────────────────────────────────────────────────

async function openTemplatesGalleryModal() {
  openModal('modal-workflow-templates');
  const grid = document.getElementById('templates-gallery-grid');
  if (!grid) return;

  grid.innerHTML = `<div class="empty-state">LOADING TEMPLATES...</div>`;

  try {
    const res = await fetch('/api/workflows/templates');
    const tmpls = await res.json();
    automationState.templates = tmpls || [];

    grid.innerHTML = tmpls.map(t => `
      <div class="tmpl-item-card" onclick="installWorkflowTemplate('${t.id}')">
        <div>
          <div class="tmpl-card-header">
            <span class="tmpl-card-title">${escapeHtml(t.name)}</span>
            <span class="tmpl-card-category">${t.category || 'General'}</span>
          </div>
          <div class="tmpl-card-desc" style="margin-top:6px">${escapeHtml(t.description)}</div>
        </div>

        <div>
          <div style="display:flex;gap:4px;flex-wrap:wrap;margin-bottom:8px">
            ${(t.nodes || []).map(n => `<span class="auto-tag">${getNodeIcon(n.type)} ${n.label || n.type}</span>`).join('')}
          </div>
          <div class="tmpl-card-footer">
            <span style="font-family:var(--font-mono);font-size:10px;color:var(--cyan)">${(t.nodes || []).length} Blocks</span>
            <button class="btn btn-primary" style="font-size:10.5px;padding:3px 8px" onclick="event.stopPropagation(); installWorkflowTemplate('${t.id}')">
              INSTALL ⚡
            </button>
          </div>
        </div>
      </div>
    `).join('');
  } catch (err) {
    console.error("Failed to load templates:", err);
    grid.innerHTML = `<div class="empty-state" style="color:var(--red)">Failed to load templates: ${err.message}</div>`;
  }
}

async function installWorkflowTemplate(templateId) {
  try {
    showToast("Installing workflow template...", "info");
    const res = await fetch(`/api/workflows/templates/${templateId}/install`, { method: 'POST' });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const newWf = await res.json();
    automationState.workflows.unshift(newWf);
    closeModal('modal-workflow-templates');
    showToast(`Installed: ${newWf.name}`, "success");
    switchToStudioView(newWf.id);
  } catch (err) {
    console.error("Install template error:", err);
    showToast(`Install failed: ${err.message}`, "error");
  }
}

// ─── Execution Triggering & History ─────────────────────────────────────────

async function triggerWorkflowRun() {
  const wf = automationState.currentWorkflow;
  if (!wf) return;

  updateWorkflowRunStatus('RUNNING', 'var(--cyan)');
  const runBtn = document.getElementById('btn-run-workflow');
  const stopBtn = document.getElementById('btn-stop-workflow');
  if (runBtn) runBtn.style.display = 'none';
  if (stopBtn) stopBtn.style.display = 'inline-flex';

  try {
    const res = await fetch(`/api/workflows/${wf.id}/run`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ trigger_type: 'manual' }),
    });
    const runRes = await res.json();
    automationState.activeRun = runRes;

    if (runRes.status === 'WAITING_APPROVAL') {
      updateWorkflowRunStatus('APPROVAL NEEDED', 'var(--orange)');
      showApprovalBanner(runRes.approval_prompt);
      showToast("Workflow waiting for approval", "warning");
    } else if (runRes.status === 'SUCCEEDED') {
      updateWorkflowRunStatus('SUCCEEDED', 'var(--green)');
      showToast("Workflow completed successfully", "success");
    } else {
      updateWorkflowRunStatus('FAILED', 'var(--red)');
      showToast(`Workflow failed: ${runRes.error || 'Check logs'}`, "error");
    }

    renderWorkflowCanvas();
    renderInspector();
    loadWorkflowRunsHistory();
  } catch (err) {
    console.error("Execution error:", err);
    updateWorkflowRunStatus('FAILED', 'var(--red)');
    showToast(`Execution failed: ${err.message}`, "error");
  } finally {
    if (runBtn) runBtn.style.display = 'inline-flex';
    if (stopBtn) stopBtn.style.display = 'none';
  }
}

async function stopActiveWorkflowRun() {
  const wf = automationState.currentWorkflow;
  const run = automationState.activeRun;
  if (!wf || !run) return;

  try {
    await fetch(`/api/workflows/${wf.id}/cancel/${run.run_id || run.id}`, { method: 'POST' });
    updateWorkflowRunStatus('CANCELLED', 'var(--red)');
    showToast("Cancellation signal sent", "info");
  } catch (err) {
    console.error("Cancel failed:", err);
  }
}

function updateWorkflowRunStatus(text, color) {
  const pillText = document.getElementById('workflow-status-text');
  const pillDot = document.getElementById('workflow-status-dot');
  if (pillText) pillText.textContent = text;
  if (pillDot) pillDot.style.background = color;
}

async function loadWorkflowRunsHistory() {
  const wf = automationState.currentWorkflow;
  if (!wf) return;

  const runsList = document.getElementById('inspector-runs-list');
  if (!runsList) return;

  try {
    const res = await fetch(`/api/workflows/${wf.id}/runs?limit=15`);
    const runs = await res.json();
    if (!runs || runs.length === 0) {
      runsList.innerHTML = `<div style="font-size:11px;color:var(--text-muted);text-align:center;padding:12px">No execution history yet</div>`;
      return;
    }

    runsList.innerHTML = runs.map(r => `
      <div class="run-history-card ${automationState.activeRun?.id === r.id ? 'active' : ''}" onclick="inspectHistoryRun('${r.id}')">
        <div style="display:flex;justify-content:space-between;align-items:center;font-size:10.5px">
          <span style="color:var(--cyan)">#${r.id.substring(0, 8)}</span>
          <span class="status-badge-pill ${r.status}">${r.status}</span>
        </div>
        <div style="font-size:10px;color:var(--text-muted);margin-top:4px">
          ${r.started_at ? new Date(r.started_at).toLocaleTimeString() : ''} · ${r.trigger_type || 'manual'}
        </div>
      </div>
    `).join('');
  } catch (err) {
    console.error("Failed to load runs history:", err);
  }
}

function inspectHistoryRun(runId) {
  fetch(`/api/workflows/runs/${runId}`)
    .then(r => r.json())
    .then(runData => {
      automationState.activeRun = runData;
      switchInspectorTab('debug');
      renderWorkflowCanvas();
    });
}

// ─── Persistence (Save, New, Rename, Delete, Export, Import) ───────────────

async function saveActiveWorkflow() {
  const wf = automationState.currentWorkflow;
  if (!wf) return;

  try {
    const res = await fetch(`/api/workflows/${wf.id}`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        name: wf.name,
        description: wf.description,
        is_active: wf.is_active,
        tags: wf.tags,
        nodes: wf.nodes,
        edges: wf.edges,
        settings: wf.settings,
      }),
    });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const updated = await res.json();
    automationState.currentWorkflow = updated;
    setDirty(false);
    showToast("Workflow saved successfully", "success");
  } catch (err) {
    console.error("Save error:", err);
    showToast("Failed to save workflow", "error");
  }
}

function openNewWorkflowModal() {
  const nameInput = document.getElementById('new-wf-name-input');
  if (nameInput) nameInput.value = '';
  openModal('modal-new-workflow');
}

async function confirmCreateNewWorkflow() {
  const name = document.getElementById('new-wf-name-input')?.value?.trim();
  const desc = document.getElementById('new-wf-desc-input')?.value?.trim() || '';

  if (!name) {
    showToast("Please enter a workflow name", "warning");
    return;
  }

  try {
    const res = await fetch('/api/workflows', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        name: name,
        description: desc,
        nodes: [
          { id: 'start_1', type: 'manual_trigger', label: 'Manual Trigger', x: 80, y: 140, config: {} }
        ],
        edges: [],
        settings: { failure_policy: 'stop_on_failure' }
      }),
    });
    const newWf = await res.json();
    automationState.workflows.unshift(newWf);
    closeModal('modal-new-workflow');
    showToast(`Created "${newWf.name}"`, "success");
    switchToStudioView(newWf.id);
  } catch (err) {
    console.error("Create error:", err);
    showToast("Failed to create workflow", "error");
  }
}

function duplicateCurrentWorkflow() {
  if (automationState.currentWorkflow) {
    duplicateWorkflowFromDashboard(automationState.currentWorkflow.id);
  }
}

function renameCurrentWorkflowPrompt() {
  const wf = automationState.currentWorkflow;
  if (!wf) return;
  const newName = prompt("Enter new workflow name:", wf.name);
  if (newName && newName.trim() && newName.trim() !== wf.name) {
    wf.name = newName.trim();
    saveActiveWorkflow().then(() => {
      renderWorkflowSelector();
      renderDashboardView();
    });
  }
}

function deleteCurrentWorkflowPrompt() {
  if (automationState.currentWorkflow) {
    deleteWorkflowFromDashboard(automationState.currentWorkflow.id);
  }
}

function exportWorkflowJson() {
  if (automationState.currentWorkflow) {
    exportWorkflowById(automationState.currentWorkflow.id);
  }
}

function exportWorkflowById(workflowId) {
  fetch(`/api/workflows/${workflowId}/export`)
    .then(r => r.json())
    .then(data => {
      const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `${(data.name || 'workflow').replace(/\s+/g, '_')}_clanker.json`;
      a.click();
      URL.revokeObjectURL(url);
      showToast("Workflow JSON exported", "success");
    });
}

function triggerWorkflowJsonImport() {
  const fileInput = document.getElementById('automation-import-file-input');
  if (fileInput) fileInput.click();
}

async function handleWorkflowFileImport(event) {
  const file = event.target.files?.[0];
  if (!file) return;

  try {
    const text = await file.text();
    const json = JSON.parse(text);
    const res = await fetch('/api/workflows/import', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(json),
    });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const importedWf = await res.json();
    automationState.workflows.unshift(importedWf);
    showToast(`Successfully imported "${importedWf.name}"`, "success");
    switchToStudioView(importedWf.id);
  } catch (err) {
    console.error("Import failed:", err);
    showToast(`Invalid workflow JSON: ${err.message}`, "error");
  } finally {
    event.target.value = '';
  }
}

function loadStarterWorkflowTemplate() {
  installWorkflowTemplate('rss_to_markdown');
}

function filterPaletteNodes(query) {
  const q = (query || '').toLowerCase().trim();
  document.querySelectorAll('.palette-node-item').forEach(el => {
    const text = el.textContent.toLowerCase();
    el.style.display = text.includes(q) ? 'flex' : 'none';
  });
}

// ─── Canvas Pan, Zoom, and Keyboard Events ──────────────────────────────────

function setupCanvasEvents() {
  const viewport = document.getElementById('automation-canvas-viewport');
  if (!viewport) return;

  viewport.addEventListener('mousedown', e => {
    if (e.target.closest('.wf-node') || e.target.closest('.wf-port')) return;
    automationState.isPanning = true;
    automationState.panStart = { x: e.clientX - automationState.panX, y: e.clientY - automationState.panY };
  });

  window.addEventListener('mousemove', e => {
    if (automationState.isPanning) {
      automationState.panX = e.clientX - automationState.panStart.x;
      automationState.panY = e.clientY - automationState.panStart.y;
      const panWrap = document.getElementById('automation-canvas-pan-wrap');
      if (panWrap) {
        panWrap.style.transform = `translate(${automationState.panX}px, ${automationState.panY}px) scale(${automationState.zoom})`;
      }
    } else if (automationState.draggingNode) {
      const panWrap = document.getElementById('automation-canvas-pan-wrap');
      const rect = panWrap.getBoundingClientRect();
      const node = automationState.draggingNode;
      node.x = Math.round((e.clientX - rect.left) / automationState.zoom - automationState.dragOffset.x);
      node.y = Math.round((e.clientY - rect.top) / automationState.zoom - automationState.dragOffset.y);

      const nodeEl = document.getElementById(`wf-node-${node.id}`);
      if (nodeEl) {
        nodeEl.style.left = `${node.x}px`;
        nodeEl.style.top = `${node.y}px`;
      }
      renderSvgConnections();
      setDirty(true);
    } else if (automationState.connectingPort) {
      const panWrap = document.getElementById('automation-canvas-pan-wrap');
      const rect = panWrap.getBoundingClientRect();
      automationState.connectingPort.currentX = (e.clientX - rect.left) / automationState.zoom;
      automationState.connectingPort.currentY = (e.clientY - rect.top) / automationState.zoom;
      renderSvgConnections();
    }
  });

  window.addEventListener('mouseup', () => {
    automationState.isPanning = false;
    automationState.draggingNode = null;
    if (automationState.connectingPort) {
      automationState.connectingPort = null;
      renderSvgConnections();
    }
  });

  viewport.addEventListener('wheel', e => {
    e.preventDefault();
    const zoomFactor = e.deltaY < 0 ? 0.05 : -0.05;
    zoomCanvas(zoomFactor);
  }, { passive: false });

  // Keyboard Shortcuts: Ctrl+S, Delete
  window.addEventListener('keydown', e => {
    if (automationState.currentView !== 'studio') return;
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's') {
      e.preventDefault();
      saveActiveWorkflow();
    } else if ((e.key === 'Delete' || e.key === 'Backspace') && automationState.selectedNodeId) {
      if (document.activeElement && ['input', 'textarea'].includes(document.activeElement.tagName.toLowerCase())) return;
      e.preventDefault();
      deleteNode(automationState.selectedNodeId);
    }
  });
}

function zoomCanvas(delta) {
  automationState.zoom = Math.min(Math.max(0.4, automationState.zoom + delta), 2.0);
  const panWrap = document.getElementById('automation-canvas-pan-wrap');
  if (panWrap) {
    panWrap.style.transform = `translate(${automationState.panX}px, ${automationState.panY}px) scale(${automationState.zoom})`;
  }
}

function resetCanvasView() {
  automationState.zoom = 1.0;
  automationState.panX = 40;
  automationState.panY = 40;
  const panWrap = document.getElementById('automation-canvas-pan-wrap');
  if (panWrap) {
    panWrap.style.transform = `translate(${automationState.panX}px, ${automationState.panY}px) scale(${automationState.zoom})`;
  }
}
