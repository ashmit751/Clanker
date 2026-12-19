"""
Capability-aware task model router for Clanker V2.

Routes requests across locally installed Ollama models based on task type and
verified `/api/show` capabilities (never assuming every model supports tool calling).
"""
from __future__ import annotations

from typing import Any, Literal, Optional

from app.core.config import settings
from app.services.ollama_proxy_service import ollama_proxy_service
from app.services.ollama_service import ollama_service

TaskRole = Literal["general", "coding", "document", "summarization", "lightweight"]


class ModelRouter:
    """Selects the best installed local Ollama model for a given task role."""

    async def get_installed_names(self) -> list[str]:
        try:
            models = await ollama_service.list_models()
            return [str(m.get("name")) for m in models if m.get("name")]
        except Exception:
            return []

    async def route(
        self,
        task_role: TaskRole = "general",
        *,
        requested_model: Optional[str] = None,
        require_tools: bool = False,
        require_vision: bool = False,
    ) -> dict[str, Any]:
        """Resolve a concrete installed model name and its probed capabilities."""
        if requested_model and requested_model.strip():
            model = requested_model.strip()
            caps = await ollama_proxy_service.probe_model_capabilities(model)
            return {
                "model": model,
                "role": task_role,
                "reason": "explicit_request",
                "capabilities": caps,
                "tool_capable": bool(caps.get("tools")),
                "warning": (
                    f"Model '{model}' did not advertise native tool-calling support."
                    if require_tools and not caps.get("tools") and caps.get("probed")
                    else None
                ),
            }

        installed = await self.get_installed_names()
        primary = settings.OLLAMA_MODEL
        coder_override = (settings.OLLAMA_CODER_MODEL or "").strip()
        # Keep model selection configuration-driven — never hardcode a 7B coder model over the primary model.
        candidates_by_role: dict[str, list[str]] = {
            "coding": [c for c in (coder_override, primary, "qwen3.5:9b", "qwen3:8b", "qwen2.5-coder:7b") if c],
            "general": [c for c in (primary, "qwen3.5:9b", "qwen3:8b") if c],
            "document": [c for c in (primary, "qwen3.5:9b", "qwen3:8b", "qwen3:14b") if c],
            "summarization": [c for c in (primary, "qwen3.5:9b", "qwen3:8b", "qwen2.5-coder:1.5b") if c],
            "lightweight": [c for c in ("qwen2.5-coder:1.5b", primary, "qwen3:8b") if c],
        }
        candidates = [c for c in candidates_by_role.get(task_role, [primary]) if c]

        chosen = candidates[0] if candidates else settings.OLLAMA_MODEL
        if installed:
            for cand in candidates:
                if cand in installed:
                    caps = await ollama_proxy_service.probe_model_capabilities(cand)
                    if require_tools and caps.get("probed") and not caps.get("tools"):
                        continue
                    if require_vision and caps.get("probed") and not caps.get("vision"):
                        continue
                    chosen = cand
                    break
            else:
                # Fallback to first matching installed non-embedding model
                non_embed = [n for n in installed if "embed" not in n.lower()]
                if non_embed:
                    chosen = non_embed[0]

        caps = await ollama_proxy_service.probe_model_capabilities(chosen)
        return {
            "model": chosen,
            "role": task_role,
            "reason": f"role_default:{task_role}",
            "capabilities": caps,
            "tool_capable": bool(caps.get("tools")),
            "warning": (
                f"Model '{chosen}' did not advertise native tool-calling support."
                if require_tools and not caps.get("tools") and caps.get("probed")
                else None
            ),
        }


model_router = ModelRouter()
