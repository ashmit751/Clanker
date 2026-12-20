"""
Regression tests for Clanker multi-turn chat stability (30+ turns).
Covers every root cause reproduced during the 30-turn QA audit:
1. DSH conservative `max_completion_tokens=1` never starves Ollama `num_predict` to 1.
2. Proxy context-budget compaction keeps system prompt + tools + recent turns inside num_ctx.
3. Telemetry never reports fake 1,000,000 tok/s on sub-ms 1-token runs.
4. Unique `session_uid` prevents DSH session contamination when SQLite reuses deleted IDs.
5. Epoch history seeding fires ONCE per epoch (no O(N^2) re-seeding after edit/retry/branch).
6. Code-example chat questions stay `ANSWER` (no stray execution-first tool policy injection).
7. V1 `context_manager.build_messages` stays inside local 8k context budget across 30 turns.
"""
from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.ai.context_manager import build_messages
from app.core.database import Base
from app.routes.chat_routes import _dsh_session_key
from app.runtime.execution_policy import TaskClass, classify_task
from app.services.conversation_service import conversation_service
from app.services.ollama_proxy_service import OllamaProxyService
from app.services.telemetry_service import TelemetryService


def test_proxy_never_starves_num_predict_to_one():
    proxy = OllamaProxyService(proxy_key="test-key")
    _model, payload = proxy._build_ollama_payload(
        {
            "model": "qwen3:8b",
            "messages": [
                {"role": "system", "content": "You are Clanker."},
                {"role": "user", "content": "Give me a concise Python example."},
            ],
            "max_completion_tokens": 1,
        },
        stream=True,
    )
    assert payload["options"]["num_predict"] >= 256
    assert payload["options"]["repeat_penalty"] >= 1.04
    assert payload["think"] is False


def test_proxy_compacts_long_history_preserving_system_and_recent_turns():
    proxy = OllamaProxyService(proxy_key="test-key")
    msgs = [{"role": "system", "content": "CRITICAL SYSTEM PROMPT"}]
    for i in range(1, 31):
        msgs.append({"role": "user", "content": f"Turn {i} question about get_weather_info " + ("x" * 400)})
        msgs.append({"role": "assistant", "content": f"Turn {i} answer codeword BLUE_FALCON_42 " + ("y" * 400)})
    tools = [{"type": "function", "function": {"name": "read", "parameters": {"type": "object"}}}]

    compacted = proxy._compact_messages_for_budget(msgs, tools, max_input_tokens=3000)
    assert compacted[0]["role"] == "system"
    assert compacted[0]["content"] == "CRITICAL SYSTEM PROMPT"
    assert any("Earlier conversation digest" in m["content"] for m in compacted if m["role"] == "system")
    assert compacted[-1]["content"].startswith("Turn 30 answer")
    assert len(compacted) < len(msgs)


def test_telemetry_guards_against_fake_million_tps():
    ts = TelemetryService()
    metrics = ts.record_inference(
        model="qwen3:8b",
        total_duration_s=0.07,
        prompt_eval_duration_s=0.04,
        prompt_eval_count=4000,
        eval_duration_s=0.000001,
        eval_count=1,
        ttft_s=0.07,
        load_duration_s=0.002,
        context_tokens=8192,
    )
    assert metrics["tokens_per_second"] == 0.0


def test_unique_session_uid_prevents_sqlite_id_reuse_contamination(tmp_path: Path):
    eng = create_engine(f"sqlite:///{tmp_path / 'uid.db'}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=eng)
    Sess = sessionmaker(bind=eng)
    db = Sess()
    try:
        c1 = conversation_service.create_conversation(db, "First")
        k1 = _dsh_session_key(c1)
        assert c1.session_uid
        conversation_service.delete_conversation(db, c1.id)

        # SQLite may reuse the exact same numeric id after deleting the top row
        c2 = conversation_service.create_conversation(db, "Second")
        k2 = _dsh_session_key(c2)
        assert k1 != k2, f"Session key collided after delete: {k1} == {k2}"
    finally:
        db.close()
        eng.dispose()


def test_epoch_seeded_flag_prevents_quadratic_reseeding(tmp_path: Path):
    eng = create_engine(f"sqlite:///{tmp_path / 'epoch.db'}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=eng)
    Sess = sessionmaker(bind=eng)
    db = Sess()
    try:
        c = conversation_service.create_conversation(db, "Main")
        assert c.runtime_epoch == 0
        assert c.seeded_epoch == 0
        ep = conversation_service.bump_runtime_epoch(db, c.id)
        assert ep == 1
        c = conversation_service.get_conversation(db, c.id)
        assert c.runtime_epoch > c.seeded_epoch
        conversation_service.mark_epoch_seeded(db, c.id, ep)
        c = conversation_service.get_conversation(db, c.id)
        assert c.runtime_epoch == c.seeded_epoch
    finally:
        db.close()
        eng.dispose()


def test_code_example_request_stays_answer_class():
    cls = classify_task("Give me a concise Python example of a Flask API endpoint named `get_weather_info`.")
    assert cls.task_class == TaskClass.ANSWER
    assert cls.requires_execution is False


def test_v1_context_manager_stays_inside_budget_across_30_turns(tmp_path: Path):
    eng = create_engine(f"sqlite:///{tmp_path / 'ctx.db'}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=eng)
    Sess = sessionmaker(bind=eng)
    db = Sess()
    try:
        history = []
        for i in range(1, 31):
            history.append({"role": "user", "content": f"Question {i}: modify get_weather_info " + ("code " * 120)})
            history.append({"role": "assistant", "content": f"Answer {i}: 404/400 units=celsius " + ("reply " * 120)})
        with patch("app.ai.context_manager.build_system_message", return_value="SYS " * 1500):
            built = build_messages(db, history, "What was the default value of units?")
        total_chars = sum(len(m["content"]) for m in built)
        # Safely below 8192 tokens (~27k chars) leaving generous room for generation
        assert total_chars < 24000, f"Prompt bloated to {total_chars} chars"
        assert built[-1]["content"] == "What was the default value of units?"
        assert any("Earlier Conversation Digest" in m["content"] for m in built if m["role"] == "system")
    finally:
        db.close()
        eng.dispose()
