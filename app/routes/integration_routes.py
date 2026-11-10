"""
FastAPI router for Open-Source Integrations (Codex CLI, mini-SWE-agent, n8n, Ollama).
"""
import json
from typing import Dict, Any, Optional, List
from fastapi import APIRouter, HTTPException, Query, Body, Depends
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.services.codex_service import codex_service
from app.services.mini_swe_service import mini_swe_service
from app.services.n8n_service import n8n_service
from app.services.integration_manager import integration_manager
from app.services.execution_manager import execution_manager
from app.services.project_manager_service import project_manager_service
from app.services.brain_lifecycle_service import brain_lifecycle_service
from app.services.event_service import event_service
from app.services.workspace_service import workspace_service
from app.core.logging import get_logger

logger = get_logger(__name__)

router = APIRouter(prefix="/api/integrations", tags=["integrations"])


# ─── Pydantic Request Models ────────────────────────────────────────────────

class UnifiedExecuteRequest(BaseModel):
    instruction: str = Field(..., min_length=2)
    workspace_path: Optional[str] = None
    engine: Optional[str] = None
    model: Optional[str] = None
    timeout_seconds: Optional[int] = 240
    conversation_id: Optional[int] = None
    session_id: Optional[str] = None


class CancelExecutionRequest(BaseModel):
    task_id: str

class EngineSelectRequest(BaseModel):
    engine: str = Field(..., description="Engine ID: 'codex' or 'mini-swe'")


class CodexConfigureRequest(BaseModel):
    model: Optional[str] = "qwen2.5-coder:7b"
    base_url: Optional[str] = "http://127.0.0.1:11434/v1/"
    context_window: Optional[int] = 32768


class CodexExecuteRequest(BaseModel):
    instruction: str = Field(..., min_length=2)
    workspace_path: Optional[str] = None
    model: Optional[str] = None
    sandbox_policy: Optional[str] = "workspace-write"
    timeout_seconds: Optional[int] = 180


class MiniSweExecuteRequest(BaseModel):
    instruction: str = Field(..., min_length=2)
    workspace_path: Optional[str] = None
    model: Optional[str] = None
    step_limit: Optional[int] = 15
    timeout_seconds: Optional[int] = 300


class N8nWorkflowCreateRequest(BaseModel):
    name: str = Field(..., min_length=1)
    nodes: List[Dict[str, Any]] = Field(default_factory=list)
    connections: Dict[str, Any] = Field(default_factory=dict)
    active: Optional[bool] = False
    description: Optional[str] = ""


class N8nWorkflowExecuteRequest(BaseModel):
    payload: Optional[Dict[str, Any]] = Field(default_factory=dict)


# ─── Integration Status & Wizard ────────────────────────────────────────────

@router.get("/status")
def get_integrations_status():
    """Return aggregated status of Codex CLI, mini-SWE-agent, n8n, Ollama, and active project."""
    return integration_manager.get_all_status()


@router.get("/wizard")
def get_setup_wizard():
    """Return setup wizard diagnostic data and health status."""
    return integration_manager.get_setup_wizard_data()


# ─── Unified Execution Endpoints ───────────────────────────────────────────

@router.post("/execute")
async def execute_unified_task(req: UnifiedExecuteRequest, db: Session = Depends(get_db)):
    """
    Unified entry point executing an autonomous coding task via active/selected engine.
    Ensures SSOT workspace containment, persistent task audit trails, and Brain synchronization.
    """
    try:
        result = await execution_manager.execute_task(
            instruction=req.instruction,
            workspace_path=req.workspace_path,
            engine_id=req.engine,
            model=req.model,
            timeout_seconds=req.timeout_seconds or 240,
            conversation_id=req.conversation_id,
            session_id=req.session_id,
            db=db,
        )
        # Update Brain context note
        if result.get("success"):
            brain_lifecycle_service.on_task_completed(
                task_id=result.get("task_id", ""),
                summary=result.get("summary", "Task completed"),
                files_modified=result.get("files_modified", []),
                db=db,
                conversation_id=req.conversation_id,
            )
        return result
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.error(f"Task execution failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/execute/stream")
async def stream_unified_execution(
    instruction: str = Query(..., min_length=1),
    workspace_path: Optional[str] = Query(None),
    engine: Optional[str] = Query("codex"),
    model: Optional[str] = Query(None),
    session_id: Optional[str] = Query(None),
):
    """Stream live events from the active coding execution engine as Server-Sent Events (SSE)."""
    async def event_generator():
        try:
            async for ev in execution_manager.execute_task_stream(
                instruction=instruction,
                workspace_path=workspace_path,
                engine_id=engine,
                model=model,
                session_id=session_id,
            ):
                yield f"data: {json.dumps(ev)}\n\n"
        except Exception as e:
            logger.error(f"Stream unified execution failed: {e}", exc_info=True)
            yield f"data: {json.dumps({'type': 'error', 'message': str(e)})}\n\n"
        finally:
            yield "data: [DONE]\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/execute/cancel")
