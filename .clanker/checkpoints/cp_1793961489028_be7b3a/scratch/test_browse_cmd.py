import subprocess
import platform

def test():
    print("Testing PowerShell browse command execution...")
    # Test headless / non-blocking check
    cmd = [
        "powershell",
        "-NoProfile",
        "-Command",
        "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; Add-Type -AssemblyName System.Windows.Forms; 'Forms Ready'"
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=5)
    print("Output:", res.stdout.strip())
    print("Return code:", res.returncode)

if __name__ == "__main__":
    test()
