import urllib.request
import json
import time
import shutil

print("Checking disk space before pull...")
c_usage = shutil.disk_usage("C:")
e_usage = shutil.disk_usage("E:")
print(f"C: drive free: {c_usage.free / (1024**3):.2f} GB")
print(f"E: drive free: {e_usage.free / (1024**3):.2f} GB")

tag = "qwen3:14b"
print(f"\nPulling {tag} via Ollama API (http://127.0.0.1:11434/api/pull)...")

req = urllib.request.Request(
    "http://127.0.0.1:11434/api/pull",
    data=json.dumps({"name": tag, "stream": True}).encode("utf-8"),
    headers={"Content-Type": "application/json"}
)

t0 = time.time()
last_report = 0

with urllib.request.urlopen(req, timeout=3600) as resp:
    for line in resp:
        if not line:
            continue
        try:
            status = json.loads(line.decode("utf-8"))
            st = status.get("status", "")
            completed = status.get("completed", 0)
            total = status.get("total", 0)
            now = time.time()
            if total > 0 and (now - last_report > 5 or completed == total):
                last_report = now
                pct = (completed / total) * 100
                completed_mb = completed / (1024 * 1024)
                total_mb = total / (1024 * 1024)
                elapsed = now - t0
                speed_mb = completed_mb / elapsed if elapsed > 0 else 0
                print(f"[{st}] {pct:.1f}% ({completed_mb:.1f} / {total_mb:.1f} MB) - Speed: {speed_mb:.2f} MB/s")
            elif total == 0:
                print(f"[{st}]")
        except Exception as e:
            print("Error parsing stream line:", e)

print(f"\nPull completed in {time.time() - t0:.1f}s")

