"""
Comprehensive tests for Clanker Chat Message Controls:
1. Edit Message (edit + regenerate, cancel preserves original, multiline/code, order stability)
2. Retry Response (any assistant message, version paging, no duplicate rows, preserves prior on failure)
3. Branch Conversation (from user or assistant msg, independent history, parent unchanged, navigation, restart persistence)
4. Cross-conversation isolation & backward compatibility with existing conversations.
"""
from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from app.core.database import Base, get_db
from app.main import app
from app.models.conversation import Conversation, Message
from app.runtime.base import RuntimeEvent
from app.services.conversation_service import conversation_service


@pytest.fixture()
def isolated_db(tmp_path: Path):
    """Provide an isolated SQLite DB per test so live `data/clanker.db` is never touched."""
    db_file = tmp_path / "test_chat_controls.db"
    test_engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})

    @event.listens_for(test_engine, "connect")
    def _pragma(dbapi_conn, _rec):
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

    Base.metadata.create_all(bind=test_engine)
    TestSession = sessionmaker(autocommit=False, autoflush=False, expire_on_commit=False, bind=test_engine)

    def _override_get_db():
        db = TestSession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_get_db
    try:
        with patch("app.core.database.SessionLocal", TestSession):
            yield TestSession, db_file
    finally:
        app.dependency_overrides.clear()
        test_engine.dispose()


def _seed_conversation(SessionCls, title="Main Chat", turns=None):
    db = SessionCls()
    conv = conversation_service.create_conversation(db, title=title)
    msgs = []
    for role, content in (turns or [
        ("user", "Hello Clanker"),
        ("assistant", "Hello! How can I help?"),
        ("user", "Write a Python greeting"),
        ("assistant", "```python\nprint('hi')\n```"),
    ]):
        msgs.append(conversation_service.add_message(db, conv.id, role, content))
    db.close()
    return conv, msgs


def _parse_sse(text: str) -> list[dict]:
    events = []
    for line in text.splitlines():
        if line.startswith("data: "):
            raw = line[6:].strip()
            if raw == "[DONE]":
                continue
            try:
                import json
                events.append(json.loads(raw))
            except Exception:
                pass
    return events


