# Clanker V2 — Merge Readiness Report (`feat/clanker-v2` → `main`)

> **Audit Date:** 2026-12-19  
> **Verdict:** **CONDITIONAL — Complete P0 items (`B1`–`B4`) before merging.** Do NOT merge while the stale server is untested, `/api/*` 404 masking is live, `0.0.0.0` exposes unauthenticated routes, and pytest shares live `data/clanker.db`.

---

## 1. Branch & Commit Divergence

| Item | Value |
|---|---|
| **Current branch** | `feat/clanker-v2` (`1f0d1ec`, synced with `origin/feat/clanker-v2`) |
| **Target branch** | `main` (`5366962`, synced with `origin/main`) |
| **Safety baseline tag** | `v1-baseline` → `5366962` (`main`) |
| **Other branches** | None |
| **Divergence (`main...HEAD`)** | **`0` behind, `3` ahead** (strict fast-forward ancestor!) |
| **Uncommitted changes** | None at audit start (`git status --short` clean). Audit creates only `docs/v2-release/*.md`. |
| **Commits ahead of `main`** | `0f68324` (`deep seek`), `92eb5a3` (`Create V2_IMPLEMENTATION_CHECKLIST.md`), `1f0d1ec` (`prompt`) |

---

## 2. Files Changed vs `main` (`22 files, +15,973 / -19`)

**Modified (7):**
- `.gitignore` (+3 lines: `runtime/dsh/node_modules/`, `config.local.*`)
- `app/ai/chat_engine.py` (execution-first task classification, polite-request fix, passive-tutorial retry)
- `app/core/config.py` (+8 lines: `V2_RUNTIME_ENABLED=False` and `DSH_*` settings)
- `app/main.py` (+7 lines: registers `runtime_routes`, stops DSH cleanly on shutdown)
- `app/routes/chat_routes.py` (+37 lines: opt-in `use_v2_runtime` SSE bridge)
- `app/routes/ollama_routes.py` (OpenAI-compatible `/api/ollama/v1/*` proxy routes with bearer auth)
- `app/services/unified_orchestrator.py` (execution-first fallback, `DEPLOY_OR_HOST`, storefront path, HTTP verify, `"page "` regex fix)

**Added (15):**
- `app/routes/runtime_routes.py`
- `app/runtime/__init__.py`
- `app/runtime/base.py`
- `app/runtime/dsh_adapter.py`
- `app/runtime/execution_policy.py`
- `app/runtime/router.py`
- `app/runtime/safe_tools.py`
- `app/services/ollama_proxy_service.py`
- `app/services/storefront_builder.py`
- `docs/v2-audit/V2_IMPLEMENTATION_CHECKLIST.md`
- `runtime/dsh/clanker.cordis.patch.yml`
- `runtime/dsh/package.json`
- `runtime/dsh/package-lock.json` (11,354 lines)
- `tests/test_execution_first.py`
- `tests/test_v2_phase1_runtime.py`

**Deleted:** None (`0` files removed).

---

## 3. Potential Conflicts

- **Git merge conflicts:** **None.** `main` has `0` commits since branching at `5366962`.
- **Behavioral conflicts / risks:**
  - `app/core/config.py`: `V2_RUNTIME_ENABLED` defaults to `False`, so V1 chat remains the safe default after merging.
  - `app/services/unified_orchestrator.py`: New execution-first fallback intercepts broad `CREATE`/`MODIFY`/`EXECUTE` prompts that previously fell through to `GENERAL_CHAT` (verified compatible with all 8 `test_unified_conversational_interface.py` tests).
  - `runtime/dsh/node_modules/`: Gitignored. Anyone cloning `main` after merge must run `npm --prefix runtime/dsh ci --engine-strict=false` to use the optional DSH runtime (V1 runs without it).
  - `app/main.py`: Currently masks missing `/api/*` paths with `200 index.html` (must fix as Task `B2` before merge).

---

## 4. Uncommitted Work & Local Data State

- **Uncommitted code:** None (working tree clean before creating these 4 docs under `docs/v2-release/`).
- **Local data snapshot (ignored by git):**
  - Pre-V2 backup already exists at `data/backups/v1-pre-v2/` (`.env`, `active_workspace.json`, `clanker.db`, `-shm`, `-wal`).
  - Live `data/clanker.db` currently has `24` tables including `124` conversations (`840` messages), `205` projects, `33` workflows, `1` credential, `3` documents (`7` chunks + FTS5), `5` memories, `2` structured memories, `24` reminders, `10` tasks, `3` scheduled posts.
  - **Note:** Pytest polluted `data/clanker.db` with synthetic rows (e.g. `ExecFirst DeployFail`, extra doc chunks causing `test_11` `6 != 1`). Take a fresh backup before any cleanup!

---

## 5. Data Migration Requirements

- **Database schema migrations:** **None required.** V2 Phase 1 + Execution-First added **zero** new SQLAlchemy models or columns to `data/clanker.db`. DSH stores its own session transcripts separately under `data/dsh_home/sessions/` (gitignored).
- **Environment variables:** Existing `.env` files continue to work unchanged (all new `V2_*` and `DSH_*` settings have safe defaults in `app/core/config.py`).
- **One-time post-merge optional setup:** Only needed if enabling `V2_RUNTIME_ENABLED=true`:
  ```powershell
  npm --prefix runtime/dsh ci --engine-strict=false
  ```

---

## 6. Recommended Merge Strategy

1. Complete P0 release tasks `B1`–`B4` on `feat/clanker-v2` (and commit `docs/v2-release/`).
2. Confirm full green test suite against the isolated temp test DB (`conftest.py`).
3. Create a fresh backup of `data/clanker.db` and `.env` to `data/backups/pre-v2-merge/`.
4. Merge with `--no-ff` so V2 history stays grouped and cleanly revertible:
   ```powershell
   git checkout main
   git merge --no-ff feat/clanker-v2 -m "Release Clanker V2 (DSH Core Runtime + Execution-First)"
   git tag v2.0.0
   ```
5. Push `main` and tag `v2.0.0` only after final smoke verification on `main`.
6. Keep `feat/clanker-v2` intact until `v2.0.0` runs cleanly in daily use, then branch `feat/clanker-v2.1-mcp` for deferred Phase 2–6 items.

---

## 7. Rollback Considerations

- **Instant runtime toggle (no git revert needed):** Keep or set `V2_RUNTIME_ENABLED=false` in `.env` and restart `run.py` — Clanker immediately runs the V1 pipeline while keeping execution-first safeguards and zero schema risk.
- **Full git rollback:** Tag `v1-baseline` (`5366962`) marks the exact pre-V2 commit. Reverting the `--no-ff` merge commit (`git revert -m 1 <merge-sha>`) cleanly restores V1 without rewriting history.
- **Data rollback:** Restore `data/backups/v1-pre-v2/` (or `pre-v2-merge/`) back to `data/` if DB cleanup ever goes wrong.
- **DSH runtime isolation:** Removing `runtime/dsh/node_modules/` and `data/dsh_home/` does not affect any V1 feature, conversation, Obsidian Vault note, or document index.
