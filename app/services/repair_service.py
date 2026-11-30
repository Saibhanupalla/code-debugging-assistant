from __future__ import annotations

import logging

from app.diagnostics.pytest_parser import (
    build_retrieval_query,
    parse_pytest_output,
)
from app.domain.models import (
    GateDecision,
    PolicyStatus,
    RepairRequest,
    RepairTrace,
    TraceStatus,
)
from app.ports.interfaces import EventCallback, IndexStore, TraceRepository
from app.services.evidence_graph import build_diagnosis
from app.services.repair_loop import RepairLoop

logger = logging.getLogger("repair_clerk.service")


class RepairService:
    def __init__(
        self,
        *,
        index: IndexStore,
        repair_loop: RepairLoop,
        traces: TraceRepository,
        retrieval_mode: str = "hybrid",
        retrieval_top_k: int = 10,
    ):
        self.index = index
        self.repair_loop = repair_loop
        self.traces = traces
        self.retrieval_mode = retrieval_mode
        self.retrieval_top_k = retrieval_top_k

    def create_trace(self, request: RepairRequest) -> RepairTrace:
        trace = RepairTrace(
            request=request,
            model=self.repair_loop.generator.model_name,
            config={
                "retrieval_mode": self.retrieval_mode,
                "retrieval_top_k": self.retrieval_top_k,
                "max_attempts": request.max_attempts,
            },
        )
        trace.add_event("queued", "Repair run queued")
        self.traces.save(trace)
        return trace

    def run(
        self,
        request: RepairRequest,
        *,
        trace: RepairTrace | None = None,
        on_event: EventCallback | None = None,
    ) -> RepairTrace:
        trace = trace or self.create_trace(request)
        trace.status = TraceStatus.RUNNING
        self._event(trace, "start", "Repair run started", on_event)
        try:
            index_stats = self.index.index_repository(request.repo_path)
            self._event(
                trace,
                "index",
                "Incremental index ready",
                on_event,
                index_stats,
            )

            failures = parse_pytest_output(request.pytest_output)
            trace.parsed_failures = failures
            query, boost_files, boost_symbols = build_retrieval_query(
                request.bug_report, failures
            )
            self._event(
                trace,
                "diagnostics",
                f"Parsed {len(failures)} pytest failure(s)",
                on_event,
                {"boost_files": boost_files, "boost_symbols": boost_symbols},
            )

            evidence = self.index.search(
                query,
                top_k=self.retrieval_top_k,
                boost_files=boost_files,
                boost_symbols=boost_symbols,
                mode=self.retrieval_mode,
            )
            trace.evidence = evidence
            self._event(
                trace,
                "retrieval",
                f"Retrieved {len(evidence)} evidence chunk(s)",
                on_event,
            )

            diagnosis = build_diagnosis(evidence, failures)
            trace.diagnosis = diagnosis
            self._event(
                trace,
                "diagnosis",
                f"Localized failure to {diagnosis.root_locus or 'unknown'}",
                on_event,
                {"confidence": diagnosis.localization_confidence},
            )

            if not evidence:
                trace.decision = GateDecision(
                    status=PolicyStatus.REFUSED,
                    system_confidence=0.0,
                    reason_codes=["no_evidence"],
                )
                trace.status = TraceStatus.COMPLETED
                self._event(
                    trace,
                    "refused",
                    "No defensible source evidence was found",
                    on_event,
                )
                return trace

            targeted_tests = [
                failure.test_id for failure in failures if failure.test_id is not None
            ]
            attempts = self.repair_loop.run(
                repo_path=request.repo_path,
                bug_report=request.bug_report,
                pytest_output=request.pytest_output,
                evidence=evidence,
                diagnosis=diagnosis,
                targeted_tests=targeted_tests,
                max_attempts=request.max_attempts,
            )
            trace.attempts = attempts
            if attempts:
                trace.decision = attempts[-1].gate
                if trace.decision and trace.decision.status in {
                    PolicyStatus.VERIFIED_PATCH,
                    PolicyStatus.REVIEW_CANDIDATE,
                }:
                    final = attempts[-1]
                    trace.final_patch = (
                        final.verification and final.verification.applied_patch
                    ) or final.candidate.patch
            trace.status = TraceStatus.COMPLETED
            self._event(
                trace,
                "complete",
                f"Repair finished with "
                f"{trace.decision.status.value if trace.decision else 'no decision'}",
                on_event,
                {"attempts": len(attempts)},
            )
        except Exception as exc:
            trace.status = TraceStatus.ERROR
            trace.error = f"{type(exc).__name__}: {exc}"
            self._event(trace, "error", trace.error, on_event)
        finally:
            self.traces.save(trace)
        return trace

    def _event(
        self,
        trace: RepairTrace,
        stage: str,
        message: str,
        callback: EventCallback | None,
        details: dict | None = None,
    ) -> None:
        trace.add_event(stage, message, details)
        logger.info(
            message,
            extra={
                "run_id": trace.id,
                "stage": stage,
                "model": trace.model,
                "gate_status": trace.decision.status.value if trace.decision else None,
            },
        )
        self.traces.save(trace)
        if callback:
            callback(trace)
