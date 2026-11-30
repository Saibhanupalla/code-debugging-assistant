from app.adapters.openai_repair import OpenAIRepairGenerator
from app.domain.models import (
    Claim,
    CommandResult,
    Diagnosis,
    EvidenceItem,
    PolicyStatus,
    RepairCandidate,
    VerificationReport,
)
from app.services.citations import (
    evidence_aliases,
    resolve_candidate_citations,
    resolve_evidence_id,
)
from app.services.repair_loop import RepairLoop

HASH_A = "a" * 64
HASH_B = "b" * 64
HASH_C = "c" * 64


def item(path: str, symbol: str, digest: str, start: int = 1) -> EvidenceItem:
    return EvidenceItem(
        id=f"{path}::{symbol}::{digest}",
        file_path=path,
        start_line=start,
        end_line=start + 1,
        text="def f():\n    return 1",
        symbol=symbol,
    )


EVIDENCE = [
    item("cart.py", "total", HASH_A),
    item("cart.py", "Cart.add", HASH_B, start=10),
    # Two chunks of one symbol make path::symbol ambiguous for it.
    item("util.py", "parse", HASH_C),
    item("util.py", "parse", "d" * 64, start=20),
]


def test_aliases_follow_prompt_order_and_skip_duplicates():
    aliases = evidence_aliases([*EVIDENCE, EVIDENCE[0]])

    assert list(aliases) == ["E1", "E2", "E3", "E4"]
    assert aliases["E2"] == EVIDENCE[1].id


def test_resolves_exact_alias_hash_and_location_variants():
    full = EVIDENCE[0].id

    assert resolve_evidence_id(full, EVIDENCE) == full
    assert resolve_evidence_id("E1", EVIDENCE) == full
    assert resolve_evidence_id("[e1]", EVIDENCE) == full
    assert resolve_evidence_id(f" {HASH_A} ", EVIDENCE) == full
    assert resolve_evidence_id("cart.py::total", EVIDENCE) == full
    assert resolve_evidence_id("cart.py:total", EVIDENCE) == full
    assert resolve_evidence_id("cart.py:Cart.add", EVIDENCE) == EVIDENCE[1].id


def test_rejects_unshown_and_ambiguous_ids():
    assert resolve_evidence_id("E5", EVIDENCE) is None
    assert resolve_evidence_id("E0", EVIDENCE) is None
    assert resolve_evidence_id("f" * 64, EVIDENCE) is None
    assert resolve_evidence_id("other.py::total", EVIDENCE) is None
    assert resolve_evidence_id(f"cart.py::total::{'f' * 64}", EVIDENCE) is None
    assert resolve_evidence_id("util.py::parse", EVIDENCE) is None
    assert resolve_evidence_id("util.py:parse", EVIDENCE) is None
    assert resolve_evidence_id("cart.py", EVIDENCE) is None
    assert resolve_evidence_id(HASH_A[:12], EVIDENCE) is None
    assert resolve_evidence_id("E1", []) is None


def test_candidate_rewrite_keeps_unresolved_ids_for_the_gate():
    candidate = RepairCandidate(
        claims=[Claim(text="x", evidence_ids=["E1", "util.py::parse", HASH_B])]
    )

    rewritten, resolved, unresolved = resolve_candidate_citations(candidate, EVIDENCE)

    assert rewritten.claims[0].evidence_ids == [
        EVIDENCE[0].id,
        "util.py::parse",
        EVIDENCE[1].id,
    ]
    assert resolved == {"E1": EVIDENCE[0].id, HASH_B: EVIDENCE[1].id}
    assert unresolved == ["util.py::parse"]
    assert candidate.claims[0].evidence_ids[0] == "E1"


def test_prompt_labels_blocks_with_aliases_only():
    prompt = OpenAIRepairGenerator._build_prompt(
        bug_report="bug",
        pytest_output="failed",
        evidence=EVIDENCE[:2],
        diagnosis=Diagnosis(root_cause="x"),
        feedback="",
    )

    assert "=== [E1] cart.py::total lines 1-2 ===" in prompt
    assert "=== [E2] cart.py::Cart.add lines 10-11 ===" in prompt
    assert HASH_A not in prompt


class ScriptedGenerator:
    model_name = "scripted"

    def __init__(self, candidates):
        self.candidates = list(candidates)
        self.feedback: list[str] = []

    def generate(self, **kwargs):
        self.feedback.append(kwargs["feedback"])
        return self.candidates.pop(0), {"input_tokens": 1, "output_tokens": 1}


class RecordingSandbox:
    def __init__(self):
        self.calls = 0

    def verify(self, **kwargs):
        self.calls += 1
        raise AssertionError("sandbox must not run with unknown citations")


PATCH = "--- a/cart.py\n+++ b/cart.py\n@@ -1 +1 @@\n-return 1\n+return 0\n"


def test_unshown_citation_never_reaches_sandbox_and_feedback_lists_valid_ids(
    tmp_path,
):
    bad = RepairCandidate(
        claims=[Claim(text="x", evidence_ids=["E9"])],
        patch=PATCH,
    )
    generator = ScriptedGenerator([bad, bad])
    sandbox = RecordingSandbox()

    attempts = RepairLoop(generator, sandbox).run(
        repo_path=str(tmp_path),
        bug_report="bug",
        pytest_output="failed",
        evidence=EVIDENCE,
        diagnosis=Diagnosis(root_cause="x", localization_confidence=1.0),
        targeted_tests=[],
        max_attempts=2,
    )

    assert sandbox.calls == 0
    assert attempts[0].gate.status is PolicyStatus.DIAGNOSIS_ONLY
    assert "unknown_evidence_id" in attempts[0].gate.reason_codes
    assert attempts[0].unresolved_citations == ["E9"]
    assert (
        "Unknown evidence IDs (not shown in this prompt): E9" in (generator.feedback[1])
    )
    assert "Valid evidence IDs: E1, E2, E3, E4" in generator.feedback[1]


class PassingSandbox:
    def verify(self, **kwargs):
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


def test_alias_citation_is_recorded_and_verified(tmp_path):
    good = RepairCandidate(
        claims=[Claim(text="x", evidence_ids=["E1"])],
        patch=PATCH,
    )

    attempts = RepairLoop(ScriptedGenerator([good]), PassingSandbox()).run(
        repo_path=str(tmp_path),
        bug_report="bug",
        pytest_output="failed",
        evidence=EVIDENCE,
        diagnosis=Diagnosis(root_cause="x", localization_confidence=1.0),
        targeted_tests=[],
        max_attempts=1,
    )

    assert attempts[0].gate.status is PolicyStatus.VERIFIED_PATCH
    assert attempts[0].candidate.claims[0].evidence_ids == [EVIDENCE[0].id]
    assert attempts[0].citation_resolutions == {"E1": EVIDENCE[0].id}
