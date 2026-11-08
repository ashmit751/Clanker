import urllib.request
import json

def check_manifest(tag):
    url = f"https://registry.ollama.ai/v2/library/qwen3/manifests/{tag}"
    req = urllib.request.Request(url, headers={"Accept": "application/vnd.docker.distribution.manifest.v2+json"})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            print(f"Manifest for {tag}:")
            print(f"  Schema: {data.get('schemaVersion')}")
            layers = data.get("layers", [])
            print(f"  Layers count: {len(layers)}")
            for l in layers:
                media_type = l.get("mediaType", "")
                size_mb = l.get("size", 0) / (1024 * 1024)
                print(f"    - {media_type}: {size_mb:.2f} MB ({l.get('digest', '')[:16]})")
    except Exception as e:
        print(f"Failed {tag}: {e}")

check_manifest("14b")
check_manifest("14b-q4_K_M")

