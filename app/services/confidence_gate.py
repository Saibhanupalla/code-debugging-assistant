from __future__ import annotations

from pathlib import PurePosixPath

from pydantic import BaseModel, Field

from app.domain.models import (
    Diagnosis,
    EvidenceItem,
    GateCheck,
    GateDecision,
    PolicyStatus,
    RepairCandidate,
    VerificationReport,
)
from app.services.calibration import ConfidenceFeatures, LogisticCalibrator

DENIED_FILENAMES = {
    "requirements.txt",
    "pyproject.toml",
    "setup.py",
    "setup.cfg",
    "tox.ini",
    "pytest.ini",
}


class PatchStats(BaseModel):
    valid: bool
    files: list[str] = Field(default_factory=list)
    changed_lines: int = 0
    reason_codes: list[str] = Field(default_factory=list)


def analyze_patch(
    patch: str,
    *,
    max_files: int = 2,
    max_changed_lines: int = 80,
) -> PatchStats:
    files: list[str] = []
    changed_lines = 0
    reasons: list[str] = []
    for line in patch.splitlines():
        if line.startswith("+++ "):
            raw = line[4:].strip().split("\t", 1)[0]
            if raw == "/dev/null":
                reasons.append("file_deletion_denied")
                continue
            path = raw[2:] if raw.startswith("b/") else raw
            pure_path = PurePosixPath(path)
            if pure_path.is_absolute() or ".." in pure_path.parts:
                reasons.append("unsafe_patch_path")
                continue
            normalized = pure_path.as_posix()
            files.append(normalized)
            if (
                "tests" in pure_path.parts
                or pure_path.name.startswith("test_")
                or pure_path.name in DENIED_FILENAMES
            ):
                reasons.append("protected_path_modified")
            if pure_path.suffix != ".py":
                reasons.append("non_python_path_modified")
        elif (
            (line.startswith("+") or line.startswith("-"))
            and not line.startswith("+++")
            and not line.startswith("---")
        ):
            changed_lines += 1

    unique_files = list(dict.fromkeys(files))
    if not unique_files:
        reasons.append("patch_has_no_files")
    if len(unique_files) > max_files:
        reasons.append("patch_file_budget_exceeded")
    if changed_lines > max_changed_lines:
        reasons.append("patch_line_budget_exceeded")
    return PatchStats(
        valid=not reasons,
        files=unique_files,
        changed_lines=changed_lines,
        reason_codes=list(dict.fromkeys(reasons)),
    )


def validate_candidate_citations(
    candidate: RepairCandidate, evidence: list[EvidenceItem]
) -> tuple[bool, list[str], set[str]]:
    valid_ids = {item.id for item in evidence}
    evidence_by_id = {item.id: item for item in evidence}
    reasons: list[str] = []
    cited_paths: set[str] = set()
    for claim in candidate.claims:
        if not claim.evidence_ids:
            reasons.append("claim_missing_citation")
        unknown = set(claim.evidence_ids) - valid_ids
        if unknown:
            reasons.append("unknown_evidence_id")
        for evidence_id in set(claim.evidence_ids) & valid_ids:
            cited_paths.add(evidence_by_id[evidence_id].file_path)
    if candidate.answer and not candidate.claims:
        reasons.append("answer_has_no_claims")
    return not reasons, list(dict.fromkeys(reasons)), cited_paths


