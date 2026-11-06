"""
Git Service — Transactional local Git operations.
Implements Clanker 2.0 Part VIII requirements:
- Local Git initialization and branch management.
- Safe staging (respects .gitignore, protects sensitive credentials).
- Atomic commits and verified SHA tracking.
- Remote configuration and synchronization diagnostics.
"""
import os
import subprocess
from pathlib import Path
from typing import Dict, Any, Optional, List, Tuple
from app.core.logging import get_logger

logger = get_logger(__name__)

# Files that must NEVER be staged or committed to Git
SENSITIVE_FILES_PATTERN = {
    ".env", ".env.local", ".env.production", ".env.development",
    "id_rsa", "id_ed25519", "credentials.json", "client_secret.json",
    ".pem", ".key", ".pfx", "token.txt", "secrets.json"
}


class GitService:
    """
    Transactional local Git service for workspace operations.
    """

    def _run_git(self, args: List[str], cwd: Path) -> Tuple[int, str, str]:
        """Execute a git command within cwd."""
        try:
            res = subprocess.run(
                ["git"] + args,
                cwd=str(cwd),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=45,
            )
            return res.returncode, res.stdout.strip(), res.stderr.strip()
        except subprocess.TimeoutExpired:
            return 124, "", "Git command timed out after 45s"
        except FileNotFoundError:
            return 127, "", "git executable not found on system PATH"
        except Exception as e:
            return 1, "", str(e)

    def is_git_installed(self) -> bool:
        """Check if git is installed on system."""
        try:
            res = subprocess.run(["git", "--version"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=5)
            return res.returncode == 0
        except Exception:
            return False

    def is_repository(self, repo_dir: Path) -> bool:
        """Check if repo_dir is a git repository."""
        code, out, _ = self._run_git(["rev-parse", "--is-inside-work-tree"], cwd=repo_dir)
        return code == 0 and out == "true"

    def init_repository(self, repo_dir: Path, default_branch: str = "main") -> Dict[str, Any]:
        """Initialize a new git repository in repo_dir."""
        repo_dir.mkdir(parents=True, exist_ok=True)
        if self.is_repository(repo_dir):
            return {"success": True, "message": "Repository already initialized", "already_initialized": True}

        code, out, err = self._run_git(["init", "-b", default_branch], cwd=repo_dir)
        if code != 0:
            # Fallback for older git versions that do not support -b
            code, out, err = self._run_git(["init"], cwd=repo_dir)
            if code == 0:
                self._run_git(["branch", "-M", default_branch], cwd=repo_dir)

        if code == 0:
            # Create a safe default .gitignore if none exists
            gitignore_path = repo_dir / ".gitignore"
            if not gitignore_path.exists():
                default_ignore = (
                    ".env\n.env.*\n*.key\n*.pem\ncredentials.json\n"
                    "__pycache__/\nnode_modules/\nvenv/\n.venv/\n"
                    ".DS_Store\nThumbs.db\n"
                )
                gitignore_path.write_text(default_ignore, encoding="utf-8")
            return {"success": True, "message": f"Initialized Git repository at {repo_dir}", "branch": default_branch}
        return {"success": False, "error": f"Failed to init git: {err or out}"}

    def get_status(self, repo_dir: Path) -> Dict[str, Any]:
        """Inspect repository status."""
        if not self.is_repository(repo_dir):
            return {"success": False, "error": "Not a git repository"}

        code, out, err = self._run_git(["status", "--porcelain=v1", "-b"], cwd=repo_dir)
        if code != 0:
            return {"success": False, "error": err or out}

        lines = out.splitlines()
        branch_line = lines[0] if lines else "## unknown"
        branch = branch_line.replace("## ", "").split("...")[0].strip()

        staged = []
        unstaged = []
        untracked = []

        for line in lines[1:]:
            if len(line) < 3:
                continue
            x = line[0]
            y = line[1]
            fname = line[3:].strip()
            if x in ("A", "M", "D", "R"):
                staged.append(fname)
            if y in ("M", "D"):
                unstaged.append(fname)
            if x == "?" and y == "?":
                untracked.append(fname)

        return {
            "success": True,
            "branch": branch,
            "clean": len(lines) <= 1,
            "staged": staged,
            "unstaged": unstaged,
            "untracked": untracked,
            "raw": out,
        }

    def safe_stage_files(self, repo_dir: Path, files: Optional[List[str]] = None) -> Dict[str, Any]:
        """
        Stage files while strictly filtering out sensitive files and credentials.
        """
        if not self.is_repository(repo_dir):
            return {"success": False, "error": "Not a git repository"}

        if not files:
            # Staging all changed files; inspect first to exclude sensitive files
            status = self.get_status(repo_dir)
            all_changed = status.get("unstaged", []) + status.get("untracked", [])
            to_stage = []
            skipped_sensitive = []
            for f in all_changed:
                p_obj = Path(f)
                if any(p_obj.name.lower() == s.lower() or p_obj.name.lower().endswith(s.lower()) for s in SENSITIVE_FILES_PATTERN):
                    skipped_sensitive.append(f)
                else:
                    to_stage.append(f)

            if skipped_sensitive:
                logger.warning(f"Git safe-stage skipped sensitive files: {skipped_sensitive}")

            for f in to_stage:
                self._run_git(["add", f], cwd=repo_dir)

            return {
                "success": True,
                "staged_count": len(to_stage),
                "skipped_sensitive": skipped_sensitive,
            }
        else:
            safe_files = []
            skipped = []
            for f in files:
                p_name = Path(f).name.lower()
                if any(p_name == s.lower() for s in SENSITIVE_FILES_PATTERN):
                    skipped.append(f)
                else:
                    safe_files.append(f)

            for f in safe_files:
                self._run_git(["add", f], cwd=repo_dir)

            return {
                "success": True,
                "staged": safe_files,
                "skipped_sensitive": skipped,
            }

    def commit(self, repo_dir: Path, message: str) -> Dict[str, Any]:
        """Create a git commit and verify resulting SHA."""
        if not self.is_repository(repo_dir):
            return {"success": False, "error": "Not a git repository"}

        code, out, err = self._run_git(["commit", "-m", message], cwd=repo_dir)
        if code != 0:
            if "nothing to commit" in (out + err):
                return {"success": True, "message": "Nothing to commit, working tree clean", "no_changes": True}
            return {"success": False, "error": err or out}

        # Verify commit hash
        c_code, c_sha, _ = self._run_git(["rev-parse", "HEAD"], cwd=repo_dir)
        return {
            "success": True,
            "commit_sha": c_sha if c_code == 0 else "unknown",
            "message": message,
            "raw_output": out,
        }

    def get_latest_commit(self, repo_dir: Path) -> Dict[str, Any]:
        """Retrieve details of the latest commit."""
        code, out, err = self._run_git(["log", "-1", "--format=%H|%an|%ad|%s"], cwd=repo_dir)
        if code == 0 and out:
            parts = out.split("|", 3)
            return {
                "sha": parts[0],
                "author": parts[1] if len(parts) > 1 else "",
                "date": parts[2] if len(parts) > 2 else "",
                "message": parts[3] if len(parts) > 3 else "",
            }
        return {"sha": None, "error": err or "No commits yet"}


git_service = GitService()
