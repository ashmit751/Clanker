import time
import asyncio
from app.core.database import SessionLocal
from app.ai.context_manager import build_system_message, build_messages
from app.ai.chat_engine import chat_stream
from app.services.conversation_service import conversation_service
from app.services.telemetry_service import telemetry_service
from app.services.ollama_service import ollama_service

async def run_benchmark():
    db = SessionLocal()
    try:
        print("=" * 60)
        print("CLANKER PERFORMANCE OPTIMIZATION BENCHMARK")
        print("=" * 60)

        # 1. Benchmark context build time & caching
        t0 = time.time()
        msg1 = build_system_message(db, "Hello, can you help me understand binary search?")
        t_build1 = (time.time() - t0) * 1000

        t0 = time.time()
        msg2 = build_system_message(db, "How do I optimize it for memory?")
        t_build2 = (time.time() - t0) * 1000

        print(f"Context Build Turn 1: {t_build1:.2f} ms ({len(msg1)} chars)")
        print(f"Context Build Turn 2 (Cached): {t_build2:.2f} ms ({len(msg2)} chars)")

        # Verify static prefix similarity
        prefix_len = 0
        min_len = min(len(msg1), len(msg2))
        for i in range(min_len):
            if msg1[i] == msg2[i]:
                prefix_len += 1
            else:
                break
        print(f"Common Static Prefix: {prefix_len} / {min_len} chars ({prefix_len / min_len * 100:.1f}%)")

        # 2. Test live Ollama chat stream & measure TTFT / TPS
        model = "qwen3:8b"
        conv = conversation_service.create_conversation(db, "Performance Benchmark")
        conv_id = conv.id

        print(f"\nTesting live stream with model '{model}'...")
        print("-" * 60)

        # Turn 1
        t_start = time.time()
        first_token_time = None
        token_count = 0
        full_text = ""

        async for chunk_type, chunk in chat_stream(db, conv_id, "Explain bubble sort in 2 sentences.", model=model):
            if first_token_time is None:
                first_token_time = time.time()
            if chunk_type == "content":
                token_count += 1
                full_text += chunk

        t_end = time.time()
        ttft = (first_token_time - t_start) if first_token_time else 0.0
        total_time = t_end - t_start
        gen_time = (t_end - first_token_time) if first_token_time else 0.0
        approx_words = len(full_text.split())
        tps = (approx_words * 1.3) / gen_time if gen_time > 0 else 0.0

        print(f"Turn 1 Output:\n{full_text.strip()}")
        print(f"\nTurn 1 TTFT: {ttft:.3f} s")
        print(f"Turn 1 Total Duration: {total_time:.3f} s")
        print(f"Turn 1 Est Tokens/Sec: {tps:.1f} tok/s")

        # Turn 2 (Testing KV-Cache reuse on consecutive turn)
        print("\nTesting Turn 2 (Consecutive message with KV-cache reuse)...")
        print("-" * 60)

        t_start2 = time.time()
        first_token_time2 = None
        token_count2 = 0
        full_text2 = ""

        async for chunk_type, chunk in chat_stream(db, conv_id, "What is its time complexity?", model=model):
            if first_token_time2 is None:
                first_token_time2 = time.time()
            if chunk_type == "content":
                token_count2 += 1
                full_text2 += chunk

        t_end2 = time.time()
        ttft2 = (first_token_time2 - t_start2) if first_token_time2 else 0.0
        total_time2 = t_end2 - t_start2
        gen_time2 = (t_end2 - first_token_time2) if first_token_time2 else 0.0
        approx_words2 = len(full_text2.split())
        tps2 = (approx_words2 * 1.3) / gen_time2 if gen_time2 > 0 else 0.0

        print(f"Turn 2 Output:\n{full_text2.strip()}")
        print(f"\nTurn 2 TTFT: {ttft2:.3f} s")
        print(f"Turn 2 Total Duration: {total_time2:.3f} s")
        print(f"Turn 2 Est Tokens/Sec: {tps2:.1f} tok/s")

        # 3. Check telemetry service diagnostics
        diag = telemetry_service.get_diagnostics()
        print("\nTelemetry Service Diagnostics:")
        print(diag)

    finally:
        db.close()

if __name__ == "__main__":
    asyncio.run(run_benchmark())

