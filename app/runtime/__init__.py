"""Clanker V2 Agent Runtime abstraction layer (keeps framework dependencies isolated)."""
from app.runtime.base import (
    AgentRuntimeAdapter,
    ApprovalDecision,
    ApprovalOutcome,
    PendingApproval,
    PermissionLevel,
    RuntimeEvent,
    RuntimeHealth,
)

__all__ = [
    "AgentRuntimeAdapter",
    "ApprovalDecision",
    "ApprovalOutcome",
    "PendingApproval",
    "PermissionLevel",
    "RuntimeEvent",
    "RuntimeHealth",
]
