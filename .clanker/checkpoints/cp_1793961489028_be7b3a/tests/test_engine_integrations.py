"""
Automated unit & integration tests for Open-Source Engine Integrations:
- OpenAI Codex CLI
- n8n Workflow Automation Engine
- Ollama Local AI Inference
- Integration Manager & FastAPI Routes
"""
import os
import unittest
from pathlib import Path
from fastapi.testclient import TestClient

from app.main import create_app
from app.services.codex_service import codex_service
from app.services.n8n_service import n8n_service
from app.services.integration_manager import integration_manager
from app.services.ollama_service import ollama_service
from app.ai.tools import registry, CODING_TOOLS, GENERAL_TOOLS


class TestEngineIntegrations(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = create_app()
        cls.client = TestClient(cls.app)

    def test_01_codex_cli_detection(self):
        """Verify Codex CLI is installed and detectable."""
        installed = codex_service.is_installed()
        self.assertTrue(installed, "Codex CLI should be discoverable in PATH or npm appdata")
        version = codex_service.get_version()
        self.assertIsNotNone(version, "Codex CLI version should be returned")
        self.assertTrue(len(version) > 0, "Codex version should not be empty")

    def test_02_codex_status_metadata(self):
        """Verify Codex status returns structured metadata."""
        status = codex_service.get_status()
        self.assertTrue(status["installed"])
        self.assertIn("version", status)
        self.assertIn("executable", status)
        self.assertIn("configured_model", status)
        self.assertEqual(status["provider"], "ollama")
        self.assertTrue(status["ollama_ready"])

    def test_03_codex_workspace_isolation_guards(self):
        """Verify that path traversal and system roots are rejected."""
        # Non-existent path
        with self.assertRaises(ValueError):
            codex_service.validate_workspace("C:\\NonExistentPath\\12345_fake")

        # System root
        with self.assertRaises(ValueError):
            codex_service.validate_workspace("C:\\")

        # Valid workspace
        valid_path = Path(".").resolve()
        res = codex_service.validate_workspace(str(valid_path))
        self.assertEqual(res, valid_path)

    def test_04_codex_ollama_configuration_writer(self):
        """Verify configure_ollama writes a valid ~/.codex/config.toml."""
        ok = codex_service.configure_ollama(model="qwen2.5-coder:7b")
        self.assertTrue(ok)
        config = codex_service.get_config()
        self.assertEqual(config.get("model"), "qwen2.5-coder:7b")
        self.assertEqual(config.get("model_provider"), "ollama")

    def test_05_n8n_detection_and_status(self):
        """Verify n8n is installed and detectable."""
        installed = n8n_service.is_installed()
        self.assertTrue(installed, "n8n should be discoverable in PATH or npm appdata")
        version = n8n_service.get_version()
        self.assertIsNotNone(version)
        self.assertTrue(len(version) > 0)

        status = n8n_service.get_status()
        self.assertTrue(status["installed"])
        self.assertEqual(status["port"], 5678)
        self.assertEqual(status["url"], "http://127.0.0.1:5678")

    def test_06_n8n_workflows_retrieval(self):
        """Verify reading workflows from n8n's SQLite database."""
        workflows = n8n_service.list_workflows()
        self.assertIsInstance(workflows, list)
        self.assertTrue(len(workflows) >= 1, "Should discover at least 1 imported n8n workflow")
        wf_names = [w["name"] for w in workflows]
        self.assertTrue(
            any("Clanker" in name for name in wf_names),
            f"Expected a Clanker workflow in n8n workflows: {wf_names}",
        )

    def test_07_n8n_execution_history_query(self):
        """Verify querying execution history from n8n database."""
        executions = n8n_service.get_executions(limit=10)
        self.assertIsInstance(executions, list)
        if executions:
            first = executions[0]
            self.assertIn("id", first)
            self.assertIn("workflow_id", first)
            self.assertIn("status", first)

    def test_08_integration_manager_aggregation(self):
        """Verify central integration manager aggregates all engine states."""
        status = integration_manager.get_all_status()
        self.assertIn("ready", status)
        self.assertIn("ollama", status)
        self.assertIn("codex", status)
        self.assertIn("n8n", status)
        self.assertIn("active_workspace", status)

        self.assertTrue(status["codex"]["installed"])
        self.assertTrue(status["n8n"]["installed"])

        wizard = integration_manager.get_setup_wizard_data()
        self.assertIn("missing_requirements", wizard)
        self.assertIn("all_healthy", wizard)

    def test_09_integration_api_routes(self):
        """Verify HTTP endpoints for integrations."""
        # Status
        r = self.client.get("/api/integrations/status")
        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertIn("codex", data)
        self.assertIn("n8n", data)

        # Wizard
        r = self.client.get("/api/integrations/wizard")
        self.assertEqual(r.status_code, 200)

        # n8n workflows
        r = self.client.get("/api/integrations/n8n/workflows")
        self.assertEqual(r.status_code, 200)
        self.assertIsInstance(r.json(), list)

        # n8n executions
        r = self.client.get("/api/integrations/n8n/executions")
        self.assertEqual(r.status_code, 200)

        # Codex configure
        r = self.client.post(
            "/api/integrations/codex/configure",
            json={"model": "qwen2.5-coder:7b"},
        )
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json().get("success"))

    def test_10_tools_registration(self):
        """Verify delegate_to_codex and trigger_n8n_workflow are in tool registries."""
        self.assertIn("delegate_to_codex", CODING_TOOLS)
        self.assertIn("delegate_to_codex", GENERAL_TOOLS)
        self.assertIn("trigger_n8n_workflow", CODING_TOOLS)
        self.assertIn("trigger_n8n_workflow", GENERAL_TOOLS)

        self.assertIsNotNone(registry.get("delegate_to_codex"))
        self.assertIsNotNone(registry.get("trigger_n8n_workflow"))

    def test_11_bridged_workflows_in_workflow_routes(self):
        """Verify /api/workflows includes bridged n8n workflows."""
        r = self.client.get("/api/workflows")
        self.assertEqual(r.status_code, 200)
        wfs = r.json()
        n8n_bridged = [w for w in wfs if w.get("is_n8n")]
        self.assertTrue(len(n8n_bridged) >= 1, "Should bridge n8n workflows into /api/workflows")


if __name__ == "__main__":
    unittest.main()

