"""Tests for Clanker V2 Obsidian Brain Intelligence Layer (12 isolated workflows)."""
from __future__ import annotations

import os
import time
from pathlib import Path
from unittest.mock import patch

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.runtime.brain_intelligence as bi
from app.core.database import Base
from app.models import memory as _mem_model  # noqa: F401
from app.services.obsidian_vault_service import ObsidianVaultService


@pytest.fixture()
def isolated_brain(tmp_path: Path):
    vault_dir = tmp_path / "vault"
    for folder in (
        "00 - Core",
        "01 - Personality",
        "03 - Memory",
        "04 - Projects",
        "05 - Knowledge",
        "06 - Sessions",
        "07 - Decisions",
        "08 - Tasks & Bugs",
    ):
        (vault_dir / folder).mkdir(parents=True)
    (vault_dir / "00 - Core" / "Clanker Rules.md").write_text("# Core Rules\nNever delete user data.\n", encoding="utf-8")

    db_path = tmp_path / "brain_test.db"
    engine = create_engine(f"sqlite:///{db_path}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine)
    db = Session()

    vault_svc = ObsidianVaultService(vault_path=vault_dir)
    vault_svc.refresh_index(force=True)
    with patch.object(bi, "obsidian_vault_service", vault_svc):
        yield vault_dir, vault_svc, db, Session

    db.close()
    engine.dispose()


def test_workflows_1_to_12_full_brain_lifecycle(isolated_brain):
    vault_dir, vault_svc, db, Session = isolated_brain

    # 1. Save a user preference
    r1 = bi.save_structured_memory(
        db,
        title="Code Style Preference",
        content="User prefers concise Python code with type hints and pytest.",
        category="user_preference",
        tags=["python", "style"],
        source="user_explicit",
    )
    assert r1["saved"] is True
    assert r1["vault_note"].startswith("03 - Memory/")

    # 2. Recall it in a separate context/query
    ctx_pref = bi.build_brain_context(db, "Please match my usual style for Python")
    assert "concise Python code" in ctx_pref

    # 3. Save a project decision
    r3 = bi.save_structured_memory(
        db,
        title="Clanker Primary Model Decision",
        content="We decided to use qwen3:8b with SQLite for local Clanker runtime.",
        category="decision",
        project="Clanker",
        links=["Clanker Checkpoint"],
    )
    assert r3["saved"] is True
    assert r3["vault_note"].startswith("07 - Decisions/")

    # 4. Retrieve it using different wording
    ctx_dec = bi.build_brain_context(db, "What model did we decide to use?")
    assert "qwen3:8b" in ctx_dec

    # 5 & 7. Save completed task and update project checkpoint (preserving history)
    cp1 = bi.update_project_checkpoint(
        project="Clanker",
        summary="Completed ComfyUI SD 1.5 integration.",
        completed=["Installed ComfyUI on E:\\ComfyUI"],
        remaining=["Tune default SD 1.5 steps"],
        decisions=["Use SD 1.5 FP16 on 8 GB VRAM"],
    )
    assert cp1["success"] is True
    cp2 = bi.update_project_checkpoint(
        project="Clanker",
        summary="Added Image & Brain intelligence layers.",
        completed=["Implemented image_intelligence.py"],
        remaining=["Add offline vendor bundles"],
    )
    assert cp2["success"] is True
    cp_text = (vault_dir / cp2["relative_path"]).read_text(encoding="utf-8")
    assert "Installed ComfyUI" in cp_text and "Implemented image_intelligence.py" in cp_text
    ctx_cont = bi.build_brain_context(db, "Continue working on Clanker")
    assert "Clanker Checkpoint" in ctx_cont

    # 6. Identify a conflict with a previous decision
    r_conf = bi.save_structured_memory(
        db,
        title="Clanker Primary Model Decision Switch",
        content="Switch primary model to llama3 for Clanker runtime.",
        category="decision",
        project="Clanker",
    )
    assert any(c["topic"] == "primary_model" for c in r_conf["conflicts"])

    # 8 & 9. External edit via Obsidian / Antigravity picked up incrementally via mtime
    note_path = vault_dir / r1["vault_note"]
    old_mtime = note_path.stat().st_mtime
    note_path.write_text(note_path.read_text(encoding="utf-8") + "\nExternal Obsidian edit: prefers Ruff linter.\n", encoding="utf-8")
    os.utime(note_path, (old_mtime + 2, old_mtime + 2))
    vault_svc.refresh_index()
    assert "Ruff linter" in vault_svc.get_note("Code Style Preference").content

    # Antigravity external new note
    ag_note = vault_dir / "05 - Knowledge" / "Antigravity Note.md"
    ag_note.write_text("# Antigravity Note\nExternal Antigravity insight about Blackwell sm_120.\n", encoding="utf-8")
    time.sleep(0.02)
    vault_svc.refresh_index()
    assert vault_svc.get_note("Antigravity Note") is not None

    # 10. Restart simulation (brand-new service instance reads persisted vault & DB)
    fresh_vault = ObsidianVaultService(vault_path=vault_dir)
    fresh_vault.refresh_index(force=True)
    assert fresh_vault.get_note("Code Style Preference") is not None
    assert fresh_vault.get_note("Clanker Checkpoint") is not None
    db2 = Session()
    with patch.object(bi, "obsidian_vault_service", fresh_vault):
        assert "concise Python code" in bi.build_brain_context(db2, "my usual style")
    db2.close()

    # 11. Delete a memory and verify it is no longer retrieved
    del_res = vault_svc.delete_note("Code Style Preference")
    assert del_res["deleted"] is True
    assert del_res["backup"] is not None
    assert vault_svc.get_note("Code Style Preference") is None

    # 12. Simple greetings/unrelated questions do NOT inject unrelated Brain notes
    assert bi.should_recall_brain("hi") is False
    assert bi.should_recall_brain("2 + 2") is False
    assert bi.should_recall_brain("Explain Fourier transforms") is False
    assert bi.build_brain_context(db, "hi") == ""

    # Maintenance audit reports real stats (read-only)
    maint = bi.run_brain_maintenance()
    assert maint["available"] is True
    assert maint["total_notes"] >= 4
    assert "folders" in maint
