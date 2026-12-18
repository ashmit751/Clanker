# Clanker V2 — Personal AI Operating System Architecture

> **Product Definition**: *Clanker — A Personal AI Operating System for People Who Build Things.*
> Built around four unified pillars (**UNDERSTAND**, **REMEMBER**, **EXECUTE**, **COMMUNICATE**), uniting Clanker V1's Python capability stack with DeepSeek Harness (`dsh`) as the modular Cordis agent execution kernel, tuned strictly for **Intel i5-12400F / NVIDIA RTX 5060 (8GB VRAM) / 16GB DDR4 RAM / Windows 10**.

---

## 1. System Topology & Component Ownership

Clanker V2 uses a **Two-Runtime Local Process Architecture** over loopback (`127.0.0.1`):
- **Python Control & Capability Plane (`Clanker Gateway` + Local Services)**: FastAPI/Uvicorn (`127.0.0.1:7842`) serves the existing Dual-Mode SPA, manages SQLite + Obsidian Vault + Document OCR/RAG + Clanker Forge + ConPTY Terminal + AutoClank/n8n + Edge TTS + Ollama VRAM coordination, and exposes typed **MCP tools** over localhost.
- **TypeScript/Node Agent Kernel (`Agent Runtime`)**: DeepSeek Harness (`dsh --profile clanker-sdk`, Node `>=24.22.3`, **no Electron/Vite overhead**) owns the Cordis plugin lifecycle, durable JSONL session history, `agent-loop` turn/step state machine, `sandbox-windows-acl` process confinement, `subagent-codex` delegation, and fail-closed `user-approval` gates.

```mermaid
flowchart TD
    UI["Clanker Frontend SPA (Minimal Mode + Classic IDE / AutoClank)"]
    GW["Clanker Gateway (FastAPI :7842 + Auth Middleware + SSE/WS Broker)"]
    HOST["Host Launcher & Tunnel Guard (host.py + Cloudflared)"]

    subgraph Runtime ["Agent Runtime Process (DeepSeek Harness Cordis Kernel)"]
        RPC["dsh-sdk-jsonrpc-server (stdio JSON-RPC 2.0)"]
        LOOP["dsh-agent-loop + dsh-session-persistence-jsonl"]
        LLM_ADAPT["dsh-llm Adapter (Clanker Ollama Proxy Route)"]
        APPROVAL["dsh-user-approval + permission-presets"]
        SANDBOX["dsh-sandbox-windows-acl + pwsh-sandbox + fs-sandbox"]
        CODEX_SUB["dsh-subagent-codex (App-Server Protocol)"]
        MCP_MGR["dsh-mcp-manager (Loopback MCP Client Fleet)"]
    end

    subgraph Capabilities ["Clanker Capability Tier (Python FastAPI / Local Workers)"]
        BRAIN["Clanker Brain (Obsidian FTS5 + Wikilinks + SQLite Memory)"]
        CODE["Clanker Code (Workspace Checkpoints + Monaco FS + ConPTY + Clanker Forge RAG)"]
        VISION["Clanker Vision (PyMuPDF + RapidOCR + FTS5 + 384d Vectors)"]
        AUTO["Clanker Automate (AutoClank DAG Engine + APScheduler + n8n :5678)"]
        VOICE["Clanker Voice (Edge TTS + Local SenseVoice ONNX STT)"]
        SYS["Clanker System (QuickAction Allowlist + Hardware Telemetry)"]
    end

    OLLAMA["Local Ollama Engine (127.0.0.1:11434 on E:/OllamaModels)"]

    UI <-->|"HTTP / SSE / WebSocket"| GW
    HOST -.->|"Optional HTTPS Tunnel"| GW
    GW <-->|"Newline JSON-RPC 2.0 (stdio)"| RPC
    RPC --> LOOP
    LOOP --> LLM_ADAPT
    LOOP --> APPROVAL
    APPROVAL -.->|"approval/request + user-question/ask"| GW
    LOOP --> SANDBOX
    LOOP --> CODEX_SUB
    LOOP --> MCP_MGR
    MCP_MGR <-->|"Loopback Streamable HTTP MCP"| GW
    LLM_ADAPT <-->|"Pooled HTTP + VRAM Lock"| GW
    GW --> BRAIN
    GW --> CODE
    GW --> VISION
    GW --> AUTO
    GW --> VOICE
    GW --> SYS
    GW <-->|"Native /api/chat + /api/ps Eviction"| OLLAMA
```

