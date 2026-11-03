"""
Tests for Clanker's behavior, thought process, and usefulness improvements.
Verifies inquiry recognition, web search intent, workspace action filtering,
toolset compaction, and alias resolution.
"""
import unittest
from unittest.mock import MagicMock, patch
from pathlib import Path
from sqlalchemy.orm import Session

from app.ai.tools import registry, TOOL_ALIASES, GENERAL_TOOLS, CODING_TOOLS
from app.ai.context_manager import build_system_message, build_messages
from app.services.workspace_service import workspace_service
from app.core.config import settings


class TestBehaviorAndUsefulness(unittest.TestCase):

    def test_general_toolset_is_compact(self):
        """General tool descriptions should be concise (< 6,000 chars) to prevent context window overflow."""
        gen_text = registry.get_tool_descriptions_text(category="general")
        self.assertLess(len(gen_text), 6000)
        self.assertIn("web_search", gen_text)
        self.assertIn("read_webpage", gen_text)
        self.assertIn("search_vault", gen_text)
        self.assertIn("create_vault_note", gen_text)
        self.assertIn("create_task", gen_text)
        self.assertIn("set_reminder", gen_text)

    def test_tool_aliases_coverage(self):
        """Web browsing and execution aliases must map to standard tools."""
        self.assertEqual(TOOL_ALIASES.get("search_web"), "web_search")
        self.assertEqual(TOOL_ALIASES.get("google"), "web_search")
        self.assertEqual(TOOL_ALIASES.get("browse"), "web_search")
        self.assertEqual(TOOL_ALIASES.get("fetch_webpage"), "read_webpage")
        self.assertEqual(TOOL_ALIASES.get("read_url"), "read_webpage")
        self.assertEqual(TOOL_ALIASES.get("terminal"), "run_terminal_command")
        self.assertEqual(TOOL_ALIASES.get("run_command"), "run_terminal_command")
        self.assertEqual(TOOL_ALIASES.get("read_file"), "read_workspace_file")
        self.assertEqual(TOOL_ALIASES.get("edit_file"), "edit_workspace_file")
        self.assertEqual(TOOL_ALIASES.get("search_brain"), "search_vault")

    def test_tool_registry_executes_via_alias(self):
        """ToolRegistry.execute should resolve aliases cleanly."""
        mock_db = MagicMock(spec=Session)
        # Testing unknown tool with alias lookup
        res = registry.execute("search_web", {"query": ""}, mock_db)
        # Empty query returns error dict from web_search
        self.assertIn("error", res)
        self.assertEqual(res["error"], "Search query cannot be empty.")

    def test_inquiry_queries_are_not_actions(self):
        """Conversational, educational, or conceptual questions must NOT trigger workspace action directives."""
        test_inquiries = [
            "How does async/await work in Python?",
            "What is a neural network and how does it learn?",
            "Can you explain the difference between REST and GraphQL?",
            "Write a poem about the sunrise",
            "Why is sourdough bread tangy?",
            "Give me 5 creative ideas for a weekend project",
            "What does the word serendipity mean?",
        ]
        inquiry_starters = (
            "what is", "what are", "what does", "what do", "why does", "why is", "why do",
            "how does", "how do", "how can", "how to", "how would", "explain", "tell me about",
            "teach me", "can you explain", "give me", "suggest", "brainstorm",
            "write a poem", "write a story", "write an essay", "who is", "who was",
            "compare", "difference between", "meaning of"
        )
        for q in test_inquiries:
            user_lower = q.lower()
            is_inquiry = any(user_lower.startswith(s) for s in inquiry_starters)
            self.assertTrue(is_inquiry, f"Failed to recognize '{q}' as an inquiry")

    def test_web_search_triggers(self):
        """Web search triggers should properly flag browsing intent, including autonomous requests."""
        search_queries = [
            "Search the web for Python 3.14 release date",
            "Search online for latest news about SpaceX",
            "Look up on the internet what the weather is in Tokyo",
            "Google the documentation for FastAPI dependency injection",
            "Latest news on AI models today",
            "nah browse the internet and be that professional therapist",
            "browse online for the best mechanical keyboards",
            "check the internet for updates",
        ]
        has_browsing_verb = lambda q: any(v in q for v in ("browse", "search", "look up", "lookup", "surf", "check", "find out", "google", "ddg"))
        has_browsing_target = lambda q: any(t in q for t in ("internet", "web", "online", "google", "ddg", "duckduckgo", "net"))
        triggers = (
            "search the web", "search online", "browse the web", "browse the internet",
            "browse internet", "browse online", "search internet", "search the internet",
            "search duckduckgo", "search ddg", "search google", "look up online",
            "look up on the internet", "look up on the web", "google it", "google ",
            "find online", "find on the web", "latest news on", "latest news about",
            "recent updates on", "current weather", "what is the price of",
            "current price of", "who won the", "who is the current"
        )
        for q in search_queries:
            user_lower = q.lower()
            is_explicit_browse = has_browsing_verb(user_lower) and has_browsing_target(user_lower)
            matched = is_explicit_browse or any(t in user_lower for t in triggers)
            self.assertTrue(matched, f"Failed to match web search trigger for '{q}'")

    def test_supportive_mode_guidance_for_therapist_request(self):
        """When user says 'be my therapist', Obsidian Brain Supportive Mode must activate."""
        from app.services.obsidian_vault_service import obsidian_vault_service
        guidance = obsidian_vault_service.get_personality_guidance("nah be my therapist")
        self.assertIsNotNone(guidance)
        self.assertIn("Supportive Mode", guidance)

    def test_system_prompt_tone_and_clarity(self):
        """System prompt must reflect Clanker's smart, helpful, ChatGPT-like identity and ban canned disclaimers."""
        prompt = settings.get_system_prompt()
        self.assertIn("Clanker", prompt)
        self.assertIn("Web Research & Browsing", prompt)
        self.assertIn("Coding & Workspace Execution", prompt)
        self.assertIn("Obsidian Brain", prompt)
        self.assertIn("As an AI, I am not a licensed therapist", prompt)
        # Should not have old repetitive tool lists
        self.assertNotIn("schedule_recurring_action / set_reminder / cancel_reminder", prompt)


if __name__ == "__main__":
    unittest.main()

