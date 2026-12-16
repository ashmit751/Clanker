import asyncio
import os
import time
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from app.ai.context_manager import (
    _PROJ_CTX_CACHE,
    build_messages,
    build_system_message,
    get_active_project_context,
    invalidate_project_context_cache,
)
from app.core.database import SessionLocal
from app.services.hardware_service import hardware_service
from app.services.obsidian_vault_service import obsidian_vault_service
from app.services.ollama_service import ollama_service
from app.services.telemetry_service import telemetry_service
from app.services.workspace_service import workspace_service


class TestPerformanceOptimization(unittest.TestCase):
    def setUp(self):
        self.db = SessionLocal()

    def tearDown(self):
        self.db.close()

    def test_core_rules_in_memory_caching(self):
        """Verify that get_core_rules uses in-memory cache and executes sub-millisecond."""
        r1 = obsidian_vault_service.get_core_rules()
        self.assertIsNotNone(r1)

        t0 = time.perf_counter()
        r2 = obsidian_vault_service.get_core_rules()
        elapsed_ms = (time.perf_counter() - t0) * 1000

        self.assertEqual(r1, r2)
        self.assertLess(elapsed_ms, 5.0)

    def test_static_prefix_preservation(self):
        """Verify that consecutive system messages share a high identical static prefix for KV-cache reuse."""
        m1 = build_system_message(self.db, user_query="What is quicksort?")
        m2 = build_system_message(self.db, user_query="How do I implement it in Rust?")

        common_len = 0
        min_len = min(len(m1), len(m2))
        for i in range(min_len):
            if m1[i] == m2[i]:
                common_len += 1
            else:
                break

        prefix_ratio = common_len / min_len
        self.assertGreater(prefix_ratio, 0.85, f"Static prefix ratio {prefix_ratio:.2f} is below 85%")

    def test_history_summarization_preserves_recent_and_compresses_old(self):
        """Verify conversations longer than MAX_HISTORY=12 compress older turns into a concise digest."""
        convo = []
        for i in range(20):
            role = "user" if i % 2 == 0 else "assistant"
            convo.append({"role": role, "content": f"Turn {i}: Sample historical context line {i}."})

        msgs = build_messages(self.db, convo, "Final current question")
        # 1 base system + 1 summary system + 12 recent turns + 1 user query = 15 messages
        self.assertEqual(len(msgs), 15)
        self.assertEqual(msgs[1]["role"], "system")
        self.assertIn("[Earlier Conversation Summary", msgs[1]["content"])
        self.assertIn("Turn 8", msgs[-13]["content"])
        self.assertEqual(msgs[-1]["content"], "Final current question")

    def test_project_context_ttl_cache_and_invalidation(self):
        """Verify get_active_project_context caches briefly and respects explicit invalidation."""
        invalidate_project_context_cache()
        c1 = get_active_project_context(self.db)
        self.assertGreater(len(_PROJ_CTX_CACHE), 0)

        t0 = time.perf_counter()
        c2 = get_active_project_context(self.db)
        elapsed_ms = (time.perf_counter() - t0) * 1000
        self.assertEqual(c1, c2)
        self.assertLess(elapsed_ms, 5.0)

        invalidate_project_context_cache()
        self.assertEqual(len(_PROJ_CTX_CACHE), 0)

    def test_hardware_cpu_gpu_caching_and_snapshot(self):
        """Verify CPU/GPU caching prevents repeated slow PowerShell calls and snapshot works fast."""
        hardware_service.detect_cpu()
        hardware_service.detect_gpus()

        t0 = time.perf_counter()
        cpu2 = hardware_service.detect_cpu()
        gpu2 = hardware_service.detect_gpus()
        elapsed_ms = (time.perf_counter() - t0) * 1000

        self.assertIn("model", cpu2)
        self.assertIn("has_gpu", gpu2)
        # Cached CPU/GPU lookup avoids spawning PowerShell (interval=0.05s psutil)
        self.assertLess(elapsed_ms, 250.0)

        snap = hardware_service.get_resource_snapshot()
        for key in ("cpu_percent", "cpu_model", "ram", "process_rss_mb", "gpu", "loaded_models"):
            self.assertIn(key, snap)
        self.assertGreater(snap["process_rss_mb"], 0)

    def test_workspace_fast_tree_lazy_children_and_git_cache(self):
        """Verify os.scandir depth-capped tree marks lazy dirs, children endpoint loads them, and git status caches."""
        repo_root = os.getcwd()
        prev_ws = workspace_service.active_workspace_path
        try:
            tree = workspace_service.get_file_tree(repo_root, db=self.db, max_depth=2)
            self.assertTrue(tree["is_dir"])
            app_node = next((c for c in tree.get("children", []) if c["name"] == "app"), None)
            self.assertIsNotNone(app_node)
            services_node = next((c for c in app_node.get("children", []) if c["name"] == "services"), None)
            self.assertIsNotNone(services_node)
            self.assertTrue(services_node.get("lazy"), "Depth > max_depth directories should be marked lazy")

            children = workspace_service.get_directory_children(services_node["path"], db=self.db, depth=1)
            self.assertGreater(len(children.get("children", [])), 0)

            workspace_service.invalidate_workspace_caches(repo_root)
            g1 = workspace_service.get_git_status(repo_root, db=self.db)
            with patch("app.services.workspace_service.subprocess.run") as mock_git:
                t0 = time.perf_counter()
                g2 = workspace_service.get_git_status(repo_root, db=self.db)
                git_cached_ms = (time.perf_counter() - t0) * 1000
                mock_git.assert_not_called()
            self.assertEqual(g1.get("branch"), g2.get("branch"))
            self.assertLess(git_cached_ms, 25.0)
        finally:
            if prev_ws:
                workspace_service.set_active_workspace(prev_ws)

    def test_ollama_client_reuse_and_vram_headroom_unloading(self):
        """Verify persistent AsyncClient reuse and automatic unloading of conflicting heavy models on 8GB VRAM."""
        c1 = ollama_service._get_client()
        c2 = ollama_service._get_client()
        self.assertIs(c1, c2, "OllamaService must reuse the persistent AsyncClient")

        prev_hint = ollama_service._active_model_hint
        orig_get_client = ollama_service._get_client
        try:
            ollama_service._active_model_hint = None
            mock_ps_resp = MagicMock()
            mock_ps_resp.status_code = 200
            mock_ps_resp.json.return_value = {
                "models": [
                    {"name": "other:14b", "size_vram": 6 * (1024 ** 3)},
                ]
            }
            mock_client = MagicMock()
            mock_client.get = AsyncMock(return_value=mock_ps_resp)
            mock_client.post = AsyncMock(return_value=MagicMock(status_code=200))
            ollama_service._get_client = lambda: mock_client

            asyncio.run(ollama_service._ensure_vram_headroom("qwen3:8b"))
            mock_client.post.assert_awaited_once_with(
                "/api/generate",
                json={"model": "other:14b", "keep_alive": 0},
                timeout=4.0,
            )
            self.assertEqual(ollama_service._active_model_hint, "qwen3:8b")

            # Subsequent call with same active model skips /api/ps completely
            mock_client.get.reset_mock()
            asyncio.run(ollama_service._ensure_vram_headroom("qwen3:8b"))
            mock_client.get.assert_not_awaited()
        finally:
            ollama_service._get_client = orig_get_client
            ollama_service._active_model_hint = prev_hint

    def test_telemetry_diagnostics_and_ttft_recording(self):
        """Verify telemetry recording captures TTFT and context tokens accurately."""
        telemetry_service.clear()
        telemetry_service.record_inference(
            model="qwen3:8b",
            total_duration_s=1.2,
            prompt_eval_duration_s=0.2,
            prompt_eval_count=500,
            eval_duration_s=1.0,
            eval_count=65,
            ttft_s=0.22,
            context_tokens=4096,
        )
        diag = telemetry_service.get_diagnostics()
        self.assertEqual(diag["status"], "active")
        self.assertEqual(diag["total_generations_recorded"], 1)
        self.assertEqual(diag["averages"]["tokens_per_second"], 65.0)
        self.assertEqual(diag["averages"]["ttft_s"], 0.22)
        self.assertEqual(diag["recent_history"][0]["context_tokens"], 4096)

    def test_performance_api_routes(self):
        """Verify resource snapshot, lazy tree, and telemetry HTTP endpoints respond cleanly."""
        from fastapi.testclient import TestClient
        from app.main import app

        prev_ws = workspace_service.active_workspace_path
        try:
            with TestClient(app) as client:
                r_res = client.get("/api/settings/resources")
                self.assertEqual(r_res.status_code, 200)
                self.assertIn("process_rss_mb", r_res.json())

                r_diag = client.get("/api/chat/diagnostics")
                self.assertEqual(r_diag.status_code, 200)
                self.assertIn("status", r_diag.json())

                repo_root = os.getcwd()
                r_tree = client.get(f"/api/workspace/tree?folder_path={repo_root}&depth=2")
                self.assertEqual(r_tree.status_code, 200)
                self.assertIn("children", r_tree.json())

                app_dir = os.path.join(repo_root, "app")
                r_children = client.get(f"/api/workspace/tree/children?dir_path={app_dir}&depth=1")
                self.assertEqual(r_children.status_code, 200)
                self.assertGreater(len(r_children.json().get("children", [])), 0)
        finally:
            if prev_ws:
                workspace_service.set_active_workspace(prev_ws)


if __name__ == "__main__":
    unittest.main()

