# Clanker 2.0 Architecture Conventions

## Clean Separation of Responsibilities
1. **API Layer (`app/routes/` & `app/api/`)**:
   - Thin request handling, request/response validation via Pydantic schemas, HTTP status codes, and error formatting.
   - No direct database mutations or long-running execution loops inside route handlers.

2. **Service Layer (`app/services/`)**:
   - Encapsulates business logic, file system operations, process execution, and workspace orchestration.
   - Singleton service instances (`workspace_service`, `codex_service`, `n8n_service`, `ollama_service`, `reference_service`).

3. **Integrations Layer (`app/integrations/` / services)**:
   - Dedicated wrappers for external engines:
     - `Codex CLI`: Managed execution with Responses API translation bridge and workspace boundaries.
     - `Ollama`: Local inference, model lifecycle, VRAM monitoring, and health checks.
     - `n8n`: Local automation workflows, webhook triggers, and execution tracking.

4. **Reference Library (`E:\AI\references/`)**:
   - Isolated external reference repositories organized by category.
   - Dedicated indexing and metadata storage in SQLite / JSON without polluting Clanker application source.

