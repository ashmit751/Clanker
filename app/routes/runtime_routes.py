"""
Clanker V2 Agent Runtime Gateway Routes (`/api/runtime`).

Exposes isolated DeepSeek Harness lifecycle, capability-aware model selection,
SSE session streaming, cancellation, and explicit human-approval resolution.
"""
from __future__ import annotations

import json
import uuid
from typing import Literal, Optional

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.core.config import settings
from app.core.logging import get_logger
from app.runtime.base import ApprovalOutcome
from app.runtime.dsh_adapter import dsh_runtime_adapter
from app.runtime.execution_policy import classify_task, probe_deployment_capabilities
from app.runtime.router import TaskRole, model_router
from app.runtime.safe_tools import get_system_snapshot
from app.services.ollama_proxy_service import ollama_proxy_service
from app.services.ollama_service import ollama_service

logger = get_logger(__name__)

router = APIRouter(prefix="/api/runtime", tags=["runtime"])


class RuntimeChatRequest(BaseModel):
    prompt: str = Field(..., min_length=1)
    model: Optional[str] = None
    task_role: TaskRole = "general"
    cwd: Optional[str] = None
    permission_mode: Literal["read-only", "workspace-write", "danger-full-access"] = "workspace-write"
    time_zone: Optional[str] = None


class RuntimeModelSelectRequest(BaseModel):
    model: str = Field(..., min_length=1)
    role: Literal["general", "coder"] = "general"


class ApprovalActionRequest(BaseModel):
    outcome: ApprovalOutcome


class TaskClassifyRequest(BaseModel):
    prompt: str = Field(..., min_length=1)
    has_active_workspace: bool = False
    has_attached_docs: bool = False


@router.get("/health")
async def get_runtime_health():
    """Return combined status of the V2 Agent Runtime, Ollama, and active model."""
    rt_health = await dsh_runtime_adapter.health()
    ollama_health = await ollama_service.check_health()
    return {
        "v2_enabled": bool(getattr(settings, "V2_RUNTIME_ENABLED", False)),
        "runtime": rt_health.to_dict(),
        "ollama": ollama_health,
        "models_dir": getattr(settings, "OLLAMA_MODELS_DIR", "E:\\OllamaModels"),
        "default_model": settings.OLLAMA_MODEL,
        "coder_model": settings.OLLAMA_CODER_MODEL,
    }


@router.get("/models")
async def list_runtime_models():
    """Discover installed Ollama models enriched with verified tool/vision/thinking flags."""
    try:
        catalog = await ollama_proxy_service.list_openai_models()
        return {
            "models": catalog["data"],
            "default_model": settings.OLLAMA_MODEL,
            "coder_model": settings.OLLAMA_CODER_MODEL,
        }
    except Exception as exc:
        return {
            "models": [],
            "default_model": settings.OLLAMA_MODEL,
            "coder_model": settings.OLLAMA_CODER_MODEL,
            "error": str(exc),
        }


@router.post("/model")
async def select_runtime_model(req: RuntimeModelSelectRequest):
    """Select active general or coding model with capability inspection."""
    caps = await ollama_proxy_service.probe_model_capabilities(req.model)
    if req.role == "coder":
        settings.OLLAMA_CODER_MODEL = req.model
    else:
        settings.OLLAMA_MODEL = req.model
    return {
        "model": req.model,
        "role": req.role,
        "capabilities": caps,
        "tool_capable": bool(caps.get("tools")),
    }


@router.post("/route")
async def route_model_for_task(
    task_role: TaskRole = "general",
    requested_model: Optional[str] = None,
    require_tools: bool = False,
):
    """Preview capability-aware model selection for a given task role."""
    return await model_router.route(
        task_role=task_role,
        requested_model=requested_model,
        require_tools=require_tools,
    )


