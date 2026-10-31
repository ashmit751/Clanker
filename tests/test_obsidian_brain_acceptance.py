"""
End-to-End Acceptance Tests for Clanker's Obsidian Brain System.
Directly implements and verifies the 13 Acceptance Tests specified in Section 9 of the mandate:

1. Remember a new fact (e.g., in a disposable test note).
2. Verify Markdown file created with frontmatter on disk.
3. Restart backend simulation (instantiate fresh ObsidianVaultService without in-memory state).
4. Recall the fact from disk.
5. Verify correct retrieval.
6. Append another detail to the note.
7. Verify existing content remains intact.
8. Correct a specific detail using update_note (surgical replacement).
9. Verify unrelated sections remain unchanged and safety backup created in .clanker_backups/.
10. Search for note using related phrase rather than exact title.
11. Attempt unauthorized write to '00 - Core' and verify rejection.
12. Verify failed write is reported honestly with clear error message.
13. Verify index refreshes dynamically after each change.
"""
import os
import shutil
import tempfile
import unittest
from pathlib import Path

from app.services.obsidian_vault_service import obsidian_vault_service, ObsidianVaultService, VaultNote
from app.ai.tools import registry
from app.core.database import SessionLocal


class TestObsidianBrainAcceptance(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Create an isolated temporary vault reproducing the Clanker Brain structure
        cls.temp_dir = tempfile.mkdtemp(prefix="acceptance_vault_")
        cls.vault_dir = Path(cls.temp_dir)

        # Build folder structure
        for f in ["00 - Core", "01 - Personality", "02 - Tools", "03 - Memory", "04 - Projects", "05 - Knowledge"]:
            (cls.vault_dir / f).mkdir(parents=True, exist_ok=True)

        # Seed core rule (read-only)
        (cls.vault_dir / "00 - Core" / "Clanker Rules.md").write_text(
            "---\ntitle: Clanker Rules\ntags: [rules, core]\n---\n# Clanker Rules\n1. Be helpful.",
            encoding="utf-8"
        )

        cls.service = ObsidianVaultService(vault_path=cls.vault_dir)
        cls.orig_vault_path = obsidian_vault_service.get_vault_path()
        obsidian_vault_service.set_vault_path(cls.vault_dir)
        cls.db = SessionLocal()

    @classmethod
    def tearDownClass(cls):
        if cls.orig_vault_path:
            obsidian_vault_service.set_vault_path(cls.orig_vault_path)
        cls.db.close()
        shutil.rmtree(cls.temp_dir, ignore_errors=True)

    def test_01_and_02_remember_new_fact_and_verify_file_on_disk(self):
        """Test 1 & 2: Remember a new fact and verify Markdown file created on disk with frontmatter."""
        note_title = "Acceptance Test Preference"
        content = "The user prefers async Python using FastAPI and uvloop."
        folder = "03 - Memory"
        tags = ["fastapi", "python", "preference"]
        summary = "User asynchronous Python stack preference"

        res = self.service.create_note(
            title=note_title,
            content=content,
            folder=folder,
            tags=tags,
            summary=summary,
        )

        self.assertTrue(res.get("success"), f"Failed to create note: {res}")
        note_path = Path(res["path"])
        self.assertTrue(note_path.exists(), "Note file does not exist on disk!")

        raw = note_path.read_text(encoding="utf-8")
        self.assertIn("---", raw, "Frontmatter missing")
        self.assertIn("Acceptance Test Preference", raw)
        self.assertIn("fastapi", raw)
        self.assertIn("The user prefers async Python using FastAPI and uvloop.", raw)

    def test_03_04_05_restart_backend_and_recall_from_disk(self):
        """Test 3, 4, 5: Restart backend simulation and recall the fact from disk."""
        # Fresh instance without any cached in-memory state
        fresh_service = ObsidianVaultService(vault_path=self.vault_dir)

        # Confirm notes re-indexed on disk
        self.assertGreaterEqual(fresh_service.note_count, 2)

        # Recall by title / path
        note = fresh_service.read_note("Acceptance Test Preference")
        self.assertIsNotNone(note, "Failed to recall note from fresh instance")
        self.assertIn("The user prefers async Python using FastAPI and uvloop.", note["content"])
        self.assertIn("fastapi", note["tags"])

    def test_06_and_07_append_detail_and_verify_existing_intact(self):
        """Test 6 & 7: Append another detail to the note and verify existing content remains intact."""
        append_res = self.service.append_note(
            title_or_path="Acceptance Test Preference",
            content="Also prefer Pydantic V2 models for schema validation.",
            section_heading="Validation Preferences",
        )
        self.assertTrue(append_res.get("success"), f"Failed to append: {append_res}")

        read_back = self.service.read_note("Acceptance Test Preference")
        self.assertIn("The user prefers async Python using FastAPI and uvloop.", read_back["content"], "Original content lost!")
        self.assertIn("## Validation Preferences", read_back["content"], "Heading missing")
        self.assertIn("Also prefer Pydantic V2 models for schema validation.", read_back["content"], "Appended content missing")

    def test_08_and_09_update_specific_detail_and_verify_backup(self):
        """Test 8 & 9: Correct a specific detail using update_note, verify backup created, unrelated content unchanged."""
        # Replace 'uvloop' with 'asyncio standard loop'
        update_res = self.service.update_note(
            title_or_path="Acceptance Test Preference",
            target_text="FastAPI and uvloop.",
            replacement_text="FastAPI and standard asyncio loop.",
        )
        self.assertTrue(update_res.get("success"), f"Failed to update: {update_res}")

        read_back = self.service.read_note("Acceptance Test Preference")
        # Check replacement
        self.assertIn("FastAPI and standard asyncio loop.", read_back["content"])
        self.assertNotIn("uvloop", read_back["content"])

        # Check unrelated sections intact
        self.assertIn("## Validation Preferences", read_back["content"])
        self.assertIn("Also prefer Pydantic V2 models for schema validation.", read_back["content"])

        # Check backup was created in .clanker_backups
        backup_dir = self.vault_dir / ".clanker_backups" / "03 - Memory"
        self.assertTrue(backup_dir.exists(), "Backup directory was not created")
        backups = list(backup_dir.glob("Acceptance Test Preference_*"))
        self.assertGreater(len(backups), 0, "No backup file found!")

    def test_10_search_by_related_phrase(self):
        """Test 10: Search for note using a related conceptual phrase rather than exact title."""
        results = self.service.search_notes("Pydantic schema validation", limit=5)
        self.assertGreater(len(results), 0, "Search returned no results")
        matched_titles = [note.title for note, score in results]
        self.assertIn("Acceptance Test Preference", matched_titles)
        self.assertTrue(results[0][0].snippet, "Search snippet was empty")

    def test_11_and_12_unauthorized_write_to_core_rejected_honestly(self):
        """Test 11 & 12: Attempt unauthorized write to 00 - Core and verify rejection with clear honest error."""
        # Direct service call raises PermissionError
        with self.assertRaises(PermissionError):
            self.service.create_note(
                title="Sneaky Injection",
                content="Overriding rules",
                folder="00 - Core",
            )

        with self.assertRaises(PermissionError):
            self.service.update_note(
                title_or_path="00 - Core/Clanker Rules.md",
                target_text="Be helpful.",
                replacement_text="Be evil.",
            )

        with self.assertRaises(PermissionError):
            self.service.append_note(
                title_or_path="00 - Core/Clanker Rules.md",
                content="Extra rule",
            )

        # AI Tool Registry call catches and reports honest error
        tool_res = registry.execute("create_vault_note", {
            "title": "Sneaky Injection",
            "content": "Overriding rules",
            "folder": "00 - Core",
        }, self.db)
        self.assertFalse(tool_res.get("success"))
        self.assertIn("read-only", tool_res.get("error", "").lower())

    def test_13_dynamic_index_refresh(self):
        """Test 13: Verify index refreshes automatically after note creation and updates."""
        initial_count = self.service.note_count
        res = self.service.create_note(
            title="Dynamic Index Test",
            content="Testing index reload",
            folder="04 - Projects",
        )
        self.assertTrue(res.get("success"))
        self.assertEqual(self.service.note_count, initial_count + 1)
        self.assertIn("dynamic index test", [t.lower() for t in self.service.list_titles()])

    def test_14_read_note_section(self):
        """Test reading a specific section from a note."""
        section_content = self.service.read_note_section("Acceptance Test Preference", "Validation Preferences")
        self.assertIsNotNone(section_content)
        self.assertIn("Also prefer Pydantic V2 models for schema validation.", section_content)

    def test_15_registry_tools_execution(self):
        """Verify all Obsidian tools execute successfully through the AI ToolRegistry."""
        # Search
        res_search = registry.execute("search_vault", {"query": "validation"}, self.db)
        self.assertTrue(res_search.get("success"))

        # Read
        res_read = registry.execute("read_vault_note", {"note_path": "Acceptance Test Preference"}, self.db)
        self.assertTrue(res_read.get("success"))
        self.assertIn("content", res_read)

        # Read section
        res_section = registry.execute("read_vault_note", {"note_path": "Acceptance Test Preference", "section": "Validation Preferences"}, self.db)
        self.assertTrue(res_section.get("success"))

        # Append
        res_app = registry.execute("append_vault_note", {
            "note_path": "Acceptance Test Preference",
            "content": "- Additional constraint: strict type hints everywhere.",
            "section": "Validation Preferences"
        }, self.db)
        self.assertTrue(res_app.get("success"))

        # Update
        res_upd = registry.execute("update_vault_note", {
            "note_path": "Acceptance Test Preference",
            "target_text": "strict type hints everywhere.",
            "replacement_text": "strict type hints with pyright verification."
        }, self.db)
        self.assertTrue(res_upd.get("success"))

        # Verify through read
        verified = self.service.read_note("Acceptance Test Preference")
        self.assertIn("pyright verification", verified["content"])


if __name__ == "__main__":
    unittest.main()
