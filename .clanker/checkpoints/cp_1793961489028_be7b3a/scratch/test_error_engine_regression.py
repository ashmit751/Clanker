"""
End-to-end regression test suite for Clanker Error Intelligence & Self-Recovery Engine.
Uses standard urllib for zero-dependency portability.
"""
import urllib.request
import urllib.error
import json
import sys

BASE_URL = "http://127.0.0.1:7842"

def request(method: str, path: str, payload=None):
    url = f"{BASE_URL}{path}"
    data = None
    headers = {"Content-Type": "application/json"} if payload is not None else {}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            body = resp.read().decode("utf-8")
            return resp.status, json.loads(body) if body else {}
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8")
        return e.code, json.loads(body) if body else {}

def test_diagnostics_health():
    print("[1] Testing GET /api/workspace/diagnostics...")
    status, data = request("GET", "/api/workspace/diagnostics")
    assert status == 200, f"Expected 200, got {status}"
    assert "ollama" in data, "Missing ollama in diagnostics"
    assert "git" in data, "Missing git in diagnostics"
    assert "workspace" in data, "Missing workspace in diagnostics"
    print(f"    Passed. Ollama: {data['ollama']['status']}, Git: {data['git']['installed']}")

def test_diagnostics_kb():
    print("[2] Testing GET /api/workspace/diagnostics/kb...")
    status, kb = request("GET", "/api/workspace/diagnostics/kb")
    assert status == 200, f"Expected 200, got {status}"
    assert "patterns" in kb, "Missing patterns in KB"
    patterns = kb["patterns"]
    assert len(patterns) >= 3, f"Expected >= 3 patterns, got {len(patterns)}"
    sigs = [p["signature"] for p in patterns]
    assert "POWERSHELL_51_AMPERSAND_SEPARATOR" in sigs, "Missing PowerShell && separator pattern"
    assert "NPM_AUDIT_FIX_FORCE_DESTRUCTIVE" in sigs, "Missing npm audit fix force pattern"
    print(f"    Passed. Found {len(patterns)} verified knowledge patterns: {sigs}")

def test_error_diagnosis_api():
    print("[3] Testing POST /api/workspace/diagnostics/diagnose...")
    payload = {
        "command": "cd portfolio && npm install",
        "stdout": "",
        "stderr": "The token '&&' is not a valid statement separator in this version.",
        "exit_code": 1,
        "shell_type": "powershell"
    }
    status, diag = request("POST", "/api/workspace/diagnostics/diagnose", payload)
    assert status == 200, f"Expected 200, got {status}"
    assert diag["signature"] == "POWERSHELL_51_AMPERSAND_SEPARATOR"
    assert diag["confidence"] == 1.0
    assert diag["auto_recovery_permitted"] is True
    print(f"    Passed. Diagnosis signature: {diag['signature']}, confidence: {diag['confidence']}")

def test_command_planning_api():
    print("[4] Testing POST /api/workspace/command/plan...")
    payload = {
        "command": "npm audit fix --force && npm start",
        "shell_type": "powershell"
    }
    status, plan = request("POST", "/api/workspace/command/plan", payload)
    assert status == 200, f"Expected 200, got {status}"
    assert len(plan["steps"]) >= 2, f"Expected >= 2 steps, got {len(plan['steps'])}"
    step_cmds = [s["command"] for s in plan["steps"]]
    assert "npm audit fix --force" not in step_cmds, f"Dangerous command not removed: {step_cmds}"
    assert any("npm audit" in s for s in step_cmds), f"Safe audit not added: {step_cmds}"
    print(f"    Passed. Deconstructed steps: {step_cmds}")

def test_command_run_stop_on_failure():
    print("[5] Testing POST /api/workspace/command/run with stop-on-failure...")
    payload = {
        "command": "cd non_existent_test_directory_xyz && echo step_after_failure",
        "folder_path": ""
    }
    status, data = request("POST", "/api/workspace/terminal/run", payload)
    print("    Debug Test 5 response:", data)
    assert status == 200, f"Expected 200, got {status}"
    assert data["exit_code"] != 0, f"Expected non-zero exit code, got {data['exit_code']}"
    assert "step_after_failure" not in data.get("output", ""), "Subsequent step should NOT have run!"
    assert data.get("aborted_steps") is not None and len(data["aborted_steps"]) > 0, "Aborted steps should be reported"
    print(f"    Passed. Failure arrested early. Aborted steps: {data['aborted_steps']}")

def test_command_run_successful_multi_step():
    print("[6] Testing POST /api/workspace/command/run multi-step success...")
    payload = {
        "command": "echo step_one_ok && echo step_two_ok",
        "folder_path": ""
    }
    status, data = request("POST", "/api/workspace/terminal/run", payload)
    assert status == 200, f"Expected 200, got {status}"
    assert data["exit_code"] == 0, f"Expected 0 exit code, got {data['exit_code']}"
    out = data.get("output", "")
    assert "step_one_ok" in out and "step_two_ok" in out, f"Both steps should have executed: {out}"
    print(f"    Passed. Both steps executed successfully in PowerShell 5.1 without && syntax crash.")

if __name__ == "__main__":
    try:
        test_diagnostics_health()
        test_diagnostics_kb()
        test_error_diagnosis_api()
        test_command_planning_api()
        test_command_run_stop_on_failure()
        test_command_run_successful_multi_step()
        print("\nALL 6 END-TO-END REGRESSION TESTS PASSED PERFECTLY!")
    except Exception as e:
        print(f"\nTEST FAILED: {e}", file=sys.stderr)
        sys.exit(1)
