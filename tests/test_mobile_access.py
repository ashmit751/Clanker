"""Tests for Clanker LAN mobile access info, health check, QR SVG, and PWA manifest."""
from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from pathlib import Path

from fastapi.testclient import TestClient

from app.main import app
from app.services.mobile_service import detect_lan_ipv4, encode_qr_matrix, render_qr_svg


def test_qr_encoder_produces_valid_matrix_and_svg():
    url = "http://192.168.1.5:7842"
    mat = encode_qr_matrix(url)
    # 24 bytes -> QR Version 2 (25x25 modules)
    assert len(mat) == 25 and all(len(row) == 25 for row in mat)
    # Verify top-left finder pattern center (2..4, 2..4) is dark
    for r in range(2, 5):
        for c in range(2, 5):
            assert mat[r][c] is True
    # Verify SVG parses cleanly as valid XML
    svg = render_qr_svg(url)
    root = ET.fromstring(svg)
    assert root.tag.endswith("svg")
    assert len(list(root.iter())) > 50


def test_lan_detection_and_manifest_icons():
    ip = detect_lan_ipv4()
    assert ip.count(".") == 3
    manifest = json.loads(Path("frontend/assets/manifest.json").read_text(encoding="utf-8"))
    for icon in manifest["icons"]:
        rel = icon["src"].lstrip("/")
        p = Path("frontend") / rel
        assert p.exists() and p.stat().st_size > 1000, f"Missing PWA icon: {p}"


def test_mobile_endpoints_and_loopback_isolation():
    client = TestClient(app)
    r_info = client.get("/api/runtime/mobile/info")
    assert r_info.status_code == 200
    info = r_info.json()
    assert info["lan_url"].startswith("http://")
    assert info["qr_svg_url"] == "/api/runtime/mobile/qr"
    assert info["voice"]["microphone_requires_https"] is True
    assert info["voice"]["tts_works_over_http"] is True
    assert info["internal_services"]["all_isolated"] is True

    r_health = client.get("/api/runtime/mobile/health")
    assert r_health.status_code == 200
    health = r_health.json()
    assert health["ok"] is True
    assert health["internal_ports_isolated"] is True
    assert "ollama" in health["services"]
    assert "deepseek_harness" in health["services"]
    assert "comfyui" in health["services"]
    assert "obsidian_brain" in health["services"]

    r_qr = client.get("/api/runtime/mobile/qr")
    assert r_qr.status_code == 200
    assert "image/svg+xml" in r_qr.headers.get("content-type", "")
    assert "<svg" in r_qr.text
