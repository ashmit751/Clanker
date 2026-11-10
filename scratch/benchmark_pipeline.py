import time
import httpx
import asyncio
import json

async def benchmark_direct_ollama(model="qwen3:8b", prompt="Explain quicksort in 2 sentences."):
    url = "http://127.0.0.1:11434/api/chat"
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "stream": True,
        "keep_alive": "24h",
        "options": {"temperature": 0.1, "num_ctx": 4096}
    }
    
    t_start = time.perf_counter()
    first_token_time = None
    token_count = 0
    inter_token_times = []
    last_token_time = None
    accumulated_text = ""
    
    async with httpx.AsyncClient(timeout=60.0) as client:
        async with client.stream("POST", url, json=payload) as resp:
            async for line in resp.aiter_lines():
                if not line:
                    continue
                now = time.perf_counter()
                data = json.loads(line)
                token = data.get("message", {}).get("content", "")
                if token:
                    if first_token_time is None:
                        first_token_time = now - t_start
                    else:
                        inter_token_times.append(now - last_token_time)
                    last_token_time = now
                    token_count += 1
                    accumulated_text += token
                if data.get("done"):
                    prompt_eval_count = data.get("prompt_eval_count", 0)
                    prompt_eval_duration = data.get("prompt_eval_duration", 0) / 1e9
                    eval_count = data.get("eval_count", 0)
                    eval_duration = data.get("eval_duration", 0) / 1e9
                    t_total = now - t_start
                    return {
                        "model": model,
                        "ttft_s": first_token_time,
                        "total_time_s": t_total,
                        "token_count": token_count,
                        "tps": (token_count / (t_total - (first_token_time or 0))) if (t_total - (first_token_time or 0)) > 0 else 0,
                        "avg_inter_token_ms": (sum(inter_token_times) / len(inter_token_times) * 1000) if inter_token_times else 0,
                        "prompt_eval_count": prompt_eval_count,
                        "prompt_eval_duration_s": prompt_eval_duration,
                        "eval_count": eval_count,
                        "eval_duration_s": eval_duration,
                        "response_preview": accumulated_text[:120].replace("\n", " "),
                    }

async def benchmark_clanker_backend(model="qwen3:8b", prompt="Explain quicksort in 2 sentences."):
    from app.core.database import SessionLocal
    from app.ai.chat_engine import chat_stream
    from app.services.conversation_service import conversation_service
    
    db = SessionLocal()
    conv = conversation_service.create_conversation(db, "Benchmark Test")
    conv_id = conv.id
    
    t_start = time.perf_counter()
    first_token_time = None
    token_count = 0
    inter_token_times = []
    last_token_time = None
    accumulated_text = ""
    
    try:
        async for c_type, c_chunk in chat_stream(db, conv_id, prompt, model=model):
            now = time.perf_counter()
            if c_type == "content" and c_chunk:
                if first_token_time is None:
                    first_token_time = now - t_start
                else:
                    inter_token_times.append(now - last_token_time)
                last_token_time = now
                token_count += len(c_chunk.split())  # approximate words or chunks
                accumulated_text += c_chunk
        t_total = time.perf_counter() - t_start
        return {
            "model": model,
            "ttft_s": first_token_time,
            "total_time_s": t_total,
            "tokens_or_chunks": token_count,
            "avg_inter_chunk_ms": (sum(inter_token_times) / len(inter_token_times) * 1000) if inter_token_times else 0,
            "response_preview": accumulated_text[:120].replace("\n", " "),
        }
    finally:
        conversation_service.delete_conversation(db, conv_id)
        db.close()

async def main():
    print("--- 1. DIRECT OLLAMA BENCHMARK ---")
    res1 = await benchmark_direct_ollama(model="qwen3:8b")
    print(json.dumps(res1, indent=2))
    
    print("\n--- 2. CLANKER BACKEND BENCHMARK ---")
    res2 = await benchmark_clanker_backend(model="qwen3:8b")
    print(json.dumps(res2, indent=2))

if __name__ == "__main__":
    asyncio.run(main())

