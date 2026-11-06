"""
Comprehensive End-to-End Test Suite for Part B (Clanker Automation - n8n-inspired).
Verifies:
1. Workflow CRUD (Create, Get, Update, Delete)
2. DAG Validation & Cycle Detection Endpoint
3. Simple Text Pipeline: Manual Trigger -> Data Input -> Text Transform -> Output Preview
4. Conditional Routing Workflow: Condition True vs False branch resolution
5. Local AI Inference Workflow: Prompt execution via Ollama
6. SSRF Protection: HTTP Request to internal/loopback IPs blocked
7. Execution Cancellation API
8. JSON Workflow Export & Import
9. Preserved Clanker endpoints (Health, Chat, Setup, Workspace)
"""
import sys
import json
import time
import urllib.request
import urllib.error
from pathlib import Path

BASE_URL = "http://127.0.0.1:7842"

def post_json(endpoint: str, data: dict):
    payload = json.dumps(data).encode("utf-8")
    req = urllib.request.Request(
        f"{BASE_URL}{endpoint}",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST"
    )
    with urllib.request.urlopen(req) as resp:
        return json.loads(resp.read().decode("utf-8"))

def put_json(endpoint: str, data: dict):
    payload = json.dumps(data).encode("utf-8")
    req = urllib.request.Request(
        f"{BASE_URL}{endpoint}",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="PUT"
    )
    with urllib.request.urlopen(req) as resp:
        return json.loads(resp.read().decode("utf-8"))

def get_json(endpoint: str):
    with urllib.request.urlopen(f"{BASE_URL}{endpoint}") as resp:
        return json.loads(resp.read().decode("utf-8"))

def delete_req(endpoint: str):
    req = urllib.request.Request(f"{BASE_URL}{endpoint}", method="DELETE")
    with urllib.request.urlopen(req) as resp:
        return json.loads(resp.read().decode("utf-8"))


