from app.domain.models import (
    Claim,
    CommandResult,
    EvidenceItem,
    PolicyStatus,
    RepairCandidate,
    RepairRequest,
    VerificationReport,
)
from app.services.repair_loop import RepairLoop
from app.services.repair_service import RepairService
from app.storage.trace_store import SQLiteTraceRepository


class EmptyIndex:
    def index_repository(self, repo_path):
        return {"changed_files": 0, "total_chunks": 0}

    def search(self, query, **kwargs):
        return []


class NeverGenerator:
    model_name = "never"

    def generate(self, **kwargs):
        raise AssertionError("generator must not run without evidence")


class NeverSandbox:
    def verify(self, **kwargs):
        raise AssertionError("sandbox must not run without a patch")


def test_service_refuses_when_no_evidence(tmp_path):
    store = SQLiteTraceRepository(tmp_path / "traces.db")
    service = RepairService(
        index=EmptyIndex(),
        repair_loop=RepairLoop(NeverGenerator(), NeverSandbox()),
        traces=store,
    )
    request = RepairRequest(repo_path=str(tmp_path), bug_report="unknown failure")

    trace = service.run(request)

    assert trace.decision.status is PolicyStatus.REFUSED
    assert trace.decision.reason_codes == ["no_evidence"]
    assert store.get(trace.id).decision.status is PolicyStatus.REFUSED


class OneChunkIndex:
    def index_repository(self, repo_path):
        return {"changed_files": 1, "total_chunks": 1}

    def search(self, query, **kwargs):
        return [
            EvidenceItem(
                id="cart.py::total::" + "a" * 64,
                file_path="cart.py",
                start_line=1,
                end_line=2,
                text="def total():\n    return 1",
                symbol="total",
                score=1.0,
            )
        ]


class AliasGenerator:
    model_name = "alias"

    def generate(self, **kwargs):
        candidate = RepairCandidate(
            claims=[Claim(text="total returns 1", evidence_ids=["E1"])],
            patch="--- a/cart.py\n+++ b/cart.py\n@@ -1,9 +1,9 @@\n-    return 1\n+    return 0",
        )
        return candidate, {"input_tokens": 1, "output_tokens": 1}


CANONICAL = "diff --git a/cart.py b/cart.py\n--- a/cart.py\n+++ b/cart.py\n"


class CanonicalSandbox:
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
            applied_patch=CANONICAL,
        )


def test_service_emits_the_sandbox_canonical_patch(tmp_path):
    service = RepairService(
        index=OneChunkIndex(),
        repair_loop=RepairLoop(AliasGenerator(), CanonicalSandbox()),
        traces=SQLiteTraceRepository(tmp_path / "traces.db"),
    )

    trace = service.run(RepairRequest(repo_path=str(tmp_path), bug_report="bug"))

    assert trace.decision.status in {
        PolicyStatus.VERIFIED_PATCH,
        PolicyStatus.REVIEW_CANDIDATE,
    }
    assert trace.final_patch == CANONICAL
