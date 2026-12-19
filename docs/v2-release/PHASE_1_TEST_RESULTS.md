# Clanker V2 — Phase 1 Verification & Test Results

> **Date:** 2026-12-19  
> **Hardware:** Windows 10 Pro | Intel Core i5-12400F | NVIDIA GeForce RTX 5060 (`8,151 MiB` VRAM) | `16 GB` DDR4 RAM  
> **Runtime:** `@deepseek-ai/dsh@0.3.0-rc.4` (Node `v24.18.0`) + FastAPI (`127.0.0.1:7842`) + Ollama (`127.0.0.1:11434`, `E:\OllamaModels`)  
> **Model Tested Live:** `qwen3:8b` (5.2 GB Q4_K_M). `qwen3.5:9b` download still in progress at time of report (NOT yet benchmarked on GPU).

---

## 1. Automated Unit & Regression Suites

| Command | Result | Notes |
|---|---|---|
| `pytest tests/test_v2_phase1_runtime.py tests/test_execution_first.py tests/test_unified_conversational_interface.py tests/test_agent_reliability.py tests/test_behavior_and_usefulness.py -v` | **`40 passed, 0 failed` (`11.11s`)** | Run after enabling `V2_RUNTIME_ENABLED=True`, `APP_HOST=127.0.0.1`, dynamic Cordis model patch, and `/api/*` 404 fix. |
| `pytest tests/test_v2_phase1_runtime.py -v` (with new Phase 1 default/404/router/DSH-route test) | **`9 passed, 0 failed` (`1.81s`)** | Verified `Settings(_env_file=None)` defaults (`V2_RUNTIME_ENABLED=True`, `APP_HOST=127.0.0.1`, `OLLAMA_CODER_MODEL=""`), JSON `404`, router prefers `qwen3.5:9b` over `qwen2.5-coder:7b`, and default `/send` forwards `tool_call`, `approval_request`, `tool_result`. |
| Live Cordis patch initialization (`DshRuntimeAdapter.start()`) | **`DSH_INIT_OK=True` (`13.18s` cold, `2.32s` warm)** | Verified dynamic `!!js` model registration YAML in `runtime/dsh/clanker.cordis.patch.yml` parses and initializes cleanly with zero stderr errors. |

---

## 2. Live End-to-End Foundation Verification (Actual Execution Path)

Booted real `python run.py` (`APP_HOST=127.0.0.1`, `APP_PORT=7842`, `V2_RUNTIME_ENABLED=true`, `OLLAMA_MODEL=qwen3:8b`) against real `@deepseek-ai/dsh@0.3.0-rc.4` and real local Ollama with a temporary workspace containing `dsh_verify.txt` (`VERIFICATION_SECRET_TOKEN=HARNESS_LIVE_OK_9091`).

| # | Requirement | Actual Measured Result | Status |
|---|---|---|---|
| 1 | Clanker starts successfully | Booted healthy in **`2.26s`** (`V2_ENABLED=True`, `DSH_AVAIL=True`) | **PASS** |
| 1b | Security boundary checks | `GET /api/nonexistent-check` → **`404 application/json`**; `GET /api/ollama/v1/models` (no token) → **`401`** | **PASS** |
| 2 | Harness runtime initializes | `POST /api/runtime/start` → `200 True`, **`INIT_S=2.32s`**, `version=0.0.1` | **PASS** |
| 3–5 | User request through DEFAULT `/api/chat/conversations/{id}/send` + streaming + local model | No `use_v2_runtime` flag sent; routed through DSH → proxy → `qwen3:8b`. Returned exact `'HARNESS_PRIMARY_OK'`. Events observed: `['content', 'session_event', 'stage']`. Cold load `TTFT=68.46s` / `TOTAL=68.63s` (concurrent with `qwen3.5:9b` download). | **PASS** |
| 6–7 | Safe approved tool call (`read`) returns result to Clanker SSE | **`TOOL_CALLS=1`**, **`TOOL_RESULTS=1`**, **`TOOL_OK=True`**, **`TOTAL_S=1.85s`**. Returned exact `'The exact value of VERIFICATION_SECRET_TOKEN is HARNESS_LIVE_OK_9091.'` | **PASS** |
| 8 | Errors handled without crashing gateway | Passed `model="nonexistent-model-xyz:99b"`. Gateway stayed alive (`200`). **Caveat:** `TEST8_ERROR_EVENTS=0` (DSH did not surface upstream error as SSE `error` event). | **PARTIAL (Safe, silent error)** |
| 9 | Sessions behave correctly | 2 turns executed inside `conv-{id}`; `7` `.jsonl.zstd` session archives persisted under `data/dsh_home/sessions/`. | **PASS** |
| 10 | Restarting Clanker preserves persistent data | Terminated PID, restarted fresh `run.py` (`2.24s`). `GET /api/chat/conversations/{id}` returned **`PERSISTED_MSGS=5`**, `HAS_TOOL_ANSWER=True`. Synthetic test conversation was then deleted cleanly via `DELETE /api/chat/conversations/{id}`. | **PASS** |

---

## 3. Actual Hardware Measurements (`qwen3:8b`, `num_ctx=8192`)

| Metric | Idle (before load) | With `qwen3:8b` loaded (`num_ctx=8192`) |
|---|---|---|
| **GPU VRAM Used** | `1,339 MiB` | **`7,281 MiB`** (+5,942 MiB) |
| **GPU VRAM Free** | `6,558 MiB` | **`616 MiB`** (tight!) |
| **System RAM Free** | `4,703.8 MB` | **`3,635.4 MB`** (-1,068.4 MB) |
| **Prompt Tokens (DSH 6-tool turn)** | — | `3,078` / `8,192` |
| **Warm Model Load Time** | — | `0.003s` |
| **Warm TTFT (Ollama)** | — | **`0.089s`** |
| **Generation Speed** | — | **`63.75 tok/s`** |

### Qwen 9B-Class (`qwen3.5:9b`) Status
- Download started via `ollama pull qwen3.5:9b` (`task-20854`, `E:\OllamaModels`): `921 MB` vision projector (`100%`) + `5.6 GB` main weights (`6%`, ~17m41s remaining at 5.0 MB/s).
- **Not yet tested on this machine.** Because `qwen3:8b` already leaves only `616 MiB` free VRAM at `num_ctx=8192`, `qwen3.5:9b` (~6.5 GB) **cannot** be claimed to fit comfortably until the pull finishes and real VRAM/RAM/offload/speed/tool-call measurements are run at `num_ctx=4096` and `8192`.
