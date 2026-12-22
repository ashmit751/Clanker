# Clanker V2 — Core Runtime Architecture

> **Foundation:** `@deepseek-ai/dsh@0.3.0-rc.4` (DeepSeek Harness, Cordis plugin runtime + `mcp-manager`)  
> **Gateway:** FastAPI (`app/main.py` → `app/routes/*`)  
> **Model Backend:** Local Ollama (`127.0.0.1:11434`, storage `E:\OllamaModels`) via loopback-authenticated OpenAI-compatible proxy (`/api/ollama/v1/*`)

---

## 1. End-to-End Execution Flow

```mermaid
flowchart TB
    UI["Clanker Web UI (frontend/index.html + app.js)\nMinimal & Classic Modes | Mermaid | Timer HUD | Inline Media"]
    GW["FastAPI Gateway (127.0.0.1:7842)\nchat_routes.py | runtime_routes.py | document_routes.py"]
    MR["ModelRouter (app/runtime/router.py)\nConfig-driven + /api/show capability probe"]
    AD["DshRuntimeAdapter (app/runtime/dsh_adapter.py)\nAsync stdio JSON-RPC 2.0 supervisor"]
    DSH["DeepSeek Harness (runtime/dsh)\ndsh --profile sdk --patch clanker.cordis.patch.yml"]
    MCP["clanker-mcp (app/runtime/clanker_mcp_server.py)\nZero-dep stdio MCP server (8 tools)"]
    PX["OllamaProxyService (app/services/ollama_proxy_service.py)\nBearer auth | context compaction | image_url -> images[] | live token tap"]
    SVC["Existing Clanker Services\nObsidian Vault | SQLite Memory | APScheduler Timers | DDGS+BS4 | ImageGen Adapter | RapidOCR"]
    OL["Ollama (127.0.0.1:11434)\nE:\\OllamaModels (single-resident GPU model)"]
    ST["Persisted State\ndata/clanker.db | data/dsh_home/sessions/*.jsonl.zstd | data/generated_images/"]

    UI -->|"POST /api/chat/conversations/{id}/send (SSE)"| GW
    UI -->|"POST /api/runtime/approvals/{id}"| GW
    UI -->|"GET /api/runtime/timers (10s poll)"| GW
    GW --> MR
    GW -->|"text / agent / doc RAG"| AD
    GW -->|"attached image(s) -> native vision"| PX
    AD -->|"stdin/stdout JSON-RPC 2.0"| DSH
    DSH -->|"stdio MCP (mcp__clanker__*)"| MCP
    MCP -->|"POST /api/runtime/mcp/call (Bearer token)"| GW
    GW --> SVC
    DSH -->|"POST /api/ollama/v1/chat/completions (Bearer token)"| PX
    PX -->|"POST /api/chat (num_ctx<=8192, num_predict>=256, think=False for qwen3*)"| OL
    PX -.->|"register_token_listener (real-time chunks)"| AD
    AD -->|"SSE: stage, tool_call, tool_result, approval_request, content"| UI
    DSH -->|"session.v4.jsonl.zstd (immutable session_uid)"| ST
    GW -->|"conversations / messages / versions / timers / docs"| ST
    SVC -->|"generated PNGs (/api/media/generated/*)"| ST
```

---

## 2. Layer Responsibilities

