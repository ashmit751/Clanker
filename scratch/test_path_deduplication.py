"""
Test Path Deduplication and Redundant CD Prevention
Validates:
1. cd <current_folder_name> does not duplicate the final folder twice (e.g. Portfolio-\portfolio or Clanker\Clanker).
2. cd /d "<absolute_path>" parses correctly without syntax errors.
3. resolve_workspace_path handles relative paths starting with the workspace root name.
4. command_planner_service deduplicates redundant cd into active target directory.
"""
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from app.services.shell_service import shell_service, ExecutionStep, ExecutionState
from app.services.command_planner_service import command_planner_service
from app.ai.tools import resolve_workspace_path
from app.services.workspace_service import workspace_service

def test_deduplicate_cd_in_shell_service():
    print("\n--- [TEST 1] Shell Service Redundant CD Handling ---")
    test_dir = PROJECT_ROOT / "scratch" / "test_dedup_repo"
    test_dir.mkdir(parents=True, exist_ok=True)
    
    # Attempting to cd into 'test_dedup_repo' when already inside 'test_dedup_repo'
    step = ExecutionStep(id="cd_same", command="cd test_dedup_repo")
    res = shell_service.execute_step(step, shell_service.get_shell(), str(test_dir))
    assert res.success is True, f"Failed: {res.output}"
    assert "test_dedup_repo" in res.output
    # Must NOT have created or navigated to test_dedup_repo/test_dedup_repo!
    assert not (test_dir / "test_dedup_repo").exists()
    print("  -> TEST 1 PASSED: Redundant cd did not rewrite final folder twice!")

def test_cd_with_slash_d():
    print("\n--- [TEST 2] CD with /d Flag Handling ---")
    test_dir = PROJECT_ROOT / "scratch" / "test_dedup_repo"
    step = ExecutionStep(id="cd_slash_d", command=f'cd /d "{test_dir}"')
    res = shell_service.execute_step(step, shell_service.get_shell(), str(PROJECT_ROOT))
    assert res.success is True, f"Failed: {res.output}"
    print("  -> TEST 2 PASSED: cd /d parsed and executed cleanly!")

def test_command_planner_dedup():
    print("\n--- [TEST 3] Command Planner Redundant CD Deconstruction ---")
    plan = command_planner_service.plan_command(
        raw_command="cd test_dedup_repo && npm start",
        workspace_root=str(PROJECT_ROOT / "scratch" / "test_dedup_repo")
    )
    assert len(plan.steps) >= 1
    # First step should have target_cwd as test_dedup_repo, NOT test_dedup_repo/test_dedup_repo!
    cd_step = plan.steps[0]
    assert not cd_step.cwd.endswith("test_dedup_repo\\test_dedup_repo")
    assert not cd_step.cwd.endswith("test_dedup_repo/test_dedup_repo")
    print(f"  -> Planned step cwd: {cd_step.cwd}")
    print("  -> TEST 3 PASSED: Command planner avoided duplicate folder appending!")

def test_tool_path_deduplication():
    print("\n--- [TEST 4] Tool Path Normalization ---")
    active_root = workspace_service.get_active_workspace()
    root_name = active_root.name
    # Simulate model passing e.g. "Clanker-My-shot-on-Jarvis-/app/core/config.py"
    redundant_path = f"{root_name}/app/core/config.py"
    resolved = resolve_workspace_path(redundant_path)
    print(f"  -> Input: {redundant_path}")
    print(f"  -> Resolved: {resolved}")
    assert resolved == (active_root / "app" / "core" / "config.py").resolve()
    assert resolved.exists()
    print("  -> TEST 4 PASSED: Leading root folder stripped seamlessly from file path!")

if __name__ == "__main__":
    try:
        test_deduplicate_cd_in_shell_service()
        test_cd_with_slash_d()
        test_command_planner_dedup()
        test_tool_path_deduplication()
        print("\n=======================================================")
        print("[SUCCESS] ALL PATH DEDUPLICATION TESTS PASSED PERFECTLY!")
        print("=======================================================")
    finally:
        import shutil
        test_dir = PROJECT_ROOT / "scratch" / "test_dedup_repo"
        if test_dir.exists():
            shutil.rmtree(test_dir, ignore_errors=True)
