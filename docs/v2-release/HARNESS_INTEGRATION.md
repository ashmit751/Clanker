# Clanker V2 — DeepSeek Harness Integration Report

> **Date:** 2026-12-19  
> **Branch:** `feat/clanker-v2` (no branch switch, no merge into `main`)  
> **Runtime:** `@deepseek-ai/dsh@0.3.0-rc.4` (`runtime/dsh/`, Node `v24.18.0`)

---

## 1. Initial Audit Findings (Before Phase 1 Edits)

Tracing real execution paths (not docs or comments) showed:
- `@deepseek-ai/dsh@0.3.0-rc.4` **was** installed and isolated in `runtime/dsh/node_modules/`, with working `DshRuntimeAdapter` and `OllamaProxyService`.
- **However, Clanker was NOT running on Harness by default:**
  1. `app/core/config.py` defaulted `V2_RUNTIME_ENABLED = False`, so ordinary UI chat bypassed Harness and executed the V1 Python `unified_orchestrator` / `<TOOL_CALL>` loop.
  2. `frontend/assets/app.js` had zero handling for `tool_call`, `tool_result`, or `approval_request` SSE events.
  3. `app/routes/chat_routes.py` only wired DSH inside `/send` (omitting active workspace fallback when `folder_path` was unset, and bypassing DSH in `/regenerate` and `/edit-and-send`).
  4. `runtime/dsh/clanker.cordis.patch.yml` statically listed only 4 models (`qwen3:8b`, `qwen2.5-coder:7b`, `qwen3:14b`, `qwen2.5-coder:1.5b`), preventing newly configured models like `qwen3.5:9b` from registering automatically.
  5. `app/runtime/router.py` and `app/routes/ollama_routes.py` fell back to hardcoded `"qwen2.5-coder:7b"` ahead of or alongside `OLLAMA_MODEL`.
  6. `app/main.py` bound `APP_HOST=0.0.0.0` with `CORS *` and masked unregistered `/api/*` paths with `200 index.html`.

---

## 2. What DeepSeek Harness Already Provided vs What We Integrated

### Provided natively by `@deepseek-ai/dsh@0.3.0-rc.4`
- Cordis plugin lifecycle & overlay patching (`--patch clanker.cordis.patch.yml`).
- Headless stdio JSON-RPC 2.0 SDK server (`--profile sdk`, `initialize`, `session/query`, `session/resume`, `session/wait`, `session/working-directory/set`, `shutdown`).
- Agent execution loop, OpenAI-compatible provider client (`dsh-llm-pi-ai`), tool execution lifecycle (`tool/call`, `tool/result`), and core coding/file tools (`read`, `write`, `edit`, `glob`, `grep`, `pwsh`).
- Workspace sandbox (`workspace-write`), interactive approval RPC (`approval/request`), and compressed session persistence (`session.v4.jsonl.zstd`).

### Integrated / Changed in This Phase
1. **`runtime/dsh/clanker.cordis.patch.yml`** — replaced static 4-model YAML with a dynamic `!!js` array including `qwen3.5:9b` plus automatic registration of any `process.env.CLANKER_OLLAMA_MODEL`.
2. **`app/core/config.py`** — set `V2_RUNTIME_ENABLED: bool = True` (Harness is now the default primary runtime with instant `V2_RUNTIME_ENABLED=false` rollback), `APP_HOST: str = "127.0.0.1"` loopback default, `OLLAMA_CODER_MODEL: str = ""` optional override, and `DSH_PERMISSION_MODE: str = "workspace-write"`.
3. **`app/runtime/router.py`** — removed hardcoded `qwen2.5-coder:7b` primacy; routes coding/general/document/summarization dynamically from `OLLAMA_MODEL` + optional `OLLAMA_CODER_MODEL` + `/api/show` capability probe.
4. **`app/routes/ollama_routes.py`** — removed hardcoded `qwen2.5-coder:7b` default fallback on `/models` and `/config` (falls back to `settings.OLLAMA_MODEL`).
5. **`app/routes/chat_routes.py`** — `/send`, `/regenerate`, and `/edit-and-send` now route through `dsh_runtime_adapter.run_stream()` by default (with graceful V1 fallback if Node/`dsh` is missing); resolves active workspace when `folder_path` is omitted; forwards `tool_call`, `tool_result`, and `approval_request` SSE events.
6. **`app/main.py`** — returns JSON `404` for unknown `/api/*` paths, adds `is_relative_to()` static file path-traversal guard, and restricts CORS to localhost origins when bound to loopback.
7. **`frontend/assets/app.js`** — minimal surgical SSE handler (~31 lines, zero UI redesign) to display `tool_call`/`tool_result` progress and inline Approve Once / Deny cards calling `POST /api/runtime/approvals/{request_id}`.
8. **`tests/test_v2_phase1_runtime.py`** — added test verifying `V2_RUNTIME_ENABLED=True`, `APP_HOST=127.0.0.1`, JSON `404`, config-driven router preference for `qwen3.5:9b`, and default `/send` routing through DSH with tool/approval events.

