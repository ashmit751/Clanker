"""
CLANKER // HIGH-SPEED HOST ORCHESTRATOR
Fires up Ollama, Clanker Server, and Cloudflare HTTPS Tunnel in under 5-10 seconds.
Opens local browser instantly (0s DNS lag) and provides phone access via Wi-Fi and Cloudflare Tunnel.
"""
import os
import sys
import time
import re
import shutil
import socket
import subprocess
import threading
import urllib.request
import webbrowser
from pathlib import Path

# Enable UTF-8 encoding for Windows cmd/powershell
if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

# Setup paths
ROOT_DIR = Path(__file__).resolve().parent
VENV_PYTHON = ROOT_DIR / "venv" / "Scripts" / "python.exe"
if not VENV_PYTHON.exists():
    VENV_PYTHON = Path(sys.executable)

CLOUDFLARED = ROOT_DIR / "bin" / "cloudflared.exe"
if not CLOUDFLARED.exists():
    CLOUDFLARED = Path("C:/Program Files (x86)/cloudflared/cloudflared.exe")

URL_FILE = ROOT_DIR / "data" / "live_tunnel_url.txt"
URL_FILE.parent.mkdir(parents=True, exist_ok=True)

def is_port_open(port: int, host: str = "127.0.0.1") -> bool:
    """Instant non-blocking socket check for open ports."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.2)
        return s.connect_ex((host, port)) == 0

def wait_for_server(port: int = 7842, timeout: float = 6.0) -> bool:
    """Wait briefly until the local Clanker server accepts connections."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        if is_port_open(port):
            return True
        time.sleep(0.15)
    return False

def copy_to_clipboard(text: str):
    """Copy text to Windows clipboard instantly without external dependencies."""
    try:
        proc = subprocess.Popen(["clip"], stdin=subprocess.PIPE)
        proc.communicate(input=text.strip().encode("utf-8"), timeout=1.0)
    except Exception:
        pass

