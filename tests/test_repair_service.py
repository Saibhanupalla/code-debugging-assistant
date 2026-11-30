from app.domain.models import PolicyStatus, RepairRequest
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
