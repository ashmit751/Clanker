import subprocess
import os

env = os.environ.copy()
env["CODEX_OSS_BASE_URL"] = "http://127.0.0.1:11450/v1"

cmd = [
    r"C:\Users\win10\AppData\Roaming\npm\codex.cmd",
    "exec",
    "--oss",
    "--local-provider", "ollama",
    "-m", "qwen2.5-coder:7b",
    "--skip-git-repo-check",
    "--dangerously-bypass-approvals-and-sandbox",
    "--json",
    "Say hello"
]

proc = subprocess.Popen(
    cmd,
    env=env,
    stdin=subprocess.DEVNULL,
    stdout=subprocess.PIPE,
    stderr=subprocess.PIPE,
    text=True
)

out, err = proc.communicate(timeout=60)
print("OUT:", out)
if err:
    print("ERR:", err)