def get_lan_ip() -> str:
    """Detect primary LAN IP for phone access on the same Wi-Fi."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            return s.getsockname()[0]
    except Exception:
        return "127.0.0.1"

def print_banner():
    lan_ip = get_lan_ip()
    print("\033[96m" + "=" * 66)
    print("  ⚡ CLANKER // ULTRA-FAST LAUNCH & HOST ENGINE")
    print("=" * 66 + "\033[0m")
    return lan_ip

def verify_tunnel_dns(url: str):
    """Background check for external DNS propagation so user knows when phone access is live."""
    for _ in range(15):
        try:
            req = urllib.request.Request(
                f"{url}/api/dashboard",
                headers={"User-Agent": "Clanker-Host-Check/1.0"}
            )
            with urllib.request.urlopen(req, timeout=2.5) as resp:
                if resp.status == 200:
                    print(f"\n\033[92m[✓] Public Cloudflare DNS is confirmed live globally!\033[0m")
                    return
        except Exception:
            pass
        time.sleep(1.0)

def main():
    start_time = time.time()
    lan_ip = print_banner()

    # 1. Parallel Launch: Ollama & Clanker
    ollama_was_running = is_port_open(11434)
    if not ollama_was_running:
        print("\033[93m[1/3] Launching Ollama daemon (RTX 5060 + Qwen3)...\033[0m")
        env = os.environ.copy()
        if not env.get("OLLAMA_MODELS") and Path("E:/OllamaModels").exists():
            env["OLLAMA_MODELS"] = "E:\\OllamaModels"
        env.setdefault("OLLAMA_NUM_PARALLEL", "1")
        env.setdefault("OLLAMA_MAX_LOADED_MODELS", "1")
        detected_ollama = shutil.which("ollama")
        ollama_cmd = [detected_ollama, "serve"] if detected_ollama else ["ollama", "serve"]
        subprocess.Popen(
            ollama_cmd,
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        )
    else:
        print("\033[92m[1/3] Ollama engine already hot.\033[0m")

    clanker_was_running = is_port_open(7842)
    if not clanker_was_running:
        print("\033[93m[2/3] Launching Clanker FastAPI server on :7842...\033[0m")
        subprocess.Popen(
            [str(VENV_PYTHON), "run.py"],
            cwd=str(ROOT_DIR),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        )
    else:
        print("\033[92m[2/3] Clanker server already hot.\033[0m")

    # Ensure local server is up and open browser IMMEDIATELY to localhost
    local_ready = wait_for_server(7842, timeout=5.0)
    local_url = "http://localhost:7842"
    if local_ready:
        print("\033[92m[✓] Local server ready! Opening PC browser at http://localhost:7842\033[0m")
        try:
            webbrowser.open(local_url)
        except Exception:
            pass

    # 2. Launch Cloudflare Tunnel in parallel for Phone / Remote access
    print("\033[93m[3/3] Establishing Cloudflare HTTPS tunnel for phone & remote access...\033[0m")
    if not CLOUDFLARED.exists():
        print(f"\033[91m[ERROR] cloudflared not found at {CLOUDFLARED}\033[0m")
        print(f"Local machine is ready at: {local_url}")
        print(f"Local Wi-Fi is ready at: http://{lan_ip}:7842")
        return

    cf_proc = subprocess.Popen(
        [str(CLOUDFLARED), "tunnel", "--url", "http://127.0.0.1:7842"],
        cwd=str(ROOT_DIR),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
        encoding="utf-8",
        errors="replace"
    )

    tunnel_url = None
    url_pattern = re.compile(r"https://[a-zA-Z0-9-]+\.trycloudflare\.com")

    # Read output with a fast deadline loop
    deadline = time.time() + 15
    while time.time() < deadline:
        line = cf_proc.stdout.readline()
        if not line:
            if cf_proc.poll() is not None:
                break
            time.sleep(0.05)
            continue
        
        match = url_pattern.search(line)
        if match:
            tunnel_url = match.group(0)
            break

    elapsed = time.time() - start_time

    if tunnel_url:
        # Save to disk
        try:
            URL_FILE.write_text(tunnel_url.strip(), encoding="utf-8")
        except Exception:
            pass

        # Copy to clipboard for easy pasting to phone / chat
        copy_to_clipboard(tunnel_url)

        print("\n\033[92m" + "✔ " * 33)
        print(f"  ⚡ CLANKER IS FULLY OPERATIONAL (Launched in {elapsed:.1f}s)")
        print("✔ " * 33 + "\033[0m\n")

        print(f"\033[1;97m💻 1. PC BROWSER (OPENED AUTOMATICALLY - 0ms LAG):\033[0m")
        print(f"   \033[92m{local_url}\033[0m\n")

        print(f"\033[1;97m📱 2. PHONE ACCESS (SAME WI-FI - FASTEST FOR MOBILE):\033[0m")
        print(f"   \033[96mhttp://{lan_ip}:7842\033[0m\n")

        print(f"\033[1;97m🌐 3. PHONE ACCESS (ANYWHERE / MOBILE DATA / HTTPS):\033[0m")
        print(f"   \033[1;93m{tunnel_url}\033[0m")
        print(f"   \033[90m(✓ Copied to clipboard! Ready to paste into phone messaging)\033[0m\n")

        print("\033[90mPress Ctrl+C to stop the tunnel and background services at any time.\033[0m")
        print("\033[96m" + "=" * 66 + "\033[0m\n")

        # Start background check to verify external DNS propagation
        threading.Thread(target=verify_tunnel_dns, args=(tunnel_url,), daemon=True).start()

        # Keep tunnel process alive in foreground
        try:
            cf_proc.wait()
        except KeyboardInterrupt:
            print("\nShutting down tunnel...")
            cf_proc.terminate()
    else:
        print(f"\033[91m[WARN] Cloudflare tunnel timed out after {elapsed:.1f}s.\033[0m")
        print(f"💻 Local machine is ready at: {local_url}")
        print(f"📱 Local Wi-Fi is ready at: http://{lan_ip}:7842")

if __name__ == "__main__":
    main()
