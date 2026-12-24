"""Tests for Clanker V2 ComfyUI image-generation integration, persistence, and error handling."""
from __future__ import annotations

import io
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

from fastapi.testclient import TestClient
from PIL import Image

from app.main import app
from app.runtime.clanker_mcp_server import TOOLS as MCP_TOOLS
from app.services.image_gen_service import ImageGenService


def _make_real_png_bytes(color=(30, 120, 220), size=(64, 64)) -> bytes:
    img = Image.new("RGB", size, color)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _start_fake_comfyui(
    *,
    checkpoints: list[str] | None = None,
    status_str: str = "success",
    status_messages: list | None = None,
    return_empty_images: bool = False,
    png_bytes: bytes | None = None,
):
    recorded: dict = {"submitted_prompts": []}
    ckpts = checkpoints if checkpoints is not None else ["sd_xl_turbo_1.0.safetensors"]
    img_data = png_bytes if png_bytes is not None else _make_real_png_bytes()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            return

        def _send_json(self, code: int, obj):
            body = json.dumps(obj).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            parsed = urlparse(self.path)
            if parsed.path == "/system_stats":
                return self._send_json(200, {"devices": [{"name": "NVIDIA RTX 5060", "type": "cuda", "vram_total": 8151, "vram_free": 7000}]})
            if parsed.path == "/object_info/CheckpointLoaderSimple":
                return self._send_json(
                    200,
                    {"CheckpointLoaderSimple": {"input": {"required": {"ckpt_name": [ckpts]}}}},
                )
            if parsed.path == "/models/checkpoints":
                return self._send_json(200, ckpts)
            if parsed.path == "/queue":
                return self._send_json(200, {"queue_running": [], "queue_pending": []})
            if parsed.path.startswith("/history/"):
                pid = parsed.path.rsplit("/", 1)[-1]
                if status_str == "error":
                    return self._send_json(200, {pid: {"status": {"status_str": "error", "messages": status_messages or ["boom"]}, "outputs": {}}})
                outputs = {} if return_empty_images else {"9": {"images": [{"filename": "clanker_00001_.png", "subfolder": "", "type": "output"}]}}
                if return_empty_images:
                    outputs = {"9": {"images": []}}
                return self._send_json(200, {pid: {"status": {"status_str": "success"}, "outputs": outputs}})
            if parsed.path == "/view":
                qs = parse_qs(parsed.query)
                if qs.get("filename") == ["clanker_00001_.png"]:
                    self.send_response(200)
                    self.send_header("Content-Type", "image/png")
                    self.send_header("Content-Length", str(len(img_data)))
                    self.end_headers()
                    self.wfile.write(img_data)
                    return
                return self._send_json(404, {"error": "not found"})
            return self._send_json(404, {"error": "unknown route"})

        def do_POST(self):
            if self.path == "/prompt":
                length = int(self.headers.get("Content-Length") or 0)
                data = json.loads(self.rfile.read(length).decode("utf-8"))
                recorded["submitted_prompts"].append(data)
                return self._send_json(200, {"prompt_id": "pid-test-123", "number": 1, "node_errors": {}})
            return self._send_json(404, {"error": "unknown route"})

    server = HTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, f"http://127.0.0.1:{port}", recorded


def test_comfyui_full_generation_workflow_and_storage(tmp_path: Path):
    server, url, recorded = _start_fake_comfyui()
    try:
        svc = ImageGenService(output_dir=tmp_path)
        with patch.object(svc, "_comfy_url", return_value=url), \
             patch.object(svc, "_comfy_workflow_path", return_value=""), \
             patch.object(svc, "_comfy_model", return_value=""), \
             patch.object(svc, "_comfy_unload_ollama", return_value=False), \
             patch.object(svc, "_configured_provider", return_value="comfyui"):
            health = svc.check_comfyui_health()
            assert health["reachable"] is True
            assert health["ready"] is True
            assert health["selected_checkpoint"] == "sd_xl_turbo_1.0.safetensors"

            marker = svc.mark_turn_start()
            res = svc.generate(
                "A futuristic city at sunset",
                size="768x512",
                steps=12,
                seed=42,
                conversation_id=99,
            )
            assert res["success"] is True
            assert res["provider"] == "comfyui"
            assert res["prompt_id"] == "pid-test-123"
            assert res["width"] == 768
            assert res["height"] == 512
            assert res["steps"] == 12
            assert res["seed"] == 42
            assert res["filename"].startswith("conv99_")
            assert res["url"] == f"/api/media/generated/{res['filename']}"
            assert res["markdown"].startswith("![A futuristic city at sunset](/api/media/generated/conv99_")
            saved_file = tmp_path / res["filename"]
            assert saved_file.exists()
            with Image.open(saved_file) as im:
                assert im.format == "PNG"

            # Verify ComfyUI received the exact prompt graph
            assert len(recorded["submitted_prompts"]) == 1
            wf = recorded["submitted_prompts"][0]["prompt"]
            assert wf["6"]["inputs"]["text"] == "A futuristic city at sunset"
            assert wf["5"]["inputs"]["width"] == 768
            assert wf["5"]["inputs"]["height"] == 512
            assert wf["3"]["inputs"]["steps"] == 12
            assert wf["3"]["inputs"]["seed"] == 42
            assert wf["4"]["inputs"]["ckpt_name"] == "sd_xl_turbo_1.0.safetensors"

            # Verify turn-tracking helper captured the generated asset
            collected = svc.collect_since(marker)
            assert len(collected) == 1
            assert collected[0]["url"] == res["url"]
            assert len(svc.list_generated_images(conversation_id=99)) == 1
    finally:
        server.shutdown()
        server.server_close()


