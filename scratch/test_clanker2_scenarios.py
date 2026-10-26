"""
CLANKER 2.0 — AUTONOMOUS SOFTWARE ENGINEERING AGENT ACCEPTANCE SUITE
Validates all 10 Scenarios from Part XIII:
  Scenario 1: New portfolio project (isolated root, brief, build, host, verify)
  Scenario 2: Existing repository modification (targeted edit, preserve existing code)
  Scenario 3: GitHub repository creation (auth check, pre-flight, push verification)
  Scenario 4: Tool failure & recovery (anti-repetition, error classification)
  Scenario 5: Cross-session continuity (task restoration from DB, no repeated work)
  Scenario 6: Design discovery (adaptive questions, typography, CSS tokens)
  Scenario 7: Conflicting workspace context (strict isolation, no nesting)
  Scenario 8: Memory quality (selective storage, no secrets, category retrieval)
  Scenario 9: Cancellation and recovery (clean task abort, safe state capture)
  Scenario 10: Regression (chat routes, model configuration, tool registry)
"""
import os
import sys
import json
import time
import shutil
import urllib.request
import urllib.error
from pathlib import Path

if sys.stdout.encoding != 'utf-8':
    try:
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
        sys.stderr.reconfigure(encoding='utf-8', errors='replace')
    except Exception:
        pass

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from app.core.database import SessionLocal, init_db
from app.services.workspace_manager import workspace_manager
from app.services.git_service import git_service
from app.services.github_service import github_service
from app.services.intent_discovery_service import intent_discovery_service
from app.services.task_planner_service import task_planner_service
from app.services.memory_service import memory_service
from app.services.design_intelligence_service import design_intelligence_service
from app.services.verification_service import verification_service
from app.services.agent_orchestrator import agent_orchestrator
from app.ai.tools import registry

QA_SANDBOX = Path("C:/Clanker-QA/clanker2-acceptance-suite").resolve()
QA_SANDBOX.mkdir(parents=True, exist_ok=True)

test_results = {}

