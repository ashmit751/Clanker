"""
Codex CLI Integration Service for Clanker.
Manages OpenAI Codex CLI execution, configuration, workspace isolation,
and Ollama model routing.
"""
import os
import json
import shutil
import asyncio
import subprocess
from pathlib import Path
from typing import Dict, Any, List, Optional, AsyncIterator

from app.core.config import settings
from app.core.logging import get_logger

logger = get_logger(__name__)


class CodexService:
    """
    Authoritative service for delegating software engineering tasks
    to the installed Codex CLI, backed by local Ollama models.
    """

    def __init__(self):
        self._codex_bin: Optional[str] = None
        self._config_dir = Path.home() / ".codex"
        self._config_file = self._config_dir / "config.toml"

    def get_binary_path(self) -> Optional[str]:
        """Locate the codex executable in PATH or standard install locations."""
        if self._codex_bin and os.path.exists(self._codex_bin):
            return self._codex_bin

        # Check standard PATH
        found = shutil.which("codex")
        if found:
            self._codex_bin = found
            return found

        # Windows npm global paths
        appdata = os.environ.get("APPDATA")
        if appdata:
            npm_bin = Path(appdata) / "npm" / "codex.cmd"
            if npm_bin.exists():
                self._codex_bin = str(npm_bin)
                return str(npm_bin)

        return None

    def is_installed(self) -> bool:
        """Check if Codex CLI is installed and discoverable."""
        return self.get_binary_path() is not None

    def get_version(self) -> Optional[str]:
        """Detect the installed Codex CLI version."""
        bin_path = self.get_binary_path()
        if not bin_path:
            return None
        try:
            res = subprocess.run(
                [bin_path, "--version"],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
            out = res.stdout.strip() or res.stderr.strip()
            # output format: "codex-cli 0.167.0"
            if "codex-cli" in out:
                return out.split("codex-cli")[-1].strip()
            return out or "unknown"
        except Exception as e:
            logger.warning(f"Failed to query Codex CLI version: {e}")
            return None

    def get_config(self) -> Dict[str, Any]:
        """Read existing ~/.codex/config.toml if present."""
        if not self._config_file.exists():
            return {}
        try:
            content = self._config_file.read_text(encoding="utf-8")
            config: Dict[str, Any] = {}
            for line in content.splitlines():
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    config[k.strip()] = v.strip().strip('"').strip("'")
            return config
        except Exception as e:
            logger.warning(f"Failed to read Codex config.toml: {e}")
            return {}

    def configure_ollama(
        self,
        model: Optional[str] = None,
        base_url: str = "http://127.0.0.1:11434/v1/",
        context_window: int = 32768,
    ) -> bool:
        """
        Configure Codex CLI to use local Ollama as its primary provider.
        Writes to ~/.codex/config.toml.
        """
        try:
            target_model = model or settings.OLLAMA_CODER_MODEL or "qwen2.5-coder:7b"
            self._config_dir.mkdir(parents=True, exist_ok=True)
            toml_content = f"""# Clanker Codex CLI Local Ollama Configuration
model = "{target_model}"
model_provider = "ollama"
oss_provider = "ollama"
model_context_window = {context_window}
"""
            self._config_file.write_text(toml_content, encoding="utf-8")
            logger.info(f"Configured Codex CLI for Ollama model '{target_model}'")
            return True
        except Exception as e:
            logger.error(f"Failed to write Codex config.toml: {e}")
            return False

    def get_status(self) -> Dict[str, Any]:
        """Return runtime connection and configuration status of Codex CLI."""
        installed = self.is_installed()
        version = self.get_version() if installed else None
        config = self.get_config()
        configured_model = config.get("model", settings.OLLAMA_CODER_MODEL or "qwen2.5-coder:7b")
        provider = config.get("model_provider", "ollama")

        return {
            "installed": installed,
            "version": version,
            "executable": self.get_binary_path(),
            "config_file": str(self._config_file) if self._config_file.exists() else None,
            "configured_model": configured_model,
            "provider": provider,
            "ollama_ready": provider == "ollama",
        }

    def validate_workspace(self, workspace_path: str) -> Path:
        """
        Enforce strict workspace isolation.
        The workspace path must exist, be a directory, and resolve canonically.
        """
        p = Path(workspace_path).resolve()
        if not p.exists() or not p.is_dir():
            raise ValueError(f"Invalid workspace directory: '{workspace_path}' does not exist.")

        # Prevent accidental modification of user home or system drive roots
        if p == Path.home() or str(p) in ("C:\\", "D:\\", "E:\\", "/"):
            raise ValueError(f"Target directory '{p}' is a system root. Operation blocked for safety.")

        return p

    def _snapshot_workspace_files(self, root: Path) -> Dict[str, float]:
        """Capture relative paths and modification timestamps of files in workspace."""
        ignored = {".git", "node_modules", "venv", ".venv", "__pycache__", ".pytest_cache", "dist", "build", ".gemini"}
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
        sandbox_policy: str = "workspace-write",
        timeout_seconds: int = 180,
    ) -> Dict[str, Any]:
        """
        Execute a non-interactive coding task via Codex CLI (`codex exec`).
        Collects events, tool actions, and final summary.
        """
        bin_path = self.get_binary_path()
        if not bin_path:
            return {
                "success": False,
                "error": "Codex CLI is not installed or discoverable on this machine.",
                "events": [],
                "commands": [],
                "output": "",
            }

        target_dir = self.validate_workspace(workspace_path)
        target_model = model or self.get_config().get("model") or settings.OLLAMA_CODER_MODEL or "qwen2.5-coder:7b"
        before_snapshot = self._snapshot_workspace_files(target_dir)

        cmd = [
            bin_path,
            "exec",
            "--oss",
            "--local-provider", "ollama",
            "-c", "model_provider=ollama",
            "-m", target_model,
            "--cd", str(target_dir),
            "--sandbox", sandbox_policy,
            "--json",
            instruction,
        ]

        logger.info(f"Launching Codex CLI in '{target_dir}' with model '{target_model}'")

        events: List[Dict[str, Any]] = []
        commands_run: List[str] = []
        agent_messages: List[str] = []
        usage: Dict[str, Any] = {}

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

            # Parse JSONL stream
            for line in stdout_text.splitlines():
                line = line.strip()
                if not line or not line.startswith("{"):
                    continue
                try:
                    ev = json.loads(line)
                    events.append(ev)
                    ev_type = ev.get("type")

                    if ev_type == "item.completed":
                        item = ev.get("item", {})
                        item_type = item.get("type")
                        if item_type == "agent_message":
                            raw_text = item.get("text", "")
                            # Check if agent message is a JSON tool call
                            if raw_text.startswith("{") and "name" in raw_text:
                                try:
                                    tool_call = json.loads(raw_text)
                                    tool_name = tool_call.get("name")
                                    args = tool_call.get("arguments", {})
                                    if tool_name == "exec_command":
                                        commands_run.append(args.get("cmd", ""))
                                except Exception:
                                    pass
                            agent_messages.append(raw_text)

                    elif ev_type == "turn.completed":
                        usage = ev.get("usage", {})

                except json.JSONDecodeError:
                    continue

            success = (proc.returncode == 0)
            summary = "\n".join(agent_messages).strip() if agent_messages else stdout_text.strip()

            after_snapshot = self._snapshot_workspace_files(target_dir)
            files_modified = sorted([
                f for f, mt in after_snapshot.items()
                if f not in before_snapshot or mt > before_snapshot[f]
            ])

            return {
                "success": success,
                "exit_code": proc.returncode,
                "workspace": str(target_dir),
                "model": target_model,
                "summary": summary,
                "commands": commands_run,
                "files_modified": files_modified,
                "events_count": len(events),
                "events": events,
                "usage": usage,
                "error": stderr_text.strip() if not success else None,
            }

        except asyncio.TimeoutError:
            try:
                proc.kill()
            except Exception:
                pass
            return {
                "success": False,
                "error": f"Codex CLI execution timed out after {timeout_seconds} seconds.",
                "workspace": str(target_dir),
                "events": events,
                "commands": commands_run,
            }
        except Exception as e:
            logger.error(f"Error running Codex task: {e}")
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
        sandbox_policy: str = "workspace-write",
        timeout_seconds: int = 180,
    ) -> AsyncIterator[Dict[str, Any]]:
        """
        Streaming variant: yields JSONL events in real-time as they are produced
        by Codex CLI for live terminal/UI streaming.
        """
        bin_path = self.get_binary_path()
        if not bin_path:
            yield {"type": "error", "message": "Codex CLI is not installed."}
            return

        target_dir = self.validate_workspace(workspace_path)
        target_model = model or self.get_config().get("model") or settings.OLLAMA_CODER_MODEL or "qwen2.5-coder:7b"
        before_snapshot = self._snapshot_workspace_files(target_dir)

        cmd = [
            bin_path,
            "exec",
            "--oss",
            "--local-provider", "ollama",
            "-c", "model_provider=ollama",
            "-m", target_model,
            "--cd", str(target_dir),
            "--sandbox", sandbox_policy,
            "--json",
            instruction,
        ]

        yield {
            "type": "clanker.start",
            "workspace": str(target_dir),
            "model": target_model,
            "instruction": instruction,
        }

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
                "type": "clanker.complete",
                "exit_code": proc.returncode,
                "success": (proc.returncode == 0),
                "files_modified": files_modified,
            }

        except Exception as e:
            yield {"type": "error", "message": str(e)}


codex_service = CodexService()
