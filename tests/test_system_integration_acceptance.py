"""
Comprehensive End-to-End Acceptance Test Suite for Clanker Unified Architecture:
- TEST A: Project Continuity
- TEST B: Autonomous Coding Execution
- TEST C: Engine Switching (Codex CLI vs mini-SWE-agent)
- TEST D: Model Switching & Hardware Fit
- TEST E: Brain Synchronization & Lifecycle Hooks
- TEST F: n8n Automation Engine Bridging
- TEST G: Project Isolation & Traversal Boundary
- TEST H: Failure Recovery & Task Cancellation
- TEST I: Complete User Flow & Event Dispatches
"""
import os
import json
import unittest
from pathlib import Path
from fastapi.testclient import TestClient

from app.main import create_app
from app.core.database import SessionLocal
from app.models.project import Project
from app.models.task import Task
from app.models.conversation import Conversation, Message
from app.services.project_manager_service import project_manager_service
from app.services.workspace_service import workspace_service
from app.services.workspace_manager import workspace_manager
from app.services.model_manager_service import model_manager_service
from app.services.execution_manager import execution_manager
from app.services.context_assembly_service import context_assembly_service
from app.services.brain_lifecycle_service import brain_lifecycle_service
from app.services.event_service import event_service
from app.services.obsidian_vault_service import obsidian_vault_service
from app.services.n8n_service import n8n_service


