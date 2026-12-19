"""
Phase 1 tests for Clanker V2 Core Runtime (DeepSeek Harness + Ollama Proxy + Permissions).
"""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.runtime.base import PermissionLevel, RuntimeEvent
from app.runtime.dsh_adapter import DshRuntimeAdapter
from app.runtime.router import ModelRouter
from app.runtime.safe_tools import classify_tool_permission, get_system_snapshot
from app.services.ollama_proxy_service import OllamaProxyService, ollama_proxy_service


def test_permission_classifier_three_tiers():
    assert classify_tool_permission("read") == PermissionLevel.READ
    assert classify_tool_permission("mcp__brain__search_vault") == PermissionLevel.READ
    assert classify_tool_permission("search_documents") == PermissionLevel.READ
    assert classify_tool_permission("write") == PermissionLevel.CONTROLLED_WRITE
    assert classify_tool_permission("edit") == PermissionLevel.CONTROLLED_WRITE
    assert classify_tool_permission("mcp__brain__create_vault_note") == PermissionLevel.CONTROLLED_WRITE
    assert classify_tool_permission("pwsh") == PermissionLevel.PRIVILEGED_EXECUTION
    assert classify_tool_permission("bash") == PermissionLevel.PRIVILEGED_EXECUTION
    assert classify_tool_permission("trigger_n8n_workflow") == PermissionLevel.PRIVILEGED_EXECUTION
    assert classify_tool_permission("unknown_custom_tool") == PermissionLevel.PRIVILEGED_EXECUTION


def test_safe_workspace_snapshot_redacts_secrets(tmp_path: Path):
    (tmp_path / ".env").write_text("SECRET=123", encoding="utf-8")
    (tmp_path / "README.md").write_text("# Hello", encoding="utf-8")
    (tmp_path / "src").mkdir()
    snap = get_system_snapshot(str(tmp_path))
    assert snap["exists"] is True
    assert "README.md" in snap["top_level_entries"]
    assert "src/" in snap["top_level_entries"]
    assert ".env" not in snap["top_level_entries"]


def test_ollama_proxy_auth_and_payload_translation():
    proxy = OllamaProxyService(proxy_key="secret-loopback-key")
    assert proxy.verify_auth("Bearer secret-loopback-key") is True
    assert proxy.verify_auth("bearer secret-loopback-key") is True
    assert proxy.verify_auth("Bearer wrong") is False
    assert proxy.verify_auth(None) is False

    model, payload = proxy._build_ollama_payload(
        {
            "model": "qwen3:8b",
            "messages": [
                {"role": "system", "content": "You are Clanker."},
                {"role": "user", "content": [{"type": "text", "text": "Inspect file"}]},
            ],
            "temperature": 0.2,
            "max_tokens": 256,
            "tools": [{"type": "function", "function": {"name": "read", "parameters": {"type": "object"}}}],
        },
        stream=True,
    )
    assert model == "qwen3:8b"
    assert payload["stream"] is True
    assert payload["think"] is False
    assert payload["options"]["temperature"] == 0.2
    assert payload["options"]["num_predict"] == 256
    assert payload["options"]["num_ctx"] <= 8192
    assert payload["messages"][1]["content"] == "Inspect file"
    assert len(payload["tools"]) == 1


def test_ollama_proxy_http_enforces_token():
    client = TestClient(app)
    r_missing = client.get("/api/ollama/v1/models")
    assert r_missing.status_code == 401
    r_wrong = client.post(
        "/api/ollama/v1/chat/completions",
        headers={"Authorization": "Bearer invalid-key"},
        json={"model": "qwen3:8b", "messages": [{"role": "user", "content": "hi"}]},
    )
    assert r_wrong.status_code == 401


