"""
Unit tests for Clanker Agent Reliability Overhaul:
- Robust tool call extraction & argument normalization
- Compact coding toolset generation
- Indentation-agnostic file editing & Python syntax checks
"""
import unittest
import tempfile
import shutil
from pathlib import Path

from app.ai.tools import extract_tool_calls, strip_tool_calls, registry, CODING_TOOLS, edit_workspace_file, write_workspace_file
from app.services.workspace_service import workspace_service
from app.core.database import SessionLocal


class TestAgentReliability(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.mkdtemp(prefix="clanker_test_reliability_")
        self.db = SessionLocal()
        workspace_service.set_active_workspace(self.temp_dir)

    def tearDown(self):
        self.db.close()
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_extract_tool_calls_standard(self):
        text = '<TOOL_CALL>{"tool": "read_workspace_file", "args": {"file_path": "index.html"}}</TOOL_CALL>'
        calls = extract_tool_calls(text)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["tool"], "read_workspace_file")
        self.assertEqual(calls[0]["args"]["file_path"], "index.html")

    def test_extract_tool_calls_openai_style_name_and_arguments(self):
        text = 'Here is the tool:\n```json\n{"name": "read_workspace_file", "arguments": {"path": "main.py"}}\n```'
        calls = extract_tool_calls(text)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["tool"], "read_workspace_file")
        self.assertEqual(calls[0]["args"]["file_path"], "main.py")

    def test_extract_tool_calls_markdown_bold_label(self):
        text = (
            "Step 1: Inspect\n\n"
            "**TOOL_CALL:**\n"
            "```json\n"
            '{\n  "name": "edit_workspace_file",\n  "args": {\n    "path": "clanker_sandbox/cli.py",\n    "target": "old code",\n    "replacement": "new code"\n  }\n}\n'
            "```"
        )
        calls = extract_tool_calls(text)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["tool"], "edit_workspace_file")
        self.assertEqual(calls[0]["args"]["file_path"], "clanker_sandbox/cli.py")
        self.assertEqual(calls[0]["args"]["target_text"], "old code")
        self.assertEqual(calls[0]["args"]["replacement_text"], "new code")

    def test_tool_name_aliases(self):
        text = '<TOOL_CALL>{"tool": "run_command", "args": {"cmd": "pytest" , "dir": "sub"}}</TOOL_CALL>'
        calls = extract_tool_calls(text)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["tool"], "run_terminal_command")
        self.assertEqual(calls[0]["args"]["command"], "pytest")
        self.assertEqual(calls[0]["args"]["folder_path"], "sub")

    def test_compact_coding_toolset(self):
        coding_text = registry.get_tool_descriptions_text(category="coding")
        self.assertLess(len(coding_text), 6000)
        self.assertIn("read_workspace_file", coding_text)
        self.assertIn("edit_workspace_file", coding_text)
        self.assertIn("run_terminal_command", coding_text)
        # Non-coding tools must not be present
        self.assertNotIn("set_alarm", coding_text)
        self.assertNotIn("play_music", coding_text)
        self.assertNotIn("get_weather", coding_text)

    def test_indentation_agnostic_file_edit(self):
        test_file = Path(self.temp_dir) / "sample.py"
        test_file.write_text(
            "def hello():\n"
            "    print('line 1')\n"
            "    print('line 2')\n"
            "    return True\n",
            encoding="utf-8"
        )
        # Search target with different indentation (2 spaces instead of 4)
        res = edit_workspace_file(
            db=self.db,
            file_path="sample.py",
            target_text="  print('line 1')\n  print('line 2')",
            replacement_text="    print('replaced')"
        )
        self.assertTrue(res.get("success"), f"Edit failed: {res}")
        content = test_file.read_text(encoding="utf-8")
        self.assertIn("print('replaced')", content)
        self.assertNotIn("print('line 1')", content)

    def test_syntax_error_protection(self):
        test_file = Path(self.temp_dir) / "broken.py"
        test_file.write_text("def valid():\n    return 42\n", encoding="utf-8")
        # Attempt to insert broken Python syntax
        res = edit_workspace_file(
            db=self.db,
            file_path="broken.py",
            target_text="    return 42",
            replacement_text="    return if for while 99"
        )
        self.assertIn("error", res)
        self.assertIn("SyntaxError", res["error"])
        # Original content must remain untouched
        content = test_file.read_text(encoding="utf-8")
        self.assertIn("return 42", content)


if __name__ == "__main__":
    unittest.main()

