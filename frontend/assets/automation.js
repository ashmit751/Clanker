/**
 * Clanker Visual Automation Workspace Controller (n8n-inspired).
 * Manages DAG workflow editor, pan/zoom canvas, SVG wire routing,
 * node drag & drop, configuration inspector, real-time execution engine,
 * and JSON import/export.
 */

const automationState = {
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
};

// ─── Initialization ─────────────────────────────────────────────────────────

async function initAutomation() {
  await loadAutomationWorkflows();
  setupCanvasEvents();
}

async function loadAutomationWorkflows() {
  try {
    const res = await fetch('/api/workflows');
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();
    automationState.workflows = data || [];
    renderWorkflowSelector();

    if (automationState.workflows.length > 0) {
      if (!automationState.currentWorkflow || !automationState.workflows.find(w => w.id === automationState.currentWorkflow.id)) {
        await selectWorkflow(automationState.workflows[0].id);
      } else {
        await selectWorkflow(automationState.currentWorkflow.id);
      }
    } else {
      // Prompt user or create starter workflow
      loadStarterWorkflowTemplate();
    }
  } catch (err) {
    console.error("Failed to load workflows:", err);
    showToast("Failed to load automation workflows", "error");
  }
}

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
  } catch (err) {
    console.error("Failed to fetch workflow details:", err);
    showToast("Failed to fetch workflow", "error");
  }
}

function setDirty(isDirty) {
  automationState.isDirty = isDirty;
  const badge = document.getElementById('workflow-unsaved-badge');
  if (badge) {
    badge.style.display = isDirty ? 'inline-block' : 'none';
  }
}

// ─── Canvas Rendering & SVG Wiring ──────────────────────────────────────────

function renderWorkflowCanvas() {
  const nodesLayer = document.getElementById('automation-nodes-layer');
  const svgLayer = document.getElementById('automation-svg-connections');
  const emptyHint = document.getElementById('canvas-empty-hint');
  const panWrap = document.getElementById('automation-canvas-pan-wrap');

  if (!nodesLayer || !svgLayer) return;

  const wf = automationState.currentWorkflow;
  if (!wf || !wf.nodes || wf.nodes.length === 0) {
    nodesLayer.innerHTML = '';
    // Preserve defs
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
  nodesLayer.innerHTML = wf.nodes.map(node => renderNodeHtml(node)).join('');

  // 2. Render SVG Wire Connections
  renderSvgConnections();
}

function getNodeIcon(type) {
  const icons = {
    manual_trigger: '⚡',
    data_input: '📝',
    set_variables: '🔧',
    condition: '🔀',
    text_transform: '🔄',
    local_ai_prompt: '🧠',
    http_request: '🌐',
    output_preview: '👁️',
    delay: '⏱️',
    file_op: '📁',
  };
  return icons[type] || '📦';
}

function getNodeSnippet(node) {
  const cfg = node.config || {};
  switch (node.type) {
    case 'manual_trigger':
      return 'Trigger: On Run Click';
    case 'data_input':
      return cfg.mode === 'json' ? 'Mode: JSON' : `Text: "${(cfg.value || '').substring(0, 20)}"`;
    case 'set_variables':
      return 'Variables context mapper';
    case 'condition':
      return `${cfg.field || 'text'} ${cfg.operator || 'equals'} "${cfg.value || ''}"`;
    case 'text_transform':
      return `Op: ${(cfg.operation || 'uppercase').toUpperCase()}`;
    case 'local_ai_prompt':
      return `Model: ${cfg.model || 'Default'} (${(cfg.prompt || '').substring(0, 20)}...)`;
    case 'http_request':
      return `${(cfg.method || 'GET')} ${cfg.url || 'https://...'}`;
    case 'output_preview':
      return 'Formatted Result Inspector';
    case 'delay':
      return `Pause: ${cfg.seconds || 1}s`;
    case 'file_op':
      return `${cfg.action || 'read'}: ${cfg.file_path || ''}`;
    default:
      return 'Ready';
  }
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
          <span class="wf-node-badge">${node.type.substring(0, 8)}</span>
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
    const isSrcCondition = srcNode.type === 'condition';

    // Source coordinate calculation
    const x1 = (srcNode.x || 100) + 230;
    let y1 = (srcNode.y || 100) + 40;
    if (isSrcCondition) {
      y1 = (srcNode.y || 100) + (srcPort === 'true' ? 38 : 64);
    }

    // Target coordinate calculation
    const x2 = tgtNode.x || 100;
    const y2 = (tgtNode.y || 100) + 40;

    // Bezier control points
    const dx = Math.max(Math.abs(x2 - x1) * 0.5, 40);
    const d = `M ${x1} ${y1} C ${x1 + dx} ${y1}, ${x2 - dx} ${y2}, ${x2} ${y2}`;

    let wireClass = 'workflow-wire';
    let marker = 'url(#arrowhead)';
    if (srcPort === 'true') {
      wireClass += ' wire-true';
      marker = 'url(#arrowhead-true)';
    } else if (srcPort === 'false') {
      wireClass += ' wire-false';
      marker = 'url(#arrowhead-false)';
    }

    if (automationState.activeRun) {
      const srcState = automationState.activeRun.node_states?.[srcNode.id];
      if (srcState && srcState.status === 'RUNNING') {
        wireClass += ' wire-active';
      }
    }

    svgContent += `
      <path d="${d}"
            class="${wireClass}"
            marker-end="${marker}"
            data-edge-index="${idx}"
            onclick="deleteEdge(${idx}, event)">
        <title>Click to delete connection</title>
      </path>
    `;
  });

  // Render in-progress connecting wire if user is dragging
  if (automationState.connectingPort) {
    const p = automationState.connectingPort;
    const x1 = p.x;
    const y1 = p.y;
    const x2 = p.currentX || x1;
    const y2 = p.currentY || y1;
    const dx = Math.max(Math.abs(x2 - x1) * 0.5, 30);
    const d = `M ${x1} ${y1} C ${x1 + dx} ${y1}, ${x2 - dx} ${y2}, ${x2} ${y2}`;
    svgContent += `<path d="${d}" class="workflow-wire" style="stroke:var(--cyan);stroke-dasharray:4;" />`;
  }

  svg.innerHTML = svgContent;
}

