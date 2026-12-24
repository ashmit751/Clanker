"""Tests for Clanker conservative GPU resource manager and single-slot FIFO queue."""
from __future__ import annotations

import threading
import time
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services.gpu_resource_manager import GpuQueueTimeoutError, GpuResourceManager


def test_fifo_queue_serializes_ollama_and_comfyui_without_overlap():
    mgr = GpuResourceManager()
    events: list[tuple[str, str, float]] = []
    active = 0
    max_active = 0
    guard = threading.Lock()

    with patch.object(mgr, "unload_ollama_models", return_value=[]), \
         patch.object(mgr, "release_comfyui_vram", return_value=True):

        def worker(owner: str, hold_s: float):
            nonlocal active, max_active
            with mgr.acquire_sync(owner, label=f"job-{owner}"):
                with guard:
                    active += 1
                    max_active = max(max_active, active)
                    events.append((owner, "start", time.monotonic()))
                time.sleep(hold_s)
                with guard:
                    events.append((owner, "end", time.monotonic()))
                    active -= 1

        t1 = threading.Thread(target=worker, args=("ollama", 0.15))
        t2 = threading.Thread(target=worker, args=("comfyui", 0.12))
        t1.start()
        time.sleep(0.03)
        t2.start()
        t1.join(timeout=5)
        t2.join(timeout=5)

    assert max_active == 1
    assert len(events) == 4
    assert events[0][0] == "ollama" and events[1][0] == "ollama"
    assert events[2][0] == "comfyui" and events[3][0] == "comfyui"


def test_handoff_unloads_ollama_and_releases_comfyui():
    mgr = GpuResourceManager()
    with patch.object(mgr, "unload_ollama_models", return_value=["qwen3:8b"]) as mock_un, \
         patch.object(mgr, "release_comfyui_vram", return_value=True) as mock_rel:
        with mgr.acquire_sync("comfyui", "render"):
            mock_un.assert_called_once()
        mock_rel.assert_called_once()


def test_queue_timeout_cleans_up_waiter_without_deadlock():
    mgr = GpuResourceManager()
    held = threading.Event()
    release = threading.Event()

    def holder():
        with mgr.acquire_sync("ollama", "long-job"):
            held.set()
            release.wait(timeout=3)

    t = threading.Thread(target=holder)
    t.start()
    assert held.wait(timeout=2)
    with pytest.raises(GpuQueueTimeoutError):
        with mgr.acquire_sync("comfyui", "impatient", timeout_s=0.15):
            pass
    release.set()
    t.join(timeout=3)

    st = mgr.get_status()
    assert st["scheduler"]["active_job"] is None
    assert st["scheduler"]["queue_depth"] == 0


def test_memory_pressure_classification():
    mgr = GpuResourceManager()
    assert mgr._compute_memory_pressure({"primary": {"vram_total_mb": 8151, "vram_free_mb": 500}}, {"available_gb": 6.0}) == "high"
    assert mgr._compute_memory_pressure({"primary": {"vram_total_mb": 8151, "vram_free_mb": 5000}}, {"available_gb": 1.2}) == "high"
    assert mgr._compute_memory_pressure({"primary": {"vram_total_mb": 8151, "vram_free_mb": 1500}}, {"available_gb": 5.0}) == "moderate"
    assert mgr._compute_memory_pressure({"primary": {"vram_total_mb": 8151, "vram_free_mb": 6000}}, {"available_gb": 7.0}) == "low"


def test_gpu_status_endpoint_exposes_telemetry_and_limits():
    client = TestClient(app)
    r = client.get("/api/runtime/gpu/status?refresh=true")
    assert r.status_code == 200
    data = r.json()
    assert data["gpu"] is not None
    assert data["gpu"]["vram_total_mb"] > 0
    assert data["gpu"]["vram_free_mb"] >= 0
    assert "temperature_c" in data["gpu"]
    assert "utilization_pct" in data["gpu"]
    assert data["memory_pressure"] in ("low", "moderate", "high")
    assert data["limits"]["ollama_num_parallel"] == 1
    assert data["limits"]["ollama_max_loaded_models"] == 1
    assert data["limits"]["vram_reserve_mb"] == 1024
    assert data["limits"]["comfyui_reserve_vram_gb"] == 1.0
    assert data["limits"]["single_slot_enabled"] is True
    assert "scheduler" in data and "backends" in data
