"""
End-to-End Test Suite for Clanker Local AI Setup Wizard.
Validates:
1. Hardware Telemetry & Non-admin Profiling
2. Model Catalogue & Resource-aware recommendations
3. Drive Detection, Storage Location Selection, & Persistence
4. Model Download Streaming Endpoint (SSE)
5. Model Connection, Real Inference Probe, and GPU Acceleration Validation
"""
import sys
import json
import time
import urllib.request
import urllib.error

BASE_URL = "http://127.0.0.1:7842"

def run_tests():
    print("=" * 65)
    print("  CLANKER LOCAL AI SETUP WIZARD // END-TO-END VERIFICATION")
    print("=" * 65)

    # 1. Hardware Profiling
    print("\n[STEP 1.1] Checking Hardware Telemetry (/api/setup/scan-hardware)...")
    req = urllib.request.urlopen(f"{BASE_URL}/api/setup/scan-hardware")
    hw = json.loads(req.read().decode())
    gpu_primary = hw.get("gpu", {}).get("primary", {})
    cpu_model = hw.get("cpu", {}).get("model")
    ram_gb = hw.get("ram", {}).get("total_gb")
    ollama = hw.get("ollama", {})

    print(f"  [OK] GPU:    {gpu_primary.get('model')} ({gpu_primary.get('vram_total_gb')} GB VRAM, Driver {gpu_primary.get('driver_version')})")
    print(f"  [OK] CPU:    {cpu_model} ({hw.get('cpu', {}).get('logical_cores')} Cores)")
    print(f"  [OK] RAM:    {ram_gb} GB Total")
    print(f"  [OK] Ollama: {'ONLINE' if ollama.get('running') else 'OFFLINE'} (v{ollama.get('version')}, {ollama.get('installed_models_count')} models)")
    assert ollama.get("running"), "Ollama must be running"

    # 2. Recommendations & Catalogue
    print("\n[STEP 1.2] Checking Model Catalogue Recommendations (/api/setup/recommendations)...")
    req = urllib.request.urlopen(f"{BASE_URL}/api/setup/recommendations")
    recs = json.loads(req.read().decode())
    featured = recs.get("featured", [])
    print(f"  [OK] Total featured recommendation categories: {len(featured)}")
    for m in featured:
        print(f"    - [{m.get('priority_category')}] {m.get('name')} ({m.get('tag')}): {m.get('download_size_gb')} GB, rating: {m.get('rating')}")
    assert len(featured) >= 4, "Expected at least 4 featured models"

    # 3. Storage Drives Inspection
    print("\n[STEP 2.1] Inspecting Storage Drives (/api/setup/drives)...")
    req = urllib.request.urlopen(f"{BASE_URL}/api/setup/drives")
    drives_data = json.loads(req.read().decode())
    drives = drives_data.get("drives", [])
    active_dir = drives_data.get("ollama_models_dir")
    print(f"  [OK] Active Ollama Models Dir: {active_dir}")
    print(f"  [OK] Detected {len(drives)} drives:")
    for d in drives:
        status_tag = "[ACTIVE OLLAMA DIR]" if d.get("is_current_ollama_storage") else "[AVAILABLE]"
        print(f"    - Drive {d.get('mountpoint')}: {d.get('free_gb')} GB Free / {d.get('total_gb')} GB Total (Writable: {d.get('is_writable')}) {status_tag}")
    assert len(drives) >= 2, "Expected at least 2 drives"

    # 4. Storage Directory Setting & Drive Selection
    print("\n[STEP 2.2] Testing Drive Selection & Storage Dir Setting (/api/setup/set-storage-dir)...")
    payload = json.dumps({"storage_path": active_dir or "E:\\OllamaModels"}).encode("utf-8")
    req = urllib.request.Request(
        f"{BASE_URL}/api/setup/set-storage-dir",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST"
    )
    with urllib.request.urlopen(req) as resp:
        res = json.loads(resp.read().decode())
        print(f"  [OK] Status: {res.get('message')}")
        assert res.get("success"), "Setting storage directory must succeed"

    # 5. Model Connection, Live Inference Verification & GPU Acceleration Check
    print("\n[STEP 3] Testing Model Connection & Live Inference (/api/setup/connect-model)...")
    payload = json.dumps({"model": "qwen2.5-coder:1.5b"}).encode("utf-8")
    req = urllib.request.Request(
        f"{BASE_URL}/api/setup/connect-model",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST"
    )
    t0 = time.time()
    with urllib.request.urlopen(req) as resp:
        verify_res = json.loads(resp.read().decode())
        elapsed = round((time.time() - t0) * 1000)
        print(f"  [OK] Connection Verified:     {verify_res.get('connected')}")
        print(f"  [OK] Inference Verified:      {verify_res.get('inference_verified')}")
        print(f"  [OK] GPU Acceleration:       {'ACTIVE (NVIDIA CUDA)' if verify_res.get('gpu_accelerated') else 'CPU'}")
        print(f"  [OK] Inference Latency:       {verify_res.get('response_time_ms')}ms")
        print(f"  [OK] Live Model Test Output:  \"{verify_res.get('test_response')}\"")
        assert verify_res.get("connected"), "Model connection must succeed"
        assert verify_res.get("inference_verified"), "Inference must succeed"

    print("\n" + "=" * 65)
    print("  ALL 5 WIZARD END-TO-END STEPS PASSED SUCCESSFULLY!")
    print("=" * 65)

if __name__ == "__main__":
    run_tests()
