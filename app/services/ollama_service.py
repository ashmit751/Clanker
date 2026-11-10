"""
Ollama service layer.
Handles all communication with the Ollama API.
"""
import json
from typing import AsyncIterator
import httpx
from app.core.config import settings
from app.core.logging import get_logger

logger = get_logger(__name__)


class OllamaError(Exception):
    """Raised when Ollama is unavailable or returns an error."""
    pass


class OllamaService:
    def __init__(self):
        host = settings.OLLAMA_HOST
        if "localhost" in host:
            host = host.replace("localhost", "127.0.0.1")
        self.host = host
        self.timeout = settings.OLLAMA_TIMEOUT
        self._shared_client: httpx.AsyncClient | None = None

    def _get_client(self) -> httpx.AsyncClient:
        """Get or initialize the shared persistent HTTP client with connection pooling."""
        if self._shared_client is None or self._shared_client.is_closed:
            self._shared_client = httpx.AsyncClient(
                base_url=self.host,
                timeout=httpx.Timeout(connect=5.0, read=self.timeout, write=30.0, pool=10.0),
                limits=httpx.Limits(max_keepalive_connections=10, max_connections=20, keepalive_expiry=120.0),
            )
        return self._shared_client

    def _client(self) -> httpx.AsyncClient:
        """Backwards compatibility helper."""
        return self._get_client()

    async def aclose(self):
        """Cleanly close the shared client on shutdown."""
        if self._shared_client is not None and not self._shared_client.is_closed:
            await self._shared_client.aclose()
            self._shared_client = None

    def get_status(self) -> dict:
        """Synchronously check health and installed models."""
        import urllib.request
        import json
        try:
            req = urllib.request.Request(f"{self.host}/api/tags", method="GET")
            with urllib.request.urlopen(req, timeout=3) as resp:
                if resp.status == 200:
                    data = json.loads(resp.read().decode("utf-8"))
                    models = [m.get("name") for m in data.get("models", [])]
                    return {
                        "running": True,
                        "host": self.host,
                        "models": models,
                        "error": None,
                    }
        except Exception as e:
            return {
                "running": False,
                "host": self.host,
                "models": [],
                "error": str(e),
            }
        return {"running": False, "host": self.host, "models": [], "error": "Unknown error"}

    async def check_health(self) -> dict:
        """Check if Ollama is running. Returns status dict."""
        try:
            client = self._get_client()
            r = await client.get("/")
            return {"status": "ok", "message": r.text.strip()}
        except httpx.ConnectError:
            return {"status": "error", "message": "Cannot connect to Ollama. Is it running?"}
        except Exception as e:
            return {"status": "error", "message": str(e)}

    async def list_models(self) -> list[dict]:
        """Return list of installed models."""
        try:
            client = self._get_client()
            r = await client.get("/api/tags")
            r.raise_for_status()
            data = r.json()
            return data.get("models", [])
        except httpx.ConnectError:
            raise OllamaError("Cannot connect to Ollama at " + self.host)
        except Exception as e:
            raise OllamaError(f"Failed to list models: {e}")

    async def chat_stream(
        self,
        model: str,
        messages: list[dict],
        options: dict | None = None,
    ) -> AsyncIterator[tuple[str, str]]:
        """
        Stream a chat completion from Ollama.
        Yields (type, text) tuples:
        - ("thinking", text): internal reasoning tokens
        - ("content", text): actual response tokens
        """
        opts = {
            "temperature": 0.1,
            "top_p": 0.95,
            "repeat_penalty": 1.0,
            "num_ctx": min(settings.OLLAMA_NUM_CTX, 4096),
            "num_thread": 8,
        }
        if options:
            opts.update(options)

        payload = {
            "model": model,
            "messages": messages,
            "stream": True,
            "keep_alive": getattr(settings, "OLLAMA_KEEP_ALIVE", "24h"),
            "options": opts,
        }
        client = self._get_client()
        try:
            async with client.stream("POST", "/api/chat", json=payload) as response:
                if response.status_code == 404:
                    raise OllamaError(f"Model '{model}' not found. Pull it first: ollama pull {model}")
                if response.status_code >= 400:
                    err_body = await response.aread()
                    err_msg = ""
                    try:
                        err_json = json.loads(err_body)
                        err_msg = err_json.get("error", "")
                    except Exception:
                        pass
                    if not err_msg:
                        err_msg = err_body.decode("utf-8", errors="ignore") or f"HTTP {response.status_code}"
                    raise OllamaError(f"Ollama error ({response.status_code}): {err_msg}")
                async for line in response.aiter_lines():
                    if not line:
                        continue
                    try:
                        chunk = json.loads(line)
                        msg = chunk.get("message", {})
                        thinking = msg.get("thinking", "")
                        content = msg.get("content", "")
                        if thinking:
                            yield ("thinking", thinking)
                        if content:
                            yield ("content", content)
                        if chunk.get("done"):
                            # Telemetry recording
                            try:
                                total_dur_s = (chunk.get("total_duration") or 0) / 1e9
                                prompt_eval_s = (chunk.get("prompt_eval_duration") or 0) / 1e9
                                prompt_eval_count = chunk.get("prompt_eval_count") or 0
                                eval_dur_s = (chunk.get("eval_duration") or 0) / 1e9
                                eval_count = chunk.get("eval_count") or 0
                                load_dur_s = (chunk.get("load_duration") or 0) / 1e9
                                from app.services.telemetry_service import telemetry_service
                                telemetry_service.record_inference(
                                    model=model,
                                    total_duration_s=total_dur_s,
                                    prompt_eval_duration_s=prompt_eval_s,
                                    prompt_eval_count=prompt_eval_count,
                                    eval_duration_s=eval_dur_s,
                                    eval_count=eval_count,
                                    load_duration_s=load_dur_s,
                                )
                            except Exception as te:
                                logger.debug(f"Telemetry recording skipped: {te}")
                            return
                    except json.JSONDecodeError:
                        continue
        except httpx.ConnectError:
            raise OllamaError("Cannot connect to Ollama. Make sure Ollama is running.")
        except httpx.ReadTimeout:
            raise OllamaError("Ollama took too long to respond. The model may be loading.")
        except OllamaError:
            raise
        except Exception as e:
            raise OllamaError(f"Unexpected error during chat: {e}")

    async def chat_complete(
        self,
        model: str,
        messages: list[dict],
        options: dict | None = None,
    ) -> str:
        """Non-streaming chat — returns full response text."""
        opts = {
            "temperature": 0.1,
            "top_p": 0.95,
            "repeat_penalty": 1.0,
            "num_ctx": min(settings.OLLAMA_NUM_CTX, 4096),
            "num_thread": 8,
        }
        if options:
            opts.update(options)

        payload = {
            "model": model,
            "messages": messages,
            "stream": False,
            "keep_alive": getattr(settings, "OLLAMA_KEEP_ALIVE", "24h"),
            "options": opts,
        }
        client = self._get_client()
        try:
            r = await client.post("/api/chat", json=payload)
            if r.status_code == 404:
                raise OllamaError(f"Model '{model}' not found.")
            if r.status_code >= 400:
                err_msg = ""
                try:
                    err_msg = r.json().get("error", "")
                except Exception:
                    pass
                if not err_msg:
                    err_msg = r.text or f"HTTP {r.status_code}"
                raise OllamaError(f"Ollama error ({r.status_code}): {err_msg}")
            data = r.json()
            return data.get("message", {}).get("content", "")
        except httpx.ConnectError:
            raise OllamaError("Cannot connect to Ollama.")
        except OllamaError:
            raise
        except Exception as e:
            raise OllamaError(f"Chat failed: {e}")

    async def preload_model(self, model: str | None = None) -> bool:
        """Pre-warm model into GPU VRAM with persistent keep_alive."""
        model = model or settings.OLLAMA_MODEL
        client = self._get_client()
        try:
            await client.post(
                "/api/generate",
                json={
                    "model": model,
                    "keep_alive": getattr(settings, "OLLAMA_KEEP_ALIVE", "24h"),
                    "options": {
                        "num_ctx": min(settings.OLLAMA_NUM_CTX, 4096),
                        "num_thread": 8,
                    },
                },
                timeout=45.0,
            )
            logger.info(f"Ollama model '{model}' pre-warmed in VRAM with keep_alive.")
            return True
        except Exception as e:
            logger.warning(f"Ollama model pre-warm skipped: {e}")
            return False


ollama_service = OllamaService()
