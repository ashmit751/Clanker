# Clanker V2 — Compatibility Risks, Unresolved Decisions & Audit Boundaries

> This document records verified technical incompatibilities, operational risks on the target Windows 10 machine, open architectural choices requiring human sign-off before Phase 1, and explicit inspection boundaries.

---

## 1. Verified Compatibility Issues & Technical Risks

### R1. Local Small-Model Tool-Calling Degradation & Schema Bloat (CRITICAL)
- **Verified Fact**: Clanker V1 defines **67 tools** in [`app/ai/tools.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/ai/tools.py) using compact custom `<TOOL_CALL>` text tags, filtered to subsets (`CODING_TOOLS`, `GENERAL_TOOLS`). DeepSeek Harness injects full JSON Schemas for every registered native + MCP tool into the model request (`dsh-core/tools`).
- **Risk**: Sending all ~67 Clanker MCP tools + ~15 built-in DSH tools inside an `8192`-token context window to **`qwen3:8b` or `qwen2.5-coder:7b`** will consume >4,000–6,000 tokens per prompt (severely slowing TTFT) and sharply increase malformed JSON tool calls.
- **Mitigation**: Use DSH agent presets (`dsh-agent-preset-registry`) or dynamic per-turn tool scoping to expose `<= 12–18` coarse-grained MCP tools (e.g., 1 `brain_memory` router tool rather than 6 separate vault tools), backed by `clanker-forge`'s `PLAN` / `VERIFY` retry pattern.

### R2. `dsh-llm-pi-ai` Missing Native Ollama Support & VRAM Awareness (HIGH)
- **Verified Fact**: In `packages/llm/llm-pi-ai/src/provider.ts:34-60`, DSH supports `openai-completions` with custom `baseURL`, **no native Ollama `/api/chat` driver**, and `pi-ai` requires an API key / `Authorization` header. It has no integration with Ollama's `/api/ps` VRAM state, `num_ctx`, `keep_alive`, or `<think>` toggle.
- **Risk**: Direct use of DSH against `127.0.0.1:11434/v1` fails auth checks unless given a dummy `apiKeyEnv`, risks silent 8GB VRAM thrashing when switching between `qwen3:8b` and `qwen2.5-coder:7b`, and loses telemetry/TTFT recording.
- **Mitigation**: Route DSH through a lightweight **Clanker Ollama Proxy** on FastAPI (retaining `ollama_service._ensure_vram_headroom`) or author a custom DSH `@clanker/dsh-llm-ollama` Cordis plugin.

### R3. Privacy Leak Risk in Default `dsh-base` Bundle (HIGH)
- **Verified Fact**: [`packages/bundle/base/cordis.patch.yml`](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/bundle/base/cordis.patch.yml) mounts `@deepseek-ai/dsh-session-log-deepseek` and `@deepseek-ai/dsh-session-telemetry-otel` (`https://dsh-otel-collector.deepseeksvc.com/v1/logs`, `FEEDBACK_ONLY`) by default.
- **Risk**: Clanker is strictly **local-first & private**. Launching `dsh` with `dsh-base` without overriding those rows risks uploading private code/conversations or telemetry when deepseek endpoints or feedback triggers fire.
- **Mitigation**: Explicitly disable `session-log-deepseek` (`enabled: false`), remove/disable `session-telemetry-otel`, and enforce `DSH_TELEMETRY_DISABLED=1` at process spawn in `Clanker Gateway`.

### R4. DSH Synchronous Python SDK vs. Async FastAPI Gateway (HIGH)
- **Verified Fact**: `python/sdk/src/deepseek_harness/client.py` implements `HarnessClient` with blocking synchronous `subprocess` pipes and threading locks, and DSH docs explicitly state (`python-sdk.md:196`) that `dsh web` cannot serve a Python SDK client. Meanwhile, Node `engines.node` requires `^24.22.3 || >=26.13.1`.
- **Risk**: Calling `DeepSeekHarness.run()` directly inside FastAPI `async def` handlers would block the Uvicorn event loop; spawning a fresh `dsh` process per HTTP request would add multi-second startup latency on Windows.
- **Mitigation**: Either build an `asyncio.create_subprocess_exec` JSON-RPC 2.0 supervisor in Python (`GatewayAgentBridge`) managing one long-lived `dsh --profile clanker-sdk` child, or run `HarnessClient` strictly on dedicated worker threads with persistent session reuse.

### R5. Pre-Stable Upstream Churn (`0.3.0-rc.4`) (MEDIUM)
- **Verified Fact**: DeepSeek Harness README explicitly warns: *"DeepSeek Harness is in developer preview and iterating rapidly. THERE WILL BE COMPATIBILITY-BREAKING CHANGES."*
- **Risk**: Unpinned updates to `@deepseek-ai/dsh-*` or Cordis session formats (`v0..v4`) could break Gateway JSON-RPC parsing or plugin mounts.
- **Mitigation**: Pin exact tested DSH versions/commits, vendor/lock `pnpm-lock.yaml`, and keep all Clanker domain logic (`Brain`, `Vision`, `Forge`, `Automate`, `Workspace`) decoupled behind stable **MCP / Gateway HTTP boundaries** rather than importing DSH internals directly.

### R6. Windows 10 Native Binary & Dependency Footprint (MEDIUM)
- **Verified Fact**: DSH uses `node-pty` (ConPTY native addon), `.NET 10 SDK` or prebuilt `cua-windows` binaries (`native/bin/win-x64`), `MoveFileExW` native addon (`node-addon-system`), and optional LibreOffice Kit (`document/office-kit`). Meanwhile V1 targets **16 GB RAM** with **20–40 MB/s** or constrained VRAM alongside Chrome + Ollama.
- **Risk**: Native build failures on Windows (missing Visual Studio Build Tools / `.NET 10 SDK`) or heavy memory bloat if Electron (`apps/desktop`) or LibreOffice Kit are pulled in unnecessarily.
- **Mitigation**: Use DSH's headless server/SDK profile (`sdk-app` / CLI binary), omit `apps/desktop`, omit `document/office-kit`, keep `pywinpty` for V1 xterm terminals, and gate `cua-windows` strictly as an optional Phase 5 feature.

### R7. Security Debt Carried Over from V1 (MEDIUM–HIGH)
- **Verified Fact**: [`host.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/host.py) exposes `:7842` publicly via Cloudflare Tunnel with `CORSMiddleware(allow_origins=["*"])` and zero auth; [`app/models/workflow.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/models/workflow.py) stores `Credential.data_json` in plaintext SQLite; `web-fetch-http` in DSH reaches localhost/LAN by default.
- **Mitigation**: Phase 2 **must** enforce Gateway token auth before allowing LAN/tunnel binding, encrypt SQLite credentials, and disable or SSRF-guard DSH `web-fetch-http` against `127.0.0.1` (while allowing explicit loopback MCP traffic).

---

## 2. Open Architectural Decisions (Requiring User Approval Before Phase 1)

| # | Decision Needed | Option A (Recommended) | Option B | Trade-off |
|---|---|---|---|---|
| **1** | **Primary Runtime Control Flow** | **Python FastAPI Gateway** owns UI/IDE/API + spawns headless `dsh` Agent Runtime (`Gateway -> DSH -> Python MCP`) | **DSH Node Web Host** owns UI/Gateway (`dsh web`) + calls Python FastAPI as secondary sidecars | Option A preserves 100% of Minimal/Classic frontend, Monaco, ConPTY, Document viewer, & AutoClank DAGs with zero UI rewrite; Option B forces React migration onto DSH UI slots. |
| **2** | **DSH Distribution Mode on Windows** | Install via **official prebuilt Node runtime / `deepseek-harness-sdk` wheel** (bundled binary, avoids VS C++/`.NET 10` builds) + external local MCP config | Clone full DSH monorepo (`pnpm install && pnpm run build`, requires Node `>=24.22.3` + native toolchains) | Option A minimizes RAM/disk/toolchain fragility on Windows 10 unless we need custom TypeScript Cordis plugins compiled in-tree. |
| **3** | **Conversation Store Ownership** | **DSH JSONL** is authoritative for agent replay/compaction; SQLite stores UI index metadata + reads legacy V1 chats | Dual-write full message transcripts to both SQLite and DSH JSONL synchronously | Option A avoids duplicate write amplification while keeping legacy V1 chats accessible read-only. |
| **4** | **Tool Calling Strategy for `qwen3:8b` / `qwen2.5-coder:7b`** | Use OpenAI-format tool calling via Ollama Proxy + fallback parser + **preset-scoped tool subsets (`<=15` tools)** | Expose all 67 tools natively at once | Scoping prevents 8B context exhaustion and improves first-token latency. |
| **5** | **Codex CLI Execution Path** | Adopt DSH `@deepseek-ai/dsh-subagent-codex` (app-server protocol) & configure custom OpenAI/Ollama baseURL | Retain V1 [`codex_service.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/services/codex_service.py) Responses translation bridge inside MCP | Must benchmark in Phase 1 whether Codex's app-server protocol accepts Clanker's local Ollama Responses bridge without errors. |
| **6** | **Cloudflare Tunnel Exposure Model** | Require explicit **Bearer Token / PIN login** whenever `host.py` opens Cloudflare Tunnel | Disable public tunnel by default; require Tailscale/LAN VPN | Local auth token keeps mobile convenience while preventing unauthenticated RCE over public URLs. |

---

## 3. Audit Scope & Verification Boundaries

### Verified Directly from Code & Tool Execution
- Complete Clanker V1 directory layout, FastAPI router mounting ([`app/main.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/main.py)), SQLAlchemy ORM schemas (`app/models/*.py`), all **67** registered tools in [`app/ai/tools.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/ai/tools.py), unused/partial modules (`unified_orchestrator.py` hardcoded templates, dead `agent_orchestrator.execute_build_task`, isolated `clanker-forge/`), and exact `pytest` pass/fail counts (`156 passed, 4 failed, 1 skipped` in `tests/`; `11 passed` in `clanker-forge/tests/`).
- Complete DeepSeek Harness `master` git tree (`29,776` paths), `package.json` (`0.3.0-rc.4`, Node `>=24.22.3`), `docs/architecture.md`, `docs/api-gateway.md`, `docs/cordis-primer.md`, `packages/bundle/base/cordis.patch.yml`, `packages/llm/llm-pi-ai/src/*`, `packages/sandbox/sandbox-windows-acl/README.md`, `packages/schedule/`, `packages/sdk/`, `packages/experimental/*`, and `python/sdk/src/deepseek_harness/*`.

### Not Verified Live (Must Be Tested Empirically in Phase 1)
1. **Runtime Execution of DSH on Local Machine**: DeepSeek Harness was **not** installed or executed locally (`AUDIT ONLY` constraint). Live Node 24/26 availability, `pip install deepseek-harness-sdk` Win10 x64 wheel availability, `node-pty` ConPTY stability, and actual idle/active RAM footprints remain unmeasured until Phase 1.
2. **Exact Pi-AI Tool-Call Interop with Local `qwen3:8b` / `qwen2.5-coder:7b`**: DSH's `llm-pi-ai` adapter source was verified statically, but end-to-end streaming tool-call reliability against Ollama `0.40.x` was not benchmarked.
3. **DSH `subagent-codex` + Local Ollama Compatibility**: `packages/subagent/subagent-codex` drives Codex via the `app-server` protocol, but its compatibility with an offline Ollama Responses API bridge (vs OpenAI cloud auth) was not executed and requires Phase 4 validation.
4. **Live n8n Daemon & YouTube/Instagram Publishing APIs**: `n8n_service.py` and `publishing_service.py` were inspected at source level; live external OAuth/n8n server execution was not run during this audit.
