"""
FastAPI router for Clanker Automation Workflows.
Endpoints for CRUD operations, DAG validation, real-time execution,
run cancellation, history inspection, and JSON import/export.
"""
import uuid
import json
from datetime import datetime
from typing import Optional, List, Dict, Any
from fastapi import APIRouter, Depends, HTTPException, Body
from sqlalchemy.orm import Session
from pydantic import BaseModel, Field

from app.core.database import get_db
from app.core.logging import get_logger
from app.models.workflow import Workflow, WorkflowRun
from app.services.workflow_engine import workflow_engine, WorkflowValidationError

logger = get_logger(__name__)

router = APIRouter(prefix="/api/workflows", tags=["workflows"])


# ─── Pydantic Schemas ────────────────────────────────────────────────────────

class WorkflowCreateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    description: Optional[str] = ""
    nodes: List[Dict[str, Any]] = Field(default_factory=list)
    edges: List[Dict[str, Any]] = Field(default_factory=list)
    settings: Dict[str, Any] = Field(default_factory=dict)


class WorkflowUpdateRequest(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    nodes: Optional[List[Dict[str, Any]]] = None
    edges: Optional[List[Dict[str, Any]]] = None
    settings: Optional[Dict[str, Any]]] = None


class WorkflowRunRequest(BaseModel):
    trigger_type: str = "manual"
    inputs: Optional[Dict[str, Any]] = None


# ─── Endpoints ──────────────────────────────────────────────────────────────

@router.get("", response_model=List[Dict[str, Any]])
def list_workflows(db: Session = Depends(get_db)):
    """List all saved automation workflows."""
    items = db.query(Workflow).order_by(Workflow.updated_at.desc()).all()
    return [w.to_dict() for w in items]


@router.post("", status_code=201)
def create_workflow(req: WorkflowCreateRequest, db: Session = Depends(get_db)):
    """Create a new automation workflow."""
    wid = str(uuid.uuid4())
    wf = Workflow(
        id=wid,
        name=req.name.strip(),
        description=req.description or "",
        schema_version=1,
        nodes_json=json.dumps(req.nodes),
        edges_json=json.dumps(req.edges),
        settings_json=json.dumps(req.settings),
        created_at=datetime.utcnow(),
        updated_at=datetime.utcnow(),
    )
    db.add(wf)
    db.commit()
    db.refresh(wf)
    logger.info(f"Created workflow '{wf.name}' (id: {wf.id})")
    return wf.to_dict()


@router.get("/{workflow_id}")
def get_workflow(workflow_id: str, db: Session = Depends(get_db)):
    """Retrieve a single workflow by ID."""
    wf = db.query(Workflow).filter(Workflow.id == workflow_id).first()
    if not wf:
        raise HTTPException(status_code=404, detail="Workflow not found")
    return wf.to_dict()


@router.put("/{workflow_id}")
def update_workflow(workflow_id: str, req: WorkflowUpdateRequest, db: Session = Depends(get_db)):
    """Update workflow structure, nodes, connections, or settings."""
    wf = db.query(Workflow).filter(Workflow.id == workflow_id).first()
    if not wf:
        raise HTTPException(status_code=404, detail="Workflow not found")

    if req.name is not None:
        wf.name = req.name.strip()
    if req.description is not None:
        wf.description = req.description
    if req.nodes is not None:
        wf.nodes_json = json.dumps(req.nodes)
    if req.edges is not None:
        wf.edges_json = json.dumps(req.edges)
    if req.settings is not None:
        wf.settings_json = json.dumps(req.settings)

    wf.updated_at = datetime.utcnow()
    db.commit()
    db.refresh(wf)
    logger.info(f"Updated workflow '{wf.name}' (id: {wf.id})")
    return wf.to_dict()


@router.delete("/{workflow_id}")
def delete_workflow(workflow_id: str, db: Session = Depends(get_db)):
    """Delete a workflow and its associated runs."""
    wf = db.query(Workflow).filter(Workflow.id == workflow_id).first()
    if not wf:
        raise HTTPException(status_code=404, detail="Workflow not found")
    db.delete(wf)
    db.commit()
    logger.info(f"Deleted workflow {workflow_id}")
    return {"success": True, "deleted_id": workflow_id}


@router.post("/validate")
def validate_workflow_structure(payload: Dict[str, Any] = Body(...)):
    """Validate workflow DAG structure and detect cycles without running."""
    try:
        res = workflow_engine.validate_workflow(payload)
        return res
    except WorkflowValidationError as ve:
        return {"valid": False, "error": str(ve)}
    except Exception as e:
        return {"valid": False, "error": f"Validation failed: {e}"}


