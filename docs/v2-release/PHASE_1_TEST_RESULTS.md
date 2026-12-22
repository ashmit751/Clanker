# Clanker V2 — Verification & Test Results

> **Date:** 2026-12-22  
> **Hardware:** Windows 10 Pro | Intel Core i5-12400F | NVIDIA GeForce RTX 5060 (`8,151 MiB` VRAM) | `16 GB` DDR4 RAM  
> **Runtime:** `@deepseek-ai/dsh@0.3.0-rc.4` (Node `v24.18.0`) + FastAPI (`127.0.0.1:7845` isolated E2E / `7842` default) + Ollama `0.40.11` (`E:\OllamaModels`)  
> **Primary Target Tested Live:** **`qwen3.5:9b`** (`Q4_K_M`, `9.0B`, native `completion`/`vision`/`tools`/`thinking`)

---

## 1. Automated Unit & Regression Suites

| Command / Check | Result | Notes |
|---|---|---|
| `pytest tests/test_v2_capabilities_integration.py tests/test_v2_phase1_runtime.py tests/test_chat_message_controls.py tests/test_multiturn_stability.py tests/test_execution_first.py tests/test_unified_conversational_interface.py tests/test_agent_reliability.py -q --tb=short` (`task-21259`) | **`49 passed, 0 failed` (`12.05s`)** | 174 deprecation warnings (`datetime.utcnow()`, FastAPI `on_event`, Starlette `BlockingPortal`). |
| `node --check frontend/assets/app.js` | **`0` (OK)** | Clean JS syntax after adding Mermaid renderer, inline media styles, and timer HUD poll. |
| Stdio MCP handshake + `DshRuntimeAdapter.start()` (`task-21157`) | **`DSH_WITH_MCP_INIT_OK=True`** (`STDERR_TAIL=[]`) | Returned `{'name': 'clanker-mcp', 'version': '2.0.0'}` and all 8 tool definitions. |
| Pre-existing unrelated test (`test_document_intelligence.py::test_11_delete_document_cleans_indexes_and_files`) | **Pre-existing failure** (untouched) | `AssertionError: 6 != 1` due to leftover rows in shared `data/clanker.db`. |

---

## 2. Live End-to-End Verification (`qwen3.5:9b` + DSH + `clanker-mcp`)

### Run 1 — Full Capability E2E (`task-21240`, `2m7s`, `APP_HOST=127.0.0.1`, `APP_PORT=7845`, `OLLAMA_MODEL=qwen3.5:9b`)

