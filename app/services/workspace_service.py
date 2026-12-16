"""
Workspace Service — secure local project workspace management.
Provides file tree exploration, safe reading/writing, git inspection,
and enforces strict directory allowlists and sensitive file protections.
"""
import os
import sys
import subprocess
import threading
import time
from pathlib import Path
from typing import List, Dict, Any, Optional
from sqlalchemy.orm import Session
from sqlalchemy import select

from app.models.project import Project
from app.models.task import Task
from app.models.file_config import ApprovedFolder
from app.core.logging import get_logger

logger = get_logger(__name__)

# Sensitive files that must be protected and never sent to AI context
SENSITIVE_PATTERNS = {
    ".env", ".env.local", ".env.production", "id_rsa", "id_ed25519",
    "credentials.json", "client_secret.json", ".pem", ".key", ".pfx"
}

# Directories to skip when scanning file trees
IGNORED_DIRS = {
    ".git", "node_modules", "venv", ".venv", "__pycache__",
    ".pytest_cache", ".idea", ".vscode", "dist", "build", "coverage", ".gemini"
}

# Supported text extensions for Monaco Editor
TEXT_EXTENSIONS = {
    ".py": "python",
    ".js": "javascript",
    ".mjs": "javascript",
    ".jsx": "javascript",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".html": "html",
    ".htm": "html",
    ".css": "css",
    ".scss": "scss",
    ".json": "json",
    ".md": "markdown",
    ".markdown": "markdown",
    ".txt": "plaintext",
    ".sh": "shell",
    ".bat": "bat",
    ".ps1": "powershell",
    ".yaml": "yaml",
    ".yml": "yaml",
    ".toml": "ini",
    ".ini": "ini",
    ".sql": "sql",
    ".xml": "xml",
    ".svg": "xml",
    ".log": "plaintext",
    ".csv": "plaintext",
    ".rst": "plaintext",
    ".gitignore": "plaintext",
    ".gitattributes": "plaintext",
    ".env": "plaintext",
    ".example": "plaintext",
    ".csproj": "xml",
    ".sln": "plaintext",
    ".cs": "csharp",
    ".go": "go",
    ".rs": "rust",
    ".java": "java",
    ".cpp": "cpp",
    ".c": "c",
    ".h": "c",
    ".vue": "html",
    ".svelte": "html",
    ".php": "php",
    ".rb": "ruby",
}

BINARY_EXTENSIONS = {
    ".png", ".jpg", ".jpeg", ".gif", ".ico", ".webp", ".bmp", ".tif", ".tiff",
    ".pdf", ".zip", ".tar", ".gz", ".7z", ".rar", ".exe", ".dll", ".so",
    ".dylib", ".pyc", ".pyo", ".pyd", ".mp4", ".mov", ".avi", ".mp3", ".wav",
    ".db", ".sqlite", ".sqlite3", ".woff", ".woff2", ".ttf", ".otf", ".eot",
    ".docx", ".xlsx", ".pptx", ".bin", ".obj", ".pdb",
}

MAX_FILE_SIZE_BYTES = 5 * 1024 * 1024  # 5MB max for editor

# Centralized security policy: commands strictly blocked to protect host workstation
DANGEROUS_COMMAND_PATTERNS = [
    r"\bformat\s+[a-zA-Z]:",
    r"\bdiskpart\b",
    r"\bfdisk\b",
    r"\bmkfs\b",
    r"\brmdir\s+/[sS]\s+/[qQ]\s+[a-zA-Z]:\\?$",
    r"\bdel\s+/[fF]\s+/[sS]\s+/[qQ]\s+[a-zA-Z]:\\windows",
    r"\brm\s+-rf\s+/[^a-zA-Z0-9_]*$",
    r"\brm\s+-rf\s+~",
    r"\bremove-item\b.*-recurse\b.*(?:[a-zA-Z]:\\?|\/)",
    r"\bshutdown\s+/[sSrR]",
    r"\brestart-computer\b",
    r"\bstop-computer\b",
    r"\.ssh[\\/](?:id_rsa|id_ed25519|known_hosts)",
    r"\.aws[\\/]credentials",
    r"\bgit\s+push\b.*(?:\s+--force\b|\s+-f\b)",
    r"\bnpm\s+publish\b",
    r"\btwine\s+upload\b",
    r"\b(?:vercel|netlify|flyctl|firebase)\s+deploy\b.*--prod",
    r"\bprisma\s+migrate\s+reset\b",
    r"\balembic\s+downgrade\s+base\b",
    r"\b(?:drop\s+database|drop\s+table)\b",
]

# Safe inspection commands allowed even in RESTRICTED mode
SAFE_READONLY_COMMANDS = (
    "git status", "git diff", "git log", "git branch", "dir", "ls", "type", "cat",
    "echo", "pip list", "npm list", "pnpm list", "node -v", "python -V", "python --version",
    "git show", "whoami", "hostname", "pwd"
)