def cancel_execution_route(req: CancelExecutionRequest):
    """Cancel a running execution task and kill its process tree."""
    success = execution_manager.cancel_task(req.task_id)
    return {"success": success, "task_id": req.task_id}


@router.get("/events/stream")
async def stream_system_events():
    """Stream system-wide events (SSE) for real-time UI synchronization."""
    async def event_generator():
        async for ev in event_service.stream_events():
            yield f"data: {json.dumps(ev)}\n\n"

    return StreamingResponse(event_generator(), media_type="text/event-stream")


@router.get("/events/history")
def get_event_history(limit: int = Query(50, ge=1, le=200)):
    """Retrieve recent event history from the in-memory ring-buffer."""
    return {"events": event_service.get_history(limit=limit)}


# ─── Engine Selection Endpoints ─────────────────────────────────────────────

@router.get("/engines")
def get_coding_engines():
    """Return available coding engines and currently active engine."""
    return {
        "active_engine": integration_manager.get_active_engine(),
        "engines": integration_manager.get_available_engines(),
    }


@router.post("/engines/select")
def select_coding_engine(req: EngineSelectRequest):
    """Set the active coding engine ('codex' or 'mini-swe')."""
    try:
        integration_manager.set_active_engine(req.engine)
        return {
            "success": True,
            "active_engine": integration_manager.get_active_engine(),
            "engines": integration_manager.get_available_engines(),
        }
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


# ─── Codex CLI Endpoints ───────────────────────────────────────────────────

@router.post("/codex/configure")
def configure_codex(req: CodexConfigureRequest):
    """Configure Codex CLI to use local Ollama with the specified model."""
    success = codex_service.configure_ollama(
        model=req.model,
        base_url=req.base_url or "http://127.0.0.1:11434/v1/",
        context_window=req.context_window or 32768,
    )
    if not success:
        raise HTTPException(status_code=500, detail="Failed to write Codex CLI config.toml")
    return {"success": True, "status": codex_service.get_status()}


@router.post("/codex/execute")
async def execute_codex_task(req: CodexExecuteRequest, db: Session = Depends(get_db)):
    """
    Delegate a software engineering task to the Codex CLI.
    Enforces strict workspace isolation on the active workspace.
    """
    ws_path = req.workspace_path
    if not ws_path:
        active = workspace_service.get_active_workspace()
        if not active or not active.exists():
            raise HTTPException(
                status_code=400,
                detail="No active workspace configured. Please open a workspace before invoking Codex CLI.",
            )
        ws_path = str(active)

    try:
        result = await codex_service.execute_task(
            workspace_path=ws_path,
            instruction=req.instruction,
            model=req.model,
            sandbox_policy=req.sandbox_policy or "workspace-write",
            timeout_seconds=req.timeout_seconds or 180,
        )
        if result.get("success"):
            brain_lifecycle_service.on_task_completed(
                task_id=result.get("task_id", "codex_task"),
                summary=result.get("summary", "Codex execution completed"),
                files_modified=result.get("files_modified", []),
                db=db,
            )
        return result
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.error(f"Codex execution failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/codex/stream")
async def stream_codex_task(
    instruction: str = Query(...),
    workspace_path: Optional[str] = Query(None),
    model: Optional[str] = Query(None),
):
    """Stream live events from Codex CLI execution as Server-Sent Events (SSE)."""
    ws_path = workspace_path
    if not ws_path:
        active = workspace_service.get_active_workspace()
        if not active or not active.exists():
            raise HTTPException(status_code=400, detail="No active workspace configured.")
        ws_path = str(active)

    async def event_generator():
        async for ev in codex_service.execute_task_stream(
            workspace_path=ws_path,
            instruction=instruction,
            model=model,
        ):
            yield f"data: {json.dumps(ev)}\n\n"

    return StreamingResponse(event_generator(), media_type="text/event-stream")


# ─── mini-SWE-agent Endpoints ──────────────────────────────────────────────

@router.get("/mini-swe/status")
def get_mini_swe_status():
    """Return runtime connection and configuration status of mini-SWE-agent."""
    return mini_swe_service.get_status()


