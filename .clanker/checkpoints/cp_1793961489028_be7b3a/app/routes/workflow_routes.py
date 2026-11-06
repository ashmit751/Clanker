"""
FastAPI router for Clanker Automation Studio.
Full implementation providing:
- Workflow CRUD, duplication, tagging, activation/deactivation
- Webhook trigger endpoints (GET, POST, PUT) with custom response routing
- Human approval gate management (approve / reject)
- DAG execution, cancellation, and retry
- Execution run history and node-level inspection
- Built-in templates gallery and installation
- AI natural language workflow generator
- Secure Credential management with secret masking
- Workflow JSON export and import
"""
import uuid
import json
from datetime import datetime
from typing import Optional, List, Dict, Any
from fastapi import APIRouter, Depends, HTTPException, Body, Request, Response
from sqlalchemy.orm import Session
from pydantic import BaseModel, Field

from app.core.database import get_db
from app.core.logging import get_logger
from app.models.workflow import Workflow, WorkflowRun, Credential
from app.services.workflow_engine import workflow_engine, WorkflowValidationError
from app.services.workflow_scheduler import workflow_scheduler
from app.services.workflow_templates import get_all_templates, get_template_by_id
from app.services.workflow_ai_builder import generate_workflow_from_prompt

logger = get_logger(__name__)

router = APIRouter(prefix="/api/workflows", tags=["workflows"])


# ─── Pydantic Schemas ────────────────────────────────────────────────────────

class WorkflowCreateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    description: Optional[str] = ""
    is_active: Optional[bool] = False
    tags: Optional[List[str]] = Field(default_factory=list)
    nodes: List[Dict[str, Any]] = Field(default_factory=list)
    edges: List[Dict[str, Any]] = Field(default_factory=list)
    settings: Dict[str, Any] = Field(default_factory=dict)