def test_ollama_proxy_streams_and_emits_live_tokens():
    proxy = OllamaProxyService(proxy_key="tok")
    lines = [
        json.dumps({"message": {"content": "Hello "}, "done": False}),
        json.dumps({"message": {"content": "Clanker!"}, "done": False}),
        json.dumps(
            {
                "message": {"content": ""},
                "done": True,
                "prompt_eval_count": 12,
                "eval_count": 2,
                "total_duration": 100_000_000,
                "prompt_eval_duration": 20_000_000,
                "eval_duration": 80_000_000,
            }
        ),
    ]

    class _FakeResp:
        status_code = 200

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def aiter_lines(self):
            for item in lines:
                yield item

    class _FakeClient:
        def stream(self, *args, **kwargs):
            return _FakeResp()

    received: list[tuple[str, str]] = []

    async def _run():
        async def _listener(kind: str, text: str):
            received.append((kind, text))

        lid = proxy.register_token_listener(_listener)
        try:
            with patch("app.services.ollama_proxy_service.ollama_service._ensure_vram_headroom", new=AsyncMock()), \
                 patch("app.services.ollama_proxy_service.ollama_service._get_client", return_value=_FakeClient()):
                chunks = [c async for c in proxy.chat_completions_stream({"model": "qwen3:8b", "messages": [{"role": "user", "content": "hi"}]})]
            return chunks
        finally:
            proxy.unregister_token_listener(lid)

    chunks = asyncio.run(_run())
    assert received == [("content", "Hello "), ("content", "Clanker!")]
    assert chunks[-1] == "data: [DONE]\n\n"
    assert any('"finish_reason": "stop"' in c for c in chunks)


def test_model_router_prefers_tool_capable_models():
    router = ModelRouter()

    async def _run():
        with patch.object(router, "get_installed_names", new=AsyncMock(return_value=["qwen2.5-coder:1.5b", "qwen3:8b"])), \
             patch.object(
                 ollama_proxy_service,
                 "probe_model_capabilities",
                 new=AsyncMock(
                     side_effect=lambda name: {
                         "model": name,
                         "tools": name == "qwen3:8b",
                         "vision": False,
                         "thinking": name == "qwen3:8b",
                         "probed": True,
                     }
                 ),
             ):
            return await router.route("lightweight", require_tools=True)

    decision = asyncio.run(_run())
    assert decision["model"] == "qwen3:8b"
    assert decision["tool_capable"] is True


def test_dsh_adapter_approval_and_cancel_roundtrip():
    adapter = DshRuntimeAdapter()
    written: list[dict] = []

    async def _fake_write(obj: dict):
        written.append(obj)

    adapter._write_json = _fake_write  # type: ignore[method-assign]
    q: asyncio.Queue[RuntimeEvent] = asyncio.Queue()
    adapter._session_queues["sess-1"] = q

    async def _run():
        task = asyncio.create_task(
            adapter._handle_server_request(
                {
                    "id": 99,
                    "method": "approval/request",
                    "params": {"sessionId": "sess-1", "toolName": "pwsh", "reason": "Run pytest"},
                }
            )
        )
        ev = await asyncio.wait_for(q.get(), timeout=2.0)
        assert ev.type == "approval_request"
        assert ev.data["permission_level"] == "PRIVILEGED_EXECUTION"
        req_id = ev.data["request_id"]
        assert len(adapter.list_pending_approvals("sess-1")) == 1

        resolved = await adapter.resolve_approval(req_id, "allowed-once")
        assert resolved is True
        await asyncio.wait_for(task, timeout=2.0)
        assert written[-1] == {"jsonrpc": "2.0", "id": 99, "result": {"outcome": "allowed-once"}}

        # Cancel fails closed
        task2 = asyncio.create_task(
            adapter._handle_server_request(
                {
                    "id": 100,
                    "method": "approval/request",
                    "params": {"sessionId": "sess-1", "toolName": "write", "reason": "Edit file"},
                }
            )
        )
        _ = await asyncio.wait_for(q.get(), timeout=2.0)
        await adapter.cancel_session("sess-1")
        await asyncio.wait_for(task2, timeout=2.0)
        assert written[-1] == {"jsonrpc": "2.0", "id": 100, "result": {"outcome": "cancelled"}}

    asyncio.run(_run())


