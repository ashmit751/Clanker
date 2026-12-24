"""Regression tests for image-generation subject preservation, retry metadata, and concurrent isolation."""
from __future__ import annotations

import concurrent.futures
import io
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

from PIL import Image

from app.routes.chat_routes import _extract_previous_image_context
from app.routes.runtime_routes import _execute_mcp_tool
from app.runtime.image_intelligence import classify_visual_request, strip_prompt_scaffolding
from app.services.image_gen_service import ImageGenService


def _png_bytes(color=(255, 220, 40), size=(64, 64)) -> bytes:
    img = Image.new("RGB", size, color)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _start_prompt_capturing_comfyui():
    recorded: list[dict] = []
    lock = threading.Lock()
    png_data = _png_bytes()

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
                return self._send_json(200, {"devices": [{"name": "RTX 5060", "type": "cuda", "vram_total": 8151, "vram_free": 7000}]})
            if parsed.path == "/object_info/CheckpointLoaderSimple":
                return self._send_json(200, {"CheckpointLoaderSimple": {"input": {"required": {"ckpt_name": [["v1-5-pruned-emaonly-fp16.safetensors"]]}}}})
            if parsed.path == "/queue":
                return self._send_json(200, {"queue_running": [], "queue_pending": []})
            if parsed.path.startswith("/history/"):
                pid = parsed.path.rsplit("/", 1)[-1]
                return self._send_json(200, {pid: {"status": {"status_str": "success"}, "outputs": {"9": {"images": [{"filename": f"{pid}.png", "subfolder": "", "type": "output"}]}}}})
            if parsed.path == "/view":
                qs = parse_qs(parsed.query)
                if qs.get("filename"):
                    self.send_response(200)
                    self.send_header("Content-Type", "image/png")
                    self.send_header("Content-Length", str(len(png_data)))
                    self.end_headers()
                    self.wfile.write(png_data)
                    return
            return self._send_json(404, {"error": "not found"})

        def do_POST(self):
            if self.path == "/prompt":
                length = int(self.headers.get("Content-Length") or 0)
                data = json.loads(self.rfile.read(length).decode("utf-8"))
                wf = data["prompt"]
                pid = f"pid-{len(recorded) + 1}"
                with lock:
                    recorded.append({
                        "prompt_id": pid,
                        "client_id": data.get("client_id"),
                        "prompt": wf["6"]["inputs"]["text"],
                        "negative_prompt": wf["7"]["inputs"]["text"],
                        "width": wf["5"]["inputs"]["width"],
                        "height": wf["5"]["inputs"]["height"],
                        "steps": wf["3"]["inputs"]["steps"],
                        "seed": wf["3"]["inputs"]["seed"],
                        "checkpoint": wf["4"]["inputs"]["ckpt_name"],
                    })
                time.sleep(0.05)
                return self._send_json(200, {"prompt_id": pid, "number": len(recorded), "node_errors": {}})
            return self._send_json(404, {"error": "not found"})

    server = HTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, f"http://127.0.0.1:{port}", recorded


def test_sequence_a_simple_smiling_emoji_then_try_again():
    p1 = classify_visual_request("Generate a simple smiling emoji.")
    assert p1.action == "diffusion"
    assert "smiling emoji" in p1.subject.lower()
    assert "smiling emoji" in p1.enhanced_prompt.lower()
    assert "clown" in p1.negative_prompt.lower()
    assert "detailed digital concept art" not in p1.enhanced_prompt.lower()
    assert p1.size == "512x512"

    meta = {
        "filename": "conv201_abc.png",
        "subject": p1.subject,
        "prompt": p1.enhanced_prompt,
        "negative_prompt": p1.negative_prompt,
        "width": 512,
        "height": 512,
        "steps": p1.steps,
    }
    p2 = classify_visual_request("Try again.", previous_image_meta=meta)
    assert p2.action == "reference_transform"
    assert p2.is_regeneration is True
    assert p2.subject == p1.subject
    assert p2.enhanced_prompt == p1.enhanced_prompt
    assert p2.negative_prompt == p1.negative_prompt
    assert p2.size == "512x512"
    assert p2.steps == 20


