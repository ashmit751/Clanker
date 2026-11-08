import http.server
import urllib.request
import json
import re
import uuid

class BridgeHandler(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        length = int(self.headers.get('Content-Length', 0))
        body = self.rfile.read(length)

        # Forward request to Ollama at 11434
        req = urllib.request.Request(
            f"http://127.0.0.1:11434{self.path}",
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

                # Read lines and parse text chunks
                accumulated_text = []
                current_event = None

                for line in resp:
                    line_str = line.decode("utf-8")
                    stripped = line_str.strip()

                    if stripped.startswith("event: "):
                        current_event = stripped[7:].strip()
                    elif stripped.startswith("data: "):
                        data_str = stripped[6:].strip()
                        try:
                            d = json.loads(data_str)
                            t = d.get("type", "")
                            
                            # Capture delta text
                            if t == "response.output_text.delta":
                                delta = d.get("delta", "")
                                accumulated_text.append(delta)
                            
                            elif t == "response.output_item.done":
                                full_text = "".join(accumulated_text).strip()
                                # Check if full_text is a JSON tool call
                                if full_text.startswith("{") and '"name"' in full_text and '"arguments"' in full_text:
                                    try:
                                        parsed = json.loads(full_text)
                                        name = parsed.get("name")
                                        args = parsed.get("arguments")
                                        args_str = json.dumps(args) if isinstance(args, dict) else str(args)
                                        call_id = f"call_{uuid.uuid4().hex[:12]}"

                                        # Replace item with function_call item
                                        d["item"] = {
                                            "type": "function_call",
                                            "name": name,
                                            "call_id": call_id,
                                            "arguments": args_str,
                                            "id": d.get("item", {}).get("id", f"fc_{uuid.uuid4().hex[:8]}")
                                        }
                                        print(f"--> Transformed tool call to Codex: {name}({args_str[:60]}...)")
                                    except Exception as ex:
                                        print("Could not parse tool call:", ex)
                            
                            elif t == "response.completed":
                                # Also fix output in response.completed if needed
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
            print("Proxy forward error:", e)
            self.send_response(500)
            self.end_headers()

    def do_GET(self):
        req = urllib.request.Request(f"http://127.0.0.1:11434{self.path}")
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

def run():
    server = http.server.ThreadingHTTPServer(('127.0.0.1', 11460), BridgeHandler)
    print("Bridge proxy running on http://127.0.0.1:11460...")
    server.serve_forever()

if __name__ == "__main__":
    run()

