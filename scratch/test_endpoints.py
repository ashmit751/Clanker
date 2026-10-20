import urllib.request
import json

def test():
    print("Testing /api/setup/drives...")
    with urllib.request.urlopen("http://127.0.0.1:7842/api/setup/drives") as resp:
        data = json.loads(resp.read().decode())
        print(f"Ollama Models Dir: {data.get('ollama_models_dir')}")
        print(f"Ollama Running: {data.get('ollama_running')}")
        for d in data.get("drives", []):
            print(f"  Drive {d['mountpoint']}: {d['free_gb']} GB free / {d['total_gb']} GB total, active: {d['is_current_ollama_storage']}, suitable: {d['suitable_for_models']}")

    print("\nTesting /api/setup/recommendations...")
    with urllib.request.urlopen("http://127.0.0.1:7842/api/setup/recommendations") as resp:
        recs = json.loads(resp.read().decode())
        models = recs.get("featured", [])
        print(f"Found {len(models)} recommended models:")
        for m in models:
            inst = "[INSTALLED]" if m.get("is_installed") else "[AVAILABLE]"
            print(f"  - {m['tag']} ({m['name']}) -> {m['download_size_gb']} GB, {m['rating']} {inst}")

if __name__ == "__main__":
    test()
