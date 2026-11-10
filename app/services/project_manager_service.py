"""
Clanker Authoritative Project & Workspace Manager.
Single Source of Truth (SSOT) uniting SQLite project records,
canonical workspace filesystem directories, and active IDE state.
"""
import os
import json
from pathlib import Path
from typing import Dict, Any, List, Optional, Tuple
from sqlalchemy.orm import Session
from sqlalchemy import select

from app.models.project import Project
from app.core.database import SessionLocal
from app.core.logging import get_logger
from app.services.event_service import event_service

logger = get_logger(__name__)


class ProjectManagerService:
    """
    Authoritative manager for project identity, workspace containment,
    and system-wide project lifecycle synchronization.
    """

    def __init__(self):
        self._state_file = Path("data/active_workspace.json")
        self._active_workspace_path: Optional[str] = self._load_initial_workspace()

    def _load_initial_workspace(self) -> str:
        """Resolve authoritative workspace path from state file or safe default."""
        try:
            if self._state_file.exists():
                with open(self._state_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    p_str = data.get("active_workspace")
                    if p_str:
                        p = Path(p_str).resolve()
                        if p.exists() and p.is_dir():
                            return str(p)
        except Exception as e:
            logger.warning(f"Failed to read active workspace file: {e}")

        # Check default sandbox location
        sandbox = Path.home() / "Documents" / "GitHub" / "clanker-agent-sandbox"
        if sandbox.exists() and sandbox.is_dir():
            return str(sandbox.resolve())

        return str(Path(os.getcwd()).resolve())

    def validate_workspace_path(self, path_str: str | Path) -> Path:
        r"""
        Enforce strict canonical workspace path validation:
        Must exist, must be a directory, must not be drive roots (C:\, E:\) or home root.
        """
        p = Path(path_str).resolve()
        if not p.exists() or not p.is_dir():
            raise ValueError(f"Workspace path does not exist or is not a directory: '{path_str}'")

        if p == Path.home() or str(p) in ("C:\\", "D:\\", "E:\\", "/"):
            raise ValueError(f"Target directory '{p}' is a system root. Operation blocked for safety.")

        return p

    def get_active_workspace(self) -> Path:
        """Return the authoritative active workspace root Path."""
        if self._active_workspace_path:
            p = Path(self._active_workspace_path).resolve()
            if p.exists() and p.is_dir():
                return p

        loaded = self._load_initial_workspace()
        self._active_workspace_path = loaded
        return Path(loaded).resolve()

    def get_active_project(self, db: Optional[Session] = None) -> Optional[Project]:
        """
        Return the active SQLite Project model corresponding to the active workspace.
        Creates or links the record if not yet registered.
        """
        active_path = self.get_active_workspace()
        path_str = str(active_path)

        close_db = False
        if db is None:
            db = SessionLocal()
            close_db = True

        try:
            # 1. Match by exact canonical folder_path
            stmt = select(Project).where(Project.folder_path == path_str)
            proj = db.scalars(stmt).first()
            if proj:
                return proj

            # 2. Match by project name
            stmt = select(Project).where(Project.name == active_path.name)
            proj = db.scalars(stmt).first()
            if proj:
                proj.folder_path = path_str
                db.commit()
                db.refresh(proj)
                return proj

            # 3. Create active project record
            proj = Project(
                name=active_path.name,
                description=f"Workspace project for {active_path.name}",
                folder_path=path_str,
                status="active",
            )
            db.add(proj)
            db.commit()
            db.refresh(proj)
            logger.info(f"Registered active project '{proj.name}' (ID {proj.id}) for '{path_str}'")
            return proj

        except Exception as e:
            logger.warning(f"Error querying active project in DB: {e}")
            return None
        finally:
            if close_db:
                db.close()

    def set_active_workspace(
        self,
        folder_path: str | Path,
        db: Optional[Session] = None,
    ) -> Tuple[Optional[Project], Path]:
        """
        Authoritatively set the active workspace across ALL subsystems:
        - Validates canonical path
        - Persists to data/active_workspace.json
        - Updates WorkspaceService & WorkspaceManager singletons
        - Updates or links SQLite Project entity
        - Synchronizes open terminals
        - Dispatches 'project_switched' event
        """
        canonical = self.validate_workspace_path(folder_path)
        path_str = str(canonical)
        self._active_workspace_path = path_str

        # 1. Persist state file
        try:
            self._state_file.parent.mkdir(parents=True, exist_ok=True)
            with open(self._state_file, "w", encoding="utf-8") as f:
                json.dump({"active_workspace": path_str}, f, indent=2)
        except Exception as e:
            logger.warning(f"Failed to write active_workspace.json: {e}")

        # 2. Synchronize workspace_service & workspace_manager
        try:
            from app.services.workspace_service import workspace_service
            workspace_service.active_workspace_path = path_str
        except Exception:
            pass

        try:
            from app.services.workspace_manager import workspace_manager
            workspace_manager._active_workspace = canonical
        except Exception:
            pass

        # 3. Synchronize terminals
        try:
            from app.services.terminal_service import terminal_service
            terminal_service.navigate_all_sessions(path_str)
        except Exception:
            pass

        # 4. Resolve / update SQLite project entity
        proj = self.get_active_project(db=db)

        # 5. Broadcast system-wide event
        event_service.publish(
            "project_switched",
            {
                "project_id": proj.id if proj else None,
                "name": proj.name if proj else canonical.name,
                "folder_path": path_str,
            },
        )

        logger.info(f"Active project switched to: '{canonical.name}' ({path_str})")
        return proj, canonical

    def get_status_summary(self, db: Optional[Session] = None) -> Dict[str, Any]:
        """Aggregate SSOT status for the active project and workspace."""
        active_ws = self.get_active_workspace()
        proj = self.get_active_project(db=db)

        return {
            "configured": bool(active_ws and active_ws.exists()),
            "path": str(active_ws),
            "name": proj.name if proj else active_ws.name,
            "project_id": proj.id if proj else None,
            "description": proj.description if proj else "",
            "status": proj.status if proj else "active",
        }


project_manager_service = ProjectManagerService()
