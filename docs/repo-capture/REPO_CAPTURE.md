# Clanker V2 — GitHub Repo Capture & Intelligence

## Overview

Repo Capture turns public (and explicitly authenticated private) GitHub repositories into reusable, searchable, security-hardened local engineering references integrated directly into Clanker's existing architecture — **without** introducing any competing agent framework, database, vector store, or additional AI model.

## Architecture & Reused Systems

| Responsibility | Reused System / Module |
|---|---|
| Cloned repository storage | `E:\AI\references\<category>\<repo_name>` via `settings.get_reference_library_dir()` (fallback `data/reference_library`) |
| Metadata & search index | Existing SQLite DB `data/reference_library_index.db` (`reference_repos`, `reference_snippets`, `reference_snippets_fts` FTS5) |
| Semantic vector embeddings | Existing `compute_local_embedding()` & `cosine_similarity()` (384-dim offline signed feature hashing, zero GPU) from `app/services/document_retrieval_service.py` |
| Prompt-injection sanitization | Existing `sanitize_untrusted_text()` from `app/services/document_retrieval_service.py` + `sanitize_for_ai()` + explicit untrusted data fencing |
| Intelligence & analysis | New helper module `app/services/repo_intelligence.py` + upgraded `app/services/reference_library_service.py` |
| Obsidian Brain sync | Existing `obsidian_vault_service` (`04 - References/Repositories/<name>.md`) + `brain/references/repositories/<name>.md` fallback |
| HTTP API | Existing `/api/references/*` router in `app/routes/reference_routes.py` |
| MCP & DeepSeek Harness | 7 tools exposed via `app/runtime/clanker_mcp_server.py` & `app/routes/runtime_routes.py`, governed by `app/runtime/safe_tools.py` |
| Desktop & Mobile UI | Upgraded `#modal-reference-library` (`REPO LIBRARY`, `CODE SEARCH`, `BLUEPRINTS`), accessible via `/repos` slash command, Minimal Mode settings popover, and Classic Mode |

## End-to-End Workflow

1. **Capture** — Validate `https://github.com/<owner>/<repo>` and optional branch/tag. Probe remote commit via `git ls-remote`. Prevent silent overwrite (`409 Conflict` unless `confirm_overwrite=true`).
2. **Import** — Shallow clone (`--depth 1 --single-branch`) into a staging directory using `-c core.hooksPath=/dev/null -c core.symlinks=false` and move atomically on success. Never executes repository code.
3. **Understand** — Static analysis extracts description, languages, frameworks, directory tree, entry points, dependencies, major modules, API routes, DB/schema files, env var **names only**, build/run instructions, reusable components, and license metadata. Writes a Markdown report to Obsidian Brain.
4. **Index** — Chunks indexable text/code files (line-numbered, max 250 KB/file, max 450 files/repo) excluding VCS/build/cache directories, binaries, lockfiles, and sensitive files. Builds both FTS5 BM25 index and 384-dim offline semantic vectors asynchronously (`ThreadPoolExecutor`) with live progress polling (`index_status`, `index_progress`).
5. **Reuse** — DeepSeek Harness invokes MCP tools on demand (never dumps full repositories into context):
   - `capture_repository` (`CONTROLLED_WRITE`)
   - `list_captured_repositories` (`READ`)
   - `inspect_repository` (`READ`)
   - `search_repository` (`READ` — modes: `hybrid`, `semantic`, `symbol`, `exact`)
   - `get_repository_file` (`READ` — secret-blocked, redacted, untrusted-fenced)
   - `refresh_repository` (`CONTROLLED_WRITE` — skips download/re-index when commit unchanged)
   - `remove_repository` (`PRIVILEGED_EXECUTION` — requires explicit `confirm=true`)

## Security Controls

- **URL & Ref Hardening**: Only `https://github.com/<owner>/<repo>` allowed. Blocks SSRF hosts, `file://`, `ssh://`, `git://`, embedded URL credentials, query/fragment injection, and `--option` injection. Branch/tag names validated strictly.
- **Private Repo Auth**: Optional `GITHUB_TOKEN` in `.env` passed solely in memory via `http.https://github.com/.extraheader` (never written into `.git/config`, SQLite, frontend, or error output). Status endpoint exposes only boolean `github_token_configured`.
- **No Code Execution**: `git clone` disables hooks (`core.hooksPath=/dev/null`) and symlinks (`core.symlinks=false`). No build/install scripts ever run during capture.
- **Secret Blocking & Redaction**: `.env*`, `*.pem`, `*.key`, `*.pfx`, `*.p12`, `id_rsa*`, `credentials.*`, `secrets.*`, `*.sqlite*`, `*.db`, `.ssh/`, `.aws/` are excluded from indexing **and** blocked on direct file reads (`HTTP 403`). Common token/key patterns (`ghp_*`, `github_pat_*`, `sk-*`, `AIza*`, `AKIA*`, private keys, password assignments) are redacted before returning content.
- **Prompt-Injection Defense**: Sanitizes `<TOOL_CALL>`, `<SYSTEM>`, `<assistant>`, and override phrases inside READMEs/comments/code, and wraps every MCP output inside `[UNTRUSTED_REPOSITORY_DATA ... ] ... [END_UNTRUSTED_REPOSITORY_DATA]`.
- **Path Traversal & Symlink Guards**: Rejects `..`, absolute paths, symlinks, and any resolved path escaping the repository root.
- **Destructive Action Confirmation**: Silent overwrite rejected (`409`); deletion requires explicit `confirm=true` (`400` otherwise).

## API Endpoints (`/api/references`)

- `GET /status` — library root, repo/blueprint counts, `github_token_configured` boolean (never token value)
- `GET /repos?search=&language=&category=` — list captured repositories
- `POST /repos/add` — capture GitHub repo (`git_url`, `branch`, `description`, `custom_name`, `category`, `confirm_overwrite`, `async_index`)
- `GET /repos/{repo_id}` — full intelligence report, file list, live indexing status/progress
- `PATCH /repos/{repo_id}` — rename local `display_name` and optional `purpose`
- `POST /repos/{repo_id}/refresh?force_reindex=` — check remote commit hash & update incrementally
- `POST /repos/{repo_id}/reindex` — force local re-indexing & report rebuild
- `DELETE /repos/{repo_id}?delete_files=true&confirm=true` — remove capture with confirmation
- `GET /search?q=&repo=&language=&framework=&category=&search_mode=hybrid&limit=6` — hybrid/semantic/symbol/exact search
- `GET /file?repo_id=&rel_path=&max_lines=250` — safe secret-redacted file read
- Blueprints endpoints (`/blueprints`, `/blueprints/{id}`, `/blueprints/import`) preserved intact.

## Known Limitations

- Private GitHub repository access relies on configuring `GITHUB_TOKEN` in `.env` (no OAuth device-flow UI yet).
- Repositories with >450 indexable files are capped to keep local SQLite indexing fast and bounded.
- Semantic search uses deterministic offline 384-dim feature-hashed embeddings (zero GPU, fast, good lexical/concept overlap); deep cross-lingual synonym matching would require an external embedding model.
- BSD-3-Clause files named `LICENSE.txt` using slightly non-standard header wording may currently report `Unknown` SPDX until header heuristics are expanded.
