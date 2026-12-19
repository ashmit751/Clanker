# Clanker V2 — Verification & Test Results

> **Audit Date:** 2026-12-19  
> **Host:** Windows 10 Pro | Intel Core i5-12400F | NVIDIA GeForce RTX 5060 (8,151 MiB VRAM) | 16 GB DDR4 RAM | Python `3.12.10` | Ollama (`qwen3:8b` loaded)  
> **Rule:** Every result below was actually executed or explicitly marked NOT RUN / historical.

---

## 1. Automated Test Suites Executed During Audit

### A. V2 Runtime, Execution-First & Core Chat Regression (run immediately prior to audit on `1f0d1ec`)
```
venv\Scripts\python.exe -m pytest tests/test_execution_first.py tests/test_v2_phase1_runtime.py tests/test_unified_conversational_interface.py tests/test_agent_reliability.py tests/test_behavior_and_usefulness.py -v
```
- **Result:** **`40 passed, 0 failed, 86 warnings in 10.53s`**
- Suites included:
  - `tests/test_execution_first.py`: **8/8 passed** (task classifier, passive-tutorial detector, storefront creation, real file edit, deploy blocker honesty + secret redaction + authorized deploy verify, explanation/plan non-execution, honest tool failure report, `/api/runtime/capabilities` & `/api/runtime/classify`).
  - `tests/test_v2_phase1_runtime.py`: **8/8 passed** (3-tier permissions, workspace snapshot secret redaction, Ollama proxy auth/payload/streaming, model router tool capability preference, DSH approval/cancel roundtrip, DSH binary detection & health endpoint).
  - `tests/test_unified_conversational_interface.py`: **8/8 passed**.
  - `tests/test_agent_reliability.py`: **7/7 passed**.
  - `tests/test_behavior_and_usefulness.py`: **9/9 passed**.

### B. Broader Subsystem Regression Suite (executed during this audit)
```
venv\Scripts\python.exe -m pytest tests/test_obsidian_vault.py tests/test_obsidian_retrieval_intelligence.py tests/test_performance_optimization.py tests/test_telemetry.py tests/test_workspace.py tests/test_engine_integrations.py tests/test_document_intelligence.py -q --tb=short
```
- **Result:** **`69 passed, 1 failed, 32 warnings in 21.79s`**
- **Failure:**
  - `tests/test_document_intelligence.py::TestDocumentIntelligenceV1::test_11_delete_document_cleans_indexes_and_files`
  - Error: `AssertionError: 6 != 1` (line 387: `self.assertEqual(len(pre_hits), 1)`).
  - **Root cause:** Non-isolated test suite writes directly to shared `data/clanker.db`, which already holds leftover indexed rows matching the query.

### C. Clanker Forge Standalone Suite (executed during this audit)
```
venv\Scripts\python.exe -m pytest clanker-forge\tests -q
```
- **Result:** **`11 passed, 0 failed, 1 warning in 4.61s`**

### D. Suites Explicitly NOT Executed During Audit (Mutation / Pre-Existing Fragility)
- `tests/test_clanker_ide_sprint_acceptance.py` — skipped (previously audited as having stale sandbox HTML assertions and expecting a pre-started dev server).
- `tests/test_reference_library.py` — skipped (mutates tracked file `brain/references/repositories/test_dashboard_kit.md`).
- `tests/test_codex_ide_acceptance.py`, `tests/test_ide_acceptance.py`, `tests/test_mini_swe_integration.py`, `tests/test_bonsai_integration.py`, `tests/test_obsidian_brain_acceptance.py`, `tests/test_obsidian_brain_live_link.py`, `tests/test_system_integration_acceptance.py` — not re-run in this read-only audit pass to avoid mutating live workspaces/DB.

---

## 2. Live Runtime Workflow Checks (`http://127.0.0.1:7842` & `11434`)

