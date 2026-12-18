# DeepSeek Harness — Technical Foundation Analysis

> **Target Inspected**: [`deepseek-ai/deepseek-harness`](https://github.com/deepseek-ai/deepseek-harness) (`master` branch, version `0.3.0-rc.4` in `package.json`, `29,776` git tree entries, MIT license).
> **Verification Method**: Direct inspection of `package.json`, `pnpm-workspace.yaml`, `AGENTS.md`, `docs/*.md`, `docs/subsystems/*.md`, `packages/*/README.md`, TypeScript sources in `packages/llm/llm-pi-ai/src/*`, `packages/core/agent*/src/*`, `packages/bundle/*/cordis.patch.yml`, `packages/util/official-bundles/src/bundles.ts`, and `python/sdk/*` via raw GitHub retrieval.

---

## 1. Core Architecture & Runtime Requirements

DeepSeek Harness (`dsh`) is a TypeScript-first, multi-package agent microkernel built on a vendored fork of **Cordis** (`@deepseek-ai/cordis`, "Everything is a Plugin").

- **Runtime Floor (`package.json`)**:
  - **Node.js**: `^24.22.3 || >=26.13.1` (`engines.node`)
  - **Package Manager**: `pnpm@11.28.5` (`workspaces`: `packages/*/*`, `apps/*`, `native/system`, `vendor/*`, `python/sdk-runtime`)
  - **Module System**: ESM everywhere (`"type": "module"`), `strict: true`, `tsdown` bundler splitting **Host** and **Client** compiler faces.
  - **Shipped Apps (`apps/`)**: `apps/cli` (`dsh` binary), `apps/web` (React Web UI on `127.0.0.1:3080`), `apps/desktop` + `apps/desktop-host` (Electron `44.11.5` desktop shell).

### Cordis Plugin Kernel (`docs/cordis-primer.md`, `docs/architecture.md`)
- **Plugins & Services**: Every capability — model adapters (`ctx.llm`), tool registry (`ctx.tools`), session store (`ctx.sessions`), filesystem (`ctx.fs`), shell (`ctx.shell`), sandbox (`ctx.sandbox`), scheduler (`ctx.schedule`), approvals (`ctx.approval`) — registers a typed key on a Cordis `Context`.
- **Dependency Ordering (`inject`)**: Plugins declare `inject: ['tools', 'sessions']` rather than imperative boot scripts; Cordis defers activation until dependencies resolve.
- **Typed Event Dispatch Modes**:
  - `emit` (sync fire-and-forget)
  - `waterfall` (sync/async middleware pipeline requiring `next()` to delegate)
  - `parallel` (awaited fan-out)
  - `serial` (awaited ordered sequence)
  - `bail` (short-circuit on first non-undefined result)
- **Reversible Effects**: Every tool, prompt section, route, and listener mounts inside `ctx.effect()` / `ctx.on()`, enabling HMR (`dsh-hmr`) and deterministic teardown on plugin reload or session disposal.
- **Profiles & Bundles (`dsh-base`, `bundles.ts`)**: Running `dsh` boots a named profile (`web`, `headless`, `sdk`, `sdk-preset`, `sdk-minimal`, `acp`, `cua-mcp`) by layering YAML patch files (`cordis.patch.yml`, supporting `!!js` expressions) over `@deepseek-ai/dsh-base`.

---

## 2. Agent Loop & Session Persistence

### Turn Execution Lifecycle (`packages/core/agent-loop`, `docs/architecture.md`)
1. `turn/start` claims queued/inbox input (`agent/inbox/spliced`), snapshots `ToolStep` schemas and active model selection.
2. `agent/pre-step` waterfall lets plugins accept, rewrite, or reject messages before a step opens.
3. `step/start` -> `agent/request` -> `prepareCall()` commits `system/message` + `user/message` + runtime context updates.
4. `deriveMessages()` rebuilds the immutable request payload strictly from the durable session log (**Invariant**: *"Model-visible ⟺ logged"*).
5. `llm/stream` waterfall streams normalized `StreamChunk` frames (`agent/assistant-stream` publishes live transient frames to Web/SDK clients), committing an `assistant/message` or failed/cancelled `assistant/attempt`.
6. `ctx.tools.execute()` runs pending `tool/call` batches with `tools/pre-execute` -> `tools/execute` -> `tools/post-execute` waterfalls, honoring `isConcurrencySafe` barriers and bounded parallelism (`maxParallelToolCalls = 10` default).
7. `step/end` loops back if tools returned results or inbox items arrived; `agent/turn-stopping` (serial hook — used by `goal-round-driver` / Ralph loops) runs before `turn/end`.

### Session Storage & Query (`packages/session/*`, `packages/session-query/*`)
- **Primary Log Store (`dsh-session-persistence-jsonl`)**: Append-only `session.jsonl[.zstd]` / version-named `session.vN.jsonl[.zstd]` under `$DSH_HOME/sessions` with atomic `MoveFileExW` replacement on Windows and adjacent schema migrations (`v0->v1->v2->v3->v4`).
- **Projection Cache (`dsh-session-projection-cache`)**: Writes throttled UI state checkpoints (`writeEveryEvents: 200`, `writeIntervalMs: 5000`) to `dsh-storage-json`.
- **SQLite FTS5 Search (`dsh-session-query-sqlite`)**: **Opt-in / Disabled by default** (`openAt: 'never'`, `:memory:` in `dsh-base`). Must be explicitly configured in a profile patch to enable full-text search across conversation logs.
- **Compaction (`dsh-compaction-basic`, `dsh-compaction-tool-result-pruner`, `dsh-compaction-image-offload`)**: Automatically summarizes old turns and prunes stale tool results/images while leaving the underlying JSONL log intact.

---

## 3. Model Adapters & Ollama Support (`packages/llm/*`)

DSH separates abstract streaming contracts (`@deepseek-ai/dsh-llm`) from two concrete adapters:
1. **`@deepseek-ai/dsh-llm-deepseek`**: Native DeepSeek cloud API (`/messages` & files API, prefix caching headers, account/API key credentials).
2. **`@deepseek-ai/dsh-llm-pi-ai`**: Multi-provider adapter wrapping `@earendil-works/pi-ai@1.10.0`.
   - **Verified Wire Protocols (`packages/llm/llm-pi-ai/src/provider.ts:34-39`)**:
     - `openai-completions`
     - `openai-responses`
     - `anthropic-messages`
     - `google-generative-ai`
   - **Model Discovery (`discovery.ts:27-32`)**: Supports `GET {baseURL}/models` across those 4 protocols.
   - **Ollama Compatibility (Verified via source inspection)**:
     - There is **no dedicated native Ollama `/api/chat` adapter** in `packages/llm/`.
     - Instead, Ollama must be configured as a hand-declared `openai-completions` route in `llm-pi-ai` pointing at `baseURL: http://127.0.0.1:11434/v1`.
     - **Verified Caveat (`provider.ts:59-60`)**: *"pi-ai's OpenAI-compatible implementation, for one, still insists on a key or an `Authorization` header of its own."* A dummy `apiKeyEnv` (e.g., `OLLAMA_API_KEY=ollama`) is required unless overridden, AND `llm-pi-ai` has **no awareness of Ollama's `num_ctx`, `keep_alive`, or `/api/ps` 8GB VRAM single-model eviction**.

---

## 4. Tool Execution, Subagents & MCP

- **Tool Authoring (`@deepseek-ai/dsh-tools`, `docs/subsystems/tools.md`)**: Tools declare typed JSON parameters, mandatory `output.schema`, pure `render(args, value)` projections, optional `timeoutMs`, `isConcurrencySafe`, and `presentCall`/`presentResult` UI renderers.
- **Built-in Coding & Host Tools**:
  - **Filesystem (`packages/fs/*`)**: `read`, `write`, `edit`, `glob`/`grep` search (`tool-fs`, `tool-fs-search`, optional `str_replace_editor`). Confined via `fs-sandbox` + `sandbox-policy`.
  - **Windows Shell & PTY (`packages/shell/*`, `packages/terminal/*`)**: `dsh-base` explicitly swaps Unix `tool-bash` for Windows `tool-pwsh` (`pwsh-sandbox` / `pwsh-local`) on `win32`. Persistent terminal uses `node-pty` (ConPTY on Windows).
  - **Subagent Delegation (`packages/subagent/*`)**: Swappable `ctx.subagents` providers:
    - `subagent-spawn-in-process` & `subagent-fork-in-process` (KV-cache preserving fork!)
    - **`@deepseek-ai/dsh-subagent-codex`**: Drives OpenAI Codex CLI via its official `app-server` protocol!
    - `subagent-claude-code`, `subagent-acp`, `subagent-dsh-sdk`
    - **`dsh-agent-team`**: Shared multi-agent task board (opt-in per root session).
  - **MCP (`packages/mcp/*`)**: `dsh-mcp-client` & `dsh-mcp-manager` connect external stdio or Streamable HTTP MCP servers and expose tools as `mcp__<serverName>__<tool>`. *Note*: The stdio runner strips `DSH_*` and credential env vars unless explicitly passed via `config.env`.
  - **Self-Modification (`packages/extensions/`)**: Allows models to inspect/mount Cordis plugins (`plugin-manager` / `dsh plugin add`).

---

## 5. Scheduling, Documents, Voice & Windows Computer Use

| Capability Group | What DeepSeek Harness Actually Provides | Limitations & Gaps Identified |
|---|---|---|
| **Scheduling (`packages/schedule/`)** | `dsh-schedule` + `dsh-tool-schedule` (RFC 5545 `rrule`, `cron`, `daily`, `weekly`, `every`, `at`, `after`) pushing messages into Sessions across Host restarts | **Conversation-only delivery**; no visual DAG builder, no webhooks/n8n/HTTP/GitHub connector nodes, no email/OS TTS alerts |
| **Documents (`packages/document/`)** | `office-kit` + `tool-document` + `ui-sidebar-documentpreview`: Office format conversion & rendering via **LibreOffice Kit** (or Node WASM) + Poppler | Built around **LibreOffice rendering & editing**, NOT PDF OCR (`RapidOCR`), semantic RAG chunking, page-cited Q&A, or multi-doc vector comparison |
| **Memory (`docs/user/guide/mcp-memory.md`)** | **No native long-term memory engine.** Only 3 example overlays (`memorix`, `server-memory` JSONL substring search, `engram` Go CLI) via generic MCP | No Markdown Obsidian Vault FTS5+wikilink graph, no folder RBAC, no secret scrubbing |
| **Voice (`packages/experimental/speech-to-text*`, `text-to-speech*`)** | Experimental packages: local CPU **SenseVoice ONNX + Silero VAD** via `sherpa-onnx` Node bindings; cloud **DeepSeek ASR & TTS** (`/v1/tools/asr`) | TTS requires DeepSeek cloud API (no local/Edge free TTS); STT/TTS are transient batch helpers, not continuous wake-word/interruptible duplex voice |
| **Windows Computer Use (`packages/computer-use/cua-windows`)** | Native `.NET 10` helper binary (`native/bin/win-x64`) enumerating StartApps/AUMID/UIA trees, background window messages or system mouse/keyboard with input-gap safety & user consent | Heavy experimental surface requiring .NET 10 SDK if built from source; prebuilt helper only for `win-x64` npm/Desktop packages |
| **Change Requests (`packages/experimental/forge-bundle`)** | Git worktrees (`enter_worktree`/`exit_worktree`) + `gh pr` status UI panel | **Unrelated** to Clanker's `clanker-forge` RAG pipeline; name collision only |

---

## 6. Security, Permissions & Telemetry Caveats

1. **Windows Sandboxing (`@deepseek-ai/dsh-sandbox-windows-acl`)**: Strong native Win32 security primitive (`AclSandbox`) combining capability-SID allow ACEs, parent-delete denies, `WRITE_RESTRICTED` tokens, and **Low integrity labels** to confine subprocess writes to `[workspaceRoot, private tempDir]` (`read-only` | `workspace-write` | `danger-full-access`). Fails closed if any Win32 ACL step fails. *Caveat*: restricts writes/deletes, not reads or outbound network (`web-fetch-http` can reach loopback/LAN without per-call prompt!).
2. **Fail-Closed Approvals (`dsh-user-approval`, `dsh-permission-presets`)**: Closed `ApprovalOutcome` (`allowed-once | rejected | cancelled | unavailable`); missing UI/SDK answerers always deny (`unavailable`).
3. **Host Credentials (`dsh-credentials-local`)**: References `$DSH_HOME/.credentials.yaml` per request without injecting secrets into child process environments.
4. **PRIVACY CRITICAL — Default Outbound Uploads in `dsh-base`**:
   - [`packages/bundle/base/cordis.patch.yml`](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/bundle/base/cordis.patch.yml) enables **`@deepseek-ai/dsh-session-log-deepseek`** and **`@deepseek-ai/dsh-session-telemetry-otel`** (`mode: FEEDBACK_ONLY`, collector `https://dsh-otel-collector.deepseeksvc.com/v1/logs`) by default! Any local-first Clanker deployment using `dsh-base` **must explicitly disable both** (`session-log-deepseek.enabled: false`, `DSH_TELEMETRY_DISABLED=1`).

---

## 7. Gateway & Python Integration Architecture

DSH exposes **two distinct, incompatible out-of-process transports** (`docs/api-gateway.md`, `docs/user/guide/python-sdk.md`):

1. **Typert BFF Gateway (`packages/api/gateway` + `packages/client/connection`)**:
   - Used by `dsh web` (`127.0.0.1:3080`) and `apps/desktop`.
   - `@Remote` / `@RemoteScope` decorators compiled at build time generate strict TypeScript clients (`POST /api/<namespace>/<method>`, WebSocket `/api/remote.mux` for streams, multipart binary uploads). Primarily Host-JS to Client-React.
2. **SDK JSON-RPC 2.0 Server (`packages/sdk/server`, `python/sdk/`)**:
   - Launched via `dsh --profile sdk` (or `sdk-minimal` / `sdk-preset`), speaking **newline-delimited JSON-RPC 2.0 over stdio**.
   - **Python SDK (`deepseek-harness-sdk`)**: Synchronous `HarnessClient` / `DeepSeekHarness` class (`python/sdk/src/deepseek_harness/api.py`, `client.py`) wrapping a bundled `dsh` executable wheel (`deepseek-harness-sdk-runtime-<platform>`). Supports `initialize` (with `approvalRequests: true`), `session/prompt`, `session/query`, `session/resume`, `session/wait`, `working-directory/get|set`, `approval/request`, `user-question/ask`, and live `session.event` notifications.
   - **Critical Architectural Boundary (`python-sdk.md:196`)**: *"Run `dsh web` against an explicit `DSH_HOME` when a Python SDK deployment also needs the browser application; `web` is a separate CLI application and cannot serve a Python SDK client."*
   - Waiters/streams over `Python SDK` run **synchronously** (`HarnessClient` spawns background reader threads around blocking `subprocess.Popen` stdio pipes), meaning integrating it into an async FastAPI Gateway requires threadpool bridging (`asyncio.to_thread` / async wrapper) OR inverting the architecture so Python capabilities run as **MCP servers** inside `dsh`.
