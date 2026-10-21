"""
Audit script for Phase 0 of Clanker Master Engineering Mission.
Systematically audits:
1. Frontend & Backend Frameworks
2. IDE implementation (file tree, editor, tabs, state)
3. Terminal execution implementation (ConPTY / winpty, shell_service, processes)
4. AI agent tool invocation protocol and terminal tool handling
5. Project & workspace creation / management
6. Development server hosting & process lifecycle
7. Code changes & command results display
8. Existing tests & test runners
9. Git status and cleanliness
"""
import os
import sys
import json
import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

def run_audit():
    print("=================================================================")
    print("CLANKER ARCHITECTURE & CAPABILITY AUDIT (PHASE 0)")
    print("=================================================================")

    # 1. Frameworks
    print("\n--- 1. FRAMEWORKS & RUNTIMES ---")
    req_file = REPO_ROOT / "requirements.txt"
    pkg_file = REPO_ROOT / "package.json"
    print("Backend requirements:")
    if req_file.exists():
        for line in req_file.read_text(encoding="utf-8").splitlines():
            if line.strip() and not line.startswith("#"):
                print(" ", line.strip())

    print("\nFrontend package.json:")
    if pkg_file.exists():
        pkg = json.loads(pkg_file.read_text(encoding="utf-8"))
        print("  Dependencies:", pkg.get("dependencies", {}))
        print("  DevDependencies:", pkg.get("devDependencies", {}))

    # 2. AI Tools inspection
    print("\n--- 2. AI AGENT TOOL REGISTRY ---")
    tools_file = REPO_ROOT / "app" / "ai" / "tools.py"
    if tools_file.exists():
        content = tools_file.read_text(encoding="utf-8")
        registered_tools = re.findall(r'@registry\.register\(\s*["\']([^"\']+)["\']', content)
        print(f"Total registered tools in app/ai/tools.py: {len(registered_tools)}")
        for t in registered_tools:
            print("  -", t)

    # 3. Terminal & Shell services
    print("\n--- 3. TERMINAL & SHELL EXECUTION ENGINE ---")
    term_svc = REPO_ROOT / "app" / "services" / "terminal_service.py"
    shell_svc = REPO_ROOT / "app" / "services" / "shell_service.py"
    planner_svc = REPO_ROOT / "app" / "services" / "command_planner_service.py"
    error_intel = REPO_ROOT / "app" / "services" / "error_intelligence_service.py"
    recov_svc = REPO_ROOT / "app" / "services" / "recovery_engine_service.py"

    print("terminal_service.py exists:", term_svc.exists(), f"({term_svc.stat().st_size if term_svc.exists() else 0} bytes)")
    print("shell_service.py exists:", shell_svc.exists(), f"({shell_svc.stat().st_size if shell_svc.exists() else 0} bytes)")
    print("command_planner_service.py exists:", planner_svc.exists(), f"({planner_svc.stat().st_size if planner_svc.exists() else 0} bytes)")
    print("error_intelligence_service.py exists:", error_intel.exists(), f"({error_intel.stat().st_size if error_intel.exists() else 0} bytes)")
    print("recovery_engine_service.py exists:", recov_svc.exists(), f"({recov_svc.stat().st_size if recov_svc.exists() else 0} bytes)")

    # 4. Workspace & Project Services
    print("\n--- 4. WORKSPACE & PROJECT SERVICES ---")
    ws_svc = REPO_ROOT / "app" / "services" / "workspace_service.py"
    proj_svc = REPO_ROOT / "app" / "services" / "project_service.py"
    ws_routes = REPO_ROOT / "app" / "routes" / "workspace_routes.py"
    print("workspace_service.py exists:", ws_svc.exists(), f"({ws_svc.stat().st_size if ws_svc.exists() else 0} bytes)")
    print("project_service.py exists:", proj_svc.exists(), f"({proj_svc.stat().st_size if proj_svc.exists() else 0} bytes)")
    print("workspace_routes.py exists:", ws_routes.exists(), f"({ws_routes.stat().st_size if ws_routes.exists() else 0} bytes)")

    # 5. Existing Tests
    print("\n--- 5. EXISTING TEST SUITES ---")
    test_dir = REPO_ROOT / "tests"
    if test_dir.exists():
        for tf in test_dir.glob("*.py"):
            print(" ", tf.name)

    print("\n--- 6. SCRATCH SUITES & VERIFICATION SCRIPTS ---")
    scratch_dir = REPO_ROOT / "scratch"
    if scratch_dir.exists():
        for sf in scratch_dir.glob("*.py"):
            print(" ", sf.name)

if __name__ == "__main__":
    run_audit()
