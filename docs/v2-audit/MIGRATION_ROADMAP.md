# Clanker V2 — Phased Migration Roadmap & Reuse Inventory

> **Constraint Note**: Per audit rules, **no arbitrary calendar dates** are assigned. Each phase defines concrete dependencies, deliverables, risks, acceptance criteria, and engineering complexity.

---

## 1. What Must NOT Be Rebuilt (Preservation Inventory)

These existing V1 assets represent verified engineering value and data; migrating them cleanly via adapters/MCP saves months of rework and eliminates regression risk:

| Asset Category | Exact Repository Assets to Preserve | Why It Must Be Reused |
|---|---|---|
| **Frontend UI & Styling** | [`frontend/index.html`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/frontend/index.html), [`minimal-mode.css`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/frontend/assets/minimal-mode.css), [`documents.js`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/frontend/assets/documents.js), [`automation.js`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/frontend/assets/automation.js), and modularized slices of [`app.js`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/frontend/assets/app.js) | DSH `apps/web` has no Monaco IDE, no ConPTY xterm drawer, no Obsidian ambient graph canvas, no touch-sensing minimal input, no Document page viewer, and no AutoClank DAG editor. |
| **User Databases & Obsidian Vault** | `data/clanker.db` (conversations, tasks, projects, reminders, workflows, structured memories) & user's Obsidian Brain (`E:/vault/Clanker Brain`, [`obsidian_vault_service.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/services/obsidian_vault_service.py), [`brain_lifecycle_service.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/services/brain_lifecycle_service.py)) | DSH provides zero native Obsidian or semantic Vault indexing; `00 - Core` RBAC and 1-hop wikilink graph retrieval are already tailored to the user. |
| **Document Intelligence Stack** | [`document_parser_service.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/services/document_parser_service.py), [`document_retrieval_service.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/services/document_retrieval_service.py), [`document_routes.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/routes/document_routes.py) | Local PyMuPDF + RapidOCR + DOCX/XLSX/PPTX/CSV + FTS5 + 384-dim vectors + prompt-injection sanitizer + `#page=N` viewer has no equivalent in DSH (`office-kit` is LibreOffice rendering only). |
| **IDE, Terminal & Preview** | [`workspace_service.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/services/workspace_service.py), [`project_adapter_service.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/services/project_adapter_service.py), [`terminal_service.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/services/terminal_service.py) (`pywinpty`), [`git_service.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/services/git_service.py), [`github_service.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/services/github_service.py) | Battle-tested Windows path containment, SHA-256 conflict detection, `.clanker_checkpoints`, ConPTY WebSocket PTY, and multi-stack localhost preview server probing. |
| **Clanker Forge** | [`clanker-forge/`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/clanker-forge/README.md) (`repos.yaml`, ChromaDB + BM25 RRF retriever, `sandbox/runner.py`, role prompts, 15 eval tasks) | Solves 7B/8B model hallucination via 20 curated permissively licensed repos and real Python/JS sandbox checks; only needs to be wired via MCP/HTTP instead of remaining isolated. |
| **Automation & Channels** | [`workflow_engine.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/services/workflow_engine.py), [`workflow_scheduler.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/services/workflow_scheduler.py), [`n8n_service.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/services/n8n_service.py), [`publishing_service.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/services/publishing_service.py) | AutoClank 30+ node DAG execution, human approval pause gates, n8n daemon proxy, and creator channel manifests (`config/channels.json`). |
| **Hardware, Ollama VRAM & Voice** | [`ollama_service.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/services/ollama_service.py), [`hardware_service.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/services/hardware_service.py), [`model_setup_service.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/services/model_setup_service.py), [`tts_service.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/services/tts_service.py) | Provides RTX 5060 8GB VRAM single-resident eviction, SSE `ollama pull`, GPU/RAM telemetry, and free Edge neural TTS. |
| **Test Infrastructure** | Passing baseline suites in [`tests/`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/tests/__init__.py) and [`clanker-forge/tests/`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/clanker-forge/tests/test_chunker.py) | Protects Obsidian Brain, Document Intelligence, Workspace, Unified UX flows, and Forge retrieval during migration. |

---

## 2. Phased Migration Plan

### Phase 0 — Baseline Cleanup & Preparation
- **Dependencies**: Completed V2 Audit documents (this blueprint).
- **Deliverables**:
  - Tag/branch V1 stable baseline in git and snapshot `data/clanker.db` + `.env`.
  - Repair the 4 existing pytest failures (`test_document_intelligence.py::test_11` test DB isolation; `test_clanker_ide_sprint_acceptance.py::test_03/04/07` fixture isolation).
  - Fix minor V1 hygiene defects: duplicate `/api/references/search` route in `reference_routes.py`, missing packages in `requirements.txt` (`psutil`, `ddgs`, `beautifulsoup4`, `numpy`), replace deprecated `@app.on_event` in `app/main.py` with `lifespan`, and remove dead files (`src/landing-page/index.html`, unused `package.json`).
  - Document exact V1 SSE event schema used by `frontend/assets/app.js`.
- **Risks**: Unintended side effects if test isolation alters production `data/clanker.db` pathing.
- **Acceptance Criteria**:
  1. 100% of unit/integration tests in `tests/` and `clanker-forge/tests/` pass cleanly against isolated temp DBs.
  2. Git tag `v1-baseline` created; rollback script verified.
- **Estimated Complexity**: Low.

---

### Phase 1 — DeepSeek Harness Runtime Prototype (Isolated Sandbox)
- **Dependencies**: Phase 0; Node.js `>=24.22.3` (or `deepseek-harness-sdk-runtime` Python wheel) installed alongside V1.
- **Deliverables**:
  - Provision an isolated DSH home (e.g. `data/dsh_home`) and custom `clanker-sdk` profile layering over `@deepseek-ai/dsh-base`.
  - Explicit privacy patch disabling `session-log-deepseek` and setting `DSH_TELEMETRY_DISABLED=1`.
  - Configure `dsh-llm-pi-ai` provider route pointing at Clanker's local Ollama OpenAI proxy (`http://127.0.0.1:7842/api/ollama/v1`, dummy key) testing both `qwen3:8b` and `qwen2.5-coder:7b`.
  - Benchmark DSH cold boot time, per-turn steady RAM/CPU overhead, streaming TTFT, and `@deepseek-ai/dsh-sandbox-windows-acl` confinement on Windows 10.
- **Risks**: `llm-pi-ai` tool-calling formatting issues with 7B/8B Ollama models; Win10 ACL edge cases on spaces in paths (`Clanker Brain`) or Node 24/win32 binary availability.
- **Acceptance Criteria**:
  1. Standalone prototype executes a multi-turn chat, a `read`/`write` workspace-confined edit, and a `pwsh-sandbox` command via `qwen2.5-coder:7b` with zero cloud network egress.
  2. Node runtime steady RSS remains `<= 400 MB` and idle VRAM impact is `0 MB`.
- **Estimated Complexity**: Medium.

---

### Phase 2 — Clanker Gateway & Async Runtime Bridge
- **Dependencies**: Phase 1 passing offline & Windows ACL tests.
- **Deliverables**:
  - Implement `Clanker Ollama Proxy` route inside FastAPI enforcing `_ensure_vram_headroom` + `num_ctx` + `telemetry_service`.
  - Build `GatewayAgentBridge` (FastAPI `lifespan`-managed persistent subprocess driving `dsh --profile clanker-sdk` over async stdio JSON-RPC 2.0, avoiding Python SDK's blocking turn loop and keeping DSH warm).
  - Map DSH notifications (`session.event`, `agent/assistant-stream`, `approval/request`, `user-question/ask`, `session.query.completed`) into Clanker's existing `/api/chat/conversations/{id}/send` SSE event stream.
  - Retire `unified_orchestrator.py`'s hardcoded HTML generators and unused `agent_orchestrator.py` / `context_assembly_service.py` once parity is verified behind a feature flag (`USE_V2_RUNTIME=true|false` rollback switch).
  - Implement local Gateway session/bearer auth + scoped CORS + DPAPI encryption for `Credential.data_json`.
- **Risks**: Stream frame buffering/backpressure across `DSH -> Gateway -> Browser`; session ID mapping mismatch between legacy integer SQLite conversation IDs and DSH JSONL UUIDs.
- **Acceptance Criteria**:
  1. Existing Minimal & Classic chat UIs stream responses token-by-token through DSH with cancellation (`AbortController` -> JSON-RPC cancel) stopping generation within `<500 ms`.
  2. Turning off `USE_V2_RUNTIME` cleanly falls back to V1 `chat_stream`.
  3. Unauthenticated LAN/tunnel requests return `401 Unauthorized`.
- **Estimated Complexity**: High.

---

### Phase 3 — Brain & Conversation Memory Migration
- **Dependencies**: Phase 2 (`GatewayAgentBridge` operational).
- **Deliverables**:
  - Expose [`obsidian_vault_service.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/services/obsidian_vault_service.py) and [`memory_service.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/services/memory_service.py) over FastAPI's authenticated **Loopback MCP Server** (`brain_search`, `brain_read`, `brain_write`, `brain_append`, `memory_upsert`), mounted in DSH `dsh-mcp-manager`.
  - Configure DSH pre-step / session context injection for compact `00 - Core` rules and query-relevant Obsidian slices (`OBSIDIAN_CONTEXT_BUDGET_CHARS`).
  - Enable `dsh-session-query-sqlite` (`openAt: first-search`) for fast search across V2 JSONL sessions while keeping legacy V1 SQLite `Conversation` history readable in the sidebar.
- **Risks**: Prompt bloat on 8k context if auto-injected Brain slices + MCP tool schemas exceed ~2,500 tokens.
- **Acceptance Criteria**:
  1. Zero modifications to existing files inside `00 - Core`, `01 - Personality`, `02 - Tools`; write attempts fail closed.
  2. Model answers memory recall questions accurately using MCP tool results grounded strictly in vault notes.
  3. Pre-existing V1 conversations remain viewable without data loss.
- **Estimated Complexity**: Medium.

---

### Phase 4 — Productivity Capabilities (Code, Forge, Vision, Automate)
- **Dependencies**: Phase 3 (MCP loop verified).
- **Deliverables**:
  - **Clanker Code**: Wire `workspace_service`, `project_adapter_service` (scaffolding + preview host), and **Clanker Forge** (`forge.retrieve.hybrid` + `forge.sandbox.runner`) as MCP tools; wire `dsh-subagent-codex` (testing Ollama bridge vs OpenAI) and `sandbox-windows-acl` for agent edits; emit contextual preview permission cards in Minimal Mode when runnable projects build/start.
  - **Clanker Vision**: Expose `document_retrieval_service` (`doc_list`, `doc_search`, `doc_get_pages`, `doc_compare`) via MCP with conversation-linked scoping and `#page=N` citation formatting preserved.
  - **Clanker Automate**: Expose AutoClank triggers (`workflow_run`, `n8n_trigger`, `reminder_create`) via MCP behind **Tier 2 explicit approval** (`allowed-once`); connect DSH `dsh-schedule` for session-targeted recurring prompts.
  - Consolidate overlapping `reference_library_service` and `clanker-forge/repos.yaml` catalog metadata.
- **Risks**: `tool_schemas` count bloat (exposing all 67 V1 tools + DSH built-ins simultaneously will degrade `qwen3:8b` accuracy and burn `num_ctx`). *Mitigation*: Use DSH presets (`chat`, `code`, `automate`, `research`) or scoped tool groups so each turn sees `<= 15–20` relevant schemas!
- **Acceptance Criteria**:
  1. End-to-end Minimal Mode coding prompt (*"Build a portfolio site"*) actually scaffolds/edits real workspace files via DSH/Codex/Forge, passes sandbox verification, starts the dev server, asks permission for preview, and renders the live localhost app.
  2. Document Q&A answers multi-page PDF questions with page citations and rejects injected `<TOOL_CALL>` strings.
  3. Automation prompts request explicit approval before creating scheduled reminders or triggering n8n/AutoClank flows.
- **Estimated Complexity**: High.

---

### Phase 5 — Advanced Agent Capabilities (Voice, CUA, Proactive Briefs)
- **Dependencies**: Phase 4 stable in daily use.
- **Deliverables**:
  - **Clanker Voice**: Integrate local CPU STT (`dsh-experimental-speech-to-text-sensevoice` via `sherpa-onnx` OR Python `faster-whisper`) to remove browser Web Speech dependency; keep `edge-tts` `/api/voice/stream` + evaluate offline local TTS fallback.
  - **Clanker System**: Evaluate enabling `dsh-cua-windows` strictly behind explicit per-app consent and `allowed-once` approval for desktop interactions beyond `QuickAction`.
  - **Proactive Briefs**: Wire `dsh-schedule` + `reminder_service` morning/task briefings into voice/notification surfaces cleanly.
- **Risks**: CPU contention between `SenseVoice` ONNX inference and Ollama if audio transcription overlaps prompt eval on 6-core i5-12400F; `.NET 10` helper binary friction for `cua-windows`.
- **Acceptance Criteria**:
  1. Offline microphone PTT transcribes cleanly without Chrome cloud speech servers.
  2. Any desktop UI click/keypress action pauses for explicit human approval (`allowed-once`).
- **Estimated Complexity**: Medium.

---

### Phase 6 — Optimization, Security Hardening & Release Packaging
- **Dependencies**: Phases 1–5 complete.
- **Deliverables**:
  - End-to-end latency & throughput benchmark suite (TTFT, tok/s, inter-token jitter, steady RAM, peak VRAM across 8B models).
  - Security regression audit (traversal fuzzing, SSRF checks, approval fail-closed tests when client disconnects, secret leakage scan on JSONL session logs).
  - Modularize `frontend/assets/app.js` (9,970 lines) cleanly around typed Gateway events.
  - Retire temporary `USE_V2_RUNTIME` V1 shim fallback (`chat_engine` legacy loop) and update technical documentation + unified `HOST_CLANKER` startup launcher (`run.py` + Node runtime health check).
- **Risks**: Incomplete cleanup of background `dsh` / `pywinpty` / `project_adapter` child processes on abrupt Windows console close.
- **Acceptance Criteria**:
  1. Zero orphaned Node/PowerShell/dev-server child processes after shutdown.
  2. `qwen3:8b` and `qwen2.5-coder:7b` remain 100% GPU-resident during single-model turns on RTX 5060 (no accidental CPU fallback).
  3. Clean green CI pass across Python + TypeScript integration suites.
- **Estimated Complexity**: Medium.
