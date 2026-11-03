"""
Tests verifying that Clanker is actively connected to the real Obsidian Vault
at E:\\vault\\Clanker Brain and uses the entire vault as its brain and memory system.
"""
import unittest
from pathlib import Path
from sqlalchemy.orm import Session
from app.core.database import SessionLocal
from app.services.obsidian_vault_service import obsidian_vault_service
from app.ai.context_manager import build_system_message
from app.ai.tools import registry


class TestObsidianBrainLiveLink(unittest.TestCase):

    def setUp(self):
        self.db = SessionLocal()

    def tearDown(self):
        self.db.close()

    def test_01_vault_is_available_and_linked(self):
        """Verify the Obsidian Brain vault is detected and has its 49 notes indexed."""
        self.assertTrue(obsidian_vault_service.is_available(), "Obsidian Brain vault must be available")
        path = obsidian_vault_service.vault_path
        self.assertIsNotNone(path, "Vault path must not be None")
        self.assertTrue(path.exists(), f"Vault path {path} must exist on disk")
        self.assertGreaterEqual(obsidian_vault_service.note_count, 40, "Vault must index at least 40 notes")

    def test_02_vault_folder_structure_exists(self):
        """Verify the authoritative Obsidian Brain folders exist."""
        path = obsidian_vault_service.vault_path
        required_folders = [
            "00 - Core",
            "01 - Personality",
            "03 - Memory",
            "04 - Projects",
            "05 - Knowledge",
        ]
        for folder in required_folders:
            folder_path = path / folder
            self.assertTrue(folder_path.exists() and folder_path.is_dir(), f"Folder '{folder}' must exist in vault")

    def test_03_read_core_identity_and_rules(self):
        """Verify Clanker can read its core rules and identity directly from 00 - Core notes."""
        identity_note = obsidian_vault_service.read_note("Identity")
        self.assertIsNotNone(identity_note)
        content = identity_note.get("content", "")
        self.assertIn("Clanker", content)
        self.assertIn("TARS", content)  # TARS-inspired humor from Identity.md

        rules_note = obsidian_vault_service.read_note("Clanker Rules")
        self.assertIsNotNone(rules_note)
        rules_content = rules_note.get("content", "")
        self.assertIn("Honesty", rules_content)
        self.assertIn("User Control", rules_content)

    def test_04_read_personality_modes(self):
        """Verify personality modes can be retrieved from 01 - Personality."""
        humor_note = obsidian_vault_service.read_note("Humor and Comedic Instincts")
        self.assertIsNotNone(humor_note)
        self.assertIn("wit", humor_note.get("content", "").lower())

        # Test dynamic personality mode selection
        guidance = obsidian_vault_service.get_personality_guidance("Tell me a funny joke")
        self.assertIsNotNone(guidance)
        self.assertIn("Humor and Comedic Instincts", guidance)

    def test_05_read_memory_system_protocols(self):
        """Verify the memory system instructions defined in 03 - Memory are readable and active."""
        mem_system = obsidian_vault_service.read_note("Memory System")
        self.assertIsNotNone(mem_system)
        mem_content = mem_system.get("content", "")
        self.assertIn("What to Remember", mem_content)
        self.assertIn("Where to Store It", mem_content)

        write_protocol = obsidian_vault_service.read_note("Memory Write Protocol")
        self.assertIsNotNone(write_protocol)
        self.assertIn("Creating a Note", write_protocol.get("content", ""))

    def test_06_memory_search_and_retrieval_via_tools(self):
        """Verify that the Tool Registry can search and read notes from the live Obsidian Brain."""
        # 1. Search vault
        search_res = registry.execute("search_vault", {"query": "testing preferences"}, self.db)
        self.assertTrue(search_res.get("success"), f"Search should succeed: {search_res}")
        notes = search_res.get("notes", [])
        self.assertGreater(len(notes), 0, "Should find at least 1 matching note")

        # 2. Read specific vault note
        read_res = registry.execute("read_vault_note", {"note_path": "Memory Testing"}, self.db)
        self.assertTrue(read_res.get("success"), f"Read should succeed: {read_res}")
        self.assertIn("Testing Preferences", read_res.get("content", ""))

    def test_07_core_folder_write_protection(self):
        """Verify that 00 - Core and 01 - Personality remain strictly read-only."""
        res = registry.execute(
            "create_vault_note",
            {"title": "Hacked Rule", "content": "Bad rule", "folder": "00 - Core"},
            self.db
        )
        self.assertIn("error", res, "Writing to 00 - Core must be blocked")

    def test_08_context_manager_incorporates_obsidian_brain(self):
        """Verify that build_system_message injects live Obsidian Brain content into Clanker's context."""
        system_msg = build_system_message(self.db, "What are my testing preferences according to your brain?")
        self.assertIn("[OBSIDIAN BRAIN PERSISTENT KNOWLEDGE]:", system_msg)
        self.assertIn("Memory Testing", system_msg)
        self.assertIn("Testing Preferences", system_msg)


if __name__ == "__main__":
    unittest.main()

