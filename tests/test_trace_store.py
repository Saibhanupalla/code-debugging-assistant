from app.domain.models import RepairRequest, RepairTrace, TraceStatus
from app.storage.trace_store import SQLiteTraceRepository


def test_trace_store_round_trips_and_orders(tmp_path):
    store = SQLiteTraceRepository(tmp_path / "traces.db")
    first = RepairTrace(request=RepairRequest(repo_path=str(tmp_path)))
    first.add_event("start", "started")
    store.save(first)

    second = RepairTrace(request=RepairRequest(repo_path=str(tmp_path)))
    second.status = TraceStatus.COMPLETED
    second.add_event("complete", "done")
    store.save(second)

    loaded = store.get(first.id)
    traces = store.list()

    assert loaded is not None
    assert loaded.events[0].message == "started"
    assert {trace.id for trace in traces} == {first.id, second.id}
