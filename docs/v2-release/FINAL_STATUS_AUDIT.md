# Clanker V2 — Final Completion & Status Audit

> **Audit Date:** 2026-12-19  
> **Branch Audited:** `feat/clanker-v2` (`1f0d1ec`) vs `main` (`5366962`, tagged `v1-baseline`)  
> **Mode:** **AUDIT ONLY** — no application source code, data, configuration, or git refs were modified.  
> **Scope Status:** **FROZEN** (no new features, no architectural redesign).

---

## 1. Repository, Branch & Runtime Layout

- **Active branch:** `feat/clanker-v2` tracking `origin/feat/clanker-v2` (`1f0d1ec prompt`).
- **Baseline branch:** `main` tracking `origin/main` (`5366962 deepseek harness`), tagged `v1-baseline`.
- **Other branches:** None (only `main` and `feat/clanker-v2`, both synced with `origin`).
- **Remote:** `https://github.com/ashmit751/Clanker.git`.
- **Working tree:** **Clean** (`git status --short` returned zero modified or untracked files at audit start).
- **Branch divergence:** `0` commits behind `main`, `3` commits ahead of `main`:
  1. `0f68324 deep seek` — V2 Phase 1 Core Runtime (`runtime/dsh/`, `app/runtime/`, `ollama_proxy_service.py`, `runtime_routes.py`).
  2. `92eb5a3 Create V2_IMPLEMENTATION_CHECKLIST.md` — V2 implementation checklist.
  3. `1f0d1ec prompt` — Execution-first policy overlay (`execution_policy.py`, `storefront_builder.py`, orchestrator/chat/DSH wiring, tests).
- **Diff size vs `main`:** 22 files changed, `+15,973` / `-19` lines (`runtime/dsh/package-lock.json` accounts for 11,354 lines). Zero V1 modules deleted.
- **V1 / V2 coexistence:** Controlled by `V2_RUNTIME_ENABLED: bool = False` in `app/core/config.py`. V1 remains the default runtime on `/api/chat/conversations/{id}/send` unless `use_v2_runtime: true` is passed or `V2_RUNTIME_ENABLED=true` is set. DeepSeek Harness is isolated in `runtime/dsh/` (`node_modules/` gitignored) and communicates solely via async stdio JSON-RPC 2.0 + loopback-authenticated proxy `/api/ollama/v1/*`.
- **Application entry points:**
  - Backend: `run.py` → `uvicorn.run("app.main:app", host=settings.APP_HOST, port=settings.APP_PORT)`.
  - FastAPI factory: `app/main.py` (`create_app()`, 16 routers registered, static SPA mounted from `frontend/`).
  - Launchers: `start.bat`, `HOST_CLANKER.bat`, `HOST_CLANKER.exe`, `start_background.vbs`, `host.py`, `tunnel.bat`.
  - Frontend: `frontend/index.html` + `frontend/assets/{app.js,documents.js,automation.js,style.css,minimal-mode.css,clanker-design-system.css,automation.css}`.
  - Standalone package: `clanker-forge/` (CLI/API package, not imported by `app/`).
- **Important ignored/local files:**
  - `.env` (gitignored, defines 11 keys: `OLLAMA_HOST`, `OLLAMA_MODEL`, `OLLAMA_CODER_MODEL`, `OLLAMA_TIMEOUT`, `APP_HOST`, `APP_PORT`, `APP_DEBUG`, `APP_LOG_LEVEL`, `DATABASE_URL`, `SYSTEM_PROMPT_FILE`, `OLLAMA_MODELS_DIR` — values not printed).
  - `data/clanker.db` (`954 KB` + `4.17 MB` `-wal`), `data/dsh_home/` (persisted `session.v4.jsonl.zstd` logs from Phase 1 tests), `data/backups/v1-pre-v2/` (pre-V2 DB + `.env` + `active_workspace.json` snapshot), `data/documents/`, `data/reference_library_index.db`.
  - `runtime/dsh/node_modules/` (gitignored npm installation of `@deepseek-ai/dsh@0.3.0-rc.4`).
  - `bin/cloudflared.exe` (`55.4 MB`, gitignored). Note duplicate `tools/cloudflared.exe` (`42.9 MB`) also exists in repo tree.
  - Repo-root clutter: 0-byte `clanker.db` (real DB is `data/clanker.db`) and 0-byte `Mock for testing`.

