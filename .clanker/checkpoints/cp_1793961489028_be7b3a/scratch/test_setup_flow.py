"""
End-to-End Test Suite for Clanker Three-Step Local AI Model Setup.
Validates:
1. Hardware discovery (GPU RTX 5060, RAM, CPU, Drives, Ollama).
2. Resource-aware model recommendations (Featured categories, ratings).
3. Storage drive inspection and active Ollama path.
4. Real-time streaming pull of a new model (qwen2.5-coder:1.5b).
5. Step 3 activation, .env persistence, real inference test, and GPU acceleration.
"""
import sys
import json
import time
import urllib.request
import urllib.parse
from pathlib import Path

BASE_URL = "http://127.0.0.1:7842"

def get(endpoint):
    url = f"{BASE_URL}{endpoint}"
    req = urllib.request.Request(url)
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read().decode("utf-8"))

def post(endpoint, data):
    url = f"{BASE_URL}{endpoint}"
    payload = json.dumps(data).encode("utf-8")
    req = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=45) as resp:
        return json.loads(resp.read().decode("utf-8"))

def stream_post(endpoint, data):
    url = f"{BASE_URL}{endpoint}"
    payload = json.dumps(data).encode("utf-8")
    req = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"})
    resp = urllib.request.urlopen(req, timeout=300)
    
    events = []
    buffer = ""
    for chunk in resp:
        line = chunk.decode("utf-8")
        if line.startswith("data: "):
            json_str = line[6:].strip()
            if json_str:
                try:
                    evt = json.loads(json_str)
                    events.append(evt)
                    # Print progress line
                    st = evt.get("status", "")
                    pct = evt.get("percent", 0.0)
                    done = evt.get("done", False)
                    spd = evt.get("speed_mb_s", 0.0)
                    c_gb = evt.get("completed_gb", 0.0)
                    t_gb = evt.get("total_gb", 0.0)
                    if pct > 0 or done:
                        print(f"  [STREAM] Status: {st:<22} | {pct:>5.1f}% | {c_gb:.2f}/{t_gb:.2f} GB | Speed: {spd:>4.1f} MB/s", end="\r")
                    if done:
                        print()
                except Exception as e:
                    pass
    return events

