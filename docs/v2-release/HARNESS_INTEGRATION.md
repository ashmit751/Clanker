# Clanker V2 — DeepSeek Harness Integration Report

> **Date:** 2026-12-22  
> **Branch:** `main` (HEAD `3a74294`, uncommitted capability integration edits — no push/merge performed)  
> **Runtime:** `@deepseek-ai/dsh@0.3.0-rc.4` (`runtime/dsh/`, Node `v24.18.0`)  
> **New Python Dependencies Added:** **None** (the stdio MCP server uses pure Python stdlib + loopback HTTP to the live gateway)

---

## 1. Initial Audit Findings (Before Phase 1 Edits)

Tracing real execution paths showed:
- `@deepseek-ai/dsh@0.3.0-rc.4` was installed and isolated in `runtime/dsh/node_modules/`, with working `DshRuntimeAdapter` and `OllamaProxyService`.
- **Originally, Clanker was NOT running on Harness by default:**
  1. `app/core/config.py` defaulted `V2_RUNTIME_ENABLED = False`, routing ordinary UI chat through the V1 Python loop.
  2. `frontend/assets/app.js` had zero handling for `tool_call`, `tool_result`, or `approval_request` SSE events.
  3. `app/routes/chat_routes.py` only wired DSH inside `/send` (bypassing DSH in `/regenerate` and `/edit-and-send`).
  4. `runtime/dsh/clanker.cordis.patch.yml` statically listed only 4 models.
  5. `app/runtime/router.py` and `app/routes/ollama_routes.py` fell back to hardcoded `"qwen2.5-coder:7b"`.
  6. `app/main.py` bound `APP_HOST=0.0.0.0` with `CORS *` and masked unregistered `/api/*` paths with `200 index.html`.

---

## 2. What DeepSeek Harness Provides vs What We Integrated

### Provided natively by `@deepseek-ai/dsh@0.3.0-rc.4`
- Cordis plugin lifecycle & overlay patching (`--patch clanker.cordis.patch.yml`).
- Headless stdio JSON-RPC 2.0 SDK server (`--profile sdk`: `initialize`, `session/query`, `session/resume`, `session/wait`, `session/working-directory/set`, `shutdown`).
- Agent execution loop, OpenAI-compatible provider client (`dsh-llm-pi-ai`), tool execution lifecycle (`tool/call`, `tool/result`), and core coding/file tools (`read`, `write`, `edit`, `glob`, `grep`, `pwsh`).
- Native MCP client (`mcp-manager`) supporting eager stdio MCP servers (`mcp__<server>__<tool>`).
- Workspace sandbox (`workspace-write`), interactive approval RPC (`approval/request`), and compressed session persistence (`session.v4.jsonl.zstd`).

### Integrated / Changed in Clanker V2 (Phase 1 + Capability Integration)

#### Core Runtime (Committed at `3a74294`)
1. **`runtime/dsh/clanker.cordis.patch.yml`** — dynamic `!!js` model registration including `qwen3.5:9b` and `process.env.CLANKER_OLLAMA_MODEL`; `maxTokens: 1536` inside `contextWindow: 8192`.
2. **`app/core/config.py`** — `V2_RUNTIME_ENABLED: bool = True`, `APP_HOST: str = "127.0.0.1"` code default (`.env` locally still sets `APP_HOST=0.0.0.0`), `OLLAMA_CODER_MODEL: str = ""`, `DSH_PERMISSION_MODE: str = "workspace-write"`.
3. **`app/runtime/router.py`**, **`app/routes/ollama_routes.py`**, **`app/main.py`** — config-driven routing + `/api/show` probing, JSON `404` for unknown `/api/*`, static traversal guard, loopback CORS restriction.
4. **Chat Message Controls & 30-Turn Stability** — Edit Message, Retry Response (`< 1/N >` version pager), Branch Conversation (persistent independent conversation), immutable `Conversation.session_uid`, `seeded_epoch`, `_compact_messages_for_budget()`, and `num_predict >= 256` floor in `ollama_proxy_service.py`.

