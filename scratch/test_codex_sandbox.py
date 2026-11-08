import subprocess
import json
import time

sandbox_dir = r"C:\Users\win10\Documents\GitHub\clanker-agent-sandbox"
cmd = [
    r"C:\Users\win10\AppData\Roaming\npm\codex.cmd",
    "exec",
    "--oss",
    "--local-provider", "ollama",
    "-m", "qwen2.5-coder:7b",
    "--cd", sandbox_dir,
    "--dangerously-bypass-approvals-and-sandbox",
    "--skip-git-repo-check",
    "--json",
    "List the files in this directory and state what project this is."
]

print("Launching:", " ".join(cmd))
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

stdout, stderr = proc.communicate(timeout=180)
print(f"Finished with exit code {proc.returncode} in {time.time()-t0:.2f}s")
for line in stdout.splitlines():
    line = line.strip()
    if line.startswith("{"):
        try:
            ev = json.loads(line)
            ev_type = ev.get("type")
            if ev_type == "item.completed":
                item = ev.get("item", {})
                itype = item.get("type")
                if itype == "agent_message":
                    print(f"[Agent Message]: {item.get('text')}")
                elif itype == "command_execution":
                    print(f"[Command]: {item.get('command')} -> exit {item.get('exit_code')}")
                elif itype == "file_change":
                    print(f"[File Change]: {item}")
            elif ev_type == "turn.completed":
                print(f"[Turn Completed]: {ev.get('usage')}")
            else:
                print(f"[{ev_type}]")
        except Exception:
            print("Raw:", line[:100])
    else:
        print("Raw:", line[:100])

if stderr:
    print("STDERR:", stderr[:300])

