# Clanker V2 — Core Runtime Architecture

> **Foundation:** `@deepseek-ai/dsh@0.3.0-rc.4` (DeepSeek Harness, Cordis plugin runtime)  
> **Gateway:** FastAPI (`app/main.py` → `app/routes/*`)  
> **Model Backend:** Local Ollama (`127.0.0.1:11434`, storage `E:\OllamaModels`) via loopback-authenticated OpenAI-compatible proxy (`/api/ollama/v1/*`)

---

## 1. End-to-End Execution Flow

```mermaid
flowchart TB
    UI["Clanker Web UI (frontend/index.html + app.js)\nMinimal Mode & Classic Mode"]
    GW["FastAPI Gateway (127.0.0.1:7842)\nchat_routes.py | runtime_routes.py | ollama_routes.py"]
    MR["ModelRouter (app/runtime/router.py)\nConfig-driven + /api/show capability probe"]
    AD["DshRuntimeAdapter (app/runtime/dsh_adapter.py)\nAsync stdio JSON-RPC 2.0 supervisor"]
    DSH["DeepSeek Harness (runtime/dsh)\ndsh --profile sdk --patch clanker.cordis.patch.yml"]
    PX["OllamaProxyService (app/services/ollama_proxy_service.py)\nBearer loopback auth + VRAM eviction + live token tap"]
    OL["Ollama (127.0.0.1:11434)\nE:\\OllamaModels (single-resident GPU model)"]
    ST["Persisted State\ndata/clanker.db (SQLite) | data/dsh_home/sessions/*.jsonl.zstd"]

    UI -->|"POST /api/chat/conversations/{id}/send (SSE)"| GW
    UI -->|"POST /api/runtime/approvals/{id}"| GW
    GW --> MR
    GW --> AD
    AD -->|"stdin/stdout JSON-RPC 2.0"| DSH
    DSH -->|"POST /api/ollama/v1/chat/completions (Bearer key)"| PX
    PX -->|"POST /api/chat (num_ctx<=8192, think=False for qwen3*)"| OL
    PX -.->|"register_token_listener (real-time chunks)"| AD
    AD -->|"SSE: stage, tool_call, tool_result, approval_request, content"| UI
    DSH -->|"session.v4.jsonl.zstd"| ST
    GW -->|"conversations / messages"| ST
```

---

## 2. Layer Responsibilities

| Layer | Module(s) | Responsibility |
|---|---|---|
| **Presentation** | `frontend/index.html`, `frontend/assets/app.js` | Sends chat turns over SSE; displays stages, thinking, streaming content, tool progress, and inline Approve/Deny cards for `approval_request` events. |
| **Gateway** | `app/main.py`, `app/routes/chat_routes.py`, `app/routes/runtime_routes.py` | Loopback-default binding (`APP_HOST=127.0.0.1`), strict CORS when local, JSON `404` for unknown `/api/*` paths, path-traversal guard for SPA files, SSE transport, SQLite message persistence, graceful V1 fallback if Node/`dsh` is missing. |
| **Model Routing** | `app/runtime/router.py`, `app/core/config.py` | Reads `OLLAMA_MODEL` (primary) and optional `OLLAMA_CODER_MODEL`; probes `/api/show` for real `tools`/`vision`/`thinking` capability flags; never hardcodes `qwen2.5-coder:7b` over the configured primary model. |
| **Runtime Adapter** | `app/runtime/base.py`, `app/runtime/dsh_adapter.py`, `app/runtime/execution_policy.py` | Isolates all DSH wire details behind `AgentRuntimeAdapter`. Manages persistent child process lifecycle, `session/resume` on persisted sessions, compact execution-first directive injection for `CREATE`/`MODIFY`/`EXECUTE`, fail-closed approvals, and cooperative cancellation. |
| **Agent Core** | `runtime/dsh/clanker.cordis.patch.yml` (`@deepseek-ai/dsh@0.3.0-rc.4`) | Runs the actual Cordis agent loop, tool invocation, session durability, sandbox policy (`workspace-write`), and approval policy (`ask`). Cloud/telemetry plugins are explicitly disabled; 30 default tools are trimmed to 6 core tools (`read`, `write`, `edit`, `glob`, `grep`, `pwsh`) to stay inside `num_ctx: 8192`. |
| **Inference Proxy** | `app/services/ollama_proxy_service.py`, `app/routes/ollama_routes.py` | Translates OpenAI Chat Completions ↔ Ollama `/api/chat`, enforces per-process bearer token, prevents concurrent VRAM thrashing (`_ensure_vram_headroom`), records TTFT / tok/s telemetry, sets `think=False` by default for `qwen3*` models during tool loops, and taps live token chunks because `dsh-sdk-jsonrpc-server` emits committed step messages rather than token deltas. |
| **Security Guard** | `app/runtime/safe_tools.py`, `runtime/dsh/clanker.cordis.patch.yml` | Classifies every native or future MCP tool into `READ`, `CONTROLLED_WRITE`, or `PRIVILEGED_EXECUTION`. Unknown tools default to `PRIVILEGED_EXECUTION`. Approvals fail closed (`rejected` on timeout, `cancelled` on stop/disconnect). |

---

## 3. Replaceability & Coexistence

- **Replacing the runtime:** Swapping DeepSeek Harness requires implementing a new `AgentRuntimeAdapter` subclass (`app/runtime/base.py`) without touching `frontend/`, `chat_routes.py`, `ollama_proxy_service.py`, or SQLite schemas.
- **Instant V1 rollback:** Setting `V2_RUNTIME_ENABLED=false` in `.env` (or passing `use_v2_runtime: false` per request) immediately routes turns through the preserved V1 `unified_orchestrator` pipeline.
- **Dynamic model swap:** `runtime/dsh/clanker.cordis.patch.yml` dynamically inserts `process.env.CLANKER_OLLAMA_MODEL` via `!!js`, so switching to `qwen3.5:9b` or any other Ollama tag requires only config changes — zero YAML edits.
- **Dedicated coding model later:** Setting `OLLAMA_CODER_MODEL` in `.env` activates a separate coder route inside `ModelRouter` without changing the core runtime.

---

## 4. Security Boundaries Around Harness

1. **Network:** `APP_HOST` defaults to `127.0.0.1`; `CORSMiddleware` restricts origins to localhost when bound on loopback.
2. **Proxy auth:** `/api/ollama/v1/*` rejects missing/invalid bearer tokens with HTTP `401` using constant-time `secrets.compare_digest`.
3. **Cloud opt-out:** `session-log-deepseek`, `session-telemetry-otel`, `llm-deepseek`, `llm-deepseek-account`, `web-search-deepseek`, and `web-deepseek-api` are disabled; `DSH_TELEMETRY_DISABLED=1` is exported to the child process.
4. **Sandbox & approval:** `DSH_PERMISSION_MODE` defaults to `workspace-write`, `approval.policy` defaults to `ask`, and pending approvals fail closed on timeout, disconnect, or cancel.
5. **No self-modification:** `tool-plugin-manager`, `cordis-host-runner`, and `tool-cordis` are disabled inside the Cordis overlay.
6. **SPA safety:** Unknown `/api/*` paths return JSON `404`; static file serving enforces `file_path.resolve().is_relative_to(static_root)`.
