"""Unit tests for Clanker V2 capabilities wired into DeepSeek Harness via MCP."""
from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.runtime.base import PermissionLevel
from app.runtime.clanker_mcp_server import TOOLS as MCP_TOOLS
from app.runtime.safe_tools import classify_tool_permission
from app.services.image_gen_service import ImageGenService
from app.services.ollama_proxy_service import ollama_proxy_service


def test_mcp_server_exposes_expected_11_tools():
    names = {t["name"] for t in MCP_TOOLS}
    assert names == {
        "remember_fact",
        "recall_memory",
        "update_project_checkpoint",
        "brain_maintenance",
        "forget_memory",
        "set_timer",
        "list_timers",
        "cancel_timer",
        "web_search",
        "read_webpage",
        "generate_image",
    }


def test_safe_tools_classifies_mcp_namespaces():
    for tool in ("recall_memory", "list_timers", "web_search", "read_webpage", "brain_maintenance"):
        assert classify_tool_permission(f"mcp__clanker__{tool}") == PermissionLevel.READ
    for tool in ("remember_fact", "set_timer", "cancel_timer", "update_project_checkpoint"):
        assert classify_tool_permission(f"mcp__clanker__{tool}") == PermissionLevel.CONTROLLED_WRITE
    assert classify_tool_permission("mcp__clanker__generate_image") == PermissionLevel.PRIVILEGED_EXECUTION
    assert classify_tool_permission("mcp__clanker__forget_memory") == PermissionLevel.PRIVILEGED_EXECUTION


def test_mcp_call_endpoint_rejects_unauthorized():
    client = TestClient(app)
    r = client.post("/api/runtime/mcp/call", json={"tool": "list_timers", "arguments": {}})
    assert r.status_code == 401
    r2 = client.post(
        "/api/runtime/mcp/call",
        json={"tool": "list_timers", "arguments": {}},
        headers={"Authorization": "Bearer wrong-token"},
    )
    assert r2.status_code == 401


def test_ollama_proxy_translates_image_url_to_images_b64():
    req_body = {
        "model": "qwen3.5:9b",
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": "Read this image."},
                    {"type": "image_url", "image_url": {"url": "data:image/png;base64,QUJDREVGRw=="}},
                ],
            }
        ],
    }
    _url, payload = ollama_proxy_service._build_ollama_payload(req_body, stream=False)
    user_msg = payload["messages"][0]
    assert user_msg["content"] == "Read this image."
    assert user_msg["images"] == ["QUJDREVGRw=="]


def test_image_gen_honest_blocker_when_unconfigured(tmp_path: Path):
    svc = ImageGenService(output_dir=tmp_path)
    with patch.object(svc, "check_comfyui_health", return_value={"url": "http://127.0.0.1:8188", "reachable": False, "ready": False, "checkpoints": [], "selected_checkpoint": None, "error": "ComfyUI is not reachable"}), \
         patch.object(svc, "_check_http_alive", return_value=False), \
         patch.object(svc, "_openai_key", return_value=""), \
         patch.object(svc, "_gemini_key", return_value=""), \
         patch.object(svc, "_configured_provider", return_value="auto"):
        status = svc.get_status()
        assert status["ready"] is False
        assert status["available_providers"] == []
        res = svc.generate("A logo for Clanker")
        assert res["success"] is False
        assert res["status"] == "provider_unavailable"
        assert "setup_options" in res
