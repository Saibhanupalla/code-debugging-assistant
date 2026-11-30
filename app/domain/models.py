from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field, field_validator


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class TraceStatus(str, Enum):
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    ERROR = "error"


class PolicyStatus(str, Enum):
    VERIFIED_PATCH = "verified_patch"
    REVIEW_CANDIDATE = "review_candidate"
    DIAGNOSIS_ONLY = "diagnosis_only"
    REFUSED = "refused"


class RepairRequest(BaseModel):
    repo_path: str
    bug_report: str = ""
    pytest_output: str = ""
    test_command: list[str] = Field(
        default_factory=lambda: ["python", "-m", "pytest", "-q"]
    )
    namespace: str | None = None
    max_attempts: int = Field(default=3, ge=1, le=3)

    @field_validator("repo_path")
    @classmethod
    def normalize_repo_path(cls, value: str) -> str:
        path = Path(value).expanduser().resolve()
        if not path.is_dir():
            raise ValueError(f"repository does not exist: {path}")
        return str(path)

    @field_validator("bug_report", "pytest_output")
    @classmethod
    def limit_untrusted_text(cls, value: str) -> str:
        if len(value) > 100_000:
            raise ValueError("input is limited to 100,000 characters")
        return value


class PytestFrame(BaseModel):
    file_path: str
    line: int | None = None
    function: str | None = None
    source: str | None = None


class PytestFailure(BaseModel):
    test_id: str | None = None
    test_file: str | None = None
    test_name: str | None = None
    exception_type: str | None = None
    exception_message: str | None = None
    expected: str | None = None
    actual: str | None = None
    frames: list[PytestFrame] = Field(default_factory=list)
    raw_excerpt: str = ""


class EvidenceItem(BaseModel):
    id: str
    file_path: str
    start_line: int
    end_line: int
    text: str
    symbol: str | None = None
    symbol_kind: str = "module"
    is_test: bool = False
    score: float = 0.0
    rank: int = 0
    retrieval_reasons: list[str] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)


class Diagnosis(BaseModel):
    root_locus: str | None = None
    root_cause: str
    causal_chain: list[str] = Field(default_factory=list)
    likely_sources: dict[str, float] = Field(default_factory=dict)
    competing_hypotheses: list[str] = Field(default_factory=list)
    missing_evidence: list[str] = Field(default_factory=list)
    localization_confidence: float = Field(default=0.0, ge=0.0, le=1.0)


class Claim(BaseModel):
    text: str
    evidence_ids: list[str] = Field(min_length=1)


class RepairCandidate(BaseModel):
    answer: str | None = None
    claims: list[Claim] = Field(default_factory=list)
    patch: str | None = None
    explanation: str = ""
    related_files: list[str] = Field(default_factory=list)
    cross_file_reasoning: str = ""
    model_confidence: float = Field(default=0.0, ge=0.0, le=1.0)


class CommandResult(BaseModel):
    command: list[str] = Field(default_factory=list)
    returncode: int | None = None
    stdout: str = ""
    stderr: str = ""
    duration_ms: int = 0
    timed_out: bool = False

    @property
    def passed(self) -> bool:
        return self.returncode == 0 and not self.timed_out


class VerificationReport(BaseModel):
    applied: bool = False
    reason_code: str | None = None
    targeted_tests: CommandResult | None = None
    full_tests: CommandResult | None = None
    lint: CommandResult | None = None
    sandboxed: bool = False
    network_disabled: bool = False
    resource_limited: bool = False
    applied_patch: str | None = None


class GateCheck(BaseModel):
    name: str
    passed: bool
    reason: str
    hard: bool = True


class GateDecision(BaseModel):
    status: PolicyStatus
    system_confidence: float = Field(ge=0.0, le=1.0)
    threshold: float = Field(default=0.9, ge=0.0, le=1.0)
    checks: list[GateCheck] = Field(default_factory=list)
    reason_codes: list[str] = Field(default_factory=list)


class RepairAttempt(BaseModel):
    number: int
    candidate: RepairCandidate
    verification: VerificationReport | None = None
    gate: GateDecision | None = None
    prompt_hash: str = ""
    input_tokens: int | None = None
    output_tokens: int | None = None
    latency_ms: int = 0
    stop_reason: str | None = None
    citation_resolutions: dict[str, str] = Field(default_factory=dict)
    unresolved_citations: list[str] = Field(default_factory=list)


class RepairEvent(BaseModel):
    sequence: int
    stage: str
    message: str
    created_at: datetime = Field(default_factory=utc_now)
    details: dict[str, Any] = Field(default_factory=dict)


class RepairTrace(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid4()))
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)
    status: TraceStatus = TraceStatus.QUEUED
    request: RepairRequest
    parsed_failures: list[PytestFailure] = Field(default_factory=list)
    evidence: list[EvidenceItem] = Field(default_factory=list)
    diagnosis: Diagnosis | None = None
    attempts: list[RepairAttempt] = Field(default_factory=list)
    decision: GateDecision | None = None
    events: list[RepairEvent] = Field(default_factory=list)
    final_patch: str | None = None
    error: str | None = None
    model: str | None = None
    config: dict[str, Any] = Field(default_factory=dict)

    def add_event(
        self, stage: str, message: str, details: dict[str, Any] | None = None
    ) -> RepairEvent:
        event = RepairEvent(
            sequence=len(self.events) + 1,
            stage=stage,
            message=message,
            details=details or {},
        )
        self.events.append(event)
        self.updated_at = utc_now()
        return event
