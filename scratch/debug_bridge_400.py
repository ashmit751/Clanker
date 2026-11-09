import http.server
import urllib.request
import urllib.error
import json
import uuid
import re
import os
import subprocess
import threading
from pathlib import Path

def parse_tool_call_flexible(text: str):
    text = text.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].startswith("```"):
            lines = lines[:-1]
        text = "\n".join(lines).strip()

    try:
        data = json.loads(text)
        if isinstance(data, dict) and "name" in data:
            args = data.get("arguments", {})
            return data["name"], json.dumps(args) if isinstance(args, dict) else str(args)
    except Exception:
        pass

    name_m = re.search(r'"name"\s*:\s*"([^"]+)"', text)
    if not name_m:
        return None, None
    name = name_m.group(1)

    args_m = re.search(r'"arguments"\s*:\s*(\{.*\})', text, re.DOTALL)
    if args_m:
        raw_args = args_m.group(1)
        try:
            parsed_args = json.loads(raw_args)
            return name, json.dumps(parsed_args)
        except Exception:
            cmd_m = re.search(r'"cmd"\s*:\s*"((?:\\.|[^"\\])*)"', raw_args)
            if cmd_m:
                return name, json.dumps({"cmd": cmd_m.group(1)})
            return name, raw_args

    return None, None


class DebugBridge(http.server.BaseHTTPRequestHandler):
    ollama_base = "http://127.0.0.1:11434"

    def log_message(self, format, *args):
        pass

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(length)

        try:
            req_data = json.loads(body.decode("utf-8"))
            print(f"\n--- [DEBUG BRIDGE POST {self.path}] ---")
            print("Model:", req_data.get("model"))
            inputs = req_data.get("input", [])
            print(f"Input items count: {len(inputs)}")
            for idx, item in enumerate(inputs[-3:]):
                print(f"  item[-{3-idx}]: type={item.get('type')}, role={item.get('role')}, name={item.get('name')}, call_id={item.get('call_id')}")
        except Exception:
            pass

        target_url = f"{self.ollama_base}{self.path}"
        req = urllib.request.Request(
            target_url,
            data=body,
            headers={"Content-Type": "application/json"}
        )

        try:
            with urllib.request.urlopen(req, timeout=120) as resp:
                self.send_response(resp.status)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Cache-Control", "no-cache")
                self.send_header("Connection", "keep-alive")
                self.end_headers()

                accumulated_text = []
                for line in resp:
                    line_str = line.decode("utf-8", errors="replace")
                    stripped = line_str.strip()

                    if stripped.startswith("data: "):
                        data_str = stripped[6:].strip()
                        try:
                            d = json.loads(data_str)
                            t = d.get("type", "")

                            if t == "response.output_text.delta":
                                delta = d.get("delta", "")
                                accumulated_text.append(delta)

                            elif t == "response.output_item.done":
                                full_text = "".join(accumulated_text).strip()
                                name, args_str = parse_tool_call_flexible(full_text)
                                if name and args_str:
                                    call_id = f"call_{uuid.uuid4().hex[:12]}"
                                    d["item"] = {
                                        "type": "function_call",
                                        "name": name,
                                        "call_id": call_id,
                                        "arguments": args_str,
                                        "id": d.get("item", {}).get("id", f"fc_{uuid.uuid4().hex[:8]}"),
                                    }
                                    print(f"  [Transformed to function_call]: {name} call_id={call_id}")

                            elif t == "response.completed":
                                full_text = "".join(accumulated_text).strip()
                                name, args_str = parse_tool_call_flexible(full_text)
                                if name and args_str:
                                    call_id = f"call_{uuid.uuid4().hex[:12]}"
                                    d.setdefault("response", {})["output"] = [
                                        {
                                            "type": "function_call",
                                            "name": name,
                                            "call_id": call_id,
                                            "arguments": args_str,
                                            "id": f"fc_{uuid.uuid4().hex[:8]}",
                                        }
                                    ]

                            data_str = json.dumps(d)
                            line_str = f"data: {data_str}\n"
                        except Exception as ex:
                            print("Parse line ex:", ex)

                    self.wfile.write(line_str.encode("utf-8"))
                    self.wfile.flush()

        except urllib.error.HTTPError as he:
            err_text = he.read().decode("utf-8", errors="replace")
            print(f"!!! [OLLAMA HTTP ERROR {he.code}]: {err_text}")
            self.send_response(he.code)
            self.end_headers()
            self.wfile.write(err_text.encode("utf-8"))
        except Exception as e:
            print("Proxy exception:", e)
            self.send_response(500)
            self.end_headers()

    def do_GET(self):
        target_url = f"{self.ollama_base}{self.path}"
        req = urllib.request.Request(target_url)
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                data = resp.read()
                self.send_response(resp.status)
                for k, v in resp.headers.items():
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(data)
        except Exception as e:
            self.send_response(500)
            self.end_headers()

server = http.server.ThreadingHTTPServer(("127.0.0.1", 11470), DebugBridge)
threading.Thread(target=server.serve_forever, daemon=True).start()
print("Debug bridge running on 11470")

env = os.environ.copy()
env["CODEX_OSS_BASE_URL"] = "http://127.0.0.1:11470/v1"

cmd = [
    r"C:\Users\win10\AppData\Roaming\npm\codex.cmd",
    "exec",
    "--oss",
    "--local-provider", "ollama",
    "-m", "qwen2.5-coder:7b",
    "--cd", r"C:\Users\win10\Documents\GitHub\clanker-agent-sandbox",
    "--dangerously-bypass-approvals-and-sandbox",
    "--skip-git-repo-check",
    "--json",
    "In style.css, append .subtitle { color: #00f0ff; }"
]

proc = subprocess.run(cmd, env=env, capture_output=True, text=True)
print("\nCodex Return Code:", proc.returncode)
print("Codex stdout last 10 lines:")
for l in proc.stdout.splitlines()[-10:]:
    print(" ", l)