def test_comfyui_missing_models_and_oom_and_empty_outputs(tmp_path: Path):
    s_empty, url_empty, _ = _start_fake_comfyui(checkpoints=[])
    s_oom, url_oom, _ = _start_fake_comfyui(status_str="error", status_messages=["CUDA out of memory while allocating"])
    s_noimg, url_noimg, _ = _start_fake_comfyui(return_empty_images=True)
    try:
        svc = ImageGenService(output_dir=tmp_path)
        with patch.object(svc, "_comfy_workflow_path", return_value=""), \
             patch.object(svc, "_comfy_model", return_value=""), \
             patch.object(svc, "_comfy_unload_ollama", return_value=False), \
             patch.object(svc, "_configured_provider", return_value="comfyui"):
            with patch.object(svc, "_comfy_url", return_value=url_empty):
                r1 = svc.generate("sunset")
                assert r1["success"] is False and r1["status"] == "missing_models"

            with patch.object(svc, "_comfy_url", return_value=url_oom):
                r2 = svc.generate("sunset")
                assert r2["success"] is False and r2["status"] == "insufficient_resources"

            with patch.object(svc, "_comfy_url", return_value=url_noimg):
                r3 = svc.generate("sunset")
                assert r3["success"] is False and r3["status"] == "retrieval_failed"
    finally:
        for s in (s_empty, s_oom, s_noimg):
            s.shutdown()
            s.server_close()


def test_comfyui_custom_workflow_injection_and_ui_format_rejection(tmp_path: Path):
    # Valid API workflow JSON
    api_wf = ImageGenService.build_comfyui_workflow("old prompt", "old.safetensors")
    wf_file = tmp_path / "custom_api.json"
    wf_file.write_text(json.dumps(api_wf), encoding="utf-8")
    loaded = ImageGenService.load_custom_comfyui_workflow(
        str(wf_file),
        "new cyberpunk city",
        negative_prompt="blurry",
        width=640,
        height=384,
        steps=15,
        seed=7,
        checkpoint="new.safetensors",
    )
    assert loaded["6"]["inputs"]["text"] == "new cyberpunk city"
    assert loaded["7"]["inputs"]["text"] == "blurry"
    assert loaded["5"]["inputs"]["width"] == 640
    assert loaded["5"]["inputs"]["height"] == 384
    assert loaded["3"]["inputs"]["steps"] == 15
    assert loaded["3"]["inputs"]["seed"] == 7
    assert loaded["4"]["inputs"]["ckpt_name"] == "new.safetensors"

    # UI-export format rejected with actionable message
    ui_wf = tmp_path / "ui_format.json"
    ui_wf.write_text(json.dumps({"nodes": [], "links": []}), encoding="utf-8")
    try:
        ImageGenService.load_custom_comfyui_workflow(str(ui_wf), "test")
        assert False, "Expected ValueError for UI-format workflow"
    except ValueError as exc:
        assert "API Format" in str(exc)


def test_comfyui_unreachable_and_config_persistence(tmp_path: Path):
    env_file = tmp_path / ".env"
    env_file.write_text("OLLAMA_MODEL=qwen3:8b\nCOMFYUI_URL=http://127.0.0.1:8188\n", encoding="utf-8")
    svc = ImageGenService(output_dir=tmp_path)
    with patch.object(svc, "check_comfyui_health", return_value={"url": "http://127.0.0.1:8188", "reachable": False, "ready": False, "checkpoints": [], "selected_checkpoint": None, "error": "ComfyUI is not reachable at http://127.0.0.1:8188."}), \
         patch.object(svc, "_check_http_alive", return_value=False), \
         patch.object(svc, "_openai_key", return_value=""), \
         patch.object(svc, "_gemini_key", return_value=""):
        res = svc.generate("futuristic city", provider="comfyui")
        assert res["success"] is False
        assert res["status"] == "comfyui_unreachable"
        assert "setup_steps" in res

    svc._persist_env_keys({"COMFYUI_URL": "http://127.0.0.1:8199", "COMFYUI_STEPS": "25"}, env_file)
    txt = env_file.read_text(encoding="utf-8")
    assert "OLLAMA_MODEL=qwen3:8b" in txt
    assert "COMFYUI_URL=http://127.0.0.1:8199" in txt
    assert "COMFYUI_STEPS=25" in txt


def test_image_gen_endpoints_and_mcp_schema_and_traversal_guard():
    tool = next(t for t in MCP_TOOLS if t["name"] == "generate_image")
    props = set(tool["inputSchema"]["properties"].keys())
    assert {"prompt", "negative_prompt", "size", "steps", "seed"}.issubset(props)

    client = TestClient(app)
    r_status = client.get("/api/runtime/image-gen/status")
    assert r_status.status_code == 200
    body = r_status.json()
    assert "probes" in body and "comfyui" in body["probes"]
    # Never leak raw API keys
    assert "OPENAI_API_KEY" not in json.dumps(body)
    assert "GEMINI_API_KEY" not in json.dumps(body)

    r_bad = client.patch("/api/runtime/image-gen/config", json={"comfyui_url": "file:///etc/passwd"})
    assert r_bad.status_code == 400
    r_bad_p = client.patch("/api/runtime/image-gen/config", json={"provider": "bogus"})
    assert r_bad_p.status_code == 400

    r_gal = client.get("/api/runtime/image-gen/gallery")
    assert r_gal.status_code == 200 and "images" in r_gal.json()

    r_trav = client.get("/api/media/generated/../../.env")
    assert r_trav.status_code in (400, 404)