---

## 2. Core Component Blueprint (8 Subsystems)

### 2.1 Clanker Gateway (`Python / FastAPI — Internal Core Service`)
- **Role**: Single external ingress (`:7842`) for Minimal Mode, Classic Mode IDE, Mobile PWA, and optional Cloudflare Tunnel.
- **Responsibilities**:
  - Bearer/session token authentication (mandatory when bound to `0.0.0.0` or tunneled).
  - Bridges frontend chat & approval actions to DSH's `stdin/stdout` JSON-RPC 2.0 stream via an async supervisor (`GatewayAgentBridge`), translating `session.event` / `agent/assistant-stream` / `approval/request` into browser SSE frames.
  - Serves high-throughput binary & IDE endpoints directly (Monaco reads/writes, ConPTY `WS /terminal/session/{id}/ws`, PDF multipart uploads, MP3 voice streams) without forcing binary payloads through JSON-RPC.
  - Hosts the **Clanker Ollama Proxy** (`/v1/ollama/...`) so DSH `llm-pi-ai` inherits V1's single-resident 8GB VRAM lock and telemetry tracking.

### 2.2 Agent Runtime (`Node.js / DeepSeek Harness — Managed Subprocess`)
- **Role**: Authoritative conversational & multi-step tool loop (`dsh --profile clanker-sdk`).
- **Cordis Composition**:
  - Inherits `@deepseek-ai/dsh-base` with explicit **privacy patch overrides**: `session-log-deepseek.enabled: false`, `DSH_TELEMETRY_DISABLED=1`, removing DeepSeek cloud defaults cleanly.
  - Uses `dsh-session-persistence-jsonl` (`$DSH_HOME/sessions/*.jsonl`) for crash-recoverable replay, turn boundaries, and `dsh-compaction-basic`.
  - Enables `dsh-session-query-sqlite` (`openAt: first-search`, durable file path) for full-text trace lookup.
  - Connects to Python Capability Tier via `@deepseek-ai/dsh-mcp-manager` over authenticated loopback HTTP (`127.0.0.1:7842/mcp`) plus native `dsh-tool-fs`, `dsh-tool-pwsh`, `dsh-subagent-codex`, and `dsh-schedule`.

