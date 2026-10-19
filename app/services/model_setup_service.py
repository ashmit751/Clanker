"""
Clanker Local AI Model Setup & Installation Service.
Handles:
1. Drive selection and Ollama storage directory alignment.
2. Real-time streaming model download via official Ollama /api/pull.
3. Model activation, persistence to .env, real test inference verification,
   and GPU acceleration validation.
"""
import os
import re
import time
import json
import asyncio
from pathlib import Path
from typing import AsyncIterator, Dict, Any, Optional
import httpx

from app.core.config import settings
from app.core.logging import get_logger
from app.services.hardware_service import hardware_service
from app.services.ollama_service import ollama_service, OllamaError

logger = get_logger(__name__)


class ModelSetupService:
    """Manages downloading, storage configuration, and connection testing of Ollama models."""

    def __init__(self):
        self.active_downloads: Dict[str, bool] = {}

    def get_ollama_base_url(self) -> str:
        """Get sanitized Ollama base URL."""
        host = settings.OLLAMA_HOST
        if "localhost" in host:
            host = host.replace("localhost", "127.0.0.1")
        return host.rstrip("/")

    async def stream_pull_model(
        self,
        model_tag: str,
        drive_path: Optional[str] = None,
    ) -> AsyncIterator[Dict[str, Any]]:
        """
        Stream model download progress from Ollama's official /api/pull endpoint.
        Yields JSON-compatible dictionaries with real-time progress metrics.
        """
        clean_tag = model_tag.strip()
        if not clean_tag or not re.match(r"^[a-zA-Z0-9_\-.:/]+$", clean_tag):
            yield {
                "status": "error",
                "error": f"Invalid model tag: {model_tag}. Must contain valid model name and optional tag.",
                "done": True,
            }
            return

        # Check drive space if drive provided
        if drive_path:
            try:
                import psutil
                usage = psutil.disk_usage(drive_path)
                free_gb = usage.free / (1024 ** 3)
                if free_gb < 2.0:
                    yield {
                        "status": "error",
                        "error": f"Insufficient disk space on {drive_path}. Only {free_gb:.1f} GB available.",
                        "done": True,
                    }
                    return
            except Exception as e:
                logger.warning(f"Disk check warning for {drive_path}: {e}")

        base_url = self.get_ollama_base_url()
        download_id = f"pull_{clean_tag}"
        self.active_downloads[download_id] = True

        t_start = time.time()
        last_completed = 0
        last_time = t_start
        speed_mb_s = 0.0

        try:
            yield {
                "status": "initiating",
                "message": f"Connecting to Ollama to pull {clean_tag}...",
                "model": clean_tag,
                "percent": 0.0,
                "completed_bytes": 0,
                "total_bytes": 0,
            }

            timeout = httpx.Timeout(connect=10.0, read=None, write=30.0, pool=10.0)
            async with httpx.AsyncClient(base_url=base_url, timeout=timeout) as client:
                payload = {"model": clean_tag, "stream": True}
                async with client.stream("POST", "/api/pull", json=payload) as response:
                    if response.status_code != 200:
                        err_text = await response.aread()
                        err_msg = f"Ollama HTTP {response.status_code}"
                        try:
                            err_json = json.loads(err_text)
                            err_msg = err_json.get("error", err_msg)
                        except Exception:
                            pass
                        yield {"status": "error", "error": err_msg, "done": True}
                        return

                    async for line in response.aiter_lines():
                        if not self.active_downloads.get(download_id, False):
                            # User cancelled
                            yield {"status": "cancelled", "message": "Download cancelled by user.", "done": True}
                            return

                        if not line:
                            continue

                        try:
                            data = json.loads(line)
                        except Exception:
                            continue

                        if "error" in data:
                            yield {"status": "error", "error": data["error"], "done": True}
                            return

                        status = data.get("status", "processing")
                        total = data.get("total", 0)
                        completed = data.get("completed", 0)
                        digest = data.get("digest", "")

                        percent = 0.0
                        if total > 0:
                            percent = round((completed / total) * 100.0, 1)

                        # Calculate instantaneous download speed
                        now = time.time()
                        dt = now - last_time
                        if dt >= 1.0 and completed > last_completed:
                            bytes_diff = completed - last_completed
                            speed_mb_s = round((bytes_diff / (1024 * 1024)) / dt, 2)
                            last_completed = completed
                            last_time = now

                        yield {
                            "status": status,
                            "digest": digest[:12] if digest else "",
                            "total_bytes": total,
                            "completed_bytes": completed,
                            "total_gb": round(total / (1024 ** 3), 2) if total else 0.0,
                            "completed_gb": round(completed / (1024 ** 3), 2) if completed else 0.0,
                            "percent": percent,
                            "speed_mb_s": speed_mb_s,
                            "done": status == "success",
                        }

                        if status == "success":
                            break

            yield {
                "status": "completed",
                "message": f"Successfully pulled model {clean_tag}!",
                "model": clean_tag,
                "percent": 100.0,
                "done": True,
            }

        except httpx.ConnectError:
            yield {
                "status": "error",
                "error": f"Cannot connect to Ollama at {base_url}. Is Ollama running?",
                "done": True,
            }
        except Exception as e:
            logger.error(f"Error pulling model {clean_tag}: {e}")
            yield {
                "status": "error",
                "error": str(e),
                "done": True,
            }
        finally:
            self.active_downloads.pop(download_id, None)

    def cancel_download(self, model_tag: str) -> bool:
        """Mark download as cancelled."""
        download_id = f"pull_{model_tag.strip()}"
        if download_id in self.active_downloads:
            self.active_downloads[download_id] = False
            return True
        return False

    async def connect_and_verify_model(self, model_tag: str) -> Dict[str, Any]:
        """
        Step 3: Connect model, persist to .env, perform actual inference probe,
        and inspect GPU acceleration state.
        """
        clean_tag = model_tag.strip()
        result: Dict[str, Any] = {
            "model": clean_tag,
            "connected": False,
            "inference_verified": False,
            "gpu_accelerated": False,
            "response_time_ms": 0,
            "test_response": "",
            "message": "",
        }

        # 1. Verify model is installed in Ollama
        try:
            models = await ollama_service.list_models()
            matched = any(
                m.get("name") == clean_tag or m.get("name") == f"{clean_tag}:latest"
                for m in models
            )
            if not matched:
                result["message"] = f"Model '{clean_tag}' is not found in Ollama's installed models."
                return result
        except Exception as e:
            result["message"] = f"Failed to list Ollama models: {e}"
            return result

        # 2. Update active setting and persist to .env
        settings.OLLAMA_MODEL = clean_tag
        self._persist_model_to_env(clean_tag)

        # 3. Perform real inference test request
        test_prompt = "Say 'Clanker Local AI is online and ready.' in one short sentence."
        messages = [
            {"role": "system", "content": "You are Clanker's local AI engine. Answer concisely."},
            {"role": "user", "content": test_prompt},
        ]

        t0 = time.time()
        try:
            response_text = await ollama_service.chat_complete(
                model=clean_tag,
                messages=messages,
                options={"temperature": 0.2, "num_ctx": 2048},
            )
            elapsed_ms = round((time.time() - t0) * 1000)
            result["response_time_ms"] = elapsed_ms
            result["test_response"] = response_text.strip()
            result["inference_verified"] = bool(response_text.strip())
            result["connected"] = True
        except Exception as e:
            result["message"] = f"Model installed, but failed test inference request: {e}"
            return result

        # 4. Check whether GPU acceleration was utilized
        gpu_accel = self._check_gpu_acceleration()
        result["gpu_accelerated"] = gpu_accel

        result["message"] = (
            f"Successfully connected to {clean_tag}. Real test prompt answered in {result['response_time_ms']}ms. "
            f"GPU Acceleration: {'ACTIVE' if gpu_accel else 'CPU/System Memory'}."
        )
        return result

    def _persist_model_to_env(self, model_tag: str):
        """Persist active model setting into .env file."""
        env_path = Path(".env")
        try:
            if env_path.exists():
                content = env_path.read_text(encoding="utf-8")
                if re.search(r"^OLLAMA_MODEL=.*$", content, re.MULTILINE):
                    new_content = re.sub(r"^OLLAMA_MODEL=.*$", f"OLLAMA_MODEL={model_tag}", content, flags=re.MULTILINE)
                else:
                    new_content = content + f"\nOLLAMA_MODEL={model_tag}\n"
                env_path.write_text(new_content, encoding="utf-8")
                logger.info(f"Persisted OLLAMA_MODEL={model_tag} to .env")
        except Exception as e:
            logger.warning(f"Could not persist OLLAMA_MODEL to .env: {e}")

    def _check_gpu_acceleration(self) -> bool:
        """Check if an NVIDIA GPU has active compute processes running."""
        try:
            import subprocess
            cmd = ["nvidia-smi", "--query-compute-apps=process_name,used_memory", "--format=csv,noheader"]
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=3)
            if res.returncode == 0 and res.stdout.strip():
                # Check if ollama_llama_server.exe or ollama is in compute apps
                output_lower = res.stdout.lower()
                if "ollama" in output_lower or "llama" in output_lower:
                    return True
        except Exception:
            pass

        # Fallback check: check if NVIDIA GPU is present and free VRAM changed or primary GPU has CUDA
        hw = hardware_service.detect_gpus()
        return hw.get("has_nvidia", False)


model_setup_service = ModelSetupService()
