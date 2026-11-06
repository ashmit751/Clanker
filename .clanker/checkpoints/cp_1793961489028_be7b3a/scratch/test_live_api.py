import urllib.request
import json
import sys

BASE_URL = "http://127.0.0.1:7842"

def test_endpoint(name, path, method="GET", data=None):
    url = f"{BASE_URL}{path}"
    try:
        req = urllib.request.Request(url, method=method)
        if data:
            req.add_header("Content-Type", "application/json")
            body = json.dumps(data).encode("utf-8")
        else:
            body = None
        with urllib.request.urlopen(req, data=body, timeout=5) as resp:
            status = resp.status
            content = json.loads(resp.read().decode("utf-8"))
            print(f"[PASS] {name} ({status}): {str(content)[:100]}...")
            return True, content
    except Exception as e:
        print(f"[FAIL] {name}: {e}")
        return False, str(e)

print("--- Testing Clanker Live Server APIs ---")
test_endpoint("Diagnostics", "/api/workspace/diagnostics")
test_endpoint("Ollama Status", "/api/ollama/status")
test_endpoint("Ollama Models", "/api/ollama/models")
test_endpoint("Workspaces List", "/api/workspace/workspaces")

cwd = "c:\\Users\\win10\\Documents\\GitHub\\Clanker-My-shot-on-Jarvis-"
test_endpoint("File Tree", f"/api/workspace/tree?folder_path={urllib.parse.quote(cwd)}")
test_endpoint("Read run.py", f"/api/workspace/file?file_path={urllib.parse.quote(cwd + '\\run.py')}")
test_endpoint("Git Status", f"/api/workspace/git/status?folder_path={urllib.parse.quote(cwd)}")
test_endpoint("Git Diff", f"/api/workspace/git/diff?folder_path={urllib.parse.quote(cwd)}")
test_endpoint("Git Log", f"/api/workspace/git/log?folder_path={urllib.parse.quote(cwd)}")
test_endpoint("Project Info", f"/api/workspace/project-info?folder_path={urllib.parse.quote(cwd)}")
test_endpoint("Terminal Run", "/api/workspace/terminal/run", method="POST", data={"folder_path": cwd, "command": "git branch --show-current"})
