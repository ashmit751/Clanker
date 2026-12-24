# Clanker — Engineering Codebase Audit

> **Date:** 2026-12-24  
> **Repository:** `https://github.com/ashmit751/Clanker.git`  
> **Branch:** `main` (HEAD `8bdc3b5`)  
> **Scope:** Read-only audit prior to incremental cleanup (DeepSeek Harness remains the primary runtime; existing UI retained).

---

## 1. Executive Summary

Clanker is a working, feature-rich local AI desktop assistant centered on FastAPI (`app/`, 108 Python files), a Vanilla HTML/CSS/JS SPA (`frontend/`, 12 files), DeepSeek Harness (`runtime/dsh/`, `@deepseek-ai/dsh@0.3.0-rc.4`), local Ollama inference, and an optional standalone sub-package (`clanker-forge/`).

The core runtime and V2 capabilities work and **181 / 186** baseline pytest tests pass (1 skipped). However, the repository has accumulated substantial **hygiene debt, stale configs, missing dependency declarations, confirmed security gaps, dead/duplicated files, and outdated documentation** from rapid iterative sprints.

---

## 2. Quantified Findings

### A. Repository Hygiene (Critical / High)

| Finding | Location | Impact | Severity | Recommendation |
|---|---|---|---|---|
| **Full repo snapshot & duplicate 40.95 MB binary tracked in Git** | `.clanker/checkpoints/` (176 tracked files, ~110 MB on disk) | Bloats clones/diffs, includes stale source snapshots and `cp_1793961489028_be7b3a/tools/cloudflared.exe` (`sha256=eedf7c5f0482`) | **Critical** | Untrack `.clanker/` (`git rm -r --cached .clanker`) and ignore it in `.gitignore` while keeping local files intact |
| **101 one-off scratch scripts tracked in Git** | `scratch/` (101 tracked files, 0.48 MB) | Clutters repo search, CI, and developer onboarding | **High** | Untrack `scratch/` (`git rm -r --cached scratch`) and add `scratch/` to `.gitignore`; keep local copies intact |
| **99 `node_modules` files tracked in Git** | `node_modules/` (`chalk`, `react`, `react-dom`, `react-scripts`, `scheduler`) | Bloats Git history with unused npm packages | **Critical** | Untrack `node_modules/` (`git rm -r --cached node_modules`) and add `node_modules/` to `.gitignore` |
| **40.95 MB executable tracked in Git** | `tools/cloudflared.exe` (`sha256=eedf7c5f0482`) | Huge binary in source repo; differs from newer ignored `bin/cloudflared.exe` (`52.80 MB`, `sha256=86aee4017b26`) | **High** | Untrack `tools/cloudflared.exe`, keep locally on disk, ignore `tools/*.exe` and document download separately |
| **Zero-byte junk & duplicate root artifacts** | `clanker.db` (0 B), `Mock for testing` (0 B), `Host Clanker.lnk` == `HOST_CLANKER.lnk` (`sha256=f230826df590`), `clanker.ico` == `clanker_robot.ico` == `clanker_v2.ico` == `frontend/assets/favicon.ico` (`sha256=06f86e4805ad`), `clanker_512.png` == `frontend/assets/clanker-logo.png` == `frontend/assets/icon.png` (`sha256=93fc2e6f8496`) | Confusing root directory; none of the extra copies are referenced anywhere in code | **Medium** | Untrack/remove `Mock for testing` and duplicate root `Host Clanker.lnk`, keep `clanker.ico` & `HOST_CLANKER.bat` intact and ignore `*.lnk` (do NOT delete user's working local files unless verified unused) |
| **Incomplete `.gitignore`** | `.gitignore` | Duplicates `.env`, `.Python`, `build/`, `dist/`, `*.egg-info/`; missing `node_modules/`, `.pytest_cache/`, `.clanker/checkpoints/`, `scratch/`, `*.lnk`, `tools/*.exe`, `data/generated_images/` | **High** | Deduplicate and add missing ignore rules |

### B. Dependency & Project Configuration (High)

| Finding | Location | Impact | Severity | Recommendation |
|---|---|---|---|---|
| **Imported Python packages missing from `requirements.txt`** | `requirements.txt` vs `app/` AST imports | Clean install fails at runtime for web search (`beautifulsoup4`, `ddgs`), OCR/image arrays (`numpy`), system metrics (`psutil`), and optional integrations (`autopep8`, `mini-swe-agent`) | **High** | Add missing runtime deps (`beautifulsoup4`, `ddgs`, `numpy`, `psutil`) to `requirements.txt`; add `requirements-dev.txt` (`pytest`, `ruff`, `mypy`) and document optional extras |
| **`pydantic` pin drift** | `requirements.txt` pins `pydantic==2.10.3`, installed `venv` has `pydantic==2.14.4` | Unreproducible environments / unexpected resolver downgrades | **Medium** | Align constraint to `pydantic>=2.10.3,<3.0` and keep tested upper/lower bounds compatible |
| **Stale React / CRA root `package.json`** | `package.json`, `package-lock.json` | Declares unused `react@^19.3.1`, `react-dom@^19.3.1`, `chalk@^6.0.1`, broken `react-scripts@^0.0.0`, `"main": "hello.js"`, `"license": "ISC"` (conflicts with MIT `LICENSE`), wrong package name, and placeholder `test` script | **High** | Clean root `package.json` to reflect the real Vanilla JS frontend + `node --check` syntax verification script and `license: "MIT"` |
| **No root `pyproject.toml` for pytest/ruff/mypy** | Repository root | No standardized lint/test/typecheck entry point for developers or CI | **Medium** | Add minimal root `pyproject.toml` configuring `pytest`, `ruff`, and `mypy` without altering runtime packaging |

### C. Security & Reliability (Critical / High / Medium)

| Finding | Location | Impact | Severity | Recommendation |
|---|---|---|---|---|
| **SSRF in `web_search_service.fetch_page()`** | `app/services/web_search_service.py:70-88` | Only checks `startswith(("http://", "https://"))` with `follow_redirects=True`. An LLM or prompt-injected link can fetch `http://127.0.0.1:7842/...`, `169.254.169.254`, or private LAN services | **Critical** | Validate URL hostname & resolved IPs (block loopback, private, link-local, multicast, reserved) and validate every redirect target manually (disable blind `follow_redirects`) |
| **Git URL option injection & `file://` clone risk** | `app/services/reference_library_service.py:598-629` | Passes unvalidated `clean_url` directly to `git clone --depth 1 <clean_url> <resolved>` without scheme check or `--` separator | **High** | Enforce `https://` or `http://` scheme (reject `file://`, `ext::`, `-` prefixes) and pass `--` before `clean_url` |
| **Unvalidated `settings.OLLAMA_HOST` update** | `app/routes/settings_routes.py:105-113` | `PATCH /api/settings/ollama` accepts any arbitrary string as `OLLAMA_HOST` without URL scheme validation | **Medium** | Validate `http://` or `https://` URL and positive integer timeout (`1..600`) |
| **`shell=True` in `host.py` clipboard helper** | `host.py:52-55` | `subprocess.Popen(["clip"], shell=True)` unnecessarily invokes a shell | **Low** | Remove `shell=True` (use `["clip"]` directly on Windows) |
| **`shell=True` in agent execution services** | `app/services/shell_service.py:523,534`, `app/services/workspace_service.py:1400` | Intentional for executing workspace/CMD commands, but relies on upstream approval/validation | **Medium** | Document & ensure `pwsh` path stays non-shell; keep existing approval/workspace gates intact (do NOT break execution) |
| **Hardcoded machine-specific paths** | `host.py:102-104`, `start.bat:14`, `app/core/config.py:20,57,80-84,105-106` | `E:\OllamaModels`, `E:\AI\references`, `C:\Users\win10\...` break portability on machines without `E:` or a different username | **Medium** | Respect env vars first (`os.environ.get("OLLAMA_MODELS")`, `REFERENCE_LIBRARY_DIR`), keep `E:` only as fallback if directory already exists or explicitly configured |
| **Broken `tunnel.bat` / `start.bat --tunnel` loop** | `tunnel.bat:1-3`, `start.bat:63` | `tunnel.bat` calls `HOST_CLANKER.bat`, which calls `host.py` (spawns a second startup check instead of just running `cloudflared`), and `start.bat` hardcodes `taskkill /F /IM ollama.exe` | **Medium** | Make `start.bat` and `host.py` safer & portable (check `OLLAMA_MODELS` env var before defaulting; avoid destructive `taskkill` of unrelated processes if possible) |
| **CORS `*` when bound to `0.0.0.0`** | `app/main.py:45-58` | Acceptable for intentional LAN access, but `start.bat` and `.env.example` default to `APP_HOST=0.0.0.0` | **Medium** | Default `.env.example` to `APP_HOST=127.0.0.1` with clear comment explaining opt-in `0.0.0.0` for LAN/mobile |

### D. Code Quality & Maintainability

| Finding | Location | Impact | Severity | Recommendation |
|---|---|---|---|---|
| **Duplicate `@router.get("/search")` endpoint (`F811`)** | `app/routes/reference_routes.py:85` and `:148` | Second route definition silently shadows/dead-codes the first function name | **Medium** | Remove duplicate definition (keep the single clean route) |
| **Unclosed file handle (`SIM115`)** | `app/services/bonsai_service.py:290` | Opens `bonsai_server.log` without context manager / explicit close on failure | **Low** | Document / close safely on `Popen` error |
| **Python `SyntaxWarning` (`W605`)** | `app/routes/reference_routes.py:69`, `app/services/reference_library_service.py:594` | Invalid escape sequences `\A`, `\<` in docstrings | **Low** | Use raw docstrings (`r"""..."""`) |
| **Duplicate `"from"` in stopwords (`B033`)** | `app/services/document_retrieval_service.py:46` | Minor lint defect | **Low** | Remove duplicate entry |
| **Unused `global active_notifications` (`PLW0602`)** | `app/routes/notification_routes.py:19`, `app/services/scheduler_service.py:20` | Minor lint defect | **Low** | Remove redundant `global` statements |
| **Ruff backlog across `app/`** | Whole `app/` directory | **2,356** total ruff hits: `592 UP006`, `492 UP045`, `428 BLE001`, `139 I001`, `105 S110`, `86 F401`, `65 DTZ003`, `49 PLW1510` | **Low–Medium** | Track as incremental debt — avoid giant noisy style diffs during this cleanup pass |
| **Monolithic modules** | `app/ai/tools.py` (2,323 LOC), `workspace_service.py` (2,073 LOC), `project_adapter_service.py` (1,472 LOC), `obsidian_vault_service.py` (1,446 LOC), `unified_orchestrator.py` (1,367 LOC), `frontend/assets/app.js` (10,228 LOC), `style.css` (6,119 LOC), `index.html` (2,937 LOC) | Hard to navigate and test in isolation | **Medium** | Document in `IMPROVEMENT_PLAN.md` for phased decomposition (do NOT rewrite during cleanup pass) |
| **Standalone SQLAlchemy mapper import order** | `app/models/agent_state.py` | Importing `runtime_routes` without `app.main` / `init_db` fails on `Project` relationship string | **Low** | Keep noted as debt; ensure tests import `app.main` or `init_db` |

### E. Baseline Test Suite (Before Cleanup)

Command: `venv\Scripts\python.exe -m pytest tests/ --ignore=tests/test_obsidian_brain_live_link.py -q --tb=line`  
Result: **`181 passed, 5 failed, 1 skipped, 221 warnings (47.96s)`**

Pre-existing failures:
1. `tests/test_clanker_ide_sprint_acceptance.py::test_03_actual_file_modification` — asserts `'Clanker IDE is finally working'` in external mutable sandbox `clanker-agent-sandbox/index.html`.
2. `tests/test_clanker_ide_sprint_acceptance.py::test_04_editor` — same external sandbox mutation.
3. `tests/test_clanker_ide_sprint_acceptance.py::test_07_live_preview` — same external sandbox mutation.
4. `tests/test_document_intelligence.py::test_11_delete_document_cleans_indexes_and_files` — `AssertionError: 6 != 1` (leftover rows in shared `data/clanker.db`).
5. `tests/test_performance_optimization.py::test_history_summarization_preserves_recent_and_compresses_old` — `AssertionError: 19 != 15` (`MAX_HISTORY` in `context_manager.py` changed from 12 to 16 without updating test).

### F. Documentation Drift (High)

`README.md` severely lags the real codebase:
- Wrong clone URL (`Clanker-My-shot-on-Jarvis-.git` instead of `https://github.com/ashmit751/Clanker.git`).
- Claims `"No cloud APIs"`, `"No arbitrary shell execution"`, `"No file writes or deletes"`, and lists Voice/Scheduled Tasks as "Future Roadmap" despite V2 DeepSeek Harness, MCP, `edge-tts`, `ddgs`, APScheduler timers, image-gen adapter, and IDE/terminal already existing.
- Recommends `APP_HOST=0.0.0.0` by default instead of loopback `127.0.0.1`.
- Missing `CONTRIBUTING.md`, `docs/engineering/ARCHITECTURE.md`, and `docs/engineering/DEVELOPMENT.md`.
- `.env.example` missing V2 runtime, Ollama tuning, and image-gen keys.

---

## 3. Architecture & Runtime Integrity Check

- **DeepSeek Harness (`@deepseek-ai/dsh@0.3.0-rc.4`)** is cleanly isolated under `runtime/dsh/` with its own `package.json` and `package-lock.json`.
- **`clanker-forge/`** is completely standalone (zero imports from `app/`).
- **No unsafe `eval()`, `exec()`, `pickle`, `yaml.load()`, or `verify=False`** detected anywhere in `app/`.
- **No real secrets** detected in tracked source files or `.env.example` (`.env` is gitignored).
- **No circular syntax errors** in `app/` (all 108 files parse cleanly via `ast.parse`).
