"""
SQLAlchemy database setup and session management.
"""
from pathlib import Path
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import sessionmaker, DeclarativeBase
from app.core.config import settings
from app.core.logging import get_logger

logger = get_logger(__name__)

# Ensure data directory exists
db_path = settings.DATABASE_URL.replace("sqlite:///", "")
Path(db_path).parent.mkdir(parents=True, exist_ok=True)

engine = create_engine(
    settings.DATABASE_URL,
    connect_args={"check_same_thread": False},
    echo=False,
)


@event.listens_for(engine, "connect")
def set_sqlite_pragma(dbapi_connection, connection_record):
    """Enable WAL mode and foreign keys for SQLite."""
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA journal_mode=WAL")
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()


SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


class Base(DeclarativeBase):
    pass


def get_db():
    """FastAPI dependency that yields a database session."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db() -> None:
    """Create all tables."""
    from app.models import conversation, memory, task, project, file_config, reminder, scheduled_post, workflow, agent_state, document  # noqa: F401
    Base.metadata.create_all(bind=engine)
    # Lightweight schema migrations for existing SQLite tables
    with engine.connect() as conn:
        for migration in [
            "ALTER TABLE conversations ADD COLUMN is_pinned BOOLEAN DEFAULT 0",
            "ALTER TABLE conversations ADD COLUMN parent_conversation_id INTEGER DEFAULT NULL",
            "ALTER TABLE conversations ADD COLUMN branch_from_message_id INTEGER DEFAULT NULL",
            "ALTER TABLE conversations ADD COLUMN runtime_epoch INTEGER DEFAULT 0",
            "ALTER TABLE conversations ADD COLUMN seeded_epoch INTEGER DEFAULT 0",
            "ALTER TABLE conversations ADD COLUMN session_uid VARCHAR(32) DEFAULT NULL",
            "ALTER TABLE messages ADD COLUMN checkpoint_id VARCHAR(100) DEFAULT NULL",
            "ALTER TABLE messages ADD COLUMN versions_json TEXT DEFAULT NULL",
            "ALTER TABLE messages ADD COLUMN active_version INTEGER DEFAULT 0",
            "ALTER TABLE reminders ADD COLUMN interval_minutes INTEGER DEFAULT NULL",
            "ALTER TABLE reminders ADD COLUMN last_fired_at DATETIME DEFAULT NULL",
            "ALTER TABLE reminders ADD COLUMN spoken_phrase TEXT DEFAULT NULL",
            "ALTER TABLE reminders ADD COLUMN action_type VARCHAR(50) DEFAULT 'speak'",
            "ALTER TABLE workflows ADD COLUMN is_active BOOLEAN DEFAULT 0",
            "ALTER TABLE workflows ADD COLUMN tags VARCHAR(255) DEFAULT ''",
            "ALTER TABLE workflow_runs ADD COLUMN inputs_json TEXT DEFAULT '{}'",
            "ALTER TABLE workflow_runs ADD COLUMN approval_state_json TEXT DEFAULT '{}'",
        ]:
            try:
                conn.execute(text(migration))
                conn.commit()
            except Exception:
                pass
        # Document Intelligence FTS5 virtual table
        try:
            conn.execute(text(
                "CREATE VIRTUAL TABLE IF NOT EXISTS document_chunks_fts "
                "USING fts5(chunk_id UNINDEXED, document_id UNINDEXED, filename, section_heading, content)"
            ))
            conn.commit()
        except Exception as e:
            logger.warning(f"FTS5 virtual table creation skipped: {e}")
    logger.info("Database initialized")
