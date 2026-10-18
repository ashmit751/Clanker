"""
Shell Service — Multi-shell detection, shell adapters, and structured step execution.
Supports Windows PowerShell 5.1, PowerShell 7 (pwsh), Command Prompt (cmd), Git Bash, and WSL.
Enforces strict exit-code preservation, dependency ordering, and stops on failure.
"""
import os
import re
import shutil
import subprocess
import logging
from enum import Enum
from pathlib import Path
from typing import Dict, Any, List, Optional, Tuple
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)


class ShellType(str, Enum):
    POWERSHELL = "powershell"  # Windows PowerShell 5.1
    PWSH = "pwsh"              # PowerShell 7+ Core
    CMD = "cmd"                # Windows Command Prompt
    BASH = "bash"              # Git Bash / MSYS2
    WSL = "wsl"                # WSL Linux Bash


class ShellInfo(BaseModel):
    shell_type: ShellType
    name: str
    executable: str
    version: str
    is_available: bool = True
    supports_ampersand_chain: bool = False  # '&&' support
    statement_separator: str = ";"


class ExecutionStep(BaseModel):
    id: str
    command: str
    program: Optional[str] = None
    args: List[str] = Field(default_factory=list)
    cwd: Optional[str] = None
    env: Dict[str, str] = Field(default_factory=dict)
    timeout: int = 60
    stop_on_failure: bool = True
    description: Optional[str] = None


class StepResult(BaseModel):
    step_id: str
    command: str
    exit_code: int
    success: bool
    stdout: str = ""
    stderr: str = ""
    output: str = ""
    duration_ms: int = 0
    error_summary: Optional[str] = None


class PlanExecutionResult(BaseModel):
    success: bool
    completed_steps: List[StepResult] = Field(default_factory=list)
    failed_step: Optional[StepResult] = None
    aborted_step_ids: List[str] = Field(default_factory=list)
    total_steps: int = 0


