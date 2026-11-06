import json
import time
import urllib.request
import subprocess

TASKS = [
    {
        "name": "Instruction Following",
        "prompt": "Explain the difference between asynchronous I/O and multithreading in exactly 3 concise bullet points with no intro or outro text."
    },
    {
        "name": "Coding Implementation",
        "prompt": "Write a Python function `find_longest_subsequence(a: list[int], b: list[int]) -> list[int]` that finds the longest common subsequence of two integer lists. Include docstring and type hints."
    },
    {
        "name": "Multi-Step Logic",
        "prompt": "A train leaves Station A at 60 mph heading to B. Another train leaves Station B towards A at 90 mph on the same 300-mile track at the same time. After 1 hour, the second train slows to 60 mph. How many hours after the start do they meet?"
    }
]

def get_gpu_vram():
    try:
        res = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.used,memory.total", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, check=False
        )
        if res.returncode == 0:
            used, total = res.stdout.strip().split(",")
            return int(used.strip()), int(total.strip())
    except Exception:
        pass
    return 0, 0

print("=== BENCHMARKING BONSAI 2 27B ===")
vram_used, vram_total = get_gpu_vram()
print(f"Peak VRAM: {vram_used} MB / {vram_total} MB")

results = []
for task in TASKS:
    print(f"\n--- Running: {task['name']} ---")
    payload = {
        "model": "Bonsai-2-27B",
        "messages": [{"role": "user", "content": task["prompt"]}],
        "stream": True,
        "temperature": 0.7,
        "max_tokens": 512
    }
    
    t0 = time.time()
    first_token_time = None
    chunks = 0
    reasoning = []
    content = []
    
    req = urllib.request.Request(
        "http://127.0.0.1:8080/v1/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"}
    )
    
    with urllib.request.urlopen(req, timeout=180) as resp:
        for line in resp:
            line = line.decode("utf-8").strip()
            if not line or not line.startswith("data: "):
                continue
            data_str = line[6:]
            if data_str == "[DONE]":
                break
            chunk = json.loads(data_str)
            delta = chunk["choices"][0]["delta"]
            if first_token_time is None:
                first_token_time = time.time() - t0
            r = delta.get("reasoning_content", "")
            c = delta.get("content", "")
            if r:
                reasoning.append(r)
            if c:
                content.append(c)
            chunks += 1
            
    total_time = time.time() - t0
    tps = round(chunks / total_time, 2) if total_time > 0 else 0
    
    res = {
        "task": task["name"],
        "ttft": round(first_token_time or 0, 2),
        "total_time": round(total_time, 2),
        "chunks": chunks,
        "tps": tps,
        "reasoning": "".join(reasoning),
        "content": "".join(content)
    }
    results.append(res)
    print(f"TTFT: {res['ttft']}s | Total: {res['total_time']}s | Chunks: {chunks} | Gen Speed: ~{tps} t/s")
    print(f"Response Preview:\n{res['content'][:250]}...")

with open("scratch/bonsai_results.json", "w", encoding="utf-8") as f:
    json.dump(results, f, indent=2)
print("\nBonsai benchmark saved to scratch/bonsai_results.json")