| Layer | Module(s) | Responsibility |
|---|---|---|
| **Presentation** | `frontend/index.html`, `frontend/assets/app.js` | Streams SSE (`stage`, `thinking`, `content`, `tool_call`, `tool_result`, `approval_request`), renders ```` ```mermaid ```` blocks with safe offline/error fallback, shows inline responsive `<img>`, provides Edit/Retry/Branch controls, and polls `GET /api/runtime/timers` for an unobtrusive active-timer HUD pill. |
| **Gateway** | `app/main.py`, `app/routes/chat_routes.py`, `app/routes/runtime_routes.py` | Loopback-default binding (`APP_HOST=127.0.0.1`), JSON `404` for unknown `/api/*`, traversal-guarded static files and `/api/media/generated/{filename}`, bearer-authenticated `POST /api/runtime/mcp/call`, `GET /api/runtime/capabilities/summary`, `GET /api/runtime/timers`, and `POST /api/runtime/timers/{id}/cancel`. |
| **Model Routing** | `app/runtime/router.py`, `app/core/config.py` | Reads `OLLAMA_MODEL` and optional `OLLAMA_CODER_MODEL` / `DOC_VISION_MODEL`; probes `/api/show` for `tools`/`vision`/`thinking`; supports `require_vision=True` for image uploads. |
| **Runtime Adapter** | `app/runtime/base.py`, `app/runtime/dsh_adapter.py`, `app/runtime/execution_policy.py` | Isolates DSH wire protocol behind `AgentRuntimeAdapter`. Exports `CLANKER_GATEWAY_URL`, `CLANKER_PYTHON`, `CLANKER_MCP_SCRIPT`, and `CLANKER_OLLAMA_KEY`. Tracks immutable `Conversation.session_uid` and `seeded_epoch` to avoid cross-conversation leaks and O(N²) re-seeding. |
| **Agent Core** | `runtime/dsh/clanker.cordis.patch.yml` (`@deepseek-ai/dsh@0.3.0-rc.4`) | Runs the Cordis agent loop, 6 core tools (`read`, `write`, `edit`, `glob`, `grep`, `pwsh`), eager `clanker` stdio MCP mount (8 tools), `workspace-write` sandbox, `approval.policy: ask`, `maxTokens: 1536`, and disabled cloud/telemetry plugins. |
| **MCP Bridge** | `app/runtime/clanker_mcp_server.py` | Zero-dependency pure-Python stdio MCP server (`2024-11-05`) forwarding `mcp__clanker__*` calls over loopback HTTP to the running gateway so there is only **one** APScheduler and **one** SQLite writer. |
| **Inference Proxy** | `app/services/ollama_proxy_service.py` | OpenAI ↔ Ollama `/api/chat` translation, per-process bearer auth, VRAM headroom check, `_compact_messages_for_budget()` (prevents silent left-truncation on long threads), `num_predict >= 256` floor (prevents DSH `max_completion_tokens: 1` bug), `repeat_penalty: 1.05`, `think=False` for `qwen3*`, and `image_url` data URI → Ollama `images[]` translation. |
| **Domain Services** | `obsidian_vault_service.py`, `memory_service.py`, `reminder_service.py`, `web_search_service.py`, `image_gen_service.py`, `document_retrieval_service.py` | Reuses existing Clanker backends rather than duplicating them. `image_gen_service` probes `comfyui`, `a1111`, `gemini`, and `openai` and fails honestly with `provider_unavailable` when unconfigured. |
| **Security Guard** | `app/runtime/safe_tools.py`, `runtime/dsh/clanker.cordis.patch.yml` | Strips `mcp__<server>__` prefix and classifies every tool into `READ`, `CONTROLLED_WRITE`, or `PRIVILEGED_EXECUTION` (unknown tools and `generate_image` default to `PRIVILEGED_EXECUTION`). Pending approvals fail closed. |

---

## 3. Replaceability & Coexistence

- **Runtime isolation:** Replacing DeepSeek Harness requires only a new `AgentRuntimeAdapter` implementation (`app/runtime/base.py`); gateway routes, UI, SQLite schema, and MCP-backed services stay intact.
- **Instant V1 rollback:** Setting `V2_RUNTIME_ENABLED=false` (or `use_v2_runtime: false` per request) routes turns back to the preserved V1 `unified_orchestrator` pipeline.
- **Zero duplicate daemons:** `clanker_mcp_server.py` calls the running FastAPI gateway over loopback HTTP instead of spawning a second scheduler or vector/vault watcher.
- **Single-model GPU discipline:** `ollama_proxy_service` manages single-resident GPU loading on the 8 GB RTX 5060 with `num_ctx <= 8192`.

---

## 4. Security Boundaries

1. **Loopback default & CORS:** Code defaults `APP_HOST=127.0.0.1` with localhost-only CORS when bound locally (note: local `.env` currently overrides `APP_HOST=0.0.0.0`).
2. **Loopback bearer authentication:** Both `/api/ollama/v1/*` and `/api/runtime/mcp/call` enforce constant-time `secrets.compare_digest` verification (verified returning HTTP `401` without a valid token).
3. **Cloud opt-out:** DeepSeek cloud/telemetry plugins disabled; `DSH_TELEMETRY_DISABLED=1` exported.
4. **Sandbox & tool permissions:** `workspace-write`, `approval.policy: ask`, unknown tools default to `PRIVILEGED_EXECUTION`, self-modifying Cordis plugins disabled.
5. **Path-traversal guards:** Enforced on static SPA files, `data/generated_images/` (`GET /api/media/generated/{filename}`), and Obsidian vault writes (`00 - Core`, `01 - Personality`, `02 - Tools` remain read-only).
