import time
import asyncio
from app.core.database import SessionLocal
from app.services.workspace_service import workspace_service
from app.ai.chat_engine import chat_stream
from app.services.conversation_service import conversation_service
from app.services.telemetry_service import telemetry_service

async def test_general():
    db = SessionLocal()
    try:
        # Clear active workspace for general mode
        workspace_service.set_active_workspace(None)
        
        model = "qwen3:8b"
        conv = conversation_service.create_conversation(db, "General Mode Test")
        
        print("\n--- Turn 1 (General Mode) ---")
        t0 = time.time()
        first_token = None
        text = ""
        async for c_type, chunk in chat_stream(db, conv.id, "What is the capital of France?", model=model):
            if first_token is None:
                first_token = time.time()
            if c_type == "content":
                text += chunk
        
        ttft1 = first_token - t0 if first_token else 0
        total1 = time.time() - t0
        print(f"Output: {text.strip()}")
        print(f"TTFT: {ttft1:.3f}s | Total: {total1:.3f}s")
        
        print("\n--- Turn 2 (General Mode - Cached) ---")
        t0 = time.time()
        first_token = None
        text2 = ""
        async for c_type, chunk in chat_stream(db, conv.id, "What is its population?", model=model):
            if first_token is None:
                first_token = time.time()
            if c_type == "content":
                text2 += chunk
                
        ttft2 = first_token - t0 if first_token else 0
        total2 = time.time() - t0
        print(f"Output: {text2.strip()}")
        print(f"TTFT: {ttft2:.3f}s | Total: {total2:.3f}s")
        
        # Restore active workspace
        from pathlib import Path
        workspace_service.set_active_workspace(Path(r"C:\Users\win10\Documents\GitHub\clanker-agent-sandbox"))
        
        print("\nDiagnostics:")
        print(telemetry_service.get_diagnostics())
    finally:
        db.close()

if __name__ == "__main__":
    asyncio.run(test_general())
