"""
Configurable Image Generation Provider Adapter for Clanker V2.

Primary local backend:
- `comfyui`: Full ComfyUI HTTP API integration (default http://127.0.0.1:8188)
  - Health + installed checkpoint discovery
  - Standard API txt2img workflow builder OR custom API workflow JSON loader
  - Optional Ollama VRAM unload before local generation (critical on 8 GB GPUs)
  - Job submission (/prompt), status polling (/history/{id}), image retrieval (/view)
  - Pillow integrity validation + persistent storage under data/generated_images/

Extensible secondary providers:
- `a1111`: Local Automatic1111 / SD WebUI HTTP server (default http://127.0.0.1:7860)
- `gemini`: Google Gemini / Imagen API (requires GEMINI_API_KEY)
- `openai`: OpenAI Images API (requires OPENAI_API_KEY)
- `auto`: Picks the first *ready* backend; returns an honest blocker with exact
  missing requirements if none is ready (NEVER fabricates images).
"""
from __future__ import annotations

import base64
import io
import json
import os
import random
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urlparse

import httpx

from app.core.config import settings
from app.core.logging import get_logger

logger = get_logger(__name__)

GENERATED_DIR = Path("data/generated_images")
DEFAULT_NEGATIVE_PROMPT = "blurry, low quality, distorted, watermark, text, deformed"
VALID_PROVIDERS = ("auto", "comfyui", "a1111", "gemini", "openai")


