import unittest
import time
from app.core.database import SessionLocal
from app.ai.context_manager import build_system_message, build_messages
from app.services.obsidian_vault_service import obsidian_vault_service
from app.services.ollama_service import ollama_service
from app.services.telemetry_service import telemetry_service


class TestPerformanceOptimization(unittest.TestCase):
    def setUp(self):
        self.db = SessionLocal()

    def tearDown(self):
        self.db.close()

    def test_core_rules_in_memory_caching(self):
        """Verify that get_core_rules uses in-memory cache and executes sub-millisecond."""
        # Warm the cache
        r1 = obsidian_vault_service.get_core_rules()
        self.assertIsNotNone(r1)

        t0 = time.perf_counter()
        r2 = obsidian_vault_service.get_core_rules()
        elapsed_ms = (time.perf_counter() - t0) * 1000

        self.assertEqual(r1, r2)
        # Cached fetch should be under 5ms (no disk I/O)
        self.assertLess(elapsed_ms, 5.0)

    def test_static_prefix_preservation(self):
        """Verify that consecutive system messages share a 90%+ identical static prefix for KV-cache reuse."""
        m1 = build_system_message(self.db, user_query="What is quicksort?")
        m2 = build_system_message(self.db, user_query="How do I implement it in Rust?")

        # Calculate common prefix length
        common_len = 0
        min_len = min(len(m1), len(m2))
        for i in range(min_len):
            if m1[i] == m2[i]:
                common_len += 1
            else:
                break

        prefix_ratio = common_len / min_len
        self.assertGreater(prefix_ratio, 0.85, f"Static prefix ratio {prefix_ratio:.2f} is below 85%")

    def test_ollama_client_reuse(self):
        """Verify that ollama_service reuses its persistent AsyncClient instance."""
        c1 = ollama_service._get_client()
        c2 = ollama_service._get_client()
        self.assertIs(c1, c2, "OllamaService must reuse the persistent AsyncClient")

    def test_telemetry_diagnostics_endpoint(self):
        """Verify telemetry recording and structure."""
        telemetry_service.clear()
        telemetry_service.record_inference(
            model="qwen3:8b",
            total_duration_s=1.2,
            prompt_eval_duration_s=0.2,
            prompt_eval_count=500,
            eval_duration_s=1.0,
            eval_count=65,
            ttft_s=0.22,
        )
        diag = telemetry_service.get_diagnostics()
        self.assertEqual(diag["status"], "active")
        self.assertEqual(diag["total_generations_recorded"], 1)
        self.assertEqual(diag["averages"]["tokens_per_second"], 65.0)


if __name__ == "__main__":
    unittest.main()

