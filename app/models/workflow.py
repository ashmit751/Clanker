"""
Workflow and WorkflowRun SQLAlchemy models for Clanker Automation.
"""
from datetime import datetime
import json
from typing import Optional, Dict, Any, List
from sqlalchemy import String, Text, DateTime, Integer, Boolean, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.core.database import Base


class Workflow(Base):
    __tablename__ = "workflows"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text, default="")
    schema_version: Mapped[int] = mapped_column(Integer, default=1)
    is_active: Mapped[bool] = mapped_column(Boolean, default=False)
    tags: Mapped[str] = mapped_column(String(255), default="")
    nodes_json: Mapped[str] = mapped_column(Text, default="[]")
    edges_json: Mapped[str] = mapped_column(Text, default="[]")
    settings_json: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    runs: Mapped[List["WorkflowRun"]] = relationship(
        "WorkflowRun", back_populates="workflow", cascade="all, delete-orphan", order_by="desc(WorkflowRun.started_at)"
    )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description or "",
            "schema_version": self.schema_version,
            "is_active": bool(self.is_active),
            "tags": [t.strip() for t in self.tags.split(",") if t.strip()] if self.tags else [],
            "nodes": json.loads(self.nodes_json) if self.nodes_json else [],
            "edges": json.loads(self.edges_json) if self.edges_json else [],
            "settings": json.loads(self.settings_json) if self.settings_json else {},
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }


class WorkflowRun(Base):
    __tablename__ = "workflow_runs"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    workflow_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("workflows.id", ondelete="CASCADE"), nullable=False
    )
    status: Mapped[str] = mapped_column(String(30), default="PENDING")  # PENDING | RUNNING | WAITING_APPROVAL | SUCCEEDED | FAILED | CANCELLED
    trigger_type: Mapped[str] = mapped_column(String(50), default="manual")
    inputs_json: Mapped[str] = mapped_column(Text, default="{}")
    approval_state_json: Mapped[str] = mapped_column(Text, default="{}")
    node_states_json: Mapped[str] = mapped_column(Text, default="{}")
    error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)

    workflow: Mapped["Workflow"] = relationship("Workflow", back_populates="runs")

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "workflow_id": self.workflow_id,
            "status": self.status,
            "trigger_type": self.trigger_type,
            "inputs": json.loads(self.inputs_json) if self.inputs_json else {},
            "approval_state": json.loads(self.approval_state_json) if self.approval_state_json else {},
            "node_states": json.loads(self.node_states_json) if self.node_states_json else {},
            "error": self.error,
            "started_at": self.started_at.isoformat() if self.started_at else None,
            "finished_at": self.finished_at.isoformat() if self.finished_at else None,
        }


class Credential(Base):
    __tablename__ = "credentials"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    type: Mapped[str] = mapped_column(String(64), nullable=False)  # http_bearer | api_key | basic_auth | discord | slack | github | smtp | custom
    data_json: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    def to_dict(self, mask_secrets: bool = True) -> Dict[str, Any]:
        data = json.loads(self.data_json) if self.data_json else {}
        if mask_secrets:
            # Mask secret fields
            masked_data = {}
            for k, v in data.items():
                if any(sec_term in k.lower() for sec_term in ["token", "key", "secret", "password", "auth", "webhook"]):
                    masked_data[k] = "••••••••" if v else ""
                else:
                    masked_data[k] = v
            data = masked_data

        return {
            "id": self.id,
            "name": self.name,
            "type": self.type,
            "data": data,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }

