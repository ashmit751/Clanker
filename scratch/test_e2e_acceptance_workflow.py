"""
Clanker Section 16 End-to-End Acceptance Test
Executes a complete, realistic workflow from scratch:
1. Create a clean, disposable website project in a test directory.
2. Inspect the project files.
3. Install dependencies or prepare build artifacts using individual terminal commands.
4. Run the build command and verify output and exit code.
5. Start the local development / preview server using the improved background process runner.
6. Confirm the server is running, the URL is detected, and the server is responding to HTTP requests.
7. Open and test the preview URL (fetch content, verify 200 status and expected HTML content).
8. Make a code edit (e.g., change a heading or style).
9. Intentionally introduce an error, run a check, confirm the error is diagnosed, and fix it.
10. Stop the development server and verify the port is released and no orphaned processes remain.
11. Clean up test files.
"""
import sys
import time
import shutil
import urllib.request
import urllib.error
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from app.services.shell_service import shell_service, ExecutionStep, ExecutionState
from app.services.command_planner_service import command_planner_service
from app.services.workspace_service import workspace_service
from app.services.terminal_service import terminal_service
from app.services.error_intelligence_service import error_intelligence_service

ACCEPTANCE_DIR = PROJECT_ROOT / "scratch" / "acceptance_site_e2e"

