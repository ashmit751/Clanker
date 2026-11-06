"""
Error Intelligence Service — Centralized error diagnosis, root cause analysis, and recovery planning.
Classifies errors across Shell, Node/JS, Frontend, Python, Git, Filesystem, and Tools.
Provides deterministic diagnosis for known signatures and AI-assisted diagnosis for ambiguous cases.
"""
import re
import json
import logging
from enum import Enum
from pathlib import Path
from typing import Dict, Any, List, Optional
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)


class ErrorCategory(str, Enum):
    SHELL_SYNTAX = "SHELL_SYNTAX"
    NODE_PACKAGE = "NODE_PACKAGE"
    FRONTEND_BUILD = "FRONTEND_BUILD"
    PYTHON_ENV = "PYTHON_ENV"
    GIT_STATE = "GIT_STATE"
    FILESYSTEM = "FILESYSTEM"
    NETWORK_API = "NETWORK_API"
    DATABASE = "DATABASE"
    BUILD_TEST = "BUILD_TEST"
    CLANKER_AGENT = "CLANKER_AGENT"


class ErrorDiagnosis(BaseModel):
    category: ErrorCategory
    signature: str
    likely_cause: str
    confidence: float = Field(ge=0.0, le=1.0)
    evidence: List[str] = Field(default_factory=list)
    recommended_action: str
    suggested_fix_cmd: Optional[str] = None
    suggested_file_edit: Optional[Dict[str, Any]] = None
    risk_level: str = "LOW"  # LOW, MEDIUM, HIGH
    auto_recovery_permitted: bool = False
    human_input_needed: bool = False
    verification_steps: List[str] = Field(default_factory=list)
    rollback_plan: Optional[str] = None