---

## 2. CRITICAL Live Observation

During live endpoint probing on `http://127.0.0.1:7842` (PID `9084`, started `2026-12-19 10:06:54`):
- `/api/runtime/health` and `/api/runtime/capabilities` returned **HTTP 200 with `frontend/index.html` HTML** instead of JSON!
- **Root cause:** The running `python run.py` process (PID `9084`) was launched *before* the V2 code changes were loaded (`APP_DEBUG=false`, so uvicorn does not auto-reload), **and** the SPA catch-all route `@app.get("/{path:path}")` in `app/main.py:81-86` returns `index.html` with HTTP `200` for any unregistered `/api/*` path instead of `404 JSON`.
- The backend **must be restarted** to serve the current `feat/clanker-v2` code (including `/api/runtime/*` and execution-first routing).

---

## 3. Final Completion Matrix

Status legend:
1. **Complete and verified** — tested end-to-end or via passing automated + live evidence.
2. **Implemented but not fully verified** — code exists and unit tests pass, but live end-to-end verification against the restarted V2 server or real runtime dependency is incomplete.
3. **Partially implemented** — core pieces exist, agreed V2 scope items remain unbuilt.
4. **Broken** — active defect observed during this audit.
5. **Missing from the agreed scope** — planned in `docs/v2-audit/` roadmap but not implemented in code.

