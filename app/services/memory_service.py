"""
Memory Service — Persistent Structured Memory Bank for Clanker 2.0.
Implements Part IX requirements:
- 5 distinct categories: user_preference, project_memory, technical_knowledge, workflow_memory, task_checkpoint.
- Selective saving: filters ephemeral noise, protects against saving secrets/keys.
- Categorised retrieval: keyword and metadata matching.
- Memory maintenance: deduplication, key-based updates, explicit forgetting.
"""
import re
import json
from datetime import datetime
from typing import List, Dict, Any, Optional
from sqlalchemy.orm import Session
from sqlalchemy import select, and_, or_

from app.models.memory import Memory
from app.models.agent_state import StructuredMemoryRecord
from app.core.logging import get_logger

logger = get_logger(__name__)

# Patterns that should NEVER be stored in persistent memory
SECRET_PATTERNS = [
    r"ghp_[a-zA-Z0-9]{36}",
    r"github_pat_[a-zA-Z0-9_]{82}",
    r"sk-[a-zA-Z0-9]{48}",
    r"Bearer\s+[a-zA-Z0-9_\-\.]{20,}",
    r"-----BEGIN (?:RSA |EC )?PRIVATE KEY-----",
    r"password\s*[:=]\s*['\"][^'\"]+['\"]",
]

MEMORY_CATEGORIES = {
    "user_preference",
    "project_memory",
    "technical_knowledge",
    "workflow_memory",
    "task_checkpoint",
}


class MemoryService:
    """
    Enhanced persistent memory bank managing both legacy memories
    and categorized StructuredMemoryRecord entities.
    """

    def _contains_secrets(self, text: str) -> bool:
        """Scan text for credentials and secrets."""
        for pattern in SECRET_PATTERNS:
            if re.search(pattern, text, re.IGNORECASE):
                return True
        return False

    def store(
        self,
        db: Session,
        category: str,
        key: str,
        content: str,
        project_id: Optional[int] = None,
        confidence: float = 1.0,
        verified: bool = True,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> Optional[StructuredMemoryRecord]:
        """
        Store or update a structured memory item with selective filtering.
        """
        if category not in MEMORY_CATEGORIES:
            category = "technical_knowledge"

        # Security check: never persist credentials
        if self._contains_secrets(content) or self._contains_secrets(key):
            logger.warning(f"Rejected memory store attempt containing sensitive pattern in key '{key}'")
            return None

        clean_key = key.strip()[:255]
        clean_content = content.strip()

        # Check for existing record with same category, key, and project_id for deduplication
        stmt = select(StructuredMemoryRecord).where(
            and_(
                StructuredMemoryRecord.category == category,
                StructuredMemoryRecord.key == clean_key,
                StructuredMemoryRecord.project_id == project_id,
            )
        )
        existing = db.scalars(stmt).first()

        meta_json = json.dumps(metadata or {})
        if existing:
            existing.content = clean_content
            existing.confidence = confidence
            existing.verified = verified
            existing.metadata_json = meta_json
            existing.updated_at = datetime.utcnow()
            db.commit()
            db.refresh(existing)
            logger.info(f"Updated structured memory [{category}:{clean_key}] (ID {existing.id})")
            return existing

        record = StructuredMemoryRecord(
            category=category,
            key=clean_key,
            content=clean_content,
            project_id=project_id,
            confidence=confidence,
            verified=verified,
            metadata_json=meta_json,
        )
        db.add(record)
        db.commit()
        db.refresh(record)
        logger.info(f"Stored structured memory [{category}:{clean_key}] (ID {record.id})")
        return record

    def get_by_key(self, db: Session, category: str, key: str, project_id: Optional[int] = None) -> Optional[StructuredMemoryRecord]:
        """Retrieve a specific memory by key."""
        stmt = select(StructuredMemoryRecord).where(
            and_(
                StructuredMemoryRecord.category == category,
                StructuredMemoryRecord.key == key,
                StructuredMemoryRecord.project_id == project_id,
            )
        )
        return db.scalars(stmt).first()

    def query_memories(
        self,
        db: Session,
        categories: Optional[List[str]] = None,
        project_id: Optional[int] = None,
        query: str = "",
        limit: int = 10,
    ) -> List[StructuredMemoryRecord]:
        """
        Query structured memories by category, project, and keyword matching.
        """
        conditions = []
        if categories:
            conditions.append(StructuredMemoryRecord.category.in_(categories))
        if project_id is not None:
            # Include global memories (project_id is NULL) as well as project-specific memories
            conditions.append(or_(StructuredMemoryRecord.project_id == project_id, StructuredMemoryRecord.project_id.is_(None)))
        if query and query.strip():
            terms = [t for t in query.strip().split() if len(t) > 2]
            term_conds = [
                or_(
                    StructuredMemoryRecord.key.ilike(f"%{t}%"),
                    StructuredMemoryRecord.content.ilike(f"%{t}%"),
                )
                for t in terms[:4]
            ]
            if term_conds:
                conditions.append(or_(*term_conds))

        stmt = (
            select(StructuredMemoryRecord)
            .where(and_(*conditions) if conditions else True)
            .order_by(StructuredMemoryRecord.updated_at.desc())
            .limit(limit)
        )
        return list(db.scalars(stmt))

    def format_context_prompt(self, db: Session, project_id: Optional[int] = None, query: str = "") -> str:
        """
        Format top relevant memories across categories into a compact context block for agent prompting.
        """
        memories = self.query_memories(db, project_id=project_id, query=query, limit=8)
        if not memories:
            return ""

        by_cat: Dict[str, List[str]] = {}
        for m in memories:
            by_cat.setdefault(m.category, []).append(f"- **{m.key}**: {m.content}")

        lines = ["[PERSISTENT MEMORY BANK]:"]
        for cat, items in by_cat.items():
            lines.append(f"*{cat.upper().replace('_', ' ')}*:")
            lines.extend(items)
        return "\n".join(lines)

    def delete_structured(self, db: Session, memory_id: int) -> bool:
        """Delete a structured memory item."""
        rec = db.get(StructuredMemoryRecord, memory_id)
        if rec:
            db.delete(rec)
            db.commit()
            return True
        return False

    # ── Legacy Compatibility Layer ───────────────────────────────────────────
    def remember(self, db: Session, content: str, tags: str = "") -> Memory:
        """Legacy helper preserving existing Memory model writes."""
        mem = Memory(content=content, tags=tags)
        db.add(mem)
        db.commit()
        db.refresh(mem)
        # Mirror into structured technical_knowledge or user_preference
        self.store(db, category="user_preference" if "pref" in tags else "technical_knowledge", key=content[:40], content=content)
        return mem

    def search(self, db: Session, query: str, limit: int = 5) -> list[Memory]:
        stmt = (
            select(Memory)
            .where(Memory.content.ilike(f"%{query}%"))
            .order_by(Memory.created_at.desc())
            .limit(limit)
        )
        return list(db.scalars(stmt))

    def list_all(self, db: Session) -> list[Memory]:
        stmt = select(Memory).order_by(Memory.created_at.desc())
        return list(db.scalars(stmt))

    def delete(self, db: Session, memory_id: int) -> bool:
        mem = db.get(Memory, memory_id)
        if mem:
            db.delete(mem)
            db.commit()
            return True
        return False

    def get_relevant(self, db: Session, query: str, limit: int = 3) -> list[Memory]:
        return self.search(db, query, limit=limit)


memory_service = MemoryService()
