"""
Unit & Integration Tests for Clanker 2.0 Reference Library & Knowledge Intelligence.
Verifies:
- Isolated repository storage under E:\\AI\\references by category
- Manifest analysis, license detection, and pattern recognition
- Brain Markdown summary synchronization under brain/references/repositories/
- Multi-factor pattern search & architectural context briefing generation
- API endpoints: /api/references/status, /api/references/search, /api/references/context
"""
import os
import shutil
import unittest
from pathlib import Path
from fastapi.testclient import TestClient

from app.main import create_app
from app.services.reference_library_service import reference_library_service


class TestReferenceLibrary(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = create_app()
        cls.client = TestClient(cls.app)
        cls.test_dir = Path("scratch/test_ref_mock").resolve()
        cls.test_dir.mkdir(parents=True, exist_ok=True)

        # Create mock repository structure
        (cls.test_dir / "package.json").write_text("""{
            "name": "dashboard-kit",
            "version": "1.0.0",
            "dependencies": {
                "react": "^18.2.0",
                "tailwindcss": "^3.0.0"
            }
        }""", encoding="utf-8")

        (cls.test_dir / "LICENSE").write_text("""MIT License
Copyright (c) 2026 Reference Author
Permission is hereby granted, free of charge...""", encoding="utf-8")

        (cls.test_dir / "README.md").write_text("""# Modern Responsive Dashboard
A high-performance analytics dashboard component kit featuring dark mode, charts, and fluid layout.""", encoding="utf-8")

        comp_dir = cls.test_dir / "src" / "components"
        comp_dir.mkdir(parents=True, exist_ok=True)
        (comp_dir / "MetricCard.tsx").write_text("""export const MetricCard = ({ title, value }: { title: string, value: string }) => {
            return <div className="card"><h3>{title}</h3><p>{value}</p></div>;
        };""", encoding="utf-8")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.test_dir, ignore_errors=True)

    def test_01_reference_root_and_categories(self):
        """Verify dedicated reference root path and directory layout."""
        root = reference_library_service.get_reference_root()
        self.assertTrue(root.exists(), f"Reference root {root} must exist")
        self.assertTrue(str(root).startswith("E:\\") or "data" in str(root).lower())

    def test_02_license_inspection(self):
        """Verify license parser identifies MIT license and attribution."""
        lic = reference_library_service.inspect_license(self.test_dir)
        self.assertEqual(lic["license"], "MIT")
        self.assertTrue(lic["permissive"])
        self.assertFalse(lic["copyleft"])
        self.assertIn("2026 Reference Author", lic["attribution_notice"])

    def test_03_repo_profile_detection(self):
        """Verify framework and component architecture detection."""
        profile = reference_library_service.detect_repo_profile(self.test_dir)
        self.assertEqual(profile["framework"], "React")
        self.assertEqual(profile["language"], "JavaScript")
        self.assertIn("Component Architecture", profile["capabilities"])
        self.assertIn("Component-Driven UI", profile["design_patterns"])

    def test_04_index_repository_and_brain_sync(self):
        """Verify repository indexing records snippets and syncs to Clanker Brain."""
        res = reference_library_service.index_repository(
            repo_dir=self.test_dir,
            name="test_dashboard_kit",
            url="https://github.com/mock/dashboard-kit.git",
            category="dashboards",
        )
        self.assertTrue(res["success"])
        self.assertEqual(res["category"], "dashboards")
        self.assertTrue(res["indexed_files"] >= 1)

        # Check brain file
        brain_file = Path("brain/references/repositories/test_dashboard_kit.md")
        self.assertTrue(brain_file.exists(), "Brain summary file must be created")
        content = brain_file.read_text(encoding="utf-8")
        self.assertIn("test_dashboard_kit", content)
        self.assertIn("dashboards", content)
        self.assertIn("MIT", content)

    def test_05_multi_factor_reference_search(self):
        """Verify searching reference library matches keywords and symbols."""
        results = reference_library_service.search_references(query="MetricCard dashboard", limit=5)
        self.assertTrue(len(results) >= 1)
        first = results[0]
        self.assertEqual(first["repo_name"], "test_dashboard_kit")
        self.assertIn("MetricCard", first["file_path"])

    def test_06_reference_context_briefing(self):
        """Verify generating architectural reference context for coding workflows."""
        context = reference_library_service.get_reference_context_for_task(query="MetricCard analytics")
        self.assertTrue(len(context) > 0)
        self.assertIn("test_dashboard_kit", context)
        self.assertIn("MetricCard.tsx", context)
        self.assertIn("Architectural & Design Reference Context", context)

    def test_07_reference_api_endpoints(self):
        """Verify HTTP endpoints for reference library."""
        # Status
        r = self.client.get("/api/references/status")
        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertIn("root_directory", data)
        self.assertIn("repositories", data)

        # Search
        r = self.client.get("/api/references/search?q=MetricCard")
        self.assertEqual(r.status_code, 200)
        self.assertIsInstance(r.json(), list)

        # Context
        r = self.client.get("/api/references/context?query=MetricCard")
        self.assertEqual(r.status_code, 200)
        self.assertIn("context", r.json())


if __name__ == "__main__":
    unittest.main()