// ─── Interactive Canvas Events (Pan, Zoom, Drag, Connect) ───────────────────

function setupCanvasEvents() {
  const viewport = document.getElementById('automation-canvas-viewport');
  if (!viewport) return;

  viewport.addEventListener('mousedown', e => {
    // Only pan if clicking empty background (not on a node or port)
    if (e.target.closest('.wf-node') || e.target.closest('.wf-port') || e.target.closest('.workflow-wire')) {
      return;
    }
    automationState.isPanning = true;
    viewport.classList.add('panning');
    automationState.panStart = { x: e.clientX - automationState.panX, y: e.clientY - automationState.panY };
  });

  window.addEventListener('mousemove', e => {
    // 1. Viewport Pan
    if (automationState.isPanning) {
      automationState.panX = e.clientX - automationState.panStart.x;
      automationState.panY = e.clientY - automationState.panStart.y;
      const panWrap = document.getElementById('automation-canvas-pan-wrap');
      if (panWrap) {
        panWrap.style.transform = `translate(${automationState.panX}px, ${automationState.panY}px) scale(${automationState.zoom})`;
      }
      return;
    }

    // 2. Node Drag
    if (automationState.draggingNode) {
      const node = automationState.draggingNode;
      const panWrap = document.getElementById('automation-canvas-pan-wrap');
      const rect = panWrap.getBoundingClientRect();
      const newX = Math.round((e.clientX - rect.left) / automationState.zoom - automationState.dragOffset.x);
      const newY = Math.round((e.clientY - rect.top) / automationState.zoom - automationState.dragOffset.y);
      node.x = Math.max(10, newX);
      node.y = Math.max(10, newY);

      const el = document.getElementById(`wf-node-${node.id}`);
      if (el) {
        el.style.left = `${node.x}px`;
        el.style.top = `${node.y}px`;
      }
      renderSvgConnections();
      setDirty(true);
      return;
    }

    // 3. Port Wire Drag
    if (automationState.connectingPort) {
      const panWrap = document.getElementById('automation-canvas-pan-wrap');
      const rect = panWrap.getBoundingClientRect();
      automationState.connectingPort.currentX = (e.clientX - rect.left) / automationState.zoom;
      automationState.connectingPort.currentY = (e.clientY - rect.top) / automationState.zoom;
      renderSvgConnections();
    }
  });

  window.addEventListener('mouseup', () => {
    if (automationState.isPanning) {
      automationState.isPanning = false;
      viewport.classList.remove('panning');
    }
    if (automationState.draggingNode) {
      automationState.draggingNode = null;
    }
    if (automationState.connectingPort) {
      automationState.connectingPort = null;
      renderSvgConnections();
    }
  });

  viewport.addEventListener('wheel', e => {
    e.preventDefault();
    const delta = e.deltaY > 0 ? -0.05 : 0.05;
    zoomCanvas(delta);
  }, { passive: false });
}

