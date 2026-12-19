"""
Abstract contracts for Clanker V2 Agent Runtimes.

Isolates DeepSeek Harness (or any future runtime) behind a typed, async interface
so core Clanker services and routes never depend directly on vendor internals.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, AsyncIterator, Literal, Optional


class PermissionLevel(str, Enum):
    """Three-tier permission model enforced across Clanker V2."""

    READ = "READ"
    CONTROLLED_WRITE = "CONTROLLED_WRITE"
    PRIVILEGED_EXECUTION = "PRIVILEGED_EXECUTION"


ApprovalOutcome = Literal["allowed-once", "rejected", "cancelled"]


@dataclass(slots=True)
class RuntimeEvent:
    """Normalized streaming event emitted by any agent runtime adapter."""

    type: Literal[
        "stage",
        "thinking",
        "content",
        "tool_call",
        "tool_result",
        "approval_request",
        "session_event",
        "error",
        "done",
    ]
    text: str = ""
    data: dict[str, Any] = field(default_factory=dict)

    def to_sse_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {"type": self.type, "text": self.text}
        if self.data:
            payload["data"] = self.data
        return payload


@dataclass(slots=True)
class PendingApproval:
    """Represents a paused tool action awaiting explicit human approval."""

    request_id: str
    session_id: str
    tool_name: str
    permission_level: PermissionLevel
    reason: str
    call_id: Optional[str] = None
    arguments_preview: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "request_id": self.request_id,
            "session_id": self.session_id,
            "tool_name": self.tool_name,
            "permission_level": self.permission_level.value,
            "reason": self.reason,
            "call_id": self.call_id,
            "arguments_preview": self.arguments_preview,
        }


@dataclass(slots=True)
class ApprovalDecision:
    """One-shot decision resolving a pending approval request."""

    request_id: str
    outcome: ApprovalOutcome
    note: str = ""


@dataclass(slots=True)
class RuntimeHealth:
    """Snapshot of the underlying agent runtime's health and capabilities."""

    provider: str
    available: bool
    running: bool
    version: Optional[str] = None
    active_model: Optional[str] = None
    active_sessions: int = 0
    pending_approvals: int = 0
    details: dict[str, Any] = field(default_factory=dict)
    error: Optional[str] = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "provider": self.provider,
            "available": self.available,
            "running": self.running,
            "version": self.version,
            "active_model": self.active_model,
            "active_sessions": self.active_sessions,
            "pending_approvals": self.pending_approvals,
            "details": self.details,
            "error": self.error,
        }


class AgentRuntimeAdapter(ABC):
    """Interface implemented by DeepSeek Harness (and any future runtime backend)."""

    @property
    @abstractmethod
    def provider_name(self) -> str:
        """Stable identifier for the runtime backend (e.g., 'deepseek-harness')."""

    @abstractmethod
    def is_available(self) -> bool:
        """Return True if the runtime binary/package is installed locally."""

    @abstractmethod
    async def start(self) -> bool:
        """Initialize and start the persistent runtime process/connection."""

    @abstractmethod
    async def stop(self) -> None:
        """Gracefully terminate the runtime and clean up owned child processes."""

    @abstractmethod
    async def health(self) -> RuntimeHealth:
        """Report current runtime readiness, version, and active resources."""

    @abstractmethod
    async def run_stream(
        self,
        session_id: str,
        prompt: str,
        *,
        model: Optional[str] = None,
        cwd: Optional[str] = None,
        permission_mode: str = "workspace-write",
        time_zone: Optional[str] = None,
    ) -> AsyncIterator[RuntimeEvent]:
        """Run one agent turn and yield normalized live streaming events."""

    @abstractmethod
    async def cancel_session(self, session_id: str) -> bool:
        """Request cooperative cancellation of an active session turn."""

    @abstractmethod
    def list_pending_approvals(self, session_id: Optional[str] = None) -> list[PendingApproval]:
        """Return pending human-approval requests, optionally filtered by session."""

    @abstractmethod
    async def resolve_approval(self, request_id: str, outcome: ApprovalOutcome) -> bool:
        """Resolve a pending approval request; returns False if unknown/expired."""
