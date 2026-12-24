# Clanker

Local-first AI desktop assistant built on **FastAPI**, **DeepSeek Harness** (`@deepseek-ai/dsh`), **Ollama**, and a Vanilla HTML/CSS/JS workspace interface.

![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)
![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-blue.svg)
![FastAPI](https://img.shields.io/badge/FastAPI-0.115-brightgreen.svg)
![Node 20+](https://img.shields.io/badge/Node-20%2B-brightgreen.svg)

---

## What Clanker Is

Clanker combines a single conversational UI (**Minimal Mode** and **Classic Mode**) with a real local agent runtime:

- **Primary Runtime:** `@deepseek-ai/dsh@0.3.0-rc.4` (isolated under `runtime/dsh/`), running the agent loop, tool invocation, session durability, workspace sandbox (`workspace-write`), and approval flow (`ask`).
- **Local Models:** Ollama (`http://127.0.0.1:11434`) routed through Clanker's loopback-authenticated OpenAI-compatible proxy (`/api/ollama/v1/*`) with context compaction and VRAM management.
- **Clanker Capabilities via MCP:** A zero-dependency stdio MCP bridge (`app/runtime/clanker_mcp_server.py`) exposes Clanker's existing services to DeepSeek Harness over loopback HTTP.

---

## Verified Capabilities

| Capability | Status | Notes |
|---|---|---|
| **Streaming Chat & Controls** | Working | SSE streaming, Edit Message, Retry Response (version pager `< 1/N >`), Branch Conversation (persistent independent threads), context compaction for long conversations. |
| **DeepSeek Harness Agent Runtime** | Working | Default runtime (`V2_RUNTIME_ENABLED=true`) with file/workspace tools (`read`, `write`, `edit`, `glob`, `grep`, `pwsh`) and inline approval UI. Instant V1 rollback via `V2_RUNTIME_ENABLED=false`. |
| **Persistent Memory (Obsidian Brain + SQLite)** | Working | `remember_fact` / `recall_memory` MCP tools backed by Obsidian Markdown notes (with read-only core folders) and SQLite operational memory. |
| **Timers & Reminders** | Working | `set_timer` / `list_timers` / `cancel_timer` MCP tools persisted in SQLite via APScheduler, plus an unobtrusive active-timer HUD pill. |
| **Web Search & Webpage Reading** | Working | `web_search` (DuckDuckGo `ddgs`) and `read_webpage` (BeautifulSoup with SSRF protection blocking private/loopback/link-local IPs). |
| **Image Understanding** | Working (with vision model) | Uploaded images validated with Pillow and routed to native Ollama vision (tested live with `qwen3.5:9b`), with RapidOCR text fallback when no vision model is configured. |
| **Diagrams** | Working | Generates ```` ```mermaid ```` diagrams rendered inline (CDN-loaded `mermaid@10` with raw code fallback offline). |
| **Document Intelligence** | Working | Local ingestion, RapidOCR, SQLite FTS5 + hybrid retrieval, and page-cited excerpts for PDF, DOCX, TXT, MD, CSV, XLSX, PPTX, and images. |
| **IDE, Terminal & Coding Engines** | Working | Multi-tab editor, file explorer, Git tools, integrated PowerShell PTY terminal, optional Codex CLI / mini-SWE integrations, and standalone `clanker-forge/`. |
| **Image Generation** | Adapter ready (unconfigured by default) | Configurable for local ComfyUI (`:8188`), Automatic1111 (`:7860 --api`), Gemini Imagen (`GEMINI_API_KEY`), or OpenAI (`OPENAI_API_KEY`). Returns an honest `provider_unavailable` blocker when no backend is available. |
| **Voice TTS / Automation** | Included (partial) | `edge-tts` speech output and n8n / local workflow engine exist as V1 services (not yet migrated onto MCP). |

---

## Architecture

```
Browser (frontend/index.html + Vanilla JS/CSS)
  Minimal Mode & Classic Mode | SSE | Mermaid | Active Timer HUD
              |
              v
FastAPI Gateway (app/main.py — default 127.0.0.1:7842)
  chat_routes | runtime_routes | document_routes | workspace_routes | ...
    |                             |                         |
    v                             v                         v
DshRuntimeAdapter           OllamaProxyService       Domain Services
  runtime/dsh (@deepseek-ai/dsh)  Bearer auth          Obsidian Vault + SQLite
  + clanker_mcp_server.py (stdio) Context compaction   APScheduler Timers
    |                             image_url -> images  DDGS + BS4 (SSRF-safe)
    |                             |                    RapidOCR + Hybrid RAG
    +---- loopback HTTP ---------+                     ImageGen Adapter
                                  v
                       Ollama (127.0.0.1:11434)
```

For full module boundaries, see [docs/engineering/ARCHITECTURE.md](docs/engineering/ARCHITECTURE.md) and [docs/v2-release/CORE_RUNTIME_ARCHITECTURE.md](docs/v2-release/CORE_RUNTIME_ARCHITECTURE.md).

---

## Requirements

- **OS:** Windows 10/11 recommended (PowerShell PTY, `.bat` launchers, Windows autostart); core FastAPI backend is standard Python.
- **Python:** 3.12+
- **Node.js:** 20+ (required to run `@deepseek-ai/dsh` under `runtime/dsh/`)
- **Ollama:** Local installation running at `http://127.0.0.1:11434`
- **Hardware reference:** Tested on Intel i5-12400F, NVIDIA RTX 5060 (8 GB VRAM), 16 GB RAM:
  - `qwen3:8b` — ~5.2 GB disk, ~100% GPU at `num_ctx=8192` (~63 tok/s), text + tools (no vision)
  - `qwen3.5:9b` — ~6.6 GB disk, ~85% GPU / ~15% CPU at `num_ctx=8192` (`6,917 MiB` used / `980 MiB` free VRAM), native text + tools + **vision** + thinking

---

## Installation

```bash
# 1. Clone
git clone https://github.com/ashmit751/Clanker.git
cd Clanker

# 2. Create and activate Python virtual environment
python -m venv venv
venv\Scripts\activate      # Windows
# source venv/bin/activate # macOS/Linux

# 3. Install Python dependencies (and dev tools if running tests/lint)
pip install -r requirements.txt
# Optional for development:
# pip install -r requirements-dev.txt

# 4. Install isolated DeepSeek Harness runtime dependencies
npm --prefix runtime/dsh install

# 5. Create local environment file
copy .env.example .env     # Windows
# cp .env.example .env     # macOS/Linux

# 6. Pull a local Ollama model (choose one)
ollama pull qwen3:8b       # fast text + tools
# or for native image understanding:
ollama pull qwen3.5:9b     # text + tools + native vision
```

> **Note on `cloudflared`:** Optional remote HTTPS tunneling requires `cloudflared.exe` placed in `bin/cloudflared.exe` (or installed system-wide). It is intentionally not committed to Git.

---

## Configuration

Copy `.env.example` to `.env` and adjust as needed. Key settings:

- `OLLAMA_HOST=http://127.0.0.1:11434` — Ollama server URL
- `OLLAMA_MODEL=qwen3:8b` — Default model (`qwen3.5:9b` enables native vision)
- `OLLAMA_NUM_CTX=8192` — Local context limit (keep ≤8192 on 8 GB VRAM)
- `V2_RUNTIME_ENABLED=true` — Route chat through DeepSeek Harness (`false` falls back to V1)
- `APP_HOST=127.0.0.1` — Loopback default (set `0.0.0.0` explicitly only when you want LAN/mobile access)
- `APP_PORT=7842` — Web server port
- `DOC_VISION_MODEL=` — Optional explicit vision model for attached images
- `IMAGE_GEN_PROVIDER=auto` — `auto | comfyui | a1111 | gemini | openai`

---

## Starting Clanker

```bash
# Standard launch
python run.py

# Windows launcher (starts Ollama if stopped, opens browser)
start.bat

# Windows host orchestrator (with optional Cloudflare tunnel if bin/cloudflared.exe exists)
HOST_CLANKER.bat
```

Open **http://127.0.0.1:7842** in your browser.

---

## Testing & Verification

```bash
# Backend tests (no cloud API keys required)
venv\Scripts\python.exe -m pytest tests/test_v2_capabilities_integration.py tests/test_v2_phase1_runtime.py tests/test_security_and_cleanup.py tests/test_chat_message_controls.py tests/test_multiturn_stability.py

# Frontend JS syntax checks
npm run check:frontend

# Static checks (configured in pyproject.toml)
venv\Scripts\python.exe -m ruff check app/
```

See [docs/engineering/DEVELOPMENT.md](docs/engineering/DEVELOPMENT.md) for full developer workflow and known pre-existing test isolation items.

---

## Security Notes

- **Loopback by default:** Code and `.env.example` default to `127.0.0.1` with localhost-only CORS. Only bind `0.0.0.0` when you intentionally want LAN access.
- **Authenticated internal bridges:** `/api/ollama/v1/*` and `/api/runtime/mcp/call` enforce per-process bearer tokens using constant-time `secrets.compare_digest`.
- **Workspace & tool permissions:** DeepSeek Harness defaults to `workspace-write` and `approval.policy: ask`; `app/runtime/safe_tools.py` classifies unknown tools (and `generate_image`) as `PRIVILEGED_EXECUTION`.
- **SSRF & Git clone protections:** `web_search_service.fetch_page()` blocks non-HTTP(S) schemes, loopback/private/link-local/reserved IPs, and validates redirect hops. Reference repo cloning permits only `http://` / `https://` URLs with `--` option separation.
- **Cloud opt-out:** DeepSeek cloud/telemetry plugins are disabled in `runtime/dsh/clanker.cordis.patch.yml` (`DSH_TELEMETRY_DISABLED=1`). Note that optional features (`edge-tts`, `ddgs` web search, CDN UI libraries, `GEMINI_API_KEY` / `OPENAI_API_KEY` image generation, Cloudflare tunnel) do make outbound network requests when used.
- **Real shell execution exists:** Unlike early V1 prototypes, Clanker includes controlled terminal/PTY and coding-agent tools. Keep permission prompts enabled and treat untrusted documents/prompts cautiously.

---

## Known Limitations

- **Image generation** requires installing/starting ComfyUI or Automatic1111, or configuring `GEMINI_API_KEY` / `OPENAI_API_KEY`.
- **CDN UI libraries** (`marked@9`, `mermaid@10`, `xterm@5.3.0`, `monaco-editor@0.45.0`) load from `cdn.jsdelivr.net`; offline mode degrades gracefully for Mermaid diagrams.
- **DeepSeek Harness upstream gaps:** No native mid-turn JSON-RPC cancel yet; `pwsh-sandbox` ACL confinement still needs dedicated verification; nonexistent-model SSE error propagation is limited.
- **Single GPU slot on 8 GB VRAM:** Do not run a local diffusion server (ComfyUI/A1111) simultaneously with a 8B–9B Ollama model.
- **Pre-existing test isolation:** `test_document_intelligence.py::test_11` touches shared `data/clanker.db`, and `test_clanker_ide_sprint_acceptance.py` reads an external sandbox folder.

---

## Troubleshooting

- **Ollama unreachable:** Ensure `ollama serve` is running and `OLLAMA_HOST` matches (`http://127.0.0.1:11434`). Clanker still boots without Ollama and reports status honestly.
- **Images not understood visually:** Verify your configured model advertises `vision` (`curl http://127.0.0.1:7842/api/runtime/capabilities/summary`). Switch `OLLAMA_MODEL=qwen3.5:9b` or set `DOC_VISION_MODEL=qwen3.5:9b`.
- **UI looks stale after an update:** Restart `run.py` and hard-refresh the browser (`Ctrl+F5`).
- **Logs:** Inspect `logs/clanker.log`.

---

## Documentation Index

- [CONTRIBUTING.md](CONTRIBUTING.md)
- [docs/engineering/ARCHITECTURE.md](docs/engineering/ARCHITECTURE.md)
- [docs/engineering/DEVELOPMENT.md](docs/engineering/DEVELOPMENT.md)
- [docs/engineering/CODEBASE_AUDIT.md](docs/engineering/CODEBASE_AUDIT.md)
- [docs/engineering/IMPROVEMENT_PLAN.md](docs/engineering/IMPROVEMENT_PLAN.md)
- [docs/v2-release/CAPABILITY_INTEGRATION_MAP.md](docs/v2-release/CAPABILITY_INTEGRATION_MAP.md)
- [docs/v2-release/PHASE_1_TEST_RESULTS.md](docs/v2-release/PHASE_1_TEST_RESULTS.md)

---

## License

[MIT](LICENSE)