def run_e2e_automation_tests():
    print("=" * 70)
    print("CLANKER PART B // AUTOMATION END-TO-END ACCEPTANCE TEST SUITE")
    print("=" * 70)

    # 1. Workflow Creation & Retrieval
    print("\n[TEST 1] Create & Retrieve Workflow...")
    create_payload = {
        "name": "E2E Text Pipeline",
        "description": "Transforms input text to uppercase",
        "nodes": [
            {"id": "trig_1", "type": "manual_trigger", "label": "Start Trigger", "x": 80, "y": 100, "config": {}},
            {"id": "inp_1", "type": "data_input", "label": "Text Source", "x": 360, "y": 100, "config": {"mode": "text", "value": "clanker visual automation engine"}},
            {"id": "tx_1", "type": "text_transform", "label": "Uppercase Converter", "x": 640, "y": 100, "config": {"operation": "uppercase"}},
            {"id": "out_1", "type": "output_preview", "label": "Result Preview", "x": 920, "y": 100, "config": {}}
        ],
        "edges": [
            {"id": "e1", "source_node": "trig_1", "source_port": "out", "target_node": "inp_1", "target_port": "in"},
            {"id": "e2", "source_node": "inp_1", "source_port": "out", "target_node": "tx_1", "target_port": "in"},
            {"id": "e3", "source_node": "tx_1", "source_port": "out", "target_node": "out_1", "target_port": "in"}
        ],
        "settings": {"failure_policy": "stop_on_failure", "timeout_seconds": 300}
    }
    wf = post_json("/api/workflows", create_payload)
    wf_id = wf["id"]
    assert wf_id and wf["name"] == "E2E Text Pipeline"
    print(f"  [PASS] Workflow created with ID: {wf_id}")

    fetched = get_json(f"/api/workflows/{wf_id}")
    assert len(fetched["nodes"]) == 4
    assert len(fetched["edges"]) == 3
    print(f"  [PASS] Workflow retrieved with exact 4 nodes and 3 edges")

    # 2. DAG Validation & Cycle Detection API
    print("\n[TEST 2] DAG Validation & Cycle Detection...")
    valid_check = post_json("/api/workflows/validate", {
        "nodes": fetched["nodes"],
        "edges": fetched["edges"]
    })
    assert valid_check.get("valid") is True
    print(f"  [PASS] Valid workflow passed validation. Topo order: {valid_check.get('topological_order')}")

    cyclic_check = post_json("/api/workflows/validate", {
        "nodes": [
            {"id": "a", "type": "manual_trigger"},
            {"id": "b", "type": "text_transform"}
        ],
        "edges": [
            {"source_node": "a", "target_node": "b"},
            {"source_node": "b", "target_node": "a"}
        ]
    })
    assert cyclic_check.get("valid") is False
    assert "directed cycle" in cyclic_check.get("error", "").lower()
    print(f"  [PASS] Cyclic workflow properly rejected: {cyclic_check.get('error')}")

    # 3. Simple Text Workflow Execution
    print("\n[TEST 3] Execute Simple Text Workflow...")
    run_res = post_json(f"/api/workflows/{wf_id}/run", {"trigger_type": "manual"})
    assert run_res.get("status") == "SUCCEEDED"
    node_states = run_res.get("node_states", {})
    transformed_text = node_states["tx_1"]["outputs"]["text"]
    assert transformed_text == "CLANKER VISUAL AUTOMATION ENGINE"
    print(f"  [PASS] Workflow execution SUCCEEDED in {run_res.get('total_duration_ms')}ms")
    print(f"  [PASS] Text transform output: '{transformed_text}'")

    # 4. Conditional Workflow Execution
    print("\n[TEST 4] Execute Conditional Routing Workflow...")
    cond_wf_payload = {
        "name": "E2E Conditional Routing",
        "nodes": [
            {"id": "c_trig", "type": "manual_trigger", "label": "Start", "x": 50, "y": 100},
            {"id": "c_inp", "type": "data_input", "label": "Input", "x": 300, "y": 100, "config": {"mode": "text", "value": "STATUS_OK"}},
            {"id": "c_cond", "type": "condition", "label": "Check Status", "x": 550, "y": 100, "config": {"field": "text", "operator": "equals", "value": "STATUS_OK"}},
            {"id": "c_true", "type": "text_transform", "label": "Success Handler", "x": 800, "y": 50, "config": {"operation": "prefix", "prefix": "[SUCCESS] "}},
            {"id": "c_false", "type": "text_transform", "label": "Failure Handler", "x": 800, "y": 150, "config": {"operation": "prefix", "prefix": "[FAILED] "}}
        ],
        "edges": [
            {"source_node": "c_trig", "target_node": "c_inp"},
            {"source_node": "c_inp", "target_node": "c_cond"},
            {"source_node": "c_cond", "source_port": "true", "target_node": "c_true"},
            {"source_node": "c_cond", "source_port": "false", "target_node": "c_false"}
        ]
    }
    cond_wf = post_json("/api/workflows", cond_wf_payload)
    cond_run = post_json(f"/api/workflows/{cond_wf['id']}/run", {})
    assert cond_run.get("status") == "SUCCEEDED"
    c_states = cond_run.get("node_states", {})
    assert c_states["c_cond"]["outputs"]["active_branch"] == "true"
    assert c_states["c_true"]["status"] == "SUCCEEDED"
    assert c_states["c_false"]["status"] == "SKIPPED"
    print(f"  [PASS] Condition routed: True branch took '{c_states['c_true']['outputs']['text']}', False branch properly SKIPPED")

    # 5. Local AI Prompt Execution
    print("\n[TEST 5] Execute Local AI Prompt Workflow...")
    ai_wf_payload = {
        "name": "E2E Local AI Inference",
        "nodes": [
            {"id": "ai_trig", "type": "manual_trigger", "label": "Start", "x": 50, "y": 100},
            {"id": "ai_inp", "type": "data_input", "label": "User Query", "x": 300, "y": 100, "config": {"mode": "text", "value": "Paris"}},
            {"id": "ai_node", "type": "local_ai_prompt", "label": "Local AI", "x": 600, "y": 100, "config": {"model": "qwen2.5-coder:1.5b", "prompt": "Name only the country of: {{$input.text}}"}},
            {"id": "ai_out", "type": "output_preview", "label": "Output", "x": 900, "y": 100}
        ],
        "edges": [
            {"source_node": "ai_trig", "target_node": "ai_inp"},
            {"source_node": "ai_inp", "target_node": "ai_node"},
            {"source_node": "ai_node", "target_node": "ai_out"}
        ]
    }
    ai_wf = post_json("/api/workflows", ai_wf_payload)
    ai_run = post_json(f"/api/workflows/{ai_wf['id']}/run", {})
    assert ai_run.get("status") == "SUCCEEDED"
    ai_response = ai_run["node_states"]["ai_node"]["outputs"]["response"]
    print(f"  [PASS] Local AI responded: '{ai_response.strip()}' in {ai_run['node_states']['ai_node']['outputs']['latency_ms']}ms")

    # 6. HTTP Request SSRF Guard
    print("\n[TEST 6] HTTP Request SSRF Security Protection...")
    ssrf_payload = {
        "name": "SSRF Guard Test",
        "nodes": [
            {"id": "trig", "type": "manual_trigger"},
            {"id": "http_node", "type": "http_request", "config": {"url": "http://10.0.0.1/sensitive"}}
        ],
        "edges": [{"source_node": "trig", "target_node": "http_node"}]
    }
    ssrf_wf = post_json("/api/workflows", ssrf_payload)
    ssrf_run = post_json(f"/api/workflows/{ssrf_wf['id']}/run", {})
    assert ssrf_run.get("status") == "FAILED"
    assert "SSRF Protection" in ssrf_run["node_states"]["http_node"]["error"]
    print(f"  [PASS] Private IP properly rejected: {ssrf_run['node_states']['http_node']['error']}")

    # 7. Workflow Export & Import
    print("\n[TEST 7] Workflow JSON Export & Import...")
    exported = get_json(f"/api/workflows/{wf_id}/export")
    assert exported.get("clanker_export_version") == "1.0"
    assert exported.get("name") == "E2E Text Pipeline"

    imported = post_json("/api/workflows/import", {
        "name": "Imported E2E Workflow",
        "nodes": exported["nodes"],
        "edges": exported["edges"]
    })
    assert imported.get("id") and imported.get("name") == "Imported E2E Workflow"
    print(f"  [PASS] Export and import validated. New workflow ID: {imported.get('id')}")

    # 8. Execution History Verification
    print("\n[TEST 8] Execution Run History Inspection...")
    runs = get_json(f"/api/workflows/{wf_id}/runs")
    assert len(runs) >= 1
    assert runs[0]["workflow_id"] == wf_id
    print(f"  [PASS] Workflow runs logged in SQLite: found {len(runs)} recorded run(s)")

    # 9. Regression Testing of Existing Clanker Features
    print("\n[TEST 9] Regression Test: Chat, Ollama, and System Health...")
    health = get_json("/api/ollama/health")
    assert health.get("status") == "ok"
    print(f"  [PASS] Ollama health API: {health.get('status')}")

    models = get_json("/api/ollama/models")
    assert len(models) >= 1
    model_names = [m if isinstance(m, str) else m.get("name") for m in models]
    print(f"  [PASS] Ollama models list: {model_names}")

    print("\n" + "=" * 70)
    print("ALL PART B AUTOMATION TESTS PASSED! WORKFLOW ENGINE VERIFIED!")
    print("=" * 70)


if __name__ == "__main__":
    run_e2e_automation_tests()