@router.post("/{workflow_id}/run")
async def execute_workflow_run(
    workflow_id: str,
    req: WorkflowRunRequest = Body(default_factory=WorkflowRunRequest),
    db: Session = Depends(get_db)
):
    """Execute a workflow through the DAG workflow engine."""
    wf = db.query(Workflow).filter(Workflow.id == workflow_id).first()
    if not wf:
        raise HTTPException(status_code=404, detail="Workflow not found")

    wf_dict = wf.to_dict()
    run_id = str(uuid.uuid4())

    # Create run record in PENDING state
    run_record = WorkflowRun(
        id=run_id,
        workflow_id=wf.id,
        status="RUNNING",
        trigger_type=req.trigger_type,
        node_states_json="{}",
        started_at=datetime.utcnow()
    )
    db.add(run_record)
    db.commit()

    try:
        execution_res = await workflow_engine.run_workflow(
            workflow=wf_dict,
            run_id=run_id,
            trigger_type=req.trigger_type
        )

        run_record.status = execution_res["status"]
        run_record.node_states_json = json.dumps(execution_res["node_states"])
        run_record.error = execution_res.get("error")
        run_record.finished_at = datetime.utcnow()
        db.commit()
        db.refresh(run_record)

        return {
            "success": execution_res["status"] == "SUCCEEDED",
            **execution_res
        }

    except WorkflowValidationError as ve:
        run_record.status = "FAILED"
        run_record.error = f"Workflow validation error: {ve}"
        run_record.finished_at = datetime.utcnow()
        db.commit()
        return {
            "success": False,
            "run_id": run_id,
            "status": "FAILED",
            "error": str(ve),
            "node_states": {}
        }
    except Exception as e:
        logger.error(f"Execution error for workflow {workflow_id}: {e}", exc_info=True)
        run_record.status = "FAILED"
        run_record.error = str(e)
        run_record.finished_at = datetime.utcnow()
        db.commit()
        return {
            "success": False,
            "run_id": run_id,
            "status": "FAILED",
            "error": str(e),
            "node_states": {}
        }


@router.post("/{workflow_id}/cancel/{run_id}")
def cancel_workflow_run(workflow_id: str, run_id: str, db: Session = Depends(get_db)):
    """Cancel an actively executing workflow run."""
    run_record = db.query(WorkflowRun).filter(WorkflowRun.id == run_id, WorkflowRun.workflow_id == workflow_id).first()
    if not run_record:
        raise HTTPException(status_code=404, detail="Workflow run not found")

    cancelled = workflow_engine.cancel_run(run_id)
    if cancelled:
        run_record.status = "CANCELLED"
        run_record.finished_at = datetime.utcnow()
        db.commit()
        return {"cancelled": True, "run_id": run_id}
    return {"cancelled": False, "message": "Run was not active or already completed."}


@router.get("/{workflow_id}/runs")
def get_workflow_runs(workflow_id: str, limit: int = 20, db: Session = Depends(get_db)):
    """Get recent execution runs for a workflow."""
    runs = (
        db.query(WorkflowRun)
        .filter(WorkflowRun.workflow_id == workflow_id)
        .order_by(WorkflowRun.started_at.desc())
        .limit(limit)
        .all()
    )
    return [r.to_dict() for r in runs]


@router.get("/runs/{run_id}")
def get_run_details(run_id: str, db: Session = Depends(get_db)):
    """Get full details of a specific execution run."""
    run_record = db.query(WorkflowRun).filter(WorkflowRun.id == run_id).first()
    if not run_record:
        raise HTTPException(status_code=404, detail="Workflow run not found")
    return run_record.to_dict()


@router.post("/import", status_code=201)
def import_workflow(payload: Dict[str, Any] = Body(...), db: Session = Depends(get_db)):
    """
    Import workflow from untrusted JSON format.
    Validates schema and sanity before saving without executing.
    """
    name = (payload.get("name") or "Imported Workflow").strip()
    nodes = payload.get("nodes", [])
    edges = payload.get("edges", [])
    settings_dict = payload.get("settings", {})

    # Sanitize and validate
    if not isinstance(nodes, list) or not isinstance(edges, list):
        raise HTTPException(status_code=400, detail="Imported workflow must have 'nodes' and 'edges' lists.")

    wid = str(uuid.uuid4())
    wf = Workflow(
        id=wid,
        name=name,
        description=str(payload.get("description", "Imported on " + datetime.utcnow().strftime("%Y-%m-%d %H:%M"))),
        schema_version=int(payload.get("schema_version", 1)),
        nodes_json=json.dumps(nodes),
        edges_json=json.dumps(edges),
        settings_json=json.dumps(settings_dict),
        created_at=datetime.utcnow(),
        updated_at=datetime.utcnow(),
    )
    db.add(wf)
    db.commit()
    db.refresh(wf)
    logger.info(f"Imported workflow '{wf.name}' (id: {wf.id})")
    return wf.to_dict()


@router.get("/{workflow_id}/export")
def export_workflow(workflow_id: str, db: Session = Depends(get_db)):
    """Export clean workflow definition JSON."""
    wf = db.query(Workflow).filter(Workflow.id == workflow_id).first()
    if not wf:
        raise HTTPException(status_code=404, detail="Workflow not found")
    return {
        "clanker_export_version": "1.0",
        "exported_at": datetime.utcnow().isoformat(),
        **wf.to_dict()
    }
