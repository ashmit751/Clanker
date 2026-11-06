import asyncio
import json
import sys
sys.path.insert(0, ".")
from app.services.model_setup_service import model_setup_service

async def test_pull():
    print("Testing stream_pull_model for llama3.2:1b...")
    async for update in model_setup_service.stream_pull_model("llama3.2:1b", "E:\\"):
        status = update.get("status")
        pct = update.get("percent", 0)
        speed = update.get("speed_mb_s", 0)
        print(f"[{status}] {pct}% | speed: {speed} MB/s | done: {update.get('done', False)}")
        if update.get("done") or pct > 10.0:  # Just verify stream starts and chunks arrive
            print("Successfully verified pull stream!")
            break

if __name__ == "__main__":
    asyncio.run(test_pull())