class ShellService:
    def __init__(self):
        self._shells_cache: Optional[Dict[ShellType, ShellInfo]] = None

    def detect_available_shells(self) -> Dict[ShellType, ShellInfo]:
        """Detect all available shells and their exact versions on the host system."""
        if self._shells_cache is not None:
            return self._shells_cache

        shells: Dict[ShellType, ShellInfo] = {}

        # 1. Windows PowerShell (System default on Windows 10)
        ps_exe = shutil.which("powershell.exe") or r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"
        if Path(ps_exe).exists():
            ps_ver = "5.1"
            try:
                p = subprocess.run([ps_exe, "-NoProfile", "-Command", "$PSVersionTable.PSVersion.ToString()"], capture_output=True, text=True, timeout=4)
                if p.returncode == 0 and p.stdout.strip():
                    ps_ver = p.stdout.strip()
            except Exception:
                pass
            is_ps7 = ps_ver.startswith("7.")
            shells[ShellType.POWERSHELL] = ShellInfo(
                shell_type=ShellType.POWERSHELL,
                name=f"Windows PowerShell {ps_ver}",
                executable=ps_exe,
                version=ps_ver,
                is_available=True,
                supports_ampersand_chain=is_ps7,
                statement_separator=";" if not is_ps7 else "&&",
            )

        # 2. PowerShell 7+ (pwsh.exe)
        pwsh_exe = shutil.which("pwsh.exe") or r"C:\Program Files\PowerShell\7\pwsh.exe"
        if Path(pwsh_exe).exists():
            pwsh_ver = "7.0"
            try:
                p = subprocess.run([pwsh_exe, "-NoProfile", "-Command", "$PSVersionTable.PSVersion.ToString()"], capture_output=True, text=True, timeout=4)
                if p.returncode == 0 and p.stdout.strip():
                    pwsh_ver = p.stdout.strip()
            except Exception:
                pass
            shells[ShellType.PWSH] = ShellInfo(
                shell_type=ShellType.PWSH,
                name=f"PowerShell {pwsh_ver}",
                executable=pwsh_exe,
                version=pwsh_ver,
                is_available=True,
                supports_ampersand_chain=True,
                statement_separator="&&",
            )

        # 3. Windows Command Prompt (cmd.exe)
        cmd_exe = shutil.which("cmd.exe") or r"C:\Windows\System32\cmd.exe"
        if Path(cmd_exe).exists():
            shells[ShellType.CMD] = ShellInfo(
                shell_type=ShellType.CMD,
                name="Command Prompt",
                executable=cmd_exe,
                version="10.0",
                is_available=True,
                supports_ampersand_chain=True,
                statement_separator="&&",
            )

        # 4. Git Bash / MSYS2 Bash
        git_bash = shutil.which("bash.exe") or r"C:\Program Files\Git\bin\bash.exe"
        if Path(git_bash).exists():
            bash_ver = "4.4"
            try:
                p = subprocess.run([git_bash, "--version"], capture_output=True, text=True, timeout=4)
                if p.returncode == 0 and p.stdout.strip():
                    m = re.search(r"version\s+([0-9.]+)", p.stdout)
                    if m:
                        bash_ver = m.group(1)
            except Exception:
                pass
            shells[ShellType.BASH] = ShellInfo(
                shell_type=ShellType.BASH,
                name=f"Git Bash {bash_ver}",
                executable=git_bash,
                version=bash_ver,
                is_available=True,
                supports_ampersand_chain=True,
                statement_separator="&&",
            )

        # 5. WSL Linux Bash
        wsl_exe = shutil.which("wsl.exe") or r"C:\Windows\System32\wsl.exe"
        if Path(wsl_exe).exists():
            shells[ShellType.WSL] = ShellInfo(
                shell_type=ShellType.WSL,
                name="WSL (Linux)",
                executable=wsl_exe,
                version="2.0",
                is_available=True,
                supports_ampersand_chain=True,
                statement_separator="&&",
            )

        self._shells_cache = shells
        return shells

    def get_shell(self, shell_type: Optional[str] = None) -> ShellInfo:
        """Get detected ShellInfo for requested shell, falling back to PowerShell or CMD."""
        shells = self.detect_available_shells()
        if shell_type:
            try:
                st = ShellType(shell_type.lower())
                if st in shells:
                    return shells[st]
            except ValueError:
                pass

        # Defaults: Prefer PowerShell 5.1 or CMD on Windows
        return shells.get(ShellType.POWERSHELL) or shells.get(ShellType.CMD) or list(shells.values())[0]

    def split_compound_command(self, raw_command: str) -> List[str]:
        """
        Deconstruct a compound command string into separate sequential steps.
        Splits by '&&', ';', and '||' while respecting double and single quotes.
        """
        if not raw_command or not raw_command.strip():
            return []

        tokens: List[str] = []
        current: List[str] = []
        in_double = False
        in_single = False
        i = 0
        s = raw_command.strip()
        n = len(s)

        while i < n:
            ch = s[i]
            if ch == '"' and not in_single:
                in_double = not in_double
                current.append(ch)
            elif ch == "'" and not in_double:
                in_single = not in_single
                current.append(ch)
            elif not in_double and not in_single:
                if s[i:i+2] == "&&":
                    part = "".join(current).strip()
                    if part:
                        tokens.append(part)
                    current = []
                    i += 1  # Skip second &
                elif s[i:i+2] == "||":
                    part = "".join(current).strip()
                    if part:
                        tokens.append(part)
                    current = []
                    i += 1  # Skip second |
                elif ch == ";":
                    part = "".join(current).strip()
                    if part:
                        tokens.append(part)
                    current = []
                else:
                    current.append(ch)
            else:
                current.append(ch)
            i += 1

        remainder = "".join(current).strip()
        if remainder:
            tokens.append(remainder)

        return tokens

    def build_shell_script_with_guard(self, commands: List[str], shell_info: ShellInfo) -> str:
        """
        Build a single shell command or script that strictly enforces stop-on-failure:
        If step 1 fails, step 2 will NOT run, and the script exits with step 1's real exit code.
        """
        if not commands:
            return ""

        st = shell_info.shell_type

        # 1. PowerShell (Both 5.1 and 7): Use explicit exit code checks
        if st in (ShellType.POWERSHELL, ShellType.PWSH):
            # In PowerShell: run step; if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
            script_parts = []
            for i, cmd in enumerate(commands):
                script_parts.append(cmd)
                if i < len(commands) - 1:
                    # Enforce stop-on-failure: if command fails (either via $LASTEXITCODE or $?), abort immediately!
                    script_parts.append("if ($LASTEXITCODE -and $LASTEXITCODE -ne 0) { exit $LASTEXITCODE }")
                    script_parts.append("if (-not $?) { exit 1 }")
            return " ; ".join(script_parts)

        # 2. Command Prompt (cmd.exe): Use &&
        if st == ShellType.CMD:
            return " && ".join(commands)

        # 3. Bash / WSL: Use set -e and &&
        return " && ".join(commands)

    def execute_step(
        self,
        step: ExecutionStep,
        shell_info: ShellInfo,
        default_cwd: str,
    ) -> StepResult:
        """
        Execute an individual structured step with exact exit-code and output capture.
        """
        import time
        t0 = time.time()
        cwd = Path(step.cwd or default_cwd).resolve()
        if not cwd.exists():
            return StepResult(
                step_id=step.id,
                command=step.command,
                exit_code=1,
                success=False,
                stderr=f"Working directory does not exist: {cwd}",
                output=f"Working directory does not exist: {cwd}",
                duration_ms=0,
                error_summary=f"DirectoryNotFound: {cwd}",
            )

        # Build execution environment (inherit system PATH + project venvs)
        env = os.environ.copy()
        env.update(step.env)
        venv_scripts = cwd / "venv" / "Scripts"
        dot_venv_scripts = cwd / ".venv" / "Scripts"
        if venv_scripts.exists():
            env["PATH"] = str(venv_scripts) + os.pathsep + env.get("PATH", "")
            env["VIRTUAL_ENV"] = str(cwd / "venv")
        elif dot_venv_scripts.exists():
            env["PATH"] = str(dot_venv_scripts) + os.pathsep + env.get("PATH", "")
            env["VIRTUAL_ENV"] = str(cwd / ".venv")

        cmd = step.command.strip()

        # Handle directory change steps (e.g. cd <folder>)
        cd_match = re.match(r"^cd\s+(.+)$", cmd, re.IGNORECASE)
        if cd_match:
            target_sub = cd_match.group(1).strip().strip('"').strip("'")
            new_target = (cwd / target_sub).resolve()
            if not new_target.exists():
                dur = int((time.time() - t0) * 1000)
                err_msg = f"cd: The system cannot find the path specified: '{new_target}'"
                return StepResult(
                    step_id=step.id,
                    command=cmd,
                    exit_code=1,
                    success=False,
                    stderr=err_msg,
                    output=err_msg,
                    duration_ms=dur,
                    error_summary=f"PathNotFound: {target_sub}",
                )

        try:
            # Shell-specific invocation
            st = shell_info.shell_type
            if st in (ShellType.POWERSHELL, ShellType.PWSH):
                proc = subprocess.run(
                    [shell_info.executable, "-NoProfile", "-NonInteractive", "-Command", cmd],
                    cwd=str(cwd),
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=step.timeout,
                    errors="replace",
                )
            elif st == ShellType.CMD:
                proc = subprocess.run(
                    f'"{shell_info.executable}" /c {cmd}',
                    cwd=str(cwd),
                    env=env,
                    shell=True,
                    capture_output=True,
                    text=True,
                    timeout=step.timeout,
                    errors="replace",
                )
            else:
                proc = subprocess.run(
                    cmd,
                    cwd=str(cwd),
                    env=env,
                    shell=True,
                    capture_output=True,
                    text=True,
                    timeout=step.timeout,
                    errors="replace",
                )

            dur = int((time.time() - t0) * 1000)
            combined_output = (proc.stdout + ("\n" + proc.stderr if proc.stderr else "")).strip()

            return StepResult(
                step_id=step.id,
                command=cmd,
                exit_code=proc.returncode,
                success=proc.returncode == 0,
                stdout=proc.stdout,
                stderr=proc.stderr,
                output=combined_output,
                duration_ms=dur,
            )

        except subprocess.TimeoutExpired:
            dur = int((time.time() - t0) * 1000)
            msg = f"Step timed out after {step.timeout}s: {cmd}"
            return StepResult(
                step_id=step.id,
                command=cmd,
                exit_code=124,
                success=False,
                stderr=msg,
                output=msg,
                duration_ms=dur,
                error_summary="TimeoutExpired",
            )
        except Exception as e:
            dur = int((time.time() - t0) * 1000)
            return StepResult(
                step_id=step.id,
                command=cmd,
                exit_code=1,
                success=False,
                stderr=str(e),
                output=str(e),
                duration_ms=dur,
                error_summary=type(e).__name__,
            )

    def execute_plan(
        self,
        steps: List[ExecutionStep],
        shell_type: Optional[str] = None,
        default_cwd: str = "",
    ) -> PlanExecutionResult:
        """
        Execute a sequence of dependent steps.
        Stops immediately on failure of any step with stop_on_failure=True.
        Tracks completed, failed, and aborted steps.
        """
        shell_info = self.get_shell(shell_type)
        completed: List[StepResult] = []
        failed: Optional[StepResult] = None
        aborted: List[str] = []

        active_cwd = default_cwd or os.getcwd()

        for idx, step in enumerate(steps):
            # If previous step failed, abort remaining dependent steps!
            if failed is not None:
                aborted.append(step.id)
                continue

            # Update working directory if step modifies it or has specific cwd
            current_step_cwd = step.cwd or active_cwd

            res = self.execute_step(step, shell_info, current_step_cwd)

            # Check if this step changed working directory successfully
            cd_match = re.match(r"^cd\s+(.+)$", step.command.strip(), re.IGNORECASE)
            if cd_match and res.success:
                sub = cd_match.group(1).strip().strip('"').strip("'")
                active_cwd = str((Path(current_step_cwd) / sub).resolve())

            if res.success:
                completed.append(res)
            else:
                completed.append(res)
                failed = res
                if step.stop_on_failure:
                    # Halt subsequent steps immediately!
                    logger.warning(f"Step '{step.id}' failed with exit code {res.exit_code}. Halting dependent execution plan.")
                    # Mark all subsequent steps as aborted
                    for remaining in steps[idx + 1:]:
                        aborted.append(remaining.id)
                    break

        return PlanExecutionResult(
            success=failed is None,
            completed_steps=completed,
            failed_step=failed,
            aborted_step_ids=aborted,
            total_steps=len(steps),
        )


shell_service = ShellService()