| Workflow / Endpoint | Method | Actual Result | Status |
|---|---|---|---|
| Ollama daemon health | `GET /api/ollama/health` | `200 {"status":"ok","message":"Ollama is running"}` | **PASS** |
| Ollama loaded models | `ollama ps` | `qwen3:8b`, `6.2 GB`, `100% GPU`, `8192` ctx, `24h` keep-alive | **PASS** |
| Direct Ollama minimal chat (`num_ctx=2048`) | `POST 127.0.0.1:11434/api/chat` | **`TimeoutError: timed out` (>30s)** — requesting `num_ctx: 2048` against a model pinned at `8192` triggered llama.cpp reallocation/reload | **WARN (Context mismatch)** |
| Latest live V1 generation diagnostics | `GET /api/chat/diagnostics` | `model=qwen3:8b`, `total=17.126s`, `load=0.002s`, `ttft=4.086s`, `prompt_eval_count=8092`, `eval_count=788`, **`60.27 tok/s`** | **PASS (Context near limit: 8092/8192)** |
| V2 Runtime health | `GET /api/runtime/health` | `200` returning **`frontend/index.html`** (running PID `9084` started `10:06:54` before V2 routes were loaded; SPA catch-all masked 404) | **FAIL (Stale server + catch-all bug)** |
| V2 Runtime capabilities | `GET /api/runtime/capabilities` | `200` returning **`frontend/index.html`** (same stale PID `9084` root cause) | **FAIL (Stale server + catch-all bug)** |
| Obsidian Vault status | `GET /api/vault/status` | `200 {"available":true,"vault_path":"E:\\vault\\Clanker Brain","note_count":59}` | **PASS** |
| Obsidian Vault search | `POST /api/vault/search {"query":"clanker"}` | `200`, returned **4** matching notes | **PASS** |
| Document library listing | `GET /api/documents` | `200`, **3** indexed docs (2 PDFs + 1 OCR PNG with honest `visual_limitations`) | **PASS** |
| Document semantic/FTS search | `POST /api/documents/search {"query":"Clanker"}` | `200`, returned **6** hits | **PASS** |
| Conversations listing | `GET /api/chat/conversations` | `200`, `124` conversations (includes pytest-generated `ExecFirst DeployFail`, confirming DB pollution) | **PASS (Data hygiene issue)** |
| Workflows listing | `GET /api/workflows` | `200`, **35** workflows returned | **PASS** |
| n8n status probe | `GET /api/workflows/n8n/status` | Returned `200` HTML (route does not exist; `n8n` CLI installed at `%APPDATA%\npm\n8n.ps1`, not running on port `5678`) | **INFO (Not running)** |
| Port `3000` dev server | `GET http://127.0.0.1:3000` | `200 OK` (`1,712` bytes) served by PID `6852` (`python -m http.server 3000`) | **PASS** |
| Live V2 DSH E2E (recorded earlier in Phase 1) | Real `@deepseek-ai/dsh@0.3.0-rc.4` + `qwen3:8b` | Init `2.50s` / `213.5 MB` RSS; chat `TTFT=3.86s`, `TOTAL=4.26s`; `read` tool `TOTAL=1.96s` (`session.v4.jsonl.zstd` under `data/dsh_home/sessions/`) | **PASS (Historical Phase 1 run)** |
| Live chat UI + restart persistence after V2 code | Restarted PID on `1f0d1ec` | **Not run during this read-only audit** (would require stopping/restarting live user PID `9084`) | **NOT RUN (Required as Task B1)** |
| Live n8n workflow execution | n8n daemon on `5678` | **Not run** (n8n daemon is not running) | **NOT RUN** |

---

## 3. Hardware & Resource Snapshot (Measured 2026-12-19)

- **OS:** Microsoft Windows 10 Pro
- **RAM:** `16,581,948 KB` (~15.8 GB usable) total | **`3,606,840 KB` (~3.4 GB) FREE** right now (tight headroom!)
- **GPU:** NVIDIA GeForce RTX 5060 — `8,151 MiB` total | **`6,717 MiB` used** | **`1,180 MiB` free** | `1%` utilization (`qwen3:8b` accounts for ~6.2 GB VRAM at `num_ctx: 8192`).
- **Disk / Duplicate binaries:**
  - `bin/cloudflared.exe` (`55.4 MB`) + `tools/cloudflared.exe` (`42.9 MB`)
  - `data/clanker.db` (`954 KB`) + `data/clanker.db-wal` (`4.17 MB`), plus unused 0-byte `clanker.db` at repo root.
- **Background jobs observed in `logs/clanker.log`:**
  - `check_reminders` every `15s`
  - `process_scheduled_posts` every `30s`
  - `ROUTINE EVERY 1M: Why I Work` (triggers TTS/routine every `60s`)
  - Periodic Obsidian Vault indexing (`59 notes`)
  - Unconditional `ollama_service.preload_model()` task 2s after startup (`app/main.py:100-103`)

---

## 4. Security Observations Summary

| Finding | Severity | Evidence |
|---|---|---|
| LAN-exposed unauthenticated API (`APP_HOST=0.0.0.0` + `CORS allow_origins=["*"]`) | **Critical** | `app/core/config.py:40`, `app/main.py:46-52`; only `app/routes/ollama_routes.py:93-95` checks bearer auth. Terminal, file CRUD, delete, vault, documents, workflows, and DSH approvals have zero auth. |
| Plaintext workflow credentials in SQLite | **High** | `app/routes/workflow_routes.py:630` writes `data_json=json.dumps(req.data)`. Masked on read (`to_dict(mask_secrets=True)`), not encrypted at rest. |
| `shell=True` subprocess execution (3 sites) | **Medium** | `app/services/shell_service.py:523,534`, `app/services/workspace_service.py:1400`. |
| SPA catch-all lacks `is_relative_to()` check & masks `/api/*` 404s | **Medium** | `app/main.py:81-86` (`file_path = static_dir / path`). |
| External CDN scripts in local-first app | **Low / Offline Risk** | `frontend/index.html` pulls `monaco-editor`, `xterm`, `marked` from `cdn.jsdelivr.net`. |
| **Positive safeguards confirmed** | Good | `ollama_proxy_service` enforces loopback bearer token (`401`); `workspace_service.delete_node` enforces `is_safe_path()` and blocks deleting roots; `pc_action_service` uses allowlist + `shell=False`; `execution_policy.probe_deployment_capabilities` never returns credential values; `dsh_adapter` fails closed on approval timeout/cancel; `clanker.cordis.patch.yml` disables DeepSeek cloud telemetry & cloud LLMs. |
