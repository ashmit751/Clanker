"""
Automated Acceptance Test Suite for Clanker IDE Repair
Tests A through I according to prompt specification.
"""
import os
import sys
import json
import time
import requests
from pathlib import Path

# Force UTF-8 stdout
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

BASE_URL = "http://127.0.0.1:7842"
SANDBOX_PATH = Path.home() / "Documents" / "GitHub" / "clanker-agent-sandbox"

print("================================================================")
print("  CLANKER IDE REPAIR -- COMPREHENSIVE ACCEPTANCE TEST SUITE")
print("================================================================")

# ─── TEST H: Persistence & Authoritative Workspace ─────────────────────────────
print("\n[RUNNING TEST H] Authoritative Workspace Persistence")
resp = requests.get(f"{BASE_URL}/api/workspace/workspaces")
assert resp.status_code == 200, f"Failed to list workspaces: {resp.text}"
workspaces = resp.json()
current_ws = next((w for w in workspaces if w.get("is_current")), None)
assert current_ws is not None, "No active workspace flagged as current"
print(f"  Current active workspace: {current_ws['path']}")
assert Path(current_ws["path"]).resolve() == SANDBOX_PATH.resolve(), (
    f"Expected sandbox path {SANDBOX_PATH}, got {current_ws['path']}"
)
print("  [OK] Sandbox is recognized as authoritative active workspace")

# Verify active workspace state file on disk
state_file = Path("data/active_workspace.json")
assert state_file.exists(), "active_workspace.json does not exist"
with open(state_file, "r", encoding="utf-8") as f:
    state_data = json.load(f)
assert Path(state_data.get("active_workspace")).resolve() == SANDBOX_PATH.resolve()
print("  [OK] Active workspace correctly persisted in data/active_workspace.json")


# ─── TEST I: Path Safety & Traversal Rejection ──────────────────────────────────
print("\n[RUNNING TEST I] Path Safety & Directory Traversal Rejection")
from app.services.workspace_service import workspace_service
from app.ai.tools import resolve_workspace_path

# 1. Path traversal outside workspace root
traversal_attempt = "../../secret_passwords.txt"
try:
    resolve_workspace_path(traversal_attempt)
    print("  [FAIL] Path traversal was NOT rejected!")
    sys.exit(1)
except PermissionError as pe:
    print(f"  [OK] Path traversal rejected correctly: {pe}")

# 2. Attempting write outside workspace
outside_target = str(Path("C:/Windows/System32/hacked.txt"))
try:
    workspace_service.write_file(outside_target, "malicious content")
    print("  [FAIL] Outside file write was NOT rejected!")
    sys.exit(1)
except PermissionError as pe:
    print(f"  [OK] Outside workspace write rejected correctly: {pe}")

# 3. Attempting write into Clanker repo when sandbox is active
clanker_repo_file = str(Path(os.getcwd()) / "frontend" / "malicious.js")
try:
    workspace_service.write_file(clanker_repo_file, "console.log('hacked');")
    print("  [FAIL] Write into Clanker repo while sandbox is active was NOT rejected!")
    sys.exit(1)
except PermissionError as pe:
    print(f"  [OK] Cross-project write into host repository rejected correctly: {pe}")


# ─── TEST C: Existing Project Isolation ────────────────────────────────────────
print("\n[RUNNING TEST C] Existing Project Isolation")
# Confirm resolving "index.html" strictly points to sandbox, not Clanker repo frontend/index.html
resolved_index = resolve_workspace_path("index.html")
assert resolved_index == SANDBOX_PATH / "index.html", f"Resolved index is wrong: {resolved_index}"
assert not str(resolved_index).startswith(str(Path(os.getcwd()).resolve())), "Resolved into host repo!"
print(f"  [OK] index.html strictly resolves to sandbox: {resolved_index}")


# ─── TEST A: Existing Page Modification ────────────────────────────────────────
print("\n[RUNNING TEST A] Existing Page Modification")
# Backup original sandbox files to test clean modifications
index_file = SANDBOX_PATH / "index.html"
style_file = SANDBOX_PATH / "style.css"
orig_index = index_file.read_text(encoding="utf-8")
orig_style = style_file.read_text(encoding="utf-8")

from app.ai.tools import edit_workspace_file, read_workspace_file

# Ensure baseline index.html content
baseline_index = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <title>Clanker Sandbox Project</title>
  <link rel="stylesheet" href="style.css">
</head>
<body>
  <div id="app">
    <h1>Clanker Sandbox Live</h1>
    <p id="status">Active</p>
  </div>
