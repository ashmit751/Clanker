"""
Codex CLI Integration Service for Clanker.
Manages OpenAI Codex CLI execution, configuration, workspace isolation,
and Ollama model routing via an in-process Responses API translation bridge.
"""
import os
import re
import json
import uuid
import shutil
import asyncio
import subprocess
import threading
import http.server
import urllib.request
from pathlib import Path
from typing import Dict, Any, List, Optional, AsyncIterator, Tuple

from app.core.config import settings
from app.core.logging import get_logger

logger = get_logger(__name__)


# ─── 1. Tool Call Parser for Ollama Responses ──────────────────────────────

def is_valid_uuid(val: Any) -> bool:
    """Check if value is a valid UUID string."""
    if not val:
        return False
    try:
        uuid.UUID(str(val))
        return True
    except (ValueError, AttributeError, TypeError):
        return False


def parse_tool_call_flexible(text: str) -> Tuple[Optional[str], Optional[str]]:
    """
    Robustly extract tool name and arguments from a model response string,
    handling markdown blocks, valid JSON, Windows backslashes, and quote edge-cases.
    Always guarantees that returned arguments string is strictly valid JSON.
    """
    text = text.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].startswith("```"):
            lines = lines[:-1]
        text = "\n".join(lines).strip()

    # 1. Direct json.loads
    try:
        data = json.loads(text)
        if isinstance(data, dict) and "name" in data:
            name = data["name"]
            args = data.get("arguments", {})
            if isinstance(args, dict):
                return name, json.dumps(args)
            elif isinstance(args, str):
                try:
                    parsed = json.loads(args)
                    if isinstance(parsed, dict):
                        return name, json.dumps(parsed)
                except Exception:
                    pass
                return name, json.dumps({"cmd": args} if "exec" in name else {"input": args})
    except Exception:
        pass

    # 2. Regex fallback for name and arguments
    name_m = re.search(r'"name"\s*:\s*"([^"]+)"', text)
    if not name_m:
        return None, None
    name = name_m.group(1)

    args_m = re.search(r'"arguments"\s*:\s*(\{.*?\}(?=\s*\}|\s*,|\s*$))', text, re.DOTALL)
    if not args_m:
        args_m = re.search(r'"arguments"\s*:\s*(\{.*\})', text, re.DOTALL)

    if args_m:
        raw_args = args_m.group(1)
        try:
            parsed_args = json.loads(raw_args)
            return name, json.dumps(parsed_args)
        except Exception:
            # Fix unescaped backslashes in Windows paths
            fixed_args = re.sub(r'\\(?![/"\\bfnrtu])', r'\\\\', raw_args)
            try:
                parsed_args = json.loads(fixed_args)
                return name, json.dumps(parsed_args)
            except Exception:
                pass
            cmd_m = re.search(r'"cmd"\s*:\s*"((?:\\.|[^"\\])*)"', raw_args)
            if cmd_m:
                return name, json.dumps({"cmd": cmd_m.group(1)})
            cmd_m2 = re.search(r'"cmd"\s*:\s*"(.*)"\s*\}?$', raw_args, re.DOTALL)
            if cmd_m2:
                cmd_val = cmd_m2.group(1).rstrip('"} \n\r')
                return name, json.dumps({"cmd": cmd_val})
            return name, json.dumps({"cmd": raw_args} if "exec" in name else {"input": raw_args})

    return None, None


# ─── 2. Responses API Translation Bridge ───────────────────────────────────

