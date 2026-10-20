"""
API routes for Clanker Three-Step Local AI Model Setup & Hardware Inspection.
"""
import json
from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from typing import Optional

from app.services.hardware_service import hardware_service
from app.services.model_catalogue_service import model_catalogue_service
from app.services.model_setup_service import model_setup_service
from app.core.logging import get_logger

logger = get_logger(__name__)

router = APIRouter(prefix="/api/setup", tags=["setup"])


class PullModelRequest(BaseModel):
    model: str
    drive_path: Optional[str] = None


class CancelPullRequest(BaseModel):
    model: str


class ConnectModelRequest(BaseModel):
    model: str


class SetStorageDirRequest(BaseModel):
    storage_path: str


@router.get("/scan-hardware")
def scan_hardware():
    """
    Step 1: Scan local PC hardware (CPU, RAM, GPU/VRAM, Drives, Ollama).
    Returns verified hardware profile without requiring administrator permissions.
    """
    try:
        return hardware_service.get_system_summary()
    except Exception as e:
        logger.error(f"Hardware scan error: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to scan hardware: {e}")


@router.get("/recommendations")
def get_recommendations():
    """
    Step 1: Resource-aware model recommendations based on detected hardware.
    Returns featured models categorized by best coding, overall, reasoning, fastest, and advanced.
    """
    try:
        summary = hardware_service.get_system_summary()
        return model_catalogue_service.recommend_models(summary)
    except Exception as e:
        logger.error(f"Model recommendation error: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to evaluate recommendations: {e}")


@router.get("/drives")
def get_drives():
    """
    Step 2: Inspect storage drives and current Ollama model directory.
    """
    try:
        drives = hardware_service.detect_drives()
        ollama_info = hardware_service.detect_ollama()
        return {
            "drives": drives,
            "ollama_models_dir": ollama_info.get("models_dir"),
            "ollama_running": ollama_info.get("running", False),
        }
    except Exception as e:
        logger.error(f"Drive detection error: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to list drives: {e}")


@router.post("/set-storage-dir")
def set_storage_dir(req: SetStorageDirRequest):
    """
    Step 2: Configure and persist OLLAMA_MODELS storage directory.
    Validates drive and folder path, creates folder if needed, tests write permission,
    and updates Windows user environment variable OLLAMA_MODELS as well as current process env.
    """
    import os
    import subprocess
    import platform
    from pathlib import Path

    raw_path = req.storage_path.strip()
    if not raw_path:
        raise HTTPException(status_code=400, detail="Storage path cannot be empty.")

    target = Path(raw_path).resolve()
    try:
        target.mkdir(parents=True, exist_ok=True)
        # Test write permission with probe file
        test_file = target / ".clanker_probe"
        test_file.touch(exist_ok=True)
        test_file.unlink(missing_ok=True)
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Cannot write to path '{target}': {e}")

    # Set process environment
    os.environ["OLLAMA_MODELS"] = str(target)

    # Persist to Windows User environment
    if platform.system().lower() == "windows":
        try:
            escaped_path = str(target).replace("'", "''")
            cmd = ["powershell", "-NoProfile", "-Command", f"[Environment]::SetEnvironmentVariable('OLLAMA_MODELS', '{escaped_path}', 'User')"]
            subprocess.run(cmd, capture_output=True, text=True, timeout=5)
        except Exception as e:
            logger.warning(f"Could not persist OLLAMA_MODELS to Windows user env: {e}")

    return {
        "success": True,
        "storage_path": str(target),
        "message": f"Ollama storage directory configured to {target}",
    }


@router.post("/pull-stream")
async def pull_model_stream(req: PullModelRequest):
    """
    Step 2: Stream model pull progress via Server-Sent Events (SSE).
    Provides exact byte counts, completion percentage, and transfer speed.
    """
    async def event_generator():
        try:
            async for update in model_setup_service.stream_pull_model(req.model, req.drive_path):
                yield f"data: {json.dumps(update)}\n\n"
        except Exception as e:
            logger.error(f"Error in pull event generator: {e}")
            yield f"data: {json.dumps({'status': 'error', 'error': str(e), 'done': True})}\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/cancel-pull")
def cancel_pull(req: CancelPullRequest):
    """Cancel an active model pull."""
    cancelled = model_setup_service.cancel_download(req.model)
    return {"cancelled": cancelled, "model": req.model}


@router.post("/connect-model")
async def connect_model(req: ConnectModelRequest):
    """
    Step 3: Connect model, persist in settings and .env, execute a real inference test request,
    and verify GPU acceleration.
    """
    try:
        result = await model_setup_service.connect_and_verify_model(req.model)
        if not result.get("connected"):
            raise HTTPException(status_code=400, detail=result.get("message", "Model connection failed."))
        return result
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Connection verification error: {e}")
        raise HTTPException(status_code=500, detail=str(e))
