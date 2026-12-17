"""Local Ollama HTTP client with health checks, embeddings, and token streaming."""

from __future__ import annotations

import json
from typing import Any, Iterator, Optional

import httpx

from forge.config import ForgeConfig, OllamaConfig


class OllamaError(RuntimeError):
    """Base error raised when interacting with local Ollama."""


class OllamaUnavailableError(OllamaError):
    """Raised when the Ollama daemon is unreachable."""


class OllamaModelNotFoundError(OllamaError):
    """Raised when a configured chat or embedding model is not pulled locally."""


class OllamaClient:
    """Thin persistent HTTPX client for Ollama `/api/chat` and `/api/embed`."""

    def __init__(self, config: OllamaConfig | ForgeConfig):
        if isinstance(config, ForgeConfig):
            self.ollama_cfg = config.ollama
            self.think_default = config.pipeline.think
        else:
            self.ollama_cfg = config
            self.think_default = False

        base_url = self.ollama_cfg.host.replace("localhost", "127.0.0.1").rstrip("/")
        self.base_url = base_url
        self._client = httpx.Client(
            base_url=self.base_url,
            timeout=httpx.Timeout(self.ollama_cfg.timeout_s, connect=5.0),
        )

    def close(self) -> None:
        self._client.close()

    def list_installed_models(self) -> list[str]:
        """Query local Ollama daemon for installed model names."""
        try:
            resp = self._client.get("/api/tags", timeout=5.0)
            resp.raise_for_status()
            data = resp.json()
            return [m.get("name", "") for m in data.get("models", []) if m.get("name")]
        except httpx.ConnectError as exc:
            raise OllamaUnavailableError(
                f"Cannot connect to Ollama at {self.base_url}. "
                "Start Ollama (e.g. `ollama serve`) before running Clanker Forge."
            ) from exc
        except httpx.HTTPError as exc:
            raise OllamaError(f"Failed to query Ollama models at {self.base_url}: {exc}") from exc

    def check_ready(self, models: list[str]) -> list[str]:
        """Verify Ollama is reachable and all required models exist locally."""
        installed = self.list_installed_models()
        installed_set = set(installed)
        for req in models:
            if not req:
                continue
            if req in installed_set or f"{req}:latest" in installed_set:
                continue
            raise OllamaModelNotFoundError(
                f"Model '{req}' is not pulled in Ollama. "
                f"Run `ollama pull {req}` (installed: {', '.join(installed) or 'none'})."
            )
        return installed

    def _build_payload(
        self,
        model: str,
        messages: list[dict[str, str]],
        stream: bool,
        temperature: float = 0.2,
        num_ctx: Optional[int] = None,
        json_format: bool = False,
        think: Optional[bool] = None,
    ) -> dict[str, Any]:
        opts: dict[str, Any] = {
            "temperature": temperature,
            "num_ctx": num_ctx or self.ollama_cfg.num_ctx,
        }
        payload: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "stream": stream,
            "keep_alive": "24h",
            "options": opts,
        }
        if json_format:
            payload["format"] = "json"
        effective_think = self.think_default if think is None else think
        if effective_think is not None:
            payload["think"] = effective_think
        return payload

    def chat(
        self,
        model: str,
        messages: list[dict[str, str]],
        temperature: float = 0.2,
        num_ctx: Optional[int] = None,
        json_format: bool = False,
        think: Optional[bool] = None,
    ) -> str:
        """Execute a synchronous chat completion call."""
        payload = self._build_payload(
            model=model,
            messages=messages,
            stream=False,
            temperature=temperature,
            num_ctx=num_ctx,
            json_format=json_format,
            think=think,
        )
        try:
            resp = self._client.post("/api/chat", json=payload)
            if resp.status_code == 404:
                raise OllamaModelNotFoundError(
                    f"Model '{model}' not found in Ollama. Run `ollama pull {model}`."
                )
            resp.raise_for_status()
            data = resp.json()
            return (data.get("message") or {}).get("content", "") or ""
        except httpx.ConnectError as exc:
            raise OllamaUnavailableError(
                f"Ollama is offline at {self.base_url}. Run `ollama serve` first."
            ) from exc
        except OllamaError:
            raise
        except httpx.HTTPError as exc:
            raise OllamaError(f"Ollama chat failed for model '{model}': {exc}") from exc

    def chat_stream(
        self,
        model: str,
        messages: list[dict[str, str]],
        temperature: float = 0.3,
        num_ctx: Optional[int] = None,
        think: Optional[bool] = None,
    ) -> Iterator[str]:
        """Yield response text tokens incrementally from Ollama `/api/chat`."""
        payload = self._build_payload(
            model=model,
            messages=messages,
            stream=True,
            temperature=temperature,
            num_ctx=num_ctx,
            json_format=False,
            think=think,
        )
        try:
            with self._client.stream("POST", "/api/chat", json=payload) as resp:
                if resp.status_code == 404:
                    raise OllamaModelNotFoundError(
                        f"Model '{model}' not found in Ollama. Run `ollama pull {model}`."
                    )
                resp.raise_for_status()
                for line in resp.iter_lines():
                    if not line:
                        continue
                    try:
                        chunk = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    content = (chunk.get("message") or {}).get("content", "")
                    if content:
                        yield content
                    if chunk.get("done"):
                        return
        except httpx.ConnectError as exc:
            raise OllamaUnavailableError(
                f"Ollama is offline at {self.base_url}. Run `ollama serve` first."
            ) from exc
        except OllamaError:
            raise
        except httpx.HTTPError as exc:
            raise OllamaError(f"Ollama stream failed for model '{model}': {exc}") from exc

    def embed_batch(self, texts: list[str], model: Optional[str] = None) -> list[list[float]]:
        """Generate dense embeddings locally via Ollama `/api/embed` (batch input)."""
        if not texts:
            return []
        target_model = model or self.ollama_cfg.embed_model
        try:
            resp = self._client.post(
                "/api/embed",
                json={"model": target_model, "input": texts, "keep_alive": "24h"},
                timeout=self.ollama_cfg.embed_timeout_s,
            )
            if resp.status_code == 404:
                # Try legacy `/api/embeddings` per-item fallback if /api/embed absent
                detail = ""
                try:
                    detail = resp.json().get("error", "")
                except Exception:
                    pass
                if "not found" in detail.lower() and target_model in detail.lower():
                    raise OllamaModelNotFoundError(
                        f"Embedding model '{target_model}' not found. Run `ollama pull {target_model}`."
                    )
                vectors: list[list[float]] = []
                for item in texts:
                    r2 = self._client.post(
                        "/api/embeddings",
                        json={"model": target_model, "prompt": item},
                        timeout=self.ollama_cfg.embed_timeout_s,
                    )
                    if r2.status_code == 404:
                        raise OllamaModelNotFoundError(
                            f"Embedding model '{target_model}' not found. Run `ollama pull {target_model}`."
                        )
                    r2.raise_for_status()
                    vectors.append(r2.json()["embedding"])
                return vectors

            resp.raise_for_status()
            data = resp.json()
            embeddings = data.get("embeddings")
            if not embeddings or len(embeddings) != len(texts):
                raise OllamaError(f"Unexpected embedding count returned for model '{target_model}'.")
            return embeddings
        except httpx.ConnectError as exc:
            raise OllamaUnavailableError(
                f"Cannot reach Ollama at {self.base_url} for embeddings. Start Ollama first."
            ) from exc
        except OllamaError:
            raise
        except httpx.HTTPError as exc:
            raise OllamaError(f"Ollama embedding request failed for '{target_model}': {exc}") from exc
