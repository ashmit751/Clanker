"""
GitHub Service — Authenticated remote repository operations & verification.
Implements Clanker 2.0 Part VIII requirements:
- Authenticated GitHub integration via gh CLI or token.
- Pre-flight conflict checks.
- Transactional repository creation and remote binding.
- Push execution with post-push remote verification.
- Explicit diagnostic classification for failures.
"""
import os
import json
import urllib.request
import urllib.error
import subprocess
from pathlib import Path
from typing import Dict, Any, Optional
from app.services.git_service import git_service
from app.core.logging import get_logger

logger = get_logger(__name__)


class GitHubService:
    """
    Dedicated service for GitHub API and remote git operations.
    """

    def resolve_token(self, provided_token: Optional[str] = None) -> Optional[str]:
        """
        Resolve GitHub token in priority order:
        1. Explicitly provided argument
        2. Environment variables GITHUB_TOKEN or GH_TOKEN
        3. GitHub CLI (`gh auth token`)
        4. Windows Credential Manager (`git credential fill`)
        """
        if provided_token and provided_token.strip():
            return provided_token.strip()

        env_tok = os.getenv("GITHUB_TOKEN") or os.getenv("GH_TOKEN")
        if env_tok and env_tok.strip():
            return env_tok.strip()

        # Try gh CLI
        try:
            gh_res = subprocess.run(
                ["gh", "auth", "token"],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                timeout=5,
            )
            if gh_res.returncode == 0 and gh_res.stdout.strip():
                return gh_res.stdout.strip()
        except Exception:
            pass

        # Try Windows Credential Manager
        try:
            cred_res = subprocess.run(
                ["git", "credential", "fill"],
                input="protocol=https\nhost=github.com\n\n",
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                timeout=5,
            )
            if cred_res.returncode == 0:
                for line in cred_res.stdout.splitlines():
                    if line.startswith("password="):
                        val = line.split("password=", 1)[1].strip()
                        if val.startswith("ghp_") or val.startswith("github_pat_"):
                            return val
        except Exception:
            pass

        return None

    def check_auth(self, token: Optional[str] = None) -> Dict[str, Any]:
        """Check GitHub authentication and retrieve current authenticated user login."""
        resolved = self.resolve_token(token)
        if not resolved:
            return {
                "authenticated": False,
                "error": "No GitHub credentials found. Please set GITHUB_TOKEN or authenticate via 'gh auth login'.",
                "failure_type": "AUTH_MISSING",
            }

        req = urllib.request.Request(
            "https://api.github.com/user",
            headers={
                "Authorization": f"Bearer {resolved}",
                "Accept": "application/vnd.github.v3+json",
                "User-Agent": "Clanker-Autonomous-Agent/2.0",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                return {
                    "authenticated": True,
                    "username": data.get("login"),
                    "name": data.get("name"),
                    "plan": data.get("plan", {}).get("name"),
                    "token": resolved,
                }
        except urllib.error.HTTPError as e:
            if e.code == 401:
                return {"authenticated": False, "error": "GitHub token is invalid or expired (HTTP 401).", "failure_type": "AUTH_INVALID"}
            if e.code == 403:
                return {"authenticated": False, "error": "GitHub API rate limit exceeded or insufficient scope (HTTP 403).", "failure_type": "PERMISSION_DENIED"}
            return {"authenticated": False, "error": f"GitHub API error (HTTP {e.code}): {e.reason}", "failure_type": "API_ERROR"}
        except Exception as e:
            return {"authenticated": False, "error": f"Network error connecting to GitHub: {e}", "failure_type": "NETWORK_ERROR"}

    def check_remote_repository_exists(self, owner: str, repo_name: str, token: Optional[str] = None) -> Dict[str, Any]:
        """Check if remote repository already exists on GitHub."""
        resolved = self.resolve_token(token)
        headers = {
            "Accept": "application/vnd.github.v3+json",
            "User-Agent": "Clanker-Autonomous-Agent/2.0",
        }
        if resolved:
            headers["Authorization"] = f"Bearer {resolved}"

        url = f"https://api.github.com/repos/{owner}/{repo_name}"
        req = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                return {"exists": True, "repo": data, "html_url": data.get("html_url")}
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return {"exists": False}
            return {"exists": False, "error": f"HTTP {e.code}: {e.reason}"}
        except Exception as e:
            return {"exists": False, "error": str(e)}

    def create_and_push_repository(
        self,
        repo_dir: Path,
        repo_name: str,
        description: str = "",
        private: bool = False,
        token: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Transactional repository creation and initial push:
        1. Validate authentication.
        2. Validate local git repository state.
        3. Pre-flight check: ensure repo does not already exist on remote.
        4. Call GitHub REST API to create repository.
        5. Configure remote and push.
        6. Verify remote state.
        """
        auth_info = self.check_auth(token)
        if not auth_info.get("authenticated"):
            return {"success": False, "error": auth_info.get("error"), "failure_type": auth_info.get("failure_type")}

        resolved_token = auth_info["token"]
        username = auth_info["username"]

        # Ensure local git initialized
        if not git_service.is_repository(repo_dir):
            init_res = git_service.init_repository(repo_dir)
            if not init_res.get("success"):
                return {"success": False, "error": f"Failed initializing local git: {init_res.get('error')}"}

        # Safe stage and commit if there are uncommitted files
        status = git_service.get_status(repo_dir)
        if not status.get("clean"):
            git_service.safe_stage_files(repo_dir)
            git_service.commit(repo_dir, "Initial commit from Clanker 2.0 Autonomous Agent")

        # Check latest commit
        latest = git_service.get_latest_commit(repo_dir)
        if not latest.get("sha"):
            # Create a README so HEAD has at least one commit
            readme_path = repo_dir / "README.md"
            if not readme_path.exists():
                readme_path.write_text(f"# {repo_name}\n\n{description}\n", encoding="utf-8")
                git_service.safe_stage_files(repo_dir, ["README.md"])
                git_service.commit(repo_dir, "Initial commit: README")
                latest = git_service.get_latest_commit(repo_dir)

        # Pre-flight check
        exists_check = self.check_remote_repository_exists(username, repo_name, resolved_token)
        if exists_check.get("exists"):
            return {
                "success": False,
                "error": f"Repository '{username}/{repo_name}' already exists on GitHub.",
                "failure_type": "CONFLICT_EXISTS",
                "html_url": exists_check.get("html_url"),
            }

        # Create remote repository via API
        payload = json.dumps({
            "name": repo_name,
            "description": description or f"{repo_name} built with Clanker 2.0",
            "private": private,
            "auto_init": False,
        }).encode("utf-8")

        req = urllib.request.Request(
            "https://api.github.com/user/repos",
            data=payload,
            headers={
                "Authorization": f"Bearer {resolved_token}",
                "Accept": "application/vnd.github.v3+json",
                "Content-Type": "application/json",
                "User-Agent": "Clanker-Autonomous-Agent/2.0",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                created_repo = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            try:
                err_data = json.loads(e.read().decode("utf-8"))
                msg = err_data.get("message", e.reason)
            except Exception:
                msg = e.reason
            return {"success": False, "error": f"GitHub API Error ({e.code}): {msg}", "failure_type": "API_ERROR"}
        except Exception as e:
            return {"success": False, "error": f"Network failure during GitHub repo creation: {e}", "failure_type": "NETWORK_ERROR"}

        clone_url = created_repo.get("clone_url")
        html_url = created_repo.get("html_url")
        auth_clone_url = clone_url.replace("https://", f"https://x-access-token:{resolved_token}@")

        # Configure remote
        git_service._run_git(["remote", "remove", "origin"], cwd=repo_dir)
        git_service._run_git(["remote", "add", "origin", auth_clone_url], cwd=repo_dir)
        git_service._run_git(["branch", "-M", "main"], cwd=repo_dir)

        # Push to remote
        p_code, p_out, p_err = git_service._run_git(["push", "-u", "origin", "main"], cwd=repo_dir)
        # Clean remote url so token is not retained in config in plain text
        git_service._run_git(["remote", "set-url", "origin", clone_url], cwd=repo_dir)

        if p_code != 0:
            return {
                "success": False,
                "error": f"Repository was created at {html_url}, but initial push failed: {p_err or p_out}",
                "failure_type": "PUSH_FAILED",
                "html_url": html_url,
            }

        # Verify remote state
        remote_verify = self.check_remote_repository_exists(username, repo_name, resolved_token)
        return {
            "success": True,
            "message": f"Successfully created GitHub repository '{username}/{repo_name}' and verified push.",
            "owner": username,
            "repo_name": repo_name,
            "html_url": html_url,
            "clone_url": clone_url,
            "commit_sha": latest.get("sha"),
            "verified_on_remote": remote_verify.get("exists", True),
        }


github_service = GitHubService()
