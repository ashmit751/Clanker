import urllib.request
import json
import sys

def test_clanker():
    # 1. Create a conversation
    create_req = urllib.request.Request(
        "http://localhost:7842/api/chat/conversations",
        data=json.dumps({"title": "Terminal Allowance Test"}).encode("utf-8"),
        headers={"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(create_req) as resp:
        conv = json.loads(resp.read().decode("utf-8"))
        conv_id = conv["id"]
        print(f"Created conversation {conv_id}")

    # 2. Send message requesting terminal execution
    send_url = f"http://localhost:7842/api/chat/conversations/{conv_id}/send"
    payload = {
        "message": "Run a terminal command to check python version: python --version"
    }
    req = urllib.request.Request(
        send_url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(req) as resp:
        for line in resp:
            line_str = line.decode("utf-8", errors="replace").strip()
            if line_str.startswith("data: "):
                raw = line_str[6:].strip()
                if raw == "[DONE]":
                    print("\n[STREAM COMPLETE]")
                    break
                try:
                    data = json.loads(raw)
                    t = data.get("type")
                    txt = data.get("text", "")
                    if t == "thinking":
                        sys.stdout.write(f"\n[THINKING] {txt}")
                    elif t == "content":
                        sys.stdout.write(txt)
                    elif t == "error":
                        sys.stdout.write(f"\n[ERROR] {txt}")
                    sys.stdout.flush()
                except Exception as e:
                    pass

if __name__ == "__main__":
    test_clanker()