function zoomCanvas(delta) {
  const newZoom = Math.min(Math.max(automationState.zoom + delta, 0.4), 2.0);
  automationState.zoom = Math.round(newZoom * 100) / 100;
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

// ─── Port Drag & Wire Connection Handlers ───────────────────────────────────

function onPortMouseDown(e, nodeId, portType, portName) {
  e.stopPropagation();
  e.preventDefault();

  const wf = automationState.currentWorkflow;
  if (!wf) return;

  const node = wf.nodes.find(n => n.id === nodeId);
  if (!node) return;

  const x1 = (node.x || 100) + 230;
  let y1 = (node.y || 100) + 40;
  if (node.type === 'condition') {
    y1 = (node.y || 100) + (portName === 'true' ? 38 : 64);
  }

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

  // Cannot connect to itself
  if (sourceNodeId === targetNodeId) {
    showToast("Cannot connect a node to itself", "warning");
    automationState.connectingPort = null;
    renderSvgConnections();
    return;
  }

  const wf = automationState.currentWorkflow;
  if (!wf) return;

  // Check if connection already exists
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

  // Add new edge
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
  showToast("Nodes connected successfully", "success");
}

function deleteEdge(edgeIndex, e) {
  if (e) e.stopPropagation();
  const wf = automationState.currentWorkflow;
  if (!wf || !wf.edges || !wf.edges[edgeIndex]) return;

  if (confirm("Disconnect these nodes?")) {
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

  // Setup dragging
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

  // Update UI selection classes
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

  // Default coordinates if not dropped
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
    case 'data_input':
      return { mode: 'text', value: 'Hello Clanker Automation' };
    case 'set_variables':
      return { variables: { message: '{{$input.text}}', processed: true } };
    case 'condition':
      return { field: 'text', operator: 'contains', value: 'Hello' };
    case 'text_transform':
      return { operation: 'uppercase' };
    case 'local_ai_prompt':
      return { model: 'qwen2.5-coder:1.5b', prompt: 'Summarize the following text in 5 words:\n{{$input.text}}', temperature: 0.7 };
    case 'http_request':
      return { method: 'GET', url: 'https://httpbin.org/get', timeout: 10 };
    case 'output_preview':
      return { format: 'pretty' };
    case 'delay':
      return { seconds: 1.0 };
    case 'file_op':
      return { action: 'read', file_path: 'README.md', allow_write: false };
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

// ─── Drag & Drop from Palette to Canvas ─────────────────────────────────────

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

// ─── Auto Arrange Nodes (Topological Layout) ────────────────────────────────

function autoArrangeWorkflowNodes() {
  const wf = automationState.currentWorkflow;
  if (!wf || !wf.nodes || wf.nodes.length === 0) return;

  const nodes = wf.nodes;
  const edges = wf.edges || [];

  // Compute in-degrees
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

  // Assign horizontal ranks (columns)
  const ranks = {};
  let currentRank = 0;
  let queue = nodes.filter(n => inDegree[n.id] === 0).map(n => n.id);

  if (queue.length === 0) {
    // If cycle or no clear root, start with first node
    queue = [nodes[0].id];
  }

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

  // Group nodes by rank
  const rankGroups = {};
  nodes.forEach(n => {
    const r = ranks[n.id] || 0;
    if (!rankGroups[r]) rankGroups[r] = [];
    rankGroups[r].push(n);
  });

  // Layout coordinates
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

// ─── Inspector: Node Configuration & Output Debugger ────────────────────────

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

  // Tab 1: Config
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

  // Tab 2: Output Debug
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
  let fieldsHtml = '';

  // Common: Node Label
  fieldsHtml += `
    <div class="inspector-row">
      <label class="inspector-label">BLOCK LABEL</label>
      <input type="text" class="inspector-input" value="${escapeHtml(node.label || '')}" oninput="updateNodeLabel('${node.id}', this.value)" />
    </div>
  `;

  // Type specific forms
  switch (node.type) {
    case 'manual_trigger':
      fieldsHtml += `
        <div style="font-size:11.5px;color:var(--text-muted);padding:8px 0;">
          This block initiates the workflow execution when the user clicks <strong>Run Workflow</strong>.
        </div>
      `;
      break;

    case 'data_input':
      fieldsHtml += `
        <div class="inspector-row">
          <label class="inspector-label">INPUT MODE</label>
          <select class="inspector-select" onchange="updateNodeConfig('${node.id}', 'mode', this.value); renderInspector();">
            <option value="text" ${cfg.mode !== 'json' ? 'selected' : ''}>Plain Text</option>
            <option value="json" ${cfg.mode === 'json' ? 'selected' : ''}>Structured JSON</option>
          </select>
        </div>
        <div class="inspector-row">
          <label class="inspector-label">PAYLOAD DATA</label>
          <textarea class="inspector-textarea" rows="6" oninput="updateNodeConfig('${node.id}', 'value', this.value)">${escapeHtml(typeof cfg.value === 'object' ? JSON.stringify(cfg.value, null, 2) : (cfg.value || ''))}</textarea>
        </div>
      `;
      break;

    case 'set_variables':
      fieldsHtml += `
        <div class="inspector-row">
          <label class="inspector-label">VARIABLES (JSON OBJECT)</label>
          <div style="font-size:10px;color:var(--text-muted);margin-bottom:4px">Use <code>{{$input.text}}</code> or <code>{{$input.field}}</code></div>
          <textarea class="inspector-textarea" rows="6" oninput="updateNodeConfigJson('${node.id}', 'variables', this.value)">${escapeHtml(JSON.stringify(cfg.variables || {}, null, 2))}</textarea>
        </div>
      `;
      break;

    case 'condition':
      fieldsHtml += `
        <div class="inspector-row">
          <label class="inspector-label">EVALUATE FIELD</label>
          <input type="text" class="inspector-input" value="${escapeHtml(cfg.field || 'text')}" placeholder="e.g. text or data.status" oninput="updateNodeConfig('${node.id}', 'field', this.value)" />
        </div>
        <div class="inspector-row">
          <label class="inspector-label">OPERATOR</label>
          <select class="inspector-select" onchange="updateNodeConfig('${node.id}', 'operator', this.value)">
            <option value="equals" ${cfg.operator === 'equals' ? 'selected' : ''}>Equals (case-insensitive)</option>
            <option value="not_equals" ${cfg.operator === 'not_equals' ? 'selected' : ''}>Not Equals</option>
            <option value="contains" ${cfg.operator === 'contains' ? 'selected' : ''}>Contains</option>
            <option value="not_contains" ${cfg.operator === 'not_contains' ? 'selected' : ''}>Does Not Contain</option>
            <option value="greater_than" ${cfg.operator === 'greater_than' ? 'selected' : ''}>Greater Than</option>
            <option value="less_than" ${cfg.operator === 'less_than' ? 'selected' : ''}>Less Than</option>
            <option value="is_empty" ${cfg.operator === 'is_empty' ? 'selected' : ''}>Is Empty</option>
            <option value="is_not_empty" ${cfg.operator === 'is_not_empty' ? 'selected' : ''}>Is Not Empty</option>
          </select>
        </div>
        <div class="inspector-row">
          <label class="inspector-label">COMPARE WITH VALUE</label>
          <input type="text" class="inspector-input" value="${escapeHtml(cfg.value || '')}" placeholder="Target value..." oninput="updateNodeConfig('${node.id}', 'value', this.value)" />
        </div>
        <div style="font-size:10.5px;color:var(--text-muted);margin-top:6px">
          Routes token to green <strong style="color:var(--green)">TRUE</strong> or red <strong style="color:var(--red)">FALSE</strong> output port.
        </div>
      `;
      break;

    case 'text_transform':
      fieldsHtml += `
        <div class="inspector-row">
          <label class="inspector-label">TRANSFORM OPERATION</label>
          <select class="inspector-select" onchange="updateNodeConfig('${node.id}', 'operation', this.value); renderInspector();">
            <option value="uppercase" ${cfg.operation === 'uppercase' ? 'selected' : ''}>Uppercase (ALL CAPS)</option>
            <option value="lowercase" ${cfg.operation === 'lowercase' ? 'selected' : ''}>Lowercase (all small)</option>
            <option value="trim" ${cfg.operation === 'trim' ? 'selected' : ''}>Trim Whitespace</option>
            <option value="replace" ${cfg.operation === 'replace' ? 'selected' : ''}>Find & Replace</option>
            <option value="prefix" ${cfg.operation === 'prefix' ? 'selected' : ''}>Add Prefix</option>
            <option value="suffix" ${cfg.operation === 'suffix' ? 'selected' : ''}>Add Suffix</option>
            <option value="json_stringify" ${cfg.operation === 'json_stringify' ? 'selected' : ''}>JSON Stringify</option>
            <option value="json_parse" ${cfg.operation === 'json_parse' ? 'selected' : ''}>JSON Parse</option>
          </select>
        </div>
      `;
      if (cfg.operation === 'replace') {
        fieldsHtml += `
          <div class="inspector-row">
            <label class="inspector-label">FIND STRING</label>
            <input type="text" class="inspector-input" value="${escapeHtml(cfg.find || '')}" oninput="updateNodeConfig('${node.id}', 'find', this.value)" />
          </div>
          <div class="inspector-row">
            <label class="inspector-label">REPLACE WITH</label>
            <input type="text" class="inspector-input" value="${escapeHtml(cfg.replace || '')}" oninput="updateNodeConfig('${node.id}', 'replace', this.value)" />
          </div>
        `;
      } else if (cfg.operation === 'prefix') {
        fieldsHtml += `
          <div class="inspector-row">
            <label class="inspector-label">PREFIX STRING</label>
            <input type="text" class="inspector-input" value="${escapeHtml(cfg.prefix || '')}" oninput="updateNodeConfig('${node.id}', 'prefix', this.value)" />
          </div>
        `;
      } else if (cfg.operation === 'suffix') {
        fieldsHtml += `
          <div class="inspector-row">
            <label class="inspector-label">SUFFIX STRING</label>
            <input type="text" class="inspector-input" value="${escapeHtml(cfg.suffix || '')}" oninput="updateNodeConfig('${node.id}', 'suffix', this.value)" />
          </div>
        `;
      }
      break;

    case 'local_ai_prompt':
      fieldsHtml += `
        <div class="inspector-row">
          <label class="inspector-label">LOCAL AI MODEL</label>
          <input type="text" class="inspector-input" value="${escapeHtml(cfg.model || 'qwen2.5-coder:1.5b')}" placeholder="e.g. qwen2.5-coder:1.5b" oninput="updateNodeConfig('${node.id}', 'model', this.value)" />
        </div>
        <div class="inspector-row">
          <label class="inspector-label">PROMPT TEMPLATE</label>
          <div style="font-size:10px;color:var(--text-muted);margin-bottom:4px">Use <code>{{$input.text}}</code> to inject upstream payload</div>
          <textarea class="inspector-textarea" rows="6" oninput="updateNodeConfig('${node.id}', 'prompt', this.value)">${escapeHtml(cfg.prompt || '')}</textarea>
        </div>
        <div class="inspector-row">
          <label class="inspector-label">TEMPERATURE (0.0 - 1.0)</label>
          <input type="number" class="inspector-input" min="0" max="1" step="0.1" value="${cfg.temperature !== undefined ? cfg.temperature : 0.7}" oninput="updateNodeConfig('${node.id}', 'temperature', parseFloat(this.value))" />
        </div>
      `;
      break;

    case 'http_request':
      fieldsHtml += `
        <div class="inspector-row">
          <label class="inspector-label">HTTP METHOD</label>
          <select class="inspector-select" onchange="updateNodeConfig('${node.id}', 'method', this.value)">
            <option value="GET" ${cfg.method === 'GET' ? 'selected' : ''}>GET</option>
            <option value="POST" ${cfg.method === 'POST' ? 'selected' : ''}>POST</option>
            <option value="PUT" ${cfg.method === 'PUT' ? 'selected' : ''}>PUT</option>
            <option value="DELETE" ${cfg.method === 'DELETE' ? 'selected' : ''}>DELETE</option>
          </select>
        </div>
        <div class="inspector-row">
          <label class="inspector-label">REQUEST URL</label>
          <input type="text" class="inspector-input" value="${escapeHtml(cfg.url || '')}" placeholder="https://api.example.com/data" oninput="updateNodeConfig('${node.id}', 'url', this.value)" />
        </div>
        <div class="inspector-row">
          <label class="inspector-label">TIMEOUT (SECONDS)</label>
          <input type="number" class="inspector-input" min="1" max="30" value="${cfg.timeout || 10}" oninput="updateNodeConfig('${node.id}', 'timeout', parseFloat(this.value))" />
        </div>
        <div class="inspector-row">
          <label class="inspector-label">REQUEST BODY (OPTIONAL)</label>
          <textarea class="inspector-textarea" rows="4" placeholder="JSON or string payload..." oninput="updateNodeConfig('${node.id}', 'body', this.value)">${escapeHtml(cfg.body || '')}</textarea>
        </div>
      `;
      break;

    case 'delay':
      fieldsHtml += `
        <div class="inspector-row">
          <label class="inspector-label">PAUSE DURATION (SECONDS)</label>
          <input type="number" class="inspector-input" min="0.1" max="60" step="0.5" value="${cfg.seconds || 1.0}" oninput="updateNodeConfig('${node.id}', 'seconds', parseFloat(this.value))" />
        </div>
      `;
      break;

    case 'file_op':
      fieldsHtml += `
        <div class="inspector-row">
          <label class="inspector-label">FILE ACTION</label>
          <select class="inspector-select" onchange="updateNodeConfig('${node.id}', 'action', this.value)">
            <option value="read" ${cfg.action === 'read' ? 'selected' : ''}>Read File</option>
            <option value="write" ${cfg.action === 'write' ? 'selected' : ''}>Write File</option>
          </select>
        </div>
        <div class="inspector-row">
          <label class="inspector-label">RELATIVE WORKSPACE PATH</label>
          <input type="text" class="inspector-input" value="${escapeHtml(cfg.file_path || '')}" placeholder="e.g. data/results.txt" oninput="updateNodeConfig('${node.id}', 'file_path', this.value)" />
        </div>
        <div class="inspector-row">
          <label style="display:flex;align-items:center;gap:6px;font-size:11px;color:var(--text-bright);cursor:pointer">
            <input type="checkbox" ${cfg.allow_write ? 'checked' : ''} onchange="updateNodeConfig('${node.id}', 'allow_write', this.checked)" />
            Enable Explicit File Write Permission
          </label>
        </div>
      `;
      break;

    case 'output_preview':
      fieldsHtml += `
        <div style="font-size:11.5px;color:var(--text-muted);padding:8px 0;">
          This block captures all incoming upstream data and displays it clearly in the <strong>OUTPUT</strong> inspector tab during workflow execution.
        </div>
      `;
      break;
  }

  return fieldsHtml;
}

function renderNodeDebugViewer(node, runState) {
  const isErr = runState.status === 'FAILED';
  const isSkipped = runState.status === 'SKIPPED';
  const statusColor = isErr ? 'var(--red)' : (isSkipped ? 'var(--text-muted)' : 'var(--green)');

  return `
    <div style="display:flex;flex-direction:column;gap:10px">
      <!-- State Header -->
      <div style="background:rgba(255,255,255,0.02);border:1px solid rgba(255,255,255,0.06);padding:10px;border-radius:3px">
        <div style="display:flex;justify-content:space-between;align-items:center">
          <span style="font-family:var(--font-mono);font-size:11px;font-weight:700;color:${statusColor}">${runState.status}</span>
          <span style="font-family:var(--font-mono);font-size:10px;color:var(--text-muted)">${runState.duration_ms ? runState.duration_ms + 'ms' : '-'}</span>
        </div>
        <div style="font-size:10px;color:var(--text-muted);margin-top:4px">
          Started: ${runState.started_at ? new Date(runState.started_at).toLocaleTimeString() : '-'}
        </div>
      </div>

      <!-- Error Message Banner if Failed -->
      ${runState.error ? `
        <div style="background:rgba(255,51,102,0.1);border:1px solid var(--red);padding:10px;border-radius:3px;color:var(--red);font-family:var(--font-mono);font-size:11px;word-break:break-all">
          <strong>ERROR:</strong> ${escapeHtml(runState.error)}
        </div>
      ` : ''}

      <!-- Inputs Payload -->
      <div class="inspector-row">
        <label class="inspector-label">INCOMING INPUTS</label>
        <pre class="inspector-textarea" style="max-height:160px;overflow-y:auto;white-space:pre-wrap;font-size:10.5px">${escapeHtml(JSON.stringify(runState.inputs || {}, null, 2))}</pre>
      </div>

      <!-- Outputs Payload -->
      <div class="inspector-row">
        <label class="inspector-label">PRODUCED OUTPUTS</label>
        <pre class="inspector-textarea" style="max-height:220px;overflow-y:auto;white-space:pre-wrap;font-size:10.5px;color:var(--cyan)">${escapeHtml(JSON.stringify(runState.outputs || {}, null, 2))}</pre>
      </div>
    </div>
  `;
}

function updateNodeLabel(nodeId, newLabel) {
  const wf = automationState.currentWorkflow;
  const node = wf?.nodes.find(n => n.id === nodeId);
  if (node) {
    node.label = newLabel;
    const labelEl = document.querySelector(`#wf-node-${nodeId} .wf-node-label`);
    if (labelEl) labelEl.textContent = newLabel;
    setDirty(true);
  }
}

function updateNodeConfig(nodeId, key, value) {
  const wf = automationState.currentWorkflow;
  const node = wf?.nodes.find(n => n.id === nodeId);
  if (node) {
    if (!node.config) node.config = {};
    node.config[key] = value;
    const snippetEl = document.querySelector(`#wf-node-${nodeId} .wf-node-snippet`);
    if (snippetEl) snippetEl.textContent = getNodeSnippet(node);
    setDirty(true);
  }
}

function updateNodeConfigJson(nodeId, key, rawJson) {
  try {
    const parsed = JSON.parse(rawJson);
    updateNodeConfig(nodeId, key, parsed);
  } catch (e) {
    // Keep raw string while user types
    updateNodeConfig(nodeId, key, rawJson);
  }
}

// ─── Execution Controller: Run & Cancel ─────────────────────────────────────

async function triggerWorkflowRun() {
  const wf = automationState.currentWorkflow;
  if (!wf) {
    showToast("No active workflow to execute", "warning");
    return;
  }

  // Auto-save if dirty before running
  if (automationState.isDirty) {
    await saveActiveWorkflow();
  }

  updateWorkflowRunStatus('RUNNING', 'var(--cyan)');
  const runBtn = document.getElementById('btn-run-workflow');
  const stopBtn = document.getElementById('btn-stop-workflow');
  if (runBtn) runBtn.style.display = 'none';
  if (stopBtn) stopBtn.style.display = 'inline-flex';

  // Mark all nodes visually as PENDING
  document.querySelectorAll('.wf-node').forEach(el => {
    el.className = el.className.replace(/\bnode-\w+/g, '');
    el.classList.add('node-pending');
  });

  try {
    const res = await fetch(`/api/workflows/${wf.id}/run`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ trigger_type: 'manual' }),
    });

    const data = await res.json();
    automationState.activeRun = data;

    if (data.status === 'SUCCEEDED') {
      updateWorkflowRunStatus('SUCCEEDED', 'var(--green)');
      showToast(`Workflow completed successfully in ${data.total_duration_ms}ms`, 'success');
    } else if (data.status === 'CANCELLED') {
      updateWorkflowRunStatus('CANCELLED', 'var(--text-muted)');
      showToast('Workflow run cancelled', 'info');
    } else {
      updateWorkflowRunStatus('FAILED', 'var(--red)');
      showToast(`Workflow failed: ${data.error || 'Execution error'}`, 'error');
    }

    renderWorkflowCanvas();
    renderInspector();
    loadWorkflowRunsHistory();

  } catch (err) {
    console.error("Workflow execution failed:", err);
    updateWorkflowRunStatus('FAILED', 'var(--red)');
    showToast(`Execution request error: ${err.message}`, 'error');
  } finally {
    if (runBtn) runBtn.style.display = 'inline-flex';
    if (stopBtn) stopBtn.style.display = 'none';
  }
}

