"""
Task Planner Service — Subtask decomposition, dependencies, and persistent task state.
Implements Clanker 2.0 Part VI requirements:
- Decomposes project briefs into ordered milestones with concrete definitions of done.
- Persists task records to database (AgentTaskRecord).
- Tracks subtask states, checkpoints, and acceptance criteria across restarts.
"""
import uuid
import json
from datetime import datetime
from typing import Dict, Any, List, Optional
from sqlalchemy.orm import Session
from sqlalchemy import select

from app.models.agent_state import AgentTaskRecord
from app.services.intent_discovery_service import ProjectBrief
from app.core.logging import get_logger

logger = get_logger(__name__)


class TaskPlannerService:
    """
    Manages autonomous project milestones and durable task state machines.
    """

    def create_task_plan(
        self,
        db: Session,
        goal: str,
        workspace_root: str,
        brief: Optional[ProjectBrief] = None,
        project_id: Optional[int] = None,
        conversation_id: Optional[int] = None,
    ) -> AgentTaskRecord:
        """
        Decompose a goal or project brief into ordered subtasks and persist the task state.
        """
        task_uuid = f"task_{uuid.uuid4().hex[:12]}"
        brief_data = brief.dict() if brief else {"goal": goal}

        # Generate ordered milestones based on project intent
        intent = brief.intent_type if brief else "NEW_PROJECT"
        subtasks = []

        if intent == "NEW_PROJECT":
            subtasks = [
                {
                    "id": "step_1_workspace",
                    "title": "Establish Isolated Workspace & Structure",
                    "definition_of_done": "Workspace directory initialized with canonical files",
                    "status": "pending",
                    "result": None,
                },
                {
                    "id": "step_2_design_tokens",
                    "title": "Implement Design System & Tokens",
                    "definition_of_done": "CSS design tokens written with typography, palette, and reset styles",
                    "status": "pending",
                    "result": None,
                },
                {
                    "id": "step_3_core_implementation",
                    "title": "Build Core Application & Components",
                    "definition_of_done": "Main markup, interactive logic, and view layouts implemented",
                    "status": "pending",
                    "result": None,
                },
                {
                    "id": "step_4_verification",
                    "title": "Verify Functionality & Live Host",
                    "definition_of_done": "Files verified on disk, syntax valid, server responding with HTTP 200",
                    "status": "pending",
                    "result": None,
                },
            ]
        elif intent == "FEATURE_ADDITION":
            subtasks = [
                {
                    "id": "step_1_inspect",
                    "title": "Inspect Existing Architecture",
                    "definition_of_done": "Read relevant project files and identify extension points",
                    "status": "pending",
                    "result": None,
                },
                {
                    "id": "step_2_implement_feature",
                    "title": "Implement Feature with Surgical Edits",
                    "definition_of_done": "Targeted edits applied preserving all unrelated code",
                    "status": "pending",
                    "result": None,
                },
                {
                    "id": "step_3_verify_feature",
                    "title": "Verify Changes & Syntax",
                    "definition_of_done": "File content and syntax verified on disk",
                    "status": "pending",
                    "result": None,
                },
            ]
        elif intent == "GIT_OPERATION":
            subtasks = [
                {
                    "id": "step_1_git_status",
                    "title": "Inspect Git Status & Remotes",
                    "definition_of_done": "Local git state checked, uncommitted changes detected",
                    "status": "pending",
                    "result": None,
                },
                {
                    "id": "step_2_git_execute",
                    "title": "Execute Verified Git / GitHub Operation",
                    "definition_of_done": "Commit or remote repo created and verified",
                    "status": "pending",
                    "result": None,
                },
            ]
        else:
            subtasks = [
                {
                    "id": "step_1_inspect",
                    "title": "Inspect Context",
                    "definition_of_done": "Inspect files and diagnose requirements",
                    "status": "pending",
                    "result": None,
                },
                {
                    "id": "step_2_execute",
                    "title": "Apply Targeted Fix / Edits",
                    "definition_of_done": "Code updated cleanly",
                    "status": "pending",
                    "result": None,
                },
                {
                    "id": "step_3_verify",
                    "title": "Verify Outcome",
                    "definition_of_done": "Real outcome verified",
                    "status": "pending",
                    "result": None,
                },
            ]

        record = AgentTaskRecord(
            task_id=task_uuid,
            project_id=project_id,
            conversation_id=conversation_id,
            goal=goal,
            status="PLANNED",
            workspace_root=str(workspace_root),
            brief_json=json.dumps(brief_data),
            subtasks_json=json.dumps(subtasks),
            current_subtask_index=0,
            checkpoints_json="[]",
            blockers_json="[]",
        )
        db.add(record)
        db.commit()
        db.refresh(record)
        logger.info(f"Created persistent task plan {task_uuid} with {len(subtasks)} subtasks")
        return record

    def get_task(self, db: Session, task_id: str) -> Optional[AgentTaskRecord]:
        """Load task record by UUID."""
        stmt = select(AgentTaskRecord).where(AgentTaskRecord.task_id == task_id)
        return db.scalars(stmt).first()

    def update_subtask_status(
        self,
        db: Session,
        task_id: str,
        subtask_id: str,
        status: str,
        result_details: Optional[Dict[str, Any]] = None,
    ) -> Optional[AgentTaskRecord]:
        """Update individual subtask status and record checkpoint."""
        task = self.get_task(db, task_id)
        if not task:
            return None

        subtasks = json.loads(task.subtasks_json)
        for st in subtasks:
            if st["id"] == subtask_id:
                st["status"] = status
                if result_details:
                    st["result"] = result_details
                break

        task.subtasks_json = json.dumps(subtasks)

        # Check if all subtasks completed
        if all(st["status"] == "verified" for st in subtasks):
            task.status = "COMPLETED"
            task.completed_at = datetime.utcnow()
        elif any(st["status"] == "failed" for st in subtasks):
            task.status = "BLOCKED"
        else:
            task.status = "IN_PROGRESS"

        # Record checkpoint
        checkpoints = json.loads(task.checkpoints_json)
        checkpoints.append({
            "timestamp": datetime.utcnow().isoformat(),
            "subtask_id": subtask_id,
            "status": status,
            "summary": result_details.get("summary", "") if result_details else "",
        })
        task.checkpoints_json = json.dumps(checkpoints)

        db.commit()
        db.refresh(task)
        return task


task_planner_service = TaskPlannerService()
