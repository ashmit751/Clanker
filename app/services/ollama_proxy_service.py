"""
Clanker Ollama OpenAI-Compatible Proxy Service.

Allows DeepSeek Harness (`dsh-llm-pi-ai` over `openai-completions`) to talk to
local Ollama while preserving Clanker's hardware-critical safeguards:
- Single-resident 8 GB VRAM eviction (`ollama_service._ensure_vram_headroom`)
- Per-model `num_ctx` and `keep_alive` tuning
- Real-time TTFT / tokens-per-second telemetry (`telemetry_service`)
- Model capability inspection (`/api/show`) so callers know which models support tools
"""
from __future__ import annotations

import json
import secrets
import time
from typing import Any, AsyncIterator, Awaitable, Callable, Optional

import httpx

from app.core.config import settings
from app.core.logging import get_logger
from app.services.ollama_service import OllamaError, ollama_service
from app.services.telemetry_service import telemetry_service

logger = get_logger(__name__)

# Process-local loopback token shared between Clanker Gateway and its spawned DSH runtime
# so `dsh-llm-pi-ai` satisfies its Authorization header requirement without exposing real secrets.
DEFAULT_PROXY_KEY = f"clanker-local-{secrets.token_hex(12)}"


class OllamaProxyService:
    """OpenAI-compatible `/v1/models` & `/v1/chat/completions` bridge backed by Ollama."""

    def __init__(self, proxy_key: Optional[str] = None):
        self.proxy_key = proxy_key or DEFAULT_PROXY_KEY
        self._capability_cache: dict[str, dict[str, Any]] = {}
        self._token_listeners: dict[int, Callable[[str, str], Awaitable[None]]] = {}
        self._listener_seq = 0

    def register_token_listener(self, cb: Callable[[str, str], Awaitable[None]]) -> int:
        """Subscribe to real-time thinking/content tokens flowing through the proxy."""
        self._listener_seq += 1
        token_id = self._listener_seq
        self._token_listeners[token_id] = cb
        return token_id

    def unregister_token_listener(self, token_id: int) -> None:
        self._token_listeners.pop(token_id, None)

    async def _emit_token(self, kind: str, text: str) -> None:
        if not text or not self._token_listeners:
            return
        for cb in list(self._token_listeners.values()):
            try:
                await cb(kind, text)
            except Exception as exc:
                logger.debug(f"Token listener error: {exc}")

    def verify_auth(self, authorization_header: Optional[str]) -> bool:
        """Accept only requests presenting the loopback proxy bearer token."""
        if not authorization_header:
            return False
        parts = authorization_header.strip().split(" ", 1)
        if len(parts) != 2 or parts[0].lower() != "bearer":
            return False
        return secrets.compare_digest(parts[1].strip(), self.proxy_key)

    async def probe_model_capabilities(self, model_name: str, force: bool = False) -> dict[str, Any]:
        """Inspect Ollama `/api/show` for real tool-calling/vision/thinking support."""
        if not force and model_name in self._capability_cache:
            return self._capability_cache[model_name]

        info: dict[str, Any] = {
            "model": model_name,
            "tools": False,
            "vision": False,
            "thinking": False,
            "embedding": "embed" in model_name.lower(),
            "context_length": settings.OLLAMA_NUM_CTX,
            "parameter_size": "",
            "quantization_level": "",
            "probed": False,
        }
        try:
            client = ollama_service._get_client()
            resp = await client.post("/api/show", json={"name": model_name}, timeout=5.0)
            if resp.status_code == 200:
                data = resp.json()
                caps = [str(c).lower() for c in (data.get("capabilities") or [])]
                details = data.get("details") or {}
                model_info = data.get("model_info") or {}
                template = str(data.get("template") or "")
                info["tools"] = ("tools" in caps) or (".Tools" in template)
                info["vision"] = ("vision" in caps)
                info["thinking"] = ("thinking" in caps) or ("qwen3" in model_name.lower())
                info["embedding"] = ("embedding" in caps) or info["embedding"]
                info["parameter_size"] = str(details.get("parameter_size") or "")
                info["quantization_level"] = str(details.get("quantization_level") or "")
                for k, v in model_info.items():
                    if k.endswith(".context_length") and isinstance(v, int):
                        info["context_length"] = v
                        break
                info["probed"] = True
        except Exception as exc:
            logger.debug(f"Capability probe skipped for {model_name}: {exc}")

        if info["probed"]:
            self._capability_cache[model_name] = info
        return info

    async def list_openai_models(self) -> dict[str, Any]:
        """Return OpenAI `/v1/models` list enriched with Clanker capability flags."""
        now = int(time.time())
        entries: list[dict[str, Any]] = []
        models = await ollama_service.list_models()
        for m in models:
            name = m.get("name") or ""
            if not name:
                continue
            caps = await self.probe_model_capabilities(name)
            entries.append(
                {
                    "id": name,
                    "object": "model",
                    "created": now,
                    "owned_by": "ollama-local",
                    "capabilities": caps,
                }
            )
        return {"object": "list", "data": entries}

    @staticmethod
    def _estimate_tokens(text: str) -> int:
        if not text:
            return 0
        return max(1, int(len(text) / 3.4) + 1)

    @classmethod
    def _estimate_payload_tokens(cls, messages: list[dict[str, Any]], tools: Any = None) -> int:
        total = 0
        for m in messages:
            total += 4 + cls._estimate_tokens(str(m.get("content") or ""))
            if m.get("tool_calls"):
                total += cls._estimate_tokens(json.dumps(m["tool_calls"]))
        if tools:
            total += cls._estimate_tokens(json.dumps(tools))
        return total

    @classmethod
    def _compact_messages_for_budget(
        cls,
        messages: list[dict[str, Any]],
        tools: Any,
        max_input_tokens: int,
    ) -> list[dict[str, Any]]:
        """
        Keep system prompt(s), tool schemas, and most recent turns verbatim while
        deterministically digesting older middle turns whenever estimated input
        would otherwise overflow `num_ctx` and trigger Ollama silent left-truncation.
        """
        if cls._estimate_payload_tokens(messages, tools) <= max_input_tokens:
            return messages

        # Split leading system messages from conversational turns
        sys_prefix: list[dict[str, Any]] = []
        idx = 0
        while idx < len(messages) and messages[idx].get("role") == "system":
            sys_prefix.append(messages[idx])
            idx += 1
        body = messages[idx:]
        if len(body) <= 4:
            return messages

        # Keep the newest turns verbatim (at least last 6 messages when possible)
        keep_tail = min(len(body), 10)
        tail = body[-keep_tail:]
        older = body[:-keep_tail]

        # Build compact extractive digest preserving key identifiers, code names, numbers, and facts
        while keep_tail > 2 and cls._estimate_payload_tokens(sys_prefix + tail, tools) > int(max_input_tokens * 0.85):
            older.append(tail.pop(0))
            keep_tail -= 1

        digest_lines: list[str] = []
        for m in older:
            role = "User" if m.get("role") == "user" else ("Assistant" if m.get("role") == "assistant" else "Tool")
            content = str(m.get("content") or "").strip().replace("\r\n", "\n")
            if not content:
                continue
            compact = " ".join(line.strip() for line in content.splitlines() if line.strip())
            if len(compact) > 260:
                compact = compact[:260] + "…"
            digest_lines.append(f"- {role}: {compact}")

        digest_msg: list[dict[str, Any]] = []
        if digest_lines:
            budget_chars = max(600, (max_input_tokens - cls._estimate_payload_tokens(sys_prefix + tail, tools)) * 3)
            joined = "\n".join(digest_lines)
            if len(joined) > budget_chars:
                joined = "…\n" + joined[-(budget_chars - 2):]
            digest_msg = [
                {
                    "role": "system",
                    "content": "[Earlier conversation digest — preserved to fit local context window without truncation]\n" + joined,
                }
            ]
        return sys_prefix + digest_msg + tail

    def _build_ollama_payload(self, req_body: dict[str, Any], stream: bool) -> tuple[str, dict[str, Any]]:
        """Translate OpenAI Chat Completions request body into native Ollama `/api/chat` payload."""
        model = str(req_body.get("model") or settings.OLLAMA_MODEL).strip()
        raw_messages = req_body.get("messages") or []
        messages: list[dict[str, Any]] = []
        for msg in raw_messages:
            role = str(msg.get("role") or "user")
            content = msg.get("content")
            images_b64: list[str] = []
            if isinstance(content, list):
                text_parts: list[str] = []
                for part in content:
                    if isinstance(part, dict):
                        ptype = part.get("type")
                        if ptype == "text":
                            text_parts.append(str(part.get("text") or ""))
                        elif ptype == "image_url":
                            img_url = part.get("image_url") or {}
                            url_str = str(img_url.get("url") if isinstance(img_url, dict) else img_url)
                            if url_str.startswith("data:") and ";base64," in url_str:
                                images_b64.append(url_str.split(";base64,", 1)[1].strip())
                    elif isinstance(part, str):
                        text_parts.append(part)
                content = "\n".join(text_parts)
            elif content is None:
                content = ""
            out_msg: dict[str, Any] = {"role": role, "content": str(content)}
            if images_b64:
                out_msg["images"] = images_b64
            if msg.get("tool_calls"):
                tc_list = []
                for tc in msg["tool_calls"]:
                    fn = tc.get("function") or {}
                    args = fn.get("arguments", {})
                    if isinstance(args, str):
                        try:
                            args = json.loads(args)
                        except json.JSONDecodeError:
                            args = {}
                    tc_list.append({"function": {"name": fn.get("name", ""), "arguments": args}})
                out_msg["tool_calls"] = tc_list
            if role == "tool" and msg.get("name"):
                out_msg["tool_name"] = msg["name"]
            messages.append(out_msg)

        tools = req_body.get("tools")
        num_ctx = min(int(settings.OLLAMA_NUM_CTX or 8192), 8192)
        target_output = 1536
        # Prevent DSH's conservative token estimator from starving `num_predict` down to 1 token
        raw_max = req_body.get("max_completion_tokens")
        if raw_max is None:
            raw_max = req_body.get("max_tokens")

        # Keep prompt safely inside num_ctx while reserving healthy room for output generation
        messages = self._compact_messages_for_budget(
            messages,
            tools,
            max_input_tokens=max(1024, num_ctx - target_output - 128),
        )
        est_input = self._estimate_payload_tokens(messages, tools)
        safe_headroom = max(256, num_ctx - est_input - 128)

        if raw_max is not None:
            requested = int(raw_max)
            # If DSH clamped output budget below 256 due to conservative estimation, restore real headroom!
            num_predict = min(safe_headroom, 2048) if requested < 256 else min(requested, safe_headroom, 2048)
        else:
            num_predict = min(target_output, safe_headroom)

        opts: dict[str, Any] = {
            "num_ctx": num_ctx,
            "num_thread": 8,
            "num_predict": max(256, num_predict),
            "repeat_penalty": 1.05,
        }
        if req_body.get("temperature") is not None:
            opts["temperature"] = float(req_body["temperature"])
        if req_body.get("top_p") is not None:
            opts["top_p"] = float(req_body["top_p"])

        payload: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "stream": stream,
            "keep_alive": getattr(settings, "OLLAMA_KEEP_ALIVE", "24h"),
            "options": opts,
        }
        if tools:
            payload["tools"] = tools

        # For qwen3 models default `think=False` during agent tool loops unless explicitly requested
        if "qwen3" in model.lower():
            if req_body.get("reasoning_effort") in (None, "off", "none", "minimal"):
                payload["think"] = False
            else:
                payload["think"] = True

        return model, payload

    def _convert_tool_calls_to_openai(
        self, ollama_calls: list[dict[str, Any]], call_index_offset: int = 0
    ) -> list[dict[str, Any]]:
        converted: list[dict[str, Any]] = []
        for idx, tc in enumerate(ollama_calls):
            fn = tc.get("function") or {}
            args = fn.get("arguments")
            if isinstance(args, dict):
                args_str = json.dumps(args)
            elif args is None:
                args_str = "{}"
            else:
                args_str = str(args)
            converted.append(
                {
                    "index": call_index_offset + idx,
                    "id": tc.get("id") or f"call_{int(time.time() * 1000)}_{call_index_offset + idx}",
                    "type": "function",
                    "function": {"name": str(fn.get("name") or ""), "arguments": args_str},
                }
            )
        return converted

    async def chat_completions_complete(self, req_body: dict[str, Any]) -> dict[str, Any]:
        """Execute a non-streaming OpenAI Chat Completions call through Ollama."""
        from app.services.gpu_resource_manager import gpu_resource_manager

        model, payload = self._build_ollama_payload(req_body, stream=False)
        async with gpu_resource_manager.acquire_async("ollama", f"chat:{model}"):
            await ollama_service._ensure_vram_headroom(model)
            client = ollama_service._get_client()
            started = time.perf_counter()
            resp = await client.post("/api/chat", json=payload)
            if resp.status_code >= 400:
                raise OllamaError(f"Ollama error ({resp.status_code}): {resp.text}")
            data = resp.json()
        msg = data.get("message") or {}
        tool_calls = self._convert_tool_calls_to_openai(msg.get("tool_calls") or [])
        prompt_tokens = int(data.get("prompt_eval_count") or 0)
        completion_tokens = int(data.get("eval_count") or 0)
        telemetry_service.record_inference(
            model=model,
            total_duration_s=(data.get("total_duration") or 0) / 1e9 or (time.perf_counter() - started),
            prompt_eval_duration_s=(data.get("prompt_eval_duration") or 0) / 1e9,
            prompt_eval_count=prompt_tokens,
            eval_duration_s=(data.get("eval_duration") or 0) / 1e9,
            eval_count=completion_tokens,
            ttft_s=time.perf_counter() - started,
            load_duration_s=(data.get("load_duration") or 0) / 1e9,
            context_tokens=payload["options"].get("num_ctx"),
        )
        assistant_message: dict[str, Any] = {
            "role": "assistant",
            "content": msg.get("content") or "",
        }
        if msg.get("thinking"):
            assistant_message["reasoning_content"] = msg["thinking"]
        if tool_calls:
            assistant_message["tool_calls"] = tool_calls

        return {
            "id": f"chatcmpl-{secrets.token_hex(8)}",
            "object": "chat.completion",
            "created": int(time.time()),
            "model": model,
            "choices": [
                {
                    "index": 0,
                    "message": assistant_message,
                    "finish_reason": "tool_calls" if tool_calls else "stop",
                }
            ],
            "usage": {
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "total_tokens": prompt_tokens + completion_tokens,
            },
        }

    async def chat_completions_stream(self, req_body: dict[str, Any]) -> AsyncIterator[str]:
        """Yield OpenAI SSE chunks (`data: {...}\\n\\n`) streamed live from Ollama."""
        from app.services.gpu_resource_manager import gpu_resource_manager

        model, payload = self._build_ollama_payload(req_body, stream=True)
        completion_id = f"chatcmpl-{secrets.token_hex(8)}"
        created = int(time.time())
        started = time.perf_counter()
        ttft_s: Optional[float] = None
        tool_call_count = 0
        include_usage = bool((req_body.get("stream_options") or {}).get("include_usage"))

        try:
            async with gpu_resource_manager.acquire_async("ollama", f"stream:{model}"):
                await ollama_service._ensure_vram_headroom(model)
                client = ollama_service._get_client()
                async with client.stream("POST", "/api/chat", json=payload) as resp:
                    if resp.status_code >= 400:
                        err_bytes = await resp.aread()
                        err_msg = err_bytes.decode("utf-8", errors="replace") or f"HTTP {resp.status_code}"
                        err_payload = {"error": {"message": f"Ollama error ({resp.status_code}): {err_msg}", "type": "server_error"}}
                        yield f"data: {json.dumps(err_payload)}\n\n"
                        yield "data: [DONE]\n\n"
                        return

                    async for line in resp.aiter_lines():
                        if not line:
                            continue
                        try:
                            chunk = json.loads(line)
                        except json.JSONDecodeError:
                            continue

                        msg = chunk.get("message") or {}
                        delta: dict[str, Any] = {}
                        thinking = msg.get("thinking")
                        content = msg.get("content")
                        raw_calls = msg.get("tool_calls") or []

                        if (thinking or content or raw_calls) and ttft_s is None:
                            ttft_s = time.perf_counter() - started
                        if thinking:
                            delta["reasoning_content"] = thinking
                            await self._emit_token("thinking", thinking)
                        if content:
                            delta["content"] = content
                            await self._emit_token("content", content)
                        if raw_calls:
                            oa_calls = self._convert_tool_calls_to_openai(raw_calls, tool_call_count)
                            tool_call_count += len(oa_calls)
                            delta["tool_calls"] = oa_calls

                        if delta:
                            event = {
                                "id": completion_id,
                                "object": "chat.completion.chunk",
                                "created": created,
                                "model": model,
                                "choices": [{"index": 0, "delta": delta, "finish_reason": None}],
                            }
                            yield f"data: {json.dumps(event)}\n\n"

                        if chunk.get("done"):
                            prompt_tokens = int(chunk.get("prompt_eval_count") or 0)
                            completion_tokens = int(chunk.get("eval_count") or 0)
                            telemetry_service.record_inference(
                                model=model,
                                total_duration_s=(chunk.get("total_duration") or 0) / 1e9 or (time.perf_counter() - started),
                                prompt_eval_duration_s=(chunk.get("prompt_eval_duration") or 0) / 1e9,
                                prompt_eval_count=prompt_tokens,
                                eval_duration_s=(chunk.get("eval_duration") or 0) / 1e9,
                                eval_count=completion_tokens,
                                ttft_s=ttft_s if ttft_s is not None else (time.perf_counter() - started),
                                load_duration_s=(chunk.get("load_duration") or 0) / 1e9,
                                context_tokens=payload["options"].get("num_ctx"),
                            )
                            final_event: dict[str, Any] = {
                                "id": completion_id,
                                "object": "chat.completion.chunk",
                                "created": created,
                                "model": model,
                                "choices": [
                                    {
                                        "index": 0,
                                        "delta": {},
                                        "finish_reason": "tool_calls" if tool_call_count > 0 else "stop",
                                    }
                                ],
                            }
                            if include_usage:
                                final_event["usage"] = {
                                    "prompt_tokens": prompt_tokens,
                                    "completion_tokens": completion_tokens,
                                    "total_tokens": prompt_tokens + completion_tokens,
                                }
                            yield f"data: {json.dumps(final_event)}\n\n"
                            yield "data: [DONE]\n\n"
                            return
        except httpx.ConnectError:
            err_payload = {"error": {"message": "Cannot connect to Ollama at " + ollama_service.host, "type": "connection_error"}}
            yield f"data: {json.dumps(err_payload)}\n\n"
            yield "data: [DONE]\n\n"
        except Exception as exc:
            logger.error(f"Ollama proxy stream failed: {exc}")
            err_payload = {"error": {"message": str(exc), "type": "server_error"}}
            yield f"data: {json.dumps(err_payload)}\n\n"
            yield "data: [DONE]\n\n"


ollama_proxy_service = OllamaProxyService()
