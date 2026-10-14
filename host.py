"""
CLANKER // HIGH-SPEED HOST ORCHESTRATOR
Fires up Ollama, Clanker Server, and Cloudflare HTTPS Tunnel in under 5-10 seconds.
Auto-detects live public URL, copies to clipboard, and opens browser.
"""
import os
import sys
import time
import re
import socket
import subprocess
import threading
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

def copy_to_clipboard(text: str):
    """Copy text to Windows clipboard instantly without external dependencies."""
    try:
        proc = subprocess.Popen(["clip"], stdin=subprocess.PIPE, shell=True)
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
    print("  ⚡ CLANKER // ULTRA-FAST LAUNCH ENGINE")
    print("=" * 66 + "\033[0m")
    return lan_ip

def main():
    start_time = time.time()
    lan_ip = print_banner()

    # 1. Parallel Launch: Ollama & Clanker
    ollama_was_running = is_port_open(11434)
    if not ollama_was_running:
        print("\033[93m[1/3] Launching Ollama daemon (RTX 5060 + Qwen3)...\033[0m")
        env = os.environ.copy()
        env["OLLAMA_MODELS"] = "E:\\OllamaModels"
        ollama_bin = "C:\\Users\\win10\\AppData\\Local\\Programs\\Ollama\\ollama.exe"
        cmd = [ollama_bin, "serve"] if Path(ollama_bin).exists() else ["ollama", "serve"]
        subprocess.Popen(
            cmd,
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

    # 2. Launch Cloudflare Tunnel
    print("\033[93m[3/3] Establishing global Cloudflare HTTPS tunnel...\033[0m")
    if not CLOUDFLARED.exists():
        print(f"\033[91m[ERROR] cloudflared not found at {CLOUDFLARED}\033[0m")
        sys.exit(1)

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

        # Copy to clipboard
        copy_to_clipboard(tunnel_url)

        print("\n\033[92m" + "✔ " * 30)
        print(f"  CLANKER IS LIVE! (Ready in {elapsed:.1f}s)")
        print("✔ " * 30 + "\033[0m\n")

        print(f"\033[96m🌐 PUBLIC HTTPS URL (ANYWHERE/PHONE):\033[0m")
        print(f"   \033[1;92m{tunnel_url}\033[0m")
        print(f"   \033[90m(✓ Copied to clipboard! Ready to paste)\033[0m\n")

        print(f"\033[94m📱 LOCAL WI-FI (PHONE ON SAME NETWORK):\033[0m")
        print(f"   http://{lan_ip}:7842\n")

        print(f"\033[94m💻 LOCAL PC DESKTOP:\033[0m")
        print(f"   http://localhost:7842\n")

        print("\033[90mPress Ctrl+C to stop the tunnel at any time.\033[0m")
        print("\033[96m" + "=" * 66 + "\033[0m\n")

        # Open browser in a detached thread so it doesn't block
        try:
            webbrowser.open(tunnel_url)
        except Exception:
            pass

        # Keep tunnel process alive in foreground
        try:
            cf_proc.wait()
        except KeyboardInterrupt:
            print("\nShutting down tunnel...")
            cf_proc.terminate()
    else:
        print(f"\033[91m[WARN] Cloudflare tunnel timed out after {elapsed:.1f}s.\033[0m")
        print(f"Local machine is ready at: http://localhost:7842")
        print(f"Local Wi-Fi is ready at: http://{lan_ip}:7842")

if __name__ == "__main__":
    main()
