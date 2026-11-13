"""
Live Acceptance Verification Script for Clanker IDE Codex + ConPTY Terminal.
Verifies all 7 Acceptance Criteria against the live running server on port 7842.
"""
import sys
import json
import time
import asyncio
import urllib.request
import urllib.parse
from pathlib import Path

BASE_HTTP = "http://127.0.0.1:7842"
BASE_WS = "ws://127.0.0.1:7842"
SANDBOX_PATH = r"C:\Users\win10\Documents\GitHub\clanker-agent-sandbox"

def http_get(path):
    url = f"{BASE_HTTP}{path}"
    req = urllib.request.Request(url)
    with urllib.request.urlopen(req, timeout=15) as resp:
        return resp.status, resp.read().decode("utf-8")

def http_post(path, data):
    url = f"{BASE_HTTP}{path}"
    payload = json.dumps(data).encode("utf-8")
    req = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        return resp.status, json.loads(resp.read().decode("utf-8"))

def http_delete(path):
    url = f"{BASE_HTTP}{path}"
    req = urllib.request.Request(url, method="DELETE")
    with urllib.request.urlopen(req, timeout=15) as resp:
        return resp.status, json.loads(resp.read().decode("utf-8"))

async def test_terminal():
    print("\n--- 1. Testing Interactive ConPTY Terminal ---")
    import websockets
    # 1. Create session
    status, sess = http_post("/api/workspace/terminal/session/create", {
        "folder_path": SANDBOX_PATH,
        "shell": "powershell",
        "cols": 100,
        "rows": 30
    })
    assert status == 200, f"Failed to create terminal session: {status}"
    sid = sess["session_id"]
    print(f"  [+] Terminal session created: {sid} in {SANDBOX_PATH}")

    ws_url = f"{BASE_WS}/api/workspace/terminal/session/{sid}/ws"
    async with websockets.connect(ws_url) as ws:
        # Give ConPTY a second to boot prompt
        await asyncio.sleep(1.0)
        # Flush initial prompt
        initial_out = ""
        while True:
            try:
                msg = await asyncio.wait_for(ws.recv(), timeout=1.5)
                initial_out += msg
            except asyncio.TimeoutError:
                break
        print(f"  [+] Received initial terminal banner/prompt ({len(initial_out)} chars)")

        # Test pwd
        print("  [>] Sending 'pwd' to PowerShell ConPTY...")
        await ws.send(json.dumps({"type": "input", "data": "pwd\r\n"}))
        pwd_out = ""
        t0 = time.time()
        while time.time() - t0 < 5.0:
            try:
                msg = await asyncio.wait_for(ws.recv(), timeout=1.0)
                pwd_out += msg
                if "clanker-agent-sandbox" in pwd_out:
                    break
            except asyncio.TimeoutError:
                break
        assert "clanker-agent-sandbox" in pwd_out, f"pwd failed to return workspace dir! Output: {pwd_out}"
        print("  [PASS] 'pwd' returned correct workspace directory: clanker-agent-sandbox")

        # Test dir
        print("  [>] Sending 'dir' to PowerShell ConPTY...")
        await ws.send(json.dumps({"type": "input", "data": "dir\r\n"}))
        dir_out = ""
        t0 = time.time()
        while time.time() - t0 < 5.0:
            try:
                msg = await asyncio.wait_for(ws.recv(), timeout=1.0)
                dir_out += msg
                if "index.html" in dir_out:
                    break
            except asyncio.TimeoutError:
                break
        assert "index.html" in dir_out, f"dir failed to return index.html! Output: {dir_out}"
        print("  [PASS] 'dir' returned directory listing including index.html")

        # Test ping/pong keepalive
        await ws.send(json.dumps({"type": "ping"}))
        pong_recv = False
        t_pong = time.time()
        while time.time() - t_pong < 5.0:
            try:
                resp = await asyncio.wait_for(ws.recv(), timeout=1.5)
                data = json.loads(resp)
                if data.get("type") == "pong":
                    pong_recv = True
                    break
            except Exception:
                pass
        assert pong_recv, "Heartbeat ping/pong failed!"
        print("  [PASS] Terminal WebSocket heartbeat keepalive verified")

    # Clean up terminal session
    del_status, del_resp = http_delete(f"/api/workspace/terminal/session/{sid}")
    print(f"  [+] Terminal session closed: {del_resp}")

