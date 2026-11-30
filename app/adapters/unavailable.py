from __future__ import annotations

from collections.abc import Sequence

from app.domain.models import (
    Diagnosis,
    EvidenceItem,
    RepairCandidate,
    VerificationReport,
)


class UnavailableRepairGenerator:
    model_name = "not-configured"

    def generate(
        self,
        *,
        bug_report: str,
        pytest_output: str,
        evidence: Sequence[EvidenceItem],
        diagnosis: Diagnosis,
        feedback: str = "",
    ) -> tuple[RepairCandidate, dict[str, int]]:
        return (
            RepairCandidate(
                answer=None,
                claims=[],
                patch=None,
                explanation=(
                    "OPENAI_API_KEY is not configured; returning deterministic "
                    "localization without a generated patch."
                ),
                related_files=list(diagnosis.likely_sources),
            ),
            {"input_tokens": 0, "output_tokens": 0},
        )


class UnavailableSandbox:
    def verify(
        self,
        *,
        repo_path: str,
        patch: str,
        targeted_tests: Sequence[str] = (),
    ) -> VerificationReport:
        return VerificationReport(reason_code="orbstack_unavailable")
