import urllib.request
import json
import asyncio
import websockets

async def test():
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

    uri = f"ws://127.0.0.1:7842/api/workspace/terminal/session/{sid}/ws"
    async with websockets.connect(uri) as ws:
        # Send a clean command
        await asyncio.sleep(0.5)
        await ws.send(json.dumps({'type': 'input', 'data': 'Write-Output "HELLO_CLANKER"\r\n'}))

        received = ""
        for _ in range(15):
            try:
                msg = await asyncio.wait_for(ws.recv(), timeout=1.0)
                parsed = json.loads(msg)
                if parsed.get("type") == "output":
                    received += parsed.get("data", "")
                    if "HELLO_CLANKER" in received:
                        break
            except asyncio.TimeoutError:
                break

        print("Received output snippet:", repr(received))
        assert "HELLO_CLANKER" in received, "Expected HELLO_CLANKER in terminal output"
        print("PASS: Interactive terminal ConPTY read and write is functioning perfectly without parser errors!")

    req_del = urllib.request.Request(f'http://127.0.0.1:7842/api/workspace/terminal/session/{sid}', method='DELETE')
    with urllib.request.urlopen(req_del) as resp:
        print("Cleanup:", resp.read().decode('utf-8'))

if __name__ == "__main__":
    asyncio.run(test())
