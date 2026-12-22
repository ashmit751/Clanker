"""
Configurable Image Generation Provider Adapter for Clanker V2.

Supports real local or API backends:
- `comfyui`: Local ComfyUI HTTP server (default http://127.0.0.1:8188)
- `a1111`: Local Automatic1111 / SD WebUI HTTP server (default http://127.0.0.1:7860)
- `openai`: OpenAI Images API (requires OPENAI_API_KEY)
- `gemini`: Google Gemini / Imagen API (requires GEMINI_API_KEY)
- `auto`: Probes configured/local backends in order; returns an honest
  `provider_unavailable` blocker if none is available (NEVER fabricates images).
"""
from __future__ import annotations

import base64
import json
import os
import uuid
from pathlib import Path
from typing import Any, Optional

import httpx

from app.core.config import settings
from app.core.logging import get_logger

logger = get_logger(__name__)

GENERATED_DIR = Path("data/generated_images")


class ImageGenService:
    def __init__(self, output_dir: Path = GENERATED_DIR):
        self.output_dir = output_dir

    def _comfy_url(self) -> str:
        return (getattr(settings, "COMFYUI_URL", "") or os.environ.get("COMFYUI_URL") or "http://127.0.0.1:8188").rstrip("/")

    def _a1111_url(self) -> str:
        return (getattr(settings, "A1111_URL", "") or os.environ.get("A1111_URL") or "http://127.0.0.1:7860").rstrip("/")

    def _openai_key(self) -> str:
        return (getattr(settings, "OPENAI_API_KEY", "") or os.environ.get("OPENAI_API_KEY") or "").strip()

    def _gemini_key(self) -> str:
        return (getattr(settings, "GEMINI_API_KEY", "") or os.environ.get("GEMINI_API_KEY") or "").strip()

    def _configured_provider(self) -> str:
        return (getattr(settings, "IMAGE_GEN_PROVIDER", "") or os.environ.get("IMAGE_GEN_PROVIDER") or "auto").strip().lower()

    def _check_http_alive(self, url: str, timeout: float = 1.2) -> bool:
        try:
            with httpx.Client(timeout=timeout) as client:
                r = client.get(url)
                return r.status_code < 500
        except Exception:
            return False

    def get_status(self) -> dict[str, Any]:
        """Inspect real availability of local and API image-generation providers (zero secret values)."""
        comfy_ok = self._check_http_alive(f"{self._comfy_url()}/system_stats")
        a1111_ok = self._check_http_alive(f"{self._a1111_url()}/sdapi/v1/sd-models")
        openai_ok = bool(self._openai_key())
        gemini_ok = bool(self._gemini_key())
        available = [
            name
            for name, ok in (
                ("comfyui", comfy_ok),
                ("a1111", a1111_ok),
                ("gemini", gemini_ok),
                ("openai", openai_ok),
            )
            if ok
        ]
        return {
            "configured_provider": self._configured_provider(),
            "available_providers": available,
            "ready": len(available) > 0,
            "probes": {
                "comfyui": {"url": self._comfy_url(), "reachable": comfy_ok},
                "a1111": {"url": self._a1111_url(), "reachable": a1111_ok},
                "gemini": {"key_configured": gemini_ok},
                "openai": {"key_configured": openai_ok},
            },
        }

    def _save_image_bytes(self, img_bytes: bytes, ext: str = "png", conversation_id: Optional[int] = None) -> dict[str, Any]:
        self.output_dir.mkdir(parents=True, exist_ok=True)
        prefix = f"conv{conversation_id}_" if conversation_id else "img_"
        filename = f"{prefix}{uuid.uuid4().hex[:10]}.{ext.lstrip('.')}"
        out_path = (self.output_dir / filename).resolve()
        if not out_path.is_relative_to(self.output_dir.resolve()):
            raise ValueError("Invalid generated image path.")
        out_path.write_bytes(img_bytes)
        return {
            "filename": filename,
            "path": str(out_path),
            "url": f"/api/media/generated/{filename}",
            "size_bytes": len(img_bytes),
        }

    def _generate_a1111(self, prompt: str, size: str, conversation_id: Optional[int]) -> dict[str, Any]:
        w, h = 512, 512
        if "x" in size:
            try:
                parts = size.lower().split("x", 1)
                w, h = max(256, min(1024, int(parts[0]))), max(256, min(1024, int(parts[1])))
            except Exception:
                pass
        payload = {"prompt": prompt, "steps": 20, "width": w, "height": h}
        with httpx.Client(timeout=120.0) as client:
            r = client.post(f"{self._a1111_url()}/sdapi/v1/txt2img", json=payload)
            r.raise_for_status()
            data = r.json()
        images = data.get("images") or []
        if not images:
            return {"success": False, "provider": "a1111", "error": "A1111 returned no images."}
        raw_b64 = images[0].split(",", 1)[-1]
        saved = self._save_image_bytes(base64.b64decode(raw_b64), "png", conversation_id)
        return {"success": True, "provider": "a1111", "prompt": prompt, **saved}

    def _generate_openai(self, prompt: str, size: str, conversation_id: Optional[int]) -> dict[str, Any]:
        key = self._openai_key()
        if not key:
            return {"success": False, "provider": "openai", "error": "OPENAI_API_KEY is not configured."}
        norm_size = size if size in ("1024x1024", "1024x1792", "1792x1024") else "1024x1024"
        payload = {"model": "gpt-image-1", "prompt": prompt, "size": norm_size, "n": 1}
        headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
        with httpx.Client(timeout=90.0) as client:
            r = client.post("https://api.openai.com/v1/images/generations", json=payload, headers=headers)
            r.raise_for_status()
            data = r.json()
        item = (data.get("data") or [{}])[0]
        if item.get("b64_json"):
            saved = self._save_image_bytes(base64.b64decode(item["b64_json"]), "png", conversation_id)
            return {"success": True, "provider": "openai", "prompt": prompt, **saved}
        if item.get("url"):
            with httpx.Client(timeout=30.0) as client:
                img_r = client.get(item["url"])
                img_r.raise_for_status()
                saved = self._save_image_bytes(img_r.content, "png", conversation_id)
                return {"success": True, "provider": "openai", "prompt": prompt, **saved}
        return {"success": False, "provider": "openai", "error": "OpenAI returned no image payload."}

    def _generate_gemini(self, prompt: str, conversation_id: Optional[int]) -> dict[str, Any]:
        key = self._gemini_key()
        if not key:
            return {"success": False, "provider": "gemini", "error": "GEMINI_API_KEY is not configured."}
        url = f"https://generativelanguage.googleapis.com/v1beta/models/imagen-3.0-generate-002:predict?key={key}"
        payload = {"instances": [{"prompt": prompt}], "parameters": {"sampleCount": 1}}
        with httpx.Client(timeout=90.0) as client:
            r = client.post(url, json=payload)
            r.raise_for_status()
            data = r.json()
        preds = data.get("predictions") or []
        b64 = (preds[0].get("bytesBase64Encoded") if preds else None) or ""
        if not b64:
            return {"success": False, "provider": "gemini", "error": "Gemini Imagen returned no image bytes."}
        saved = self._save_image_bytes(base64.b64decode(b64), "png", conversation_id)
        return {"success": True, "provider": "gemini", "prompt": prompt, **saved}

    def generate(
        self,
        prompt: str,
        *,
        size: str = "1024x1024",
        provider: Optional[str] = None,
        conversation_id: Optional[int] = None,
    ) -> dict[str, Any]:
        """Generate a real image via a configured backend, or fail honestly with setup instructions."""
        clean_prompt = (prompt or "").strip()
        if not clean_prompt:
            return {"success": False, "status": "invalid_prompt", "error": "Image prompt cannot be empty."}

        status = self.get_status()
        chosen = (provider or status["configured_provider"] or "auto").strip().lower()
        if chosen == "auto":
            avail = status["available_providers"]
            if not avail:
                return {
                    "success": False,
                    "status": "provider_unavailable",
                    "error": (
                        "No image-generation backend is currently running or configured on this machine. "
                        "I cannot pretend a text description is a generated image."
                    ),
                    "setup_options": [
                        "Start local ComfyUI on http://127.0.0.1:8188 (or set COMFYUI_URL in .env)",
                        "Start local Automatic1111 / SD WebUI with --api on http://127.0.0.1:7860",
                        "Set GEMINI_API_KEY in .env to enable Gemini Imagen generation",
                        "Set OPENAI_API_KEY in .env to enable OpenAI image generation",
                    ],
                }
            chosen = avail[0]

        try:
            if chosen == "a1111":
                return self._generate_a1111(clean_prompt, size, conversation_id)
            if chosen == "openai":
                return self._generate_openai(clean_prompt, size, conversation_id)
            if chosen == "gemini":
                return self._generate_gemini(clean_prompt, conversation_id)
            if chosen == "comfyui":
                return {
                    "success": False,
                    "status": "workflow_required",
                    "provider": "comfyui",
                    "error": (
                        f"ComfyUI was detected at {self._comfy_url()}, but no default checkpoint/workflow JSON "
                        "is configured yet (set COMFYUI_WORKFLOW_PATH or use A1111/Gemini/OpenAI)."
                    ),
                }
            return {"success": False, "status": "unknown_provider", "error": f"Unknown image provider '{chosen}'."}
        except Exception as exc:
            logger.error(f"Image generation failed ({chosen}): {exc}")
            return {"success": False, "status": "generation_failed", "provider": chosen, "error": str(exc)}


image_gen_service = ImageGenService()
