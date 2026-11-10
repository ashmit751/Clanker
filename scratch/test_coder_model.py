import time
import asyncio
from app.core.database import SessionLocal
from app.ai.chat_engine import chat_stream
from app.services.conversation_service import conversation_service
from app.services.telemetry_service import telemetry_service

async def test_coder():
    db = SessionLocal()
    try:
        model = "qwen2.5-coder:7b"
        conv = conversation_service.create_conversation(db, "Coder Model Test")
        
        print(f"\n--- Testing Coder Model '{model}' ---")
        t0 = time.time()
        first_token = None
        text = ""
        async for c_type, chunk in chat_stream(db, conv.id, "Write a quick Python one-liner to reverse words in a string.", model=model):
            if first_token is None:
                first_token = time.time()
            if c_type == "content":
                text += chunk
        
        ttft = first_token - t0 if first_token else 0
        total = time.time() - t0
        print(f"Output:\n{text.strip()}")
        print(f"TTFT: {ttft:.3f}s | Total: {total:.3f}s")
        
        latest = telemetry_service.get_latest()
        print(f"Telemetry: {latest}")
    finally:
        db.close()

if __name__ == "__main__":
    asyncio.run(test_coder())

