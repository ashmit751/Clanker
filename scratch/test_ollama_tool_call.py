import urllib.request
import json

payload = {
    "model": "qwen2.5-coder:7b",
    "messages": [
        {"role": "user", "content": "What files are in the current directory?"}
    ],
    "tools": [
        {
            "type": "function",
            "function": {
                "name": "exec_command",
                "description": "Execute a shell command",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "cmd": {"type": "string", "description": "The command to run"}
                    },
                    "required": ["cmd"]
                }
            }
        }
    ],
    "stream": False
}

req = urllib.request.Request(
    "http://127.0.0.1:11434/v1/chat/completions",
    data=json.dumps(payload).encode("utf-8"),
    headers={"Content-Type": "application/json"}
)

try:
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = json.loads(resp.read().decode("utf-8"))
        print(json.dumps(data, indent=2))
except Exception as e:
    print("Error:", e)

