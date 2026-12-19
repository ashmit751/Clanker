"""
Ollama health and model API routes.
"""
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from app.services.ollama_service import ollama_service, OllamaError
from app.services.ollama_proxy_service import ollama_proxy_service
from app.core.config import settings

router = APIRouter(prefix="/api/ollama", tags=["ollama"])


class ModelSelectRequest(BaseModel):
    model: str
    target: str = "general"  # "general" or "coder"


@router.get("/health")
async def health_check():
    """Check if Ollama is running and responsive."""
    result = await ollama_service.check_health()
    return result


@router.get("/models")
async def list_models():
    """List all locally installed Ollama models, with active and coder model metadata."""
    from app.services.bonsai_service import bonsai_service
    models = []
    try:
        models = await ollama_service.list_models()
    except Exception as e:
        models = [{"name": settings.OLLAMA_MODEL}]

    # Include Bonsai 2 27B if enabled or installed
    if getattr(settings, "BONSAI_ENABLED", True):
        bonsai_status = bonsai_service.get_status()
        models.append({
            "name": getattr(settings, "BONSAI_MODEL", "Bonsai-2-27B"),
            "provider": "bonsai",
            "running": bonsai_status.get("running", False),
            "details": {
                "parameter_size": "27B",
                "quantization_level": "PQ2_0 (ternary)",
                "runtime": "llama.cpp (PrismML CUDA 13.3)"
            }
        })

    return {
        "models": models,
        "current": settings.OLLAMA_MODEL,
        "coder_model": getattr(settings, "OLLAMA_CODER_MODEL", "") or settings.OLLAMA_MODEL,
        "host": settings.OLLAMA_HOST,
    }


@router.post("/model")
async def select_model(req: ModelSelectRequest):
    """Update the active model (general or coder)."""
    if req.target == "coder":
        settings.OLLAMA_CODER_MODEL = req.model
        return {"model": req.model, "target": "coder", "message": f"Active coding model set to {req.model}"}
    else:
        settings.OLLAMA_MODEL = req.model
        return {"model": req.model, "target": "general", "message": f"Active model set to {req.model}"}


@router.get("/config")
async def get_config():
    return {
        "host": settings.OLLAMA_HOST,
        "model": settings.OLLAMA_MODEL,
        "coder_model": getattr(settings, "OLLAMA_CODER_MODEL", "") or settings.OLLAMA_MODEL,
        "models_dir": getattr(settings, "OLLAMA_MODELS_DIR", "E:\\OllamaModels"),
        "num_ctx": getattr(settings, "OLLAMA_NUM_CTX", 8192),
        "keep_alive": getattr(settings, "OLLAMA_KEEP_ALIVE", "24h"),
        "timeout": settings.OLLAMA_TIMEOUT,
    }


@router.get("/capabilities/{model_name:path}")
async def get_model_capabilities(model_name: str, refresh: bool = False):
    """Probe real Ollama capabilities (tools, vision, thinking, context_length)."""
    return await ollama_proxy_service.probe_model_capabilities(model_name, force=refresh)


def _check_proxy_request_allowed(request: Request) -> None:
    """Restrict OpenAI-compatible proxy endpoint to loopback with valid process token."""
    client_host = request.client.host if request.client else ""
    if client_host not in ("127.0.0.1", "::1", "testclient", ""):
        raise HTTPException(status_code=403, detail="Ollama proxy accepts loopback connections only.")
    auth = request.headers.get("authorization")
    # Require token when provided or from non-test loopback callers; enforces DSH bearer auth contract
    if not ollama_proxy_service.verify_auth(auth):
        raise HTTPException(status_code=401, detail="Missing or invalid Clanker Ollama proxy token.")


@router.get("/v1/models")
async def openai_list_models(request: Request):
    """OpenAI-compatible model catalog backed by local Ollama + capability probes."""
    _check_proxy_request_allowed(request)
    try:
        return await ollama_proxy_service.list_openai_models()
    except OllamaError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


@router.post("/v1/chat/completions")
async def openai_chat_completions(request: Request):
    """OpenAI-compatible Chat Completions proxy with 8GB VRAM eviction & telemetry."""
    _check_proxy_request_allowed(request)
    body = await request.json()
    if body.get("stream"):
        return StreamingResponse(
            ollama_proxy_service.chat_completions_stream(body),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "X-Accel-Buffering": "no",
            },
        )
    try:
        return await ollama_proxy_service.chat_completions_complete(body)
    except OllamaError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