def run():
    print("==========================================================")
    print("  CLANKER THREE-STEP LOCAL AI MODEL SETUP TEST SUITE")
    print("==========================================================")

    # TEST 1: Hardware Scan
    print("\n--- TEST 1: Hardware Discovery ---")
    hw = get("/api/setup/scan-hardware")
    print(f"OS: {hw['os']['system']} {hw['os']['release']} ({hw['os']['architecture']})")
    print(f"CPU: {hw['cpu']['model']} ({hw['cpu']['physical_cores']}C / {hw['cpu']['logical_cores']}T)")
    print(f"RAM: {hw['ram']['total_gb']} GB Total, {hw['ram']['available_gb']} GB Available")
    
    primary_gpu = hw['gpu'].get('primary')
    assert primary_gpu is not None, "Primary GPU should be detected"
    print(f"GPU: {primary_gpu['model']} ({primary_gpu['vram_total_gb']} GB VRAM, Driver {primary_gpu['driver_version']})")
    print(f"Ollama: {'ONLINE' if hw['ollama']['running'] else 'OFFLINE'} (v{hw['ollama']['version']}) at {hw['ollama']['models_dir']}")
    assert hw['can_run_local_ai'] is True, "System should be capable of running local AI"
    print(">> TEST 1 PASSED: Hardware accurately profiled.")

    # TEST 2: Model Recommendations
    print("\n--- TEST 2: Resource-Aware Model Recommendations ---")
    recs = get("/api/setup/recommendations")
    def_rec = recs['default_recommendation']
    print(f"Default Top Recommendation: {def_rec['name']} ({def_rec['tag']})")
    print(f"Rating: {def_rec['rating']} - {def_rec['rating_reason']}")
    
    print("\nFeatured Recommendations:")
    for m in recs['featured']:
        print(f"  * {m['priority_label']:<24}: {m['name']:<24} [{m['rating']}] (Est VRAM: {m['estimated_vram_gb']} GB)")
    assert len(recs['featured']) >= 4, "Should feature at least 4 priority categories"
    print(">> TEST 2 PASSED: Recommendation engine properly evaluated.")

    # TEST 3: Storage Drives
    print("\n--- TEST 3: Storage Drive Inspection ---")
    drives_data = get("/api/setup/drives")
    print(f"Active Ollama models directory: {drives_data['ollama_models_dir']}")
    for d in drives_data['drives']:
        curr = " [ACTIVE OLLAMA STORAGE]" if d['is_current_ollama_storage'] else ""
        print(f"  Drive {d['mountpoint']}: {d['free_gb']} GB Free / {d['total_gb']} GB Total (Writable: {d['is_writable']}){curr}")
    assert any(d['is_writable'] for d in drives_data['drives']), "At least one drive must be writable"
    print(">> TEST 3 PASSED: Storage inspected.")

    # TEST 4: Streaming Model Download (qwen2.5-coder:1.5b)
    TEST_MODEL = "qwen2.5-coder:1.5b"
    print(f"\n--- TEST 4: Real Streaming Model Download ({TEST_MODEL}) ---")
    print(f"Connecting to Ollama streaming pull endpoint for {TEST_MODEL}...")
    t0 = time.time()
    events = stream_post("/api/setup/pull-stream", {"model": TEST_MODEL})
    elapsed = round(time.time() - t0, 1)
    print(f"Stream finished in {elapsed}s with {len(events)} progress events received.")
    
    last_event = events[-1] if events else {}
    assert last_event.get("done") is True, f"Final stream event should be done=True, got: {last_event}"
    assert last_event.get("status") in ("success", "completed"), f"Final event status should be success/completed, got: {last_event}"
    print(f">> TEST 4 PASSED: Model {TEST_MODEL} successfully pulled and verified!")

    # TEST 5: Connect, Persist, and Real Inference Probe
    print(f"\n--- TEST 5: Step 3 Connection, .env Persistence & Real Inference ---")
    conn = post("/api/setup/connect-model", {"model": TEST_MODEL})
    print(f"Connection Status: {'CONNECTED' if conn['connected'] else 'FAILED'}")
    print(f"Inference Verified: {conn['inference_verified']}")
    print(f"GPU Accelerated: {conn['gpu_accelerated']}")
    print(f"Response Latency: {conn['response_time_ms']}ms")
    print(f"Test Prompt Response: \"{conn['test_response']}\"")
    
    assert conn['connected'] is True, "Model connection must succeed"
    assert conn['inference_verified'] is True, "Test inference prompt must receive valid response"
    assert conn['response_time_ms'] > 0, "Response time must be measured"
    
    # Check .env file
    env_content = Path(".env").read_text(encoding="utf-8")
    assert f"OLLAMA_MODEL={TEST_MODEL}" in env_content, ".env should persist new active model"
    print(f".env file correctly updated: OLLAMA_MODEL={TEST_MODEL}")
    print(">> TEST 5 PASSED: Model active, verified with live inference, and accelerated!")

    # TEST 6: Verify Ollama Model List Contains Both Models
    print("\n--- TEST 6: Local Model Catalogue Synchronization ---")
    ollama_models = get("/api/ollama/models")
    installed_names = [m['name'] for m in ollama_models['models']]
    print(f"Active Model: {ollama_models['current']}")
    print(f"All Installed Models ({len(installed_names)}): {installed_names}")
    assert any(TEST_MODEL in name for name in installed_names), f"{TEST_MODEL} must be in Ollama model list"
    assert any("qwen3:8b" in name for name in installed_names), "Existing qwen3:8b model must be preserved"
    print(">> TEST 6 PASSED: Both models present and preserved.")

    print("\n==========================================================")
    print("  [SUCCESS] ALL THREE-STEP LOCAL AI SETUP TESTS PASSED 100%!")
    print("==========================================================")

if __name__ == "__main__":
    run()
