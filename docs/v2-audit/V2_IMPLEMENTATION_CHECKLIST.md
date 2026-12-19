# Clanker V2 — Implementation Checklist & Phase Progress

> **Branch**: `feat/clanker-v2` (baseline safety tag: `v1-baseline`; data backup: `data/backups/v1-pre-v2/`).

---

## Phase 1 — Core Runtime (**COMPLETE & VERIFIED**)

- [x] Verify V2 audit documents against actual repository and target Windows 10 toolchain.
- [x] Confirm `deepseek-harness-sdk` is not on PyPI; install official `@deepseek-ai/dsh@0.3.0-rc.4` isolated under `runtime/dsh/` (`node_modules/` gitignored).
- [x] Confirm Node `v24.18.0` runs `@deepseek-ai/dsh@0.3.0-rc.4` cleanly despite `engines.node: ^24.22.3 || >=26.13.1` warning.
- [x] Create Cordis local-first overlay [`runtime/dsh/clanker.cordis.patch.yml`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/runtime/dsh/clanker.cordis.patch.yml):
  - Disabled `session-log-deepseek`, `session-telemetry-otel`, `llm-deepseek`, `llm-deepseek-account`, `web-search-deepseek`, `web-deepseek-api`, `office-kit`, `tool-document`, `skill-office`, `tool-plugin-manager`, `cordis-host-runner`, `tool-cordis`, and `session-title-llm`.
  - Trimmed default 30-tool DSH bloat down to lean local-model coding/file core (`read`, `write`, `edit`, `glob`, `grep`, `pwsh`) to fit `num_ctx: 8192` cleanly.
  - Enforced `workspace-write` sandbox + `ask` approval policy defaults.
