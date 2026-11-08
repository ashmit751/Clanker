import os
import sys
import subprocess
import json
import time
import uuid
import http.server
import threading
import urllib.request
from pathlib import Path

# ─── 1. In-process Responses Translation Bridge ─────────────────────────────
class BridgeHandler(http.server.BaseHTTPRequestHandler):
    ollama_port = 11434

    def log_message(self, format, *args):
        pass  # Silence standard HTTP logs

    def do_POST(self):
        length = int(self.headers.get('Content-Length', 0))
        body = self.rfile.read(length)

        req = urllib.request.Request(
            f"http://127.0.0.1:{self.ollama_port}{self.path}",
            data=body,
            headers={"Content-Type": "application/json"}
        )

        try:
            with urllib.request.urlopen(req, timeout=180) as resp:
                self.send_response(resp.status)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Cache-Control", "no-cache")
                self.send_header("Connection", "keep-alive")
                self.end_headers()

                accumulated_text = []

                for line in resp:
                    line_str = line.decode("utf-8")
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
                                if full_text.startswith("{") and '"name"' in full_text and '"arguments"' in full_text:
                                    try:
                                        parsed = json.loads(full_text)
                                        name = parsed.get("name")
                                        args = parsed.get("arguments")
                                        args_str = json.dumps(args) if isinstance(args, dict) else str(args)
                                        call_id = f"call_{uuid.uuid4().hex[:12]}"
                                        d["item"] = {
                                            "type": "function_call",
                                            "name": name,
                                            "call_id": call_id,
                                            "arguments": args_str,
                                            "id": d.get("item", {}).get("id", f"fc_{uuid.uuid4().hex[:8]}")
                                        }
                                        print(f"  [Bridge] Dispatched tool call to Codex: {name}({args_str[:80]}...)")
                                    except Exception:
                                        pass

                            elif t == "response.completed":
                                full_text = "".join(accumulated_text).strip()
                                if full_text.startswith("{") and '"name"' in full_text and '"arguments"' in full_text:
                                    try:
                                        parsed = json.loads(full_text)
                                        name = parsed.get("name")
                                        args = parsed.get("arguments")
                                        args_str = json.dumps(args) if isinstance(args, dict) else str(args)
                                        call_id = f"call_{uuid.uuid4().hex[:12]}"
                                        d["response"]["output"] = [
                                            {
                                                "type": "function_call",
                                                "name": name,
                                                "call_id": call_id,
                                                "arguments": args_str,
                                                "id": f"fc_{uuid.uuid4().hex[:8]}"
                                            }
                                        ]
                                    except Exception:
                                        pass

                            data_str = json.dumps(d)
                            line_str = f"data: {data_str}\n"
                        except Exception:
                            pass

                    self.wfile.write(line_str.encode("utf-8"))
                    self.wfile.flush()

        except Exception as e:
            print("Bridge POST error:", e)
            self.send_response(500)
            self.end_headers()

    def do_GET(self):
        req = urllib.request.Request(f"http://127.0.0.1:{self.ollama_port}{self.path}")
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


def start_bridge(port=11455):
    server = http.server.ThreadingHTTPServer(('127.0.0.1', port), BridgeHandler)
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    print(f"Bridge server started on port {port}")
    return server

# ─── 2. Run Acceptance Test ────────────────────────────────────────────────
def run_test():
    bridge = start_bridge(port=11455)
    sandbox_dir = Path(r"C:\Users\win10\Documents\GitHub\clanker-agent-sandbox").resolve()
    index_html = sandbox_dir / "index.html"
    
    print(f"\nTarget sandbox: {sandbox_dir}")
    print(f"Index.html exists: {index_html.exists()}")
    content_before = index_html.read_text(encoding="utf-8")
    
    instruction = (
        "Change the main homepage heading in index.html to 'Clanker IDE is finally working', "
        "add a short subtitle underneath, and improve the page styling without replacing the existing project."
    )
    
    env = os.environ.copy()
    env["CODEX_OSS_BASE_URL"] = "http://127.0.0.1:11455/v1"
    
    cmd = [
        r"C:\Users\win10\AppData\Roaming\npm\codex.cmd",
        "exec",
        "--oss",
        "--local-provider", "ollama",
        "-m", "qwen2.5-coder:7b",
        "--cd", str(sandbox_dir),
        "--dangerously-bypass-approvals-and-sandbox",
        "--skip-git-repo-check",
        "--json",
        instruction,
    ]
    
    print("\nExecuting Codex CLI on sandbox...")
    t0 = time.time()
    proc = subprocess.Popen(
        cmd,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace"
    )
    
    stdout, stderr = proc.communicate(timeout=300)
    print(f"Codex finished with code {proc.returncode} in {time.time()-t0:.2f}s")
    
    commands = []
    messages = []
    for line in stdout.splitlines():
        line = line.strip()
        if line.startswith("{"):
            try:
                ev = json.loads(line)
                if ev.get("type") == "item.completed":
                    item = ev.get("item", {})
                    itype = item.get("type")
                    if itype == "command_execution":
                        cmd_str = item.get("command")
                        code = item.get("exit_code")
                        commands.append((cmd_str, code))
                        print(f"  [Command Executed]: {cmd_str[:80]} -> exit {code}")
                    elif itype == "agent_message":
                        txt = item.get("text", "")
                        messages.append(txt)
                        print(f"  [Agent Message]: {txt[:120]}")
            except Exception:
                pass
                
    content_after = index_html.read_text(encoding="utf-8")
    modified = (content_before != content_after)
    has_target_heading = "Clanker IDE is finally working" in content_after
    
    print(f"\n=== RESULTS ===")
    print(f"File modified: {modified}")
    print(f"Contains target heading ('Clanker IDE is finally working'): {has_target_heading}")
    
    # Check git diff
    diff_res = subprocess.run(
        ["git", "diff", "--stat"],
        cwd=str(sandbox_dir),
        capture_output=True,
        text=True
    )
    print("Git diff summary:")
    print(diff_res.stdout)
    
    if has_target_heading:
        print("SUCCESS! Codex autonomously modified the sandbox project files!")
    else:
        print("Notice: Heading not found yet. Content sample:\n", content_after[:400])

if __name__ == "__main__":
    run_test()
