"""
Terminal Service — Native interactive PTY terminal process management on Windows 10.
Uses pywinpty (Windows ConPTY) to run genuine interactive PowerShell, CMD, or WSL sessions
with bidirectional WebSocket streaming, ANSI color handling, resize, and process lifecycle control.
"""
import os
import sys
import shutil
import uuid
import socket
import logging
from pathlib import Path
from typing import Dict, Any, Optional, List
from datetime import datetime

logger = logging.getLogger(__name__)

try:
    from winpty import PtyProcess
    HAS_WINPTY = True
except ImportError:
    HAS_WINPTY = False
    logger.warning("pywinpty is not installed. Interactive terminal sessions will not be available.")


class TerminalService:
    def __init__(self):
        self._sessions: Dict[str, Dict[str, Any]] = {}

    def get_available_shells(self) -> List[Dict[str, str]]:
        """List detected available shells on the host machine."""
        shells = []
        # 1. Windows PowerShell
        ps = shutil.which("powershell.exe") or r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"
        if Path(ps).exists():
            shells.append({"id": "powershell", "name": "PowerShell", "path": ps})

        # 2. Command Prompt
        cmd = shutil.which("cmd.exe") or r"C:\Windows\System32\cmd.exe"
        if Path(cmd).exists():
            shells.append({"id": "cmd", "name": "Command Prompt", "path": cmd})

        # 3. PowerShell 7 (pwsh)
        pwsh = shutil.which("pwsh.exe")
        if pwsh and Path(pwsh).exists():
            shells.append({"id": "pwsh", "name": "PowerShell 7", "path": pwsh})

        # 4. WSL
        wsl = shutil.which("wsl.exe")
        if wsl and Path(wsl).exists():
            shells.append({"id": "wsl", "name": "WSL (Linux)", "path": wsl})

        return shells

    def create_session(
        self,
        folder_path: str = "",
        shell_type: str = "powershell",
        cols: int = 100,
        rows: int = 28,
        title: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Spawn a new interactive ConPTY process.
        """
        if not HAS_WINPTY:
            raise RuntimeError("pywinpty is not available on this system.")

        # Determine working directory (match selected workspace repository)
        if folder_path and Path(folder_path).is_dir():
            cwd = Path(folder_path).resolve()
        else:
            from app.services.workspace_service import workspace_service
            cwd = Path(workspace_service.get_active_workspace()).resolve()

        # Resolve shell executable
        available = {s["id"]: s["path"] for s in self.get_available_shells()}
        shell_exe = available.get(shell_type.lower())
        if not shell_exe:
            shell_exe = available.get("powershell", "powershell.exe")

        # Configure environment (inject project venv if present)
        env = os.environ.copy()
        venv_scripts = cwd / "venv" / "Scripts"
        dot_venv_scripts = cwd / ".venv" / "Scripts"
        if venv_scripts.exists():
            env["PATH"] = str(venv_scripts) + os.pathsep + env.get("PATH", "")
            env["VIRTUAL_ENV"] = str(cwd / "venv")
        elif dot_venv_scripts.exists():
            env["PATH"] = str(dot_venv_scripts) + os.pathsep + env.get("PATH", "")
            env["VIRTUAL_ENV"] = str(cwd / ".venv")
        elif sys.prefix != sys.base_prefix:
            active_scripts = Path(sys.executable).parent
            if active_scripts.exists():
                env["PATH"] = str(active_scripts) + os.pathsep + env.get("PATH", "")
                if "VIRTUAL_ENV" not in env:
                    env["VIRTUAL_ENV"] = sys.prefix

        # Spawn ConPTY process
        dimensions = (max(rows, 10), max(cols, 20))
        pty = PtyProcess.spawn(
            shell_exe,
            dimensions=dimensions,
            cwd=str(cwd),
            env=env,
        )

        session_id = f"term-{uuid.uuid4().hex[:8]}"
        repo_name = cwd.name or str(cwd)
        display_title = title or f"{shell_type.upper()}: {repo_name}"

        from app.services.shell_service import shell_service
        detected_sh = shell_service.get_shell(shell_type)
        shell_ver = detected_sh.version if detected_sh else "unknown"
        now_iso = datetime.now().isoformat()

        session_info = {
            "session_id": session_id,
            "title": display_title,
            "shell": shell_type,
            "shell_version": shell_ver,
            "shell_exe": shell_exe,
            "cwd": str(cwd),
            "pid": pty.pid,
            "status": "RUNNING",
            "exit_code": None,
            "is_interactive": True,
            "is_dev_server": False,
            "created_at": now_iso,
            "last_activity": now_iso,
            "cols": cols,
            "rows": rows,
            "_pty": pty,
            "_listeners": [],
        }

        self._sessions[session_id] = session_info
        logger.info(f"Spawned native ConPTY terminal session '{session_id}' (PID {pty.pid}, {shell_type} {shell_ver}) in '{cwd}'")

        return {
            "session_id": session_id,
            "title": display_title,
            "shell": shell_type,
            "shell_version": shell_ver,
            "cwd": str(cwd),
            "pid": pty.pid,
            "status": "RUNNING",
            "exit_code": None,
            "is_interactive": True,
            "is_dev_server": False,
            "created_at": now_iso,
            "last_activity": now_iso,
            "cols": cols,
            "rows": rows,
        }

    def navigate_session(self, session_id: str, new_path: str) -> bool:
        """
        Navigate a terminal session to match the selected workspace repository.
        Sends shell-appropriate cd/Set-Location command and updates tracked cwd and title.
        """
        sess = self._sessions.get(session_id)
        if not sess:
            return False
        p = Path(new_path).resolve()
        if not p.exists() or not p.is_dir():
            logger.warning(f"Cannot navigate terminal to non-existent directory: {new_path}")
            return False

        shell = str(sess.get("shell", "")).lower()
        path_str = str(p)

        # Build appropriate change directory command
        if "cmd" in shell:
            nav_cmd = f'\x03\r\ncd /d "{path_str}"\r\n'
        elif "wsl" in shell or "bash" in shell:
            wsl_path = path_str.replace("\\", "/")
            if len(wsl_path) > 1 and wsl_path[1] == ":":
                wsl_path = f"/mnt/{wsl_path[0].lower()}{wsl_path[2:]}"
            nav_cmd = f'\x03\r\ncd "{wsl_path}"\r\n'
        else:
            # PowerShell: Set-Location supports literal path with special characters
            escaped_ps = path_str.replace("'", "''")
            nav_cmd = f"\x03\rSet-Location -LiteralPath '{escaped_ps}'\r"

        success = self.write(session_id, nav_cmd)
        if success:
            sess["cwd"] = path_str
            repo_name = p.name or path_str
            sess["title"] = f"{sess['shell'].upper()}: {repo_name}"
            logger.info(f"Navigated terminal session '{session_id}' to: {path_str}")
        return success

    def navigate_all_sessions(self, new_path: str) -> int:
        """Navigate all active interactive terminal sessions to the target repository directory."""
        count = 0
        for sid in list(self._sessions.keys()):
            if self.navigate_session(sid, new_path):
                count += 1
        return count

    def get_session(self, session_id: str) -> Optional[Dict[str, Any]]:
        """Retrieve session info dictionary."""
        return self._sessions.get(session_id)

    def add_listener(self, session_id: str, callback) -> None:
        """Register a WebSocket or client callback to receive direct visual outputs."""
        sess = self._sessions.get(session_id)
        if sess and "_listeners" in sess:
            sess["_listeners"].append(callback)

    def remove_listener(self, session_id: str, callback) -> None:
        """Unregister a client callback."""
        sess = self._sessions.get(session_id)
        if sess and "_listeners" in sess:
            try:
                sess["_listeners"].remove(callback)
            except ValueError:
                pass

    def send_virtual_output(self, session_id: str, data: str) -> None:
        """
        Send ANSI formatted output directly to the xterm.js front-end terminal
        WITHOUT piping it into PowerShell stdin (preventing syntax/parser errors).
        """
        sess = self._sessions.get(session_id)
        if not sess or not sess.get("_listeners"):
            return
        for cb in list(sess["_listeners"]):
            try:
                cb(data)
            except Exception as e:
                logger.debug(f"Failed delivering virtual output: {e}")

    def broadcast_virtual_output(self, data: str) -> None:
        """Broadcast ANSI output directly to all active interactive terminal frontends."""
        for sid in list(self._sessions.keys()):
            self.send_virtual_output(sid, data)

    def write(self, session_id: str, data: str) -> bool:
        """Write user keystroke / command data to the interactive terminal."""
        sess = self._sessions.get(session_id)
        if not sess:
            return False
        pty: PtyProcess = sess.get("_pty")
        if not pty or not pty.isalive():
            return False
        try:
            # If sending a newline-terminated command string to PowerShell,
            # normalize '&&' to ';' because Windows PowerShell 5.1 does not support '&&'
            if sess.get("shell") == "powershell" and ("\r" in data or "\n" in data):
                if "&&" in data:
                    import re
                    data = re.sub(r"\s*&&\s*", " ; ", data)
            pty.write(data)
            return True
        except Exception as e:
            logger.error(f"Error writing to terminal session {session_id}: {e}")
            return False

    def resize(self, session_id: str, cols: int, rows: int) -> bool:
        """Resize terminal window dimensions."""
        sess = self._sessions.get(session_id)
        if not sess:
            return False
        pty: PtyProcess = sess.get("_pty")
        if not pty or not pty.isalive():
            return False
        try:
            r = max(rows, 5)
            c = max(cols, 10)
            pty.setwinsize(r, c)
            sess["cols"] = c
            sess["rows"] = r
            return True
        except Exception as e:
            logger.error(f"Error resizing terminal session {session_id}: {e}")
            return False

    @staticmethod
    def kill_process_tree(pid: int) -> bool:
        """
        Safely terminate a process and all of its child processes on Windows
        without killing unrelated host processes.
        """
        if not pid:
            return False
        import subprocess
        try:
            res = subprocess.run(["taskkill", "/pid", str(pid), "/t", "/f"], capture_output=True, timeout=5)
            return res.returncode == 0
        except Exception as e:
            logger.debug(f"Failed to tree-kill PID {pid}: {e}")
            return False

    def close_session(self, session_id: str) -> bool:
        """Gracefully terminate and clean up a terminal session and its process tree."""
        sess = self._sessions.pop(session_id, None)
        if not sess:
            return False
        pty: PtyProcess = sess.get("_pty")
        pid = sess.get("pid")
        if pid:
            self.kill_process_tree(pid)
        if pty:
            try:
                pty.terminate()
            except Exception:
                pass
            try:
                pty.close()
            except Exception:
                pass
        logger.info(f"Closed terminal session {session_id} (PID {pid})")
        return True

    def list_sessions(self) -> List[Dict[str, Any]]:
        """List active interactive sessions, pruning any exited processes and returning full metadata."""
        active = []
        for sid, sess in list(self._sessions.items()):
            pty: PtyProcess = sess.get("_pty")
            is_alive = pty and pty.isalive()
            if is_alive:
                active.append({
                    "session_id": sid,
                    "title": sess["title"],
                    "shell": sess["shell"],
                    "shell_version": sess.get("shell_version", "unknown"),
                    "cwd": sess["cwd"],
                    "pid": sess["pid"],
                    "status": "RUNNING",
                    "exit_code": None,
                    "is_interactive": sess.get("is_interactive", True),
                    "is_dev_server": sess.get("is_dev_server", False),
                    "cols": sess.get("cols", 80),
                    "rows": sess.get("rows", 24),
                    "created_at": sess["created_at"],
                    "last_activity": sess.get("last_activity", sess["created_at"]),
                })
            else:
                self.close_session(sid)
        return active

    def cleanup_all(self):
        """Clean up all running terminal processes on server shutdown."""
        for sid in list(self._sessions.keys()):
            self.close_session(sid)


terminal_service = TerminalService()
