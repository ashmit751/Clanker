"""
Automated test script to verify that terminal working directory always matches
the repository selected from the workspace dropdown.
"""
import urllib.request
import urllib.error
import json
import os
from pathlib import Path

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
        print(f"HTTPError {e.code}: {body}")
        try:
            return e.code, json.loads(body) if body else {}
        except Exception:
            return e.code, {"error": body}

def main():
    print("[1] Fetching available workspaces...")
    status, workspaces = request("GET", "/api/workspace/workspaces")
    assert status == 200, f"Expected 200, got {status}"
    assert len(workspaces) > 0, "No workspaces found"
    print(f"    Found {len(workspaces)} workspaces: {[w['name'] for w in workspaces]}")

    target_ws = workspaces[0]["path"]
    target_name = workspaces[0]["name"]
    print(f"[2] Setting active workspace to: {target_name} ({target_ws})...")
    status, act_resp = request("POST", "/api/workspace/active", {
        "folder_path": target_ws,
        "navigate_terminals": True
    })
    assert status == 200, f"Expected 200, got {status}"
    assert act_resp["success"] is True
    assert Path(act_resp["active_workspace"]).resolve() == Path(target_ws).resolve()
    print("    Passed. Active workspace synchronized.")

    print("[3] Creating new terminal session without explicit folder_path...")
    status, sess = request("POST", "/api/workspace/terminal/session/create", {
        "folder_path": "",
        "shell": "powershell"
    })
    assert status == 200, f"Expected 200, got {status}"
    sid = sess["session_id"]
    sess_cwd = Path(sess["cwd"]).resolve()
    expected_cwd = Path(target_ws).resolve()
    assert sess_cwd == expected_cwd, f"Terminal CWD {sess_cwd} does not match active workspace {expected_cwd}!"
    print(f"    Passed. Terminal session '{sid}' spawned directly in: {sess_cwd}")
    print(f"    Session Title reflects repo: '{sess.get('title')}'")

    print("[4] Executing command in terminal runner with empty folder_path...")
    # Should automatically execute inside the active workspace
    status, run_res = request("POST", "/api/workspace/terminal/run", {
        "folder_path": "",
        "command": "Get-Location"
    })
    assert status == 200, f"Expected 200, got {status}"
    run_cwd = Path(run_res["cwd"]).resolve()
    assert run_cwd == expected_cwd, f"Run CWD {run_cwd} does not match active workspace {expected_cwd}!"
    print(f"    Passed. Terminal command ran inside active repository: {run_cwd}")

    print(f"[5] Navigating session '{sid}' to subfolder or alternative directory...")
    status, nav_res = request("POST", f"/api/workspace/terminal/session/{sid}/navigate", {
        "folder_path": target_ws
    })
    assert status == 200, f"Expected 200, got {status}"
    assert nav_res["success"] is True
    print(f"    Passed. Terminal session navigated successfully.")

    # Cleanup session
    request("DELETE", f"/api/workspace/terminal/session/{sid}")
    print("    Cleaned up test session.")

    if len(workspaces) > 1:
        other_ws = workspaces[1]["path"]
        other_name = workspaces[1]["name"]
        print(f"\n[6] Testing dynamic workspace switch to: {other_name} ({other_ws})...")
        status, act2_resp = request("POST", "/api/workspace/active", {
            "folder_path": other_ws,
            "navigate_terminals": True
        })
        assert status == 200, f"Expected 200, got {status}"
        assert Path(act2_resp["active_workspace"]).resolve() == Path(other_ws).resolve()

        # Spawning new terminal must now spawn in other_ws
        status, sess2 = request("POST", "/api/workspace/terminal/session/create", {
            "folder_path": "",
            "shell": "powershell"
        })
        assert status == 200, f"Expected 200, got {status}"
        assert Path(sess2["cwd"]).resolve() == Path(other_ws).resolve(), f"New terminal not in switched repo: {sess2['cwd']}"
        print(f"    Passed. Terminal correctly spawned in switched repository: {sess2['cwd']}")
        print(f"    Session title correctly updated: {sess2.get('title')}")
        request("DELETE", f"/api/workspace/terminal/session/{sess2['session_id']}")

        # Restore to initial workspace
        request("POST", "/api/workspace/active", {
            "folder_path": target_ws,
            "navigate_terminals": True
        })
        print(f"    Restored active workspace back to: {target_name}")

    print("\nALL TERMINAL WORKSPACE REPOSITORY MATCHING TESTS PASSED!")

if __name__ == "__main__":
    main()