def run_acceptance():
    print("======================================================================")
    print("STARTING SECTION 16: CLANKER END-TO-END ACCEPTANCE WORKFLOW")
    print("======================================================================")

    # Clean initial state
    if ACCEPTANCE_DIR.exists():
        shutil.rmtree(ACCEPTANCE_DIR, ignore_errors=True)
    ACCEPTANCE_DIR.mkdir(parents=True, exist_ok=True)

    try:
        # STEP 1: Create a clean, disposable website project
        print("\n[Step 1] Creating clean, disposable website project...")
        index_file = ACCEPTANCE_DIR / "index.html"
        index_file.write_text("""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <title>Clanker Acceptance App</title>
    <style>body { font-family: sans-serif; background: #0f172a; color: #f8fafc; text-align: center; padding-top: 50px; }</style>
</head>
<body>
    <h1 id="title">Welcome to Clanker Overhaul</h1>
    <p id="desc">Terminal reliability verified.</p>
</body>
</html>
""", encoding="utf-8")

        build_tool = ACCEPTANCE_DIR / "build.py"
        build_tool.write_text("""import sys
print("ASSET_BUNDLER: Minifying HTML and CSS assets...")
print("ASSET_BUNDLER: Build completed successfully. Exit 0.")
sys.exit(0)
""", encoding="utf-8")

        print(f"  -> Created project files in: {ACCEPTANCE_DIR}")

        # STEP 2: Inspect the project files
        print("\n[Step 2] Inspecting project files via Command Planner...")
        inspection = command_planner_service.inspect_directory(str(ACCEPTANCE_DIR))
        print(f"  -> Detected project type: {inspection.project_type}, entry point: {inspection.entry_point}")
        assert (ACCEPTANCE_DIR / "index.html").exists()
        assert (ACCEPTANCE_DIR / "build.py").exists()
        assert inspection.project_type in ("python", "static")
        print("  -> Step 2 PASSED: Directory inspected and project assets verified.")

        # STEP 3 & 4: Install/prepare and run build command
        print("\n[Step 3 & 4] Running build command sequentially line-by-line...")
        py = sys.executable
        plan = [
            ExecutionStep(id="build_step", command=f'"{py}" "{build_tool}"', stop_on_failure=True)
        ]
        result = shell_service.execute_plan(plan, default_cwd=str(ACCEPTANCE_DIR))
        assert result.success is True, f"Build step failed: {result.failed_step}"
        assert result.state == ExecutionState.SUCCEEDED
        assert "ASSET_BUNDLER: Build completed successfully" in result.completed_steps[0].output
        assert result.completed_steps[0].exit_code == 0
        print(f"  -> Step 3 & 4 PASSED: Exit code 0, build confirmed.")

        # STEP 5: Start local preview server in background
        print("\n[Step 5] Starting local development server in background...")
        port = 9205
        srv_cmd = f'"{py}" -m http.server {port}'
        launch_res = workspace_service.run_command(str(ACCEPTANCE_DIR), command=srv_cmd, is_daemon=True)
        assert launch_res.get("success") is True, f"Server launch failed: {launch_res}"
        server_pid = launch_res.get("pid")
        detected_url = launch_res.get("url")
        verified_live = launch_res.get("verified_live")
        print(f"  -> Dev Server PID: {server_pid}, URL: {detected_url}, Verified Live: {verified_live}")
        assert server_pid is not None
        assert f":{port}" in str(detected_url)
        assert verified_live is True, "Background server should be verified live via active HTTP probe"
        print("  -> Step 5 PASSED: Server launched and registered.")

        # STEP 6 & 7: Test preview URL
        print("\n[Step 6 & 7] Confirming server response and testing preview URL...")
        test_url = f"http://localhost:{port}/index.html"
        req = urllib.request.Request(test_url, headers={"User-Agent": "ClankerAcceptanceProbe/1.0"})
        with urllib.request.urlopen(req, timeout=3.0) as resp:
            status_code = resp.status
            html_data = resp.read().decode("utf-8")
            assert status_code == 200
            assert "Welcome to Clanker Overhaul" in html_data
            assert "Terminal reliability verified" in html_data
        print(f"  -> Step 6 & 7 PASSED: HTTP {status_code} received with exact expected HTML body content.")

        # STEP 8: Make a code edit
        print("\n[Step 8] Making code edit (updating heading and style)...")
        updated_content = index_file.read_text(encoding="utf-8").replace(
            "Welcome to Clanker Overhaul",
            "Clanker Overhaul: Live Edit Applied"
        )
        index_file.write_text(updated_content, encoding="utf-8")
        
        # Verify preview updates immediately
        with urllib.request.urlopen(req, timeout=3.0) as resp2:
            html_data2 = resp2.read().decode("utf-8")
            assert "Clanker Overhaul: Live Edit Applied" in html_data2
        print("  -> Step 8 PASSED: Live code modification reflected in running dev server.")

        # STEP 9: Intentionally introduce error, diagnose it, and fix it
        print("\n[Step 9] Introducing error, diagnosing error, and validating fix...")
        check_script = ACCEPTANCE_DIR / "check_syntax.py"
        # Controlled Python syntax error (missing colon)
        check_script.write_text("def validate_state()\n    return True\n", encoding="utf-8")

        err_step = ExecutionStep(id="check_err", command=f'"{py}" -m py_compile "{check_script}"')
        err_res = shell_service.execute_step(err_step, shell_service.get_shell(), str(ACCEPTANCE_DIR))
        assert err_res.success is False
        assert err_res.exit_code != 0
        diag = error_intelligence_service.diagnose_error(
            command=err_step.command,
            stdout=err_res.stdout,
            stderr=err_res.stderr,
            exit_code=err_res.exit_code,
            cwd=str(ACCEPTANCE_DIR)
        )
        print(f"  -> Diagnosis signature: {diag.signature}")
        print(f"  -> Likely cause: {diag.likely_cause}")
        print(f"  -> Suggested fix: {diag.suggested_fix_cmd}")
        assert diag.signature == "PYTHON_SYNTAX_ERROR"
        assert "Python code defect" in diag.likely_cause

        # Apply fix
        check_script.write_text("def validate_state():\n    return True\n", encoding="utf-8")
        fix_step = ExecutionStep(id="check_fix", command=f'"{py}" -m py_compile "{check_script}"')
        fix_res = shell_service.execute_step(fix_step, shell_service.get_shell(), str(ACCEPTANCE_DIR))
        assert fix_res.success is True
        assert fix_res.exit_code == 0
        print("  -> Step 9 PASSED: Error diagnosed, recovery suggested, and repair confirmed.")

        # STEP 10: Stop the development server and verify clean cleanup
        print("\n[Step 10] Stopping development server and verifying port release...")
        stop_res = workspace_service.stop_background_process(server_pid)
        print(f"  -> Stop result: {stop_res}")
        time.sleep(1.0)

        # Confirm port is released (connection refused)
        port_released = False
        try:
            with urllib.request.urlopen(req, timeout=1.0) as _:
                pass
        except urllib.error.URLError:
            port_released = True
        except Exception:
            port_released = True

        assert port_released is True, "Port must be freed after server shutdown"

        # Verify active background process list does not contain server_pid
        active_procs = workspace_service.list_background_processes()
        assert server_pid not in [p["pid"] for p in active_procs]
        print("  -> Step 10 PASSED: Dev server terminated cleanly, port 9205 released.")

        # STEP 11: Clean up test files
        print("\n[Step 11] Cleaning up disposable project directory...")
        shutil.rmtree(ACCEPTANCE_DIR, ignore_errors=True)
        assert not ACCEPTANCE_DIR.exists()
        print("  -> Step 11 PASSED: Workspace sandbox cleanly deleted.")

        print("\n======================================================================")
        print("[SUCCESS] ALL 11 STEPS OF SECTION 16 ACCEPTANCE TEST PASSED PERFECTLY!")
        print("======================================================================")
        return True

    except Exception as e:
        print(f"\n[FAILURE] Acceptance test failed: {e}")
        import traceback
        traceback.print_exc()
        if ACCEPTANCE_DIR.exists():
            shutil.rmtree(ACCEPTANCE_DIR, ignore_errors=True)
        return False

if __name__ == "__main__":
    success = run_acceptance()
    sys.exit(0 if success else 1)