@router.post("/mini-swe/execute")
async def execute_mini_swe_task(req: MiniSweExecuteRequest, db: Session = Depends(get_db)):
    """
    Delegate an autonomous coding task to mini-SWE-agent.
    Enforces strict workspace isolation on the active workspace.
    """
    ws_path = req.workspace_path
    if not ws_path:
        active = workspace_service.get_active_workspace()
        if not active or not active.exists():
            raise HTTPException(
                status_code=400,
                detail="No active workspace configured. Please open a workspace before invoking mini-SWE-agent.",
            )
        ws_path = str(active)

    try:
        result = await mini_swe_service.execute_task(
            workspace_path=ws_path,
            instruction=req.instruction,
            model=req.model,
            step_limit=req.step_limit or 15,
            timeout_seconds=req.timeout_seconds or 300,
        )
        if result.get("success"):
            brain_lifecycle_service.on_task_completed(
                task_id=result.get("task_id", "mini_swe_task"),
                summary=result.get("summary", "mini-SWE-agent execution completed"),
                files_modified=result.get("files_modified", []),
                db=db,
            )
        return result
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.error(f"mini-SWE-agent execution failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/mini-swe/stream")
async def stream_mini_swe_task(
    instruction: str = Query(...),
    workspace_path: Optional[str] = Query(None),
    model: Optional[str] = Query(None),
    step_limit: int = Query(15, ge=1, le=50),
):
    """Stream live events from mini-SWE-agent execution as Server-Sent Events (SSE)."""
    ws_path = workspace_path
    if not ws_path:
        active = workspace_service.get_active_workspace()
        if not active or not active.exists():
            raise HTTPException(status_code=400, detail="No active workspace configured.")
        ws_path = str(active)

    async def event_generator():
        async for ev in mini_swe_service.execute_task_stream(
            workspace_path=ws_path,
            instruction=instruction,
            model=model,
            step_limit=step_limit,
        ):
            yield f"data: {json.dumps(ev)}\n\n"

    return StreamingResponse(event_generator(), media_type="text/event-stream")


# ─── n8n Automation Endpoints ───────────────────────────────────────────────

@router.post("/n8n/start")
def start_n8n():
    """Start the local n8n daemon process on port 5678."""
    success = n8n_service.start()
    return {"success": success, "status": n8n_service.get_status()}


@router.post("/n8n/stop")
def stop_n8n():
    """Stop the local n8n daemon process."""
    success = n8n_service.stop()
    return {"success": success, "status": n8n_service.get_status()}


@router.get("/n8n/workflows")
def list_n8n_workflows():
    """List all automation workflows saved in local n8n."""
    return n8n_service.list_workflows()


@router.get("/n8n/workflows/{workflow_id}")
def get_n8n_workflow(workflow_id: str):
    """Retrieve details for a specific n8n workflow."""
    wf = n8n_service.get_workflow(workflow_id)
    if not wf:
        raise HTTPException(status_code=404, detail=f"Workflow '{workflow_id}' not found.")
    return wf


@router.post("/n8n/workflows")
def create_n8n_workflow(req: N8nWorkflowCreateRequest):
    """Create a new automation workflow inside n8n."""
    try:
        wf = n8n_service.create_workflow(
            name=req.name,
            nodes=req.nodes,
            connections=req.connections,
            active=bool(req.active),
            description=req.description or "",
        )
        return wf
    except Exception as e:
        logger.error(f"Failed to create n8n workflow: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/n8n/workflows/{workflow_id}/publish")
def publish_n8n_workflow(workflow_id: str):
    """Publish / activate an n8n workflow."""
    success = n8n_service.publish_workflow(workflow_id)
    return {"success": success, "workflow_id": workflow_id}


@router.post("/n8n/workflows/{workflow_id}/unpublish")
def unpublish_n8n_workflow(workflow_id: str):
    """Unpublish / deactivate an n8n workflow."""
    success = n8n_service.unpublish_workflow(workflow_id)
    return {"success": success, "workflow_id": workflow_id}


@router.post("/n8n/workflows/{workflow_id}/execute")
def execute_n8n_workflow(workflow_id: str, req: N8nWorkflowExecuteRequest):
    """Trigger execution of an n8n workflow."""
    result = n8n_service.execute_workflow(workflow_id, req.payload)
    return result


@router.get("/n8n/executions")
def get_n8n_executions(
    workflow_id: Optional[str] = Query(None),
    limit: int = Query(20, ge=1, le=100),
):
    """Retrieve execution history from n8n."""
    return n8n_service.get_executions(workflow_id=workflow_id, limit=limit)
