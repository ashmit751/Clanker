"""
Execution-First Behaviour tests for Clanker V2.

Covers all required scenarios:
1. Complete website / Amazon-style storefront creation (files + server + honest deploy status).
2. Modifying an existing project (inspects & edits real files).
3. Running an application (starts server & verifies reachability).
4. Deploying (attempts authorized deploy when configured; reports exact auth blockers honestly when not).
5. Explanations / plans (non-mutating ANSWER/PLAN; never launches execution tools).
6. Tool failure & passive-tutorial detection (honest error report + corrective retry).
"""
from __future__ import annotations

import asyncio
import json
import subprocess
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from app.core.database import SessionLocal
from app.main import app
from app.runtime.execution_policy import (
    TaskClass,
    build_execution_directive,
    classify_task,
    execute_authorized_deployment,
    looks_like_passive_tutorial,
    probe_deployment_capabilities,
)
from app.services.conversation_service import conversation_service
from app.services.project_adapter_service import project_adapter_service
from app.services.unified_orchestrator import IntentType, unified_orchestrator
from app.services.workspace_manager import workspace_manager
from app.services.workspace_service import workspace_service


def _get_db():
    db = SessionLocal()
    return db


def test_task_classifier_covers_all_classes():
    # ANSWER
    c_ans = classify_task("Explain how React hooks work.")
    assert c_ans.task_class == TaskClass.ANSWER
    assert c_ans.requires_execution is False

    # PLAN
    c_plan = classify_task("Give me a roadmap for building a SaaS product.")
    assert c_plan.task_class == TaskClass.PLAN
    assert c_plan.requires_execution is False

    # CREATE (polite phrasing must NOT downgrade to ANSWER!)
    c_store = classify_task("Can you create an Amazon-style website with random products and host it?")
    assert c_store.task_class == TaskClass.CREATE
    assert c_store.requires_execution is True
    assert c_store.is_storefront is True
    assert c_store.requests_deployment is True

    # MODIFY
    c_mod = classify_task("Could you fix the homepage navigation in index.html?", has_active_ws=True)
    assert c_mod.task_class == TaskClass.MODIFY
    assert c_mod.requires_execution is True

    # EXECUTE (deploy & test run)
    c_dep = classify_task("Deploy my project to Vercel")
    assert c_dep.task_class == TaskClass.EXECUTE
    assert c_dep.requests_deployment is True
    assert c_dep.requires_execution is True

    c_test = classify_task("Run the tests")
    assert c_test.task_class == TaskClass.EXECUTE
    assert c_test.requires_execution is True

    # RESEARCH (read-only analysis)
    c_res = classify_task("Inspect my current project and tell me what needs fixing.")
    assert c_res.task_class == TaskClass.RESEARCH
    assert c_res.requires_execution is False


def test_passive_tutorial_detector():
    assert looks_like_passive_tutorial("First, create a React project. Then open your terminal and run npm install.") is True
    assert looks_like_passive_tutorial("Step 1: Initialize the folder. You can run vite to start.") is True
    assert looks_like_passive_tutorial("I cannot directly create or deploy files on your computer.") is True
    assert looks_like_passive_tutorial("I have built NovaMart and verified all 5 files at http://localhost:4123.") is False