def _parse_size(size: str, default: tuple[int, int] = (512, 512)) -> tuple[int, int]:
    """Parse 'WxH', clamp safely to [256, 1536], and round to multiples of 8 for latent diffusion."""
    w, h = default
    if size and "x" in size.lower():
        try:
            pw, ph = size.lower().split("x", 1)
            w, h = int(pw.strip()), int(ph.strip())
        except ValueError:
            pass
    w = max(256, min(1536, (w // 8) * 8))
    h = max(256, min(1536, (h // 8) * 8))
    return w, h


def _validate_http_url(url: str) -> str:
    clean = (url or "").strip().rstrip("/")
    parsed = urlparse(clean)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("URL must be a valid http:// or https:// endpoint.")
    return clean


def _is_oom_error(msg: str) -> bool:
    low = (msg or "").lower()
    return any(tok in low for tok in ("out of memory", "cuda oom", "allocation on device", "vram", "memoryerror"))


class ImageGenService:
    def __init__(self, output_dir: Path = GENERATED_DIR):
        self.output_dir = output_dir
        self._lock = threading.Lock()
        self._generated_history: list[dict[str, Any]] = []
        self._active_conversation_id: Optional[int] = None
        # Per-request isolation: request_id -> {conversation_id, expected_prompt, expected_negative,
        # expected_size, expected_steps, expected_subject, user_prompt, assets, started_at}
        self._active_requests: dict[str, dict[str, Any]] = {}

    def begin_request(
        self,
        conversation_id: Optional[int],
        *,
        request_id: Optional[str] = None,
        expected_subject: str = "",
        expected_prompt: str = "",
        expected_negative: str = "",
        expected_size: str = "",
        expected_steps: Optional[int] = None,
        user_prompt: str = "",
    ) -> str:
        """Register an isolated generation context for a single chat/retry request."""
        rid = (request_id or f"req_{uuid.uuid4().hex[:12]}").strip()
        with self._lock:
            self._active_requests[rid] = {
                "request_id": rid,
                "conversation_id": conversation_id,
                "expected_subject": expected_subject,
                "expected_prompt": expected_prompt,
                "expected_negative": expected_negative,
                "expected_size": expected_size,
                "expected_steps": expected_steps,
                "user_prompt": user_prompt,
                "assets": [],
                "started_at": time.time(),
            }
        return rid

    def end_request(self, request_id: str) -> list[dict[str, Any]]:
        """Close an isolated request context and return ONLY assets produced for that request."""
        with self._lock:
            ctx = self._active_requests.pop(request_id, None)
            if not ctx:
                return []
            return list(ctx.get("assets") or [])

    def get_request_context(self, request_id: str) -> Optional[dict[str, Any]]:
        with self._lock:
            ctx = self._active_requests.get(request_id)
            return dict(ctx) if ctx else None

    def collect_for_request(self, request_id: str) -> list[dict[str, Any]]:
        """Read assets generated strictly for `request_id` without removing the context."""
        with self._lock:
            ctx = self._active_requests.get(request_id)
            return list(ctx.get("assets") or []) if ctx else []

    def resolve_request_context(
        self,
        *,
        request_id: Optional[str] = None,
        conversation_id: Optional[int] = None,
        prompt: str = "",
    ) -> tuple[Optional[str], Optional[int], Optional[dict[str, Any]]]:
        """
        Resolve `(request_id, conversation_id, context)` safely for incoming MCP calls.
        Never blindly assigns Request B's call to Request A when multiple requests are active.
        """
        with self._lock:
            if request_id and request_id in self._active_requests:
                ctx = dict(self._active_requests[request_id])
                return request_id, ctx.get("conversation_id"), ctx

            if conversation_id is not None:
                matches = [
                    (rid, ctx) for rid, ctx in self._active_requests.items()
                    if ctx.get("conversation_id") == conversation_id
                ]
                if len(matches) == 1:
                    rid, ctx = matches[0]
                    return rid, conversation_id, dict(ctx)
                if matches:
                    rid, ctx = max(matches, key=lambda kv: kv[1].get("started_at", 0))
                    return rid, conversation_id, dict(ctx)
                return request_id, conversation_id, None

            if len(self._active_requests) == 1:
                rid, ctx = next(iter(self._active_requests.items()))
                return rid, ctx.get("conversation_id"), dict(ctx)

            if len(self._active_requests) > 1 and prompt:
                p_tokens = set(prompt.lower().split())
                best_rid, best_score, best_ctx = None, 0, None
                for rid, ctx in self._active_requests.items():
                    ref_txt = f"{ctx.get('expected_subject', '')} {ctx.get('expected_prompt', '')} {ctx.get('user_prompt', '')}".lower()
                    score = len(p_tokens & set(ref_txt.split()))
                    if score > best_score:
                        best_rid, best_score, best_ctx = rid, score, ctx
                if best_rid and best_score >= 2 and best_ctx is not None:
                    return best_rid, best_ctx.get("conversation_id"), dict(best_ctx)

            return None, self._active_conversation_id, None

    def set_active_conversation(self, conversation_id: Optional[int]) -> None:
        with self._lock:
            self._active_conversation_id = conversation_id

    def get_active_conversation(self) -> Optional[int]:
        with self._lock:
            return self._active_conversation_id

    # ── Configuration getters ───────────────────────────────────────────────

    def _comfy_url(self) -> str:
        return (getattr(settings, "COMFYUI_URL", "") or os.environ.get("COMFYUI_URL") or "http://127.0.0.1:8188").rstrip("/")

    def _comfy_model(self) -> str:
        return (getattr(settings, "COMFYUI_MODEL", "") or os.environ.get("COMFYUI_MODEL") or "").strip()

    def _comfy_workflow_path(self) -> str:
        return (getattr(settings, "COMFYUI_WORKFLOW_PATH", "") or os.environ.get("COMFYUI_WORKFLOW_PATH") or "").strip()

    def _comfy_timeout(self) -> float:
        try:
            return float(max(15, min(600, int(getattr(settings, "COMFYUI_TIMEOUT", 180) or 180))))
        except Exception:
            return 180.0

    def _comfy_steps(self) -> int:
        try:
            return max(1, min(60, int(getattr(settings, "COMFYUI_STEPS", 20) or 20)))
        except Exception:
            return 20

    def _comfy_unload_ollama(self) -> bool:
        return bool(getattr(settings, "COMFYUI_UNLOAD_OLLAMA", True))

    def _a1111_url(self) -> str:
        return (getattr(settings, "A1111_URL", "") or os.environ.get("A1111_URL") or "http://127.0.0.1:7860").rstrip("/")

    def _openai_key(self) -> str:
        return (getattr(settings, "OPENAI_API_KEY", "") or os.environ.get("OPENAI_API_KEY") or "").strip()

    def _gemini_key(self) -> str:
        return (getattr(settings, "GEMINI_API_KEY", "") or os.environ.get("GEMINI_API_KEY") or "").strip()

    def _configured_provider(self) -> str:
        return (getattr(settings, "IMAGE_GEN_PROVIDER", "") or os.environ.get("IMAGE_GEN_PROVIDER") or "auto").strip().lower()

    def update_config(
        self,
        *,
        provider: Optional[str] = None,
        comfyui_url: Optional[str] = None,
        comfyui_model: Optional[str] = None,
        comfyui_workflow_path: Optional[str] = None,
        comfyui_timeout: Optional[int] = None,
        comfyui_steps: Optional[int] = None,
        comfyui_unload_ollama: Optional[bool] = None,
        env_path: Path = Path(".env"),
    ) -> dict[str, Any]:
        """Persist non-secret image generation configuration to live settings and `.env`."""
        updates: dict[str, str] = {}
        if provider is not None:
            p = provider.strip().lower()
            if p not in VALID_PROVIDERS:
                raise ValueError(f"Invalid provider '{provider}'. Must be one of: {', '.join(VALID_PROVIDERS)}.")
            settings.IMAGE_GEN_PROVIDER = p
            updates["IMAGE_GEN_PROVIDER"] = p
        if comfyui_url is not None:
            clean_url = _validate_http_url(comfyui_url)
            settings.COMFYUI_URL = clean_url
            updates["COMFYUI_URL"] = clean_url
        if comfyui_model is not None:
            clean_model = comfyui_model.strip()
            settings.COMFYUI_MODEL = clean_model
            updates["COMFYUI_MODEL"] = clean_model
        if comfyui_workflow_path is not None:
            clean_wf = comfyui_workflow_path.strip()
            settings.COMFYUI_WORKFLOW_PATH = clean_wf
            updates["COMFYUI_WORKFLOW_PATH"] = clean_wf
        if comfyui_timeout is not None:
            t_val = max(15, min(600, int(comfyui_timeout)))
            settings.COMFYUI_TIMEOUT = t_val
            updates["COMFYUI_TIMEOUT"] = str(t_val)
        if comfyui_steps is not None:
            s_val = max(1, min(60, int(comfyui_steps)))
            settings.COMFYUI_STEPS = s_val
            updates["COMFYUI_STEPS"] = str(s_val)
        if comfyui_unload_ollama is not None:
            settings.COMFYUI_UNLOAD_OLLAMA = bool(comfyui_unload_ollama)
            updates["COMFYUI_UNLOAD_OLLAMA"] = "true" if comfyui_unload_ollama else "false"

        if updates:
            self._persist_env_keys(updates, env_path)
        return self.get_status()

    @staticmethod
    def _persist_env_keys(updates: dict[str, str], env_path: Path) -> None:
        lines: list[str] = []
        if env_path.exists():
            lines = env_path.read_text(encoding="utf-8").splitlines()
        remaining = dict(updates)
        out_lines: list[str] = []
        for line in lines:
            stripped = line.strip()
            if stripped and not stripped.startswith("#") and "=" in stripped:
                key = stripped.split("=", 1)[0].strip()
                if key in remaining:
                    out_lines.append(f"{key}={remaining.pop(key)}")
                    continue
            out_lines.append(line)
        for key, val in remaining.items():
            out_lines.append(f"{key}={val}")
        env_path.write_text("\n".join(out_lines) + "\n", encoding="utf-8")

    # ── Turn asset tracking (guarantees inline chat embed) ──────────────────

    def mark_turn_start(self) -> int:
        with self._lock:
            return len(self._generated_history)

    def collect_since(self, marker: int) -> list[dict[str, Any]]:
        with self._lock:
            return list(self._generated_history[marker:])

    def _record_generated(self, asset: dict[str, Any], request_id: Optional[str] = None) -> None:
        with self._lock:
            self._generated_history.append(asset)
            if len(self._generated_history) > 200:
                self._generated_history = self._generated_history[-200:]
            if request_id and request_id in self._active_requests:
                self._active_requests[request_id]["assets"].append(asset)

    def _meta_path_for(self, filename: str) -> Path:
        safe_name = Path(filename).name
        return (self.output_dir / f"{safe_name}.meta.json").resolve()

    def get_image_metadata(self, filename: str) -> Optional[dict[str, Any]]:
        """Read persisted full prompt/parameter sidecar metadata for a generated image."""
        if not filename:
            return None
        safe_name = Path(filename).name
        meta_path = self._meta_path_for(safe_name)
        if not meta_path.is_relative_to(self.output_dir.resolve()) or not meta_path.is_file():
            return None
        try:
            data = json.loads(meta_path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else None
        except Exception:
            return None

    def _write_image_metadata(self, filename: str, meta: dict[str, Any]) -> None:
        try:
            meta_path = self._meta_path_for(filename)
            if not meta_path.is_relative_to(self.output_dir.resolve()):
                return
            meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception as exc:
            logger.debug(f"[ImageGen] Failed writing metadata sidecar for {filename}: {exc}")

    def list_generated_images(self, conversation_id: Optional[int] = None, limit: int = 40) -> list[dict[str, Any]]:
        """List persisted generated images on disk (optionally filtered by conversation prefix)."""
        if not self.output_dir.exists():
            return []
        prefix = f"conv{conversation_id}_" if conversation_id is not None else None
        files = sorted(
            (
                p
                for p in self.output_dir.iterdir()
                if p.is_file()
                and p.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp")
                and (prefix is None or p.name.startswith(prefix))
            ),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )[: max(1, min(limit, 200))]
        return [
            {
                "filename": p.name,
                "url": f"/api/media/generated/{p.name}",
                "size_bytes": p.stat().st_size,
                "created_at": p.stat().st_mtime,
            }
            for p in files
        ]

    # ── Health & capability discovery ───────────────────────────────────────

    def _check_http_alive(self, url: str, timeout: float = 1.5) -> bool:
        try:
            with httpx.Client(timeout=timeout) as client:
                r = client.get(url)
                return r.status_code < 500
        except Exception:
            return False

    def check_comfyui_health(self, timeout: float = 2.0) -> dict[str, Any]:
        """Probe ComfyUI `/system_stats`, `/queue`, and installed checkpoints."""
        base = self._comfy_url()
        workflow_path = self._comfy_workflow_path()
        configured_model = self._comfy_model()
        info: dict[str, Any] = {
            "url": base,
            "reachable": False,
            "ready": False,
            "checkpoints": [],
            "selected_checkpoint": None,
            "workflow_path": workflow_path or None,
            "workflow_exists": bool(workflow_path and Path(workflow_path).is_file()),
            "queue_running": 0,
            "queue_pending": 0,
            "devices": [],
            "error": None,
        }
        try:
            with httpx.Client(timeout=timeout) as client:
                r_stats = client.get(f"{base}/system_stats")
                if r_stats.status_code >= 500:
                    info["error"] = f"ComfyUI returned HTTP {r_stats.status_code} at {base}/system_stats."
                    return info
                info["reachable"] = True
                stats = r_stats.json() if r_stats.headers.get("content-type", "").startswith("application/json") else {}
                info["devices"] = [
                    {
                        "name": d.get("name"),
                        "type": d.get("type"),
                        "vram_total": d.get("vram_total"),
                        "vram_free": d.get("vram_free"),
                    }
                    for d in (stats.get("devices") or [])
                ]

                # Discover checkpoints via CheckpointLoaderSimple (compatible across ComfyUI versions)
                checkpoints: list[str] = []
                try:
                    r_ckpt = client.get(f"{base}/object_info/CheckpointLoaderSimple")
                    if r_ckpt.status_code == 200:
                        raw = r_ckpt.json()
                        names = (
                            raw.get("CheckpointLoaderSimple", {})
                            .get("input", {})
                            .get("required", {})
                            .get("ckpt_name", [[]])[0]
                        )
                        if isinstance(names, list):
                            checkpoints = [str(n) for n in names if n]
                except Exception:
                    pass
                if not checkpoints:
                    try:
                        r_models = client.get(f"{base}/models/checkpoints")
                        if r_models.status_code == 200 and isinstance(r_models.json(), list):
                            checkpoints = [str(n) for n in r_models.json() if n]
                    except Exception:
                        pass
                info["checkpoints"] = checkpoints

                # Queue info (best-effort)
                try:
                    r_q = client.get(f"{base}/queue")
                    if r_q.status_code == 200:
                        qd = r_q.json()
                        info["queue_running"] = len(qd.get("queue_running") or [])
                        info["queue_pending"] = len(qd.get("queue_pending") or [])
                except Exception:
                    pass
        except (httpx.ConnectError, httpx.ConnectTimeout):
            info["error"] = f"ComfyUI is not reachable at {base}. Start ComfyUI (`python main.py --listen 127.0.0.1 --port 8188`)."
            return info
        except Exception as exc:
            info["error"] = f"ComfyUI health check failed: {exc}"
            return info

        if configured_model and configured_model in info["checkpoints"]:
            info["selected_checkpoint"] = configured_model
        elif info["checkpoints"]:
            info["selected_checkpoint"] = configured_model if configured_model else info["checkpoints"][0]
        elif configured_model:
            info["selected_checkpoint"] = configured_model

        if info["workflow_exists"] or info["checkpoints"]:
            info["ready"] = True
        else:
            info["error"] = (
                "ComfyUI is running, but no checkpoint models were found in `models/checkpoints/` "
                "and no custom `COMFYUI_WORKFLOW_PATH` is configured."
            )
        return info

    def get_status(self) -> dict[str, Any]:
        """Inspect real availability of local and API image-generation providers (zero secret values)."""
        comfy = self.check_comfyui_health(timeout=1.5)
        a1111_ok = self._check_http_alive(f"{self._a1111_url()}/sdapi/v1/sd-models")
        openai_ok = bool(self._openai_key())
        gemini_ok = bool(self._gemini_key())
        available = [
            name
            for name, ok in (
                ("comfyui", comfy["ready"]),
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
            "settings": {
                "provider": self._configured_provider(),
                "comfyui_url": self._comfy_url(),
                "comfyui_model": self._comfy_model(),
                "comfyui_workflow_path": self._comfy_workflow_path(),
                "comfyui_timeout": int(self._comfy_timeout()),
                "comfyui_steps": self._comfy_steps(),
                "comfyui_unload_ollama": self._comfy_unload_ollama(),
            },
            "probes": {
                "comfyui": comfy,
                "a1111": {"url": self._a1111_url(), "reachable": a1111_ok},
                "gemini": {"key_configured": gemini_ok},
                "openai": {"key_configured": openai_ok},
            },
        }

    # ── Storage & validation ────────────────────────────────────────────────

    def _save_image_bytes(
        self,
        img_bytes: bytes,
        ext: str = "png",
        conversation_id: Optional[int] = None,
        meta: Optional[dict[str, Any]] = None,
        request_id: Optional[str] = None,
    ) -> dict[str, Any]:
        if not img_bytes:
            raise ValueError("Retrieved image payload is empty.")
        # Validate integrity using Pillow so corrupted payloads never get saved as images
        try:
            from PIL import Image
            with Image.open(io.BytesIO(img_bytes)) as im:
                im.verify()
        except Exception as exc:
            raise ValueError(f"Retrieved file is not a valid image: {exc}") from exc

        self.output_dir.mkdir(parents=True, exist_ok=True)
        safe_ext = ext.lstrip(".").lower()
        if safe_ext not in ("png", "jpg", "jpeg", "webp"):
            safe_ext = "png"
        prefix = f"conv{conversation_id}_" if conversation_id else "img_"
        filename = f"{prefix}{uuid.uuid4().hex[:10]}.{safe_ext}"
        out_path = (self.output_dir / filename).resolve()
        if not out_path.is_relative_to(self.output_dir.resolve()):
            raise ValueError("Invalid generated image path.")
        out_path.write_bytes(img_bytes)

        saved = {
            "filename": filename,
            "path": str(out_path),
            "url": f"/api/media/generated/{filename}",
            "size_bytes": len(img_bytes),
        }
        if meta:
            full_meta = {
                **saved,
                **meta,
                "conversation_id": conversation_id,
                "request_id": request_id,
                "created_at": time.time(),
            }
            self._write_image_metadata(filename, full_meta)
            self._record_generated(full_meta, request_id=request_id)
        return saved

    # ── ComfyUI workflow building & execution ───────────────────────────────

    @staticmethod
    def build_comfyui_workflow(
        prompt: str,
        checkpoint: str,
        *,
        negative_prompt: str = DEFAULT_NEGATIVE_PROMPT,
        width: int = 512,
        height: int = 512,
        steps: int = 20,
        cfg: float = 7.0,
        seed: Optional[int] = None,
        sampler_name: str = "euler",
        scheduler: str = "normal",
    ) -> dict[str, Any]:
        """Build a standard ComfyUI API-format txt2img workflow graph."""
        actual_seed = int(seed) if seed is not None else random.randint(1, 2**31 - 1)
        return {
            "3": {
                "class_type": "KSampler",
                "inputs": {
                    "seed": actual_seed,
                    "steps": int(steps),
                    "cfg": float(cfg),
                    "sampler_name": sampler_name,
                    "scheduler": scheduler,
                    "denoise": 1.0,
                    "model": ["4", 0],
                    "positive": ["6", 0],
                    "negative": ["7", 0],
                    "latent_image": ["5", 0],
                },
            },
            "4": {
                "class_type": "CheckpointLoaderSimple",
                "inputs": {"ckpt_name": checkpoint},
            },
            "5": {
                "class_type": "EmptyLatentImage",
                "inputs": {"width": int(width), "height": int(height), "batch_size": 1},
            },
            "6": {
                "class_type": "CLIPTextEncode",
                "inputs": {"text": prompt, "clip": ["4", 1]},
            },
            "7": {
                "class_type": "CLIPTextEncode",
                "inputs": {"text": negative_prompt, "clip": ["4", 1]},
            },
            "8": {
                "class_type": "VAEDecode",
                "inputs": {"samples": ["3", 0], "vae": ["4", 2]},
            },
            "9": {
                "class_type": "SaveImage",
                "inputs": {"filename_prefix": "clanker", "images": ["8", 0]},
            },
        }

    @staticmethod
    def load_custom_comfyui_workflow(
        workflow_path: str,
        prompt: str,
        *,
        negative_prompt: str = DEFAULT_NEGATIVE_PROMPT,
        width: int = 512,
        height: int = 512,
        steps: Optional[int] = None,
        seed: Optional[int] = None,
        checkpoint: Optional[str] = None,
    ) -> dict[str, Any]:
        """Load an API-format ComfyUI workflow JSON and inject prompt/parameters safely."""
        p = Path(workflow_path)
        if not p.exists() or not p.is_file():
            raise ValueError(f"Configured ComfyUI workflow file not found: {workflow_path}")
        try:
            wf = json.loads(p.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise ValueError(f"Invalid JSON in ComfyUI workflow '{workflow_path}': {exc}") from exc
        if not isinstance(wf, dict) or ("nodes" in wf and "links" in wf):
            raise ValueError(
                "Workflow JSON appears to be UI-export format. Export it from ComfyUI using "
                "'Save (API Format)' (requires Dev Mode enabled in ComfyUI Settings)."
            )

        actual_seed = int(seed) if seed is not None else random.randint(1, 2**31 - 1)
        pos_ids: set[str] = set()
        neg_ids: set[str] = set()
        for node in wf.values():
            if not isinstance(node, dict):
                continue
            ctype = str(node.get("class_type") or "")
            inputs = node.get("inputs")
            if not isinstance(inputs, dict):
                continue
            if ctype in ("KSampler", "KSamplerAdvanced"):
                if isinstance(inputs.get("positive"), list) and inputs["positive"]:
                    pos_ids.add(str(inputs["positive"][0]))
                if isinstance(inputs.get("negative"), list) and inputs["negative"]:
                    neg_ids.add(str(inputs["negative"][0]))
                if "seed" in inputs:
                    inputs["seed"] = actual_seed
                elif "noise_seed" in inputs:
                    inputs["noise_seed"] = actual_seed
                if steps is not None and "steps" in inputs:
                    inputs["steps"] = int(steps)
            elif ctype in ("EmptyLatentImage", "EmptySD3LatentImage"):
                if "width" in inputs:
                    inputs["width"] = int(width)
                if "height" in inputs:
                    inputs["height"] = int(height)
            elif ctype == "CheckpointLoaderSimple" and checkpoint:
                inputs["ckpt_name"] = checkpoint

        injected_pos = False
        for nid in pos_ids:
            node = wf.get(nid)
            if isinstance(node, dict) and isinstance(node.get("inputs"), dict) and "text" in node["inputs"]:
                node["inputs"]["text"] = prompt
                injected_pos = True
        for nid in neg_ids:
            node = wf.get(nid)
            if isinstance(node, dict) and isinstance(node.get("inputs"), dict) and "text" in node["inputs"]:
                node["inputs"]["text"] = negative_prompt

        if not injected_pos:
            # Fallback: first CLIPTextEncode node
            for node in wf.values():
                if isinstance(node, dict) and node.get("class_type") == "CLIPTextEncode":
                    inputs = node.get("inputs")
                    if isinstance(inputs, dict) and "text" in inputs:
                        inputs["text"] = prompt
                        injected_pos = True
                        break
        if not injected_pos:
            raise ValueError("Custom ComfyUI workflow has no CLIPTextEncode prompt node.")
        return wf

    def _unload_ollama_for_vram(self) -> None:
        """Best-effort unload of currently loaded Ollama models to free GPU VRAM on 8 GB cards."""
        ollama_host = (getattr(settings, "OLLAMA_HOST", "") or "http://127.0.0.1:11434").rstrip("/")
        try:
            with httpx.Client(timeout=4.0) as client:
                r = client.get(f"{ollama_host}/api/ps")
                if r.status_code != 200:
                    return
                for m in (r.json().get("models") or []):
                    mname = m.get("name") or m.get("model")
                    if not mname:
                        continue
                    logger.info(f"[ImageGen] Unloading Ollama model '{mname}' to free VRAM for ComfyUI...")
                    client.post(f"{ollama_host}/api/generate", json={"model": mname, "keep_alive": 0}, timeout=8.0)
        except Exception as exc:
            logger.debug(f"[ImageGen] Ollama VRAM unload skipped: {exc}")

    @staticmethod
    def _clamp_sd15_params(checkpoint: str, width: int, height: int, steps: int) -> tuple[int, int, int]:
        """Prevent SD 1.5 subject-duplication artifacts (e.g. 1024x768 'two horses' at 50 steps)."""
        ck = (checkpoint or "").lower()
        is_sd15 = any(tok in ck for tok in ("v1-5", "sd15", "sd-1.5", "sd1.5", "v1.5"))
        if not is_sd15:
            return width, height, steps
        new_w, new_h, new_steps = width, height, steps
        if max(width, height) > 768 or (width * height) > (768 * 512):
            if width > height:
                new_w, new_h = 768, 512
            elif height > width:
                new_w, new_h = 512, 768
            else:
                new_w, new_h = 512, 512
        if steps > 35:
            new_steps = 30
        if (new_w, new_h, new_steps) != (width, height, steps):
            logger.info(
                f"[ImageGen] SD 1.5 guard clamped {width}x{height}@{steps} -> {new_w}x{new_h}@{new_steps} for '{checkpoint}'"
            )
        return new_w, new_h, new_steps

    def _generate_comfyui(
        self,
        prompt: str,
        size: str,
        conversation_id: Optional[int],
        *,
        negative_prompt: str = DEFAULT_NEGATIVE_PROMPT,
        steps: Optional[int] = None,
        seed: Optional[int] = None,
        request_id: Optional[str] = None,
        subject: str = "",
        user_prompt: str = "",
    ) -> dict[str, Any]:
        health = self.check_comfyui_health(timeout=3.0)
        base = health["url"]
        if not health["reachable"]:
            return {
                "success": False,
                "status": "comfyui_unreachable",
                "provider": "comfyui",
                "error": health["error"] or f"ComfyUI is not running at {base}.",
                "setup_steps": [
                    "Install ComfyUI (e.g. on E:\\ComfyUI — recommended since E: has the most free space).",
                    "Place at least one SD/SDXL checkpoint in ComfyUI/models/checkpoints/.",
                    "Start ComfyUI with: python main.py --listen 127.0.0.1 --port 8188",
                    "Alternatively, configure COMFYUI_URL (or GEMINI_API_KEY / OPENAI_API_KEY) in .env.",
                ],
            }

        width, height = _parse_size(size, default=(512, 512))
        run_steps = max(1, min(60, int(steps))) if steps is not None else self._comfy_steps()
        actual_seed = int(seed) if seed is not None else random.randint(1, 2**31 - 1)
        wf_path = self._comfy_workflow_path()
        selected_ckpt = health.get("selected_checkpoint")

        try:
            if wf_path:
                workflow = self.load_custom_comfyui_workflow(
                    wf_path,
                    prompt,
                    negative_prompt=negative_prompt,
                    width=width,
                    height=height,
                    steps=run_steps,
                    seed=actual_seed,
                    checkpoint=self._comfy_model() or None,
                )
                model_label = self._comfy_model() or Path(wf_path).name
            else:
                if not health["checkpoints"]:
                    return {
                        "success": False,
                        "status": "missing_models",
                        "provider": "comfyui",
                        "error": (
                            f"ComfyUI is running at {base}, but no checkpoint models exist in `models/checkpoints/` "
                            "and no COMFYUI_WORKFLOW_PATH is configured."
                        ),
                    }
                if selected_ckpt not in health["checkpoints"]:
                    return {
                        "success": False,
                        "status": "missing_models",
                        "provider": "comfyui",
                        "error": (
                            f"Configured COMFYUI_MODEL '{selected_ckpt}' is not installed in ComfyUI. "
                            f"Available checkpoints: {', '.join(health['checkpoints'][:10])}"
                        ),
                    }
                width, height, run_steps = self._clamp_sd15_params(selected_ckpt, width, height, run_steps)
                workflow = self.build_comfyui_workflow(
                    prompt,
                    selected_ckpt,
                    negative_prompt=negative_prompt,
                    width=width,
                    height=height,
                    steps=run_steps,
                    seed=actual_seed,
                )
                model_label = selected_ckpt
        except ValueError as exc:
            return {
                "success": False,
                "status": "workflow_invalid",
                "provider": "comfyui",
                "error": str(exc),
            }

        from app.services.gpu_resource_manager import gpu_resource_manager

        client_id = f"clanker-{uuid.uuid4().hex[:8]}"
        timeout_s = self._comfy_timeout()

        try:
            with gpu_resource_manager.acquire_sync("comfyui", f"img:{width}x{height}:{run_steps}s"):
                with httpx.Client(timeout=30.0) as client:
                    r_sub = client.post(f"{base}/prompt", json={"prompt": workflow, "client_id": client_id})
                    if r_sub.status_code >= 400:
                        body = r_sub.text[:800]
                        status_code = "workflow_invalid"
                        if "ckpt_name" in body or "not in" in body.lower():
                            status_code = "missing_models"
                        return {
                            "success": False,
                            "status": status_code,
                            "provider": "comfyui",
                            "error": f"ComfyUI rejected workflow (HTTP {r_sub.status_code}): {body}",
                        }
                    sub_data = r_sub.json()
                    node_errors = sub_data.get("node_errors")
                    if node_errors:
                        return {
                            "success": False,
                            "status": "workflow_invalid",
                            "provider": "comfyui",
                            "error": f"ComfyUI workflow node validation failed: {json.dumps(node_errors)[:600]}",
                        }
                    prompt_id = str(sub_data.get("prompt_id") or "").strip()
                    if not prompt_id:
                        return {
                            "success": False,
                            "status": "generation_failed",
                            "provider": "comfyui",
                            "error": "ComfyUI accepted request but returned no prompt_id.",
                        }

                    logger.info(
                        f"[ImageGen] ComfyUI job submitted: prompt_id={prompt_id}, conv={conversation_id}, "
                        f"req={request_id}, model={model_label}, {width}x{height}, steps={run_steps}, "
                        f"seed={actual_seed}, prompt={prompt!r}, negative={negative_prompt!r}"
                    )
                    deadline = time.monotonic() + timeout_s
                    entry: Optional[dict[str, Any]] = None
                    while time.monotonic() < deadline:
                        r_hist = client.get(f"{base}/history/{prompt_id}", timeout=10.0)
                        if r_hist.status_code == 200:
                            hist = r_hist.json()
                            if prompt_id in hist:
                                entry = hist[prompt_id]
                                st = entry.get("status") or {}
                                if st.get("status_str") == "error":
                                    err_detail = json.dumps(st.get("messages") or st)[:800]
                                    code = "insufficient_resources" if _is_oom_error(err_detail) else "generation_failed"
                                    return {
                                        "success": False,
                                        "status": code,
                                        "provider": "comfyui",
                                        "prompt_id": prompt_id,
                                        "error": f"ComfyUI execution failed: {err_detail}",
                                    }
                                if entry.get("outputs"):
                                    break
                        time.sleep(0.5)
                    else:
                        return {
                            "success": False,
                            "status": "generation_timeout",
                            "provider": "comfyui",
                            "prompt_id": prompt_id,
                            "error": f"ComfyUI generation timed out after {int(timeout_s)}s (prompt_id={prompt_id}).",
                        }

                    # Extract first generated image from SaveImage outputs
                    img_ref: Optional[dict[str, Any]] = None
                    for node_out in (entry.get("outputs") or {}).values():
                        images = node_out.get("images") or []
                        if images:
                            img_ref = images[0]
                            break
                    if not img_ref or not img_ref.get("filename"):
                        return {
                            "success": False,
                            "status": "retrieval_failed",
                            "provider": "comfyui",
                            "prompt_id": prompt_id,
                            "error": "ComfyUI completed, but produced no output images (ensure workflow contains a SaveImage node).",
                        }

                    r_img = client.get(
                        f"{base}/view",
                        params={
                            "filename": img_ref["filename"],
                            "subfolder": img_ref.get("subfolder", ""),
                            "type": img_ref.get("type", "output"),
                        },
                        timeout=30.0,
                    )
                    if r_img.status_code != 200 or not r_img.content:
                        return {
                            "success": False,
                            "status": "retrieval_failed",
                            "provider": "comfyui",
                            "prompt_id": prompt_id,
                            "error": f"Failed to retrieve image from ComfyUI /view (HTTP {r_img.status_code}).",
                        }
        except httpx.TimeoutException:
            return {
                "success": False,
                "status": "generation_timeout",
                "provider": "comfyui",
                "error": f"ComfyUI request timed out after {int(timeout_s)}s.",
            }
        except httpx.ConnectError:
            return {
                "success": False,
                "status": "comfyui_unreachable",
                "provider": "comfyui",
                "error": f"Lost connection to ComfyUI at {base}.",
            }
        except Exception as exc:
            err_s = str(exc)
            code = "insufficient_resources" if _is_oom_error(err_s) else "generation_failed"
            return {"success": False, "status": code, "provider": "comfyui", "error": err_s}

        ext = Path(img_ref["filename"]).suffix.lstrip(".").lower() or "png"
        display_label = (subject or prompt)[:100].replace("]", "").replace("[", "").strip() or "Generated image"
        try:
            saved = self._save_image_bytes(
                r_img.content,
                ext=ext,
                conversation_id=conversation_id,
                request_id=request_id,
                meta={
                    "provider": "comfyui",
                    "model": model_label,
                    "subject": subject or display_label,
                    "user_prompt": user_prompt,
                    "prompt": prompt,
                    "negative_prompt": negative_prompt,
                    "prompt_id": prompt_id,
                    "width": width,
                    "height": height,
                    "size": f"{width}x{height}",
                    "steps": run_steps,
                    "seed": actual_seed,
                    "conversation_id": conversation_id,
                    "request_id": request_id,
                    "markdown": f"![{display_label}](/api/media/generated/PLACEHOLDER)",
                },
            )
        except ValueError as exc:
            return {"success": False, "status": "retrieval_failed", "provider": "comfyui", "error": str(exc)}

        markdown = f"![{display_label}]({saved['url']})"
        with self._lock:
            if self._generated_history and self._generated_history[-1].get("url") == saved["url"]:
                self._generated_history[-1]["markdown"] = markdown
            if request_id and request_id in self._active_requests:
                for item in self._active_requests[request_id]["assets"]:
                    if item.get("url") == saved["url"]:
                        item["markdown"] = markdown
        self._write_image_metadata(
            saved["filename"],
            {
                **saved,
                "provider": "comfyui",
                "model": model_label,
                "subject": subject or display_label,
                "user_prompt": user_prompt,
                "prompt": prompt,
                "negative_prompt": negative_prompt,
                "prompt_id": prompt_id,
                "width": width,
                "height": height,
                "size": f"{width}x{height}",
                "steps": run_steps,
                "seed": actual_seed,
                "conversation_id": conversation_id,
                "request_id": request_id,
                "markdown": markdown,
                "created_at": time.time(),
            },
        )
        return {
            "success": True,
            "provider": "comfyui",
            "model": model_label,
            "subject": subject or display_label,
            "prompt": prompt,
            "negative_prompt": negative_prompt,
            "prompt_id": prompt_id,
            "width": width,
            "height": height,
            "size": f"{width}x{height}",
            "steps": run_steps,
            "seed": actual_seed,
            "conversation_id": conversation_id,
            "request_id": request_id,
            "markdown": markdown,
            **saved,
        }

    # ── Secondary providers (preserved & extensible) ────────────────────────

    def _generate_a1111(self, prompt: str, size: str, conversation_id: Optional[int]) -> dict[str, Any]:
        w, h = _parse_size(size, default=(512, 512))
        payload = {"prompt": prompt, "steps": 20, "width": w, "height": h}
        with httpx.Client(timeout=120.0) as client:
            r = client.post(f"{self._a1111_url()}/sdapi/v1/txt2img", json=payload)
            r.raise_for_status()
            data = r.json()
        images = data.get("images") or []
        if not images:
            return {"success": False, "status": "retrieval_failed", "provider": "a1111", "error": "A1111 returned no images."}
        raw_b64 = images[0].split(",", 1)[-1]
        alt = prompt[:80].replace("]", "").replace("[", "").strip() or "Generated image"
        saved = self._save_image_bytes(
            base64.b64decode(raw_b64),
            "png",
            conversation_id,
            meta={"provider": "a1111", "prompt": prompt, "conversation_id": conversation_id},
        )
        markdown = f"![{alt}]({saved['url']})"
        with self._lock:
            if self._generated_history and self._generated_history[-1].get("url") == saved["url"]:
                self._generated_history[-1]["markdown"] = markdown
        return {"success": True, "provider": "a1111", "prompt": prompt, "markdown": markdown, **saved}

    def _generate_openai(self, prompt: str, size: str, conversation_id: Optional[int]) -> dict[str, Any]:
        key = self._openai_key()
        if not key:
            return {"success": False, "status": "provider_unavailable", "provider": "openai", "error": "OPENAI_API_KEY is not configured."}
        norm_size = size if size in ("1024x1024", "1024x1792", "1792x1024") else "1024x1024"
        payload = {"model": "gpt-image-1", "prompt": prompt, "size": norm_size, "n": 1}
        headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
        with httpx.Client(timeout=90.0) as client:
            r = client.post("https://api.openai.com/v1/images/generations", json=payload, headers=headers)
            r.raise_for_status()
            data = r.json()
        item = (data.get("data") or [{}])[0]
        alt = prompt[:80].replace("]", "").replace("[", "").strip() or "Generated image"
        raw_bytes: Optional[bytes] = None
        if item.get("b64_json"):
            raw_bytes = base64.b64decode(item["b64_json"])
        elif item.get("url"):
            with httpx.Client(timeout=30.0) as client:
                img_r = client.get(item["url"])
                img_r.raise_for_status()
                raw_bytes = img_r.content
        if not raw_bytes:
            return {"success": False, "status": "retrieval_failed", "provider": "openai", "error": "OpenAI returned no image payload."}
        saved = self._save_image_bytes(
            raw_bytes,
            "png",
            conversation_id,
            meta={"provider": "openai", "prompt": prompt, "conversation_id": conversation_id},
        )
        markdown = f"![{alt}]({saved['url']})"
        with self._lock:
            if self._generated_history and self._generated_history[-1].get("url") == saved["url"]:
                self._generated_history[-1]["markdown"] = markdown
        return {"success": True, "provider": "openai", "prompt": prompt, "markdown": markdown, **saved}

    def _generate_gemini(self, prompt: str, conversation_id: Optional[int]) -> dict[str, Any]:
        key = self._gemini_key()
        if not key:
            return {"success": False, "status": "provider_unavailable", "provider": "gemini", "error": "GEMINI_API_KEY is not configured."}
        url = f"https://generativelanguage.googleapis.com/v1beta/models/imagen-3.0-generate-002:predict?key={key}"
        payload = {"instances": [{"prompt": prompt}], "parameters": {"sampleCount": 1}}
        with httpx.Client(timeout=90.0) as client:
            r = client.post(url, json=payload)
            r.raise_for_status()
            data = r.json()
        preds = data.get("predictions") or []
        b64 = (preds[0].get("bytesBase64Encoded") if preds else None) or ""
        if not b64:
            return {"success": False, "status": "retrieval_failed", "provider": "gemini", "error": "Gemini Imagen returned no image bytes."}
        alt = prompt[:80].replace("]", "").replace("[", "").strip() or "Generated image"
        saved = self._save_image_bytes(
            base64.b64decode(b64),
            "png",
            conversation_id,
            meta={"provider": "gemini", "prompt": prompt, "conversation_id": conversation_id},
        )
        markdown = f"![{alt}]({saved['url']})"
        with self._lock:
            if self._generated_history and self._generated_history[-1].get("url") == saved["url"]:
                self._generated_history[-1]["markdown"] = markdown
        return {"success": True, "provider": "gemini", "prompt": prompt, "markdown": markdown, **saved}

    # ── Public dispatcher ───────────────────────────────────────────────────

    def generate(
        self,
        prompt: str,
        *,
        size: str = "512x512",
        provider: Optional[str] = None,
        conversation_id: Optional[int] = None,
        request_id: Optional[str] = None,
        negative_prompt: str = DEFAULT_NEGATIVE_PROMPT,
        steps: Optional[int] = None,
        seed: Optional[int] = None,
        subject: str = "",
        user_prompt: str = "",
    ) -> dict[str, Any]:
        """Generate a real image via a ready backend, or fail honestly with actionable diagnostics."""
        clean_prompt = (prompt or "").strip()
        if not clean_prompt:
            return {"success": False, "status": "invalid_prompt", "error": "Image prompt cannot be empty."}

        status = self.get_status()
        chosen = (provider or status["configured_provider"] or "auto").strip().lower()
        if chosen == "auto":
            avail = status["available_providers"]
            if not avail:
                comfy_err = (status["probes"]["comfyui"].get("error") or "").strip()
                comfy_detail = f"ComfyUI check: {comfy_err.rstrip('.')}. " if comfy_err else ""
                return {
                    "success": False,
                    "status": "provider_unavailable",
                    "error": (
                        "No ready image-generation backend was found on this machine. "
                        + comfy_detail
                        + "I cannot pretend a text description is a generated image."
                    ),
                    "setup_options": [
                        "Recommended local backend: install ComfyUI on E:\\ComfyUI (222 GB free), add an SD/SDXL checkpoint to models/checkpoints/, and run `python main.py --listen 127.0.0.1 --port 8188`",
                        "Or set COMFYUI_URL / COMFYUI_WORKFLOW_PATH / COMFYUI_MODEL in .env (or via PATCH /api/runtime/image-gen/config)",
                        "Or start Automatic1111 / SD WebUI with --api on http://127.0.0.1:7860",
                        "Or set GEMINI_API_KEY / OPENAI_API_KEY in .env for cloud image generation",
                    ],
                }
            chosen = avail[0]

        resolved_rid, resolved_cid, _ctx = self.resolve_request_context(
            request_id=request_id,
            conversation_id=conversation_id,
            prompt=clean_prompt,
        )
        effective_conv_id = conversation_id if conversation_id is not None else resolved_cid
        effective_req_id = request_id or resolved_rid
        try:
            if chosen == "comfyui":
                return self._generate_comfyui(
                    clean_prompt,
                    size,
                    effective_conv_id,
                    negative_prompt=negative_prompt,
                    steps=steps,
                    seed=seed,
                    request_id=effective_req_id,
                    subject=subject,
                    user_prompt=user_prompt,
                )
            if chosen == "a1111":
                return self._generate_a1111(clean_prompt, size, effective_conv_id)
            if chosen == "openai":
                return self._generate_openai(clean_prompt, size, effective_conv_id)
            if chosen == "gemini":
                return self._generate_gemini(clean_prompt, effective_conv_id)
            return {"success": False, "status": "unknown_provider", "error": f"Unknown image provider '{chosen}'."}
        except Exception as exc:
            err_s = str(exc)
            logger.error(f"Image generation failed ({chosen}): {err_s}")
            code = "insufficient_resources" if _is_oom_error(err_s) else "generation_failed"
            return {"success": False, "status": code, "provider": chosen, "error": err_s}


image_gen_service = ImageGenService()
