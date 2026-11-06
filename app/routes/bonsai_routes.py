"""
Bonsai 2 routes for Clanker.
Provides model metadata, status, GPU metrics, and control for the local Bonsai 2 27B runtime.
"""
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from typing import Optional

from app.core.config import settings
from app.services.bonsai_service import bonsai_service

router = APIRouter(prefix="/api/bonsai", tags=["bonsai"])


class BonsaiServerStartRequest(BaseModel):
    context_length: Optional[int] = 8192
    port: Optional[int] = 8080


@router.get("/status")
def get_bonsai_status():
    """Retrieve full status, GPU utilization, parameter count, and loading status of Bonsai 2."""
    return bonsai_service.get_status()


@router.get("/health")
async def get_bonsai_health():
    """Asynchronous health check of the Bonsai 2 llama-server runtime."""
    return await bonsai_service.check_health()


@router.post("/start")
def start_bonsai_server(req: BonsaiServerStartRequest):
    """Start local llama-server running Bonsai 2 27B in background."""
    success = bonsai_service.start_server(
        port=req.port or 8080,
        context_length=req.context_length or 8192,
    )
    if not success:
        raise HTTPException(status_code=500, detail="Failed to start Bonsai 2 server process.")
    return {"success": True, "message": "Bonsai 2 server launch initiated.", "status": bonsai_service.get_status()}


@router.post("/stop")
def stop_bonsai_server():
    """Stop the local llama-server running Bonsai 2."""
    stopped = bonsai_service.stop_server()
    return {"success": stopped, "message": "Bonsai 2 server stopped.", "status": bonsai_service.get_status()}

