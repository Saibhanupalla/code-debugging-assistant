from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Protocol

from app.domain.models import (
    Diagnosis,
    EvidenceItem,
    RepairCandidate,
    RepairTrace,
    VerificationReport,
)


class EmbeddingProvider(Protocol):
    @property
    def dimension(self) -> int: ...

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]: ...

    def embed_query(self, text: str) -> list[float]: ...


class IndexStore(Protocol):
    def index_repository(self, repo_path: str) -> dict[str, int]: ...

    def search(
        self,
        query: str,
        *,
        top_k: int = 10,
        boost_files: Sequence[str] = (),
        boost_symbols: Sequence[str] = (),
        mode: str = "hybrid",
    ) -> list[EvidenceItem]: ...


class RepairGenerator(Protocol):
    @property
    def model_name(self) -> str: ...

    def generate(
        self,
        *,
        bug_report: str,
        pytest_output: str,
        evidence: Sequence[EvidenceItem],
        diagnosis: Diagnosis,
        feedback: str = "",
    ) -> tuple[RepairCandidate, dict[str, int]]: ...


class Sandbox(Protocol):
    def verify(
        self,
        *,
        repo_path: str,
        patch: str,
        targeted_tests: Sequence[str] = (),
    ) -> VerificationReport: ...


class TraceRepository(Protocol):
    def save(self, trace: RepairTrace) -> None: ...

    def get(self, trace_id: str) -> RepairTrace | None: ...

    def list(self, limit: int = 50) -> list[RepairTrace]: ...


EventCallback = Callable[[RepairTrace], None]