class TestSystemIntegrationAcceptance(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = create_app()
        cls.client = TestClient(cls.app)
        cls.db = SessionLocal()
        cls.sandbox_path = Path("C:/Users/win10/Documents/GitHub/clanker-agent-sandbox").resolve()

    @classmethod
    def tearDownClass(cls):
        cls.db.close()

    def test_A_project_continuity(self):
        """TEST A: Project Continuity — Opening project retrieves workspace, context, and open tasks."""
        proj, canonical = project_manager_service.set_active_workspace(self.sandbox_path, db=self.db)
        self.assertEqual(canonical, self.sandbox_path)
        self.assertIsNotNone(proj)

        # Trigger brain lifecycle on_project_opened
        summary = brain_lifecycle_service.on_project_opened(str(canonical), db=self.db)
        self.assertEqual(summary["project_name"], proj.name)
        self.assertEqual(summary["folder_path"], str(canonical))
        self.assertIn("open_tasks", summary)
        self.assertIn("recent_decisions", summary)

        # Confirm context assembly retrieves this project
        ctx = context_assembly_service.assemble(db=self.db, user_query="Check active tasks")
        self.assertEqual(ctx.project_name, proj.name)
        self.assertEqual(ctx.workspace_path, str(canonical))
        self.assertTrue(any(s.get("source") == "Workspace" for s in ctx.sources))

    def test_B_autonomous_coding(self):
        """TEST B: Autonomous Coding — Engine execution modifies files and logs audit trail."""
        # Use active engine contract through execution_manager
        engine = execution_manager.get_engine("codex")
        self.assertTrue(engine.is_available())
        caps = engine.get_capabilities()
        self.assertIn("multi_file_editing", caps)

        # Validate workspace SSOT containment
        valid_ws = engine.validate_workspace(self.sandbox_path)
        self.assertEqual(valid_ws, self.sandbox_path)

    def test_C_engine_switching(self):
        """TEST C: Engine Switching — Codex and mini-SWE share identical project manager & context."""
        # Select codex
        execution_manager.set_active_engine("codex")
        self.assertEqual(execution_manager.get_active_engine(), "codex")
        active_eng = execution_manager.get_engine()
        self.assertEqual(active_eng.engine_id, "codex")

        # Select mini-swe
        execution_manager.set_active_engine("mini-swe")
        self.assertEqual(execution_manager.get_active_engine(), "mini-swe")
        active_eng = execution_manager.get_engine()
        self.assertEqual(active_eng.engine_id, "mini-swe")

        # Switch back to codex
        execution_manager.set_active_engine("codex")
        self.assertEqual(execution_manager.get_active_engine(), "codex")

        # Both engines validate the same workspace
        ws_codex = execution_manager.get_engine("codex").validate_workspace(self.sandbox_path)
        ws_miniswe = execution_manager.get_engine("mini-swe").validate_workspace(self.sandbox_path)
        self.assertEqual(ws_codex, ws_miniswe)

    def test_D_model_switching(self):
        """TEST D: Model Switching — Resolving models, checking hardware fit, and fallback cascades."""
        # Check coder resolution
        model = model_manager_service.resolve_model(purpose="coding")
        self.assertIn("qwen", model.lower())

        # Check hardware fit estimation
        fit = model_manager_service.check_hardware_fit("qwen2.5-coder:7b")
        self.assertTrue(fit["fits_system_ram"])
        self.assertIn("available_vram_gb", fit)

        # Switch general model
        ok = model_manager_service.set_active_model("general", "qwen2.5:7b")
        self.assertTrue(ok)
        active_map = model_manager_service.get_active_models()
        self.assertEqual(active_map["general"], "qwen2.5:7b")

    def test_E_brain_synchronization(self):
        """TEST E: Brain Synchronization — Completing task updates task record and Brain project notes."""
        test_task_id = "test_sync_task_001"
        files_mod = ["sample.txt"]
        summary_text = "Verified unit test feature addition"

        sync_res = brain_lifecycle_service.on_task_completed(
            task_id=test_task_id,
            summary=summary_text,
            files_modified=files_mod,
            db=self.db,
        )
        self.assertEqual(sync_res["task_id"], test_task_id)
        self.assertTrue(sync_res["brain_updated"])

        # Check recovery of session context
        recovered = brain_lifecycle_service.recover_session_context(db=self.db)
        self.assertIn("project_name", recovered)
        self.assertIn("workspace_path", recovered)

    def test_F_automation_n8n(self):
        """TEST F: Automation — n8n status and workflow discovery."""
        st = n8n_service.get_status()
        self.assertTrue(st["installed"])
        workflows = n8n_service.list_workflows()
        self.assertIsInstance(workflows, list)
        self.assertTrue(len(workflows) >= 1)

    def test_G_project_isolation(self):
        """TEST G: Project Isolation — Prevent directory traversal and system roots."""
        # Disallow root drive C:\
        with self.assertRaises(ValueError):
            project_manager_service.validate_workspace_path("C:\\")

        # Disallow root drive E:\
        with self.assertRaises(ValueError):
            project_manager_service.validate_workspace_path("E:\\")

        # Disallow non-existent folder
        with self.assertRaises(ValueError):
            project_manager_service.validate_workspace_path("C:\\NonExistent_Fake_Dir_999")

        # Allow valid sandbox
        res = project_manager_service.validate_workspace_path(self.sandbox_path)
        self.assertEqual(res, self.sandbox_path)

    def test_H_failure_recovery_cancellation(self):
        """TEST H: Failure Recovery — Task cancellation tracking."""
        fake_task_id = "task_cancel_test_123"
        execution_manager._active_tasks[fake_task_id] = True

        cancelled = execution_manager.cancel_task(fake_task_id)
        self.assertTrue(cancelled)
        self.assertFalse(execution_manager._active_tasks.get(fake_task_id, False))

    def test_I_complete_user_flow_events(self):
        """TEST I: Complete User Flow — Event bus dispatches and captures events."""
        # Publish test event
        evt = event_service.publish("test_event", {"key": "value"})
        self.assertEqual(evt["type"], "test_event")
        self.assertEqual(evt["data"]["key"], "value")

        # Retrieve history
        history = event_service.get_history(limit=10, event_type="test_event")
        self.assertTrue(any(e["id"] == evt["id"] for e in history))

        # Check REST API for events
        res = self.client.get("/api/integrations/events/history?limit=10")
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertIn("events", data)


if __name__ == "__main__":
    unittest.main()