class CodexOllamaBridgeHandler(http.server.BaseHTTPRequestHandler):
    """
    Translates Ollama 0.40.x SSE text outputs into OpenAI Responses API
    function_call items so Codex CLI recognizes and executes tool actions.
    """
    ollama_base_url: str = "http://127.0.0.1:11434"

    def log_message(self, format, *args):
        # Suppress noisy HTTP access logs
        pass

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(length)

        try:
            body_json = json.loads(body.decode("utf-8", errors="replace"))
            # Check if any messages/items have unescaped or malformed function call arguments
            for item in body_json.get("input", []):
                if item.get("type") == "function_call":
                    args = item.get("arguments", "")
                    if isinstance(args, str):
                        try:
                            json.loads(args)
                        except Exception:
                            # Sanitize unescaped Windows backslashes in arguments
                            sanitized = args.replace("\\", "\\\\")
                            try:
                                json.loads(sanitized)
                                item["arguments"] = sanitized
                            except Exception:
                                pass
            body = json.dumps(body_json).encode("utf-8")
        except Exception:
            pass

        target_url = f"{self.ollama_base_url.rstrip('/')}{self.path}"
        req = urllib.request.Request(
            target_url,
            data=body,
            headers={"Content-Type": "application/json"},
        )

        try:
            with urllib.request.urlopen(req, timeout=300) as resp:
                self.send_response(resp.status)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Cache-Control", "no-cache")
                self.send_header("Connection", "keep-alive")
                self.end_headers()

                accumulated_text: List[str] = []

                for line in resp:
                    line_str = line.decode("utf-8", errors="replace")
                    stripped = line_str.strip()

                    if stripped.startswith("data: "):
                        data_str = stripped[6:].strip()
                        try:
                            d = json.loads(data_str)
                            t = d.get("type", "")

                            if t == "response.output_text.delta":
                                delta = d.get("delta", "")
                                accumulated_text.append(delta)

                            elif t == "response.output_item.done":
                                full_text = "".join(accumulated_text).strip()
                                name, args_str = parse_tool_call_flexible(full_text)
                                if name and args_str:
                                    call_id = f"call_{uuid.uuid4().hex[:12]}"
                                    d["item"] = {
                                        "type": "function_call",
                                        "name": name,
                                        "call_id": call_id,
                                        "arguments": args_str,
                                        "id": d.get("item", {}).get("id", f"fc_{uuid.uuid4().hex[:8]}"),
                                    }
                                    logger.debug(f"[Codex Bridge] Transformed tool call: {name}")

                            elif t == "response.completed":
                                full_text = "".join(accumulated_text).strip()
                                name, args_str = parse_tool_call_flexible(full_text)
                                if name and args_str:
                                    call_id = f"call_{uuid.uuid4().hex[:12]}"
                                    d.setdefault("response", {})["output"] = [
                                        {
                                            "type": "function_call",
                                            "name": name,
                                            "call_id": call_id,
                                            "arguments": args_str,
                                            "id": f"fc_{uuid.uuid4().hex[:8]}",
                                        }
                                    ]

                            data_str = json.dumps(d)
                            line_str = f"data: {data_str}\n"
                        except Exception:
                            pass

                    self.wfile.write(line_str.encode("utf-8"))
                    self.wfile.flush()

        except urllib.error.HTTPError as e:
            err_body = e.read().decode("utf-8", errors="replace")
            logger.warning(f"[Codex Bridge] HTTP {e.code}: {err_body}")
            try:
                self.send_response(e.code)
                self.end_headers()
                self.wfile.write(err_body.encode("utf-8"))
            except Exception:
                pass
        except Exception as e:
            logger.warning(f"[Codex Bridge] Forward error: {e}")
            try:
                self.send_response(500)
                self.end_headers()
            except Exception:
                pass

    def do_GET(self):
        target_url = f"{self.ollama_base_url.rstrip('/')}{self.path}"
        req = urllib.request.Request(target_url)
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                data = resp.read()
                self.send_response(resp.status)
                for k, v in resp.headers.items():
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(data)
        except Exception as e:
            try:
                self.send_response(500)
                self.end_headers()
            except Exception:
                pass


