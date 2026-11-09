"""
mini-SWE-agent Integration Service for Clanker.
Manages mini-SWE-agent execution, configuration, workspace isolation,
and local Ollama model routing via LiteLLM and Windows Git Bash.
"""
import os
import json
import asyncio
import subprocess
from pathlib import Path
from typing import Dict, Any, List, Optional, AsyncIterator
import urllib.request

from app.core.config import settings
from app.core.logging import get_logger

logger = get_logger(__name__)


class MiniSweService:
    """
    Authoritative service for delegating autonomous coding tasks
    to mini-SWE-agent, backed by local Ollama models and Git Bash.
    """

    def __init__(
        self,
        repo_path: Optional[str] = None,
        python_path: Optional[str] = None,
        git_bash_path: Optional[str] = None,
    ):
        self.repo_path = Path(
            repo_path
            or os.environ.get("MSWE_REPO_PATH", r"E:\downloads\mini-swe-agent-main")
        )
        self.python_path = Path(
            python_path
            or os.environ.get(
                "MSWE_PYTHON_PATH",
                str(self.repo_path / ".venv" / "Scripts" / "python.exe"),
            )
        )
        self.git_bash_path = Path(
            git_bash_path
            or os.environ.get("GIT_BASH_PATH", r"C:\Program Files\Git\bin\bash.exe")
        )
        self.runner_script = Path(__file__).parent / "mini_swe_runner.py"
        self._cached_version: Optional[str] = None

    def is_installed(self) -> bool:
        """Check if mini-SWE-agent dedicated python environment is present."""
        return self.python_path.exists() and self.python_path.is_file()

    def get_version(self) -> Optional[str]:
        """Detect the installed mini-SWE-agent version."""
        if self._cached_version:
            return self._cached_version

        if not self.is_installed():
            return None

        try:
            res = subprocess.run(
                [
                    str(self.python_path),
                    "-c",
                    "import os; os.environ['MSWEA_SILENT_STARTUP']='1'; import minisweagent; print(minisweagent.__version__)",
                ],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
            v = res.stdout.strip()
            if v and not v.startswith("Traceback"):
                self._cached_version = v
                return v
        except Exception as e:
            logger.warning(f"Failed to query mini-swe-agent version: {e}")

        return None

    def check_ollama_ready(self, base_url: str = "http://127.0.0.1:11434") -> bool:
        """Check whether local Ollama server is responding."""
        try:
            req = urllib.request.Request(f"{base_url.rstrip('/')}/api/tags")
            with urllib.request.urlopen(req, timeout=2) as resp:
                return resp.status == 200
        except Exception:
            return False

    def get_status(self) -> Dict[str, Any]:
        """Return runtime connection and configuration status of mini-SWE-agent."""
        installed = self.is_installed()
        version = self.get_version() if installed else None
        ollama_ready = self.check_ollama_ready()
        git_bash_ready = self.git_bash_path.exists()

        configured_model = "ollama/" + (settings.OLLAMA_CODER_MODEL or "qwen2.5-coder:7b")

        return {
            "installed": installed,
            "version": version,
            "python_path": str(self.python_path) if self.python_path.exists() else None,
            "repo_path": str(self.repo_path) if self.repo_path.exists() else None,
            "git_bash_path": str(self.git_bash_path) if git_bash_ready else None,
            "git_bash_ready": git_bash_ready,
            "configured_model": configured_model,
            "provider": "ollama (litellm)",
            "ollama_ready": ollama_ready,
            "ready": bool(installed and git_bash_ready and ollama_ready),
        }

    def validate_workspace(self, workspace_path: str) -> Path:
        """
        Enforce strict workspace isolation.
        The workspace path must exist, be a directory, and resolve canonically.
        Prevent execution against user home directory or system roots.
        """
        p = Path(workspace_path).resolve()
        if not p.exists() or not p.is_dir():
            raise ValueError(f"Invalid workspace directory: '{workspace_path}' does not exist.")

        # Prevent modification of user home or drive roots
        if p == Path.home() or str(p) in ("C:\\", "D:\\", "E:\\", "/"):
            raise ValueError(f"Target directory '{p}' is a system root. Operation blocked for safety.")

        return p

    def _snapshot_workspace_files(self, root: Path) -> Dict[str, float]:
        """Capture relative paths and modification timestamps of files in workspace."""
        ignored = {".git", "node_modules", "venv", ".venv", "__pycache__", ".pytest_cache", "dist", "build", ".gemini", ".clanker"}
        mtimes: Dict[str, float] = {}
        try:
            for item in root.rglob("*"):
                if item.is_file():
                    try:
                        rel = item.relative_to(root)
                        if any(part in ignored for part in rel.parts):
                            continue
                        mtimes[str(rel).replace("\\", "/")] = item.stat().st_mtime
                    except Exception:
                        continue
        except Exception:
            pass
        return mtimes

    async def execute_task(
        self,
        workspace_path: str,
        instruction: str,
        model: Optional[str] = None,
        step_limit: int = 15,
        timeout_seconds: int = 300,
    ) -> Dict[str, Any]:
        """
        Execute an autonomous coding task via mini-SWE-agent.
        Gathers events, tool actions, changed files, and final trajectory.
        """
        if not self.is_installed():
            return {
                "success": False,
                "error": "mini-SWE-agent virtual environment is not installed or discoverable.",
                "events": [],
                "commands": [],
                "output": "",
            }

        target_dir = self.validate_workspace(workspace_path)
        target_model = model or ("ollama/" + (settings.OLLAMA_CODER_MODEL or "qwen2.5-coder:7b"))
        if not target_model.startswith("ollama/") and not "/" in target_model:
            target_model = f"ollama/{target_model}"

        before_snapshot = self._snapshot_workspace_files(target_dir)

        # Trajectory output path
        traj_dir = target_dir / ".clanker" / "trajectories"
        traj_dir.mkdir(parents=True, exist_ok=True)
        import uuid
        task_id = uuid.uuid4().hex[:8]
        traj_file = traj_dir / f"mini_swe_{task_id}.json"

        cmd = [
            str(self.python_path),
            "-u",
            str(self.runner_script),
            "--workspace", str(target_dir),
            "--instruction", instruction,
            "--model", target_model,
            "--step-limit", str(step_limit),
            "--trajectory-path", str(traj_file),
            "--git-bash-path", str(self.git_bash_path),
            "--timeout", "60",
        ]

        logger.info(f"Launching mini-SWE-agent in '{target_dir}' with model '{target_model}'")

        events: List[Dict[str, Any]] = []
        commands_run: List[str] = []
        thoughts: List[str] = []
        final_summary: str = ""
        exit_status: str = "Unknown"
        success: bool = False

        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )

            stdout_bytes, stderr_bytes = await asyncio.wait_for(
                proc.communicate(),
                timeout=timeout_seconds,
            )

            stdout_text = stdout_bytes.decode("utf-8", errors="replace")
            stderr_text = stderr_bytes.decode("utf-8", errors="replace")

            for line in stdout_text.splitlines():
                line = line.strip()
                if not line or not line.startswith("{"):
                    continue
                try:
                    ev = json.loads(line)
                    events.append(ev)
                    ev_type = ev.get("type")

                    if ev_type == "action":
                        cmd_str = ev.get("command", "")
                        if cmd_str:
                            commands_run.append(cmd_str)
                    elif ev_type == "thought":
                        th = ev.get("text", "")
                        if th:
                            thoughts.append(th)
                    elif ev_type == "clanker.complete":
                        exit_status = ev.get("exit_status", "")
                        submission = ev.get("submission", "")
                        success = ev.get("success", False)
                        if submission:
                            final_summary = submission
                        elif exit_status:
                            final_summary = f"Agent finished with status: {exit_status}"

                except json.JSONDecodeError:
                    continue

            if not final_summary:
                final_summary = "\n".join(thoughts[-2:]).strip() if thoughts else stdout_text.strip()

            after_snapshot = self._snapshot_workspace_files(target_dir)
            files_modified = sorted([
                f for f, mt in after_snapshot.items()
                if f not in before_snapshot or mt > before_snapshot[f]
            ])

            return {
                "success": success or (proc.returncode == 0),
                "exit_code": proc.returncode,
                "exit_status": exit_status,
                "workspace": str(target_dir),
                "model": target_model,
                "summary": final_summary,
                "commands": commands_run,
                "files_modified": files_modified,
                "events_count": len(events),
                "events": events,
                "trajectory_file": str(traj_file) if traj_file.exists() else None,
                "error": stderr_text.strip() if proc.returncode != 0 and not success else None,
            }

        except asyncio.TimeoutError:
            try:
                proc.kill()
            except Exception:
                pass
            return {
                "success": False,
                "error": f"mini-SWE-agent execution timed out after {timeout_seconds} seconds.",
                "workspace": str(target_dir),
                "events": events,
                "commands": commands_run,
            }
        except Exception as e:
            logger.error(f"Error running mini-SWE-agent task: {e}")
            return {
                "success": False,
                "error": str(e),
                "workspace": str(target_dir),
                "events": events,
                "commands": commands_run,
            }

    async def execute_task_stream(
        self,
        workspace_path: str,
        instruction: str,
        model: Optional[str] = None,
        step_limit: int = 15,
        timeout_seconds: int = 300,
    ) -> AsyncIterator[Dict[str, Any]]:
        """
        Streaming variant: yields JSON events in real-time as they are produced
        by mini-SWE-agent for live terminal/UI streaming.
        """
        if not self.is_installed():
            yield {"type": "error", "message": "mini-SWE-agent virtual environment is not installed."}
            return

        target_dir = self.validate_workspace(workspace_path)
        target_model = model or ("ollama/" + (settings.OLLAMA_CODER_MODEL or "qwen2.5-coder:7b"))
        if not target_model.startswith("ollama/") and not "/" in target_model:
            target_model = f"ollama/{target_model}"

        before_snapshot = self._snapshot_workspace_files(target_dir)

        traj_dir = target_dir / ".clanker" / "trajectories"
        traj_dir.mkdir(parents=True, exist_ok=True)
        import uuid
        task_id = uuid.uuid4().hex[:8]
        traj_file = traj_dir / f"mini_swe_{task_id}.json"

        cmd = [
            str(self.python_path),
            "-u",
            str(self.runner_script),
            "--workspace", str(target_dir),
            "--instruction", instruction,
            "--model", target_model,
            "--step-limit", str(step_limit),
            "--trajectory-path", str(traj_file),
            "--git-bash-path", str(self.git_bash_path),
            "--timeout", "60",
        ]

        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )

            assert proc.stdout is not None
            while True:
                line_bytes = await proc.stdout.readline()
                if not line_bytes:
                    break
                line = line_bytes.decode("utf-8", errors="replace").strip()
                if not line:
                    continue
                if line.startswith("{"):
                    try:
                        ev = json.loads(line)
                        yield ev
                    except json.JSONDecodeError:
                        yield {"type": "raw", "text": line}
                else:
                    yield {"type": "raw", "text": line}

            await proc.wait()
            after_snapshot = self._snapshot_workspace_files(target_dir)
            files_modified = sorted([
                f for f, mt in after_snapshot.items()
                if f not in before_snapshot or mt > before_snapshot[f]
            ])
            yield {
                "type": "clanker.summary",
                "exit_code": proc.returncode,
                "success": (proc.returncode == 0),
                "files_modified": files_modified,
                "trajectory_file": str(traj_file) if traj_file.exists() else None,
            }

        except Exception as e:
            yield {"type": "error", "message": str(e)}


mini_swe_service = MiniSweService()

