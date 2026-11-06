"""
Regression tests for Phase 3 PowerShell Execution
Testing the exact criteria from Phase 3:
1. Write-Output "Hello from Clanker"
2. A command that returns a non-zero exit code
3. A path containing spaces
4. A command that prints text containing parentheses, colons, quotes, and punctuation
5. A multi-step workflow where the agent inspects the result between commands
6. A long-running development server
7. A cancelled process / timeout
8. A malformed command that must return an error without corrupting the session
"""
import sys
import os
import time
import shutil
import subprocess
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from app.core.database import SessionLocal
from app.services.shell_service import shell_service, ExecutionStep, ShellType
from app.services.workspace_service import workspace_service
from app.ai.tools import run_terminal_command_tool, stop_background_process_tool

TEST_DIR = Path(r"C:\Clanker-QA\phase3-ps-test")

def main():
    if TEST_DIR.exists():
        shutil.rmtree(TEST_DIR, ignore_errors=True)
    TEST_DIR.mkdir(parents=True, exist_ok=True)

    db = SessionLocal()
    ps_shell = shell_service.get_shell(ShellType.POWERSHELL.value)
    print(f"Using shell: {ps_shell.name} ({ps_shell.executable})")

    results = {}

    # Test 1: Write-Output "Hello from Clanker"
    print("\n--- Test 1: Write-Output 'Hello from Clanker' ---")
    step1 = ExecutionStep(
        id="t1",
        command='Write-Output "Hello from Clanker"',
        cwd=str(TEST_DIR),
        timeout=15,
    )
    r1 = shell_service.execute_step(step1, ps_shell, str(TEST_DIR))
    print(f"Exit code: {r1.exit_code}, Output: {r1.output.strip()}")
    assert r1.exit_code == 0, f"Expected 0, got {r1.exit_code}"
    assert "Hello from Clanker" in r1.output
    results["test_1_write_output"] = "PASS"

    # Test 2: Non-zero exit code
    print("\n--- Test 2: Non-zero exit code ---")
    step2 = ExecutionStep(
        id="t2",
        command='powershell -NoProfile -Command "exit 17"',
        cwd=str(TEST_DIR),
        timeout=15,
    )
    r2 = shell_service.execute_step(step2, ps_shell, str(TEST_DIR))
    print(f"Exit code: {r2.exit_code}, Success: {r2.success}")
    assert r2.exit_code == 17, f"Expected 17, got {r2.exit_code}"
    assert r2.success is False
    results["test_2_nonzero_exit"] = "PASS"

    # Test 3: Path containing spaces
    print("\n--- Test 3: Path containing spaces ---")
    spaced_dir = TEST_DIR / "My Spaced Project Dir"
    spaced_dir.mkdir(parents=True, exist_ok=True)
    script_in_space = spaced_dir / "spaced_script.py"
    script_in_space.write_text('print("Running inside spaced directory successfully!")\n', encoding="utf-8")
    
    py = sys.executable
    cmd_spaced = f'& "{py}" "{script_in_space}"'
    step3 = ExecutionStep(
        id="t3",
        command=cmd_spaced,
        cwd=str(spaced_dir),
        timeout=15,
    )
    r3 = shell_service.execute_step(step3, ps_shell, str(spaced_dir))
    print(f"Exit code: {r3.exit_code}, Output: {r3.output.strip()}")
    assert r3.exit_code == 0, f"Expected 0, got {r3.exit_code}"
    assert "Running inside spaced directory successfully!" in r3.output
    results["test_3_spaced_paths"] = "PASS"

    # Test 4: Text containing parentheses, colons, quotes, punctuation
    print("\n--- Test 4: Parentheses, colons, quotes, and punctuation ---")
    complex_text = 'Test [1]: (Parentheses), "Double-Quotes", \'Single-Quotes\', and Special & Chars!'
    cmd_complex = f'Write-Output "{complex_text}"'
    step4 = ExecutionStep(
        id="t4",
        command=cmd_complex,
        cwd=str(TEST_DIR),
        timeout=15,
    )
    r4 = shell_service.execute_step(step4, ps_shell, str(TEST_DIR))
    print(f"Exit code: {r4.exit_code}, Output: {r4.output.strip()}")
    assert r4.exit_code == 0, f"Expected 0, got {r4.exit_code}"
    assert "Parentheses" in r4.output
    results["test_4_complex_punctuation"] = "PASS"

    # Test 5: Multi-step workflow with result inspection
    print("\n--- Test 5: Multi-step workflow ---")
    gen_file = TEST_DIR / "step_data.txt"
    step5a = ExecutionStep(
        id="t5a",
        command=f'Set-Content -Path "{gen_file}" -Value "Phase 3 multi-step verification"',
        cwd=str(TEST_DIR),
        timeout=15,
    )
    r5a = shell_service.execute_step(step5a, ps_shell, str(TEST_DIR))
    assert r5a.exit_code == 0
    assert gen_file.exists()

    step5b = ExecutionStep(
        id="t5b",
        command=f'Get-Content -Path "{gen_file}"',
        cwd=str(TEST_DIR),
        timeout=15,
    )
    r5b = shell_service.execute_step(step5b, ps_shell, str(TEST_DIR))
    print(f"Step 5b output: {r5b.output.strip()}")
    assert r5b.exit_code == 0
    assert "Phase 3 multi-step verification" in r5b.output
    results["test_5_multistep_workflow"] = "PASS"

    # Test 6: Long-running development server
    print("\n--- Test 6: Long-running development server ---")
    srv_res = workspace_service.run_command(
        folder_path=str(TEST_DIR),
        command=f'"{py}" -m http.server 9222',
        is_daemon=True,
    )
    print(f"Server result: status={srv_res.get('status')}, pid={srv_res.get('pid')}, live={srv_res.get('verified_live')}")
    assert srv_res.get("status") == "RUNNING_IN_BACKGROUND"
    srv_pid = srv_res.get("pid")
    assert srv_pid is not None

    # Verify server is still alive
    time.sleep(1)
    procs = workspace_service.list_background_processes()
    srv_found = any(p["pid"] == srv_pid for p in procs)
    assert srv_found, "Server process should be listed in background processes"
    results["test_6_dev_server"] = "PASS"

    # Clean up server
    stop_res = workspace_service.stop_background_process(srv_pid)
    assert stop_res.get("success") is True

    # Test 7: Timeout / cancelled process
    print("\n--- Test 7: Timeout / cancelled process ---")
    step7 = ExecutionStep(
        id="t7",
        command=f'"{py}" -c "import time; time.sleep(10)"',
        cwd=str(TEST_DIR),
        timeout=2,  # Should time out after 2s
    )
    r7 = shell_service.execute_step(step7, ps_shell, str(TEST_DIR))
    print(f"Timeout exit code: {r7.exit_code}, Status: {r7.status}")
    assert r7.exit_code == 124 or "timed out" in r7.output.lower()
    assert r7.success is False
    results["test_7_timeout_cancellation"] = "PASS"

    # Test 8: Malformed command that must return an error without corrupting session
    print("\n--- Test 8: Malformed command ---")
    step8 = ExecutionStep(
        id="t8",
        command='Get-Item -NonExistentParamFooBar123 "invalid"',
        cwd=str(TEST_DIR),
        timeout=15,
    )
    r8 = shell_service.execute_step(step8, ps_shell, str(TEST_DIR))
    print(f"Malformed exit code: {r8.exit_code}, Success: {r8.success}")
    assert r8.exit_code != 0
    assert r8.success is False

    # Verify session is not corrupted: run normal command immediately after
    step8_followup = ExecutionStep(
        id="t8_followup",
        command='Write-Output "Session intact after error"',
        cwd=str(TEST_DIR),
        timeout=15,
    )
    r8_followup = shell_service.execute_step(step8_followup, ps_shell, str(TEST_DIR))
    print(f"Followup exit code: {r8_followup.exit_code}, Output: {r8_followup.output.strip()}")
    assert r8_followup.exit_code == 0
    assert "Session intact after error" in r8_followup.output
    results["test_8_malformed_command_resilience"] = "PASS"

    print("\n==========================================")
    print("PHASE 3 REGRESSION RESULTS:")
    for k, v in results.items():
        print(f"  {k}: {v}")
    print("==========================================")

if __name__ == "__main__":
    main()
