import os
import http.server
import socketserver
import urllib.request
import threading
import subprocess
import shutil
import tempfile
import time
from pathlib import Path

# Simple HTTP reverse proxy from port 1234 to 8080
class ProxyHandler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self._proxy()
    def do_POST(self):
        self._proxy()
    def _proxy(self):
        target_url = f"http://127.0.0.1:8080{self.path}"
        length = int(self.headers.get('Content-Length', 0))
        body = self.rfile.read(length) if length > 0 else None
        headers = {k: v for k, v in self.headers.items() if k.lower() not in ('host', 'content-length')}
        headers['Content-Type'] = self.headers.get('Content-Type', 'application/json')
        
        try:
            req = urllib.request.Request(target_url, data=body, headers=headers, method=self.command)
            with urllib.request.urlopen(req, timeout=120) as resp:
                self.send_response(resp.status)
                for k, v in resp.headers.items():
                    if k.lower() not in ('transfer-encoding', 'content-length'):
                        self.send_header(k, v)
                resp_bytes = resp.read()
                self.send_header('Content-Length', str(len(resp_bytes)))
                self.end_headers()
                self.wfile.write(resp_bytes)
        except urllib.error.HTTPError as e:
            self.send_response(e.code)
            self.end_headers()
            self.wfile.write(e.read())
        except Exception as e:
            self.send_response(500)
            self.end_headers()
            self.wfile.write(str(e).encode())

# Start proxy in thread
socketserver.TCPServer.allow_reuse_address = True
httpd = socketserver.TCPServer(("127.0.0.1", 1234), ProxyHandler)
t = threading.Thread(target=httpd.serve_forever, daemon=True)
t.start()
print("Proxy listening on port 1234 -> 8080")

time.sleep(1)

with tempfile.TemporaryDirectory() as tmpdir:
    test_file = Path(tmpdir) / "sample.txt"
    test_file.write_text("Hello Clanker and Bonsai", encoding="utf-8")
    
    codex_bin = shutil.which("codex") or r"C:\Users\win10\AppData\Roaming\npm\codex.cmd"
    cmd = [
        codex_bin,
        "exec",
        "--oss",
        "--local-provider", "lmstudio",
        "-m", "Bonsai-2-27B",
        "--cd", str(tmpdir),
        "--skip-git-repo-check",
        "--json",
        "Inspect sample.txt and report its contents."
    ]
    
    print("Testing Codex CLI via local-provider lmstudio (port 1234)...")
    res = subprocess.run(cmd, capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=40)
    print("EXIT CODE:", res.returncode)
    print("STDOUT:", res.stdout[:1500])
    print("STDERR:", res.stderr[:1000])

httpd.shutdown()

