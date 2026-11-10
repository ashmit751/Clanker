import unittest
from app.services.telemetry_service import telemetry_service


class TestTelemetryService(unittest.TestCase):
    def setUp(self):
        telemetry_service.clear()

    def test_record_and_get_inference(self):
        metrics = telemetry_service.record_inference(
            model="qwen3:8b",
            total_duration_s=2.5,
            prompt_eval_duration_s=0.3,
            prompt_eval_count=150,
            eval_duration_s=2.2,
            eval_count=120,
            ttft_s=0.35,
            load_duration_s=0.01,
        )
        self.assertEqual(metrics["model"], "qwen3:8b")
        self.assertEqual(metrics["eval_count"], 120)
        self.assertAlmostEqual(metrics["tokens_per_second"], 54.55, places=1)
        self.assertEqual(metrics["prompt_eval_count"], 150)
        self.assertAlmostEqual(metrics["prompt_eval_tps"], 500.0, places=1)
        self.assertEqual(metrics["ttft_s"], 0.35)

        diag = telemetry_service.get_diagnostics()
        self.assertEqual(diag["status"], "active")
        self.assertEqual(diag["total_generations_recorded"], 1)
        self.assertEqual(diag["averages"]["tokens_per_second"], 54.55)
        self.assertEqual(diag["averages"]["ttft_s"], 0.35)

    def test_empty_diagnostics(self):
        diag = telemetry_service.get_diagnostics()
        self.assertEqual(diag["status"], "ready")
        self.assertEqual(diag["total_generations_recorded"], 0)
        self.assertEqual(diag["averages"]["tokens_per_second"], 0.0)


if __name__ == "__main__":
    unittest.main()