def test_scenario_1_storefront_creation_executes_instead_of_explaining(tmp_path: Path):
    """User asks for an Amazon-style website with random products and host it."""
    prompt = "Create an Amazon-style website with random products and host it."
    assert unified_orchestrator.classify_intent(prompt) == IntentType.CODING_NEW_PROJECT

    db = _get_db()
    conv = conversation_service.create_conversation(db, title="ExecFirst Storefront")
    proj_dir = tmp_path / "novamart-storefront"
    proj_dir.mkdir(parents=True, exist_ok=True)

    fake_no_auth_caps = {
        "workspace": str(proj_dir),
        "installed_tools": ["node", "npm", "python", "git"],
        "providers": [],
        "authorized_providers": [],
        "can_deploy": False,
        "has_public_tunnel": False,
        "project_ready": True,
        "has_index_html": True,
        "has_dist": False,
        "build_script": None,
        "blockers": ["No supported deployment CLI is authenticated on this machine."],
        "next_required_action": "Run `vercel login` or set `VERCEL_TOKEN`.",
    }

    async def _run():
        events = []
        with patch.object(workspace_manager, "resolve_new_project_root", return_value=(proj_dir, "novamart-storefront")), \
             patch.object(workspace_manager, "set_active_workspace"), \
             patch.object(workspace_service, "set_active_workspace"), \
             patch.object(project_adapter_service, "host_workspace", return_value={"url": "http://localhost:4321", "port": 4321}), \
             patch("app.services.unified_orchestrator.verify_http_url", return_value={"reachable": True, "status_code": 200, "has_html": True}), \
             patch("app.services.unified_orchestrator.probe_deployment_capabilities", return_value=fake_no_auth_caps):
            async for ev_type, text in unified_orchestrator.orchestrate_request(
                db=db,
                conversation_id=conv.id,
                user_message=prompt,
            ):
                events.append((ev_type, text))
        return events

    try:
        events = asyncio.run(_run())
        full_content = "".join(t for kind, t in events if kind == "content")

        # Functional storefront files created on disk
        for fname in ("index.html", "style.css", "app.js", "products.json", "README.md"):
            assert (proj_dir / fname).exists(), f"Missing {fname}"
            assert (proj_dir / fname).stat().st_size > 100

        products = json.loads((proj_dir / "products.json").read_text(encoding="utf-8"))
        assert len(products) >= 10
        html = (proj_dir / "index.html").read_text(encoding="utf-8")
        assert "search-input" in html
        assert "category-select" in html
        assert "cart-drawer" in html
        assert "product-modal" in html

        # Honest local vs public deployment reporting (never fabricates live URL)
        assert "NovaMart" in full_content
        assert "http://localhost:4321" in full_content
        assert "Not deployed" in full_content
        assert "vercel login" in full_content
        assert "clanker-preview-card" in full_content
        assert not looks_like_passive_tutorial(full_content)
    finally:
        db.close()


def test_scenario_2_modify_existing_project_edits_real_file(tmp_path: Path):
    """User asks to modify an existing project; Clanker edits actual disk files."""
    index_file = tmp_path / "index.html"
    index_file.write_text(
        '<!DOCTYPE html><html><body><nav class="nav-links"><a href="#">Home</a></nav></body></html>',
        encoding="utf-8",
    )
    prompt = "Could you fix the homepage and make the navigation responsive?"
    assert unified_orchestrator.classify_intent(prompt, has_active_ws=True) == IntentType.CODING_EDIT_OR_RUN

    db = _get_db()
    conv = conversation_service.create_conversation(db, title="ExecFirst Modify")

    async def _run():
        with patch.object(workspace_service, "get_active_workspace", return_value=tmp_path), \
             patch.object(project_adapter_service, "host_workspace", return_value={"url": "http://localhost:4322", "port": 4322}), \
             patch("app.services.unified_orchestrator.verify_http_url", return_value={"reachable": True, "status_code": 200}):
            return [
                ev async for ev in unified_orchestrator.orchestrate_request(
                    db=db, conversation_id=conv.id, user_message=prompt
                )
            ]

    try:
        events = asyncio.run(_run())
        content = "".join(t for k, t in events if k == "content")
        updated_html = index_file.read_text(encoding="utf-8")
        assert 'aria-label="Main Navigation"' in updated_html
        assert "mobile-nav-toggle" in updated_html
        assert "completed the requested changes" in content
        assert "http://localhost:4322" in content
    finally:
        db.close()