- [x] Implement isolated runtime interface [`app/runtime/base.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/runtime/base.py) (`AgentRuntimeAdapter`, `PermissionLevel`, `RuntimeEvent`, `PendingApproval`, `RuntimeHealth`).
- [x] Implement async stdio JSON-RPC 2.0 adapter [`app/runtime/dsh_adapter.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/runtime/dsh_adapter.py) with auto `session/resume`, live proxy token tap, fail-closed `approval/request` handling, and cooperative cancellation.
- [x] Implement loopback-authenticated OpenAI-compatible Ollama proxy [`app/services/ollama_proxy_service.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/services/ollama_proxy_service.py) & routes under [`app/routes/ollama_routes.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/routes/ollama_routes.py) preserving RTX 5060 8 GB VRAM single-resident eviction, `num_ctx`, `keep_alive`, `qwen3` `think=False`, `max_completion_tokens` mapping, and telemetry.
- [x] Implement 3-tier permission classifier & safe READ helper [`app/runtime/safe_tools.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/runtime/safe_tools.py).
- [x] Implement capability-aware task model router [`app/runtime/router.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/runtime/router.py).
- [x] Expose `/api/runtime/*` routes ([`app/routes/runtime_routes.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/routes/runtime_routes.py)), wire shutdown cleanup in [`app/main.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/main.py), and add opt-in `use_v2_runtime` / `V2_RUNTIME_ENABLED` rollback bridge in [`app/routes/chat_routes.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/routes/chat_routes.py).
- [x] Verify unit tests (`tests/test_v2_phase1_runtime.py`: **8 passed**).
- [x] Verify live E2E against real Ollama (`qwen3:8b`) + real `@deepseek-ai/dsh@0.3.0-rc.4`:
  - Cold DSH initialize: `2.50s`, `213.5 MB` RSS, `0 MB` VRAM.
  - Streaming chat turn: `TTFT = 3.86s`, `TOTAL = 4.26s`, `8` live chunks, exact response `HELLO_FROM_CLANKER_V2`.
  - Safe READ tool call (`read` on `phase1_probe.txt`): `TOTAL = 1.96s`, `1` call + `1` result, `0` errors, returned `CLANKER_V2_VERIFIED_TOKEN_4242`.
  - Persisted session logs written as `session.v4.jsonl.zstd` under `data/dsh_home/sessions/`.

### Known Phase 1 Limitations (To Address in Next Phases)
- `dsh-sdk-jsonrpc-server` does not expose a native mid-turn JSON-RPC `cancel` method; `cancel_session` fails closed pending approvals and releases gateway waiting, and full mid-turn process abort is deferred to Phase 2/3.
- Live `node-pty` / `koffi` / `@deepseek-ai/dsh-subprocess-local` postinstall scripts were skipped by npm 11 `allowScripts`; `read` worked immediately without them, while `pwsh-sandbox` ACL confinement needs live verification in Phase 3.
- Default `V2_RUNTIME_ENABLED=False` keeps V1 `/api/chat/conversations/{id}/send` safe until Phases 2–4 migrate Brain, Code, and Vision MCP tools.

---

## Execution-First Behaviour Overlay (**COMPLETE & VERIFIED**)

- [x] Implement shared task classifier, passive-tutorial detector, deployment pre-flight probe, and safe execution directive in [`app/runtime/execution_policy.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/runtime/execution_policy.py) (`ANSWER`, `PLAN`, `CREATE`, `MODIFY`, `EXECUTE`, `RESEARCH`).
- [x] Fix substring collision bug (`"page "` matching `"homepage"`) with word-boundary regex `\bpage\s+\d+\b` in both `execution_policy.py` and `unified_orchestrator.py`.
- [x] Implement offline-ready functional storefront builder [`app/services/storefront_builder.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/services/storefront_builder.py) (`index.html`, `style.css`, `app.js`, `products.json`, `README.md` with 12 sample products, live search, categories, sort, product detail modal, cart drawer with `localStorage`, and inline SVG artwork).
- [x] Wire execution-first routing & honest deployment handling into [`app/services/unified_orchestrator.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/services/unified_orchestrator.py) (added `IntentType.DEPLOY_OR_HOST`, `_handle_deploy_or_host`, storefront creation, HTTP reachability verification, never fabricates live URLs).
- [x] Wire execution-first classification & passive-tutorial enforcement retry into [`app/ai/chat_engine.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/ai/chat_engine.py) (polite phrasing like `"Can you build..."` / `"Could you fix..."` no longer downgrades into passive inquiries).
- [x] Wire compact execution-first directive & tool-call/error counters into [`app/runtime/dsh_adapter.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/runtime/dsh_adapter.py) (leaves `ANSWER`/`PLAN`/`RESEARCH` prompts clean inside `num_ctx: 8192`).
- [x] Expose `GET /api/runtime/capabilities` and `POST /api/runtime/classify` in [`app/routes/runtime_routes.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/routes/runtime_routes.py) (non-secret presence booleans only).
- [x] Verified regression & acceptance suite: `tests/test_execution_first.py`, `tests/test_v2_phase1_runtime.py`, `tests/test_unified_conversational_interface.py`, `tests/test_agent_reliability.py`, `tests/test_behavior_and_usefulness.py` (**40 passed** in 10.53s).

---

## Upcoming Phases

- [ ] **Phase 2 — Brain**: Expose Obsidian Vault FTS5 + wikilink graph + SQLite memory via authenticated loopback MCP server; inject compact Core/memory context; verify persistence & inspect/edit/delete UI.
- [ ] **Phase 3 — Code**: Integrate IDE, `dsh-subagent-codex`, `clanker-forge` RAG/sandbox checks, diffs/approvals, task checkpoints, and live `pwsh-sandbox` verification.
- [ ] **Phase 4 — Vision**: Expose Document Intelligence (PyMuPDF + RapidOCR + DOCX/XLSX/PPTX/CSV + FTS5 + 384d vectors + page citations + prompt-injection defense) via MCP.
- [ ] **Phase 5 — Automate & System**: Integrate n8n/AutoClank DAG triggers & `pc_action_service` behind `PRIVILEGED_EXECUTION` approval + gateway auth token + encrypted SQLite credentials.
- [ ] **Phase 6 — Voice**: Local CPU STT (`SenseVoice` ONNX or `faster-whisper`) + keep Edge TTS streaming + interruption without blocking text chat.
- [ ] **Phase 7 — Optimization & Release**: Benchmarks, full regression suite, security hardening, and V1 fallback retirement.