class ErrorIntelligenceService:
    def __init__(self):
        self._history: List[Dict[str, Any]] = []

    def diagnose_error(
        self,
        command: str,
        stdout: str,
        stderr: str,
        exit_code: int,
        shell_type: str = "powershell",
        cwd: str = "",
        project_root: str = "",
        previous_attempts: int = 0,
    ) -> ErrorDiagnosis:
        diag = self._evaluate_diagnosis(
            command=command,
            stdout=stdout,
            stderr=stderr,
            exit_code=exit_code,
            shell_type=shell_type,
            cwd=cwd,
            project_root=project_root,
        )
        if previous_attempts >= 2:
            diag.auto_recovery_permitted = False
            diag.human_input_needed = True
            diag.evidence.append(f"Bounded retry limit reached ({previous_attempts}/2). Automated retries suspended to prevent loops.")
        return diag

    def _evaluate_diagnosis(
        self,
        command: str,
        stdout: str,
        stderr: str,
        exit_code: int,
        shell_type: str = "powershell",
        cwd: str = "",
        project_root: str = "",
    ) -> ErrorDiagnosis:
        combined_text = f"{stderr}\n{stdout}\n{command}".strip()
        cwd_path = Path(cwd or project_root or ".").resolve()

        # ── 1. SHELL & COMMAND SYNTAX (e.g. PowerShell 5.1 '&&' failure) ───────────
        if "The token '&&' is not a valid statement separator" in combined_text:
            return ErrorDiagnosis(
                category=ErrorCategory.SHELL_SYNTAX,
                signature="POWERSHELL_51_AMPERSAND_SEPARATOR",
                likely_cause=(
                    "Windows PowerShell 5.1 does not support '&&' as a statement separator. "
                    "Chaining dependent commands with '&&' causes a parser syntax error."
                ),
                confidence=1.0,
                evidence=[
                    "Stderr matches: The token '&&' is not a valid statement separator in this version.",
                    f"Selected shell: {shell_type}",
                    f"Command attempted: {command}",
                ],
                recommended_action="Execute commands as individual structured steps with dependent stop-on-failure exit code checking.",
                suggested_fix_cmd=None,  # Will be broken into sequential steps by the planner
                risk_level="LOW",
                auto_recovery_permitted=True,
                human_input_needed=False,
                verification_steps=[
                    "Validate each step individually",
                    "Stop subsequent steps if prerequisite step exits with non-zero code",
                ],
            )

        if "syntax error near unexpected token" in combined_text:
            return ErrorDiagnosis(
                category=ErrorCategory.SHELL_SYNTAX,
                signature="BASH_SYNTAX_ERROR",
                likely_cause="Bash syntax error in command string (unbalanced quotes, parenthesis, or redirect syntax).",
                confidence=0.95,
                evidence=[f"Stderr: {stderr[:200]}"],
                recommended_action="Check quoting and syntax for bash execution.",
                risk_level="LOW",
                auto_recovery_permitted=False,
                human_input_needed=True,
                verification_steps=["Inspect command string before execution"],
            )

        term_not_recog = re.search(r"The term '([^']+)' is not recognized", combined_text, re.IGNORECASE)
        cmd_not_found = re.search(r"is not recognized as an internal or external command", combined_text, re.IGNORECASE)
        if term_not_recog or cmd_not_found:
            missing_cmd = term_not_recog.group(1) if term_not_recog else command.split()[0]
            # Check for common npm runners
            suggested = f"npx {missing_cmd}" if missing_cmd in ("vite", "nodemon", "tsc", "eslint", "prettier") else None
            return ErrorDiagnosis(
                category=ErrorCategory.SHELL_SYNTAX,
                signature="COMMAND_NOT_FOUND",
                likely_cause=f"The executable '{missing_cmd}' was not found in PATH or the active virtual environment.",
                confidence=0.92,
                evidence=[f"Target command '{missing_cmd}' failed invocation in {cwd_path}"],
                recommended_action=f"Verify '{missing_cmd}' is installed. For local npm packages, prefix with 'npx' or check node_modules/.bin.",
                suggested_fix_cmd=suggested,
                risk_level="LOW",
                auto_recovery_permitted=suggested is not None,
                human_input_needed=suggested is None,
                verification_steps=[f"Test `{missing_cmd} --version` or check binary path"],
            )

        # ── 2. NODE.JS & NPM FAILURES ──────────────────────────────────────────────
        missing_script = re.search(r"npm error Missing script: \"([^\"]+)\"", combined_text, re.IGNORECASE)
        if missing_script:
            script_name = missing_script.group(1)
            # Inspect package.json to see available scripts
            pkg_file = cwd_path / "package.json"
            available = []
            suggested_script = None
            if pkg_file.exists():
                try:
                    with open(pkg_file, "r", encoding="utf-8") as f:
                        data = json.load(f)
                        available = list(data.get("scripts", {}).keys())
                        if script_name == "start" and "dev" in available:
                            suggested_script = "npm run dev"
                        elif script_name == "dev" and "start" in available:
                            suggested_script = "npm start"
                except Exception:
                    pass

            return ErrorDiagnosis(
                category=ErrorCategory.NODE_PACKAGE,
                signature="NPM_MISSING_SCRIPT",
                likely_cause=f"Script '{script_name}' is not defined in package.json. Available scripts: {available or 'None'}.",
                confidence=0.98,
                evidence=[f"npm reported missing script '{script_name}'"],
                recommended_action=f"Use one of the declared scripts in package.json: {', '.join(available)}",
                suggested_fix_cmd=suggested_script,
                risk_level="LOW",
                auto_recovery_permitted=suggested_script is not None,
                human_input_needed=suggested_script is None,
                verification_steps=["Verify script exits 0 or enters live server state"],
            )

        module_not_found_js = re.search(r"Cannot find module '([^']+)'|Module not found: Can't resolve '([^']+)'", combined_text, re.IGNORECASE)
        if module_not_found_js:
            missing_mod = module_not_found_js.group(1) or module_not_found_js.group(2)
            # Avoid installing relative imports like './App'
            is_package = not missing_mod.startswith(".") and not missing_mod.startswith("/")
            return ErrorDiagnosis(
                category=ErrorCategory.NODE_PACKAGE,
                signature="NODE_MODULE_NOT_FOUND",
                likely_cause=f"Node.js module '{missing_mod}' is not installed in node_modules.",
                confidence=0.95,
                evidence=[f"Module resolution failed for '{missing_mod}'"],
                recommended_action=f"Install dependency '{missing_mod}' via package manager." if is_package else f"Fix relative import path '{missing_mod}'.",
                suggested_fix_cmd=f"npm install {missing_mod}" if is_package else None,
                risk_level="LOW",
                auto_recovery_permitted=is_package,
                human_input_needed=not is_package,
                verification_steps=[f"Check node_modules/{missing_mod} exists after install"],
            )

        # Destructive npm audit fix --force safeguard
        if "npm audit fix --force" in command:
            return ErrorDiagnosis(
                category=ErrorCategory.NODE_PACKAGE,
                signature="HIGH_RISK_AUDIT_FORCE",
                likely_cause="Automatic 'npm audit fix --force' was triggered, which introduces breaking dependency updates.",
                confidence=1.0,
                evidence=["Command contains 'npm audit fix --force'"],
                recommended_action="Do not use --force automatically. Inspect audit findings or use targeted package updates.",
                risk_level="HIGH",
                auto_recovery_permitted=False,
                human_input_needed=True,
                verification_steps=["Inspect package.json diff before modifying"],
            )

        # ── 3. PORT CONFLICTS & EADDRINUSE ────────────────────────────────────────
        port_conflict = re.search(r"EADDRINUSE.*?[:\s](\d+)|only one usage of each socket address.*?[:\s](\d+)", combined_text, re.IGNORECASE)
        if port_conflict:
            port = port_conflict.group(1) or port_conflict.group(2)
            return ErrorDiagnosis(
                category=ErrorCategory.FRONTEND_BUILD,
                signature="PORT_ALREADY_IN_USE",
                likely_cause=f"Port {port} is already occupied by another running process or dev server.",
                confidence=0.99,
                evidence=[f"Socket bind failed on port {port}"],
                recommended_action=f"Terminate the stale process on port {port} or configure the dev server to use an alternate port.",
                suggested_fix_cmd=f"netstat -ano | findstr :{port}",
                risk_level="MEDIUM",
                auto_recovery_permitted=True,
                human_input_needed=False,
                verification_steps=[f"Verify port {port} is free before restarting"],
            )

        # ── 4. PYTHON FAILURES ────────────────────────────────────────────────────
        py_missing_mod = re.search(r"ModuleNotFoundError: No module named '([^']+)'", combined_text)
        if py_missing_mod:
            py_mod = py_missing_mod.group(1)
            # Map common import names to pypi package names
            pypi_map = {"bs4": "beautifulsoup4", "yaml": "pyyaml", "PIL": "pillow", "dotenv": "python-dotenv", "cv2": "opencv-python"}
            pkg_install = pypi_map.get(py_mod, py_mod)
            return ErrorDiagnosis(
                category=ErrorCategory.PYTHON_ENV,
                signature="PYTHON_MODULE_NOT_FOUND",
                likely_cause=f"Python module '{py_mod}' is not installed in the virtual environment.",
                confidence=0.95,
                evidence=[f"ModuleNotFoundError for '{py_mod}'"],
                recommended_action=f"Install Python package '{pkg_install}' into the virtual environment.",
                suggested_fix_cmd=f"pip install {pkg_install}",
                risk_level="LOW",
                auto_recovery_permitted=True,
                human_input_needed=False,
                verification_steps=[f"Verify `python -c \"import {py_mod}\"` exits 0"],
            )

        py_indent = re.search(r"IndentationError: (.*)", combined_text)
        py_syntax = re.search(r"SyntaxError: (.*)", combined_text)
        if py_indent or py_syntax:
            detail = (py_indent.group(1) if py_indent else py_syntax.group(1)).strip()
            return ErrorDiagnosis(
                category=ErrorCategory.PYTHON_ENV,
                signature="PYTHON_SYNTAX_ERROR",
                likely_cause=f"Python code defect: {detail}",
                confidence=0.95,
                evidence=[detail],
                recommended_action="Inspect the file and line indicated in the traceback and fix syntax/indentation.",
                risk_level="LOW",
                auto_recovery_permitted=False,
                human_input_needed=True,
                verification_steps=["Run linter or `python -m py_compile <file>` to verify"],
            )

        # ── 5. GIT STATE & WORKSPACE CONFLICTS ────────────────────────────────────
        if "fatal: not a git repository" in combined_text:
            return ErrorDiagnosis(
                category=ErrorCategory.GIT_STATE,
                signature="GIT_NOT_A_REPOSITORY",
                likely_cause=f"Directory '{cwd_path}' is not initialized as a Git repository.",
                confidence=1.0,
                evidence=["fatal: not a git repository (or any of the parent directories): .git"],
                recommended_action="Run `git init` or target an active Git repository folder.",
                suggested_fix_cmd="git init",
                risk_level="LOW",
                auto_recovery_permitted=True,
                human_input_needed=False,
                verification_steps=["Check `.git` directory exists"],
            )

        # ── 6. FILESYSTEM & PATHS ─────────────────────────────────────────────────
        if "The system cannot find the path specified" in combined_text or "No such file or directory" in combined_text:
            return ErrorDiagnosis(
                category=ErrorCategory.FILESYSTEM,
                signature="PATH_NOT_FOUND",
                likely_cause="The specified target file or directory does not exist on disk.",
                confidence=0.9,
                evidence=[f"Path error in working directory {cwd_path}"],
                recommended_action="Check the path spelling, ensure parent folders exist, or create the directory.",
                risk_level="LOW",
                auto_recovery_permitted=False,
                human_input_needed=True,
                verification_steps=["Inspect filesystem with directory listing"],
            )

        # ── 7. GENERIC / UNKNOWN ERROR FALLBACK ────────────────────────────────────
        return ErrorDiagnosis(
            category=ErrorCategory.BUILD_TEST,
            signature="GENERIC_COMMAND_FAILURE",
            likely_cause=f"Command exited with non-zero status code {exit_code}.",
            confidence=0.5,
            evidence=[stderr[:300] if stderr else stdout[:300]],
            recommended_action="Inspect the error logs, gather project context, and apply safe corrective action.",
            risk_level="MEDIUM",
            auto_recovery_permitted=False,
            human_input_needed=True,
            verification_steps=["Inspect logs and re-test"],
        )


error_intelligence_service = ErrorIntelligenceService()
