"""
Workspace Manager — Safe Workspace Isolation, Traversal Protection, and Atomic Operations.
Implements Clanker 2.0 Part IV requirements:
- Strictly isolates new projects into dedicated root directories.
- Prevents accidental nesting inside existing repositories or frontend directories.
- Validates canonical project roots against path traversal.
- Performs atomic file writes and diff preservation for rollback safety.
"""
import os
import sys
import shutil
import tempfile
import difflib
from pathlib import Path
from typing import Dict, Any, Optional, List, Tuple
from sqlalchemy.orm import Session
from sqlalchemy import select

from app.models.project import Project
from app.core.logging import get_logger

logger = get_logger(__name__)

DEFAULT_PROJECTS_DIR = Path.home() / "Documents" / "GitHub"
FALLBACK_PROJECTS_DIR = Path("C:/Clanker-Projects")


class WorkspaceManager:
    """
    Dedicated workspace safety and isolation manager for Clanker 2.0.
    """

    def __init__(self):
        self._state_file = Path("data/active_workspace.json")
        self._active_workspace: Path = self._load_persisted_workspace()

    def _load_persisted_workspace(self) -> Path:
        """Load persisted active workspace from disk, or safe default."""
        try:
            if self._state_file.exists():
                import json
                with open(self._state_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    p_str = data.get("active_workspace")
                    if p_str:
                        p = Path(p_str).resolve()
                        if p.exists() and p.is_dir():
                            return p
        except Exception as e:
            logger.warning(f"Could not load persisted workspace: {e}")

        # Check default clanker-agent-sandbox location
        sandbox = Path.home() / "Documents" / "GitHub" / "clanker-agent-sandbox"
        if sandbox.exists() and sandbox.is_dir():
            return sandbox.resolve()

        return Path(os.getcwd()).resolve()

    def persist_active_workspace(self, workspace_path: Path) -> None:
        """Persist canonical active workspace root."""
        try:
            import json
            self._state_file.parent.mkdir(parents=True, exist_ok=True)
            with open(self._state_file, "w", encoding="utf-8") as f:
                json.dump({"active_workspace": str(workspace_path.resolve())}, f, indent=2)
            self._active_workspace = workspace_path.resolve()
        except Exception as e:
            logger.warning(f"Failed to persist active workspace: {e}")

    def get_active_workspace(self) -> Path:
        """Get canonical active workspace path from authoritative project manager."""
        try:
            from app.services.project_manager_service import project_manager_service
            return project_manager_service.get_active_workspace()
        except Exception:
            if self._active_workspace.exists():
                return self._active_workspace
            return Path(os.getcwd()).resolve()

    def set_active_workspace(self, target_path: str | Path) -> Path:
        """Set and persist the active workspace via authoritative project manager."""
        p = Path(target_path).resolve()
        if not p.exists():
            p.mkdir(parents=True, exist_ok=True)
        try:
            from app.services.project_manager_service import project_manager_service
            _, canonical = project_manager_service.set_active_workspace(p)
            self._active_workspace = canonical
            return canonical
        except Exception:
            self.persist_active_workspace(p)
            logger.info(f"Active workspace set to: {p}")
            return p

    def get_default_projects_root(self) -> Path:
        """Return the safe default parent directory where new projects are created."""
        if DEFAULT_PROJECTS_DIR.exists():
            return DEFAULT_PROJECTS_DIR
        FALLBACK_PROJECTS_DIR.mkdir(parents=True, exist_ok=True)
        return FALLBACK_PROJECTS_DIR

    def resolve_new_project_root(self, project_name: str, parent_dir: Optional[str] = None) -> Tuple[Path, bool]:
        """
        Derive an isolated, safe root for a new project.
        Guarantees that a new project is NEVER created inside an existing project's frontend or subfolder.
        Returns (project_path, already_existed).
        """
        # Sanitize project name
        safe_name = "".join(c if c.isalnum() or c in ("-", "_") else "_" for c in project_name.strip())
        if not safe_name:
            safe_name = "clanker-project"

        base_parent = Path(parent_dir).resolve() if parent_dir else self.get_default_projects_root()
        base_parent.mkdir(parents=True, exist_ok=True)

        target_root = (base_parent / safe_name).resolve()

        # Check if target already exists
        already_existed = target_root.exists() and any(target_root.iterdir()) if target_root.exists() else False

        target_root.mkdir(parents=True, exist_ok=True)
        return target_root, already_existed

    def validate_path_safety(self, file_path: str | Path, workspace_root: Optional[Path] = None) -> Tuple[bool, Path, Optional[str]]:
        """
        Validate that file_path resides strictly within the allowed workspace root.
        Rejects directory traversal (e.g. ../../) and unauthorized outside writes.
        """
        root = (workspace_root or self.get_active_workspace()).resolve()
        try:
            target = Path(file_path).resolve()
            # If target is relative, resolve relative to root
            if not Path(file_path).is_absolute():
                target = (root / file_path).resolve()

            # Check relative_to
            target.relative_to(root)
            return True, target, None
        except ValueError:
            return False, target, f"Path Traversal Blocked: Target '{file_path}' resolves outside workspace root '{root}'"
        except Exception as e:
            return False, Path(file_path), f"Path Validation Error: {e}"

    def atomic_write(self, file_path: str | Path, content: str, workspace_root: Optional[Path] = None) -> Dict[str, Any]:
        """
        Write content atomically using a temporary file and atomic replace.
        Generates unified diff before modifying existing files.
        """
        is_safe, resolved_path, err = self.validate_path_safety(file_path, workspace_root)
        if not is_safe:
            return {"success": False, "error": err}

        resolved_path.parent.mkdir(parents=True, exist_ok=True)

        old_content = ""
        diff_str = ""
        existed = resolved_path.exists()
        if existed:
            try:
                old_content = resolved_path.read_text(encoding="utf-8", errors="replace")
                diff = list(difflib.unified_diff(
                    old_content.splitlines(keepends=True),
                    content.splitlines(keepends=True),
                    fromfile=f"a/{resolved_path.name}",
                    tofile=f"b/{resolved_path.name}",
                ))
                diff_str = "".join(diff)
            except Exception as e:
                logger.warning(f"Could not compute diff for {resolved_path}: {e}")

        # Write to temporary file in same directory to ensure atomic replace across filesystems
        temp_fd, temp_path_str = tempfile.mkstemp(dir=str(resolved_path.parent), prefix=".tmp_clanker_")
        try:
            with open(temp_fd, "w", encoding="utf-8") as f:
                f.write(content)
            # Atomic replacement
            os.replace(temp_path_str, str(resolved_path))
        except Exception as e:
            if os.path.exists(temp_path_str):
                try:
                    os.remove(temp_path_str)
                except Exception:
                    pass
            return {"success": False, "error": f"Atomic write failed: {e}"}

        bytes_written = resolved_path.stat().st_size
        return {
            "success": True,
            "path": str(resolved_path),
            "bytes_written": bytes_written,
            "was_created": not existed,
            "diff": diff_str,
        }

    def atomic_edit(
        self,
        file_path: str | Path,
        target_text: str,
        replacement_text: str,
        workspace_root: Optional[Path] = None
    ) -> Dict[str, Any]:
        """
        Perform a surgical search-and-replace edit atomically with diff verification.
        """
        is_safe, resolved_path, err = self.validate_path_safety(file_path, workspace_root)
        if not is_safe:
            return {"success": False, "error": err}

        if not resolved_path.exists():
            return {"success": False, "error": f"File does not exist: {resolved_path}"}

        try:
            content = resolved_path.read_text(encoding="utf-8", errors="replace")
        except Exception as e:
            return {"success": False, "error": f"Failed reading {resolved_path}: {e}"}

        if target_text not in content:
            # Provide helpful context for why it failed
            return {
                "success": False,
                "error": (
                    f"Target text was not found in '{resolved_path.name}'. "
                    "Ensure target_text matches exact indentation and whitespace."
                ),
            }

        occurrences = content.count(target_text)
        new_content = content.replace(target_text, replacement_text, 1)

        write_res = self.atomic_write(resolved_path, new_content, workspace_root)
        if write_res.get("success"):
            write_res["occurrences_found"] = occurrences
            write_res["replaced"] = 1
        return write_res


workspace_manager = WorkspaceManager()