### Reused from Clanker (Preserved Intact)
- Existing FastAPI gateway, SSE transport, SQLite conversation persistence, telemetry service, minimal/classic frontend UI.
- Loopback-authenticated `OllamaProxyService` (`_ensure_vram_headroom`, `think=False` for `qwen3*`, live token listener).
- `app/runtime/execution_policy.py` and `app/services/storefront_builder.py`.
- All V1 subsystems remain intact and untouched (Obsidian Brain, Document Intelligence, IDE/Codex/mini-SWE, `clanker-forge`, n8n/Workflows, TTS).

### Remaining Legacy `qwen2.5-coder:7b` References (Outside Phase 1 Core)
Still present as optional fallbacks inside non-core engines (not changed in Phase 1 to keep diff minimal):
- `app/services/codex_service.py` (lines 405, 425, 496, 670)
- `app/services/mini_swe_service.py` (lines 99, 170, 313) & `app/services/mini_swe_runner.py` (line 148)
- `app/services/model_manager_service.py` (line 23)
- `app/routes/integration_routes.py` (line 48)
- `app/ai/tools.py` (lines 2104, 2160)

---

## 3. Model Strategy Update — Qwen 9B-Class Investigation

- **Selected candidate:** **`qwen3.5:9b`** (official Ollama library default tag `q4_K_M`).
  - Components observed during live `ollama pull qwen3.5:9b`: `921 MB` vision projector (`f836f08f9211`) + `5.6 GB` LLM weights (`02d45dc1cf45`) = **~6.5 GB on disk** (`E:\OllamaModels` has `238.02 GB` free).
  - Native capabilities advertised: **tool calling**, **thinking** (disabled automatically during agent loops by `ollama_proxy_service.py` because `"qwen3"` matches `"qwen3.5:9b"`), **native multimodal vision**.
- **Critical hardware reality (DO NOT assume it fits yet!):**
  - On this RTX 5060 (`8,151 MiB` total), idle Windows desktop consumes **`1,339 MiB` VRAM** (`6,558 MiB` free).
  - Already-measured `qwen3:8b` (`5.2 GB` Q4_K_M) at `num_ctx=8192` consumes **`7,281 MiB` total / only `616 MiB` free VRAM**!
  - Therefore **`qwen3.5:9b` (~6.5 GB weights + vision projector)** is **NOT yet verified to fit comfortably in 8 GB VRAM**; it may spill into system RAM or require `num_ctx=4096` / a text-only or lower-quant variant.
- **Current status:** `ollama pull qwen3.5:9b` is still downloading in the background (`task-20854`, ~5.0 MB/s). `.env` remains on verified `OLLAMA_MODEL=qwen3:8b` until `qwen3.5:9b` completes and is benchmarked directly against DeepSeek Harness on this machine.

---

## 4. Remaining Limitations

1. **DSH error propagation for missing model:** In live Test 8, passing `nonexistent-model-xyz:99b` did **not** crash the gateway (`200`), but DSH swallowed the upstream error instead of emitting a `type="error"` SSE event (`TEST8_ERROR_EVENTS=0`). Needs upstream/adapter error capture inspection in Phase 2.
2. **Mid-turn native cancel:** `dsh-sdk-jsonrpc-server` has no native mid-turn JSON-RPC `cancel` RPC; `cancel_session()` currently fails closed pending approvals and releases gateway waiting.
3. **Subprocess sandbox ACLs:** `node-pty` / `koffi` / `dsh-subprocess-local` postinstall scripts were skipped under npm 11; `read` works cleanly, while `pwsh-sandbox` ACL confinement needs live verification in Phase 3.
4. **V1-only tools not yet on MCP:** Obsidian Brain, Document Intelligence, n8n, and `clanker-forge` are intentionally deferred to Phases 2–5 MCP adapters per scope boundary.
5. **Cold-start latency:** First Ollama turn after boot took `68.46s` while loading `qwen3:8b` concurrently with the `qwen3.5:9b` disk/network download; subsequent warm turns ran in **`1.85s` (`ttft=0.089s`, `63.75 tok/s`)**.
