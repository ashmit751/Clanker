"""Tests for Clanker V2 Image Generation Intelligence Layer (all 10 requested scenarios)."""
from __future__ import annotations

from pathlib import Path

from app.runtime.image_intelligence import classify_visual_request, render_structured_svg


def test_case_01_generate_sunset():
    plan = classify_visual_request("Generate me a sunset.")
    assert plan.action == "diffusion"
    assert plan.renderer == "comfyui"
    assert "sunset" in plan.enhanced_prompt.lower()
    assert plan.size == "512x512"
    assert plan.checklist is not None
    assert plan.checklist.lighting


def test_case_02_3d_motorcycle():
    plan = classify_visual_request("Create a 3D render of a futuristic motorcycle.")
    assert plan.action == "diffusion"
    assert "3d" in plan.enhanced_prompt.lower()
    assert "motorcycle" in plan.enhanced_prompt.lower()


def test_case_03_prompt_request_must_not_generate():
    plan = classify_visual_request("Give me a prompt for a fantasy landscape.")
    assert plan.action == "none"
    assert plan.renderer == "chat"


def test_case_04_analyze_uploaded_image_must_not_generate():
    plan = classify_visual_request("Analyse this uploaded image.", has_image_attachment=True)
    assert plan.action == "analyze_only"
    assert plan.renderer == "vision"


def test_case_05_turn_sketch_into_illustration():
    plan = classify_visual_request(
        "Turn this sketch into a polished illustration.",
        has_image_attachment=True,
        reference_description="a hand-drawn owl perched on a crescent moon",
    )
    assert plan.action == "reference_transform"
    assert plan.uses_reference is True
    assert "owl" in plan.enhanced_prompt.lower()


def test_case_06_tshirt_minimalist_philosophical():
    plan = classify_visual_request("Design a T-shirt with a minimalist philosophical concept.")
    assert plan.action == "diffusion"
    assert "minimalist" in plan.enhanced_prompt.lower()
    assert "cluttered background" in plan.negative_prompt.lower()


def test_case_07_flowchart_uses_mermaid():
    plan = classify_visual_request("Draw a flowchart explaining how Clanker works.")
    assert plan.action == "mermaid"
    assert plan.renderer == "mermaid"
    assert "Do NOT call generate_image" in plan.to_internal_directive()


def test_case_08_poster_exact_text_uses_svg(tmp_path: Path):
    plan = classify_visual_request("Create a poster with the exact text CLANKER V2.")
    assert plan.action == "svg_poster"
    assert plan.renderer == "svg"
    assert plan.exact_text == "CLANKER V2"
    res = render_structured_svg(plan, "Create a poster with the exact text CLANKER V2.", conversation_id=42, output_dir=tmp_path)
    assert res["success"] is True
    svg_path = Path(res["path"])
    assert svg_path.exists()
    content = svg_path.read_text(encoding="utf-8")
    assert "CLANKER V2" in content
    assert res["url"].endswith(".svg")


def test_case_09_make_previous_image_more_cinematic():
    plan = classify_visual_request(
        "Make the previous image more cinematic.",
        previous_image_prompt="a futuristic city at sunset with glowing skyscrapers",
    )
    assert plan.action == "reference_transform"
    assert "futuristic city" in plan.enhanced_prompt.lower()
    assert "cinematic" in plan.enhanced_prompt.lower()
    assert plan.steps >= 20


def test_case_10_blue_dragon_snowy_forest_portrait():
    plan = classify_visual_request("Generate an image of a blue dragon in a snowy forest, portrait orientation.")
    assert plan.action == "diffusion"
    assert plan.size == "512x768"
    assert "blue dragon" in plan.enhanced_prompt.lower()
    assert "snow" in plan.enhanced_prompt.lower()


def test_non_generation_questions_do_not_trigger():
    for q in (
        "How does Stable Diffusion work?",
        "Which image model is best?",
        "What's wrong with this picture?",
        "Write Python code to generate an image.",
        "Explain what perspective drawing is.",
    ):
        plan = classify_visual_request(q)
        assert plan.action in ("none", "analyze_only"), f"Unexpected trigger for {q!r}: {plan}"