async function stopActiveWorkflowRun() {
  const wf = automationState.currentWorkflow;
  const run = automationState.activeRun;
  if (!wf || !run || !run.run_id) return;

  try {
    const res = await fetch(`/api/workflows/${wf.id}/cancel/${run.run_id}`, { method: 'POST' });
    const data = await res.json();
    if (data.cancelled) {
      showToast("Cancellation signal sent to workflow engine", "info");
    }
  } catch (err) {
    console.error("Cancellation error:", err);
  }
}

function updateWorkflowRunStatus(statusText, color) {
  const pill = document.getElementById('workflow-run-status-pill');
  const text = document.getElementById('workflow-status-text');
  const dot = document.getElementById('workflow-status-dot');

  if (text) text.textContent = statusText;
  if (pill) {
    pill.className = `workflow-status-badge status-${statusText.toLowerCase()}`;
  }
  if (dot) dot.style.background = color;
}

// ─── Execution History Panel ────────────────────────────────────────────────

async function loadWorkflowRunsHistory() {
  const listEl = document.getElementById('inspector-runs-list');
  const wf = automationState.currentWorkflow;
  if (!listEl || !wf) return;

  try {
    const res = await fetch(`/api/workflows/${wf.id}/runs?limit=15`);
    if (!res.ok) return;
    const runs = await res.json();

    if (!runs || runs.length === 0) {
      listEl.innerHTML = '<div class="empty-state">NO EXECUTION RUNS YET</div>';
      return;
    }

    listEl.innerHTML = runs.map(run => {
      const isOk = run.status === 'SUCCEEDED';
      const isErr = run.status === 'FAILED';
      const color = isOk ? 'var(--green)' : (isErr ? 'var(--red)' : 'var(--cyan)');
      const isActive = automationState.activeRun && automationState.activeRun.id === run.id;

      return `
        <div class="run-history-card ${isActive ? 'active' : ''}" onclick="inspectPastRun('${run.id}')">
          <div style="display:flex;justify-content:space-between;align-items:center">
            <span style="font-family:var(--font-mono);font-size:11px;font-weight:700;color:${color}">${run.status}</span>
            <span style="font-family:var(--font-mono);font-size:10px;color:var(--text-muted)">${run.started_at ? new Date(run.started_at).toLocaleTimeString() : ''}</span>
          </div>
          <div style="font-size:10.5px;color:var(--text-bright);margin-top:4px">
            Trigger: ${run.trigger_type}
          </div>
          ${run.error ? `<div style="font-size:9.5px;color:var(--red);margin-top:2px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${escapeHtml(run.error)}</div>` : ''}
        </div>
      `;
    }).join('');
  } catch (err) {
    console.error("Failed to load runs history:", err);
  }
}

async function inspectPastRun(runId) {
  try {
    const res = await fetch(`/api/workflows/runs/${runId}`);
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const run = await res.json();
    automationState.activeRun = run;
    renderWorkflowCanvas();
    renderInspector();
    loadWorkflowRunsHistory();
    showToast(`Loaded run results from ${new Date(run.started_at).toLocaleTimeString()}`, "info");
  } catch (err) {
    console.error("Failed to load run details:", err);
  }
}

// ─── Save, Create, Rename, Delete Workflows ─────────────────────────────────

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
    console.error("Save workflow failed:", err);
    showToast("Failed to save workflow", "error");
  }
}

function openNewWorkflowModal() {
  const nameInput = document.getElementById('new-wf-name-input');
  const descInput = document.getElementById('new-wf-desc-input');
  if (nameInput) nameInput.value = '';
  if (descInput) descInput.value = '';
  openModal('modal-new-workflow');
  setTimeout(() => nameInput?.focus(), 100);
}

async function confirmCreateNewWorkflow() {
  const nameInput = document.getElementById('new-wf-name-input');
  const descInput = document.getElementById('new-wf-desc-input');
  const name = nameInput?.value.trim();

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
        description: descInput?.value.trim() || '',
        nodes: [
          { id: `manual_trigger_${Date.now()}`, type: 'manual_trigger', label: 'Manual Trigger', x: 80, y: 120, config: {} }
        ],
        edges: [],
        settings: { failure_policy: 'stop_on_failure', timeout_seconds: 300 },
      }),
    });

    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const newWf = await res.json();
    closeModal('modal-new-workflow');
    automationState.workflows.unshift(newWf);
    await selectWorkflow(newWf.id);
    showToast(`Created workflow "${name}"`, "success");
  } catch (err) {
    console.error("Failed to create workflow:", err);
    showToast("Failed to create workflow", "error");
  }
}

async function renameCurrentWorkflowPrompt() {
  const wf = automationState.currentWorkflow;
  if (!wf) return;

  const newName = prompt("Enter new workflow name:", wf.name);
  if (!newName || !newName.trim() || newName.trim() === wf.name) return;

  wf.name = newName.trim();
  await saveActiveWorkflow();
  renderWorkflowSelector();
}

async function deleteCurrentWorkflowPrompt() {
  const wf = automationState.currentWorkflow;
  if (!wf) return;

  if (!confirm(`Are you sure you want to permanently delete workflow "${wf.name}"?`)) return;

  try {
    const res = await fetch(`/api/workflows/${wf.id}`, { method: 'DELETE' });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    showToast(`Workflow "${wf.name}" deleted`, "info");
    automationState.currentWorkflow = null;
    await loadAutomationWorkflows();
  } catch (err) {
    console.error("Failed to delete workflow:", err);
    showToast("Failed to delete workflow", "error");
  }
}

// ─── Import & Export JSON ───────────────────────────────────────────────────

function exportWorkflowJson() {
  const wf = automationState.currentWorkflow;
  if (!wf) {
    showToast("No active workflow to export", "warning");
    return;
  }

  const exportData = {
    clanker_workflow_schema: 1,
    exported_at: new Date().toISOString(),
    name: wf.name,
    description: wf.description,
    nodes: wf.nodes,
    edges: wf.edges,
    settings: wf.settings,
  };

  const blob = new Blob([JSON.stringify(exportData, null, 2)], { type: 'application/json' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = `${wf.name.toLowerCase().replace(/[^a-z0-9_-]/g, '_')}_workflow.json`;
  a.click();
  URL.revokeObjectURL(url);
  showToast("Workflow JSON exported", "success");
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
    const parsed = JSON.parse(text);

    const res = await fetch('/api/workflows/import', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(parsed),
    });

    if (!res.ok) {
      const errData = await res.json();
      throw new Error(errData.detail || `HTTP ${res.status}`);
    }

    const importedWf = await res.json();
    automationState.workflows.unshift(importedWf);
    await selectWorkflow(importedWf.id);
    showToast(`Successfully imported "${importedWf.name}"`, "success");
  } catch (err) {
    console.error("Failed to import workflow JSON:", err);
    showToast(`Invalid workflow JSON: ${err.message}`, "error");
  } finally {
    event.target.value = '';
  }
}

// ─── Starter Templates ──────────────────────────────────────────────────────

async function loadStarterWorkflowTemplate() {
  try {
    const res = await fetch('/api/workflows', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        name: 'Starter: AI Text Pipeline',
        description: 'Demonstrates Manual Trigger, Data Input, Local AI Prompt, and Output Preview.',
        nodes: [
          {
            id: 'node_trigger',
            type: 'manual_trigger',
            label: 'Start Execution',
            x: 80,
            y: 120,
            config: {},
          },
          {
            id: 'node_input',
            type: 'data_input',
            label: 'Input Message',
            x: 360,
            y: 120,
            config: { mode: 'text', value: 'Clanker local automation is operational and fast.' },
          },
          {
            id: 'node_transform',
            type: 'text_transform',
            label: 'Uppercase Converter',
            x: 640,
            y: 120,
            config: { operation: 'uppercase' },
          },
          {
            id: 'node_preview',
            type: 'output_preview',
            label: 'Inspection Preview',
            x: 920,
            y: 120,
            config: {},
          },
        ],
        edges: [
          { id: 'edge_1', source_node: 'node_trigger', source_port: 'out', target_node: 'node_input', target_port: 'in' },
          { id: 'edge_2', source_node: 'node_input', source_port: 'out', target_node: 'node_transform', target_port: 'in' },
          { id: 'edge_3', source_node: 'node_transform', source_port: 'out', target_node: 'node_preview', target_port: 'in' },
        ],
        settings: { failure_policy: 'stop_on_failure', timeout_seconds: 300 },
      }),
    });

    if (res.ok) {
      const wf = await res.json();
      automationState.workflows.unshift(wf);
      await selectWorkflow(wf.id);
      showToast("Loaded starter automation workflow", "success");
    }
  } catch (err) {
    console.error("Failed to create starter template:", err);
  }
}

function filterPaletteNodes(query) {
  const q = (query || '').toLowerCase().trim();
  document.querySelectorAll('.palette-node-item').forEach(el => {
    const text = el.textContent.toLowerCase();
    el.style.display = text.includes(q) ? 'flex' : 'none';
  });
}