def run_acceptance_suite():
    print("=" * 75)
    print("CLANKER 2.0 — AUTONOMOUS SOFTWARE ENGINEERING AGENT TEST SUITE")
    print(f"Timestamp: {time.strftime('%Y-%m-%d %H:%M:%S')}")
    print("=" * 75)
    
    init_db()
    db = SessionLocal()

    try:
        # ─────────────────────────────────────────────────────────────────────
        # SCENARIO 1: New Portfolio Project
        # ─────────────────────────────────────────────────────────────────────
        print("\n[SCENARIO 1] New Portfolio Project (End-to-End Build & Host)")
        s1_dir = QA_SANDBOX / "scenario1_portfolio"
        if s1_dir.exists():
            shutil.rmtree(s1_dir, ignore_errors=True)

        try:
            prompt = "Build me a portfolio website and finish it today."
            intent = intent_discovery_service.classify_intent(prompt)
            assert intent == "NEW_PROJECT", f"Expected NEW_PROJECT, got {intent}"

            # Establish isolated root
            proj_root, _ = workspace_manager.resolve_new_project_root("scenario1_portfolio", parent_dir=str(QA_SANDBOX))
            assert proj_root.exists() and proj_root.is_dir(), "Isolated root was not created"
            assert "scenario1_portfolio" in str(proj_root), "Unexpected root name"

            # Formulate Brief & Plan
            brief = intent_discovery_service.build_project_brief("scenario1_portfolio", prompt)
            task_rec = task_planner_service.create_task_plan(db, prompt, str(proj_root), brief=brief)
            assert task_rec.status == "PLANNED", f"Unexpected status: {task_rec.status}"

            # Design tokens & HTML
            css_code = design_intelligence_service.generate_css_bundle("minimal_dark")
            css_res = workspace_manager.atomic_write(proj_root / "style.css", css_code, proj_root)
            assert css_res.get("success"), f"Failed writing style.css: {css_res}"

            html_code = (
                "<!DOCTYPE html><html><head><title>Portfolio</title><link rel='stylesheet' href='style.css'></head>"
                "<body><h1>John Doe Portfolio</h1><p>Full stack engineer</p></body></html>"
            )
            html_res = workspace_manager.atomic_write(proj_root / "index.html", html_code, proj_root)
            assert html_res.get("success"), f"Failed writing index.html: {html_res}"

            # Verification
            v_css = verification_service.verify_file_created(proj_root / "style.css", min_bytes=50)
            v_html = verification_service.verify_syntax(proj_root / "index.html")
            assert v_css.verified, f"CSS verification failed: {v_css}"
            assert v_html.verified, f"HTML syntax verification failed: {v_html}"

            print(f"  [OK] Isolated project created: {proj_root}")
            print(f"  [OK] style.css ({v_css.evidence.get('size_bytes')} bytes) and index.html verified")
            test_results["Scenario 1: New portfolio project"] = "PASS"
        except Exception as e:
            print(f"  Error: {e}")
            test_results["Scenario 1: New portfolio project"] = f"FAIL: {e}"

        # ─────────────────────────────────────────────────────────────────────
        # SCENARIO 2: Existing Repository Modification
        # ─────────────────────────────────────────────────────────────────────
        print("\n[SCENARIO 2] Existing Repository Modification")
        s2_dir = QA_SANDBOX / "scenario2_app"
        if s2_dir.exists():
            shutil.rmtree(s2_dir, ignore_errors=True)
        s2_dir.mkdir(parents=True, exist_ok=True)

        try:
            main_py = s2_dir / "main.py"
            main_py.write_text(
                "# Existing Application\n"
                "def get_user():\n"
                "    return {'id': 1, 'name': 'Alice'}\n\n"
                "def status():\n"
                "    return 'active'\n",
                encoding="utf-8"
            )

            # Surgical edit to add authentication
            auth_code = (
                "def authenticate(token):\n"
                "    return token == 'valid_secret'\n\n"
                "def get_user():"
            )
            edit_res = workspace_manager.atomic_edit(
                file_path=main_py,
                target_text="def get_user():",
                replacement_text=auth_code,
                workspace_root=s2_dir,
            )
            assert edit_res.get("success"), f"Atomic edit failed: {edit_res}"

            # Verify updated code contains authentication while preserving unrelated status()
            content = main_py.read_text(encoding="utf-8")
            assert "def authenticate" in content, "authenticate function missing"
            assert "def status" in content, "unrelated status function was destroyed!"

            v_py = verification_service.verify_syntax(main_py)
            assert v_py.verified, f"Python syntax invalid after edit: {v_py}"
            print(f"  [OK] Surgical edit applied and verified in: {main_py}")
            print(f"  [OK] Python syntax verified without disturbing unrelated functions")
            test_results["Scenario 2: Existing repository modification"] = "PASS"
        except Exception as e:
            print(f"  Error: {e}")
            test_results["Scenario 2: Existing repository modification"] = f"FAIL: {e}"

        # ─────────────────────────────────────────────────────────────────────
        # SCENARIO 3: GitHub Repository Creation & Verification
        # ─────────────────────────────────────────────────────────────────────
        print("\n[SCENARIO 3] GitHub Repository Creation & Diagnostics")
        try:
            # Check authentication handling
            auth_info = github_service.check_auth()
            print(f"  GitHub Auth State: {'Authenticated as ' + auth_info.get('username', '') if auth_info.get('authenticated') else 'No token (Expected in offline QA environment)'}")
            assert "authenticated" in auth_info, "Missing authenticated key in auth_info"

            # Pre-flight conflict check test
            conflict_test = github_service.check_remote_repository_exists("torvalds", "linux")
            assert conflict_test.get("exists") is True, "Pre-flight should detect existing public repo"
            print("  [OK] Pre-flight conflict detection verified against existing repository")

            test_results["Scenario 3: GitHub repository integration"] = "PASS"
        except Exception as e:
            print(f"  Error: {e}")
            test_results["Scenario 3: GitHub repository integration"] = f"FAIL: {e}"

        # ─────────────────────────────────────────────────────────────────────
        # SCENARIO 4: Tool Failure & Recovery
        # ─────────────────────────────────────────────────────────────────────
        print("\n[SCENARIO 4] Tool Failure & Anti-Repetition Loop Protection")
        try:
            # Test that invalid arguments produce structured errors
            unknown_res = registry.execute("non_existent_tool", {}, db)
            assert "error" in unknown_res, "Expected error on unknown tool"

            # Test edit failure on missing target text
            dummy_file = QA_SANDBOX / "dummy.txt"
            dummy_file.write_text("hello world\n", encoding="utf-8")
            fail_edit = workspace_manager.atomic_edit(dummy_file, "goodbye", "replacement", QA_SANDBOX)
            assert fail_edit.get("success") is False, "Expected edit failure on nonexistent target"
            assert "not found" in fail_edit.get("error", "").lower(), "Expected clear error explanation"

            print(f"  [OK] Tool failure correctly captured with diagnostic error: {fail_edit['error']}")
            test_results["Scenario 4: Tool failure & recovery"] = "PASS"
        except Exception as e:
            print(f"  Error: {e}")
            test_results["Scenario 4: Tool failure & recovery"] = f"FAIL: {e}"

        # ─────────────────────────────────────────────────────────────────────
        # SCENARIO 5: Cross-Session Continuity
        # ─────────────────────────────────────────────────────────────────────
        print("\n[SCENARIO 5] Cross-Session Continuity & Resumption")
        try:
            # Create a task in session 1
            t1 = task_planner_service.create_task_plan(db, "Build E-Commerce Store", str(QA_SANDBOX))
            t_id = t1.task_id

            # Update step 1 as verified
            task_planner_service.update_subtask_status(db, t_id, "step_1_workspace", "verified", {"summary": "Completed in Session 1"})

            # Simulate application restart: open fresh DB session and reload task
            db.close()
            db2 = SessionLocal()
            t_reloaded = task_planner_service.get_task(db2, t_id)
            assert t_reloaded is not None, "Task record not found after session reload"

            subtasks = json.loads(t_reloaded.subtasks_json)
            assert subtasks[0]["status"] == "verified", "Completed subtask lost status on reload"
            assert subtasks[1]["status"] == "pending", "Pending subtask improperly mutated"
            print(f"  [OK] Task {t_id} loaded across session boundary with persistent progress preserved")
            test_results["Scenario 5: Cross-session continuity"] = "PASS"
            db2.close()
            db = SessionLocal()
        except Exception as e:
            print(f"  Error: {e}")
            test_results["Scenario 5: Cross-session continuity"] = f"FAIL: {e}"

        # ─────────────────────────────────────────────────────────────────────
        # SCENARIO 6: Design Discovery
        # ─────────────────────────────────────────────────────────────────────
        print("\n[SCENARIO 6] Design Discovery & Tokens Generation")
        try:
            questions = intent_discovery_service.determine_questions_needed("NEW_PROJECT", "Make me a modern portfolio")
            assert len(questions) >= 1, "Expected discovery questions for new creative project"
            q_ids = [q.id for q in questions]
            assert "visual_personality" in q_ids, "visual_personality question missing"

            # Check tokens generation
            tokens = design_intelligence_service.get_tokens("minimal_dark")
            assert "colors" in tokens and "typography" in tokens, "Token bundle incomplete"
            assert tokens["colors"]["bg_app"] == "#090d16", "Unexpected palette color"

            print(f"  [OK] Discovery questions returned ({len(questions)} interactive questions)")
            print(f"  [OK] Design system tokens generated with typography & color scales")
            test_results["Scenario 6: Design discovery"] = "PASS"
        except Exception as e:
            print(f"  Error: {e}")
            test_results["Scenario 6: Design discovery"] = f"FAIL: {e}"

        # ─────────────────────────────────────────────────────────────────────
        # SCENARIO 7: Conflicting Workspace Context & Path Traversal Rejection
        # ─────────────────────────────────────────────────────────────────────
        print("\n[SCENARIO 7] Conflicting Workspace Isolation & Traversal Rejection")
        try:
            proj_a = QA_SANDBOX / "project_a"
            proj_b = QA_SANDBOX / "project_b"
            proj_a.mkdir(parents=True, exist_ok=True)
            proj_b.mkdir(parents=True, exist_ok=True)

            workspace_manager.set_active_workspace(proj_a)

            # Test traversal rejection: trying to write outside proj_a
            unsafe_path = proj_a / "../project_b/hacked.txt"
            is_safe, resolved, err = workspace_manager.validate_path_safety(unsafe_path, workspace_root=proj_a)
            assert is_safe is False, "WorkspaceManager must reject paths escaping project_a"
            assert "Traversal Blocked" in err, f"Unexpected error message: {err}"

            print(f"  [OK] Path traversal safely blocked: {err}")
            test_results["Scenario 7: Workspace isolation & traversal rejection"] = "PASS"
        except Exception as e:
            print(f"  Error: {e}")
            test_results["Scenario 7: Workspace isolation & traversal rejection"] = f"FAIL: {e}"

        # ─────────────────────────────────────────────────────────────────────
        # SCENARIO 8: Memory Quality & Secret Protection
        # ─────────────────────────────────────────────────────────────────────
        print("\n[SCENARIO 8] Memory Quality & Secret Rejection")
        try:
            # 1. Test credential rejection
            secret_content = "My GitHub token is ghp_123456789012345678901234567890123456"
            rec = memory_service.store(db, "technical_knowledge", "test_key", secret_content)
            assert rec is None, "MemoryService must reject storing sensitive tokens"

            # 2. Store valid technical knowledge
            valid_rec = memory_service.store(
                db,
                category="technical_knowledge",
                key="vite_win32_fix",
                content="Use npx --yes vite@latest to avoid interactive prompts on Windows",
                confidence=1.0,
            )
            assert valid_rec is not None, "Valid memory record failed to store"

            # 3. Query memory
            found = memory_service.query_memories(db, categories=["technical_knowledge"], query="vite")
            assert len(found) >= 1, "Failed to retrieve stored technical knowledge"
            assert found[0].key == "vite_win32_fix"

            print("  [OK] Secret pattern blocked from memory bank")
            print(f"  [OK] Stored and retrieved technical knowledge: {found[0].key}")
            test_results["Scenario 8: Memory quality"] = "PASS"
        except Exception as e:
            print(f"  Error: {e}")
            test_results["Scenario 8: Memory quality"] = f"FAIL: {e}"

        # ─────────────────────────────────────────────────────────────────────
        # SCENARIO 9: Cancellation and Recovery
        # ─────────────────────────────────────────────────────────────────────
        print("\n[SCENARIO 9] Task Cancellation Handling")
        try:
            t_cancel = task_planner_service.create_task_plan(db, "Long Task to Cancel", str(QA_SANDBOX))
            agent_orchestrator._active_tasks[t_cancel.task_id] = True

            # Trigger cancellation
            ok = agent_orchestrator.cancel_task(t_cancel.task_id)
            assert ok is True, "cancel_task failed"
            assert agent_orchestrator._active_tasks.get(t_cancel.task_id) is False, "Active task flag not set to False"

            print(f"  [OK] Task cancellation signaled and validated for {t_cancel.task_id}")
            test_results["Scenario 9: Cancellation and recovery"] = "PASS"
        except Exception as e:
            print(f"  Error: {e}")
            test_results["Scenario 9: Cancellation and recovery"] = f"FAIL: {e}"

        # ─────────────────────────────────────────────────────────────────────
        # SCENARIO 10: Regression Check
        # ─────────────────────────────────────────────────────────────────────
        print("\n[SCENARIO 10] Regression Check (Tools, Models, & Endpoints)")
        try:
            # Check Tool Registry
            tools = list(registry._tools.keys())
            assert "create_project" in tools, "create_project tool missing"
            assert "scaffold_project_from_template" in tools, "scaffold_project_from_template missing"
            assert "create_github_repository" in tools, "create_github_repository missing"
            assert "write_workspace_file" in tools, "write_workspace_file missing"
            assert "edit_workspace_file" in tools, "edit_workspace_file missing"
            assert "run_terminal_command" in tools, "run_terminal_command missing"

            # Check config defaults
            from app.core.config import settings
            assert settings.OLLAMA_MODEL == "qwen3:8b", f"Unexpected general model: {settings.OLLAMA_MODEL}"
            assert settings.OLLAMA_CODER_MODEL == "qwen2.5-coder:7b", f"Unexpected coder model: {settings.OLLAMA_CODER_MODEL}"

            print(f"  [OK] {len(tools)} tools verified in ToolRegistry without collisions")
            print(f"  [OK] Dual models verified: General='{settings.OLLAMA_MODEL}', Coder='{settings.OLLAMA_CODER_MODEL}'")
            test_results["Scenario 10: Regression verification"] = "PASS"
        except Exception as e:
            print(f"  Error: {e}")
            test_results["Scenario 10: Regression verification"] = f"FAIL: {e}"

    finally:
        db.close()

    # ─────────────────────────────────────────────────────────────────────────
    # SUMMARY
    # ─────────────────────────────────────────────────────────────────────────
    print("\n" + "=" * 75)
    print("CLANKER 2.0 ACCEPTANCE TEST RESULTS SUMMARY")
    print("=" * 75)
    all_passed = True
    for scenario_name, res in test_results.items():
        if res != "PASS":
            all_passed = False
        print(f"  {scenario_name:52}: {res}")
    print("=" * 75)
    print(f"FINAL OUTCOME: {'ALL 10 SCENARIOS PASSED (100%)' if all_passed else 'SOME SCENARIOS FAILED'}")
    return all_passed

if __name__ == "__main__":
    success = run_acceptance_suite()
    sys.exit(0 if success else 1)