| Subsystem | Current Status | Evidence | Remaining Work | Priority |
|---|---|---|---|---|
| **Core Runtime & DSH Adapter (`app/runtime/`, `runtime/dsh/`)** | Implemented but not fully verified | `@deepseek-ai/dsh@0.3.0-rc.4` isolated under `runtime/dsh/`; `clanker.cordis.patch.yml` trims 30 → 6 core tools; `test_v2_phase1_runtime.py` **8/8 passed**; Phase 1 live E2E recorded (`2.50s` init, `TTFT=3.86s`, `read` tool OK). **However:** running server PID `9084` is stale (does not serve `/api/runtime/*`); `V2_RUNTIME_ENABLED=False` default; native mid-turn JSON-RPC `cancel` missing in DSH; `pwsh-sandbox` ACL confinement unverified live. | Restart server on `feat/clanker-v2` and verify `/api/runtime/health` + `/api/runtime/capabilities` + one live DSH chat turn; decide whether `V2_RUNTIME_ENABLED` stays opt-in for this merge. | **P0 (Blocker)** |
| **Ollama Integration & Loopback Proxy (`ollama_service.py`, `ollama_proxy_service.py`)** | Complete and verified (with context-size caveat) | `GET /api/ollama/health` → `200 {"status":"ok"}`; `ollama ps` shows `qwen3:8b` loaded `100% GPU`, `8192` ctx, `6.2 GB`; live diagnostic recorded `ttft_s=4.086`, **`60.27 tok/s`**, `load_duration_s=0.002`; proxy enforces bearer auth (`401` on invalid/missing). **Caveat:** latest live V1 prompt hit **`prompt_eval_count: 8092 / 8192`**, and requesting `num_ctx: 2048` on direct Ollama timed out (>30s) due to model reallocation. | Tighten V1 prompt context trimming to avoid pressing the `8192` ceiling; avoid sending mismatched `num_ctx` values that trigger reloads. | **P1 (High)** |
| **Chat Interface & Streaming (`chat_routes.py`, `chat_engine.py`, `frontend/`)** | Implemented but not fully verified (offline defect) | SSE streaming, conversation CRUD (`124` convs, `840` msgs), diagnostics, regenerate/edit/undo routes all implemented; `test_unified_conversational_interface.py` **8/8 passed**; `test_behavior_and_usefulness.py` **9/9 passed**. **Defects:** `frontend/index.html` loads Monaco, xterm, and marked.js from `cdn.jsdelivr.net` (breaks offline IDE/chat rendering); SPA catch-all returns `200 HTML` for missing `/api/*` paths. | Return JSON `404` for unknown `/api/*` routes in `app/main.py`; verify live UI streaming after server restart. Vendor CDN assets locally (optional if internet expected, P1 for pure local-first). | **P1 (High)** |
| **Execution-First Policy & Storefront (`execution_policy.py`, `storefront_builder.py`)** | Complete and verified (unit/integration); live restart pending | `tests/test_execution_first.py` **8/8 passed** (storefront creation, file modification, deploy blocker honesty, secret non-leakage, answer/plan non-execution, failure reporting, `/api/runtime/classify` & `/capabilities`). Fixed `"page "` vs `"homepage"` collision. **Note:** Automated deploy covers `vercel`/`netlify` only; `wrangler`/`gh` are probe-only. | Restart server PID `9084` so live chat picks up execution-first handlers; run 1 live UI smoke test for creation + modification + explanation. | **P0 (Blocker)** |
| **Agent Orchestration & Tool Execution (`unified_orchestrator.py`, `tools.py`, `codex_service.py`, `mini_swe_service.py`)** | Implemented but not fully verified | `test_agent_reliability.py` **7/7 passed**; `test_engine_integrations.py` passed inside broader 69/70 run. V1 `<TOOL_CALL>` loop works; `dsh_runtime_adapter` does **not** yet expose V1's custom Brain/Document/n8n tools over MCP. | Keep V1 orchestration default until Phase 2+ MCP bridges exist (do NOT flip `V2_RUNTIME_ENABLED=True` globally before release). | **P1 (Decision)** |
| **Obsidian Brain & Persistent Memory (`obsidian_vault_service.py`, `memory_service.py`)** | Complete and verified (V1); Missing V2 MCP bridge | Live `GET /api/vault/status` → `available: true`, `E:\vault\Clanker Brain`, **59 notes**; live `POST /api/vault/search` returned **4 hits**; `test_obsidian_vault.py` + `test_obsidian_retrieval_intelligence.py` passed (within 69/70 run). SQLite `memories: 5`, `structured_memories: 2`. **V2 gap:** Not yet exposed as an MCP server to DeepSeek Harness (roadmap Phase 2). | Decide for release freeze: keep V1 Brain active (working) and defer DSH MCP Brain server to post-merge V2.1 (recommended to respect scope freeze). | **P2 (Deferred / Scope Decision)** |
| **Clanker Code / IDE (`workspace_service.py`, `terminal_service.py`, `git_service.py`)** | Implemented but not fully verified | `test_workspace.py` passed; ConPTY terminal (`pywinpty`) + file CRUD + `is_safe_path()` root-protection guards implemented. **Caveats:** `frontend/index.html` relies on `cdn.jsdelivr.net` for Monaco & xterm; `shell=True` used in 3 places (`shell_service.py:523,534`, `workspace_service.py:1400`); live pre-existing port `3000` (`python -m http.server 3000`, PID `6852`) running. Earlier audit noted `test_clanker_ide_sprint_acceptance.py` stale assertions (not re-run destructively here). | Confirm live IDE editor + PowerShell ConPTY terminal after restart; review/harden `shell=True` sites post-release or before LAN exposure. | **P1 (High)** |
| **Clanker Forge (`clanker-forge/`)** | Partially implemented (standalone only) | `clanker-forge/tests` **11/11 passed** in `4.61s`; CLI/API/RAG/evals exist in `clanker-forge/`. **Zero imports** from `app/` — completely disconnected from Clanker gateway/IDE/DSH runtime. | Document as standalone companion tool for V2 release merge (integrating into `app/` would violate scope freeze). | **P2 (Deferred)** |
| **PDF & Document Intelligence (`document_parser_service.py`, `document_retrieval_service.py`, `document_routes.py`)** | Complete and verified (live); test isolation broken | Live `GET /api/documents` returned 3 real indexed docs (2 PDFs + 1 OCR PNG with honest `visual_limitations`); live `POST /api/documents/search` returned **6 hits** (`document_chunks: 7`, `document_chunks_fts: 7`). **Broken test:** `test_document_intelligence.py::test_11_delete_document_cleans_indexes_and_files` failed (`AssertionError: 6 != 1`) because tests share live `data/clanker.db`. | Isolate pytest tests onto a temp SQLite DB (and clean test-polluted rows from `data/clanker.db` with backup). | **P0 (Test Hygiene Blocker)** |
| **Automation & n8n (`workflow_engine.py`, `workflow_routes.py`, `n8n_service.py`, `scheduler_service.py`)** | Partially implemented | Live `GET /api/workflows` returned **35** workflows (`workflows: 33` DB rows + built-ins/state); `n8n` CLI detected at `C:\Users\win10\AppData\Roaming\npm\n8n.ps1`, not currently running on port `5678`. Scheduler actively runs `check_reminders` (15s), `process_scheduled_posts` (30s), and a 1-minute routine (`Why I Work`). **Security risk:** `Credential.data_json` stored as **plaintext JSON** in SQLite (`workflow_routes.py:630`), masked only on read! | Keep n8n optional; add encryption-at-rest for `Credential.data_json` before storing real external secrets (flagged in Security Audit). | **P1 (Security)** |
| **Local System Interaction & Permissions (`pc_action_service.py`, `safe_tools.py`, `dsh_adapter.py`)** | Partially implemented (security boundary gaps) | `pc_action_service.py` is allowlist-based (`folder`/`url`/`app`, `shell=False`); `safe_tools.py` classifies 3 permission tiers (`READ`/`CONTROLLED_WRITE`/`PRIVILEGED_EXECUTION`); `dsh_adapter.py` fails closed on `approval/request` timeout/cancel; `workspace_service.delete_node` checks `is_safe_path()`. **Critical gaps:** `APP_HOST=0.0.0.0` exposes **all unauthenticated `/api/*` routes** (terminal, file write/delete, runtime approvals, vault, docs, workflows) to the LAN with `CORS allow_origins=["*"]`! Only `/api/ollama/v1/*` has bearer auth. | Bind `APP_HOST=127.0.0.1` by default OR add gateway API token middleware before merge into `main`; restrict CORS origins. | **P0 (Security Blocker)** |
| **Voice (`tts_service.py`, `voice_routes.py`)** | Partially implemented (TTS only) | Cloud `edge-tts` synthesis & streaming routes implemented (`logs/jenny_test.mp3` etc. exist). **Missing:** Zero local STT (`whisper`/`sensevoice`/`SpeechRecognition`) in `app/`; `edge-tts` requires internet (not offline local-first). | Mark STT & local offline TTS as out-of-scope / V2.1 per scope freeze; verify `edge-tts` does not block text chat when offline. | **P2 (Deferred)** |
| **Settings, Configuration & Model Management (`settings_routes.py`, `config.py`, `router.py`, `model_*_service.py`)** | Complete and verified (with stale-server note) | `config.py` centralizes Ollama, V2 DSH, Bonsai, Obsidian, Docs, Reference Library settings; `ModelRouter` capability checks verified in `test_v2_phase1_runtime.py`; `.env` present and gitignored. **Note:** Running server PID `9084` does not reflect current `config.py` V2 fields until restarted. | Restart server; fix `BONSAI_ENABLED=True` default if Bonsai isn't used (currently harmless unless selected, avoids confusion). | **P1 (Minor)** |

---

## 4. Honest Release Verdict

**`feat/clanker-v2` is NOT ready for immediate blind merge — it is ready for a short, controlled release-hardening pass before merging into `main`.**

Specifically:
- **Zero V1 regressions were introduced** by the 3 V2 commits (`app/runtime/` + execution-first overlay are cleanly isolated behind `V2_RUNTIME_ENABLED=False` and additive handlers).
- **However, 4 concrete P0 blockers must be resolved (or explicitly signed off) before merging:**
  1. Restart the stale live server (`PID 9084`) and complete live E2E verification of `/api/runtime/*` and execution-first endpoints.
  2. Close the **SPA catch-all bug** returning `200 OK` HTML for missing `/api/*` paths.
  3. Close the **LAN-exposed unauthenticated API risk** (`APP_HOST=0.0.0.0` + `CORS *` + no auth on terminal/workspace/approvals).
  4. Isolate pytest onto a temporary SQLite database (and restore/clean test rows polluting `data/clanker.db`, including `test_11_delete_document_cleans_indexes_and_files`).