### 2.3 Clanker Brain (`Python Service + DSH MCP Plugin`)
- **Role**: **REMEMBER** pillar — durable user identity, preferences, decisions, and project memory.
- **Architecture**: Preserves V1 [`obsidian_vault_service.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/services/obsidian_vault_service.py), [`memory_service.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/services/memory_service.py), and [`brain_lifecycle_service.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/services/brain_lifecycle_service.py).
- **Integration**:
  1. Gateway injects a compact, relevance-filtered Brain slice via session context on turn start (respecting `OBSIDIAN_CONTEXT_BUDGET_CHARS = 4000`, never dumping the full vault).
  2. Registers `brain_search`, `brain_read`, `brain_write`, `brain_append` via MCP while preserving V1 folder RBAC (`00 - Core`, `01 - Personality`, `02 - Tools` remain strictly read-only) and secret-regex blocking.

### 2.4 Clanker Code (`Hybrid: V1 IDE + Clanker Forge + DSH Sandbox/Codex`)
- **Role**: **EXECUTE (Engineering)** pillar — workspace exploration, editing, verification, terminal, git, and live preview.
- **Division of Labor**:
  - *Interactive Human IDE*: Retained in FastAPI (`workspace_service.py`, `pywinpty` ConPTY WebSockets, Monaco `/file`, `git_service.py`, `project_adapter_service.py` preview dev servers).
  - *Autonomous Agent Coding*: Runs inside DSH (`dsh-subagent-codex` via Codex app-server or DSH native `fs`/`pwsh-sandbox` tools) backed by **Clanker Forge MCP** (`forge_retrieve_patterns`, `forge_verify_sandbox` running `py_compile`/`ruff`/`mypy`/`pytest`/`node --check`).
  - *Contextual Preview*: When DSH creates/updates a runnable web project, Gateway probes `project_adapter_service.host_workspace()` and emits an interactive preview-permission action card (`Open preview` | `Not now`) into Minimal chat.

### 2.5 Clanker Vision (`Python Service + DSH MCP Plugin`)
- **Role**: **UNDERSTAND (Documents & Visuals)** pillar.
- **Architecture**: Preserves V1 [`document_parser_service.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/services/document_parser_service.py) (PyMuPDF + RapidOCR + DOCX/XLSX/PPTX/CSV) and [`document_retrieval_service.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/services/document_retrieval_service.py) (FTS5 + 384-dim vectors + prompt-injection neutralization).
- **Integration**: Exposed via MCP (`doc_list`, `doc_search`, `doc_read_pages`, `doc_compare`) returning page-cited excerpts wrapped in untrusted-content delimiters. *Optional*: When `DOC_VISION_MODEL` or `qwen2.5vl` is explicitly selected, Gateway acquires the single-resident GPU lock before invoking vision inference.

### 2.6 Clanker Automate (`Python Service + Optional n8n + DSH Schedule`)
- **Role**: **EXECUTE (Workflows & Reminders)** pillar.
- **Architecture**: Keeps AutoClank 30+ node DAGs (`workflow_engine.py`), `workflow_scheduler.py` (APScheduler), `n8n_service.py` (`:5678`), and `publishing_service.py` (approval-gated content studio), complemented by DSH `dsh-schedule` for conversational follow-up timers targeting Sessions.
- **Boundary**: Side-effecting workflow creation, webhook publishing, and scheduled post execution remain gated by human approval (`approval_state_json` / `approved_by_user` + DSH `approval/request`).

### 2.7 Clanker Voice (`Python Edge TTS + DSH Local SenseVoice STT`)
- **Role**: **COMMUNICATE** pillar — low-latency push-to-talk & neural speech output.
- **Architecture**:
  - *STT Upgrade*: Enable DSH's experimental `@deepseek-ai/dsh-experimental-speech-to-text-sensevoice` (`sherpa-onnx` CPU ONNX + Silero VAD) or local Python `faster-whisper` (CPU `int8`) to eliminate reliance on Chromium Web Speech API cloud servers.
  - *TTS*: Retain [`tts_service.py`](file:///c:/Users/win10/Documents/GitHub/Clanker-My-shot-on-Jarvis-/app/services/tts_service.py) (`edge-tts` chunked MP3 streaming on `/api/voice/stream`), adding an optional local offline TTS fallback (e.g. Piper/Kokoro ONNX) for air-gapped operation.

### 2.8 Clanker System (`Allowlisted Desktop Ops + Optional CUA`)
- **Role**: Controlled Windows 10 host interaction (`pc_action_service.py` QuickActions + `hardware_service.py` diagnostics).
- **Rule**: Keep arbitrary GUI automation (`dsh-cua-windows` `.NET 10` helper) **disabled by default** until Phase 5, and require explicit per-window consent + `allowed-once` approval when enabled.

---

## 3. Unified Request & Tool Routing Sequence

```mermaid
sequenceDiagram
    actor User
    participant UI as "Minimal / Classic Frontend"
    participant GW as "Clanker Gateway (FastAPI)"
    participant DSH as "DSH Agent Runtime (JSON-RPC)"
    participant MCP as "Clanker MCP Bridge (Brain/Vision/Forge/Auto)"
    participant OLLAMA as "Ollama Proxy + RTX 5060 Lock"

    User->>UI: "Submit prompt (chat, code, docs, or automation)"
    UI->>GW: "POST /api/chat/conversations/{id}/send (SSE)"
    GW->>GW: "Load active workspace + attached doc IDs + Brain slice"
    GW->>DSH: "JSON-RPC session/query (context + user prompt)"
    DSH->>OLLAMA: "OpenAI-compat /v1/chat/completions (stream=true)"
    OLLAMA->>OLLAMA: "_ensure_vram_headroom (evict stale model if needed)"
    OLLAMA-->>DSH: "Token stream / tool_calls"
    DSH-->>GW: "session.event + agent/assistant-stream"
    GW-->>UI: "SSE thinking / content tokens"

    alt "Tool requires confirmation (write outside sandbox / schedule / command)"
        DSH->>GW: "JSON-RPC approval/request (sessionId, toolName, reason)"
        GW-->>UI: "SSE approval card (Allow Once / Reject)"
        User->>UI: "Approve"
        UI->>GW: "POST /api/chat/approval"
        GW-->>DSH: "{ outcome: allowed-once }"
    end

    opt "Model invokes Clanker Brain / Docs / Forge / AutoClank"
        DSH->>MCP: "MCP tool call (e.g. search_documents or forge_verify)"
        MCP-->>DSH: "Sanitized JSON result with citations"
    end

    DSH-->>GW: "session.query.completed (finalResponse, finishReason)"
    GW->>GW: "Sync Brain lifecycle + record telemetry_service"
    GW-->>UI: "SSE done (+ contextual preview card if runnable web app built)"
```

---

## 4. Cordis Plugin & Python MCP Boundary

```mermaid
flowchart LR
    subgraph DSH_Container ["Cordis Container (dsh --profile clanker-sdk)"]
        CORE["@deepseek-ai/dsh-agent-loop + dsh-session-store"]
        TOOLS["@deepseek-ai/dsh-tools (Validated Registry)"]
        FS["dsh-fs-local + fs-sandbox"]
        PWSH["dsh-pwsh-sandbox + sandbox-windows-acl"]
        CODEX["dsh-subagent-codex"]
        MCPC["dsh-mcp-manager"]
    end

    subgraph FastAPI_MCP ["FastAPI Loopback MCP Endpoint (127.0.0.1:7842/mcp)"]
        M_BRAIN["brain_search / brain_read / brain_write"]
        M_DOC["doc_search / doc_get_pages / doc_compare"]
        M_FORGE["forge_search_patterns / forge_verify_code"]
        M_AUTO["workflow_trigger / n8n_execute / reminder_create"]
        M_SYS["host_preview / quick_action_open"]
    end

    CORE --> TOOLS
    TOOLS --> FS
    TOOLS --> PWSH
    TOOLS --> CODEX
    TOOLS --> MCPC
    MCPC <-->|"Streamable HTTP JSON-RPC (Loopback Auth Header)"| FastAPI_MCP
```

---

## 5. Hardware & Resource Budget Analysis

**Target System**: Intel Core i5-12400F (6C/12T) | NVIDIA RTX 5060 (**8 GB VRAM**) | **16 GB DDR4 RAM** | Windows 10 | Models on `E:\OllamaModels` | Primary: `qwen3:8b` / `qwen2.5-coder:7b` + `nomic-embed-text` + existing `n8n`.

| Process / Workload | Steady RAM | Peak RAM | VRAM | Mitigation Strategy |
|---|---:|---:|---:|---|
| **Windows 10 OS + Browser (SPA + Monaco)** | 4.0–5.0 GB | 6.0 GB | 0.3–0.6 GB | Keep Clanker in browser tab — **DO NOT ship Electron (`apps/desktop`)**, saving ~400–800 MB RAM |
| **Ollama (`qwen3:8b` Q4 or `qwen2.5-coder:7b` Q4 @ 8k ctx)** | 0.3 GB | 0.8 GB | **5.2–6.0 GB** | Enforce **single-resident large model lock** (`_ensure_vram_headroom` + `keep_alive: 0` eviction). Never run Bonsai 27B or two 8B models concurrently |
| **Ollama (`nomic-embed-text`)** | 0.1 GB | 0.2 GB | **~0.3 GB** | Load only on demand during `clanker-forge index` with short `keep_alive` (`2m`) |
| **Python Clanker Gateway (FastAPI + FTS5 + Chroma + RapidOCR)** | 0.3–0.5 GB | 1.1 GB | 0 (CPU) | Limit `ThreadPoolExecutor` OCR/index workers (`max_workers=2`); share single `httpx.AsyncClient` pool |
| **DSH Agent Runtime (Node `--profile clanker-sdk`, headless)** | **0.15–0.25 GB** | 0.45 GB | 0 | Run **persistent long-lived** child process (avoids 1–2s cold Node startup per turn); disable `session-telemetry-otel`, `cua-windows`, and LibreOffice Kit |
| **n8n (Existing instance)** | 0.3–0.5 GB | 0.8 GB | 0 | Start on demand via `n8n_service` or leave user-managed externally |
| **Codex CLI (`subagent-codex`, when invoked)** | 0.2–0.4 GB | 0.6 GB | Shares Ollama | Close/idle cleanly when coding task completes |
| **TOTAL** | **~5.5–7.1 GB** | **~9.9 GB** | **~6.2 GB / 8 GB** | Leaves **>6 GB RAM headroom** and **~1.8 GB VRAM buffer** against CPU spilling |

### Critical Performance Design Rules for This Hardware
1. **Never spawn DSH fresh per chat message**: Keep one persistent `dsh --profile clanker-sdk` child alive in `Clanker Gateway`, eliminating repeated Node + Cordis + SQLite cold boot (~1–2s/turn).
2. **Avoid cross-runtime LLM streaming hops where pure chat suffices, OR keep Node->FastAPI->SSE direct**: Even over localhost pipes, stdio JSON-RPC + SSE adds `<1 ms` per token; bottlenecks come from **prompt evaluation (`num_ctx` bloat)** and **GPU/CPU layer offloading**, not Node/Python IPC.
3. **Never keep `qwen3:8b` and `qwen2.5-coder:7b` pinned simultaneously in 8GB VRAM**: Both at 8k context total >11 GB VRAM -> instant PCIe CPU offloading -> severe token stutter. Clanker's Ollama Proxy must evict the outgoing heavy model via `/api/generate` `keep_alive: 0` before loading the incoming one.

---

## 6. Security & Permission Architecture

```mermaid
flowchart TD
    REQ["Tool Call Proposed by Agent"] --> CLASS{"Classify Risk Tier"}
    CLASS -->|"Tier 0: Read-Only (vault search, doc read, workspace read, git status)"| EXEC_RO["Execute Immediately (Logged to JSONL Session)"]
    CLASS -->|"Tier 1: Confined Mutation (workspace edit, sandboxed pwsh/test)"| POLICY{"Active Permission Preset?"}
    POLICY -->|"workspace-write + ask"| ASK["Send approval/request to Gateway -> Frontend Modal"]
    POLICY -->|"danger-full-access (Trusted Project Only)"| EXEC_SB["Execute inside Windows ACL Sandbox (dsh-sandbox-windows-acl)"]
    ASK -->|"allowed-once"| EXEC_SB
    ASK -->|"rejected / cancelled / timeout"| DENY["Fail Closed (Return Denial ToolResult to Model)"]
    CLASS -->|"Tier 2: High-Risk / External (n8n mutate, schedule create, delete, outside-workspace cmd, live publish, CUA)"| ALWAYS_ASK["Mandatory Explicit Human Approval (allowed-once) — NEVER auto-approved"]
    ALWAYS_ASK -->|"allowed-once"| EXEC_HI["Execute + Write Audit Trail + Snapshot Checkpoint"]
    ALWAYS_ASK -->|"rejected / unavailable"| DENY
```

### Mandatory Security Controls for Clanker V2
1. **Gateway Authentication & Tunnel Guard**: Generate a per-install high-entropy bearer/session token stored locally; reject unauthenticated `/api/*`, `/ws`, and `/mcp` calls when traffic arrives over LAN (`0.0.0.0`) or `cloudflared`. Replace `allow_origins=["*"]` with explicit local origin matching.
2. **Windows Process & Filesystem Confinement**: Adopt `@deepseek-ai/dsh-sandbox-windows-acl` (`WRITE_RESTRICTED` token + capability SIDs + Low integrity level) for agent-spawned PowerShell/shell calls; enforce `READONLY_FOLDERS` on Obsidian `00 - Core`, `01 - Personality`, `02 - Tools`.
3. **Encrypted Secrets**: Migrate AutoClank's plaintext `Credential.data_json` in SQLite to Windows DPAPI (`win32crypt.CryptProtectData` / OS keyring) or `$DSH_HOME/.credentials.yaml` resolved strictly per-request without leaking into child shell environments (`env`).
4. **Local-First Telemetry Opt-Out**: Hardcode `DSH_TELEMETRY_DISABLED=1` and `session-log-deepseek.enabled: false` in the Clanker DSH profile so zero user prompts, files, or logs ever leave the PC for external collectors.
5. **Pre-Mutation Recovery & Auditability**: Preserve `workspace_service` `.clanker_checkpoints` snapshots and Obsidian `.clanker_backups` before destructive writes, pairing them with DSH's immutable `approval/asked` + `approval/decided` + `tool/call` JSONL audit trail.
