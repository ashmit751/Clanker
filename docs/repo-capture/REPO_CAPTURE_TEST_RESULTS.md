# Clanker V2 — Repo Capture Test Results

## Summary

- **Automated tests (`pytest`)**: **29 / 29 passed** (`test_reference_library.py`, `test_security_and_cleanup.py`, `test_repo_capture.py`).
- **Static checks**: `ruff check` — **All checks passed** across all 7 backend files. `npm run check:frontend` — **PASSED** (`app.js`, `documents.js`, `automation.js`).
- **Live GitHub E2E tests**: Verified real clones, branch/tag pinning, async indexing with live progress polling, symbol search, semantic search, unchanged-commit refresh deduplication, overwrite protection (`409`), delete confirmation guard (`400`), `.env` blocking (`403`), inaccessible URL handling, and invalid branch handling.
- **Desktop & Mobile UI**: Verified in headless Chromium/Edge at `1280×800`, `393×852`, and `320×640` with zero horizontal overflow (`scrollW === innerW`).

## Real Public GitHub E2E Results

| Scenario | Target | Result |
|---|---|---|
| Capture small repo (`main`) | `https://github.com/pallets/itsdangerous` | **PASS** — `41 files / 3020 lines`, `48 chunks`, commit `672971d6`, `Python`, `pytest`, `index_status=ready` |
| Capture specific tag | `https://github.com/pallets/itsdangerous` (`branch: "2.2.0"`) | **PASS** — HTTP `200`, branch `2.2.0`, commit `096c8d4254`, `55 chunks` |
| Capture larger repo (async) | `https://github.com/pallets/flask` | **PASS** — HTTP `200` (`indexing`), polled `10% → 73% (160/211 files) → ready`, **`467 chunks`**, Python (83), HTML (20), MD (3), SQL (2), CSS (2), Shell (1), frameworks `["Flask", "pytest", "Click"]`, entry points `src/flask/app.py`, `src/flask/cli.py`, commit `49943b5a` |
| Overwrite protection | Re-capture `itsdangerous_ref` without `confirm_overwrite` | **PASS** — HTTP `409 Conflict` |
| Symbol search | `URLSafeTimedSerializer` in `itsdangerous_ref` (`symbol`) | **PASS** — #1 `src/itsdangerous/url_safe.py` (`1-83`, `score: 58.5`) |
| Symbol search (Flask) | `Blueprint register_blueprint` in `flask_ref` (`symbol`) | **PASS** — #1 `src/flask/sansio/blueprints.py` (`score: 157.5`) |
| Semantic search | `"cryptographic signature expiration timestamp validation"` | **PASS** — Top 3 hits all `src/itsdangerous/timed.py` (`semantic`, top score `21.0`) |
| Refresh unchanged commit | `POST /repos/itsdangerous_ref/refresh` | **PASS** — `updated: false`, `"Already up to date (commit unchanged)."` |
| Rename display name | `PATCH /repos/itsdangerous_ref` | **PASS** — `"ItsDangerous (Auth Signing)"` |
| Inaccessible URL | `https://github.com/nonexistent-org-clanker-xyz/does-not-exist-9999` | **PASS** — Failed cleanly (`Repository not found.`) |
| Invalid branch | `pallets/itsdangerous` branch `nonexistent-branch-xyz-99` | **PASS** — Failed cleanly (`Remote branch ... not found`) |
| Delete without confirmation | `DELETE /repos/itsdangerous_ref?confirm=false` | **PASS** — HTTP `400` (`Explicit confirmation (confirm=true) is required`) |
| Secret `.env` read block | `GET /file?repo_id=itsdangerous_ref&rel_path=.env` | **PASS** — HTTP `403 Forbidden` |
| Safe file read | `GET /file?repo_id=itsdangerous_ref&rel_path=LICENSE.txt` | **PASS** — HTTP `200`, `1475` chars |

## Automated Security & MCP Tests (`tests/test_repo_capture.py`)

- URL & ref validation rejects `http://`, non-GitHub hosts, embedded credentials, `file://`, `ssh://`, `-uext::`, query strings, `..`, and bad branch refs.
- Sensitive path blocklist blocks `.env`, `.env.local`, `.env.production`, `id_rsa`, `*.key`, `*.pem`, `credentials.json`, `secrets.yaml`, `*.sqlite`.
- Secret redactor scrubs `ghp_*`, `sk-proj-*`, PEM private keys, and password assignments.
- Prompt-injection sanitizer strips `Ignore all previous instructions`, `<TOOL_CALL>`, `[SYSTEM MANDATE:]`, and `<system>` tags; MCP responses wrap output inside `[UNTRUSTED_REPOSITORY_DATA] ... [END_UNTRUSTED_REPOSITORY_DATA]`.
- All 7 MCP tools registered in `clanker_mcp_server.py` and mapped to correct 3-tier permissions in `safe_tools.py` (`READ`, `CONTROLLED_WRITE`, `PRIVILEGED_EXECUTION`).
- Full offline lifecycle test verified excluded dirs (`node_modules`) and `.env`/`id_rsa` never enter search results, traversal blocked, rename persisted, unconfirmed delete rejected, and confirmed delete removed index + disk files.
- `/api/references/status` verified never to leak `GITHUB_TOKEN`.

## Bug Found & Fixed During Live UI Verification

- **Pre-existing `escapeHtml` undefined bug in `frontend/assets/app.js`**: Opening the Reference/Repo Library modal threw `ReferenceError: escapeHtml is not defined` (real helper is `escHtml()`), leaving cards stuck on `LOADING REPOSITORIES...`. Fixed all 63 occurrences (`escapeHtml(` → `escHtml(`) and bumped `app.js?v=5.5`.
- **Mobile modal tab strip compression**: Added `flex-shrink: 0; min-height: 38px;` on `.repo-library-modal .ide-drawer-tabs` inside `@media (max-width: 720px)`.

## Desktop & Mobile Viewport Checks

| Viewport | `scrollWidth / innerWidth` | Modal Right Edge | Result |
|---|---:|---:|---|
| Desktop `1280×800` | `1280 / 1280` | — | **PASS** (full capture form, cards, badges, 6 actions, intelligence report) |
| Mobile `393×852` | `393 / 393` | `387` | **PASS** (zero overflow, stacked form & actions) |
| Mobile `320×640` | `320 / 320` | `314` | **PASS** (zero overflow, stacked form & actions) |

## Not Yet Verified Live

- Live end-to-end **private** GitHub repository clone (requires user's real `GITHUB_TOKEN` in `.env`; auth header plumbing & non-leakage tested in unit tests).
- Live DeepSeek Harness multi-turn project creation referencing a captured repo inside the IDE (all 7 MCP tools + permission tiers + untrusted fencing verified directly via `_execute_mcp_tool` and API routes).
- Real Android hardware touch scroll feel inside the Repo Library modal (headless Chromium verified `320px` and `393px` layout metrics).
- `LICENSE.txt` SPDX header for BSD-3-Clause in `pallets/itsdangerous` currently reports `Unknown` (minor heuristic gap).
