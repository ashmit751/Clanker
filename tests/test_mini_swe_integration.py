"""
Automated unit & integration tests for mini-SWE-agent integration in Clanker:
- mini-SWE-agent detection & version (2.4.6)
- Workspace isolation & path safety guards
- Engine selection (Codex CLI vs mini-SWE-agent)
- Integration routes (/api/integrations/mini-swe/*, /api/integrations/engines/*)
- Tool registry verification (delegate_to_mini_swe)
"""
import os
import unittest
from pathlib import Path
from fastapi.testclient import TestClient

from app.main import create_app
from app.services.mini_swe_service import mini_swe_service
from app.services.integration_manager import integration_manager
from app.ai.tools import registry, CODING_TOOLS, GENERAL_TOOLS


class TestMiniSweIntegration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = create_app()
        cls.client = TestClient(cls.app)

    def test_01_mini_swe_detection(self):
        """Verify mini-SWE-agent dedicated python environment is discovered."""
        installed = mini_swe_service.is_installed()
        self.assertTrue(installed, "mini-SWE-agent dedicated venv should be discoverable")
        version = mini_swe_service.get_version()
        self.assertIsNotNone(version, "mini-SWE-agent version should be queryable")
        self.assertEqual(version, "2.4.6", "Expected mini-SWE-agent version 2.4.6")

    def test_02_mini_swe_status_metadata(self):
        """Verify mini-SWE status returns structured metadata."""
        status = mini_swe_service.get_status()
        self.assertTrue(status["installed"])
        self.assertEqual(status["version"], "2.4.6")
        self.assertIn("python_path", status)
        self.assertIn("repo_path", status)
        self.assertIn("git_bash_path", status)
        self.assertTrue(status["git_bash_ready"])
        self.assertIn("configured_model", status)
        self.assertEqual(status["provider"], "ollama (litellm)")

    def test_03_mini_swe_workspace_isolation_guards(self):
        """Verify that invalid paths and system roots are rejected."""
        # Non-existent directory
        with self.assertRaises(ValueError):
            mini_swe_service.validate_workspace("C:\\NonExistentPath\\12345_fake_folder")

        # System root
        with self.assertRaises(ValueError):
            mini_swe_service.validate_workspace("C:\\")

        # Drive E root
        with self.assertRaises(ValueError):
            mini_swe_service.validate_workspace("E:\\")

        # Valid workspace
        valid_path = Path(".").resolve()
        res = mini_swe_service.validate_workspace(str(valid_path))
        self.assertEqual(res, valid_path)

    def test_04_integration_manager_engine_selection(self):
        """Verify switching active coding execution engines."""
        # Initial active engine
        active = integration_manager.get_active_engine()
        self.assertIn(active, ("codex", "mini-swe"))

        # Switch to mini-swe
        ok = integration_manager.set_active_engine("mini-swe")
        self.assertTrue(ok)
        self.assertEqual(integration_manager.get_active_engine(), "mini-swe")

        # Switch back to codex
        ok = integration_manager.set_active_engine("codex")
        self.assertTrue(ok)
        self.assertEqual(integration_manager.get_active_engine(), "codex")

        # Invalid engine name
        with self.assertRaises(ValueError):
            integration_manager.set_active_engine("unsupported-engine-xyz")

        # Verify available engines list
        engines = integration_manager.get_available_engines()
        engine_ids = [e["id"] for e in engines]
        self.assertIn("codex", engine_ids)
        self.assertIn("mini-swe", engine_ids)

    def test_05_api_endpoints(self):
        """Verify FastAPI REST endpoints for mini-SWE and engines."""
        # GET /api/integrations/mini-swe/status
        res = self.client.get("/api/integrations/mini-swe/status")
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertTrue(data.get("installed"))
        self.assertEqual(data.get("version"), "2.4.6")

        # GET /api/integrations/engines
        res = self.client.get("/api/integrations/engines")
        self.assertEqual(res.status_code, 200)
        engines_data = res.json()
        self.assertIn("active_engine", engines_data)
        self.assertIn("engines", engines_data)

        # POST /api/integrations/engines/select
        res = self.client.post("/api/integrations/engines/select", json={"engine": "mini-swe"})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json().get("active_engine"), "mini-swe")

        res = self.client.post("/api/integrations/engines/select", json={"engine": "codex"})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json().get("active_engine"), "codex")

        # Aggregated status includes mini_swe and active_engine
        res = self.client.get("/api/integrations/status")
        self.assertEqual(res.status_code, 200)
        st = res.json()
        self.assertIn("mini_swe", st)
        self.assertIn("active_engine", st)
        self.assertEqual(st["mini_swe"]["version"], "2.4.6")

    def test_06_tool_registration(self):
        """Verify delegate_to_mini_swe is registered in Clanker's AI tools."""
        self.assertIsNotNone(registry.get("delegate_to_mini_swe"))
        self.assertIn("delegate_to_mini_swe", CODING_TOOLS)
        self.assertIn("delegate_to_mini_swe", GENERAL_TOOLS)
        desc_info = registry._descriptions.get("delegate_to_mini_swe")
        self.assertIsNotNone(desc_info)
        self.assertIn("mini-SWE-agent", desc_info["description"])
        self.assertIn("instruction", desc_info["schema"])


if __name__ == "__main__":
    unittest.main()