def test_dsh_binary_detected_and_runtime_health_endpoint():
    adapter = DshRuntimeAdapter()
    assert adapter.is_available() is True

    client = TestClient(app)
    r = client.get("/api/runtime/health")
    assert r.status_code == 200
    data = r.json()
    assert data["runtime"]["provider"] == "deepseek-harness"
    assert data["runtime"]["available"] is True

    r_snap = client.get("/api/runtime/safe-tools/workspace-snapshot")
    assert r_snap.status_code == 200
    assert "top_level_entries" in r_snap.json()

    r_apr = client.get("/api/runtime/approvals")
    assert r_apr.status_code == 200
    assert isinstance(r_apr.json(), list)


def test_phase1_defaults_api_404_and_chat_routes_through_dsh():
    from app.core.config import Settings

    fresh = Settings(_env_file=None)
    assert fresh.V2_RUNTIME_ENABLED is True
    assert fresh.APP_HOST == "127.0.0.1"
    assert fresh.OLLAMA_CODER_MODEL == ""

    client = TestClient(app)
    r_missing = client.get("/api/definitely-does-not-exist")
    assert r_missing.status_code == 404
    assert "application/json" in r_missing.headers.get("content-type", "")

    # Verify router prefers configured primary model over hardcoded qwen2.5-coder:7b
    router = ModelRouter()

    async def _route_check():
        with patch("app.runtime.router.settings.OLLAMA_MODEL", "qwen3.5:9b"), \
             patch("app.runtime.router.settings.OLLAMA_CODER_MODEL", ""), \
             patch.object(router, "get_installed_names", new=AsyncMock(return_value=["qwen2.5-coder:7b", "qwen3.5:9b"])), \
             patch.object(
                 ollama_proxy_service,
                 "probe_model_capabilities",
                 new=AsyncMock(return_value={"tools": True, "vision": True, "thinking": True, "probed": True}),
             ):
            return await router.route("coding", require_tools=True)

    decision = asyncio.run(_route_check())
    assert decision["model"] == "qwen3.5:9b"

    # Verify /api/chat/conversations/{id}/send defaults through dsh_runtime_adapter and forwards tool/approval events
    fake_events = [
        RuntimeEvent(type="stage", text="Routing turn to DeepSeek Harness..."),
        RuntimeEvent(type="tool_call", text="Calling tool `read`", data={"name": "read", "call_id": "c1"}),
        RuntimeEvent(type="approval_request", text="Approve read", data={"request_id": "apr_1", "permission_level": "READ"}),
        RuntimeEvent(type="tool_result", text="Tool `read` completed", data={"name": "read", "is_error": False}),
        RuntimeEvent(type="content", text="Verified via DSH!"),
        RuntimeEvent(type="done", text="completed"),
    ]

    async def _fake_stream(*args, **kwargs):
        for ev in fake_events:
            yield ev

    fake_conv = MagicMock()
    fake_conv.id = 999999
    fake_conv.runtime_epoch = 0
    with patch("app.routes.chat_routes.conversation_service.get_conversation", return_value=fake_conv), \
         patch("app.routes.chat_routes.conversation_service.get_messages", return_value=[]), \
         patch("app.routes.chat_routes.conversation_service.add_message"), \
         patch("app.core.config.settings.V2_RUNTIME_ENABLED", True), \
         patch("app.runtime.dsh_adapter.dsh_runtime_adapter.is_available", return_value=True), \
         patch("app.runtime.dsh_adapter.dsh_runtime_adapter.run_stream", side_effect=_fake_stream), \
         patch("app.runtime.router.model_router.route", new=AsyncMock(return_value={"model": "qwen3:8b"})):
        resp = client.post(
            "/api/chat/conversations/999999/send",
            json={"message": "Inspect README.md"},
        )
    assert resp.status_code == 200
    body = resp.text
    assert '"type": "tool_call"' in body
    assert '"type": "approval_request"' in body
    assert '"type": "tool_result"' in body
    assert "Verified via DSH!" in body
    assert "data: [DONE]" in body
