import asyncio
import json
import httpx

async def test_chat():
    payload = {
        "message": "why cant it browse ithe internet and the vault man",
        "conversation_id": None,
        "model": "qwen3:8b"
    }
    async with httpx.AsyncClient(timeout=120.0) as client:
        async with client.stream("POST", "http://127.0.0.1:7842/api/chat/stream", json=payload) as response:
            print("HTTP Status:", response.status_code)
            async for line in response.aiter_lines():
                if line.startswith("data: "):
                    try:
                        data = json.loads(line[6:])
                        chunk_type = data.get("type")
                        content = data.get("content", "")
                        if chunk_type == "thinking":
                            print(f"[THINKING] {content}", end="", flush=True)
                        elif chunk_type == "tool_call":
                            print(f"\n[TOOL CALL] {data.get('tool')}: {data.get('args')}\n", flush=True)
                        elif chunk_type == "tool_result":
                            print(f"\n[TOOL RESULT] {data.get('tool')}\n", flush=True)
                        elif chunk_type == "content":
                            print(content, end="", flush=True)
                    except Exception:
                        pass
    print("\n--- Done ---")

asyncio.run(test_chat())
