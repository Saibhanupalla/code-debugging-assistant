from __future__ import annotations

from collections.abc import Sequence

from app.domain.models import EvidenceItem


class PineconeIndexAdapter:
    """Compatibility adapter for the original hosted vector pipeline."""

    def __init__(self, namespace: str):
        self.namespace = namespace

    def index_repository(self, repo_path: str) -> dict[str, int]:
        from app.ingest import ingest

        ingest(repo_path=repo_path, namespace=self.namespace)
        return {
            "changed_files": -1,
            "removed_files": -1,
            "embedded_chunks": -1,
            "total_chunks": -1,
        }

    def search(
        self,
        query: str,
        *,
        top_k: int = 10,
        boost_files: Sequence[str] = (),
        boost_symbols: Sequence[str] = (),
        mode: str = "hybrid",
    ) -> list[EvidenceItem]:
        from app.retriever import retrieve

        matches = retrieve(
            query,
            namespace=self.namespace,
            top_k=max(top_k * 4, 40),
            rerank_top=top_k,
        )
        evidence = []
        for rank, match in enumerate(matches, start=1):
            metadata = match.get("metadata", {})
            evidence.append(
                EvidenceItem(
                    id=match["id"],
                    file_path=metadata.get("file_path", "unknown"),
                    start_line=metadata.get("start_line", 1),
                    end_line=metadata.get("end_line", 1),
                    text=metadata.get("text", ""),
                    symbol=metadata.get("symbol"),
                    symbol_kind=metadata.get("symbol_kind", "module"),
                    is_test=metadata.get("is_test", False),
                    score=float(match.get("score") or 0.0),
                    rank=rank,
                    retrieval_reasons=["pinecone", "legacy_reranker"],
                    metadata=metadata,
                )
            )
        return evidence
