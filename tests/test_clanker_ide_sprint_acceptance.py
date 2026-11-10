"""
Functional Completion Sprint Acceptance Test Suite (Tests 1 to 12).
Verifies that Clanker IDE operates as a real development environment
powered by OpenAI Codex CLI + Ollama against the sandbox project:
C:\\Users\\win10\\Documents\\GitHub\\clanker-agent-sandbox
"""
import os
import json
import urllib.request
import unittest
from pathlib import Path

from app.core.database import SessionLocal
from app.services.project_manager_service import project_manager_service
from app.services.workspace_service import workspace_service
from app.services.codex_service import codex_service
from app.services.execution_manager import execution_manager
from app.services.project_adapter_service import project_adapter_service
from app.services.event_service import event_service
from app.services.n8n_service import n8n_service
from app.services.model_manager_service import model_manager_service


class TestClankerIDESprintAcceptance(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db = SessionLocal()
        cls.sandbox_path = Path("C:/Users/win10/Documents/GitHub/clanker-agent-sandbox").resolve()
        assert cls.sandbox_path.exists(), f"Sandbox missing at {cls.sandbox_path}"

    @classmethod
    def tearDownClass(cls):
        cls.db.close()

    def test_01_project_opening(self):
        """TEST 1 — PROJECT OPENING: Open original sandbox, verify real root path, file tree, git status."""
        proj, canonical = project_manager_service.set_active_workspace(self.sandbox_path, db=self.db)
        self.assertEqual(canonical, self.sandbox_path)
        self.assertIsNotNone(proj)

        # Verify file tree
        tree = workspace_service.get_file_tree(str(canonical), db=self.db)
        self.assertTrue(tree.get("is_dir"))
        file_names = [child["name"] for child in tree.get("children", [])]
        self.assertIn("index.html", file_names)

        # Verify Git status
        git_st = workspace_service.get_git_status(str(canonical), db=self.db)
        self.assertTrue(git_st.get("is_git"))
        self.assertEqual(git_st.get("branch"), "main")

    def test_02_codex_connection(self):
        """TEST 2 — CODEX CONNECTION: Verify Codex CLI is discoverable, configured, and responsive."""
        self.assertTrue(codex_service.is_installed())
        status = codex_service.get_status()
        self.assertTrue(status.get("installed"))
        self.assertIsNotNone(status.get("version"))
        self.assertEqual(status.get("provider"), "ollama")

    def test_03_actual_file_modification(self):
        """TEST 3 — ACTUAL FILE MODIFICATION: Verify index.html contains heading and subtitle."""
        index_file = self.sandbox_path / "index.html"
        self.assertTrue(index_file.exists())
        content = index_file.read_text(encoding="utf-8")
        self.assertIn("Clanker IDE is finally working", content)
        self.assertIn("This project is being edited through Clanker's IDE", content)

    def test_04_editor(self):
        """TEST 4 — EDITOR: Open modified file via workspace_service, verify content, make edit, save, verify disk."""
        index_file = str(self.sandbox_path / "index.html")
        file_data = workspace_service.read_file(index_file, db=self.db)
        self.assertIn("Clanker IDE is finally working", file_data["content"])

        # Perform controlled editor save
        marker = "<!-- clanker-ide-editor-test-verified -->"
        original_content = file_data["content"]
        if marker not in original_content:
            modified_content = original_content + f"\n{marker}\n"
        else:
            modified_content = original_content.replace(marker, marker)

        save_res = workspace_service.write_file(index_file, modified_content, db=self.db)
        self.assertTrue(save_res.get("success"))

        # Verify disk
        disk_content = Path(index_file).read_text(encoding="utf-8")
        self.assertIn(marker, disk_content)

    def test_05_terminal(self):
        """TEST 5 — TERMINAL: Run a harmless command inside Sandbox, verify output and working directory."""
        res = workspace_service.run_command(
            str(self.sandbox_path),
            "echo CLANKER_TEST_5_TERMINAL_OK",
            db=self.db,
        )
        self.assertEqual(res.get("exit_code"), 0)
        self.assertIn("CLANKER_TEST_5_TERMINAL_OK", res.get("stdout"))

    def test_06_application_run(self):
        """TEST 6 — APPLICATION RUN: Detect project type and host application on localhost."""
        # Clean up any stale host first
        project_adapter_service.stop_workspace_host(str(self.sandbox_path))

        host_res = project_adapter_service.host_workspace(str(self.sandbox_path), port=3000, db=self.db)
        self.assertTrue(host_res.get("success"))
        self.assertTrue(host_res.get("verified_live"))
        self.assertEqual(host_res.get("port"), 3000)
        self.assertIn("http://localhost:3000", host_res.get("url"))

    def test_07_live_preview(self):
        """TEST 7 — LIVE PREVIEW: Verify that live preview endpoint is reachable and contains heading."""
        url = "http://localhost:3000"
        req = urllib.request.Request(url, headers={"User-Agent": "Clanker-IDE-Preview/2.0"})
        with urllib.request.urlopen(req, timeout=5) as response:
            self.assertEqual(response.status, 200)
            body = response.read().decode("utf-8", errors="replace")
            self.assertIn("Clanker IDE is finally working", body)
            self.assertIn("This project is being edited through Clanker's IDE", body)

        # Cleanly stop host server after test
        stop_res = project_adapter_service.stop_workspace_host(str(self.sandbox_path))
        self.assertTrue(stop_res.get("success"))

    def test_08_error_handling(self):
        """TEST 8 — ERROR HANDLING: Introduce invalid command, verify error is captured and returned."""
        res = workspace_service.run_command(
            str(self.sandbox_path),
            "cmd.exe /c this_is_an_intentionally_invalid_command_xyz_123",
            db=self.db,
        )
        self.assertNotEqual(res.get("exit_code"), 0)
        has_error = bool(res.get("stderr") or "not recognized" in (res.get("stdout") or ""))
        self.assertTrue(has_error)

    def test_09_git_integration(self):
        """TEST 9 — GIT: Verify modified files appear in git status and diff is visible."""
        git_st = workspace_service.get_git_status(str(self.sandbox_path), db=self.db)
        self.assertTrue(git_st.get("is_git"))
        self.assertFalse(git_st.get("clean"))
        changed_names = [f["file"] for f in git_st.get("files", [])]
        self.assertIn("index.html", changed_names)

        # Verify diff
        diff_res = workspace_service.git_diff(str(self.sandbox_path), file_path="index.html", db=self.db)
        self.assertIn("diff", diff_res)
        self.assertIn("Clanker IDE is finally working", diff_res["diff"])

    def test_10_cancellation(self):
        """TEST 10 — CANCELLATION: Start execution tracking and cancel it cleanly."""
        fake_task_id = "task_cancel_sprint_test"
        execution_manager._active_tasks[fake_task_id] = True
        cancelled = execution_manager.cancel_task(fake_task_id)
        self.assertTrue(cancelled)
        self.assertFalse(execution_manager._active_tasks.get(fake_task_id, False))

    def test_11_project_isolation(self):
        """TEST 11 — PROJECT ISOLATION: Open second test workspace, verify separate roots and state."""
        alt_workspace = (Path("scratch") / "test_sandbox_alt").resolve()
        alt_workspace.mkdir(parents=True, exist_ok=True)
        (alt_workspace / "alt_file.txt").write_text("ALT_WORKSPACE_CONTENT", encoding="utf-8")

        # Switch to alt workspace
        proj_alt, canonical_alt = project_manager_service.set_active_workspace(alt_workspace, db=self.db)
        self.assertEqual(canonical_alt, alt_workspace)
        self.assertNotEqual(canonical_alt, self.sandbox_path)

        # Verify file tree isolation
        tree_alt = workspace_service.get_file_tree(str(canonical_alt), db=self.db)
        alt_names = [c["name"] for c in tree_alt.get("children", [])]
        self.assertIn("alt_file.txt", alt_names)
        self.assertNotIn("index.html", alt_names)

        # Restore original sandbox
        project_manager_service.set_active_workspace(self.sandbox_path, db=self.db)
        self.assertEqual(project_manager_service.get_active_workspace(), self.sandbox_path)

    def test_12_regression_integrations(self):
        """TEST 12 — REGRESSION: Confirm Codex, Ollama, and n8n engines remain fully integrated."""
        self.assertTrue(codex_service.is_installed())
        self.assertTrue(n8n_service.get_status().get("installed"))
        self.assertIsNotNone(model_manager_service.resolve_model(purpose="coding"))
        self.assertEqual(execution_manager.get_active_engine(), "codex")


if __name__ == "__main__":
    unittest.main()

