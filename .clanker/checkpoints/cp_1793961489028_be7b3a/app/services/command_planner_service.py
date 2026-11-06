"""
Command Planner Service — Project inspection, framework detection, and safe execution planning.
Prevents blind execution of invalid commands (e.g. react-scripts in Vite, npm audit fix --force, missing scripts).
Generates structured execution plans with dependent ordering and stop-on-failure guards.
"""
import os
import json
import logging
from pathlib import Path
from typing import Dict, Any, List, Optional
from pydantic import BaseModel, Field

from app.services.shell_service import ExecutionStep, shell_service

logger = logging.getLogger(__name__)


class ProjectInspection(BaseModel):
    project_root: str
    project_type: str = "unknown"  # "node", "python", "static", "mixed", "unknown"
    framework: Optional[str] = None  # "vite", "cra", "next", "vue", "fastapi", "flask", etc.
    package_manager: str = "npm"    # "npm", "pnpm", "yarn", "bun", "pip", "poetry"
    scripts: Dict[str, str] = Field(default_factory=dict)
    has_git: bool = False
    has_venv: bool = False
    entry_point: Optional[str] = None


class CommandPlan(BaseModel):
    raw_intent: str
    target_cwd: str
    steps: List[ExecutionStep] = Field(default_factory=list)
    inspection: Optional[ProjectInspection] = None
    warnings: List[str] = Field(default_factory=list)
    requires_confirmation: bool = False