async def test_codex_execution():
    print("\n--- 2. Testing Codex Stream Execution ('hey') ---")
    query_str = urllib.parse.urlencode({
        "instruction": "hey",
        "workspace_path": SANDBOX_PATH,
        "engine": "codex",
        "model": "qwen2.5-coder:7b"
    })
    stream_url = f"{BASE_HTTP}/api/integrations/execute/stream?{query_str}"
    
    events = []
    captured_session_id = None
    agent_replies = []

    req = urllib.request.Request(stream_url)
    with urllib.request.urlopen(req, timeout=120) as resp:
        for line in resp:
            line_str = line.decode("utf-8", errors="replace").strip()
            if not line_str.startswith("data: "):
                continue
            payload = line_str[6:].strip()
            if payload == "[DONE]":
                print("  [+] Stream received [DONE] token")
                break
            try:
                ev = json.loads(payload)
                events.append(ev)
                ev_type = ev.get("type")
                if ev_type == "clanker.session" or (ev_type == "thread.started" and ev.get("thread_id")):
                    captured_session_id = ev.get("session_id") or ev.get("thread_id")
                    print(f"  [+] Captured session_id: {captured_session_id}")
                elif ev_type == "item.completed":
                    item = ev.get("item", {})
                    if item.get("type") == "agent_message":
                        txt = item.get("text", "")
                        agent_replies.append(txt)
                        print(f"  [+] Agent reply chunk: {txt[:80]}...")
            except json.JSONDecodeError:
                pass

    print(f"  [+] Total events received: {len(events)}")
    assert len(events) > 0, "No SSE events received from /api/integrations/execute/stream!"
    assert captured_session_id is not None, "Did not receive a valid session_id from Codex execution!"
    assert len(agent_replies) > 0 or any(e.get("type") == "clanker.complete" and e.get("success") for e in events), "Codex did not complete successfully!"
    print("  [PASS] Codex execution for 'hey' succeeded and returned conversational events")

    # 3. Test Session Resumption / Continuation (Second turn)
    print(f"\n--- 3. Testing Codex Session Resumption (Turn 2 with session_id={captured_session_id}) ---")
    test_file_path = Path(SANDBOX_PATH) / "test_clanker_verify.txt"
    if test_file_path.exists():
        test_file_path.unlink()

    instruction_turn2 = "Create a file named test_clanker_verify.txt containing the exact text 'VERIFIED_CLANKER_SESSION'"
    query_str2 = urllib.parse.urlencode({
        "instruction": instruction_turn2,
        "workspace_path": SANDBOX_PATH,
        "engine": "codex",
        "model": "qwen2.5-coder:7b",
        "session_id": captured_session_id
    })
    stream_url2 = f"{BASE_HTTP}/api/integrations/execute/stream?{query_str2}"
    
    events2 = []
    req2 = urllib.request.Request(stream_url2)
    with urllib.request.urlopen(req2, timeout=120) as resp:
        for line in resp:
            line_str = line.decode("utf-8", errors="replace").strip()
            if not line_str.startswith("data: "):
                continue
            payload = line_str[6:].strip()
            if payload == "[DONE]":
                break
            try:
                ev = json.loads(payload)
                events2.append(ev)
                if ev.get("type") == "item.completed":
                    item = ev.get("item", {})
                    if item.get("type") == "command_execution":
                        print(f"  [+] Turn 2 executed command: {item.get('command')}")
                    elif item.get("type") == "agent_message":
                        print(f"  [+] Turn 2 agent message: {item.get('text')[:80]}...")
            except json.JSONDecodeError:
                pass

    print(f"  [+] Turn 2 total events received: {len(events2)}")
    assert len(events2) > 0, "Turn 2 did not produce any events!"
    print(f"  [+] Checking if test_clanker_verify.txt was created in {SANDBOX_PATH}...")
    assert test_file_path.exists(), f"File {test_file_path} was not created on disk!"
    try:
        content = test_file_path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        content = test_file_path.read_text(encoding="utf-16", errors="replace")
    print(f"  [+] File content: {content.strip()}")
    assert "VERIFIED_CLANKER_SESSION" in content, "File content did not match expected string!"
    print("  [PASS] Codex successfully created file in workspace during resumed session!")

    # Verify file appears in file explorer
    status, files_data = http_get(f"/api/workspace/files?folder_path={urllib.parse.quote(SANDBOX_PATH)}")
    assert "test_clanker_verify.txt" in files_data, "Newly created file not found in /api/workspace/files!"
    print("  [PASS] File appears in workspace file explorer")

    # Clean up
    test_file_path.unlink()
    print("  [+] Cleaned up test_clanker_verify.txt")

async def main():
    print("=" * 60)
    print("  CLANKER IDE CODEX & CONPTY TERMINAL ACCEPTANCE VERIFICATION")
    print("=" * 60)
    # Check server health
    status, body = http_get("/api/ollama/health")
    print(f"[+] Server health check: HTTP {status} -> {body.strip()}")
    assert status == 200

    # Run terminal tests
    await test_terminal()

    # Run Codex execution & resumption tests
    await test_codex_execution()

    print("\n" + "=" * 60)
    print("  ALL ACCEPTANCE CRITERIA VERIFIED AND PASSED!")
    print("=" * 60)

if __name__ == "__main__":
    asyncio.run(main())

