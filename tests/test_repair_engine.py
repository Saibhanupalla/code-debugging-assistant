from app.domain.models import (
    Claim,
    CommandResult,
    Diagnosis,
    EvidenceItem,
    PolicyStatus,
    RepairCandidate,
    VerificationReport,
)
from app.services.confidence_gate import analyze_patch, decide
from app.services.evidence_graph import build_diagnosis
from app.services.repair_loop import RepairLoop


def evidence_item() -> EvidenceItem:
    return EvidenceItem(
        id="cart.py::compute_total::abc",
        file_path="cart.py",
        start_line=1,
        end_line=3,
        text="def compute_total(values):\n    return sum(values)",
        symbol="compute_total",
        score=0.8,
        retrieval_reasons=["failure_symbol", "stack_frame_file"],
    )


def passing_report() -> VerificationReport:
    passed = CommandResult(returncode=0)
    return VerificationReport(
        applied=True,
        targeted_tests=passed,
        full_tests=passed,
        lint=passed,
        sandboxed=True,
        network_disabled=True,
        resource_limited=True,
    )


def test_evidence_graph_uses_ranked_source_without_bug_keywords():
    diagnosis = build_diagnosis([evidence_item()], [])

    assert diagnosis.root_locus == "cart.py:compute_total"
    assert diagnosis.likely_sources == {"cart.py": 1.0}
    assert diagnosis.localization_confidence > 0.5
    assert any(
        "No structured pytest failure" in item for item in diagnosis.missing_evidence
    )


def test_patch_policy_rejects_test_and_dependency_changes():
    test_patch = "--- a/tests/test_cart.py\n+++ b/tests/test_cart.py\n+assert True\n"
    dependency_patch = (
        "--- a/requirements.txt\n+++ b/requirements.txt\n+unsafe-package\n"
    )

    assert "protected_path_modified" in analyze_patch(test_patch).reason_codes
    assert "protected_path_modified" in analyze_patch(dependency_patch).reason_codes


def test_confidence_gate_verifies_cited_passing_patch():
    candidate = RepairCandidate(
        claims=[Claim(text="The sum is wrong.", evidence_ids=[evidence_item().id])],
        patch=(
            "--- a/cart.py\n"
            "+++ b/cart.py\n"
            "@@ -1,2 +1,2 @@\n"
            " def compute_total(values):\n"
            "-    return sum(values) + 1\n"
            "+    return sum(values)\n"
        ),
    )
    diagnosis = Diagnosis(
        root_locus="cart.py:compute_total",
        root_cause="localized",
        localization_confidence=1.0,
    )

    gate = decide(
        candidate=candidate,
        diagnosis=diagnosis,
        evidence=[evidence_item()],
        verification=passing_report(),
        attempt_number=1,
    )

    assert gate.status is PolicyStatus.VERIFIED_PATCH
    assert all(check.passed for check in gate.checks)


class FakeGenerator:
    model_name = "fake"

    def __init__(self):
        self.calls = 0

    def generate(self, **kwargs):
        self.calls += 1
        candidate = RepairCandidate(
            claims=[
                Claim(
                    text="The source needs a correction.",
                    evidence_ids=[evidence_item().id],
                )
            ],
            patch=("--- a/cart.py\n+++ b/cart.py\n@@ -1 +1 @@\n-return 1\n+return 0\n"),
        )
        return candidate, {"input_tokens": 10, "output_tokens": 5}


class FakeSandbox:
    def verify(self, **kwargs):
        return passing_report()


def test_repair_loop_stops_after_verified_attempt(tmp_path):
    generator = FakeGenerator()
    loop = RepairLoop(generator, FakeSandbox())
    diagnosis = Diagnosis(
        root_locus="cart.py:compute_total",
        root_cause="localized",
        localization_confidence=1.0,
    )

    attempts = loop.run(
        repo_path=str(tmp_path),
        bug_report="fix",
        pytest_output="failed",
        evidence=[evidence_item()],
        diagnosis=diagnosis,
        targeted_tests=["tests/test_cart.py::test_total"],
        max_attempts=3,
    )

    assert len(attempts) == 1
    assert attempts[0].gate.status is PolicyStatus.VERIFIED_PATCH
