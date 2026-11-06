"""
Agent state and structured memory models for Clanker 2.0 Autonomous Engineering Architecture.
"""
from datetime import datetime
from typing import Optional
from sqlalchemy import String, Text, DateTime, Integer, Float, Boolean, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.core.database import Base


class AgentTaskRecord(Base):
    """
    Persistent state machine record for autonomous engineering tasks.
    Survives application restarts and maintains complete audit trail of subtasks,
    briefs, verification evidence, and checkpoints.
    """
    __tablename__ = "agent_tasks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    task_id: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    project_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("projects.id", ondelete="SET NULL"), nullable=True)
    conversation_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("conversations.id", ondelete="SET NULL"), nullable=True)
    
    goal: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="PLANNED")  # DISCOVERY, PLANNED, IN_PROGRESS, WAITING_PERMISSION, BLOCKED, VERIFICATION, COMPLETED, CANCELLED
    
    workspace_root: Mapped[str] = mapped_column(String(1000), nullable=False)
    brief_json: Mapped[str] = mapped_column(Text, default="{}")
    subtasks_json: Mapped[str] = mapped_column(Text, default="[]")
    current_subtask_index: Mapped[int] = mapped_column(Integer, default=0)
    
    checkpoints_json: Mapped[str] = mapped_column(Text, default="[]")
    blockers_json: Mapped[str] = mapped_column(Text, default="[]")
    verification_evidence_json: Mapped[str] = mapped_column(Text, default="{}")
    
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)

    project = relationship("Project", backref="agent_tasks", foreign_keys=[project_id])


class StructuredMemoryRecord(Base):
    """
    Durable, categorised memory bank for Clanker 2.0.
    Stores user preferences, project architecture, technical knowledge (verified fixes),
    workflow rules, and task checkpoints.
    """
    __tablename__ = "structured_memories"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    category: Mapped[str] = mapped_column(String(64), index=True, nullable=False)  # user_preference | project_memory | technical_knowledge | workflow_memory | task_checkpoint
    key: Mapped[str] = mapped_column(String(255), index=True, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    
    project_id: Mapped[Optional[int]] = mapped_column(Integer, ForeignKey("projects.id", ondelete="CASCADE"), nullable=True)
    confidence: Mapped[float] = mapped_column(Float, default=1.0)
    verified: Mapped[bool] = mapped_column(Boolean, default=True)
    source: Mapped[str] = mapped_column(String(100), default="agent_execution")
    metadata_json: Mapped[str] = mapped_column(Text, default="{}")
    
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