class CodexOllamaBridge:
    """Manages the lifecycle of the in-process Responses API bridge server."""

    def __init__(self, port: int = 11455):
        self.port = port
        self.server: Optional[http.server.ThreadingHTTPServer] = None
        self._thread: Optional[threading.Thread] = None
        self._lock = threading.Lock()

    def ensure_running(self, ollama_url: str = "http://127.0.0.1:11434") -> str:
        """Start the bridge if not already running, and return base URL."""
        with self._lock:
            CodexOllamaBridgeHandler.ollama_base_url = ollama_url
            if self.server is not None:
                return f"http://127.0.0.1:{self.port}/v1"

            # Check if port is already active (e.g. from previous run or sibling process)
            try:
                test_req = urllib.request.Request(f"http://127.0.0.1:{self.port}/v1/models")
                with urllib.request.urlopen(test_req, timeout=1):
                    return f"http://127.0.0.1:{self.port}/v1"
            except Exception:
                pass

            try:
                self.server = http.server.ThreadingHTTPServer(
                    ("127.0.0.1", self.port),
                    CodexOllamaBridgeHandler,
                )
                self._thread = threading.Thread(target=self.server.serve_forever, daemon=True)
                self._thread.start()
                logger.info(f"Codex-Ollama Responses Bridge listening on http://127.0.0.1:{self.port}")
            except Exception as e:
                logger.warning(f"Failed to bind bridge on port {self.port}: {e}. Retrying with dynamic port...")
                self.server = http.server.ThreadingHTTPServer(
                    ("127.0.0.1", 0),
                    CodexOllamaBridgeHandler,
                )
                self.port = self.server.server_address[1]
                self._thread = threading.Thread(target=self.server.serve_forever, daemon=True)
                self._thread.start()
                logger.info(f"Codex-Ollama Responses Bridge listening on dynamic port http://127.0.0.1:{self.port}")

            return f"http://127.0.0.1:{self.port}/v1"


_bridge_instance = CodexOllamaBridge(port=11455)


# ─── 3. Codex Service ──────────────────────────────────────────────────────

