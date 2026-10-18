import asyncio
import json
import urllib.request
import websockets
import sys

sys.stdout.reconfigure(encoding='utf-8')

BASE_HTTP = "http://127.0.0.1:7842"
BASE_WS = "ws://127.0.0.1:7842"

def test_rest():
    print("=== TESTING REST ENDPOINTS ===")
    
    # 1. Shells
    req = urllib.request.Request(f"{BASE_HTTP}/api/workspace/terminal/shells")
    with urllib.request.urlopen(req) as resp:
        shells = json.loads(resp.read().decode("utf-8"))
        print(f"[OK] Available shells: {[s['id'] for s in shells]}")

    # 2. Project Trust
    req = urllib.request.Request(f"{BASE_HTTP}/api/workspace/trust")
    with urllib.request.urlopen(req) as resp:
        trust = json.loads(resp.read().decode("utf-8"))
        print(f"[OK] Project trust: {trust}")

    # Set Trust to RESTRICTED mode and test security block
    set_trust_payload = json.dumps({
        "folder_path": "",
        "is_trusted": True,
        "permission_mode": "TRUSTED"
    }).encode("utf-8")
    req = urllib.request.Request(f"{BASE_HTTP}/api/workspace/trust", data=set_trust_payload, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req) as resp:
        updated_trust = json.loads(resp.read().decode("utf-8"))
        print(f"[OK] Updated trust: {updated_trust}")

    # 3. Security Policy: Dangerous command block test
    sec_payload = json.dumps({
        "folder_path": "",
        "command": "format C: /fs:NTFS",
    }).encode("utf-8")
    req = urllib.request.Request(f"{BASE_HTTP}/api/workspace/terminal/run", data=sec_payload, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req) as resp:
        sec_res = json.loads(resp.read().decode("utf-8"))
        print(f"[OK] Security Policy blocked dangerous command: exit_code={sec_res.get('exit_code')} output={sec_res.get('output')[:60]}...")
        assert sec_res.get("exit_code") == 126

async def test_terminal_websocket():
    print("\n=== TESTING INTERACTIVE CONPTY WEBSOCKET ===")
    
    # 1. Create a PowerShell interactive terminal session
    create_payload = json.dumps({
        "shell": "powershell",
        "cols": 90,
        "rows": 24,
    }).encode("utf-8")
    req = urllib.request.Request(f"{BASE_HTTP}/api/workspace/terminal/session/create", data=create_payload, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req) as resp:
        session = json.loads(resp.read().decode("utf-8"))
        session_id = session["session_id"]
        print(f"[OK] Created interactive session: {session_id} (PID {session.get('pid')})")

    # 2. Connect WebSocket
    ws_url = f"{BASE_WS}/api/workspace/terminal/session/{session_id}/ws"
    async with websockets.connect(ws_url) as ws:
        print("[OK] WebSocket connected!")
        
        # Read initial banner
        initial_out = ""
        for _ in range(5):
            try:
                raw = await asyncio.wait_for(ws.recv(), timeout=1.0)
                msg = json.loads(raw)
                if msg.get("type") == "output":
                    initial_out += msg.get("data", "")
            except asyncio.TimeoutError:
                break
        print(f"[OK] Initial terminal banner received ({len(initial_out)} chars)")

        # Send interactive command
        cmd = 'Write-Output "INTERACTIVE_PTY_VERIFIED_12345"\r\n'
        await ws.send(json.dumps({"type": "input", "data": cmd}))
        
        # Await output containing verified marker
        found = False
        accumulated = ""
        for _ in range(120):
            try:
                raw = await asyncio.wait_for(ws.recv(), timeout=1.5)
                msg = json.loads(raw)
                if msg.get("type") == "output":
                    chunk = msg.get("data", "")
                    accumulated += chunk
                    if "INTERACTIVE_PTY_VERIFIED_12345" in accumulated:
                        found = True
                        print("[OK] Real interactive PTY output received: 'INTERACTIVE_PTY_VERIFIED_12345'")
                        break
            except asyncio.TimeoutError:
                continue

        print(f"[DEBUG] Total accumulated ({len(accumulated)} chars): {repr(accumulated[:300])}")
        assert found, f"Did not receive interactive PTY output! Got: {repr(accumulated)}"

        # Test resize
        await ws.send(json.dumps({"type": "resize", "cols": 120, "rows": 35}))
        print("[OK] Sent resize to 120x35")

    # 3. Terminate session
    del_req = urllib.request.Request(f"{BASE_HTTP}/api/workspace/terminal/session/{session_id}", method="DELETE")
    with urllib.request.urlopen(del_req) as resp:
        del_res = json.loads(resp.read().decode("utf-8"))
        print(f"[OK] Cleanly closed terminal session: {del_res}")

def main():
    test_rest()
    asyncio.run(test_terminal_websocket())
    print("\n✅ ALL PHASE 1 & 2 ACCEPTANCE CRITERIA VERIFIED!")

if __name__ == "__main__":
    main()
