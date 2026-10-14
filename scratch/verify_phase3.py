"""
Phase 3: Real-World Verification Test Suite for Clanker Code IDE
Verifies all 8 real-world development scenarios.
"""
import os
import shutil
import tempfile
import unittest
import urllib.request
import json
from pathlib import Path

from app.core.database import SessionLocal, init_db
from app.services.workspace_service import workspace_service
from app.ai.tools import registry
from app.services.conversation_service import conversation_service


class TestIdeRealWorldVerification(unittest.TestCase):
    def setUp(self):
        init_db()
        self.db = SessionLocal()
        # Create a disposable test workspace
        self.test_dir = Path(tempfile.mkdtemp(prefix="clanker_verify_"))
        (self.test_dir / "src").mkdir(parents=True, exist_ok=True)

    def tearDown(self):
        self.db.close()
        try:
            shutil.rmtree(self.test_dir, ignore_errors=True)
        except Exception:
            pass

    def test_scenario_1_ordinary_coding(self):
        """1. Ordinary coding: Open project, create new file, edit it, save it, close it, reopen it."""
        file_path = str(self.test_dir / "src" / "math_utils.py")

        # Create new file
        res = workspace_service.create_node(file_path, is_dir=False, db=self.db)
        self.assertTrue(res.get("success"), f"Failed to create file: {res}")
        self.assertTrue(os.path.exists(file_path))

        # Edit and save file
        initial_content = "def add(a, b):\n    return a + b\n"
        workspace_service.write_file(file_path, initial_content, self.db)

        # Reopen / read file
        read_res = workspace_service.read_file(file_path, self.db)
        self.assertEqual(read_res["content"], initial_content)
        self.assertFalse(read_res["is_binary"])

    def test_scenario_2_ai_assisted_development(self):
        """2. AI-assisted development: Inspect code, apply changes via AI tools, verify files match."""
        file_path = str(self.test_dir / "src" / "service.py")
        workspace_service.write_file(file_path, "def get_data():\n    return 42\n", self.db)

        # AI inspects file via tool registry
        inspect_res = registry.execute("read_workspace_file", {"file_path": file_path}, self.db)
        self.assertIn("def get_data()", inspect_res.get("content", ""))

        # AI modifies file using tool registry (testing target_text/replacement_text alias)
        edit_res = registry.execute(
            "edit_workspace_file",
            {
                "file_path": file_path,
                "target_text": "return 42",
                "replacement_text": "return {'status': 'ok', 'data': 42}",
            },
            self.db,
        )
        self.assertTrue(edit_res.get("success"), edit_res)
        self.assertIn("service.py", edit_res.get("message", ""))

        # Verify content on disk
        updated_read = workspace_service.read_file(file_path, self.db)
        self.assertIn("return {'status': 'ok', 'data': 42}", updated_read["content"])

    def test_scenario_3_error_correction(self):
        """3. Error correction: Introduce a syntax error, AI fixes it, tests pass."""
        calc_path = str(self.test_dir / "calc.py")
        test_path = str(self.test_dir / "test_calc.py")

        # Deliberate syntax error: missing colon
        broken_code = "def multiply(a, b)\n    return a * b\n"
        workspace_service.write_file(calc_path, broken_code, self.db)

        test_code = (
            "import unittest\n"
            "from calc import multiply\n"
            "class TestCalc(unittest.TestCase):\n"
            "    def test_mul(self):\n"
            "        self.assertEqual(multiply(3, 4), 12)\n"
            "if __name__ == '__main__':\n"
            "    unittest.main()\n"
        )
        workspace_service.write_file(test_path, test_code, self.db)

        # Verify running tests fails due to syntax error
        broken_run = workspace_service.run_command(
            str(self.test_dir),
            "python -m unittest test_calc.py",
            timeout=10,
            db=self.db,
        )
        self.assertNotEqual(broken_run["exit_code"], 0)

        # AI fixes the error using search_snippet/replacement alias via registry
        fix_res = registry.execute(
            "edit_workspace_file",
            {
                "file_path": calc_path,
                "search_snippet": "def multiply(a, b)\n",
                "replacement": "def multiply(a, b):\n",
            },
            self.db,
        )
        self.assertTrue(fix_res.get("success"), fix_res)

        # Run tests again - must pass cleanly with exit code 0
        fixed_run = workspace_service.run_command(
            str(self.test_dir),
            "python -m unittest test_calc.py",
            timeout=10,
            db=self.db,
        )
        self.assertEqual(fixed_run["exit_code"], 0)
        self.assertIn("OK", fixed_run["stdout"] + fixed_run["stderr"])

    def test_scenario_4_terminal_execution(self):
        """4. Terminal execution: Execute arbitrary shell commands, check output formatting and exit codes."""
        res = workspace_service.run_command(str(self.test_dir), "python -c \"print('Clanker Terminal Alive')\"", timeout=10, db=self.db)
        self.assertEqual(res["exit_code"], 0)
        self.assertIn("Clanker Terminal Alive", res["stdout"])

    def test_scenario_5_git_and_checkpoints(self):
        """5. Git safety & Checkpoints: Checkpoint creation, rollback, and git inspection."""
        target_file = str(self.test_dir / "important.txt")
        workspace_service.write_file(target_file, "Version 1.0 Original Content\n", self.db)

        # Create checkpoint
        cp_res = workspace_service.create_checkpoint(str(self.test_dir), "Pre-refactor snapshot", self.db)
        self.assertTrue(cp_res.get("success"))
        cp_id = cp_res["checkpoint_id"]

        # Overwrite file with unwanted changes
        workspace_service.write_file(target_file, "Corrupted or broken content\n", self.db)
        self.assertIn("Corrupted", workspace_service.read_file(target_file, self.db)["content"])

        # Restore checkpoint (folder_path, checkpoint_id, db)
        restore_res = workspace_service.restore_checkpoint(str(self.test_dir), cp_id, self.db)
        self.assertTrue(restore_res.get("success"))

        # Verify file is restored to Version 1.0
        restored = workspace_service.read_file(target_file, self.db)
        self.assertEqual(restored["content"], "Version 1.0 Original Content\n")

    def test_scenario_6_file_safety(self):
        """6. File safety: Path traversal rejection, sensitive file detection."""
        # Path traversal rejection
        with self.assertRaises(PermissionError):
            workspace_service.read_file(r"C:\Windows\System32\drivers\etc\hosts", self.db)

        with self.assertRaises(PermissionError):
            workspace_service.write_file(r"C:\Windows\System32\malicious.dll", "bad", self.db)

        # Sensitive file detection
        self.assertTrue(workspace_service.is_sensitive(".env"))
        self.assertTrue(workspace_service.is_sensitive("id_rsa"))
        self.assertTrue(workspace_service.is_sensitive("credentials.json"))
        self.assertFalse(workspace_service.is_sensitive("main.py"))

    def test_scenario_7_failure_handling(self):
        """7. Failure handling: Non-existent file, invalid command, invalid AI tool args."""
        # Non-existent file
        with self.assertRaises(FileNotFoundError):
            workspace_service.read_file(str(self.test_dir / "does_not_exist.py"), self.db)

        # Invalid command execution
        invalid_cmd = workspace_service.run_command(str(self.test_dir), "nonexistent_command_xyz", timeout=5, db=self.db)
        self.assertNotEqual(invalid_cmd["exit_code"], 0)

        # AI edit with text not present in file
        sample_file = str(self.test_dir / "sample.py")
        workspace_service.write_file(sample_file, "x = 10\n", self.db)
        failed_edit = registry.execute(
            "edit_workspace_file",
            {
                "file_path": sample_file,
                "target_text": "non_existent_snippet",
                "replacement_text": "replacement",
            },
            self.db,
        )
        self.assertIn("not found in sample.py", failed_edit.get("error", ""))

    def test_scenario_8_chat_regression(self):
        """8. Chat regression: Verify chat service, conversation management, and ollama connectivity."""
        conv = conversation_service.create_conversation(self.db, title="Test Verification Conversation")
        self.assertIsNotNone(conv.id)
        convs = conversation_service.list_conversations(self.db, limit=5)
        self.assertTrue(any(c.id == conv.id for c in convs))

        # Check live Ollama endpoint via running Clanker server
        res = urllib.request.urlopen("http://127.0.0.1:7842/api/ollama/models")
        self.assertEqual(res.status, 200)
        data = json.loads(res.read().decode())
        models = data.get("models", [])
        self.assertTrue(len(models) > 0, "At least one local model should be listed")
        self.assertTrue(any("qwen" in m.get("name", "").lower() for m in models))


if __name__ == "__main__":
    unittest.main()
