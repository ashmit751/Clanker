# Clanker V1 — Repository Architecture Audit

> **Audit Scope**: Strictly read-only inspection of `c:\Users\win10\Documents\GitHub\Clanker-My-shot-on-Jarvis-` backed by source inspection, FastAPI router registration tracing, cross-module import checks, and live `pytest` execution.
> **Baseline Test Status**: Main suite `156 passed, 4 failed, 1 skipped` (`54.52s`); standalone `clanker-forge` suite `11 passed` (`4.41s`).

---

## Executive Summary

Clanker V1 is a **local-first Windows 10 AI desktop & IDE assistant** built on **FastAPI + SQLAlchemy (SQLite WAL + FTS5)** serving a zero-build vanilla JS/HTML/CSS Single Page Application ([`frontend/index.html`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/frontend/index.html)). Over rapid feature iterations, it accumulated deep, capable subsystems — interactive Windows ConPTY terminals, Monaco IDE, Obsidian Markdown Brain + in-memory FTS5 graph search, Document Intelligence with PyMuPDF + RapidOCR, AutoClank 30+ node DAG workflows, and a standalone 6-stage repo-grounded coding pipeline (`clanker-forge/`).

However, **structural fragmentation** is the primary architectural debt:
1. Multiple overlapping orchestration pipelines exist (`unified_orchestrator.py`, `chat_engine.py`, `agent_orchestrator.py`, `codex_service.py`, `mini_swe_service.py`, and standalone `clanker-forge/`).
2. `POST /api/chat/conversations/{id}/send` routes through [`unified_orchestrator.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/services/unified_orchestrator.py), whose coding handlers generate **hardcoded HTML/CSS templates and regex edits** instead of calling an LLM or `agent_orchestrator.py`, whereas the IDE panel bypasses chat routes altogether via `/api/integrations/execute/stream?engine=codex`.
3. `clanker-forge/`, `context_assembly_service.py`, `agent_orchestrator.execute_build_task`, `deliberation_service.run_deliberation_stream`, and `recovery_engine_service.attempt_auto_recovery` are decoupled or unreferenced by runtime request paths.
4. Security boundaries rely on ad-hoc per-service allowlists rather than a unified capability & approval kernel; external exposure via Cloudflare Tunnel (`host.py`) runs over `CORSMiddleware(allow_origins=["*"])` without authentication, and automation `Credential.data_json` is stored as plaintext JSON in SQLite.

---

## 1. Entry Points, Configuration & Persistence

| Component | Exact Path | Key Symbols | Dependencies | Status | Decision |
|---|---|---|---|---|---|
| **Server Runner** | [`run.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/run.py#L1-L57) | `get_local_ip`, `__main__` (`uvicorn.run("app.main:app")`) | `uvicorn`, `app.core.config` | `functional` | **Adapt** (keep behind V2 Gateway) |
| **Windows Launcher & Tunnel** | [`host.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/host.py#L1-L219) | `start_ollama`, `start_clanker`, `start_cloudflared_tunnel` | `E:\OllamaModels`, `bin/cloudflared.exe` | `functional` | **Adapt** (add auth before tunneling) |
| **FastAPI App Factory** | [`app/main.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/main.py#L34-L117) | `create_app`, `startup`, `shutdown` (15 routers + SPA static serve) | FastAPI, `scheduler_service`, `ollama_service` | `functional` | **Preserve** (refactor as Python capability gateway; replace deprecated `@app.on_event` with `lifespan`) |
| **Config & Env** | [`app/core/config.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/core/config.py#L9-L184), [`.env.example`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/.env.example#L1-L35) | `Settings(BaseSettings)`, `settings`, `get_obsidian_vault_path`, `get_reference_library_dir`, `DEFAULT_SYSTEM_PROMPT` | `pydantic-settings`, `python-dotenv` | `functional` | **Preserve** (`DOC_EMBEDDING_MODEL` unused) |
| **SQLite + WAL + FTS5** | [`app/core/database.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/core/database.py#L1-L80) | `engine`, `SessionLocal`, `Base`, `get_db`, `init_db` | SQLAlchemy 2.0.36, SQLite | `functional` | **Preserve** (existing user DB & `document_chunks_fts`) |
| **Logging** | [`app/core/logging.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/core/logging.py#L1-L32) | `setup_logging`, `get_logger` | `logs/clanker.log`, `stdout` | `functional` | **Preserve** |
| **Python Deps** | [`requirements.txt`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/requirements.txt#L1-L19) | FastAPI `0.115.5`, SQLAlchemy `2.0.36`, `httpx`, `pywinpty`, `pymupdf`, `rapidocr-onnxruntime`, `edge-tts`, `apscheduler` | — | `partial` | **Adapt** (missing runtime imports `psutil`, `ddgs`, `bs4`, `numpy`) |
| **Root Node Manifest** | [`package.json`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/package.json#L1-L32) | `react@^19.3.1`, `chalk@^6.0.1`, `"main": "hello.js"` | — | `unused/dead` | **Retire** (legacy placeholder; replaced by DSH pnpm workspace when migrating) |

---

## 2. Frontend & UI Architecture

| File | Scope & Responsibilities | External / Internal Dependencies | Status | Decision |
|---|---|---|---|---|
| [`frontend/index.html`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/frontend/index.html#L1-L2936) | Dual-mode SPA shell (`#app.mode-minimal` default + `#classic-shell` 8-tab HUD: Dashboard, Chat, IDE, AutoClank Automation, Tasks, Memory, Documents, Settings) | CDN `marked@9`, `xterm@5.3.0`, `monaco-editor@0.45.0`; PWA `manifest.json` | `functional` | **Preserve** (UI skin & layout must survive V2) |
| [`frontend/assets/app.js`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/frontend/assets/app.js#L1-L9970) | Central SPA controller: SSE streaming (`executeChatStream`, `sendMinimalMessage`), Minimal mode slash menu, Ambient Obsidian graph canvas (`minimalBrainState`), touch-sensing border, contextual localhost iframe preview, Monaco IDE + xterm WebSocket PTY, Codex/mini-SWE streaming, Web Speech API STT + TTS | `/api/chat/*`, `/api/integrations/*`, `WS /api/workspace/terminal/session/{id}/ws`, `/api/vault/feed` | `functional` | **Adapt** (modularize 9,970-line monolith & wire to V2 Gateway SSE/RPC) |
| [`frontend/assets/minimal-mode.css`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/frontend/assets/minimal-mode.css#L1-L1314) | Minimal conversational layout, `.minimal-brain-backdrop`, `.touch-border-glow`, `.clanker-preview-card`, doc viewer modals | `style.css`, `clanker-design-system.css` | `functional` | **Preserve** |
| [`frontend/assets/documents.js`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/frontend/assets/documents.js#L1-L519) | Drag-and-drop multi-file upload, indexing progress polling, Document Library search, multi-page viewer & `#page=N` PDF iframe | `/api/documents/*`, `app.js` `API` & `state` | `functional` | **Preserve** |
| [`frontend/assets/automation.js`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/frontend/assets/automation.js#L1-L1954) | AutoClank DAG Studio (SVG Bezier canvas, pan/zoom, auto-layout, 30+ node inspector, approval gate banner, templates, AI generator) | `/api/workflows/*`, `automation.css` | `functional` | **Preserve** (bridge to V2 scheduling/automation) |
| [`src/landing-page/index.html`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/src/landing-page/index.html#L1-L4) | 4-line HTML pricing table fragment | None | `unused/dead` | **Retire** |

---

## 3. FastAPI API Surface (`app/routes/`)

All 15 routers are mounted in [`app/main.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/main.py#L54-L68):

| Router File | Prefix | Endpoints & Transports | Backing Services | Status |
|---|---|---|---|---|
| [`chat_routes.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/routes/chat_routes.py#L1-L430) | `/api/chat` | **REST**: `/diagnostics`, CRUD `/conversations*`, `/discovery/questions`, `/agent/cancel`, `/undo-to-message`. **SSE**: `/send` (`unified_orchestrator`), `/regenerate` & `/edit-and-send` (`chat_stream`) | `unified_orchestrator`, `chat_engine`, `conversation_service`, `agent_orchestrator.cancel_task` | `functional` |
| [`workspace_routes.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/routes/workspace_routes.py#L1-L893) | `/api/workspace` | **REST**: `/workspaces`, `/active`, `/tree*`, `/file*`, `/node/*`, `/git/*`, `/github/create-repo`, `/terminal/run`, `/processes*`, `/checkpoint*`, `/diagnostics*`, `/trust`, `/templates`, `/project/*`, `/host`, `/preview/ping`. **WS**: `/terminal/session/{id}/ws` | `workspace_service`, `terminal_service`, `project_adapter_service`, `git_service`, `github_service`, `recovery_engine_service` | `functional` |
| [`workflow_routes.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/routes/workflow_routes.py#L1-L649) | `/api/workflows` | **REST**: CRUD `/`, `/templates*`, `/generate-ai`, `/validate`, `/{id}/activate|duplicate|run|cancel`, `/runs/{run_id}/approve|reject|retry`, `/webhook/{id}`, `/import`, `/{id}/export`, CRUD `/credentials` | `workflow_engine`, `workflow_scheduler`, `workflow_templates`, `workflow_ai_builder` | `functional` |
| [`integration_routes.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/routes/integration_routes.py#L1-L443) | `/api/integrations` | **REST**: `/status`, `/wizard`, `/execute`, `/execute/cancel`, `/engines*`, `/codex/*`, `/mini-swe/*`, `/n8n/*`. **SSE**: `GET /execute/stream`, `GET /events/stream` (`EventSourceResponse`) | `codex_service`, `mini_swe_service`, `n8n_service`, `execution_manager`, `event_service`, `integration_manager` | `functional` |
| [`document_routes.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/routes/document_routes.py#L1-L280) | `/api/documents` | **REST**: `POST /upload` (`BackgroundTasks`), `GET ""`, `POST /search`, `GET /{id}`, `/status`, `/pages`, `/file`, `/reindex`, `/link`, `DELETE /{id}` | `document_retrieval_service`, `DocumentParserService` | `functional` |
| [`vault_routes.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/routes/vault_routes.py#L1-L192) | `/api/vault` | **REST**: `/status`, `/feed`, `/diagnostics`, `/notes*`, `/search`, `/memory`, `/update`, `/append`, `/refresh` | `obsidian_vault_service` | `functional` |
| [`reference_routes.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/routes/reference_routes.py#L1-L235) | `/api/references` | **REST**: `/status`, `/repos*`, `/search` (**BUG**: duplicated at L85 and L148), `/context`, `/file`, `/blueprints*` | `reference_library_service`, `workspace_service` | `partial` |
| [`setup_routes.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/routes/setup_routes.py#L1-L188) | `/api/setup` | **REST**: `/scan-hardware`, `/recommendations`, `/drives`, `/validate-path`, `/browse-folder`, `/set-storage-dir`, `/cancel-pull`, `/connect-model`. **SSE**: `/pull-stream` | `hardware_service`, `model_catalogue_service`, `model_setup_service` | `functional` |
| [`settings_routes.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/routes/settings_routes.py#L1-L157) | `/api/settings` | **REST**: `/folders*`, `/actions*`, `/ollama`, `/system-prompt`, `/search-files`, `/read-file`, `/resources` | `file_service`, `pc_action_service`, `hardware_service`, `telemetry_service` | `functional` |
| [`data_routes.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/routes/data_routes.py#L1-L225) | `/api` | **REST**: CRUD `/memories*`, `/tasks*`, `/projects*` | `memory_service`, `task_service`, `project_service` | `functional` |
| [`ollama_routes.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/routes/ollama_routes.py#L1-L74) | `/api/ollama` | **REST**: `/health`, `/models`, `/model`, `/config` | `ollama_service`, `bonsai_service` | `functional` |
| [`bonsai_routes.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/routes/bonsai_routes.py#L1-L49) | `/api/bonsai` | **REST**: `/status`, `/health`, `/start`, `/stop` | `bonsai_service` | `experimental` |
| [`voice_routes.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/routes/voice_routes.py#L1-L79) | `/api/voice` | **REST & Audio Stream**: `/voices`, `GET|POST /stream`, `POST /speak` (`audio/mpeg`) | `tts_service` (`edge-tts`) | `functional` |
| [`dashboard_routes.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/routes/dashboard_routes.py#L1-L57) | `/api/dashboard` | **REST**: `GET ""` | `task_service`, `project_service`, `conversation_service` | `functional` |
| [`notification_routes.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/routes/notification_routes.py#L1-L24) | `/api/notifications` | **REST**: `GET /`, `POST /dismiss/{key}` | `scheduler_service.active_notifications` | `functional` |

---

## 4. AI Engines & Orchestration

| System | Path & Entry Symbols | Responsibilities & Dependencies | Status | Decision |
|---|---|---|---|---|
| **Chat Stream Loop** | [`app/ai/chat_engine.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/ai/chat_engine.py#L1-L936): `chat_stream`, `_auto_title`, `_get_model_service` | Multi-iteration (`max_tool_iterations = 8`) async SSE loop; parses `<think>` blocks and `<TOOL_CALL>` XML tags; supports dual-mind deliberation prompts, Brain lifecycle writeback, and telemetry | `functional` | **Replace core loop** with DSH `agent-loop` (keep prompt rules & Brain/Doc hooks) |
| **Context Manager** | [`app/ai/context_manager.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/ai/context_manager.py#L1-L364): `build_system_message`, `build_messages`, `get_active_project_context` | Assembles prefix-cached prompt (Obsidian `00 - Core` rules, personality slice, 3s TTL workspace snapshot, attached Doc chunks, SQLite memories/tasks, compressed older history beyond 12 turns) | `functional` | **Adapt** into DSH `ctx.systemPrompt` / `dsh-context` plugins |
| **Unified Request Orchestrator** | [`app/services/unified_orchestrator.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/services/unified_orchestrator.py#L1-L1136): `UnifiedOrchestrator`, `IntentType` | Front door for `POST /send`. Routes `GENERAL_CHAT`/`BRAIN_MEMORY`/`WEB_SEARCH` to `chat_stream`, **but** `_handle_coding_new_project` (:328-868) and `_handle_coding_edit_or_run` (:869-971) output **hardcoded HTML/CSS/JS templates and regex patches** rather than invoking Codex or LLM tools; `_handle_automation_schedule` (:1061-1133) uses regex to create SQLite reminders | `partial` | **Replace** regex/template routing with real tool-use inside DSH Agent Runtime |
| **Codex CLI Bridge** | [`app/services/codex_service.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/services/codex_service.py#L1-L789): `CodexOllamaBridgeHandler`, `CodexService` | Local HTTP proxy (`127.0.0.1:11455`) translating OpenAI Responses API SSE payloads to Ollama `/api/chat` and executing `codex exec --dangerously-bypass-approvals-and-sandbox --skip-git-repo-check` | `functional` | **Adapt / Pair**: keep Ollama Responses translator if Codex CLI needs local models; adopt DSH `subagent-codex` for structured app-server protocol |
| **mini-SWE-agent Runner** | [`app/services/mini_swe_service.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/services/mini_swe_service.py#L1-L382), [`mini_swe_runner.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/services/mini_swe_runner.py#L1-L237) | Hardcodes `E:\downloads\mini-swe-agent-main\.venv` and Git Bash (`litellm`) | `experimental` | **Retire** (superseded by Codex + Clanker Forge + DSH local agent) |
| **Execution Manager & Adapters** | [`execution_manager.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/services/execution_manager.py#L1-L280), [`integration_manager.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/services/integration_manager.py#L1-L122), [`engines/`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/services/engines/base.py) | Unified coding-engine interface (`codex` / `mini-swe`), task persistence (`AgentTaskRecord`), `event_service` SSE publication | `functional` | **Adapt** behind DSH `ctx.subagents` |
| **Intent Discovery** | [`intent_discovery_service.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/services/intent_discovery_service.py#L1-L227) | Clarifying questions for `/api/chat/discovery/questions` | `functional` | **Adapt** to DSH `user-questions` seam |
| **Build Orchestrator** | [`agent_orchestrator.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/services/agent_orchestrator.py#L1-L281) | `execute_build_task` has **0 callers** in `app/` (`chat_routes.py:253` only calls `cancel_task`) | `unused/dead` | **Retire** |
| **Context Assembly Service** | [`context_assembly_service.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/services/context_assembly_service.py#L1-L197) | Token-budgeted context assembler; **0 callers in `app/`** (only `tests/test_system_integration_acceptance.py`) | `unused/dead` | **Retire** (or fold logic into V2 `Clanker Brain` service) |
| **Deliberation Service** | [`deliberation_service.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/services/deliberation_service.py#L1-L122) | `CRITIC_SYSTEM_PROMPT` / `CONSENSUS_SYSTEM_PROMPT` imported by `chat_engine` & `tools`; `run_deliberation_stream` unused | `partial` | **Adapt** (implement as DSH subagent peer-review skill if desired) |

---

## 5. LLM & Model Management

| Component | Exact Path & Symbols | Responsibilities & Dependencies | Status | Decision |
|---|---|---|---|---|
| **Ollama Service** | [`app/services/ollama_service.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/services/ollama_service.py#L21-L318): `OllamaService`, `_ensure_vram_headroom`, `chat_stream` | Pooled `httpx.AsyncClient` to `127.0.0.1:11434`, native `/api/chat` streaming, `/api/ps` single-resident 8GB VRAM guard (`keep_alive: 0` unload), dynamic `OLLAMA_MODEL` / `OLLAMA_CODER_MODEL` routing, preload warmup | `functional` | **Preserve** (crucial RTX 5060 8GB VRAM guard missing in DSH `pi-ai`) |
| **Hardware & Resource Monitor** | [`app/services/hardware_service.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/services/hardware_service.py#L1-L427) | `psutil` + `wmic` CPU/RAM, `nvidia-smi` GPU VRAM telemetry, disk enumeration, Win32 folder picker (`tkinter` subprocess) | `functional` | **Preserve** |
| **Telemetry Service** | [`app/services/telemetry_service.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/services/telemetry_service.py#L15-L116) | Thread-safe rolling `deque(maxlen=50)` tracking `ttft_s`, `prompt_eval_tps`, `tokens_per_second`, `load_duration_s` | `functional` | **Adapt** (pair with DSH `session-stats` / `token-meter`) |
| **Model Setup & Catalogue** | [`model_setup_service.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/services/model_setup_service.py), [`model_catalogue_service.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/services/model_catalogue_service.py), [`model_manager_service.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/services/model_manager_service.py) | Hardware fit scoring, SSE `ollama pull` progress, Windows `setx OLLAMA_MODELS` persistence, live inference test | `functional` | **Preserve** |
| **Bonsai 2 27B Adapter** | [`app/services/bonsai_service.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/services/bonsai_service.py#L25-L338) | Hardcoded `E:/AI/Bonsai-demo` `llama-server.exe` ternary PQ2_0 wrapper | `experimental` | **Retire** (per hardware constraint: do not repeat 27B on 8GB VRAM) |

---

## 6. Persistent Memory, Obsidian Integration & SQLite Models

| Component | Exact Path & Symbols | Responsibilities & Dependencies | Status | Decision |
|---|---|---|---|---|
| **Obsidian Vault Service** | [`app/services/obsidian_vault_service.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/services/obsidian_vault_service.py#L1-L1446) | In-memory SQLite FTS5 (`notes_fts`) over vault Markdown, synonym expansion (`SYNONYM_GRAPH`), 1-hop `[[wikilink]]` graph boost, folder RBAC (`READONLY_FOLDERS = {"00 - Core", "01 - Personality", "02 - Tools"}` vs `PERMITTED_WRITE_FOLDERS`), secret filter, `.clanker_backups` | `functional` | **Preserve** as core of V2 **Clanker Brain** |
| **SQLite Memory & Lifecycle** | [`memory_service.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/services/memory_service.py), [`brain_lifecycle_service.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/services/brain_lifecycle_service.py) | Operational KV `Memory` table + hooks on project open & task completion (`04 - Projects`, `06 - Sessions`, `07 - Decisions`, `08 - Tasks & Bugs`) | `functional` | **Preserve** |
| **ORM Models (10 files)** | [`app/models/*.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/models/__init__.py) | `Conversation`/`Message`, `Memory`, `AgentTaskRecord`/`StructuredMemoryRecord`, `Task`, `Project`, `Reminder`, `ScheduledPost`, `ApprovedFolder`/`QuickAction`, `Document`/`DocumentPage`/`DocumentChunk`/`ConversationDocument`, `Workflow`/`WorkflowRun`/`Credential` | `functional` | **Preserve** (encrypt `Credential.data_json` in V2!) |

---

## 7. Document Intelligence & RAG

| Component | Exact Path & Symbols | Responsibilities & Dependencies | Status | Decision |
|---|---|---|---|---|
| **Document Parser** | [`app/services/document_parser_service.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/services/document_parser_service.py#L1-L1015) | Multi-format local parsing: PDF (`pymupdf`/fitz + `RapidOCR` + optional Ollama vision model `DOC_VISION_MODEL`), DOCX (`python-docx`), XLSX (`openpyxl`), PPTX (`python-pptx`), CSV, TXT, MD, Images (`Pillow` + `RapidOCR`) | `functional` | **Preserve** as core of V2 **Clanker Vision** |
| **Document Retrieval & Indexer** | [`app/services/document_retrieval_service.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/services/document_retrieval_service.py#L1-L894): `compute_local_embedding`, `sanitize_untrusted_text` | Async upload queue (`ThreadPoolExecutor(2)`), SHA-256 deduplication, SQLite `document_chunks_fts` (FTS5) + 384-dim `blake2b` signed feature-hash vector similarity + page citation preservation + prompt-injection tag sanitization | `functional` (except `test_11` failure on shared DB state; `DOC_EMBEDDING_MODEL` unimplemented) | **Preserve** |

---

## 8. Clanker Forge (`clanker-forge/`)

| Component | Exact Path & Symbols | Responsibilities & Dependencies | Status | Decision |
|---|---|---|---|---|
| **Package, Config & Catalog** | [`pyproject.toml`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/clanker-forge/pyproject.toml), [`forge.toml`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/clanker-forge/forge.toml), [`repos.yaml`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/clanker-forge/repos.yaml) | Standalone Python package (`forge` CLI); 20 permissive OSS repos configured; Ollama `qwen3:8b` + `nomic-embed-text` | `functional` **(Standalone: 0 imports from `app/`)** | **Adapt** into V2 MCP / subagent tool for repo-grounded coding & Forge RAG |
| **Ingestion & Hybrid RAG** | [`ingest/repos.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/clanker-forge/forge/ingest/repos.py), [`chunker.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/clanker-forge/forge/ingest/chunker.py), [`indexer.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/clanker-forge/forge/ingest/indexer.py), [`retrieve/hybrid.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/clanker-forge/forge/retrieve/hybrid.py) | Shallow git clone (`./data/repos`), AST/TS/Markdown chunking (`<200KB`, SHA-256 skip unchanged), ChromaDB vector store + `rank_bm25` RRF fusion with license & path provenance | `functional` | **Preserve** |
| **6-Stage Pipeline, Sandbox, API** | [`pipeline/engine.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/clanker-forge/forge/pipeline/engine.py), [`plan_validator.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/clanker-forge/forge/pipeline/plan_validator.py), [`sandbox/runner.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/clanker-forge/forge/sandbox/runner.py), [`api/server.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/clanker-forge/forge/api/server.py), [`evals/runner.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/clanker-forge/forge/evals/runner.py) | `CLASSIFY -> RETRIEVE -> PLAN -> EXECUTE -> VERIFY (ruff/mypy/pytest/node) -> ASSEMBLE`; `--fast` bypass; OpenAI `/v1/chat/completions` on `:8420`; role Modelfiles (`forge-*`); 15 eval tasks | `functional` | **Adapt** (wire to V2 as an MCP/HTTP sub-pipeline & merge reference library overlap) |

---

## 9. IDE, Workspace, Terminal, Git & Reference Library

| Component | Exact Path & Symbols | Dependencies | Status | Decision |
|---|---|---|---|---|
| **Workspace Controller** | [`workspace_service.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/services/workspace_service.py#L1-L2073), [`workspace_manager.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/services/workspace_manager.py), [`project_manager_service.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/services/project_manager_service.py) | SQLite `Project`, `ApprovedFolder`, `.clanker_checkpoints` | `functional` | **Preserve** as backbone of V2 **Clanker Code** |
| **Project Scaffolding & Hosting** | [`project_adapter_service.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/services/project_adapter_service.py#L1-L1472) | Managed localhost dev servers (Vite/React, Static, FastAPI, Express), socket liveness probe | `functional` | **Preserve** |
| **Windows ConPTY Terminal** | [`terminal_service.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/services/terminal_service.py#L1-L350), [`shell_service.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/services/shell_service.py) | `pywinpty` (PowerShell, `pwsh`, `cmd`, WSL), compound command splitting & `$LASTEXITCODE` checks | `functional` | **Preserve** (or complement with DSH `node-pty` / `pwsh-sandbox` on tool calls) |
| **Git & GitHub** | [`git_service.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/services/git_service.py), [`github_service.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/services/github_service.py) | `git` CLI, sensitive file blocklist (`.env`, keys), `gh` CLI / REST API | `functional` | **Preserve** |
| **Error Diagnostics & Verification** | [`error_intelligence_service.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/services/error_intelligence_service.py), [`command_planner_service.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/services/command_planner_service.py), [`verification_service.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/services/verification_service.py), [`recovery_engine_service.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/services/recovery_engine_service.py) | Deterministic regex signatures & KB | `functional` (`recovery_engine.attempt_auto_recovery` unused) | **Adapt** (consolidate with `clanker-forge` sandbox checks) |
| **Reference Library & Blueprints** | [`reference_library_service.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/services/reference_library_service.py), [`reference_blueprints.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/services/reference_blueprints.py) | `E:\AI\references` SQLite indexer + stack blueprints | `functional` | **Preserve & Deduplicate** with `clanker-forge/repos.yaml` |

---

## 10. Automations, Scheduling, n8n & Publishing

| Component | Exact Path | Capabilities & Notes | Status | Decision |
|---|---|---|---|---|
| **AutoClank DAG Engine** | [`workflow_engine.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/services/workflow_engine.py#L1-L1203) | 30+ node types, SSRF blocklist, human approval gate, AI builder (`workflow_ai_builder.py`), templates (`workflow_templates.py`). Note: `email_smtp` queues to `data/outbox/*.json`; `run_command` uses `create_subprocess_shell` | `functional` | **Preserve & Harden** |
| **Schedulers & Reminders** | [`workflow_scheduler.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/services/workflow_scheduler.py), [`scheduler_service.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/services/scheduler_service.py), [`reminder_service.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/services/reminder_service.py) | `APScheduler` `AsyncIOScheduler` (15s reminder poll, 30s scheduled post poll, cron/interval workflows) | `functional` | **Adapt** (unify with DSH `ctx.schedule` for conversation-targeted runs) |
| **n8n Integration** | [`n8n_service.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/services/n8n_service.py#L1-L424) | Spawns/manages local `n8n` on `:5678`, REST CRUD & trigger proxy via `N8N_API_KEY` | `functional` (optional external n8n) | **Preserve** as V2 **Clanker Automate** backend |
| **Content Studio & Publishing** | [`content_library_service.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/services/content_library_service.py), [`content_draft_service.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/services/content_draft_service.py), [`publishing_service.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/services/publishing_service.py), [`config/channels.json`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/config/channels.json) | Scans `E:\output\*`, drafts captions via Ollama, SHA-256 duplicate prevention, explicit `approved_by_user` gate. **Caveat**: YouTube/Instagram adapters stubbed (require external OAuth tokens / fall back to mock errors) | `partial` | **Adapt** behind V2 approval-gated MCP tools |

---

## 11. Voice Functionality

| Layer | Implementation | Dependencies | Status | Decision |
|---|---|---|---|---|
| **Text-to-Speech (TTS)** | [`app/services/tts_service.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/services/tts_service.py#L1-L97), [`app/routes/voice_routes.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/routes/voice_routes.py#L1-L79) | `edge-tts` (`en-US-JennyNeural`, chunked MP3 streaming) — **requires internet access** to Microsoft Edge TTS endpoints | `functional` | **Preserve & Extend** (add offline Piper/Kokoro fallback for offline local-first parity) |
| **Speech-to-Text (STT)** | [`frontend/assets/app.js`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/frontend/assets/app.js#L1990-L2445) | Browser `window.SpeechRecognition` / `webkitSpeechRecognition` (Spacebar PTT, 1.4s auto-send) — **zero backend STT** | `functional` (browser/Chromium-bound) | **Adapt / Upgrade** with DSH `sensevoice-local` or faster-whisper for offline STT |

---

## 12. Tools Registry & PC Operations

- **Tool System ([`app/ai/tools.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/ai/tools.py#L1-L2323))**: **67 registered tools** invoked via raw `<TOOL_CALL>{"tool": ..., "args": ...}</TOOL_CALL>` text parsing (not native OpenAI tool-calling API):
  - *Time / Tasks / Reminders / Projects / Memory (14)*: `get_current_time`, `create_task`, `list_tasks`, `complete_task`, `delete_task`, `schedule_recurring_action`, `set_reminder`, `list_reminders`, `cancel_reminder`, `create_project`, `list_projects`, `remember_information`, `search_memory`, `delete_memory`
  - *Obsidian Vault (6)*: `search_vault`, `read_vault_note`, `create_vault_note`, `save_vault_memory`, `append_vault_note`, `update_vault_note`
  - *Host Files & PC (3)*: `search_files`, `read_file`, `open_action`
  - *Workspace / IDE / Git / Processes / Templates (17)*: `list_workspace_files`, `read_workspace_file`, `search_workspace_code`, `write_workspace_file`, `edit_workspace_file`, `git_status`, `git_commit`, `git_push`, `git_pull`, `git_diff`, `run_workspace_command`, `run_terminal_command`, `execute_terminal_command`, `run_command`, `list_background_processes`, `stop_background_process`, `host_project`, `stop_project_host`, `list_project_templates`, `scaffold_project_from_template`, `clone_git_repository`, `create_github_repository` (actually 22!)
  - *Web & Deliberation (3)*: `web_search`, `read_webpage`, `deliberate_with_peer`
  - *Content Studio (6)*: `list_content_channels`, `find_latest_channel_content`, `draft_channel_post`, `approve_and_schedule_post`, `list_scheduled_posts`, `cancel_scheduled_post`
  - *References (6)*: `search_reference_library`, `intake_reference_repository`, `read_reference_file`, `list_project_blueprints`, `get_project_blueprint`, `import_project_blueprint`
  - *Delegation & n8n (3)*: `delegate_to_codex`, `trigger_n8n_workflow`, `delegate_to_mini_swe`
  - *Document Intelligence (4)*: `list_uploaded_documents`, `search_documents`, `get_document_pages`, `compare_documents`
- **PC Operations ([`pc_action_service.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/services/pc_action_service.py), [`file_service.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/services/file_service.py))**: Allowlisted `QuickAction` execution (`folder` via `os.startfile`, `url`, `app` via `subprocess.Popen(shell=False)`) + `ApprovedFolder`-scoped reads.
- **Web Search ([`web_search_service.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/services/web_search_service.py))**: DuckDuckGo (`ddgs`) + `httpx` / `BeautifulSoup` reader (note: `ddgs` & `bs4` omitted from `requirements.txt`).
- **Decision**: Migrate the `<TOOL_CALL>` text parser and ad-hoc tool schemas to **DSH `defineTool` JSON-Schema / MCP tool contracts** backed by explicit permission tiers.

---

## 13. Security Boundaries & Live Test Verification

### Observed Security Gaps
1. **Unauthenticated Tunnel Exposure**: [`host.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/host.py) exposes `:7842` over a public `trycloudflare.com` URL while [`app/main.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/main.py#L45-L51) configures `CORSMiddleware(allow_origins=["*"])` with no bearer token or session authentication.
2. **Unsandboxed External Agents & Workflow Shell**: [`codex_service.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/services/codex_service.py) passes `--dangerously-bypass-approvals-and-sandbox` when executing Codex CLI; [`workflow_engine.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/services/workflow_engine.py) uses `create_subprocess_shell` filtered only by a short substring list.
3. **Plaintext Credential Storage**: [`app/models/workflow.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/models/workflow.py) stores `Credential.data_json` unencrypted in SQLite (only masked in JSON serialization).

### Observed Test Execution Results (Run During Audit)
- **Main Suite (`venv\Scripts\python.exe -m pytest tests -q --tb=no`)**: **`156 passed, 4 failed, 1 skipped`** (`54.52s`, `115 warnings`).
  - `tests/test_clanker_ide_sprint_acceptance.py::test_03_actual_file_modification` — **FAILED**: Asserts string `"Clanker IDE is finally working"` in `clanker-agent-sandbox/index.html`, which now holds newer HTML (`"Clanker IDE Test Successful"`). Test fixture drift against live sandbox folder.
  - `tests/test_clanker_ide_sprint_acceptance.py::test_04_editor` — **FAILED**: Same sandbox fixture drift via `/api/workspace/file`.
  - `tests/test_clanker_ide_sprint_acceptance.py::test_07_live_preview` — **FAILED**: `ConnectionRefusedError` against hardcoded external localhost port because the test assumes a pre-started dev server.
  - `tests/test_document_intelligence.py::test_11_delete_document_cleans_indexes_and_files` — **FAILED**: `AssertionError: 6 != 1` on pre-delete search (`UniqueSearchToken_Zeta9981`), caused by 5 leftover records from prior runs in the shared `data/clanker.db` (non-isolated test DB).
- **Clanker Forge Suite (`clanker-forge`, `..\venv\Scripts\python.exe -m pytest tests -q`)**: **`11 passed`** (`4.41s`).
