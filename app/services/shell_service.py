"""
Shell Service — Multi-shell detection, shell adapters, and structured step execution.
Supports Windows PowerShell 5.1, PowerShell 7 (pwsh), Command Prompt (cmd), Git Bash, and WSL.
Enforces strict exit-code preservation, dependency ordering, and stops on failure.
"""
import os
import sys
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


class ExecutionState(str, Enum):
    PLANNED = "PLANNED"
    VALIDATING = "VALIDATING"
    READY = "READY"
    RUNNING = "RUNNING"
    WAITING_FOR_INPUT = "WAITING_FOR_INPUT"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    TIMED_OUT = "TIMED_OUT"
    CANCELLED = "CANCELLED"
    BLOCKED = "BLOCKED"
    UNKNOWN = "UNKNOWN"


class ShellInfo(BaseModel):
    shell_type: ShellType
    name: str
    executable: str
    version: str
    is_available: bool = True
    supports_ampersand_chain: bool = False  # '&&' support
    statement_separator: str = ";"


class CommandOperation(BaseModel):
    operation_id: str
    command: str
    executable: Optional[str] = None
    args: List[str] = Field(default_factory=list)
    cwd: str = ""
    env: Dict[str, str] = Field(default_factory=dict)
    shell_type: str = "powershell"
    purpose: str = ""
    expected_result: str = ""
    timeout: int = 60
    is_daemon: bool = False
    depends_on: Optional[str] = None
    permission_requirements: str = "TRUSTED"
    status: ExecutionState = ExecutionState.PLANNED
    output: str = ""
    stdout: str = ""
    stderr: str = ""
    exit_code: Optional[int] = None
    duration_ms: int = 0
    error_summary: Optional[str] = None
    request_id: Optional[str] = None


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
    purpose: Optional[str] = None
    expected_result: Optional[str] = None
    depends_on: Optional[str] = None
    is_daemon: bool = False
    request_id: Optional[str] = None


class StepResult(BaseModel):
    step_id: str
    command: str
    exit_code: int
    success: bool
    status: ExecutionState = ExecutionState.UNKNOWN
    stdout: str = ""
    stderr: str = ""
    output: str = ""
    duration_ms: int = 0
    error_summary: Optional[str] = None
    operation: Optional[CommandOperation] = None


class PlanExecutionResult(BaseModel):
    success: bool
    state: ExecutionState = ExecutionState.UNKNOWN
    completed_steps: List[StepResult] = Field(default_factory=list)
    failed_step: Optional[StepResult] = None
    aborted_step_ids: List[str] = Field(default_factory=list)
    total_steps: int = 0