def test_sequence_b_blue_dragon_then_make_it_simpler():
    p1 = classify_visual_request("Generate a blue dragon.")
    assert p1.action == "diffusion"
    assert "blue dragon" in p1.subject.lower()
    assert "blue dragon" in p1.enhanced_prompt.lower()

    meta = {
        "filename": "conv202_abc.png",
        "subject": p1.subject,
        "prompt": p1.enhanced_prompt,
        "negative_prompt": p1.negative_prompt,
        "width": 512,
        "height": 512,
        "steps": p1.steps,
    }
    p2 = classify_visual_request("Make it simpler.", previous_image_meta=meta)
    assert p2.action == "reference_transform"
    assert p2.is_modification is True
    assert "blue dragon" in p2.subject.lower()
    assert "blue dragon" in p2.enhanced_prompt.lower()
    assert "simple minimalist" in p2.enhanced_prompt.lower()
    assert "cluttered background" in p2.negative_prompt.lower()
    assert p2.enhanced_prompt.count("blue dragon") >= 1
    assert "((" not in p2.enhanced_prompt


def test_sequence_c_horse_then_make_it_more_realistic():
    p1 = classify_visual_request("Generate a horse.")
    assert p1.action == "diffusion"
    assert "horse" in p1.subject.lower()

    meta = {
        "filename": "conv203_abc.png",
        "subject": p1.subject,
        "prompt": p1.enhanced_prompt,
        "negative_prompt": p1.negative_prompt,
        "width": 512,
        "height": 512,
        "steps": p1.steps,
    }
    p2 = classify_visual_request("Make it more realistic.", previous_image_meta=meta)
    assert p2.action == "reference_transform"
    assert p2.is_modification is True
    assert "horse" in p2.subject.lower()
    assert "photorealistic" in p2.enhanced_prompt.lower()
    assert "cartoon" in p2.negative_prompt.lower()
    assert "two animals" in p2.negative_prompt.lower()


def test_legacy_truncated_alt_text_recovers_clean_subject():
    legacy = "(pony:1.2), detailed digital concept art, crisp focus, centered balanced composi"
    assert strip_prompt_scaffolding(legacy) == "pony"
    p2 = classify_visual_request("try generating it again", previous_image_prompt=legacy)
    assert p2.action == "reference_transform"
    assert p2.subject == "pony"
    assert "((" not in p2.enhanced_prompt
    assert p2.size == "512x512"


