from __future__ import annotations

from concurrent.futures import Future, ThreadPoolExecutor
from threading import Lock

from app.bootstrap import TRACE_REPOSITORY, build_repair_service
from app.domain.models import RepairRequest, RepairTrace


class RepairJobManager:
    def __init__(self, max_workers: int = 2):
        self.executor = ThreadPoolExecutor(
            max_workers=max_workers, thread_name_prefix="repair-clerk"
        )
        self._futures: dict[str, Future[RepairTrace]] = {}
        self._lock = Lock()

    def start(self, request: RepairRequest) -> RepairTrace:
        service = build_repair_service(request.repo_path)
        trace = service.create_trace(request)
        future = self.executor.submit(service.run, request, trace=trace)
        with self._lock:
            self._futures[trace.id] = future
        future.add_done_callback(lambda _future: self._forget(trace.id))
        return trace

    def _forget(self, trace_id: str) -> None:
        with self._lock:
            self._futures.pop(trace_id, None)

    @staticmethod
    def get(trace_id: str) -> RepairTrace | None:
        return TRACE_REPOSITORY.get(trace_id)

    @staticmethod
    def list(limit: int = 50) -> list[RepairTrace]:
        return TRACE_REPOSITORY.list(limit)
