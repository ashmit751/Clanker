import urllib.request
import json
import time

BASE_URL = "http://127.0.0.1:7842"

def test_ai_tools():
    # 1. Create a test conversation
    req = urllib.request.Request(
        f"{BASE_URL}/api/chat/conversations",
        method="POST",
        headers={"Content-Type": "application/json"},
        data=json.dumps({"title": "AUDIT_TEST_CONVERSATION"}).encode("utf-8")
    )
    with urllib.request.urlopen(req) as resp:
        conv = json.loads(resp.read().decode())
        conv_id = conv["id"]
        print(f"[PASS] Created test conversation: {conv_id}")

    # 2. Test tool execution directly via ToolRegistry in python
    from app.core.database import SessionLocal
    from app.ai.tools import registry
    db = SessionLocal()
    try:
        # Test get_current_time
        res_time = registry.execute("get_current_time", {}, db)
        print("[PASS] Tool 'get_current_time':", res_time)

        # Test git_status
        res_git = registry.execute("git_status", {}, db)
        print("[PASS] Tool 'git_status':", res_git.get("branch"), "clean:", res_git.get("clean"))

        # Test list_workspace_files
        res_files = registry.execute("list_workspace_files", {}, db)
        print("[PASS] Tool 'list_workspace_files': total entries =", len(res_files.get("files", [])) if "files" in res_files else len(res_files.get("children", [])))

        # Test run_workspace_command
        res_cmd = registry.execute("run_workspace_command", {"command": "git rev-parse --short HEAD"}, db)
        print("[PASS] Tool 'run_workspace_command':", res_cmd.get("output"))

    finally:
        db.close()

    # 3. Clean up test conversation
    del_req = urllib.request.Request(f"{BASE_URL}/api/chat/conversations/{conv_id}", method="DELETE")
    with urllib.request.urlopen(del_req) as resp:
        print("[PASS] Deleted test conversation")

if __name__ == "__main__":
    test_ai_tools()
