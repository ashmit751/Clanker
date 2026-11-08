import urllib.request
import json

payload = {
    "model": "qwen2.5-coder:7b",
    "input": [
        {
            "role": "user",
            "content": [{"type": "input_text", "text": "Run a command to list files in the current directory."}]
        }
    ],
    "tools": [
        {
            "type": "function",
            "name": "exec_command",
            "description": "Runs a command in a PTY",
            "parameters": {
                "type": "object",
                "properties": {
                    "cmd": {"type": "string", "description": "Command to run"}
                },
                "required": ["cmd"]
            }
        }
    ],
    "stream": True
}

req = urllib.request.Request(
    "http://127.0.0.1:11434/v1/responses",
    data=json.dumps(payload).encode("utf-8"),
    headers={"Content-Type": "application/json"}
)

try:
    with urllib.request.urlopen(req, timeout=30) as resp:
        for line in resp:
            line = line.decode("utf-8").strip()
            if line:
                print(line)
except Exception as e:
    print("Error:", e)