| Check | Result | Measured Details |
|---|---|---|
| Boot & capability summary | **PASS** | `BOOT_S=5.05s`; `harness_enabled=true`, `harness_available=true`, `qwen3.5:9b` probed: `tools=true, vision=true, thinking=true, Q4_K_M, context_length=262144`. |
| Security: unauth MCP call | **PASS** | `POST /api/runtime/mcp/call` without bearer token → **`401`**. |
| Timers (`set_timer` + REST cancel) | **PASS** | `tools=['Calling tool mcp__clanker__set_timer']`, `db_found=1` (Timer ID 31), `total_s=44.38s` (cold model load), cancel `200 {'cancelled': True, 'timer_id': 31}`. |
| Memory Save (`remember_fact`) | **PASS** | `tools=['Calling tool mcp__clanker__remember_fact']`, `total_s=3.2s`, saved `QA_SECRET_COLOR is cerulean blue`. |
| Memory Recall (`recall_memory`, Run 1) | **FAIL → FIXED** | Raised `'VaultNote' object has no attribute 'rel_path'` (logged in `logs/clanker.log:136924`). Fixed both occurrences in `app/routes/runtime_routes.py` → `relative_path`. |
| Live Web Search (`web_search` + `read_webpage`) | **PASS** | Chained 3× `web_search` + 1× `read_webpage`, `has_url=True`, `total_s=27.17s`. (Caveat: DDGS returned GitHub/proxy URLs rather than `fastapi.tiangolo.com` in that single run.) |
| Image Generation (`generate_image`) | **PASS (Honest Blocker)** | Invoked `mcp__clanker__generate_image` (`11.04s`), honestly returned `provider_unavailable` setup options (ComfyUI `:8188`, A1111 `:7860`, `GEMINI_API_KEY`, `OPENAI_API_KEY`). Zero fake text images. |
| Diagrams (`mermaid`) | **PASS** | Returned valid ```` ```mermaid ```` `graph TD` diagram (`15.41s`). |
| Image Understanding (PNG upload → `qwen3.5:9b`) | **PASS** | Uploaded `qa_vision_probe.png` (`doc_id=4`), routed through `ollama_proxy_service` native vision (`4.44s`), returned exact `'CLANKER_VISION_88'`. |

### Run 2 — Memory Fix Retest (`task-21257`, `1m0s`, after `rel_path` → `relative_path` fix)

| Check | Result | Measured Details |
|---|---|---|
| Save in Conv 1 (`remember_fact`) | **PASS** | `tools=['Calling tool mcp__clanker__remember_fact']`, `errors=[]`, `45.22s` (cold load). Saved to `E:\vault\Clanker Brain\03 - Memory\QA Pref.md` + SQLite. |
| Recall in brand-new Conv 2 (`recall_memory`) | **PASS** | `tools=['Calling tool mcp__clanker__recall_memory']`, **`hit=True`**, `errors=[]`, **`3.42s`**. Returned exact `'QA_SECRET_COLOR is cerulean blue'` citing both `03 - Memory/QA Pref.md` and SQLite ID 6. |

### Bugs Caught & Fixed During Live Testing
1. **`app/routes/chat_routes.py`**: `doc_obj.storage_path` → `doc_obj.stored_path` (fixed `Stream error: 'Document' object has no attribute 'storage_path'`).
2. **`app/routes/chat_routes.py`**: `document_retrieval_service.search(...)` → `document_retrieval_service.search_chunks(...)`, plus wired actual RapidOCR chunk excerpts into the no-vision fallback path.
3. **`app/routes/runtime_routes.py`**: `VaultNote.rel_path` → `VaultNote.relative_path` in both `remember_fact` (append path) and `recall_memory`.

*Additional live observation from `logs/clanker.log` (`17:20:46`–`17:21:36`)*: The user's own Clanker instance on port `7842` (`qwen3:8b`) booted DSH cleanly, polled `list_timers` every 10s, and invoked `mcp__clanker__generate_image` live at `17:21:32`.

---

## 3. Actual Hardware Measurements (`RTX 5060 8 GB`, `num_ctx=8192`)

| Metric | `qwen3:8b` (current `.env`) | `qwen3.5:9b` (verified live via env override) |
|---|---|---|
| **Disk Size (`E:\OllamaModels`)** | `5.2 GB` | `6.6 GB` |
| **Native Vision** | No | **Yes** (`['completion', 'vision', 'tools', 'thinking']`) |
| **Ollama `/api/ps` Model Size** | `6.2 GB` | `6.39 GB` (`6,386,069,009 B`) |
| **GPU / CPU Split** | `100% GPU` | **`~85.4% GPU / ~14.6% CPU`** (`size_vram=5,451,095,735 B`) |
| **GPU VRAM Used / Free** | `7,281 MiB` / `616 MiB` | **`6,917 MiB` / `980 MiB`** |
| **Warm Generation Speed** | `63.75 tok/s` | `40.24–45.77 tok/s` (prior benchmark) |
| **Warm TTFT (Ollama)** | `0.089s` | ~`3–4s` end-to-end tool/vision turns |

---

## 4. Prior 30-Turn Stability Summary (Preserved on `main`)

| Metric | Before Fix (Baseline) | After Fix (`task-21087`) |
|---|---|---|
| Empty assistant turns | `16 / 30` | **`0 / 30`** |
| 1-token truncated turns | `28 / 30` | **`0 / 30`** |
| Cross-turn recall checks | `0 / 8` | **`8 / 8`** |
| DB message count | `44 / 60` | **`60 / 60`** |
| Prompt tokens (flat window) | Grew/overflowed | **`4,718–4,860`** |
| Speed | Degraded | **`60.3–67.7 tok/s`** |

---

## 5. Remaining Blockers & Follow-Ups

1. **Image Generation provider not configured/running:** Start ComfyUI (`:8188` + workflow JSON), A1111 (`:7860 --api`), or add `GEMINI_API_KEY` / `OPENAI_API_KEY` in `.env` to turn `generate_image` live.
2. **Local `.env` overrides:** `.env` still has `OLLAMA_MODEL=qwen3:8b` (no vision), `OLLAMA_CODER_MODEL=qwen2.5-coder:7b`, and `APP_HOST=0.0.0.0` (code default is `127.0.0.1`).
3. **Browser UI visual pass:** Hard-refresh (`Ctrl+F5`) after restarting Clanker to load `app.js?v=5.1` and visually inspect Mermaid rendering and the timer HUD pill.
4. **Offline CDN risk:** `mermaid@10` loads from `cdn.jsdelivr.net` (graceful code-block fallback when offline).
5. **DSH upstream limitations:** Silent error events on nonexistent model names (Phase 1 Test 8), no native mid-turn JSON-RPC cancel, and unverified `pwsh-sandbox` ACLs.
6. **Cleanup verified:** Zero leftover `qa_vision_probe.png` documents, zero `QA_SECRET_COLOR` memories, zero `QA_INTEGRATION_TIMER` reminders, and `E:\vault\Clanker Brain\03 - Memory\QA Pref.md` removed.
