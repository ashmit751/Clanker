import os
import subprocess
import time
import urllib.request
import json

def is_ollama_running():
    try:
        with urllib.request.urlopen("http://127.0.0.1:11434/api/tags", timeout=2) as resp:
            return resp.status == 200
    except Exception:
        return False

def start_ollama():
    if is_ollama_running():
        print("Ollama is already running and responsive.")
        return True
    
    env = os.environ.copy()
    env["OLLAMA_MODELS"] = "E:\\OllamaModels"
    
    ollama_path = r"C:\Users\win10\AppData\Local\Programs\Ollama\ollama.exe"
    flags = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.DETACHED_PROCESS
    
    log_file = open("E:\\OllamaModels\\ollama_daemon.log", "a", encoding="utf-8")
    proc = subprocess.Popen(
        [ollama_path, "serve"],
        env=env,
        stdout=log_file,
        stderr=log_file,
        creationflags=flags
    )
    print(f"Spawned ollama serve with PID {proc.pid}")
    
    # Wait up to 10s
    t0 = time.time()
    while time.time() - t0 < 10:
        if is_ollama_running():
            print(f"Ollama is online after {time.time() - t0:.2f}s!")
            return True
        time.sleep(0.5)
    
    print("Ollama failed to respond within 10s.")
    return False

if __name__ == "__main__":
    start_ollama()

