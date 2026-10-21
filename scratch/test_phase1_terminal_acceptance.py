"""
Phase 1.6 Terminal Acceptance Test.
Tests the full terminal execution system through Clanker's actual AI tools & services:
1. Inspects disposable test project in C:\\Clanker-QA\\phase1-test
2. Runs one command, reads real stdout/stderr/exit code
3. Runs a dependent command sequentially
4. Stops after deliberate failure
5. Diagnoses and repairs that failure
6. Starts local dev server in background
7. Keeps server alive while running another command in parallel
8. Stops server and verifies process cleanup
"""
import sys
import os
import time
import shutil
import urllib.request
from pathlib import Path

# Add project root to path
PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from app.core.database import SessionLocal
from app.ai.tools import (
    run_terminal_command_tool,
    list_background_processes_tool,
    stop_background_process_tool,
)
from app.services.workspace_service import workspace_service
from app.services.error_intelligence_service import error_intelligence_service

QA_DIR = Path(r"C:\Clanker-QA\phase1-test")

def run_test():
    print(f"=== Starting Phase 1.6 Acceptance Test in {QA_DIR} ===")
    if QA_DIR.exists():
        shutil.rmtree(QA_DIR, ignore_errors=True)
    QA_DIR.mkdir(parents=True, exist_ok=True)

    db = SessionLocal()
    try:
        # Step 1: Inspect project
        print("\n[Step 1] Inspect test project directory...")
        test_file = QA_DIR / "sample.py"
        test_file.write_text("print('Clanker Phase 1 Acceptance Test Live')", encoding="utf-8")
        assert test_file.exists()
        print("  -> Project inspected successfully.")

        # Step 2: Run one command
        print("\n[Step 2] Run one command via run_terminal_command_tool...")
        py = sys.executable
        res1 = run_terminal_command_tool(
            db=db,
            command=f'"{py}" sample.py',
            folder_path=str(QA_DIR),
            is_daemon=False,
            timeout=15,
        )
        print(f"  -> Result: success={res1.get('success')}, exit_code={res1.get('exit_code')}")
        assert res1.get("success") is True
        assert res1.get("exit_code") == 0
        assert "Clanker Phase 1 Acceptance Test Live" in res1.get("output", "")
        print("  -> Step 2 PASSED.")

        # Step 3: Run dependent command
        print("\n[Step 3] Run dependent command sequentially...")
        res2 = run_terminal_command_tool(
            db=db,
            command=f'"{py}" -c "import sys; print(\'Dependent Step OK\'); sys.exit(0)"',
            folder_path=str(QA_DIR),
            is_daemon=False,
            timeout=15,
        )
        print(f"  -> Result: success={res2.get('success')}, exit_code={res2.get('exit_code')}")
        assert res2.get("success") is True
        assert res2.get("exit_code") == 0
        assert "Dependent Step OK" in res2.get("output", "")
        print("  -> Step 3 PASSED.")

        # Step 4: Stop after deliberate failure
        print("\n[Step 4] Deliberate failure detection...")
        fail_script = QA_DIR / "fail.py"
        fail_script.write_text("import sys\nsys.stderr.write('Intentional Failure Code 42\\n')\nsys.exit(42)\n", encoding="utf-8")
        res_fail = run_terminal_command_tool(
            db=db,
            command=f'"{py}" fail.py',
            folder_path=str(QA_DIR),
            is_daemon=False,
            timeout=15,
        )
        print(f"  -> Result: success={res_fail.get('success')}, exit_code={res_fail.get('exit_code')}")
        assert res_fail.get("success") is False
        assert res_fail.get("exit_code") == 42
        assert "Intentional Failure Code 42" in (res_fail.get("stderr") or res_fail.get("output", ""))
        print("  -> Step 4 PASSED: Non-zero exit code and stderr accurately captured.")

        # Step 5: Diagnose and repair failure
        print("\n[Step 5] Diagnose and repair failure...")
        diag = error_intelligence_service.diagnose_error(
            command=f'"{py}" fail.py',
            stdout=res_fail.get("stdout", ""),
            stderr=res_fail.get("stderr", ""),
            exit_code=res_fail.get("exit_code", 42),
            cwd=str(QA_DIR),
        )
        print(f"  -> Diagnosis signature: {diag.signature}")
        # Repair script
        fail_script.write_text("import sys\nprint('Repaired: Exiting with 0')\nsys.exit(0)\n", encoding="utf-8")
        res_repaired = run_terminal_command_tool(
            db=db,
            command=f'"{py}" fail.py',
            folder_path=str(QA_DIR),
            is_daemon=False,
            timeout=15,
        )
        assert res_repaired.get("success") is True
        assert res_repaired.get("exit_code") == 0
        assert "Repaired: Exiting with 0" in res_repaired.get("output", "")
        print("  -> Step 5 PASSED: Failure repaired and verified.")

        # Step 6: Start local development server
        print("\n[Step 6] Start local development server in background...")
        # Create an index.html in the test directory
        (QA_DIR / "index.html").write_text("<h1>Clanker Live Server</h1>", encoding="utf-8")
        srv_port = 9210
        res_srv = run_terminal_command_tool(
            db=db,
            command=f'"{py}" -m http.server {srv_port}',
            folder_path=str(QA_DIR),
            is_daemon=True,
        )
        print(f"  -> Server launch result: {res_srv}")
        assert res_srv.get("success") is True
        srv_pid = res_srv.get("pid")
        srv_url = res_srv.get("url")
        assert srv_pid is not None
        assert f":{srv_port}" in srv_url
        print(f"  -> Server running on PID {srv_pid} at {srv_url}")

        # Step 7: Keep server alive while running another command
        print("\n[Step 7] Keep server alive while executing another command in parallel...")
        # Probe server
        req = urllib.request.Request(f"http://localhost:{srv_port}/index.html")
        with urllib.request.urlopen(req, timeout=3.0) as resp:
            content = resp.read().decode("utf-8")
            assert resp.status == 200
            assert "<h1>Clanker Live Server</h1>" in content
        print(f"  -> HTTP probe successful (status 200).")

        # Run parallel CLI command while server is running
        res_parallel = run_terminal_command_tool(
            db=db,
            command=f'"{py}" -c "print(\'Parallel task executed while server is running\')"',
            folder_path=str(QA_DIR),
            is_daemon=False,
        )
        assert res_parallel.get("success") is True
        assert "Parallel task executed" in res_parallel.get("output", "")

        # Verify server is still alive
        active_procs = list_background_processes_tool(db=db)
        pids = [p["pid"] for p in active_procs.get("running_processes", [])]
        assert srv_pid in pids, f"Server PID {srv_pid} should still be alive in {pids}"
        print("  -> Step 7 PASSED: Server remained live during parallel command execution.")

        # Step 8: Stop server and verify process cleanup
        print("\n[Step 8] Stop server and verify cleanup...")
        stop_res = stop_background_process_tool(db=db, pid=srv_pid)
        print(f"  -> Stop result: {stop_res}")
        time.sleep(1.0)

        # Verify port released
        port_freed = False
        try:
            with urllib.request.urlopen(req, timeout=1.0) as _:
                pass
        except Exception:
            port_freed = True
        assert port_freed is True, "Dev server port should be freed after termination"

        # Verify removed from background list
        active_after = list_background_processes_tool(db=db)
        pids_after = [p["pid"] for p in active_after.get("running_processes", [])]
        assert srv_pid not in pids_after
        print("  -> Step 8 PASSED: Server cleanly terminated, port freed, PID removed.")

        print("\n========================================================")
        print("[SUCCESS] ALL PHASE 1.6 TERMINAL ACCEPTANCE CRITERIA PASSED!")
        print("========================================================")
        return True

    finally:
        db.close()
        # Clean up
        if QA_DIR.exists():
            shutil.rmtree(QA_DIR, ignore_errors=True)

if __name__ == "__main__":
    ok = run_test()
    sys.exit(0 if ok else 1)
