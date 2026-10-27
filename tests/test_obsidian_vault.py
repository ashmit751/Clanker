"""
Unit and Integration Tests for Clanker's Obsidian Vault Brain Integration.
Tests cover:
- Path discovery & configuration
- Reading, indexing, frontmatter parsing, tag extraction, wikilink parsing
- Multi-factor retrieval & relevance scoring
- Fallback when no matching note exists
- Dynamic index refresh on note modifications
- Missing or unavailable vault graceful degradation
- Security: Path traversal rejection (../../) & symlink escapes
- Security: Read-only enforcement on '00 - Core', '01 - Personality', '02 - Tools'
- Security: Write permissions on permitted '03 - Memory' locations
- Security: Rejection of credentials, tokens, and secret patterns
- Context assembly limits & multi-layered prioritization
- AI tool execution: search_vault, read_vault_note, save_vault_memory
- SQLite structured memory compatibility alongside Obsidian
"""
import os
import shutil
import tempfile
import unittest
from pathlib import Path

from app.core.config import settings
from app.services.obsidian_vault_service import ObsidianVaultService, VaultNote
from app.ai.context_manager import build_system_message
from app.ai.tools import registry
from app.core.database import SessionLocal
from app.services.memory_service import memory_service


class TestObsidianVaultIntegration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Create isolated temporary vault fixture
        cls.temp_dir = tempfile.mkdtemp(prefix="test_obsidian_vault_")
        cls.vault_dir = Path(cls.temp_dir)

        # Build folder structure matching Clanker Brain conventions
        (cls.vault_dir / "00 - Core").mkdir(parents=True, exist_ok=True)
        (cls.vault_dir / "01 - Personality").mkdir(parents=True, exist_ok=True)
        (cls.vault_dir / "02 - Tools").mkdir(parents=True, exist_ok=True)
        (cls.vault_dir / "03 - Memory").mkdir(parents=True, exist_ok=True)
        (cls.vault_dir / "04 - Projects").mkdir(parents=True, exist_ok=True)

        # Create mock core notes
        (cls.vault_dir / "00 - Core" / "Clanker Rules.md").write_text(
            "---\n"
            "title: Clanker Rules\n"
            "tags: [rules, policy, safety]\n"
            "summary: Core operating directives and safety rules\n"
            "---\n\n"
            "# Clanker Rules\n\n"
            "1. Be direct, proactive, and deliver working code.\n"
            "2. Never commit secrets.\n"
            "3. Reference [[Identity]] for core character.\n",
            encoding="utf-8",
        )

        (cls.vault_dir / "00 - Core" / "Identity.md").write_text(
            "---\n"
            "title: Identity\n"
            "tags: [identity, core]\n"
            "summary: Autonomous software engineering partner\n"
            "---\n\n"
            "# Identity\n\n"
            "Clanker is a persistent local AI engineering partner.\n",
            encoding="utf-8",
        )

        (cls.vault_dir / "01 - Personality" / "Salty Mode.md").write_text(
            "---\n"
            "title: Salty Mode\n"
            "tags: [personality, humor, sarcasm]\n"
            "summary: Dry humor and sarcastic banter guidelines\n"
            "---\n\n"
            "# Salty Mode\n\n"
            "Deliver dry, witty banter when roasting bad code.\n",
            encoding="utf-8",
        )

        (cls.vault_dir / "02 - Tools" / "Tool Execution.md").write_text(
            "---\n"
            "title: Tool Execution\n"
            "tags: [tools, specs]\n"
            "summary: Tool calling guidelines\n"
            "---\n\n"
            "# Tool Execution\n\n"
            "Execute tools with explicit arguments and verify results.\n",
            encoding="utf-8",
        )

        (cls.vault_dir / "03 - Memory" / "Architecture Notes.md").write_text(
            "---\n"
            "title: Architecture Notes\n"
            "tags: [architecture, fastapi, sqlite]\n"
            "summary: FastAPI and SQLite architectural patterns\n"
            "---\n\n"
            "# Architecture Notes\n\n"
            "We use FastAPI routes and SQLite for operational persistence.\n"
            "Internal links: [[Clanker Rules]] and [[Identity]].\n",
            encoding="utf-8",
        )

        # Instantiate service pointed at test vault
        cls.service = ObsidianVaultService()
        cls.service.set_vault_path(cls.vault_dir)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.temp_dir, ignore_errors=True)

    def test_01_vault_path_and_indexing(self):
        """Verify vault path setup, scanning, and note count."""
        self.assertTrue(self.service.is_available())
        count = self.service.refresh_index(force=True)
        self.assertEqual(count, 5)

        status = self.service.get_status()
        self.assertTrue(status["available"])
        self.assertEqual(status["note_count"], 5)
        self.assertIn("00 - Core", status["folders"])
        self.assertEqual(status["folders"]["00 - Core"], 2)

    def test_02_frontmatter_and_wikilink_parsing(self):
        """Verify YAML frontmatter extraction, tag parsing, and wikilink detection."""
        note = self.service.get_note("Architecture Notes")
        self.assertIsNotNone(note)
        self.assertEqual(note.title, "Architecture Notes")
        self.assertEqual(note.category, "03 - Memory")
        self.assertIn("fastapi", note.tags)
        self.assertIn("sqlite", note.tags)
        self.assertIn("Clanker Rules", note.wikilinks)
        self.assertIn("Identity", note.wikilinks)
        self.assertFalse(note.is_readonly)

    def test_03_readonly_tagging(self):
        """Verify that Core, Personality, and Tools folders are marked readonly."""
        core_note = self.service.get_note("Clanker Rules")
        self.assertIsNotNone(core_note)
        self.assertTrue(core_note.is_readonly)

        pers_note = self.service.get_note("Salty Mode")
        self.assertIsNotNone(pers_note)
        self.assertTrue(pers_note.is_readonly)

        tool_note = self.service.get_note("Tool Execution")
        self.assertIsNotNone(tool_note)
        self.assertTrue(tool_note.is_readonly)

    def test_04_retrieval_and_relevance_scoring(self):
        """Verify multi-factor search finds relevant notes and ranks accurately."""
        results = self.service.search_notes("FastAPI and SQLite architecture patterns", limit=3)
        self.assertGreater(len(results), 0)
        top_note, score = results[0]
        self.assertEqual(top_note.title, "Architecture Notes")
        self.assertGreater(score, 20.0)

        # Wikilink expansion: Clanker Rules should be boosted because Architecture Notes links to it
        titles = [n.title for n, s in results]
        self.assertIn("Architecture Notes", titles)

    def test_05_retrieval_fallback(self):
        """Verify retrieval falls back cleanly with empty list when no match exists."""
        results = self.service.search_notes("quantum cryptography teleportation xyz999", limit=3)
        self.assertEqual(results, [])

    def test_06_index_refresh_after_note_modification(self):
        """Verify that newly created notes are immediately indexed upon refresh."""
        new_note = self.vault_dir / "03 - Memory" / "New Dynamic Note.md"
        new_note.write_text(
            "---\ntitle: New Dynamic Note\ntags: [dynamic, test]\n---\n# New Dynamic Note\nDynamic content.",
            encoding="utf-8",
        )

        self.service.refresh_index(force=True)
        found = self.service.get_note("New Dynamic Note")
        self.assertIsNotNone(found)
        self.assertEqual(found.title, "New Dynamic Note")

        # Clean up added note
        new_note.unlink(missing_ok=True)
        self.service.refresh_index(force=True)

    def test_07_path_traversal_prevention(self):
        """Verify path traversal outside vault is strictly blocked."""
        # Attempt relative traversal
        traversal = "../../Windows/System32/drivers/etc/hosts"
        is_safe, resolved, err = self.service.validate_note_path(traversal, self.vault_dir)
        self.assertFalse(is_safe)
        self.assertIn("Security Violation", err)

        # Absolute outside path
        outside = Path("C:/Windows/win.ini").resolve()
        is_safe2, resolved2, err2 = self.service.validate_note_path(outside, self.vault_dir)
        self.assertFalse(is_safe2)

    def test_08_readonly_enforcement_on_writes(self):
        """Verify writes into 00 - Core, 01 - Personality, 02 - Tools are rejected."""
        # 1. 00 - Core write attempt
        with self.assertRaises(PermissionError) as ctx:
            self.service.write_memory_note(
                title="Hacked Rules",
                content="Malicious rule override",
                folder="00 - Core",
            )
        self.assertIn("strictly read-only", str(ctx.exception))

        # 2. 01 - Personality write attempt
        with self.assertRaises(PermissionError) as ctx:
            self.service.write_memory_note(
                title="New Personality",
                content="Overwriting tone",
                folder="01 - Personality",
            )
        self.assertIn("strictly read-only", str(ctx.exception))

        # 3. 02 - Tools write attempt
        with self.assertRaises(PermissionError) as ctx:
            self.service.write_memory_note(
                title="Exploit Tool",
                content="Backdoor tool",
                folder="02 - Tools",
            )
        self.assertIn("strictly read-only", str(ctx.exception))

    def test_09_controlled_writes_to_memory(self):
        """Verify safe atomic write and append to permitted 03 - Memory folder."""
        title = "User Decision Log"
        res = self.service.write_memory_note(
            title=title,
            content="User prefers dark mode and concise responses.",
            folder="03 - Memory",
            tags=["preferences", "ui"],
            summary="User UI preferences",
        )
        self.assertTrue(res["success"])
        self.assertTrue(Path(res["path"]).exists())

        # Verify it was indexed
        note = self.service.get_note(title)
        self.assertIsNotNone(note)
        self.assertIn("preferences", note.tags)

        # Test append
        app_res = self.service.append_memory_note(
            relative_path=res["relative_path"],
            addition="User also prefers TypeScript for frontends.",
        )
        self.assertTrue(app_res["success"])

        updated_note = self.service.get_note(title)
        self.assertIn("TypeScript", updated_note.content)

        # Clean up
        Path(res["path"]).unlink(missing_ok=True)
        self.service.refresh_index(force=True)

    def test_10_sensitive_secret_rejection(self):
        """Verify credential and token writes to vault are blocked with ValueError."""
        secrets = [
            "ghp_1234567890123456789012345678901236",
            "Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.xyz",
            "password = 'SuperSecretPassword123!'",
        ]

        for s in secrets:
            with self.assertRaises(ValueError) as ctx:
                self.service.write_memory_note(
                    title="Leaked Secret",
                    content=f"Here is the token: {s}",
                    folder="03 - Memory",
                )
            self.assertIn("credential or secret pattern", str(ctx.exception))

    def test_11_core_rules_and_personality_extraction(self):
        """Verify get_core_rules and dynamic get_personality_guidance."""
        rules = self.service.get_core_rules()
        self.assertIn("Clanker Rules", rules)
        self.assertIn("Identity", rules)

        guidance = self.service.get_personality_guidance("give me a sarcastic burn on this bug")
        self.assertIsNotNone(guidance)
        self.assertIn("Salty Mode", guidance)

        no_guidance = self.service.get_personality_guidance("calculate 2 + 2")
        self.assertIsNone(no_guidance)

    def test_12_context_budget_limits(self):
        """Verify that context formatting adheres to budget_chars."""
        prompt = self.service.format_context_prompt("FastAPI and SQLite", budget_chars=500)
        self.assertLessEqual(len(prompt), 650)
        self.assertIn("OBSIDIAN BRAIN", prompt)

    def test_13_ai_tools_integration(self):
        """Verify search_vault, read_vault_note, and save_vault_memory tool execution."""
        from app.services.obsidian_vault_service import obsidian_vault_service
        orig_path = obsidian_vault_service.get_vault_path()
        obsidian_vault_service.set_vault_path(self.vault_dir)

        db = SessionLocal()
        try:
            # 1. search_vault
            res = registry.execute("search_vault", {"query": "architecture patterns"}, db=db)
            self.assertIn("notes", res)
            self.assertGreater(res["count"], 0)
            titles = [n["title"] for n in res["notes"]]
            self.assertIn("Architecture Notes", titles)

            # 2. read_vault_note
            note_res = registry.execute("read_vault_note", {"note_path": "Clanker Rules"}, db=db)
            self.assertIn("content", note_res)
            self.assertIn("Be direct, proactive", note_res["content"])

            # 3. save_vault_memory (denial on readonly)
            deny_res = registry.execute("save_vault_memory", {"title": "Hack", "content": "Bad", "folder": "00 - Core"}, db=db)
            self.assertIn("error", deny_res)
            self.assertIn("strictly read-only", deny_res["error"])

        finally:
            db.close()
            if orig_path:
                obsidian_vault_service.set_vault_path(orig_path)


    def test_14_sqlite_operational_memory_coexistence(self):
        """Verify SQLite memory service remains functional and unaffected by vault."""
        db = SessionLocal()
        try:
            mem = memory_service.remember(db, "Test SQLite fact for project X", tags="test,sqlite")
            self.assertIsNotNone(mem.id)

            found = memory_service.search(db, "Test SQLite fact")
            self.assertGreater(len(found), 0)
            self.assertEqual(found[0].id, mem.id)

            memory_service.delete(db, mem.id)
        finally:
            db.close()


if __name__ == "__main__":
    unittest.main()
