"""
Integration and regression test suite for Bonsai 2 27B local AI integration.
Verifies service structure, status reporting, provider routing, API routes,
and live inference streaming.
"""
import unittest
import asyncio
from pathlib import Path
from fastapi.testclient import TestClient

from app.main import create_app
from app.core.config import settings
from app.services.bonsai_service import bonsai_service, BonsaiService
from app.services.ollama_service import ollama_service
from app.ai.chat_engine import _get_model_service


class TestBonsaiIntegration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = create_app()
        cls.client = TestClient(cls.app)

    def test_01_service_initialization(self):
        """Verify Bonsai service initializes with proper paths and configuration."""
        self.assertEqual(bonsai_service.model_name, "Bonsai-2-27B")
        self.assertIn("127.0.0.1", bonsai_service.host)
        self.assertTrue(str(bonsai_service.demo_dir).startswith("E:"))

    def test_02_status_structure(self):
        """Verify status dictionary contains all expected metadata and GPU info."""
        status = bonsai_service.get_status()
        self.assertIn("name", status)
        self.assertIn("parameter_count", status)
        self.assertEqual(status["parameter_count"], "27B")
        self.assertIn("format", status)
        self.assertIn("runtime", status)
        self.assertIn("gpu", status)
        self.assertIn("context_window", status)
        self.assertIn("running", status)

    def test_03_api_routes(self):
        """Verify /api/bonsai routes respond with expected JSON schemas."""
        res_status = self.client.get("/api/bonsai/status")
        self.assertEqual(res_status.status_code, 200)
        data = res_status.json()
        self.assertEqual(data["name"], "Bonsai-2-27B")
        self.assertEqual(data["parameter_count"], "27B")

        res_health = self.client.get("/api/bonsai/health")
        self.assertEqual(res_health.status_code, 200)
        health_data = res_health.json()
        self.assertIn("status", health_data)

    def test_04_model_list_includes_bonsai(self):
        """Verify /api/ollama/models includes Bonsai 2 27B alongside Ollama models."""
        res = self.client.get("/api/ollama/models")
        self.assertEqual(res.status_code, 200)
        data = res.json()
        models = data.get("models", [])
        bonsai_entry = next((m for m in models if m.get("name") == "Bonsai-2-27B"), None)
        self.assertIsNotNone(bonsai_entry, "Bonsai-2-27B should be listed in /api/ollama/models")
        self.assertEqual(bonsai_entry.get("provider"), "bonsai")

    def test_05_provider_routing_logic(self):
        """Verify _get_model_service routes dynamically based on model name."""
        svc_bonsai = _get_model_service("Bonsai-2-27B")
        self.assertEqual(svc_bonsai.__class__.__name__, "BonsaiService")

        svc_bonsai_lower = _get_model_service("bonsai-2-27b")
        self.assertEqual(svc_bonsai_lower.__class__.__name__, "BonsaiService")

        svc_ollama = _get_model_service("qwen2.5-coder:7b")
        self.assertEqual(svc_ollama.__class__.__name__, "OllamaService")

        svc_qwen = _get_model_service("qwen3:8b")
        self.assertEqual(svc_qwen.__class__.__name__, "OllamaService")

    def test_06_live_bonsai_streaming_if_running(self):
        """If Bonsai llama-server is currently online, verify live token streaming."""
        status = bonsai_service.get_status()
        if not status.get("running"):
            self.skipTest("Bonsai server is not running on port 8080.")

        async def run_chat():
            chunks = []
            async for chunk_type, text in bonsai_service.chat_stream(
                "Bonsai-2-27B",
                [{"role": "user", "content": "Reply with only 'ONLINE'."}],
                options={"max_tokens": 64}
            ):
                chunks.append((chunk_type, text))
            return chunks

        chunks = asyncio.run(run_chat())
        self.assertTrue(len(chunks) > 0, "Should receive at least one streamed chunk")
        all_text = "".join(text for _, text in chunks)
        self.assertTrue(len(all_text) > 0)


if __name__ == "__main__":
    unittest.main()

