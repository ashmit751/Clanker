import urllib.request
import json
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
BASE_URL = "http://127.0.0.1:7842"

def main():
    print("Testing Clanker chat stream and conversation endpoint...")
    
    # 1. Create a conversation
    req = urllib.request.Request(
        f"{BASE_URL}/api/chat/conversations",
        data=json.dumps({"title": "PowerShell Verification Test"}).encode("utf-8"),
        headers={"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(req, timeout=5) as res:
        conv_data = json.loads(res.read().decode("utf-8"))
        conv_id = conv_data["id"]
        print(f"Created conversation: {conv_id}")

    # 2. Post a message to stream
    payload = {
        "conversation_id": conv_id,
        "message": "Hello Clanker! Please confirm that you are online and ready for development tasks.",
    }
    req2 = urllib.request.Request(
        f"{BASE_URL}/api/chat/conversations/{conv_id}/send",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"}
    )
    chunks = []
    with urllib.request.urlopen(req2, timeout=60) as res2:
        for line in res2:
            line_str = line.decode("utf-8").strip()
            if line_str.startswith("data: "):
                raw_val = line_str[6:].strip()
                if raw_val == "[DONE]":
                    break
                try:
                    ev = json.loads(raw_val)
                    chunks.append(ev)
                except Exception:
                    chunks.append({"raw": raw_val})

    print(f"Received {len(chunks)} SSE chunks. First chunks: {chunks[:3]}")
    assert len(chunks) > 0, "Expected stream chunks from Clanker"
    
    # 3. Verify messages stored in conversation
    req3 = urllib.request.Request(f"{BASE_URL}/api/chat/conversations/{conv_id}")
    with urllib.request.urlopen(req3, timeout=5) as res3:
        conv_res = json.loads(res3.read().decode("utf-8"))
        msgs = conv_res.get("messages", [])
        print(f"Stored messages in conversation: {len(msgs)}")
        assert len(msgs) >= 2, "Expected user and assistant messages stored"
        last_msg = msgs[-1]
        assert last_msg["role"] == "assistant"
        print(f"Assistant response preview: {last_msg['content'][:120]}...")
        assert "<TOOL_CALL>" not in last_msg["content"]
        assert "```json\n{\"tool\"" not in last_msg["content"]

    print("CHAT STREAM & CONVERSATION TEST PASSED!")

if __name__ == "__main__":
    main()
