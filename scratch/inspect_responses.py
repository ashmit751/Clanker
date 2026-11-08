import http.server
import urllib.request
import json
import threading

class ProxyHandler(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        length = int(self.headers.get('Content-Length', 0))
        body = self.rfile.read(length)
        print("\n=== REQUEST TO /v1/responses ===")
        try:
            req_json = json.loads(body.decode('utf-8'))
            print("Model:", req_json.get("model"))
            print("Tools:", [t.get("name") or t.get("type") for t in req_json.get("tools", [])])
            print("Input:", json.dumps(req_json.get("input", req_json.get("messages", []))[:2], indent=2))
        except Exception as e:
            print("Raw body:", body[:500])

        # Forward to Ollama at 11434
        req = urllib.request.Request(
            f"http://127.0.0.1:11434{self.path}",
            data=body,
            headers={k: v for k, v in self.headers.items() if k.lower() not in ['host', 'content-length']}
        )
        try:
            with urllib.request.urlopen(req) as resp:
                resp_data = resp.read()
                print("\n=== RESPONSE FROM OLLAMA ===")
                print(resp_data.decode('utf-8', errors='replace')[:800])
                self.send_response(resp.status)
                for k, v in resp.headers.items():
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(resp_data)
        except Exception as e:
            print("Forward error:", e)
            self.send_response(500)
            self.end_headers()

    def do_GET(self):
        req = urllib.request.Request(f"http://127.0.0.1:11434{self.path}")
        try:
            with urllib.request.urlopen(req) as resp:
                resp_data = resp.read()
                self.send_response(resp.status)
                for k, v in resp.headers.items():
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(resp_data)
        except Exception as e:
            self.send_response(500)
            self.end_headers()

def run():
    server = http.server.ThreadingHTTPServer(('127.0.0.1', 11450), ProxyHandler)
    print("Proxy running on 11450...")
    server.serve_forever()

if __name__ == "__main__":
    run()

