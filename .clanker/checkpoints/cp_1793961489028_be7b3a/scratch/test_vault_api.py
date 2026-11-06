"""
Verify Obsidian Brain REST API endpoints on the running Clanker server.
"""
import urllib.request
import json
import sys

BASE_URL = "http://127.0.0.1:7842"

def main():
    print(f"Testing live API on {BASE_URL}...")
    try:
        # 1. /api/vault/status
        req = urllib.request.Request(f"{BASE_URL}/api/vault/status")
        with urllib.request.urlopen(req, timeout=5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            print(f"[OK] /api/vault/status: available={data.get('available')}, note_count={data.get('note_count')}, path={data.get('vault_path')}")
            assert data.get("available") is True
            assert data.get("note_count") > 0

        # 2. /api/vault/notes?category=00 - Core
        req = urllib.request.Request(f"{BASE_URL}/api/vault/notes?category=00%20-%20Core")
        with urllib.request.urlopen(req, timeout=5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            print(f"[OK] /api/vault/notes (00 - Core): count={len(data)}")
            assert len(data) > 0
            titles = [n["title"] for n in data]
            print(f"     Core notes: {titles}")

        # 3. /api/vault/search
        post_data = json.dumps({"query": "memory architecture", "limit": 3}).encode("utf-8")
        req = urllib.request.Request(
            f"{BASE_URL}/api/vault/search",
            data=post_data,
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            print(f"[OK] /api/vault/search: found {len(data)} notes")
            for item in data:
                print(f"     - {item['title']} (score: {item['relevance_score']}, folder: {item['category']})")

        print("\nALL LIVE REST API CHECKS PASSED SUCCESSFULLY!")

    except Exception as e:
        print(f"[FAIL] Live API check encountered: {e}")
        sys.exit(1)

if __name__ == "__main__":
    main()
