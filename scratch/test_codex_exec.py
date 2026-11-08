import subprocess
import json
import time

cmd = [
    r"C:\Users\win10\AppData\Roaming\npm\codex.cmd",
    "exec",
    "--oss",
    "--local-provider", "ollama",
    "-m", "qwen2.5-coder:7b",
    "--skip-git-repo-check",
    "--dangerously-bypass-approvals-and-sandbox",
    "--json",
    "Return the single word 'OK'."
]

print("Executing:", " ".join(cmd))
t0 = time.time()
proc = subprocess.Popen(
    cmd,
    stdin=subprocess.DEVNULL,
    stdout=subprocess.PIPE,
    stderr=subprocess.PIPE,
    text=True,
    encoding="utf-8",
    errors="replace"
)

stdout, stderr = proc.communicate(timeout=60)
print(f"Return code: {proc.returncode} in {time.time()-t0:.2f}s")
print("--- STDOUT ---")
for line in stdout.splitlines()[:20]:
    print(line)
if stderr:
    print("--- STDERR ---")
    print(stderr)

