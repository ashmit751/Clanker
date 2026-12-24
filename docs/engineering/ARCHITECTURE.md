# Clanker — Subsystem Architecture & Boundaries

This document defines the active subsystem boundaries in Clanker V2 so contributors know where code belongs and how modules communicate.

## Layer Map

| Subsystem | Primary Files | Responsibility | Must NOT Do |
|---|---|---|---|
| **Frontend Presentation** | `frontend/index.html`, `frontend/assets/{app,documents,automation}.js`, `*.css` | Minimal & Classic chat UI, SSE rendering, Mermaid diagrams, timer HUD pill, IDE UI, approval cards | Bypass backend APIs or hardcode secrets |
| **API & Gateway** | `app/main.py`, `app/routes/*.py` | HTTP/SSE routing, input validation, CORS, loopback auth, static SPA serving with JSON `/api/*` 404 | Contain long-running business logic or duplicate tool registries |
| **Agent Runtime Adapter** | `app/runtime/{base,dsh_adapter,execution_policy,safe_tools,router}.py` | Supervises DeepSeek Harness (`runtime/dsh`), session persistence (`session_uid`, `seeded_epoch`), permission classification, capability-based model routing | Reimplement a competing agent loop outside Harness |
| **MCP Capability Bridge** | `app/runtime/clanker_mcp_server.py` | Zero-dependency stdio MCP server exposing 8 Clanker tools over loopback HTTP (`POST /api/runtime/mcp/call`) | Spawn duplicate APScheduler or SQLite writers |
| **Inference Proxy & Providers** | `app/services/ollama_proxy_service.py`, `app/services/ollama_service.py`, `app/services/bonsai_service.py` | OpenAI ↔ Ollama translation, per-process bearer auth, VRAM headroom checks, context compaction, `image_url` → `images[]` | Forward unauthenticated requests or starve `num_predict` |
| **Memory & Obsidian Brain** | `app/services/obsidian_vault_service.py`, `app/services/memory_service.py` | Persistent Markdown notes (read-only core folders), wikilink search, SQLite operational memory | Write into `00 - Core`, `01 - Personality`, or `02 - Tools` |
| **Database & Persistence** | `app/core/database.py`, `app/models/*.py` | SQLAlchemy 2.x ORM, SQLite WAL mode, foreign keys, lightweight additive migrations | Drop user data silently |
| **Document Intelligence** | `app/services/document_parser_service.py`, `app/services/document_retrieval_service.py` | Multi-format extraction, offline RapidOCR, SQLite FTS5 + 384d hybrid retrieval, prompt-injection neutralization | Execute document macros or treat doc content as system instructions |
| **Vision & Image Generation** | `app/routes/chat_routes.py` (image path), `app/services/image_gen_service.py` | Native Ollama vision routing + OCR fallback; configurable real image-gen adapter (`comfyui`, `a1111`, `gemini`, `openai`) | Pretend text descriptions are generated images |
| **Coding & Workspace Engines** | `app/services/{workspace,terminal,shell,git,github,codex,mini_swe,verification,reference_library}_service.py` | IDE file ops, PTY terminal, Git ops, optional Codex/mini-SWE backends, isolated reference library | Clone arbitrary non-HTTP(S) Git URLs or escape workspace roots |
| **Automation & System** | `app/services/{scheduler,reminder,workflow_engine,n8n,pc_action,tts}_service.py` | Persistent timers/reminders, workflows, optional n8n daemon, allowlisted PC actions, TTS | Execute arbitrary LLM-generated commands via `pc_action_service` |
| **Standalone Sub-Package** | `clanker-forge/` | Independent CLI/API repo-RAG & step-by-step Ollama wrapper | Coupled imports into `app/` (kept cleanly isolated) |
| **Core Runtime Package** | `runtime/dsh/` | Isolated `@deepseek-ai/dsh@0.3.0-rc.4` installation & `clanker.cordis.patch.yml` | DeepSeek cloud/telemetry plugins (explicitly disabled) |

## Key Communication Contracts

1. **Browser → Gateway:** `POST /api/chat/conversations/{id}/send` returns SSE (`stage`, `thinking`, `content`, `tool_call`, `tool_result`, `approval_request`, `error`, `[DONE]`).
2. **Gateway → Harness:** Stdio JSON-RPC 2.0 via `DshRuntimeAdapter` (`--profile sdk --patch runtime/dsh/clanker.cordis.patch.yml`).
3. **Harness → Clanker Tools:** Stdio MCP (`mcp__clanker__*`) → loopback HTTP `POST /api/runtime/mcp/call` (`Authorization: Bearer $CLANKER_OLLAMA_KEY`).
4. **Harness → Ollama:** Loopback HTTP `POST /api/ollama/v1/chat/completions` (`Authorization: Bearer $CLANKER_OLLAMA_KEY`) → `OllamaProxyService` → native Ollama `/api/chat`.
