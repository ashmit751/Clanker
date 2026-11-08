import urllib.request
import re

for tag in ["14b", "14b-q4_K_M"]:
    url = f"https://ollama.com/library/qwen3:{tag}"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            html = resp.read().decode("utf-8")
            # find size and quantization
            size = re.findall(r'(\d+(\.\d+)?\s*(GB|MB))', html)
            print(f"Tag: qwen3:{tag}")
            for s in size[:5]:
                print(f"  Match: {s[0]}")
    except Exception as e:
        print(f"Error {tag}:", e)
