"""
Automated Test Suite for Clanker Engineering Reference Library & Blueprints.
Tests repository indexing, license analysis, directory isolation,
search snippet extraction, blueprint matching, and safe template imports.
"""
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from fastapi.testclient import TestClient

from app.main import create_app
from app.core.database import SessionLocal, init_db
from app.services.reference_library_service import ReferenceLibraryService, reference_library_service
from app.services.reference_blueprints import BLUEPRINTS
from app.ai.tools import registry


class TestReferenceLibrary(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        init_db()
        cls.app = create_app()
        cls.client = TestClient(cls.app)
        cls.db = SessionLocal()

    @classmethod
    def tearDownClass(cls):
        cls.db.close()

    def setUp(self):
        self.service = ReferenceLibraryService()

    def test_directory_isolation_and_path_validation(self):
        """Reference library paths must be strictly isolated from active workspace and prevent traversal."""
        root = self.service.get_reference_root()
        self.assertTrue(root.exists())

        # Valid path within library
        is_safe, valid_path, err = self.service.validate_reference_path("react-ts-vite-reference/package.json")
        self.assertTrue(is_safe)
        self.assertTrue(str(valid_path).startswith(str(root)))

        # Path traversal attack must be blocked
        is_safe_bad1, _, _ = self.service.validate_reference_path("../../app/main.py")
        self.assertFalse(is_safe_bad1)

        is_safe_bad2, _, _ = self.service.validate_reference_path("/etc/passwd")
        self.assertFalse(is_safe_bad2)

        # Direct read with traversal must raise PermissionError
        with self.assertRaises(PermissionError):
            self.service.read_reference_file("react-ts-vite-reference", "../../app/main.py")

    def test_license_inspection_engine(self):
        """SPDX license detection, permissiveness, and copyleft flag verification."""
        # Test MIT
        mit_text = "MIT License\n\nCopyright (c) 2026 Clanker Autonomous Systems\nPermission is hereby granted..."
        info_mit = self.service.inspect_license(mit_text)
        self.assertEqual(info_mit["spdx_id"], "MIT")
        self.assertTrue(info_mit["permissive"])
        self.assertFalse(info_mit["copyleft"])
        self.assertIn("Clanker Autonomous Systems", info_mit["attribution_notice"])

        # Test Apache-2.0
        apache_text = "Licensed under the Apache License, Version 2.0 (the 'License')..."
        info_apache = self.service.inspect_license(apache_text)
        self.assertEqual(info_apache["spdx_id"], "Apache-2.0")
        self.assertTrue(info_apache["permissive"])
        self.assertFalse(info_apache["copyleft"])

        # Test GPL-3.0
        gpl_text = "GNU GENERAL PUBLIC LICENSE Version 3, 29 June 2007..."
        info_gpl = self.service.inspect_license(gpl_text)
        self.assertEqual(info_gpl["spdx_id"], "GPL-3.0")
        self.assertFalse(info_gpl["permissive"])
        self.assertTrue(info_gpl["copyleft"])

    def test_starter_reference_seeding_and_indexing(self):
        """Verify built-in starter repositories are seeded and indexed properly."""
        repos = self.service.list_repositories()
        self.assertGreaterEqual(len(repos), 3)

        repo_names = [r["name"] for r in repos]
        self.assertIn("react-ts-vite-reference", repo_names)
        self.assertIn("fastapi-modular-reference", repo_names)
        self.assertIn("threejs-interactive-reference", repo_names)

        react_repo = self.service.get_repository("react-ts-vite-reference")
        self.assertIsNotNone(react_repo)
        self.assertIn("React", react_repo["framework"])
        self.assertEqual(react_repo["language"], "TypeScript")
        self.assertEqual(react_repo["license_spdx"], "MIT")
        self.assertGreater(react_repo["indexed_files_count"], 0)

    def test_safe_read_reference_file(self):
        """Safely read reference file with bounded line counts and attribution."""
        res = self.service.read_reference_file("react-ts-vite-reference", "package.json", max_lines=20)
        self.assertTrue(res["success"])
        self.assertEqual(res["repo_id"], "react-ts-vite-reference")
        self.assertIn("react-ts-vite-reference", res["content"])
        self.assertIn("MIT", res["license_spdx"])

        # Attempt to read non-existent file
        with self.assertRaises(FileNotFoundError):
            self.service.read_reference_file("react-ts-vite-reference", "non_existent_file.xyz")

    def test_multi_factor_search(self):
        """Test searching reference code snippets with query and filters."""
        # Query for react
        results = self.service.search_references("react", limit=5)
        self.assertGreater(len(results), 0)
        top = results[0]
        self.assertIn("code", top)
        self.assertIn("repo_name", top)
        self.assertIn("rel_path", top)
        self.assertIn("score", top)

        # Filter by framework
        fastapi_results = self.service.search_references("FastAPI", framework="FastAPI", limit=5)
        self.assertGreater(len(fastapi_results), 0)
        self.assertEqual(fastapi_results[0]["repo_name"], "fastapi-modular-reference")

    def test_curated_blueprints_completeness(self):
        """Verify all 13 curated blueprints exist and have required metadata."""
        self.assertEqual(len(BLUEPRINTS), 13)

        required_keys = ["id", "title", "project_type", "description", "structure", "setup_commands", "files"]
        for bp_id, bp in BLUEPRINTS.items():
            for key in required_keys:
                self.assertIn(key, bp, f"Blueprint {bp_id} missing key '{key}'")
            self.assertGreater(len(bp["files"]), 0, f"Blueprint {bp_id} has no starter files")

    def test_blueprint_query_matcher(self):
        """Test intelligent blueprint matching based on user query."""
        m_three = self.service.match_blueprint_for_request("Please create a 3D WebGL interactive website")
        self.assertIsNotNone(m_three)
        self.assertEqual(m_three["id"], "threejs-3d-website")

        m_api = self.service.match_blueprint_for_request("Build a Python backend API with FastAPI")
        self.assertIsNotNone(m_api)
        self.assertEqual(m_api["id"], "fastapi-backend")

        m_dash = self.service.match_blueprint_for_request("Build an admin dashboard with metrics and analytics")
        self.assertIsNotNone(m_dash)
        self.assertEqual(m_dash["id"], "react-admin-dashboard")

    def test_blueprint_import_safety(self):
        """Test importing blueprint into a temporary workspace directory."""
        temp_dir = tempfile.mkdtemp(prefix="clanker_bp_test_")
        try:
            # First import without overwrite
            res1 = self.service.import_blueprint("react-ts-website", target_dir=temp_dir, overwrite=False)
            self.assertTrue(res1["success"])
            self.assertGreater(res1["created_count"], 0)
            self.assertEqual(res1["skipped_count"], 0)

            # Check that files exist on disk
            pkg_json = Path(temp_dir) / "package.json"
            self.assertTrue(pkg_json.exists())
            self.assertIn("clanker-react-ts-app", pkg_json.read_text(encoding="utf-8"))

            # Second import without overwrite should skip already existing files
            res2 = self.service.import_blueprint("react-ts-website", target_dir=temp_dir, overwrite=False)
            self.assertEqual(res2["created_count"], 0)
            self.assertGreater(res2["skipped_count"], 0)

            # Import with overwrite=True
            res3 = self.service.import_blueprint("react-ts-website", target_dir=temp_dir, overwrite=True)
            self.assertGreater(res3["created_count"], 0)
            self.assertEqual(res3["skipped_count"], 0)
        finally:
            shutil.rmtree(temp_dir, ignore_errors=True)

    def test_rest_api_endpoints(self):
        """Test reference library REST endpoints."""
        # GET /api/references/status
        r_status = self.client.get("/api/references/status")
        self.assertEqual(r_status.status_code, 200)
        status_data = r_status.json()
        self.assertIn("repository_count", status_data)
        self.assertEqual(status_data["blueprint_count"], 13)

        # GET /api/references/repos
        r_repos = self.client.get("/api/references/repos")
        self.assertEqual(r_repos.status_code, 200)
        repos_data = r_repos.json()
        self.assertIsInstance(repos_data, list)
        self.assertGreaterEqual(len(repos_data), 3)

        # GET /api/references/search
        r_search = self.client.get("/api/references/search?q=vite&limit=3")
        self.assertEqual(r_search.status_code, 200)
        self.assertIsInstance(r_search.json(), list)

        # GET /api/references/blueprints
        r_bps = self.client.get("/api/references/blueprints")
        self.assertEqual(r_bps.status_code, 200)
        self.assertEqual(len(r_bps.json()), 13)

        # GET /api/references/blueprints/threejs-3d-website
        r_bp = self.client.get("/api/references/blueprints/threejs-3d-website")
        self.assertEqual(r_bp.status_code, 200)
        self.assertEqual(r_bp.json()["id"], "threejs-3d-website")

    def test_ai_agent_tools_execution(self):
        """Test AI agent tool registrations and invocations."""
        # list_project_blueprints
        bp_list_res = registry.execute("list_project_blueprints", {"category": "frontend"}, self.db)
        self.assertIn("blueprints", bp_list_res)
        self.assertGreater(bp_list_res["count"], 0)

        # get_project_blueprint
        bp_get_res = registry.execute("get_project_blueprint", {"blueprint_id": "fastapi-backend"}, self.db)
        self.assertEqual(bp_get_res["id"], "fastapi-backend")
        self.assertIn("requirements.txt", bp_get_res["file_names"])

        # search_reference_library
        search_res = registry.execute("search_reference_library", {"query": "react", "limit": 4}, self.db)
        self.assertIn("snippets", search_res)
        self.assertGreater(search_res["result_count"], 0)

        # read_reference_file
        read_res = registry.execute(
            "read_reference_file",
            {"repo_id": "fastapi-modular-reference", "rel_path": "main.py", "max_lines": 30},
            self.db
        )
        self.assertIn("content", read_res)
        self.assertIn("FastAPI", read_res["content"])


if __name__ == "__main__":
    unittest.main()
