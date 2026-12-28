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
| Context assembly hook | Existing `app/services/context_assembly_service.py` (`assemble()` → `search_references()` with untrusted-data fencing) |
| Intelligence & analysis | `app/services/repo_intelligence.py` + upgraded `app/services/reference_library_service.py` |
| Obsidian Brain sync | Existing `obsidian_vault_service.create_note(..., folder="09 - References/Repositories")` + `brain/references/repositories/<name>.md` fallback (and note cleanup on removal) |
| HTTP API | Existing `/api/references/*` router in `app/routes/reference_routes.py` |
| MCP & DeepSeek Harness | 7 compact, UTF-8-safe tools in `app/runtime/clanker_mcp_server.py` & `app/routes/runtime_routes.py`, governed by `app/runtime/safe_tools.py` |
| Desktop & Mobile UI | Upgraded `#modal-reference-library` (`REPO LIBRARY`, `CODE SEARCH`, `BLUEPRINTS`), accessible via `/repos`, Minimal Mode settings popover, and Classic Mode |

## End-to-End Workflow

1. **Capture** — Validates `https://github.com/<owner>/<repo>` and optional branch/tag. Probes remote commit via `git ls-remote`. Prevents silent overwrite (`409 Conflict` unless `confirm_overwrite=true`).
2. **Import** — Shallow clone (`--depth 1 --single-branch`) into a staging directory with `-c core.hooksPath=/dev/null -c core.symlinks=false`, swapped atomically on success. Never executes repository code.
3. **Understand** — Static analysis extracts description, languages, frameworks, directory tree, entry points, dependencies, major modules, API routes, DB/schema files, env var **names only**, build/run instructions, reusable components, and SPDX license (`MIT`, `Apache-2.0`, `BSD-3-Clause`, `BSD-2-Clause`, `ISC`, `Unlicense`, `MPL-2.0`, `GPL-*`). Writes a structured Markdown intelligence note to Obsidian Brain (`09 - References/Repositories/<name>.md`).
4. **Index** — Chunks indexable text/code files (line-numbered, max 250 KB/file, max 450 files/repo) excluding VCS/build/cache directories, binaries, lockfiles, and sensitive files. Populates FTS5 BM25 index and 384-dim offline semantic vectors asynchronously (`ThreadPoolExecutor`) with live progress polling (`index_status`, `index_progress`).
5. **Reuse** — DeepSeek Harness invokes compact MCP tools on demand (never dumps full repos into context):
   - `capture_repository` (`CONTROLLED_WRITE`)
   - `list_captured_repositories` (`READ`)
   - `inspect_repository` (`READ` — compact summary sized for `8192`-token local models)
   - `search_repository` (`READ` — `hybrid`, `semantic`, `symbol`, `exact`; default `limit=3`, `1100`-char snippets)
   - `get_repository_file` (`READ` — default `max_lines=160`, secret-blocked, redacted, untrusted-fenced)
   - `refresh_repository` (`CONTROLLED_WRITE` — skips download/re-index when commit unchanged)
   - `remove_repository` (`PRIVILEGED_EXECUTION` — requires explicit `confirm=true`; force-removes Windows read-only `.git/objects/pack` files via `_rmtree_force`)

## Security & Reliability Controls

- **URL & Ref Hardening**: Only `https://github.com/<owner>/<repo>` allowed. Blocks SSRF hosts, `file://`, `ssh://`, `git://`, embedded URL credentials, query/fragment injection, and `--option` injection. Branch/tag names validated strictly.
- **Private Repo Auth**: Optional `GITHUB_TOKEN` in `.env` passed solely in memory via `http.https://github.com/.extraheader` (never written into `.git/config`, SQLite, frontend, or error output). Status endpoint exposes only boolean `github_token_configured`.
- **No Code Execution**: `git clone` disables hooks (`core.hooksPath=/dev/null`) and symlinks (`core.symlinks=false`). No install/build scripts run during capture.
- **Secret Blocking & Redaction**: `.env*`, `*.pem`, `*.key`, `*.pfx`, `*.p12`, `id_rsa*`, `credentials.*`, `secrets.*`, `*.sqlite*`, `*.db`, `.ssh/`, `.aws/` excluded from indexing **and** blocked on direct reads (`HTTP 403`). Token/key patterns (`ghp_*`, `github_pat_*`, `sk-*`, `AIza*`, `AKIA*`, private keys, password assignments) are redacted before returning content.
- **Prompt-Injection Defense**: Sanitizes `<TOOL_CALL>`, `<SYSTEM>`, `<assistant>`, and override phrases; wraps every MCP and `context_assembly_service` snippet inside `[UNTRUSTED_REPOSITORY_DATA ... ] ... [END_UNTRUSTED_REPOSITORY_DATA]`.
- **Path Traversal & Symlink Guards**: Rejects `..`, absolute paths, symlinks, and any resolved path escaping the repository root.
- **Windows Stdio Safety**: `clanker_mcp_server.py` reconfigures UTF-8 stdin/stdout, emits pure-ASCII JSON-RPC (`ensure_ascii=True`), and catches tool exceptions so non-ASCII characters never crash the MCP stdio pipe. `dsh_adapter.py` sets `PYTHONUTF8=1` and `PYTHONIOENCODING=utf-8`.
- **Windows Read-Only Cleanup**: `_rmtree_force()` clears read-only attributes on `.git/objects/pack/*` before deletion so removing cloned Git repositories never leaves orphaned directories on Windows.

## Known Limitations

- **Local 9B model context headroom in DSH (`8192` `num_ctx`)**: DeepSeek Harness's system prompt + eager MCP tool schemas occupy `~5,800–6,041` tokens before any repo output is read, leaving `~2,150` tokens for multi-file analysis and code generation. Increasing `OLLAMA_NUM_CTX` (e.g. `12288–16384`) or lazy-loading MCP tools will significantly improve multi-file agentic code generation quality.
- **Private GitHub repos**: Require user-configured `GITHUB_TOKEN` in `.env` (no OAuth device-flow UI yet).
- **Large monorepo cap**: Indexing caps at `450` files (`250 KB`/file) to keep SQLite indexing fast and bounded.
- **Embeddings**: Deterministic offline 384-dim feature-hashed embeddings (zero GPU); cross-lingual synonym matching requires a neural embedding model.