@router.post("/start")
async def start_runtime(cwd: Optional[str] = None, model: Optional[str] = None):
    """Explicitly warm up the persistent DeepSeek Harness runtime process."""
    ok = await dsh_runtime_adapter.start(cwd=cwd, model=model)
    health = await dsh_runtime_adapter.health()
    if not ok:
        raise HTTPException(status_code=503, detail=health.error or "Failed to start DeepSeek Harness.")
    return {"started": True, "runtime": health.to_dict()}


@router.post("/stop")
async def stop_runtime():
    """Gracefully stop the persistent DeepSeek Harness runtime process."""
    await dsh_runtime_adapter.stop()
    return {"stopped": True}


@router.get("/safe-tools/workspace-snapshot")
def safe_workspace_snapshot(workspace_path: Optional[str] = None):
    """Phase 1 READ-tier safe tool endpoint exposing redacted workspace snapshot."""
    return get_system_snapshot(workspace_path)


@router.get("/capabilities")
def get_execution_capabilities(workspace_path: Optional[str] = None):
    """Inspect real deployment CLIs, non-secret auth presence, and workspace readiness."""
    from app.services.integration_manager import integration_manager
    deploy_caps = probe_deployment_capabilities(workspace_path)
    return {
        "deployment": deploy_caps,
        "active_coding_engine": integration_manager.get_active_engine(),
        "dsh_available": dsh_runtime_adapter.is_available(),
    }


@router.post("/classify")
def classify_user_task(req: TaskClassifyRequest):
    """Classify a prompt into ANSWER, PLAN, CREATE, MODIFY, EXECUTE, or RESEARCH."""
    return classify_task(
        req.prompt,
        has_active_ws=req.has_active_workspace,
        has_attached_docs=req.has_attached_docs,
    ).to_dict()


@router.get("/approvals")
def list_pending_approvals(session_id: Optional[str] = None):
    """List tool execution requests currently awaiting explicit user approval."""
    return [a.to_dict() for a in dsh_runtime_adapter.list_pending_approvals(session_id)]


@router.post("/approvals/{request_id}")
async def resolve_approval(request_id: str, req: ApprovalActionRequest):
    """Resolve a pending approval request (`allowed-once`, `rejected`, or `cancelled`)."""
    ok = await dsh_runtime_adapter.resolve_approval(request_id, req.outcome)
    if not ok:
        raise HTTPException(status_code=404, detail="Pending approval not found or already resolved.")
    return {"request_id": request_id, "outcome": req.outcome, "resolved": True}


@router.post("/sessions/{session_id}/cancel")
async def cancel_runtime_session(session_id: str):
    """Request cooperative cancellation for an active runtime session."""
    cancelled = await dsh_runtime_adapter.cancel_session(session_id)
    return {"session_id": session_id, "cancelled": cancelled}


@router.post("/sessions/{session_id}/chat")
async def stream_runtime_chat(session_id: str, req: RuntimeChatRequest):
    """Stream one conversational/agent turn through DeepSeek Harness via SSE."""
    resolved_session = (session_id or "").strip() or f"clanker-{uuid.uuid4().hex[:12]}"
    route_info = await model_router.route(
        task_role=req.task_role,
        requested_model=req.model,
        require_tools=False,
    )
    selected_model = route_info["model"]

    async def sse_generator():
        try:
            async for ev in dsh_runtime_adapter.run_stream(
                session_id=resolved_session,
                prompt=req.prompt,
                model=selected_model,
                cwd=req.cwd,
                permission_mode=req.permission_mode,
                time_zone=req.time_zone,
            ):
                yield f"data: {json.dumps(ev.to_sse_dict())}\n\n"
            yield "data: [DONE]\n\n"
        except Exception as exc:
            logger.error(f"Runtime SSE error ({resolved_session}): {exc}")
            yield f"data: {json.dumps({'type': 'error', 'text': str(exc)})}\n\n"
            yield "data: [DONE]\n\n"

    return StreamingResponse(
        sse_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )
