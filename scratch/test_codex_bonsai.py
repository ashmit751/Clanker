import os
import subprocess
import shutil
import tempfile
from pathlib import Path

with tempfile.TemporaryDirectory() as tmpdir:
    test_file = Path(tmpdir) / "sample.txt"
    test_file.write_text("Hello Clanker and Bonsai 2", encoding="utf-8")
    
    codex_bin = shutil.which("codex") or r"C:\Users\win10\AppData\Roaming\npm\codex.cmd"
    
    env = os.environ.copy()
    env["OPENAI_BASE_URL"] = "http://127.0.0.1:8080/v1"
    env["OPENAI_API_KEY"] = "sk-local-test"
    
    cmd = [
        codex_bin,
        "exec",
        "-c", "model_provider=\"openai\"",
        "-m", "Bonsai-2-27B",
        "--cd", str(tmpdir),
        "--skip-git-repo-check",
        "--json",
        "Inspect sample.txt and report its contents."
    ]
    
    print("Running Codex CLI with model_provider=openai ...")
    res = subprocess.run(cmd, env=env, capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=40)
    print("EXIT CODE:", res.returncode)
    print("STDOUT:", res.stdout[:1500])
    print("STDERR:", res.stderr[:1000])
