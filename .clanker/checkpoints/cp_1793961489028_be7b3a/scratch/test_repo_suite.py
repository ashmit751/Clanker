import json
import urllib.request
import urllib.parse
import subprocess
from pathlib import Path

REPO_PATH = r"C:\Users\win10\Documents\GitHub\clanker-agent-sandbox"
BASE_URL = "http://localhost:7842"

def post(endpoint, data):
    url = f"{BASE_URL}{endpoint}"
    payload = json.dumps(data).encode("utf-8")
    req = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=10) as resp:
        return json.loads(resp.read().decode("utf-8"))

def get(endpoint, params=None):
    url = f"{BASE_URL}{endpoint}"
    if params:
        url += "?" + urllib.parse.urlencode(params)
    with urllib.request.urlopen(url, timeout=10) as resp:
        return json.loads(resp.read().decode("utf-8"))

def run():
    print("=== STARTING CLANKER REPOSITORY TEST SUITE ===")
    
    # 1. Test Active Workspace
    print("\n--- Test 1: Verify Active Workspace Switch ---")
    active = post("/api/workspace/active", {"folder_path": REPO_PATH, "navigate_terminals": True})
    print("Active Workspace Result:", active)
    assert active.get("success") is True

    # 2. Test File Tree
    print("\n--- Test 2: Verify File Tree ---")
    tree = get("/api/workspace/tree", {"folder_path": REPO_PATH})
    names = [c["name"] for c in tree.get("children", [])]
    print(f"Directory items ({len(names)}):", names)
    assert "README.md" in names

    # 3. Test File Creation (index.html, style.css, test_sample.py)
    print("\n--- Test 3: Create Project Files via Workspace API ---")
    f1 = post("/api/workspace/file", {
        "file_path": str(Path(REPO_PATH) / "index.html"),
        "content": "<!DOCTYPE html>\n<html>\n<head>\n  <title>Clanker Test Sandbox</title>\n  <link rel=\"stylesheet\" href=\"style.css\">\n</head>\n<body>\n  <div id=\"app\">\n    <h1>Clanker Sandbox Live</h1>\n    <p id=\"status\">Active</p>\n  </div>\n</body>\n</html>\n"
    })
    print("Created index.html:", f1.get("success"))

    f2 = post("/api/workspace/file", {
        "file_path": str(Path(REPO_PATH) / "style.css"),
        "content": "body { background: #0a0e17; color: #00f0ff; font-family: monospace; padding: 2rem; }\nh1 { border-bottom: 2px solid #00f0ff; }\n"
    })
    print("Created style.css:", f2.get("success"))

    f3 = post("/api/workspace/file", {
        "file_path": str(Path(REPO_PATH) / "test_sample.py"),
        "content": "import unittest\n\nclass TestSample(unittest.TestCase):\n    def test_addition(self):\n        self.assertEqual(1 + 1, 2)\n\n    def test_subtraction(self):\n        self.assertEqual(5 - 2, 3)\n\n    def test_repository_name(self):\n        self.assertIn('clanker', 'clanker-agent-sandbox')\n\nif __name__ == '__main__':\n    unittest.main()\n"
    })
    print("Created test_sample.py:", f3.get("success"))

    # 4. Verify Updated File Tree
    print("\n--- Test 4: Verify Updated Directory Tree ---")
    tree2 = get("/api/workspace/tree", {"folder_path": REPO_PATH})
    names2 = [c["name"] for c in tree2.get("children", [])]
    print("Updated Directory items:", names2)
    assert "index.html" in names2
    assert "style.css" in names2
    assert "test_sample.py" in names2

    # 5. Test Reading Back Created Files
    print("\n--- Test 5: Verify Reading File Content ---")
    read_f1 = get("/api/workspace/file", {"file_path": str(Path(REPO_PATH) / "index.html")})
    print("Read index.html lines:", len(read_f1.get("content", "").splitlines()))
    assert "Clanker Sandbox Live" in read_f1.get("content", "")

    # 6. Test Python Unittest Run via Terminal in Repo Directory
    print("\n--- Test 6: Execute Python Unittest on test_sample.py ---")
    import sys
    p = subprocess.run(
        [sys.executable, "-m", "unittest", "test_sample.py", "-v"],
        cwd=REPO_PATH,
        capture_output=True,
        text=True,
        timeout=15
    )
    print("Unittest output:\n" + (p.stderr or p.stdout))
    assert p.returncode == 0, f"Unittest failed with return code {p.returncode}: {p.stderr}"
    print("Unittest executed with 100% PASS!")

    # 7. Test Git Status & Git Diff
    print("\n--- Test 7: Git Status & Diff on the New Repo ---")
    git_st = get("/api/workspace/git/status", {"folder_path": REPO_PATH})
    print("Untracked / Modified Git Files:", git_st.get("untracked_files", []), git_st.get("modified_files", []))

    # 8. Test Git Commit & Push to GitHub
    print("\n--- Test 8: Git Commit & Remote Push ---")
    subprocess.run(["git", "add", "."], cwd=REPO_PATH, check=True)
    subprocess.run(["git", "commit", "-m", "Add sample test suite and web assets"], cwd=REPO_PATH, check=True)
    push_res = subprocess.run(["git", "push", "origin", "main"], cwd=REPO_PATH, capture_output=True, text=True, timeout=20)
    print("Git Push Output:", push_res.stdout or push_res.stderr)
    assert push_res.returncode == 0

    print("\n==============================================")
    print("[SUCCESS] ALL TESTS ON NEW REPO PASSED 100%!")
    print("==============================================")

if __name__ == "__main__":
    run()
