import os
import sys
import time
import subprocess
import urllib.request
import json
import platform

def test():
    print("Testing restart_ollama...")
    models_dir = os.environ.get("OLLAMA_MODELS", "E:\\OllamaModels")
    print(f"Target models dir: {models_dir}")

    # Terminate running ollama
    subprocess.run(["taskkill", "/F", "/IM", "ollama.exe"], capture_output=True, text=True)
    time.sleep(1.5)

    # Spawn ollama serve detached with environment
    env = os.environ.copy()
    env["OLLAMA_MODELS"] = models_dir
    flags = 0
    if platform.system().lower() == "windows":
        flags = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS

    subprocess.Popen(["ollama", "serve"], env=env, creationflags=flags)

    # Poll until online
    t0 = time.time()
    online = False
    while time.time() - t0 < 10:
        try:
            with urllib.request.urlopen("http://127.0.0.1:11434/api/tags", timeout=1.5) as resp:
                if resp.status == 200:
                    online = True
                    break
        except Exception:
            time.sleep(0.5)

    print(f"Restart result: online={online} in {round(time.time() - t0, 2)}s")
    assert online, "Ollama must come back online after restart"

if __name__ == "__main__":
    test()
