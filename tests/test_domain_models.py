from pathlib import Path

import pytest
from pydantic import ValidationError

from app.domain.models import (
    Claim,
    RepairRequest,
    RepairTrace,
    TraceStatus,
)


def test_repair_request_normalizes_repository(tmp_path):
    request = RepairRequest(repo_path=str(tmp_path), bug_report="broken")

    assert request.repo_path == str(tmp_path.resolve())
    assert request.max_attempts == 3


def test_repair_request_rejects_missing_repository(tmp_path):
    with pytest.raises(ValidationError):
        RepairRequest(repo_path=str(tmp_path / "missing"))


def test_claim_requires_evidence():
    with pytest.raises(ValidationError):
        Claim(text="unsupported", evidence_ids=[])


def test_trace_events_are_sequenced(tmp_path):
    trace = RepairTrace(request=RepairRequest(repo_path=str(tmp_path)))

    trace.add_event("index", "started")
    trace.add_event("index", "complete", {"chunks": 4})

    assert trace.status is TraceStatus.QUEUED
    assert [event.sequence for event in trace.events] == [1, 2]
    assert trace.events[-1].details == {"chunks": 4}
    assert Path(trace.request.repo_path) == tmp_path.resolve()