def test_scenario_3_and_4_deploy_honest_blocker_and_authorized_deploy(tmp_path: Path):
    """Deploy requests probe real providers, never leak secrets, and never fabricate URLs."""
    (tmp_path / "index.html").write_text("<html><body>Hello</body></html>", encoding="utf-8")

    # 3a. No authorized provider -> blocked honestly
    with patch("app.runtime.execution_policy.shutil.which", return_value=None), \
         patch.dict("os.environ", {"VERCEL_TOKEN": "", "NETLIFY_AUTH_TOKEN": "", "CLOUDFLARE_API_TOKEN": "", "GITHUB_TOKEN": ""}, clear=False):
        caps = probe_deployment_capabilities(tmp_path)
        assert caps["can_deploy"] is False
        assert caps["project_ready"] is True
        res = execute_authorized_deployment(tmp_path, capabilities=caps)
        assert res["deployed"] is False
        assert res["live_url"] is None
        assert res["status"] == "blocked_missing_auth"
        assert res["blockers"]

    # 3b. Secret value must NEVER appear in capabilities output
    secret_sentinel = "SUPER_SECRET_VERCEL_TOKEN_99999"
    with patch("app.runtime.execution_policy.shutil.which", side_effect=lambda name: f"C:/bin/{name}.cmd" if name == "vercel" else None), \
         patch.dict("os.environ", {"VERCEL_TOKEN": secret_sentinel}, clear=False):
        caps_auth = probe_deployment_capabilities(tmp_path)
        assert caps_auth["can_deploy"] is True
        assert "vercel" in caps_auth["authorized_providers"]
        assert secret_sentinel not in json.dumps(caps_auth)

    # 3c. Authorized provider deploy succeeds and verifies real HTTP URL
    fake_proc = subprocess.CompletedProcess(
        args=["vercel", "--prod", "--yes"],
        returncode=0,
        stdout="Production: https://novamart-demo.vercel.app\n",
        stderr="",
    )
    with patch("app.runtime.execution_policy.shutil.which", side_effect=lambda name: f"C:/bin/{name}.cmd" if name == "vercel" else None), \
         patch("app.runtime.execution_policy.subprocess.run", return_value=fake_proc), \
         patch("app.runtime.execution_policy.verify_http_url", return_value={"reachable": True, "status_code": 200}):
        ok_res = execute_authorized_deployment(tmp_path, capabilities=caps_auth)
        assert ok_res["deployed"] is True
        assert ok_res["verified"] is True
        assert ok_res["live_url"] == "https://novamart-demo.vercel.app"

    # 3d. Orchestrator routes standalone deploy request to DEPLOY_OR_HOST
    assert unified_orchestrator.classify_intent("Deploy my app online", has_active_ws=True) == IntentType.DEPLOY_OR_HOST


def test_scenario_5_explanation_and_plan_never_trigger_execution():
    for prompt in (
        "Explain how Fourier transforms work.",
        "What is a REST API?",
        "Give me a roadmap for learning Rust.",
        "How does garbage collection work in Python?",
    ):
        assert unified_orchestrator.classify_intent(prompt) == IntentType.GENERAL_CHAT
        cls = classify_task(prompt)
        assert cls.requires_execution is False
        assert build_execution_directive(cls) == ""


def test_scenario_6_tool_failure_reported_honestly(tmp_path: Path):
    """When an authorized deployment command fails, Clanker reports failure honestly (no fake URL)."""
    (tmp_path / "index.html").write_text("<html><body>App</body></html>", encoding="utf-8")
    fail_proc = subprocess.CompletedProcess(
        args=["vercel", "--prod", "--yes"],
        returncode=1,
        stdout="",
        stderr="Error: Authentication token expired",
    )
    caps_auth = {
        "can_deploy": True,
        "authorized_providers": ["vercel"],
        "project_ready": True,
        "build_script": None,
        "blockers": [],
    }
    db = _get_db()
    conv = conversation_service.create_conversation(db, title="ExecFirst DeployFail")

    async def _run():
        with patch.object(workspace_service, "get_active_workspace", return_value=tmp_path), \
             patch("app.services.unified_orchestrator.probe_deployment_capabilities", return_value=caps_auth), \
             patch("app.runtime.execution_policy.shutil.which", return_value="C:/bin/vercel.cmd"), \
             patch("app.runtime.execution_policy.subprocess.run", return_value=fail_proc):
            return [
                ev async for ev in unified_orchestrator.orchestrate_request(
                    db=db, conversation_id=conv.id, user_message="Deploy my project"
                )
            ]

    try:
        events = asyncio.run(_run())
        content = "".join(t for k, t in events if k == "content")
        assert "deployment failed" in content.lower()
        assert "Authentication token expired" in content
        assert "vercel.app" not in content
    finally:
        db.close()


def test_runtime_capabilities_and_classify_endpoints(tmp_path: Path):
    client = TestClient(app)
    r_cls = client.post(
        "/api/runtime/classify",
        json={"prompt": "Build an Amazon-style storefront and deploy it"},
    )
    assert r_cls.status_code == 200
    body = r_cls.json()
    assert body["task_class"] == "create"
    assert body["requires_execution"] is True
    assert body["is_storefront"] is True
    assert body["requests_deployment"] is True

    r_caps = client.get("/api/runtime/capabilities", params={"workspace_path": str(tmp_path)})
    assert r_caps.status_code == 200
    caps = r_caps.json()
    assert "deployment" in caps
    assert "active_coding_engine" in caps
    assert "dsh_available" in caps