class ShellService:
    def __init__(self):
        self._shells_cache: Optional[Dict[ShellType, ShellInfo]] = None
        self._idempotency_cache: Dict[str, StepResult] = {}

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
                p = subprocess.run([ps_exe, "-NoProfile", "-Command", "Write-Output $PSVersionTable.PSVersion.ToString()"], capture_output=True, text=True, timeout=4)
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
        pwsh_path = shutil.which("pwsh.exe") or r"C:\Program Files\PowerShell\7\pwsh.exe"
        if Path(pwsh_path).exists():
            pwsh_ver = "7.0"
            try:
                p = subprocess.run([pwsh_path, "-NoProfile", "-Command", "Write-Output $PSVersionTable.PSVersion.ToString()"], capture_output=True, text=True, timeout=4)
                if p.returncode == 0 and p.stdout.strip():
                    pwsh_ver = p.stdout.strip()
            except Exception:
                pass
            shells[ShellType.PWSH] = ShellInfo(
                shell_type=ShellType.PWSH,
                name=f"PowerShell {pwsh_ver}",
                executable=pwsh_path,
                version=pwsh_ver,
                is_available=True,
                supports_ampersand_chain=True,
                statement_separator="&&",
            )

        # 3. Windows Command Prompt (cmd.exe)
        cmd_exe = shutil.which("cmd.exe") or r"C:\Windows\System32\cmd.exe"
        if Path(cmd_exe).exists():
            cmd_ver = "10.0"
            try:
                p = subprocess.run([cmd_exe, "/c", "ver"], capture_output=True, text=True, timeout=4)
                if p.returncode == 0 and p.stdout.strip():
                    m = re.search(r"\[Version\s+([0-9.]+)\]", p.stdout)
                    if m:
                        cmd_ver = m.group(1)
            except Exception:
                pass
            shells[ShellType.CMD] = ShellInfo(
                shell_type=ShellType.CMD,
                name="Command Prompt",
                executable=cmd_exe,
                version=cmd_ver,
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

        # 5. WSL Linux Bash (Check if distributions are genuinely installed)
        wsl_exe = shutil.which("wsl.exe") or r"C:\Windows\System32\wsl.exe"
        if Path(wsl_exe).exists():
            wsl_functional = False
            wsl_ver = "2.0"
            try:
                p = subprocess.run([wsl_exe, "-l", "-q"], capture_output=True, text=True, timeout=3)
                if p.returncode == 0 and p.stdout.strip():
                    wsl_functional = True
            except Exception:
                pass
            shells[ShellType.WSL] = ShellInfo(
                shell_type=ShellType.WSL,
                name="WSL (Linux)",
                executable=wsl_exe,
                version=wsl_ver,
                is_available=wsl_functional,
                supports_ampersand_chain=True,
                statement_separator="&&",
            )

        self._shells_cache = shells
        return shells

    def get_shell(self, shell_type: Optional[str] = None) -> ShellInfo:
        """Get detected ShellInfo for requested shell, falling back to an available shell."""
        shells = self.detect_available_shells()
        if shell_type:
            try:
                st = ShellType(shell_type.lower())
                if st in shells and shells[st].is_available:
                    return shells[st]
            except ValueError:
                pass

        # Defaults: Prefer PowerShell 5.1 or CMD on Windows
        ps = shells.get(ShellType.POWERSHELL)
        if ps and ps.is_available:
            return ps
        cmd = shells.get(ShellType.CMD)
        if cmd and cmd.is_available:
            return cmd
        available = [s for s in shells.values() if s.is_available]
        return available[0] if available else shells[ShellType.POWERSHELL]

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
                cmd_clean = cmd.strip()
                if (cmd_clean.startswith('"') or cmd_clean.startswith("'")) and not cmd_clean.startswith("&"):
                    cmd_clean = f"& {cmd_clean}"
                script_parts.append(cmd_clean)
                if i < len(commands) - 1:
                    # Enforce stop-on-failure: if command fails (either via $LASTEXITCODE or $?), abort immediately!
                    script_parts.append("if ($LASTEXITCODE -ne $null -and $LASTEXITCODE -ne 0) { exit $LASTEXITCODE } elseif (-not $?) { exit 1 }")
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
        Enforces execution state transitions, working directory validation, and request idempotency.
        """
        import time

        # 1. Idempotency Check
        if step.request_id and step.request_id in self._idempotency_cache:
            logger.info(f"Returning cached result for idempotent request '{step.request_id}'")
            return self._idempotency_cache[step.request_id]

        t0 = time.time()
        cwd = Path(step.cwd or default_cwd).resolve()

        op = CommandOperation(
            operation_id=step.id,
            command=step.command,
            executable=step.program or shell_info.executable,
            args=step.args,
            cwd=str(cwd),
            env=step.env,
            shell_type=shell_info.shell_type.value,
            purpose=step.purpose or step.description or "",
            expected_result=step.expected_result or "",
            timeout=step.timeout,
            is_daemon=step.is_daemon,
            depends_on=step.depends_on,
            status=ExecutionState.VALIDATING,
            request_id=step.request_id,
        )

        # 2. Validate Working Directory
        if not cwd.exists():
            op.status = ExecutionState.FAILED
            op.exit_code = 1
            op.stderr = f"Working directory does not exist: {cwd}"
            op.output = op.stderr
            op.error_summary = f"DirectoryNotFound: {cwd}"
            res = StepResult(
                step_id=step.id,
                command=step.command,
                exit_code=1,
                success=False,
                status=ExecutionState.FAILED,
                stderr=op.stderr,
                output=op.output,
                duration_ms=0,
                error_summary=op.error_summary,
                operation=op,
            )
            if step.request_id:
                self._idempotency_cache[step.request_id] = res
            return res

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
        elif sys.prefix != sys.base_prefix:
            active_scripts = Path(sys.executable).parent
            if active_scripts.exists():
                env["PATH"] = str(active_scripts) + os.pathsep + env.get("PATH", "")
                if "VIRTUAL_ENV" not in env:
                    env["VIRTUAL_ENV"] = sys.prefix

        cmd = step.command.strip()
        op.status = ExecutionState.RUNNING

        # Handle directory change steps (e.g. cd <folder>)
        cd_match = re.match(r"^cd(?:\s+/d)?\s+(.+)$", cmd, re.IGNORECASE)
        if cd_match:
            target_sub = cd_match.group(1).strip().strip('"').strip("'")
            if target_sub.lower().startswith("/d "):
                target_sub = target_sub[3:].strip().strip('"').strip("'")

            target_path = Path(target_sub)
            if target_path.is_absolute():
                new_target = target_path.resolve()
            else:
                root_name = cwd.name.lower().strip("-_ ")
                sub_clean = target_sub.lower().strip("-_ /\\")
                if sub_clean == root_name and not (cwd / target_sub).exists():
                    new_target = cwd
                elif target_sub.replace("\\", "/").lower().startswith(root_name + "/"):
                    rel_sub = target_sub[len(root_name) + 1:]
                    new_target = (cwd / rel_sub).resolve()
                else:
                    new_target = (cwd / target_sub).resolve()

            dur = int((time.time() - t0) * 1000)
            if not new_target.exists():
                err_msg = f"cd: The system cannot find the path specified: '{new_target}'"
                op.status = ExecutionState.FAILED
                op.exit_code = 1
                op.stderr = err_msg
                op.output = err_msg
                op.duration_ms = dur
                op.error_summary = f"PathNotFound: {target_sub}"
                res = StepResult(
                    step_id=step.id,
                    command=cmd,
                    exit_code=1,
                    success=False,
                    status=ExecutionState.FAILED,
                    stderr=err_msg,
                    output=err_msg,
                    duration_ms=dur,
                    error_summary=op.error_summary,
                    operation=op,
                )
                if step.request_id:
                    self._idempotency_cache[step.request_id] = res
                return res
            else:
                op.status = ExecutionState.SUCCEEDED
                op.exit_code = 0
                op.output = f"Changed directory to {new_target}"
                op.duration_ms = dur
                res = StepResult(
                    step_id=step.id,
                    command=cmd,
                    exit_code=0,
                    success=True,
                    status=ExecutionState.SUCCEEDED,
                    output=op.output,
                    duration_ms=dur,
                    operation=op,
                )
                if step.request_id:
                    self._idempotency_cache[step.request_id] = res
                return res

        try:
            # 3. Invocation: Direct program execution or shell adapter
            if step.program:
                proc = subprocess.run(
                    [step.program] + step.args,
                    cwd=str(cwd),
                    env=env,
                    capture_output=True,
                    text=True,
                    timeout=step.timeout,
                    errors="replace",
                )
            else:
                st = shell_info.shell_type
                if st in (ShellType.POWERSHELL, ShellType.PWSH):
                    cmd_clean = cmd.strip()
                    if (cmd_clean.startswith('"') or cmd_clean.startswith("'")) and not cmd_clean.startswith("&"):
                        ps_target = f"& {cmd_clean}"
                    else:
                        ps_target = cmd_clean
                    ps_cmd = f"{ps_target} ; if ($LASTEXITCODE -ne $null -and $LASTEXITCODE -ne 0) {{ exit $LASTEXITCODE }} elseif (-not $?) {{ exit 1 }}"
                    proc = subprocess.run(
                        [shell_info.executable, "-NoProfile", "-NonInteractive", "-Command", ps_cmd],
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
            raw_stderr = proc.stderr or ""
            clean_err = raw_stderr
            if "#< CLIXML" in clean_err:
                matches = re.findall(r'<S S="[^"]*">([^<]*)</S>', clean_err)
                if matches:
                    clean_err = "".join(matches).replace("_x000D__x000A_", "\n").replace("_x000A_", "\n").strip()

            combined_output = (proc.stdout + ("\n" + clean_err if clean_err else "")).strip()

            op_status = ExecutionState.SUCCEEDED if proc.returncode == 0 else ExecutionState.FAILED
            op.status = op_status
            op.exit_code = proc.returncode
            op.stdout = proc.stdout
            op.stderr = clean_err
            op.output = combined_output
            op.duration_ms = dur

            res = StepResult(
                step_id=step.id,
                command=cmd,
                exit_code=proc.returncode,
                success=proc.returncode == 0,
                status=op_status,
                stdout=proc.stdout,
                stderr=clean_err,
                output=combined_output,
                duration_ms=dur,
                operation=op,
            )
            if step.request_id:
                self._idempotency_cache[step.request_id] = res
            return res

        except subprocess.TimeoutExpired:
            dur = int((time.time() - t0) * 1000)
            msg = f"Step timed out after {step.timeout}s: {cmd}"
            op.status = ExecutionState.TIMED_OUT
            op.exit_code = 124
            op.stderr = msg
            op.output = msg
            op.duration_ms = dur
            op.error_summary = "TimeoutExpired"
            res = StepResult(
                step_id=step.id,
                command=cmd,
                exit_code=124,
                success=False,
                status=ExecutionState.TIMED_OUT,
                stderr=msg,
                output=msg,
                duration_ms=dur,
                error_summary="TimeoutExpired",
                operation=op,
            )
            if step.request_id:
                self._idempotency_cache[step.request_id] = res
            return res
        except KeyboardInterrupt:
            dur = int((time.time() - t0) * 1000)
            msg = f"Step cancelled by user: {cmd}"
            op.status = ExecutionState.CANCELLED
            op.exit_code = 130
            op.stderr = msg
            op.output = msg
            op.duration_ms = dur
            op.error_summary = "Cancelled"
            res = StepResult(
                step_id=step.id,
                command=cmd,
                exit_code=130,
                success=False,
                status=ExecutionState.CANCELLED,
                stderr=msg,
                output=msg,
                duration_ms=dur,
                error_summary="Cancelled",
                operation=op,
            )
            return res
        except Exception as e:
            dur = int((time.time() - t0) * 1000)
            op.status = ExecutionState.FAILED
            op.exit_code = 1
            op.stderr = str(e)
            op.output = str(e)
            op.duration_ms = dur
            op.error_summary = type(e).__name__
            res = StepResult(
                step_id=step.id,
                command=cmd,
                exit_code=1,
                success=False,
                status=ExecutionState.FAILED,
                stderr=str(e),
                output=str(e),
                duration_ms=dur,
                error_summary=type(e).__name__,
                operation=op,
            )
            if step.request_id:
                self._idempotency_cache[step.request_id] = res
            return res

    def execute_plan(
        self,
        steps: List[ExecutionStep],
        shell_type: Optional[str] = None,
        default_cwd: str = "",
        listener_callback=None,
    ) -> PlanExecutionResult:
        """
        Execute a sequence of dependent steps line-by-line.
        Stops immediately on failure of any step with stop_on_failure=True.
        Tracks completed, failed, and aborted steps with full execution state.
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

            if listener_callback:
                try:
                    listener_callback(step, "START", None)
                except Exception:
                    pass

            res = self.execute_step(step, shell_info, current_step_cwd)

            if listener_callback:
                try:
                    listener_callback(step, "DONE", res)
                except Exception:
                    pass

            # Check if this step changed working directory successfully
            cd_match = re.match(r"^cd(?:\s+/d)?\s+(.+)$", step.command.strip(), re.IGNORECASE)
            if cd_match and res.success:
                sub = cd_match.group(1).strip().strip('"').strip("'")
                if sub.lower().startswith("/d "):
                    sub = sub[3:].strip().strip('"').strip("'")
                sub_p = Path(sub)
                if sub_p.is_absolute():
                    active_cwd = str(sub_p.resolve())
                else:
                    curr_p = Path(current_step_cwd)
                    root_name = curr_p.name.lower().strip("-_ ")
                    sub_clean = sub.lower().strip("-_ /\\")
                    if sub_clean == root_name and not (curr_p / sub).exists():
                        active_cwd = str(curr_p.resolve())
                    elif sub.replace("\\", "/").lower().startswith(root_name + "/"):
                        rel_sub = sub[len(root_name) + 1:]
                        active_cwd = str((curr_p / rel_sub).resolve())
                    else:
                        active_cwd = str((curr_p / sub).resolve())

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

        overall_state = ExecutionState.SUCCEEDED if failed is None else ExecutionState.FAILED

        return PlanExecutionResult(
            success=failed is None,
            state=overall_state,
            completed_steps=completed,
            failed_step=failed,
            aborted_step_ids=aborted,
            total_steps=len(steps),
        )


shell_service = ShellService()
