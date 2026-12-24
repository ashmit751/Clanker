# Contributing to Clanker

Thank you for contributing to Clanker.

## Core Principles

1. **Preserve DeepSeek Harness as the primary runtime** — add domain capabilities through `app/runtime/clanker_mcp_server.py` or focused adapters rather than introducing a second competing agent loop.
2. **Keep changes minimal and verifiable** — avoid unrelated refactors or UI redesigns inside bug-fix PRs.
3. **Never commit secrets, local data, or generated binaries** — `.env`, `data/`, `logs/`, `node_modules/`, `scratch/`, `.clanker/`, `*.lnk`, and `tools/*.exe` are gitignored.
4. **Be honest about verification** — report exact commands run and actual results; do not silence failing tests or fake missing providers.

## Setup

```bash
python -m venv venv
venv\Scripts\activate
pip install -r requirements-dev.txt
npm --prefix runtime/dsh install
copy .env.example .env
```

## Before Submitting Changes

1. Run relevant backend tests:
   ```bash
   venv\Scripts\python.exe -m pytest tests/test_v2_capabilities_integration.py tests/test_v2_phase1_runtime.py tests/test_security_and_cleanup.py
   ```
2. Run frontend syntax checks if you touched `frontend/assets/*.js`:
   ```bash
   npm run check:frontend
   ```
3. Run Ruff on modified Python files:
   ```bash
   venv\Scripts\python.exe -m ruff check <changed-files>
   ```
4. Verify no credentials, absolute machine-specific paths, or untracked junk entered `git diff`.

## Security Guidelines

- Validate external URLs against SSRF (use `_validate_public_url` in `app/services/web_search_service.py`).
- Validate filesystem paths with `.resolve().is_relative_to(allowed_root)`.
- Never pass unvalidated user input to `subprocess` with `shell=True`.
- Classify every new MCP or Harness tool in `app/runtime/safe_tools.py` (unknown tools default to `PRIVILEGED_EXECUTION`).