class CommandPlannerService:
    def inspect_directory(self, folder_path: str) -> ProjectInspection:
        """Inspect a directory to detect language, framework, package manager, and available scripts."""
        p = Path(folder_path).resolve()
        if not p.exists() or not p.is_dir():
            return ProjectInspection(project_root=str(p))

        has_git = (p / ".git").exists()
        has_venv = (p / "venv").exists() or (p / ".venv").exists()

        # Check for Node.js / JavaScript project
        pkg_file = p / "package.json"
        if pkg_file.exists():
            scripts: Dict[str, str] = {}
            deps: Dict[str, str] = {}
            dev_deps: Dict[str, str] = {}
            try:
                with open(pkg_file, "r", encoding="utf-8") as f:
                    pkg_data = json.load(f)
                    scripts = pkg_data.get("scripts", {})
                    deps = pkg_data.get("dependencies", {})
                    dev_deps = pkg_data.get("devDependencies", {})
            except Exception as e:
                logger.warning(f"Failed to read package.json in {p}: {e}")

            # Detect package manager from lockfile
            pkg_mgr = "npm"
            if (p / "pnpm-lock.yaml").exists():
                pkg_mgr = "pnpm"
            elif (p / "yarn.lock").exists():
                pkg_mgr = "yarn"
            elif (p / "bun.lockb").exists():
                pkg_mgr = "bun"

            # Detect frontend framework
            framework = None
            if "next" in deps:
                framework = "next"
            elif "vite" in dev_deps or (p / "vite.config.js").exists() or (p / "vite.config.ts").exists():
                framework = "vite"
            elif "react-scripts" in deps or "react-scripts" in dev_deps:
                framework = "cra"
            elif "vue" in deps:
                framework = "vue"
            elif "react" in deps:
                framework = "react"

            return ProjectInspection(
                project_root=str(p),
                project_type="node",
                framework=framework,
                package_manager=pkg_mgr,
                scripts=scripts,
                has_git=has_git,
                has_venv=has_venv,
                entry_point="package.json",
            )

        # Check for Python project
        if (p / "requirements.txt").exists() or (p / "pyproject.toml").exists() or (p / "setup.py").exists() or list(p.glob("*.py")):
            return ProjectInspection(
                project_root=str(p),
                project_type="python",
                framework="fastapi" if (p / "app").exists() else None,
                package_manager="pip",
                has_git=has_git,
                has_venv=has_venv,
                entry_point="run.py" if (p / "run.py").exists() else "main.py" if (p / "main.py").exists() else None,
            )

        # Check for static web project
        if (p / "index.html").exists():
            return ProjectInspection(
                project_root=str(p),
                project_type="static",
                framework="html5",
                has_git=has_git,
                has_venv=has_venv,
                entry_point="index.html",
            )

        return ProjectInspection(
            project_root=str(p),
            has_git=has_git,
            has_venv=has_venv,
        )

    def plan_command(
        self,
        raw_command: str,
        workspace_root: str,
        shell_type: str = "powershell",
    ) -> CommandPlan:
        """
        Build a safe, validated execution plan from a command string.
        Deconstructs compound commands, validates scripts against package.json,
        and enforces stop-on-failure execution steps.
        """
        cwd_path = Path(workspace_root).resolve()
        plan = CommandPlan(raw_intent=raw_command, target_cwd=str(cwd_path))

        # Split compound commands (handles &&, ;, etc.)
        raw_steps = shell_service.split_compound_command(raw_command)
        if not raw_steps:
            return plan

        active_target_dir = cwd_path
        validated_steps: List[ExecutionStep] = []

        for i, cmd in enumerate(raw_steps):
            step_id = f"step_{i+1}"
            cmd_clean = cmd.strip()

            # Handle directory changes
            if cmd_clean.lower().startswith("cd "):
                sub_dir = cmd_clean[3:].strip().strip('"').strip("'")
                if sub_dir.lower().startswith("/d "):
                    sub_dir = sub_dir[3:].strip().strip('"').strip("'")

                sub_path = Path(sub_dir)
                if sub_path.is_absolute():
                    potential_dir = sub_path.resolve()
                else:
                    root_name = active_target_dir.name.lower().strip("-_ ")
                    sub_clean = sub_dir.lower().strip("-_ /\\")
                    if sub_clean == root_name and not (active_target_dir / sub_dir).exists():
                        # Redundant cd into the directory we are already in: keep active_target_dir
                        potential_dir = active_target_dir
                    elif sub_dir.replace("\\", "/").lower().startswith(root_name + "/"):
                        rel_sub = sub_dir[len(root_name) + 1:]
                        potential_dir = (active_target_dir / rel_sub).resolve()
                    else:
                        potential_dir = (active_target_dir / sub_dir).resolve()

                if potential_dir.exists() and potential_dir.is_dir():
                    active_target_dir = potential_dir
                else:
                    plan.warnings.append(f"Directory '{sub_dir}' does not currently exist in '{active_target_dir}'")

                validated_steps.append(ExecutionStep(
                    id=step_id,
                    command=cmd_clean,
                    cwd=str(active_target_dir),
                    stop_on_failure=True,
                    description=f"Change directory to {sub_dir}",
                ))
                continue

            # Project inspection at active target directory
            inspection = self.inspect_directory(str(active_target_dir))
            plan.inspection = inspection

            # Validation 1: Prevent blind 'npm audit fix --force'
            if "npm audit fix --force" in cmd_clean:
                plan.warnings.append("BLOCKED: 'npm audit fix --force' can cause breaking dependency upgrades.")
                plan.requires_confirmation = True
                # Replace with safe audit check
                cmd_clean = "npm audit"

            # Validation 2: Check npm script existence
            if cmd_clean in ("npm start", "npm run start") and inspection.project_type == "node":
                if "start" not in inspection.scripts and "dev" in inspection.scripts:
                    plan.warnings.append(f"Script 'start' not in package.json. Auto-correcting to '{inspection.package_manager} run dev'.")
                    cmd_clean = f"{inspection.package_manager} run dev"

            if cmd_clean in ("npm run dev", "npm dev") and inspection.project_type == "node":
                if "dev" not in inspection.scripts and "start" in inspection.scripts:
                    plan.warnings.append(f"Script 'dev' not in package.json. Auto-correcting to '{inspection.package_manager} start'.")
                    cmd_clean = f"{inspection.package_manager} start"

            # Validation 3: Avoid installing CRA react-scripts in a Vite project
            if inspection.framework == "vite" and "react-scripts" in cmd_clean:
                plan.warnings.append("Ignored 'react-scripts' installation: project is configured with Vite.")
                continue

            validated_steps.append(ExecutionStep(
                id=step_id,
                command=cmd_clean,
                cwd=str(active_target_dir),
                stop_on_failure=True,
                description=cmd_clean,
            ))

        plan.steps = validated_steps
        return plan


command_planner_service = CommandPlannerService()
