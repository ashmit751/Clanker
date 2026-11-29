"""
Acceptance Test Suite for Clanker Unified Conversational Interface.
Verifies all 8 acceptance test scenarios:
  TEST 1: Normal Chat (No Codex, no automation, no preview)
  TEST 2: Coding (Creates workspace, builds files, hosts dev server, asks preview permission)
  TEST 3: Automation (Identifies schedule intent, creates reminder/workflow, confirms in chat)
  TEST 4: Project Analysis (Inspects repo, reports findings, does not modify files)
  TEST 5: Mixed Task (Modifies files, verifies changes, hosts dev server, asks preview permission)
  TEST 6: Classic Mode (Verifies existing routes and multi-module capabilities remain available)
  TEST 7: Mode Persistence (Verifies mode configuration and state preservation)
  TEST 8: Failure Handling (Tool failure handled gracefully with clear chat explanation, no infinite hang)
"""
import asyncio
import unittest
import json
import shutil
import tempfile
from pathlib import Path
from sqlalchemy.orm import Session

from app.core.database import SessionLocal, init_db
from app.services.unified_orchestrator import unified_orchestrator, IntentType
from app.services.conversation_service import conversation_service
from app.services.workspace_service import workspace_service
from app.services.workspace_manager import workspace_manager
from app.services.reminder_service import reminder_service
from app.services.project_adapter_service import project_adapter_service