def test_sequence_d_and_e_isolation_and_concurrency_with_comfyui_logging(tmp_path: Path):
    server, url, recorded = _start_prompt_capturing_comfyui()
    try:
        svc = ImageGenService(output_dir=tmp_path)
        with patch.object(svc, "_comfy_url", return_value=url), \
             patch.object(svc, "_comfy_workflow_path", return_value=""), \
             patch.object(svc, "_comfy_model", return_value="v1-5-pruned-emaonly-fp16.safetensors"), \
             patch.object(svc, "_comfy_unload_ollama", return_value=False), \
             patch.object(svc, "_configured_provider", return_value="comfyui"):

            # Sequence D: emoji in conv 301, horse in conv 302 (isolated sidecars)
            emoji_plan = classify_visual_request("Generate a simple smiling emoji.")
            horse_plan = classify_visual_request("Generate a horse.")

            req_a = svc.begin_request(301, expected_subject=emoji_plan.subject, expected_prompt=emoji_plan.enhanced_prompt, expected_negative=emoji_plan.negative_prompt, expected_size=emoji_plan.size, expected_steps=emoji_plan.steps, user_prompt="Generate a simple smiling emoji.")
            req_b = svc.begin_request(302, expected_subject=horse_plan.subject, expected_prompt=horse_plan.enhanced_prompt, expected_negative=horse_plan.negative_prompt, expected_size=horse_plan.size, expected_steps=horse_plan.steps, user_prompt="Generate a horse.")

            # Sequence E: run BOTH concurrently in threads
            def _run(plan, cid, rid, user_p):
                return svc.generate(
                    plan.enhanced_prompt,
                    size=plan.size,
                    conversation_id=cid,
                    request_id=rid,
                    negative_prompt=plan.negative_prompt,
                    steps=plan.steps,
                    subject=plan.subject,
                    user_prompt=user_p,
                )

            with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
                fa = pool.submit(_run, emoji_plan, 301, req_a, "Generate a simple smiling emoji.")
                fb = pool.submit(_run, horse_plan, 302, req_b, "Generate a horse.")
                res_a = fa.result()
                res_b = fb.result()

            assets_a = svc.end_request(req_a)
            assets_b = svc.end_request(req_b)

            assert res_a["success"] and res_b["success"]
            assert res_a["filename"].startswith("conv301_")
            assert res_b["filename"].startswith("conv302_")
            assert len(assets_a) == 1 and assets_a[0]["url"] == res_a["url"]
            assert len(assets_b) == 1 and assets_b[0]["url"] == res_b["url"]

            meta_a = svc.get_image_metadata(res_a["filename"])
            meta_b = svc.get_image_metadata(res_b["filename"])
            assert meta_a is not None and meta_b is not None
            assert meta_a["conversation_id"] == 301 and "emoji" in meta_a["prompt"].lower() and "horse" not in meta_a["prompt"].lower()
            assert meta_b["conversation_id"] == 302 and "horse" in meta_b["prompt"].lower() and "emoji" not in meta_b["prompt"].lower()
            assert meta_a["request_id"] == req_a
            assert meta_b["request_id"] == req_b

            # Verify sidecar extraction strictly respects conversation message list
            msg_a = SimpleNamespace(role="assistant", content=res_a["markdown"])
            msg_b = SimpleNamespace(role="assistant", content=res_b["markdown"])
            with patch("app.services.image_gen_service.image_gen_service", svc):
                pa, ma = _extract_previous_image_context([msg_a])
                pb, mb = _extract_previous_image_context([msg_b])
            assert "emoji" in pa.lower() and ma["conversation_id"] == 301
            assert "horse" in pb.lower() and mb["conversation_id"] == 302

            # Verify SD 1.5 dimension/step guard prevents 1024x768 @ 50 duplication bug
            svc.generate(
                horse_plan.enhanced_prompt,
                negative_prompt=horse_plan.negative_prompt,
                size="1024x768",
                steps=50,
                conversation_id=302,
                subject="horse",
            )
            last_job = recorded[-1]
            assert (last_job["width"], last_job["height"]) == (768, 512)
            assert last_job["steps"] == 30
            assert "two animals" in last_job["negative_prompt"].lower()

            # Verify Retry generates a DIFFERENT seed on the same intended subject
            r_retry_1 = svc.generate(emoji_plan.enhanced_prompt, size="512x512", negative_prompt=emoji_plan.negative_prompt, steps=20, conversation_id=301, subject=emoji_plan.subject)
            r_retry_2 = svc.generate(emoji_plan.enhanced_prompt, size="512x512", negative_prompt=emoji_plan.negative_prompt, steps=20, conversation_id=301, subject=emoji_plan.subject)
            assert r_retry_1["seed"] != r_retry_2["seed"]
            assert "emoji" in r_retry_1["prompt"].lower() and "emoji" in r_retry_2["prompt"].lower()
    finally:
        server.shutdown()
        server.server_close()


def test_mcp_generate_image_blocks_subject_drift_and_oversized_sd15(tmp_path: Path):
    svc = ImageGenService(output_dir=tmp_path)
    captured: dict = {}

    def fake_generate(prompt, **kwargs):
        captured["prompt"] = prompt
        captured.update(kwargs)
        return {"success": True, "url": "/api/media/generated/conv401_ok.png", "markdown": "![smiling emoji](/api/media/generated/conv401_ok.png)"}

    rid = svc.begin_request(
        401,
        expected_subject="simple smiling emoji",
        expected_prompt="(smiling emoji:1.25), flat 2D vector emoji icon",
        expected_negative="clown, creepy, two animals, duplicate",
        expected_size="512x512",
        expected_steps=20,
        user_prompt="try generating it again",
    )
    try:
        with patch("app.routes.runtime_routes.image_gen_service", svc), \
             patch.object(svc, "generate", side_effect=fake_generate):
            ok, _res = _execute_mcp_tool(
                "generate_image",
                {
                    "prompt": "two brown horses running in a meadow",
                    "size": "1024x768",
                    "steps": 50,
                    "request_id": rid,
                    "conversation_id": 401,
                },
                conversation_id=401,
            )
        assert ok is True
        assert "smiling emoji" in captured["prompt"].lower()
        assert "horse" not in captured["prompt"].lower()
        assert captured["negative_prompt"] == "clown, creepy, two animals, duplicate"
        assert captured["size"] == "512x512"
        assert captured["steps"] == 20
        assert captured["conversation_id"] == 401
        assert captured["request_id"] == rid
    finally:
        svc.end_request(rid)