class WorkflowUpdateRequest(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    is_active: Optional[bool] = None
    tags: Optional[List[str]] = None
    nodes: Optional[List[Dict[str, Any]]] = None
    edges: Optional[List[Dict[str, Any]]] = None
    settings: Optional[Dict[str, Any]] = None


class WorkflowRunRequest(BaseModel):
    trigger_type: str = "manual"
    inputs: Optional[Dict[str, Any]] = None


class CredentialCreateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    type: str = Field(..., min_length=1, max_length=64)
    data: Dict[str, Any] = Field(default_factory=dict)


class AIWorkflowGenerateRequest(BaseModel):
    prompt: str = Field(..., min_length=3)
    model: Optional[str] = None


# ─── Workflow CRUD ──────────────────────────────────────────────────────────

@router.get("", response_model=List[Dict[str, Any]])
def list_workflows(db: Session = Depends(get_db)):
    """List all saved automation workflows, including local DB and synced n8n workflows."""
    items = db.query(Workflow).order_by(Workflow.updated_at.desc()).all()
    results = [w.to_dict() for w in items]

    try:
        from app.services.n8n_service import n8n_service
        n8n_wfs = n8n_service.list_workflows()
        for wf in n8n_wfs:
            results.append({
                "id": f"n8n_{wf['id']}",
                "name": f"⚡ {wf['name']} (n8n)",
                "description": wf.get("description") or f"n8n Workflow ID: {wf['id']}",
                "schema_version": 1,
                "is_active": wf.get("is_active", False),
                "tags": ["n8n", "automation"],
                "nodes": wf.get("nodes", []),
                "edges": [],
                "settings": wf.get("settings", {}),
                "created_at": str(wf.get("created_at") or ""),
                "updated_at": str(wf.get("updated_at") or ""),
                "is_n8n": True,
                "n8n_id": wf["id"],
            })
    except Exception as e:
        logger.warning(f"Failed to bridge n8n workflows into workflow list: {e}")

    return results


@router.post("", status_code=201)
def create_workflow(req: WorkflowCreateRequest, db: Session = Depends(get_db)):
    """Create a new automation workflow."""
    wid = str(uuid.uuid4())
    tags_str = ",".join(req.tags) if req.tags else ""
    wf = Workflow(
        id=wid,
        name=req.name.strip(),
        description=req.description or "",
        schema_version=1,
        is_active=bool(req.is_active),
        tags=tags_str,
        nodes_json=json.dumps(req.nodes),
        edges_json=json.dumps(req.edges),
        settings_json=json.dumps(req.settings),
        created_at=datetime.utcnow(),
        updated_at=datetime.utcnow(),
    )
    db.add(wf)
    db.commit()
    db.refresh(wf)

    # Sync schedule if active
    if wf.is_active:
        workflow_scheduler.register_workflow(wf.id, wf.nodes_json)

    logger.info(f"Created workflow '{wf.name}' (id: {wf.id})")
    return wf.to_dict()


@router.get("/templates", response_model=List[Dict[str, Any]])
def list_workflow_templates():
    """Returns the collection of built-in executable templates."""
    return get_all_templates()


@router.post("/templates/{template_id}/install", status_code=201)
def install_template(template_id: str, db: Session = Depends(get_db)):
    """Installs a built-in template as a new workflow."""
    tmpl = get_template_by_id(template_id)
    if not tmpl:
        raise HTTPException(status_code=404, detail=f"Template '{template_id}' not found")

    wid = str(uuid.uuid4())
    wf = Workflow(
        id=wid,
        name=tmpl["name"],
        description=tmpl.get("description", ""),
        schema_version=1,
        is_active=False,
        tags=",".join(tmpl.get("tags", [])),
        nodes_json=json.dumps(tmpl.get("nodes", [])),
        edges_json=json.dumps(tmpl.get("edges", [])),
        settings_json=json.dumps(tmpl.get("settings", {})),
        created_at=datetime.utcnow(),
        updated_at=datetime.utcnow(),
    )
    db.add(wf)
    db.commit()
    db.refresh(wf)
    logger.info(f"Installed template '{tmpl['name']}' as workflow {wf.id}")
    return wf.to_dict()


@router.post("/generate-ai")
async def generate_workflow_ai(req: AIWorkflowGenerateRequest):
    """Uses Ollama to generate a valid workflow from natural language."""
    res = await generate_workflow_from_prompt(req.prompt, model_name=req.model)
    return res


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
    if req.is_active is not None:
        wf.is_active = req.is_active
    if req.tags is not None:
        wf.tags = ",".join(req.tags)
    if req.nodes is not None:
        wf.nodes_json = json.dumps(req.nodes)
    if req.edges is not None:
        wf.edges_json = json.dumps(req.edges)
    if req.settings is not None:
        wf.settings_json = json.dumps(req.settings)

    wf.updated_at = datetime.utcnow()
    db.commit()
    db.refresh(wf)

    # Sync schedule with APScheduler
    if wf.is_active:
        workflow_scheduler.register_workflow(wf.id, wf.nodes_json)
    else:
        workflow_scheduler.unregister_workflow(wf.id)

    logger.info(f"Updated workflow '{wf.name}' (id: {wf.id}, active: {wf.is_active})")
    return wf.to_dict()


@router.post("/{workflow_id}/activate")
def toggle_workflow_activation(workflow_id: str, payload: Dict[str, Any] = Body(...), db: Session = Depends(get_db)):
    """Toggles workflow active state."""
    wf = db.query(Workflow).filter(Workflow.id == workflow_id).first()
    if not wf:
        raise HTTPException(status_code=404, detail="Workflow not found")

    new_active = bool(payload.get("is_active", not wf.is_active))
    wf.is_active = new_active
    wf.updated_at = datetime.utcnow()
    db.commit()

    if new_active:
        workflow_scheduler.register_workflow(wf.id, wf.nodes_json)
    else:
        workflow_scheduler.unregister_workflow(wf.id)

    return {"id": wf.id, "is_active": wf.is_active}


@router.post("/{workflow_id}/duplicate", status_code=201)
def duplicate_workflow(workflow_id: str, db: Session = Depends(get_db)):
    """Duplicates an existing workflow."""
    source_wf = db.query(Workflow).filter(Workflow.id == workflow_id).first()
    if not source_wf:
        raise HTTPException(status_code=404, detail="Source workflow not found")

    new_id = str(uuid.uuid4())
    dup_wf = Workflow(
        id=new_id,
        name=f"{source_wf.name} (Copy)",
        description=source_wf.description,
        schema_version=source_wf.schema_version,
        is_active=False,
        tags=source_wf.tags,
        nodes_json=source_wf.nodes_json,
        edges_json=source_wf.edges_json,
        settings_json=source_wf.settings_json,
        created_at=datetime.utcnow(),
        updated_at=datetime.utcnow(),
    )
    db.add(dup_wf)
    db.commit()
    db.refresh(dup_wf)
    logger.info(f"Duplicated workflow {workflow_id} to new workflow {new_id}")
    return dup_wf.to_dict()


@router.delete("/{workflow_id}")
def delete_workflow(workflow_id: str, db: Session = Depends(get_db)):
    """Delete a workflow and its associated runs."""
    wf = db.query(Workflow).filter(Workflow.id == workflow_id).first()
    if not wf:
        raise HTTPException(status_code=404, detail="Workflow not found")

    workflow_scheduler.unregister_workflow(workflow_id)
    db.delete(wf)
    db.commit()
    logger.info(f"Deleted workflow {workflow_id}")
    return {"success": True, "deleted_id": workflow_id}


# ─── Validation & Execution ─────────────────────────────────────────────────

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

    run_record = WorkflowRun(
        id=run_id,
        workflow_id=wf.id,
        status="RUNNING",
        trigger_type=req.trigger_type,
        inputs_json=json.dumps(req.inputs or {}),
        node_states_json="{}",
        started_at=datetime.utcnow()
    )
    db.add(run_record)
    db.commit()

    try:
        execution_res = await workflow_engine.run_workflow(
            workflow=wf_dict,
            run_id=run_id,
            trigger_type=req.trigger_type,
            initial_inputs=req.inputs
        )

        run_record.status = execution_res["status"]
        run_record.node_states_json = json.dumps(execution_res.get("node_states", {}))
        run_record.error = execution_res.get("error")
        if execution_res.get("approval_state"):
            run_record.approval_state_json = json.dumps(execution_res.get("approval_state"))
        if execution_res["status"] != "WAITING_APPROVAL":
            run_record.finished_at = datetime.utcnow()
        db.commit()
        db.refresh(run_record)

        return {
            "success": execution_res["status"] in ("SUCCEEDED", "WAITING_APPROVAL"),
            **execution_res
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


# ─── Human Approval Gate Endpoints ──────────────────────────────────────────

@router.post("/runs/{run_id}/approve")
async def approve_workflow_run(run_id: str, db: Session = Depends(get_db)):
    """Approve a paused workflow run and resume execution."""
    run_record = db.query(WorkflowRun).filter(WorkflowRun.id == run_id).first()
    if not run_record:
        raise HTTPException(status_code=404, detail="Workflow run not found")
    if run_record.status != "WAITING_APPROVAL":
        raise HTTPException(status_code=400, detail=f"Run status is '{run_record.status}', not WAITING_APPROVAL")

    wf = db.query(Workflow).filter(Workflow.id == run_record.workflow_id).first()
    if not wf:
        raise HTTPException(status_code=404, detail="Associated workflow not found")

    approval_checkpoint = json.loads(run_record.approval_state_json) if run_record.approval_state_json else {}

    # Resume execution
    run_record.status = "RUNNING"
    db.commit()

    try:
        res = await workflow_engine.run_workflow(
            workflow=wf.to_dict(),
            run_id=run_id,
            trigger_type="approval_resume",
            resume_checkpoint=approval_checkpoint
        )
        run_record.status = res["status"]
        run_record.node_states_json = json.dumps(res.get("node_states", {}))
        run_record.error = res.get("error")
        if res["status"] != "WAITING_APPROVAL":
            run_record.finished_at = datetime.utcnow()
        db.commit()
        return {"success": True, **res}
    except Exception as e:
        run_record.status = "FAILED"
        run_record.error = str(e)
        run_record.finished_at = datetime.utcnow()
        db.commit()
        return {"success": False, "status": "FAILED", "error": str(e)}


@router.post("/runs/{run_id}/reject")
def reject_workflow_run(run_id: str, db: Session = Depends(get_db)):
    """Reject a pending approval gate and cancel the run."""
    run_record = db.query(WorkflowRun).filter(WorkflowRun.id == run_id).first()
    if not run_record:
        raise HTTPException(status_code=404, detail="Workflow run not found")
    if run_record.status != "WAITING_APPROVAL":
        raise HTTPException(status_code=400, detail="Run is not waiting for approval")

    run_record.status = "CANCELLED"
    run_record.error = "Execution rejected by user."
    run_record.finished_at = datetime.utcnow()
    db.commit()
    return {"success": True, "status": "CANCELLED"}


@router.post("/runs/{run_id}/retry")
async def retry_workflow_run(run_id: str, db: Session = Depends(get_db)):
    """Rerun an execution with its original inputs."""
    prev_run = db.query(WorkflowRun).filter(WorkflowRun.id == run_id).first()
    if not prev_run:
        raise HTTPException(status_code=404, detail="Workflow run not found")

    orig_inputs = json.loads(prev_run.inputs_json) if prev_run.inputs_json else {}
    return await execute_workflow_run(
        workflow_id=prev_run.workflow_id,
        req=WorkflowRunRequest(trigger_type=prev_run.trigger_type, inputs=orig_inputs),
        db=db
    )


# ─── Webhook Trigger Endpoint ───────────────────────────────────────────────

@router.api_route("/webhook/{workflow_id}", methods=["GET", "POST", "PUT"])
async def handle_incoming_webhook(workflow_id: str, request: Request, db: Session = Depends(get_db)):
    """
    Receives incoming webhook requests and executes the workflow.
    If the workflow contains a webhook_response node, returns custom status and body.
    """
    wf = db.query(Workflow).filter(Workflow.id == workflow_id).first()
    if not wf:
        raise HTTPException(status_code=404, detail=f"Workflow '{workflow_id}' not found.")
    if not wf.is_active:
        raise HTTPException(status_code=403, detail="Workflow is inactive. Activate it to receive webhook events.")

    # Parse headers, query parameters, and body
    headers = dict(request.headers)
    query_params = dict(request.query_params)
    body = None
    try:
        body = await request.json()
    except Exception:
        raw_b = await request.body()
        body = raw_b.decode("utf-8", errors="replace")

    webhook_payload = {
        "headers": headers,
        "query": query_params,
        "body": body,
        "method": request.method,
        "url": str(request.url)
    }

    run_id = str(uuid.uuid4())
    run_record = WorkflowRun(
        id=run_id,
        workflow_id=wf.id,
        status="RUNNING",
        trigger_type="webhook",
        inputs_json=json.dumps(webhook_payload),
        node_states_json="{}",
        started_at=datetime.utcnow()
    )
    db.add(run_record)
    db.commit()

    try:
        result = await workflow_engine.run_workflow(
            workflow=wf.to_dict(),
            run_id=run_id,
            trigger_type="webhook",
            initial_inputs=webhook_payload
        )
        run_record.status = result.get("status", "SUCCEEDED")
        run_record.node_states_json = json.dumps(result.get("node_states", {}))
        run_record.error = result.get("error")
        run_record.finished_at = datetime.utcnow()
        db.commit()

        # Check if any node was webhook_response
        for n_out in result.get("outputs", {}).values():
            if isinstance(n_out, dict) and "webhook_status" in n_out:
                status_code = n_out.get("webhook_status", 200)
                resp_payload = n_out.get("response_payload", {})
                return Response(
                    content=json.dumps(resp_payload),
                    status_code=status_code,
                    media_type="application/json"
                )

        return {"success": result.get("status") == "SUCCEEDED", "run_id": run_id}
    except Exception as e:
        run_record.status = "FAILED"
        run_record.error = str(e)
        run_record.finished_at = datetime.utcnow()
        db.commit()
        raise HTTPException(status_code=500, detail=f"Webhook execution failed: {e}")


# ─── Run Cancellation & History ─────────────────────────────────────────────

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
def get_workflow_runs(workflow_id: str, limit: int = 25, db: Session = Depends(get_db)):
    """Get recent execution runs for a workflow."""
    runs = (
        db.query(WorkflowRun)
        .filter(WorkflowRun.workflow_id == workflow_id)
        .order_by(WorkflowRun.started_at.desc())
        .limit(limit)
        .all()
    )
    return [r.to_dict() for r in runs]


@router.get("/runs/recent/all")
def get_all_recent_runs(limit: int = 30, db: Session = Depends(get_db)):
    """Get recent execution runs across all workflows for studio dashboard."""
    runs = (
        db.query(WorkflowRun)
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


# ─── Import / Export ────────────────────────────────────────────────────────

@router.post("/import", status_code=201)
def import_workflow(payload: Dict[str, Any] = Body(...), db: Session = Depends(get_db)):
    """Import workflow from JSON format."""
    name = (payload.get("name") or "Imported Workflow").strip()
    nodes = payload.get("nodes", [])
    edges = payload.get("edges", [])
    settings_dict = payload.get("settings", {})

    if not isinstance(nodes, list) or not isinstance(edges, list):
        raise HTTPException(status_code=400, detail="Imported workflow must have 'nodes' and 'edges' lists.")

    wid = str(uuid.uuid4())
    wf = Workflow(
        id=wid,
        name=name,
        description=str(payload.get("description", "Imported on " + datetime.utcnow().strftime("%Y-%m-%d %H:%M"))),
        schema_version=int(payload.get("schema_version", 1)),
        is_active=False,
        tags=",".join(payload.get("tags", ["imported"])),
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
    """Export clean workflow definition JSON with separated credentials."""
    wf = db.query(Workflow).filter(Workflow.id == workflow_id).first()
    if not wf:
        raise HTTPException(status_code=404, detail="Workflow not found")
    return {
        "clanker_export_version": "2.0",
        "exported_at": datetime.utcnow().isoformat(),
        **wf.to_dict()
    }


# ─── Credentials Management ─────────────────────────────────────────────────

@router.get("/credentials/all")
def list_credentials(db: Session = Depends(get_db)):
    """List all stored credentials with secrets masked."""
    creds = db.query(Credential).order_by(Credential.name.asc()).all()
    return [c.to_dict(mask_secrets=True) for c in creds]


@router.post("/credentials", status_code=201)
def create_credential(req: CredentialCreateRequest, db: Session = Depends(get_db)):
    """Save new integration credential securely."""
    cid = str(uuid.uuid4())
    cred = Credential(
        id=cid,
        name=req.name.strip(),
        type=req.type.strip(),
        data_json=json.dumps(req.data),
        created_at=datetime.utcnow(),
        updated_at=datetime.utcnow(),
    )
    db.add(cred)
    db.commit()
    db.refresh(cred)
    logger.info(f"Saved credential '{cred.name}' ({cred.type})")
    return cred.to_dict(mask_secrets=True)


@router.delete("/credentials/{credential_id}")
def delete_credential(credential_id: str, db: Session = Depends(get_db)):
    """Delete a credential."""
    cred = db.query(Credential).filter(Credential.id == credential_id).first()
    if not cred:
        raise HTTPException(status_code=404, detail="Credential not found")
    db.delete(cred)
    db.commit()
    return {"success": True, "deleted_id": credential_id}
