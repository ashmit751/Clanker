# Clanker V2 — Remaining Tasks (Scope-Frozen)

> **Scope Rule:** Feature scope is **frozen**. Only blockers, defects, security fixes, test hygiene, and release verification tasks are listed here. Deferred V2.1 roadmap items are explicitly separated at the bottom so they do **not** delay merging.

---

## P0 — Merge Blockers (Must Complete Before Merging to `main`)

| ID | Task | Concrete Action | Definition of Completion |
|---|---|---|---|
| **B1** | **Restart stale server & run live V2 smoke test** | Stop old PID `9084` (started `2026-12-19 10:06:54`), restart via `run.py` / existing launcher, and test live endpoints on `127.0.0.1:7842`. | `GET /api/runtime/health` and `GET /api/runtime/capabilities` return JSON `200` (not HTML); `POST /api/runtime/classify` classifies `ANSWER`/`CREATE`/`EXECUTE` correctly; one live chat stream + one execution-first storefront/edit test succeed. |
| **B2** | **Fix SPA catch-all masking `/api/*` 404s** | In `app/main.py` (`serve_spa`), raise `HTTPException(status_code=404, detail="Not found")` when `path.startswith("api/")` (and add `file_path.resolve().is_relative_to(static_dir.resolve())` traversal guard). | Requesting `GET /api/does-not-exist` returns JSON `404`, not `200 index.html`. Static frontend routes continue to serve SPA correctly. |
| **B3** | **Close unauthenticated LAN exposure (`0.0.0.0` + `CORS *`)** | Default `APP_HOST` to `127.0.0.1` in `app/core/config.py` / `.env.example` (keep opt-in LAN flag if mobile access is needed) **or** enforce a gateway bearer/session token on `/api/*` (especially `/api/workspace/terminal/*`, `/api/workspace/node`, `/api/runtime/approvals/*`, `/api/workflows/credentials*`). Restrict `CORSMiddleware` origins when bound locally. | Unauthenticated LAN devices cannot execute PowerShell commands, delete workspace files, or approve DSH tools. Localhost browser UI continues to work normally. |
| **B4** | **Isolate pytest database & fix `test_11` failure** | Add a `tests/conftest.py` fixture redirecting `DATABASE_URL` / `SessionLocal` to a temp SQLite DB per test session so tests stop writing `ExecFirst DeployFail`, `projects`, and doc rows into live `data/clanker.db`. Backup `data/clanker.db` before pruning synthetic test rows (`conversations`, `projects`, `documents`). | `tests/test_document_intelligence.py::test_11_delete_document_cleans_indexes_and_files` passes; running the full pytest suite leaves `data/clanker.db` row counts unchanged. |

---

## P1 — High-Priority Reliability, Security & Hardware Fixes

