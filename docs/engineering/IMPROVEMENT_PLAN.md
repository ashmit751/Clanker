# Clanker — Engineering Improvement Plan

> **Date:** 2026-12-24  
> **Guiding Principle:** High-signal, low-risk engineering cleanup. Preserve all working features, DeepSeek Harness as primary runtime, existing UI, and local user data. No big-bang rewrites.

---

## Immediate Cleanup Scope (Executed in This Pass)

### 1. Repository Hygiene (Low Risk, High Impact)
- Deduplicate and expand `.gitignore` (`node_modules/`, `.pytest_cache/`, `.clanker/`, `scratch/`, `*.lnk`, `tools/*.exe`, `data/generated_images/`, etc.).
- Untrack generated/duplicate/scratch files from Git **without deleting local copies**:
  - `git rm -r --cached node_modules` (99 files)
  - `git rm -r --cached scratch` (101 files)
  - `git rm -r --cached .clanker` (176 files, including duplicate 40.95 MB `cloudflared.exe`)
  - `git rm --cached tools/cloudflared.exe` (40.95 MB binary)
  - `git rm --cached "Mock for testing"` (0 B junk file) and `"Host Clanker.lnk"` (duplicate shortcut)
  - Leave `HOST_CLANKER.bat`, `HOST_CLANKER.exe`, `clanker.ico`, `clanker_512.png`, `frontend/assets/*`, and local user `data/` intact.

### 2. Dependency & Project Configuration
- Update `requirements.txt` with missing runtime dependencies actually imported by `app/` (`beautifulsoup4`, `ddgs`, `numpy`, `psutil`) and relax over-pinned `pydantic` (`pydantic>=2.10.3,<3.0`).
- Add `requirements-dev.txt` (`pytest>=8.0.0`, `ruff>=0.6.0`, `mypy>=1.11.0`).
- Add root `pyproject.toml` with concise `pytest`, `ruff`, and `mypy` configs.
- Clean root `package.json` (remove unused `react`, `react-dom`, `chalk`, broken `react-scripts@^0.0.0`, set `"license": "MIT"`, accurate repo name, and real `check` / `test` scripts using `node --check`). Keep `runtime/dsh/package.json` untouched.

### 3. Confirmed Security & Reliability Fixes
- **`app/services/web_search_service.py`**: Add strict SSRF guard (`_validate_public_url`) blocking loopback, private, link-local, multicast, and reserved IPs, with safe hop-by-hop redirect validation.
- **`app/services/reference_library_service.py`**: Validate git URL scheme (`https://` / `http://` only, reject `-` option prefixes / `file://` / `ext::`) and add `--` before URL in `git clone`. Fix `W605` raw docstring.
- **`app/routes/settings_routes.py`**: Validate `OLLAMA_HOST` scheme (`http://` / `https://`) and positive `timeout` (`1..600`).
- **`app/routes/reference_routes.py`**: Remove duplicate `@router.get("/search")` (`F811`) and fix `W605` raw docstring.
- **`app/services/document_retrieval_service.py`**: Remove duplicate `"from"` in `_STOPWORDS` (`B033`).
- **`app/routes/notification_routes.py` & `app/services/scheduler_service.py`**: Remove redundant `global active_notifications` (`PLW0602`).
- **`app/core/config.py`**: Fix `get_reference_library_dir()` so explicit user `REFERENCE_LIBRARY_DIR` overrides the `E:\AI\references` default instead of being silently ignored whenever `E:` exists.
- **`host.py`**: Remove `shell=True` from clipboard helper, respect `os.environ.get("OLLAMA_MODELS")` and `shutil.which("ollama")`.
- Add focused regression tests in `tests/test_security_and_cleanup.py` covering SSRF blocking, git URL validation, `settings` validation, and `REFERENCE_LIBRARY_DIR` override.

### 4. Documentation & Developer Experience
- Rewrite root `README.md` accurately reflecting Clanker V2 (DeepSeek Harness, MCP tools, Ollama, real security boundaries, correct repo URL `https://github.com/ashmit751/Clanker.git`, MIT license, honest limitations).
- Update `.env.example` with safe `APP_HOST=127.0.0.1` default and all current V2/Ollama/Document/ImageGen settings.
- Add `CONTRIBUTING.md`, `docs/engineering/ARCHITECTURE.md`, and `docs/engineering/DEVELOPMENT.md`.

---

## Deferred Technical Debt (Post-Cleanup Backlog)

1. **Git history rewrite (optional, requires user approval):** Even after untracking `tools/cloudflared.exe` and `.clanker/`, those blobs remain in historical commits until a coordinated BFG/`git-filter-repo` rewrite. Not performed automatically.
2. **Pre-existing failing tests:**
   - Isolate `test_clanker_ide_sprint_acceptance.py` into a `tmp_path` sandbox instead of mutating `clanker-agent-sandbox/`.
   - Isolate `test_document_intelligence.py` into a temporary SQLite DB instead of shared `data/clanker.db`.
   - Align `test_performance_optimization.py::test_history_summarization_preserves_recent_and_compresses_old` with current `MAX_HISTORY`.
3. **Incremental module decomposition:** Break up `app/ai/tools.py` (2,323 LOC), `workspace_service.py` (2,073 LOC), and `frontend/assets/app.js` (10,228 LOC) into cohesive domain modules.
4. **Gradual ruff & typing burn-down:** Incrementally reduce `428 BLE001`, `105 S110`, `86 F401`, `65 DTZ003` (`datetime.utcnow()`), and `49 PLW1510`.
5. **FastAPI lifespan migration:** Replace deprecated `@app.on_event("startup"|"shutdown")` with `lifespan` context manager.
6. **Offline frontend vendor bundling:** Vendor `marked`, `mermaid`, `xterm`, and `monaco-editor` locally if full air-gapped operation is desired.
7. **DeepSeek Harness upstream gaps:** Surface upstream model errors over SSE, add native mid-turn cancel when supported, and verify `pwsh-sandbox` ACLs.
