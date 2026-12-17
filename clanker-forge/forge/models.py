"""Shared Pydantic domain schemas for Clanker Forge."""

from __future__ import annotations

from typing import Any, Literal, Optional
from pydantic import BaseModel, Field


TaskType = Literal["code", "debug", "explain", "design", "research"]


class RepoEntry(BaseModel):
    name: str
    url: str
    license: str = "MIT"
    tags: list[str] = Field(default_factory=list)
    include_paths: list[str] = Field(default_factory=list)
    exclude_paths: list[str] = Field(default_factory=list)
    commit_hash: Optional[str] = None
    updated_at: Optional[str] = None


class ChunkRecord(BaseModel):
    chunk_id: str
    repo: str
    file_path: str
    language: str
    license: str
    tags: list[str] = Field(default_factory=list)
    heading_or_symbol: str = ""
    start_line: int = 1
    end_line: int = 1
    content: str
    file_sha256: str = ""

    def format_citation(self) -> str:
        return f"[{self.repo}:{self.file_path} (L{self.start_line}-L{self.end_line}, {self.license})]"


class RetrievedChunk(BaseModel):
    chunk: ChunkRecord
    score: float
    vector_rank: Optional[int] = None
    bm25_rank: Optional[int] = None


class ClassificationResult(BaseModel):
    task_type: TaskType = "explain"
    language: str = "general"
    tags: list[str] = Field(default_factory=list)


class PlanStep(BaseModel):
    id: int = Field(ge=1)
    goal: str = Field(min_length=3)
    done_when: str = Field(min_length=3)


class ExecutionPlan(BaseModel):
    steps: list[PlanStep] = Field(min_length=1, max_length=10)


class SandboxCheckResult(BaseModel):
    tool: str
    passed: bool
    output: str = ""


class VerifyResult(BaseModel):
    passed: bool
    reason: str
    sandbox_checks: list[SandboxCheckResult] = Field(default_factory=list)


class StepExecutionRecord(BaseModel):
    step_id: int
    goal: str
    done_when: str
    output: str
    attempts: int = 1
    verdict: VerifyResult


class ProgressEvent(BaseModel):
    stage: Literal["CLASSIFY", "RETRIEVE", "PLAN", "EXECUTE", "VERIFY", "ASSEMBLE", "DONE", "ERROR"]
    step: Optional[int] = None
    total_steps: Optional[int] = None
    status: str = "running"
    detail: str = ""
    token: Optional[str] = None


class RunLog(BaseModel):
    run_id: str
    timestamp: str
    prompt: str
    model: str
    fast_mode: bool = False
    use_rag: bool = True
    classification: Optional[ClassificationResult] = None
    retrieved_chunks: list[dict[str, Any]] = Field(default_factory=list)
    plan: Optional[ExecutionPlan] = None
    step_records: list[StepExecutionRecord] = Field(default_factory=list)
    final_answer: str = ""
    citations: list[str] = Field(default_factory=list)
    duration_s: float = 0.0
    error: Optional[str] = None
