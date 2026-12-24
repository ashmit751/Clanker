"""Regression tests for security hardening and cleanup fixes."""
from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import app
from app.services.reference_library_service import reference_library_service
from app.services.web_search_service import _validate_public_url, web_search_service


@pytest.mark.parametrize(
    "bad_url",
    [
        "file:///etc/passwd",
        "ftp://example.com/file",
        "http://127.0.0.1:7842/api/settings/ollama",
        "http://localhost:11434/api/tags",
        "http://169.254.169.254/latest/meta-data/",
        "http://10.0.0.1/admin",
        "http://192.168.1.1/",
        "http://0.0.0.0:8000/",
    ],
)
def test_fetch_page_blocks_ssrf_and_internal_urls(bad_url: str):
    ok, err = _validate_public_url(bad_url)
    assert ok is False
    assert err
    res = web_search_service.fetch_page(bad_url)
    assert "error" in res


@pytest.mark.parametrize(
    "bad_git_url",
    [
        "",
        "file:///C:/Windows/System32",
        "ext::sh -c id",
        "-uext::evil",
        "--upload-pack=evil https://github.com/a/b.git",
        "ssh://git@github.com/a/b.git",
    ],
)
def test_reference_git_clone_rejects_unsafe_urls(bad_git_url: str):
    with patch("app.services.reference_library_service.subprocess.run") as mock_run:
        with pytest.raises(ValueError):
            reference_library_service.add_repository_by_url(bad_git_url)
        mock_run.assert_not_called()


def test_settings_ollama_patch_validates_host_and_timeout():
    client = TestClient(app)
    r_bad_host = client.patch("/api/settings/ollama", json={"host": "file:///etc/passwd"})
    assert r_bad_host.status_code == 400
    r_bad_timeout = client.patch("/api/settings/ollama", json={"timeout": 0})
    assert r_bad_timeout.status_code == 400
    r_huge_timeout = client.patch("/api/settings/ollama", json={"timeout": 9999})
    assert r_huge_timeout.status_code == 400


def test_reference_library_dir_honors_explicit_config(tmp_path: Path):
    target = tmp_path / "custom_refs"
    s = Settings(_env_file=None, REFERENCE_LIBRARY_DIR=str(target))
    assert s.get_reference_library_dir() == target.resolve()
    assert target.exists()


def test_reference_routes_no_duplicate_search_route():
    paths = [
        (r.path, tuple(sorted(getattr(r, "methods", set()))))
        for r in app.routes
        if getattr(r, "path", "") == "/api/references/search"
    ]
    assert len(paths) == 1
