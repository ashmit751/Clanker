"""
Clanker Brain Lifecycle Integration Service.
Connects the Obsidian Brain, SQLite state, and active sessions:
- When a project is opened: loads project context, recent session, open tasks, decisions.
- When an autonomous task completes: saves meaningful progress, updates task status, creates session checkpoint.
- When a conversation starts: recovers unfinished work for seamless continuity.
"""
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Any, List, Optional
from sqlalchemy.orm import Session
from sqlalchemy import select

from app.core.logging import get_logger
from app.services.obsidian_vault_service import obsidian_vault_service
from app.services.project_manager_service import project_manager_service
from app.services.task_service import task_service
from app.services.conversation_service import conversation_service
from app.services.event_service import event_service
from app.models.agent_state import AgentTaskRecord

logger = get_logger(__name__)


class BrainLifecycleService:
    """
    Coordinates state transitions between the Obsidian Brain,
    SQLite database records, and active development workspaces.
    """

    def on_project_opened(self, folder_path: str, db: Session) -> Dict[str, Any]:
        """
        Lifecycle hook when a project/workspace is opened or switched.
        Retrieves project context, latest session checkpoint, open tasks, and decisions.
        """
        proj, canonical = project_manager_service.set_active_workspace(folder_path, db=db)
        project_name = proj.name if proj else canonical.name

        # 1. Ensure/retrieve Brain project note in 04 - Projects/
        note_rel_path = f"04 - Projects/{project_name}.md"
        brain_note = None
        if obsidian_vault_service.is_available():
            brain_note = obsidian_vault_service.read_note(note_rel_path) or obsidian_vault_service.read_note(project_name)
            if not brain_note:
                # Create initial project note
                initial_content = f"""---
title: "{project_name}"
tags: [project, active]
created: {datetime.now(timezone.utc).strftime('%Y-%m-%d')}
---

# {project_name}

Canonical Workspace: `{canonical}`

## Project Overview
{proj.description if proj else 'Active Clanker Development Project'}

## Key Architecture & Milestones
- Workspace initialized at `{canonical}`
"""
                obsidian_vault_service.create_note(
                    title=project_name,
                    content=initial_content,
                    folder="04 - Projects",
                    tags=["project", "active"],
                )
                brain_note = {"title": project_name, "content": initial_content}

        # 2. Retrieve open tasks
        open_tasks = task_service.list_tasks(db, status="pending")
        if proj:
            open_tasks = [t for t in open_tasks if t.project_id == proj.id]

        # 3. Retrieve recent decisions
        decisions = []
        if obsidian_vault_service.is_available():
            dec_note = obsidian_vault_service.read_note("05 - Decisions/Architecture Decisions.md")
            if dec_note and dec_note.get("content"):
                lines = [l.strip() for l in dec_note["content"].splitlines() if l.strip().startswith("- ") or l.strip().startswith("* ")]
                decisions = lines[-5:]

        event_service.publish(
            "project_opened",
            {
                "project_name": project_name,
                "folder_path": str(canonical),
                "open_task_count": len(open_tasks),
            },
        )

        return {
            "project_name": project_name,
            "folder_path": str(canonical),
            "project_id": proj.id if proj else None,
            "has_brain_note": bool(brain_note),
            "open_tasks": [{"id": t.id, "title": t.title, "priority": t.priority} for t in open_tasks[:8]],
            "recent_decisions": decisions,
        }

    def on_task_completed(
        self,
        task_id: str,
        summary: str,
        files_modified: List[str],
        db: Session,
        conversation_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Lifecycle hook when an autonomous execution task completes:
        - Updates task status in SQLite
        - Creates a session checkpoint
        - Appends progress to the Brain project note
        - Emits 'task_completed' event
        """
        active_ws = project_manager_service.get_active_workspace()
        active_proj = project_manager_service.get_active_project(db=db)
        proj_name = active_proj.name if active_proj else active_ws.name

        # 1. Update AgentTaskRecord if present
        stmt = select(AgentTaskRecord).where(AgentTaskRecord.task_id == task_id)
        rec = db.scalars(stmt).first()
        if rec:
            rec.status = "COMPLETED"
            rec.completed_at = datetime.now(timezone.utc)
            db.commit()

        # 2. Append progress to Brain project note
        note_rel_path = f"04 - Projects/{proj_name}.md"
        if obsidian_vault_service.is_available():
            progress_entry = f"\n\n### Task Completed: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M')}\n- **Summary**: {summary}\n- **Files Modified**: {', '.join(files_modified) if files_modified else 'None'}\n"
            note = obsidian_vault_service.get_note(proj_name) or obsidian_vault_service.get_note(note_rel_path)
            if note:
                try:
                    obsidian_vault_service.append_note(note.relative_path, progress_entry)
                except Exception as e:
                    logger.warning(f"Could not append to note '{note.relative_path}': {e}")
            else:
                try:
                    initial_content = f"Project tracking for {proj_name}.\n{progress_entry}"
                    obsidian_vault_service.create_note(
                        title=proj_name,
                        content=initial_content,
                        folder="04 - Projects",
                        tags=["project", "clanker-managed"],
                    )
                except Exception as e:
                    logger.warning(f"Could not create note for '{proj_name}': {e}")

        # 3. Create conversation session checkpoint if conversation_id provided
        checkpoint = None
        if conversation_id:
            try:
                checkpoint = conversation_service.create_checkpoint(
                    db=db,
                    conversation_id=conversation_id,
                    name=f"Task {task_id[:8]} Completed",
                    description=summary[:200],
                )
            except Exception as e:
                logger.debug(f"Session checkpoint skipped: {e}")

        event_service.publish(
            "task_completed",
            {
                "task_id": task_id,
                "project_name": proj_name,
                "summary": summary,
                "files_modified": files_modified,
                "checkpoint_id": checkpoint.get("id") if checkpoint else None,
            },
        )

        return {
            "task_id": task_id,
            "project_name": proj_name,
            "files_modified": files_modified,
            "brain_updated": True,
            "checkpoint": checkpoint,
        }

    def recover_session_context(
        self,
        db: Session,
        conversation_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Recover active work context for starting a new conversation turn
        without blindly loading unrelated memories.
        """
        active_ws = project_manager_service.get_active_workspace()
        active_proj = project_manager_service.get_active_project(db=db)
        proj_name = active_proj.name if active_proj else active_ws.name

        # Pending tasks
        open_tasks = task_service.list_tasks(db, status="pending")
        if active_proj:
            open_tasks = [t for t in open_tasks if t.project_id == active_proj.id]

        # Recent checkpoints
        checkpoints = []
        if conversation_id:
            try:
                checkpoints = conversation_service.list_checkpoints(db, conversation_id)
            except Exception:
                pass

        # Git uncommitted changes
        from app.services.workspace_service import workspace_service
        git_st = workspace_service.get_git_status(str(active_ws), db=db)

        return {
            "project_name": proj_name,
            "workspace_path": str(active_ws),
            "pending_tasks": [{"id": t.id, "title": t.title} for t in open_tasks[:5]],
            "last_checkpoint": checkpoints[-1] if checkpoints else None,
            "git_summary": git_st.get("summary", "clean"),
            "git_branch": git_st.get("branch", "main"),
        }


brain_lifecycle_service = BrainLifecycleService()
