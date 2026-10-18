import urllib.request
import json
import asyncio
import websockets

async def test():
    # 1. Create session
    req = urllib.request.Request(
        'http://127.0.0.1:7842/api/workspace/terminal/session/create',
        data=json.dumps({'shell': 'powershell'}).encode('utf-8'),
        headers={'Content-Type': 'application/json'},
        method='POST'
    )
    with urllib.request.urlopen(req) as resp:
        sess = json.loads(resp.read().decode('utf-8'))
    sid = sess['session_id']
    print(f"Created session: {sid}")

    # 2. Connect websocket
    uri = f"ws://127.0.0.1:7842/api/workspace/terminal/session/{sid}/ws"
    async with websockets.connect(uri) as ws:
        # Read initial prompt
        initial = await asyncio.wait_for(ws.recv(), timeout=5.0)
        print("Received initial output chunk:", repr(initial[:60]))

        # Send virtual output via backend terminal service
        from app.services.terminal_service import terminal_service
        terminal_service.broadcast_virtual_output("\r\n\x1b[36m◈ [CLANKER AGENT] $ test virtual banner\x1b[0m\r\n")

        # Read virtual output from websocket
        virt_msg = await asyncio.wait_for(ws.recv(), timeout=3.0)
        print("Received virtual output over ws:", virt_msg)
        parsed = json.loads(virt_msg)
        assert parsed["type"] == "output"
        assert "[CLANKER AGENT]" in parsed["data"]
        print("Virtual output successfully routed to xterm.js without touching PowerShell stdin!")

    # 3. Clean up
    req_del = urllib.request.Request(f'http://127.0.0.1:7842/api/workspace/terminal/session/{sid}', method='DELETE')
    with urllib.request.urlopen(req_del) as resp:
        print("Cleanup:", resp.read().decode('utf-8'))

if __name__ == "__main__":
    asyncio.run(test())
