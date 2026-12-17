"""Unit tests for sandbox checks, Modelfile generation, and OpenAI-compatible API."""

from pathlib import Path

from fastapi.testclient import TestClient

from forge.api.server import create_app
from forge.config import ForgeConfig, SandboxConfig, load_config
from forge.modelfiles import render_modelfile
from forge.sandbox.runner import run_sandbox_checks


def test_sandbox_catches_syntax_error_and_passes_valid_pytest():
    bad = """```python
def broken(:
    return 1
```"""
    res_bad = run_sandbox_checks(bad, SandboxConfig(timeout_s=10.0, enable_lint=False, enable_typecheck=False))
    assert res_bad and not res_bad[0].passed

    good = """```python
def add(a: int, b: int) -> int:
    return a + b

def test_add() -> None:
    assert add(2, 3) == 5
```"""
    res_good = run_sandbox_checks(good, SandboxConfig(timeout_s=10.0, enable_lint=True, enable_typecheck=True))
    assert all(r.passed for r in res_good), [(r.tool, r.output) for r in res_good]
    assert any(r.tool == "pytest" for r in res_good)


def test_modelfile_generation_includes_rules_and_num_ctx():
    cfg = load_config()
    mf = render_modelfile(cfg, "forge-coder", base_model="qwen3:8b")
    assert "FROM qwen3:8b" in mf
    assert "PARAMETER num_ctx 8192" in mf
    assert "No placeholders" in mf


def test_openai_compatible_models_and_health_endpoints(tmp_path: Path):
    cfg = ForgeConfig(root_dir=tmp_path)
    app = create_app(cfg)
    client = TestClient(app)

    r_models = client.get("/v1/models")
    assert r_models.status_code == 200
    ids = [m["id"] for m in r_models.json()["data"]]
    assert "clanker-forge" in ids
    assert "clanker-forge-fast" in ids

    r_health = client.get("/health")
    assert r_health.status_code == 200
    assert "indexed_chunks" in r_health.json()
