"""
Ollama health and model API routes.
"""
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from app.services.ollama_service import ollama_service, OllamaError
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
        "coder_model": getattr(settings, "OLLAMA_CODER_MODEL", "qwen2.5-coder:7b"),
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
        "coder_model": getattr(settings, "OLLAMA_CODER_MODEL", "qwen2.5-coder:7b"),
        "timeout": settings.OLLAMA_TIMEOUT,
    }
