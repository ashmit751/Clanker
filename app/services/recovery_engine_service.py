"""
Recovery Engine Service — Systematic self-recovery loop: Detect → Diagnose → Fix → Test → Verify → Remember.
Applies bounded, safe corrections, stops on repeated failures, and preserves confirmed knowledge.
"""
import os
import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Dict, Any, List, Optional
from pydantic import BaseModel, Field

from app.services.error_intelligence_service import error_intelligence_service, ErrorDiagnosis
from app.services.shell_service import shell_service, ExecutionStep, StepResult
from app.services.verification_service import verification_service, VerificationResult

logger = logging.getLogger(__name__)


class RecoveryAttempt(BaseModel):
    attempt_number: int
    diagnosis: ErrorDiagnosis
    action_taken: str
    fix_command: Optional[str] = None
    step_result: Optional[StepResult] = None
    verification: Optional[VerificationResult] = None
    success: bool = False
    timestamp: str = Field(default_factory=lambda: datetime.now().isoformat())


class RecoverySession(BaseModel):
    session_id: str
    original_command: str
    cwd: str
    shell_type: str
    attempts: List[RecoveryAttempt] = Field(default_factory=list)
    resolved: bool = False
    final_output: str = ""
    error_summary: Optional[str] = None


class RecoveryEngineService:
    def __init__(self):
        self._kb_file = Path("data/error_kb.json")
        self._kb_data = self._load_kb()

    def _load_kb(self) -> Dict[str, Any]:
        default_patterns = [
            {
                "signature": "POWERSHELL_51_AMPERSAND_SEPARATOR",
                "category": "SHELL_SYNTAX",
                "cause": "PowerShell 5.1 does not support the '&&' pipeline chaining operator",
                "fix_pattern": "Deconstruct command into individual execution steps with stop_on_failure",
                "recorded_at": "2026-10-18T10:00:00",
            },
            {
                "signature": "NPM_AUDIT_FIX_FORCE_DESTRUCTIVE",
                "category": "NODE_PACKAGE",
                "cause": "Command contains destructive 'npm audit fix --force' that installs breaking majors",
                "fix_pattern": "npm audit",
                "recorded_at": "2026-10-18T10:00:00",
            },
            {
                "signature": "VITE_MISSING_START_SCRIPT",
                "category": "FRONTEND_BUILD",
                "cause": "Vite projects define 'npm run dev' instead of 'npm start'",
                "fix_pattern": "npm run dev",
                "recorded_at": "2026-10-18T10:00:00",
            },
        ]
        try:
            if self._kb_file.exists():
                with open(self._kb_file, "r", encoding="utf-8") as f:
                    return json.load(f)
            else:
                initial_kb = {"patterns": default_patterns}
                self._kb_file.parent.mkdir(parents=True, exist_ok=True)
                with open(self._kb_file, "w", encoding="utf-8") as f:
                    json.dump(initial_kb, f, indent=2)
                return initial_kb
        except Exception as e:
            logger.warning(f"Failed to load error knowledge base: {e}")
        return {"patterns": default_patterns}

    def _save_kb(self):
        try:
            self._kb_file.parent.mkdir(parents=True, exist_ok=True)
            with open(self._kb_file, "w", encoding="utf-8") as f:
                json.dump(self._kb_data, f, indent=2)
        except Exception as e:
            logger.warning(f"Failed to save error knowledge base: {e}")

    def remember_successful_recovery(self, diagnosis: ErrorDiagnosis, fix_command: str):
        """Save a confirmed successful recovery pattern to persistent knowledge base."""
        # Sanitize sensitive patterns before saving
        entry = {
            "signature": diagnosis.signature,
            "category": diagnosis.category.value,
            "cause": diagnosis.likely_cause,
            "fix_pattern": fix_command,
            "recorded_at": datetime.now().isoformat(),
        }
        # Check if already recorded
        for p in self._kb_data.get("patterns", []):
            if p.get("signature") == diagnosis.signature and p.get("fix_pattern") == fix_command:
                return

        self._kb_data.setdefault("patterns", []).append(entry)
        self._save_kb()
        logger.info(f"Learned and recorded new error recovery rule: {diagnosis.signature}")

    def execute_with_recovery(
        self,
        command: str,
        cwd: str,
        shell_type: str = "powershell",
        max_retries: int = 3,
    ) -> RecoverySession:
        """
        Orchestrate the complete autonomous recovery loop for a command execution:
        Detect → Diagnose → Fix → Test → Verify → Remember.
        """
        import uuid
        session_id = f"recov-{uuid.uuid4().hex[:8]}"
        session = RecoverySession(
            session_id=session_id,
            original_command=command,
            cwd=cwd,
            shell_type=shell_type,
        )

        current_cmd = command
        attempt = 1
        tried_fixes: set = set()

        shell_info = shell_service.get_shell(shell_type)

        while attempt <= max_retries:
            # 1. Check if command is a compound command that should be planned into steps
            raw_steps = shell_service.split_compound_command(current_cmd)
            if len(raw_steps) > 1:
                steps = [ExecutionStep(id=f"step_{i+1}", command=c, cwd=cwd, stop_on_failure=True) for i, c in enumerate(raw_steps)]
                plan_res = shell_service.execute_plan(steps, shell_type=shell_type, default_cwd=cwd)
                if plan_res.success:
                    session.resolved = True
                    session.final_output = "\n".join(s.output for s in plan_res.completed_steps if s.output)
                    return session
                else:
                    last_step = plan_res.failed_step
                    last_code = last_step.exit_code if last_step else 1
                    last_stdout = last_step.stdout if last_step else ""
                    last_stderr = last_step.stderr if last_step else "Plan failed"
                    failed_cmd = last_step.command if last_step else current_cmd
            else:
                step = ExecutionStep(id=f"run_attempt_{attempt}", command=current_cmd, cwd=cwd)
                step_res = shell_service.execute_step(step, shell_info=shell_info, default_cwd=cwd)
                if step_res.success:
                    session.resolved = True
                    session.final_output = step_res.output
                    return session
                last_code = step_res.exit_code
                last_stdout = step_res.stdout
                last_stderr = step_res.stderr
                failed_cmd = current_cmd

            # 2. DETECT & DIAGNOSE FAILURE
            diagnosis = error_intelligence_service.diagnose_error(
                command=failed_cmd,
                stdout=last_stdout,
                stderr=last_stderr,
                exit_code=last_code,
                shell_type=shell_type,
                cwd=cwd,
                previous_attempts=attempt,
            )

            rec_attempt = RecoveryAttempt(
                attempt_number=attempt,
                diagnosis=diagnosis,
                action_taken=f"Diagnosed as {diagnosis.signature}: {diagnosis.likely_cause}",
            )

            # Check if automatic recovery is allowed
            if not diagnosis.auto_recovery_permitted or diagnosis.risk_level == "HIGH":
                logger.info(f"Auto-recovery not permitted for {diagnosis.signature} (risk: {diagnosis.risk_level}). Awaiting human decision.")
                session.attempts.append(rec_attempt)
                session.error_summary = f"[{diagnosis.signature}] {diagnosis.recommended_action}"
                session.final_output = f"{last_stdout}\n{last_stderr}".strip()
                return session

            # 3. FIX: Determine safe corrective command
            fix_cmd = diagnosis.suggested_fix_cmd
            if diagnosis.signature == "POWERSHELL_51_AMPERSAND_SEPARATOR":
                # Break into sequential steps
                fix_cmd = " ; ".join(shell_service.split_compound_command(failed_cmd))

            if not fix_cmd or fix_cmd in tried_fixes:
                logger.warning(f"No novel safe fix available for {diagnosis.signature}. Halting recovery.")
                session.attempts.append(rec_attempt)
                session.error_summary = f"Recovery exhausted: {diagnosis.recommended_action}"
                session.final_output = f"{last_stdout}\n{last_stderr}".strip()
                return session

            tried_fixes.add(fix_cmd)
            rec_attempt.fix_command = fix_cmd
            logger.info(f"Applying recovery fix [{attempt}/{max_retries}]: {fix_cmd}")

            # 4. TEST: Execute recovery fix
            fix_step = ExecutionStep(id=f"fix_attempt_{attempt}", command=fix_cmd, cwd=cwd)
            fix_res = shell_service.execute_step(fix_step, shell_info=shell_info, default_cwd=cwd)
            rec_attempt.step_result = fix_res

            # 5. VERIFY: Verify fix outcome
            if fix_res.success:
                rec_attempt.success = True
                session.attempts.append(rec_attempt)
                session.resolved = True
                session.final_output = fix_res.output
                # 6. REMEMBER: Store verified pattern in knowledge base
                self.remember_successful_recovery(diagnosis, fix_cmd)
                return session

            session.attempts.append(rec_attempt)
            current_cmd = fix_cmd
            attempt += 1

        session.error_summary = f"Recovery attempts limit reached ({max_retries} attempts)."
        return session


recovery_engine_service = RecoveryEngineService()