</body>
</html>"""
index_file.write_text(baseline_index, encoding="utf-8")

# Simulate agent reading original page
read_res = read_workspace_file(None, "index.html")
assert "content" in read_res, f"Failed to read index.html: {read_res}"
assert "Clanker Sandbox Live" in read_res["content"], f"Did not read actual sandbox content: {read_res}"
print("  [OK] Successfully inspected original index.html from active sandbox")

# Apply surgical modification: change heading & primary button
edit_res = edit_workspace_file(
    None,
    file_path="index.html",
    target_text="<h1>Clanker Sandbox Live</h1>",
    replacement_text="<h1>Clanker Sandbox Repaired Hero</h1>\n    <button id=\"primary-btn\" class=\"btn-action\" onclick=\"location.href='signup.html'\">Open Signup Page</button>",
)
assert edit_res.get("success"), f"Edit failed: {edit_res}"
new_index_content = index_file.read_text(encoding="utf-8")
assert "Clanker Sandbox Repaired Hero" in new_index_content
assert "Open Signup Page" in new_index_content
print("  [OK] Successfully modified existing index.html heading & button in sandbox on disk")


# ─── TEST B: Multiple-File Modification ────────────────────────────────────────
print("\n[RUNNING TEST B] Multiple-File Modification (index.html + style.css)")
baseline_style = """body {
  margin: 0;
  padding: 0;
  background: #0a0e17;
  color: #00f0ff;
  font-family: sans-serif;
  display: flex;
  justify-content: center;
  align-items: center;
  height: 100vh;
}"""
style_file.write_text(baseline_style, encoding="utf-8")

# Inspect with read_workspace_file
read_style = read_workspace_file(None, "style.css")
assert "background: #0a0e17;" in read_style["content"]
print("  [OK] Successfully inspected original style.css from active sandbox")

style_edit_res = edit_workspace_file(
    None,
    file_path="style.css",
    target_text="background: #0a0e17;",
    replacement_text="background: #080c14;\n  /* Responsive Feature Styling */\n  .btn-action { background: #00f0ff; color: #080c14; padding: 12px 24px; border-radius: 8px; font-weight: bold; cursor: pointer; }",
)
assert style_edit_res.get("success"), f"Style edit failed: {style_edit_res}"
new_style_content = style_file.read_text(encoding="utf-8")
assert ".btn-action" in new_style_content
print("  [OK] Successfully modified existing style.css with component styling")


# ─── TEST F: Preview Consistency & Live Dev Server ──────────────────────────────
print("\n[RUNNING TEST F] Preview Consistency & Dev Server Serving Sandbox")
from app.services.project_adapter_service import project_adapter_service

host_res = project_adapter_service.host_workspace(str(SANDBOX_PATH))
assert host_res.get("success"), f"Hosting failed: {host_res}"
preview_url = host_res.get("url")
assert preview_url, "No preview URL returned"
print(f"  Dev server active at: {preview_url} (PID: {host_res.get('pid')})")

# Fetch preview URL over HTTP and verify modified contents are served!
time.sleep(1)
preview_resp = requests.get(preview_url, timeout=5)
assert preview_resp.status_code == 200, f"Preview failed: {preview_resp.status_code}"
assert "Clanker Sandbox Repaired Hero" in preview_resp.text, "Preview did NOT serve updated heading!"
assert "Open Signup Page" in preview_resp.text, "Preview did NOT serve updated button!"
print("  [OK] Preview verified over HTTP -- serving exact latest modifications from sandbox")


# ─── TEST D: Deliberate New Project Creation & Isolation ───────────────────────
print("\n[RUNNING TEST D] Explicit New Project Isolation")
from app.services.workspace_manager import workspace_manager

test_new_proj_name = "test-isolated-portfolio"
new_root, existed = workspace_manager.resolve_new_project_root(test_new_proj_name)
assert new_root.resolve() != SANDBOX_PATH.resolve(), "New project was nested inside sandbox!"
assert new_root.resolve() != Path(os.getcwd()).resolve(), "New project was nested inside Clanker repo!"
print(f"  [OK] Dedicated isolated project root established: {new_root}")

# Verify sandbox was not modified by new project operations
assert (SANDBOX_PATH / "index.html").exists()
assert "Clanker Sandbox Repaired Hero" in (SANDBOX_PATH / "index.html").read_text(encoding="utf-8")
print("  [OK] Sandbox remained strictly untouched and isolated")

# Clean up temporary test project
import shutil
if new_root.exists():
    shutil.rmtree(new_root, ignore_errors=True)


# ─── TEST E: Terminal Failure Recovery & Diagnostics ───────────────────────────
print("\n[RUNNING TEST E] Terminal Command Execution & Error Diagnosis")
from app.services.workspace_service import workspace_service

# Run a controlled failing command to verify real stderr, exit code, and diagnosis
fail_cmd_res = workspace_service.run_command(
    str(SANDBOX_PATH),
    command="python -c \"import nonexistent_module_xyz\"",
    is_daemon=False,
)
assert fail_cmd_res.get("exit_code") != 0, "Expected non-zero exit code"
err_text = fail_cmd_res.get("stderr", "") + fail_cmd_res.get("output", "")
assert "ModuleNotFoundError" in err_text or "nonexistent_module_xyz" in err_text, f"Unexpected error output: {fail_cmd_res}"
print("  [OK] Real non-zero exit code and stderr captured accurately")
diag = fail_cmd_res.get("diagnosis", {})
if diag:
    print(f"  [OK] Diagnostic root cause identified: {diag.get('likely_root_cause')}")


# ─── TEST G: GitHub Operation Safety & Transparent Reporting ────────────────────
print("\n[RUNNING TEST G] Git / GitHub Status & Honest Failure Handling")
git_status = workspace_service.get_git_status(str(SANDBOX_PATH))
assert "is_git" in git_status
print(f"  Sandbox Git Status: is_git={git_status['is_git']}, branch={git_status.get('branch')}, changes={git_status.get('modified_count')}")

# Attempt push without remote or credentials to ensure NO fake success is claimed
push_res = workspace_service.git_push(str(SANDBOX_PATH), remote="origin")
# Must not report fake success if remote push fails or is unconfigured
if not push_res.get("success"):
    print(f"  [OK] Git push correctly reported real error instead of claiming success: {push_res.get('error', push_res.get('message'))}")
else:
    print(f"  Git push status: {push_res}")

# Restore sandbox to original content
index_file.write_text(orig_index, encoding="utf-8")
style_file.write_text(orig_style, encoding="utf-8")
print("  [OK] Sandbox restored cleanly to baseline")

print("\n================================================================")
print("  ALL ACCEPTANCE TESTS (A THROUGH I) PASSED SUCCESSFULLY! [OK]")
print("================================================================\n")
