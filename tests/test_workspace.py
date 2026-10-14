"""
Unit and Integration Tests for Clanker IDE & Workspace Engine.
"""
import os
import shutil
import unittest
from pathlib import Path

from app.core.database import SessionLocal
from app.services.workspace_service import workspace_service
from app.ai.tools import registry


class TestWorkspaceEngine(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db = SessionLocal()
        cls.test_dir = Path("./scratch/test_sandbox").resolve()
        cls.test_dir.mkdir(parents=True, exist_ok=True)
        workspace_service.set_active_workspace(str(cls.test_dir))

    @classmethod
    def tearDownClass(cls):
        cls.db.close()
        if cls.test_dir.exists():
            shutil.rmtree(cls.test_dir, ignore_errors=True)

    def test_security_is_safe_path(self):
        """Verify path traversal outside approved workspaces is blocked."""
        # Safe paths
        inside_path = str(self.test_dir / "safe_file.py")
        self.assertTrue(workspace_service.is_safe_path(inside_path, self.db))

        # Malicious traversal attempts
        outside_path = str(Path(os.environ.get("SystemRoot", "C:\\Windows")) / "System32" / "cmd.exe")
        self.assertFalse(workspace_service.is_safe_path(outside_path, self.db))

        traversal_attack = str(self.test_dir / ".." / ".." / ".." / "Windows" / "win.ini")
        # If traversal escapes allowed roots, is_safe_path must return False
        escaped = Path(traversal_attack).resolve()
        roots = workspace_service._get_allowed_roots(self.db)
        is_contained = any(escaped.is_relative_to(r) for r in roots)
        self.assertEqual(workspace_service.is_safe_path(traversal_attack, self.db), is_contained)

    def test_sensitive_file_detection(self):
        """Verify credential and environment files are masked from AI."""
        self.assertTrue(workspace_service.is_sensitive(".env"))
        self.assertTrue(workspace_service.is_sensitive(".env.local"))
        self.assertTrue(workspace_service.is_sensitive("id_rsa"))
        self.assertTrue(workspace_service.is_sensitive("client_secret.json"))
        self.assertTrue(workspace_service.is_sensitive("private.key"))

        self.assertFalse(workspace_service.is_sensitive("run.py"))
        self.assertFalse(workspace_service.is_sensitive("index.html"))
        self.assertFalse(workspace_service.is_sensitive("README.md"))

    def test_file_atomic_write_and_read(self):
        """Verify atomic writing and accurate reading of text files."""
        target_file = str(self.test_dir / "sample_code.py")
        content = 'def add(a, b):\n    return a + b\n'

        write_res = workspace_service.write_file(target_file, content, self.db)
        self.assertTrue(write_res["success"])
        self.assertEqual(write_res["size"], len(content.encode("utf-8")))

        read_res = workspace_service.read_file(target_file, self.db)
        self.assertEqual(read_res["name"], "sample_code.py")
        self.assertEqual(read_res["content"], content)
        self.assertEqual(read_res["language"], "python")
        self.assertFalse(read_res["is_binary"])

    def test_node_lifecycle_create_rename_delete(self):
        """Verify file and directory node creation, renaming, and deletion."""
        # Create file
        file_path = str(self.test_dir / "temp_file.txt")
        c_res = workspace_service.create_node(file_path, is_dir=False, db=self.db)
        self.assertTrue(c_res["success"])
        self.assertTrue(Path(file_path).exists())

        # Rename file
        r_res = workspace_service.rename_node(file_path, "renamed_file.txt", db=self.db)
        self.assertTrue(r_res["success"])
        renamed_path = r_res["new_path"]
        self.assertTrue(Path(renamed_path).exists())
        self.assertFalse(Path(file_path).exists())

        # Delete file
        d_res = workspace_service.delete_node(renamed_path, db=self.db)
        self.assertTrue(d_res["success"])
        self.assertFalse(Path(renamed_path).exists())

        # Root protection: Attempting to delete workspace root must fail
        with self.assertRaises(PermissionError):
            workspace_service.delete_node(str(self.test_dir), db=self.db)

    def test_ai_tool_aliases_in_edit_workspace_file(self):
        """Verify edit_workspace_file works with both parameter conventions."""
        test_file = str(self.test_dir / "alias_unit_test.py")
        workspace_service.write_file(test_file, 'x = 10\ny = 20\n', self.db)

        # Call with target_text & replacement_text
        res1 = registry.execute("edit_workspace_file", {
            "file_path": test_file,
            "target_text": "x = 10",
            "replacement_text": "x = 100",
        }, self.db)
        self.assertTrue(res1.get("success"), res1)

        # Call with search_snippet & replacement
        res2 = registry.execute("edit_workspace_file", {
            "file_path": test_file,
            "search_snippet": "y = 20",
            "replacement": "y = 200",
        }, self.db)
        self.assertTrue(res2.get("success"), res2)

        # Verify disk content
        final = workspace_service.read_file(test_file, self.db)["content"]
        self.assertEqual(final, 'x = 100\ny = 200\n')

    def test_terminal_run_command(self):
        """Verify command execution returns output and exit code in workspace directory."""
        res = workspace_service.run_command(str(self.test_dir), "python -c \"print('Clanker Engine Live')\"", timeout=10, db=self.db)
        self.assertTrue(res["success"])
        self.assertEqual(res["exit_code"], 0)
        self.assertIn("Clanker Engine Live", res["stdout"])

    def test_detect_project_type(self):
        """Verify detection of Python project with requirements or run.py."""
        info = workspace_service.detect_project_type(str(Path(os.getcwd()).resolve()), self.db)
        self.assertIn("Python", info["language"])
        self.assertTrue(info["is_git"])

    def test_checkpoint_and_restore(self):
        """Verify snapshot creation and rollback."""
        file_to_modify = str(self.test_dir / "checkpoint_target.txt")
        workspace_service.write_file(file_to_modify, "Initial clean state", self.db)

        # Create checkpoint
        cp_res = workspace_service.create_checkpoint(str(self.test_dir), "Unit test checkpoint", self.db)
        self.assertTrue(cp_res["success"])
        cp_id = cp_res["checkpoint_id"]

        # Modify file
        workspace_service.write_file(file_to_modify, "Corrupted state", self.db)
        self.assertEqual(workspace_service.read_file(file_to_modify, self.db)["content"], "Corrupted state")

        # Restore checkpoint and verify content rolled back
        checkpoints = workspace_service.list_checkpoints(str(self.test_dir), self.db)
        self.assertTrue(any(c["checkpoint_id"] == cp_id for c in checkpoints))
        restore_res = workspace_service.restore_checkpoint(str(self.test_dir), cp_id, self.db)
        self.assertTrue(restore_res["success"])
        self.assertEqual(workspace_service.read_file(file_to_modify, self.db)["content"], "Initial clean state")

    def test_search_workspace(self):
        """Verify code searching across files in workspace."""
        search_file = str(self.test_dir / "search_sample.py")
        workspace_service.write_file(search_file, "def unique_marker_xyz():\n    return 42\n", self.db)
        results = workspace_service.search_workspace(str(self.test_dir), "unique_marker_xyz", db=self.db)
        self.assertTrue(len(results) > 0)
        self.assertEqual(results[0]["file"], "search_sample.py")
        self.assertEqual(results[0]["line"], 1)


if __name__ == "__main__":
    unittest.main()
