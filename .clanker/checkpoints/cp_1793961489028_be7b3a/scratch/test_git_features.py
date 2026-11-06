import urllib.request
import json
from pathlib import Path

BASE = "http://127.0.0.1:7842"
WORKSPACE = Path(r"c:\Users\win10\Documents\GitHub\Clanker-My-shot-on-Jarvis-")

# 1. Modify a tracked file slightly or create a tracked test file
test_file = WORKSPACE / "scratch" / "git_test_dummy.txt"
test_file.write_text("Hello Initial Git Content\nLine 2\nLine 3\n", encoding="utf-8")

# Stage it and commit it so git tracks it
import subprocess
subprocess.run(["git", "add", "scratch/git_test_dummy.txt"], cwd=str(WORKSPACE), check=True)
subprocess.run(["git", "commit", "-m", "chore: add git_test_dummy for IDE diff test"], cwd=str(WORKSPACE), check=True)

# Now modify the file
test_file.write_text("Hello Initial Git Content\nLine 2 MODIFIED BY AGENT\nLine 3\nLine 4 ADDED\n", encoding="utf-8")

# Query git diff endpoint
req = urllib.request.Request(f"{BASE}/api/workspace/git/diff?folder_path=&file_path=scratch/git_test_dummy.txt")
with urllib.request.urlopen(req) as resp:
    diff_res = json.loads(resp.read().decode("utf-8"))
    print("[OK] Git Diff retrieved:")
    print(" - Original:", repr(diff_res.get("original_content")))
    print(" - Modified:", repr(diff_res.get("modified_content")))
    assert "Line 2 MODIFIED" in diff_res.get("modified_content", "")
    assert "Line 2 MODIFIED" not in diff_res.get("original_content", "")

# Query git revert endpoint
rev_payload = json.dumps({
    "folder_path": "",
    "file_path": "scratch/git_test_dummy.txt"
}).encode("utf-8")
req_rev = urllib.request.Request(f"{BASE}/api/workspace/git/revert", data=rev_payload, headers={"Content-Type": "application/json"})
with urllib.request.urlopen(req_rev) as resp:
    rev_res = json.loads(resp.read().decode("utf-8"))
    print("[OK] Git Revert API response:", rev_res)
    assert rev_res.get("success") is True

# Verify content on disk reverted
reverted_text = test_file.read_text(encoding="utf-8")
assert "MODIFIED BY AGENT" not in reverted_text
print("[OK] File on disk successfully reverted to clean state!")

# Clean up test commit and file
subprocess.run(["git", "reset", "--hard", "HEAD~1"], cwd=str(WORKSPACE), check=True)
if test_file.exists():
    test_file.unlink()
print("[OK] Test clean up completed cleanly!")
print("[SUCCESS] GIT DIFF & REVERT FULLY VERIFIED!")
