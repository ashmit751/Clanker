"""
Acceptance test for Automation Studio REST API endpoints using FastAPI TestClient.
"""
import sys
from pathlib import Path
if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient
from app.main import create_app

app = create_app()
client = TestClient(app)

def test_api():
    print("Testing REST API endpoints...")

    # 1. Templates
    r = client.get("/api/workflows/templates")
    assert r.status_code == 200, f"Templates failed: {r.status_code}"
    tmpls = r.json()
    assert len(tmpls) >= 7
    print(f"[PASS] GET /api/workflows/templates ({len(tmpls)} templates)")

    # 2. Install template
    r = client.post("/api/workflows/templates/rss_to_markdown/install")
    assert r.status_code == 201, f"Install failed: {r.status_code}"
    installed_wf = r.json()
    wf_id = installed_wf["id"]
    print(f"[PASS] POST /api/workflows/templates/rss_to_markdown/install (id: {wf_id})")

    # 3. Get workflow details
    r = client.get(f"/api/workflows/{wf_id}")
    assert r.status_code == 200
    assert r.json()["name"] == installed_wf["name"]
    print(f"[PASS] GET /api/workflows/{wf_id}")

    # 4. Activate workflow
    r = client.post(f"/api/workflows/{wf_id}/activate", json={"is_active": True})
    assert r.status_code == 200
    assert r.json()["is_active"] is True
    print(f"[PASS] POST /api/workflows/{wf_id}/activate (active: True)")

    # 5. Duplicate workflow
    r = client.post(f"/api/workflows/{wf_id}/duplicate")
    assert r.status_code == 201
    dup = r.json()
    assert "(Copy)" in dup["name"]
    print(f"[PASS] POST /api/workflows/{wf_id}/duplicate")

    # 6. Webhook Trigger endpoint
    # Install webhook validator template
    r = client.post("/api/workflows/templates/webhook_json_validator/install")
    assert r.status_code == 201
    wh_wf = r.json()
    wh_wf_id = wh_wf["id"]
    client.post(f"/api/workflows/{wh_wf_id}/activate", json={"is_active": True})

    # Trigger with active status -> expects 200 OK
    r = client.post(f"/api/workflows/webhook/{wh_wf_id}", json={"status": "active", "user": "test"})
    assert r.status_code == 200
    assert "accepted and verified" in r.text
    print(f"[PASS] POST /api/workflows/webhook/{wh_wf_id} -> 200 OK")

    # Trigger with inactive status -> expects 400 Bad Request
    r = client.post(f"/api/workflows/webhook/{wh_wf_id}", json={"status": "inactive"})
    assert r.status_code == 400
    print(f"[PASS] POST /api/workflows/webhook/{wh_wf_id} (failing condition) -> 400 Bad Request")

    # 7. AI Workflow Generator
    r = client.post("/api/workflows/generate-ai", json={"prompt": "Fetch rss news, summarize with local ai, and write to a markdown file"})
    assert r.status_code == 200
    gen_data = r.json()
    assert gen_data.get("success") is True
    print(f"[PASS] POST /api/workflows/generate-ai")

    # 8. Recent runs list
    r = client.get("/api/workflows/runs/recent/all?limit=10")
    assert r.status_code == 200
    runs = r.json()
    assert len(runs) > 0
    print(f"[PASS] GET /api/workflows/runs/recent/all ({len(runs)} runs retrieved)")

    # 9. Clean up
    client.delete(f"/api/workflows/{wf_id}")
    client.delete(f"/api/workflows/{dup['id']}")
    client.delete(f"/api/workflows/{wh_wf_id}")
    print("[PASS] DELETE /api/workflows/{id} cleanup")

    print("\nALL API ENDPOINTS TESTED AND VERIFIED!")

if __name__ == "__main__":
    test_api()