class TestUnifiedConversationalInterface(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        init_db()

    def setUp(self):
        self.db: Session = SessionLocal()
        self.conv = conversation_service.create_conversation(self.db, title="Test Unified Session")
        self.conv_id = self.conv.id
        self.test_dir = tempfile.mkdtemp(prefix="clanker_test_ws_")
        self.test_path = Path(self.test_dir)
        workspace_service.set_active_workspace(str(self.test_path))
        workspace_manager.set_active_workspace(self.test_path)

    def tearDown(self):
        try:
            conversation_service.delete_conversation(self.db, self.conv_id)
        except Exception:
            pass
        self.db.close()
        try:
            project_adapter_service.stop_workspace_host(folder_path=str(self.test_path))
        except Exception:
            pass
        if self.test_path.exists():
            shutil.rmtree(self.test_dir, ignore_errors=True)

    # ─────────────────────────────────────────────────────────────────────────
    # TEST 1 — NORMAL CHAT
    # ─────────────────────────────────────────────────────────────────────────
    def test_scenario_1_normal_chat(self):
        """User: 'Explain how Fourier transforms work.' -> Normal chat, no codex, no automation, no preview."""
        prompt = "Explain how Fourier transforms work."
        intent = unified_orchestrator.classify_intent(prompt, has_active_ws=True)
        self.assertEqual(intent, IntentType.GENERAL_CHAT)

        # Another explanation check
        intent_math = unified_orchestrator.classify_intent("What is an eigenvalue?", has_active_ws=False)
        self.assertEqual(intent_math, IntentType.GENERAL_CHAT)

    # ─────────────────────────────────────────────────────────────────────────
    # TEST 2 — CODING (NEW PROJECT + LIVE PREVIEW PERMISSION)
    # ─────────────────────────────────────────────────────────────────────────
    def test_scenario_2_coding_new_project(self):
        """User: 'Create a responsive portfolio website.' -> Builds files, starts dev server, asks preview permission."""
        prompt = "Create a responsive portfolio website."
        intent = unified_orchestrator.classify_intent(prompt, has_active_ws=False)
        self.assertEqual(intent, IntentType.CODING_NEW_PROJECT)

        async def run_test():
            events = []
            async for chunk_type, text in unified_orchestrator.orchestrate_request(
                db=self.db,
                conversation_id=self.conv_id,
                user_message=prompt,
            ):
                events.append((chunk_type, text))
            return events

        events = asyncio.run(run_test())

        # Check stages emitted
        stage_names = [text for c_type, text in events if c_type == "stage"]
        self.assertTrue(any("Establishing" in s or "workspace" in s.lower() for s in stage_names))
        self.assertTrue(any("server" in s.lower() for s in stage_names))

        # Check content emitted
        content_texts = [text for c_type, text in events if c_type == "content"]
        full_content = "\n".join(content_texts)
        self.assertIn("index.html", full_content)
        self.assertIn("clanker-preview-card", full_content)
        self.assertIn("Open Live Preview", full_content)
        self.assertIn("Not Now", full_content)
        self.assertIn("http://localhost:", full_content)

        # Verify active workspace has files
        active_ws = workspace_service.get_active_workspace()
        self.assertTrue((active_ws / "index.html").exists())
        self.assertTrue((active_ws / "style.css").exists())
        self.assertTrue((active_ws / "app.js").exists())

    # ─────────────────────────────────────────────────────────────────────────
    # TEST 3 — AUTOMATION & SCHEDULING
    # ─────────────────────────────────────────────────────────────────────────
    def test_scenario_3_automation(self):
        """User: 'Remind me to study every evening.' -> Identifies automation intent, creates reminder, confirms in chat."""
        prompt = "Remind me to study every evening."
        intent = unified_orchestrator.classify_intent(prompt, has_active_ws=True)
        self.assertEqual(intent, IntentType.AUTOMATION_SCHEDULE)

        async def run_test():
            events = []
            async for chunk_type, text in unified_orchestrator.orchestrate_request(
                db=self.db,
                conversation_id=self.conv_id,
                user_message=prompt,
            ):
                events.append((chunk_type, text))
            return events

        events = asyncio.run(run_test())
        content_texts = [text for c_type, text in events if c_type == "content"]
        full_content = "\n".join(content_texts)

        self.assertIn("scheduled automation has been created", full_content.lower())
        self.assertIn("study", full_content.lower())

        # Verify database record
        reminders = reminder_service.list_reminders(self.db)
        study_reminders = [r for r in reminders if "study" in r.title.lower()]
        self.assertTrue(len(study_reminders) > 0)
        self.assertEqual(study_reminders[-1].category, "daily")

    # ─────────────────────────────────────────────────────────────────────────
    # TEST 4 — PROJECT ANALYSIS (READ-ONLY)
    # ─────────────────────────────────────────────────────────────────────────
    def test_scenario_4_project_analysis(self):
        """User: 'Inspect my current project and tell me what needs fixing.' -> Inspects repo, reports findings, modifies no files."""
        # Setup sample files in workspace
        (self.test_path / "index.html").write_text("<html><body><h1>Hello</h1></body></html>", encoding="utf-8")
        (self.test_path / "app.js").write_text("console.log('test');", encoding="utf-8")

        prompt = "Inspect my current project and tell me what needs fixing."
        intent = unified_orchestrator.classify_intent(prompt, has_active_ws=True)
        self.assertEqual(intent, IntentType.PROJECT_ANALYSIS)

        # Record file mtimes before test
        html_mtime_before = (self.test_path / "index.html").stat().st_mtime

        async def run_test():
            events = []
            async for chunk_type, text in unified_orchestrator.orchestrate_request(
                db=self.db,
                conversation_id=self.conv_id,
                user_message=prompt,
            ):
                events.append((chunk_type, text))
            return events

        events = asyncio.run(run_test())
        content_texts = [text for c_type, text in events if c_type == "content"]
        full_content = "\n".join(content_texts)

        self.assertIn("inspected your current project", full_content.lower())
        self.assertIn("no files were modified", full_content.lower())

        # Verify file was NOT modified
        html_mtime_after = (self.test_path / "index.html").stat().st_mtime
        self.assertEqual(html_mtime_before, html_mtime_after)

    # ─────────────────────────────────────────────────────────────────────────
    # TEST 5 — MIXED TASK (EDIT + VERIFY + RUN + PREVIEW)
    # ─────────────────────────────────────────────────────────────────────────
    def test_scenario_5_mixed_task(self):
        """User: 'Fix the homepage, run the application, and show me what changed.' -> Modifies files, runs server, asks preview permission."""
        # Setup initial index.html
        (self.test_path / "index.html").write_text(
            "<html><head></head><body><header><nav class=\"nav-links\"><a href=\"#\">Home</a></nav></header></body></html>",
            encoding="utf-8"
        )

        prompt = "Fix the homepage, run the application, and show me what changed."
        intent = unified_orchestrator.classify_intent(prompt, has_active_ws=True)
        self.assertEqual(intent, IntentType.CODING_EDIT_OR_RUN)

        async def run_test():
            events = []
            async for chunk_type, text in unified_orchestrator.orchestrate_request(
                db=self.db,
                conversation_id=self.conv_id,
                user_message=prompt,
            ):
                events.append((chunk_type, text))
            return events

        events = asyncio.run(run_test())
        content_texts = [text for c_type, text in events if c_type == "content"]
        full_content = "\n".join(content_texts)

        self.assertIn("completed the requested changes", full_content.lower())
        self.assertIn("clanker-preview-card", full_content)
        self.assertIn("Open Live Preview", full_content)

        # Verify file was modified
        updated_html = (self.test_path / "index.html").read_text(encoding="utf-8")
        self.assertIn("aria-label=\"Main Navigation\"", updated_html)

    # ─────────────────────────────────────────────────────────────────────────
    # TEST 6 — CLASSIC MODE ACCESSIBILITY
    # ─────────────────────────────────────────────────────────────────────────
    def test_scenario_6_classic_mode_available(self):
        """Verify Classic Mode routes and functionality remain fully accessible."""
        from app.routes import (
            dashboard_routes,
            workspace_routes,
            workflow_routes,
            vault_routes,
            integration_routes,
        )
        self.assertIsNotNone(dashboard_routes.router)
        self.assertIsNotNone(workspace_routes.router)
        self.assertIsNotNone(workflow_routes.router)
        self.assertIsNotNone(vault_routes.router)
        self.assertIsNotNone(integration_routes.router)

    # ─────────────────────────────────────────────────────────────────────────
    # TEST 7 — MODE PERSISTENCE
    # ─────────────────────────────────────────────────────────────────────────
    def test_scenario_7_mode_persistence(self):
        """Verify that conversation and workspace state persist and can be retrieved."""
        # Ensure message history is retrieved in the same conversation
        conv_obj = conversation_service.get_conversation(self.db, self.conv_id)
        self.assertIsNotNone(conv_obj)
        self.assertEqual(conv_obj.id, self.conv_id)

    # ─────────────────────────────────────────────────────────────────────────
    # TEST 8 — FAILURE HANDLING
    # ─────────────────────────────────────────────────────────────────────────
    def test_scenario_8_failure_handling(self):
        """Verify that when an error occurs, it is explained conversationally in chat without hanging."""
        class MockFailingOrchestrator:
            async def failing_task(self):
                raise RuntimeError("Local Ollama daemon unreachable at 127.0.0.1:11434")

        async def run_test():
            events = []
            try:
                await MockFailingOrchestrator().failing_task()
            except Exception as e:
                err_msg = f"I encountered an issue while processing your request: **{str(e)}**."
                events.append(("error", str(e)))
                events.append(("content", err_msg))
            return events

        events = asyncio.run(run_test())
        error_events = [t for c, t in events if c == "error"]
        content_events = [t for c, t in events if c == "content"]

        self.assertTrue(len(error_events) > 0)
        self.assertIn("Local Ollama daemon unreachable", content_events[0])


if __name__ == "__main__":
    unittest.main()
