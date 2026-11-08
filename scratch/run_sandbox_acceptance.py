import os
import sys
import subprocess
import json
import time
import uuid
import re
import http.server
import threading
import urllib.request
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

    # Regex extraction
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
                cmd_val = cmd_m.group(1)
                return name, json.dumps({"cmd": cmd_val})
            cmd_m2 = re.search(r'"cmd"\s*:\s*"(.*)"\s*\}?$', raw_args, re.DOTALL)
            if cmd_m2:
                cmd_val = cmd_m2.group(1).rstrip('"} \n\r')
                return name, json.dumps({"cmd": cmd_val})
            return name, raw_args

    return None, None


class BridgeHandler(http.server.BaseHTTPRequestHandler):
    ollama_port = 11434

    def log_message(self, format, *args):
        pass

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
                                name, args_str = parse_tool_call_flexible(full_text)
                                if name and args_str:
                                    call_id = f"call_{uuid.uuid4().hex[:12]}"
                                    d["item"] = {
                                        "type": "function_call",
                                        "name": name,
                                        "call_id": call_id,
                                        "arguments": args_str,
                                        "id": d.get("item", {}).get("id", f"fc_{uuid.uuid4().hex[:8]}")
                                    }
                                    print(f"  [Bridge Transformed] -> {name}({args_str[:70]}...)")

                            elif t == "response.completed":
                                full_text = "".join(accumulated_text).strip()
                                name, args_str = parse_tool_call_flexible(full_text)
                                if name and args_str:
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

                            data_str = json.dumps(d)
                            line_str = f"data: {data_str}\n"
                        except Exception as e:
                            print("Bridge line processing error:", e)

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


def start_bridge(port=11462):
    server = http.server.ThreadingHTTPServer(('127.0.0.1', port), BridgeHandler)
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    print(f"Bridge server running on port {port}")
    return server


def main():
    bridge = start_bridge(port=11462)
    sandbox_dir = Path(r"C:\Users\win10\Documents\GitHub\clanker-agent-sandbox").resolve()
    index_html = sandbox_dir / "index.html"
    style_css = sandbox_dir / "style.css"

    print("Sandbox Directory:", sandbox_dir)
    print("Initial index.html heading line:")
    for line in index_html.read_text(encoding="utf-8").splitlines():
        if "<h1" in line:
            print(" ", line)

    instruction = (
        "In index.html, replace the main <h1> heading with '<h1>Clanker IDE is finally working</h1>', "
        "and add '<p class=\"subtitle\">Autonomous AI development engine powered by Codex and Ollama</p>' directly below it. "
        "In style.css, add styling for .subtitle with font-size 1.2rem and color #88c0d0."
    )

    env = os.environ.copy()
    env["CODEX_OSS_BASE_URL"] = "http://127.0.0.1:11462/v1"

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

    print("\nExecuting Codex CLI...")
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

    stdout, stderr = proc.communicate(timeout=240)
    print(f"Finished with exit code {proc.returncode} in {time.time()-t0:.2f}s")

    for line in stdout.splitlines():
        line = line.strip()
        if line.startswith("{"):
            try:
                ev = json.loads(line)
                itype = ev.get("type")
                if itype == "item.completed":
                    item = ev.get("item", {})
                    t = item.get("type")
                    if t == "command_execution":
                        print(f"  [Command Executed]: {item.get('command')} -> exit {item.get('exit_code')}")
                    elif t == "file_change":
                        print(f"  [File Change]: {item}")
                    elif t == "agent_message":
                        print(f"  [Agent Message]: {item.get('text')}")
                elif itype == "turn.completed":
                    print("  [Turn Completed]")
            except Exception:
                pass

    print("\nVerifying index.html:")
    content = index_html.read_text(encoding="utf-8")
    for line in content.splitlines():
        if "Clanker IDE is finally working" in line or "subtitle" in line:
            print("  Found:", line)

    print("\nVerifying style.css:")
    css_content = style_css.read_text(encoding="utf-8")
    if ".subtitle" in css_content:
        print("  Found .subtitle in style.css!")

    diff = subprocess.run(["git", "diff"], cwd=str(sandbox_dir), capture_output=True, text=True)
    print("\nGit Diff:")
    print(diff.stdout[:1500])

if __name__ == "__main__":
    main()