def _fake_dsh_stream(reply_text: str, should_error: bool = False):
    async def _gen(*args, **kwargs):
        if should_error:
            yield RuntimeEvent(type="error", text="Model unavailable")
            yield RuntimeEvent(type="done", text="error")
            return
        yield RuntimeEvent(type="stage", text="Generating...")
        for chunk in (reply_text[: len(reply_text) // 2], reply_text[len(reply_text) // 2 :]):
            if chunk:
                yield RuntimeEvent(type="content", text=chunk)
        yield RuntimeEvent(type="done", text="completed")
    return _gen


def test_1_and_11_edit_message_regenerates_streams_and_preserves_order(isolated_db):
    TestSession, _ = isolated_db
    conv, msgs = _seed_conversation(TestSession)
    other_conv, other_msgs = _seed_conversation(TestSession, title="Unrelated Chat")
    target_user_id = msgs[2].id
    edited_prompt = "Write a multiline greeting:\n```python\ndef hi():\n    return 'hey'\n```"

    client = TestClient(app)
    with patch("app.core.config.settings.V2_RUNTIME_ENABLED", True), \
         patch("app.runtime.dsh_adapter.dsh_runtime_adapter.is_available", return_value=True), \
         patch("app.runtime.dsh_adapter.dsh_runtime_adapter.run_stream", side_effect=_fake_dsh_stream("New edited reply!")):
        resp = client.post(
            f"/api/chat/conversations/{conv.id}/edit-and-send",
            json={"message_id": target_user_id, "message": edited_prompt},
        )
    assert resp.status_code == 200
    events = _parse_sse(resp.text)
    assert "".join(e.get("text", "") for e in events if e.get("type") == "content") == "New edited reply!"
    assert any(e.get("type") == "message_meta" for e in events)

    # Verify DB state: preceding preserved, stale post-edit answer gone, new answer present, order intact
    fetched = client.get(f"/api/chat/conversations/{conv.id}").json()
    fm = fetched["messages"]
    assert len(fm) == 4
    assert fm[0]["content"] == "Hello Clanker"
    assert fm[1]["content"] == "Hello! How can I help?"
    assert fm[2]["id"] == target_user_id
    assert fm[2]["content"] == edited_prompt
    assert fm[3]["role"] == "assistant"
    assert fm[3]["content"] == "New edited reply!"
    assert "print('hi')" not in str(fm)

    # Verify unrelated conversation completely untouched (Test 10)
    other_fetched = client.get(f"/api/chat/conversations/{other_conv.id}").json()
    assert len(other_fetched["messages"]) == len(other_msgs)
    assert other_fetched["messages"][2]["content"] == "Write a Python greeting"


def test_2_edit_validation_and_empty_rejected_without_mutation(isolated_db):
    TestSession, _ = isolated_db
    conv, msgs = _seed_conversation(TestSession)
    client = TestClient(app)

    r_empty = client.post(
        f"/api/chat/conversations/{conv.id}/edit-and-send",
        json={"message_id": msgs[0].id, "message": "   "},
    )
    assert r_empty.status_code == 400

    r_asst = client.post(
        f"/api/chat/conversations/{conv.id}/edit-and-send",
        json={"message_id": msgs[1].id, "message": "Trying to edit assistant"},
    )
    assert r_asst.status_code == 400

    after = client.get(f"/api/chat/conversations/{conv.id}").json()["messages"]
    assert len(after) == 4
    assert after[0]["content"] == "Hello Clanker"


def test_3_and_4_retry_versions_no_duplicates_and_failure_preserves_prior(isolated_db):
    TestSession, _ = isolated_db
    conv, msgs = _seed_conversation(TestSession)
    target_asst_id = msgs[3].id
    client = TestClient(app)

    # Retry succeeds -> appends version 2 on SAME message row (no duplicate row!)
    with patch("app.core.config.settings.V2_RUNTIME_ENABLED", True), \
         patch("app.runtime.dsh_adapter.dsh_runtime_adapter.is_available", return_value=True), \
         patch("app.runtime.dsh_adapter.dsh_runtime_adapter.run_stream", side_effect=_fake_dsh_stream("Regenerated v2 answer")):
        resp = client.post(
            f"/api/chat/conversations/{conv.id}/regenerate",
            json={"message_id": target_asst_id},
        )
    assert resp.status_code == 200
    events = _parse_sse(resp.text)
    assert "".join(e.get("text", "") for e in events if e.get("type") == "content") == "Regenerated v2 answer"

    after_v2 = client.get(f"/api/chat/conversations/{conv.id}").json()["messages"]
    assert len(after_v2) == 4  # zero duplicate rows!
    assert after_v2[3]["id"] == target_asst_id
    assert after_v2[3]["content"] == "Regenerated v2 answer"
    assert after_v2[3]["version_count"] == 2
    assert after_v2[3]["active_version"] == 1
    assert after_v2[3]["versions"][0] == "```python\nprint('hi')\n```"

    # Switch back to version 0 and verify persistence
    sw = client.post(
        f"/api/chat/conversations/{conv.id}/messages/{target_asst_id}/version",
        json={"version_index": 0},
    )
    assert sw.status_code == 200
    assert sw.json()["content"] == "```python\nprint('hi')\n```"
    assert sw.json()["active_version"] == 0

    # Retry FAILS -> previous response MUST be preserved!
    with patch("app.core.config.settings.V2_RUNTIME_ENABLED", True), \
         patch("app.runtime.dsh_adapter.dsh_runtime_adapter.is_available", return_value=True), \
         patch("app.runtime.dsh_adapter.dsh_runtime_adapter.run_stream", side_effect=_fake_dsh_stream("", should_error=True)):
        r_fail = client.post(
            f"/api/chat/conversations/{conv.id}/regenerate",
            json={"message_id": target_asst_id},
        )
    assert r_fail.status_code == 200
    fail_evs = _parse_sse(r_fail.text)
    assert any(e.get("type") == "error" for e in fail_evs)

    after_fail = client.get(f"/api/chat/conversations/{conv.id}").json()["messages"]
    assert len(after_fail) == 4
    assert after_fail[3]["content"] == "```python\nprint('hi')\n```"
    assert after_fail[3]["version_count"] == 2

    # Retry AFTER failure works cleanly -> v3
    with patch("app.core.config.settings.V2_RUNTIME_ENABLED", True), \
         patch("app.runtime.dsh_adapter.dsh_runtime_adapter.is_available", return_value=True), \
         patch("app.runtime.dsh_adapter.dsh_runtime_adapter.run_stream", side_effect=_fake_dsh_stream("Recovered v3 answer")):
        r_rec = client.post(
            f"/api/chat/conversations/{conv.id}/regenerate",
            json={"message_id": target_asst_id},
        )
    assert r_rec.status_code == 200
    after_v3 = client.get(f"/api/chat/conversations/{conv.id}").json()["messages"]
    assert len(after_v3) == 4
    assert after_v3[3]["version_count"] == 3
    assert after_v3[3]["content"] == "Recovered v3 answer"


def test_5_6_7_8_9_branch_from_user_and_assistant_persists_across_restart(isolated_db):
    TestSession, db_file = isolated_db
    conv, msgs = _seed_conversation(TestSession, title="Original Thread")
    client = TestClient(app)

    # 5. Branch from USER message #2 (msgs[2]) -> includes msgs 0,1,2 only
    r_user_branch = client.post(
        f"/api/chat/conversations/{conv.id}/branch",
        json={"message_id": msgs[2].id},
    )
    assert r_user_branch.status_code == 201
    ub = r_user_branch.json()
    assert ub["id"] != conv.id
    assert ub["parent_conversation_id"] == conv.id
    assert ub["branch_from_message_id"] == msgs[2].id
    assert len(ub["messages"]) == 3
    assert ub["messages"][2]["content"] == "Write a Python greeting"

    # 6. Branch from ASSISTANT message #1 (msgs[1]) -> includes msgs 0,1 only
    r_asst_branch = client.post(
        f"/api/chat/conversations/{conv.id}/branch",
        json={"message_id": msgs[1].id},
    )
    assert r_asst_branch.status_code == 201
    ab = r_asst_branch.json()
    assert ab["id"] not in (conv.id, ub["id"])
    assert len(ab["messages"]) == 2
    assert ab["messages"][1]["role"] == "assistant"

    # 7. Continue chatting independently inside user branch
    with patch("app.core.config.settings.V2_RUNTIME_ENABLED", True), \
         patch("app.runtime.dsh_adapter.dsh_runtime_adapter.is_available", return_value=True), \
         patch("app.runtime.dsh_adapter.dsh_runtime_adapter.run_stream", side_effect=_fake_dsh_stream("Branch-only response!")):
        r_send = client.post(
            f"/api/chat/conversations/{ub['id']}/send",
            json={"message": "Actually make it Rust"},
        )
    assert r_send.status_code == 200
    send_events = _parse_sse(r_send.text)
    assert "".join(e.get("text", "") for e in send_events if e.get("type") == "content") == "Branch-only response!"

    # 8. Original conversation MUST be completely untouched
    orig = client.get(f"/api/chat/conversations/{conv.id}").json()
    assert len(orig["messages"]) == 4
    assert "Rust" not in str(orig["messages"])
    assert orig["branch_info"]["parent"] is None
    assert len(orig["branch_info"]["branches"]) == 2

    # Branch navigation exposes parent & sibling
    ub_info = client.get(f"/api/chat/conversations/{ub['id']}/branches").json()
    assert ub_info["parent"]["id"] == conv.id
    assert any(s["id"] == ab["id"] for s in ub_info["siblings"])

    # 9. Simulate restart: open brand-new SQLAlchemy engine against same SQLite file
    restarted_engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})
    RestartSession = sessionmaker(bind=restarted_engine)
    rdb = RestartSession()
    try:
        r_ub = rdb.get(Conversation, ub["id"])
        assert r_ub is not None
        assert r_ub.parent_conversation_id == conv.id
        assert r_ub.branch_from_message_id == msgs[2].id
        r_msgs = conversation_service.get_messages(rdb, ub["id"])
        assert len(r_msgs) == 5
        assert r_msgs[-1].content == "Branch-only response!"
    finally:
        rdb.close()
        restarted_engine.dispose()


def test_12_existing_conversation_without_branch_columns_still_accessible(isolated_db):
    TestSession, _ = isolated_db
    db = TestSession()
    conv = Conversation(title="Legacy Session")
    db.add(conv)
    db.commit()
    db.refresh(conv)
    msg = Message(conversation_id=conv.id, role="user", content="Old message")
    db.add(msg)
    db.commit()
    db.close()

    client = TestClient(app)
    convs = client.get("/api/chat/conversations").json()
    match = next(c for c in convs if c["id"] == conv.id)
    assert match["parent_conversation_id"] is None
    assert match["branch_count"] == 0
    detail = client.get(f"/api/chat/conversations/{conv.id}").json()
    assert detail["messages"][0]["content"] == "Old message"
    assert detail["messages"][0]["version_count"] == 1