#### Complete Capability Integration (Current Working Tree — 10 modified, 3 new files)
1. **`app/runtime/clanker_mcp_server.py` (new)** — zero-dependency pure-Python stdio MCP server (`2024-11-05`) bridging 8 tools over loopback HTTP (`Authorization: Bearer $CLANKER_OLLAMA_KEY`) to `POST /api/runtime/mcp/call` (no duplicate APScheduler or SQLite processes):
   - Memory: `remember_fact`, `recall_memory`
   - Timers: `set_timer`, `list_timers`, `cancel_timer`
   - Live web research: `web_search`, `read_webpage`
   - Image generation: `generate_image`
2. **`runtime/dsh/clanker.cordis.patch.yml`** — mounts `mcp-manager.servers.clanker` (`transport: stdio`, `startupTimeoutMs: 15000`, `toolLoading: eager`, passing `CLANKER_GATEWAY_URL`, `CLANKER_OLLAMA_KEY`).
3. **`app/runtime/dsh_adapter.py`** — exports `CLANKER_GATEWAY_URL`, `CLANKER_PYTHON`, and `CLANKER_MCP_SCRIPT` in `_build_env()`.
4. **`app/services/image_gen_service.py` (new)** — configurable real provider adapter (`comfyui`, `a1111`, `gemini`, `openai`, `auto`), saving PNGs under `data/generated_images/` and serving via traversal-guarded `GET /api/media/generated/{filename}`. Never fakes images with text; returns `status: "provider_unavailable"` with concrete setup options when no backend is available.
5. **`app/routes/runtime_routes.py`** — adds `media_router`, bearer-authenticated `POST /api/runtime/mcp/call`, `GET /api/runtime/timers`, `POST /api/runtime/timers/{timer_id}/cancel`, and `GET /api/runtime/capabilities/summary`. Fixed `VaultNote.rel_path` → `VaultNote.relative_path` in both `remember_fact` (append path) and `recall_memory`.
6. **`app/services/ollama_proxy_service.py`** — extracts OpenAI `image_url` base64 data URIs into native Ollama `images: [base64_str]` inside `_build_ollama_payload()`.
7. **`app/routes/chat_routes.py`** — wires `document_ids` in V2 `/send`: validates attached images via `PIL.Image` and routes through vision-capable local model (`qwen3.5:9b` / `DOC_VISION_MODEL`) via loopback proxy (with RapidOCR text fallback if no vision model is detected); attaches `search_chunks()` excerpts for PDF/DOCX/etc.; adds a concise Mermaid hint when users request diagrams. Fixed `doc_obj.storage_path` → `doc_obj.stored_path` and `document_retrieval_service.search()` → `search_chunks()`.
8. **`app/runtime/safe_tools.py`** — classifies MCP tools (`mcp__clanker__*`): `recall_memory`, `list_timers`, `web_search`, `read_webpage` → `READ`; `remember_fact`, `set_timer`, `cancel_timer` → `CONTROLLED_WRITE`; `generate_image` → `PRIVILEGED_EXECUTION`.
9. **`app/core/config.py`** — adds `IMAGE_GEN_PROVIDER="auto"`, `COMFYUI_URL`, `A1111_URL`, `OPENAI_API_KEY`, `GEMINI_API_KEY`; notes `qwen3.5:9b` in `DOC_VISION_MODEL` comment.
10. **`app/main.py`** — registers `runtime_routes.media_router`.
11. **`frontend/index.html` & `frontend/assets/app.js`** — loads `mermaid@10` CDN (with safe readable fallback if offline or syntax fails), bumps `app.js?v=5.1`, renders ```` ```mermaid ```` blocks via `renderMermaidDiagrams()`, adds responsive styling for inline `<img>`, and adds unobtrusive `startActiveTimersHudPoll()` pill (hidden when 0 timers active) with `cancelActiveTimerFromHud()`. No UI redesign.
12. **`tests/test_v2_capabilities_integration.py` (new)** — 5 unit tests covering MCP tool list, permission classification, `401` loopback auth guard, `image_url` → `images[]` translation, and honest `provider_unavailable` image-gen blocker.

### Reused Existing Clanker Services (Zero Duplication)
- `obsidian_vault_service` + `memory_service` (Obsidian Brain + SQLite memories)
- `reminder_service` + `scheduler_service` (persistent SQLite timers + APScheduler notifications)
- `web_search_service` (DuckDuckGo `ddgs` + BeautifulSoup webpage reader)
- `document_parser_service` (RapidOCR) + `document_retrieval_service` (hybrid search)
- `ollama_proxy_service` + `telemetry_service` + `conversation_service` + `execution_policy`

### Remaining Legacy `qwen2.5-coder:7b` References (Outside Core Runtime)
Still present as optional fallbacks inside non-core engines:
- `app/services/codex_service.py`
- `app/services/mini_swe_service.py` & `app/services/mini_swe_runner.py`
- `app/services/model_manager_service.py`
- `app/routes/integration_routes.py`
- `app/ai/tools.py`

---

## 3. Model Strategy — Qwen 9B-Class (`qwen3.5:9b`) Verified

- **`qwen3.5:9b`** (`Q4_K_M`, `9.0B`, `E:\OllamaModels`, `6.6 GB` on disk) is downloaded and verified live through DeepSeek Harness + MCP:
  - `/api/show` capabilities: `['completion', 'vision', 'tools', 'thinking']` (`context_length: 262144` native, clamped to `8192` in Clanker proxy for 8 GB VRAM safety).
  - Live `/api/ps` under E2E load (`num_ctx=8192`): `size=6.39 GB`, `size_vram=5.45 GB` (**~85.4% GPU / ~14.6% CPU**), `6,917 MiB` used / `980 MiB` free VRAM on RTX 5060 (`8,151 MiB`).
  - Local `.env` still keeps `OLLAMA_MODEL=qwen3:8b`, `OLLAMA_CODER_MODEL=qwen2.5-coder:7b`, and `APP_HOST=0.0.0.0` (untouched during this task). Switching `OLLAMA_MODEL=qwen3.5:9b` in `.env` enables native vision + tool calling out of the box without editing YAML or code.

---

## 4. Remaining Limitations & Blockers

1. **Image Generation backend not configured/running:** Neither ComfyUI (`:8188`), Automatic1111 (`:7860`), `GEMINI_API_KEY`, nor `OPENAI_API_KEY` is currently present on this machine. The adapter is ready and honestly reports `provider_unavailable`. (Also note: if ComfyUI starts without a workflow JSON configured, `image_gen_service` detects it as reachable but returns `status: "workflow_required"`.)
2. **Local `.env` still exposes `APP_HOST=0.0.0.0` and `OLLAMA_MODEL=qwen3:8b`:** Code defaults are loopback `127.0.0.1`, while `.env` overrides it locally.
3. **CDN offline dependency risk:** `mermaid@10` (plus pre-existing Monaco/xterm/marked) loads from `cdn.jsdelivr.net`; if offline, Mermaid gracefully falls back to displaying the raw code block.
4. **DSH error propagation on missing model:** In earlier Phase 1 Test 8, passing `nonexistent-model-xyz:99b` kept the gateway alive (`200`) but emitted `0` `type="error"` SSE events.
5. **Mid-turn native cancel:** `dsh-sdk-jsonrpc-server` has no native mid-turn JSON-RPC `cancel` RPC; `cancel_session()` fails closed pending approvals and releases gateway waiting.
6. **Subprocess sandbox ACLs:** `node-pty` / `koffi` / `dsh-subprocess-local` postinstall scripts were skipped under npm 11; `pwsh-sandbox` ACL confinement still needs dedicated verification.
7. **ComfyUI / A1111 / Vision VRAM contention:** On 8 GB VRAM, a local diffusion server cannot stay resident simultaneously with `qwen3.5:9b` or `qwen3:8b`.
