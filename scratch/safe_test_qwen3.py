import time
import json
import subprocess
import urllib.request
import psutil

def get_gpu_metrics():
    """Query nvidia-smi for VRAM usage and GPU temperature."""
    try:
        res = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.used,memory.total,temperature.gpu,utilization.gpu", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, check=False
        )
        if res.returncode == 0:
            parts = [p.strip() for p in res.stdout.strip().split(",")]
            return {
                "vram_used_mb": int(parts[0]),
                "vram_total_mb": int(parts[1]),
                "gpu_temp_c": int(parts[2]),
                "gpu_util_pct": int(parts[3])
            }
    except Exception as e:
        print("GPU query error:", e)
    return {"vram_used_mb": 0, "vram_total_mb": 0, "gpu_temp_c": 0, "gpu_util_pct": 0}

def get_host_ram():
    """Query system RAM usage via psutil."""
    vm = psutil.virtual_memory()
    return {
        "ram_used_gb": round((vm.total - vm.available) / (1024**3), 2),
        "ram_total_gb": round(vm.total / (1024**3), 2),
        "ram_available_gb": round(vm.available / (1024**3), 2),
        "ram_percent": vm.percent
    }

def run_safe_test(model_name="qwen3:14b", prompt="Explain the concept of recursion in computer science in two concise sentences."):
    print(f"=== SAFE TESTING {model_name} ===")
    
    # 1. Baseline metrics
    ram_before = get_host_ram()
    gpu_before = get_gpu_metrics()
    print(f"[Baseline] RAM: {ram_before['ram_used_gb']}/{ram_before['ram_total_gb']} GB ({ram_before['ram_percent']}%) | VRAM: {gpu_before['vram_used_mb']}/{gpu_before['vram_total_mb']} MB | GPU Temp: {gpu_before['gpu_temp_c']}C")
    
    # Check if GPU has enough free VRAM (>5GB free)
    free_vram = gpu_before["vram_total_mb"] - gpu_before["vram_used_mb"]
    if free_vram < 4000:
        raise RuntimeError(f"Insufficient VRAM for test: only {free_vram} MB free. Please stop competing GPU processes.")

    # 2. Prepare payload with conservative 2K context window
    payload = {
        "model": model_name,
        "messages": [{"role": "user", "content": prompt}],
        "stream": True,
        "options": {
            "num_ctx": 2048,
            "temperature": 0.7,
            "num_predict": 256
        }
    }
    
    req = urllib.request.Request(
        "http://127.0.0.1:11434/api/chat",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"}
    )
    
    t0 = time.time()
    first_token_time = None
    chunks = 0
    content = []
    peak_vram = gpu_before["vram_used_mb"]
    peak_ram = ram_before["ram_used_gb"]
    peak_temp = gpu_before["gpu_temp_c"]
    
    print("\nSending inference request (2K context)...")
    with urllib.request.urlopen(req, timeout=180) as resp:
        for line in resp:
            line = line.decode("utf-8").strip()
            if not line:
                continue
            chunk = json.loads(line)
            if first_token_time is None:
                first_token_time = time.time() - t0
                print(f"Time to first token (including model load): {first_token_time:.2f}s")
            
            msg = chunk.get("message", {})
            thinking_chunk = msg.get("thinking") or ""
            content_chunk = msg.get("content") or ""
            
            if thinking_chunk:
                content.append(f"<think>{thinking_chunk}</think>" if not content else thinking_chunk)
                chunks += 1
            if content_chunk:
                content.append(content_chunk)
                chunks += 1
            
            # Sample metrics periodically during generation
            if chunks % 10 == 0:
                gm = get_gpu_metrics()
                rm = get_host_ram()
                peak_vram = max(peak_vram, gm["vram_used_mb"])
                peak_temp = max(peak_temp, gm["gpu_temp_c"])
                peak_ram = max(peak_ram, rm["ram_used_gb"])
            
            if chunk.get("done"):
                break
                
    total_time = time.time() - t0
    tps = round(chunks / (total_time - (first_token_time or 0)), 2) if (total_time - (first_token_time or 0)) > 0 else 0
    
    ram_after = get_host_ram()
    gpu_after = get_gpu_metrics()
    peak_vram = max(peak_vram, gpu_after["vram_used_mb"])
    peak_ram = max(peak_ram, ram_after["ram_used_gb"])
    peak_temp = max(peak_temp, gpu_after["gpu_temp_c"])
    
    result_text = "".join(content)
    print("\n--- Inference Output ---")
    print(result_text)
    print("------------------------")
    print(f"Total time: {total_time:.2f}s | TTFT: {first_token_time:.2f}s | Output tokens: {chunks} | Gen Speed: ~{tps} t/s")
    print(f"Peak VRAM: {peak_vram} MB / {gpu_before['vram_total_mb']} MB")
    print(f"Peak RAM: {peak_ram} GB / {ram_before['ram_total_gb']} GB")
    print(f"Peak GPU Temp: {peak_temp}C")
    
    # Check Ollama runner offload from log
    print("\nInspecting Ollama daemon log for GPU layer offload...")
    try:
        with open(r"E:\OllamaModels\ollama_daemon.log", "r", encoding="utf-8", errors="ignore") as lf:
            lines = lf.readlines()[-40:]
            for l in lines:
                if any(k in l for k in ["offload", "CUDA", "runner", "layers", "model"]):
                    print("  >", l.strip())
    except Exception as e:
        print("  Could not read log:", e)
        
    # Unload model to release resources
    print("\nUnloading model to release memory...")
    try:
        unload_req = urllib.request.Request(
            "http://127.0.0.1:11434/api/generate",
            data=json.dumps({"model": model_name, "keep_alive": 0}).encode("utf-8"),
            headers={"Content-Type": "application/json"}
        )
        urllib.request.urlopen(unload_req, timeout=10)
        time.sleep(2)
        gpu_final = get_gpu_metrics()
        ram_final = get_host_ram()
        print(f"[Released] VRAM: {gpu_final['vram_used_mb']} MB | RAM: {ram_final['ram_used_gb']} GB")
    except Exception as e:
        print("Unload warning:", e)
        
    metrics = {
        "success": True,
        "model": model_name,
        "ttft": round(first_token_time or 0, 2),
        "total_time": round(total_time, 2),
        "chunks": chunks,
        "tps": tps,
        "peak_vram_mb": peak_vram,
        "peak_ram_gb": peak_ram,
        "peak_temp_c": peak_temp,
        "output": result_text
    }
    with open("scratch/qwen3_14b_test_results.json", "w", encoding="utf-8") as rf:
        json.dump(metrics, rf, indent=2)
    print("\nSaved metrics to scratch/qwen3_14b_test_results.json")
    return metrics

if __name__ == "__main__":
    run_safe_test()