class CodexService:
    """
    Authoritative service for delegating software engineering tasks
    to the installed Codex CLI, backed by local Ollama models.
    """

    def __init__(self):
        self._codex_bin: Optional[str] = None
        self._config_dir = Path.home() / ".codex"
        self._config_file = self._config_dir / "config.toml"
        self._running_processes: Dict[str, asyncio.subprocess.Process] = {}

    def cancel_task(self, task_id: str) -> bool:
        """Cancel a running Codex CLI task by terminating its process tree."""
        proc = self._running_processes.get(task_id)
        if proc:
            try:
                subprocess.run(
                    ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                    capture_output=True,
                    check=False,
                )
                return True
            except Exception:
                try:
                    proc.kill()
                    return True
                except Exception:
                    pass
        return False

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
        timeout_seconds: int = 240,
        session_id: Optional[str] = None,
        task_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Execute a non-interactive coding task via Codex CLI (`codex exec`).
        Collects events, tool actions, session tracking, and final summary.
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

        # Ensure translation bridge is running for Ollama wire protocol compatibility
        bridge_url = _bridge_instance.ensure_running(ollama_url="http://127.0.0.1:11434")

        valid_session = is_valid_uuid(session_id)
        if valid_session:
            cmd = [
                bin_path,
                "exec",
                "resume",
                str(session_id),
                instruction,
                "--json",
                "-m", target_model,
                "--dangerously-bypass-approvals-and-sandbox",
                "--skip-git-repo-check",
                "-c", "model_provider=ollama",
                "--all",
            ]
        else:
            session_id = None
            cmd = [
                bin_path,
                "exec",
                "--oss",
                "--local-provider", "ollama",
                "-c", "model_provider=ollama",
                "-m", target_model,
                "--cd", str(target_dir),
                "--dangerously-bypass-approvals-and-sandbox",
                "--skip-git-repo-check",
                "--json",
                instruction,
            ]

        logger.info(f"Launching Codex CLI in '{target_dir}' with model '{target_model}' (session: {session_id or 'new'})")

        env = os.environ.copy()
        env["CODEX_OSS_BASE_URL"] = bridge_url

        events: List[Dict[str, Any]] = []
        commands_run: List[str] = []
        agent_messages: List[str] = []
        usage: Dict[str, Any] = {}
        captured_session_id = session_id

        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                cwd=str(target_dir),
                env=env,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            if task_id:
                self._running_processes[task_id] = proc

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

                    if ev_type == "thread.started":
                        captured_session_id = ev.get("thread_id") or captured_session_id

                    elif ev_type == "item.completed":
                        item = ev.get("item", {})
                        item_type = item.get("type")
                        if item_type == "command_execution":
                            cmd_str = item.get("command", "")
                            if cmd_str:
                                commands_run.append(cmd_str)
                        elif item_type == "file_change":
                            # Codex file change event
                            p = item.get("path")
                            if p:
                                commands_run.append(f"edit: {p}")
                        elif item_type == "agent_message":
                            raw_text = item.get("text", "")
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
                "session_id": captured_session_id,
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
                "session_id": captured_session_id,
                "events": events,
                "commands": commands_run,
            }
        except Exception as e:
            logger.error(f"Error running Codex task: {e}")
            return {
                "success": False,
                "error": str(e),
                "workspace": str(target_dir),
                "session_id": captured_session_id,
                "events": events,
                "commands": commands_run,
            }
        finally:
            if task_id:
                self._running_processes.pop(task_id, None)

    async def execute_task_stream(
        self,
        workspace_path: str,
        instruction: str,
        model: Optional[str] = None,
        sandbox_policy: str = "workspace-write",
        timeout_seconds: int = 240,
        session_id: Optional[str] = None,
        task_id: Optional[str] = None,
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

        bridge_url = _bridge_instance.ensure_running(ollama_url="http://127.0.0.1:11434")

        valid_session = is_valid_uuid(session_id)
        if valid_session:
            cmd = [
                bin_path,
                "exec",
                "resume",
                str(session_id),
                instruction,
                "--json",
                "-m", target_model,
                "--dangerously-bypass-approvals-and-sandbox",
                "--skip-git-repo-check",
                "-c", "model_provider=ollama",
                "--all",
            ]
        else:
            session_id = None
            cmd = [
                bin_path,
                "exec",
                "--oss",
                "--local-provider", "ollama",
                "-c", "model_provider=ollama",
                "-m", target_model,
                "--cd", str(target_dir),
                "--dangerously-bypass-approvals-and-sandbox",
                "--skip-git-repo-check",
                "--json",
                instruction,
            ]

        yield {
            "type": "clanker.start",
            "workspace": str(target_dir),
            "model": target_model,
            "session_id": session_id,
            "instruction": instruction,
        }

        env = os.environ.copy()
        env["CODEX_OSS_BASE_URL"] = bridge_url
        captured_session_id = session_id

        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                cwd=str(target_dir),
                env=env,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            if task_id:
                self._running_processes[task_id] = proc

            async def drain_stderr():
                try:
                    if proc.stderr:
                        data = await proc.stderr.read()
                        return data.decode("utf-8", errors="replace").strip()
                except Exception:
                    return ""
                return ""

            stderr_task = asyncio.create_task(drain_stderr())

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
                        if ev.get("type") == "thread.started":
                            captured_session_id = ev.get("thread_id") or captured_session_id
                            yield {"type": "clanker.session", "session_id": captured_session_id}
                        yield ev
                    except json.JSONDecodeError:
                        yield {"type": "raw", "text": line}
                else:
                    yield {"type": "raw", "text": line}

            await proc.wait()
            stderr_out = await stderr_task
            if proc.returncode != 0:
                err_msg = stderr_out or f"Codex process exited with status {proc.returncode}"
                logger.warning(f"Codex process error: {err_msg}")
                yield {"type": "error", "message": err_msg}

            after_snapshot = self._snapshot_workspace_files(target_dir)
            files_modified = sorted([
                f for f, mt in after_snapshot.items()
                if f not in before_snapshot or mt > before_snapshot[f]
            ])
            yield {
                "type": "clanker.complete",
                "exit_code": proc.returncode,
                "success": (proc.returncode == 0),
                "session_id": captured_session_id,
                "files_modified": files_modified,
                "error": stderr_out if proc.returncode != 0 else None,
            }

        except Exception as e:
            yield {"type": "error", "message": str(e)}
        finally:
            if task_id:
                self._running_processes.pop(task_id, None)


codex_service = CodexService()
