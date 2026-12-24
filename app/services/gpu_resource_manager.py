"""
Clanker Conservative GPU Resource Manager.

Coordinates heavy local GPU tasks across Ollama (LLM/vision) and ComfyUI (image gen)
on single-GPU 8 GB VRAM / 16 GB RAM workstations:
- Graceful FIFO single-slot queue (never runs conflicting GPU jobs concurrently).
- Respects configurable VRAM reserve (~1 GB default) for OS/desktop apps.
- Automatically unloads conflicting model backend when switching under memory pressure.
- Exposes live temperature, utilization, VRAM, RAM, and queue state telemetry.
- Never modifies GPU voltage, clocks, firmware, or NVIDIA driver settings.
"""
from __future__ import annotations

import asyncio
import threading
import time
import uuid
from collections import deque
from contextlib import asynccontextmanager, contextmanager
from typing import Any, AsyncIterator, Iterator, Optional

import httpx

from app.core.config import settings
from app.core.logging import get_logger
from app.services.hardware_service import hardware_service

logger = get_logger(__name__)


class GpuQueueTimeoutError(TimeoutError):
    """Raised when a GPU job waits longer than `GPU_QUEUE_TIMEOUT_S` for the GPU slot."""


class GpuResourceManager:
    """Thread-safe and async-friendly FIFO single-slot coordinator for local GPU workloads."""

    def __init__(self) -> None:
        self._cond = threading.Condition(threading.Lock())
        self._active_job: Optional[dict[str, Any]] = None
        self._queue: deque[dict[str, Any]] = deque()
        self._history: deque[dict[str, Any]] = deque(maxlen=25)
        self._last_owner: Optional[str] = None

    # ── Configurable limits ─────────────────────────────────────────────────

    @staticmethod
    def _single_slot_enabled() -> bool:
        return bool(getattr(settings, "GPU_SINGLE_SLOT_ENABLED", True))

    @staticmethod
    def _vram_reserve_mb() -> int:
        return max(256, min(4096, int(getattr(settings, "GPU_VRAM_RESERVE_MB", 1024) or 1024)))

    @staticmethod
    def _queue_timeout_s() -> float:
        return float(max(10, min(900, int(getattr(settings, "GPU_QUEUE_TIMEOUT_S", 240) or 240))))

    @staticmethod
    def _release_comfy_after_job() -> bool:
        return bool(getattr(settings, "GPU_RELEASE_COMFY_AFTER_JOB", True))

    @staticmethod
    def _unload_ollama_for_image() -> bool:
        return bool(getattr(settings, "GPU_UNLOAD_OLLAMA_FOR_IMAGE", True))

    @staticmethod
    def _high_pressure_ram_gb() -> float:
        return float(getattr(settings, "GPU_HIGH_PRESSURE_RAM_GB", 2.0) or 2.0)

    # ── Non-destructive telemetry & pressure classification ─────────────────

    @staticmethod
    def _extract_primary_gpu(gpu_info: dict[str, Any]) -> Optional[dict[str, Any]]:
        if isinstance(gpu_info.get("primary"), dict):
            return gpu_info["primary"]
        all_gpus = gpu_info.get("all_gpus") or gpu_info.get("gpus") or []
        return all_gpus[0] if all_gpus else None

    def _compute_memory_pressure(self, gpu_info: dict[str, Any], ram_info: dict[str, Any]) -> str:
        primary_gpu = self._extract_primary_gpu(gpu_info) or {}
        free_vram_mb = float(primary_gpu.get("vram_free_mb") or 0.0)
        total_vram_mb = float(primary_gpu.get("vram_total_mb") or 0.0)
        free_ram_gb = float(ram_info.get("available_gb") or 0.0)
        reserve = self._vram_reserve_mb()

        if total_vram_mb > 0 and free_vram_mb < reserve:
            return "high"
        if free_ram_gb > 0 and free_ram_gb < self._high_pressure_ram_gb():
            return "high"
        if total_vram_mb > 0 and free_vram_mb < (reserve + 1024):
            return "moderate"
        if free_ram_gb > 0 and free_ram_gb < (self._high_pressure_ram_gb() + 2.0):
            return "moderate"
        return "low"

    def _fetch_ollama_ps(self) -> list[dict[str, Any]]:
        host = (getattr(settings, "OLLAMA_HOST", "") or "http://127.0.0.1:11434").replace("localhost", "127.0.0.1").rstrip("/")
        try:
            with httpx.Client(timeout=1.5) as client:
                r = client.get(f"{host}/api/ps")
                if r.status_code != 200:
                    return []
                return [
                    {
                        "name": m.get("name") or m.get("model"),
                        "size_mb": round((m.get("size") or 0) / (1024 * 1024), 1),
                        "size_vram_mb": round((m.get("size_vram") or 0) / (1024 * 1024), 1),
                        "context_length": m.get("context_length"),
                    }
                    for m in (r.json().get("models") or [])
                ]
        except Exception:
            return []

    def _fetch_comfy_queue(self) -> dict[str, Any]:
        url = (getattr(settings, "COMFYUI_URL", "") or "http://127.0.0.1:8188").rstrip("/")
        try:
            with httpx.Client(timeout=1.5) as client:
                r = client.get(f"{url}/queue")
                if r.status_code != 200:
                    return {"reachable": False, "running": 0, "pending": 0}
                qd = r.json()
                return {
                    "reachable": True,
                    "running": len(qd.get("queue_running") or []),
                    "pending": len(qd.get("queue_pending") or []),
                }
        except Exception:
            return {"reachable": False, "running": 0, "pending": 0}

    def get_status(self, force_refresh: bool = False) -> dict[str, Any]:
        """Return live GPU temperature, utilization, VRAM, RAM, loaded backends, and queue state."""
        gpu_info = hardware_service.detect_gpus(force_refresh=force_refresh)
        ram_info = hardware_service.detect_ram()
        primary_gpu = self._extract_primary_gpu(gpu_info)
        with self._cond:
            active = dict(self._active_job) if self._active_job else None
            waiting = [dict(j) for j in self._queue]
            last_owner = self._last_owner
            history = list(self._history)[-10:]

        return {
            "gpu": primary_gpu,
            "ram": ram_info,
            "memory_pressure": self._compute_memory_pressure(gpu_info, ram_info),
            "limits": {
                "single_slot_enabled": self._single_slot_enabled(),
                "vram_reserve_mb": self._vram_reserve_mb(),
                "queue_timeout_s": int(self._queue_timeout_s()),
                "ollama_num_parallel": int(getattr(settings, "OLLAMA_NUM_PARALLEL", 1) or 1),
                "ollama_max_loaded_models": int(getattr(settings, "OLLAMA_MAX_LOADED_MODELS", 1) or 1),
                "comfyui_reserve_vram_gb": float(getattr(settings, "COMFYUI_RESERVE_VRAM_GB", 1.0) or 1.0),
                "release_comfy_after_job": self._release_comfy_after_job(),
                "unload_ollama_for_image": self._unload_ollama_for_image(),
                "high_pressure_ram_gb": self._high_pressure_ram_gb(),
            },
            "backends": {
                "ollama_loaded_models": self._fetch_ollama_ps(),
                "comfyui_queue": self._fetch_comfy_queue(),
            },
            "scheduler": {
                "active_job": active,
                "queue_depth": len(waiting),
                "waiting_jobs": waiting,
                "last_owner": last_owner,
                "recent_jobs": history,
            },
        }

    # ── Graceful resource release helpers ───────────────────────────────────

    def unload_ollama_models(self) -> list[str]:
        """Unload currently resident Ollama models cleanly via `keep_alive: 0`."""
        host = (getattr(settings, "OLLAMA_HOST", "") or "http://127.0.0.1:11434").replace("localhost", "127.0.0.1").rstrip("/")
        unloaded: list[str] = []
        try:
            with httpx.Client(timeout=8.0) as client:
                r = client.get(f"{host}/api/ps", timeout=3.0)
                if r.status_code != 200:
                    return unloaded
                for m in (r.json().get("models") or []):
                    mname = m.get("name") or m.get("model")
                    if not mname:
                        continue
                    logger.info(f"[GPU] Unloading Ollama model '{mname}' to maintain VRAM headroom.")
                    client.post(f"{host}/api/generate", json={"model": mname, "keep_alive": 0}, timeout=10.0)
                    unloaded.append(str(mname))
        except Exception as exc:
            logger.debug(f"[GPU] Ollama unload skipped: {exc}")
        return unloaded

    def release_comfyui_vram(self) -> bool:
        """Ask ComfyUI to unload cached models and release VRAM (`POST /free`)."""
        url = (getattr(settings, "COMFYUI_URL", "") or "http://127.0.0.1:8188").rstrip("/")
        try:
            with httpx.Client(timeout=5.0) as client:
                r = client.post(f"{url}/free", json={"unload_models": True, "free_memory": True})
                ok = r.status_code < 400
                if ok:
                    logger.info("[GPU] Released ComfyUI VRAM via POST /free.")
                return ok
        except Exception as exc:
            logger.debug(f"[GPU] ComfyUI VRAM release skipped: {exc}")
            return False

    def release_all(self) -> dict[str, Any]:
        """On-demand clean release of cached Ollama and ComfyUI VRAM."""
        return {
            "ollama_unloaded": self.unload_ollama_models(),
            "comfyui_freed": self.release_comfyui_vram(),
            "status": self.get_status(force_refresh=True),
        }

    # ── Single-slot FIFO queue acquisition ──────────────────────────────────

    def _acquire_slot(self, owner: str, label: str, timeout_s: Optional[float] = None) -> dict[str, Any]:
        enqueued_at = time.monotonic()
        ticket = {
            "id": uuid.uuid4().hex[:8],
            "owner": owner,
            "label": label,
            "enqueued_at": time.time(),
            "started_at": None,
            "wait_s": 0.0,
        }
        deadline = enqueued_at + (timeout_s if timeout_s is not None else self._queue_timeout_s())

        with self._cond:
            if not self._single_slot_enabled():
                ticket["started_at"] = time.time()
                return ticket

            self._queue.append(ticket)
            while self._active_job is not None or self._queue[0]["id"] != ticket["id"]:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    try:
                        self._queue.remove(ticket)
                    except ValueError:
                        pass
                    self._cond.notify_all()
                    raise GpuQueueTimeoutError(
                        f"Timed out waiting for GPU slot ({owner}: {label}). "
                        f"Active job: {self._active_job.get('owner') if self._active_job else 'none'}."
                    )
                self._cond.wait(timeout=min(remaining, 0.5))

            self._queue.popleft()
            ticket["started_at"] = time.time()
            ticket["wait_s"] = round(time.monotonic() - enqueued_at, 3)
            prev_owner = self._last_owner
            self._active_job = ticket

        # Cross-backend VRAM handoff outside lock (never hold mutex across HTTP I/O)
        try:
            if owner == "comfyui" and self._unload_ollama_for_image():
                self.unload_ollama_models()
            elif owner == "ollama" and prev_owner == "comfyui":
                self.release_comfyui_vram()
        except Exception as exc:
            logger.debug(f"[GPU] Cross-backend handoff warning ({prev_owner} -> {owner}): {exc}")

        if ticket["wait_s"] > 0.05:
            logger.info(f"[GPU] Slot acquired for {owner} ({label}) after waiting {ticket['wait_s']:.2f}s.")
        return ticket

    def _release_slot(self, ticket: dict[str, Any]) -> None:
        owner = ticket.get("owner") or ""
        if owner == "comfyui" and self._release_comfy_after_job():
            self.release_comfyui_vram()

        ended_at = time.time()
        started_at = ticket.get("started_at") or ended_at
        record = {
            "id": ticket.get("id"),
            "owner": owner,
            "label": ticket.get("label"),
            "wait_s": ticket.get("wait_s", 0.0),
            "duration_s": round(max(0.0, ended_at - started_at), 3),
            "finished_at": ended_at,
        }
        with self._cond:
            self._history.append(record)
            if self._single_slot_enabled() and self._active_job and self._active_job.get("id") == ticket.get("id"):
                self._active_job = None
                self._last_owner = owner
            self._cond.notify_all()

    @contextmanager
    def acquire_sync(self, owner: str, label: str = "job", timeout_s: Optional[float] = None) -> Iterator[dict[str, Any]]:
        ticket = self._acquire_slot(owner, label, timeout_s=timeout_s)
        try:
            yield ticket
        finally:
            self._release_slot(ticket)

    @asynccontextmanager
    async def acquire_async(self, owner: str, label: str = "job", timeout_s: Optional[float] = None) -> AsyncIterator[dict[str, Any]]:
        ticket = await asyncio.to_thread(self._acquire_slot, owner, label, timeout_s)
        try:
            yield ticket
        finally:
            await asyncio.to_thread(self._release_slot, ticket)


gpu_resource_manager = GpuResourceManager()
