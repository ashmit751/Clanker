"""
Clanker Central Execution Manager.
Unified orchestrator for all coding execution engines (Codex CLI, mini-SWE-agent),
managing engine selection, persistent task lifecycle audit trails, and event publication.
"""
import uuid
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Any, List, Optional, AsyncIterator
from sqlalchemy.orm import Session

from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.models.agent_state import AgentTaskRecord
from app.services.engines.base import ExecutionEngine
from app.services.engines.codex_engine import codex_engine
from app.services.engines.mini_swe_engine import mini_swe_engine
from app.services.event_service import event_service
from app.services.project_manager_service import project_manager_service
from app.services.model_manager_service import model_manager_service

logger = get_logger(__name__)


class ExecutionManager:
    """
    Unified manager orchestrating coding engines behind a single contract.
    """

    def __init__(self):
        self._engines: Dict[str, ExecutionEngine] = {
            "codex": codex_engine,
            "mini-swe": mini_swe_engine,
        }
        self._active_engine_id: str = "codex"
        self._active_tasks: Dict[str, bool] = {}

    def get_registered_engines(self) -> List[Dict[str, Any]]:
        """List all registered execution engines and their status."""
        engines_meta = []
        for eng_id, eng in self._engines.items():
            st = eng.get_status()
            engines_meta.append({
                "id": eng_id,
                "name": eng.name,
                "available": eng.is_available(),
                "capabilities": eng.get_capabilities(),
                "is_active": (eng_id == self._active_engine_id),
                "status": st,
            })
        return engines_meta

    def get_engine(self, engine_id: Optional[str] = None) -> ExecutionEngine:
        """Resolve requested engine, active engine, or best available fallback."""
        key = (engine_id or self._active_engine_id or "codex").strip().lower()
        if key in ("openai-codex", "codex-cli"):
            key = "codex"
        elif key in ("mini-swe-agent", "miniswe", "swe-agent"):
            key = "mini-swe"

        if key in self._engines:
            eng = self._engines[key]
            if eng.is_available():
                return eng

        # Fallback to any available engine
        for eng in self._engines.values():
            if eng.is_available():
                return eng

        # Return default even if not installed so status error can be surfaced
        return self._engines.get("codex", codex_engine)

    def get_active_engine(self) -> str:
        """Return the active coding engine identifier."""
        return self._active_engine_id

    def set_active_engine(self, engine_id: str) -> bool:
        """Set the active coding execution engine."""
        key = engine_id.strip().lower()
        if key in ("openai-codex", "codex-cli"):
            key = "codex"
        elif key in ("mini-swe-agent", "miniswe", "swe-agent"):
            key = "mini-swe"

        if key not in self._engines:
            raise ValueError(f"Unknown engine: '{engine_id}'. Supported: {list(self._engines.keys())}")

        self._active_engine_id = key
        event_service.publish("agent_selected", {"engine": key, "name": self._engines[key].name})
        logger.info(f"Active coding execution engine set to: {key}")
        return True

    def cancel_task(self, task_id: str) -> bool:
        """Cancel a running execution task and terminate its process tree."""
        cancelled = False
        if task_id in self._active_tasks:
            self._active_tasks[task_id] = False
            cancelled = True
        for eng in self._engines.values():
            if hasattr(eng, "cancel_task"):
                try:
                    if eng.cancel_task(task_id):
                        cancelled = True
                except Exception:
                    pass
        event_service.publish("execution_cancelled", {"task_id": task_id})
        logger.info(f"Cancellation processed for task {task_id} (success: {cancelled})")
        return cancelled

    async def execute_task(
        self,
        instruction: str,
        workspace_path: Optional[str] = None,
        engine_id: Optional[str] = None,
        model: Optional[str] = None,
        timeout_seconds: int = 240,
        conversation_id: Optional[int] = None,
        db: Optional[Session] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """
        Execute a coding task through the unified engine manager.
        Enforces workspace SSOT, records execution in AgentTaskRecord,
        and broadcasts lifecycle events.
        """
        # 1. Resolve workspace
        if workspace_path:
            target_dir = project_manager_service.validate_workspace_path(workspace_path)
        else:
            target_dir = project_manager_service.get_active_workspace()

        # 2. Resolve engine and model
        engine = self.get_engine(engine_id)
        resolved_model = model_manager_service.resolve_model(purpose="coding", requested_model=model)

        task_id = f"task_{uuid.uuid4().hex[:10]}"
        self._active_tasks[task_id] = True

        # 3. Create persistent task record in SQLite
        close_db = False
        if db is None:
            db = SessionLocal()
            close_db = True

        task_record = None
        try:
            active_proj = project_manager_service.get_active_project(db=db)
            task_record = AgentTaskRecord(
                task_id=task_id,
                project_id=active_proj.id if active_proj else None,
                conversation_id=conversation_id,
                goal=instruction,
                status="IN_PROGRESS",
                workspace_root=str(target_dir),
                brief_json=json.dumps({"engine": engine.engine_id, "model": resolved_model}),
            )
            db.add(task_record)
            db.commit()
            db.refresh(task_record)
        except Exception as e:
            logger.warning(f"Could not persist task record: {e}")

        event_service.publish(
            "execution_started",
            {
                "task_id": task_id,
                "engine": engine.engine_id,
                "workspace": str(target_dir),
                "instruction": instruction,
                "model": resolved_model,
            },
        )

        try:
            kwargs["task_id"] = task_id
            result = await engine.execute_task(
                workspace_path=str(target_dir),
                instruction=instruction,
                model=resolved_model,
                timeout_seconds=timeout_seconds,
                **kwargs,
            )

            success = result.get("success", False)
            if task_record:
                try:
                    task_record.status = "COMPLETED" if success else "FAILED"
                    task_record.completed_at = datetime.now(timezone.utc)
                    task_record.verification_evidence_json = json.dumps({
                        "files_modified": result.get("files_modified", []),
                        "exit_code": result.get("exit_code"),
                        "commands": result.get("commands", []),
                    })
                    db.commit()
                except Exception:
                    pass

            event_service.publish(
                "execution_completed" if success else "execution_failed",
                {
                    "task_id": task_id,
                    "engine": engine.engine_id,
                    "success": success,
                    "files_modified": result.get("files_modified", []),
                },
            )

            result["task_id"] = task_id
            return result

        except Exception as e:
            if task_record:
                try:
                    task_record.status = "FAILED"
                    db.commit()
                except Exception:
                    pass

            event_service.publish(
                "execution_failed",
                {"task_id": task_id, "engine": engine.engine_id, "error": str(e)},
            )
            raise e
        finally:
            self._active_tasks.pop(task_id, None)
            if close_db:
                db.close()

    async def execute_task_stream(
        self,
        instruction: str,
        workspace_path: Optional[str] = None,
        engine_id: Optional[str] = None,
        model: Optional[str] = None,
        **kwargs,
    ) -> AsyncIterator[Dict[str, Any]]:
        """Stream task execution events live from the resolved engine."""
        if workspace_path:
            target_dir = project_manager_service.validate_workspace_path(workspace_path)
        else:
            target_dir = project_manager_service.get_active_workspace()

        engine = self.get_engine(engine_id)
        resolved_model = model_manager_service.resolve_model(purpose="coding", requested_model=model)

        task_id = f"task_{uuid.uuid4().hex[:10]}"
        self._active_tasks[task_id] = True

        event_service.publish(
            "execution_started",
            {
                "task_id": task_id,
                "engine": engine.engine_id,
                "workspace": str(target_dir),
                "instruction": instruction,
            },
        )

        try:
            kwargs["task_id"] = task_id
            async for ev in engine.execute_task_stream(
                workspace_path=str(target_dir),
                instruction=instruction,
                model=resolved_model,
                **kwargs,
            ):
                if isinstance(ev, dict):
                    ev["task_id"] = task_id
                    # Publish progress for significant steps
                    if ev.get("type") in ("action", "observation", "step.completed"):
                        event_service.publish("execution_progress", {"task_id": task_id, "event": ev})
                yield ev
        finally:
            self._active_tasks.pop(task_id, None)


execution_manager = ExecutionManager()

