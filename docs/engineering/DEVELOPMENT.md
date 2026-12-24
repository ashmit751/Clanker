# Clanker — Developer Guide

## Quick Setup

```bash
git clone https://github.com/ashmit751/Clanker.git
cd Clanker

python -m venv venv
venv\Scripts\activate
pip install -r requirements-dev.txt
npm --prefix runtime/dsh install
copy .env.example .env
```

## Running Locally

```bash
# Development server with auto-reload
set APP_DEBUG=true
python run.py

# Or standard production-like local run
python run.py
```

Logs stream to `logs/clanker.log`. Interactive OpenAPI docs are served at `http://127.0.0.1:7842/docs` when `APP_DEBUG=true`.

## Testing & Quality Checks

Tooling is configured in root `pyproject.toml` and `package.json`:

```bash
# Focused V2, runtime, security, and stability suite (no cloud keys needed)
venv\Scripts\python.exe -m pytest tests/test_v2_capabilities_integration.py tests/test_v2_phase1_runtime.py tests/test_security_and_cleanup.py tests/test_chat_message_controls.py tests/test_multiturn_stability.py tests/test_execution_first.py tests/test_unified_conversational_interface.py tests/test_agent_reliability.py

# Full suite (excludes live Obsidian integration test requiring local vault state)
venv\Scripts\python.exe -m pytest tests/ --ignore=tests/test_obsidian_brain_live_link.py

# Frontend JS syntax check
npm run check:frontend

# Ruff lint (high-signal rule set from pyproject.toml)
venv\Scripts\python.exe -m ruff check app/

# Optional type check
venv\Scripts\python.exe -m mypy app/runtime/ app/core/
```

## Adding a New MCP Tool to DeepSeek Harness

1. Add the compact tool schema to `TOOLS` in `app/runtime/clanker_mcp_server.py`.
2. Dispatch it inside `_execute_mcp_tool()` in `app/routes/runtime_routes.py`, reusing an existing Clanker service.
3. Classify the tool name in `app/runtime/safe_tools.py` (`READ_TOOLS` or `CONTROLLED_WRITE_TOOLS`; omit to keep it `PRIVILEGED_EXECUTION`).
4. Add unit tests in `tests/test_v2_capabilities_integration.py`.
5. Keep tool schemas concise so local 8B–9B models stay comfortably inside `OLLAMA_NUM_CTX=8192`.

## Known Pre-Existing Test Caveats

- `tests/test_clanker_ide_sprint_acceptance.py` (3 tests) reads an external mutable `clanker-agent-sandbox/index.html` file.
- `tests/test_document_intelligence.py::test_11_delete_document_cleans_indexes_and_files` expects a clean `data/clanker.db`.
- `tests/test_performance_optimization.py::test_history_summarization_preserves_recent_and_compresses_old` expects `MAX_HISTORY=12` (code currently retains 16 recent turns).
- Standalone scripts that import `app.routes.runtime_routes` without first importing `app.main` or calling `init_db()` can hit a SQLAlchemy mapper lookup error for `AgentTaskRecord.Project`.