class WorkspaceService:
    def __init__(self):
        # Base default allowable workspace root
        user_gh = Path.home() / "Documents" / "GitHub"
        self.default_roots = [
            Path(os.getcwd()).resolve(),
        ]
        if user_gh.exists():
            self.default_roots.append(user_gh.resolve())
        qa_root = Path("C:/Clanker-QA").resolve()
        self.default_roots.append(qa_root)
        
        # Load persisted active workspace or default to clanker-agent-sandbox
        self._workspace_state_file = Path("data/active_workspace.json")
        self.active_workspace_path: Optional[str] = self._load_initial_active_workspace()
        self._bg_processes: Dict[int, Dict[str, Any]] = {}
        self._trust_file = Path("data/project_trust.json")
        self._project_trust: Dict[str, Dict[str, Any]] = self._load_project_trust()
        self._cache_lock = threading.RLock()
        self._git_status_cache: Dict[str, tuple[float, Dict[str, Any]]] = {}
        self._git_cache_ttl: float = 2.0
        self._roots_cache: Dict[bool, tuple[float, List[Path]]] = {}
        self._roots_cache_ttl: float = 2.0

    def invalidate_workspace_caches(self, folder_path: Optional[str] = None) -> None:
        """Invalidate short-lived Git, allowed-roots & project context caches after mutations."""
        with self._cache_lock:
            self._roots_cache.clear()
            if folder_path:
                key = str(Path(folder_path).resolve())
                self._git_status_cache.pop(key, None)
            else:
                self._git_status_cache.clear()
        try:
            from app.ai.context_manager import invalidate_project_context_cache
            invalidate_project_context_cache()
        except Exception:
            pass

    def _load_initial_active_workspace(self) -> str:
        """Resolve authoritative active workspace root on startup."""
        try:
            if self._workspace_state_file.exists():
                import json
                with open(self._workspace_state_file, "r", encoding="utf-8") as f:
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
            self._persist_active_workspace(str(sandbox.resolve()))
            return str(sandbox.resolve())

        return str(Path(os.getcwd()).resolve())

    def _persist_active_workspace(self, folder_path: str):
        """Persist active workspace path to disk."""
        try:
            import json
            self._workspace_state_file.parent.mkdir(parents=True, exist_ok=True)
            with open(self._workspace_state_file, "w", encoding="utf-8") as f:
                json.dump({"active_workspace": str(Path(folder_path).resolve())}, f, indent=2)
        except Exception as e:
            logger.warning(f"Failed to persist active workspace: {e}")

    def _load_project_trust(self) -> Dict[str, Dict[str, Any]]:
        """Load persisted project trust settings."""
        try:
            if self._trust_file.exists():
                import json
                with open(self._trust_file, "r", encoding="utf-8") as f:
                    return json.load(f)
        except Exception as e:
            logger.warning(f"Failed to load project trust file: {e}")
        return {}

    def _save_project_trust(self):
        """Persist project trust settings to disk."""
        try:
            import json
            self._trust_file.parent.mkdir(parents=True, exist_ok=True)
            with open(self._trust_file, "w", encoding="utf-8") as f:
                json.dump(self._project_trust, f, indent=2)
        except Exception as e:
            logger.warning(f"Failed to save project trust file: {e}")

    def get_project_trust(self, folder_path: str = "") -> Dict[str, Any]:
        """Get trust information and permission mode for a workspace folder."""
        p = str(Path(folder_path or self.active_workspace_path or os.getcwd()).resolve()).lower()
        if p in self._project_trust:
            return self._project_trust[p]
        # Current repository is trusted by default
        is_curr = p == str(Path(os.getcwd()).resolve()).lower()
        return {
            "is_trusted": is_curr,
            "permission_mode": "TRUSTED" if is_curr else "ASK_FIRST",
            "configured": is_curr,
        }

    def set_project_trust(self, folder_path: str, is_trusted: bool, permission_mode: str = "TRUSTED") -> Dict[str, Any]:
        """Set trust state and permission mode for a workspace folder."""
        p = str(Path(folder_path or self.active_workspace_path or os.getcwd()).resolve()).lower()
        info = {
            "is_trusted": bool(is_trusted),
            "permission_mode": permission_mode if permission_mode in ("TRUSTED", "ASK_FIRST", "AUTONOMOUS", "RESTRICTED") else "TRUSTED",
            "configured": True,
        }
        self._project_trust[p] = info
        self._save_project_trust()
        logger.info(f"Updated trust for '{p}': trusted={is_trusted}, mode={info['permission_mode']}")
        return info

    def validate_command_security(
        self,
        command: str,
        folder_path: str = "",
        permission_mode: Optional[str] = None,
    ) -> tuple[bool, Optional[str]]:
        """
        Centralized security policy layer for all terminal operations.
        Validates against dangerous system destructive operations and enforces permission modes.
        """
        import re
        cmd_clean = command.strip()
        cmd_lower = cmd_clean.lower()

        # 1. Enforce strict blacklist of destructive commands
        for pattern in DANGEROUS_COMMAND_PATTERNS:
            if re.search(pattern, cmd_lower):
                return False, f"SECURITY POLICY VIOLATION: Command matches blocked destructive pattern ({pattern})"

        # 2. Check permission mode
        if permission_mode is None:
            trust_info = self.get_project_trust(folder_path)
            permission_mode = trust_info.get("permission_mode", "TRUSTED")

        if permission_mode == "RESTRICTED":
            is_readonly = any(cmd_lower.startswith(prefix) for prefix in SAFE_READONLY_COMMANDS)
            if not is_readonly:
                return False, f"PERMISSION DENIED: Project is in RESTRICTED mode. Execution of modifying command '{cmd_clean}' requires explicit user authorization."

        return True, None

    def set_active_workspace(self, folder_path: str):
        """Set the active workspace path currently open in CLANKER CODE."""
        try:
            from app.services.project_manager_service import project_manager_service
            _, canonical = project_manager_service.set_active_workspace(folder_path)
            self.active_workspace_path = str(canonical)
            self.invalidate_workspace_caches()
            logger.info(f"Set authoritative active workspace to: {canonical}")
        except Exception as e:
            logger.warning(f"Failed to set active workspace {folder_path}: {e}")

    def get_active_workspace(self) -> Path:
        """Get the active workspace root Path."""
        try:
            from app.services.project_manager_service import project_manager_service
            return project_manager_service.get_active_workspace()
        except Exception:
            if self.active_workspace_path:
                p = Path(self.active_workspace_path).resolve()
                if p.exists() and p.is_dir():
                    return p
            p_str = self._load_initial_active_workspace()
            if p_str:
                p = Path(p_str).resolve()
                if p.exists() and p.is_dir():
                    self.active_workspace_path = str(p)
                    return p
            return Path(os.getcwd()).resolve()

    def _get_allowed_roots(self, db: Optional[Session] = None, use_cache: bool = True) -> List[Path]:
        """Collect all approved roots strictly from active workspace and registered projects (2s TTL cache)."""
        cache_key = db is not None
        if use_cache:
            now = time.monotonic()
            with self._cache_lock:
                cached = self._roots_cache.get(cache_key)
                if cached and (now - cached[0]) < self._roots_cache_ttl:
                    return cached[1]
        roots = []
        act = self.get_active_workspace()
        if act.exists():
            roots.append(act)

        # Include current Clanker IDE repo for project inspection
        curr = Path(os.getcwd()).resolve()
        if curr not in roots:
            roots.append(curr)

        # Include GitHub folder projects (discovered workspaces)
        gh_dir = Path.home() / "Documents" / "GitHub"
        if gh_dir.exists():
            try:
                for item in gh_dir.iterdir():
                    if item.is_dir():
                        p = item.resolve()
                        if p not in roots:
                            roots.append(p)
            except Exception:
                pass

        # Include recent projects
        try:
            from app.services.project_adapter_service import project_adapter_service
            recents = project_adapter_service.load_recent_projects()
            for r in recents:
                p = Path(r.get("path", "")).resolve()
                if p.exists() and p.is_dir() and p not in roots:
                    roots.append(p)
        except Exception:
            pass

        if db:
            # Add folders from approved_folders
            try:
                approved = db.scalars(select(ApprovedFolder)).all()
                for f in approved:
                    p = Path(f.path).resolve()
                    if p.exists() and p not in roots:
                        roots.append(p)
            except Exception:
                pass
            # Add folders from projects
            try:
                projects = db.scalars(select(Project)).all()
                for pr in projects:
                    if pr.folder_path:
                        p = Path(pr.folder_path).resolve()
                        if p.exists() and p not in roots:
                            roots.append(p)
            except Exception:
                pass
        with self._cache_lock:
            self._roots_cache[cache_key] = (time.monotonic(), roots)
        return roots

    def is_safe_path(self, target_path: str, db: Optional[Session] = None) -> bool:
        """
        Validate that target_path is within an authorized workspace root.
        Prevents path traversal attacks and arbitrary OS filesystem access.
        """
        try:
            target = Path(target_path).resolve()
            roots = self._get_allowed_roots(db, use_cache=True)
            for root in roots:
                try:
                    target.relative_to(root)
                    return True
                except ValueError:
                    continue
            if db is not None:
                fresh_roots = self._get_allowed_roots(db, use_cache=False)
                for root in fresh_roots:
                    try:
                        target.relative_to(root)
                        return True
                    except ValueError:
                        continue
        except Exception as e:
            logger.warning(f"Path safety check failed for {target_path}: {e}")
            return False
        return False

    def is_sensitive(self, filename: str) -> bool:
        """Check if filename matches sensitive credentials or keys."""
        name_lower = filename.lower()
        if name_lower in SENSITIVE_PATTERNS:
            return True
        for pat in SENSITIVE_PATTERNS:
            if pat.startswith(".") and name_lower.endswith(pat):
                return True
            if pat in name_lower and any(kw in name_lower for kw in ["secret", "credential", "private", "key"]):
                return True
        return False

    def is_binary(self, path: Path, quick_extension_only: bool = False) -> bool:
        """Detect binary files cleanly, using O(1) extension mapping during tree scans."""
        ext = path.suffix.lower()
        if ext in TEXT_EXTENSIONS:
            return False
        if ext in BINARY_EXTENSIONS:
            return True
        if quick_extension_only:
            return False
        try:
            with open(path, "rb") as f:
                chunk = f.read(1024)
                if b"\x00" in chunk:
                    return True
        except Exception:
            return True
        return False

    def list_workspaces(self, db: Session) -> List[Dict[str, Any]]:
        """List active and configured project workspaces with dynamic active flag."""
        workspaces = []
        active_root = self.get_active_workspace().resolve()
        current_repo = Path(os.getcwd()).resolve()

        # 1. Registered projects from database
        projects = db.scalars(select(Project)).all()
        for p in projects:
            p_path = p.folder_path or ""
            if p_path and Path(p_path).resolve() != current_repo:
                resolved_p = Path(p_path).resolve()
                workspaces.append({
                    "id": f"proj_{p.id}",
                    "name": p.name,
                    "path": str(resolved_p),
                    "is_current": (resolved_p == active_root),
                    "exists": resolved_p.exists(),
                })

        # 2. Check for clanker-agent-sandbox specifically in ~/Documents/GitHub
        user_sandbox = Path.home() / "Documents" / "GitHub" / "clanker-agent-sandbox"
        if user_sandbox.exists() and not any(w["path"] == str(user_sandbox.resolve()) for w in workspaces):
            workspaces.insert(0, {
                "id": "clanker_agent_sandbox",
                "name": "clanker-agent-sandbox",
                "path": str(user_sandbox.resolve()),
                "is_current": (user_sandbox.resolve() == active_root),
                "exists": True,
            })

        # 3. Other GitHub folder subprojects
        gh_dir = Path.home() / "Documents" / "GitHub"
        if gh_dir.exists():
            try:
                for item in gh_dir.iterdir():
                    if item.is_dir() and item.resolve() != current_repo and not any(w["path"] == str(item.resolve()) for w in workspaces):
                        resolved_item = item.resolve()
                        workspaces.append({
                            "id": f"gh_{item.name}",
                            "name": item.name,
                            "path": str(resolved_item),
                            "is_current": (resolved_item == active_root),
                            "exists": True,
                        })
            except Exception:
                pass

        # 4. Clanker IDE host repo itself (clearly marked as host codebase)
        workspaces.append({
            "id": "current_repo",
            "name": f"{current_repo.name} (Clanker IDE Host)",
            "path": str(current_repo),
            "is_current": (current_repo == active_root),
            "exists": current_repo.exists(),
        })

        return workspaces

    def _dir_has_visible_children(self, dir_path: Path) -> bool:
        """Fast peek using os.scandir without sorting or statting every child."""
        try:
            with os.scandir(dir_path) as it:
                for entry in it:
                    if entry.name not in IGNORED_DIRS:
                        return True
        except Exception:
            pass
        return False

    def _scan_dir_entries(self, p: Path, depth: int, max_depth: int) -> Dict[str, Any]:
        """Fast os.scandir-based tree node builder avoiding per-file content reads."""
        children = []
        has_children = False
        lazy = False

        if depth <= max_depth:
            try:
                raw_entries = []
                with os.scandir(p) as it:
                    for entry in it:
                        if entry.name in IGNORED_DIRS:
                            continue
                        try:
                            is_d = entry.is_dir(follow_symlinks=False)
                        except OSError:
                            continue
                        raw_entries.append((not is_d, entry.name.lower(), entry, is_d))

                raw_entries.sort(key=lambda item: (item[0], item[1]))
                has_children = len(raw_entries) > 0

                for _, _, entry, is_d in raw_entries:
                    is_sens = self.is_sensitive(entry.name)
                    if is_d:
                        children.append(self._scan_dir_entries(Path(entry.path), depth + 1, max_depth))
                    else:
                        ext = Path(entry.name).suffix.lower()
                        try:
                            sz = entry.stat(follow_symlinks=False).st_size
                        except OSError:
                            sz = 0
                        children.append({
                            "name": entry.name,
                            "path": str(Path(entry.path).resolve()),
                            "is_dir": False,
                            "size": sz,
                            "extension": ext,
                            "language": TEXT_EXTENSIONS.get(ext, "plaintext"),
                            "is_sensitive": is_sens,
                            "is_binary": True if (is_sens or ext in BINARY_EXTENSIONS) else False,
                        })
            except PermissionError:
                pass
        else:
            has_children = self._dir_has_visible_children(p)
            lazy = has_children

        return {
            "name": p.name,
            "path": str(p.resolve()),
            "is_dir": True,
            "has_children": has_children,
            "lazy": lazy,
            "children": children,
        }

    def get_file_tree(self, folder_path: str, db: Optional[Session] = None, max_depth: int = 3) -> Dict[str, Any]:
        """
        Build a fast navigable file tree for the project explorer using os.scandir.
        Caps initial depth (default 3) with lazy sub-folder metadata so large repos open immediately.
        """
        if not self.is_safe_path(folder_path, db):
            raise PermissionError(f"Access denied: '{folder_path}' is outside approved workspaces.")

        root = Path(folder_path).resolve()
        if not root.exists() or not root.is_dir():
            raise FileNotFoundError(f"Workspace directory not found: '{folder_path}'")

        self.set_active_workspace(folder_path)
        return self._scan_dir_entries(root, 1, max_depth)

    def get_directory_children(self, dir_path: str, db: Optional[Session] = None, depth: int = 2) -> Dict[str, Any]:
        """Lazy-load children for a specific subdirectory inside an approved workspace."""
        if not self.is_safe_path(dir_path, db):
            raise PermissionError(f"Access denied: '{dir_path}' is outside approved workspaces.")
        target = Path(dir_path).resolve()
        if not target.exists() or not target.is_dir():
            raise FileNotFoundError(f"Directory not found: '{dir_path}'")
        return self._scan_dir_entries(target, 1, depth)

    def read_file(self, file_path: str, db: Optional[Session] = None) -> Dict[str, Any]:
        """Read a project text file safely for editor display."""
        if not self.is_safe_path(file_path, db):
            raise PermissionError(f"Access denied: '{file_path}' is outside approved workspaces.")

        p = Path(file_path).resolve()
        if not p.exists():
            raise FileNotFoundError(f"File not found: '{file_path}'")
        if p.is_dir():
            raise IsADirectoryError(f"Cannot read directory as file: '{file_path}'")

        stat = p.stat()
        if stat.st_size > MAX_FILE_SIZE_BYTES:
            raise ValueError(f"File size ({stat.st_size / 1024 / 1024:.1f} MB) exceeds editor limit (5 MB)")

        if self.is_binary(p):
            return {
                "path": str(p),
                "name": p.name,
                "is_binary": True,
                "content": "[Binary or media file cannot be rendered in text editor]",
                "language": "plaintext",
                "size": stat.st_size,
                "mtime": stat.st_mtime,
            }

        encoding_used = "utf-8"
        try:
            content = p.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            try:
                content = p.read_text(encoding="cp1252")
                encoding_used = "windows-1252"
            except Exception as e:
                raise ValueError(f"Unable to decode text file: {e}")

        # Detect line endings
        line_endings = "CRLF" if "\r\n" in content else "LF"

        ext = p.suffix.lower()
        return {
            "path": str(p),
            "name": p.name,
            "is_binary": False,
            "content": content,
            "language": TEXT_EXTENSIONS.get(ext, "plaintext"),
            "encoding": encoding_used,
            "line_endings": line_endings,
            "size": stat.st_size,
            "mtime": stat.st_mtime,
            "is_sensitive": self.is_sensitive(p.name),
        }

    def write_file(self, file_path: str, content: str, db: Optional[Session] = None) -> Dict[str, Any]:
        """Write content to file atomically."""
        if not self.is_safe_path(file_path, db):
            raise PermissionError(f"Access denied: '{file_path}' is outside approved workspaces.")

        p = Path(file_path).resolve()
        act = self.get_active_workspace()
        if act.exists():
            try:
                p.relative_to(act)
            except ValueError:
                raise PermissionError(f"Access denied: '{file_path}' is outside active workspace '{act}'.")

        p.parent.mkdir(parents=True, exist_ok=True)

        temp_path = p.with_suffix(f"{p.suffix}.clanker_tmp")
        try:
            temp_path.write_text(content, encoding="utf-8", newline="")
            temp_path.replace(p)
        except Exception:
            # Fallback direct write
            p.write_text(content, encoding="utf-8", newline="")
            if temp_path.exists():
                temp_path.unlink()

        stat = p.stat()
        self.invalidate_workspace_caches(str(act) if act.exists() else None)
        logger.info(f"Saved file {p} ({stat.st_size} bytes)")
        return {
            "success": True,
            "path": str(p),
            "size": stat.st_size,
            "mtime": stat.st_mtime,
        }

    def create_node(self, target_path: str, is_dir: bool = False, db: Optional[Session] = None) -> Dict[str, Any]:
        """Create a new file or directory."""
        if not self.is_safe_path(target_path, db):
            raise PermissionError(f"Access denied: '{target_path}' is outside approved workspaces.")

        p = Path(target_path).resolve()
        if p.exists():
            raise FileExistsError(f"Path already exists: '{target_path}'")

        if is_dir:
            p.mkdir(parents=True, exist_ok=True)
        else:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("", encoding="utf-8")

        self.invalidate_workspace_caches()
        return {"success": True, "path": str(p), "is_dir": is_dir}

    def delete_node(self, target_path: str, db: Optional[Session] = None) -> Dict[str, Any]:
        """Delete a file or directory with safety boundary checks."""
        if not self.is_safe_path(target_path, db):
            raise PermissionError(f"Access denied: '{target_path}' is outside approved workspaces.")

        p = Path(target_path).resolve()
        # Protect root folders
        roots = self._get_allowed_roots(db)
        if p in roots:
            raise PermissionError("Cannot delete project workspace root directory.")

        if not p.exists():
            raise FileNotFoundError(f"Path not found: '{target_path}'")

        if p.is_dir():
            import shutil
            shutil.rmtree(p)
        else:
            p.unlink()

        self.invalidate_workspace_caches()
        return {"success": True, "deleted_path": str(p)}

    def rename_node(self, target_path: str, new_name: str, db: Optional[Session] = None) -> Dict[str, Any]:
        """Safely rename a file or directory within its current parent."""
        if not self.is_safe_path(target_path, db):
            raise PermissionError(f"Access denied: '{target_path}' is outside approved workspaces.")

        clean_name = Path(new_name).name.strip()
        if not clean_name or "/" in new_name or "\\" in new_name or clean_name in (".", ".."):
            raise ValueError(f"Invalid target name: '{new_name}'")

        p = Path(target_path).resolve()
        if not p.exists():
            raise FileNotFoundError(f"Path not found: '{target_path}'")

        roots = self._get_allowed_roots(db)
        if p in roots:
            raise PermissionError("Cannot rename project workspace root directory.")

        dest = p.parent / clean_name
        if dest.exists():
            raise FileExistsError(f"Destination already exists: '{clean_name}'")

        if not self.is_safe_path(str(dest), db):
            raise PermissionError("Destination is outside approved workspaces.")

        p.rename(dest)
        self.invalidate_workspace_caches()
        return {"success": True, "old_path": str(p), "new_path": str(dest), "name": clean_name}

    def move_node(self, source_path: str, target_path: str, overwrite: bool = False, db: Optional[Session] = None) -> Dict[str, Any]:
        """Safely move a file or directory to a new target path within approved workspaces."""
        if not self.is_safe_path(source_path, db):
            raise PermissionError(f"Access denied: '{source_path}' is outside approved workspaces.")
        if not self.is_safe_path(target_path, db):
            raise PermissionError(f"Access denied: '{target_path}' is outside approved workspaces.")

        src = Path(source_path).resolve()
        dst = Path(target_path).resolve()

        if not src.exists():
            raise FileNotFoundError(f"Source path not found: '{source_path}'")

        roots = self._get_allowed_roots(db)
        if src in roots:
            raise PermissionError("Cannot move a project workspace root directory.")

        if dst.exists() and dst.is_dir() and not (dst == src.parent):
            dst = dst / src.name

        if dst.exists() and not overwrite:
            raise FileExistsError(f"Destination already exists: '{dst}'")

        dst.parent.mkdir(parents=True, exist_ok=True)
        import shutil
        if overwrite and dst.exists():
            if dst.is_dir():
                shutil.rmtree(dst)
            else:
                dst.unlink()

        shutil.move(str(src), str(dst))
        self.invalidate_workspace_caches()
        return {"success": True, "source": str(src), "destination": str(dst), "name": dst.name}

    def copy_node(self, source_path: str, target_path: str, overwrite: bool = False, db: Optional[Session] = None) -> Dict[str, Any]:
        """Safely copy or duplicate a file or directory to a new target path."""
        if not self.is_safe_path(source_path, db):
            raise PermissionError(f"Access denied: '{source_path}' is outside approved workspaces.")
        if not self.is_safe_path(target_path, db):
            raise PermissionError(f"Access denied: '{target_path}' is outside approved workspaces.")

        src = Path(source_path).resolve()
        dst = Path(target_path).resolve()

        if not src.exists():
            raise FileNotFoundError(f"Source path not found: '{source_path}'")

        if dst.exists() and not overwrite:
            raise FileExistsError(f"Destination already exists: '{dst}'")

        dst.parent.mkdir(parents=True, exist_ok=True)
        import shutil
        if src.is_dir():
            if dst.exists() and overwrite:
                shutil.rmtree(dst)
            shutil.copytree(str(src), str(dst))
        else:
            shutil.copy2(str(src), str(dst))

        self.invalidate_workspace_caches()
        return {"success": True, "source": str(src), "destination": str(dst), "name": dst.name}

    def search_files_by_name(self, folder_path: str, query: str, max_results: int = 50, db: Optional[Session] = None) -> List[Dict[str, Any]]:
        """Search for files in workspace matching a name or path fragment."""
        if not self.is_safe_path(folder_path, db):
            raise PermissionError(f"Access denied: '{folder_path}' is outside approved workspaces.")

        root = Path(folder_path).resolve()
        if not root.exists() or not root.is_dir():
            return []

        q = query.lower().strip()
        results = []
        for p in root.rglob("*"):
            if any(part in IGNORED_DIRS for part in p.parts):
                continue
            if self.is_sensitive(p.name):
                continue
            rel = str(p.relative_to(root)).replace("\\", "/")
            if not q or q in p.name.lower() or q in rel.lower():
                ext = p.suffix.lower()
                results.append({
                    "name": p.name,
                    "relative_path": rel,
                    "path": str(p),
                    "is_dir": p.is_dir(),
                    "size": p.stat().st_size if p.is_file() else 0,
                    "language": TEXT_EXTENSIONS.get(ext, "plaintext"),
                })
                if len(results) >= max_results:
                    break
        return results

    def format_code(self, file_path: str, content: Optional[str] = None, db: Optional[Session] = None) -> Dict[str, Any]:
        """Format source code using language formatters or fallback indentation."""
        if not self.is_safe_path(file_path, db):
            raise PermissionError(f"Access denied: '{file_path}' is outside approved workspaces.")

        p = Path(file_path).resolve()
        text = content if content is not None else (p.read_text(encoding="utf-8") if p.exists() else "")
        ext = p.suffix.lower()
        formatted = text

        if ext == ".json":
            try:
                import json
                data = json.loads(text)
                formatted = json.dumps(data, indent=2) + "\n"
            except Exception:
                pass
        elif ext == ".py":
            try:
                import autopep8
                formatted = autopep8.fix_code(text)
            except ImportError:
                pass

        return {
            "success": True,
            "path": str(p),
            "formatted_content": formatted,
            "changed": (formatted != text),
        }

    def get_git_status(self, folder_path: str, db: Optional[Session] = None, force_refresh: bool = False) -> Dict[str, Any]:
        """Inspect Git branch and uncommitted status via a single porcelain subprocess + 2s cache."""
        if not self.is_safe_path(folder_path, db):
            raise PermissionError("Path outside approved workspaces.")

        p = Path(folder_path).resolve()
        if not (p / ".git").exists():
            return {"is_git": False, "branch": "", "clean": True, "files": []}

        cache_key = str(p)
        now = time.monotonic()
        with self._cache_lock:
            cached = self._git_status_cache.get(cache_key)
            if not force_refresh and cached and (now - cached[0]) < self._git_cache_ttl:
                return cached[1]

        try:
            # Single subprocess returning branch header (## branch...remote) + porcelain entries
            status_out = subprocess.run(
                ["git", "status", "--porcelain=v1", "-b"],
                cwd=str(p),
                capture_output=True,
                text=True,
                timeout=5,
            )
            raw_lines = status_out.stdout.splitlines()
            branch = "HEAD"
            files = []
            for line in raw_lines:
                if line.startswith("## "):
                    hdr = line[3:].strip()
                    if hdr.startswith("No commits yet on "):
                        branch = hdr.replace("No commits yet on ", "").strip()
                    elif hdr.startswith("HEAD ("):
                        branch = "HEAD"
                    else:
                        branch = hdr.split("...", 1)[0].strip() or "HEAD"
                elif line.strip():
                    status_code = line[:2].strip()
                    file_rel = line[3:].strip()
                    files.append({"status": status_code, "file": file_rel})

            res = {
                "is_git": True,
                "branch": branch,
                "clean": len(files) == 0,
                "files": files,
                "summary": f"{len(files)} changed file{'s' if len(files) != 1 else ''}" if files else "Working tree clean",
            }
            with self._cache_lock:
                self._git_status_cache[cache_key] = (time.monotonic(), res)
            return res
        except Exception as e:
            logger.error(f"Failed to get git status for {folder_path}: {e}")
            return {"is_git": True, "error": str(e), "files": []}

    def git_commit(
        self,
        folder_path: str,
        message: str,
        files: Optional[List[str]] = None,
        db: Optional[Session] = None,
    ) -> Dict[str, Any]:
        """Stage files and commit in the workspace Git repository."""
        if not self.is_safe_path(folder_path, db):
            raise PermissionError("Path outside approved workspaces.")

        p = Path(folder_path).resolve()
        if not (p / ".git").exists():
            raise ValueError(f"Directory is not a Git repository: {folder_path}")

        if not message or not message.strip():
            raise ValueError("Commit message cannot be empty.")

        try:
            # Stage files
            if files and len(files) > 0:
                for f in files:
                    subprocess.run(["git", "add", f], cwd=str(p), check=True, capture_output=True, text=True, timeout=10)
            else:
                subprocess.run(["git", "add", "."], cwd=str(p), check=True, capture_output=True, text=True, timeout=10)

            commit_res = subprocess.run(
                ["git", "commit", "-m", message.strip()],
                cwd=str(p),
                capture_output=True,
                text=True,
                timeout=15,
            )

            branch_res = subprocess.run(["git", "branch", "--show-current"], cwd=str(p), capture_output=True, text=True, timeout=5)
            branch = branch_res.stdout.strip() or "HEAD"

            log_res = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=str(p), capture_output=True, text=True, timeout=5)
            commit_hash = log_res.stdout.strip()
            self.invalidate_workspace_caches(str(p))

            return {
                "success": commit_res.returncode == 0,
                "exit_code": commit_res.returncode,
                "commit_hash": commit_hash,
                "branch": branch,
                "message": message.strip(),
                "output": commit_res.stdout.strip() or commit_res.stderr.strip(),
            }
        except subprocess.CalledProcessError as e:
            return {"success": False, "error": e.stderr or str(e)}
        except Exception as e:
            logger.error(f"Git commit failed: {e}")
            return {"success": False, "error": str(e)}

    def git_push(
        self,
        folder_path: str,
        remote: str = "origin",
        branch: Optional[str] = None,
        db: Optional[Session] = None,
    ) -> Dict[str, Any]:
        """Push commits to remote Git repository."""
        if not self.is_safe_path(folder_path, db):
            raise PermissionError("Path outside approved workspaces.")

        p = Path(folder_path).resolve()
        if not (p / ".git").exists():
            raise ValueError(f"Directory is not a Git repository: {folder_path}")

        try:
            if not branch:
                b_res = subprocess.run(["git", "branch", "--show-current"], cwd=str(p), capture_output=True, text=True, timeout=5)
                branch = b_res.stdout.strip() or "main"

            push_res = subprocess.run(
                ["git", "push", "-u", remote, branch],
                cwd=str(p),
                capture_output=True,
                text=True,
                timeout=45,
            )

            success = push_res.returncode == 0
            output = push_res.stdout.strip() or push_res.stderr.strip()
            return {
                "success": success,
                "exit_code": push_res.returncode,
                "remote": remote,
                "branch": branch,
                "output": output,
                "message": f"Successfully pushed to {remote}/{branch}" if success else f"Push failed: {output}",
            }
        except Exception as e:
            logger.error(f"Git push failed: {e}")
            return {"success": False, "error": str(e)}

    def git_pull(
        self,
        folder_path: str,
        remote: str = "origin",
        branch: Optional[str] = None,
        db: Optional[Session] = None,
    ) -> Dict[str, Any]:
        """Pull latest changes from remote Git repository."""
        if not self.is_safe_path(folder_path, db):
            raise PermissionError("Path outside approved workspaces.")

        p = Path(folder_path).resolve()
        if not (p / ".git").exists():
            raise ValueError(f"Directory is not a Git repository: {folder_path}")

        try:
            pull_cmd = ["git", "pull"]
            if branch:
                pull_cmd.extend([remote, branch])

            pull_res = subprocess.run(pull_cmd, cwd=str(p), capture_output=True, text=True, timeout=45)
            success = pull_res.returncode == 0
            output = pull_res.stdout.strip() or pull_res.stderr.strip()
            self.invalidate_workspace_caches(str(p))
            return {
                "success": success,
                "exit_code": pull_res.returncode,
                "output": output,
                "message": "Git pull completed successfully" if success else f"Pull failed: {output}",
            }
        except Exception as e:
            logger.error(f"Git pull failed: {e}")
            return {"success": False, "error": str(e)}

    def create_github_repository(
        self,
        name: str,
        description: str = "",
        is_private: bool = False,
        token: Optional[str] = None,
        db: Optional[Session] = None,
    ) -> Dict[str, Any]:
        """
        Create a new remote repository on GitHub via API, initialize it locally in
        the user's GitHub directory, push the initial commit, and switch active workspace.
        """
        import re
        import json
        import urllib.request
        import urllib.error

        clean_name = name.strip()
        if not clean_name:
            raise ValueError("Repository name cannot be empty.")
        if not re.match(r"^[A-Za-z0-9_.-]+$", clean_name):
            raise ValueError("Repository name contains invalid characters. Use letters, numbers, hyphens, and underscores.")

        # 1. Resolve GitHub token
        gh_token = token or os.getenv("GITHUB_TOKEN") or os.getenv("GH_TOKEN")
        gh_user = None

        if not gh_token:
            # Try git credential fill
            try:
                proc = subprocess.run(
                    ["git", "credential", "fill"],
                    input="protocol=https\nhost=github.com\n",
                    capture_output=True,
                    text=True,
                    timeout=5,
                )
                if proc.returncode == 0:
                    pw_match = re.search(r"^password=(.+)$", proc.stdout, re.MULTILINE)
                    un_match = re.search(r"^username=(.+)$", proc.stdout, re.MULTILINE)
                    if pw_match:
                        gh_token = pw_match.group(1).strip()
                    if un_match:
                        gh_user = un_match.group(1).strip()
            except Exception as e:
                logger.debug(f"Failed to extract credentials from git credential manager: {e}")

        if not gh_token:
            raise ValueError(
                "No GitHub token found. Please configure a GitHub token with 'repo' scope or store it in Windows Credential Manager."
            )

        # 2. Call GitHub REST API to create repository
        api_url = "https://api.github.com/user/repos"
        payload = json.dumps({
            "name": clean_name,
            "description": description or f"Created via Clanker AI Assistant",
            "private": bool(is_private),
            "auto_init": False,
        }).encode("utf-8")

        headers = {
            "Authorization": f"token {gh_token}",
            "Accept": "application/vnd.github.v3+json",
            "User-Agent": "Clanker-AI-Assistant",
            "Content-Type": "application/json",
        }

        req = urllib.request.Request(api_url, data=payload, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                repo_data = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            err_body = e.read().decode("utf-8", errors="replace")
            try:
                err_json = json.loads(err_body)
                msg = err_json.get("message", err_body)
                errors = err_json.get("errors", [])
                if errors:
                    msg += ": " + "; ".join(er.get("message", str(er)) for er in errors)
            except Exception:
                msg = err_body
            raise ValueError(f"GitHub API Error ({e.code}): {msg}")
        except Exception as e:
            raise ValueError(f"Failed to connect to GitHub API: {e}")

        clone_url = repo_data.get("clone_url")
        html_url = repo_data.get("html_url")
        owner_login = repo_data.get("owner", {}).get("login") or gh_user or "ashmit751"

        # 3. Create local repository directory
        gh_dir = Path.home() / "Documents" / "GitHub"
        gh_dir.mkdir(parents=True, exist_ok=True)
        target_dir = (gh_dir / clean_name).resolve()
        target_dir.mkdir(parents=True, exist_ok=True)

        # 4. Initialize local git repository
        try:
            # git init
            subprocess.run(["git", "init"], cwd=str(target_dir), check=True, capture_output=True, text=True, timeout=10)
            subprocess.run(["git", "checkout", "-B", "main"], cwd=str(target_dir), check=True, capture_output=True, text=True, timeout=10)

            # Write initial README
            readme_path = target_dir / "README.md"
            if not readme_path.exists():
                readme_path.write_text(
                    f"# {clean_name}\n\n{description or 'Repository created with Clanker AI Assistant.'}\n\n## Getting Started\n\n```bash\n# Development commands\n```\n",
                    encoding="utf-8"
                )

            # git add & commit
            subprocess.run(["git", "add", "."], cwd=str(target_dir), check=True, capture_output=True, text=True, timeout=10)
            subprocess.run(["git", "commit", "-m", "Initial commit from Clanker"], cwd=str(target_dir), check=True, capture_output=True, text=True, timeout=10)

            # git remote add origin
            rem_chk = subprocess.run(["git", "remote"], cwd=str(target_dir), capture_output=True, text=True, timeout=5)
            if "origin" in rem_chk.stdout:
                subprocess.run(["git", "remote", "set-url", "origin", clone_url], cwd=str(target_dir), check=True, capture_output=True, text=True, timeout=5)
            else:
                subprocess.run(["git", "remote", "add", "origin", clone_url], cwd=str(target_dir), check=True, capture_output=True, text=True, timeout=5)

            # git push
            push_res = subprocess.run(["git", "push", "-u", "origin", "main"], cwd=str(target_dir), capture_output=True, text=True, timeout=30)
            logger.info(f"Pushed initial commit to GitHub ({clone_url}): {push_res.stdout or push_res.stderr}")
        except Exception as e:
            logger.warning(f"Local git setup warning for {clean_name}: {e}")

        # 5. Register in DB Project table if db provided
        if db:
            from app.models.project import Project
            try:
                existing = db.scalars(select(Project).where(Project.name == clean_name)).first()
                if not existing:
                    proj = Project(
                        name=clean_name,
                        description=description,
                        folder_path=str(target_dir),
                        status="active"
                    )
                    db.add(proj)
                    db.commit()
            except Exception as e:
                logger.warning(f"Failed to record project in DB: {e}")

        # 6. Switch active workspace to this new repo and navigate terminals
        self.set_active_workspace(str(target_dir))
        from app.services.terminal_service import terminal_service
        nav_count = terminal_service.navigate_all_sessions(str(target_dir))

        logger.info(f"Created new GitHub repository {clean_name} at {target_dir}")
        return {
            "success": True,
            "name": clean_name,
            "owner": owner_login,
            "path": str(target_dir),
            "html_url": html_url,
            "clone_url": clone_url,
            "is_private": is_private,
            "terminals_navigated": nav_count,
            "message": f"Successfully created GitHub repository '{owner_login}/{clean_name}' and initialized local workspace.",
        }

    def git_diff(
        self,
        folder_path: str,
        file_path: Optional[str] = None,
        staged: bool = False,
        db: Optional[Session] = None,
    ) -> Dict[str, Any]:
        """Get git diff for uncommitted changes."""
        if not self.is_safe_path(folder_path, db):
            raise PermissionError("Path outside approved workspaces.")

        p = Path(folder_path).resolve()
        if not (p / ".git").exists():
            raise ValueError(f"Directory is not a Git repository: {folder_path}")

        try:
            cmd = ["git", "diff"]
            if staged:
                cmd.append("--cached")
            if file_path:
                cmd.extend(["--", file_path])

            diff_res = subprocess.run(
                cmd,
                cwd=str(p),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=15,
            )
            stdout = diff_res.stdout or ""

            original_content = ""
            modified_content = ""
            if file_path:
                clean_rel = file_path.replace("\\", "/").lstrip("/")
                try:
                    head_res = subprocess.run(
                        ["git", "show", f"HEAD:{clean_rel}"],
                        cwd=str(p),
                        capture_output=True,
                        text=True,
                        encoding="utf-8",
                        errors="replace",
                        timeout=5,
                    )
                    if head_res.returncode == 0:
                        original_content = head_res.stdout
                except Exception:
                    pass

                target_disk = (p / file_path).resolve()
                if target_disk.exists() and target_disk.is_file():
                    try:
                        with open(target_disk, "r", encoding="utf-8", errors="replace") as f:
                            modified_content = f.read()
                    except Exception:
                        pass

            return {
                "success": True,
                "diff": stdout.strip(),
                "is_empty": len(stdout.strip()) == 0,
                "original_content": original_content,
                "modified_content": modified_content,
            }
        except Exception as e:
            return {"success": False, "error": str(e)}

    def git_revert_file(self, folder_path: str, file_path: str, db: Optional[Session] = None) -> Dict[str, Any]:
        """Revert uncommitted changes in a specific file."""
        if not self.is_safe_path(folder_path, db):
            raise PermissionError("Path outside approved workspaces.")
        p = Path(folder_path).resolve()
        try:
            res = subprocess.run(
                ["git", "checkout", "HEAD", "--", file_path],
                cwd=str(p),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=10,
            )
            self.invalidate_workspace_caches(str(p))
            return {
                "success": res.returncode == 0,
                "output": (res.stdout or res.stderr).strip() or f"Reverted {file_path}",
            }
        except Exception as e:
            return {"success": False, "error": str(e)}

    def run_command(
        self,
        folder_path: str = "",
        command: str = "",
        timeout: int = 60,
        is_daemon: bool = False,
        db: Optional[Session] = None,
    ) -> Dict[str, Any]:
        """
        Execute a shell command inside the workspace directory.
        Supports both synchronous one-shot commands and persistent background dev servers.
        """
        import time
        import threading
        from datetime import datetime

        if not folder_path or not str(folder_path).strip():
            p = self.get_active_workspace()
        else:
            p = Path(folder_path).resolve()
            if not p.exists() or not p.is_dir():
                p = self.get_active_workspace()

        if not command or not command.strip():
            raise ValueError("Command cannot be empty.")

        # Security Policy validation
        is_safe, sec_error = self.validate_command_security(command, str(p))
        if not is_safe:
            logger.warning(f"Command blocked by security policy in {p}: '{command}' -> {sec_error}")
            return {
                "success": False,
                "exit_code": 126,
                "command": command,
                "cwd": str(p),
                "error": sec_error,
                "output": f"[SECURITY POLICY VIOLATION]\n{sec_error}",
            }

        # Setup environment with workspace venv support if available
        env = os.environ.copy()
        venv_scripts = p / "venv" / "Scripts"
        dot_venv_scripts = p / ".venv" / "Scripts"
        venv_bin = p / "venv" / "bin"
        dot_venv_bin = p / ".venv" / "bin"

        path_prefix = []
        if venv_scripts.exists():
            path_prefix.append(str(venv_scripts))
        elif dot_venv_scripts.exists():
            path_prefix.append(str(dot_venv_scripts))
        elif venv_bin.exists():
            path_prefix.append(str(venv_bin))
        elif dot_venv_bin.exists():
            path_prefix.append(str(dot_venv_bin))

        if path_prefix:
            env["PATH"] = os.pathsep.join(path_prefix) + os.pathsep + env.get("PATH", "")
            if "VIRTUAL_ENV" not in env:
                env["VIRTUAL_ENV"] = str(p / "venv") if (p / "venv").exists() else str(p / ".venv")
        elif sys.prefix != sys.base_prefix:
            active_scripts = Path(sys.executable).parent
            if active_scripts.exists():
                env["PATH"] = str(active_scripts) + os.pathsep + env.get("PATH", "")
                if "VIRTUAL_ENV" not in env:
                    env["VIRTUAL_ENV"] = sys.prefix

        # Auto-detect long-running dev servers and web hosts
        daemon_keywords = (
            "npm run dev", "npm start", "npx vite", "yarn dev", "yarn start", "pnpm dev",
            "http.server", "uvicorn", "live-server", "http-server", "flask run",
            "nodemon", "serve -s", "python -m http.server", "vite", "gatsby develop"
        )
        cmd_lower = command.lower().strip()
        is_server_launch = is_daemon or any(k in cmd_lower for k in daemon_keywords)

        if is_server_launch:
            try:
                # Check if dev server is already running for this workspace directory
                if hasattr(self, "_bg_processes"):
                    for bpid, binfo in list(self._bg_processes.items()):
                        if binfo.get("cwd") == str(p) and binfo["process"].poll() is None:
                            logger.info(f"Dev server for {p} is already running on PID {bpid} ({binfo.get('url', 'URL unknown')})")
                            return {
                                "success": True,
                                "status": "RUNNING_IN_BACKGROUND",
                                "pid": bpid,
                                "command": binfo["command"],
                                "cwd": str(p),
                                "url": binfo.get("url"),
                                "port": binfo.get("port"),
                                "verified_live": binfo.get("verified_live", True),
                                "message": f"Dev server already running for this project (PID {bpid}) at {binfo.get('url', 'http://localhost')}",
                            }

                proc = subprocess.Popen(
                    command,
                    shell=True,
                    cwd=str(p),
                    env=env,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    bufsize=1,
                    encoding="utf-8",
                    errors="replace",
                )

                # Collect initial startup lines in background thread
                startup_lines = []
                def read_stdout():
                    try:
                        for line in iter(proc.stdout.readline, ""):
                            startup_lines.append(line)
                            if len(startup_lines) >= 35:
                                break
                    except Exception:
                        pass

                t = threading.Thread(target=read_stdout, daemon=True)
                t.start()
                t.join(timeout=3.0)

                poll = proc.poll()
                startup_output = "".join(startup_lines).strip()

                if poll is not None:
                    # Exited immediately (e.g. port conflict or error)
                    from app.services.error_intelligence_service import error_intelligence_service
                    diag = error_intelligence_service.diagnose_error(
                        command=command,
                        stdout=startup_output,
                        stderr="",
                        exit_code=poll,
                        cwd=str(p),
                    )
                    return {
                        "success": poll == 0,
                        "exit_code": poll,
                        "command": command,
                        "cwd": str(p),
                        "output": startup_output or f"Process exited immediately with code {poll}",
                        "diagnosis": diag.model_dump(),
                    }

                # Detect host URL and port from startup output
                import re
                detected_url = None
                detected_port = None
                url_match = re.search(r"https?://(?:localhost|127\.0\.0\.1|0\.0\.0\.0|\[::\]|\[::1\]|\[[a-fA-F0-9:]+\]):(?P<port>\d+)", startup_output)
                if url_match:
                    detected_port = int(url_match.group("port"))
                    detected_url = f"http://localhost:{detected_port}"
                else:
                    # Fallback 1: check startup output for port mentions, e.g. "port 9183" or "Port: 3000"
                    port_match = re.search(r"(?:port\s+|listening\s+on\s+(?:port\s+)?)(?P<port>\d{4,5})", startup_output, re.IGNORECASE)
                    if port_match:
                        detected_port = int(port_match.group("port"))
                        detected_url = f"http://localhost:{detected_port}"
                    else:
                        # Fallback 2: parse port from command line e.g. "http.server 9183" or "--port 3000"
                        cmd_port = re.search(r"(?:--port\s+|-p\s+|http\.server\s+)(?P<port>\d{4,5})", command, re.IGNORECASE)
                        if cmd_port:
                            detected_port = int(cmd_port.group("port"))
                            detected_url = f"http://localhost:{detected_port}"

                # Active HTTP readiness probe
                verified_live = False
                if detected_url:
                    import urllib.request
                    import urllib.error
                    for _ in range(6):
                        try:
                            req = urllib.request.Request(detected_url, headers={"User-Agent": "Clanker-Readiness-Probe"})
                            with urllib.request.urlopen(req, timeout=0.6) as resp:
                                if resp.status < 500:
                                    verified_live = True
                                    break
                        except urllib.error.HTTPError:
                            # HTTP 404 / 403 / 401 proves the web server is alive and responding
                            verified_live = True
                            break
                        except Exception:
                            time.sleep(0.5)

                # Successfully running in background
                if not hasattr(self, "_bg_processes"):
                    self._bg_processes = {}
                self._bg_processes[proc.pid] = {
                    "pid": proc.pid,
                    "command": command,
                    "cwd": str(p),
                    "url": detected_url,
                    "port": detected_port,
                    "verified_live": verified_live,
                    "started_at": datetime.now().isoformat(),
                    "process": proc,
                }

                logger.info(f"Launched background server process (PID {proc.pid}): {command} -> URL: {detected_url} (verified: {verified_live})")
                return {
                    "success": True,
                    "status": "RUNNING_IN_BACKGROUND",
                    "pid": proc.pid,
                    "command": command,
                    "cwd": str(p),
                    "url": detected_url,
                    "port": detected_port,
                    "verified_live": verified_live,
                    "output": startup_output or f"Server process {proc.pid} started successfully in background.",
                    "message": f"Dev server running at {detected_url or 'http://localhost'} (PID: {proc.pid}, verified: {verified_live}). Output:\n{startup_output}",
                }
            except Exception as e:
                logger.error(f"Failed to launch background server process: {e}")
                return {"success": False, "error": str(e)}

        # Check for compound commands and plan structured execution steps
        from app.services.command_planner_service import command_planner_service
        from app.services.shell_service import shell_service, ExecutionStep
        from app.services.error_intelligence_service import error_intelligence_service

        raw_steps = shell_service.split_compound_command(command)
        if len(raw_steps) > 1 and not is_server_launch:
            plan = command_planner_service.plan_command(command, str(p))
            plan_res = shell_service.execute_plan(plan.steps, default_cwd=str(p))

            combined_output = "\n".join(s.output for s in plan_res.completed_steps if s.output)
            diag_dict = None
            if not plan_res.success and plan_res.failed_step:
                failed = plan_res.failed_step
                diag = error_intelligence_service.diagnose_error(
                    command=failed.command,
                    stdout=failed.stdout,
                    stderr=failed.stderr,
                    exit_code=failed.exit_code,
                    cwd=str(p),
                )
                diag_dict = diag.model_dump()

            return {
                "success": plan_res.success,
                "exit_code": 0 if plan_res.success else (plan_res.failed_step.exit_code if plan_res.failed_step else 1),
                "command": command,
                "cwd": str(p),
                "stdout": "\n".join(s.stdout for s in plan_res.completed_steps if s.stdout),
                "stderr": plan_res.failed_step.stderr if plan_res.failed_step else "",
                "output": combined_output,
                "diagnosis": diag_dict,
                "aborted_steps": plan_res.aborted_step_ids,
            }

        # Single command execution through ShellService using detected shell
        step = ExecutionStep(
            id="single_cmd",
            command=command,
            cwd=str(p),
            env=env,
            timeout=max(5, min(180, timeout)),
            stop_on_failure=True,
        )
        detected_shell = shell_service.get_shell()
        step_res = shell_service.execute_step(step, shell_info=detected_shell, default_cwd=str(p))

        diag_dict = None
        if not step_res.success:
            diag = error_intelligence_service.diagnose_error(
                command=command,
                stdout=step_res.stdout,
                stderr=step_res.stderr,
                exit_code=step_res.exit_code,
                cwd=str(p),
            )
            diag_dict = diag.model_dump()

        return {
            "success": step_res.success,
            "status": step_res.status.value if hasattr(step_res.status, "value") else str(step_res.status),
            "exit_code": step_res.exit_code,
            "command": command,
            "cwd": str(p),
            "stdout": step_res.stdout,
            "stderr": step_res.stderr,
            "output": step_res.output,
            "diagnosis": diag_dict,
            "duration_ms": step_res.duration_ms,
        }

    def stop_background_process(self, pid: int) -> Dict[str, Any]:
        """Stop a running background dev server or process, killing the entire process tree cleanly."""
        if not hasattr(self, "_bg_processes") or pid not in self._bg_processes:
            return {"error": f"No active background process with PID {pid} found."}
        try:
            info = self._bg_processes[pid]
            proc = info["process"]
            from app.services.terminal_service import terminal_service
            terminal_service.kill_process_tree(pid)
            try:
                proc.terminate()
                proc.wait(timeout=1.5)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
            del self._bg_processes[pid]
            return {"success": True, "message": f"Process {pid} ({info['command']}) stopped cleanly."}
        except Exception as e:
            return {"error": str(e)}

    def list_background_processes(self) -> List[Dict[str, Any]]:
        """List currently running background dev servers and processes with live port and URL."""
        if not hasattr(self, "_bg_processes"):
            return []
        active = []
        for pid, info in list(self._bg_processes.items()):
            poll = info["process"].poll()
            if poll is None:
                active.append({
                    "pid": pid,
                    "command": info["command"],
                    "cwd": info["cwd"],
                    "url": info.get("url"),
                    "port": info.get("port"),
                    "verified_live": info.get("verified_live", False),
                    "started_at": info["started_at"],
                })
            else:
                del self._bg_processes[pid]
        return active

    def search_workspace(
        self,
        folder_path: str,
        query: str,
        extension: Optional[str] = None,
        max_results: int = 30,
        db: Optional[Session] = None,
    ) -> List[Dict[str, Any]]:
        """Search text across source files in the project workspace."""
        if not self.is_safe_path(folder_path, db):
            raise PermissionError(f"Access denied: '{folder_path}' is outside approved workspaces.")

        root = Path(folder_path).resolve()
        if not root.exists():
            raise FileNotFoundError(f"Directory not found: '{folder_path}'")

        results = []
        q_lower = query.lower()

        for dirpath, dirnames, filenames in os.walk(root):
            # Prune ignored and hidden directories
            dirnames[:] = [d for d in dirnames if d not in IGNORED_DIRS and not d.startswith(".")]

            for fname in filenames:
                if self.is_sensitive(fname):
                    continue
                p = Path(dirpath) / fname
                ext = p.suffix.lower()
                if extension and ext != extension.lower():
                    continue
                if ext not in TEXT_EXTENSIONS:
                    continue

                try:
                    stat = p.stat()
                    if stat.st_size > 2 * 1024 * 1024:  # skip files > 2MB
                        continue
                    try:
                        content = p.read_text(encoding="utf-8")
                    except UnicodeDecodeError:
                        content = p.read_text(encoding="cp1252", errors="ignore")

                    for line_num, line in enumerate(content.splitlines(), start=1):
                        if q_lower in line.lower():
                            rel_path = str(p.relative_to(root))
                            results.append({
                                "file": rel_path,
                                "path": str(p),
                                "line": line_num,
                                "snippet": line.strip()[:200],
                            })
                            if len(results) >= max_results:
                                return results
                except Exception:
                    continue

        return results

    def git_stage(self, folder_path: str, file_path: str, db: Optional[Session] = None) -> Dict[str, Any]:
        """Stage a specific file in Git."""
        if not self.is_safe_path(folder_path, db):
            raise PermissionError("Path outside approved workspaces.")
        p = Path(folder_path).resolve()
        res = subprocess.run(["git", "add", file_path], cwd=str(p), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=10)
        self.invalidate_workspace_caches(str(p))
        return {"success": res.returncode == 0, "file": file_path, "error": res.stderr if res.returncode != 0 else None}

    def git_unstage(self, folder_path: str, file_path: str, db: Optional[Session] = None) -> Dict[str, Any]:
        """Unstage a specific file in Git."""
        if not self.is_safe_path(folder_path, db):
            raise PermissionError("Path outside approved workspaces.")
        p = Path(folder_path).resolve()
        res = subprocess.run(["git", "restore", "--staged", file_path], cwd=str(p), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=10)
        if res.returncode != 0:
            res = subprocess.run(["git", "reset", "HEAD", file_path], cwd=str(p), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=10)
        self.invalidate_workspace_caches(str(p))
        return {"success": res.returncode == 0, "file": file_path, "error": res.stderr if res.returncode != 0 else None}

    def git_log(self, folder_path: str, max_count: int = 15, db: Optional[Session] = None) -> Dict[str, Any]:
        """Fetch recent commit history for the workspace."""
        if not self.is_safe_path(folder_path, db):
            raise PermissionError("Path outside approved workspaces.")
        p = Path(folder_path).resolve()
        if not (p / ".git").exists():
            return {"is_git": False, "commits": []}
        try:
            res = subprocess.run(
                ["git", "log", f"-n{max_count}", "--pretty=format:%h|%s|%an|%ad", "--date=short"],
                cwd=str(p),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=10,
            )
            commits = []
            for line in res.stdout.splitlines():
                if "|" in line:
                    parts = line.split("|", 3)
                    commits.append({
                        "hash": parts[0],
                        "message": parts[1] if len(parts) > 1 else "",
                        "author": parts[2] if len(parts) > 2 else "",
                        "date": parts[3] if len(parts) > 3 else "",
                    })
            return {"is_git": True, "commits": commits, "count": len(commits)}
        except Exception as e:
            return {"is_git": True, "error": str(e), "commits": []}

    def detect_project_type(self, folder_path: str, db: Optional[Session] = None) -> Dict[str, Any]:
        """Detect language, framework, package manager, and test scripts."""
        if not self.is_safe_path(folder_path, db):
            raise PermissionError("Path outside approved workspaces.")
        import json
        p = Path(folder_path).resolve()

        info = {
            "type": "General Codebase",
            "language": "Plaintext",
            "package_manager": None,
            "test_cmd": None,
            "build_cmd": None,
            "dev_cmd": None,
            "is_web": False,
            "is_git": (p / ".git").exists(),
            "root_files": [],
        }

        if not p.exists() or not p.is_dir():
            return info

        try:
            entries = [f.name.lower() for f in p.iterdir() if f.is_file()]
        except Exception:
            entries = []
        info["root_files"] = entries[:30]

        has_node = "package.json" in entries
        has_python = any(f in entries for f in ("pyproject.toml", "requirements.txt", "setup.py", "pipfile")) or any(f.endswith(".py") for f in entries)
        has_index_html = "index.html" in entries

        if has_index_html and not has_node:
            info["is_web"] = True
            info["dev_cmd"] = "python -m http.server 3000"
            if has_python:
                info["type"] = "Web Application (Python Tests)"
                info["language"] = "HTML / CSS / Python"
                info["package_manager"] = "pip"
                info["test_cmd"] = "pytest" if "pytest" in entries else "python -m unittest"
                info["build_cmd"] = "python -m unittest"
            else:
                info["type"] = "Static Website"
                info["language"] = "HTML / CSS / JS"
                info["test_cmd"] = None
                info["build_cmd"] = None
        elif has_python and has_node:
            info["type"] = "Full-Stack (Python & Node)"
            info["language"] = "Python / JavaScript"
            info["package_manager"] = "pip & npm"
            info["test_cmd"] = "pytest"
            info["build_cmd"] = "python run.py" if "run.py" in entries else "npm run build"
            info["dev_cmd"] = "npm run dev"
            info["is_web"] = True
            try:
                pkg = json.loads((p / "package.json").read_text(encoding="utf-8", errors="ignore"))
                deps = {**pkg.get("dependencies", {}), **pkg.get("devDependencies", {})}
                scripts = pkg.get("scripts", {})
                if "dev" in scripts:
                    info["dev_cmd"] = "npm run dev"
                elif "start" in scripts:
                    info["dev_cmd"] = "npm start"
                if "next" in deps:
                    info["type"] = "Python & Next.js"
                elif "vite" in deps:
                    info["type"] = "Python & Vite"
            except Exception:
                pass
        elif has_node:
            info["type"] = "Node.js / Web"
            info["language"] = "JavaScript / TypeScript"
            info["package_manager"] = "npm"
            info["test_cmd"] = "npm test"
            info["build_cmd"] = "npm run build"
            info["dev_cmd"] = "npm run dev"
            info["is_web"] = True
            try:
                pkg = json.loads((p / "package.json").read_text(encoding="utf-8", errors="ignore"))
                deps = {**pkg.get("dependencies", {}), **pkg.get("devDependencies", {})}
                scripts = pkg.get("scripts", {})
                if "dev" in scripts:
                    info["dev_cmd"] = "npm run dev"
                elif "start" in scripts:
                    info["dev_cmd"] = "npm start"
                if "next" in deps:
                    info["type"] = "Next.js"
                elif "vite" in deps:
                    info["type"] = "Vite"
                elif "react" in deps:
                    info["type"] = "React"
                elif "vue" in deps:
                    info["type"] = "Vue"
                elif "express" in deps:
                    info["type"] = "Express API"
            except Exception:
                pass
        elif has_python:
            info["type"] = "Python Project"
            info["language"] = "Python"
            info["package_manager"] = "pip / venv"
            info["test_cmd"] = "pytest"
            info["build_cmd"] = "python run.py" if "run.py" in entries else ("python main.py" if "main.py" in entries else "python -m unittest")
            # Check for FastAPI / Flask web apps
            main_file = (p / "main.py") if "main.py" in entries else ((p / "app.py") if "app.py" in entries else None)
            if main_file:
                content = main_file.read_text(encoding="utf-8", errors="ignore")[:2000]
                if "FastAPI" in content or "fastapi" in content:
                    info["type"] = "Python FastAPI"
                    info["is_web"] = True
                    info["dev_cmd"] = f"python -m uvicorn {main_file.stem}:app --reload --port 8000"
                elif "Flask" in content or "flask" in content:
                    info["type"] = "Python Flask"
                    info["is_web"] = True
                    info["dev_cmd"] = f"python {main_file.name}"
                else:
                    info["dev_cmd"] = f"python {main_file.name}"
            elif "run.py" in entries:
                info["dev_cmd"] = "python run.py"
        elif "cargo.toml" in entries or any(f.endswith(".rs") for f in entries):
            info["type"] = "Rust Project"
            info["language"] = "Rust"
            info["package_manager"] = "cargo"
            info["test_cmd"] = "cargo test"
            info["build_cmd"] = "cargo build"
        elif "go.mod" in entries or any(f.endswith(".go") for f in entries):
            info["type"] = "Go Project"
            info["language"] = "Go"
            info["package_manager"] = "go"
            info["test_cmd"] = "go test ./..."
            info["build_cmd"] = "go build"
        elif any(f.endswith((".csproj", ".sln")) for f in entries) or any(f.endswith(".cs") for f in entries):
            info["type"] = "C# / .NET Project"
            info["language"] = "C#"
            info["package_manager"] = "dotnet / NuGet"
            info["test_cmd"] = "dotnet test"
            info["build_cmd"] = "dotnet build"
            info["dev_cmd"] = "dotnet run"
            # Check if web application
            is_aspnet = False
            for f in entries:
                if f.endswith(".csproj"):
                    try:
                        cs_content = (p / f).read_text(encoding="utf-8", errors="ignore").lower()
                        if "microsoft.aspnetcore" in cs_content or "web" in cs_content:
                            is_aspnet = True
                            break
                    except Exception:
                        pass
            info["is_web"] = is_aspnet
        elif "pom.xml" in entries or "build.gradle" in entries or any(f.endswith(".java") for f in entries):
            info["type"] = "Java Application"
            info["language"] = "Java"
            info["package_manager"] = "Maven" if "pom.xml" in entries else ("Gradle" if "build.gradle" in entries else "javac")
            info["test_cmd"] = "mvn test" if "pom.xml" in entries else ("gradle test" if "build.gradle" in entries else None)
            info["build_cmd"] = "mvn compile" if "pom.xml" in entries else ("gradle build" if "build.gradle" in entries else "javac *.java")
            info["dev_cmd"] = "mvn spring-boot:run" if "pom.xml" in entries else None
        elif "composer.json" in entries or any(f.endswith(".php") for f in entries):
            info["type"] = "PHP Application"
            info["language"] = "PHP"
            info["package_manager"] = "composer"
            info["test_cmd"] = "php -l index.php" if "index.php" in entries else None
            info["build_cmd"] = "composer install" if "composer.json" in entries else None
            info["dev_cmd"] = "php -S localhost:8000"
            info["is_web"] = True
        elif any(f.endswith((".js", ".ts", ".html")) for f in entries):
            info["type"] = "Static Web / Scripts"
            info["language"] = "HTML / CSS / JS"
            info["is_web"] = True
            info["dev_cmd"] = "python -m http.server 3000"

        return info

    def get_project_instructions(self, folder_path: str, db: Optional[Session] = None) -> Dict[str, Any]:
        """Load project-specific instructions from CLANKER.md, .clanker/instructions.md, or README.md."""
        if not self.is_safe_path(folder_path, db):
            return {"has_instructions": False, "content": ""}
        p = Path(folder_path).resolve()

        candidates = [
            p / "CLANKER.md",
            p / ".clanker" / "instructions.md",
            p / "README.md",
        ]
        for c in candidates:
            if c.exists() and c.is_file():
                try:
                    text = c.read_text(encoding="utf-8", errors="replace")[:4000]
                    return {
                        "has_instructions": True,
                        "source": c.name,
                        "content": text.strip(),
                    }
                except Exception:
                    pass
        return {"has_instructions": False, "content": ""}

    def create_checkpoint(self, folder_path: str, description: str = "", db: Optional[Session] = None) -> Dict[str, Any]:
        """Create a rollback checkpoint of modified files before an AI operation."""
        if not self.is_safe_path(folder_path, db):
            raise PermissionError("Path outside approved workspaces.")
        import time, json, shutil, uuid
        p = Path(folder_path).resolve()
        cp_id = f"cp_{int(time.time() * 1000)}_{uuid.uuid4().hex[:6]}"
        cp_dir = p / ".clanker" / "checkpoints" / cp_id
        cp_dir.mkdir(parents=True, exist_ok=True)

        status = self.get_git_status(str(p), db)
        saved_files = []
        if status.get("is_git") and status.get("files"):
            for f in status.get("files", []):
                file_rel = f["file"]
                src = p / file_rel
                if src.exists() and src.is_file() and not self.is_sensitive(src.name):
                    dest = cp_dir / file_rel
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    try:
                        shutil.copy2(src, dest)
                        saved_files.append(file_rel)
                    except Exception:
                        pass
        else:
            # Fallback for non-git workspace or clean git repo: backup tracked/code files (excluding venv, .git, .clanker)
            for item in p.rglob("*"):
                if item.is_file():
                    try:
                        rel = item.relative_to(p)
                        rel_str = str(rel).replace("\\", "/")
                        if (
                            ".clanker" in rel_str
                            or ".git" in rel_str
                            or "venv" in rel_str
                            or "__pycache__" in rel_str
                            or "node_modules" in rel_str
                            or self.is_sensitive(item.name)
                        ):
                            continue
                        if len(saved_files) >= 200:
                            break
                        dest = cp_dir / rel
                        dest.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(item, dest)
                        saved_files.append(rel_str)
                    except Exception:
                        pass

        manifest = {
            "checkpoint_id": cp_id,
            "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "description": description or "Task checkpoint",
            "files": saved_files,
        }
        (cp_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        return {"success": True, "checkpoint_id": cp_id, "files_count": len(saved_files)}

    def list_checkpoints(self, folder_path: str, db: Optional[Session] = None) -> List[Dict[str, Any]]:
        """List available task checkpoints for this workspace."""
        if not self.is_safe_path(folder_path, db):
            return []
        import json
        p = Path(folder_path).resolve()
        cp_base = p / ".clanker" / "checkpoints"
        if not cp_base.exists():
            return []
        checkpoints = []
        for d in sorted(cp_base.iterdir(), reverse=True):
            if d.is_dir() and (d / "manifest.json").exists():
                try:
                    m = json.loads((d / "manifest.json").read_text(encoding="utf-8"))
                    checkpoints.append(m)
                except Exception:
                    pass
        return checkpoints

    def restore_checkpoint(self, folder_path: str, checkpoint_id: str, db: Optional[Session] = None) -> Dict[str, Any]:
        """Restore workspace files from a previous task checkpoint."""
        if not self.is_safe_path(folder_path, db):
            raise PermissionError("Path outside approved workspaces.")
        import json, shutil
        p = Path(folder_path).resolve()
        cp_dir = p / ".clanker" / "checkpoints" / checkpoint_id
        if not cp_dir.exists():
            raise FileNotFoundError(f"Checkpoint not found: {checkpoint_id}")
        manifest_path = cp_dir / "manifest.json"
        if not manifest_path.exists():
            raise ValueError("Corrupt checkpoint: missing manifest")
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        restored = []
        for file_rel in manifest.get("files", []):
            backup_file = cp_dir / file_rel
            dest = p / file_rel
            if backup_file.exists():
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(backup_file, dest)
                restored.append(file_rel)
        return {"success": True, "checkpoint_id": checkpoint_id, "restored_files": restored}

    def get_diagnostics(self, db: Optional[Session] = None) -> Dict[str, Any]:
        """Run system diagnostics for Ollama, Workspace, Git, and SQLite."""
        import urllib.request, time
        diag = {
            "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
            "ollama": {"status": "offline", "latency_ms": 0, "models": []},
            "git": {"installed": False, "version": ""},
            "database": {"connected": True},
            "workspace": {"active_path": self.active_workspace_path, "is_valid": False},
        }
        try:
            t0 = time.time()
            req = urllib.request.urlopen("http://127.0.0.1:11434/api/tags", timeout=3)
            import json
            data = json.loads(req.read().decode())
            diag["ollama"]["status"] = "online"
            diag["ollama"]["latency_ms"] = round((time.time() - t0) * 1000)
            diag["ollama"]["models"] = [m.get("name") for m in data.get("models", [])]
        except Exception as e:
            diag["ollama"]["error"] = str(e)

        try:
            g_res = subprocess.run(["git", "--version"], capture_output=True, text=True, timeout=5)
            if g_res.returncode == 0:
                diag["git"]["installed"] = True
                diag["git"]["version"] = g_res.stdout.strip()
        except Exception:
            pass

        if self.active_workspace_path and Path(self.active_workspace_path).exists():
            diag["workspace"]["is_valid"] = True

        return diag


workspace_service = WorkspaceService()