| ID | Task | Concrete Action | Definition of Completion |
|---|---|---|---|
| **H1** | **Encrypt `Credential.data_json` at rest** | Replace plaintext `json.dumps(req.data)` in `app/routes/workflow_routes.py:630` with symmetric encryption (e.g. `cryptography.fernet` keyed from local keyring or `.env` master key). | Reading `credentials.data_json` directly from SQLite shows ciphertext, not plaintext API tokens/passwords; existing masking on API responses stays intact. |
| **H2** | **Trim V1 chat prompt context below `8192` ceiling** | Live diagnostics showed `prompt_eval_count: 8092 / 8192` on `qwen3:8b`. Audit `app/ai/context_manager.py` to enforce a safe headroom budget (e.g. ≤ 6,500 prompt tokens) so responses never silently truncate or starve output tokens. | Live chat with history + Vault + docs reports `prompt_eval_count <= 6500` on `qwen3:8b` and does not truncate recent turns. |
| **H3** | **Avoid mismatched `num_ctx` reloads in Ollama calls** | Ensure all callers (including health/test probes and Bonsai/Ollama paths) pass `settings.OLLAMA_NUM_CTX` (`8192`) consistently. During this audit, a `num_ctx: 2048` call timed out (>30s) while `qwen3:8b` was loaded at `8192`. | Repeated short prompts stay at `load_duration_s < 0.05s` and never trigger accidental llama.cpp reloads. |
| **H4** | **Review and harden 3 `shell=True` call sites** | Inspect `app/services/shell_service.py:523,534` and `app/services/workspace_service.py:1400`. Pass argument lists with `shell=False` where feasible, or document explicit command allowlist/approval checks when shell features are required. | Zero avoidable `shell=True` calls remain; command execution tests still pass. |
| **H5** | **Gate or document external CDN scripts in `frontend/index.html`** | `monaco-editor@0.45.0`, `xterm@5.3.0`, and `marked@9` load from `cdn.jsdelivr.net`. Vendor them under `frontend/assets/vendor/` if offline IDE use is required, or document internet dependency for initial asset load. | Opening Clanker with network disconnected renders chat Markdown, editor, and terminal cleanly (if vendored). |
| **H6** | **Review startup model preload & noisy scheduler routine** | `app/main.py:100-103` unconditionally calls `ollama_service.preload_model()` 2s after boot (occupies `6.7 GB / 8 GB` VRAM immediately). `logs/clanker.log` shows a 1-minute recurring routine (`Why I Work`) plus 15s reminder polling and 30s scheduled-post polling. Confirm intentionality and allow disabling preload via `.env`. | Startup VRAM usage is intentional and controllable via config; log noise is reasonable. |
| **H7** | **Clean repo-root clutter & duplicate `cloudflared.exe`** | Remove obsolete 0-byte `clanker.db` at repo root, 0-byte `Mock for testing`, stray `logs/*.mp3` test clips, and deduplicate `tools/cloudflared.exe` vs `bin/cloudflared.exe` (keep one canonical path). Check before deleting anything tracked. | Repo root contains only intentional project files; `data/clanker.db` is unambiguously the single SQLite DB. |
| **H8** | **Fix `test_clanker_ide_sprint_acceptance.py` stale assertions** | Previously documented assertions (`test_03`, `test_04`, `test_07`) expect legacy sandbox HTML text and a pre-running server. Update assertions or start an ephemeral fixture server. | `tests/test_clanker_ide_sprint_acceptance.py` runs deterministically without manual pre-setup. |

---

## P2 — Explicitly Deferred to Post-Merge V2.1 (Out of Scope for Merge)

Do **not** start these before merging `feat/clanker-v2` into `main` (scope is frozen):

- **Brain MCP Server for DSH** (roadmap Phase 2) — Obsidian Vault stays working on V1 path for this release.
- **Code / IDE / Codex / Forge MCP integration & live `pwsh-sandbox` ACL verification** (roadmap Phase 3).
- **Document Intelligence MCP Server for DSH** (roadmap Phase 4).
- **Clanker Forge integration** into `app/` gateway (`clanker-forge/` stays standalone and passing `11/11` tests).
- **Automated `wrangler` / `gh` deployment execution** (currently probe-only; `vercel`/`netlify` supported).
- **Native mid-turn JSON-RPC `cancel` in DSH** (pending upstream `dsh-sdk-jsonrpc-server` support).
- **Local offline STT (`SenseVoice` / `faster-whisper`) & offline TTS** (roadmap Phase 6).
- **FastAPI `lifespan` & SQLAlchemy `datetime.now(datetime.UTC)` deprecation warning cleanup** (cosmetic).

---

## Shortest Safe Implementation Order

1. **B4** — Add `tests/conftest.py` temp-DB isolation and fix `test_11` (protects `data/clanker.db` immediately).
2. **B2** — Fix `/api/*` 404 handling + path traversal check in `app/main.py`.
3. **B3** — Bind `APP_HOST=127.0.0.1` by default (or add gateway token check) + tighten CORS.
4. **B1** — Restart Clanker cleanly on `feat/clanker-v2` and execute live E2E smoke checks on chat, streaming, Vault, PDF, execution-first storefront/edit/deploy, and restart persistence.
5. **H2 / H3** — Verify/trim V1 prompt context budget below `8192` and align `num_ctx`.
6. **Commit → Tag `v2.0.0-rc1` → Merge `feat/clanker-v2` into `main` (`--no-ff`)**.
7. Address **H1, H4, H5, H6, H7, H8** either immediately prior (recommended for **H1**) or in a tight `v2.0.1` hardening patch.
