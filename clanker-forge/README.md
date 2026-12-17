# Clanker Forge

A local-first wrapper around **Ollama** that improves small local models (like `qwen3:8b`) through:

1. **Curated Repository RAG (`repos.yaml`)**: Shallow-clones permissively licensed repos into `./data/repos`, splits source code and Markdown into clean chunks, embeds batches locally with `nomic-embed-text` into **ChromaDB**, and retrieves patterns via **hybrid vector + BM25 RRF** with source & license citations.
2. **6-Stage Step-by-Step Pipeline**: Runs `CLASSIFY -> RETRIEVE -> PLAN (validated JSON) -> EXECUTE -> VERIFY (sandbox syntax/lint/type/test checks + up to 2 fix retries) -> ASSEMBLE` with real-time progress events and token streaming.
3. **OpenAI-Compatible Endpoint (`/v1/chat/completions`)**: Connect the existing Clanker UI or any OpenAI SDK directly to `http://127.0.0.1:8420/v1`.
4. **Role Modelfiles & Automated Eval Harness**: Generates `forge-coder`, `forge-explainer`, and `forge-planner` Modelfiles from plain Markdown prompts and evaluates `--with-rag` vs `--without-rag`.

---

## Setup

### 1. Install Ollama & Pull Local Models
```bash
ollama pull qwen3:8b
ollama pull nomic-embed-text
```

### 2. Install Clanker Forge
```bash
cd clanker-forge
pip install -e ".[dev]"
```

### 3. Clone & Index Curated Repositories
Edit `repos.yaml` as desired, then clone and index locally:
```bash
forge repos list
forge repos update
forge index
```

### 4. Build Role Modelfiles (Optional Custom Roles)
```bash
forge build --base qwen3:8b
```

---

## Usage

### Run Prompts via CLI
```bash
# Full 6-stage grounded pipeline (Classify -> Retrieve -> Plan -> Execute -> Verify -> Assemble)
forge ask "Write a FastAPI POST /items endpoint with Pydantic v2 validation and pytest tests"

# Fast single-pass mode with RAG (skips PLAN and VERIFY)
forge ask "Explain FastAPI yield dependencies cleanly" --fast

# Disable retrieval
forge ask "Summarize SOLID principles" --no-rag
```

### Manage Repos
```bash
forge repos add https://github.com/fastapi/fastapi --name fastapi --license MIT --tag python --tag api-design --include fastapi
forge repos remove fastapi
forge repos update
forge index --force
```

### Start OpenAI-Compatible API Server
```bash
forge serve --host 127.0.0.1 --port 8420
```
Point any OpenAI-compatible client at `http://127.0.0.1:8420/v1` with model:
- `clanker-forge` (full 6-stage verified pipeline)
- `clanker-forge-fast` (fast RAG single-pass)
- or any local Ollama model name (`qwen3:8b`).

### Run Starter Evaluations
```bash
forge eval --model qwen3:8b --with-rag --without-rag
```
Detailed run logs (`prompt`, retrieved chunks, plan JSON, step verdicts, and final answer) are saved under `./data/runs/`.
