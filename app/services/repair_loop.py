from __future__ import annotations

import hashlib
import time
from collections.abc import Sequence

from app.domain.models import (
    Diagnosis,
    EvidenceItem,
    PolicyStatus,
    RepairAttempt,
    RepairCandidate,
    VerificationReport,
)
from app.ports.interfaces import RepairGenerator, Sandbox
from app.services.calibration import LogisticCalibrator
from app.services.citations import evidence_aliases, resolve_candidate_citations
from app.services.confidence_gate import (
    analyze_patch,
    decide,
    validate_candidate_citations,
)


class RepairLoop:
    def __init__(
        self,
        generator: RepairGenerator,
        sandbox: Sandbox,
        confidence_threshold: float = 0.9,
        calibrator: LogisticCalibrator | None = None,
    ):
        self.generator = generator
        self.sandbox = sandbox
        self.confidence_threshold = confidence_threshold
        self.calibrator = calibrator

    def run(
        self,
        *,
        repo_path: str,
        bug_report: str,
        pytest_output: str,
        evidence: list[EvidenceItem],
        diagnosis: Diagnosis,
        targeted_tests: Sequence[str],
        max_attempts: int,
    ) -> list[RepairAttempt]:
        attempts: list[RepairAttempt] = []
        feedback = ""
        for attempt_number in range(1, max_attempts + 1):
            started = time.monotonic()
            raw_candidate, usage = self.generator.generate(
                bug_report=bug_report,
                pytest_output=pytest_output,
                evidence=evidence,
                diagnosis=diagnosis,
                feedback=feedback,
            )
            candidate, resolutions, unresolved = resolve_candidate_citations(
                raw_candidate, evidence
            )
            verification = self._verify_if_safe(
                repo_path=repo_path,
                candidate=candidate,
                evidence=evidence,
                targeted_tests=targeted_tests,
            )
            gate = decide(
                candidate=candidate,
                diagnosis=diagnosis,
                evidence=evidence,
                verification=verification,
                attempt_number=attempt_number,
                threshold=self.confidence_threshold,
                calibrator=self.calibrator,
            )
            attempt = RepairAttempt(
                number=attempt_number,
                candidate=candidate,
                verification=verification,
                gate=gate,
                prompt_hash=self._prompt_hash(
                    bug_report, pytest_output, evidence, feedback
                ),
                input_tokens=usage.get("input_tokens"),
                output_tokens=usage.get("output_tokens"),
                latency_ms=int((time.monotonic() - started) * 1000),
                citation_resolutions=resolutions,
                unresolved_citations=unresolved,
            )
            attempts.append(attempt)
            if gate.status in {
                PolicyStatus.VERIFIED_PATCH,
                PolicyStatus.REVIEW_CANDIDATE,
                PolicyStatus.REFUSED,
            }:
                attempt.stop_reason = gate.status.value
                break
            if not candidate.patch:
                attempt.stop_reason = "no_patch"
                break
            feedback = self._feedback(
                verification, gate.reason_codes, unresolved, evidence
            )
            if attempt_number == max_attempts:
                attempt.stop_reason = "max_attempts"
        return attempts

    def _verify_if_safe(
        self,
        *,
        repo_path: str,
        candidate: RepairCandidate,
        evidence: list[EvidenceItem],
        targeted_tests: Sequence[str],
    ) -> VerificationReport | None:
        if not candidate.patch:
            return None
        citations_valid, reasons, cited_paths = validate_candidate_citations(
            candidate, evidence
        )
        patch_stats = analyze_patch(candidate.patch)
        if not citations_valid:
            return VerificationReport(
                reason_code=reasons[0] if reasons else "invalid_citations"
            )
        if not patch_stats.valid:
            return VerificationReport(
                reason_code=patch_stats.reason_codes[0]
                if patch_stats.reason_codes
                else "unsafe_patch"
            )
        if not set(patch_stats.files).issubset(cited_paths):
            return VerificationReport(reason_code="patch_outside_cited_evidence")
        return self.sandbox.verify(
            repo_path=repo_path,
            patch=candidate.patch,
            targeted_tests=targeted_tests,
        )

    @staticmethod
    def _feedback(
        report: VerificationReport | None,
        reason_codes: list[str],
        unresolved_citations: Sequence[str] = (),
        evidence: Sequence[EvidenceItem] = (),
    ) -> str:
        parts = [f"Gate failures: {', '.join(reason_codes)}"]
        if unresolved_citations:
            parts.append(
                "Unknown evidence IDs (not shown in this prompt): "
                + ", ".join(unresolved_citations[:20])
                + "\nValid evidence IDs: "
                + ", ".join(evidence_aliases(evidence))
            )
        if report:
            for name in ("targeted_tests", "full_tests", "lint"):
                result = getattr(report, name)
                if result and not result.passed:
                    parts.append(
                        f"{name} exit={result.returncode}\n"
                        f"{result.stdout[-4000:]}\n{result.stderr[-4000:]}"
                    )
        return "\n\n".join(parts)

    @staticmethod
    def _prompt_hash(
        bug_report: str,
        pytest_output: str,
        evidence: list[EvidenceItem],
        feedback: str,
    ) -> str:
        payload = "\0".join(
            [
                bug_report,
                pytest_output,
                ",".join(item.id for item in evidence),
                feedback,
            ]
        )
        return hashlib.sha256(payload.encode()).hexdigest()