def decide(
    *,
    candidate: RepairCandidate,
    diagnosis: Diagnosis,
    evidence: list[EvidenceItem],
    verification: VerificationReport | None,
    attempt_number: int,
    threshold: float = 0.9,
    calibrator: LogisticCalibrator | None = None,
) -> GateDecision:
    checks: list[GateCheck] = []
    reason_codes: list[str] = []
    citations_valid, citation_reasons, cited_paths = validate_candidate_citations(
        candidate, evidence
    )
    checks.append(
        GateCheck(
            name="citations",
            passed=citations_valid,
            reason="all claims cite retrieved evidence"
            if citations_valid
            else ", ".join(citation_reasons),
        )
    )
    reason_codes.extend(citation_reasons)

    if not candidate.patch:
        status = (
            PolicyStatus.DIAGNOSIS_ONLY
            if diagnosis.localization_confidence >= 0.3 and citations_valid
            else PolicyStatus.REFUSED
        )
        reason_codes.append("model_returned_no_patch")
        return GateDecision(
            status=status,
            system_confidence=round(
                diagnosis.localization_confidence * (1.0 if citations_valid else 0.5),
                4,
            ),
            threshold=threshold,
            checks=checks,
            reason_codes=list(dict.fromkeys(reason_codes)),
        )

    patch_stats = analyze_patch(candidate.patch)
    patch_evidence_overlap = bool(patch_stats.files) and set(
        patch_stats.files
    ).issubset(cited_paths)
    checks.extend(
        [
            GateCheck(
                name="patch_safety",
                passed=patch_stats.valid,
                reason="patch paths and size are within policy"
                if patch_stats.valid
                else ", ".join(patch_stats.reason_codes),
            ),
            GateCheck(
                name="patch_evidence_overlap",
                passed=patch_evidence_overlap,
                reason="all changed files are cited"
                if patch_evidence_overlap
                else "changed files are not fully covered by citations",
            ),
        ]
    )
    reason_codes.extend(patch_stats.reason_codes)
    if not patch_evidence_overlap:
        reason_codes.append("patch_outside_cited_evidence")

    report = verification or VerificationReport(reason_code="verification_missing")
    verification_checks = [
        (
            "patch_applied",
            report.applied,
            report.reason_code or "patch did not apply",
        ),
        (
            "targeted_tests",
            bool(report.targeted_tests and report.targeted_tests.passed),
            "targeted tests did not pass",
        ),
        (
            "full_tests",
            bool(report.full_tests and report.full_tests.passed),
            "full test suite did not pass",
        ),
        (
            "lint",
            bool(report.lint and report.lint.passed),
            "Ruff reported diagnostics",
        ),
        (
            "sandbox",
            report.sandboxed and report.network_disabled and report.resource_limited,
            "sandbox guarantees were not all active",
        ),
    ]
    for name, passed, failure_reason in verification_checks:
        checks.append(
            GateCheck(
                name=name,
                passed=passed,
                reason="passed" if passed else failure_reason,
            )
        )
        if not passed:
            reason_codes.append(f"{name}_failed")

    hard_passed = all(check.passed for check in checks if check.hard)
    attempt_signal = max(0.0, 1.0 - 0.15 * (attempt_number - 1))
    gate_ratio = sum(check.passed for check in checks) / max(len(checks), 1)
    features = ConfidenceFeatures(
        localization_confidence=diagnosis.localization_confidence,
        citation_coverage=1.0 if citations_valid else 0.0,
        hard_gate_ratio=gate_ratio,
        patch_size_score=max(0.0, 1.0 - patch_stats.changed_lines / 80),
        attempt_score=attempt_signal,
    )
    if calibrator:
        system_confidence = round(calibrator.predict(features), 4)
    else:
        system_confidence = round(
            min(
                1.0,
                0.4 * features.localization_confidence
                + 0.45 * features.hard_gate_ratio
                + 0.15 * features.attempt_score,
            ),
            4,
        )
    if hard_passed:
        status = (
            PolicyStatus.VERIFIED_PATCH
            if system_confidence >= threshold
            else PolicyStatus.REVIEW_CANDIDATE
        )
        if status is PolicyStatus.REVIEW_CANDIDATE:
            reason_codes.append("below_calibrated_threshold")
    else:
        status = PolicyStatus.DIAGNOSIS_ONLY
    return GateDecision(
        status=status,
        system_confidence=system_confidence,
        threshold=threshold,
        checks=checks,
        reason_codes=list(dict.fromkeys(reason_codes)),
    )
