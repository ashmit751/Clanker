"""FastAPI OpenAI-compatible `/v1/chat/completions` wrapper around ForgePipeline."""

from __future__ import annotations

import json
import time
import uuid
from typing import Any, Iterator, Optional

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from forge.config import ForgeConfig, load_config
from forge.ingest.indexer import get_chroma_collection
from forge.models import ProgressEvent, RunLog
from forge.ollama_client import OllamaClient, OllamaModelNotFoundError, OllamaUnavailableError
from forge.pipeline.engine import ForgePipeline


class ChatMessage(BaseModel):
    role: str
    content: str


class ChatCompletionRequest(BaseModel):
    model: str = "qwen3:8b"
    messages: list[ChatMessage] = Field(min_length=1)
    stream: bool = False
    temperature: Optional[float] = None
    fast_mode: Optional[bool] = None
    use_rag: bool = True


def _extract_user_prompt(messages: list[ChatMessage]) -> str:
    user_msgs = [m.content for m in messages if m.role == "user"]
    if not user_msgs:
        return messages[-1].content
    if len(user_msgs) == 1:
        return user_msgs[0]
    prior = "\n".join(f"{m.role}: {m.content}" for m in messages[:-1][-4:])
    return f"Conversation context:\n{prior}\n\nLatest request:\n{messages[-1].content}"


def _resolve_model_and_fast(req: ChatCompletionRequest, cfg: ForgeConfig) -> tuple[str, bool]:
    req_model = (req.model or "").strip()
    is_fast = bool(req.fast_mode) if req.fast_mode is not None else False
    if req_model in ("", "clanker-forge"):
        return cfg.ollama.chat_model, is_fast
    if req_model == "clanker-forge-fast":
        return cfg.ollama.chat_model, True
    return req_model, is_fast


def create_app(cfg: Optional[ForgeConfig] = None) -> FastAPI:
    config = cfg or load_config()
    app = FastAPI(title="Clanker Forge", version="0.1.0")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/health")
    def health() -> dict[str, Any]:
        client = OllamaClient(config)
        ollama_ok = False
        models: list[str] = []
        ollama_err = None
        try:
            models = client.list_installed_models()
            ollama_ok = True
        except Exception as exc:
            ollama_err = str(exc)
        finally:
            client.close()

        chunks = 0
        try:
            chunks = get_chroma_collection(config).count()
        except Exception:
            pass

        return {
            "status": "ok" if ollama_ok else "degraded",
            "ollama_connected": ollama_ok,
            "ollama_error": ollama_err,
            "installed_models": models,
            "indexed_chunks": chunks,
        }

    @app.get("/v1/models")
    def list_models() -> dict[str, Any]:
        now = int(time.time())
        entries: list[dict[str, Any]] = [
            {"id": "clanker-forge", "object": "model", "created": now, "owned_by": "clanker-forge"},
            {"id": "clanker-forge-fast", "object": "model", "created": now, "owned_by": "clanker-forge"},
        ]
        client = OllamaClient(config)
        try:
            for name in client.list_installed_models():
                entries.append({"id": name, "object": "model", "created": now, "owned_by": "ollama"})
        except Exception:
            pass
        finally:
            client.close()
        return {"object": "list", "data": entries}

    @app.post("/v1/chat/completions")
    def chat_completions(req: ChatCompletionRequest):
        prompt = _extract_user_prompt(req.messages)
        target_model, fast_mode = _resolve_model_and_fast(req, config)
        completion_id = f"chatcmpl-{uuid.uuid4().hex[:12]}"
        created = int(time.time())

        if req.stream:
            def sse_stream() -> Iterator[str]:
                pipeline = ForgePipeline(config)
                try:
                    header_emitted = False
                    for ev in pipeline.run_stream(
                        prompt=prompt,
                        model=target_model,
                        fast_mode=fast_mode,
                        use_rag=req.use_rag,
                    ):
                        if ev.stage == "ASSEMBLE" and ev.token is not None:
                            if header_emitted:
                                pass
                            payload = {
                                "id": completion_id,
                                "object": "chat.completion.chunk",
                                "created": created,
                                "model": req.model,
                                "choices": [{"index": 0, "delta": {"content": ev.token}, "finish_reason": None}],
                            }
                            yield f"data: {json.dumps(payload)}\n\n"
                        elif ev.stage in ("CLASSIFY", "RETRIEVE", "PLAN", "EXECUTE", "VERIFY"):
                            step_tag = f" {ev.step}/{ev.total_steps}" if ev.step and ev.total_steps else ""
                            status_line = f"> *[{ev.stage}{step_tag} · {ev.status}]* {ev.detail}\n"
                            header_emitted = True
                            payload = {
                                "id": completion_id,
                                "object": "chat.completion.chunk",
                                "created": created,
                                "model": req.model,
                                "forge_progress": ev.model_dump(exclude={"token"}),
                                "choices": [{"index": 0, "delta": {"content": status_line if ev.status == "running" or ev.status == "retry" else ""}, "finish_reason": None}],
                            }
                            # Emit OpenAI delta with newline separation before final answer
                            if payload["choices"][0]["delta"]["content"]:
                                yield f"data: {json.dumps(payload)}\n\n"

                    done_payload = {
                        "id": completion_id,
                        "object": "chat.completion.chunk",
                        "created": created,
                        "model": req.model,
                        "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                    }
                    yield f"data: {json.dumps(done_payload)}\n\n"
                    yield "data: [DONE]\n\n"
                except (OllamaUnavailableError, OllamaModelNotFoundError) as exc:
                    err_chunk = {
                        "id": completion_id,
                        "object": "chat.completion.chunk",
                        "created": created,
                        "model": req.model,
                        "choices": [{"index": 0, "delta": {"content": f"\n[Clanker Forge Error] {exc}"}, "finish_reason": "stop"}],
                    }
                    yield f"data: {json.dumps(err_chunk)}\n\n"
                    yield "data: [DONE]\n\n"
                finally:
                    pipeline.close()

            return StreamingResponse(sse_stream(), media_type="text/event-stream")

        pipeline = ForgePipeline(config)
        captured_log: list[RunLog] = []
        try:
            tokens: list[str] = []
            for ev in pipeline.run_stream(
                prompt=prompt,
                model=target_model,
                fast_mode=fast_mode,
                use_rag=req.use_rag,
                on_log=lambda rl: captured_log.append(rl),
            ):
                if isinstance(ev, ProgressEvent) and ev.stage == "ASSEMBLE" and ev.token is not None:
                    tokens.append(ev.token)
            content = "".join(tokens)
            run_meta = captured_log[-1] if captured_log else None
            return {
                "id": completion_id,
                "object": "chat.completion",
                "created": created,
                "model": req.model,
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": content},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
                "forge_meta": {
                    "run_id": run_meta.run_id if run_meta else None,
                    "citations": run_meta.citations if run_meta else [],
                    "duration_s": run_meta.duration_s if run_meta else 0.0,
                },
            }
        except OllamaUnavailableError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except OllamaModelNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc
        finally:
            pipeline.close()

    return app
