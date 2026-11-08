import os
import subprocess
import time
from pathlib import Path

test_dir = Path("scratch/test_project").resolve()
test_dir.mkdir(parents=True, exist_ok=True)
test_file = test_dir / "hello.txt"
test_file.write_text("Hello World", encoding="utf-8")

env = os.environ.copy()
env["CODEX_OSS_BASE_URL"] = "http://127.0.0.1:11460/v1"

cmd = [
    r"C:\Users\win10\AppData\Roaming\npm\codex.cmd",
    "exec",
    "--oss",
    "--local-provider", "ollama",
    "-m", "qwen2.5-coder:7b",
    "--cd", str(test_dir),
    "--dangerously-bypass-approvals-and-sandbox",
    "--skip-git-repo-check",
    "--json",
    "In hello.txt, replace 'Hello World' with 'Hello Clanker Codex!'."
]

print("Launching Codex CLI in:", test_dir)
print("File before:", test_file.read_text(encoding="utf-8"))

t0 = time.time()
proc = subprocess.Popen(
    cmd,
    env=env,
    stdin=subprocess.DEVNULL,
    stdout=subprocess.PIPE,
    stderr=subprocess.PIPE,
    text=True,
    encoding="utf-8",
    errors="replace"
)

stdout, stderr = proc.communicate(timeout=180)
print(f"Finished in {time.time()-t0:.2f}s with code {proc.returncode}")

for line in stdout.splitlines():
    line = line.strip()
    if line.startswith("{"):
        try:
            import json
            ev = json.loads(line)
            ev_type = ev.get("type")
            if ev_type == "item.completed":
                item = ev.get("item", {})
                itype = item.get("type")
                if itype == "command_execution":
                    print(f"[Command]: {item.get('command')} -> code {item.get('exit_code')}")
                elif itype == "file_change":
                    print(f"[File Change]: {item}")
                elif itype == "agent_message":
                    print(f"[Agent]: {item.get('text')[:100]}")
            elif ev_type in ("turn.completed", "thread.started"):
                print(f"[{ev_type}]")
        except Exception:
            pass

print("File after:", test_file.read_text(encoding="utf-8"))

