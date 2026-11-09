# Clanker 2.0 Backend Conventions

## 1. FastAPI Route Architecture
- All endpoints must declare standard Pydantic models for request bodies and response schemas.
- Consistent error payloads: `{"detail": "..."}` or `{"error": "...", "status_code": ...}`.
- Async endpoints for non-blocking I/O and process streaming (`StreamingResponse`).

## 2. Process & Workspace Safety
- Strict path canonicalization with `.resolve()`.
- Explicit prevention of root drive modifications (`C:\`, `E:\`, `/`).
- Subprocess timeout guards and clean termination handling.
- Background process tracking with registered PIDs and port listeners.

